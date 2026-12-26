"""Прокторинг: приём снимков от студента, эталонное фото, панель наблюдателя/админа."""
from datetime import timedelta  # noqa: F401

from django.conf import settings
from django.db import transaction
from django.db.models import Count, F, Q
from django.http import FileResponse, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from users.models import LoginLog, Role, User
from users.netutil import describe_agent
from users.permissions import IsStudent, has_role

from . import face
from . import proctoring as pr
from .models import Attempt, AttemptEvent, AttemptStatus, Exam, COUNTED_EVENTS, ProctorSnapshot, SERVER_EVENTS, log
from .observers import can_see, scope
from .views_flow import _mine, _open_for_saving, _remaining, _touch, paginate

IsProctor = has_role(Role.OBSERVER, Role.ADMIN)  # снимки и IP студентов — только наблюдатель и админ (не преподаватель)
MIME = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}


class ReferencePhoto(APIView):
    """Фото студента из профиля — для сравнения в браузере. Отдаётся только самому студенту."""
    permission_classes = [IsStudent]

    def get(self, request):
        raw = pr.fetch_reference(request.user)
        if not raw:
            return Response({"detail": "В профиле нет фото"}, status=404)
        return HttpResponse(raw, content_type=MIME[pr.sniff(raw)], headers={"Cache-Control": "private, no-store"})


class SnapshotView(APIView):
    """Периодический снимок с камеры во время экзамена. Он же служит пульсом: если пульс пропал, сервер это видит."""
    permission_classes = [IsStudent]

    @transaction.atomic
    def post(self, request, pk):
        a = Attempt.objects.select_for_update().select_related("exam").get(pk=_mine(request, pk).pk)
        c = pr.cfg(a.exam)
        if not c["snapshots"]:
            return Response({"detail": "Для этого экзамена снимки отключены"}, status=400)
        if not _open_for_saving(a):
            return Response({"detail": "Экзамен завершён"}, status=400)
        now = timezone.now()
        gap = pr.snapshot_overdue(a, c, now)
        if a.last_heartbeat and now - a.last_heartbeat < timedelta(seconds=c["snapshot_interval"] * 0.5):
            return Response({"detail": "Слишком часто", "next_in": c["snapshot_interval"]}, status=429)
        d = request.data if isinstance(request.data, dict) else {}
        try:
            raw, ext = pr.read_image(d.get("image"))
        except pr.ProctorError as ex:
            return Response({"detail": str(ex)}, status=400)
        faces, dist = d.get("faces"), d.get("distance")
        faces = faces if type(faces) is int and 0 <= faces <= 20 else None
        dist = float(dist) if isinstance(dist, (int, float)) and not isinstance(dist, bool) and 0 <= dist < 10 else None

        result = {}
        strict = c["face_strictness"]
        ref = pr.fetch_reference(a.student) if (c["face_verify"] != "off" or c["detect_faces"]) else None
        srv = face.compare(ref, raw, pr.SERVER_MIN_SCORE[strict]) if ref else None
        if srv is not None:
            result = {"matched": srv["match"], "score": srv["score"], "source": "server", "faces": srv["faces"]}
        elif dist is not None:
            result = {"matched": dist <= pr.CLIENT_MAX_DISTANCE[strict], "score": dist, "source": "client", "faces": faces}
        else:
            result = {"faces": faces}
        if a.snapshots.count() < settings.PROCTOR_MAX_SNAPSHOTS:
            pr.save_snapshot(a.exam, a.student, a, "periodic", raw, ext, result, dist, faces)
        Attempt.objects.filter(pk=a.pk).update(last_heartbeat=now)
        _touch(a)
        if gap:
            pr.add_event(a, "proctor_gap")  # камера молчала дольше допустимого, теперь снова на связи
        n = result.get("faces")
        if c["detect_faces"] and n is not None:
            if n == 0:
                pr.add_event(a, "no_face")
            elif n > 1:
                pr.add_event(a, "multiple_faces")
        if c["face_verify"] != "off" and result.get("matched") is False and n == 1:
            pr.add_event(a, "face_mismatch")
        pr.check_ip_change(request, a, c)
        return Response({"ok": True, "next_in": c["snapshot_interval"], "remaining": _remaining(a)})


