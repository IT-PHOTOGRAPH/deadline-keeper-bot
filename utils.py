# Вспомогательные функции: даты, время и форматирование.
import html
import re
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from config import IMPORTANCE, REMINDERS, TZ_ALIASES, TZ_LOWER


def resolve_timezone(name):
    if not name:
        return None

    key = name.strip().replace(" ", "_").lower().replace("ё", "е")
    key = TZ_ALIASES.get(key, key)
    canonical = TZ_LOWER.get(key.lower())

    if canonical is None:
        return None

    try:
        return ZoneInfo(canonical)
    except Exception:
        return None


def tz_label(tz):
    return getattr(tz, "key", str(tz))


def plural(number, one, few, many):
    number = abs(number) % 100
    if 10 < number < 20:
        return many

    number %= 10
    if number == 1:
        return one
    if 2 <= number <= 4:
        return few
    return many


def humanize(delta):
    minutes_total = int(round(abs(delta.total_seconds()) / 60))
    if minutes_total < 1:
        return "меньше минуты"

    days, rest = divmod(minutes_total, 1440)
    hours, minutes = divmod(rest, 60)
    result = []

    if days:
        result.append(f"{days} {plural(days, 'день', 'дня', 'дней')}")
    if hours:
        result.append(f"{hours} {plural(hours, 'час', 'часа', 'часов')}")
    if minutes and not days:
        result.append(f"{minutes} {plural(minutes, 'минута', 'минуты', 'минут')}")

    return " ".join(result) or "меньше минуты"


def parse_deadline(text, tz):
    # Понимает даты вида 25.12.2026 18:00, завтра 9:30, через 2ч 30м.
    value = text.strip().lower().replace("ё", "е")
    now = datetime.now(tz)

    match = re.fullmatch(r"через\s+(.+)", value)
    if match:
        units = {"д": "days", "ч": "hours", "м": "minutes"}
        found = re.findall(r"(\d+)\s*([а-я]+)", match.group(1))
        if not found:
            return None

        kwargs = {}
        for number, unit in found:
            key = units.get(unit[0])
            if key is None:
                return None
            kwargs[key] = kwargs.get(key, 0) + int(number)

        return now + timedelta(**kwargs)

    match = re.fullmatch(
        r"(сегодня|завтра|послезавтра)(?:\s+в?\s*(\d{1,2})(?:[:.](\d{2}))?)?",
        value,
    )
    if match:
        shift = {"сегодня": 0, "завтра": 1, "послезавтра": 2}[match.group(1)]
        hour = int(match.group(2)) if match.group(2) else 23
        minute = int(match.group(3)) if match.group(3) else (
            0 if match.group(2) else 59
        )

        try:
            target_date = (now + timedelta(days=shift)).date()
            return datetime.combine(target_date, time(hour, minute), tzinfo=tz)
        except ValueError:
            return None

    formats = (
        "%d.%m.%Y %H:%M", "%d.%m.%y %H:%M", "%d.%m.%Y",
        "%d.%m %H:%M", "%d.%m", "%Y-%m-%d %H:%M", "%Y-%m-%d",
    )

    for fmt in formats:
        try:
            result = datetime.strptime(value, fmt)
        except ValueError:
            continue

        no_year = "%Y" not in fmt and "%y" not in fmt
        if no_year:
            result = result.replace(year=now.year)

        if "%H" not in fmt:
            result = result.replace(hour=23, minute=59)

        result = result.replace(tzinfo=tz, second=0, microsecond=0)

        if no_year and result < now:
            result = result.replace(year=result.year + 1)

        return result

    return None


def parse_importance(text):
    values = {
        "1": "low", "low": "low", "низкий": "low", "низкая": "low",
        "2": "medium", "medium": "medium", "средний": "medium", "средняя": "medium",
        "3": "high", "high": "high", "высокий": "high", "высокая": "high",
    }
    return values.get(text.strip().lower())


def reminders_description(importance):
    result = []
    for offset in REMINDERS[importance]:
        if offset > timedelta(0):
            result.append(f"за {humanize(offset)}")
        elif offset == timedelta(0):
            result.append("в момент дедлайна")
        else:
            result.append(f"через {humanize(-offset)} после")
    return ", ".join(result)


def status_of(task, tz):
    deadline = datetime.fromisoformat(task["deadline"]).astimezone(tz)
    left = deadline - datetime.now(tz)

    if task["done"]:
        return "✅ Выполнено"
    if left.total_seconds() < 0:
        return f"⛔️ Просрочено на {humanize(-left)}"
    return f"⏳ Осталось: {humanize(left)}"


def task_card(task, tz):
    emoji, label = IMPORTANCE[task["importance"]]
    deadline = datetime.fromisoformat(task["deadline"]).astimezone(tz)

    return (
        f"{emoji} <b>#{task['id']} {html.escape(task['title'])}</b>\n"
        f"📅 {deadline:%d.%m.%Y %H:%M} ({tz_label(tz)})\n"
        f"Важность: {label}\n{status_of(task, tz)}\n\n"
        f"🔔 Напомню: {reminders_description(task['importance'])}"
    )
