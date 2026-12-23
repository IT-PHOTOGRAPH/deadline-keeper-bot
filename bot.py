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

"""Точка входа: регистрация обработчиков и запуск polling."""
from config import *
from database import init_db
from reminders import post_init
from handlers import *

def main() -> None:
    if not BOT_TOKEN or ":" not in BOT_TOKEN:
        raise SystemExit('Задай BOT_TOKEN: $env:BOT_TOKEN="123456:AA..." или впиши в TOKEN_HERE')
    if not _ALL_TZ:
        raise SystemExit("Не найдена база часовых поясов. Выполни: pip install tzdata")
    if resolve_timezone(DEFAULT_TZ) is None:
        raise SystemExit(f"Неверный DEFAULT_TZ: {DEFAULT_TZ!r}. Пример: Asia/Yekaterinburg")

    init_db()
    app = ApplicationBuilder().token(BOT_TOKEN).post_init(post_init).build()
    if app.job_queue is None:
        raise SystemExit('Нужен extras: pip install "python-telegram-bot[job-queue]"')

    conv = ConversationHandler(
        entry_points=[
            CommandHandler("add", add_cmd),
            MessageHandler(btn_filter(BTN_ADD), add_cmd),
            CallbackQueryHandler(addsub_start, pattern=r"^addsub:\d+$"),
        ],
        states={
            ASK_TITLE: [MessageHandler(filters.TEXT & ~filters.COMMAND, got_title)],
            ASK_DEADLINE: [MessageHandler(filters.TEXT & ~filters.COMMAND, got_deadline)],
            ASK_SUBTASK: [MessageHandler(filters.TEXT & ~filters.COMMAND, got_subtask)],
        },
        fallbacks=[MessageHandler(btn_filter(BTN_ADD), add_cmd), *menu_button_handlers(),
                   CommandHandler("cancel", cancel_cmd)],
        allow_reentry=True,
    )

    app.add_handler(conv)
    for name, handler in [
        ("start", start_cmd), ("menu", menu_cmd), ("help", help_cmd), ("list", list_cmd),
        ("today", today_cmd), ("week", week_cmd), ("calendar", calendar_cmd),
        ("stats", stats_cmd), ("sub", sub_cmd), ("subs", subs_cmd),
        ("group", group_cmd), ("imp", imp_cmd), ("buffer", buffer_cmd),
        ("remind", remind_cmd), ("settings", settings_cmd), ("loud", loud_cmd),
        ("quiet", quiet_cmd), ("done", done_cmd), ("del", del_cmd), ("timezone", timezone_cmd),
    ]:
        app.add_handler(CommandHandler(name, handler))
    for handler in menu_button_handlers():
        app.add_handler(handler)
    app.add_handler(CallbackQueryHandler(on_route, pattern=r"^go:"))
    app.add_handler(CallbackQueryHandler(on_nav, pattern=r"^nav:(back|home|close)$"))
    app.add_handler(CallbackQueryHandler(on_noop, pattern=r"^noop$"))
    app.add_handler(CallbackQueryHandler(on_importance_button, pattern=r"^imp:\d+:(low|medium|high)$"))
    app.add_handler(CallbackQueryHandler(on_category_button, pattern=r"^cat:\d+:(study|work|life|other)$"))
    app.add_handler(CallbackQueryHandler(on_buffer_button, pattern=r"^buf:\d+:\d+$"))
    app.add_handler(CallbackQueryHandler(on_subtask_button, pattern=r"^(sub|delsub):\d+$"))
    app.add_handler(CallbackQueryHandler(on_watch_button, pattern=r"^(watch|unwatch|wdone):\d+$"))
    app.add_handler(CallbackQueryHandler(on_stop_button, pattern=r"^stop:\d+$"))
    app.add_handler(CallbackQueryHandler(on_task_button, pattern=r"^(done|del):\d+(:rem)?$"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, fallback_text))
    app.add_error_handler(on_error)

    logger.info("Бот v3.0 запущен. Часовой пояс по умолчанию: %s", DEFAULT_TZ)
    app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)



if __name__ == "__main__":
    main()
