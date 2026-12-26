"""Журнал переклички и коды групп: для наблюдателя, администратора и преподавателя своего экзамена."""
from datetime import timedelta

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from users.models import Role, User
from users.permissions import has_role

from .entry import ensure_codes, regenerate
from .observers import can_see, scope
from .models import Exam, ExamStatus, RollCall, RollStatus, Attempt, log

CanRoll = has_role(Role.OBSERVER, Role.ADMIN, Role.TEACHER)
SEES_CODES = (Role.OBSERVER, Role.ADMIN)  # код группы получает наблюдатель; преподаватель его не видит


def _exam_for(user, pk):
    e = get_object_or_404(Exam, pk=pk)
    if user.role == Role.TEACHER and e.teacher_id != user.id:
        from rest_framework.exceptions import PermissionDenied
        raise PermissionDenied("Это не ваш экзамен")
    if not can_see(user, e):
        from rest_framework.exceptions import PermissionDenied
        raise PermissionDenied("Этот экзамен закреплён за другими наблюдателями")
    return e


def _students(exam):
    names = [g.name for g in exam.groups.all()]
    from django.db.models import Q
    q = Q()
    for n in names:
        q |= Q(edu_group__iexact=n)
    if not names:
        return User.objects.none()
    return User.objects.filter(q, role=Role.STUDENT, is_active=True).order_by("edu_group", "full_name", "login")


class RollExams(APIView):
    """Экзамены сегодняшнего дня и идущие сейчас: с них начинается перекличка."""
    permission_classes = [CanRoll]

    def get(self, request):
        now = timezone.now()
        day = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
        qs = Exam.objects.filter(status=ExamStatus.PUBLISHED, end_at__gte=now, start_at__lt=day + timedelta(days=2))
        if request.user.role == Role.TEACHER:
            qs = qs.filter(teacher=request.user)
        qs = scope(qs, request.user).prefetch_related("groups").order_by("start_at")
        return Response([{"id": e.id, "title": e.title, "subject": e.subject, "room": e.room, "start_at": e.start_at, "end_at": e.end_at,
                          "groups": [g.name for g in e.groups.all()]} for e in qs])


class RollSheet(APIView):
    permission_classes = [CanRoll]

    def get(self, request, pk):
        e = _exam_for(request.user, pk)
        marks = {r.student_id: r for r in e.roll_calls.all()}
        started = set(Attempt.objects.filter(exam=e).values_list("student_id", flat=True))
        students = list(_students(e))
        rows = []
        for u in students:
            r = marks.get(u.id)
            rows.append({"id": u.id, "name": u.full_name, "login": u.login, "group": u.edu_group,
                         "status": r.status if r else "", "note": r.note if r else "",
                         "marked_at": r.marked_at if r else None, "started": u.id in started})
        out = {"exam": {"id": e.id, "title": e.title, "start_at": e.start_at},
               "summary": {"total": len(rows), "present": sum(x["status"] == "present" for x in rows),
                           "absent": sum(x["status"] == "absent" for x in rows),
                           "unmarked": sum(x["status"] == "" for x in rows)},
               "students": rows}
        if request.user.role in SEES_CODES:
            codes = ensure_codes(e)
            out["codes"] = [{"group_id": g.id, "group": g.name, "code": codes[g.id].code} for g in e.groups.all() if g.id in codes]
        return Response(out)

    def post(self, request, pk):
        """{"marks": [{"student": id, "status": "present"|"absent"|"", "note": "..."}]} или {"all_present": true}"""
        e = _exam_for(request.user, pk)
        d = request.data if isinstance(request.data, dict) else {}
        allowed = {u.id: u for u in _students(e)}
        marks = []
        if d.get("all_present") is True:
            have = {r.student_id for r in e.roll_calls.all()}
            marks = [{"student": uid, "status": "present"} for uid in allowed if uid not in have]
        elif isinstance(d.get("marks"), list) and 0 < len(d["marks"]) <= 500:
            marks = d["marks"]
        else:
            return Response({"detail": "Передайте marks (список до 500) или all_present"}, status=400)
        clean = []
        for m in marks:
            if not isinstance(m, dict) or type(m.get("student")) is not int or m["student"] not in allowed:
                return Response({"detail": "Студент не из групп этого экзамена"}, status=400)
            st = m.get("status", "")
            if st not in ("", RollStatus.PRESENT, RollStatus.ABSENT):
                return Response({"detail": "status: present, absent или пусто"}, status=400)
            note = m.get("note", "")
            if not isinstance(note, str) or len(note) > 200:
                return Response({"detail": "Заметка не длиннее 200 символов"}, status=400)
            clean.append((m["student"], st, note.strip()))
        with transaction.atomic():
            for sid, st, note in clean:
                if st == "":
                    RollCall.objects.filter(exam=e, student_id=sid).delete()
                else:
                    RollCall.objects.update_or_create(exam=e, student_id=sid, defaults={"status": st, "note": note, "marked_by": request.user})
        log(request, "roll_call", f"exam:{e.id}", new=f"отметок: {len(clean)}")
        return Response({"saved": len(clean)})


class RollRegenerateCode(APIView):
    """Код попал не в те руки: выдать группе новый (старый перестаёт работать)."""
    permission_classes = [has_role(*SEES_CODES)]

    def post(self, request, pk, group_id):
        e = get_object_or_404(Exam, pk=pk)
        g = get_object_or_404(e.groups, pk=group_id)
        obj = regenerate(e, g)
        log(request, "entry_code_regenerated", f"exam:{e.id}", new=f"группа {g.name}")
        return Response({"group_id": g.id, "group": g.name, "code": obj.code})
