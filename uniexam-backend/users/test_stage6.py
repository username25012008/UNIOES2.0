import io
import re
from datetime import timedelta
from unittest.mock import patch

import openpyxl
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from exams.models import AuditLog, Group
from users.hemis import map_student
from users.models import PasswordResetCode, User

# Все данные ниже вымышленные: формат повторяет ответ HEMIS /me, но номера, ФИО и ссылки придуманы
ME = {"success": True, "error": None, "code": 200, "data": {
    "id": 1, "first_name": "ALI", "second_name": "VALIYEV", "third_name": "KARIM UGLI", "full_name": "VALIYEV ALI KARIM UGLI",
    "short_name": "VALIYEV A. K.", "student_id_number": "111111111111", "passport_pin": "00000000000000",
    "image": "https://example.test/static/crop/a.jpg", "email": "", "phone": "+998 90 111 22 33",
    "specialty": {"name": "Dasturiy injiniring"}, "group": {"id": 19, "name": "SWE25-201"},
    "faculty": {"name": "Muhandislik"}, "level": {"name": "2-kurs"}, "semester": {"id": 19, "name": "3-semestr"},
    "address": "секретный адрес", "hash": "x", "hash2": "y"}}
PW = "Passw0rd!xyz"
NEWPW = "Nov0e-Parol!77"


def me(login, phone="+998901112233", group="SWE25-201", **kw):
    d = {**ME["data"], "student_id_number": login, "phone": phone, "group": {"name": group}, "full_name": f"Student {login}"}
    d.update(kw)
    return {"data": d}


class HemisImportTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.admin = User.objects.create_user("100000000003", PW, role="admin", full_name="Admin")
        self.client.force_authenticate(self.admin)

    def imp(self, students, **kw):
        return self.client.post("/api/admin/students/import/", {"students": students, **kw}, format="json")

    def test_mapping_keeps_only_needed_fields(self):
        d = map_student(ME)
        self.assertEqual((d["login"], d["group"], d["phone_number"]), ("111111111111", "SWE25-201", "+998901112233"))
        self.assertEqual(d["edu_speciality"], "Dasturiy injiniring")
        self.assertEqual(d["edu_semester_id"], 19)
        flat = str(d)
        for secret in ("00000000000000", "секретный адрес", "hash"):
            self.assertNotIn(secret, flat)  # паспорт, адрес и хеши не читаются

    def test_create_with_unusable_password_and_group(self):
        r = self.imp([ME])
        self.assertEqual((r.status_code, r.data["created"], r.data["errors"]), (200, 1, []))
        u = User.objects.get(login="111111111111")
        self.assertEqual((u.role, u.edu_group, u.phone_number, u.email), ("student", "SWE25-201", "+998901112233", None))
        self.assertFalse(u.has_usable_password())
        self.assertTrue(Group.objects.filter(name="SWE25-201").exists())
        self.assertTrue(AuditLog.objects.filter(action="students_imported").exists())

    def test_rerun_is_sync_and_never_wipes_data(self):
        self.imp([ME])
        r = self.imp([ME])
        self.assertEqual((r.data["created"], r.data["updated"], r.data["unchanged"]), (0, 0, 1))
        r = self.imp([me("111111111111", phone="", group="SWE25-202", full_name="Новое Имя")])
        self.assertEqual(r.data["updated"], 1)
        u = User.objects.get(login="111111111111")
        self.assertEqual((u.edu_group, u.phone_number), ("SWE25-202", "+998901112233"))  # пустой телефон не стёр старый

    def test_dry_run_changes_nothing(self):
        r = self.imp([ME], dry_run=True)
        self.assertEqual((r.data["created"], r.data["dry_run"]), (1, True))
        self.assertFalse(User.objects.filter(login="111111111111").exists())
        self.assertFalse(Group.objects.exists())

    def test_staff_account_is_not_touched(self):
        User.objects.create_user("222222222222", PW, role="teacher", full_name="T")
        r = self.imp([me("222222222222")])
        self.assertEqual(r.data["created"], 0)
        self.assertIn("роль", r.data["errors"][0]["error"])
        self.assertEqual(User.objects.get(login="222222222222").role, "teacher")

    def test_bad_rows_reported_good_rows_saved(self):
        rows = [me("333333333333"), {"data": {"student_id_number": "123"}}, me("333333333333"),
                me("444444444444", phone="12345"), me("555555555555", image="javascript:alert(1)")]
        r = self.imp(rows)
        self.assertEqual(r.data["created"], 1)
        self.assertEqual([e["row"] for e in r.data["errors"]], [2, 3, 4, 5])
        self.assertTrue(User.objects.filter(login="333333333333").exists())

    def test_csv_and_xlsx_files(self):
        csv = "login,full_name,group,phone\n666666666666,Иван Иванов,SWE25-201,90 111 22 44\n"
        r = self.client.post("/api/admin/students/import/", {"file": SimpleUploadedFile("s.csv", csv.encode("utf-8-sig"))}, format="multipart")
        self.assertEqual((r.status_code, r.data["created"]), (200, 1), r.data)
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["Логин", "ФИО", "Группа", "Телефон"])
        ws.append([777777777777, "Пётр Петров", "SWE25-201", "+998901112255"])
        buf = io.BytesIO()
        wb.save(buf)
        r = self.client.post("/api/admin/students/import/", {"file": SimpleUploadedFile("s.xlsx", buf.getvalue())}, format="multipart")
        self.assertEqual((r.status_code, r.data["created"]), (200, 1), r.data)
        self.assertTrue(User.objects.filter(login="777777777777", phone_number="+998901112255").exists())

    def test_json_list_and_data_items_wrapper(self):
        r = self.imp({"data": {"items": [me("888888888888"), me("999999999999")]}})
        self.assertEqual(r.data["created"], 2)

    def test_admin_only(self):
        for role in ("student", "teacher", "observer"):
            u = User.objects.create_user({"student": "101010101010", "teacher": "202020202020", "observer": "303030303030"}[role], PW, role=role)
            self.client.force_authenticate(u)
            self.assertEqual(self.imp([ME]).status_code, 403)
        self.client.force_authenticate(None)
        self.assertEqual(self.imp([ME]).status_code, 401)


