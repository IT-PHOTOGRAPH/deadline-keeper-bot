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

"""Команды, диалоги и callback-обработчики."""
from config import *
from database import *
from utils import *
from keyboards import *
from views import *
from reminders import *

"""
Дедлайн-бот v3.0 — финальная версия.
Задачи, важность, группы, календарь, статистика, «мой дедлайн», свои интервалы,
усиленный режим (повторы), общие дедлайны группы, тихие часы, чек-листы,
сквозная навигация «Назад / Задачи / Закрыть».

Python 3.10+
    pip install "python-telegram-bot[job-queue]>=22.0" tzdata
    BOT_TOKEN=... python bot.py

Перед работой в группах: @BotFather -> /setprivacy -> Disable.
"""


warnings.filterwarnings("ignore", message=r"If 'per_message=False'.*", category=PTBUserWarning)


logging.basicConfig(format="%(asctime)s | %(levelname)s | %(message)s", level=logging.INFO)


logging.getLogger("httpx").setLevel(logging.WARNING)


logging.getLogger("apscheduler").setLevel(logging.WARNING)


async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    chat_id = update.effective_chat.id
    if context.args and context.args[0].startswith("watch_") and context.args[0][6:].isdigit():
        task_id = int(context.args[0][6:])
        task = get_task(task_id)
        if task is None:
            await update.effective_message.reply_text("Задача не найдена или уже удалена.")
        else:
            add_watcher(task_id, update.effective_user.id)
            await send_route(context, chat_id, f"task:{task_id}",
                             "🔔 Подключил личные напоминания:\n\n")
    tz = get_timezone(chat_id)
    await update.effective_message.reply_text(
        "👋 Привет! Я слежу за дедлайнами и напоминаю о них.\n\n"
        f"Часовой пояс: <b>{tz_label(tz)}</b>, сейчас {datetime.now(tz):%d.%m.%Y %H:%M}\n\n"
        "Кнопки внизу 👇: добавить, сегодня, календарь, статистика.\n"
        "Под каждым экраном — ‹ Назад, 🏠 Задачи, ✖️ Закрыть.\n"
        "🚨 /loud · 🌙 /quiet 23 8 · 👥 добавь меня в чат группы.",
        parse_mode=ParseMode.HTML, reply_markup=kb_for(update))
    return ConversationHandler.END


async def menu_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await update.effective_message.reply_text("📱 Меню внизу 👇", reply_markup=kb_for(update))
    return ConversationHandler.END


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await update.effective_message.reply_text(HELP, parse_mode=ParseMode.HTML,
                                              reply_markup=kb_for(update))
    return ConversationHandler.END


async def add_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    chat_id = update.effective_chat.id
    settings = get_settings(chat_id)

    if context.args:
        parts = [p.strip() for p in " ".join(context.args).split("|")]
        if len(parts) < 2 or not parts[0] or not parts[1]:
            await update.effective_message.reply_text(
                "Формат: /add Название | 25.12.2026 18:00 | высокий\nИли просто /add")
            return ConversationHandler.END
        tz = get_timezone(chat_id)
        deadline = parse_deadline(parts[1], tz)
        importance = parse_importance(parts[2]) if len(parts) > 2 and parts[2] else "medium"
        if importance is None:
            await update.effective_message.reply_text("Важность: низкий / средний / высокий")
            return ConversationHandler.END
        if deadline is None:
            await update.effective_message.reply_text("Не понял дату. Пример: 25.12.2026 18:00")
            return ConversationHandler.END
        if deadline <= datetime.now(tz):
            await update.effective_message.reply_text("Этот дедлайн уже в прошлом 🙂")
            return ConversationHandler.END
        task_id = add_task(chat_id, update.effective_user.id, parts[0][:200],
                           deadline.astimezone(timezone.utc), importance,
                           buffer_hours=settings["buffer_hours"])
        schedule_task(context.application, get_task(task_id))
        await send_route(context, chat_id, f"task:{task_id}", "✅ <b>Задача добавлена</b>\n\n")
        return ConversationHandler.END

    context.user_data.pop("draft_title", None)
    if update.effective_chat.type == "private":
        prompt = "📝 Как называется задача?\n(«❌ Отмена» — прервать)"
    else:
        prompt = ("📝 Как называется задача? Напиши название в чат "
                  "(или ответь на это сообщение).\nОтмена: /cancel")
    await update.effective_message.reply_text(prompt, reply_markup=kb_for(update))
    return ASK_TITLE


