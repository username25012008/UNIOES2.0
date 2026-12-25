from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.test import override_settings
from django.utils import timezone

from .appeal_window import appeal_deadline
from .models import Appeal, Attempt, AttemptEvent
from .test_flow import FlowBase
from . import views_flow

TZ = ZoneInfo("Asia/Tashkent")


class AppealDayTests(FlowBase):
    def done(self):
        aid = self.start()
        self.client.post(f"/api/student/attempts/{aid}/submit/")
        return aid

    def appeal(self, aid):
        return self.client.post("/api/student/appeals/", {"attempt": aid, "questions": [self.q1.id],
                                                          "category": "wrong_answer", "text": "x"}, format="json")

    def test_deadline_is_midnight_tashkent_of_exam_day(self):
        a = Attempt(submitted_at=datetime(2026, 12, 20, 23, 59, tzinfo=TZ), deadline=timezone.now())
        self.assertEqual(appeal_deadline(a), datetime(2026, 12, 21, 0, 0, tzinfo=TZ))
        a.submitted_at = datetime(2026, 12, 20, 0, 1, tzinfo=TZ)
        self.assertEqual(appeal_deadline(a), datetime(2026, 12, 21, 0, 0, tzinfo=TZ))
        # 19:30 UTC — это уже 00:30 следующего дня в Ташкенте
        a.submitted_at = datetime(2026, 12, 20, 19, 30, tzinfo=ZoneInfo("UTC"))
        self.assertEqual(appeal_deadline(a), datetime(2026, 12, 22, 0, 0, tzinfo=TZ))

    def test_same_day_accepted_next_day_refused(self):
        aid = self.done()
        self.assertEqual(self.appeal(aid).status_code, 201)
        a = Attempt.objects.get(pk=aid)
        Appeal.objects.all().delete()
        # сдано «вчера» → срок вышел
        Attempt.objects.filter(pk=aid).update(submitted_at=timezone.now() - timedelta(days=1, hours=1))
        r = self.appeal(aid)
        self.assertEqual(r.status_code, 400)
        self.assertIn("24:00", r.data["detail"])

    @override_settings(APPEAL_SAME_DAY=False, APPEAL_WINDOW_DAYS=7)
    def test_old_window_mode_still_available(self):
        aid = self.done()
        Attempt.objects.filter(pk=aid).update(submitted_at=timezone.now() - timedelta(days=3))
        self.assertEqual(self.appeal(aid).status_code, 201)

    def test_results_expose_deadline_and_hide_question_text(self):
        aid = self.done()
        rows = self.client.get("/api/student/results/").data
        rows = rows["results"] if isinstance(rows, dict) else rows
        self.assertTrue(rows[0]["appeal_until"])
        d = self.client.get(f"/api/student/results/{aid}/").data
        self.assertTrue(d["questions"])
        for q in d["questions"]:
            self.assertEqual(set(q), {"id", "n"})  # номера есть, текста вопроса нет


class OfflineTests(FlowBase):
    def answer_put(self, aid, q, sel, ts):
        return self.client.put(f"/api/student/attempts/{aid}/answer/", {"question": q.id, "selected": sel, "ts": ts}, format="json")

    def expire(self, aid, seconds_ago, last_seen_before_deadline):
        """Дедлайн был seconds_ago секунд назад; последний контакт — за last_seen_before_deadline секунд до него."""
        dl = timezone.now() - timedelta(seconds=seconds_ago)
        Attempt.objects.filter(pk=aid).update(deadline=dl, last_seen=dl - timedelta(seconds=last_seen_before_deadline))

    def test_answers_after_outage_are_accepted_once_and_flagged(self):
        aid = self.start()
        self.expire(aid, seconds_ago=60, last_seen_before_deadline=300)  # пропала связь за 5 минут до конца
        self.assertEqual(self.answer_put(aid, self.q1, [1], 100).status_code, 200)
        self.assertEqual(self.answer_put(aid, self.q2, [0], 101).status_code, 200)
        self.assertEqual(AttemptEvent.objects.filter(attempt_id=aid, kind="late_sync").count(), 1)
        r = self.client.post(f"/api/student/attempts/{aid}/submit/", {"answers": [
            {"question": self.q1.id, "selected": [1], "ts": 200}]}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Attempt.objects.get(pk=aid).answers.count(), 2)

    def test_student_who_stayed_online_cannot_answer_late(self):
        aid = self.start()
        self.expire(aid, seconds_ago=60, last_seen_before_deadline=2)  # был на связи до самого конца
        self.assertEqual(self.answer_put(aid, self.q1, [1], 100).status_code, 400)

    def test_grace_window_is_limited(self):
        aid = self.start()
        self.expire(aid, seconds_ago=60 * 6, last_seen_before_deadline=300)  # 6 мин > OFFLINE_GRACE_MINUTES=5
        self.assertEqual(self.answer_put(aid, self.q1, [1], 100).status_code, 400)

    def test_late_save_does_not_refresh_contact_evidence(self):
        aid = self.start()
        self.expire(aid, seconds_ago=30, last_seen_before_deadline=300)
        for ts in (1, 2, 3):
            self.assertEqual(self.answer_put(aid, self.q1, [1], ts).status_code, 200)  # последующие тоже проходят

    def test_expired_attempt_waits_for_sync_then_is_finalized(self):
        aid = self.start()
        self.expire(aid, seconds_ago=60, last_seen_before_deadline=300)
        self.assertEqual(views_flow.finalize_expired(), 0)  # ждём ответы с устройства
        self.assertEqual(Attempt.objects.get(pk=aid).status, "in_progress")
        self.expire(aid, seconds_ago=60 * 6, last_seen_before_deadline=300)
        self.assertEqual(views_flow.finalize_expired(), 1)  # окно закрылось
        self.assertNotEqual(Attempt.objects.get(pk=aid).status, "in_progress")

    def test_expired_attempt_with_fresh_contact_is_finalized_immediately(self):
        aid = self.start()
        self.expire(aid, seconds_ago=60, last_seen_before_deadline=1)
        self.assertEqual(views_flow.finalize_expired(), 1)

    def test_reload_after_deadline_keeps_attempt_open_during_grace(self):
        aid = self.start()
        self.expire(aid, seconds_ago=30, last_seen_before_deadline=300)
        r = self.client.get(f"/api/student/attempts/{aid}/")
        self.assertEqual(r.data["status"], "in_progress")
        self.assertEqual(r.data["remaining"], 0)

    def test_normal_saves_refresh_last_seen(self):
        aid = self.start()
        Attempt.objects.filter(pk=aid).update(last_seen=timezone.now() - timedelta(minutes=5))
        self.answer_put(aid, self.q1, [1], 1)
        self.assertLess(timezone.now() - Attempt.objects.get(pk=aid).last_seen, timedelta(seconds=5))


