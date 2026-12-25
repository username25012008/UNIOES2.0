import io

import openpyxl

from django.core.files.uploadedfile import SimpleUploadedFile

from users.models import Role

from .models import Attempt, BankQuestion, Exam, ExamVariant, Group, Question, QuestionBank, TeachingAssignment
from .test_flow import FlowBase, mk
from django.utils import timezone
from datetime import timedelta


def qdata(text, lvl="easy", **kw):
    return {"text": text, "question_type": "single", "options": ["a", "b", "c"], "correct_answers": [1],
            "points": 1, "difficulty": lvl, **kw}


class BankBase(FlowBase):
    def setUp(self):
        super().setUp()
        # экзамен для сборки: пустой, неопубликованный, лимит 20 баллов
        self.exam.questions.all().delete()
        self.exam.status, self.exam.max_score, self.exam.passing_score = "draft", 20, 10
        self.exam.save()
        self.client.force_authenticate(self.teacher)
        self.bank = self.client.post("/api/banks/", {"title": "Базы данных", "subject": "CS"}, format="json").data["id"]

    def fill(self, easy=12, medium=9, hard=4):
        for lvl, n in (("easy", easy), ("medium", medium), ("hard", hard)):
            for i in range(n):
                r = self.client.post(f"/api/banks/{self.bank}/questions/", qdata(f"{lvl}{i}", lvl), format="json")
                self.assertEqual(r.status_code, 201, r.data)

    def build(self, **over):
        body = {"bank": self.bank, "variants": 3, "counts": {"easy": 5, "medium": 3, "hard": 1},
                "points": {"easy": 1, "medium": 2, "hard": 9}, **over}
        return self.client.post(f"/api/exams/{self.exam.id}/from-bank/", body, format="json")


class BankTests(BankBase):
    def test_bank_holds_more_questions_than_exam_limit(self):
        self.fill()
        row = self.client.get("/api/banks/").data[0]
        self.assertEqual((row["total"], row["counts"]), (25, {"easy": 12, "medium": 9, "hard": 4}))
        self.assertGreater(row["total"], self.exam.max_score)

    def test_bank_is_private_to_owner(self):
        self.client.force_authenticate(self.t2)
        self.assertEqual(self.client.get("/api/banks/").data, [])
        self.assertEqual(self.client.get(f"/api/banks/{self.bank}/questions/").status_code, 404)
        self.client.force_authenticate(self.student)
        self.assertEqual(self.client.get("/api/banks/").status_code, 403)

    def test_question_validation_same_as_exam(self):
        r = self.client.post(f"/api/banks/{self.bank}/questions/", qdata("x", correct_answers=[7]), format="json")
        self.assertEqual(r.status_code, 400)
        r = self.client.post(f"/api/banks/{self.bank}/questions/", qdata("x", options=["only"]), format="json")
        self.assertEqual(r.status_code, 400)

    def test_edit_delete_filter(self):
        self.fill(2, 1, 0)
        qid = self.client.get(f"/api/banks/{self.bank}/questions/?difficulty=medium").data["results"][0]["id"]
        self.assertEqual(self.client.patch(f"/api/banks/{self.bank}/questions/{qid}/", {"points": 4}, format="json").data["points"], 4)
        self.assertEqual(self.client.delete(f"/api/banks/{self.bank}/questions/{qid}/").status_code, 204)
        self.assertEqual(self.client.get(f"/api/banks/{self.bank}/questions/").data["count"], 2)

    def test_template_and_excel_import_into_bank(self):
        r = self.client.get("/api/banks/template/")
        self.assertEqual(r.status_code, 200)
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["text", "type", "difficulty", "points", "options", "correct"])
        ws.append(["Q1", "single", "easy", 1, "a|b|c", "2"])
        ws.append(["Q2", "multiple", "hard", 3, "a|b|c|d", "1,3"])
        buf = io.BytesIO()
        wb.save(buf)
        f = SimpleUploadedFile("q.xlsx", buf.getvalue())
        r = self.client.post(f"/api/banks/{self.bank}/import/", {"file": f}, format="multipart")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["imported"], 2)
        self.assertEqual(BankQuestion.objects.filter(bank_id=self.bank).count(), 2)

    def test_bad_import_saves_nothing(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["text", "type", "difficulty", "points", "options", "correct"])
        ws.append(["ok", "single", "easy", 1, "a;b", "1"])
        ws.append(["bad", "single", "easy", 1, "a;b", "9"])
        buf = io.BytesIO()
        wb.save(buf)
        r = self.client.post(f"/api/banks/{self.bank}/import/", {"file": SimpleUploadedFile("q.xlsx", buf.getvalue())}, format="multipart")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(BankQuestion.objects.count(), 0)

    def test_copy_exam_questions_to_bank(self):
        Question.objects.create(exam=self.exam, text="t", options=["a", "b"], correct_answers=[0], points=1, order=1)
        r = self.client.post(f"/api/banks/{self.bank}/from-exam/{self.exam.id}/")
        self.assertEqual((r.status_code, r.data["copied"]), (201, 1))


