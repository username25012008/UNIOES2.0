"""Прокторинг: настройки экзамена, приём снимков, проверка лица, журнал устройств.

Важно понимать границы. Всё, что работает в браузере студента, студент контролирует сам: он может подменить
скрипт, виртуальную камеру или запустить экзамен на втором компьютере. Поэтому система не «непробиваемая»,
а делает три вещи: (1) сервер сам решает то, что можно решить на сервере (время, IP, допуск к старту,
приём ответов), (2) оставляет следы для проверки человеком (снимки, события, IP), (3) обнаруживает
молчание: если защита «выключена» на стороне клиента, снимки перестают приходить, и это видно серверу.
"""
import base64
import binascii
import hashlib
import ipaddress
import socket
import urllib.error
import urllib.parse
import urllib.request
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.utils import timezone

from users.netutil import client_ip, describe_agent, geo_lookup, user_agent

from . import face
from .models import Attempt, AttemptEvent, ClientInfo, ProctorSnapshot

DEFAULTS = {
    "log_ip": True,             # писать IP и устройство в попытке
    "fullscreen": True,         # полноэкранный режим (выход = нарушение)
    "tab_switch": True,         # уход со вкладки/окна = нарушение
    "block_copy": True,         # блок копирования/вставки/печати/меню, попытки пишутся в журнал
    "face_verify": "off",       # off | flag (пустить, но отметить) | block (не пустить при несовпадении)
    "face_strictness": "normal",  # normal | strict
    "snapshots": False,         # периодические снимки с камеры во время экзамена
    "snapshot_interval": 60,    # секунд между снимками (20..300)
    "detect_faces": False,      # события «нет лица» / «несколько лиц» (нужны снимки)
    "strict": False,            # без свежих снимков ответы не сохраняются (нужны снимки)
    "max_violations": None,     # лимит нарушений до автозавершения; None — общий лимит системы
    "entry_code": False,        # вход по коду, у каждой группы свой (код видит наблюдатель)
    "roll_call": False,         # начать экзамен может только тот, кого отметили на перекличке как «присутствует»
}
BOOLS = ("log_ip", "fullscreen", "tab_switch", "block_copy", "snapshots", "detect_faces", "strict", "entry_code", "roll_call")
FACE_MODES = ("off", "flag", "block")
STRICTNESS = ("normal", "strict")
# порог «расстояния» face-api в браузере (меньше = похожее) и косинусной близости SFace на сервере (больше = похожее)
CLIENT_MAX_DISTANCE = {"normal": 0.5, "strict": 0.4}
SERVER_MIN_SCORE = {"normal": 0.363, "strict": 0.45}
MAX_FACE_TRIES = 5  # неудачных проверок лица на экзамен за 10 минут


class ProctorError(ValueError):
    pass