TG = dict(TELEGRAM_BOT_TOKEN="123:test", TELEGRAM_WEBHOOK_SECRET="whsecret", TELEGRAM_BOT_USERNAME="uniexam_bot")


def update(chat=500, user=500, text=None, contact=None, chat_type="private"):
    m = {"chat": {"id": chat, "type": chat_type}, "from": {"id": user}}
    if text is not None:
        m["text"] = text
    if contact is not None:
        m["contact"] = contact
    return {"update_id": 1, "message": m}


@override_settings(**TG)
class TelegramBotTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.u = User.objects.create_user("111111111111", PW, role="student", full_name="Ali", phone_number="+998901112233", edu_group="G1")
        p = patch("users.telegram.send_message", return_value=True)
        self.sent = p.start()
        self.addCleanup(p.stop)

    def hook(self, body, secret="whsecret"):
        h = {"HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN": secret} if secret is not None else {}
        return self.client.post("/api/auth/telegram/webhook/", body, format="json", **h)

    def test_secret_required(self):
        self.assertEqual(self.hook(update(text="/start"), secret=None).status_code, 403)
        self.assertEqual(self.hook(update(text="/start"), secret="wrong").status_code, 403)
        self.assertEqual(self.sent.call_count, 0)

    @override_settings(TELEGRAM_WEBHOOK_SECRET="")
    def test_unset_secret_refuses_everything(self):
        self.assertEqual(self.hook(update(text="/start"), secret="").status_code, 403)

    def test_start_asks_for_contact(self):
        self.assertEqual(self.hook(update(text="/start")).status_code, 200)
        self.assertTrue(self.sent.call_args.args[2]["keyboard"][0][0]["request_contact"])

    def test_contact_links_by_phone_any_format(self):
        r = self.hook(update(contact={"phone_number": "998901112233", "user_id": 500}))
        self.assertEqual(r.status_code, 200)
        self.u.refresh_from_db()
        self.assertEqual(self.u.telegram_chat_id, 500)
        self.assertIn("привязан", self.sent.call_args.args[1])

    def test_foreign_contact_refused(self):
        self.hook(update(user=500, contact={"phone_number": "998901112233", "user_id": 999}))  # пересланный чужой контакт
        self.u.refresh_from_db()
        self.assertIsNone(self.u.telegram_chat_id)

    def test_unknown_and_ambiguous_phone(self):
        self.hook(update(contact={"phone_number": "998900000000", "user_id": 500}))
        self.assertIn("не найден", self.sent.call_args.args[1])
        User.objects.create_user("222222222222", PW, role="student", phone_number="90 111 22 33")
        self.hook(update(contact={"phone_number": "998901112233", "user_id": 500}))
        self.assertIn("нескольких", self.sent.call_args.args[1])
        self.assertFalse(User.objects.exclude(telegram_chat_id=None).exists())

    def test_chat_bound_to_other_profile_refused(self):
        other = User.objects.create_user("333333333333", PW, role="student", phone_number="+998901112244", telegram_chat_id=500)
        self.hook(update(contact={"phone_number": "998901112233", "user_id": 500}))
        self.u.refresh_from_db()
        self.assertIsNone(self.u.telegram_chat_id)
        other.refresh_from_db()
        self.assertEqual(other.telegram_chat_id, 500)

    def test_group_chats_ignored_and_unlink(self):
        self.hook(update(chat_type="group", text="/start"))
        self.assertEqual(self.sent.call_count, 0)
        self.u.telegram_chat_id = 500
        self.u.save()
        self.hook(update(text="/unlink"))
        self.u.refresh_from_db()
        self.assertIsNone(self.u.telegram_chat_id)

    def test_garbage_update_returns_200(self):
        self.assertEqual(self.hook({"nonsense": 1}).status_code, 200)


