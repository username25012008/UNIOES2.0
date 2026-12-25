import base64
import shutil
import tempfile
from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.core.files.storage import FileSystemStorage
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from users.models import LoginLog
from . import proctoring as pr
from .models import Attempt, AttemptEvent, ClientInfo, Exam, ProctorSnapshot
from .test_flow import FlowBase, mk

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 200
IMG = "data:image/jpeg;base64," + base64.b64encode(JPEG).decode()
REF = b"\xff\xd8\xff\xe0" + b"1" * 200


class Stage2Base(FlowBase):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp()
        field = ProctorSnapshot._meta.get_field("image")
        self._old = field.storage
        field.storage = FileSystemStorage(location=self.tmp)
        self.observer = mk("100000000002", "observer")

    def tearDown(self):
        ProctorSnapshot._meta.get_field("image").storage = self._old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def set_cfg(self, **kw):
        Exam.objects.filter(pk=self.exam.pk).update(proctoring=pr.normalize(kw))

    def ref(self, raw=REF):  # у студента есть эталонное фото
        return mock.patch.object(pr, "fetch_reference", return_value=raw)

    def begin(self, body=None, **extra):
        self.client.force_authenticate(self.student)
        return self.client.post(f"/api/student/exams/{self.exam.id}/start/", body or {}, format="json", **extra)

    def snap(self, aid, **body):
        return self.client.post(f"/api/student/attempts/{aid}/snapshot/", {"image": IMG, **body}, format="json")

    def age_heartbeat(self, aid, seconds):
        Attempt.objects.filter(pk=aid).update(last_heartbeat=timezone.now() - timedelta(seconds=seconds))


class SettingsTests(Stage2Base):
    def test_normalize_rules(self):
        self.assertEqual(pr.normalize({})["face_verify"], "off")
        for bad in ({"x": 1}, {"snapshot_interval": 5}, {"snapshot_interval": True}, {"face_verify": "maybe"},
                    {"log_ip": "yes"}, {"max_violations": 0}, {"strict": True}, {"detect_faces": True}, []):
            with self.assertRaises(pr.ProctorError, msg=bad):
                pr.normalize(bad)
        self.assertTrue(pr.normalize({"snapshots": True, "strict": True})["strict"])

    def test_teacher_sets_and_reads_settings_and_old_exams_keep_defaults(self):
        self.client.force_authenticate(self.teacher)
        got = self.client.get(f"/api/exams/{self.exam.id}/").data["proctoring"]
        self.assertTrue(got["fullscreen"] and got["tab_switch"] and got["block_copy"])  # прежнее поведение
        self.assertEqual(got["face_verify"], "off")
        body = {"title": "P", "subject": "CS", "exam_type": "test", "duration_minutes": 20, "groups": [self.g.id],
                "start_at": (timezone.now() + timedelta(days=1)).isoformat(),
                "end_at": (timezone.now() + timedelta(days=2)).isoformat(), "max_score": 10, "passing_score": 5,
                "proctoring": {"face_verify": "block", "snapshots": True, "snapshot_interval": 30}}
        from .models import TeachingAssignment
        TeachingAssignment.objects.get_or_create(teacher=self.teacher, subject_id=self._subject(), group=self.g)
        r = self.client.post("/api/exams/", body, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["proctoring"]["face_verify"], "block")
        bad = self.client.post("/api/exams/", {**body, "proctoring": {"strict": True}}, format="json")
        self.assertEqual(bad.status_code, 400)

    def _subject(self):
        from .models import Subject
        return Subject.objects.get_or_create(name="CS")[0].id

    def test_settings_locked_after_first_attempt(self):
        self.start()
        self.client.force_authenticate(self.teacher)
        r = self.client.patch(f"/api/exams/{self.exam.id}/", {"proctoring": {"face_verify": "block"}}, format="json")
        self.assertEqual(r.status_code, 400)
        same = self.client.patch(f"/api/exams/{self.exam.id}/", {"proctoring": pr.normalize({})}, format="json")
        self.assertEqual(same.status_code, 200)


