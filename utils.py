import re
from datetime import datetime, timedelta, time, timezone
from zoneinfo import ZoneInfo

from config import TZ_ALIASES, _TZ_LOWER, CATEGORY_ALIASES


def resolve_timezone(name):
    if not name:
        return None
    key = name.strip().replace(" ", "_").lower().replace("ё", "е")
    canonical = _TZ_LOWER.get(TZ_ALIASES.get(key, key).lower())
    if not canonical:
        return None
    try:
        return ZoneInfo(canonical)
    except Exception:
        return None


def tz_label(tz):
    return getattr(tz, "key", str(tz))


def effective_deadline(task):
    return datetime.fromisoformat(task["deadline"]) - timedelta(
        hours=task["buffer_hours"] or 0
    )


def plural(n, one, few, many):
    n = abs(n) % 100
    if 10 < n < 20:
        return many
    n %= 10
    return one if n == 1 else few if 2 <= n <= 4 else many


def humanize(td):
    total = int(round(abs(td.total_seconds()) / 60))
    if total < 1:
        return "меньше минуты"
    days, rest = divmod(total, 1440)
    hours, minutes = divmod(rest, 60)
    parts = []
    if days:
        parts.append(f"{days} {plural(days, 'день', 'дня', 'дней')}")
    if hours:
        parts.append(f"{hours} {plural(hours, 'час', 'часа', 'часов')}")
    if minutes and not days:
        parts.append(f"{minutes} {plural(minutes, 'минута', 'минуты', 'минут')}")
    return " ".join(parts) or "меньше минуты"


def parse_deadline(text, tz):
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
            return datetime.combine(
                (now + timedelta(days=shift)).date(),
                time(hour, minute), tzinfo=tz
            )
        except ValueError:
            return None

    formats = (
        "%d.%m.%Y %H:%M", "%d.%m.%y %H:%M", "%d.%m.%Y",
        "%d.%m %H:%M", "%d.%m", "%Y-%m-%d %H:%M", "%Y-%m-%d",
    )
    for fmt in formats:
        try:
            dt = datetime.strptime(value, fmt)
        except ValueError:
            continue
        no_year = "%Y" not in fmt and "%y" not in fmt
        if no_year:
            dt = dt.replace(year=now.year)
        if "%H" not in fmt:
            dt = dt.replace(hour=23, minute=59)
        dt = dt.replace(tzinfo=tz, second=0, microsecond=0)
        if no_year and dt < now:
            dt = dt.replace(year=dt.year + 1)
        return dt
    return None


def parse_importance(text):
    return {
        "1": "low", "low": "low", "низкий": "low", "низкая": "low",
        "2": "medium", "medium": "medium", "средний": "medium", "средняя": "medium",
        "3": "high", "high": "high", "высокий": "high", "высокая": "high",
    }.get(text.strip().lower())


def parse_category(text):
    return CATEGORY_ALIASES.get(text.strip().lower().replace("ё", "е"))


def parse_offsets(text):
    value = text.strip().lower()
    if value in ("сброс", "reset", "off", "стандарт"):
        return []
    result = []
    for token in re.split(r"[,\s]+", value):
        if not token:
            continue
        match = re.fullmatch(r"(\d+)([дчмdhm]?)", token)
        if not match:
            return None
        multiplier = {
            "д": 1440, "d": 1440, "ч": 60, "h": 60,
            "м": 1, "m": 1, "": 1,
        }[match.group(2)]
        result.append(int(match.group(1)) * multiplier)
    if not result:
        return None
    if 0 not in result:
        result.append(0)
    return sorted(set(result), reverse=True)


def offsets_for(chat_id, importance):
    from database import get_settings
    from config import REMINDERS
    raw = get_settings(chat_id)["offsets"]
    if raw:
        return [timedelta(minutes=int(x)) for x in raw.split(",") if x.strip()]
    return REMINDERS[importance]


def reminders_description(offsets):
    result = []
    for offset in offsets:
        if offset > timedelta(0):
            result.append(f"за {humanize(offset)}")
        elif offset == timedelta(0):
            result.append("в момент дедлайна")
        else:
            result.append(f"через {humanize(-offset)} после")
    return ", ".join(result)


def cat_of(task):
    from config import CATEGORIES
    return CATEGORIES.get(task["category"] or "other", CATEGORIES["other"])


def status_of(task, tz):
    left = effective_deadline(task).astimezone(tz) - datetime.now(tz)
    if task["done"]:
        return "✅ Выполнено"
    if left.total_seconds() < 0:
        return f"⛔️ Просрочено на {humanize(-left)}"
    return f"⏳ Осталось: {humanize(left)}"


def progress_bar(done, total, size=10):
    filled = round(done / total * size) if total else 0
    return "▰" * filled + "▱" * (size - filled)


def kb_for(update):
    return None if update.effective_chat.type != "private" else __import__(
        "config"
    ).MAIN_KEYBOARD
