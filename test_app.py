import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
import pandas as pd
import openpyxl

import logic
import auth
import flask_app
from consultation_store import ConsultationStore
from flask_app import app
from feelings import FAMILIES, FEELINGS, feeling_guidance, feelings_of


class MoodMateStageOneTests(unittest.TestCase):
    def setUp(self):
        app.config.update(TESTING=True)
        self.original_data = logic.DATA
        self.original_avatar = logic.AVATAR_FILE
        self.original_sleep = logic.SLEEP_FILE
        self.original_journal = logic.JOURNAL_FILE
        self.original_appointments = logic.APPOINTMENTS_FILE
        self.original_messages = logic.MESSAGES_FILE
        self.original_content = logic.CONTENT_FILE
        self.original_audit = logic.AUDIT_FILE
        self.original_auth_data = auth.DATA
        self.tempdir = tempfile.TemporaryDirectory()
        logic.DATA = Path(self.tempdir.name)
        logic.AVATAR_FILE = logic.DATA / "avatar_customizations.json"
        logic.SLEEP_FILE = logic.DATA / "sleep_logs.csv"
        logic.JOURNAL_FILE = logic.DATA / "student_journals.csv"
        logic.APPOINTMENTS_FILE = logic.DATA / "appointments.csv"
        logic.MESSAGES_FILE = logic.DATA / "messages.csv"
        logic.CONTENT_FILE = logic.DATA / "content.csv"
        logic.AUDIT_FILE = logic.DATA / "security_audit.csv"
        auth.DATA = logic.DATA
        logic.DATA.mkdir(parents=True, exist_ok=True)
        (logic.DATA / "students.csv").write_text(
            "student_id,name,grade,school,class,group,date,mood\n"
            "30,Сурагч 30,7,Сургуулийн №1,7А,A,2026-12-01,3\n",
            encoding="utf-8",
        )
        (logic.DATA / "users.csv").write_text(
            "user_id,username,password_hash,salt,role,student_id,school\n"
            "p1,p1,0,0,psychologist,,Сургуулийн №1\n"
            "s30,s30,0,0,student,30,Сургуулийн №1\n",
            encoding="utf-8",
        )
        self.client = app.test_client()

    def tearDown(self):
        logic.DATA = self.original_data
        logic.AVATAR_FILE = self.original_avatar
        logic.SLEEP_FILE = self.original_sleep
        logic.JOURNAL_FILE = self.original_journal
        logic.APPOINTMENTS_FILE = self.original_appointments
        logic.MESSAGES_FILE = self.original_messages
        logic.CONTENT_FILE = self.original_content
        logic.AUDIT_FILE = self.original_audit
        auth.DATA = self.original_auth_data
        self.tempdir.cleanup()

    def login_student(self):
        with self.client.session_transaction() as session:
            session["user"] = {
                "user_id": "s30",
                "username": "s30",
                "role": "student",
                "student_id": 30,
                "school": "Сургуулийн №1",
            }

    def login_psychologist(self):
        with self.client.session_transaction() as session:
            session["user"] = {
                "user_id": "p1",
                "username": "p1",
                "role": "psychologist",
                "school": "Сургуулийн №1",
            }

    def consultation_slot(self, days_ahead=7, hour=10, minute=0):
        appointment_day = datetime.now().date() + timedelta(days=days_ahead)
        return appointment_day.isoformat() + f"T{hour:02d}:{minute:02d}"

    def configure_consultation_hours(self, school="Сургуулийн №1"):
        ConsultationStore(logic.DATA).save_working_hours(
            school,
            {weekday: ("09:00", "17:00") for weekday in range(7)},
        )

    def test_student_without_avatar_is_sent_to_profile(self):
        self.login_student()
        response = self.client.get("/student", follow_redirects=False)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/profile"))

    def test_student_dashboard_uses_corrected_daily_label(self):
        self.login_student()
        logic.save_avatar_config(
            30,
            "sunny",
            [],
            {"glasses", "cap", "star_charm", "backpack", "phone"},
            {"sunny", "berry", "mint", "sky"},
        )
        response = self.client.get("/student")
        self.assertEqual(response.status_code, 200)
        self.assertIn("ӨНӨӨДРИЙН МЭДРЭМЖ".encode("utf-8"), response.data)
        self.assertNotIn("ӨНӨӨДРИЙН ЗАМ".encode("utf-8"), response.data)

    def test_avatar_save_is_limited_to_one_color_and_one_accessory(self):
        self.login_student()
        profile = self.client.get("/profile")
        self.assertEqual(profile.status_code, 200)
        self.assertIn("Миний Мүүди".encode("utf-8"), profile.data)
        self.assertNotIn("nan".encode("ascii"), profile.data)

        response = self.client.post(
            "/profile",
            data={"color": "mint", "accessory": "glasses"},
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        config = logic.load_avatar_config(30)
        self.assertTrue(config["configured"])
        self.assertEqual(config["color"], "mint")
        self.assertEqual([item["id"] for item in config["items"]], ["glasses"])

    def test_feeling_card_posts_directly_and_saves_checkin(self):
        self.login_student()
        logic.save_avatar_config(
            30,
            "sunny",
            [],
            {"glasses", "cap", "star_charm", "backpack", "phone"},
            {"sunny", "berry", "mint", "sky"},
        )
        response = self.client.post(
            "/student?family=Баяртай",
            data={"feeling": "Талархсан"},
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("Талархсан".encode("utf-8"), response.data)
        checkins = logic.DATA / "checkins.csv"
        self.assertTrue(checkins.exists())

    def test_student_can_render_and_choose_every_feeling(self):
        self.login_student()
        logic.save_avatar_config(
            30,
            "sunny",
            [],
            {"glasses", "cap", "star_charm", "backpack", "phone"},
            {"sunny", "berry", "mint", "sky"},
        )

        for family in FAMILIES:
            page = self.client.get("/student", query_string={"family": family})
            self.assertEqual(page.status_code, 200, family)
            self.assertIn("Амьсгалын дасгал".encode("utf-8"), page.data)

            for feeling in feelings_of(family):
                response = self.client.post(
                    "/student",
                    query_string={"family": family},
                    data={"feeling": feeling},
                )
                self.assertEqual(response.status_code, 200, feeling)
                self.assertIn(feeling.encode("utf-8"), response.data)

    def test_student_family_page_survives_missing_mascot_mapping(self):
        self.login_student()
        logic.save_avatar_config(
            30,
            "sunny",
            [],
            {"glasses", "cap", "star_charm", "backpack", "phone"},
            {"sunny", "berry", "mint", "sky"},
        )

        with patch.dict(flask_app.FEELING_EXPR):
            flask_app.FEELING_EXPR.pop("Санаа зовсон")
            response = self.client.get(
                "/student",
                query_string={"family": "Айсан"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn("Санаа зовсон".encode("utf-8"), response.data)

    def test_journal_uses_icon_tools_without_stickers(self):
        self.login_student()
        logic.save_avatar_config(
            30,
            "sunny",
            [],
            {"glasses", "cap", "star_charm", "backpack", "phone"},
            {"sunny", "berry", "mint", "sky"},
        )
        page = self.client.get("/journal")
        self.assertEqual(page.status_code, 200)
        self.assertNotIn("sticker".encode("ascii"), page.data.lower())
        self.assertIn("icon-tool".encode("ascii"), page.data)
        self.assertNotIn('name="image"'.encode("ascii"), page.data)

        response = self.client.post(
            "/journal",
            data={
                "text": "Өнөөдөр тайван.",
                "drawing": "",
            },
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        entries = logic.load_journal_entries(30)
        self.assertEqual(entries.iloc[0]["image_name"], "")

    def test_appointment_emergency_text_is_not_duplicated_and_status_cards_render(self):
        self.login_student()
        logic.save_appointment(30, "2099-12-21T15:30")
        response = self.client.get("/student/appointments")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Яаралтай тусламж хэрэгтэй юу?".encode("utf-8"), response.data)
        self.assertNotIn("emergency-floating".encode("ascii"), response.data)
        self.assertIn("status-card".encode("ascii"), response.data)
        self.assertIn("appointment-date-badge".encode("ascii"), response.data)
        self.assertIn("status-icon".encode("ascii"), response.data)

    def test_talk_request_is_persisted(self):
        self.login_student()
        logic.save_avatar_config(
            30,
            "sky",
            [],
            {"glasses", "cap", "star_charm", "backpack", "phone"},
            {"sunny", "berry", "mint", "sky"},
        )
        response = self.client.post(
            "/student",
            data={"action": "talk_request"},
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.request.path, "/student/appointments")
        self.assertTrue((logic.DATA / "checkins.csv").exists())

    def test_preview_changes_for_color_and_accessory(self):
        self.login_student()
        sunny = self.client.post(
            "/profile/preview",
            json={"color": "sunny", "accessories": []},
        )
        berry = self.client.post(
            "/profile/preview",
            json={"color": "berry", "accessories": ["glasses"]},
        )
        cap = self.client.post(
            "/profile/preview",
            json={"color": "berry", "accessories": ["cap"]},
        )
        invalid_accessory = self.client.post(
            "/profile/preview",
            json={"color": "berry", "accessories": ["unknown"]},
        )
        self.assertEqual(sunny.status_code, 200)
        self.assertEqual(berry.status_code, 200)
        self.assertNotEqual(sunny.get_json()["html"], berry.get_json()["html"])
        self.assertNotEqual(berry.get_json()["html"], cap.get_json()["html"])
        self.assertEqual(invalid_accessory.status_code, 200)

    def test_sleep_log_and_history_routes(self):
        self.login_student()
        logic.save_avatar_config(
            30,
            "sunny",
            [],
            {"glasses", "cap", "star_charm", "backpack", "phone"},
            {"sunny", "berry", "mint", "sky"},
        )
        response = self.client.post(
            "/sleep",
            data={"bedtime": "22:30", "wake_time": "06:30", "quality": "4", "note": "Тайван унтсан"},
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(logic.SLEEP_FILE.exists())
        history = self.client.get("/history")
        self.assertEqual(history.status_code, 200)
        self.assertIn("Миний түүх".encode("utf-8"), history.data)

    def test_feeling_detail_contains_four_age_appropriate_sections(self):
        self.login_student()
        logic.save_avatar_config(
            30,
            "sunny",
            [],
            {"glasses", "cap", "star_charm", "backpack", "phone"},
            {"sunny", "berry", "mint", "sky"},
        )
        response = self.client.post(
            "/student?family=Айсан",
            data={"feeling": "Түгшсэн"},
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        for label in ("Энэ мэдрэмж юу вэ?", "Бие махбодод ямар шинж илэрч болох вэ?", "Юунаас болж болох вэ?", "Одоо юу хийж болох вэ?"):
            self.assertIn(label.encode("utf-8"), response.data)

    def test_help_high_risk_message_shows_immediate_safety_actions(self):
        self.login_student()
        response = self.client.post(
            "/help",
            data={"message": "Өөртөө хор хүргэхээр мөрөөдлөө", "journal": ""},
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("108".encode("ascii"), response.data)

    def test_psychologist_dashboard_export_chat_and_content_routes(self):
        self.login_psychologist()
        dashboard = self.client.get("/psychologist")
        export = self.client.get("/psychologist/export")
        appointments = self.client.get("/psychologist/appointments")
        content = self.client.get("/psychologist/content")
        chat = self.client.get("/psychologist/chat/30")
        self.assertEqual(dashboard.status_code, 200)
        self.assertIn(export.status_code, (200, 302))
        self.assertEqual(appointments.status_code, 200)
        self.assertEqual(content.status_code, 200)
        self.assertIn(chat.status_code, (200, 302))

    def test_psychologist_dashboard_works_without_school_data(self):
        self.login_psychologist()
        with self.client.session_transaction() as session:
            session["user"]["school"] = "Сургуулийн №2"

        dashboard = self.client.get("/psychologist")

        self.assertEqual(dashboard.status_code, 200)
        self.assertIn("Багшийн бүртгэл удирдах".encode("utf-8"), dashboard.data)
        self.assertIn('aria-label="Алгоритмын шалгалт"'.encode("utf-8"), dashboard.data)
        self.assertIn("Шуурхай үйлдэл".encode("utf-8"), dashboard.data)
        self.assertNotIn("Хариу хүлээж буй зөвлөгөөний хүсэлт".encode("utf-8"), dashboard.data)

    def test_psychologist_can_manage_only_own_school_teachers(self):
        other_school_teacher = auth.register_teacher(
            "teacher-other",
            "strong123",
            "Өөр",
            "Сургуулийн багш",
            "other@example.com",
            "Сургуулийн №2",
        )
        self.login_psychologist()

        dashboard = self.client.get("/psychologist")
        self.assertIn("Багшийн бүртгэл удирдах".encode("utf-8"), dashboard.data)
        page = self.client.get("/psychologist/teachers")
        self.assertEqual(page.status_code, 200)
        self.assertNotIn(b"teacher-other", page.data)

        cross_school_update = self.client.post(
            "/psychologist/teachers",
            data={
                "action": "update",
                "user_id": other_school_teacher["user_id"],
                "name": "Өөрчилсөн",
                "surname": "Багш",
                "email": "other@example.com",
                "status": "inactive",
            },
            follow_redirects=True,
        )
        self.assertIn("Багшийн бүртгэл олдсонгүй.".encode("utf-8"), cross_school_update.data)
        users = auth.load_users()
        other = users[users["user_id"] == other_school_teacher["user_id"]].iloc[0]
        self.assertEqual(other["name"], "Сургуулийн багш")
        self.assertEqual(other["status"], "active")

        created = self.client.post(
            "/psychologist/teachers",
            data={
                "action": "create",
                "username": "teacher-one",
                "password": "teacher123",
                "surname": "Тест",
                "name": "Багш",
                "email": "teacher@example.com",
            },
            follow_redirects=True,
        )
        self.assertEqual(created.status_code, 200)
        users = auth.load_users()
        teacher = users[users["username"] == "teacher-one"].iloc[0]
        self.assertEqual(teacher["role"], "teacher")
        self.assertEqual(teacher["school"], "Сургуулийн №1")
        self.assertNotEqual(teacher["password_hash"], "teacher123")
        self.assertIsNotNone(auth.authenticate("teacher-one", "teacher123"))

        deactivated = self.client.post(
            "/psychologist/teachers",
            data={
                "action": "update",
                "user_id": teacher["user_id"],
                "name": "Багш",
                "surname": "Тест",
                "email": "teacher@example.com",
                "status": "inactive",
            },
            follow_redirects=True,
        )
        self.assertEqual(deactivated.status_code, 200)
        updated_users = auth.load_users()
        updated_teacher = updated_users[updated_users["user_id"] == teacher["user_id"]].iloc[0]
        self.assertEqual(updated_teacher["status"], "inactive")
        self.assertIsNone(auth.authenticate("teacher-one", "teacher123"))

    def test_student_cannot_access_psychologist_teacher_management(self):
        self.login_student()
        response = self.client.get("/psychologist/teachers", follow_redirects=False)
        self.assertEqual(response.status_code, 302)

    def test_student_appointment_and_chat(self):
        self.login_student()
        self.configure_consultation_hours()
        logic.save_avatar_config(
            30,
            "sunny",
            [],
            {"glasses", "cap", "star_charm", "backpack", "phone"},
            {"sunny", "berry", "mint", "sky"},
        )
        appointment = self.client.post(
            "/student/appointments",
            data={"scheduled_at": "2026-12-20T10:30"},
            follow_redirects=True,
        )
        chat = self.client.post(
            "/student/chat",
            data={"text": "Сэтгэл зүйчтэй ярилцмаар байна"},
            follow_redirects=True,
        )
        self.assertEqual(appointment.status_code, 200)
        self.assertEqual(chat.status_code, 200)

    def test_booking_is_atomic_and_rejects_overlapping_times(self):
        store = ConsultationStore(logic.DATA)
        self.configure_consultation_hours()
        slot = self.consultation_slot()

        def reserve(student_id):
            try:
                store.create_appointment(
                    student_id,
                    "Сургуулийн №1",
                    slot,
                    validate_availability=True,
                )
                return "reserved"
            except ValueError:
                return "unavailable"

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(reserve, (30, 31)))
        self.assertCountEqual(results, ["reserved", "unavailable"])

        with self.assertRaises(ValueError):
            store.create_appointment(
                32,
                "Сургуулийн №1",
                self.consultation_slot(hour=10, minute=30),
                validate_availability=True,
            )
        active = [
            item for item in store.appointments_for_school("Сургуулийн №1")
            if item["status"] in {"Хүлээгдэж буй", "Баталгаажсан", "Өөр цаг санал болгосон"}
        ]
        self.assertEqual(len(active), 1)

    def test_student_booking_and_psychologist_status_notifications(self):
        self.configure_consultation_hours()
        self.login_student()
        slot = self.consultation_slot()
        response = self.client.post(
            "/student/appointments",
            data={
                "action": "book",
                "selected_at": slot,
                "topic": "Найз нөхөд",
                "note": "Сүүлийн үед найзтайгаа ойлголцоход хэцүү байна.",
                "urgent": "1",
            },
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("Хүсэлт илгээгдлээ".encode("utf-8"), response.data)
        appointment = ConsultationStore(logic.DATA).appointments_for_student(30)[0]
        self.assertEqual(appointment["topic"], "Найз нөхөд")
        self.assertEqual(appointment["urgent"], 1)
        self.assertEqual(appointment["status"], "Хүлээгдэж буй")

        self.login_psychologist()
        staff_page = self.client.get(
            "/psychologist/appointments",
            query_string={
                "view": "week",
                "date": slot[:10],
                "appointment_id": appointment["id"],
            },
        )
        self.assertEqual(staff_page.status_code, 200)
        self.assertIn("Сурагч 30".encode("utf-8"), staff_page.data)
        self.assertIn("Шинэ зөвлөгөөний хүсэлт ирлээ.".encode("utf-8"), staff_page.data)

        confirmed = self.client.post(
            "/psychologist/appointments?view=week&date=" + slot[:10] + "&appointment_id=" + str(appointment["id"]),
            data={"action": "confirm", "appointment_id": appointment["id"]},
            follow_redirects=True,
        )
        self.assertEqual(confirmed.status_code, 200)
        self.assertIn("Баталгаажсан".encode("utf-8"), confirmed.data)
        self.login_student()
        student_page = self.client.get("/student/appointments")
        self.assertIn("Сэтгэл зүйч зөвлөгөөний цагийг баталгаажууллаа.".encode("utf-8"), student_page.data)

    def test_psychologist_hours_and_busy_time_control_student_availability(self):
        self.login_psychologist()
        slot = self.consultation_slot()
        schedule_form = {"action": "save_hours"}
        for weekday in range(7):
            schedule_form[f"start_{weekday}"] = "09:00"
            schedule_form[f"end_{weekday}"] = "17:00"
        saved = self.client.post(
            "/psychologist/appointments?view=week&date=" + slot[:10],
            data=schedule_form,
            follow_redirects=True,
        )
        self.assertEqual(saved.status_code, 200)
        store = ConsultationStore(logic.DATA)
        self.assertIn(
            slot,
            store.calendar_data(
                "Сургуулийн №1",
                datetime.fromisoformat(slot).date(),
                datetime.fromisoformat(slot).date(),
            )[slot[:10]]["slots"],
        )
        busy_end = (
            datetime.fromisoformat(slot) + timedelta(hours=1)
        ).isoformat(timespec="minutes")
        blocked = self.client.post(
            "/psychologist/appointments",
            data={
                "action": "add_busy",
                "start_at": slot,
                "end_at": busy_end,
                "label": "Хурал",
            },
            follow_redirects=True,
        )
        self.assertEqual(blocked.status_code, 200)
        self.login_student()
        student_page = self.client.get(
            "/student/appointments",
            query_string={"view": "week", "date": slot[:10]},
        )
        self.assertEqual(student_page.status_code, 200)
        self.assertNotIn(f'data-slot="{slot}"'.encode("utf-8"), student_page.data)

    def test_student_and_psychologist_calendar_views_render(self):
        self.login_student()
        student_month = self.client.get(
            "/student/appointments",
            query_string={"view": "month"},
        )
        self.assertEqual(student_month.status_code, 200)
        self.assertIn("ажиллах цаг хараахан тохируулагдаагүй".encode("utf-8"), student_month.data)

        self.login_psychologist()
        for view in ("day", "week", "month"):
            page = self.client.get(
                "/psychologist/appointments",
                query_string={"view": view},
            )
            self.assertEqual(page.status_code, 200, view)

    def test_proposed_time_acceptance_rescheduling_and_cancellation(self):
        self.configure_consultation_hours()
        store = ConsultationStore(logic.DATA)
        original_slot = self.consultation_slot()
        proposed_slot = self.consultation_slot(hour=11)
        changed_slot = self.consultation_slot(hour=12)
        self.login_student()
        self.client.post(
            "/student/appointments",
            data={
                "action": "book",
                "selected_at": original_slot,
                "topic": "Гэр бүл",
            },
        )
        appointment = store.appointments_for_student(30)[0]

        self.login_psychologist()
        proposal = self.client.post(
            "/psychologist/appointments?view=week&date=" + original_slot[:10] + "&appointment_id=" + str(appointment["id"]),
            data={
                "action": "propose",
                "appointment_id": appointment["id"],
                "scheduled_at": proposed_slot,
            },
        )
        self.assertEqual(proposal.status_code, 302)
        self.assertEqual(store.appointment_for_school(appointment["id"], "Сургуулийн №1")["status"], "Өөр цаг санал болгосон")

        self.login_student()
        accepted = self.client.post(
            "/student/appointments",
            data={"action": "accept", "appointment_id": appointment["id"]},
        )
        self.assertEqual(accepted.status_code, 302)
        self.assertEqual(store.appointments_for_student(30)[0]["status"], "Баталгаажсан")
        self.client.post(
            "/student/appointments",
            data={
                "action": "change_time",
                "appointment_id": appointment["id"],
                "scheduled_at": changed_slot,
            },
        )
        updated = store.appointments_for_student(30)[0]
        self.assertEqual(updated["status"], "Хүлээгдэж буй")
        self.assertEqual(updated["scheduled_at"], changed_slot)

        self.client.post(
            "/student/appointments",
            data={"action": "cancel", "appointment_id": appointment["id"]},
        )
        self.assertEqual(store.appointments_for_student(30)[0]["status"], "Цуцлагдсан")
        replacement = store.create_appointment(
            31,
            "Сургуулийн №1",
            changed_slot,
            validate_availability=True,
        )
        self.assertEqual(replacement["status"], "Хүлээгдэж буй")

    def test_student_and_psychologist_appointment_scope_is_server_enforced(self):
        store = ConsultationStore(logic.DATA)
        own = store.create_appointment(
            30, "Сургуулийн №1", self.consultation_slot(), validate_availability=False
        )
        other = store.create_appointment(
            31, "Сургуулийн №1", self.consultation_slot(hour=12), validate_availability=False
        )
        cross_school = store.create_appointment(
            32, "Сургуулийн №2", self.consultation_slot(hour=14), validate_availability=False
        )
        self.login_student()
        forbidden_cancel = self.client.post(
            "/student/appointments",
            data={"action": "cancel", "appointment_id": other["id"]},
        )
        self.assertEqual(forbidden_cancel.status_code, 404)
        self.assertEqual(
            store.appointment_for_school(other["id"], "Сургуулийн №1")["status"],
            "Хүлээгдэж буй",
        )

        store.save_emergency_contact(30, "Сургуулийн №1", "Итгэдэг хүн", "99112233")
        own_page = self.client.get("/student/appointments")
        self.assertIn("Итгэдэг хүн".encode("utf-8"), own_page.data)
        self.assertIsNone(store.emergency_contact_for_student(30, "Сургуулийн №2"))

        self.login_psychologist()
        cross_school_detail = self.client.get(
            "/psychologist/appointments",
            query_string={"appointment_id": cross_school["id"]},
        )
        self.assertEqual(cross_school_detail.status_code, 404)
        own_detail = self.client.get(
            "/psychologist/appointments",
            query_string={"appointment_id": own["id"]},
        )
        self.assertEqual(own_detail.status_code, 200)
        self.assertIn("99112233".encode("utf-8"), own_detail.data)

    def test_legacy_appointment_import_preserves_csv_and_marks_duplicates_cancelled(self):
        csv_path = logic.DATA / "appointments.csv"
        original = (
            "id,student_id,scheduled_at,status,note\n"
            "1,30,2099-12-20T10:00,Хүсэлт,\n"
            "2,30,2099-12-20T10:00,Хүсэлт,\n"
        ).encode("utf-8")
        csv_path.write_bytes(original)

        appointments = ConsultationStore(logic.DATA).all_appointments()
        self.assertEqual(csv_path.read_bytes(), original)
        self.assertEqual(len(appointments), 2)
        self.assertEqual(appointments[0]["status"], "Хүлээгдэж буй")
        self.assertEqual(appointments[1]["status"], "Цуцлагдсан")
        self.assertTrue(appointments[1]["cancel_reason"])

    def test_recommendation_workbook_matches_web_feelings(self):
        workbook = openpyxl.load_workbook(
            Path.home() / "Downloads" / "Medremjiin_san.xlsx",
            data_only=True,
        )["Мэдрэмжийн сан"]
        checked = 0
        mismatches = []
        for row in workbook.iter_rows(min_row=2, values_only=True):
            number, family, name, explain, cause, body, action = row
            if not name:
                continue
            checked += 1
            web = FEELINGS.get(name)
            if web is None:
                mismatches.append((name, "Дэд мэдрэмж"))
                continue
            if web["family"] != family:
                mismatches.append((name, "Үндсэн мэдрэмж"))
            if web["explain"].strip() != str(explain).strip():
                mismatches.append((name, "Тайлбар"))
            if web["cause"].strip() != str(cause).strip():
                mismatches.append((name, "Юунаас болж болох"))
            if web["body"].strip() != str(body).strip():
                mismatches.append((name, "Биеийн шинж"))
            if web["advice"].strip() != str(action).strip():
                mismatches.append((name, "Зөвлөмж"))
        self.assertEqual(checked, 36)
        self.assertEqual(mismatches, [])

    def test_specific_feeling_guidance_and_no_bad_feeling_names(self):
        guidance = feeling_guidance("Талархсан")
        self.assertIn("Талархлаа тухайн хүндээ", guidance["action"])
        self.assertIn("дулаацах", guidance["body"])
        self.assertIn("Хэн нэгэн", guidance["cause"])

        self.login_student()
        logic.save_avatar_config(
            30,
            "sunny",
            [],
            {"glasses", "cap", "star_charm", "backpack", "phone"},
            {"sunny", "berry", "mint", "sky"},
        )
        response = self.client.post(
            "/student?family=Баяртай",
            data={"feeling": "Талархсан"},
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("Талархлаа тухайн хүндээ".encode("utf-8"), response.data)
        self.assertIn("Юунаас болж болох вэ?".encode("utf-8"), response.data)
        self.assertIn("Бие махбодод ямар шинж илэрч болох вэ?".encode("utf-8"), response.data)

    def test_login_campaign_uses_animated_public_message_and_supplied_mascot(self):
        response = self.client.get("/login")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"YOUR MOOD", response.data)
        self.assertIn(b"YOUR SPACE", response.data)
        self.assertIn(b"login-campaign-slogan", response.data)
        self.assertIn(b"/static/login-mascot.png", response.data)
        self.assertNotIn("Өнөөдрийн сэтгэл санаагаа тайван тэмдэглээрэй.".encode("utf-8"), response.data)
        self.assertIn("MOODMATE · Чиний орон зай".encode("utf-8"), response.data)
        css = (Path(__file__).parent / "static" / "style.css").read_text(encoding="utf-8")
        self.assertIn("linear-gradient(135deg,#7668D7,#9183E8)", css)

    def test_mobile_navigation_and_dark_theme_cover_all_text(self):
        css_path = Path(__file__).parent / "static" / "style.css"
        css = css_path.read_text(encoding="utf-8")
        self.assertIn("grid-template-columns:repeat(5,minmax(0,1fr))", css)
        self.assertIn("html[data-theme=\"dark\"] main :where(", css)
        self.assertIn(".week-mood-grid article small", css)
        self.assertIn(".calendar-weekday", css)

    def test_privacy_page_is_public_and_role_routes_are_guarded(self):
        privacy = self.client.get("/privacy")
        self.assertEqual(privacy.status_code, 200)
        self.assertIn("Сурагч".encode("utf-8"), privacy.data)

        with self.client.session_transaction() as session:
            session["user"] = {
                "user_id": "t1",
                "username": "teacher1",
                "role": "teacher",
                "school": "Сургуулийн №1",
            }
        teacher = self.client.get("/teacher")
        self.assertEqual(teacher.status_code, 200)

        with self.client.session_transaction() as session:
            session["user"] = {
                "user_id": "a1",
                "username": "admin1",
                "role": "admin",
                "school": "Сургуулийн №1",
            }
        audit = self.client.get("/psychologist/audit")
        self.assertEqual(audit.status_code, 200)

    def test_journal_text_drawing_and_image_route(self):
        self.login_student()
        response = self.client.post(
            "/journal",
            data={
                "text": "Өнөөдөр тайван байсан.",
                "drawing": "data:image/png;base64,abc",
            },
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        entries = logic.load_journal_entries(30)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries.iloc[0]["text"], "Өнөөдөр тайван байсан.")

    def test_risk_signals_include_sleep_and_high_risk_text(self):
        pd.DataFrame([
            {"student_id": 30, "date": "2026-12-13", "bedtime": "23:30", "wake_time": "07:30", "quality": 1, "note": ""},
            {"student_id": 30, "date": "2026-12-14", "bedtime": "23:45", "wake_time": "07:45", "quality": 2, "note": ""},
            {"student_id": 30, "date": "2026-12-15", "bedtime": "23:20", "wake_time": "08:00", "quality": 1, "note": ""},
        ]).to_csv(logic.SLEEP_FILE, index=False, encoding="utf-8")
        logic.save_journal_entry(30, "Өөртөө хор хүргэхээр бодлоо.", "", "")
        df = pd.DataFrame([
            {"student_id": 30, "date": pd.Timestamp("2026-12-13"), "mood": 1},
            {"student_id": 30, "date": pd.Timestamp("2026-12-14"), "mood": 2},
            {"student_id": 30, "date": pd.Timestamp("2026-12-15"), "mood": 1},
        ])
        signals = logic.build_risk_signals(30, df)
        types = {signal["type"] for signal in signals}
        self.assertIn("Сэтгэл санааны бага үнэлгээ давтагдсан", types)
        self.assertIn("Нойрны чанар буурсан", types)
        self.assertIn("Аюултай утгатай зурвас", types)

    def test_breathing_help_and_week_mood_ui_gaps(self):
        self.login_student()
        logic.save_avatar_config(
            30,
            "mint",
            [],
            {"glasses", "cap", "star_charm", "backpack", "phone"},
            {"sunny", "berry", "mint", "sky"},
        )
        breathing = self.client.get("/breathing")
        self.assertIn("4 · 4 · 4".encode("utf-8"), breathing.data)
        self.assertNotIn("Мүүди-тэй хамт амьсгалын дасгал".encode("utf-8"), breathing.data)
        help_page = self.client.get("/help")
        self.assertNotIn(b"<textarea", help_page.data)
        student = self.client.get("/student")
        self.assertIn("Таны долоо хоногийн мэдрэмж".encode("utf-8"), student.data)
        sleep = self.client.get("/sleep")
        self.assertIn("Унтахаар хэвтсэн цаг".encode("utf-8"), sleep.data)
        self.assertNotIn("name=\"note\"".encode("ascii"), sleep.data)

    def test_student_registration_page_and_creation(self):
        register = self.client.get("/register")
        self.assertEqual(register.status_code, 200)
        self.assertIn("Шинэ бүртгэл".encode("utf-8"), register.data)

        response = self.client.post(
            "/register",
            data={
                "school": "Сургуулийн №3",
                "class_name": "8А",
                "group_name": "Б",
                "surname": "Бат",
                "name": "Сараа",
                "email": "student@example.com",
                "password": "strong123",
                "confirm_password": "strong123",
            },
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        users = auth.load_users()
        self.assertIn("student@example.com", users["username"].astype(str).tolist())
        loaded = logic.load_data()
        self.assertTrue(pd.api.types.is_datetime64_any_dtype(loaded["date"]))

    def test_privacy_visual_and_new_journal_names(self):
        privacy = self.client.get("/privacy")
        self.assertIn("privacy-visual".encode("ascii"), privacy.data)
        self.assertIn(
            "Хэрэв өөртөө хор хүргэх тухай бодол төрж байвал ганцаараа бүү үлдээрэй.".encode("utf-8"),
            privacy.data,
        )
        self.login_student()
        journal = self.client.get("/journal")
        self.assertIn("Миний тэмдэглэл".encode("utf-8"), journal.data)
        self.assertIn("drawing-tools".encode("ascii"), journal.data)

    def test_public_landing_login_roles_and_teacher_advice(self):
        landing = self.client.get("/")
        self.assertEqual(landing.status_code, 200)
        self.assertIn("Мүүди-тэй хамт".encode("utf-8"), landing.data)
        self.assertNotIn("Мүүдитэй".encode("utf-8"), landing.data)
        self.assertIn("landing-hero".encode("ascii"), landing.data)
        self.assertIn(b'id="theme-toggle"', landing.data)
        self.assertIn("Эцэг эхчүүдэд".encode("utf-8"), landing.data)
        self.assertIn("Өнөөдрийн зөвлөмж".encode("utf-8"), landing.data)
        self.assertNotIn("Өнөөдрийн зөвлөмж, агуулга".encode("utf-8"), landing.data)
        for slogan in (
            "Every feeling has a place.",
            "All feelings are welcome here.",
            "Feel it. Own it. Express it.",
            "No feeling is too small.",
            "Be, feel, grow.",
            "It's okay to feel everything.",
            "Room for every emotion.",
        ):
            self.assertIn(slogan.encode("ascii"), landing.data)
        self.assertIn(b'aria-label="YOUR MOOD, YOUR SPACE"', landing.data)
        parent_resources = self.client.get("/parents")
        self.assertEqual(parent_resources.status_code, 200)
        self.assertIn("Хүүхдээ сонсож, дэмжээрэй".encode("utf-8"), parent_resources.data)
        login = self.client.get("/login")
        self.assertEqual(login.status_code, 200)
        self.assertIn(b'id="theme-toggle"', login.data)
        for role in ("Сурагч", "Сэтгэл зүйч", "Багш"):
            self.assertIn(role.encode("utf-8"), login.data)

        with self.client.session_transaction() as session:
            session["user"] = {
                "user_id": "t1",
                "username": "teacher1",
                "role": "teacher",
                "school": "Сургуулийн №1",
                "class": "7А",
            }
        teacher = self.client.get("/teacher")
        advice = self.client.get("/teacher/advice")
        self.assertEqual(teacher.status_code, 200)
        self.assertEqual(advice.status_code, 200)
        self.assertIn("Ангийн хяналтын самбар".encode("utf-8"), teacher.data)

    def test_teacher_advice_uses_configured_free_slots(self):
        from datetime import date

        store = ConsultationStore(logic.DATA)
        future = date.today() + timedelta(days=7)
        hours = {weekday: None for weekday in range(7)}
        hours[future.weekday()] = ("09:00", "11:00")
        store.save_working_hours("Сургуулийн №1", hours)

        with self.client.session_transaction() as session:
            session["user"] = {
                "user_id": "t1",
                "username": "teacher1",
                "role": "teacher",
                "school": "Сургуулийн №1",
                "class": "7А",
            }

        advice = self.client.get("/teacher/advice")
        self.assertEqual(advice.status_code, 200)
        self.assertIn(future.isoformat().encode("ascii"), advice.data)
        self.assertIn(f'{future.isoformat()}T09:00'.encode("ascii"), advice.data)
        self.assertNotIn(b'T16:00"', advice.data)

        response = self.client.post(
            "/teacher/advice",
            data={
                "scheduled_at": f"{future.isoformat()}T09:00",
                "note": "Ангийн сэтгэл зүйн зөвлөгөө",
            },
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        appointments = store.list_teacher_appointments("teacher1", "Сургуулийн №1")
        self.assertEqual(len(appointments), 1)
        self.assertEqual(appointments[0]["scheduled_at"], f"{future.isoformat()}T09:00")

    def test_landing_uses_calm_mascot(self):
        with patch("flask_app.mascot_img", return_value='<img alt="calm mascot">') as render_mascot:
            response = self.client.get("/")

        self.assertIn(b'alt="calm mascot"', response.data)
        render_mascot.assert_called_once_with("calm", "#7FD1A0", 210, "mm-float")

    def test_mongolian_copy_contains_no_known_bad_terms(self):
        landing = self.client.get("/").data.decode("utf-8")
        login = self.client.get("/login").data.decode("utf-8")
        register = self.client.get("/register").data.decode("utf-8")
        for page_text in (landing, login, register):
            self.assertNotIn("Худалдаж", page_text)
            self.assertNotIn(" ШАГАЛЛАГААНД", page_text)
        self.assertNotIn("Нууц үг / PIN", login)

    def test_admin_login_hidden_and_psychologist_management(self):
        login = self.client.get("/login").data.decode("utf-8")
        self.assertNotIn(">Админ<", login)
        hidden_login = self.client.get("/admin/login")
        self.assertEqual(hidden_login.status_code, 200)

        with self.client.session_transaction() as session:
            session["user"] = {
                "user_id": "a1",
                "username": "admin1",
                "role": "admin",
                "school": "",
            }
        page = self.client.get("/admin/psychologists")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Сэтгэл зүйчийн бүртгэл".encode("utf-8"), page.data)

        create = self.client.post(
            "/admin/psychologists",
            data={
                "action": "create",
                "username": "psych-live",
                "password": "strong123",
                "surname": "Тест",
                "name": "Сэтгэл зүйч",
                "email": "psych@example.com",
                "school": "Сургуулийн №3",
                "classes": "8А",
                "groups": "A",
            },
            follow_redirects=True,
        )
        self.assertEqual(create.status_code, 200)
        users = auth.load_users()
        self.assertIn("psych-live", users["username"].astype(str).tolist())

    def test_liquid_nav_and_mobile_dock_markup(self):
        self.login_student()
        logic.save_avatar_config(
            30,
            "mint",
            [],
            {"glasses", "cap", "star_charm", "backpack", "phone"},
            {"sunny", "berry", "mint", "sky"},
        )
        page = self.client.get("/student").data.decode("utf-8")
        self.assertIn("app-nav", page)
        self.assertIn("nav-icon", page)
        self.assertIn("Тэмдэглэл", page)

    def test_parent_dashboard_is_role_scoped(self):
        with self.client.session_transaction() as session:
            session["user"] = {
                "user_id": "e1",
                "username": "parent1",
                "role": "parent",
                "student_id": 30,
                "school": "Сургуулийн №1",
                "name": "Сурагч 30",
            }
        response = self.client.get("/parent")
        self.assertEqual(response.status_code, 200)


if __name__ == "__main__":
    unittest.main()