class IpTests(Stage2Base):
    def test_ip_and_device_recorded_and_forwarded_header_ignored_by_default(self):
        r = self.begin({"client": {"platform": "Win32", "tz": "Asia/Tashkent", "evil": {"a": 1}, "cores": 8}},
                       REMOTE_ADDR="10.1.2.3", HTTP_X_FORWARDED_FOR="8.8.8.8", HTTP_USER_AGENT="Mozilla Chrome/120.0 Windows")
        self.assertEqual(r.status_code, 201)
        c = ClientInfo.objects.get()
        self.assertEqual((c.kind, c.ip), ("start", "10.1.2.3"))
        self.assertEqual(c.meta, {"platform": "Win32", "tz": "Asia/Tashkent", "cores": 8})
        self.assertEqual(Attempt.objects.get().last_ip, "10.1.2.3")

    @override_settings(TRUST_PROXY_HEADERS=True, PROXY_HOPS=1)
    def test_forwarded_header_used_behind_trusted_proxy(self):
        self.begin(REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR="1.2.3.4, 5.6.7.8")
        self.assertEqual(ClientInfo.objects.get().ip, "5.6.7.8")  # последний, добавленный нашим прокси

    def test_ip_change_during_exam_is_logged(self):
        aid = self.begin(REMOTE_ADDR="10.1.2.3").data["attempt_id"]
        r = self.client.put(f"/api/student/attempts/{aid}/answer/", {"question": self.q1.id, "selected": [1]},
                            format="json", REMOTE_ADDR="10.9.9.9")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(AttemptEvent.objects.filter(attempt_id=aid, kind="ip_changed").exists())
        self.assertEqual(ClientInfo.objects.filter(attempt_id=aid, kind="change", ip="10.9.9.9").count(), 1)

    def test_ip_logging_can_be_switched_off(self):
        self.set_cfg(log_ip=False)
        aid = self.begin().data["attempt_id"]
        self.assertEqual(ClientInfo.objects.count(), 0)
        self.client.put(f"/api/student/attempts/{aid}/answer/", {"question": self.q1.id, "selected": [1]},
                        format="json", REMOTE_ADDR="10.9.9.9")
        self.assertFalse(AttemptEvent.objects.exists())

    def test_login_journal(self):
        c = APIClient()
        c.post("/api/auth/login/", {"login": "546251100227", "password": "Passw0rd!x"}, format="json",
               REMOTE_ADDR="10.5.5.5", HTTP_USER_AGENT="Mozilla Firefox/121.0 Linux")
        c.post("/api/auth/login/", {"login": "546251100227", "password": "wrong"}, format="json", REMOTE_ADDR="10.6.6.6")
        rows = list(LoginLog.objects.order_by("id").values_list("ok", "ip", "user__login"))
        self.assertEqual(rows, [(True, "10.5.5.5", "546251100227"), (False, "10.6.6.6", "546251100227")])
        self.client.force_authenticate(self.observer)
        got = self.client.get("/api/proctor/logins/").data["results"]
        self.assertEqual(len(got), 2)
        self.assertIn("Firefox 121", [x["agent"] for x in got][1])
        self.assertEqual(self.client.get("/api/proctor/logins/?ok=0").data["count"], 1)


