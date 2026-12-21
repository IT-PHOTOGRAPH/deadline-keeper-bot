# Планирование и отправка напоминаний.
import logging
from datetime import datetime, timedelta, timezone

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.error import Forbidden

from config import IMPORTANCE, REMINDERS, logger
from database import (
    active_tasks, get_task, get_timezone, mark_deadline_notified,
)
from keyboards import importance_keyboard
from utils import humanize, tz_label
import html


def job_name(task_id, offset):
    return f"reminder:{task_id}:{int(offset.total_seconds())}"


def cancel_task_jobs(app, task_id):
    if app.job_queue is None:
        return

    prefix = f"reminder:{task_id}:"
    for job in app.job_queue.jobs():
        if job.name and job.name.startswith(prefix):
            job.schedule_removal()


def schedule_task(app, task):
    cancel_task_jobs(app, task["id"])

    if task["done"] or app.job_queue is None:
        return

    deadline = datetime.fromisoformat(task["deadline"])
    now = datetime.now(timezone.utc)

    for offset in REMINDERS[task["importance"]]:
        when = deadline - offset
        if when <= now:
            continue

        app.job_queue.run_once(
            send_reminder,
            when=when,
            name=job_name(task["id"], offset),
            data={"task_id": task["id"], "offset": offset.total_seconds()},
            chat_id=task["chat_id"],
            job_kwargs={"misfire_grace_time": 300},
        )


def reminder_text(task, tz, offset):
    emoji, label = IMPORTANCE[task["importance"]]
    deadline = datetime.fromisoformat(task["deadline"]).astimezone(tz)

    if offset > timedelta(0):
        heading = f"⏰ <b>Скоро дедлайн</b> — через {humanize(offset)}"
    elif offset == timedelta(0):
        heading = "🔥 <b>Дедлайн наступил!</b>"
    else:
        heading = f"⛔️ <b>Задача просрочена</b> на {humanize(-offset)}"

    return (
        f"{heading}\n\n{emoji} <b>#{task['id']} "
        f"{html.escape(task['title'])}</b>\n"
        f"📅 {deadline:%d.%m.%Y %H:%M} ({tz_label(tz)})\n"
        f"Важность: {label}"
    )


async def send_reminder(context):
    task_id = context.job.data["task_id"]
    task = get_task(task_id)

    if task is None or task["done"]:
        return

    offset = timedelta(seconds=context.job.data["offset"])
    tz = get_timezone(task["chat_id"])

    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton(
            "✅ Выполнено", callback_data=f"done:{task_id}:rem"
        )
    ]])

    try:
        await context.bot.send_message(
            chat_id=task["chat_id"],
            text=reminder_text(task, tz, offset),
            parse_mode=ParseMode.HTML,
            reply_markup=keyboard,
            disable_notification=(
                task["importance"] == "low" and offset > timedelta(0)
            ),
        )
    except Forbidden:
        logger.warning(
            "Чат %s недоступен, отключаю напоминания #%s",
            task["chat_id"], task_id,
        )
        cancel_task_jobs(context.application, task_id)
        return

    if offset == timedelta(0):
        mark_deadline_notified(task_id)


async def post_init(app):
    from telegram import BotCommand
    from telegram.error import TelegramError

    try:
        await app.bot.set_my_commands([
            BotCommand("add", "добавить задачу"),
            BotCommand("list", "список задач"),
            BotCommand("imp", "важность: /imp 3 высокий"),
            BotCommand("done", "отметить выполненной"),
            BotCommand("del", "удалить задачу"),
            BotCommand("timezone", "часовой пояс"),
            BotCommand("help", "справка"),
        ])
    except TelegramError as error:
        logger.warning("Не удалось установить меню команд: %s", error)

    now = datetime.now(timezone.utc)
    tasks = active_tasks()

    for task in tasks:
        schedule_task(app, task)

        deadline = datetime.fromisoformat(task["deadline"])
        if deadline <= now and not task["deadline_notified"]:
            app.job_queue.run_once(
                send_reminder,
                when=now + timedelta(seconds=5),
                name=job_name(task["id"], timedelta(0)),
                data={"task_id": task["id"], "offset": 0.0},
                chat_id=task["chat_id"],
            )

    logger.info("Восстановлено активных задач: %d", len(tasks))
