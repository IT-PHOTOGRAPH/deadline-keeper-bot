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

"""Планировщик и отправка напоминаний."""
from config import *
from database import *
from utils import *
from keyboards import *
from views import remember_nav, checklist_block

def job_name(task_id: int, offset: timedelta) -> str:
    return f"reminder:{task_id}:{int(offset.total_seconds())}"


def cancel_task_jobs(app: Application, task_id: int) -> None:
    if app.job_queue is None:
        return
    prefix = f"reminder:{task_id}:"
    for job in app.job_queue.jobs():
        if job.name and job.name.startswith(prefix):
            job.schedule_removal()


def schedule_task(app: Application, task) -> None:
    cancel_task_jobs(app, task["id"])
    if task["done"] or app.job_queue is None:
        return
    s = get_settings(task["chat_id"])
    deadline = effective_deadline(task)
    now = datetime.now(timezone.utc)
    used_times = set()
    for offset in offsets_for(task["chat_id"], task["importance"]):
        when = deadline - offset
        if when <= now:
            continue
        if offset > timedelta(0):          # дедлайн и просрочку не переносим
            when = apply_quiet(when, task["chat_id"], s, clamp_to=deadline)
        if when <= now:
            continue
        key = int(when.timestamp())
        if key in used_times:              # не дублируем после переноса
            continue
        used_times.add(key)
        app.job_queue.run_once(
            send_reminder, when=when, name=job_name(task["id"], offset),
            data={"task_id": task["id"], "offset": offset.total_seconds()},
            chat_id=task["chat_id"], job_kwargs={"misfire_grace_time": 300})


def reschedule_chat(app: Application, chat_id: int) -> None:
    for t in active_tasks_for(chat_id):
        schedule_task(app, t)


def schedule_loud_repeat(app: Application, task, repeat_n: int, s: dict) -> None:
    """Усиленный режим: повтор, пока задача не отмечена выполненной."""
    if app.job_queue is None or repeat_n > s["loud_max"]:
        return
    name = f"reminder:{task['id']}:repeat{repeat_n}"
    if app.job_queue.get_jobs_by_name(name):
        return
    when = datetime.now(timezone.utc) + timedelta(minutes=max(1, s["loud_minutes"]))
    when = apply_quiet(when, task["chat_id"], s)   # ночью не будим повторами
    app.job_queue.run_once(
        send_reminder, when=when, name=name,
        data={"task_id": task["id"], "offset": 0.0, "repeat": repeat_n},
        chat_id=task["chat_id"], job_kwargs={"misfire_grace_time": 120})


def reminder_text(task, tz, offset: timedelta, repeat: int = 0, loud_max: int = 4) -> str:
    emoji, label = IMPORTANCE[task["importance"]]
    cemoji, cname = cat_of(task)
    dl = effective_deadline(task).astimezone(tz)
    left = effective_deadline(task) - datetime.now(timezone.utc)

    if repeat:
        head = f"🚨 <b>ПОВТОР {repeat}/{loud_max}</b> — задача не отмечена выполненной\n"
        head += (f"⏳ До дедлайна {humanize(left)}" if left.total_seconds() > 0
                 else f"⛔️ Просрочено на {humanize(-left)}")
    elif offset > timedelta(0):
        head = f"⏰ <b>Скоро дедлайн</b> — через {humanize(offset)}"
    elif offset == timedelta(0):
        head = "🔥 <b>Дедлайн наступил!</b>"
    else:
        head = f"⛔️ <b>Задача просрочена</b> на {humanize(-offset)}"

    text = (f"{head}\n\n{cemoji}{emoji} <b>#{task['id']} {html.escape(task['title'])}</b>\n"
            f"{cname} · важность: {label}\n📅 {dl:%d.%m.%Y %H:%M} ({tz_label(tz)})")
    if task["buffer_hours"]:
        official = datetime.fromisoformat(task["deadline"]).astimezone(tz)
        text += f"\n🗓 Официальный дедлайн: {official:%d.%m.%Y %H:%M}"
    text += checklist_block(task["id"], limit=5)
    if task["chat_id"] < 0 and offset <= timedelta(0):
        mention = '<a href="tg://user?id=%d">Автор задачи</a>' % task["user_id"]
        text += "\n👤 " + mention
    return text


