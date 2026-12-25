import json
from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from rest_framework.test import APIClient

from .models import Answer, Appeal, Attempt, Exam, ExamVariant, Group, Question
from .test_flow import FlowBase, mk
from .variants import generate


class LoginIdTests(FlowBase):
    def test_login_field_and_legacy_alias(self):
        c = APIClient()
        r = c.post("/api/auth/login/", {"login": "546251100227", "password": "Passw0rd!x"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["user"]["login"], "546251100227")
        r = c.post("/api/auth/login/", {"student_id": "100000000001", "password": "Passw0rd!x"}, format="json")
        self.assertEqual((r.status_code, r.data["user"]["role"]), (200, "teacher"))  # один вход для всех ролей
        for bad in ("12345", "abcdefghijkl", ""):
            self.assertEqual(c.post("/api/auth/login/", {"login": bad, "password": "x"}, format="json").status_code, 400)


class ServerClockTests(FlowBase):
    def test_remaining_comes_from_server_and_future_exam_is_refused(self):
        aid = self.start()
        self.client.force_authenticate(self.student)
        r = self.answer(aid, self.q1, selected=[1])
        self.assertTrue(0 < r.data["remaining"] <= 30 * 60)
        got = self.client.get(f"/api/student/attempts/{aid}/").data
        self.assertIn("server_time", got)
        Attempt.objects.filter(pk=aid).update(deadline=timezone.now() + timedelta(seconds=90))
        self.assertTrue(60 < self.client.get(f"/api/student/attempts/{aid}/").data["remaining"] <= 90)
        # будущий экзамен: клиентские часы значения не имеют, сервер отказывает
        Exam.objects.filter(pk=self.exam.pk).update(start_at=timezone.now() + timedelta(hours=2))
        Attempt.objects.filter(pk=aid).delete() if False else None
        r = self.client.post(f"/api/student/exams/{self.exam.id}/start/", HTTP_DATE="Mon, 01 Jan 2035 00:00:00 GMT")
        self.assertEqual(r.status_code, 200)  # активная попытка уже есть
        self.client.force_authenticate(self.s2)
        self.assertEqual(self.client.post(f"/api/student/exams/{self.exam.id}/start/").status_code, 400)
        row = self.client.get("/api/student/exams/").data[0]
        self.assertEqual(row["state"], "upcoming")
        self.assertTrue(7000 < row["starts_in"] <= 7200)

    def test_late_save_rejected_by_server(self):
        aid = self.start()
        Attempt.objects.filter(pk=aid).update(deadline=timezone.now() - timedelta(minutes=5))
        self.assertEqual(self.answer(aid, self.q1, selected=[1]).status_code, 400)


class MatrixTests(FlowBase):
    def test_matrix_latex_is_stored_verbatim(self):
        self.client.force_authenticate(self.teacher)
        ex = Exam.objects.create(teacher=self.teacher, title="M", subject="Math", start_at=timezone.now(),
                                 end_at=timezone.now() + timedelta(days=1))
        text = "Найдите $$\\begin{pmatrix} 1 & 2 \\\\ 3 & 4 \\end{pmatrix} \\cdot \\vec{v}$$"
        r = self.client.post(f"/api/exams/{ex.id}/questions/", {
            "text": text, "question_type": "single", "options": ["$\\begin{bmatrix}1\\\\2\\end{bmatrix}$", "$0$"],
            "correct_answers": [0], "points": 1}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(Question.objects.get(pk=r.data["id"]).text, text)


class BlindTests(FlowBase):
    def setUp(self):
        super().setUp()
        self.exam.questions.all().delete()
        for lv in ("easy", "medium"):
            for i in range(3):
                Question.objects.create(exam=self.exam, text=f"{lv}{i}", options=["a", "b"], correct_answers=[0],
                                        difficulty=lv, points=5 if lv == "easy" else 5, order=1)
        Exam.objects.filter(pk=self.exam.pk).update(status="draft")
        self.exam.refresh_from_db()
        generate(self.exam, {"easy": 1, "medium": 1}, True)
        Exam.objects.filter(pk=self.exam.pk).update(status="published")

    def test_teacher_cannot_see_assignment_admin_can(self):
        self.client.force_authenticate(self.teacher)
        d = self.client.get(f"/api/exams/{self.exam.id}/variants/").data
        self.assertEqual((d["variants"], d["hidden_assignment"]), ([], True))
        self.assertNotIn("question_ids", json.dumps(d))
        self.client.force_authenticate(self.admin)
        d = self.client.get(f"/api/exams/{self.exam.id}/variants/").data
        self.assertEqual(len(d["variants"]), 2)

    def test_grading_is_anonymous_for_variant_exams(self):
        Exam.objects.filter(pk=self.exam.pk).update(exam_type="written")
        for q in self.exam.questions.all():
            Question.objects.filter(pk=q.pk).update(question_type="written", options=[], correct_answers=[])
        self.client.force_authenticate(self.student)
        aid = self.client.post(f"/api/student/exams/{self.exam.id}/start/").data["attempt_id"]
        qid = ExamVariant.objects.get(exam=self.exam, student=self.student).question_ids[0]
        self.client.put(f"/api/student/attempts/{aid}/answer/", {"question": qid, "text": "ответ"}, format="json")
        self.client.post(f"/api/student/attempts/{aid}/submit/")
        self.client.force_authenticate(self.teacher)
        rows = self.client.get("/api/teacher/grading/").data
        self.assertEqual(len(rows), 1)
        self.assertNotIn(self.student.full_name, json.dumps(rows, ensure_ascii=False, default=str))
        self.assertEqual(rows[0]["student"], f"Работа № {aid}")


class InExamAppealTests(FlowBase):
    def appeal(self, aid, q, **kw):
        self.client.force_authenticate(self.student)
        body = {"attempt": aid, "questions": [q.id], "category": "wrong_question", "text": "Вопрос некорректный", **kw}
        return self.client.post("/api/student/appeals/", body, format="json")

    def chain(self, pid, full=True):
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.post("/api/admin/appeals/", {"id": pid, "action": "forward"}, format="json").status_code, 200)
        self.client.force_authenticate(self.teacher)
        r = self.client.post("/api/teacher/appeals/", {"id": pid, "accept": True, "decision": "Вопрос ошибочный", "full_credit": full}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.post("/api/admin/appeals/", {"id": pid, "action": "approve"}, format="json").status_code, 200)

    def test_in_exam_appeal_full_credit_applied_at_finish(self):
        aid = self.start()
        self.answer(aid, self.q1, selected=[0])  # неверно
        self.answer(aid, self.q2, selected=[0, 2])  # верно: 5
        pid = self.appeal(aid, self.q1).data["id"]
        self.assertEqual(self.appeal(aid, self.q1).status_code, 400)  # по вопросу уже подана
        self.assertEqual(self.appeal(aid, self.q2, category="other").status_code, 201)  # другая — можно
        self.chain(pid)  # экзамен продолжается
        self.client.force_authenticate(self.student)
        self.client.post(f"/api/student/attempts/{aid}/submit/")
        a = Attempt.objects.get(pk=aid)
        self.assertEqual(a.final_score, 10)  # q1 засчитан полностью, q2 верно
        self.assertEqual(Answer.objects.get(attempt=a, question=self.q1).feedback, "Засчитано по апелляции")

    def test_credit_for_unanswered_and_for_finished_attempt(self):
        aid = self.start()
        self.answer(aid, self.q2, selected=[0, 2])
        pid = self.appeal(aid, self.q1).data["id"]  # q1 не отвечен
        self.client.post(f"/api/student/attempts/{aid}/submit/")
        self.assertEqual(Attempt.objects.get(pk=aid).final_score, 5)
        self.chain(pid)  # апелляция решена уже после сдачи
        a = Attempt.objects.get(pk=aid)
        self.assertEqual((a.final_score, a.original_score), (10, 5))
        self.chain_again_is_safe = True

    def test_full_credit_requires_accept_and_questions(self):
        aid = self.finish()
        self.client.force_authenticate(self.student)
        pid = self.client.post("/api/student/appeals/", {"attempt": aid, "category": "other", "text": "x"}, format="json").data["id"]
        self.client.force_authenticate(self.admin)
        self.client.post("/api/admin/appeals/", {"id": pid, "action": "forward"}, format="json")
        self.client.force_authenticate(self.teacher)
        r = self.client.post("/api/teacher/appeals/", {"id": pid, "accept": True, "decision": "ok", "full_credit": True}, format="json")
        self.assertEqual(r.status_code, 400)  # нет конкретных вопросов
        r = self.client.post("/api/teacher/appeals/", {"id": pid, "accept": False, "decision": "ok", "full_credit": "yes"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_in_exam_appeal_needs_question_and_open_time(self):
        aid = self.start()
        self.client.force_authenticate(self.student)
        r = self.client.post("/api/student/appeals/", {"attempt": aid, "category": "wrong_question", "text": "x"}, format="json")
        self.assertEqual(r.status_code, 400)
        Attempt.objects.filter(pk=aid).update(deadline=timezone.now() - timedelta(minutes=1))
        self.assertEqual(self.appeal(aid, self.q1).status_code, 400)


class LengthLintTests(FlowBase):
    def test_serializer_and_import_warnings(self):
        long = "Это очень длинный правильный вариант ответа, который сразу выделяется"
        self.client.force_authenticate(self.teacher)
        ex = Exam.objects.create(teacher=self.teacher, title="L", subject="CS", start_at=timezone.now(),
                                 end_at=timezone.now() + timedelta(days=1))
        r = self.client.post(f"/api/exams/{ex.id}/questions/", {"text": "q", "question_type": "single",
                             "options": ["короткий", long, "средний вариант"], "correct_answers": [1], "points": 1}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(len(r.data["warnings"]), 1)
        self.assertIn("вариант 2", r.data["warnings"][0])
        ok = self.client.post(f"/api/exams/{ex.id}/questions/", {"text": "q", "question_type": "single",
                              "options": ["аааааааа", "бббббббб", "вв"], "correct_answers": [0], "points": 1}, format="json")
        self.assertEqual(ok.data["warnings"], [])
        rows = [{"text": "q", "options": ["a", long, "b"], "correct": [2]}, {"text": "q2", "options": ["aa", "bb", "cc"], "correct": [1]}]
        up = SimpleUploadedFile("q.json", json.dumps(rows).encode())
        r = self.client.post(f"/api/exams/{ex.id}/questions/import/", {"file": up}, format="multipart")
        self.assertEqual((r.status_code, r.data["warnings_total"]), (201, 1))
        self.assertTrue(r.data["warnings"][0].startswith("Строка 1"))
