# Telegram-бот для учёта дедлайнов. Python 3.10+.

from dotenv import load_dotenv

load_dotenv()  # читаем .env до импорта config.py

from telegram import Update
from telegram.ext import ApplicationBuilder

from config import BOT_TOKEN, DEFAULT_TZ, logger
from database import init_db
from handlers import register_handlers
from reminders import post_init
from utils import resolve_timezone


def main():
    if not BOT_TOKEN or ":" not in BOT_TOKEN:
        raise SystemExit(
            'Задай BOT_TOKEN в .env или переменной окружения: '
            '$env:BOT_TOKEN="123456:AA..."'
        )

    if resolve_timezone(DEFAULT_TZ) is None:
        raise SystemExit(f"Неверный DEFAULT_TZ: {DEFAULT_TZ!r}")

    init_db()
    app = ApplicationBuilder().token(BOT_TOKEN).post_init(post_init).build()

    if app.job_queue is None:
        raise SystemExit(
            'Не установлен JobQueue. Выполни: '
            'pip install "python-telegram-bot[job-queue]>=22.0"'
        )

    register_handlers(app)
    logger.info("Бот запущен")
    app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)


if __name__ == "__main__":
    main()
