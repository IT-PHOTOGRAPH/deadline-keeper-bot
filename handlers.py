# Команды Telegram и обработчики кнопок.
import html
from datetime import datetime, timezone

from telegram import Update
from telegram.constants import ParseMode
from telegram.error import BadRequest
from telegram.ext import ContextTypes, ConversationHandler

from config import ASK_TITLE, ASK_DEADLINE, IMPORTANCE, logger
from database import (
    add_task, get_task, get_timezone, set_timezone, set_importance,
    mark_done, delete_task,
)
from keyboards import importance_keyboard, render_list
from reminders import schedule_task, cancel_task_jobs
from utils import (
    parse_deadline, parse_importance, resolve_timezone, task_card, tz_label,
)

HELP = (
    "<b>Команды</b>\n"
    "/add — добавить задачу (пошагово)\n"
    "/add Название | 25.12.2026 18:00 | высокий — быстро\n"
    "/list — активные, /list all — с выполненными\n"
    "/imp 3 высокий — важность\n"
    "/done 3 5 · /del 3 5\n"
    "/timezone Екатеринбург · /cancel\n\n"
    "<b>Форматы даты</b>\n"
    "<code>25.12.2026 18:00</code>, <code>25.12 18:00</code>, "
    "<code>завтра 9:30</code>, <code>сегодня</code>, "
    "<code>через 2ч 30м</code>, <code>через 3д</code>\n\n"
    "<b>Важность и напоминания</b>\n"
    "🟢 за 1 час и в дедлайн\n"
    "🟡 за 1 день, 1 час и в дедлайн\n"
    "🔴 за 3 дня, 1 день, 1 час, в дедлайн и через 2 часа после"
)


async def safe_answer(query, text=None, show_alert=False):
    try:
        await query.answer(text=text, show_alert=show_alert)
    except BadRequest:
        pass


async def safe_edit(query, text, reply_markup=None):
    try:
        await query.edit_message_text(
            text, parse_mode=ParseMode.HTML, reply_markup=reply_markup
        )
    except BadRequest as error:
        logger.debug("Не удалось обновить сообщение: %s", error)


async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    tz = get_timezone(update.effective_chat.id)
    now = datetime.now(tz)

    await update.message.reply_text(
        "👋 Привет! Я слежу за дедлайнами и напоминаю о них.\n\n"
        f"Часовой пояс: <b>{tz_label(tz)}</b>, сейчас {now:%d.%m.%Y %H:%M}\n\n"
        + HELP,
        parse_mode=ParseMode.HTML,
    )


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(HELP, parse_mode=ParseMode.HTML)


async def add_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id

    if context.args:
        parts = [part.strip() for part in " ".join(context.args).split("|")]
        if len(parts) < 2 or not parts[0] or not parts[1]:
            await update.message.reply_text(
                "Формат: /add Название | 25.12.2026 18:00 | высокий\n"
                "Или просто /add"
            )
            return ConversationHandler.END

        tz = get_timezone(chat_id)
        deadline = parse_deadline(parts[1], tz)
        importance = (
            parse_importance(parts[2])
            if len(parts) > 2 and parts[2] else "medium"
        )

        if (
            deadline is None
            or importance is None
            or deadline <= datetime.now(tz)
        ):
            await update.message.reply_text(
                "Проверь данные: дата в будущем, важность — "
                "низкий/средний/высокий."
            )
            return ConversationHandler.END

        task_id = add_task(
            chat_id, update.effective_user.id, parts[0][:200],
            deadline.astimezone(timezone.utc), importance,
        )
        task = get_task(task_id)
        schedule_task(context.application, task)

        await context.bot.send_message(
            chat_id,
            "✅ <b>Задача добавлена</b>\n\n" + task_card(task, tz),
            parse_mode=ParseMode.HTML,
            reply_markup=importance_keyboard(task_id),
        )
        return ConversationHandler.END

    context.user_data.pop("draft_title", None)
    await update.message.reply_text("📝 Как называется задача?\n(/cancel — отмена)")
    return ASK_TITLE


async def got_title(update: Update, context: ContextTypes.DEFAULT_TYPE):
    title = update.message.text.strip()

    if not title or len(title) > 200:
        await update.message.reply_text(
            "Название от 1 до 200 символов. Попробуй ещё раз:"
        )
        return ASK_TITLE

    context.user_data["draft_title"] = title
    await update.message.reply_text(
        "📅 Когда дедлайн?\n\nНапример: <code>25.12.2026 18:00</code>, "
        "<code>завтра 9:30</code>, <code>через 3ч</code>",
        parse_mode=ParseMode.HTML,
    )
    return ASK_DEADLINE


