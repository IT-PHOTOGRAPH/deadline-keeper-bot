import logging
import os
import re
from keys import *
from datetime import timedelta
from zoneinfo import available_timezones
from telegram import ReplyKeyboardMarkup
from telegram.ext import filters

BOT_TOKEN = os.getenv("BOT_TOKEN", api_token).strip()
DB_PATH = os.getenv("DB_PATH", "deadlines.db")
DEFAULT_TZ = os.getenv("DEFAULT_TZ", "Asia/Yekaterinburg")

IMPORTANCE = {
    "low": ("🟢", "Низкий"),
    "medium": ("🟡", "Средний"),
    "high": ("🔴", "Высокий"),
}
CATEGORIES = {
    "study": ("🎓", "Учёба"),
    "work": ("💼", "Работа"),
    "life": ("🏠", "Личное"),
    "other": ("📌", "Без группы"),
}
CATEGORY_ALIASES = {
    "учеба": "study", "study": "study", "вуз": "study", "школа": "study",
    "работа": "work", "work": "work",
    "личное": "life", "life": "life", "дом": "life",
    "без": "other", "other": "other", "прочее": "other",
}
REMINDERS = {
    "low": [timedelta(hours=1), timedelta(0)],
    "medium": [timedelta(days=1), timedelta(hours=1), timedelta(0)],
    "high": [timedelta(days=3), timedelta(days=1), timedelta(hours=1),
             timedelta(0), timedelta(hours=-2)],
}
SETTINGS_DEFAULTS = {"tz": DEFAULT_TZ, "offsets": "", "buffer_hours": 0}

ASK_TITLE, ASK_DEADLINE = range(2)

BTN_ADD, BTN_LIST = "➕ Добавить", "📋 Мои задачи"
BTN_TODAY, BTN_CAL = "📅 Сегодня", "🗓 Календарь"
BTN_STATS, BTN_TZ = "📊 Статистика", "🕒 Часовой пояс"
BTN_HELP, BTN_CANCEL = "ℹ️ Помощь", "❌ Отмена"

MAIN_KEYBOARD = ReplyKeyboardMarkup(
    [[BTN_ADD, BTN_LIST], [BTN_TODAY, BTN_CAL], [BTN_STATS, BTN_TZ],
     [BTN_HELP, BTN_CANCEL]],
    resize_keyboard=True,
    is_persistent=True,
    input_field_placeholder="Жми кнопку или пиши команду…",
)

WEEKDAYS_RU = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
MONTHS_RU = ["", "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
             "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"]
TZ_ALIASES = {
    "екатеринбург": "Asia/Yekaterinburg", "москва": "Europe/Moscow",
    "мск": "Europe/Moscow", "питер": "Europe/Moscow", "спб": "Europe/Moscow",
    "новосибирск": "Asia/Novosibirsk", "омск": "Asia/Omsk",
    "красноярск": "Asia/Krasnoyarsk", "иркутск": "Asia/Irkutsk",
    "владивосток": "Asia/Vladivostok", "калининград": "Europe/Kaliningrad",
    "самара": "Europe/Samara", "минск": "Europe/Minsk", "алматы": "Asia/Almaty",
}
_TZ_LOWER = {z.lower(): z for z in sorted(available_timezones())}

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(message)s",
    level=logging.INFO,
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("apscheduler").setLevel(logging.WARNING)
logger = logging.getLogger("deadlines")


def btn_filter(label: str):
    return filters.Regex(f"^{re.escape(label)}$")