# ───────── Панель наблюдателя ─────────
def _flags(kinds, face_status, ips):
    """kinds: {вид события: число}. Возвращает (список меток, уровень риска)."""
    out, score = [], 0
    if face_status == "failed":
        out.append("лицо не совпало"); score += 3
    elif face_status == "review":
        out.append("лицо не проверено"); score += 1
    elif face_status == "client_ok":
        out.append("лицо проверено только браузером")
    for k, label, w in (("face_mismatch", "несовпадения лица", 2), ("multiple_faces", "несколько лиц", 2),
                        ("no_face", "нет лица", 1), ("ip_changed", "смена IP", 2), ("proctor_gap", "камера молчала", 2),
                        ("camera_off", "камеру отключали", 2)):
        if kinds.get(k):
            out.append(f"{label}: {kinds[k]}"); score += w
    if ips > 1:
        out.append(f"IP-адресов: {ips}"); score += 1
    return out, ("high" if score >= 4 else "medium" if score >= 2 else "low")


class ProctorAttempts(APIView):
    permission_classes = [IsProctor]

    def get(self, request):
        p = request.query_params
        qs = (Attempt.objects.select_related("student", "exam")
              .filter(Q(face_status__in=["verified", "client_ok", "review", "failed"]) | Q(snapshots__isnull=False)
                      | Q(clients__isnull=False)).distinct()
              .annotate(n_snap=Count("snapshots", distinct=True), n_ip=Count("clients__ip", distinct=True)))
        qs = scope(qs, request.user, "exam_id")
        if p.get("exam"):
            qs = qs.filter(exam_id=p["exam"]) if p["exam"].isdigit() else qs.none()
        if p.get("q"):
            qs = qs.filter(Q(student__full_name__icontains=p["q"]) | Q(student__login__icontains=p["q"]))
        if p.get("review") in ("pending", "ok", "suspicious"):
            qs = qs.filter(proctor_review="" if p["review"] == "pending" else p["review"])
        if p.get("status") in ("in_progress", "waiting", "final"):
            qs = qs.filter(status=p["status"])
        qs = qs.order_by("-started_at")
        if p.get("flagged") == "1":  # риск считается в Python, поэтому фильтруем после выборки страницы большего размера
            rows = list(qs[:1000])
            return Response({"count": 0, "results": self._rows(rows, only_flagged=True)})
        total, page = paginate(request, qs)
        return Response({"count": total, "results": self._rows(list(page))})

    def _rows(self, attempts, only_flagged=False):
        ids = [a.id for a in attempts]
        ev = {}
        for r in (AttemptEvent.objects.filter(attempt_id__in=ids)
                  .values("attempt_id", "kind").annotate(n=Count("id"))):
            ev.setdefault(r["attempt_id"], {})[r["kind"]] = r["n"]
        out = []
        for a in attempts:
            kinds = ev.get(a.id, {})
            flags, risk = _flags(kinds, a.face_status, a.n_ip)
            if only_flagged and risk == "low":
                continue
            out.append({"id": a.id, "student": a.student.full_name, "login": a.student.login,
                        "group": a.student.edu_group, "exam": a.exam.title, "exam_id": a.exam_id,
                        "status": a.status, "started_at": a.started_at, "face_status": a.face_status,
                        "violations": sum(n for k, n in kinds.items() if k in COUNTED_EVENTS),
                        "snapshots": a.n_snap, "ips": a.n_ip, "flags": flags, "risk": risk,
                        "review": a.proctor_review})
        return out


def _guard(request, exam):
    from rest_framework.exceptions import PermissionDenied
    if not can_see(request.user, exam):
        raise PermissionDenied("Этот экзамен закреплён за другими наблюдателями")


def _gaps(a, c, snaps):
    if not c["snapshots"]:
        return []
    limit = timedelta(seconds=c["snapshot_interval"] * 3 + 30)
    pts = [a.started_at] + [s.created_at for s in snaps]
    pts.append(a.submitted_at or min(a.deadline, timezone.now()))
    return [{"from": x, "to": y, "seconds": int((y - x).total_seconds())}
            for x, y in zip(pts, pts[1:]) if y - x > limit]


