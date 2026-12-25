"""Вход в экзамен по коду группы и допуск по журналу переклички."""
import hmac
import secrets

from django.core.cache import cache
from django.db import IntegrityError, transaction

from .models import ExamGroupCode, RollCall, RollStatus

ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # без 0/O, 1/I/L: код диктуют вслух и пишут от руки
CODE_LEN = 6
MAX_CODE_TRIES = 5  # неверных кодов на студента и экзамен за 10 минут


def _new_code():
    return "".join(secrets.choice(ALPHABET) for _ in range(CODE_LEN))


def norm(value):
    return "".join(str(value or "").split()).upper().replace("-", "")


def ensure_codes(exam):
    """Создаёт недостающие коды для групп экзамена. Возвращает {group_id: ExamGroupCode}."""
    have = {c.group_id: c for c in exam.group_codes.all()}
    for g in exam.groups.all():
        if g.id in have:
            continue
        for _ in range(10):
            try:
                with transaction.atomic():
                    have[g.id] = ExamGroupCode.objects.create(exam=exam, group=g, code=_new_code())
                break
            except IntegrityError:
                if ExamGroupCode.objects.filter(exam=exam, group=g).exists():  # параллельный запрос успел раньше
                    have[g.id] = ExamGroupCode.objects.get(exam=exam, group=g)
                    break
    return have


def regenerate(exam, group):
    ensure_codes(exam)
    obj = ExamGroupCode.objects.get(exam=exam, group=group)
    for _ in range(10):
        obj.code = _new_code()
        try:
            with transaction.atomic():
                obj.save(update_fields=["code"])
            return obj
        except IntegrityError:
            continue
    raise RuntimeError("не удалось создать код")


def _tries_key(exam_id, user_id):
    return f"entrycode:{exam_id}:{user_id}"


class EntryError(Exception):
    def __init__(self, detail, code, status=400):
        super().__init__(detail)
        self.detail, self.code, self.status = detail, code, status


def check_entry_code(exam, user, given):
    """Бросает EntryError, если кода нет, он чужой или студент перебирает. Код проверяется для группы самого студента."""
    key = _tries_key(exam.id, user.id)
    if (cache.get(key) or 0) >= MAX_CODE_TRIES:
        raise EntryError("Слишком много неверных кодов. Подождите 10 минут или обратитесь к наблюдателю", "entry_code_locked", 429)
    if not norm(given):
        raise EntryError("Введите код входа: его сообщит наблюдатель", "entry_code_required")
    group = exam.groups.filter(name__iexact=user.edu_group).first()
    codes = ensure_codes(exam)
    real = codes.get(group.id).code if group and group.id in codes else None
    if real is None or not hmac.compare_digest(norm(given).encode(), real.encode()):
        cache.add(key, 0, 600)
        try:
            n = cache.incr(key)
        except ValueError:
            cache.set(key, 1, 600)
            n = 1
        left = max(0, MAX_CODE_TRIES - n)
        raise EntryError(f"Неверный код. Осталось попыток: {left}", "entry_code_invalid")
    cache.delete(key)


def check_roll(exam, user):
    r = RollCall.objects.filter(exam=exam, student=user).first()
    if r is None:
        raise EntryError("Вас ещё не отметили на перекличке. Подойдите к наблюдателю", "not_checked_in")
    if r.status != RollStatus.PRESENT:
        raise EntryError("Вы отмечены как отсутствующий. Обратитесь к наблюдателю", "marked_absent")