async def got_title(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    title = update.message.text.strip()
    if not title or len(title) > 200:
        await update.message.reply_text("Название от 1 до 200 символов. Попробуй ещё раз:")
        return ASK_TITLE
    context.user_data["draft_title"] = title
    await update.message.reply_text(
        "📅 Когда дедлайн?\n\nНапример: <code>25.12.2026 18:00</code>, "
        "<code>завтра 9:30</code>, <code>через 3ч</code>", parse_mode=ParseMode.HTML)
    return ASK_DEADLINE


async def got_deadline(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    chat_id = update.effective_chat.id
    tz = get_timezone(chat_id)
    deadline = parse_deadline(update.message.text, tz)
    if deadline is None:
        await update.message.reply_text(
            "🤔 Не понял дату. Примеры: 25.12.2026 18:00, завтра 9:30, через 2ч 30м")
        return ASK_DEADLINE
    if deadline <= datetime.now(tz):
        await update.message.reply_text("Этот момент уже прошёл. Укажи будущую дату:")
        return ASK_DEADLINE
    title = context.user_data.pop("draft_title", None)
    if not title:
        await update.effective_message.reply_text("Название потерялось, начни заново: /add",
                                                  reply_markup=kb_for(update))
        return ConversationHandler.END
    task_id = add_task(chat_id, update.effective_user.id, title,
                       deadline.astimezone(timezone.utc), "medium",
                       buffer_hours=get_settings(chat_id)["buffer_hours"])
    schedule_task(context.application, get_task(task_id))
    await send_route(context, chat_id, f"task:{task_id}", "✅ <b>Задача добавлена</b>\n\n")
    return ConversationHandler.END


async def addsub_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    task_id = int(query.data.split(":")[1])
    task = get_task(task_id)
    if task is None or not can_touch(task, update):
        await safe_answer(query, "Задача не найдена", show_alert=True)
        return ConversationHandler.END
    await safe_answer(query)
    context.user_data["sub_task_id"] = task_id
    context.user_data["sub_msg_id"] = query.message.message_id if query.message else None
    await context.bot.send_message(
        update.effective_chat.id,
        "📝 Напиши пункт чек-листа.\nМожно несколько — через <code>;</code> или с новой строки.\n"
        "Отмена: /cancel", parse_mode=ParseMode.HTML)
    return ASK_SUBTASK


async def got_subtask(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    task_id = context.user_data.pop("sub_task_id", None)
    msg_id = context.user_data.pop("sub_msg_id", None)
    if task_id is None:
        await update.message.reply_text("Открой чек-лист заново: /subs 3")
        return ConversationHandler.END
    items = [p.strip() for p in re.split(r"[;\n]+", update.message.text) if p.strip()]
    if not items:
        context.user_data["sub_task_id"] = task_id
        context.user_data["sub_msg_id"] = msg_id
        await update.message.reply_text("Пусто. Напиши текст пункта:")
        return ASK_SUBTASK
    for item in items[:20]:
        add_subtask(task_id, item[:120])
    chat_id = update.effective_chat.id
    route = f"chk:{task_id}"
    text, kb = render_route(chat_id, route)
    if msg_id:
        st = nav_state(context, msg_id)
        st["cur"] = route
        try:
            await context.bot.edit_message_text(
                text, chat_id=chat_id, message_id=msg_id,
                parse_mode=ParseMode.HTML, reply_markup=attach_nav(kb, st))
            return ConversationHandler.END
        except BadRequest:
            pass
    await send_route(context, chat_id, route)
    return ConversationHandler.END


async def cancel_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    had = context.user_data.pop("draft_title", None)
    context.user_data.pop("sub_task_id", None)
    context.user_data.pop("sub_msg_id", None)
    await update.effective_message.reply_text(
        "Отменено." if had else "Сейчас нечего отменять 🙂", reply_markup=kb_for(update))
    return ConversationHandler.END


async def on_route(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await safe_answer(query)
    await go_route(update, context, query.data[3:])


async def on_nav(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    action = query.data.split(":")[1]
    mid = query.message.message_id if query.message else 0
    st = nav_state(context, mid)
    await safe_answer(query)
    if action == "close":
        st["stack"] = []
        await safe_edit(query, "✖️ Закрыто. Открыть список — /list или кнопка «📋 Мои задачи».")
        return
    if action == "back":
        route = st["stack"].pop() if st["stack"] else "list:all"
    else:
        st["stack"] = []
        route = "list:all"
    st["cur"] = route
    text, kb = render_route(update.effective_chat.id, route)
    await safe_edit(query, text, attach_nav(kb, st))


async def on_noop(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await safe_answer(update.callback_query)


async def on_importance_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, raw_id, level = query.data.split(":")
    task_id = int(raw_id)
    task = get_task(task_id)
    if task is None or not can_touch(task, update) or level not in IMPORTANCE:
        await safe_answer(query, "Задача не найдена", show_alert=True)
        return
    set_importance(task_id, level)
    schedule_task(context.application, get_task(task_id))
    await safe_answer(query, f"Важность: {IMPORTANCE[level][1]}")
    await refresh_view(update, context, f"task:{task_id}")


async def on_category_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, raw_id, key = query.data.split(":")
    task_id = int(raw_id)
    task = get_task(task_id)
    if task is None or not can_touch(task, update) or key not in CATEGORIES:
        await safe_answer(query, "Задача не найдена", show_alert=True)
        return
    set_category(task_id, key)
    await safe_answer(query, f"Группа: {CATEGORIES[key][1]}")
    await refresh_view(update, context, f"task:{task_id}")


async def on_buffer_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, raw_id, raw_hours = query.data.split(":")
    task_id, hours = int(raw_id), int(raw_hours)
    task = get_task(task_id)
    if task is None or not can_touch(task, update):
        await safe_answer(query, "Задача не найдена", show_alert=True)
        return
    set_buffer(task_id, hours)
    schedule_task(context.application, get_task(task_id))
    await safe_answer(query, "Мой дедлайн обновлён" if hours else "Как официальный")
    await refresh_view(update, context, f"task:{task_id}")


async def on_subtask_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    action, raw_id = query.data.split(":")
    sub = get_subtask(int(raw_id))
    if sub is None:
        await safe_answer(query, "Пункт не найден", show_alert=True)
        return
    task = get_task(sub["task_id"])
    if task is None or not can_touch(task, update):
        await safe_answer(query, "Нет доступа", show_alert=True)
        return
    if action == "sub":
        toggle_subtask(sub["id"])
        done, total = subtask_progress(task["id"])
        await safe_answer(query, f"Готово {done}/{total}")
    else:
        delete_subtask(sub["id"])
        await safe_answer(query, "Пункт удалён 🗑")
    await refresh_view(update, context, f"chk:{task['id']}")


async def on_task_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    parts = query.data.split(":")
    action, task_id = parts[0], int(parts[1])
    source = parts[2] if len(parts) > 2 else ""
    task = get_task(task_id)
    if task is None or not can_touch(task, update):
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
        await safe_edit(query, f"{verb}: #{task_id} {html.escape(task['title'])}")
    else:
        await refresh_view(update, context)


async def on_stop_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    task_id = int(query.data.split(":")[1])
    if context.application.job_queue is not None:
        prefix = f"reminder:{task_id}:repeat"
        for job in context.application.job_queue.jobs():
            if job.name and job.name.startswith(prefix):
                job.schedule_removal()
    await safe_answer(query, "Повторы остановлены ⏸")


async def on_watch_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    action, raw_id = query.data.split(":")
    task_id = int(raw_id)
    task = get_task(task_id)
    if task is None:
        await safe_answer(query, "Задача не найдена", show_alert=True)
        return
    user_id = update.effective_user.id

    if action == "watch":
        add_watcher(task_id, user_id)
        try:
            await context.bot.send_message(
                user_id,
                "🔔 Подключил личные напоминания по общему дедлайну:\n\n" +
                task_card(task, get_timezone(user_id)),
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[
                    InlineKeyboardButton("🔕 Отключить", callback_data=f"unwatch:{task_id}")]]))
        except (Forbidden, BadRequest):
            remove_watcher(task_id, user_id)
            url = f"https://t.me/{context.bot.username}?start=watch_{task_id}"
            await safe_answer(query, "Сначала открой мне личку", show_alert=True)
            try:
                await query.message.reply_text(
                    "Чтобы получать личные напоминания, открой чат со мной и нажми «Старт»:",
                    reply_markup=InlineKeyboardMarkup([[
                        InlineKeyboardButton("➡️ Открыть личку", url=url)]]))
            except (BadRequest, AttributeError):
                pass
            return
        await safe_answer(query, "Готово! Напомню в личку 🔔")
        await refresh_view(update, context)
        return

    if action == "unwatch":
        remove_watcher(task_id, user_id)
        await safe_answer(query, "Отключено 🔕")
        await safe_edit(query, f"🔕 Личные напоминания по задаче #{task_id} отключены.")
        return

    if action == "wdone":
        if not can_touch(task, update):
            await safe_answer(query, "Нет доступа", show_alert=True)
            return
        mark_done(task_id)
        cancel_task_jobs(context.application, task_id)
        await safe_answer(query, "Выполнено ✅")
        await safe_edit(query, f"✅ Выполнено: #{task_id} {html.escape(task['title'])}")


async def list_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    flag = "all"
    if context.args:
        arg = context.args[0].lower()
        flag = "done" if arg in ("all", "все", "-a") else (parse_category(arg) or "all")
    await send_route(context, update.effective_chat.id, f"list:{flag}")
    return ConversationHandler.END


async def today_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await send_route(context, update.effective_chat.id, "today")
    return ConversationHandler.END


async def week_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await send_route(context, update.effective_chat.id, "week")
    return ConversationHandler.END


async def calendar_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    now = datetime.now(get_timezone(update.effective_chat.id))
    await send_route(context, update.effective_chat.id, f"cal:{now:%Y-%m}")
    return ConversationHandler.END


async def stats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    days = 30
    if context.args and context.args[0].isdigit():
        days = max(1, min(365, int(context.args[0])))
    await send_route(context, update.effective_chat.id, f"stats:{days}")
    return ConversationHandler.END


async def sub_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if len(context.args) < 2 or not context.args[0].lstrip("#").isdigit():
        await update.effective_message.reply_text(
            "Использование: /sub 3 купить молоко; ещё пункт")
        return ConversationHandler.END
    task_id = int(context.args[0].lstrip("#"))
    task = get_task(task_id)
    if task is None or not can_touch(task, update):
        await update.effective_message.reply_text(f"Задача #{task_id} не найдена")
        return ConversationHandler.END
    items = [p.strip() for p in re.split(r"[;\n]+", " ".join(context.args[1:])) if p.strip()]
    for item in items[:20]:
        add_subtask(task_id, item[:120])
    await send_route(context, update.effective_chat.id, f"chk:{task_id}")
    return ConversationHandler.END


async def subs_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not context.args or not context.args[0].lstrip("#").isdigit():
        await update.effective_message.reply_text("Использование: /subs 3")
        return ConversationHandler.END
    task_id = int(context.args[0].lstrip("#"))
    task = get_task(task_id)
    if task is None or not can_touch(task, update):
        await update.effective_message.reply_text(f"Задача #{task_id} не найдена")
        return ConversationHandler.END
    await send_route(context, update.effective_chat.id, f"chk:{task_id}")
    return ConversationHandler.END


async def group_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if len(context.args) < 2 or not context.args[0].lstrip("#").isdigit():
        await update.effective_message.reply_text("Использование: /group 3 учёба")
        return ConversationHandler.END
    task_id = int(context.args[0].lstrip("#"))
    key = parse_category(" ".join(context.args[1:]))
    task = get_task(task_id)
    if key is None:
        await update.effective_message.reply_text("Группы: учёба / работа / личное / без")
        return ConversationHandler.END
    if task is None or not can_touch(task, update):
        await update.effective_message.reply_text(f"Задача #{task_id} не найдена")
        return ConversationHandler.END
    set_category(task_id, key)
    await send_route(context, update.effective_chat.id, f"task:{task_id}")
    return ConversationHandler.END


async def imp_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if len(context.args) < 2 or not context.args[0].lstrip("#").isdigit():
        await update.effective_message.reply_text("Использование: /imp 3 высокий")
        return ConversationHandler.END
    task_id = int(context.args[0].lstrip("#"))
    level = parse_importance(" ".join(context.args[1:]))
    task = get_task(task_id)
    if level is None:
        await update.effective_message.reply_text("Уровень: низкий / средний / высокий")
        return ConversationHandler.END
    if task is None or not can_touch(task, update):
        await update.effective_message.reply_text(f"Задача #{task_id} не найдена")
        return ConversationHandler.END
    set_importance(task_id, level)
    schedule_task(context.application, get_task(task_id))
    await send_route(context, update.effective_chat.id, f"task:{task_id}",
                     "🎚 <b>Важность обновлена</b>\n\n")
    return ConversationHandler.END


def _parse_ids(args: list[str]) -> list[int]:
    return [int(a.lstrip("#")) for a in args if a.lstrip("#").isdigit()]


async def _bulk(update: Update, context: ContextTypes.DEFAULT_TYPE, action: str) -> int:
    ids = _parse_ids(context.args)
    if not ids:
        await update.effective_message.reply_text(f"Использование: /{action} 3 5")
        return ConversationHandler.END
    ok, fail = [], []
    for tid in ids:
        t = get_task(tid)
        if t is None or not can_touch(t, update):
            fail.append(tid)
            continue
        mark_done(tid) if action == "done" else delete_task(tid)
        cancel_task_jobs(context.application, tid)
        ok.append(tid)
    msg = ""
    if ok:
        msg += ("✅ Выполнено: " if action == "done" else "🗑 Удалено: ") + \
               ", ".join(f"#{i}" for i in ok)
    if fail:
        msg += ("\n" if msg else "") + "⚠️ Не найдены: " + ", ".join(f"#{i}" for i in fail)
    await update.effective_message.reply_text(msg)
    return ConversationHandler.END


async def done_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    return await _bulk(update, context, "done")


async def del_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    return await _bulk(update, context, "del")


async def buffer_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    chat_id = update.effective_chat.id
    if not context.args:
        await update.effective_message.reply_text(
            f"🎯 «Мой дедлайн» по умолчанию: <b>{get_settings(chat_id)['buffer_hours']} ч</b> "
            "раньше официального.\nПоставить: <code>/buffer 24</code>, "
            "выключить: <code>/buffer 0</code>.\n"
            "Для одной задачи — кнопки «🎯» в её карточке.", parse_mode=ParseMode.HTML)
        return ConversationHandler.END
    if not context.args[0].isdigit() or int(context.args[0]) > 336:
        await update.effective_message.reply_text("Укажи часы числом от 0 до 336: /buffer 24")
        return ConversationHandler.END
    hours = int(context.args[0])
    save_settings(chat_id, buffer_hours=hours)
    await update.effective_message.reply_text(
        f"🎯 Новые задачи считаются просроченными на {hours} ч раньше официального дедлайна."
        if hours else "🎯 Буфер выключен — считаю по официальному дедлайну.")
    return ConversationHandler.END


async def remind_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    chat_id = update.effective_chat.id
    if not context.args:
        custom = bool(get_settings(chat_id)["offsets"])
        await update.effective_message.reply_text(
            ("🔔 Свои интервалы: " if custom else "🔔 Стандартная схема, для 🟡: ") +
            reminders_description(offsets_for(chat_id, "medium")) +
            "\n\nЗадать: <code>/remind 3д 1д 1ч 0</code>\nСбросить: <code>/remind сброс</code>\n"
            "Число без буквы = минуты. 0 = напоминание в сам дедлайн.",
            parse_mode=ParseMode.HTML)
        return ConversationHandler.END
    minutes = parse_offsets(" ".join(context.args))
    if minutes is None:
        await update.effective_message.reply_text("Пример: /remind 3д 1д 1ч 0 (или /remind сброс)")
        return ConversationHandler.END
    save_settings(chat_id, offsets=",".join(str(m) for m in minutes))
    reschedule_chat(context.application, chat_id)
    desc = (reminders_description([timedelta(minutes=m) for m in minutes])
            if minutes else "стандартная схема по важности")
    await update.effective_message.reply_text(f"🔔 Готово. Напоминания: {desc}")
    return ConversationHandler.END


async def loud_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    chat_id = update.effective_chat.id
    s = get_settings(chat_id)
    if not context.args:
        state = "включён 🚨" if s["loud"] else "выключен"
        await update.effective_message.reply_text(
            f"🚨 <b>Усиленный режим</b> — {state}\n\n"
            f"Когда до дедлайна остаётся ≤ {s['loud_window']} мин, бот повторяет напоминание "
            f"каждые {s['loud_minutes']} мин, пока задача не отмечена выполненной "
            f"(максимум {s['loud_max']} повторов). Все сообщения со звуком.\n\n"
            "<code>/loud вкл</code> · <code>/loud выкл</code>\n"
            "<code>/loud 10 4</code> — каждые 10 мин, до 4 повторов\n\n"
            "💡 Telegram не умеет звонить. Поставь этому чату отдельный громкий звук "
            "уведомлений — получится тот самый «звонок».\n"
            f"🌙 Тихие часы ({quiet_text(s)}) важнее: ночные повторы уедут на утро.",
            parse_mode=ParseMode.HTML)
        return ConversationHandler.END

    a = context.args
    if len(a) >= 2 and a[0].isdigit() and a[1].isdigit():
        minutes = max(1, min(120, int(a[0])))
        max_n = max(1, min(12, int(a[1])))
        save_settings(chat_id, loud=1, loud_minutes=minutes, loud_max=max_n)
        msg = f"🚨 Включён: повторы каждые {minutes} мин, до {max_n} раз."
    elif a[0].lower() in ("вкл", "on", "да", "1"):
        save_settings(chat_id, loud=1)
        msg = "🚨 Усиленный режим включён. Отмахнуться не получится."
    elif a[0].lower() in ("выкл", "off", "нет", "0"):
        save_settings(chat_id, loud=0)
        msg = "Усиленный режим выключен."
    else:
        await update.effective_message.reply_text("Пример: /loud вкл, /loud выкл, /loud 10 4")
        return ConversationHandler.END
    reschedule_chat(context.application, chat_id)
    await update.effective_message.reply_text(msg)
    return ConversationHandler.END


async def quiet_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    chat_id = update.effective_chat.id
    s = get_settings(chat_id)
    if not context.args:
        await update.effective_message.reply_text(
            f"🌙 <b>Тихие часы</b> — {quiet_text(s)}\n\n"
            "Ночные напоминания переносятся на утро, но никогда не позже самого дедлайна.\n"
            "Наступление дедлайна и просрочка приходят всегда.\n\n"
            "<code>/quiet 23 8</code> — с 23:00 до 08:00\n"
            "<code>/quiet выкл</code> — выключить",
            parse_mode=ParseMode.HTML)
        return ConversationHandler.END
    a = context.args
    if a[0].lower() in ("выкл", "off", "нет", "0"):
        save_settings(chat_id, quiet_from=-1, quiet_to=-1)
        reschedule_chat(context.application, chat_id)
        await update.effective_message.reply_text("🌙 Тихие часы выключены.")
        return ConversationHandler.END
    if len(a) >= 2 and a[0].isdigit() and a[1].isdigit():
        qf, qt = int(a[0]) % 24, int(a[1]) % 24
        if qf == qt:
            await update.effective_message.reply_text("Начало и конец не могут совпадать.")
            return ConversationHandler.END
        save_settings(chat_id, quiet_from=qf, quiet_to=qt)
        reschedule_chat(context.application, chat_id)
        await update.effective_message.reply_text(
            f"🌙 Тихие часы: {qf:02d}:00–{qt:02d}:00. "
            "Ночные напоминания перенесены на утро (дедлайны — без переноса).")
        return ConversationHandler.END
    await update.effective_message.reply_text("Пример: /quiet 23 8 или /quiet выкл")
    return ConversationHandler.END


async def settings_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    chat_id = update.effective_chat.id
    s = get_settings(chat_id)
    tz = get_timezone(chat_id)
    custom = bool(s["offsets"])
    loud = (f"🚨 Усиленный режим: <b>вкл</b> — повторы каждые {s['loud_minutes']} мин "
            f"(до {s['loud_max']}), старт за {s['loud_window']} мин до дедлайна"
            if s["loud"] else "🚨 Усиленный режим: выкл (/loud вкл)")
    await update.effective_message.reply_text(
        f"⚙️ <b>Настройки</b>\n\n"
        f"🕒 Часовой пояс: <b>{tz_label(tz)}</b> ({datetime.now(tz):%H:%M})\n"
        f"🎯 Мой дедлайн: <b>{s['buffer_hours']} ч</b> раньше официального\n"
        f"🔔 Интервалы: {'свои — ' + reminders_description(offsets_for(chat_id, 'medium')) if custom else 'по важности'}\n"
        f"{loud}\n"
        f"🌙 Тихие часы: <b>{quiet_text(s)}</b>\n\n"
        "Меняется командами: /timezone, /buffer, /remind, /loud, /quiet",
        parse_mode=ParseMode.HTML)
    return ConversationHandler.END


async def timezone_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    chat_id = update.effective_chat.id
    if not context.args:
        tz = get_timezone(chat_id)
        await update.effective_message.reply_text(
            f"Текущий часовой пояс: <b>{tz_label(tz)}</b> ({datetime.now(tz):%H:%M})\n"
            "Сменить: <code>/timezone Екатеринбург</code>", parse_mode=ParseMode.HTML)
        return ConversationHandler.END
    name = " ".join(context.args)
    tz = resolve_timezone(name)
    if tz is None:
        hint = suggest_timezone(name)
        text = "🤔 Не нашёл такой часовой пояс."
        if hint:
            text += f"\nВозможно, имелось в виду <b>{hint}</b>?\n<code>/timezone {hint}</code>"
        else:
            text += "\nПримеры: Asia/Yekaterinburg, Europe/Moscow, UTC"
        await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML)
        return ConversationHandler.END
    set_timezone(chat_id, tz.key)
    reschedule_chat(context.application, chat_id)
    await update.effective_message.reply_text(
        f"Готово, часовой пояс: <b>{tz.key}</b>\n"
        f"Сейчас у тебя: {datetime.now(tz):%d.%m.%Y %H:%M}", parse_mode=ParseMode.HTML)
    return ConversationHandler.END


async def fallback_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        "Не понимаю 🙂 Пользуйся кнопками внизу или /help", reply_markup=kb_for(update))


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.error("Ошибка при обработке апдейта", exc_info=context.error)


def menu_button_handlers() -> list:
    return [
        MessageHandler(btn_filter(BTN_LIST), list_cmd),
        MessageHandler(btn_filter(BTN_TODAY), today_cmd),
        MessageHandler(btn_filter(BTN_CAL), calendar_cmd),
        MessageHandler(btn_filter(BTN_STATS), stats_cmd),
        MessageHandler(btn_filter(BTN_TZ), timezone_cmd),
        MessageHandler(btn_filter(BTN_HELP), help_cmd),
        MessageHandler(btn_filter(BTN_CANCEL), cancel_cmd),
    ]


if __name__ == "__main__":
    main()