class BuildExamTests(BankBase):
    def test_dry_run_shows_sample_and_changes_nothing(self):
        self.fill()
        r = self.build(dry_run=True)
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(len(r.data["sample"]), 9)
        self.assertEqual(sum(q["points"] for q in r.data["sample"]), 20)
        self.assertEqual(self.exam.questions.count(), 0)

    def test_build_copies_pool_and_makes_shared_variants(self):
        self.fill(15, 12, 3)
        r = self.build()
        self.assertEqual(r.status_code, 201, r.data)
        e = Exam.objects.get(pk=self.exam.id)
        self.assertEqual((e.use_variants, e.variant_count), (True, 3))
        # в пул берётся столько, сколько нужно на 3 варианта и позволяет база; баллы задал преподаватель, а не база
        self.assertEqual(e.questions.count(), 27)  # 3 варианта × (5+3+1) разных вопросов
        self.assertEqual(set(e.questions.filter(difficulty="hard").values_list("points", flat=True)), {9})
        sets = {tuple(v.question_ids) for v in e.variants.all()}
        self.assertEqual(len(sets), 2)  # 2 студента в группе, 3 варианта: выдано два разных
        a, b = list(sets)
        self.assertFalse(set(a) & set(b))  # вопросов хватает: варианты не пересекаются
        self.assertTrue(all(len(x) == 9 for x in sets))

    def test_points_must_match_limit(self):
        self.fill()
        r = self.build(points={"easy": 1, "medium": 2, "hard": 5})
        self.assertEqual(r.status_code, 400)
        self.assertIn("максимальному баллу", r.data["detail"])

    def test_not_enough_in_bank(self):
        self.fill(3, 3, 1)
        r = self.build()
        self.assertEqual(r.status_code, 400)
        self.assertIn("только 3", r.data["detail"])

    def test_pool_limited_by_bank_still_works_with_repeats(self):
        self.fill(6, 4, 2)  # на 3 варианта не хватит уникальных, но на один хватает
        r = self.build()
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(self.exam.questions.count(), 12)

    def test_cannot_rebuild_after_attempts_or_when_published(self):
        self.fill()
        self.assertEqual(self.build().status_code, 201)
        self.exam.status = "published"
        self.exam.save()
        self.assertEqual(self.build().status_code, 400)
        self.exam.status = "draft"
        self.exam.save()
        self.assertEqual(self.build(dry_run=True).status_code, 200)  # просмотр всегда можно

    def test_other_teacher_cannot_use_my_bank_or_exam(self):
        self.fill()
        self.client.force_authenticate(self.t2)
        self.assertEqual(self.build().status_code, 404)

    def test_student_gets_variant_of_right_size_and_shared_count(self):
        self.fill()
        self.build()
        Exam.objects.filter(pk=self.exam.id).update(status="published")
        aid = self.start()
        qs = self.client.get(f"/api/student/attempts/{aid}/").data["questions"]
        self.assertEqual(len(qs), 9)
        late = mk("546251100229", "student", edu_group="SWE25-201")  # студента добавили позже
        aid2 = self.start(late)
        self.assertEqual(len(self.client.get(f"/api/student/attempts/{aid2}/").data["questions"]), 9)
        self.assertEqual(len({tuple(v.question_ids) for v in ExamVariant.objects.filter(exam=self.exam)}), 2)  # выдано столько вариантов, сколько студентов

    def test_sample_endpoint(self):
        self.fill()
        self.build()
        r = self.client.get(f"/api/exams/{self.exam.id}/sample-variant/")
        self.assertEqual((r.data["total_points"], len(r.data["sample"])), (20, 9))
        self.assertEqual(r.data["sample"][0]["n"], 1)

    def test_personal_mode_zero_variants(self):
        self.fill()
        r = self.build(variants=0)
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(Exam.objects.get(pk=self.exam.id).variant_count, 0)


