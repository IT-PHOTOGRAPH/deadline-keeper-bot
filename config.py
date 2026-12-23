from __future__ import annotations

import calendar as pycalendar
import difflib
import html
import logging
import os
import re
from keys import *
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



BOT_TOKEN = (os.getenv("BOT_TOKEN") or api_token).strip()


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
    "личное": "life", "life": "life", "дом": "life", "жизнь": "life",
    "без": "other", "other": "other", "прочее": "other", "нет": "other",
}


REMINDERS = {
    "low": [timedelta(hours=1), timedelta(0)],
    "medium": [timedelta(days=1), timedelta(hours=1), timedelta(0)],
    "high": [timedelta(days=3), timedelta(days=1), timedelta(hours=1),
             timedelta(0), timedelta(hours=-2)],
}


SETTINGS_DEFAULTS = {
    "tz": DEFAULT_TZ, "offsets": "", "buffer_hours": 0,
    "loud": 0, "loud_minutes": 15, "loud_max": 4, "loud_window": 60,
    "quiet_from": -1, "quiet_to": -1,
}


ASK_TITLE, ASK_DEADLINE, ASK_SUBTASK = range(3)


BTN_ADD, BTN_LIST = "➕ Добавить", "📋 Мои задачи"


BTN_TODAY, BTN_CAL = "📅 Сегодня", "🗓 Календарь"


BTN_STATS, BTN_TZ = "📊 Статистика", "🕒 Часовой пояс"


BTN_HELP, BTN_CANCEL = "ℹ️ Помощь", "❌ Отмена"


MAIN_KEYBOARD = ReplyKeyboardMarkup(
    [[BTN_ADD, BTN_LIST], [BTN_TODAY, BTN_CAL], [BTN_STATS, BTN_TZ], [BTN_HELP, BTN_CANCEL]],
    resize_keyboard=True, is_persistent=True,
    input_field_placeholder="Жми кнопку или пиши команду…")


WEEKDAYS_RU = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]


MONTHS_RU = ["", "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
             "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"]


TZ_ALIASES = {
    "екатеринбург": "Asia/Yekaterinburg", "ekaterinburg": "Asia/Yekaterinburg",
    "пермь": "Asia/Yekaterinburg", "уфа": "Asia/Yekaterinburg",
    "челябинск": "Asia/Yekaterinburg", "тюмень": "Asia/Yekaterinburg",
    "москва": "Europe/Moscow", "мск": "Europe/Moscow", "питер": "Europe/Moscow",
    "спб": "Europe/Moscow", "сочи": "Europe/Moscow",
    "калининград": "Europe/Kaliningrad", "самара": "Europe/Samara",
    "новосибирск": "Asia/Novosibirsk", "омск": "Asia/Omsk",
    "красноярск": "Asia/Krasnoyarsk", "иркутск": "Asia/Irkutsk",
    "якутск": "Asia/Yakutsk", "владивосток": "Asia/Vladivostok",
    "хабаровск": "Asia/Vladivostok", "магадан": "Asia/Magadan",
    "сахалин": "Asia/Sakhalin", "камчатка": "Asia/Kamchatka",
    "минск": "Europe/Minsk", "киев": "Europe/Kyiv",
    "алматы": "Asia/Almaty", "астана": "Asia/Almaty",
    "ташкент": "Asia/Tashkent", "тбилиси": "Asia/Tbilisi",
    "ереван": "Asia/Yerevan", "баку": "Asia/Baku",
}


_ALL_TZ = sorted(available_timezones())


_TZ_LOWER = {z.lower(): z for z in _ALL_TZ}


logger = logging.getLogger("deadlines")


HELP = (
    "<b>Меню внизу чата</b> — всё делается кнопками 👇\n"
    "Под каждым экраном: <b>‹ Назад · 🏠 Задачи · ✖️ Закрыть</b>\n\n"
    "<b>Задачи</b>\n"
    "/add — добавить (пошагово)\n"
    "/add Название | 25.12.2026 18:00 | высокий — быстро\n"
    "/list — список + фильтр по группам\n"
    "/group 3 учёба · /imp 3 высокий · /done 3 5 · /del 3 5\n\n"
    "<b>📝 Чек-листы</b>\n"
    "Кнопка «📝» в списке или «📝 Чек-лист» в карточке\n"
    "/sub 3 купить молоко; ещё пункт · /subs 3\n\n"
    "<b>Просмотр по датам</b>\n"
    "/today · /week · /calendar\n\n"
    "<b>Статистика</b>\n"
    "/stats — за 30 дней, /stats 7 — за неделю\n\n"
    "<b>Настройки</b>\n"
    "/buffer 24 — «мой дедлайн» раньше официального\n"
    "/remind 3д 1д 1ч 0 — свои интервалы (/remind сброс)\n"
    "/loud вкл — 🚨 повторы, пока не отметишь выполненной\n"
    "/quiet 23 8 — 🌙 тихие часы (/quiet выкл)\n"
    "/timezone Екатеринбург · /settings · /menu\n\n"
    "<b>👥 Общие дедлайны</b>\n"
    "Добавь бота в чат одногруппников (privacy выключить у @BotFather).\n"
    "Кнопка «🔔 Напоминать мне лично» дублирует напоминания в личку.\n\n"
    "<b>Форматы даты</b>\n"
    "<code>25.12.2026 18:00</code>, <code>25.12 18:00</code>, <code>завтра 9:30</code>,\n"
    "<code>сегодня</code>, <code>через 2ч 30м</code>, <code>через 3д</code>"
)