async def got_deadline(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    tz = get_timezone(chat_id)
    deadline = parse_deadline(update.message.text, tz)

    if deadline is None:
        await update.message.reply_text(
            "🤔 Не понял дату. Примеры: 25.12.2026 18:00, "
            "завтра 9:30, через 2ч 30м"
        )
        return ASK_DEADLINE

    if deadline <= datetime.now(tz):
        await update.message.reply_text(
            "Этот момент уже прошёл. Укажи будущую дату:"
        )
        return ASK_DEADLINE

    title = context.user_data.pop("draft_title", None)
    if not title:
        await update.message.reply_text(
            "Название потерялось, начни заново: /add"
        )
        return ConversationHandler.END

    task_id = add_task(
        chat_id, update.effective_user.id, title,
        deadline.astimezone(timezone.utc), "medium",
    )
    task = get_task(task_id)
    schedule_task(context.application, task)

    await context.bot.send_message(
        chat_id,
        "✅ <b>Задача добавлена</b>\n\n" + task_card(task, tz)
        + "\n\nВыбери важность кнопками:",
        parse_mode=ParseMode.HTML,
        reply_markup=importance_keyboard(task_id),
    )
    return ConversationHandler.END


async def cancel_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("draft_title", None)
    await update.message.reply_text("Отменено.")
    return ConversationHandler.END


async def on_importance(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    _, raw_id, level = query.data.split(":")
    task_id = int(raw_id)
    task = get_task(task_id)

    if (
        task is None
        or task["chat_id"] != update.effective_chat.id
        or level not in IMPORTANCE
    ):
        await safe_answer(query, "Задача не найдена", show_alert=True)
        return

    set_importance(task_id, level)
    task = get_task(task_id)
    schedule_task(context.application, task)

    await safe_answer(query, f"Важность: {IMPORTANCE[level][1]}")
    await safe_edit(
        query, task_card(task, get_timezone(task["chat_id"])),
        importance_keyboard(task_id),
    )


async def on_task_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    parts = query.data.split(":")
    action = parts[0]
    task_id = int(parts[1])
    source = parts[2] if len(parts) > 2 else ""

    task = get_task(task_id)
    if task is None or task["chat_id"] != update.effective_chat.id:
        await safe_answer(query, "Задача не найдена", show_alert=True)
        return

    if action == "done":
        mark_done(task_id)
        await safe_answer(query, "Выполнено ✅")
    else:
        delete_task(task_id)
        await safe_answer(query, "Удалено 🗑")

    cancel_task_jobs(context.application, task_id)

    if source == "rem":
        verb = "✅ Выполнено" if action == "done" else "🗑 Удалено"
        await safe_edit(
            query, f"{verb}: #{task_id} {html.escape(task['title'])}"
        )
    else:
        text, keyboard = render_list(update.effective_chat.id)
        await safe_edit(query, text, keyboard)


async def list_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    include_done = (
        bool(context.args)
        and context.args[0].lower() in ("all", "все", "-a")
    )
    text, keyboard = render_list(update.effective_chat.id, include_done)
    await update.message.reply_text(
        text, parse_mode=ParseMode.HTML, reply_markup=keyboard
    )


async def imp_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if len(context.args) < 2 or not context.args[0].lstrip("#").isdigit():
        await update.message.reply_text("Использование: /imp 3 высокий")
        return

    task_id = int(context.args[0].lstrip("#"))
    level = parse_importance(" ".join(context.args[1:]))
    task = get_task(task_id)

    if (
        level is None or task is None
        or task["chat_id"] != update.effective_chat.id
    ):
        await update.message.reply_text(
            "Проверь номер задачи и уровень (низкий/средний/высокий)."
        )
        return

    set_importance(task_id, level)
    task = get_task(task_id)
    schedule_task(context.application, task)

    await update.message.reply_text(
        task_card(task, get_timezone(task["chat_id"])),
        parse_mode=ParseMode.HTML,
        reply_markup=importance_keyboard(task_id),
    )


def parse_ids(args):
    return [
        int(arg.lstrip("#"))
        for arg in args
        if arg.lstrip("#").isdigit()
    ]


async def bulk_action(update, context, action):
    ids = parse_ids(context.args)
    if not ids:
        await update.message.reply_text(f"Использование: /{action} 3 5")
        return

    success = []
    failed = []

    for task_id in ids:
        task = get_task(task_id)
        if task is None or task["chat_id"] != update.effective_chat.id:
            failed.append(task_id)
            continue

        if action == "done":
            mark_done(task_id)
        else:
            delete_task(task_id)

        cancel_task_jobs(context.application, task_id)
        success.append(task_id)

    message = ""
    if success:
        label = "✅ Выполнено: " if action == "done" else "🗑 Удалено: "
        message += label + ", ".join(f"#{item}" for item in success)

    if failed:
        if message:
            message += "\n"
        message += "⚠️ Не найдены: " + ", ".join(f"#{item}" for item in failed)

    await update.message.reply_text(message)


async def done_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await bulk_action(update, context, "done")


async def del_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await bulk_action(update, context, "del")


async def timezone_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id

    if not context.args:
        tz = get_timezone(chat_id)
        await update.message.reply_text(
            f"Часовой пояс: <b>{tz_label(tz)}</b> "
            f"({datetime.now(tz):%H:%M})\n"
            "Сменить: <code>/timezone Екатеринбург</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    tz = resolve_timezone(" ".join(context.args))
    if tz is None:
        await update.message.reply_text(
            "Не нашёл зону. Пример: Asia/Yekaterinburg, Europe/Moscow"
        )
        return

    set_timezone(chat_id, tz.key)
    await update.message.reply_text(
        f"Готово: <b>{tz.key}</b>, сейчас "
        f"{datetime.now(tz):%d.%m.%Y %H:%M}",
        parse_mode=ParseMode.HTML,
    )


async def fallback_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Не понимаю 🙂 Добавить задачу — /add, справка — /help"
    )


async def on_error(update, context):
    logger.error(
        "Ошибка при обработке апдейта",
        exc_info=context.error,
    )
