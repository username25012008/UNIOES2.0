"""Добавление студентов из ответа HEMIS (/me) и из таблиц. Берутся только нужные поля:
паспортные данные, адрес, хеши и прочее из ответа HEMIS не читаются и не сохраняются."""
import csv
import io
import json

from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.db import transaction

from .models import Role, User
from .phone import normalize_phone

MAX_ROWS = 3000
_url = URLValidator(schemes=["http", "https"])
ALIASES = {
    "login": "student_id_number", "id": "student_id_number", "student_id_number": "student_id_number", "логин": "student_id_number",
    "full_name": "full_name", "name": "full_name", "фио": "full_name",
    "group": "group", "группа": "group", "phone": "phone", "телефон": "phone", "image": "image", "фото": "image",
    "email": "email", "faculty": "faculty", "факультет": "faculty",
}


def _name(v):
    if isinstance(v, dict):
        return str(v.get("name") or "").strip()
    return str(v or "").strip()


def map_student(p):
    """Объект /me HEMIS (или {'data': {...}}) → поля нашего пользователя. ValueError с понятным текстом при ошибке."""
    if not isinstance(p, dict):
        raise ValueError("Запись должна быть объектом")
    if isinstance(p.get("data"), dict):
        p = p["data"]
    login = str(p.get("student_id_number") or p.get("login") or "").strip()
    if not (login.isdigit() and len(login) == 12):
        raise ValueError("Нет ID студента из 12 цифр (student_id_number)")
    group = _name(p.get("group"))
    if not group:
        raise ValueError("Не указана группа")
    if len(group) > 30:
        raise ValueError("Название группы длиннее 30 символов")
    full = str(p.get("full_name") or "").strip() or " ".join(
        str(p.get(k) or "").strip() for k in ("second_name", "first_name", "third_name")).strip()
    if not full:
        raise ValueError("Нет ФИО")
    phone_raw = p.get("phone") or p.get("phone_number")
    phone = normalize_phone(phone_raw) if phone_raw else None
    if phone_raw and not phone:
        raise ValueError("Телефон не в узбекском формате (+998XXXXXXXXX)")
    image = str(p.get("image") or "").strip() or None
    if image:
        try:
            _url(image)
        except ValidationError:
            raise ValueError("Фото должно быть ссылкой http(s)")
    sem = p.get("semester")
    return {
        "login": login, "group": group, "full_name": full[:150], "short_name": str(p.get("short_name") or "")[:60],
        "email": (str(p.get("email")).strip() or None) if p.get("email") else None,
        "phone_number": phone, "image": image,
        "edu_faculty": (_name(p.get("faculty")) or "")[:100], "edu_level": _name(p.get("level"))[:30],
        "edu_speciality": _name(p.get("specialty"))[:150],
        "edu_semester_id": sem.get("id") if isinstance(sem, dict) and isinstance(sem.get("id"), int) else None,
        # внутренний id студента в HEMIS (поле id ответа /me); в таблицах колонка id — это логин, её не берём
        "person_id": p["id"] if isinstance(p.get("id"), int) and p.get("student_id_number") else None,
    }


def read_rows(name, raw):
    """.json (список объектов /me или {'data':[...]}), .csv и .xlsx (колонки: login, full_name, group, phone, image)."""
    name = (name or "").lower()
    if name.endswith(".json"):
        try:
            data = json.loads(raw.decode("utf-8-sig"))
        except (ValueError, UnicodeDecodeError):
            raise ValueError("Файл не является корректным JSON (UTF-8)")
        return as_list(data)
    if name.endswith((".csv", ".xlsx")):
        if name.endswith(".csv"):
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                raise ValueError("CSV должен быть в UTF-8")
            table = list(csv.reader(io.StringIO(text)))
        else:
            from openpyxl import load_workbook
            try:
                table = [list(r) for r in load_workbook(io.BytesIO(raw), read_only=True, data_only=True).active.iter_rows(values_only=True)]
            except Exception:
                raise ValueError("Не удалось прочитать Excel (нужен .xlsx)")
        if not table:
            raise ValueError("Файл пустой")
        cols = [ALIASES.get(str(h).strip().lower()) if h is not None else None for h in table[0]]
        if "student_id_number" not in cols:
            raise ValueError("В первой строке нужна колонка login (ID студента)")
        out = []
        for row in table[1:]:
            if not any(str(x or "").strip() for x in row):
                continue
            d = {c: (str(v).strip() if v is not None else "") for c, v in zip(cols, row) if c}
            if isinstance(row[cols.index("student_id_number")], float):  # Excel хранит число как 546251100227.0
                d["student_id_number"] = str(int(row[cols.index("student_id_number")]))
            out.append(d)
        return out
    raise ValueError("Поддерживаются .json, .csv и .xlsx")


def as_list(data):
    if isinstance(data, dict):
        inner = data.get("data")
        if isinstance(inner, dict) and isinstance(inner.get("items"), list):
            return inner["items"]
        if isinstance(inner, list):
            return inner
        return [data]  # один ответ /me
    if isinstance(data, list):
        return data
    raise ValueError("Ожидался объект /me или список таких объектов")


def import_students(rows, apply=True):
    """Создаёт новых студентов и обновляет профиль существующих (повторный запуск = синхронизация).
    Новые студенты получают неиспользуемый пароль: войти можно только после «Забыли пароль» через Telegram.
    Возвращает {created, updated, unchanged, errors:[{row, login, error}]}."""
    from exams.models import Group
    if len(rows) > MAX_ROWS:
        raise ValueError(f"Не более {MAX_ROWS} студентов за раз")
    res = {"created": 0, "updated": 0, "unchanged": 0, "errors": []}
    seen = set()
    for n, raw in enumerate(rows, start=1):
        login = ""
        try:
            d = map_student(raw)
            login = d["login"]
            if login in seen:
                raise ValueError("ID повторяется в файле")
            seen.add(login)
            u = User.objects.filter(login=login).first()
            if u and u.role != Role.STUDENT:
                raise ValueError(f"Пользователь с таким ID уже есть с ролью «{u.get_role_display()}»")
            fields = {k: v for k, v in d.items() if k not in ("login", "group")}
            fields["edu_group"] = d["group"]
            if u is None:
                if apply:
                    with transaction.atomic():
                        if not Group.objects.filter(name__iexact=d["group"]).exists():
                            Group.objects.create(name=d["group"])
                        nu = User(login=login, role=Role.STUDENT, **fields)
                        nu.set_unusable_password()
                        nu.save()
                res["created"] += 1
                continue
            changed = []
            for k, v in fields.items():
                if v in (None, "") and k not in ("edu_group",):
                    continue  # пустое значение из HEMIS не стирает то, что уже есть
                if getattr(u, k) != v:
                    changed.append((k, v))
            if changed and apply:
                with transaction.atomic():
                    for k, v in changed:
                        setattr(u, k, v)
                    u.save(update_fields=[k for k, _ in changed])
                    if not Group.objects.filter(name__iexact=d["group"]).exists():
                        Group.objects.create(name=d["group"])
            res["updated" if changed else "unchanged"] += 1
        except ValueError as e:
            if len(res["errors"]) < 100:
                res["errors"].append({"row": n, "login": login or "—", "error": str(e)})
        except Exception as e:  # например, телефон уже у другого пользователя или другая проверка БД
            if len(res["errors"]) < 100:
                res["errors"].append({"row": n, "login": login or "—", "error": f"{type(e).__name__}"})
    return res