class GradingByGroupTests(FlowBase):
    def setUp(self):
        super().setUp()
        self.exam.exam_type = "written"
        self.exam.save()
        self.q1.question_type, self.q1.options, self.q1.correct_answers = "written", [], []
        self.q1.points = 10
        self.q1.save()
        self.q2.delete()
        self.g2 = Group.objects.create(name="SWE25-202")
        self.other = mk("546251100300", "student", edu_group="SWE25-202")
        self.exam.groups.add(self.g2)
        TeachingAssignment  # noqa: B018

    def submit(self, user):
        aid = self.start(user)
        self.answer(aid, self.q1, text="Ответ")
        self.client.post(f"/api/student/attempts/{aid}/submit/")
        return aid

    def test_groups_list_and_works_per_group(self):
        a1, a2 = self.submit(self.student), self.submit(self.other)
        self.client.force_authenticate(self.teacher)
        groups = {g["group"]: g for g in self.client.get("/api/teacher/grading/groups/").data}
        self.assertEqual(groups["SWE25-201"]["waiting"], 1)
        self.assertEqual(groups["SWE25-202"]["waiting"], 1)
        rows = self.client.get("/api/teacher/grading/?group=swe25-201").data
        self.assertEqual([r["id"] for r in rows], [a1])
        self.assertEqual(rows[0]["student"], self.student.full_name)
        # оценили — группа переехала в «проверено»
        r = self.client.post("/api/teacher/grading/", {"attempt": a1, "grades": [{"id": rows[0]["answers"][0]["id"], "points": 7}]}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        groups = {g["group"]: g for g in self.client.get("/api/teacher/grading/groups/").data}
        self.assertEqual((groups["SWE25-201"]["waiting"], groups["SWE25-201"]["graded"]), (0, 1))
        done = self.client.get("/api/teacher/grading/?group=SWE25-201&status=final").data
        self.assertEqual((done[0]["score"], done[0]["answers"][0]["points"]), (7, 7))

    def test_other_teacher_sees_nothing(self):
        self.submit(self.student)
        self.client.force_authenticate(self.t2)
        self.assertEqual(self.client.get("/api/teacher/grading/groups/").data, [])
        self.assertEqual(self.client.get("/api/teacher/grading/?group=SWE25-201").data, [])

    def test_blind_grading_hides_names_for_variant_exams(self):
        aid = self.submit(self.student)
        Exam.objects.filter(pk=self.exam.id).update(use_variants=True)
        self.client.force_authenticate(self.teacher)
        rows = self.client.get("/api/teacher/grading/?group=SWE25-201").data
        self.assertEqual(rows[0]["student"], f"Работа № {aid}")
        self.assertNotIn(self.student.full_name, str(rows))

    def test_bad_status_rejected(self):
        self.client.force_authenticate(self.teacher)
        self.assertEqual(self.client.get("/api/teacher/grading/?status=x").status_code, 400)
