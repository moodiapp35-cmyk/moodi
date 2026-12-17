import hashlib
import hmac
import os
from pathlib import Path
import pandas as pd

DATA = Path(__file__).parent / "data"


def make_password_hash(password: str, salt: bytes | None = None) -> tuple[str, str]:
    if salt is None:
        salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 200_000)
    return digest.hex(), salt.hex()


def verify_password(password: str, password_hash: str, salt_hex: str) -> bool:
    if not password_hash or not salt_hex:
        return False
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), 200_000
    )
    return hmac.compare_digest(digest.hex(), password_hash)


def load_users() -> pd.DataFrame:
    path = DATA / "users.csv"
    if not path.exists():
        return pd.DataFrame(columns=[
            "user_id", "username", "password_hash", "salt", "role", "student_id", "school"
        ])
    return pd.read_csv(path, encoding="utf-8")


def authenticate(username: str, password: str):
    users = load_users()
    matches = users[users["username"].astype(str).str.lower() == username.strip().lower()]
    if matches.empty:
        return None
    user = matches.iloc[0]
    if "status" in users.columns and str(user.get("status", "active")).strip().lower() in {"inactive", "disabled", "идэвхгүй"}:
        return None
    if verify_password(password, str(user["password_hash"]), str(user["salt"])):
        return user.to_dict()
    return None


def register_psychologist(
    username: str,
    password: str,
    surname: str,
    name: str,
    email: str,
    school: str,
    classes: str = "",
    groups: str = "",
) -> dict:
    values = (username, password, surname, name, email, school)
    if any(not str(value).strip() for value in values):
        raise ValueError("Шаардлагатай бүх талбарыг бөглөнө үү.")
    if len(password) < 8:
        raise ValueError("Нууц үг хамгийн багадаа 8 тэмдэгттэй байх шаардлагатай.")
    if "@" not in email or "." not in email:
        raise ValueError("И-мэйл хаягаа шалгана уу.")

    users = load_users()
    username = username.strip().lower()
    if "username" in users.columns:
        existing = users["username"].astype(str).str.lower()
        if username in existing.values:
            raise ValueError("Энэ нэвтрэх нэр бүртгэлтэй байна.")

    password_hash, salt = make_password_hash(password)
    numeric_ids = pd.to_numeric(users.get("student_id"), errors="coerce").dropna()
    next_id = int(numeric_ids.max()) + 1 if len(numeric_ids) else 1
    row = {
        "user_id": f"p{next_id}",
        "username": username,
        "password_hash": password_hash,
        "salt": salt,
        "role": "psychologist",
        "student_id": "",
        "school": school.strip(),
        "class": classes.strip(),
        "group": groups.strip(),
        "surname": surname.strip(),
        "name": name.strip(),
        "email": email.strip().lower(),
        "status": "active",
    }
    users = pd.concat([users, pd.DataFrame([row])], ignore_index=True)
    DATA.mkdir(parents=True, exist_ok=True)
    users.to_csv(DATA / "users.csv", index=False, encoding="utf-8")
    return row


def register_teacher(
    username: str,
    password: str,
    surname: str,
    name: str,
    email: str,
    school: str,
) -> dict:
    values = (username, password, surname, name, email, school)
    if any(not str(value).strip() for value in values):
        raise ValueError("Шаардлагатай бүх талбарыг бөглөнө үү.")
    if len(password) < 8:
        raise ValueError("Нууц үг хамгийн багадаа 8 тэмдэгттэй байх шаардлагатай.")
    if "@" not in email or "." not in email:
        raise ValueError("И-мэйл хаягаа шалгана уу.")

    users = load_users()
    username = username.strip().lower()
    if "username" in users.columns:
        existing = users["username"].astype(str).str.lower()
        if username in existing.values:
            raise ValueError("Энэ нэвтрэх нэр бүртгэлтэй байна.")

    teacher_ids = pd.Series(dtype="float64")
    if "user_id" in users.columns and "role" in users.columns:
        existing_ids = users.loc[
            users["role"].fillna("").astype(str) == "teacher", "user_id"
        ].astype(str)
        teacher_ids = pd.to_numeric(
            existing_ids.str.extract(r"(\d+)$", expand=False),
            errors="coerce",
        ).dropna()
    next_id = int(teacher_ids.max()) + 1 if not teacher_ids.empty else 1
    password_hash, salt = make_password_hash(password)
    row = {
        "user_id": f"t{next_id}",
        "username": username,
        "password_hash": password_hash,
        "salt": salt,
        "role": "teacher",
        "student_id": "",
        "school": school.strip(),
        "class": "",
        "group": "",
        "surname": surname.strip(),
        "name": name.strip(),
        "email": email.strip().lower(),
        "status": "active",
    }
    users = pd.concat([users, pd.DataFrame([row])], ignore_index=True)
    DATA.mkdir(parents=True, exist_ok=True)
    users.to_csv(DATA / "users.csv", index=False, encoding="utf-8")
    return row


