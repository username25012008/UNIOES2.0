import random
from datetime import timedelta

from django.utils import timezone

from . import observers as ob
from .models import Attempt, Exam, Group, ObserverAssignment
from .test_flow import FlowBase, mk


class ObserverBase(FlowBase):
    def setUp(self):
        super().setUp()
        self.o1, self.o2, self.o3 = (mk(f"20000000000{i}", "observer") for i in (1, 2, 3))
        self.start = timezone.now() + timedelta(hours=2)
        self.exam.subject, self.exam.room = "Кибербезопасность", "A-101"
        self.exam.start_at, self.exam.end_at = self.start, self.start + timedelta(hours=1)
        self.exam.save()
        self.e2 = self._exam("Cyber 2", "SWE25-202", "a-101 ", "кибербезопасность")  # тот же поток
        self.e3 = self._exam("Law", "LAW25-201", "B-202", "Право")                    # другой поток, то же время

    def _exam(self, title, group, room, subject, start=None):
        s = start or self.start
        e = Exam.objects.create(teacher=self.t2, title=title, subject=subject, room=room, exam_type="test",
                                start_at=s, end_at=s + timedelta(hours=1), status="published")
        e.groups.add(Group.objects.get_or_create(name=group)[0])
        return e

    def plan(self):
        self.client.force_authenticate(self.admin)
        return self.client.get("/api/admin/observer-plan/").data


class FlowGroupingTests(ObserverBase):
    def test_same_subject_room_time_form_one_flow(self):
        flows = ob.flows()
        self.assertEqual(sorted(len(f["exams"]) for f in flows), [1, 2])

    def test_plan_lists_flows_with_groups(self):
        d = self.plan()
        big = max(d["flows"], key=lambda f: len(f["exams"]))
        self.assertEqual(big["groups"], ["SWE25-201", "SWE25-202"])
        self.assertEqual(len(d["observers"]), 3)


class AutoDistributionTests(ObserverBase):
    def auto(self, **body):
        self.client.force_authenticate(self.admin)
        return self.client.post("/api/admin/observer-plan/auto/", body, format="json")

    def test_two_observers_per_flow_no_overlap_conflicts(self):
        # 3 наблюдателя, 2 потока в одно время по 2 человека: на второй поток хватит только одного
        r = self.auto(per_flow=2)
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(len(r.data["short"]), 1)
        busy = {}
        for a in ObserverAssignment.objects.all():
            busy.setdefault(a.observer_id, set()).add(a.exam.room.strip().lower())
        self.assertTrue(all(len(v) == 1 for v in busy.values()))  # никто не в двух аудиториях сразу

    def test_all_exams_of_flow_get_same_observers(self):
        self.auto(per_flow=1)
        a = set(ObserverAssignment.objects.filter(exam=self.exam).values_list("observer_id", flat=True))
        b = set(ObserverAssignment.objects.filter(exam=self.e2).values_list("observer_id", flat=True))
        self.assertEqual(a, b)
        self.assertEqual(len(a), 1)

    def test_manual_flow_is_kept_and_not_replaced(self):
        self.client.force_authenticate(self.admin)
        fid = f"{self.exam.id}-{self.e2.id}"
        self.assertEqual(self.client.put(f"/api/admin/observer-plan/flows/{fid}/", {"observers": [self.o1.id]}, format="json").status_code, 200)
        self.auto(per_flow=2)
        got = set(ObserverAssignment.objects.filter(exam=self.exam).values_list("observer_id", flat=True))
        self.assertEqual(got, {self.o1.id})
        self.assertFalse(ObserverAssignment.objects.filter(exam=self.e3, observer=self.o1).exists())  # занят в это время

    def test_auto_can_replace_manual(self):
        self.client.force_authenticate(self.admin)
        fid = f"{self.exam.id}-{self.e2.id}"
        self.client.put(f"/api/admin/observer-plan/flows/{fid}/", {"observers": [self.o1.id]}, format="json")
        self.auto(per_flow=2, keep_manual=False)
        self.assertEqual(ObserverAssignment.objects.filter(exam=self.exam).count(), 2)
        self.assertFalse(ObserverAssignment.objects.filter(manual=True).exists())

    def test_random_and_balanced_across_days(self):
        day2 = self.start + timedelta(days=1)
        e4 = self._exam("Cyber D2", "SWE25-203", "A-101", "Кибербезопасность", start=day2)
        seen = set()
        for seed in range(15):
            ObserverAssignment.objects.all().delete()
            ob.auto_distribute(ob.flows(), per_flow=1, rng=random.Random(seed))
            seen.add(tuple(ObserverAssignment.objects.filter(exam=e4).values_list("observer_id", flat=True)))
        self.assertGreater(len(seen), 1)  # выбор действительно случайный

    def test_validation_and_permissions(self):
        self.assertEqual(self.auto(per_flow=3).status_code, 400)
        self.assertEqual(self.auto(date="31.12.2026").status_code, 400)
        self.client.force_authenticate(self.teacher)
        self.assertEqual(self.client.post("/api/admin/observer-plan/auto/", {}, format="json").status_code, 403)
        self.client.force_authenticate(self.o1)
        self.assertEqual(self.client.get("/api/admin/observer-plan/").status_code, 403)

    def test_no_observers(self):
        from users.models import User
        User.objects.filter(role="observer").delete()
        self.assertEqual(self.auto().status_code, 400)


