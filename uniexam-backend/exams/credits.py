"""Полный балл за вопрос, признанный некорректным (апелляция во время или после экзамена)."""
from django.db import models, transaction

from .models import Answer, Attempt, AttemptStatus, QuestionCredit

NOTE = "Засчитано по апелляции"


def credited_ids(attempt):
    return set(attempt.credits.values_list("question_id", flat=True))


def _raw_save(obj, **kw):
    # Answer.save() запрещает менять зафиксированную работу; решение апелляции — единственное исключение
    models.Model.save(obj, **kw)


@transaction.atomic
def award(attempt, questions):
    """Записывает зачёт вопросов. Для завершённой работы сразу пересчитывает итог (оригинал сохраняется)."""
    for q in questions:
        QuestionCredit.objects.get_or_create(attempt=attempt, question=q)
    return apply(attempt)


def apply(attempt):
    """Идемпотентно: ответы по зачтённым вопросам получают полный балл. Для FINAL — пересчёт итога."""
    ids = credited_ids(attempt)
    if not ids or attempt.status == AttemptStatus.IN_PROGRESS:
        return attempt  # в процессе: зачёт применится при завершении (_finish)
    for c in attempt.credits.select_related("question"):
        ans = Answer.objects.filter(attempt=attempt, question=c.question).first()
        if ans is None:
            ans = Answer(attempt=attempt, question=c.question, selected=[], text="")
        ans.points, ans.feedback = c.question.points, NOTE
        _raw_save(ans)
    if attempt.status == AttemptStatus.FINAL:
        total = float(sum(a.points or 0 for a in attempt.answers.all()))
        if total != attempt.final_score:
            if attempt.original_score is None:
                attempt.original_score = attempt.final_score
            attempt.final_score, attempt._appeal_revision = total, True
            attempt.save()
    return attempt
