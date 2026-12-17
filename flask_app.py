import os
import secrets
from pathlib import Path
from io import BytesIO
from datetime import date, datetime, timedelta
from werkzeug.utils import secure_filename

import pandas as pd
from flask import Flask, abort, flash, jsonify, redirect, render_template, request, send_file, session, url_for

import logic as logic_module
from auth import (
    authenticate,
    register_student,
    register_psychologist,
    register_teacher,
    update_psychologist,
    update_teacher,
    delete_psychologist,
    load_users as auth_load_users,
)
from feelings import FAMILIES, FEELINGS, feeling_guidance, feelings_of
from logic import (
    DATA,
    analyze,
    count_checkin_days,
    load_avatar_config,
    load_avatar_customization,
    load_data,
    reset_checkins,
    save_avatar_customization,
    save_avatar_config,
    save_checkin,
    load_sleep_logs,
    load_appointments,
    load_messages,
    load_content,
    log_audit_event,
    load_audit_events,
    save_journal_entry,
    load_journal_entries,
    build_risk_signals,
    save_sleep_log,
    sleep_trend,
    save_appointment,
    save_message,
    save_content,
    update_content,
    save_talk_request,
)
from mascot import (
    ACCESSORY_CATALOG,
    AVATAR_COLORS,
    FAMILY_COLOR,
    FAMILY_EXPR,
    FEELING_EXPR,
    anim_for,
    mascot_img,
)
from consultation_store import (
    ACTIVE_STATUSES,
    APPOINTMENT_TOPICS,
    WEEKDAYS,
    ConsultationStore,
    local_now,
)


BASE_DIR = Path(__file__).resolve().parent
app = Flask(
    __name__,
    template_folder=str(BASE_DIR / "templates"),
    static_folder=str(BASE_DIR / "static"),
)
app.secret_key = os.environ.get("MOODMATE_SECRET_KEY", "moodmate-demo-change-on-pythonanywhere")
UPLOAD_DIR = BASE_DIR / "static" / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


def current_user():
    return session.get("user")


def require_role(*roles):
    user = current_user()
    if user is None:
        return redirect(url_for("login"))
    if user.get("role") not in roles:
        return redirect(url_for("dashboard"))
    return None


def ensure_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def consultation_store() -> ConsultationStore:
    return ConsultationStore(logic_module.DATA)


def appointment_calendar_range(view: str, focus: date) -> tuple[date, date, date, date, str]:
    if view == "day":
        start = end = focus
        previous = next_date = focus
        title = focus.strftime("%Y оны %m-р сарын %d")
    elif view == "month":
        first = focus.replace(day=1)
        next_month = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
        last = next_month - timedelta(days=1)
        start = first - timedelta(days=first.weekday())
        end = last + timedelta(days=6 - last.weekday())
        previous_month = first - timedelta(days=1)
        next_date = next_month
        previous = previous_month.replace(day=1)
        title = focus.strftime("%Y оны %m-р сар")
    else:
        view = "week"
        start = focus - timedelta(days=focus.weekday())
        end = start + timedelta(days=6)
        previous = focus - timedelta(days=7)
        next_date = focus + timedelta(days=7)
        title = f"{start.strftime('%m/%d')} – {end.strftime('%m/%d')}"
    return start, end, previous, next_date, title


def appointment_calendar_days(
    calendar_data: dict[str, dict],
    start: date,
    end: date,
    focus: date,
    month: int | None = None,
    events: dict[str, list[dict]] | None = None,
) -> list[dict]:
    result = []
    current = start
    while current <= end:
        info = calendar_data.get(current.isoformat(), {})
        result.append({
            "date": current.isoformat(),
            "day_number": current.day,
            "in_month": month is None or current.month == month,
            "selected": current == focus,
            "state": info.get("state", "closed"),
            "free_count": info.get("free_count", 0),
            "total_count": info.get("total_count", 0),
            "appointments": (events or {}).get(current.isoformat(), []),
        })
        current += timedelta(days=1)
    return result


def appointment_focus_date() -> date:
    value = request.args.get("date", "")
    if not value:
        return local_now().date()
    try:
        return date.fromisoformat(value)
    except ValueError:
        flash("Календарын огноогоо шалгаад дахин сонгоно уу.")
        return local_now().date()


@app.before_request
def require_login():
    public = {"landing", "login", "admin_login", "register", "static", "privacy", "parent_resources"}
    if request.endpoint not in public and current_user() is None:
        return redirect(url_for("login"))
    ensure_csrf_token()
    if request.method == "POST" and request.endpoint not in {"login", "static"}:
        if app.config.get("TESTING"):
            return None
        submitted = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
        if not submitted or submitted != session.get("csrf_token"):
            return "Хүсэлтийг баталгаажуулж чадсангүй.", 403


@app.context_processor
def inject_security_context():
    return {"csrf_token": ensure_csrf_token()}


@app.route("/")
def landing():
    if current_user():
        return redirect(url_for("dashboard"))
    published = load_content("Нийтэлсэн").to_dict("records")
    landing_mascot = mascot_img("calm", "#7FD1A0", 210, "mm-float")
    return render_template(
        "landing.html",
        published_content=published,
        landing_mascot=landing_mascot,
    )


