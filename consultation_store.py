import csv
import re
import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any


APPOINTMENT_TOPICS = (
    "Хичээлийн стресс",
    "Найз нөхөд",
    "Гэр бүл",
    "Өөрийгөө ойлгох",
    "Бусад",
    "Хэлмээргүй байна",
)
ACTIVE_STATUSES = ("Хүлээгдэж буй", "Баталгаажсан", "Өөр цаг санал болгосон")
WEEKDAYS = ("Даваа", "Мягмар", "Лхагва", "Пүрэв", "Баасан", "Бямба", "Ням")
MEETING_MINUTES = 60
MONGOLIA_TIMEZONE = timezone(timedelta(hours=8))


def local_now() -> datetime:
    return datetime.now(MONGOLIA_TIMEZONE).replace(tzinfo=None)


def _parse_datetime(value: str | datetime) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    else:
        parsed = datetime.fromisoformat(str(value).strip().replace(" ", "T"))
    if parsed.tzinfo is not None:
        raise ValueError("Огноо, цагийн бүсийг шалгаад дахин сонгоно уу.")
    return parsed.replace(second=0, microsecond=0)


def _as_iso(value: str | datetime) -> str:
    return _parse_datetime(value).isoformat(timespec="minutes")


class ConsultationStore:
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.db_path = self.data_dir / "consultations.sqlite3"

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 30000")
        return connection

    def _initialize(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        connection = self._connect()
        try:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS appointments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    student_id INTEGER NOT NULL,
                    owner_role TEXT NOT NULL DEFAULT 'student',
                    owner_id TEXT NOT NULL DEFAULT '',
                    school TEXT NOT NULL,
                    scheduled_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    topic TEXT NOT NULL DEFAULT 'Хэлмээргүй байна',
                    note TEXT NOT NULL DEFAULT '',
                    urgent INTEGER NOT NULL DEFAULT 0,
                    proposed_at TEXT NOT NULL DEFAULT '',
                    cancel_reason TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS appointments_student
                    ON appointments(student_id, scheduled_at);
                CREATE INDEX IF NOT EXISTS appointments_school
                    ON appointments(school, scheduled_at);
                CREATE TRIGGER IF NOT EXISTS appointments_no_overlap_insert
                BEFORE INSERT ON appointments
                WHEN NEW.status IN ('Хүлээгдэж буй', 'Баталгаажсан', 'Өөр цаг санал болгосон')
                BEGIN
                    SELECT CASE WHEN EXISTS(
                        SELECT 1 FROM appointments
                        WHERE school = NEW.school
                          AND status IN ('Хүлээгдэж буй', 'Баталгаажсан', 'Өөр цаг санал болгосон')
                          AND julianday(scheduled_at) < julianday(NEW.scheduled_at, '+60 minutes')
                          AND julianday(scheduled_at, '+60 minutes') > julianday(NEW.scheduled_at)
                    ) THEN RAISE(ABORT, 'appointment time overlap') END;
                END;
                CREATE TRIGGER IF NOT EXISTS appointments_no_overlap_update
                BEFORE UPDATE OF school, scheduled_at, status ON appointments
                WHEN NEW.status IN ('Хүлээгдэж буй', 'Баталгаажсан', 'Өөр цаг санал болгосон')
                BEGIN
                    SELECT CASE WHEN EXISTS(
                        SELECT 1 FROM appointments
                        WHERE id != NEW.id
                          AND school = NEW.school
                          AND status IN ('Хүлээгдэж буй', 'Баталгаажсан', 'Өөр цаг санал болгосон')
                          AND julianday(scheduled_at) < julianday(NEW.scheduled_at, '+60 minutes')
                          AND julianday(scheduled_at, '+60 minutes') > julianday(NEW.scheduled_at)
                    ) THEN RAISE(ABORT, 'appointment time overlap') END;
                END;
                CREATE TABLE IF NOT EXISTS appointment_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    appointment_id INTEGER NOT NULL,
                    actor_role TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    old_scheduled_at TEXT NOT NULL DEFAULT '',
                    new_scheduled_at TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL,
                    reason TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(appointment_id) REFERENCES appointments(id)
                );
                CREATE TABLE IF NOT EXISTS notifications (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    recipient_role TEXT NOT NULL,
                    recipient_id TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    read_at TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS notifications_recipient
                    ON notifications(recipient_role, recipient_id, read_at, id);
                CREATE TABLE IF NOT EXISTS working_hours (
                    school TEXT NOT NULL,
                    weekday INTEGER NOT NULL,
                    start_time TEXT NOT NULL,
                    end_time TEXT NOT NULL,
                    PRIMARY KEY(school, weekday)
                );
                CREATE TABLE IF NOT EXISTS busy_blocks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    school TEXT NOT NULL,
                    start_at TEXT NOT NULL,
                    end_at TEXT NOT NULL,
                    label TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS emergency_contacts (
                    student_id INTEGER PRIMARY KEY,
                    school TEXT NOT NULL,
                    name TEXT NOT NULL,
                    phone TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS store_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            appointment_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(appointments)").fetchall()
            }
            if "owner_role" not in appointment_columns:
                connection.execute(
                    "ALTER TABLE appointments ADD COLUMN owner_role TEXT NOT NULL DEFAULT 'student'"
                )
            if "owner_id" not in appointment_columns:
                connection.execute(
                    "ALTER TABLE appointments ADD COLUMN owner_id TEXT NOT NULL DEFAULT ''"
                )
            connection.execute("BEGIN IMMEDIATE")
            imported = connection.execute(
                "SELECT value FROM store_meta WHERE key = 'legacy_csv_imported'"
            ).fetchone()
            if imported is None:
                self._import_legacy_csv(connection)
                connection.execute(
                    "INSERT INTO store_meta(key, value) VALUES('legacy_csv_imported', '1')"
                )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def create_teacher_appointment(
        self,
        teacher_id: str,
        school: str,
        scheduled_at: str,
        topic: str = "Багшийн зөвлөгөө",
        note: str = "",
        validate_availability: bool = True,
    ) -> dict[str, Any]:
        if topic not in {*APPOINTMENT_TOPICS, "Багшийн зөвлөгөө"}:
            raise ValueError("Сэдвээ сонгоно уу.")
        return self.create_appointment(
            0,
            school,
            scheduled_at,
            topic,
            note,
            urgent=False,
            validate_availability=validate_availability,
            actor_role="teacher",
            actor_id=teacher_id,
            owner_role="teacher",
            owner_id=teacher_id,
        )

    def _student_schools(self) -> dict[int, str]:
        path = self.data_dir / "students.csv"
        schools: dict[int, str] = {}
        if not path.exists():
            return schools
        with path.open(encoding="utf-8-sig", newline="") as file:
            for row in csv.DictReader(file):
                try:
                    student_id = int(float(row.get("student_id", "")))
                except (TypeError, ValueError):
                    continue
                schools[student_id] = str(row.get("school", "") or "").strip()
        return schools

    def _import_legacy_csv(self, connection: sqlite3.Connection) -> None:
        path = self.data_dir / "appointments.csv"
        if not path.exists():
            return
        schools = self._student_schools()
        imported_ids: set[int] = set()
        now = local_now().isoformat(timespec="seconds")
        legacy_statuses = {
            "Хүсэлт": "Хүлээгдэж буй",
            "Хүлээгдэж буй": "Хүлээгдэж буй",
            "Батлагдсан": "Баталгаажсан",
            "Баталгаажсан": "Баталгаажсан",
            "Өөр цаг санал болгосон": "Өөр цаг санал болгосон",
            "Өөрчилсөн": "Баталгаажсан",
            "Цуцлагдсан": "Цуцлагдсан",
            "Дууссан": "Дууссан",
        }
        with path.open(encoding="utf-8-sig", newline="") as file:
            for row in csv.DictReader(file):
                try:
                    student_id = int(float(row.get("student_id", "")))
                    scheduled_at = _as_iso(row.get("scheduled_at", ""))
                except (TypeError, ValueError):
                    continue
                status = legacy_statuses.get(str(row.get("status", "")).strip(), "Хүлээгдэж буй")
                school = schools.get(student_id, "")
                note = str(row.get("note", "") or "")
                cancel_reason = ""
                if status in ACTIVE_STATUSES and self._has_appointment_overlap(
                    connection, school, scheduled_at
                ):
                    status = "Цуцлагдсан"
                    cancel_reason = "Хуучин мэдээлэлд нэг цаг давхар бүртгэгдсэн тул энэ хүсэлтийг хүчингүй болголоо."
                try:
                    legacy_id = int(float(row.get("id", "")))
                except (TypeError, ValueError):
                    legacy_id = 0
                if legacy_id <= 0 or legacy_id in imported_ids:
                    legacy_id = None
                values = (
                    student_id,
                    school,
                    scheduled_at,
                    status,
                    "Хэлмээргүй байна",
                    note,
                    0,
                    "",
                    cancel_reason,
                    now,
                    now,
                )
                if legacy_id is None:
                    cursor = connection.execute(
                        """
                        INSERT INTO appointments(
                            student_id, school, scheduled_at, status, topic, note, urgent,
                            proposed_at, cancel_reason, created_at, updated_at
                        ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        values,
                    )
                    imported_ids.add(int(cursor.lastrowid))
                else:
                    connection.execute(
                        """
                        INSERT INTO appointments(
                            id, student_id, school, scheduled_at, status, topic, note, urgent,
                            proposed_at, cancel_reason, created_at, updated_at
                        ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (legacy_id, *values),
                    )
                    imported_ids.add(legacy_id)

    @staticmethod
    def _has_appointment_overlap(
        connection: sqlite3.Connection,
        school: str,
        start_at: str,
        exclude_id: int | None = None,
    ) -> bool:
        exclusion = ""
        if exclude_id is not None:
            exclusion = " AND id != ?"
        row = connection.execute(
            f"""
            SELECT 1 FROM appointments
            WHERE school = ?
              AND status IN ('Хүлээгдэж буй', 'Баталгаажсан', 'Өөр цаг санал болгосон')
              AND julianday(scheduled_at) < julianday(?, '+{MEETING_MINUTES} minutes')
              AND julianday(scheduled_at, '+{MEETING_MINUTES} minutes') > julianday(?)
              {exclusion}
            LIMIT 1
            """,
            [school, start_at, start_at] + ([exclude_id] if exclude_id is not None else []),
        ).fetchone()
        return row is not None

    @staticmethod
    def _has_appointment_conflict_range(
        connection: sqlite3.Connection,
        school: str,
        start_at: str,
        end_at: str,
    ) -> bool:
        return connection.execute(
            """
            SELECT 1 FROM appointments
            WHERE school = ?
              AND status IN ('Хүлээгдэж буй', 'Баталгаажсан', 'Өөр цаг санал болгосон')
              AND julianday(scheduled_at) < julianday(?)
              AND julianday(scheduled_at, '+60 minutes') > julianday(?)
            LIMIT 1
            """,
            (school, end_at, start_at),
        ).fetchone() is not None

    @staticmethod
    def _has_busy_overlap(
        connection: sqlite3.Connection,
        school: str,
        start_at: str,
        end_at: str,
    ) -> bool:
        return connection.execute(
            """
            SELECT 1 FROM busy_blocks
            WHERE school = ?
              AND julianday(start_at) < julianday(?)
              AND julianday(end_at) > julianday(?)
            LIMIT 1
            """,
            (school, end_at, start_at),
        ).fetchone() is not None

    @staticmethod
    def _working_hours_for_day(
        connection: sqlite3.Connection,
        school: str,
        weekday: int,
    ) -> sqlite3.Row | None:
        return connection.execute(
            "SELECT start_time, end_time FROM working_hours WHERE school = ? AND weekday = ?",
            (school, weekday),
        ).fetchone()

    def _slot_is_available(
        self,
        connection: sqlite3.Connection,
        school: str,
        start_at: str,
        exclude_id: int | None = None,
    ) -> bool:
        starts = _parse_datetime(start_at)
        ends = starts + timedelta(minutes=MEETING_MINUTES)
        hours = self._working_hours_for_day(connection, school, starts.weekday())
        if hours is None:
            return False
        work_start = time.fromisoformat(hours["start_time"])
        work_end = time.fromisoformat(hours["end_time"])
        if starts.time() < work_start or ends.time() > work_end:
            return False
        if self._has_appointment_overlap(connection, school, start_at, exclude_id):
            return False
        return not self._has_busy_overlap(
            connection,
            school,
            start_at,
            ends.isoformat(timespec="minutes"),
        )

    @staticmethod
    def _record_event(
        connection: sqlite3.Connection,
        appointment: sqlite3.Row,
        actor_role: str,
        actor_id: str,
        action: str,
        old_scheduled_at: str,
        new_scheduled_at: str,
        status: str,
        reason: str = "",
    ) -> None:
        connection.execute(
            """
            INSERT INTO appointment_events(
                appointment_id, actor_role, actor_id, action, old_scheduled_at,
                new_scheduled_at, status, reason, created_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                appointment["id"],
                actor_role,
                actor_id,
                action,
                old_scheduled_at,
                new_scheduled_at,
                status,
                reason,
                local_now().isoformat(timespec="seconds"),
            ),
        )

    @staticmethod
    def _notify(
        connection: sqlite3.Connection,
        recipient_role: str,
        recipient_id: str,
        message: str,
    ) -> None:
        connection.execute(
            """
            INSERT INTO notifications(recipient_role, recipient_id, message, created_at)
            VALUES(?, ?, ?, ?)
            """,
            (
                recipient_role,
                recipient_id,
                message,
                local_now().isoformat(timespec="seconds"),
            ),
        )

    @staticmethod
    def _appointment_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
        return dict(row) if row is not None else None

    def get_student_school(self, student_id: int) -> str:
        schools = self._student_schools()
        school = schools.get(int(student_id), "")
        if not school:
            raise ValueError("Сурагчийн сургуулийн мэдээлэл олдсонгүй.")
        return school

    def list_teacher_appointments(self, teacher_id: str, school: str) -> list[dict[str, Any]]:
        self._initialize()
        connection = self._connect()
        try:
            rows = connection.execute(
                """
                SELECT * FROM appointments
                WHERE owner_role = 'teacher' AND owner_id = ? AND school = ?
                ORDER BY scheduled_at DESC
                """,
                (teacher_id, school),
            ).fetchall()
            return [self._appointment_dict(row) or {} for row in rows]
        finally:
            connection.close()

    def create_appointment(
        self,
        student_id: int,
        school: str,
        scheduled_at: str,
        topic: str = "Хэлмээргүй байна",
        note: str = "",
        urgent: bool = False,
        validate_availability: bool = True,
        actor_role: str = "student",
        actor_id: str = "",
        owner_role: str = "",
        owner_id: str = "",
    ) -> dict[str, Any]:
        self._initialize()
        school = school.strip()
        if not school:
            raise ValueError("Сургуулийн мэдээлэл олдсонгүй.")
        if topic not in APPOINTMENT_TOPICS and owner_role not in ("teacher",):
            raise ValueError("Сэдвээ жагсаалтаас сонгоно уу.")
        note = note.strip()
        if len(note) > 1000:
            raise ValueError("Тайлбар 1000 тэмдэгтээс хэтрэхгүй байна.")
        starts_at = _as_iso(scheduled_at)
        starts = _parse_datetime(starts_at)
        if _parse_datetime(starts_at) <= local_now():
            raise ValueError("Ирээдүйн сул цаг сонгоно уу.")
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            if self._has_appointment_overlap(connection, school, starts_at):
                raise ValueError("Энэ цаг аль хэдийн дүүрсэн байна. Өөр цаг сонгоно уу.")
            if self._has_busy_overlap(
                connection,
                school,
                starts_at,
                (starts + timedelta(minutes=MEETING_MINUTES)).isoformat(timespec="minutes"),
            ):
                raise ValueError("Энэ цаг завгүй байна. Өөр цаг сонгоно уу.")
            if validate_availability and not self._slot_is_available(
                connection, school, starts_at
            ):
                raise ValueError("Энэ цаг сул биш байна. Календараас өөр цаг сонгоно уу.")
            now = local_now().isoformat(timespec="seconds")
            cursor = connection.execute(
                """
                INSERT INTO appointments(
                    student_id, school, scheduled_at, status, topic, note, urgent,
                    owner_role, owner_id, created_at, updated_at
                ) VALUES(?, ?, ?, 'Хүлээгдэж буй', ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(student_id),
                    school,
                    starts_at,
                    topic,
                    note,
                    int(urgent),
                    owner_role or actor_role,
                    owner_id or actor_id,
                    now,
                    now,
                ),
            )
            appointment = connection.execute(
                "SELECT * FROM appointments WHERE id = ?", (cursor.lastrowid,)
            ).fetchone()
            self._record_event(
                connection,
                appointment,
                actor_role,
                actor_id,
                "Хүсэлт илгээсэн",
                "",
                starts_at,
                "Хүлээгдэж буй",
            )
            self._notify(
                connection,
                "psychologist",
                school,
                "Шинэ зөвлөгөөний хүсэлт ирлээ.",
            )
            connection.commit()
            return dict(appointment)
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def appointments_for_student(self, student_id: int) -> list[dict[str, Any]]:
        self._initialize()
        connection = self._connect()
        try:
            rows = connection.execute(
                """
                SELECT * FROM appointments WHERE student_id = ?
                ORDER BY scheduled_at DESC, id DESC
                """,
                (int(student_id),),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            connection.close()

    def appointments_for_school(self, school: str) -> list[dict[str, Any]]:
        self._initialize()
        connection = self._connect()
        try:
            rows = connection.execute(
                """
                SELECT * FROM appointments WHERE school = ?
                ORDER BY scheduled_at, id
                """,
                (school.strip(),),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            connection.close()

    def all_appointments(self) -> list[dict[str, Any]]:
        self._initialize()
        connection = self._connect()
        try:
            rows = connection.execute(
                "SELECT * FROM appointments ORDER BY scheduled_at, id"
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            connection.close()

    def appointment_for_school(self, appointment_id: int, school: str) -> dict[str, Any] | None:
        self._initialize()
        connection = self._connect()
        try:
            row = connection.execute(
                "SELECT * FROM appointments WHERE id = ? AND school = ?",
                (int(appointment_id), school.strip()),
            ).fetchone()
            return self._appointment_dict(row)
        finally:
            connection.close()

    def _student_appointment(
        self,
        connection: sqlite3.Connection,
        appointment_id: int,
        student_id: int,
    ) -> sqlite3.Row | None:
        return connection.execute(
            "SELECT * FROM appointments WHERE id = ? AND student_id = ?",
            (int(appointment_id), int(student_id)),
        ).fetchone()

    def student_change_time(
        self,
        appointment_id: int,
        student_id: int,
        scheduled_at: str,
        actor_id: str,
    ) -> dict[str, Any]:
        self._initialize()
        starts_at = _as_iso(scheduled_at)
        if _parse_datetime(starts_at) <= local_now():
            raise ValueError("Ирээдүйн сул цаг сонгоно уу.")
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            appointment = self._student_appointment(connection, appointment_id, student_id)
            if appointment is None:
                raise LookupError("Захиалга олдсонгүй.")
            if appointment["status"] not in ACTIVE_STATUSES:
                raise ValueError("Энэ захиалгын цагийг өөрчлөх боломжгүй байна.")
            if not self._slot_is_available(
                connection, appointment["school"], starts_at, appointment_id
            ):
                raise ValueError("Энэ цаг сул биш байна. Календараас өөр цаг сонгоно уу.")
            old_at = appointment["scheduled_at"]
            now = local_now().isoformat(timespec="seconds")
            connection.execute(
                """
                UPDATE appointments
                SET scheduled_at = ?, status = 'Хүлээгдэж буй', proposed_at = '',
                    cancel_reason = '', updated_at = ?
                WHERE id = ?
                """,
                (starts_at, now, appointment_id),
            )
            updated = connection.execute(
                "SELECT * FROM appointments WHERE id = ?", (appointment_id,)
            ).fetchone()
            self._record_event(
                connection,
                updated,
                "student",
                actor_id,
                "Цаг өөрчилсөн",
                old_at,
                starts_at,
                "Хүлээгдэж буй",
            )
            self._notify(
                connection,
                "psychologist",
                appointment["school"],
                "Сурагч зөвлөгөөний цагаа өөрчиллөө.",
            )
            connection.commit()
            return dict(updated)
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def student_cancel(
        self,
        appointment_id: int,
        student_id: int,
        actor_id: str,
    ) -> None:
        self._initialize()
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            appointment = self._student_appointment(connection, appointment_id, student_id)
            if appointment is None:
                raise LookupError("Захиалга олдсонгүй.")
            if appointment["status"] not in ACTIVE_STATUSES:
                raise ValueError("Энэ захиалгыг цуцлах боломжгүй байна.")
            now = local_now().isoformat(timespec="seconds")
            connection.execute(
                """
                UPDATE appointments
                SET status = 'Цуцлагдсан', proposed_at = '', updated_at = ?
                WHERE id = ?
                """,
                (now, appointment_id),
            )
            self._record_event(
                connection,
                appointment,
                "student",
                actor_id,
                "Сурагч цуцалсан",
                appointment["scheduled_at"],
                "",
                "Цуцлагдсан",
            )
            self._notify(
                connection,
                "psychologist",
                appointment["school"],
                "Сурагч зөвлөгөөний хүсэлтээ цуцаллаа.",
            )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def student_accept_proposal(
        self,
        appointment_id: int,
        student_id: int,
        actor_id: str,
    ) -> None:
        self._initialize()
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            appointment = self._student_appointment(connection, appointment_id, student_id)
            if appointment is None:
                raise LookupError("Захиалга олдсонгүй.")
            if appointment["status"] != "Өөр цаг санал болгосон":
                raise ValueError("Зөвшөөрөх санал болгосон цаг алга байна.")
            if _parse_datetime(appointment["scheduled_at"]) <= local_now():
                raise ValueError("Санал болгосон цаг өнгөрсөн байна. Сэтгэл зүйчээс шинэ цаг хүсээрэй.")
            now = local_now().isoformat(timespec="seconds")
            connection.execute(
                """
                UPDATE appointments
                SET status = 'Баталгаажсан', proposed_at = '', updated_at = ?
                WHERE id = ?
                """,
                (now, appointment_id),
            )
            self._record_event(
                connection,
                appointment,
                "student",
                actor_id,
                "Санал болгосон цагийг зөвшөөрсөн",
                appointment["scheduled_at"],
                appointment["scheduled_at"],
                "Баталгаажсан",
            )
            self._notify(
                connection,
                "psychologist",
                appointment["school"],
                "Сурагч санал болгосон цагийг зөвшөөрлөө.",
            )
            self._notify(
                connection,
                "student",
                str(student_id),
                "Зөвлөгөөний цаг баталгаажлаа.",
            )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def psychologist_confirm(
        self,
        appointment_id: int,
        school: str,
        actor_id: str,
    ) -> None:
        self._psychologist_update(
            appointment_id,
            school,
            actor_id,
            "confirm",
        )

    def psychologist_reject(
        self,
        appointment_id: int,
        school: str,
        actor_id: str,
        reason: str,
    ) -> None:
        reason = reason.strip()
        if not reason:
            raise ValueError("Татгалзах шалтгаанаа бичнэ үү.")
        if len(reason) > 500:
            raise ValueError("Шалтгаан 500 тэмдэгтээс хэтрэхгүй байна.")
        self._psychologist_update(
            appointment_id,
            school,
            actor_id,
            "reject",
            reason=reason,
        )

    def psychologist_propose(
        self,
        appointment_id: int,
        school: str,
        actor_id: str,
        proposed_at: str,
    ) -> None:
        self._psychologist_update(
            appointment_id,
            school,
            actor_id,
            "propose",
            proposed_at=_as_iso(proposed_at),
        )

    def _psychologist_update(
        self,
        appointment_id: int,
        school: str,
        actor_id: str,
        action: str,
        reason: str = "",
        proposed_at: str = "",
    ) -> None:
        self._initialize()
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            appointment = connection.execute(
                "SELECT * FROM appointments WHERE id = ? AND school = ?",
                (int(appointment_id), school.strip()),
            ).fetchone()
            if appointment is None:
                raise LookupError("Захиалга олдсонгүй.")
            if appointment["status"] not in ACTIVE_STATUSES:
                raise ValueError("Энэ хүсэлтийг өөрчлөх боломжгүй байна.")
            old_at = appointment["scheduled_at"]
            now = local_now().isoformat(timespec="seconds")
            if action == "confirm":
                if appointment["status"] != "Хүлээгдэж буй":
                    raise ValueError("Зөвхөн хүлээгдэж буй хүсэлтийг баталгаажуулна.")
                if _parse_datetime(old_at) <= local_now():
                    raise ValueError("Өнгөрсөн цагийг баталгаажуулах боломжгүй. Сурагчтай шинэ цаг тохироорой.")
                status = "Баталгаажсан"
                new_at = old_at
                connection.execute(
                    """
                    UPDATE appointments SET status = ?, proposed_at = '', updated_at = ?
                    WHERE id = ?
                    """,
                    (status, now, appointment_id),
                )
                message = "Сэтгэл зүйч зөвлөгөөний цагийг баталгаажууллаа."
                event = "Цаг баталгаажуулсан"
            elif action == "reject":
                status = "Цуцлагдсан"
                new_at = ""
                connection.execute(
                    """
                    UPDATE appointments
                    SET status = ?, proposed_at = '', cancel_reason = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (status, reason, now, appointment_id),
                )
                message = "Сэтгэл зүйч таны хүсэлтийн талаар шинэчилсэн мэдээлэл илгээлээ."
                event = "Хүсэлтээс татгалзсан"
            elif action == "propose":
                if not proposed_at or _parse_datetime(proposed_at) <= local_now():
                    raise ValueError("Ирээдүйн цаг сонгоно уу.")
                if not self._slot_is_available(
                    connection, appointment["school"], proposed_at, appointment_id
                ):
                    raise ValueError("Санал болгох цаг сул биш байна.")
                status = "Өөр цаг санал болгосон"
                new_at = proposed_at
                connection.execute(
                    """
                    UPDATE appointments
                    SET scheduled_at = ?, proposed_at = ?, status = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (new_at, new_at, status, now, appointment_id),
                )
                message = "Сэтгэл зүйч танд өөр цаг санал болголоо."
                event = "Өөр цаг санал болгосон"
            else:
                raise ValueError("Хүсэлтийн үйлдлийг шалгана уу.")
            updated = connection.execute(
                "SELECT * FROM appointments WHERE id = ?", (appointment_id,)
            ).fetchone()
            self._record_event(
                connection,
                updated,
                "psychologist",
                actor_id,
                event,
                old_at,
                new_at,
                status,
                reason,
            )
            self._notify(connection, "student", str(appointment["student_id"]), message)
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def save_working_hours(
        self,
        school: str,
        hours: dict[int, tuple[str, str] | None],
    ) -> None:
        self._initialize()
        normalized: dict[int, tuple[str, str] | None] = {}
        for weekday in range(7):
            value = hours.get(weekday)
            if value is None or value == ("", ""):
                normalized[weekday] = None
                continue
            start, end = value
            try:
                start_time = time.fromisoformat(start).replace(second=0, microsecond=0)
                end_time = time.fromisoformat(end).replace(second=0, microsecond=0)
            except ValueError as exc:
                raise ValueError("Ажиллах цагийг шалгаад дахин оруулна уу.") from exc
            if start_time >= end_time:
                raise ValueError("Өдөр бүрийн эхлэх цаг дуусах цагаас өмнө байна.")
            if (
                datetime.combine(local_now().date(), end_time)
                - datetime.combine(local_now().date(), start_time)
            ).total_seconds() < MEETING_MINUTES * 60:
                raise ValueError("Ажиллах хугацаа дор хаяж 60 минут байна.")
            normalized[weekday] = (
                start_time.isoformat(timespec="minutes"),
                end_time.isoformat(timespec="minutes"),
            )
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            active = connection.execute(
                """
                SELECT scheduled_at FROM appointments
                WHERE school = ?
                  AND status IN ('Хүлээгдэж буй', 'Баталгаажсан', 'Өөр цаг санал болгосон')
                """,
                (school.strip(),),
            ).fetchall()
            for row in active:
                starts = _parse_datetime(row["scheduled_at"])
                interval = normalized.get(starts.weekday())
                if interval is None:
                    raise ValueError("Идэвхтэй захиалгатай өдрийн ажлын цагийг хааж болохгүй.")
                ends = starts + timedelta(minutes=MEETING_MINUTES)
                if starts.time() < time.fromisoformat(interval[0]) or ends.time() > time.fromisoformat(interval[1]):
                    raise ValueError("Шинэ хуваарь идэвхтэй захиалгатай давхцаж байна.")
            connection.execute("DELETE FROM working_hours WHERE school = ?", (school.strip(),))
            for weekday, interval in normalized.items():
                if interval is not None:
                    connection.execute(
                        """
                        INSERT INTO working_hours(school, weekday, start_time, end_time)
                        VALUES(?, ?, ?, ?)
                        """,
                        (school.strip(), weekday, interval[0], interval[1]),
                    )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def working_hours(self, school: str) -> list[dict[str, Any]]:
        self._initialize()
        connection = self._connect()
        try:
            rows = connection.execute(
                "SELECT weekday, start_time, end_time FROM working_hours WHERE school = ?",
                (school.strip(),),
            ).fetchall()
            saved = {int(row["weekday"]): dict(row) for row in rows}
            return [
                {
                    "weekday": weekday,
                    "day": WEEKDAYS[weekday],
                    "start_time": saved.get(weekday, {}).get("start_time", ""),
                    "end_time": saved.get(weekday, {}).get("end_time", ""),
                }
                for weekday in range(7)
            ]
        finally:
            connection.close()

    def add_busy_block(
        self,
        school: str,
        start_at: str,
        end_at: str,
        label: str = "",
    ) -> None:
        self._initialize()
        starts_at = _as_iso(start_at)
        ends_at = _as_iso(end_at)
        starts = _parse_datetime(starts_at)
        ends = _parse_datetime(ends_at)
        if starts <= local_now() or ends <= starts:
            raise ValueError("Ирээдүйн эхлэх, дуусах цагийг зөв сонгоно уу.")
        if len(label.strip()) > 100:
            raise ValueError("Тайлбар 100 тэмдэгтээс хэтрэхгүй байна.")
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            if self._has_appointment_conflict_range(
                connection, school.strip(), starts_at, ends_at
            ):
                raise ValueError("Энэ завгүй цаг идэвхтэй захиалгатай давхцаж байна.")
            if self._has_busy_overlap(connection, school.strip(), starts_at, ends_at):
                raise ValueError("Энэ завгүй цаг өөр завгүй цагтай давхцаж байна.")
            connection.execute(
                """
                INSERT INTO busy_blocks(school, start_at, end_at, label, created_at)
                VALUES(?, ?, ?, ?, ?)
                """,
                (
                    school.strip(),
                    starts_at,
                    ends_at,
                    label.strip(),
                    local_now().isoformat(timespec="seconds"),
                ),
            )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def busy_blocks(self, school: str, start: date, end: date) -> list[dict[str, Any]]:
        self._initialize()
        connection = self._connect()
        try:
            rows = connection.execute(
                """
                SELECT * FROM busy_blocks
                WHERE school = ? AND start_at < ? AND end_at > ?
                ORDER BY start_at
                """,
                (
                    school.strip(),
                    datetime.combine(end + timedelta(days=1), time.min).isoformat(),
                    datetime.combine(start, time.min).isoformat(),
                ),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            connection.close()

    def delete_busy_block(self, block_id: int, school: str) -> bool:
        self._initialize()
        connection = self._connect()
        try:
            cursor = connection.execute(
                "DELETE FROM busy_blocks WHERE id = ? AND school = ?",
                (int(block_id), school.strip()),
            )
            connection.commit()
            return cursor.rowcount == 1
        finally:
            connection.close()

    def calendar_data(
        self,
        school: str,
        start: date,
        end: date,
        exclude_appointment_id: int | None = None,
    ) -> dict[str, dict[str, Any]]:
        self._initialize()
        connection = self._connect()
        try:
            hours_rows = connection.execute(
                "SELECT weekday, start_time, end_time FROM working_hours WHERE school = ?",
                (school.strip(),),
            ).fetchall()
            hours = {int(row["weekday"]): row for row in hours_rows}
            appointment_filter = ""
            appointment_parameters: list[Any] = [
                school.strip(),
                datetime.combine(start, time.min).isoformat(),
                datetime.combine(end + timedelta(days=1), time.min).isoformat(),
            ]
            if exclude_appointment_id is not None:
                appointment_filter = " AND id != ?"
                appointment_parameters.append(int(exclude_appointment_id))
            appointments = connection.execute(
                """
                SELECT scheduled_at FROM appointments
                WHERE school = ?
                  AND status IN ('Хүлээгдэж буй', 'Баталгаажсан', 'Өөр цаг санал болгосон')
                  AND scheduled_at >= ? AND scheduled_at < ?
                """ + appointment_filter,
                appointment_parameters,
            ).fetchall()
            occupied = [_parse_datetime(row["scheduled_at"]) for row in appointments]
            blocks = connection.execute(
                """
                SELECT start_at, end_at FROM busy_blocks
                WHERE school = ? AND start_at < ? AND end_at > ?
                """,
                (
                    school.strip(),
                    datetime.combine(end + timedelta(days=1), time.min).isoformat(),
                    datetime.combine(start, time.min).isoformat(),
                ),
            ).fetchall()
            busy = [
                (_parse_datetime(row["start_at"]), _parse_datetime(row["end_at"]))
                for row in blocks
            ]
            result: dict[str, dict[str, Any]] = {}
            current = start
            now = local_now()
            while current <= end:
                day_hours = hours.get(current.weekday())
                slots: list[str] = []
                total = 0
                if day_hours is not None:
                    open_time = time.fromisoformat(day_hours["start_time"])
                    close_time = time.fromisoformat(day_hours["end_time"])
                    starts = datetime.combine(current, open_time)
                    closes = datetime.combine(current, close_time)
                    while starts + timedelta(minutes=MEETING_MINUTES) <= closes:
                        total += 1
                        slot_end = starts + timedelta(minutes=MEETING_MINUTES)
                        booked = any(
                            occupied_start < slot_end
                            and occupied_start + timedelta(minutes=MEETING_MINUTES) > starts
                            for occupied_start in occupied
                        )
                        blocked = any(busy_start < slot_end and busy_end > starts for busy_start, busy_end in busy)
                        if starts > now and not booked and not blocked:
                            slots.append(starts.isoformat(timespec="minutes"))
                        starts += timedelta(minutes=MEETING_MINUTES)
                result[current.isoformat()] = {
                    "configured": day_hours is not None,
                    "state": "free" if slots else ("full" if total else "closed"),
                    "free_count": len(slots),
                    "total_count": total,
                    "slots": slots,
                }
                current += timedelta(days=1)
            return result
        finally:
            connection.close()

    def save_emergency_contact(
        self,
        student_id: int,
        school: str,
        name: str,
        phone: str,
    ) -> None:
        self._initialize()
        name = name.strip()
        phone = phone.strip()
        if not name or len(name) > 80:
            raise ValueError("Итгэдэг насанд хүрсэн хүний нэрийг 80 тэмдэгтэд багтаан оруулна уу.")
        if (
            len(phone) > 24
            or re.fullmatch(r"[0-9+()\-\s]{6,24}", phone) is None
            or sum(character.isdigit() for character in phone) < 6
        ):
            raise ValueError("Утасны дугаараа зөв оруулна уу.")
        connection = self._connect()
        try:
            connection.execute(
                """
                INSERT INTO emergency_contacts(student_id, school, name, phone, updated_at)
                VALUES(?, ?, ?, ?, ?)
                ON CONFLICT(student_id) DO UPDATE SET
                    school = excluded.school,
                    name = excluded.name,
                    phone = excluded.phone,
                    updated_at = excluded.updated_at
                """,
                (
                    int(student_id),
                    school.strip(),
                    name,
                    phone,
                    local_now().isoformat(timespec="seconds"),
                ),
            )
            connection.commit()
        finally:
            connection.close()

    def emergency_contact_for_student(
        self,
        student_id: int,
        school: str | None = None,
    ) -> dict[str, Any] | None:
        self._initialize()
        connection = self._connect()
        try:
            if school is None:
                row = connection.execute(
                    "SELECT student_id, name, phone, updated_at FROM emergency_contacts WHERE student_id = ?",
                    (int(student_id),),
                ).fetchone()
            else:
                row = connection.execute(
                    """
                    SELECT student_id, name, phone, updated_at FROM emergency_contacts
                    WHERE student_id = ? AND school = ?
                    """,
                    (int(student_id), school.strip()),
                ).fetchone()
            return self._appointment_dict(row)
        finally:
            connection.close()

    def unread_notifications(self, role: str, recipient_id: str) -> list[dict[str, Any]]:
        self._initialize()
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            rows = connection.execute(
                """
                SELECT id, message, created_at FROM notifications
                WHERE recipient_role = ? AND recipient_id = ? AND read_at = ''
                ORDER BY id DESC LIMIT 20
                """,
                (role, str(recipient_id)),
            ).fetchall()
            if rows:
                ids = [row["id"] for row in rows]
                placeholders = ",".join("?" for _ in ids)
                connection.execute(
                    f"UPDATE notifications SET read_at = ? WHERE id IN ({placeholders})",
                    [local_now().isoformat(timespec="seconds"), *ids],
                )
            connection.commit()
            return [dict(row) for row in rows]
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def appointment_events(self, appointment_id: int) -> list[dict[str, Any]]:
        self._initialize()
        connection = self._connect()
        try:
            rows = connection.execute(
                """
                SELECT * FROM appointment_events
                WHERE appointment_id = ? ORDER BY id
                """,
                (int(appointment_id),),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            connection.close()

    def legacy_update(
        self,
        appointment_id: int,
        status: str,
        scheduled_at: str = "",
    ) -> None:
        self._initialize()
        normalized = {
            "Хүсэлт": "Хүлээгдэж буй",
            "Батлагдсан": "Баталгаажсан",
            "Өөрчилсөн": "Өөр цаг санал болгосон",
            "Дууссан": "Дууссан",
            "Цуцлагдсан": "Цуцлагдсан",
        }.get(status, status)
        allowed = set(ACTIVE_STATUSES) | {"Цуцлагдсан", "Дууссан"}
        if normalized not in allowed:
            raise ValueError("Зөвлөгөөний төлөв буруу байна.")
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            appointment = connection.execute(
                "SELECT * FROM appointments WHERE id = ?", (int(appointment_id),)
            ).fetchone()
            if appointment is None:
                raise LookupError("Захиалга олдсонгүй.")
            new_at = _as_iso(scheduled_at) if scheduled_at else appointment["scheduled_at"]
            if normalized in ACTIVE_STATUSES and self._has_appointment_overlap(
                connection, appointment["school"], new_at, int(appointment_id)
            ):
                raise ValueError("Энэ цагт өөр захиалга байна.")
            now = local_now().isoformat(timespec="seconds")
            connection.execute(
                """
                UPDATE appointments SET scheduled_at = ?, status = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_at, normalized, now, int(appointment_id)),
            )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
