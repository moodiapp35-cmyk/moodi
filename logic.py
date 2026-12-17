"""MoodMate – өөрчлөлт илрүүлэх логик (Гишүүн 2-ийн хариуцах файл).

Зарчим: AI оношлохгүй. Сурагч бүрийг ӨӨРИЙН ӨМНӨХ түвшинтэй (хувийн суурь
үзүүлэлт) харьцуулж, мэдэгдэхүйц буурсан сурагчийг сэтгэл зүйчид анхааруулна.
Эцсийн дүгнэлтийг үргэлж сэтгэл зүйч гаргана.
"""
import json
from pathlib import Path
from typing import Any, Optional
import pandas as pd
from consultation_store import ConsultationStore

DATA = Path(__file__).parent / "data"
AVATAR_FILE = DATA / "avatar_customizations.json"
SLEEP_FILE = DATA / "sleep_logs.csv"
APPOINTMENTS_FILE = DATA / "appointments.csv"
MESSAGES_FILE = DATA / "messages.csv"
CONTENT_FILE = DATA / "content.csv"
AUDIT_FILE = DATA / "security_audit.csv"
JOURNAL_FILE = DATA / "student_journals.csv"

# ---- Босго утгууд (Гишүүн 1 ба 2 хамтдаа шийднэ) ----
RECENT_DAYS = 7        # "сүүлийн үе" гэж үзэх хоног
MIN_BASELINE = 7       # суурь тооцоход шаардлагатай хамгийн цөөн бүртгэл
MIN_RECENT = 2         # сүүлийн үед шаардлагатай хамгийн цөөн бүртгэл
SD_FLOOR = 0.5         # хэт жижиг хазайлтаас хамгаална
RED_Z, YELLOW_Z = -2.0, -1.0
RED_STREAK, YELLOW_STREAK = 3, 2   # дараалсан "муухай/маш муухай" өдөр

LEVEL_ORDER = {"Улаан": 0, "Шар": 1, "Мэдээлэл дутуу": 2, "Ногоон": 3}


def load_data() -> pd.DataFrame:
    """students.csv + (демо үеийн) checkins.csv-г нэгтгэнэ."""
    df = pd.read_csv(DATA / "students.csv", parse_dates=["date"], encoding="utf-8")
    df["date"] = pd.to_datetime(df["date"], format="mixed", errors="coerce")
    df["wants_talk"] = 0
    df["feeling"] = ""
    f = DATA / "checkins.csv"
    if f.exists():
        c = pd.read_csv(f, parse_dates=["date"], encoding="utf-8")
        if "feeling" not in c.columns:
            c["feeling"] = ""
        c["feeling"] = c["feeling"].astype("string").fillna("").astype(str)
        if len(c):
            names = df[["student_id", "name", "grade", "school", "class", "group"]].drop_duplicates()
            c = c.merge(names, on="student_id", how="left")
            df = pd.concat([df, c[df.columns]], ignore_index=True)
            df = df.drop_duplicates(["student_id", "date"], keep="last")
    df["date"] = pd.to_datetime(df["date"], format="mixed", errors="coerce")
    return df.sort_values(["student_id", "date"]).reset_index(drop=True)


def demo_today() -> pd.Timestamp:
    """Keep the demo date moving forward with the real calendar."""
    df = pd.read_csv(DATA / "students.csv", parse_dates=["date"], encoding="utf-8")
    df["date"] = pd.to_datetime(df["date"], format="mixed", errors="coerce")
    next_demo_day = df["date"].max() + pd.Timedelta(days=1)
    today = pd.Timestamp.today().normalize()
    return max(next_demo_day, today)


def count_checkin_days(student_id: int) -> int:
    """Count distinct dates the student has actually checked in."""
    f = DATA / "checkins.csv"
    if not f.exists():
        return 0
    checkins = pd.read_csv(f, parse_dates=["date"], encoding="utf-8")
    if checkins.empty:
        return 0
    student_rows = checkins[checkins["student_id"] == student_id]
    dates = pd.to_datetime(
        student_rows["date"].astype(str).str.slice(0, 10),
        format="%Y-%m-%d",
        errors="raise",
    )
    return int(dates.dt.normalize().nunique())


