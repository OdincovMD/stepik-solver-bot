"""Notification policy and text. No filesystem, Telegram, solver or systemd imports."""
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class DayFacts:
    day: date
    target: int
    accepted: int
    submissions: int | None
    unresolved: int = 0
    has_report: bool = False
    reason: str = ""
    running: bool = False
    source_error: str = ""
    models: tuple[str, ...] = ()


@dataclass(frozen=True)
class Event:
    key: str
    text: str


SUCCESS = {"target_reached", "target_already_reached"}


def notification(facts, *, deadline=False):
    """One stable success ID/day; changes in a failure's counters can notify again."""
    if facts.source_error:
        status, title = "unknown", "⚠️ Не удалось проверить результат Stepik"
    elif facts.running and not deadline:
        return None
    elif facts.unresolved:
        status, title = "unresolved", "🚨 Есть неопределённые отправки Stepik"
    elif facts.accepted >= facts.target and facts.has_report and facts.reason in SUCCESS:
        status, title = "success", "✅ Дневная цель Stepik выполнена"
    elif not facts.has_report:
        if not deadline:
            return None
        status, title = "no_report", "🚨 Нет завершённого отчёта Stepik за сегодня"
    elif facts.accepted >= facts.target:
        status, title = "run_error", "⚠️ Цель Stepik достигнута, но запуск завершился с ошибкой"
    elif facts.accepted == 0:
        status, title = "zero", "🚨 Сегодня нет ни одного нового правильного решения Stepik"
    else:
        status, title = "shortfall", "⚠️ Дневная цель Stepik не достигнута"
    suffix = "" if status == "success" else f":{facts.accepted}:{facts.unresolved}:{facts.reason}:{facts.source_error}"
    key = f"{facts.day.isoformat()}:{status}{suffix}"
    lines = [title, f"UTC-день: {facts.day.isoformat()}"]
    if facts.source_error:
        lines += ["Счётчик неизвестен. Проверьте состояние бота и приватные журналы."]
    else:
        lines += [f"Новых correct / score=1: {facts.accepted}/{facts.target}",
                  "Отправок ответов: " + (str(facts.submissions) if facts.submissions is not None else "неизвестно"),
                  f"Недобор: {max(0, facts.target - facts.accepted)}"]
        if facts.unresolved:
            lines += [f"Неопределённых отправок: {facts.unresolved}"]
        if facts.running:
            lines += ["Процесс ещё работает; это проверка на установленный срок."]
        if facts.reason and facts.reason not in SUCCESS:
            lines += [f"Причина остановки: {facts.reason}"]
        if facts.models:
            lines += ['Использованы модели: ' + '; '.join(facts.models)]
    lines += ["Источник: подтверждения в локальном журнале бота."]
    return Event(key, "\n".join(lines))
