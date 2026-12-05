# Документация проекта

Перед изменениями читать этот файл. GitNexus и навыки gitnexus-* использовать
только по явному запросу владельца. Текущие credentials/state/отчёты не входят в Git.

## Руководства

- [Установка и первый запуск](getting-started.md) — свои ключи, read-only → canary → trial → daily.
- [Эксплуатация](operations.md) — таймер, диагностика, восстановление, смена credentials.
- [Архитектура](architecture.md) — компоненты, авторизация, checkpoints и ограничения.
- [Локальная модель](local-model.md) — необязательная совместимость с уже работающим сервисом.
- [Telegram-оповещения](telegram.md) — независимый итог дня, очередь доставки и сторож недобора.
- [Разработка](../CONTRIBUTING.md), [безопасность](../SECURITY.md), [изменения](../CHANGELOG.md).

В текущем дереве нет личных session-журналов, данных развёртывания и копии отдельного
проекта raspberry-llm. Исторические версии сохранены в Git; Git history не переписывалась.
Инструкция для нового пользователя не должна зависеть от конкретного Pi, SSH alias,
домена, курса или прокси автора.

## Стабильные контракты

Цель по умолчанию — **25 новых correct/score=1 за UTC-день**, рекомендуемый профиль —
choice. Эти значения не доказывают решаемость всех кандидатов. Пользователь вводит
собственные OAuth credentials Stepik и Groq API key через локальный скрытый ввод.
Ожидаемый Stepik account ID проверяется до работы и при подтверждении результата.

До любых POST необходим полный свежий read-only аудит требуемого scope и профиля.
Экзамен/недоступность/неподдерживаемый тип — ожидаемое исключение; ошибка API — ошибка
чтения. `inventory_complete` относится только к указанному scope/типам.
После полного аудита write-worker свежими GET проверяет access, progress и history.

Пробы привязаны к аккаунту, модели/параметрам и prompt version. Изменение prompt или
model binding требует новых живых проб. Удалённый SHA весов Groq недоступен;
используются provider metadata. Не сбрасывать существующие state/checkpoints при обновлении.
Не имитировать визуальную сверку пользователя. Автозапуск требует подтверждённого
целевого дня и приватного daily-plan.

Любой неоднозначный POST сохраняет WAL sending и блокирует новые записи до reconcile.
Каждый child получает уникальный run_id и отдельный отчёт; родитель проверяет код
завершения и привязку отчёта. Потеря write-report означает неизвестное число POST.
Глобальный бюджет — 100 новых attempts/UTC-день, один writer, запас 20 минут до 00:00 UTC.

## Карта исходников

| Файл | Назначение |
| --- | --- |
| configure.py / config.py | Первичная настройка со своими ключами; приватная атомарная запись |
| configure_groq.py / rotate_oauth.py | Проверка и замена credentials существующей установки |
| stepik.py | HTTPS-клиент, ownership/progress/verdict и сетевые метрики |
| audit.py | Возобновляемый GET-only аудит и безопасная полнота scope |
| bot.py | Canary/trial/submit/reconcile и подтверждение новых решений |
| solver.py / groq_solver.py | Валидация ответов, локальный и Groq adapters |
| daily.py / run_reports.py | Ежедневный orchestration и отдельные worker reports |
| daily_status.py | Read-only повторная проверка дня |
| reporting.py | Чистые запросы к подтверждениям в журнале без сети и записи |
| notifications/ | Отдельный домен оповещений: policy, read source, outbox, Telegram adapter |
| notify.py / configure_telegram.py | Composition CLI и скрытая привязка Telegram-чата |
| storage.py | Flock и атомарный WAL/state |
| scripts/ | Установка systemd и проверяемый source-only ZIP |
| tests/ | Искусственные задачи/аккаунты/transports; реальных ключей не требуется |

## Проверки изменений

```bash
python3 -m unittest discover -s tests -q
python3 scripts/package.py --check
bash -n scripts/install-systemd.sh
bash -n scripts/install-notifications.sh
```

CI выполняет офлайн-проверки. Его успех не означает живую проверку чужого аккаунта,
доступность Groq в регионе, срабатывание systemd timer или полный reboot устройства.
Живые проверки выполнять отдельно, сохраняя приватные отчёты вне репозитория.
