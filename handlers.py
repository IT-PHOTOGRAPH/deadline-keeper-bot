import html
import logging
from datetime import datetime, timezone

from telegram import Update
from telegram.constants import ParseMode
from telegram.error import BadRequest
from telegram.ext import (
    CallbackQueryHandler, CommandHandler, ContextTypes,
    ConversationHandler, MessageHandler, filters,
)

from config import (
    ASK_TITLE, ASK_DEADLINE, IMPORTANCE, CATEGORIES,
    BTN_ADD, BTN_LIST, BTN_TODAY, BTN_CAL, BTN_STATS, BTN_TZ,
    BTN_HELP, BTN_CANCEL, btn_filter, logger,
)
from database import (
    add_task, get_task, get_settings, save_settings, set_timezone,
    set_importance, set_category, set_buffer, mark_done, delete_task,
)
from keyboards import MAIN_KEYBOARD
from reminders import schedule_task, cancel_task_jobs, reschedule_chat
from utils import (
    parse_deadline, parse_importance, parse_category, parse_offsets,
    reminders_description, offsets_for, resolve_timezone, tz_label, kb_for,
)
from views import render_route, render_list

HELP = (
    "<b>Меню внизу чата</b> — всё делается кнопками 👇\n\n"
    "<b>Задачи</b>\n"
    "/add — добавить (пошагово)\n"
    "/add Название | 25.12.2026 18:00 | высокий — быстро\n"
    "/list — список + фильтр по группам\n"
    "/group 3 учёба · /imp 3 высокий · /done 3 5 · /del 3 5\n\n"
    "<b>Просмотр по датам</b>\n/today · /week · /calendar\n\n"
    "<b>Статистика</b>\n/stats — за 30 дней, /stats 7 — за неделю\n\n"
    "<b>Настройки</b>\n"
    "/buffer 24 — «мой дедлайн» на сутки раньше официального\n"
    "/remind 3д 1д 1ч 0 — свои интервалы (/remind сброс)\n"
    "/timezone Екатеринбург · /settings · /menu\n\n"
    "<b>Форматы даты</b>\n"
    "<code>25.12.2026 18:00</code>, <code>25.12 18:00</code>, "
    "<code>завтра 9:30</code>, <code>сегодня</code>, "
    "<code>через 2ч 30м</code>, <code>через 3д</code>"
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


async def start_cmd(update, context):
    tz = __import__("database").get_timezone(update.effective_chat.id)
    await update.effective_message.reply_text(
        "👋 Привет! Я слежу за дедлайнами и напоминаю о них.\n\n"
        f"Часовой пояс: <b>{tz_label(tz)}</b>, сейчас {datetime.now(tz):%d.%m.%Y %H:%M}\n\n"
        "Кнопки внизу 👇: добавить, сегодня, календарь, статистика.",
        parse_mode=ParseMode.HTML, reply_markup=kb_for(update),
    )


async def menu_cmd(update, context):
    await update.effective_message.reply_text("📱 Меню внизу 👇", reply_markup=kb_for(update))


async def help_cmd(update, context):
    await update.effective_message.reply_text(
        HELP, parse_mode=ParseMode.HTML, reply_markup=kb_for(update)
    )


async def add_cmd(update, context):
    chat_id = update.effective_chat.id
    settings = get_settings(chat_id)
    if context.args:
        parts = [part.strip() for part in " ".join(context.args).split("|")]
        if len(parts) < 2 or not parts[0] or not parts[1]:
            await update.effective_message.reply_text(
                "Формат: /add Название | 25.12.2026 18:00 | высокий\nИли просто /add"
            )
            return ConversationHandler.END
        tz = __import__("database").get_timezone(chat_id)
        deadline = parse_deadline(parts[1], tz)
        importance = parse_importance(parts[2]) if len(parts) > 2 and parts[2] else "medium"
        if importance is None or deadline is None or deadline <= datetime.now(tz):
            await update.effective_message.reply_text(
                "Проверь данные: дата в будущем, важность — низкий/средний/высокий."
            )
            return ConversationHandler.END
        task_id = add_task(
            chat_id, update.effective_user.id, parts[0][:200],
            deadline.astimezone(timezone.utc), importance,
            buffer_hours=settings["buffer_hours"],
        )
        schedule_task(context.application, get_task(task_id))
        await send_route(context, chat_id, f"task:{task_id}", "✅ <b>Задача добавлена</b>\n\n")
        return ConversationHandler.END

    context.user_data.pop("draft_title", None)
    await update.effective_message.reply_text(
        "📝 Как называется задача?\n(«❌ Отмена» — прервать)",
        reply_markup=kb_for(update),
    )
    return ASK_TITLE


async def got_title(update, context):
    title = update.message.text.strip()
    if not title or len(title) > 200:
        await update.message.reply_text("Название от 1 до 200 символов. Попробуй ещё раз:")
        return ASK_TITLE
    context.user_data["draft_title"] = title
    await update.message.reply_text(
        "📅 Когда дедлайн?\n\nНапример: <code>25.12.2026 18:00</code>, "
        "<code>завтра 9:30</code>, <code>через 3ч</code>",
        parse_mode=ParseMode.HTML,
    )
    return ASK_DEADLINE


async def got_deadline(update, context):
    chat_id = update.effective_chat.id
    tz = __import__("database").get_timezone(chat_id)
    deadline = parse_deadline(update.message.text, tz)
    if deadline is None:
        await update.message.reply_text(
            "🤔 Не понял дату. Примеры: 25.12.2026 18:00, завтра 9:30, через 2ч 30м"
        )
        return ASK_DEADLINE
    if deadline <= datetime.now(tz):
        await update.message.reply_text("Этот момент уже прошёл. Укажи будущую дату:")
        return ASK_DEADLINE
    title = context.user_data.pop("draft_title", None)
    if not title:
        await update.effective_message.reply_text(
            "Название потерялось, начни заново: /add", reply_markup=kb_for(update)
        )
        return ConversationHandler.END
    task_id = add_task(
        chat_id, update.effective_user.id, title,
        deadline.astimezone(timezone.utc), "medium",
        buffer_hours=get_settings(chat_id)["buffer_hours"],
    )
    schedule_task(context.application, get_task(task_id))
    await send_route(context, chat_id, f"task:{task_id}", "✅ <b>Задача добавлена</b>\n\n")
    return ConversationHandler.END


async def cancel_cmd(update, context):
    had_draft = context.user_data.pop("draft_title", None)
    await update.effective_message.reply_text(
        "Отменено." if had_draft else "Сейчас нечего отменять 🙂",
        reply_markup=kb_for(update),
    )
    return ConversationHandler.END


async def send_route(context, chat_id, route, prefix=""):
    text, keyboard = render_route(chat_id, route)
    return await context.bot.send_message(
        chat_id, prefix + text, parse_mode=ParseMode.HTML, reply_markup=keyboard
    )


async def on_view(update, context):
    query = update.callback_query
    await safe_answer(query)
    text, keyboard = render_route(update.effective_chat.id, query.data[5:])
    await safe_edit(query, text, keyboard)


async def on_noop(update, context):
    await safe_answer(update.callback_query)


async def _check_task(query, chat_id, task_id):
    task = get_task(task_id)
    if task is None or task["chat_id"] != chat_id:
        await safe_answer(query, "Задача не найдена", show_alert=True)
        return None
    return task


async def on_importance(update, context):
    query = update.callback_query
    _, raw_id, level = query.data.split(":")
    task_id = int(raw_id)
    task = await _check_task(query, update.effective_chat.id, task_id)
    if task is None or level not in IMPORTANCE:
        return
    set_importance(task_id, level)
    schedule_task(context.application, get_task(task_id))
    await safe_answer(query, f"Важность: {IMPORTANCE[level][1]}")
    text, keyboard = render_route(update.effective_chat.id, f"task:{task_id}")
    await safe_edit(query, text, keyboard)


async def on_category(update, context):
    query = update.callback_query
    _, raw_id, key = query.data.split(":")
    task_id = int(raw_id)
    task = await _check_task(query, update.effective_chat.id, task_id)
    if task is None or key not in CATEGORIES:
        return
    set_category(task_id, key)
    await safe_answer(query, f"Группа: {CATEGORIES[key][1]}")
    text, keyboard = render_route(update.effective_chat.id, f"task:{task_id}")
    await safe_edit(query, text, keyboard)


async def on_buffer(update, context):
    query = update.callback_query
    _, raw_id, raw_hours = query.data.split(":")
    task_id, hours = int(raw_id), int(raw_hours)
    task = await _check_task(query, update.effective_chat.id, task_id)
    if task is None:
        return
    set_buffer(task_id, hours)
    schedule_task(context.application, get_task(task_id))
    await safe_answer(query, "Мой дедлайн обновлён" if hours else "Как официальный")
    text, keyboard = render_route(update.effective_chat.id, f"task:{task_id}")
    await safe_edit(query, text, keyboard)


async def on_task_button(update, context):
    query = update.callback_query
    parts = query.data.split(":")
    action, task_id = parts[0], int(parts[1])
    source = parts[2] if len(parts) > 2 else ""
    task = await _check_task(query, update.effective_chat.id, task_id)
    if task is None:
        return
    if action == "done":
        mark_done(task_id)
        message = "Выполнено ✅"
    else:
        delete_task(task_id)
        message = "Удалено 🗑"
    cancel_task_jobs(context.application, task_id)
    await safe_answer(query, message)
    if source == "rem":
        verb = "✅ Выполнено" if action == "done" else "🗑 Удалено"
        await safe_edit(query, f"{verb}: #{task_id} {html.escape(task['title'])}")
    else:
        text, keyboard = render_list(update.effective_chat.id)
        await safe_edit(query, text, keyboard)


async def list_cmd(update, context):
    flag = "all"
    if context.args:
        arg = context.args[0].lower()
        flag = "done" if arg in ("all", "все", "-a") else (parse_category(arg) or "all")
    await send_route(context, update.effective_chat.id, f"list:{flag}")


async def today_cmd(update, context):
    await send_route(context, update.effective_chat.id, "today")


async def week_cmd(update, context):
    await send_route(context, update.effective_chat.id, "week")


async def calendar_cmd(update, context):
    tz = __import__("database").get_timezone(update.effective_chat.id)
    now = datetime.now(tz)
    await send_route(context, update.effective_chat.id, f"cal:{now:%Y-%m}")


async def stats_cmd(update, context):
    days = 30
    if context.args and context.args[0].isdigit():
        days = max(1, min(365, int(context.args[0])))
    await send_route(context, update.effective_chat.id, f"stats:{days}")


async def group_cmd(update, context):
    if len(context.args) < 2 or not context.args[0].lstrip("#").isdigit():
        await update.effective_message.reply_text("Использование: /group 3 учёба")
        return
    task_id = int(context.args[0].lstrip("#"))
    key = parse_category(" ".join(context.args[1:]))
    task = get_task(task_id)
    if key is None or task is None or task["chat_id"] != update.effective_chat.id:
        await update.effective_message.reply_text("Группы: учёба / работа / личное / без")
        return
    set_category(task_id, key)
    await send_route(context, update.effective_chat.id, f"task:{task_id}")


async def imp_cmd(update, context):
    if len(context.args) < 2 or not context.args[0].lstrip("#").isdigit():
        await update.effective_message.reply_text("Использование: /imp 3 высокий")
        return
    task_id = int(context.args[0].lstrip("#"))
    level = parse_importance(" ".join(context.args[1:]))
    task = get_task(task_id)
    if level is None or task is None or task["chat_id"] != update.effective_chat.id:
        await update.effective_message.reply_text("Проверь номер задачи и уровень важности.")
        return
    set_importance(task_id, level)
    schedule_task(context.application, get_task(task_id))
    await send_route(
        context, update.effective_chat.id, f"task:{task_id}",
        "🎚 <b>Важность обновлена</b>\n\n",
    )


def _parse_ids(args):
    return [int(arg.lstrip("#")) for arg in args if arg.lstrip("#").isdigit()]


async def _bulk(update, context, action):
    ids = _parse_ids(context.args)
    if not ids:
        await update.effective_message.reply_text(f"Использование: /{action} 3 5")
        return
    success, failed = [], []
    for task_id in ids:
        task = get_task(task_id)
        if task is None or task["chat_id"] != update.effective_chat.id:
            failed.append(task_id)
            continue
        mark_done(task_id) if action == "done" else delete_task(task_id)
        cancel_task_jobs(context.application, task_id)
        success.append(task_id)
    message = ""
    if success:
        message += ("✅ Выполнено: " if action == "done" else "🗑 Удалено: ")
        message += ", ".join(f"#{item}" for item in success)
    if failed:
        message += ("\n" if message else "") + "⚠️ Не найдены: "
        message += ", ".join(f"#{item}" for item in failed)
    await update.effective_message.reply_text(message)


async def done_cmd(update, context):
    await _bulk(update, context, "done")


async def del_cmd(update, context):
    await _bulk(update, context, "del")


async def buffer_cmd(update, context):
    chat_id = update.effective_chat.id
    if not context.args:
        hours = get_settings(chat_id)["buffer_hours"]
        await update.effective_message.reply_text(
            f"🎯 «Мой дедлайн» по умолчанию: <b>{hours} ч</b> раньше официального.\n"
            "Поставить: <code>/buffer 24</code>, выключить: <code>/buffer 0</code>.\n"
            "Для одной задачи — кнопки «🎯» в её карточке.",
            parse_mode=ParseMode.HTML,
        )
        return
    if not context.args[0].isdigit() or int(context.args[0]) > 336:
        await update.effective_message.reply_text("Укажи часы числом от 0 до 336: /buffer 24")
        return
    hours = int(context.args[0])
    save_settings(chat_id, buffer_hours=hours)
    await update.effective_message.reply_text(
        f"🎯 Новые задачи считаются просроченными на {hours} ч раньше официального дедлайна."
        if hours else "🎯 Буфер выключен — считаю по официальному дедлайну."
    )


async def remind_cmd(update, context):
    chat_id = update.effective_chat.id
    if not context.args:
        custom = bool(get_settings(chat_id)["offsets"])
        await update.effective_message.reply_text(
            ("🔔 Свои интервалы: " if custom else "🔔 Стандартная схема, для 🟡: ")
            + reminders_description(offsets_for(chat_id, "medium"))
            + "\n\nЗадать: <code>/remind 3д 1д 1ч 0</code>\n"
              "Сбросить: <code>/remind сброс</code>\n"
              "Число без буквы = минуты. 0 = напоминание в сам дедлайн.",
            parse_mode=ParseMode.HTML,
        )
        return
    minutes = parse_offsets(" ".join(context.args))
    if minutes is None:
        await update.effective_message.reply_text(
            "Пример: /remind 3д 1д 1ч 0 (или /remind сброс)"
        )
        return
    save_settings(chat_id, offsets=",".join(str(item) for item in minutes))
    reschedule_chat(context.application, chat_id)
    description = (
        reminders_description([__import__("datetime").timedelta(minutes=x) for x in minutes])
        if minutes else "стандартная схема по важности"
    )
    await update.effective_message.reply_text(f"🔔 Готово. Напоминания: {description}")


async def settings_cmd(update, context):
    chat_id = update.effective_chat.id
    settings = get_settings(chat_id)
    tz = __import__("database").get_timezone(chat_id)
    custom = bool(settings["offsets"])
    await update.effective_message.reply_text(
        f"⚙️ <b>Настройки</b>\n\n"
        f"🕒 Часовой пояс: <b>{tz_label(tz)}</b> ({datetime.now(tz):%H:%M})\n"
        f"🎯 Мой дедлайн: <b>{settings['buffer_hours']} ч</b> раньше официального\n"
        f"🔔 Интервалы: "
        f"{'свои — ' + reminders_description(offsets_for(chat_id, 'medium')) if custom else 'по важности'}\n\n"
        "Меняется: /timezone, /buffer, /remind",
        parse_mode=ParseMode.HTML,
    )


async def timezone_cmd(update, context):
    chat_id = update.effective_chat.id
    if not context.args:
        tz = __import__("database").get_timezone(chat_id)
        await update.effective_message.reply_text(
            f"Часовой пояс: <b>{tz_label(tz)}</b> ({datetime.now(tz):%H:%M})\n"
            "Сменить: <code>/timezone Екатеринбург</code>",
            parse_mode=ParseMode.HTML,
        )
        return
    tz = resolve_timezone(" ".join(context.args))
    if tz is None:
        await update.effective_message.reply_text("Не нашёл зону. Пример: Asia/Yekaterinburg")
        return
    set_timezone(chat_id, tz.key)
    reschedule_chat(context.application, chat_id)
    await update.effective_message.reply_text(
        f"Готово: <b>{tz.key}</b>, сейчас {datetime.now(tz):%d.%m.%Y %H:%M}",
        parse_mode=ParseMode.HTML,
    )


async def fallback_text(update, context):
    await update.effective_message.reply_text(
        "Не понимаю 🙂 Пользуйся кнопками внизу или /help",
        reply_markup=kb_for(update),
    )


async def on_error(update, context):
    logger.error("Ошибка при обработке апдейта", exc_info=context.error)


def menu_button_handlers():
    return [
        MessageHandler(btn_filter(BTN_LIST), list_cmd),
        MessageHandler(btn_filter(BTN_TODAY), today_cmd),
        MessageHandler(btn_filter(BTN_CAL), calendar_cmd),
        MessageHandler(btn_filter(BTN_STATS), stats_cmd),
        MessageHandler(btn_filter(BTN_TZ), timezone_cmd),
        MessageHandler(btn_filter(BTN_HELP), help_cmd),
        MessageHandler(btn_filter(BTN_CANCEL), cancel_cmd),
    ]


def register_handlers(app):
    conversation = ConversationHandler(
        entry_points=[
            CommandHandler("add", add_cmd),
            MessageHandler(btn_filter(BTN_ADD), add_cmd),
        ],
        states={
            ASK_TITLE: [MessageHandler(filters.TEXT & ~filters.COMMAND, got_title)],
            ASK_DEADLINE: [MessageHandler(filters.TEXT & ~filters.COMMAND, got_deadline)],
        },
        fallbacks=[
            MessageHandler(btn_filter(BTN_ADD), add_cmd),
            *menu_button_handlers(),
            CommandHandler("cancel", cancel_cmd),
        ],
        allow_reentry=True,
    )
    app.add_handler(conversation)

    commands = [
        ("start", start_cmd), ("menu", menu_cmd), ("help", help_cmd),
        ("list", list_cmd), ("today", today_cmd), ("week", week_cmd),
        ("calendar", calendar_cmd), ("stats", stats_cmd), ("group", group_cmd),
        ("imp", imp_cmd), ("buffer", buffer_cmd), ("remind", remind_cmd),
        ("settings", settings_cmd), ("done", done_cmd), ("del", del_cmd),
        ("timezone", timezone_cmd),
    ]
    for name, callback in commands:
        app.add_handler(CommandHandler(name, callback))

    for handler in menu_button_handlers():
        app.add_handler(handler)

    app.add_handler(CallbackQueryHandler(on_view, pattern=r"^view:"))
    app.add_handler(CallbackQueryHandler(on_noop, pattern=r"^noop$"))
    app.add_handler(CallbackQueryHandler(on_importance, pattern=r"^imp:\d+:(low|medium|high)$"))
    app.add_handler(CallbackQueryHandler(on_category, pattern=r"^cat:\d+:(study|work|life|other)$"))
    app.add_handler(CallbackQueryHandler(on_buffer, pattern=r"^buf:\d+:\d+$"))
    app.add_handler(CallbackQueryHandler(on_task_button, pattern=r"^(done|del):\d+(:rem)?$"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, fallback_text))
    app.add_error_handler(on_error)