class FaceGateTests(Stage2Base):
    def test_block_mode_requires_and_checks_face(self):
        self.set_cfg(face_verify="block")
        self.assertEqual(self.begin().data["code"], "face_required")
        self.assertEqual(self.begin({"face": {"image": "!!!"}}).status_code, 400)
        with self.ref():
            bad = self.begin({"face": {"image": IMG, "distance": 0.9}})
            self.assertEqual((bad.status_code, bad.data["code"]), (400, "face_failed"))
            self.assertFalse(Attempt.objects.exists())            # к экзамену не допущен
            self.assertEqual(ProctorSnapshot.objects.filter(attempt=None, matched=False).count(), 1)  # но след остался
            ok = self.begin({"face": {"image": IMG, "distance": 0.3}})
        self.assertEqual(ok.status_code, 201, ok.data)
        a = Attempt.objects.get()
        self.assertEqual(a.face_status, "client_ok")  # без серверной проверки — только слово браузера
        self.assertEqual(ProctorSnapshot.objects.get(matched=True).attempt_id, a.id)

    def test_server_verdict_overrides_browser(self):
        self.set_cfg(face_verify="block")
        with self.ref(), mock.patch("exams.face.compare", return_value={"match": False, "score": 0.1, "faces": 1}):
            r = self.begin({"face": {"image": IMG, "distance": 0.1}})  # браузер «клянётся», что лицо то же
        self.assertEqual(r.status_code, 400)
        with self.ref(), mock.patch("exams.face.compare", return_value={"match": True, "score": 0.8, "faces": 1}):
            r = self.begin({"face": {"image": IMG, "distance": 5}})  # браузер ошибся/отсутствует, сервер подтвердил
        self.assertEqual(r.status_code, 201)
        self.assertEqual(Attempt.objects.get().face_status, "verified")

    def test_two_faces_or_none_fail_on_server(self):
        self.set_cfg(face_verify="block")
        for n in (0, 2):
            with self.ref(), mock.patch("exams.face.compare", return_value={"match": False, "score": 0, "faces": n}):
                self.assertEqual(self.begin({"face": {"image": IMG, "distance": 0.1}}).status_code, 400)

    def test_no_reference_photo(self):
        self.set_cfg(face_verify="block")
        with self.ref(None):
            r = self.begin({"face": {"image": IMG, "distance": 0.1}})
        self.assertEqual(r.data["code"], "face_unverifiable")
        self.set_cfg(face_verify="flag")
        with self.ref(None):
            r = self.begin({"face": {"image": IMG, "distance": 0.1}})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(Attempt.objects.get().face_status, "review")

    def test_flag_mode_lets_in_but_marks(self):
        self.set_cfg(face_verify="flag")
        with self.ref():
            r = self.begin({"face": {"image": IMG, "distance": 0.9}})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(Attempt.objects.get().face_status, "failed")

    def test_lockout_after_repeated_failures(self):
        self.set_cfg(face_verify="block")
        with self.ref():
            for _ in range(pr.MAX_FACE_TRIES):
                self.assertEqual(self.begin({"face": {"image": IMG, "distance": 0.9}}).status_code, 400)
            r = self.begin({"face": {"image": IMG, "distance": 0.1}})
        self.assertEqual((r.status_code, r.data["code"]), (429, "face_locked"))

    def test_strict_threshold(self):
        self.set_cfg(face_verify="block", face_strictness="strict")
        with self.ref():
            self.assertEqual(self.begin({"face": {"image": IMG, "distance": 0.45}}).status_code, 400)
            self.assertEqual(self.begin({"face": {"image": IMG, "distance": 0.35}}).status_code, 201)

    def test_image_validation(self):
        for bad in ("", None, 5, "data:image/png;base64,###", "data:text/html;base64," + base64.b64encode(b"<html>").decode(),
                    base64.b64encode(b"x" * 400_000).decode()):
            with self.assertRaises(pr.ProctorError):
                pr.read_image(bad)
        self.assertEqual(pr.read_image(IMG)[1], "jpg")

    def test_reference_photo_endpoint_only_for_student(self):
        self.client.force_authenticate(self.student)
        with self.ref():
            r = self.client.get("/api/student/reference-photo/")
        self.assertEqual((r.status_code, r["Content-Type"]), (200, "image/jpeg"))
        self.client.force_authenticate(self.teacher)
        self.assertEqual(self.client.get("/api/student/reference-photo/").status_code, 403)


