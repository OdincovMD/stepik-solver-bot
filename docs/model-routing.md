# Cloudflare → Groq при исчерпании лимита

Порядок фиксирован: **Cloudflare `@cf/openai/gpt-oss-120b` → Groq
`openai/gpt-oss-120b`**. Ключи пользователя хранятся отдельно вне Git.
Маршрутизатор работает внутри процесса бота, отдельный сервер не нужен.

## Правила

- Только явный HTTP 429 позволяет перейти к следующему API. Таймаут, 401/403/5xx,
  неправильный JSON, отказ модели и обрезанный ответ не вызывают повторной
  генерации через другой API для этой задачи.
- Cloudflare 3036: пауза до 00:00 UTC. Для остальных 429 используется числовой
  `Retry-After` в секундах; по умолчанию Cloudflare 60 секунд, Groq 10 секунд.
  Временная нехватка мощности Cloudflare 3040 тоже приходит с HTTP 429.
- Паузы сохраняются в приватном `STATE_DIR/model-routing/status.json` и переживают
  перезапуск. После паузы первым снова проверяется Cloudflare.
- За одну попытку Stepik каждый API вызывается для генерации максимум один раз.
  Переключение происходит до WAL/POST ответа без создания второй попытки Stepik.
  Неопределённый Stepik POST по-прежнему требует GET-reconcile.
- Если оба API ограничены, запуск останавливается; новый запуск во время паузы
  не создаёт попытки Stepik. Обычный systemd retry остаётся включённым.
- Общая цель 25 correct/score=1, лимит 100 кандидатов, свежие access/progress/history
  GET и UTC-запас не зависят от провайдера. Счётчики не обнуляются.

Тариф и ограничения пользователь контролирует у провайдера. Бот не включает
платный план. Справка Cloudflare: [коды ошибок](https://developers.cloudflare.com/workers-ai/platform/errors/),
[сброс дневной квоты](https://developers.cloudflare.com/workers-ai/platform/pricing/).

## Активация

Нужны свои `groq.key`, [cloudflare.json](cloudflare.md), `stepik.env` и действующий
`daily-plan.json`. Сначала выполните проверку:

```bash
.venv/bin/stepik-solver configure-routing --check
```

Это только GET каталогов: без генерации, отправок Stepik и записи состояния.
Политика требует **отдельный реальный целевой UTC-день каждого провайдера**:
target новых correct/score=1 с его native model digest и тем же профилем.
Новый пользователь проходит [canary, визуальную сверку, trial и целевой день](getting-started.md)
для каждого адаптера. Нельзя копировать Groq-пробы под именем Cloudflare.

Когда оба провайдера проверены и владелец выбрал автоматическую политику:

```bash
.venv/bin/stepik-solver configure-routing --activate
```

Команда блокирует writer/daily, проверяет OAuth-аккаунт, отсутствие неоднозначных
отправок и реальные verdict/score/attempt ownership/step progress/server time
нужного числа результатов каждого API. Ответы не отправляются.
Создаются приватный `routing.json` (0600), отдельный `routing_authorization`,
обновляется binding daily-plan, в stepik.env устанавливается `LLM_PROVIDER=priority`.
Canary/trial/native daily markers сохраняются; визуальная сверка не имитируется.
Порядок API, prompt, параметры и оба native digest входят в общий binding.

Резервные копии находятся в `STATE_DIR/maintenance/routing-*`. Обычная ошибка
записи откатывает изменения; потеря питания между файлами даёт несовпадение
binding и остановку до отправок. При восстановлении сохраняйте актуальный журнал.
Для других путей доступны `--env-file`, `--routing-file`, `--cloudflare-config`,
`--groq-key-file`. Секреты не передаются в аргументах. Не редактируйте digest вручную.

## Уведомления и диагностика

`stepik-notify.timer` сообщает в личный Telegram выбранный API/модель для следующих
запросов, ограниченный API с концом паузы, переключение и исчерпание обоих API.
Обычно доставка занимает до пяти минут. В ежедневном итоге перечисляются
фактически использованные модели. Отдельные ID событий не вытесняют итог дня.
Ошибка Telegram не блокирует решатель; поллер не вызывает LLM/Stepik.

```bash
.venv/bin/stepik-solver doctor
.venv/bin/stepik-solver notify --poll
systemctl status stepik-daily-bot.timer stepik-notify.timer
```

`doctor` использует GET без генерации и изменения cooldown/очереди. Он не
подтверждает наличие квоты генерации у резервного API. Приватные worker reports
сохраняют actual provider/native digest и время всех вызовов модели.
Telegram и Git не содержат ключей, ответов или raw provider errors.

`routing_all_providers_limited`, `routing_provider_binding_changed`,
`routing_state_binding_mismatch` требуют проверить лимиты/конфигурацию.
Не удаляйте progress.json. При смене политики архивируйте routing-status только
после проверки остановленного writer, сохраняя ещё действующие паузы.
