"""Восстановление пароля: код приходит в Telegram, студент вводит его на сайте и задаёт новый пароль."""
import hashlib
import hmac
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.cache import cache
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from . import telegram
from .models import PasswordResetCode, User
from .views import revoke_user_tokens

GENERIC = "Если профиль найден и Telegram привязан, код отправлен в бота."
BAD_CODE = "Неверный или просроченный код"


def _hash(user_id, code):
    return hmac.new(settings.SECRET_KEY.encode(), f"{user_id}:{code}".encode(), hashlib.sha256).hexdigest()


def _login(request):
    v = request.data.get("login") if isinstance(request.data, dict) else None
    return v if isinstance(v, str) and v.isdigit() and len(v) == 12 else None


def _hit(key, ttl):
    """Атомарный счётчик в кэше; возвращает новое значение."""
    cache.add(key, 0, ttl)
    try:
        return cache.incr(key)
    except ValueError:
        cache.set(key, 1, ttl)
        return 1


class PasswordResetRequest(APIView):
    permission_classes = [AllowAny]
    throttle_scope = "reset"

    def post(self, request):
        if not telegram.enabled():
            return Response({"detail": "Восстановление пароля через Telegram пока не настроено. Обратитесь к администратору"}, status=503)
        login = _login(request)
        if not login:
            return Response({"detail": "Введите ID из 12 цифр"}, status=400)
        resp = {"detail": GENERIC, "bot": settings.TELEGRAM_BOT_USERNAME or None}  # одинаковый ответ: не раскрываем, есть ли такой ID
        u = User.objects.filter(login=login, is_active=True).first()
        if not u or not u.telegram_chat_id:
            return Response(resp)
        if cache.get(f"reset_cd:{login}"):  # не чаще раза в минуту
            return Response(resp)
        if _hit(f"reset_hr:{login}", 3600) > settings.PASSWORD_RESET_PER_HOUR:
            return Response(resp)
        cache.set(f"reset_cd:{login}", 1, 60)
        code = f"{secrets.randbelow(10**6):06d}"
        PasswordResetCode.objects.filter(user=u, used=False).update(used=True)  # действует только последний код
        PasswordResetCode.objects.create(user=u, code_hash=_hash(u.id, code),
                                         expires_at=timezone.now() + timedelta(minutes=settings.PASSWORD_RESET_TTL_MIN))
        telegram.send_message(u.telegram_chat_id, f"Код для восстановления пароля UniExam: {code}\n"
                                                  f"Действует {settings.PASSWORD_RESET_TTL_MIN} минут. Никому его не сообщайте.\n"
                                                  "Если вы не запрашивали код, просто проигнорируйте это сообщение.")
        return Response(resp)


class PasswordResetConfirm(APIView):
    permission_classes = [AllowAny]
    throttle_scope = "reset"

    def post(self, request):
        d = request.data if isinstance(request.data, dict) else {}
        login, code, new = _login(request), d.get("code"), d.get("new_password")
        if not login or not isinstance(code, str) or not isinstance(new, str):
            return Response({"detail": BAD_CODE}, status=400)
        code = "".join(code.split())  # студент мог скопировать код с пробелами
        u = User.objects.filter(login=login, is_active=True).first()
        rc = PasswordResetCode.objects.filter(user=u, used=False, expires_at__gt=timezone.now()).order_by("-created_at").first() if u else None
        if not rc:
            return Response({"detail": BAD_CODE}, status=400)
        if rc.attempts >= settings.PASSWORD_RESET_MAX_TRIES:
            rc.used = True
            rc.save(update_fields=["used"])
            return Response({"detail": BAD_CODE}, status=400)
        if not hmac.compare_digest(rc.code_hash, _hash(u.id, code)):
            rc.attempts += 1
            rc.save(update_fields=["attempts"])
            return Response({"detail": BAD_CODE}, status=400)
        try:
            validate_password(new, u)
        except DjangoValidationError as e:  # код не сгорает: можно исправить пароль и повторить
            return Response({"detail": " ".join(e.messages)}, status=400)
        u.set_password(new)
        u.save(update_fields=["password"])
        rc.used = True
        rc.save(update_fields=["used"])
        revoke_user_tokens(u)  # старые сессии закрываются
        cache.delete(f"login_fail:{login}")  # снимаем блокировку входа после неудачных попыток
        from exams.models import log
        log(request, "password_reset_telegram", f"user:{u.id}")
        if u.telegram_chat_id:
            telegram.send_message(u.telegram_chat_id, "Пароль UniExam изменён. Если это были не вы, срочно обратитесь в деканат.")
        return Response({"detail": "Пароль изменён. Войдите с новым паролем"})


class TelegramWebhook(APIView):
    """Принимает обновления от Telegram. Подлинность проверяется секретом из setWebhook."""
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        secret = settings.TELEGRAM_WEBHOOK_SECRET
        got = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        if not secret or not hmac.compare_digest(got.encode(), secret.encode()):
            return Response(status=403)
        try:
            telegram.handle_update(request.data)
        except Exception:  # Telegram повторяет запрос при ошибке, поэтому всегда отвечаем 200
            telegram.log.exception("telegram update failed")
        return Response({"ok": True})