def _normalize_avatar_layout(
    items: list[Any],
    unlocked_ids: Optional[set[str]] = None,
) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        raise ValueError("Мүүдигийн тохиргооны жагсаалт буруу байна.")
    normalized = []
    seen = set()
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("Мүүдигийн хэрэгсэл бүрийн тохиргоо буруу байна.")
        accessory_id = item.get("id")
        if not isinstance(accessory_id, str) or not accessory_id:
            raise ValueError("Мүүдигийн хэрэгслийн дугаар алга байна.")
        if unlocked_ids is not None and accessory_id not in unlocked_ids:
            raise ValueError(f"Мүүдигийн хэрэгслийг хараахан нээгээгүй байна: {accessory_id}")
        if accessory_id in seen:
            raise ValueError(f"Мүүди дээр ижил хэрэгслийг давхар сонгосон байна: {accessory_id}")
        normalized.append({"id": accessory_id})
        seen.add(accessory_id)
    return normalized


def load_avatar_customization(student_id: int) -> list[dict]:
    if not AVATAR_FILE.exists():
        return []
    with AVATAR_FILE.open(encoding="utf-8") as file:
        customizations = json.load(file)
    if not isinstance(customizations, dict):
        raise ValueError("Мүүдигийн тохиргооны мэдээлэл буруу байна.")
    customization = customizations.get(str(student_id), {})
    if not isinstance(customization, dict):
        raise ValueError(f"{student_id} дугаартай сурагчийн Мүүдигийн тохиргоо буруу байна.")
    if "items" in customization:
        return _normalize_avatar_layout(customization["items"])

    legacy_layout = []
    legacy_accessories = (
        ("patch", "acne_patch", 147, 126),
        ("charm", "star_charm", 171, 100),
    )
    for slot, accessory_id, x, y in legacy_accessories:
        if customization.get(slot):
            legacy_layout.append({"id": accessory_id, "x": x, "y": y})
    return legacy_layout


def load_avatar_config(student_id: int) -> dict[str, Any]:
    if not AVATAR_FILE.exists():
        return {"configured": False, "color": "sunny", "items": []}
    with AVATAR_FILE.open(encoding="utf-8") as file:
        customizations = json.load(file)
    if not isinstance(customizations, dict):
        raise ValueError("Мүүдигийн тохиргооны мэдээлэл буруу байна.")
    customization = customizations.get(str(student_id), {})
    if not customization:
        return {"configured": False, "color": "sunny", "items": []}
    if not isinstance(customization, dict):
        raise ValueError(f"{student_id} дугаартай сурагчийн Мүүдигийн тохиргоо буруу байна.")
    color = customization.get("color", "sunny")
    items = _normalize_avatar_layout(customization.get("items", []))
    if "items" not in customization:
        legacy_layout = []
        legacy_accessories = (
            ("patch", "acne_patch"),
            ("charm", "star_charm"),
        )
        for slot, accessory_id in legacy_accessories:
            if customization.get(slot):
                legacy_layout.append({"id": accessory_id})
        items = _normalize_avatar_layout(legacy_layout)
    return {"configured": True, "color": color, "items": items}


