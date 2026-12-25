from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from exams.models import ClientInfo, ProctorSnapshot


class Command(BaseCommand):
    help = "Удаляет старые снимки с камеры и записи об устройствах (срок хранения — PROCTOR_RETENTION_DAYS)."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=settings.PROCTOR_RETENTION_DAYS)

    def handle(self, *args, **o):
        cut = timezone.now() - timedelta(days=o["days"])
        n = ProctorSnapshot.objects.filter(created_at__lt=cut).count()
        ProctorSnapshot.objects.filter(created_at__lt=cut).delete()  # файлы удаляются сигналом post_delete
        m = ClientInfo.objects.filter(created_at__lt=cut).count()
        ClientInfo.objects.filter(created_at__lt=cut).delete()
        self.stdout.write(f"Удалено снимков: {n}, записей об устройствах: {m}")
