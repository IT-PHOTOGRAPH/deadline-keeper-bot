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

"""Карточки задач, списки, календарь, статистика и навигация."""
from config import *
from database import *
from utils import *
from keyboards import *

def checklist_block(task_id: int, limit: int = 8) -> str:
    subs = subtasks_of(task_id)
    if not subs:
        return ""
    done = sum(1 for x in subs if x["done"])
    lines = [f"\n📝 Чек-лист: {done}/{len(subs)} {progress_bar(done, len(subs))}"]
    for x in subs[:limit]:
        lines.append(("✅ " if x["done"] else "⬜️ ") + html.escape(x["title"]))
    if len(subs) > limit:
        lines.append(f"…ещё {len(subs) - limit}")
    return "\n".join(lines)


def task_card(task, tz) -> str:
    emoji, label = IMPORTANCE[task["importance"]]
    cemoji, cname = cat_of(task)
    official = datetime.fromisoformat(task["deadline"]).astimezone(tz)
    mine = effective_deadline(task).astimezone(tz)
    text = (f"{emoji} <b>#{task['id']} {html.escape(task['title'])}</b>\n"
            f"{cemoji} {cname} · важность: {label}\n"
            f"📅 Дедлайн: {official:%d.%m.%Y %H:%M} ({tz_label(tz)})")
    if task["buffer_hours"]:
        text += (f"\n🎯 Мой дедлайн: <b>{mine:%d.%m.%Y %H:%M}</b>"
                 f" (на {humanize(timedelta(hours=task['buffer_hours']))} раньше)")
    text += "\n" + status_of(task, tz)
    if task["chat_id"] < 0:
        text += f"\n👥 Общий дедлайн группы · следят лично: {len(watchers_of(task['id']))}"
    text += checklist_block(task["id"])
    if not task["done"]:
        text += "\n\n🔔 Напомню: " + reminders_description(
            offsets_for(task["chat_id"], task["importance"]))
        s = get_settings(task["chat_id"])
        if s["loud"]:
            text += "\n🚨 Усиленный режим: повторы, пока не отметишь выполненной"
        if s["quiet_from"] >= 0:
            text += f"\n🌙 Тихие часы: {quiet_text(s)}"
    return text


def task_keyboard(task_id: int) -> InlineKeyboardMarkup:
    task = get_task(task_id)
    done, total = subtask_progress(task_id)
    label = f"📝 Чек-лист {done}/{total}" if total else "📝 Чек-лист"
    rows = [
        [InlineKeyboardButton("🟢 Низкий", callback_data=f"imp:{task_id}:low"),
         InlineKeyboardButton("🟡 Средний", callback_data=f"imp:{task_id}:medium"),
         InlineKeyboardButton("🔴 Высокий", callback_data=f"imp:{task_id}:high")],
        [InlineKeyboardButton("🎓 Учёба", callback_data=f"cat:{task_id}:study"),
         InlineKeyboardButton("💼 Работа", callback_data=f"cat:{task_id}:work"),
         InlineKeyboardButton("🏠 Личное", callback_data=f"cat:{task_id}:life")],
        [InlineKeyboardButton("🎯 −3ч", callback_data=f"buf:{task_id}:3"),
         InlineKeyboardButton("−1 день", callback_data=f"buf:{task_id}:24"),
         InlineKeyboardButton("−2 дня", callback_data=f"buf:{task_id}:48"),
         InlineKeyboardButton("↩︎ как офиц.", callback_data=f"buf:{task_id}:0")],
        [InlineKeyboardButton(label, callback_data=f"go:chk:{task_id}"),
         InlineKeyboardButton("✅ Выполнено", callback_data=f"done:{task_id}")],
    ]
    if task is not None and task["chat_id"] < 0:
        rows.append([InlineKeyboardButton("🔔 Напоминать мне лично",
                                          callback_data=f"watch:{task_id}")])
    return InlineKeyboardMarkup(rows)