@override_settings(**TG)
class PasswordResetTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.u = User.objects.create_user("111111111111", PW, role="student", full_name="Ali Valiyev", telegram_chat_id=500)
        p = patch("users.telegram.send_message", return_value=True)
        self.sent = p.start()
        self.addCleanup(p.stop)

    def req(self, login="111111111111"):
        return self.client.post("/api/auth/password-reset/request/", {"login": login}, format="json")

    def code(self):
        return re.search(r"\b(\d{6})\b", self.sent.call_args.args[1]).group(1)

    def confirm(self, code, pw=NEWPW, login="111111111111"):
        return self.client.post("/api/auth/password-reset/confirm/", {"login": login, "code": code, "new_password": pw}, format="json")

    def login(self, pw):
        return self.client.post("/api/auth/login/", {"login": "111111111111", "password": pw}, format="json")

    def test_full_flow_old_password_replaced(self):
        r = self.req()
        self.assertEqual((r.status_code, r.data["bot"]), (200, "uniexam_bot"))
        c = self.code()
        self.assertEqual(self.confirm(c).status_code, 200)
        self.assertEqual(self.login(NEWPW).status_code, 200)
        self.assertEqual(self.login(PW).status_code, 401)
        self.assertTrue(AuditLog.objects.filter(action="password_reset_telegram").exists())
        self.assertIn("изменён", self.sent.call_args.args[1])  # уведомление о смене

    def test_code_is_single_use(self):
        self.req()
        c = self.code()
        self.assertEqual(self.confirm(c).status_code, 200)
        self.assertEqual(self.confirm(c, pw="Drugoy-Parol!88").status_code, 400)

    def test_same_answer_for_unknown_and_unlinked(self):
        User.objects.create_user("222222222222", PW, role="student")
        known, unknown, unlinked = self.req(), self.req("999999999999"), self.req("222222222222")
        self.assertEqual(known.data, unknown.data)
        self.assertEqual(known.data, unlinked.data)
        self.assertEqual(self.sent.call_count, 1)  # код ушёл только привязанному

    def test_not_configured(self):
        with override_settings(TELEGRAM_BOT_TOKEN=""):
            self.assertEqual(self.req().status_code, 503)

    def test_bad_login_format(self):
        self.assertEqual(self.req("12ab").status_code, 400)
        self.assertEqual(self.client.post("/api/auth/password-reset/request/", {"login": ["x"]}, format="json").status_code, 400)

    def test_cooldown_and_hourly_cap(self):
        self.req()
        self.req()
        self.assertEqual(self.sent.call_count, 1)  # повтор в течение минуты не шлёт второй код
        for _ in range(8):
            cache.delete("reset_cd:111111111111")
            self.req()
        self.assertEqual(self.sent.call_count, 5)  # не больше 5 в час

    def test_wrong_code_locks_after_five(self):
        self.req()
        good = self.code()
        bad = "000000" if good != "000000" else "111111"
        for _ in range(5):
            self.assertEqual(self.confirm(bad).status_code, 400)
        self.assertEqual(self.confirm(good).status_code, 400)  # верный код после 5 ошибок уже не принимается
        self.assertEqual(self.login(PW).status_code, 200)  # пароль не менялся

    def test_new_code_replaces_old(self):
        self.req()
        old = self.code()
        cache.delete("reset_cd:111111111111")
        self.req()
        new = self.code()
        if old != new:
            self.assertEqual(self.confirm(old).status_code, 400)
        self.assertEqual(self.confirm(new).status_code, 200)

    def test_expired_code(self):
        self.req()
        c = self.code()
        PasswordResetCode.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.confirm(c).status_code, 400)

    def test_weak_password_does_not_burn_code(self):
        self.req()
        c = self.code()
        self.assertEqual(self.confirm(c, pw="12345678").status_code, 400)
        self.assertEqual(self.confirm(c).status_code, 200)

    def test_code_with_spaces_and_unknown_login(self):
        self.req()
        c = self.code()
        self.assertEqual(self.confirm(f"{c[:3]} {c[3:]} ").status_code, 200)
        self.assertEqual(self.confirm("123456", login="999999999999").status_code, 400)

    def test_reset_clears_login_lock_and_old_sessions(self):
        for _ in range(5):
            self.login("wrong")
        self.assertEqual(self.login(PW).status_code, 429)
        old = self.client.post("/api/auth/login/", {"login": "111111111111", "password": PW}, format="json")  # заблокирован
        self.assertEqual(old.status_code, 429)
        self.req()
        self.assertEqual(self.confirm(self.code()).status_code, 200)
        self.assertEqual(self.login(NEWPW).status_code, 200)

    def test_new_student_without_password_can_get_in_via_reset(self):
        u = User(login="444444444444", role="student", telegram_chat_id=600)
        u.set_unusable_password()
        u.save()
        self.req("444444444444")
        c = self.code()
        self.assertEqual(self.confirm(c, login="444444444444").status_code, 200)
        r = self.client.post("/api/auth/login/", {"login": "444444444444", "password": NEWPW}, format="json")
        self.assertEqual(r.status_code, 200)


