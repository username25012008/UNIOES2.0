from django.test import override_settings

from users.models import Role

from .models import Attempt, AuditLog, RollCall
from .test_flow import FlowBase, mk


class DayOfExamBase(FlowBase):
    def setUp(self):
        super().setUp()
        self.observer = mk("100000000007", "observer")
        self.exam.proctoring = {"entry_code": True}
        self.exam.save()

    def sheet(self, user=None):
        self.client.force_authenticate(user or self.observer)
        return self.client.get(f"/api/roll/exams/{self.exam.id}/")

    def code(self):
        return self.sheet().data["codes"][0]["code"]

    def try_start(self, user=None, **body):
        self.client.force_authenticate(user or self.student)
        return self.client.post(f"/api/student/exams/{self.exam.id}/start/", body, format="json")


class EntryCodeTests(DayOfExamBase):
    def test_observer_gets_code_per_group_and_format(self):
        codes = self.sheet().data["codes"]
        self.assertEqual(len(codes), 1)
        self.assertEqual(codes[0]["group"], "SWE25-201")
        self.assertRegex(codes[0]["code"], r"^[A-HJKMNP-Z2-9]{6}$")
        self.assertEqual(self.code(), codes[0]["code"])  # код стабилен между запросами

    def test_start_requires_code(self):
        r = self.try_start()
        self.assertEqual((r.status_code, r.data["code"]), (400, "entry_code_required"))
        r = self.try_start(entry_code="AAAAAA")
        self.assertEqual((r.status_code, r.data["code"]), (400, "entry_code_invalid"))
        self.assertFalse(Attempt.objects.exists())

    def test_right_code_lets_in_any_case_and_spaces(self):
        c = self.code()
        r = self.try_start(entry_code=f" {c[:3].lower()}-{c[3:].lower()} ")
        self.assertEqual(r.status_code, 201, r.data)

    def test_resume_needs_no_code(self):
        c = self.code()
        self.assertEqual(self.try_start(entry_code=c).status_code, 201)
        self.assertEqual(self.try_start().status_code, 200)  # вернулся после сбоя света

    def test_other_group_code_does_not_work(self):
        from .models import Group
        g2 = Group.objects.create(name="SWE25-202")
        self.exam.groups.add(g2)
        codes = {c["group"]: c["code"] for c in self.sheet().data["codes"]}
        self.assertEqual(len(set(codes.values())), 2)
        r = self.try_start(entry_code=codes["SWE25-202"])  # студент из SWE25-201
        self.assertEqual(r.data["code"], "entry_code_invalid")
        self.assertEqual(self.try_start(entry_code=codes["SWE25-201"]).status_code, 201)

    def test_brute_force_is_locked(self):
        for _ in range(5):
            self.try_start(entry_code="ZZZZZZ")
        c = self.code()
        r = self.try_start(entry_code=c)  # даже верный код после блокировки не принимается
        self.assertEqual((r.status_code, r.data["code"]), (429, "entry_code_locked"))

    def test_regenerate_invalidates_old_code(self):
        old = self.code()
        gid = self.sheet().data["codes"][0]["group_id"]
        self.client.force_authenticate(self.observer)
        r = self.client.post(f"/api/roll/exams/{self.exam.id}/codes/{gid}/regenerate/")
        self.assertEqual(r.status_code, 200)
        self.assertNotEqual(r.data["code"], old)
        self.assertEqual(self.try_start(entry_code=old).data["code"], "entry_code_invalid")
        self.assertEqual(self.try_start(entry_code=r.data["code"]).status_code, 201)
        self.assertTrue(AuditLog.objects.filter(action="entry_code_regenerated").exists())

    def test_teacher_and_student_never_see_codes(self):
        self.assertNotIn("codes", self.sheet(self.teacher).data)
        self.client.force_authenticate(self.student)
        self.assertEqual(self.client.get(f"/api/roll/exams/{self.exam.id}/").status_code, 403)
        self.client.force_authenticate(self.teacher)
        gid = self.g.id
        self.assertEqual(self.client.post(f"/api/roll/exams/{self.exam.id}/codes/{gid}/regenerate/").status_code, 403)

    def test_code_not_checked_when_setting_off(self):
        self.exam.proctoring = {}
        self.exam.save()
        self.assertEqual(self.try_start().status_code, 201)

    def test_student_exam_list_tells_code_is_needed_but_not_the_code(self):
        self.client.force_authenticate(self.student)
        e = self.client.get("/api/student/exams/").data[0]
        self.assertTrue(e["proctoring"]["entry_code"])
        self.assertNotIn(self.code(), str(e))