def checklist_view(task_id: int):
    task = get_task(task_id)
    subs = subtasks_of(task_id)
    done = sum(1 for x in subs if x["done"])
    total = len(subs)
    text = f"📝 <b>Чек-лист задачи #{task_id}</b>\n{html.escape(task['title'])}"
    if total:
        text += f"\n\nГотово: <b>{done}/{total}</b> {progress_bar(done, total)}"
        if done == total and not task["done"]:
            text += "\n\n🎉 Все пункты закрыты — отметить задачу выполненной?"
    else:
        text += "\n\nПока пусто. Добавь первый пункт 👇"
    rows = []
    for x in subs[:20]:
        mark = "✅" if x["done"] else "⬜️"
        rows.append([
            InlineKeyboardButton(f"{mark} {x['title'][:40]}", callback_data=f"sub:{x['id']}"),
            InlineKeyboardButton("🗑", callback_data=f"delsub:{x['id']}"),
        ])
    if total > 20:
        rows.append([InlineKeyboardButton(f"…ещё {total - 20} пунктов", callback_data="noop")])
    rows.append([InlineKeyboardButton("➕ Добавить пункт", callback_data=f"addsub:{task_id}"),
                 InlineKeyboardButton("🗂 Задача", callback_data=f"go:task:{task_id}")])
    if total and done == total and not task["done"]:
        rows.append([InlineKeyboardButton("✅ Задачу выполнено", callback_data=f"done:{task_id}")])
    return text, InlineKeyboardMarkup(rows)


def task_line(task, tz, idx: int) -> str:
    emoji, _ = IMPORTANCE[task["importance"]]
    cemoji, _ = cat_of(task)
    dl = effective_deadline(task).astimezone(tz)
    left = dl - datetime.now(tz)
    if task["done"]:
        status = "✅ выполнено"
    elif left.total_seconds() < 0:
        status = f"⛔️ просрочено на {humanize(-left)}"
    else:
        status = f"⏳ {humanize(left)}"
    done, total = subtask_progress(task["id"])
    chk = f" · 📝{done}/{total}" if total else ""
    return (f"{idx}. {cemoji}{emoji} <b>#{task['id']}</b> {html.escape(task['title'])}\n"
            f"     {status} · {dl:%d.%m %H:%M}{chk}")


def tasks_view(tasks, tz, title, extra_rows=None,
               empty="🎉 Здесь пусто. Добавить — «➕ Добавить» или /add"):
    if not tasks:
        return title + "\n\n" + empty, InlineKeyboardMarkup(extra_rows) if extra_rows else None
    lines, buttons = [], [list(r) for r in (extra_rows or [])]
    for i, t in enumerate(tasks, 1):
        lines.append(task_line(t, tz, i))
        if not t["done"]:
            buttons.append([
                InlineKeyboardButton(f"✅ #{t['id']}", callback_data=f"done:{t['id']}"),
                InlineKeyboardButton(f"📝 #{t['id']}", callback_data=f"go:chk:{t['id']}"),
                InlineKeyboardButton(f"🗑 #{t['id']}", callback_data=f"del:{t['id']}"),
            ])
    return title + "\n\n" + "\n\n".join(lines), InlineKeyboardMarkup(buttons) if buttons else None


FILTER_ROW_1 = [InlineKeyboardButton("🎓 Учёба", callback_data="go:list:study"),
                InlineKeyboardButton("💼 Работа", callback_data="go:list:work"),
                InlineKeyboardButton("🏠 Личное", callback_data="go:list:life")]


FILTER_ROW_2 = [InlineKeyboardButton("📌 Без группы", callback_data="go:list:other"),
                InlineKeyboardButton("🗂 Выполненные", callback_data="go:list:done"),
                InlineKeyboardButton("📋 Все", callback_data="go:list:all")]