def update_teacher(
    user_id: str,
    school: str,
    surname: str,
    name: str,
    email: str,
    status: str,
    password: str = "",
) -> None:
    if not all(value.strip() for value in (school, surname, name, email)):
        raise ValueError("Шаардлагатай бүх талбарыг бөглөнө үү.")
    if "@" not in email or "." not in email:
        raise ValueError("И-мэйл хаягаа шалгана уу.")
    if status not in {"active", "inactive"}:
        raise ValueError("Бүртгэлийн төлөв хүчингүй байна.")
    if password and len(password) < 8:
        raise ValueError("Нууц үг хамгийн багадаа 8 тэмдэгттэй байх шаардлагатай.")

    users = load_users()
    if not {"user_id", "role", "school"}.issubset(users.columns):
        raise ValueError("Багшийн бүртгэл олдсонгүй.")
    matches = (
        users["user_id"].astype(str).eq(user_id.strip())
        & users["role"].fillna("").astype(str).eq("teacher")
        & users["school"].fillna("").astype(str).str.strip().eq(school.strip())
    )
    if not matches.any():
        raise ValueError("Багшийн бүртгэл олдсонгүй.")

    users.loc[matches, "surname"] = surname.strip()
    users.loc[matches, "name"] = name.strip()
    users.loc[matches, "email"] = email.strip().lower()
    users.loc[matches, "status"] = status
    if password:
        password_hash, salt = make_password_hash(password)
        users.loc[matches, "password_hash"] = password_hash
        users.loc[matches, "salt"] = salt
    users.to_csv(DATA / "users.csv", index=False, encoding="utf-8")


def update_psychologist(
    username: str,
    school: str,
    classes: str,
    groups: str,
    status: str,
    password: str = "",
) -> None:
    users = load_users()
    matches = users["username"].astype(str).str.lower() == username.strip().lower()
    if not matches.any():
        raise ValueError("Сэтгэл зүйч олдсонгүй.")
    users.loc[matches, "school"] = school.strip()
    users.loc[matches, "class"] = classes.strip()
    users.loc[matches, "group"] = groups.strip()
    users.loc[matches, "status"] = status
    if password:
        if len(password) < 8:
            raise ValueError("Нууц үг хамгийн багадаа 8 тэмдэгттэй байх шаардлагатай.")
        password_hash, salt = make_password_hash(password)
        users.loc[matches, "password_hash"] = password_hash
        users.loc[matches, "salt"] = salt
    users.to_csv(DATA / "users.csv", index=False, encoding="utf-8")


def delete_psychologist(username: str) -> None:
    users = load_users()
    matches = users["username"].astype(str).str.lower() == username.strip().lower()
    if not matches.any():
        raise ValueError("Сэтгэл зүйч олдсонгүй.")
    target = users[matches].iloc[0]
    if str(target.get("role", "")) != "psychologist":
        raise ValueError("Зөвхөн сэтгэл зүйчийн бүртгэлийг устгах боломжтой.")
    users = users[~matches]
    users.to_csv(DATA / "users.csv", index=False, encoding="utf-8")


def register_student(
    school: str,
    class_name: str,
    group_name: str,
    surname: str,
    name: str,
    email: str,
    password: str,
) -> dict:
    values = (school, class_name, group_name, surname, name, email, password)
    if any(not str(value).strip() for value in values):
        raise ValueError("Бүх талбарыг бөглөөрэй.")
    if "@" not in email or "." not in email:
        raise ValueError("И-мэйл хаягаа шалгаарай.")
    if len(password) < 8:
        raise ValueError("Нууц үгээ дор хаяж 8 тэмдэгттэй болгоорой.")

    users = load_users()
    normalized_email = email.strip().lower()
    if "username" in users.columns:
        existing = users["username"].astype(str).str.lower()
        if normalized_email in existing.values:
            raise ValueError("Энэ и-мэйл хаяг аль хэдийн бүртгэлтэй байна. Өөр хаяг оруулж үзээрэй.")

    password_hash, salt = make_password_hash(password)
    if "student_id" in users.columns:
        numeric_ids = pd.to_numeric(users["student_id"], errors="coerce").dropna()
        next_student_id = int(numeric_ids.max()) + 1 if len(numeric_ids) else 1
    else:
        next_student_id = 1

    user_row = {
        "user_id": f"u{next_student_id}",
        "username": normalized_email,
        "password_hash": password_hash,
        "salt": salt,
        "role": "student",
        "student_id": next_student_id,
        "school": school.strip(),
        "class": class_name.strip(),
        "group": group_name.strip(),
        "surname": surname.strip(),
        "name": name.strip(),
        "email": normalized_email,
    }
    users = pd.concat([users, pd.DataFrame([user_row])], ignore_index=True)
    DATA.joinpath("users.csv").parent.mkdir(parents=True, exist_ok=True)
    users.to_csv(DATA / "users.csv", index=False, encoding="utf-8")

    students_file = DATA / "students.csv"
    if students_file.exists():
        students = pd.read_csv(students_file, encoding="utf-8")
    else:
        students = pd.DataFrame(columns=[
            "student_id", "name", "grade", "school", "class", "group", "date", "mood"
        ])
    first_date = pd.Timestamp.today().normalize()
    student_row = {
        "student_id": next_student_id,
        "name": f"{surname.strip()} {name.strip()}",
        "grade": class_name.strip(),
        "school": school.strip(),
        "class": class_name.strip(),
        "group": group_name.strip(),
        "date": first_date.strftime("%Y-%m-%d"),
        "mood": 3,
    }
    students = pd.concat([students, pd.DataFrame([student_row])], ignore_index=True)
    students = students.drop_duplicates(["student_id", "date"], keep="last")
    students.to_csv(students_file, index=False, encoding="utf-8")
    return user_row
