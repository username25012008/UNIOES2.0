"""IP клиента и краткое описание устройства (для журнала входов и прокторинга)."""
import re

from django.conf import settings


def client_ip(request):
    """IP клиента. X-Forwarded-For учитывается ТОЛЬКО если сервер стоит за вашим прокси (TRUST_PROXY_HEADERS=1),
    иначе клиент мог бы подставить любой адрес. Берём адрес, добавленный ближайшим доверенным прокси."""
    if getattr(settings, "TRUST_PROXY_HEADERS", False):
        parts = [p.strip() for p in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",") if p.strip()]
        hops = max(1, getattr(settings, "PROXY_HOPS", 1))
        if len(parts) >= hops:
            return parts[-hops][:45]
    return (request.META.get("REMOTE_ADDR") or "")[:45] or None


def user_agent(request):
    return (request.META.get("HTTP_USER_AGENT") or "")[:300]


_BROWSERS = [("Edg/", "Edge"), ("OPR/", "Opera"), ("YaBrowser/", "Yandex"), ("Firefox/", "Firefox"),
             ("Chrome/", "Chrome"), ("Safari/", "Safari")]
_OS = [("Windows", "Windows"), ("Android", "Android"), ("iPhone", "iOS"), ("iPad", "iPadOS"),
       ("Mac OS X", "macOS"), ("CrOS", "ChromeOS"), ("Linux", "Linux")]


def describe_agent(ua):
    """«Chrome 120 · Windows» — только для удобного чтения, не для безопасности."""
    browser = next((f"{n} {m.group(1)}" for k, n in _BROWSERS
                    if k in ua and (m := re.search(re.escape(k) + r"(\d+)", ua))), "")
    os_ = next((n for k, n in _OS if k in ua), "")
    return " · ".join(x for x in (browser, os_) if x) or "неизвестно"


def geo_lookup(ip):
    """Город/страна по IP. Работает, только если установлен geoip2 и задан GEOIP_DB (файл GeoLite2-City.mmdb)."""
    path = getattr(settings, "GEOIP_DB", "")
    if not path or not ip:
        return ""
    try:
        import geoip2.database
        with geoip2.database.Reader(path) as r:
            c = r.city(ip)
            return ", ".join(x for x in (c.city.name, c.country.name) if x)[:80]
    except Exception:  # нет библиотеки/базы, приватный адрес и т.п. — просто без геопозиции
        return ""