class ReferenceFetchTests(Stage2Base):
    def test_ssrf_guard(self):
        for url in ("http://127.0.0.1/a.jpg", "http://10.0.0.5/a.jpg", "http://169.254.169.254/latest", "file:///etc/passwd",
                    "ftp://example.com/a.jpg", "javascript:alert(1)", "", "http://localhost/x.jpg"):
            self.student.image = url
            self.assertIsNone(pr.fetch_reference(self.student), url)

    @override_settings(REFERENCE_PHOTO_HOSTS=["photos.uni.uz"])
    def test_allow_list(self):
        self.student.image = "https://evil.example.com/a.jpg"
        self.assertIsNone(pr.fetch_reference(self.student))

    def test_public_host_fetch_and_cache(self):
        self.student.image = "https://photos.example.com/a.jpg"
        opener = mock.MagicMock()
        opener.open.return_value.__enter__.return_value.read.return_value = REF
        with mock.patch.object(pr, "_public_host", return_value=True), \
                mock.patch("urllib.request.build_opener", return_value=opener):
            self.assertEqual(pr.fetch_reference(self.student), REF)
            self.assertEqual(pr.fetch_reference(self.student), REF)
        self.assertEqual(opener.open.call_count, 1)  # второй раз из кэша

    def test_non_image_rejected(self):
        self.student.image = "https://photos.example.com/b.jpg"
        opener = mock.MagicMock()
        opener.open.return_value.__enter__.return_value.read.return_value = b"<html>not an image</html>"
        with mock.patch.object(pr, "_public_host", return_value=True), \
                mock.patch("urllib.request.build_opener", return_value=opener):
            self.assertIsNone(pr.fetch_reference(self.student))