class ProctorAttemptDetail(APIView):
    permission_classes = [IsProctor]

    def get(self, request, pk):
        a = get_object_or_404(Attempt.objects.select_related("student", "exam", "reviewed_by"), pk=pk)
        _guard(request, a.exam)
        c = pr.cfg(a.exam)
        snaps = list(a.snapshots.all())
        events = list(a.events.all())
        kinds = {}
        for e in events:
            kinds[e.kind] = kinds.get(e.kind, 0) + 1
        clients = list(a.clients.all())
        flags, risk = _flags(kinds, a.face_status, len({x.ip for x in clients if x.ip}))
        shared = []
        for ip in {x.ip for x in clients if x.ip}:  # тот же адрес у других студентов этого экзамена
            others = (User.objects.filter(attempts__exam=a.exam, attempts__clients__ip=ip).exclude(pk=a.student_id)
                      .distinct().values_list("full_name", "login"))
            shared += [{"ip": ip, "name": n, "login": lg} for n, lg in others]
        gaps = _gaps(a, c, snaps)
        if shared:
            flags.append(f"тот же IP у других студентов: {len(shared)}")
        log(request, "proctor_viewed", f"attempt:{a.id}")
        return Response({
            "id": a.id, "student": {"name": a.student.full_name, "login": a.student.login, "group": a.student.edu_group,
                                    "has_reference": bool(a.student.image)},
            "exam": {"id": a.exam_id, "title": a.exam.title}, "status": a.status, "started_at": a.started_at,
            "submitted_at": a.submitted_at, "settings": c, "face_status": a.face_status, "risk": risk, "flags": flags,
            "server_face_check": face.available(),
            "clients": [{"kind": x.kind, "ip": x.ip, "geo": x.geo, "agent": describe_agent(x.user_agent),
                         "user_agent": x.user_agent, "meta": x.meta, "created_at": x.created_at} for x in clients],
            "events": [{"kind": e.kind, "created_at": e.created_at, "server": e.kind in SERVER_EVENTS} for e in events],
            "snapshots": [{"id": s.id, "kind": s.kind, "matched": s.matched, "score": s.score, "source": s.source,
                           "faces": s.faces, "created_at": s.created_at} for s in snaps],
            "gaps": gaps, "shared_ip": shared,
            "review": {"decision": a.proctor_review, "note": a.proctor_note,
                       "by": a.reviewed_by.full_name if a.reviewed_by else ""}})


class ProctorSnapshotImage(APIView):
    permission_classes = [IsProctor]

    def get(self, request, pk):
        s = get_object_or_404(ProctorSnapshot, pk=pk)
        try:
            f = s.image.open("rb")
        except FileNotFoundError:
            return Response({"detail": "Файл снимка удалён"}, status=404)
        ext = s.image.name.rsplit(".", 1)[-1]
        return FileResponse(f, content_type=MIME.get(ext, "application/octet-stream"),
                            headers={"Cache-Control": "private, no-store"})


class ProctorReview(APIView):
    permission_classes = [IsProctor]

    def post(self, request, pk):
        a = get_object_or_404(Attempt.objects.select_related("exam"), pk=pk)
        _guard(request, a.exam)
        d = request.data if isinstance(request.data, dict) else {}
        decision, note = d.get("decision", ""), d.get("note", "")
        if decision not in ("", "ok", "suspicious") or not isinstance(note, str) or len(note) > 1000:
            return Response({"detail": "Решение: ok, suspicious или пусто; заметка до 1000 символов"}, status=400)
        Attempt.objects.filter(pk=a.pk).update(proctor_review=decision, proctor_note=note.strip(),
                                               reviewed_by=request.user)
        log(request, "proctor_review", f"attempt:{a.id}", old=a.proctor_review, new=decision)
        return Response({"decision": decision, "note": note.strip()})


