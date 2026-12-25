from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from users import telegram


class Command(BaseCommand):
    help = "Подключает бота к сайту: python manage.py telegram_webhook https://ваш-домен/api/auth/telegram/webhook/  (--delete отключает)"

    def add_arguments(self, parser):
        parser.add_argument("url", nargs="?")
        parser.add_argument("--delete", action="store_true")

    def handle(self, *args, **o):
        if not settings.TELEGRAM_BOT_TOKEN:
            raise CommandError("Задайте TELEGRAM_BOT_TOKEN")
        if o["delete"]:
            r = telegram.api_call("deleteWebhook", {})
        else:
            if not o["url"] or not o["url"].startswith("https://"):
                raise CommandError("Укажите https-адрес вебхука")
            if not settings.TELEGRAM_WEBHOOK_SECRET:
                raise CommandError("Задайте TELEGRAM_WEBHOOK_SECRET (длинная случайная строка)")
            r = telegram.api_call("setWebhook", {"url": o["url"], "secret_token": settings.TELEGRAM_WEBHOOK_SECRET,
                                                 "allowed_updates": ["message"], "drop_pending_updates": True})
        self.stdout.write("Готово" if r and r.get("ok") else f"Telegram ответил ошибкой: {r}")
