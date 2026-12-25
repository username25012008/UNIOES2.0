"""Telegram-бот: привязка по номеру телефона и отправка кодов. Работает через webhook (подходит для Vercel)."""
import json
import logging
import urllib.request

from django.conf import settings
from django.db.models import Value
from django.db.models.functions import Replace
from django.utils import timezone

from .models import User
from .phone import normalize_phone

log = logging.getLogger(__name__)

HELP = ("Этот бот присылает код для восстановления пароля в системе UniExam.\n\n"
        "Чтобы привязать Telegram, нажмите кнопку «Поделиться номером» и отправьте свой номер: "
        "он должен совпадать с номером в вашем профиле студента.")
SHARE_KB = {"keyboard": [[{"text": "Поделиться номером", "request_contact": True}]], "resize_keyboard": True, "one_time_keyboard": True}


def enabled():
    return bool(settings.TELEGRAM_BOT_TOKEN)


def api_call(method, payload):
    """Вызов Bot API. Ошибки сети не должны ронять запрос пользователя: пишем в лог и возвращаем None."""
    if not enabled():
        return None
    req = urllib.request.Request(f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}/{method}",
                                 data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=6) as r:  # noqa: S310 — адрес фиксирован
            return json.loads(r.read().decode())
    except Exception as e:
        log.warning("telegram %s failed: %s", method, type(e).__name__)  # токен в сообщение не попадает
        return None


def send_message(chat_id, text, reply_markup=None):
    body = {"chat_id": chat_id, "text": text}
    if reply_markup:
        body["reply_markup"] = reply_markup
    r = api_call("sendMessage", body)
    return bool(r and r.get("ok"))


def find_user_by_phone(phone):
    """Единственный активный пользователь с таким номером; при нуле или нескольких совпадениях — None и причина."""
    p = normalize_phone(phone)
    if not p:
        return None, "bad_phone"
    clean = Replace(Replace(Replace(Replace("phone_number", Value(" "), Value("")), Value("-"), Value("")),
                            Value("+"), Value("")), Value("("), Value(""))  # номера в профилях могут быть с пробелами и скобками
    cands = [u for u in User.objects.filter(is_active=True).annotate(_d=clean).filter(_d__endswith=p[-9:])
             if normalize_phone(u.phone_number) == p]
    if not cands:
        return None, "not_found"
    if len(cands) > 1:
        return None, "ambiguous"
    return cands[0], ""


def handle_update(update):
    """Разбор одного update от Telegram. Бот отвечает только в личных чатах."""
    msg = update.get("message") if isinstance(update, dict) else None
    if not isinstance(msg, dict) or (msg.get("chat") or {}).get("type") != "private":
        return
    chat_id, frm = msg["chat"]["id"], msg.get("from") or {}
    contact, text = msg.get("contact"), (msg.get("text") or "").strip()
    if contact:
        if contact.get("user_id") != frm.get("id"):  # нельзя привязать чужой номер, переслав контакт
            return send_message(chat_id, "Нужно отправить именно свой номер кнопкой «Поделиться номером».", SHARE_KB)
        user, why = find_user_by_phone(contact.get("phone_number"))
        if not user:
            return send_message(chat_id, {
                "bad_phone": "Номер не похож на узбекский (+998…).",
                "ambiguous": "Этот номер указан у нескольких пользователей. Обратитесь в деканат.",
            }.get(why, "Этот номер не найден в профилях. Обратитесь в деканат: нужно внести ваш номер в систему."))
        if User.objects.filter(telegram_chat_id=chat_id).exclude(pk=user.pk).exists():
            return send_message(chat_id, "Этот Telegram уже привязан к другому профилю. Обратитесь в деканат.")
        user.telegram_chat_id, user.telegram_linked_at = chat_id, timezone.now()
        user.save(update_fields=["telegram_chat_id", "telegram_linked_at"])
        return send_message(chat_id, f"Готово, Telegram привязан к профилю: {user.full_name or user.login}.\n"
                                     "Теперь на странице входа можно нажать «Забыли пароль» и получить код здесь.",
                            {"remove_keyboard": True})
    if text.startswith("/unlink"):
        n = User.objects.filter(telegram_chat_id=chat_id).update(telegram_chat_id=None, telegram_linked_at=None)
        return send_message(chat_id, "Telegram отвязан." if n else "Этот Telegram ни к чему не привязан.")
    return send_message(chat_id, HELP, SHARE_KB)
