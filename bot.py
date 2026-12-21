# Точка входа.
from telegram import Update
from telegram.ext import (
    ApplicationBuilder, CallbackQueryHandler, CommandHandler,
    ConversationHandler, MessageHandler, filters,
)

from config import BOT_TOKEN, DEFAULT_TZ, ASK_TITLE, ASK_DEADLINE, logger
from database import init_db
from handlers import (
    add_cmd, got_title, got_deadline, cancel_cmd,
    start_cmd, help_cmd, list_cmd, imp_cmd, done_cmd, del_cmd,
    timezone_cmd, fallback_text, on_importance, on_task_button, on_error,
)
from reminders import post_init
from utils import resolve_timezone


def main():
    if not BOT_TOKEN or ":" not in BOT_TOKEN:
        raise SystemExit(
            'Задай токен в переменной окружения BOT_TOKEN. '
            'Например: BOT_TOKEN="123456:AA..." python bot.py'
        )

    if resolve_timezone(DEFAULT_TZ) is None:
        raise SystemExit(f"Неверный DEFAULT_TZ: {DEFAULT_TZ!r}")

    init_db()

    app = ApplicationBuilder().token(BOT_TOKEN).post_init(post_init).build()

    if app.job_queue is None:
        raise SystemExit(
            'Нужна установка: pip install "python-telegram-bot[job-queue]>=22.0"'
        )

    conversation = ConversationHandler(
        entry_points=[CommandHandler("add", add_cmd)],
        states={
            ASK_TITLE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, got_title)
            ],
            ASK_DEADLINE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, got_deadline)
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel_cmd)],
        allow_reentry=True,
    )
    app.add_handler(conversation)

    commands = [
        ("start", start_cmd),
        ("help", help_cmd),
        ("list", list_cmd),
        ("imp", imp_cmd),
        ("done", done_cmd),
        ("del", del_cmd),
        ("timezone", timezone_cmd),
    ]
    for command, handler in commands:
        app.add_handler(CommandHandler(command, handler))

    app.add_handler(
        CallbackQueryHandler(
            on_importance,
            pattern=r"^imp:\d+:(low|medium|high)$",
        )
    )
    app.add_handler(
        CallbackQueryHandler(
            on_task_button,
            pattern=r"^(done|del):\d+(:rem)?$",
        )
    )
    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, fallback_text)
    )
    app.add_error_handler(on_error)

    logger.info("Бот запущен")
    app.run_polling(
        allowed_updates=Update.ALL_TYPES,
        drop_pending_updates=True,
    )


if __name__ == "__main__":
    main()
