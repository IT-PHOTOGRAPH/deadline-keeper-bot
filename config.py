# Настройки бота.
import logging
from keys import *
import os
from datetime import timedelta
from zoneinfo import available_timezones

BOT_TOKEN = (os.getenv("BOT_TOKEN") or api_token).strip()
DB_PATH = os.getenv("DB_PATH", "deadlines.db")
DEFAULT_TZ = os.getenv("DEFAULT_TZ", "Asia/Yekaterinburg")

IMPORTANCE = {
    "low": ("🟢", "Низкий"),
    "medium": ("🟡", "Средний"),
    "high": ("🔴", "Высокий"),
}

REMINDERS = {
    "low": [timedelta(hours=1), timedelta(0)],
    "medium": [timedelta(days=1), timedelta(hours=1), timedelta(0)],
    "high": [
        timedelta(days=3), timedelta(days=1), timedelta(hours=1),
        timedelta(0), timedelta(hours=-2),
    ],
}

ASK_TITLE, ASK_DEADLINE = range(2)

TZ_ALIASES = {
    "екатеринбург": "Asia/Yekaterinburg",
    "москва": "Europe/Moscow",
    "мск": "Europe/Moscow",
    "новосибирск": "Asia/Novosibirsk",
    "омск": "Asia/Omsk",
    "красноярск": "Asia/Krasnoyarsk",
    "иркутск": "Asia/Irkutsk",
    "владивосток": "Asia/Vladivostok",
    "калининград": "Europe/Kaliningrad",
    "самара": "Europe/Samara",
    "минск": "Europe/Minsk",
    "алматы": "Asia/Almaty",
}
TZ_LOWER = {zone.lower(): zone for zone in sorted(available_timezones())}

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(message)s",
    level=logging.INFO,
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("apscheduler").setLevel(logging.WARNING)
logger = logging.getLogger("deadlines")