class ExtendTests(FlowBase):
    def setUp(self):
        super().setUp()
        from users.models import User
        self.obs = User.objects.create_user(login="100000000002", password="Passw0rd!x", role="observer", full_name="Obs")

    def test_extend_one_and_all(self):
        aid = self.start()
        before = Attempt.objects.get(pk=aid).deadline
        self.client.force_authenticate(self.obs)
        self.assertEqual(self.client.post(f"/api/proctor/attempts/{aid}/extend/", {"minutes": 10}, format="json").status_code, 400)  # нет причины
        self.assertEqual(self.client.post(f"/api/proctor/attempts/{aid}/extend/", {"minutes": 99, "reason": "свет"}, format="json").status_code, 400)
        r = self.client.post(f"/api/proctor/attempts/{aid}/extend/", {"minutes": 10, "reason": "отключили свет"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        a = Attempt.objects.get(pk=aid)
        self.assertEqual((a.deadline - before, a.extra_minutes), (timedelta(minutes=10), 10))
        self.assertTrue(AttemptEvent.objects.filter(attempt=a, kind="time_extended").exists())
        live = self.client.get("/api/proctor/live-exams/").data
        self.assertEqual(live[0]["in_progress"], 1)
        r = self.client.post(f"/api/proctor/exams/{self.exam.id}/extend/", {"minutes": 5, "reason": "сбой сети"}, format="json")
        self.assertEqual(r.data["extended"], 1)
        self.assertEqual(Attempt.objects.get(pk=aid).extra_minutes, 15)
        from .models import AuditLog
        self.assertEqual(AuditLog.objects.filter(action__startswith="time_extended").count(), 2)

    def test_total_cap_and_roles(self):
        aid = self.start()
        self.client.force_authenticate(self.obs)
        for _ in range(3):
            self.assertEqual(self.client.post(f"/api/proctor/attempts/{aid}/extend/", {"minutes": 60, "reason": "авария"}, format="json").status_code, 200)
        self.assertEqual(self.client.post(f"/api/proctor/attempts/{aid}/extend/", {"minutes": 1, "reason": "ещё"}, format="json").status_code, 400)
        for who in (self.student, self.teacher):
            self.client.force_authenticate(who)
            self.assertEqual(self.client.post(f"/api/proctor/attempts/{aid}/extend/", {"minutes": 5, "reason": "хочу"}, format="json").status_code, 403)

    def test_cannot_extend_finished(self):
        aid = self.start()
        self.client.post(f"/api/student/attempts/{aid}/submit/")
        self.client.force_authenticate(self.obs)
        self.assertEqual(self.client.post(f"/api/proctor/attempts/{aid}/extend/", {"minutes": 5, "reason": "ошибка"}, format="json").status_code, 400)


class ListPerformanceTests(FlowBase):
    """Число SQL-запросов в списке экзаменов не растёт вместе с числом экзаменов (нет N+1)."""

    def make_exams(self, n):
        from .models import Exam, Question
        for i in range(n):
            e = Exam.objects.create(teacher=self.teacher, title=f"E{i}", subject="CS", duration_minutes=10,
                                    start_at=self.exam.start_at, end_at=self.exam.end_at, max_score=10, passing_score=5)
            e.groups.add(self.g)
            Question.objects.bulk_create([Question(exam=e, text=f"q{j}", question_type="single", options=["a", "b"],
                                                   correct_answers=[0], points=1, order=j) for j in range(8)])

    def queries(self, **params):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        self.client.force_authenticate(self.teacher)
        with CaptureQueriesContext(connection) as ctx:
            r = self.client.get("/api/exams/", params)
        self.assertEqual(r.status_code, 200)
        return len(ctx), r.data

    def test_query_count_is_flat_and_paginated(self):
        self.make_exams(3)
        few, _ = self.queries(page_size=100)
        self.make_exams(40)
        many, data = self.queries(page_size=100)
        self.assertEqual(data["count"], 44)
        self.assertEqual(len(data["results"]), 44)
        self.assertLessEqual(many, few + 1, f"запросов: {few} → {many}: похоже на N+1")
        _, page = self.queries()  # по умолчанию 20 на страницу
        self.assertEqual((len(page["results"]), page["count"]), (20, 44))
        _, page3 = self.queries(page=3)
        self.assertEqual(len(page3["results"]), 4)