class HemisMeShapeTests(APITestCase):
    """Ответ /me в реальной структуре HEMIS (значения вымышленные)."""
    ME = {"success": True, "error": None, "code": 200, "data": {
        "id": 901, "first_name": "ALI", "second_name": "VALIYEV", "third_name": "KARIMOVICH",
        "full_name": "VALIYEV ALI KARIMOVICH", "short_name": "VALIYEV A. K.", "student_id_number": "100000000999",
        "passport_pin": "00000000000000", "image": "https://example.test/a.jpg", "email": "", "phone": "+998901112233",
        "gender": {"code": "11", "name": "Erkak"}, "specialty": {"id": "x", "code": "1", "name": "Dasturiy injiniring"},
        "group": {"id": 7, "name": "SWE25-201", "educationLang": {"code": "12", "name": "Rus"}},
        "faculty": {"id": 1, "name": "Muhandislik", "code": "1"}, "level": {"code": "12", "name": "2-kurs"},
        "semester": {"id": 19, "code": "13", "name": "3-semestr"}, "address": "x", "hash": "h", "hash2": "h2"}}

    def test_maps_all_needed_fields_and_skips_sensitive(self):
        from users.hemis import map_student
        d = map_student(self.ME)
        self.assertEqual((d["login"], d["group"], d["edu_faculty"], d["edu_level"], d["edu_speciality"]),
                         ("100000000999", "SWE25-201", "Muhandislik", "2-kurs", "Dasturiy injiniring"))
        self.assertEqual((d["edu_semester_id"], d["person_id"], d["phone_number"], d["email"]), (19, 901, "+998901112233", None))
        self.assertNotIn("passport_pin", str(d)); self.assertNotIn("address", d); self.assertNotIn("hash", d)

    def test_import_saves_person_id(self):
        from users.hemis import import_students
        from users.models import User
        self.assertEqual(import_students([self.ME])["created"], 1)
        self.assertEqual(User.objects.get(login="100000000999").person_id, 901)