def normalize(raw):
    """Проверяет настройки от преподавателя и достраивает значениями по умолчанию."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ProctorError("Настройки прокторинга должны быть объектом")
    unknown = set(raw) - set(DEFAULTS)
    if unknown:
        raise ProctorError("Неизвестные настройки: " + ", ".join(sorted(unknown)))
    cfg = {**DEFAULTS, **raw}
    for k in BOOLS:
        if not isinstance(cfg[k], bool):
            raise ProctorError(f"{k}: нужно true или false")
    if cfg["face_verify"] not in FACE_MODES:
        raise ProctorError("face_verify: off, flag или block")
    if cfg["face_strictness"] not in STRICTNESS:
        raise ProctorError("face_strictness: normal или strict")
    iv = cfg["snapshot_interval"]
    if isinstance(iv, bool) or not isinstance(iv, int) or not 20 <= iv <= 300:
        raise ProctorError("snapshot_interval: целое число секунд от 20 до 300")
    mv = cfg["max_violations"]
    if mv is not None and (isinstance(mv, bool) or not isinstance(mv, int) or not 1 <= mv <= 20):
        raise ProctorError("max_violations: от 1 до 20 или пусто")
    if (cfg["detect_faces"] or cfg["strict"]) and not cfg["snapshots"]:
        raise ProctorError("«Нет лица/несколько лиц» и «строгий режим» работают только при включённых снимках")
    return cfg


def cfg(exam):
    """Настройки экзамена. Для старых экзаменов (поле пустое) — прежнее поведение: контроль браузера включён."""
    try:
        return normalize(exam.proctoring)
    except ProctorError:
        return dict(DEFAULTS)


def needs_camera(c):
    return c["face_verify"] != "off" or c["snapshots"]


def max_violations(c):
    return c["max_violations"] or settings.EXAM_MAX_VIOLATIONS


def counted_kinds(c):
    kinds = []
    if c["tab_switch"]:
        kinds += ["tab_hidden", "window_blur"]
    if c["fullscreen"]:
        kinds.append("fullscreen_exit")
    return tuple(kinds)


# kind события → какая настройка его включает (None — всегда пишем)
EVENT_SETTING = {
    "tab_hidden": "tab_switch", "window_blur": "tab_switch", "fullscreen_exit": "fullscreen",
    "copy_attempt": "block_copy", "paste_attempt": "block_copy", "print_attempt": "block_copy",
    "devtools_key": "block_copy", "context_menu": "block_copy", "camera_off": "snapshots",
}


def event_enabled(c, kind):
    key = EVENT_SETTING.get(kind)
    return True if key is None else bool(c[key])


def public_cfg(exam):
    """То, что видит студент: какие правила действуют (без внутренних порогов)."""
    c = cfg(exam)
    return {**c, "camera": needs_camera(c), "any": bool(
        c["fullscreen"] or c["tab_switch"] or c["block_copy"] or c["log_ip"] or needs_camera(c))}


# ───────── Изображения ─────────
def read_image(value, limit=None):
    """data:image/...;base64,XXX или просто base64 → (bytes, расширение). ProctorError, если это не JPEG/PNG/WebP."""
    limit = limit or settings.PROCTOR_MAX_IMAGE_BYTES
    if not isinstance(value, str) or not value:
        raise ProctorError("Нет изображения")
    if value.startswith("data:"):
        value = value.partition(",")[2]
    if len(value) > limit * 4 // 3 + 16:
        raise ProctorError("Изображение слишком большое")
    try:
        raw = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        raise ProctorError("Некорректное изображение")
    if len(raw) > limit:
        raise ProctorError("Изображение слишком большое")
    ext = sniff(raw)
    if not ext:
        raise ProctorError("Допустимы только JPEG, PNG и WebP")
    return raw, ext


def sniff(raw):
    if raw[:3] == b"\xff\xd8\xff":
        return "jpg"
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "webp"
    return None


# ───────── Эталонное фото (поле image у пользователя) ─────────
def _public_host(host):
    """Адрес должен быть публичным: иначе через «фото» можно ходить во внутреннюю сеть сервера (SSRF)."""
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            return False
    return bool(infos)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


def fetch_reference(user):
    """Эталонное фото студента (байты) или None. Результат кэшируется на 10 минут."""
    url = (user.image or "").strip()
    if not url:
        return None
    key = "refphoto:" + hashlib.sha256(url.encode()).hexdigest()
    hit = cache.get(key)
    if hit:
        return hit
    parts = urllib.parse.urlsplit(url)
    allowed = settings.REFERENCE_PHOTO_HOSTS
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    if allowed and parts.hostname not in allowed:
        return None
    if not allowed and not _public_host(parts.hostname):
        return None
    try:
        opener = urllib.request.build_opener(_NoRedirect)
        with opener.open(urllib.request.Request(url, headers={"User-Agent": "UniExam"}), timeout=5) as r:
            raw = r.read(2_000_001)
    except (urllib.error.URLError, OSError, ValueError):
        return None
    if len(raw) > 2_000_000 or not sniff(raw):
        return None
    cache.set(key, raw, 600)
    return raw


# ───────── Проверка лица ─────────
def evaluate_face(user, snap_bytes, client_distance, c):
    """Возвращает dict: matched, score, source, faces, status, reason.
    Серверная сверка (если доступна) главнее браузерной: браузер студент может подделать."""
    strict = c["face_strictness"]
    ref = fetch_reference(user)
    if ref is None:
        return {"matched": None, "score": None, "source": "", "faces": None, "status": "review",
                "reason": "Нет эталонного фото в профиле — обратитесь к администратору"}
    srv = face.compare(ref, snap_bytes, SERVER_MIN_SCORE[strict])
    if srv is not None:
        if srv["faces"] != 1:
            reason = "На снимке не видно лица" if srv["faces"] == 0 else "На снимке несколько лиц"
            return {"matched": False, "score": srv["score"], "source": "server", "faces": srv["faces"],
                    "status": "failed", "reason": reason}
        return {"matched": srv["match"], "score": srv["score"], "source": "server", "faces": 1,
                "status": "verified" if srv["match"] else "failed",
                "reason": "" if srv["match"] else "Лицо не совпадает с фото в профиле"}
    # серверной сверки нет — остаётся слово браузера (не доказательство, но след для проверяющего)
    if not isinstance(client_distance, (int, float)) or isinstance(client_distance, bool) or client_distance < 0:
        return {"matched": None, "score": None, "source": "client", "faces": None, "status": "review",
                "reason": "Браузер не передал результат сравнения лица"}
    ok = client_distance <= CLIENT_MAX_DISTANCE[strict]
    return {"matched": ok, "score": float(client_distance), "source": "client", "faces": None,
            "status": "client_ok" if ok else "failed",
            "reason": "" if ok else "Лицо не совпадает с фото в профиле"}


def save_snapshot(exam, student, attempt, kind, raw, ext, result=None, client_distance=None, faces=None):
    result = result or {}
    s = ProctorSnapshot(exam=exam, student=student, attempt=attempt, kind=kind,
                        matched=result.get("matched"), score=result.get("score"), source=result.get("source", ""),
                        client_distance=client_distance if isinstance(client_distance, (int, float)) else None,
                        faces=result.get("faces") if result.get("faces") is not None else faces)
    s.image.save(f"s.{ext}", ContentFile(raw), save=False)
    s.save()
    return s


def face_tries_key(exam_id, user_id):
    return f"face_fail:{exam_id}:{user_id}"


def face_locked(exam, user):
    return (cache.get(face_tries_key(exam.id, user.id)) or 0) >= MAX_FACE_TRIES


def count_face_fail(exam, user):
    key = face_tries_key(exam.id, user.id)
    cache.add(key, 0, 600)
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, 1, 600)


# ───────── Устройство и IP ─────────
def _clean_meta(meta):
    """Данные устройства от браузера: только короткие скаляры, без вложенности."""
    if not isinstance(meta, dict):
        return {}
    out = {}
    for k in ("platform", "screen", "tz", "lang", "webdriver", "cores", "touch", "cameras"):
        v = meta.get(k)
        if isinstance(v, (str, int, float, bool)):
            out[k] = v[:60] if isinstance(v, str) else v
    return out


def record_client(request, attempt, kind, meta=None):
    ip = client_ip(request)
    ClientInfo.objects.create(attempt=attempt, kind=kind, ip=ip, geo=geo_lookup(ip), user_agent=user_agent(request),
                              meta=_clean_meta(meta))
    Attempt.objects.filter(pk=attempt.pk).update(last_ip=ip)


def add_event(attempt, kind):
    from .views_flow import MAX_EVENTS
    if attempt.events.count() < MAX_EVENTS:
        AttemptEvent.objects.create(attempt=attempt, kind=kind)


def check_ip_change(request, attempt, c):
    """Если IP или браузер сменились посреди экзамена — запись и событие. Дёшево: сравнение с last_ip."""
    if not c["log_ip"]:
        return
    ip = client_ip(request)
    if ip and attempt.last_ip and ip != attempt.last_ip:
        record_client(request, attempt, "change")
        add_event(attempt, "ip_changed")
    elif ip and not attempt.last_ip:
        Attempt.objects.filter(pk=attempt.pk).update(last_ip=ip)


def note_gap(attempt):
    """Одно событие «камера молчала» на один провал (чтобы не множить при каждом сохранении ответа)."""
    since = attempt.last_heartbeat or attempt.started_at
    if not attempt.events.filter(kind="proctor_gap", created_at__gt=since).exists():
        add_event(attempt, "proctor_gap")


def snapshot_overdue(attempt, c, now=None):
    """Снимки включены, а свежего нет (камеру отключили или подменили скрипт)."""
    if not c["snapshots"]:
        return False
    now = now or timezone.now()
    last = attempt.last_heartbeat or attempt.started_at
    return now - last > timedelta(seconds=c["snapshot_interval"] * 3 + 30)


def describe(ua):
    return describe_agent(ua)