class ManualEditTests(ObserverBase):
    def put(self, fid, ids):
        self.client.force_authenticate(self.admin)
        return self.client.put(f"/api/admin/observer-plan/flows/{fid}/", {"observers": ids}, format="json")

    def test_manual_set_and_clear(self):
        fid = f"{self.exam.id}-{self.e2.id}"
        self.assertEqual(self.put(fid, [self.o1.id, self.o2.id]).status_code, 200)
        self.assertEqual(ObserverAssignment.objects.filter(manual=True).count(), 4)
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.delete(f"/api/admin/observer-plan/flows/{fid}/").status_code, 204)
        self.assertFalse(ObserverAssignment.objects.exists())

    def test_same_observer_in_two_rooms_at_once_is_rejected(self):
        self.put(f"{self.exam.id}-{self.e2.id}", [self.o1.id])
        r = self.put(str(self.e3.id), [self.o1.id])
        self.assertEqual(r.status_code, 400)
        self.assertIn("в то же время", r.data["detail"])

    def test_only_observers_and_bad_input(self):
        fid = f"{self.exam.id}-{self.e2.id}"
        self.assertEqual(self.put(fid, [self.teacher.id]).status_code, 400)
        self.assertEqual(self.put(fid, ["x"]).status_code, 400)
        self.assertEqual(self.put(str(self.exam.id), [self.o1.id]).status_code, 404)  # неполный состав потока
        self.assertEqual(self.put("abc", []).status_code, 404)


class ObserverVisibilityTests(ObserverBase):
    def setUp(self):
        super().setUp()
        self.exam.proctoring = {}
        self.exam.save()

    def roll(self, user):
        self.client.force_authenticate(user)
        return {x["id"] for x in self.client.get("/api/roll/exams/").data}

    def test_unassigned_exams_visible_to_all_observers(self):
        self.assertEqual(self.roll(self.o1), {self.exam.id, self.e2.id, self.e3.id})

    def test_assigned_exam_hidden_from_other_observers(self):
        ob.set_observers(ob.flows()[0], [self.o1.id], manual=True)
        first = ob.flows()[0]["exams"]
        ids = {e.id for e in first}
        self.assertTrue(ids <= self.roll(self.o1))
        self.assertFalse(ids & self.roll(self.o2))
        self.assertTrue(ids <= self.roll(self.admin))

    def test_other_observer_cannot_open_sheet_or_extend(self):
        ob.set_observers(ob.flows()[0], [self.o1.id], manual=True)
        e = ob.flows()[0]["exams"][0]
        self.client.force_authenticate(self.o2)
        self.assertEqual(self.client.get(f"/api/roll/exams/{e.id}/").status_code, 403)
        self.assertEqual(self.client.post(f"/api/proctor/exams/{e.id}/extend/", {"minutes": 5, "reason": "свет"}, format="json").status_code, 403)
        self.client.force_authenticate(self.o1)
        self.assertEqual(self.client.get(f"/api/roll/exams/{e.id}/").status_code, 200)

    def test_my_flows(self):
        ob.set_observers(ob.flows()[0], [self.o1.id, self.o2.id], manual=False)
        self.client.force_authenticate(self.o1)
        d = self.client.get("/api/observer/my-flows/").data
        self.assertEqual(len(d), 1)
        self.assertEqual({o["id"] for o in d[0]["observers"]}, {self.o1.id, self.o2.id})
        self.client.force_authenticate(self.o3)
        self.assertEqual(self.client.get("/api/observer/my-flows/").data, [])

    def test_proctor_attempts_scoped(self):
        flow = [f for f in ob.flows() if self.exam in f["exams"]][0]
        ob.set_observers(flow, [self.o1.id], manual=True)
        a = Attempt.objects.create(exam=self.exam, student=self.student, deadline=timezone.now() + timedelta(hours=1), face_status="verified")
        self.client.force_authenticate(self.o2)
        self.assertEqual(self.client.get("/api/proctor/attempts/?flagged=").data["results"], [])
        self.assertEqual(self.client.get(f"/api/proctor/attempts/{a.id}/").status_code, 403)
        self.client.force_authenticate(self.o1)
        self.assertEqual(len(self.client.get("/api/proctor/attempts/").data["results"]), 1)

    def test_room_saved_via_exam_api(self):
        self.client.force_authenticate(self.teacher)
        r = self.client.patch(f"/api/exams/{self.exam.id}/", {"room": "C-3"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["room"], "C-3")