def render_list(chat_id: int, flag: str = "all"):
    tz = get_timezone(chat_id)
    if flag == "done":
        tasks, title = list_tasks(chat_id, include_done=True), "🗂 <b>Все задачи (с выполненными)</b>"
    elif flag in CATEGORIES:
        tasks = list_tasks(chat_id, category=flag)
        title = f"{CATEGORIES[flag][0]} <b>{CATEGORIES[flag][1]}</b> — активные"
    else:
        tasks, title = list_tasks(chat_id), "📋 <b>Активные задачи</b>"
    return tasks_view(tasks, tz, title, [FILTER_ROW_1, FILTER_ROW_2])


def today_view(chat_id: int):
    tz = get_timezone(chat_id)
    now = datetime.now(tz)
    tasks = sorted([t for t in active_tasks_for(chat_id)
                    if effective_deadline(t).astimezone(tz).date() == now.date()],
                   key=effective_deadline)
    overdue = sorted([t for t in active_tasks_for(chat_id)
                      if effective_deadline(t).astimezone(tz) < now], key=effective_deadline)
    text, kb = tasks_view(tasks, tz, f"📅 <b>Сегодня, {now:%d.%m}</b>",
                          empty="На сегодня дедлайнов нет 🎉")
    if overdue:
        lines = [f"{cat_of(t)[0]} #{t['id']} {html.escape(t['title'])} — "
                 f"{effective_deadline(t).astimezone(tz):%d.%m %H:%M}" for t in overdue[:10]]
        text += "\n\n⛔️ <b>Просрочено:</b>\n" + "\n".join(lines)
    return text, kb


def week_view(chat_id: int):
    tz = get_timezone(chat_id)
    today = datetime.now(tz).date()
    tasks = active_tasks_for(chat_id)
    lines = []
    for i in range(7):
        d = today + timedelta(days=i)
        items = sorted([t for t in tasks
                        if effective_deadline(t).astimezone(tz).date() == d],
                       key=effective_deadline)
        if not items:
            continue
        lines.append(f"\n<b>{d:%d.%m} ({WEEKDAYS_RU[d.weekday()]})</b>")
        for t in items:
            cemoji, _ = cat_of(t)
            emoji, _ = IMPORTANCE[t["importance"]]
            lines.append(f"{cemoji}{emoji} #{t['id']} {html.escape(t['title'])} — "
                         f"{effective_deadline(t).astimezone(tz):%H:%M}")
    if not lines:
        return "🎉 На ближайшую неделю дедлайнов нет. Отдыхай!", None
    return "🗓 <b>Ближайшие 7 дней</b>\n" + "\n".join(lines), None


def calendar_view(chat_id: int, year: int, month: int):
    tz = get_timezone(chat_id)
    counts = {}
    for t in active_tasks_for(chat_id):
        d = effective_deadline(t).astimezone(tz).date()
        if (d.year, d.month) == (year, month):
            counts[d.day] = counts.get(d.day, 0) + 1
    prev_m = date(year, month, 1) - timedelta(days=1)
    next_m = (date(year, month, 1) + timedelta(days=32)).replace(day=1)
    rows = [
        [InlineKeyboardButton("‹", callback_data=f"go:cal:{prev_m:%Y-%m}"),
         InlineKeyboardButton(f"{MONTHS_RU[month]} {year}", callback_data="noop"),
         InlineKeyboardButton("›", callback_data=f"go:cal:{next_m:%Y-%m}")],
        [InlineKeyboardButton(w, callback_data="noop") for w in WEEKDAYS_RU],
    ]
    today = datetime.now(tz).date()
    for week in pycalendar.Calendar(firstweekday=0).monthdatescalendar(year, month):
        row = []
        for d in week:
            if d.month != month:
                row.append(InlineKeyboardButton("·", callback_data="noop"))
                continue
            n = counts.get(d.day, 0)
            label = f"{d.day}•{n}" if n else str(d.day)
            if d == today:
                label = f"[{label}]"
            row.append(InlineKeyboardButton(label, callback_data=f"go:day:{d.isoformat()}"))
        rows.append(row)
    rows.append([InlineKeyboardButton("📅 Сегодня", callback_data=f"go:day:{today.isoformat()}")])
    return (f"🗓 <b>{MONTHS_RU[month]} {year}</b>\nДень с • — есть задачи. Нажми на день.",
            InlineKeyboardMarkup(rows))


