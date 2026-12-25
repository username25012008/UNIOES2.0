"""Срок подачи апелляции по попытке."""
from datetime import datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings


def appeal_deadline(a):
    """Когда закрывается приём апелляции по попытке: 24:00 (то есть 00:00 следующих суток) в дне сдачи, по APPEAL_TZ."""
    base = a.submitted_at or a.deadline
    if not settings.APPEAL_SAME_DAY:
        return base + timedelta(days=settings.APPEAL_WINDOW_DAYS)
    tz = ZoneInfo(settings.APPEAL_TZ)
    day = base.astimezone(tz).date()
    return datetime.combine(day + timedelta(days=1), dtime.min, tzinfo=tz)
