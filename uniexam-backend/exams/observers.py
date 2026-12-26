"""Распределение наблюдателей.

«Поток» — экзамены одного предмета в одной аудитории в одно время (несколько групп сдают вместе).
На поток назначают 1–2 наблюдателя: случайно (авто) или вручную. Наблюдатель не может быть в двух потоках,
которые пересекаются по времени. Если на экзамен никто не назначен, его видят все наблюдатели (как раньше).
"""
import random
from collections import defaultdict

from django.db import transaction
from django.db.models import Q

from users.models import Role, User

from .models import Exam, ExamStatus, ObserverAssignment


def _key(e):
    return (e.subject.strip().lower(), e.room.strip().lower(), e.start_at)


def flows(qs=None):
    """Список потоков: [{key, exams: [Exam,...]}] по опубликованным экзаменам."""
    qs = qs if qs is not None else Exam.objects.filter(status=ExamStatus.PUBLISHED)
    by = defaultdict(list)
    for e in qs.select_related("teacher").prefetch_related("groups").order_by("start_at", "subject", "id"):
        by[_key(e)].append(e)
    return [{"key": k, "exams": v, "start_at": v[0].start_at, "end_at": max(x.end_at for x in v)} for k, v in by.items()]


def flow_id(f):
    return "-".join(str(e.id) for e in f["exams"])


def assigned(f):
    """Наблюдатели потока: {id: manual}."""
    out = {}
    for a in ObserverAssignment.objects.filter(exam__in=f["exams"]):
        out[a.observer_id] = out.get(a.observer_id, False) or a.manual
    return out


def _overlap(a, b):
    return a["start_at"] < b["end_at"] and b["start_at"] < a["end_at"]


def set_observers(f, observer_ids, manual):
    with transaction.atomic():
        ObserverAssignment.objects.filter(exam__in=f["exams"]).delete()
        ObserverAssignment.objects.bulk_create([ObserverAssignment(exam=e, observer_id=o, manual=manual)
                                                for e in f["exams"] for o in observer_ids])


def auto_distribute(flow_list, per_flow=2, keep_manual=True, rng=None):
    """Случайно распределяет наблюдателей по потокам. Возвращает {flow_id: [observer_id]} и список потоков без нехватки."""
    rng = rng or random.Random()
    observers = list(User.objects.filter(role=Role.OBSERVER, is_active=True).values_list("id", flat=True))
    load = defaultdict(int)  # сколько потоков уже у наблюдателя: распределяем равномерно
    busy = defaultdict(list)  # id -> потоки, в которых он уже стоит
    result, short = {}, []
    todo = []
    for f in flow_list:
        cur = assigned(f)
        manual = [o for o, m in cur.items() if m] if keep_manual else []
        if keep_manual and manual:
            # поток настроен вручную — не трогаем
            for o in cur:
                load[o] += 1
                busy[o].append(f)
            result[flow_id(f)] = list(cur)
            continue
        todo.append(f)
    for f in todo:
        pool = [o for o in observers if not any(_overlap(f, g) for g in busy[o])]
        rng.shuffle(pool)
        pool.sort(key=lambda o: load[o])  # стабильная сортировка: среди равных порядок остаётся случайным
        pick = pool[:per_flow]
        if len(pick) < per_flow:
            short.append(flow_id(f))
        for o in pick:
            load[o] += 1
            busy[o].append(f)
        set_observers(f, pick, manual=False)
        result[flow_id(f)] = pick
    return result, short


def scope(qs, user, field="id"):
    """Наблюдатель видит экзамены, на которые назначен, и те, где назначений нет. Остальные роли — без ограничений.
    field — имя поля с id экзамена: "id" для Exam, "exam_id" для Attempt."""
    if user.role != Role.OBSERVER:
        return qs
    mine = ObserverAssignment.objects.filter(observer=user).values("exam_id")
    anyone = ObserverAssignment.objects.values("exam_id")
    return qs.filter(Q(**{field + "__in": mine}) | ~Q(**{field + "__in": anyone}))


def can_see(user, exam):
    if user.role != Role.OBSERVER:
        return True
    qs = ObserverAssignment.objects.filter(exam=exam)
    return not qs.exists() or qs.filter(observer=user).exists()