class RollCallTests(DayOfExamBase):
    def post(self, user, body):
        self.client.force_authenticate(user)
        return self.client.post(f"/api/roll/exams/{self.exam.id}/", body, format="json")

    def test_sheet_lists_group_students_and_summary(self):
        d = self.sheet().data
        self.assertEqual({s["login"] for s in d["students"]}, {"546251100227", "546251100228"})
        self.assertEqual(d["summary"], {"total": 2, "present": 0, "absent": 0, "unmarked": 2})

    def test_mark_present_absent_and_clear(self):
        r = self.post(self.observer, {"marks": [{"student": self.student.id, "status": "present"},
                                                {"student": self.s2.id, "status": "absent", "note": "болеет"}]})
        self.assertEqual(r.data["saved"], 2)
        d = self.sheet().data
        self.assertEqual((d["summary"]["present"], d["summary"]["absent"]), (1, 1))
        self.post(self.observer, {"marks": [{"student": self.s2.id, "status": ""}]})
        self.assertEqual(self.sheet().data["summary"]["unmarked"], 1)
        self.assertEqual(RollCall.objects.get(student=self.student).marked_by, self.observer)

    def test_all_present_does_not_overwrite_absent(self):
        self.post(self.observer, {"marks": [{"student": self.s2.id, "status": "absent"}]})
        self.post(self.observer, {"all_present": True})
        self.assertEqual(RollCall.objects.get(student=self.s2).status, "absent")
        self.assertEqual(RollCall.objects.get(student=self.student).status, "present")

    def test_foreign_student_and_bad_status_rejected(self):
        other = mk("546251100999", "student", edu_group="OTHER-1")
        self.assertEqual(self.post(self.observer, {"marks": [{"student": other.id, "status": "present"}]}).status_code, 400)
        self.assertEqual(self.post(self.observer, {"marks": [{"student": self.student.id, "status": "late"}]}).status_code, 400)
        self.assertEqual(self.post(self.observer, {"marks": [{"student": True, "status": "present"}]}).status_code, 400)
        self.assertEqual(self.post(self.observer, {}).status_code, 400)

    def test_teacher_only_for_own_exam(self):
        self.assertEqual(self.post(self.teacher, {"all_present": True}).status_code, 200)
        self.assertEqual(self.post(self.t2, {"all_present": True}).status_code, 403)
        self.client.force_authenticate(self.t2)
        self.assertEqual(self.client.get("/api/roll/exams/").data, [])

    @override_settings()
    def test_roll_call_gate(self):
        self.exam.proctoring = {"roll_call": True}
        self.exam.save()
        r = self.try_start()
        self.assertEqual((r.status_code, r.data["code"]), (400, "not_checked_in"))
        self.post(self.observer, {"marks": [{"student": self.student.id, "status": "absent"}]})
        self.assertEqual(self.try_start().data["code"], "marked_absent")
        self.post(self.observer, {"marks": [{"student": self.student.id, "status": "present"}]})
        self.assertEqual(self.try_start().status_code, 201)

    def test_gate_combines_with_code(self):
        self.exam.proctoring = {"roll_call": True, "entry_code": True}
        self.exam.save()
        self.post(self.observer, {"all_present": True})
        self.assertEqual(self.try_start().data["code"], "entry_code_required")
        self.assertEqual(self.try_start(entry_code=self.code()).status_code, 201)

    def test_today_list_for_observer(self):
        self.client.force_authenticate(self.observer)
        rows = self.client.get("/api/roll/exams/").data
        self.assertEqual([r["id"] for r in rows], [self.exam.id])
        self.assertEqual(rows[0]["groups"], ["SWE25-201"])