class LoginLogView(APIView):
    permission_classes = [IsProctor]

    def get(self, request):
        p = request.query_params
        qs = LoginLog.objects.select_related("user")
        if p.get("q"):
            qs = qs.filter(Q(login__icontains=p["q"]) | Q(user__full_name__icontains=p["q"]))
        if p.get("ip"):
            qs = qs.filter(ip=p["ip"]) if _is_ip(p["ip"]) else qs.none()
        if p.get("ok") in ("0", "1"):
            qs = qs.filter(ok=p["ok"] == "1")
        total, page = paginate(request, qs)
        return Response({"count": total, "results": [
            {"id": x.id, "login": x.login, "name": x.user.full_name if x.user else "", "role": x.user.role if x.user else "",
             "ok": x.ok, "ip": x.ip, "geo": x.geo, "agent": describe_agent(x.user_agent), "created_at": x.created_at}
            for x in page]})


def _is_ip(v):
    import ipaddress
    try:
        ipaddress.ip_address(v)
        return True
    except ValueError:
        return False


# ───────── Сбой света/сети: продление времени решением наблюдателя ─────────
MAX_EXTEND_MINUTES = 60   # за одно продление
MAX_EXTRA_TOTAL = 180     # всего на одну попытку


def _extend_params(request):
    d = request.data if isinstance(request.data, dict) else {}
    m, reason = d.get("minutes"), d.get("reason", "")
    if type(m) is not int or not 1 <= m <= MAX_EXTEND_MINUTES:
        return None, None, f"Минут: целое число от 1 до {MAX_EXTEND_MINUTES}"
    if not isinstance(reason, str) or not 3 <= len(reason.strip()) <= 300:
        return None, None, "Укажите причину (3–300 символов): она попадёт в журнал"
    return m, reason.strip(), None


def _extend(qs, minutes):
    """Продлевает только идущие попытки и не больше лимита суммарно. Возвращает список id."""
    ids = list(qs.filter(status=AttemptStatus.IN_PROGRESS, extra_minutes__lte=MAX_EXTRA_TOTAL - minutes)
               .values_list("id", flat=True))
    Attempt.objects.filter(id__in=ids).update(deadline=F("deadline") + timedelta(minutes=minutes),
                                              extra_minutes=F("extra_minutes") + minutes)
    for a in Attempt.objects.filter(id__in=ids):
        pr.add_event(a, "time_extended")
    return ids


class ProctorExtendAttempt(APIView):
    permission_classes = [IsProctor]

    def post(self, request, pk):
        a = get_object_or_404(Attempt.objects.select_related("exam"), pk=pk)
        _guard(request, a.exam)
        m, reason, err = _extend_params(request)
        if err:
            return Response({"detail": err}, status=400)
        if a.status != AttemptStatus.IN_PROGRESS:
            return Response({"detail": "Работа уже сдана или завершена: продлить можно только идущую попытку"}, status=400)
        if not _extend(Attempt.objects.filter(pk=a.pk), m):
            return Response({"detail": f"Лимит продлений исчерпан (всего {MAX_EXTRA_TOTAL} мин на попытку)"}, status=400)
        log(request, "time_extended", f"attempt:{a.id}", new=f"+{m} мин: {reason}")
        a.refresh_from_db()
        return Response({"deadline": a.deadline, "extra_minutes": a.extra_minutes})


class ProctorExtendExam(APIView):
    """Отключился свет во всей аудитории: продлить всем, кто сейчас сдаёт этот экзамен."""
    permission_classes = [IsProctor]

    def post(self, request, pk):
        e = get_object_or_404(Exam, pk=pk)
        _guard(request, e)
        m, reason, err = _extend_params(request)
        if err:
            return Response({"detail": err}, status=400)
        ids = _extend(Attempt.objects.filter(exam=e), m)
        log(request, "time_extended_exam", f"exam:{e.id}", new=f"+{m} мин, попыток: {len(ids)}: {reason}")
        return Response({"extended": len(ids)})


class ProctorLiveExams(APIView):
    """Экзамены, которые сдают прямо сейчас (для кнопки «продлить всем»)."""
    permission_classes = [IsProctor]

    def get(self, request):
        rows = (scope(Attempt.objects.filter(status=AttemptStatus.IN_PROGRESS), request.user, "exam_id").values("exam_id", "exam__title")
                .annotate(n=Count("id")).order_by("exam__title"))
        return Response([{"id": r["exam_id"], "title": r["exam__title"], "in_progress": r["n"]} for r in rows])
