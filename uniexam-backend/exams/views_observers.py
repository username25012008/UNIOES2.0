"""Распределение наблюдателей по потокам (предмет + аудитория + время): админ — управляет, наблюдатель — видит свои."""
from datetime import datetime, time, timedelta

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from users.models import Role, User
from users.permissions import IsAdminRole, IsObserver

from . import observers as ob
from .models import Exam, ExamStatus, ObserverAssignment, log

MAX_PER_FLOW = 5


def _flow_json(f, names):
    asg = ob.assigned(f)
    groups = sorted({g.name for e in f["exams"] for g in e.groups.all()})
    return {"id": ob.flow_id(f), "subject": f["exams"][0].subject, "room": f["exams"][0].room,
            "start_at": f["start_at"], "end_at": f["end_at"], "groups": groups,
            "exams": [{"id": e.id, "title": e.title, "teacher": e.teacher.full_name, "groups": [g.name for g in e.groups.all()]}
                      for e in f["exams"]],
            "observers": [{"id": o, "name": names.get(o, str(o)), "manual": m} for o, m in asg.items()],
            "needs_room": not f["exams"][0].room.strip()}


def _day_flows(date_str):
    qs = Exam.objects.filter(status=ExamStatus.PUBLISHED)
    if date_str:
        try:
            d = datetime.strptime(date_str, "%Y-%m-%d").date()
        except ValueError:
            return None
        tz = timezone.get_current_timezone()
        a = timezone.make_aware(datetime.combine(d, time.min), tz)
        qs = qs.filter(start_at__gte=a, start_at__lt=a + timedelta(days=1))
    else:
        qs = qs.filter(end_at__gte=timezone.now())
    return ob.flows(qs)


class ObserverPlan(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request):
        fl = _day_flows(request.query_params.get("date", ""))
        if fl is None:
            return Response({"detail": "date: ГГГГ-ММ-ДД"}, status=400)
        people = list(User.objects.filter(role=Role.OBSERVER, is_active=True).order_by("full_name"))
        names = {u.id: u.full_name or u.login for u in people}
        rows = [_flow_json(f, names) for f in fl]
        load = {}
        for r in rows:
            for o in r["observers"]:
                load[o["id"]] = load.get(o["id"], 0) + 1
        return Response({"observers": [{"id": u.id, "name": names[u.id], "login": u.login, "flows": load.get(u.id, 0)} for u in people],
                         "flows": rows})


class ObserverAuto(APIView):
    """{"date": "ГГГГ-ММ-ДД"?, "per_flow": 1|2, "keep_manual": true} — случайное распределение."""
    permission_classes = [IsAdminRole]

    def post(self, request):
        d = request.data if isinstance(request.data, dict) else {}
        per = d.get("per_flow", 2)
        if type(per) is not int or not 1 <= per <= 2:
            return Response({"detail": "per_flow: 1 или 2"}, status=400)
        keep = d.get("keep_manual", True) is not False
        date = d.get("date", "")
        fl = _day_flows(date if isinstance(date, str) else "")
        if fl is None:
            return Response({"detail": "date: ГГГГ-ММ-ДД"}, status=400)
        if not User.objects.filter(role=Role.OBSERVER, is_active=True).exists():
            return Response({"detail": "Нет активных наблюдателей"}, status=400)
        result, short = ob.auto_distribute(fl, per_flow=per, keep_manual=keep)
        log(request, "observers_auto", "observer-plan", new=f"потоков: {len(fl)}, по {per}, дата: {date or 'все будущие'}")
        return Response({"flows": len(fl), "short": short})


class ObserverFlow(APIView):
    """Ручная правка: PUT {"observers": [id, ...]} — заменить состав потока; DELETE — снять всех."""
    permission_classes = [IsAdminRole]

    def _flow(self, fid):
        try:
            ids = sorted(int(x) for x in fid.split("-"))
        except ValueError:
            return None
        exams = Exam.objects.filter(pk__in=ids, status=ExamStatus.PUBLISHED)
        if exams.count() != len(ids):
            return None
        fl = ob.flows(exams)
        if len(fl) != 1:
            return None
        full = [f for f in ob.flows() if {e.id for e in f["exams"]} == set(ids)]  # состав потока должен быть полным
        return full[0] if full else None

    def put(self, request, fid):
        f = self._flow(fid)
        if not f:
            return Response({"detail": "Поток не найден (экзамен изменили?). Обновите страницу"}, status=404)
        d = request.data if isinstance(request.data, dict) else {}
        ids = d.get("observers")
        if not isinstance(ids, list) or len(ids) > MAX_PER_FLOW or any(type(i) is not int for i in ids):
            return Response({"detail": f"observers: список id (до {MAX_PER_FLOW})"}, status=400)
        ids = list(dict.fromkeys(ids))
        users = {u.id: u for u in User.objects.filter(pk__in=ids, role=Role.OBSERVER, is_active=True)}
        if len(users) != len(ids):
            return Response({"detail": "Можно назначать только активных наблюдателей"}, status=400)
        # конфликт: тот же наблюдатель в другом потоке в то же время
        for other in ob.flows():
            if ob.flow_id(other) == ob.flow_id(f) or not ob._overlap(f, other):
                continue
            clash = [users[o].full_name or users[o].login for o in ob.assigned(other) if o in users]
            if clash:
                return Response({"detail": f"{', '.join(clash)}: уже назначен(ы) в то же время "
                                           f"({other['exams'][0].subject}, {other['exams'][0].room or 'без аудитории'})"}, status=400)
        ob.set_observers(f, ids, manual=True)
        log(request, "observers_set", f"flow:{ob.flow_id(f)}", new=", ".join(u.full_name or u.login for u in users.values()) or "никого")
        return Response({"ok": True})

    def delete(self, request, fid):
        f = self._flow(fid)
        if not f:
            return Response({"detail": "Поток не найден"}, status=404)
        ObserverAssignment.objects.filter(exam__in=f["exams"]).delete()
        log(request, "observers_cleared", f"flow:{ob.flow_id(f)}")
        return Response(status=204)


class MyFlows(APIView):
    """Наблюдателю: в каких аудиториях и с кем он работает."""
    permission_classes = [IsObserver]

    def get(self, request):
        people = {u.id: u.full_name or u.login for u in User.objects.filter(role=Role.OBSERVER)}
        mine = set(ObserverAssignment.objects.filter(observer=request.user).values_list("exam_id", flat=True))
        fl = [f for f in ob.flows(Exam.objects.filter(status=ExamStatus.PUBLISHED, end_at__gte=timezone.now()))
              if any(e.id in mine for e in f["exams"])]
        return Response([_flow_json(f, people) for f in fl])