def day_view(chat_id: int, d: date):
    tz = get_timezone(chat_id)
    tasks = sorted([t for t in active_tasks_for(chat_id)
                    if effective_deadline(t).astimezone(tz).date() == d], key=effective_deadline)
    return tasks_view(tasks, tz, f"📅 <b>{d:%d.%m.%Y} ({WEEKDAYS_RU[d.weekday()]})</b>",
                      empty="На этот день задач нет 🎉")


def get_stats(chat_id: int, days: int = 30) -> dict:
    tz = get_timezone(chat_id)
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=days)
    rows = all_tasks(chat_id)
    active = [t for t in rows if not t["done"]]
    overdue = [t for t in active if effective_deadline(t) <= now]

    done_period, dates = [], set()
    for t in rows:
        if not t["done"] or not t["completed_at"]:
            continue
        try:
            ca = datetime.fromisoformat(t["completed_at"])
        except ValueError:
            continue
        dates.add(ca.astimezone(tz).date())
        if ca >= start:
            done_period.append((t, ca))

    on_time = [(t, ca) for t, ca in done_period if ca <= effective_deadline(t)]
    leads = [effective_deadline(t) - ca for t, ca in on_time]
    by_cat = {}
    for t, _ in done_period:
        key = t["category"] or "other"
        by_cat[key] = by_cat.get(key, 0) + 1

    streak, d = 0, datetime.now(tz).date()
    if d not in dates:
        d -= timedelta(days=1)
    while d in dates:
        streak += 1
        d -= timedelta(days=1)

    total = len(done_period)
    return {"days": days, "active": len(active), "overdue": len(overdue), "done": total,
            "on_time": len(on_time), "late": total - len(on_time),
            "last_minute": sum(1 for x in leads if x < timedelta(hours=1)),
            "avg_lead": (sum(leads, timedelta(0)) / len(leads)) if leads else None,
            "by_cat": by_cat, "streak": streak,
            "percent": round(100 * len(on_time) / total) if total else 0}


def stats_text(s: dict) -> str:
    text = (f"📊 <b>Статистика за {s['days']} {plural(s['days'], 'день', 'дня', 'дней')}</b>\n\n"
            f"✅ Выполнено: <b>{s['done']}</b> (вовремя {s['on_time']} · с опозданием {s['late']})\n"
            f"🎯 Вовремя: <b>{s['percent']}%</b> {progress_bar(s['percent'], 100, 10)}\n")
    if s["avg_lead"] is not None:
        text += f"⏱ Средний запас: {humanize(s['avg_lead'])}\n"
    text += (f"🔥 В последний момент (&lt;1 часа): {s['last_minute']}\n"
             f"📌 Активных сейчас: {s['active']}, из них просрочено {s['overdue']}\n"
             f"🏆 Серия: {s['streak']} {plural(s['streak'], 'день', 'дня', 'дней')} подряд")
    if s["by_cat"]:
        text += "\n\n<b>Выполнено по группам:</b>"
        for key, n in sorted(s["by_cat"].items(), key=lambda kv: -kv[1]):
            emoji, name = CATEGORIES.get(key, CATEGORIES["other"])
            text += f"\n{emoji} {name} — {n}"
    if not s["done"]:
        text += "\n\nОтметь пару задач выполненными — и тут появится твоя статистика 💪"
    return text


def stats_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("7 дней", callback_data="go:stats:7"),
        InlineKeyboardButton("30 дней", callback_data="go:stats:30"),
        InlineKeyboardButton("90 дней", callback_data="go:stats:90"),
    ]])


def _nav_key(context: ContextTypes.DEFAULT_TYPE, message_id) -> str:
    return f"{context.chat_id or 0}:{message_id}"


