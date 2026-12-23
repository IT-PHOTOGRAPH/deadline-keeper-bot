from __future__ import annotations

import calendar as pycalendar
import difflib
import html
import logging
import os
import re
import sqlite3
import warnings
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from telegram import (
    BotCommand, InlineKeyboardButton, InlineKeyboardMarkup,
    MenuButtonCommands, ReplyKeyboardMarkup, Update,
)
from telegram.constants import ParseMode
from telegram.error import BadRequest, Forbidden, TelegramError
from telegram.warnings import PTBUserWarning
from telegram.ext import (
    Application, ApplicationBuilder, CallbackQueryHandler, CommandHandler,
    ContextTypes, ConversationHandler, MessageHandler, filters,
)

warnings.filterwarnings(
    "ignore",
    message=r"If 'per_message=False'.*",
    category=PTBUserWarning,
)

"""Даты, время, часовые пояса и форматирование."""
from config import *

def resolve_timezone(name: str) -> ZoneInfo | None:
    if not name:
        return None
    key = name.strip().replace(" ", "_").lower().replace("ё", "е")
    key = TZ_ALIASES.get(key, key).lower()
    canonical = _TZ_LOWER.get(key)
    if canonical is None:
        return None
    try:
        return ZoneInfo(canonical)
    except (ZoneInfoNotFoundError, ValueError):
        return None


def suggest_timezone(name: str) -> str | None:
    city = name.strip().split("/")[-1].lower()
    cities = {z.split("/")[-1].lower(): z for z in _ALL_TZ}
    best = difflib.get_close_matches(city, list(cities), n=1, cutoff=0.75)
    return cities[best[0]] if best else None


def tz_label(tz) -> str:
    return getattr(tz, "key", str(tz))


def effective_deadline(task) -> datetime:
    """«Мой дедлайн» = официальный минус буфер. Расписание считается по нему."""
    return datetime.fromisoformat(task["deadline"]) - timedelta(hours=task["buffer_hours"] or 0)


def plural(n: int, one: str, few: str, many: str) -> str:
    n = abs(n) % 100
    if 10 < n < 20:
        return many
    n %= 10
    return one if n == 1 else few if 2 <= n <= 4 else many


def humanize(td: timedelta) -> str:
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


def in_quiet(local_dt: datetime, s: dict) -> bool:
    qf, qt = s["quiet_from"], s["quiet_to"]
    if qf < 0 or qt < 0 or qf == qt:
        return False
    h = local_dt.hour + local_dt.minute / 60
    if qf < qt:
        return qf <= h < qt
    return h >= qf or h < qt


def apply_quiet(when_utc: datetime, chat_id: int, s: dict,
                clamp_to: datetime | None = None) -> datetime:
    """Ночное напоминание уезжает на утро, но никогда не позже дедлайна."""
    local = when_utc.astimezone(get_timezone(chat_id))
    if not in_quiet(local, s):
        return when_utc
    end = local.replace(hour=s["quiet_to"], minute=0, second=0, microsecond=0)
    if end <= local:
        end += timedelta(days=1)
    new_utc = end.astimezone(timezone.utc)
    if clamp_to is not None and new_utc > clamp_to:
        new_utc = clamp_to
    return new_utc


def quiet_text(s: dict) -> str:
    if s["quiet_from"] < 0 or s["quiet_to"] < 0:
        return "выключены"
    return f"{s['quiet_from']:02d}:00–{s['quiet_to']:02d}:00"


def parse_deadline(text: str, tz: ZoneInfo) -> datetime | None:
    s = text.strip().lower().replace("ё", "е")
    now = datetime.now(tz)

    m = re.fullmatch(r"(?:через|in)\s+(.+)", s)
    if m:
        units = {"д": "days", "d": "days", "ч": "hours", "h": "hours",
                 "м": "minutes", "m": "minutes"}
        found = re.findall(r"(\d+)\s*([а-яa-z]+)", m.group(1))
        if not found:
            return None
        kwargs = {}
        for num, unit in found:
            key = units.get(unit[0])
            if key is None:
                return None
            kwargs[key] = kwargs.get(key, 0) + int(num)
        return now + timedelta(**kwargs)

    m = re.fullmatch(r"(сегодня|завтра|послезавтра)(?:\s+в?\s*(\d{1,2})(?:[:.](\d{2}))?)?", s)
    if m:
        shift = {"сегодня": 0, "завтра": 1, "послезавтра": 2}[m.group(1)]
        hour = int(m.group(2)) if m.group(2) else 23
        minute = int(m.group(3)) if m.group(3) else (59 if not m.group(2) else 0)
        try:
            return datetime.combine((now + timedelta(days=shift)).date(),
                                    time(hour, minute), tzinfo=tz)
        except ValueError:
            return None

    for fmt in ("%d.%m.%Y %H:%M", "%d.%m.%Y %H.%M", "%d.%m.%y %H:%M", "%d.%m.%Y",
                "%d.%m %H:%M", "%d.%m", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(s, fmt)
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


def parse_importance(text: str) -> str | None:
    return {
        "1": "low", "low": "low", "низкий": "low", "низкая": "low", "🟢": "low",
        "2": "medium", "medium": "medium", "средний": "medium", "средняя": "medium", "🟡": "medium",
        "3": "high", "high": "high", "высокий": "high", "высокая": "high", "🔴": "high",
    }.get(text.strip().lower())


def parse_category(text: str) -> str | None:
    return CATEGORY_ALIASES.get(text.strip().lower().replace("ё", "е"))


def parse_offsets(text: str) -> list[int] | None:
    """'3д 1д 1ч 0' -> минуты. [] = сброс к стандартной схеме."""
    s = text.strip().lower().replace("ё", "е")
    if s in ("сброс", "reset", "off", "стандарт", "по умолчанию"):
        return []
    out = []
    for tok in re.split(r"[,\s]+", s):
        if not tok:
            continue
        m = re.fullmatch(r"(\d+)([дчмdhm]?)", tok)
        if not m:
            return None
        mult = {"д": 1440, "d": 1440, "ч": 60, "h": 60, "м": 1, "m": 1, "": 1}[m.group(2)]
        out.append(int(m.group(1)) * mult)
    if not out:
        return None
    if 0 not in out:
        out.append(0)
    return sorted(set(out), reverse=True)


def offsets_for(chat_id: int, importance: str) -> list[timedelta]:
    raw = get_settings(chat_id)["offsets"]
    if raw:
        return [timedelta(minutes=int(x)) for x in raw.split(",") if x.strip()]
    return REMINDERS[importance]


def reminders_description(offsets: list[timedelta]) -> str:
    out = []
    for off in offsets:
        if off > timedelta(0):
            out.append(f"за {humanize(off)}")
        elif off == timedelta(0):
            out.append("в момент дедлайна")
        else:
            out.append(f"через {humanize(-off)} после")
    return ", ".join(out)


def cat_of(task) -> tuple:
    return CATEGORIES.get(task["category"] or "other", CATEGORIES["other"])


def status_of(task, tz) -> str:
    left = effective_deadline(task).astimezone(tz) - datetime.now(tz)
    if task["done"]:
        return "✅ Выполнено"
    if left.total_seconds() < 0:
        return f"⛔️ Просрочено на {humanize(-left)}"
    return f"⏳ Осталось: {humanize(left)}"


def progress_bar(done: int, total: int, size: int = 6) -> str:
    filled = round(done / total * size) if total else 0
    return "▰" * filled + "▱" * (size - filled)