class SnapshotTests(Stage2Base):
    def test_disabled_by_default_and_validated(self):
        aid = self.start()
        self.assertEqual(self.snap(aid).status_code, 400)
        self.set_cfg(snapshots=True)
        self.assertEqual(self.client.post(f"/api/student/attempts/{aid}/snapshot/", {"image": "zzz"}, format="json").status_code, 400)
        self.assertEqual(self.snap(aid).status_code, 200)
        s = ProctorSnapshot.objects.get()
        self.assertEqual((s.attempt_id, s.kind), (aid, "periodic"))
        self.assertTrue(Attempt.objects.get(pk=aid).last_heartbeat)

    def test_rate_limited_and_capped(self):
        self.set_cfg(snapshots=True, snapshot_interval=60)
        aid = self.begin().data["attempt_id"]
        self.age_heartbeat(aid, 60)
        self.assertEqual(self.snap(aid).status_code, 200)
        self.assertEqual(self.snap(aid).status_code, 429)  # флуд
        with override_settings(PROCTOR_MAX_SNAPSHOTS=1):
            self.age_heartbeat(aid, 60)
            self.assertEqual(self.snap(aid).status_code, 200)
        self.assertEqual(ProctorSnapshot.objects.count(), 1)  # сверх лимита не копим файлы

    def test_other_students_attempt_and_finished_attempt(self):
        self.set_cfg(snapshots=True)
        aid = self.begin().data["attempt_id"]
        self.client.force_authenticate(self.s2)
        self.assertEqual(self.snap(aid).status_code, 404)
        self.client.force_authenticate(self.student)
        self.client.post(f"/api/student/attempts/{aid}/submit/")
        self.assertEqual(self.snap(aid).status_code, 400)

    def test_face_events_from_browser_count_and_server(self):
        self.set_cfg(snapshots=True, detect_faces=True, snapshot_interval=20)
        aid = self.begin().data["attempt_id"]
        for faces, kind in ((0, "no_face"), (2, "multiple_faces")):
            self.age_heartbeat(aid, 60)
            self.snap(aid, faces=faces)
            self.assertTrue(AttemptEvent.objects.filter(attempt_id=aid, kind=kind).exists(), kind)
        self.age_heartbeat(aid, 60)
        self.snap(aid, faces=1)
        self.assertEqual(AttemptEvent.objects.filter(attempt_id=aid).count(), 2)
        # серверное число лиц главнее слов браузера
        self.age_heartbeat(aid, 60)
        with self.ref(), mock.patch("exams.face.compare", return_value={"match": True, "score": 0.9, "faces": 3}):
            self.snap(aid, faces=1)
        self.assertEqual(AttemptEvent.objects.filter(attempt_id=aid, kind="multiple_faces").count(), 2)

    def test_face_mismatch_during_exam(self):
        self.set_cfg(snapshots=True, face_verify="flag", snapshot_interval=20)
        with self.ref():
            aid = self.begin({"face": {"image": IMG, "distance": 0.2}}).data["attempt_id"]
            self.age_heartbeat(aid, 60)
            self.snap(aid, faces=1, distance=0.9)
        self.assertTrue(AttemptEvent.objects.filter(attempt_id=aid, kind="face_mismatch").exists())
        self.assertFalse(ProctorSnapshot.objects.get(kind="periodic").matched)

    def test_silent_camera_detected_and_strict_blocks_saving(self):
        self.set_cfg(snapshots=True, snapshot_interval=20)
        aid = self.begin().data["attempt_id"]
        self.age_heartbeat(aid, 500)  # камера молчит
        self.assertEqual(self.answer(aid, self.q1, selected=[1]).status_code, 200)  # обычный режим: пускаем, но фиксируем
        self.answer(aid, self.q2, selected=[0])
        self.assertEqual(AttemptEvent.objects.filter(attempt_id=aid, kind="proctor_gap").count(), 1)  # одно событие на провал
        self.set_cfg(snapshots=True, snapshot_interval=20, strict=True)
        r = self.answer(aid, self.q1, selected=[0])
        self.assertEqual((r.status_code, r.data["code"]), (403, "camera_required"))
        self.age_heartbeat(aid, 500)
        self.assertEqual(self.snap(aid).status_code, 200)  # камера вернулась
        self.assertEqual(self.answer(aid, self.q1, selected=[1]).status_code, 200)

    def test_strict_mode_never_blocks_final_submit(self):
        self.set_cfg(snapshots=True, snapshot_interval=20, strict=True)
        aid = self.begin().data["attempt_id"]
        self.age_heartbeat(aid, 500)
        r = self.client.post(f"/api/student/attempts/{aid}/submit/",
                             {"answers": [{"question": self.q1.id, "selected": [1], "ts": 1}]}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertNotEqual(Attempt.objects.get(pk=aid).status, "in_progress")  # сдача прошла несмотря на «молчащую» камеру
        self.assertEqual(Attempt.objects.get(pk=aid).answers.count(), 1)


class EventSettingsTests(Stage2Base):
    def ev(self, aid, kind):
        return self.client.post(f"/api/student/attempts/{aid}/event/", {"kind": kind}, format="json")

    def test_disabled_rules_are_not_counted(self):
        self.set_cfg(tab_switch=False, block_copy=False)
        aid = self.begin().data["attempt_id"]
        for k in ("tab_hidden", "window_blur", "tab_hidden", "copy_attempt"):
            r = self.ev(aid, k)
            self.assertTrue(r.data.get("ignored"), k)
        self.assertFalse(AttemptEvent.objects.exists())
        self.assertEqual(self.ev(aid, "fullscreen_exit").data["violations"], 1)

    def test_custom_violation_limit(self):
        self.set_cfg(max_violations=1)
        aid = self.begin().data["attempt_id"]
        r = self.ev(aid, "tab_hidden")
        self.assertTrue(r.data["terminate"])

    def test_client_cannot_forge_server_events(self):
        aid = self.start()
        for k in ("ip_changed", "proctor_gap", "face_mismatch", "no_face", "multiple_faces", "device_changed"):
            self.assertEqual(self.ev(aid, k).status_code, 400, k)


class ObserverPanelTests(Stage2Base):
    def prepare(self):
        self.set_cfg(snapshots=True, detect_faces=True, face_verify="flag", snapshot_interval=20)
        with self.ref():
            aid = self.begin({"face": {"image": IMG, "distance": 0.9}}, REMOTE_ADDR="10.1.1.1").data["attempt_id"]
            self.age_heartbeat(aid, 60)
            self.snap(aid, faces=2, distance=0.9)
        self.client.force_authenticate(self.s2)
        with self.ref():
            r = self.client.post(f"/api/student/exams/{self.exam.id}/start/", {"face": {"image": IMG, "distance": 0.2}},
                                 format="json", REMOTE_ADDR="10.1.1.1")
        self.assertEqual(r.status_code, 201, r.data)
        return aid

    def test_access_is_limited_to_observer_and_admin(self):
        aid = self.prepare()
        sid = ProctorSnapshot.objects.first().id
        urls = ["/api/proctor/attempts/", f"/api/proctor/attempts/{aid}/", f"/api/proctor/snapshots/{sid}/image/", "/api/proctor/logins/"]
        for who in (self.student, self.teacher, self.t2):  # учитель не видит лица студентов: проверка анонимна
            self.client.force_authenticate(who)
            for u in urls:
                self.assertEqual(self.client.get(u).status_code, 403, (who.role, u))
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(urls[0]).status_code, 401)
        for who in (self.observer, self.admin):
            self.client.force_authenticate(who)
            for u in urls:
                self.assertEqual(self.client.get(u).status_code, 200, (who.role, u))

    def test_list_detail_image_review(self):
        aid = self.prepare()
        self.client.force_authenticate(self.observer)
        rows = self.client.get("/api/proctor/attempts/").data["results"]
        row = next(r for r in rows if r["id"] == aid)
        self.assertEqual((row["face_status"], row["risk"]), ("failed", "high"))
        self.assertTrue(any("несколько лиц" in f for f in row["flags"]))
        self.assertEqual(len(self.client.get("/api/proctor/attempts/?flagged=1").data["results"]), 1)
        d = self.client.get(f"/api/proctor/attempts/{aid}/").data
        self.assertEqual(d["student"]["login"], "546251100227")
        self.assertEqual(len(d["snapshots"]), 2)
        self.assertEqual(d["clients"][0]["ip"], "10.1.1.1")
        self.assertEqual(d["shared_ip"][0]["login"], "546251100228")  # тот же адрес у соседа по экзамену
        self.assertTrue(any(e["kind"] == "multiple_faces" and e["server"] for e in d["events"]))
        img = self.client.get(f"/api/proctor/snapshots/{d['snapshots'][0]['id']}/image/")
        self.assertEqual((img.status_code, img["Content-Type"]), (200, "image/jpeg"))
        self.assertEqual(b"".join(img.streaming_content), JPEG)
        r = self.client.post(f"/api/proctor/attempts/{aid}/review/", {"decision": "suspicious", "note": "ок?"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.client.get("/api/proctor/attempts/?review=suspicious").data["results"][0]["id"], aid)
        self.assertEqual(self.client.post(f"/api/proctor/attempts/{aid}/review/", {"decision": "banana"}, format="json").status_code, 400)
        from .models import AuditLog
        self.assertTrue(AuditLog.objects.filter(action="proctor_review").exists())
        self.assertTrue(AuditLog.objects.filter(action="proctor_viewed").exists())  # просмотр чужих снимков пишется в журнал

    def test_gap_report(self):
        aid = self.prepare()
        Attempt.objects.filter(pk=aid).update(started_at=timezone.now() - timedelta(hours=1))
        ProctorSnapshot.objects.all().update(created_at=timezone.now() - timedelta(minutes=50))
        self.client.force_authenticate(self.observer)
        gaps = self.client.get(f"/api/proctor/attempts/{aid}/").data["gaps"]
        self.assertTrue(gaps and gaps[-1]["seconds"] > 1000)


class PurgeTests(Stage2Base):
    def test_purge_removes_old_files(self):
        self.set_cfg(snapshots=True)
        aid = self.begin().data["attempt_id"]
        self.snap(aid)
        s = ProctorSnapshot.objects.get()
        path = s.image.path
        import os
        self.assertTrue(os.path.exists(path))
        ProctorSnapshot.objects.filter(pk=s.pk).update(created_at=timezone.now() - timedelta(days=200))
        call_command("purge_proctoring", "--days", "90", verbosity=0)
        self.assertFalse(ProctorSnapshot.objects.exists())
        self.assertFalse(os.path.exists(path))