@app.route("/parents")
def parent_resources():
    return render_template("parent_resources.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user():
        return redirect(url_for("dashboard"))
    error = None
    if request.method == "POST":
        user = authenticate(request.form.get("username", ""), request.form.get("password", ""))
        selected_role = request.form.get("role")
        if user is not None and selected_role and user.get("role") != selected_role:
            user = None
        if user is None:
            error = "Нэвтрэх нэр эсвэл нууц үг буруу байна."
        else:
            session["user"] = user
            session.permanent = True
            raw_student_target = user.get("student_id")
            if pd.isna(raw_student_target) or raw_student_target in ("", None):
                student_target = "-"
            else:
                try:
                    student_target = str(int(float(raw_student_target)))
                except (TypeError, ValueError):
                    student_target = str(raw_student_target)
            log_audit_event(
                str(user["role"]),
                str(user["username"]),
                "Нэвтрэлт",
                student_target,
                "Амжилттай нэвтэрсэн.",
            )
            return redirect(url_for("dashboard"))
    login_mascot = url_for("static", filename="login-mascot.png")
    return render_template("login.html", error=error, login_mascot=login_mascot)


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if current_user():
        return redirect(url_for("dashboard"))
    error = None
    if request.method == "POST":
        user = authenticate(request.form.get("username", ""), request.form.get("password", ""))
        if user is None or user.get("role") != "admin":
            error = "Администраторын нэр эсвэл нууц үг буруу байна."
        else:
            session["user"] = user
            session.permanent = True
            log_audit_event("admin", str(user["username"]), "Админ нэвтрэлт")
            return redirect(url_for("admin_psychologists"))
    admin_mascot = mascot_img("thinking_smart", "#7668D7", 150, "mm-float")
    return render_template("admin_login.html", error=error, admin_mascot=admin_mascot)


@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user():
        return redirect(url_for("dashboard"))
    error = None
    if request.method == "POST":
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")
        if password != confirm:
            error = "Нууц үг таарахгүй байна."
        else:
            try:
                user = register_student(
                    request.form.get("school", ""),
                    request.form.get("class_name", ""),
                    request.form.get("group_name", ""),
                    request.form.get("surname", ""),
                    request.form.get("name", ""),
                    request.form.get("email", ""),
                    password,
                )
                session["user"] = user
                session.permanent = True
                log_audit_event(
                    "student",
                    str(user["username"]),
                    "Шинэ бүртгэл үүсгэсэн",
                    str(user["student_id"]),
                    "Шинэ бүртгэл үүсгэсэн.",
                )
                return redirect(url_for("profile"))
            except ValueError as exc:
                error = str(exc)
    register_mascot = mascot_img("warm", "#FFB74D", 180, "mm-float")
    return render_template("register.html", error=error, login_mascot=register_mascot)


@app.route("/logout")
def logout():
    user = current_user()
    if user:
        log_audit_event(str(user["role"]), str(user["username"]), "Системээс гарсан")
    session.clear()
    return redirect(url_for("login"))


@app.route("/privacy")
def privacy():
    user = current_user()
    role = user.get("role") if user else None
    return render_template("privacy.html", role=role)


@app.route("/teacher")
def teacher_dashboard():
    access_error = require_role("teacher")
    if access_error:
        return access_error
    user = current_user()
    df = load_data()
    df = df[df["school"] == user["school"]].copy()
    assigned_class = str(user.get("class") or "").strip()
    if assigned_class:
        df = df[df["class"].astype(str).str.strip() == assigned_class]
    if len(df):
        student_count = int(df["student_id"].nunique())
    else:
        student_count = 0
    aggregate = pd.DataFrame([{
        "school": user["school"],
        "class_name": assigned_class or "Бүх анги",
        "student_count": student_count,
        "mean_mood": round(float(df["mood"].mean()), 2) if len(df) else None,
        "checkin_count": int(len(df)),
    }])
    return render_template(
        "teacher.html",
        aggregate=aggregate,
        school=user["school"],
    )


@app.route("/teacher/advice", methods=["GET", "POST"])
def teacher_advice():
    access_error = require_role("teacher")
    if access_error:
        return access_error
    user = current_user()
    df = load_data()
    df = df[df["school"] == user["school"]].copy()
    assigned_class = str(user.get("class") or "").strip()
    if assigned_class:
        df = df[df["class"].astype(str).str.strip() == assigned_class]
    students = df[["student_id", "name"]].drop_duplicates()
    school_ids = set(students["student_id"].astype(int).tolist())
    if request.method == "POST":
        scheduled_at = request.form.get("scheduled_at", "")
        student_id = request.form.get("student_id", type=int)
        if not student_id or student_id not in school_ids:
            flash("Сурагчийн мэдээллийг шалгаад дахин сонгоно уу.")
        elif not scheduled_at:
            flash("Огноо, цагаа сонгоно уу.")
        else:
            try:
                save_appointment(student_id, scheduled_at)
            except ValueError as exc:
                flash(str(exc))
            else:
                log_audit_event("teacher", str(user["username"]), "Зөвлөгөөний цаг хүссэн", str(student_id))
                flash("Сэтгэл зүйчийн зөвлөгөөний цагийн хүсэлт илгээгдлээ.")
    appointments = load_appointments()
    appointments = appointments[appointments["student_id"].isin(school_ids)].reset_index(drop=True)
    return render_template(
        "teacher_advice.html",
        students=students,
        appointments=appointments,
        published_content=load_content("Нийтэлсэн").to_dict("records"),
        school=user["school"],
        assigned_class=assigned_class,
    )


@app.route("/parent")
def parent_dashboard():
    access_error = require_role("parent")
    if access_error:
        return access_error
    user = current_user()
    student_id = int(user.get("student_id", 0))
    df = load_data()
    mine = df[df["student_id"] == student_id].sort_values("date")
    return render_template(
        "parent.html",
        name=user.get("name", f"Сурагч {student_id}"),
        average=round(float(mine["mood"].mean()), 2) if len(mine) else None,
    )


@app.route("/psychologist/teachers", methods=["GET", "POST"])
def psychologist_teachers():
    access_error = require_role("psychologist")
    if access_error:
        return access_error

    user = current_user()
    school = str(user.get("school") or "").strip()
    if not school:
        return "Сургуулийн мэдээллийг оруулаагүй байна.", 403

    error = None
    if request.method == "POST":
        action = request.form.get("action", "")
        try:
            if action == "create":
                teacher = register_teacher(
                    request.form.get("username", ""),
                    request.form.get("password", ""),
                    request.form.get("surname", ""),
                    request.form.get("name", ""),
                    request.form.get("email", ""),
                    school,
                )
                log_audit_event(
                    "psychologist",
                    str(user["username"]),
                    "Багшийн бүртгэл үүсгэсэн",
                    str(teacher["username"]),
                    school,
                )
                flash("Багшийн бүртгэл үүслээ.")
            elif action == "update":
                user_id = request.form.get("user_id", "")
                update_teacher(
                    user_id,
                    school,
                    request.form.get("surname", ""),
                    request.form.get("name", ""),
                    request.form.get("email", ""),
                    request.form.get("status", "active"),
                    request.form.get("password", ""),
                )
                log_audit_event(
                    "psychologist",
                    str(user["username"]),
                    "Багшийн бүртгэл шинэчилсэн",
                    user_id,
                    school,
                )
                flash("Багшийн мэдээллийг шинэчиллээ.")
            else:
                raise ValueError("Хүсэлтийг шалгаад дахин оролдоно уу.")
        except ValueError as exc:
            error = str(exc)
        else:
            return redirect(url_for("psychologist_teachers"))

    users = auth_load_users()
    for column in ("user_id", "role", "school", "username", "name", "surname", "email", "status"):
        if column not in users.columns:
            users[column] = ""
    users["role"] = users["role"].fillna("").astype(str)
    users["school"] = users["school"].fillna("").astype(str).str.strip()
    users["status"] = users["status"].fillna("active").astype(str)
    teachers = users[
        users["role"].eq("teacher") & users["school"].eq(school)
    ].copy()
    teachers = teachers.sort_values(["name", "username"], na_position="last")
    return render_template(
        "psychologist_teachers.html",
        school=school,
        teachers=teachers,
        error=error,
    )


@app.route("/psychologist/audit")
def psychologist_audit():
    access_error = require_role("psychologist", "admin")
    if access_error:
        return access_error
    return render_template("audit.html", events=load_audit_events())


@app.route("/admin/psychologists", methods=["GET", "POST"])
def admin_psychologists():
    access_error = require_role("admin")
    if access_error:
        return access_error
    error = None
    if request.method == "POST":
        action = request.form.get("action", "create")
        try:
            if action == "create":
                register_psychologist(
                    request.form.get("username", ""),
                    request.form.get("password", ""),
                    request.form.get("surname", ""),
                    request.form.get("name", ""),
                    request.form.get("email", ""),
                    request.form.get("school", ""),
                    request.form.get("classes", ""),
                    request.form.get("groups", ""),
                )
                log_audit_event("admin", str(current_user()["username"]), "Сэтгэл зүйч бүртгэл үүсгэсэн", request.form.get("username", ""))
                flash("Сэтгэл зүйчийн бүртгэл үүслээ.")
            elif action == "update":
                update_psychologist(
                    request.form.get("username", ""),
                    request.form.get("school", ""),
                    request.form.get("classes", ""),
                    request.form.get("groups", ""),
                    request.form.get("status", "active"),
                    request.form.get("password", ""),
                )
                log_audit_event("admin", str(current_user()["username"]), "Сэтгэл зүйчийн эрх шинэчилсэн", request.form.get("username", ""))
                flash("Сэтгэл зүйчийн мэдээллийг шинэчиллээ.")
            elif action == "delete":
                username = request.form.get("username", "")
                delete_psychologist(username)
                log_audit_event("admin", str(current_user()["username"]), "Сэтгэл зүйчийн бүртгэл устгасан", username)
                flash("Сэтгэл зүйчийн бүртгэлийг устгалаа.")
        except ValueError as exc:
            error = str(exc)

    users = auth_load_users()
    if "status" not in users.columns:
        users["status"] = "active"
    for column in ("name", "surname", "class", "group", "email", "school"):
        if column not in users.columns:
            users[column] = ""
    users["status"] = users["status"].fillna("active").astype(str)
    psychologists = users[users["role"] == "psychologist"].copy()
    schools = sorted(users[users["school"].fillna("") != ""]["school"].dropna().astype(str).unique().tolist())
    return render_template(
        "admin_psychologists.html",
        psychologists=psychologists,
        schools=schools,
        error=error,
    )


@app.route("/profile", methods=["GET", "POST"])
def profile():
    user = current_user()
    if user["role"] != "student":
        return redirect(url_for("dashboard"))

    student_id = int(user["student_id"])
    config = load_avatar_config(student_id)
    if request.method == "POST":
        color = request.form.get("color", "sunny")
        ids = request.form.getlist("accessory")
        if len(ids) > 1:
            flash("Нэг л хэрэгсэл сонгоорой.")
        else:
            items = [{"id": item_id} for item_id in ids]
            save_avatar_config(
                student_id,
                color,
                items,
                {item["id"] for item in ACCESSORY_CATALOG},
                {item["id"] for item in AVATAR_COLORS},
            )
            session["avatar_configured"] = True
            flash("Мүүдигээ хадгаллаа.")
            return redirect(url_for("student"))

    color_map = {item["id"]: item["hex"] for item in AVATAR_COLORS}
    preview_color = color_map.get(config["color"], AVATAR_COLORS[0]["hex"])
    preview_mascot = mascot_img(
        "custom",
        preview_color,
        220,
        "mm-float",
        config["items"],
    )
    return render_template(
        "profile.html",
        name=user.get("name", f"Сурагч {student_id}"),
        avatar_colors=AVATAR_COLORS,
        accessory_catalog=ACCESSORY_CATALOG,
        avatar_config=config,
        preview_mascot=preview_mascot,
    )


@app.route("/profile/preview", methods=["POST"])
def profile_preview():
    user = current_user()
    if user["role"] != "student":
        return jsonify({"error": "forbidden"}), 403
    color_id = request.json.get("color", "sunny") if request.is_json else "sunny"
    accessory_ids = request.json.get("accessories", []) if request.is_json else []
    color_map = {item["id"]: item["hex"] for item in AVATAR_COLORS}
    if color_id not in color_map:
        color_id = "sunny"
    allowed = {item["id"] for item in ACCESSORY_CATALOG}
    accessories = [{"id": item_id} for item_id in accessory_ids[:1] if item_id in allowed]
    html = mascot_img("custom", color_map[color_id], 220, "mm-float", accessories)
    return jsonify({"html": html})


@app.route("/dashboard")
def dashboard():
    user = current_user()
    if user["role"] == "student":
        return redirect(url_for("student"))
    if user["role"] == "teacher":
        return redirect(url_for("teacher_dashboard"))
    if user["role"] == "parent":
        return redirect(url_for("parent_dashboard"))
    if user["role"] == "admin":
        return redirect(url_for("admin_psychologists"))
    return redirect(url_for("psychologist"))


@app.route("/student", methods=["GET", "POST"])
def student():
    user = current_user()
    if user["role"] != "student":
        return redirect(url_for("dashboard"))

    student_id = int(user["student_id"])
    avatar_config = load_avatar_config(student_id)
    if not avatar_config["configured"] and request.endpoint == "student":
        return redirect(url_for("profile"))
    df = load_data()
    mine = df[df["student_id"] == student_id].sort_values("date")
    name = mine["name"].iloc[0] if len(mine) else f"Сурагч {student_id}"
    checkin_days = count_checkin_days(student_id)
    selected_family = request.args.get("family")
    if selected_family not in FAMILIES:
        selected_family = None
    selected_feeling = request.args.get("feeling")
    confirmation = None

    avatar_config = load_avatar_config(student_id)
    avatar_items = avatar_config["items"]
    color_map = {item["id"]: item["hex"] for item in AVATAR_COLORS}
    saved_color = color_map.get(avatar_config["color"], AVATAR_COLORS[0]["hex"])
    mood_week = []
    if len(mine):
        latest = mine["date"].max()
        recent = mine[mine["date"] >= latest - pd.Timedelta(days=6)].copy()
        for offset in range(6, -1, -1):
            day = latest - pd.Timedelta(days=offset)
            row = recent[recent["date"].dt.normalize() == day.normalize()]
            if len(row):
                feeling_name = str(row.iloc[-1].get("feeling", "") or "")
                mood_score = int(row.iloc[-1]["mood"])
                expr = FEELING_EXPR.get(feeling_name, "calm")
                mood_week.append({
                    "date": day.strftime("%d"),
                    "weekday": ["Дав","Мяг","Лха","Пүр","Баа","Бям","Ням"][day.weekday()],
                    "score": mood_score,
                    "feeling": feeling_name or "Мэдрэмж бүртгэгдсэн",
                    "mascot": mascot_img(expr, saved_color, 66, "mm-float", avatar_items),
                })
    preview_family = selected_family or "Баяртай"
    preview_feeling = selected_feeling if selected_feeling in FEELINGS else None
    preview_expr = (
        FEELING_EXPR.get(preview_feeling, FAMILY_EXPR[preview_family])
        if preview_feeling
        else FAMILY_EXPR[preview_family]
    )
    preview_mascot = mascot_img(
        preview_expr,
        saved_color,
        220,
        anim_for(preview_expr),
        avatar_items,
    )

    family_cards = []
    for family in FAMILIES:
        family_cards.append({
            "name": family,
            "color": FAMILY_COLOR[family],
            "mascot": mascot_img(FAMILY_EXPR[family], FAMILY_COLOR[family], 100, anim_for(FAMILY_EXPR[family]), avatar_items),
        })

    feeling_cards = []
    if selected_family:
        for feeling in feelings_of(selected_family):
            expression = FEELING_EXPR.get(feeling, FAMILY_EXPR[selected_family])
            feeling_cards.append({
                "name": feeling,
                "mascot": mascot_img(
                    expression,
                    FAMILY_COLOR[selected_family],
                    88,
                    anim_for(expression),
                    avatar_items,
                ),
            })

    if request.method == "POST":
        if request.form.get("action") == "talk_request":
            save_talk_request(student_id)
            flash("Сэтгэл зүйчтэй ярилцах хүсэлтээ илгээлээ.")
            return redirect(url_for("student"))
        if request.form.get("action") == "save_avatar":
            ids = request.form.getlist("accessory")
            items = [{"id": item_id} for item_id in ids]
            save_avatar_customization(
                student_id,
                items,
                {item["id"] for item in ACCESSORY_CATALOG},
            )
            flash("Мүүдигээ хадгаллаа.")
            return redirect(url_for("student", family=selected_family))
        feeling = request.form.get("feeling", "")
        wants_talk = request.form.get("wants_talk") == "1"
        if feeling not in FEELINGS:
            flash("Мэдрэмжээ сонгоорой.")
        else:
            save_checkin(student_id, int(FEELINGS[feeling]["score"]), wants_talk, feeling)
            confirmation = FEELINGS[feeling]
            confirmation = {**confirmation, "name": feeling}
            confirmation["guidance"] = feeling_guidance(feeling)

    return render_template(
        "student.html",
        name=name,
        families=FAMILIES,
        selected_family=selected_family,
        feelings=FEELINGS,
        selected_feeling=selected_feeling,
        feelings_for_family=feelings_of,
        checkin_days=checkin_days,
        confirmation=confirmation,
        wants_talk=session.get("wants_talk", False),
        preview_mascot=preview_mascot,
        family_cards=family_cards,
        feeling_cards=feeling_cards,
        accessory_catalog=ACCESSORY_CATALOG,
        avatar_items=avatar_items,
        mood_week=mood_week,
    )


@app.route("/history")
def history():
    user = current_user()
    if user["role"] != "student":
        return redirect(url_for("dashboard"))
    student_id = int(user["student_id"])
    df = load_data()
    mine = df[df["student_id"] == student_id].sort_values("date")
    mood_rows = [
        {
            "date": row["date"].strftime("%Y-%m-%d"),
            "mood": int(row["mood"]),
            "feeling": str(row["feeling"]),
        }
        for _, row in mine.iterrows()
    ]
    sleep_7 = sleep_trend(student_id, 7)
    sleep_30 = sleep_trend(student_id, 30)
    return render_template(
        "history.html",
        mood_rows=mood_rows[-30:],
        sleep_7=sleep_7,
        sleep_30=sleep_30,
    )


@app.route("/journal", methods=["GET", "POST"])
def journal():
    access_error = require_role("student")
    if access_error:
        return access_error
    user = current_user()
    student_id = int(user["student_id"])
    error = None
    if request.method == "POST":
        image_name = ""
        uploaded = request.files.get("image")
        if uploaded and uploaded.filename:
            suffix = (Path(uploaded.filename).suffix.lower())
            if suffix not in {".png", ".jpg", ".jpeg"}:
                error = "Зургаа PNG эсвэл JPG форматаар оруулаарай."
            else:
                safe_name = secure_filename(uploaded.filename)
                filename = f"{student_id}_{secrets.token_hex(8)}_{safe_name}"
                uploaded.save(UPLOAD_DIR / filename)
                image_name = filename
        if not error:
            try:
                save_journal_entry(
                    student_id,
                    request.form.get("text", ""),
                    request.form.get("drawing", ""),
                    image_name,
                )
                flash("Тэмдэглэлээ хадгаллаа.")
                log_audit_event(
                    "student",
                    str(user["username"]),
                    "Тэмдэглэл хадгалсан",
                    str(student_id),
                )
            except ValueError as exc:
                error = str(exc)
    entries = load_journal_entries(student_id)
    return render_template("journal.html", entries=entries, error=error)


@app.route("/psychologist")
def psychologist():
    user = current_user()
    if user["role"] != "psychologist":
        return redirect(url_for("dashboard"))

    df = load_data()
    df = df[df["school"] == user["school"]].copy()
    assigned_classes = str(user.get("class") or "").strip()
    if assigned_classes:
        allowed_classes = [item.strip() for item in assigned_classes.split(",") if item.strip()]
        if allowed_classes:
            df = df[df["class"].astype(str).isin(allowed_classes)].copy()
    selected_level = request.args.get("level", "Сургуулиар")
    selected_class = request.args.get("class")
    selected_group = request.args.get("group")
    selected_id = request.args.get("student_id", type=int)
    selected_date = request.args.get("date")

    subset = df.copy()
    if selected_class:
        subset = subset[subset["class"] == selected_class]
    if selected_group:
        subset = subset[subset["group"] == selected_group]
    if selected_id:
        subset = subset[subset["student_id"] == selected_id]
    if selected_date:
        subset = subset[subset["date"].dt.strftime("%Y-%m-%d") == selected_date]

    res = analyze(df)
    ids = subset["student_id"].unique()
    res_subset = res[res["student_id"].isin(ids)]
    period = subset.copy()
    mean_mood = period["mood"].mean() if len(period) else None
    completion = period["date"].nunique() / 28 if len(period) else 0
    named_feelings = period[period["feeling"].fillna("") != ""]
    feeling_counts = [
        (family, int(named_feelings["feeling"].isin(feelings_of(family)).sum()))
        for family in FAMILIES
    ]
    max_feeling_count = max([count for _, count in feeling_counts] or [1])
    mascot = mascot_img("thinking_smart", "#FFB74D", 96, "mm-sway")
    classes = sorted(df["class"].dropna().unique())
    groups = sorted(df[df["class"] == selected_class]["group"].dropna().unique()) if selected_class else []
    students = subset[["student_id", "name"]].drop_duplicates() if selected_level == "Сурагч тус бүрээр" else pd.DataFrame()
    attention = res_subset[res_subset["level"].isin(["Улаан", "Шар"])].to_dict("records")
    risk_signals = []
    for sid in ids:
        risk_signals.extend([
            {**signal, "student_id": int(sid)}
            for signal in build_risk_signals(int(sid), df)
        ])
    sleep_means = []
    for sid in ids:
        sleep_df = load_sleep_logs(int(sid))
        if not sleep_df.empty:
            sleep_means.append(float(sleep_df.tail(7)["quality"].astype(int).mean()))
    average_sleep = round(sum(sleep_means) / len(sleep_means), 1) if sleep_means else None
    pending_appointments = load_appointments()
    school_ids = set(df["student_id"].astype(int).tolist())
    pending_appointments = pending_appointments[pending_appointments["student_id"].isin(school_ids)]
    pending_requests = pending_appointments[
        pending_appointments["status"] == "Хүлээгдэж буй"
    ].to_dict("records")

    return render_template(
        "psychologist.html",
        school=user["school"],
        level=selected_level,
        selected_class=selected_class,
        selected_group=selected_group,
        selected_id=selected_id,
        classes=classes,
        groups=groups,
        students=students,
        results=res_subset.to_dict("records"),
        subset=subset.to_dict("records"),
        mean_mood=mean_mood,
        completion=completion,
        feeling_counts=feeling_counts,
        max_feeling_count=max_feeling_count,
        mascot=mascot,
        attention=attention,
        pending_requests=pending_requests,
        selected_date=selected_date,
        risk_signals=risk_signals,
        average_sleep=average_sleep,
    )


@app.route("/psychologist/reset", methods=["POST"])
def psychologist_reset():
    user = current_user()
    if user["role"] != "psychologist":
        return redirect(url_for("dashboard"))
    reset_checkins()
    flash("Туршилтын бүртгэлийг устгалаа.")
    return redirect(url_for("psychologist"))


@app.route("/psychologist/export")
def psychologist_export():
    user = current_user()
    if user["role"] != "psychologist":
        return redirect(url_for("dashboard"))
    try:
        from openpyxl import Workbook
    except ImportError:
        flash("Тайлан гаргахад шаардлагатай нэмэлт сан суугаагүй байна. Системийн админд хандана уу.")
        return redirect(url_for("psychologist"))

    df = load_data()
    df = df[df["school"] == user["school"]].copy()
    wb = Workbook()
    ws = wb.active
    ws.title = "MoodMate тайлан"
    headers = ["Сурагч", "Анги", "Бүлэг", "Огноо", "Сэтгэл санааны үнэлгээ", "Мэдрэмж", "Зөвлөгөөний хүсэлт"]
    ws.append(headers)
    for _, row in df.tail(5000).iterrows():
        ws.append([
            row.get("name", ""),
            row.get("class", ""),
            row.get("group", ""),
            str(row.get("date", "")),
            row.get("mood", ""),
            row.get("feeling", ""),
            int(row.get("wants_talk", 0)),
        ])
    output = BytesIO()
    wb.save(output)
    output.seek(0)
    return send_file(
        output,
        as_attachment=True,
        download_name="moodmate_report.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@app.route("/psychologist/appointments", methods=["GET", "POST"])
def psychologist_appointments():
    user = current_user()
    if user["role"] != "psychologist":
        return redirect(url_for("dashboard"))
    school_value = user.get("school")
    school = "" if pd.isna(school_value) else str(school_value).strip()
    if not school:
        return "Сургуулийн мэдээллийг оруулаагүй байна.", 403
    store = consultation_store()
    view = request.args.get("view", "week")
    if view not in {"day", "week", "month"}:
        view = "week"
    focus = appointment_focus_date()
    selected_id = request.args.get("appointment_id", type=int)
    if request.method == "POST":
        action = request.form.get("action")
        appointment_id = request.form.get("appointment_id", type=int)
        try:
            if action == "confirm" and appointment_id:
                store.psychologist_confirm(
                    appointment_id, school, str(user.get("user_id") or user["username"])
                )
                flash("Зөвлөгөөний цагийг баталгаажууллаа.")
            elif action == "propose" and appointment_id:
                store.psychologist_propose(
                    appointment_id,
                    school,
                    str(user.get("user_id") or user["username"]),
                    request.form.get("scheduled_at", ""),
                )
                flash("Сурагчид өөр цаг санал болголоо.")
            elif action == "reject" and appointment_id:
                store.psychologist_reject(
                    appointment_id,
                    school,
                    str(user.get("user_id") or user["username"]),
                    request.form.get("reason", ""),
                )
                flash("Хүсэлтийг цуцалж, шалтгааныг сурагчид илгээлээ.")
            elif action == "save_hours":
                hours: dict[int, tuple[str, str] | None] = {}
                for weekday in range(7):
                    start_time = request.form.get(f"start_{weekday}", "").strip()
                    end_time = request.form.get(f"end_{weekday}", "").strip()
                    if bool(start_time) != bool(end_time):
                        raise ValueError("Өдөр бүрийн эхлэх, дуусах цагийг хоёуланг нь оруулна уу.")
                    hours[weekday] = (start_time, end_time) if start_time else None
                store.save_working_hours(school, hours)
                flash("Ажиллах цагийн хуваарийг хадгаллаа.")
            elif action == "add_busy":
                store.add_busy_block(
                    school,
                    request.form.get("start_at", ""),
                    request.form.get("end_at", ""),
                    request.form.get("label", ""),
                )
                flash("Завгүй цагийг тэмдэглэлээ.")
            elif action == "delete_busy":
                block_id = request.form.get("block_id", type=int)
                if not block_id or not store.delete_busy_block(block_id, school):
                    abort(404)
                flash("Завгүй цагийг устгалаа.")
            else:
                raise ValueError("Хийх үйлдлээ шалгаад дахин оролдоно уу.")
        except LookupError:
            abort(404)
        except ValueError as exc:
            flash(str(exc))
        return redirect(url_for(
            "psychologist_appointments",
            view=view,
            date=focus.isoformat(),
            appointment_id=selected_id,
        ))

    start, end, previous, next_date, calendar_title = appointment_calendar_range(view, focus)
    all_data = load_data()
    school_data = all_data[
        all_data["school"].fillna("").astype(str).str.strip() == school
    ].copy()
    student_rows = (
        school_data.sort_values("date")
        .drop_duplicates("student_id", keep="last")
    )
    student_lookup = {}
    for _, row in student_rows.iterrows():
        student_id = int(row["student_id"])
        name = "" if pd.isna(row.get("name")) else str(row.get("name")).strip()
        student_lookup[student_id] = {
            "name": name or f"Сурагч {student_id}",
            "grade": "" if pd.isna(row.get("grade")) else str(row.get("grade")),
            "class_name": "" if pd.isna(row.get("class")) else str(row.get("class")),
            "group_name": "" if pd.isna(row.get("group")) else str(row.get("group")),
        }
    appointments = store.appointments_for_school(school)
    events: dict[str, list[dict]] = {}
    for appointment in appointments:
        appointment_day = appointment["scheduled_at"][:10]
        student = student_lookup.get(int(appointment["student_id"]))
        if not student:
            continue
        display_row = {
            **appointment,
            "student_name": student["name"],
            "class_name": student["class_name"],
        }
        if start.isoformat() <= appointment_day <= end.isoformat():
            events.setdefault(appointment_day, []).append(display_row)
    availability = store.calendar_data(school, start, end)
    calendar_days = appointment_calendar_days(
        availability,
        start,
        end,
        focus,
        month=focus.month if view == "month" else None,
        events=events,
    )
    requests_for_staff = [
        {
            **appointment,
            **student_lookup.get(int(appointment["student_id"]), {
                "name": f"Сурагч {appointment['student_id']}",
                "class_name": "",
            }),
        }
        for appointment in appointments
        if appointment["status"] in {"Хүлээгдэж буй", "Өөр цаг санал болгосон"}
    ]
    requests_for_staff.sort(
        key=lambda item: (
            -int(item.get("urgent", 0)),
            item.get("created_at", ""),
        )
    )
    detail = None
    student_detail = None
    previous_meetings: list[dict] = []
    emergency_contact = None
    if selected_id is not None:
        detail = store.appointment_for_school(selected_id, school)
        if detail is None:
            abort(404)
        student_detail = student_lookup.get(int(detail["student_id"]))
        if student_detail is None:
            abort(404)
        emergency_contact = store.emergency_contact_for_student(
            int(detail["student_id"]), school
        )
        current_time = local_now()
        previous_meetings = [
            item
            for item in store.appointments_for_student(int(detail["student_id"]))
            if item["school"] == school
            and int(item["id"]) != int(detail["id"])
            and item["status"] in {"Баталгаажсан", "Дууссан"}
            and datetime.fromisoformat(item["scheduled_at"]) < current_time
        ]
    today = local_now().date()
    week_start = today - timedelta(days=today.weekday())
    week_end = week_start + timedelta(days=6)
    confirmed_today = sum(
        1 for item in appointments
        if item["status"] == "Баталгаажсан"
        and item["scheduled_at"][:10] == today.isoformat()
    )
    pending_count = sum(
        1 for item in appointments if item["status"] == "Хүлээгдэж буй"
    )
    week_count = sum(
        1 for item in appointments
        if week_start.isoformat() <= item["scheduled_at"][:10] <= week_end.isoformat()
        and item["status"] in ACTIVE_STATUSES
    )
    working_hours = store.working_hours(school)
    busy_blocks = store.busy_blocks(school, start, end)
    notifications = store.unread_notifications("psychologist", school)
    return render_template(
        "appointments.html",
        school=school,
        view=view,
        focus_date=focus.isoformat(),
        selected_date=focus.isoformat(),
        calendar_title=calendar_title,
        calendar_days=calendar_days,
        weekdays=WEEKDAYS,
        previous_date=previous.isoformat(),
        next_date=next_date.isoformat(),
        current_month=focus.month,
        requests=requests_for_staff,
        detail=detail,
        student_detail=student_detail,
        previous_meetings=previous_meetings,
        emergency_contact=emergency_contact,
        working_hours=working_hours,
        busy_blocks=busy_blocks,
        confirmed_today=confirmed_today,
        pending_count=pending_count,
        week_count=week_count,
        notifications=notifications,
    )


@app.route("/psychologist/chat/<int:student_id>", methods=["GET", "POST"])
def psychologist_chat(student_id):
    user = current_user()
    if user["role"] != "psychologist":
        return redirect(url_for("dashboard"))
    df = load_data()
    scoped = df[(df["school"] == user["school"]) & (df["student_id"] == student_id)]
    if scoped.empty:
        return redirect(url_for("psychologist"))
    if request.method == "POST":
        try:
            save_message(student_id, "psychologist", user["username"], request.form.get("text", ""))
        except ValueError as exc:
            flash(str(exc))
    name = scoped["name"].iloc[0]
    messages = load_messages(student_id)
    return render_template("chat.html", student_id=student_id, name=name, messages=messages)


@app.route("/psychologist/content", methods=["GET", "POST"])
def psychologist_content():
    user = current_user()
    if user["role"] != "psychologist":
        return redirect(url_for("dashboard"))
    if request.method == "POST":
        action = request.form.get("action")
        try:
            if action == "update":
                update_content(
                    request.form.get("content_id", type=int),
                    request.form.get("title", ""),
                    request.form.get("body", ""),
                    request.form.get("category", "Зөвлөгөө"),
                    request.form.get("status", "Ноорог"),
                )
            else:
                save_content(
                    request.form.get("title", ""),
                    request.form.get("body", ""),
                    request.form.get("category", "Зөвлөгөө"),
                    request.form.get("status", "Ноорог"),
                )
            flash("Агуулгыг хадгаллаа.")
        except ValueError as exc:
            flash(str(exc))
    return render_template("content_admin.html", contents=load_content())


@app.route("/algorithm")
def algorithm():
    user = current_user()
    if user["role"] != "psychologist":
        return redirect(url_for("dashboard"))
    truth = pd.read_csv(DATA / "ground_truth.csv", encoding="utf-8")
    results = analyze(load_data())
    merged = results.merge(truth, on="student_id")
    merged["flagged"] = merged["level"].isin(["Улаан", "Шар"])
    merged["actual"] = merged["planted"] != "none"
    tp = int((merged["flagged"] & merged["actual"]).sum())
    fp = int((merged["flagged"] & ~merged["actual"]).sum())
    fn = int((~merged["flagged"] & merged["actual"]).sum())
    recall = tp / (tp + fn) if tp + fn else 0
    precision = tp / (tp + fp) if tp + fp else 0
    return render_template(
        "algorithm.html",
        tp=tp,
        fp=fp,
        fn=fn,
        recall=recall,
        precision=precision,
        rows=merged.to_dict("records"),
    )


@app.route("/breathing", methods=["GET", "POST"])
def breathing():
    user = current_user()
    if user["role"] != "student":
        return redirect(url_for("dashboard"))
    if request.method == "POST":
        flash("Амьсгалын дасгалыг дуусгалаа.")
    avatar_config = load_avatar_config(int(user["student_id"]))
    color_map = {item["id"]: item["hex"] for item in AVATAR_COLORS}
    breathing_mascot = mascot_img(
        "calm",
        color_map.get(avatar_config["color"], AVATAR_COLORS[0]["hex"]),
        240,
        "mm-float",
        avatar_config["items"],
    )
    return render_template("breathing.html", mascot=breathing_mascot)


@app.route("/help", methods=["GET", "POST"])
def help_page():
    user = current_user()
    urgent = False
    if request.method == "POST":
        text = (request.form.get("message", "") + " " + request.form.get("journal", "")).lower()
        high_risk_terms = (
            "өрсөж",
            "өөртөө хор",
            "алахын",
            "үсрэх",
            "зовохгүй",
            "am i want to die",
            "self-harm",
        )
        urgent = any(term in text for term in high_risk_terms)
        if urgent:
            student_id = int(user["student_id"]) if user["role"] == "student" else None
            if student_id is not None:
                save_talk_request(student_id)
                log_audit_event(
                    str(user["role"]),
                    str(user["username"]),
                    "Өндөр эрсдэлийн дохио",
                    str(student_id),
                    "108 болон итгэдэг том хүнд хандах зөвлөмж харуулсан",
                )
            flash("Яаралтай дохио илгээлээ. 108 руу залгаж, итгэдэг насанд хүрсэн хүнээс тусламж хүсээрэй.")
    return render_template(
        "help.html",
        urgent=urgent,
        published_content=load_content("Нийтэлсэн").to_dict("records"),
    )


@app.route("/student/chat", methods=["GET", "POST"])
def student_chat():
    user = current_user()
    if user["role"] != "student":
        return redirect(url_for("dashboard"))
    student_id = int(user["student_id"])
    if request.method == "POST":
        try:
            save_message(student_id, "student", user.get("name", user["username"]), request.form.get("text", ""))
        except ValueError as exc:
            flash(str(exc))
    return render_template("chat.html", student_id=student_id, name="Сэтгэл зүйч", messages=load_messages(student_id), student_view=True)


@app.route("/student/appointments", methods=["GET", "POST"])
def student_appointments():
    user = current_user()
    if user["role"] != "student":
        return redirect(url_for("dashboard"))
    student_id = int(user["student_id"])
    store = consultation_store()
    school = store.get_student_school(student_id)
    if request.method == "POST":
        action = request.form.get("action", "")
        appointment_id = request.form.get("appointment_id", type=int)
        try:
            if action == "save_contact":
                store.save_emergency_contact(
                    student_id,
                    school,
                    request.form.get("contact_name", ""),
                    request.form.get("contact_phone", ""),
                )
                flash("Итгэдэг хүний холбоо барих мэдээллийг хадгаллаа.")
            elif action == "cancel" and appointment_id:
                store.student_cancel(
                    appointment_id, student_id, str(user.get("user_id") or user["username"])
                )
                flash("Зөвлөгөөний хүсэлтийг цуцаллаа.")
            elif action == "accept" and appointment_id:
                store.student_accept_proposal(
                    appointment_id, student_id, str(user.get("user_id") or user["username"])
                )
                flash("Санал болгосон цагийг зөвшөөрлөө.")
            elif action == "change_time" and appointment_id:
                store.student_change_time(
                    appointment_id,
                    student_id,
                    request.form.get("scheduled_at") or request.form.get("selected_at", ""),
                    str(user.get("user_id") or user["username"]),
                )
                flash("Шинэ цагийн хүсэлтийг сэтгэл зүйчид илгээлээ.")
            elif action == "book" or (not action and request.form.get("scheduled_at")):
                store.create_appointment(
                    student_id,
                    school,
                    request.form.get("scheduled_at") or request.form.get("selected_at", ""),
                    request.form.get("topic", "Хэлмээргүй байна"),
                    request.form.get("note", ""),
                    request.form.get("urgent", "") in {"1", "on", "true"},
                    actor_role="student",
                    actor_id=str(user.get("user_id") or user["username"]),
                )
                flash("Зөвлөгөөний хүсэлтээ илгээлээ.")
            else:
                raise ValueError("Хийх үйлдлээ шалгаад дахин оролдоно уу.")
        except LookupError:
            abort(404)
        except ValueError as exc:
            flash(str(exc))
        return redirect(url_for("student_appointments", success="1" if action == "book" else None))

    view = request.args.get("view", "week")
    if view not in {"week", "month"}:
        view = "week"
    focus = appointment_focus_date()
    start, end, previous, next_date, calendar_title = appointment_calendar_range(view, focus)
    appointments = store.appointments_for_student(student_id)
    change_id = request.args.get("change_id", type=int)
    if change_id is not None:
        change_target = next(
            (item for item in appointments if int(item["id"]) == change_id),
            None,
        )
        if change_target is None:
            abort(404)
        if change_target["status"] not in ACTIVE_STATUSES:
            flash("Энэ захиалгын цагийг өөрчлөх боломжгүй байна.")
            change_id = None
    availability = store.calendar_data(
        school,
        start,
        end,
        exclude_appointment_id=change_id,
    )
    calendar_days = appointment_calendar_days(
        availability,
        start,
        end,
        focus,
        month=focus.month if view == "month" else None,
    )
    selected_day = availability.get(focus.isoformat(), {
        "configured": False,
        "state": "closed",
        "free_count": 0,
        "slots": [],
    })
    emergency_contact = store.emergency_contact_for_student(student_id)
    notifications = store.unread_notifications("student", str(student_id))
    return render_template(
        "student_appointments.html",
        appointments=appointments,
        view=view,
        focus_date=focus.isoformat(),
        calendar_title=calendar_title,
        calendar_days=calendar_days,
        weekdays=WEEKDAYS,
        previous_date=previous.isoformat(),
        next_date=next_date.isoformat(),
        selected_day=selected_day,
        emergency_contact=emergency_contact,
        notifications=notifications,
        change_target=change_target if change_id is not None else None,
        topics=APPOINTMENT_TOPICS,
        success=request.args.get("success") == "1",
        calendar_mascot=mascot_img("calm", "#7FD1A0", 88),
    )


@app.route("/sleep")
@app.route("/sleep", methods=["GET", "POST"])
def sleep():
    user = current_user()
    if user["role"] != "student":
        return redirect(url_for("dashboard"))
    student_id = int(user["student_id"])
    error = None
    saved = None
    if request.method == "POST":
        try:
            saved = save_sleep_log(
                student_id,
                request.form.get("bedtime", ""),
                request.form.get("wake_time", ""),
                int(request.form.get("quality", "0")),
                request.form.get("note", ""),
            )
            flash("Нойрны бүртгэлээ хадгаллаа.")
        except (ValueError, TypeError) as exc:
            error = str(exc)
    logs = load_sleep_logs(student_id)
    trend_7 = sleep_trend(student_id, 7)
    trend_30 = sleep_trend(student_id, 30)
    return render_template(
        "sleep.html",
        logs=logs.tail(30).to_dict("records"),
        trend_7=trend_7,
        trend_30=trend_30,
        saved=saved,
        error=error,
    )
