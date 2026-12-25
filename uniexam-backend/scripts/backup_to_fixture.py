"""Превращает дамп PostgreSQL (.backup, формат custom) в Django-фикстуру для `manage.py loaddata`.
Читает дамп сам (pip install pgdumplib), поэтому не зависит от версии pg_restore.

    python scripts/backup_to_fixture.py unioes.backup unioes_data.json
    python manage.py migrate
    python manage.py loaddata unioes_data.json

Переносятся пользователи и все данные экзаменов. НЕ переносятся: файлы снимков прокторинга (их нет в дампе),
журнал входов, токены сессий (после переноса все входят заново). Файл фикстуры содержит персональные данные
и хеши паролей: не добавляйте его в git.
"""
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
os.environ.setdefault("DB_NAME", "")  # настройки не должны подключаться к базе
import django  # noqa: E402

django.setup()
import pgdumplib  # noqa: E402
from django.apps import apps  # noqa: E402

ORDER = ["users.user", "exams.group", "exams.subject", "exams.exam", "exams.question", "exams.examvariant",
         "exams.teachingassignment", "exams.attempt", "exams.answer", "exams.attemptevent", "exams.appeal",
         "exams.questioncredit", "exams.deletionrequest", "exams.auditlog", "exams.clientinfo"]


def convert(f, raw):
    if raw is None:
        return None
    t = f.get_internal_type()
    if t == "BooleanField":
        return raw in ("t", True, "true")
    if t == "JSONField":
        return json.loads(raw) if isinstance(raw, str) else raw
    if t in ("IntegerField", "BigIntegerField", "PositiveIntegerField", "PositiveSmallIntegerField", "SmallIntegerField", "AutoField", "BigAutoField", "ForeignKey"):
        return int(raw)
    if t == "FloatField":
        return float(raw)
    return str(raw) if not isinstance(raw, (int, float, bool)) else raw


def main(src, dst):
    dump = pgdumplib.load(src)
    tables = {}
    for e in dump.entries:
        if e.desc == "TABLE DATA":
            cols = [c.strip().strip('"') for c in re.search(r"\((.*?)\)\s+FROM", e.copy_stmt, re.S).group(1).split(",")]
            tables[e.tag] = [dict(zip(cols, row)) for row in dump.table_data(e.namespace, e.tag)]
    out, counts = [], {}
    for label in ORDER:
        model = apps.get_model(label)
        rows = tables.get(model._meta.db_table, [])
        m2m = {}
        for f in model._meta.many_to_many:  # связи многие-ко-многим лежат в отдельных таблицах дампа
            through = f.remote_field.through._meta
            a, b = f.m2m_column_name(), f.m2m_reverse_name()
            acc = defaultdict(list)
            for r in tables.get(through.db_table, []):
                acc[int(r[a])].append(int(r[b]))
            m2m[f.name] = acc
        for r in rows:
            fields = {}
            for f in model._meta.concrete_fields:
                if f.primary_key or f.column not in r:
                    continue
                fields[f.name] = convert(f, r[f.column])
            pk = int(r[model._meta.pk.column])
            for name, acc in m2m.items():
                if name in ("groups", "user_permissions") and label == "users.user":
                    continue  # права Django создаются заново при migrate
                fields[name] = sorted(acc.get(pk, []))
            out.append({"model": label, "pk": pk, "fields": fields})
        counts[label] = len(rows)
    Path(dst).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    for k, v in counts.items():
        print(f"{k}: {v}")
    print(f"Записано {len(out)} объектов в {dst}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(*sys.argv[1:])