def save_avatar_config(
    student_id: int,
    color: str,
    items: list[dict[str, Any]],
    unlocked_ids: set[str],
    unlocked_colors: set[str],
) -> None:
    if color not in unlocked_colors:
        raise ValueError("Сонгосон өнгө боломжгүй байна.")
    normalized = _normalize_avatar_layout(items, unlocked_ids)
    customizations = {}
    if AVATAR_FILE.exists():
        with AVATAR_FILE.open(encoding="utf-8") as file:
            customizations = json.load(file)
        if not isinstance(customizations, dict):
            raise ValueError("Мүүдигийн тохиргооны мэдээлэл буруу байна.")
    customizations[str(student_id)] = {"color": color, "items": normalized}
    AVATAR_FILE.write_text(
        json.dumps(customizations, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def save_avatar_customization(
    student_id: int,
    items: list[dict[str, Any]],
    unlocked_ids: set[str],
) -> None:
    normalized = _normalize_avatar_layout(items, unlocked_ids)
    customizations = {}
    if AVATAR_FILE.exists():
        with AVATAR_FILE.open(encoding="utf-8") as file:
            customizations = json.load(file)
        if not isinstance(customizations, dict):
            raise ValueError("Мүүдигийн тохиргооны мэдээлэл буруу байна.")
    customizations[str(student_id)] = {"items": normalized}
    AVATAR_FILE.write_text(
        json.dumps(customizations, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def save_checkin(student_id: int, mood: int, wants_talk: bool, feeling: str = "") -> None:
    f = DATA / "checkins.csv"
    today = demo_today()
    row = pd.DataFrame([{"student_id": student_id, "date": today,
                         "mood": mood, "wants_talk": int(wants_talk),
                         "feeling": feeling}])
    if f.exists():
        old = pd.read_csv(f, parse_dates=["date"], encoding="utf-8")
        old = old[~((old["student_id"] == student_id) & (old["date"] == today))]
        row = pd.concat([old, row], ignore_index=True)
    row.to_csv(f, index=False, encoding="utf-8")


def save_talk_request(student_id: int) -> None:
    df = pd.DataFrame([{
        "student_id": student_id,
        "date": demo_today(),
        "mood": 3,
        "wants_talk": 1,
        "feeling": "",
    }])
    f = DATA / "checkins.csv"
    if f.exists():
        old = pd.read_csv(f, parse_dates=["date"], encoding="utf-8")
        old = old[~((old["student_id"] == student_id) & (old["date"] == df["date"].iloc[0]))]
        df = pd.concat([old, df], ignore_index=True)
    df.to_csv(f, index=False, encoding="utf-8")


def save_sleep_log(
    student_id: int,
    bedtime: str,
    wake_time: str,
    quality: int,
    note: str = "",
) -> dict[str, Any]:
    for value in (bedtime, wake_time):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Унтах, сэрэх цагаа оруулаарай.")
    if quality not in range(1, 6):
        raise ValueError("Нойрны чанараа 1–5 оноогоор сонгоорой.")
    log_date = demo_today().strftime("%Y-%m-%d")
    row = pd.DataFrame([{
        "student_id": student_id,
        "date": log_date,
        "bedtime": bedtime.strip(),
        "wake_time": wake_time.strip(),
        "quality": quality,
        "note": note.strip()[:500],
    }])
    if SLEEP_FILE.exists():
        old = pd.read_csv(SLEEP_FILE, encoding="utf-8")
        old = old[~((old["student_id"] == student_id) & (old["date"] == log_date))]
        row = pd.concat([old, row], ignore_index=True)
    row.to_csv(SLEEP_FILE, index=False, encoding="utf-8")
    return row.iloc[-1].to_dict()


def save_journal_entry(
    student_id: int,
    text: str = "",
    drawing_data: str = "",
    image_name: str = "",
) -> dict[str, Any]:
    text = text.strip()[:5000]
    drawing_data = drawing_data.strip()[:700000]
    if len(drawing_data) and not drawing_data.startswith("data:image/png;base64,"):
        drawing_data = ""
    if not text and not drawing_data and not image_name:
        raise ValueError("Бичих, зураг оруулах эсвэл зурах хэсгийн ядаж нэгийг бөглөөрэй.")
    row = pd.DataFrame([{
        "student_id": student_id,
        "date": demo_today().strftime("%Y-%m-%d"),
        "text": text,
        "drawing_data": drawing_data,
        "image_name": image_name,
    }])
    if JOURNAL_FILE.exists():
        old = pd.read_csv(JOURNAL_FILE, encoding="utf-8")
        row = pd.concat([old, row], ignore_index=True)
    row.to_csv(JOURNAL_FILE, index=False, encoding="utf-8")
    return row.iloc[-1].to_dict()


def load_journal_entries(student_id: int) -> pd.DataFrame:
    columns = ["student_id", "date", "text", "drawing_data", "image_name"]
    if not JOURNAL_FILE.exists():
        return pd.DataFrame(columns=columns)
    df = pd.read_csv(JOURNAL_FILE, encoding="utf-8")
    for column in ("text", "drawing_data", "image_name"):
        if column in df.columns:
            df[column] = df[column].astype("string").fillna("").astype(str)
    return df[df["student_id"] == student_id].sort_values("date", ascending=False).reset_index(drop=True)


def load_sleep_logs(student_id: int) -> pd.DataFrame:
    if not SLEEP_FILE.exists():
        return pd.DataFrame(columns=["student_id", "date", "bedtime", "wake_time", "quality", "note"])
    df = pd.read_csv(SLEEP_FILE, encoding="utf-8")
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    return df[df["student_id"] == student_id].sort_values("date").reset_index(drop=True)


def sleep_trend(student_id: int, days: int) -> list[dict[str, Any]]:
    df = load_sleep_logs(student_id)
    if df.empty:
        return []
    latest = df["date"].max()
    start = latest - pd.Timedelta(days=days - 1)
    subset = df[(df["date"] >= start) & (df["date"] <= latest)]
    return [
        {
            "date": row["date"].strftime("%Y-%m-%d"),
            "quality": int(row["quality"]),
            "bedtime": str(row["bedtime"]),
            "wake_time": str(row["wake_time"]),
        }
        for _, row in subset.iterrows()
    ]


def ensure_csv(path: Path, columns: list[str]) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame(columns=columns)
    return pd.read_csv(path, encoding="utf-8")


def save_appointment(
    student_id: int,
    scheduled_at: str,
    status: str = "Хүсэлт",
) -> dict[str, Any]:
    store = ConsultationStore(DATA)
    school = store.get_student_school(student_id)
    appointment = store.create_appointment(
        student_id,
        school,
        scheduled_at,
        validate_availability=False,
        actor_role="teacher",
    )
    if status != "Хүсэлт":
        store.legacy_update(int(appointment["id"]), status)
        appointment["status"] = status
    return appointment


def update_appointment(appointment_id: int, status: str, scheduled_at: str = "") -> None:
    ConsultationStore(DATA).legacy_update(appointment_id, status, scheduled_at)


def load_appointments(student_id: int | None = None) -> pd.DataFrame:
    columns = [
        "id", "student_id", "school", "scheduled_at", "status", "topic", "note",
        "urgent", "proposed_at", "cancel_reason", "created_at", "updated_at",
    ]
    store = ConsultationStore(DATA)
    records = (
        store.appointments_for_student(student_id)
        if student_id is not None
        else store.all_appointments()
    )
    df = pd.DataFrame(records, columns=columns)
    if student_id is not None:
        df = df[df["student_id"] == student_id]
    if not df.empty:
        df["student_id"] = pd.to_numeric(df["student_id"], errors="coerce").astype("Int64")
        df["id"] = pd.to_numeric(df["id"], errors="coerce").astype("Int64")
    return df.sort_values(["scheduled_at", "id"], na_position="last").reset_index(drop=True)


def save_message(student_id: int, sender_role: str, sender_name: str, text: str) -> dict[str, Any]:
    text = text.strip()[:1000]
    if not text:
        raise ValueError("Зурвасаа бичээд илгээгээрэй.")
    columns = ["id", "student_id", "sender_role", "sender_name", "text", "created_at"]
    df = ensure_csv(MESSAGES_FILE, columns)
    next_id = int(df["id"].max()) + 1 if not df.empty and "id" in df else 1
    row = pd.DataFrame([{
        "id": next_id,
        "student_id": student_id,
        "sender_role": sender_role,
        "sender_name": sender_name,
        "text": text,
        "created_at": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M"),
    }])
    df = pd.concat([df, row], ignore_index=True)
    df.to_csv(MESSAGES_FILE, index=False, encoding="utf-8")
    return row.iloc[0].to_dict()


def load_messages(student_id: int) -> pd.DataFrame:
    df = ensure_csv(MESSAGES_FILE, ["id", "student_id", "sender_role", "sender_name", "text", "created_at"])
    df = df[df["student_id"] == student_id]
    return df.sort_values("id").reset_index(drop=True)


def save_content(title: str, body: str, category: str, status: str) -> dict[str, Any]:
    title = title.strip()[:200]
    body = body.strip()[:5000]
    if not title or not body:
        raise ValueError("Гарчиг, агуулгыг оруулна уу.")
    columns = ["id", "title", "body", "category", "status", "updated_at"]
    df = ensure_csv(CONTENT_FILE, columns)
    next_id = int(df["id"].max()) + 1 if not df.empty and "id" in df else 1
    row = pd.DataFrame([{
        "id": next_id,
        "title": title,
        "body": body,
        "category": category,
        "status": status,
        "updated_at": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M"),
    }])
    df = pd.concat([df, row], ignore_index=True)
    df.to_csv(CONTENT_FILE, index=False, encoding="utf-8")
    return row.iloc[0].to_dict()


def update_content(content_id: int, title: str, body: str, category: str, status: str) -> None:
    if not CONTENT_FILE.exists():
        return
    df = pd.read_csv(CONTENT_FILE, encoding="utf-8")
    mask = df["id"] == content_id
    df.loc[mask, ["title", "body", "category", "status"]] = [title, body, category, status]
    df.loc[mask, "updated_at"] = pd.Timestamp.now().strftime("%Y-%m-%d %H:%M")
    df.to_csv(CONTENT_FILE, index=False, encoding="utf-8")


def load_content(status: str | None = None) -> pd.DataFrame:
    df = ensure_csv(CONTENT_FILE, ["id", "title", "body", "category", "status", "updated_at"])
    if status:
        df = df[df["status"] == status]
    return df.sort_values("id", ascending=False).reset_index(drop=True)


def log_audit_event(
    actor_role: str,
    actor_name: str,
    action: str,
    target: str = "",
    detail: str = "",
) -> None:
    target = target or "-"
    detail = detail or "-"
    row = pd.DataFrame([{
        "created_at": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S"),
        "actor_role": actor_role,
        "actor_name": actor_name,
        "action": action[:100],
        "target": target[:100],
        "detail": detail[:500],
    }])
    if AUDIT_FILE.exists():
        old = pd.read_csv(AUDIT_FILE, encoding="utf-8")
        row = pd.concat([old, row], ignore_index=True)
    row.to_csv(AUDIT_FILE, index=False, encoding="utf-8")


def load_audit_events(limit: int = 200) -> pd.DataFrame:
    columns = ["created_at", "actor_role", "actor_name", "action", "target", "detail"]
    if not AUDIT_FILE.exists():
        return pd.DataFrame(columns=columns)
    df = pd.read_csv(AUDIT_FILE, encoding="utf-8")
    df = df.fillna("-")
    df = df.replace({"nan": "-", "NaN": "-", "<NA>": "-"})
    return df.tail(limit).sort_values("created_at", ascending=False).reset_index(drop=True)


def reset_checkins() -> None:
    f = DATA / "checkins.csv"
    if f.exists():
        f.unlink()


def build_risk_signals(student_id: int, df: pd.DataFrame) -> list[dict[str, str]]:
    signals = []
    mine = df[df["student_id"] == student_id].sort_values("date")
    if not mine.empty:
        low_scores = mine.tail(7)["mood"].le(2)
        consecutive = int(low_scores.iloc[::-1].cumprod().sum()) if len(low_scores) else 0
        if consecutive >= 3:
            signals.append({
                "type": "Сэтгэл санааны бага үнэлгээ давтагдсан",
                "severity": "Шар",
                "detail": f"Сүүлийн {consecutive} өдөр сэтгэл санааны үнэлгээ 2 ба түүнээс доош байна.",
            })

    sleep_df = load_sleep_logs(student_id)
    if len(sleep_df) >= 3:
        recent = sleep_df.tail(3)["quality"].astype(int)
        if int(recent.mean()) <= 2:
            signals.append({
                "type": "Нойрны чанар буурсан",
                "severity": "Шар",
                "detail": "Сүүлийн 3 бүртгэлийн нойрны чанарын дундаж 2/5 ба түүнээс бага байна.",
            })

    high_risk_terms = (
        "өөртөө хор", "алахын", "үсрэх", "амьдаа", "self-harm",
        "suicide", "kill myself", "залуус",
    )
    text_sources = []
    if JOURNAL_FILE.exists():
        journal = pd.read_csv(JOURNAL_FILE, encoding="utf-8")
        text_sources.extend(journal[journal["student_id"] == student_id]["text"].fillna("").astype(str).tolist())
    messages_file = DATA / "messages.csv"
    if messages_file.exists():
        messages = pd.read_csv(messages_file, encoding="utf-8")
        text_sources.extend(messages[messages["student_id"] == student_id]["text"].fillna("").astype(str).tolist())
    combined = " ".join(text_sources).lower()
    if any(term in combined for term in high_risk_terms):
        signals.append({
            "type": "Аюултай утгатай зурвас",
            "severity": "Улаан",
            "detail": "Өөртөө хор учруулах тухай агуулга илэрлээ. Сэтгэл зүйч яаралтай хянах шаардлагатай.",
        })
    return signals


def analyze(df: pd.DataFrame) -> pd.DataFrame:
    """Сурагч бүрийн хувийн суурь үзүүлэлт, өөрчлөлт, анхааруулгын түвшин."""
    ref = df["date"].max()
    cut = ref - pd.Timedelta(days=RECENT_DAYS - 1)
    rows = []
    for sid, g in df.groupby("student_id"):
        g = g.sort_values("date")
        base = g[g["date"] < cut]["mood"]
        rec = g[g["date"] >= cut]["mood"]
        info = {"student_id": sid, "name": g["name"].iloc[0], "grade": g["grade"].iloc[0],
                "school": g["school"].iloc[0], "class": g["class"].iloc[0],
                "group": g["group"].iloc[0],
                "wants_talk": int(g[g["date"] >= cut]["wants_talk"].max()) if len(rec) else 0}
        if len(base) < MIN_BASELINE or len(rec) < MIN_RECENT:
            info.update(baseline_mean=None, baseline_sd=None, recent_mean=None, z=None,
                        low_streak=0, level="Мэдээлэл дутуу",
                        reason="Суурь үзүүлэлт тооцоход бүртгэл дутуу байна.")
            rows.append(info)
            continue
        b_mean, b_sd = base.mean(), max(base.std(), SD_FLOOR)
        r_mean = rec.mean()
        z = (r_mean - b_mean) / b_sd
        streak = 0
        for m in reversed(g["mood"].tolist()):
            if m <= 2:
                streak += 1
            else:
                break
        reasons = []
        if z <= YELLOW_Z:
            reasons.append(
                f"Сүүлийн {RECENT_DAYS} хоногийн дундаж үнэлгээ ({r_mean:.1f}) "
                f"суурь түвшинтэй ({b_mean:.1f}) харьцуулахад буурсан"
            )
        if streak >= YELLOW_STREAK:
            reasons.append(
                f"Сэтгэл санааны үнэлгээ {streak} өдөр дараалан 2 ба түүнээс доош байна"
            )
        if z <= RED_Z or streak >= RED_STREAK:
            level = "Улаан"
        elif z <= YELLOW_Z or streak >= YELLOW_STREAK:
            level = "Шар"
        else:
            level = "Ногоон"
            reasons.append("Хувийн суурь түвшинтэй ойролцоо байна")
        info.update(baseline_mean=round(b_mean, 2), baseline_sd=round(b_sd, 2),
                    recent_mean=round(r_mean, 2), z=round(z, 2),
                    low_streak=streak, level=level, reason="; ".join(reasons))
        rows.append(info)
    out = pd.DataFrame(rows)
    if out.empty:
        return pd.DataFrame(columns=[
            "student_id", "name", "grade", "school", "class", "group",
            "wants_talk", "baseline_mean", "baseline_sd", "recent_mean", "z",
            "low_streak", "level", "reason",
        ])
    out["order"] = out["level"].map(LEVEL_ORDER)
    out = out.sort_values(["order", "z"], na_position="last").drop(columns="order")
    return out.reset_index(drop=True)