def nav_state(context: ContextTypes.DEFAULT_TYPE, message_id) -> dict:
    """Стек переходов живёт в bot_data — доступен и из хендлеров, и из таймеров."""
    nav = context.bot_data.setdefault("nav", {})
    if len(nav) > 300:
        for key in list(nav)[:-300]:
            nav.pop(key, None)
    return nav.setdefault(_nav_key(context, message_id), {"cur": "list:all", "stack": []})


def remember_nav(context: ContextTypes.DEFAULT_TYPE, message_id, state: dict) -> None:
    context.bot_data.setdefault("nav", {})[_nav_key(context, message_id)] = state


def attach_nav(kb: InlineKeyboardMarkup | None, st: dict) -> InlineKeyboardMarkup:
    rows = [list(row) for row in (kb.inline_keyboard if kb else [])]
    nav_row = []
    if st.get("stack"):
        nav_row.append(InlineKeyboardButton("‹ Назад", callback_data="nav:back"))
    if not st.get("cur", "").startswith("list"):
        nav_row.append(InlineKeyboardButton("🏠 Задачи", callback_data="nav:home"))
    nav_row.append(InlineKeyboardButton("✖️ Закрыть", callback_data="nav:close"))
    rows.append(nav_row)
    return InlineKeyboardMarkup(rows)


def render_route(chat_id: int, route: str):
    """Единая сборка любого экрана по его адресу."""
    try:
        parts = route.split(":")
        kind = parts[0]
        tz = get_timezone(chat_id)
        if kind in ("task", "chk") and len(parts) > 1:
            task = get_task(int(parts[1]))
            if task is None:
                return "🤷 Задача не найдена или удалена.", None
            if kind == "task":
                return task_card(task, tz), task_keyboard(task["id"])
            return checklist_view(task["id"])
        if kind == "cal" and len(parts) > 1:
            year, month = map(int, parts[1].split("-"))
            return calendar_view(chat_id, year, month)
        if kind == "day" and len(parts) > 1:
            return day_view(chat_id, date.fromisoformat(parts[1]))
        if kind == "today":
            return today_view(chat_id)
        if kind == "week":
            return week_view(chat_id)
        if kind == "stats":
            days = int(parts[1]) if len(parts) > 1 else 30
            return stats_text(get_stats(chat_id, days)), stats_keyboard()
        return render_list(chat_id, parts[1] if len(parts) > 1 else "all")
    except Exception:
        logger.exception("Не удалось собрать экран %s", route)
        return render_list(chat_id)


async def send_route(context: ContextTypes.DEFAULT_TYPE, chat_id: int,
                     route: str, prefix: str = ""):
    text, kb = render_route(chat_id, route)
    st = {"cur": route, "stack": []}
    msg = await context.bot.send_message(chat_id, prefix + text, parse_mode=ParseMode.HTML,
                                         reply_markup=attach_nav(kb, st))
    remember_nav(context, msg.message_id, st)
    return msg


async def refresh_view(update: Update, context: ContextTypes.DEFAULT_TYPE,
                       route: str | None = None) -> None:
    """Перерисовать текущий экран этого сообщения после изменения данных."""
    query = update.callback_query
    mid = query.message.message_id if query.message else 0
    st = nav_state(context, mid)
    if route:
        st["cur"] = route
    text, kb = render_route(update.effective_chat.id, st["cur"])
    await safe_edit(query, text, attach_nav(kb, st))


async def go_route(update: Update, context: ContextTypes.DEFAULT_TYPE, route: str) -> None:
    """Переход на другой экран с запоминанием, откуда пришли."""
    query = update.callback_query
    mid = query.message.message_id if query.message else 0
    st = nav_state(context, mid)
    cur = st["cur"]
    if cur != route and cur.split(":")[0] != route.split(":")[0]:
        st["stack"].append(cur)
        del st["stack"][:-8]
    st["cur"] = route
    text, kb = render_route(update.effective_chat.id, route)
    await safe_edit(query, text, attach_nav(kb, st))

