# Резервные копии

Копии нужны для двух вещей: базы данных (результаты, ответы, апелляции) и папки `proctor_data/` (снимки с камеры).

## Что запускать
`scripts/backup.sh` делает `pg_dump -Fc` (для SQLite копирует файл), архивирует `proctor_data/` и удаляет копии старше 14 дней.
Параметры берутся из `.env`: `DB_*`; необязательно `BACKUP_DIR` (по умолчанию `~/uniexam-backups`) и `BACKUP_KEEP_DAYS`.

## Расписание (cron)
```
# каждую ночь в 03:00 и дополнительно в 14:00 в дни экзаменов
0 3 * * *  /путь/к/uniexam-backend/scripts/backup.sh >> /var/log/uniexam-backup.log 2>&1
```
Копии, лежащие на том же диске, что и сервер, при поломке диска пропадут вместе с ним: раз в день копируйте `BACKUP_DIR` на другой компьютер или в облако (`rclone`, `scp`).

## Восстановление
```
createdb unioes_db_restore
pg_restore -d unioes_db_restore --no-owner db_2026-12-24_0300.backup
tar -xzf proctor_2026-12-24_0300.tar.gz        # вернёт proctor_data/
```
Версия `pg_restore` должна быть не ниже версии сервера, который делал копию. Проверяйте восстановление хотя бы раз в семестр: копия, которую ни разу не восстанавливали, не считается рабочей.

## Что не копировать в git
`.env`, `logs/`, `proctor_data/`, `face_models/`, файлы `*.backup`: в них пароли и персональные данные студентов.

## Supabase как хостинг PostgreSQL
Если база переезжает в Supabase, в `.env` меняются только `DB_HOST` (адрес pooler), `DB_PORT`, `DB_USER`, `DB_PASSWORD` и `DB_SSLMODE=require`. Подробнее будет в этапе 6.

## Supabase

Supabase сам делает ежедневные копии (Dashboard → Database → Backups; хранение зависит от тарифа). Свои копии:

- **Вручную / по cron:** `BACKUP_DB_URL="postgresql://postgres.<ref>:<пароль>@aws-0-<регион>.pooler.supabase.com:5432/postgres" bash scripts/backup.sh`
  (порт 5432, Session pooler; Transaction pooler на 6543 для `pg_dump` не подходит).
- **GitHub Actions:** `.github/workflows/backup.yml` каждый день в 02:00 (Ташкент) кладёт дамп в артефакты на 14 дней. Добавьте секрет `SUPABASE_DB_URL` и держите репозиторий приватным.
- **Восстановление:** `pg_restore --no-owner --no-acl -d "<строка подключения>" unioes_YYYY-MM-DD.backup` (версия клиента не ниже 17).
- Снимки прокторинга лежат не в базе, их копируйте отдельно (`proctor_data/`).
