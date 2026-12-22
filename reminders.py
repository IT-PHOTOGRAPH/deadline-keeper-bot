import html
import logging
from datetime import datetime, timedelta, timezone

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import Forbidden
from telegram.ext import Application, ContextTypes

from config import IMPORTANCE
from database import (
    active_tasks, active_tasks_for, get_task, get_timezone,
    mark_deadline_notified,
)
from utils import cat_of, effective_deadline, humanize, offsets_for, tz_label

logger = logging.getLogger("deadlines")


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
    deadline = effective_deadline(task)
    now = datetime.now(timezone.utc)
    for offset in offsets_for(task["chat_id"], task["importance"]):
        when = deadline - offset
        if when <= now:
            continue
        app.job_queue.run_once(
            send_reminder, when=when,
            name=job_name(task["id"], offset),
            data={"task_id": task["id"], "offset": offset.total_seconds()},
            chat_id=task["chat_id"],
            job_kwargs={"misfire_grace_time": 300},
        )


def reschedule_chat(app, chat_id):
    for task in active_tasks_for(chat_id):
        schedule_task(app, task)


def reminder_text(task, tz, offset):
    emoji, label = IMPORTANCE[task["importance"]]
    category_emoji, category_name = cat_of(task)
    deadline = effective_deadline(task).astimezone(tz)
    if offset > timedelta(0):
        header = f"⏰ <b>Скоро дедлайн</b> — через {humanize(offset)}"
    elif offset == timedelta(0):
        header = "🔥 <b>Дедлайн наступил!</b>"
    else:
        header = f"⛔️ <b>Задача просрочена</b> на {humanize(-offset)}"
    text = (
        f"{header}\n\n{category_emoji}{emoji} "
        f"<b>#{task['id']} {html.escape(task['title'])}</b>\n"
        f"{category_name} · важность: {label}\n"
        f"📅 {deadline:%d.%m.%Y %H:%M} ({tz_label(tz)})"
    )
    if task["buffer_hours"]:
        official = datetime.fromisoformat(task["deadline"]).astimezone(tz)
        text += f"\n🗓 Официальный дедлайн: {official:%d.%m.%Y %H:%M}"
    return text


async def send_reminder(context: ContextTypes.DEFAULT_TYPE):
    task = get_task(context.job.data["task_id"])
    if task is None or task["done"]:
        return
    offset = timedelta(seconds=context.job.data["offset"])
    tz = get_timezone(task["chat_id"])
    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Выполнено", callback_data=f"done:{task['id']}:rem"),
        InlineKeyboardButton("🗂 Задача", callback_data=f"view:task:{task['id']}"),
    ]])
    try:
        await context.bot.send_message(
            task["chat_id"], reminder_text(task, tz, offset),
            parse_mode="HTML", reply_markup=keyboard,
            disable_notification=(task["importance"] == "low" and offset > timedelta(0)),
        )
    except Forbidden:
        logger.warning("Чат %s недоступен, снимаю напоминания #%s",
                       task["chat_id"], task["id"])
        cancel_task_jobs(context.application, task["id"])
        return
    if offset == timedelta(0):
        mark_deadline_notified(task["id"])


async def post_init(app: Application):
    from telegram import BotCommand, MenuButtonCommands
    from telegram.error import TelegramError

    commands = [
        ("add", "добавить задачу"), ("list", "список задач"),
        ("today", "дедлайны на сегодня"), ("week", "ближайшие 7 дней"),
        ("calendar", "календарь"), ("stats", "статистика выполненного"),
        ("group", "группа задачи: /group 3 учёба"),
        ("imp", "важность: /imp 3 высокий"),
        ("buffer", "мой дедлайн раньше: /buffer 24"),
        ("remind", "свои интервалы: /remind 3д 1д 1ч"),
        ("done", "отметить выполненной"), ("del", "удалить задачу"),
        ("timezone", "часовой пояс"), ("settings", "мои настройки"),
        ("menu", "кнопки меню"), ("help", "справка"),
    ]
    try:
        await app.bot.set_my_commands([BotCommand(*item) for item in commands])
        await app.bot.set_chat_menu_button(menu_button=MenuButtonCommands())
    except TelegramError as error:
        logger.warning("Не удалось установить меню команд: %s", error)

    tasks = active_tasks()
    now = datetime.now(timezone.utc)
    for task in tasks:
        schedule_task(app, task)
        if effective_deadline(task) <= now and not task["deadline_notified"]:
            app.job_queue.run_once(
                send_reminder, when=now + timedelta(seconds=5),
                name=job_name(task["id"], timedelta(0)),
                data={"task_id": task["id"], "offset": 0.0},
                chat_id=task["chat_id"],
            )
    logger.info("Восстановлено активных задач: %d", len(tasks))