async def send_reminder(context: ContextTypes.DEFAULT_TYPE) -> None:
    data = context.job.data
    task = get_task(data["task_id"])
    if task is None or task["done"]:
        return

    repeat = int(data.get("repeat", 0))
    offset = timedelta(seconds=data["offset"])
    s = get_settings(task["chat_id"])
    loud = bool(s["loud"])
    tz = get_timezone(task["chat_id"])
    text = reminder_text(task, tz, offset, repeat, s["loud_max"])

    rows = [[InlineKeyboardButton("✅ Выполнено", callback_data=f"done:{task['id']}:rem"),
             InlineKeyboardButton("📝 Чек-лист", callback_data=f"go:chk:{task['id']}")]]
    if loud:
        rows.append([InlineKeyboardButton("⏸ Стоп повторы", callback_data=f"stop:{task['id']}")])
    if task["chat_id"] < 0:
        rows.append([InlineKeyboardButton("🔔 Напоминать мне лично",
                                          callback_data=f"watch:{task['id']}")])
    silent = (task["importance"] == "low" and offset > timedelta(0) and not loud and not repeat)

    try:
        msg = await context.bot.send_message(
            chat_id=task["chat_id"], text=text, parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup(rows), disable_notification=silent)
        remember_nav(context, msg.message_id, {"cur": f"task:{task['id']}", "stack": []})
    except Forbidden:
        logger.warning("Чат %s недоступен, снимаю напоминания #%s", task["chat_id"], task["id"])
        cancel_task_jobs(context.application, task["id"])
        return

    if offset == timedelta(0) and not repeat:
        mark_deadline_notified(task["id"])

    # личные копии подписчикам общего дедлайна
    for uid in watchers_of(task["id"]):
        personal_kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("✅ Выполнено", callback_data=f"wdone:{task['id']}"),
             InlineKeyboardButton("📝 Чек-лист", callback_data=f"go:chk:{task['id']}")],
            [InlineKeyboardButton("🔕 Отключить", callback_data=f"unwatch:{task['id']}")],
        ])
        try:
            await context.bot.send_message(
                uid,
                "👥 <b>Общий дедлайн группы</b>\n\n" +
                reminder_text(task, get_timezone(uid), offset, repeat, s["loud_max"]),
                parse_mode=ParseMode.HTML, reply_markup=personal_kb,
                disable_notification=silent)
        except (Forbidden, BadRequest):
            remove_watcher(task["id"], uid)

    fresh = get_task(task["id"])
    if loud and fresh is not None and not fresh["done"]:
        left = effective_deadline(fresh) - datetime.now(timezone.utc)
        if left <= timedelta(minutes=s["loud_window"]) and repeat < s["loud_max"]:
            schedule_loud_repeat(context.application, fresh, repeat + 1, s)


async def post_init(app: Application) -> None:
    try:
        await app.bot.set_my_commands([
            BotCommand("add", "добавить задачу"),
            BotCommand("list", "список задач"),
            BotCommand("today", "дедлайны на сегодня"),
            BotCommand("week", "ближайшие 7 дней"),
            BotCommand("calendar", "календарь"),
            BotCommand("stats", "статистика выполненного"),
            BotCommand("sub", "пункт чек-листа: /sub 3 купить молоко"),
            BotCommand("subs", "показать чек-лист задачи"),
            BotCommand("group", "группа задачи: /group 3 учёба"),
            BotCommand("imp", "важность: /imp 3 высокий"),
            BotCommand("buffer", "мой дедлайн раньше: /buffer 24"),
            BotCommand("remind", "свои интервалы: /remind 3д 1д 1ч"),
            BotCommand("loud", "усиленный режим (повторы до «выполнено»)"),
            BotCommand("quiet", "тихие часы: /quiet 23 8"),
            BotCommand("done", "отметить выполненной"),
            BotCommand("del", "удалить задачу"),
            BotCommand("timezone", "часовой пояс"),
            BotCommand("settings", "мои настройки"),
            BotCommand("menu", "кнопки меню"),
            BotCommand("help", "справка"),
        ])
        await app.bot.set_chat_menu_button(menu_button=MenuButtonCommands())
    except TelegramError as e:
        logger.warning("Не удалось установить меню команд: %s", e)

    now = datetime.now(timezone.utc)
    tasks = active_tasks()
    for t in tasks:
        schedule_task(app, t)
        if effective_deadline(t) <= now and not t["deadline_notified"]:
            app.job_queue.run_once(
                send_reminder, when=now + timedelta(seconds=5),
                name=job_name(t["id"], timedelta(0)),
                data={"task_id": t["id"], "offset": 0.0}, chat_id=t["chat_id"])
    logger.info("Восстановлено активных задач: %d", len(tasks))

