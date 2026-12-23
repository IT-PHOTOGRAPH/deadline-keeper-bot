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

"""Клавиатуры и безопасная работа с callback-сообщениями."""
from config import *

def btn_filter(label: str):
    return filters.Regex(f"^{re.escape(label)}$")


def kb_for(update: Update):
    """Нижнее меню — только в личке: в группе оно мешает всем участникам."""
    return MAIN_KEYBOARD if update.effective_chat.type == "private" else None


async def safe_answer(query, text=None, show_alert=False) -> None:
    try:
        await query.answer(text=text, show_alert=show_alert)
    except BadRequest:
        pass


async def safe_edit(query, text, reply_markup=None) -> None:
    try:
        await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=reply_markup)
    except BadRequest as e:
        logger.debug("Не удалось обновить сообщение: %s", e)

