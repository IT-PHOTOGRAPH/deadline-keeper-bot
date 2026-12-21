# Клавиатуры и отрисовка списка задач
import html
from datetime import datetime

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from config import IMPORTANCE
from database import list_tasks, get_timezone
from utils import status_of


def importance_keyboard(task_id):
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("🟢 Низкий", callback_data=f"imp:{task_id}:low"),
        InlineKeyboardButton("🟡 Средний", callback_data=f"imp:{task_id}:medium"),
        InlineKeyboardButton("🔴 Высокий", callback_data=f"imp:{task_id}:high"),
    ]])


def render_list(chat_id, include_done=False):
    tasks = list_tasks(chat_id, include_done)

    if not tasks:
        return "🎉 Активных задач нет. Добавить — /add", None

    tz = get_timezone(chat_id)
    lines = []
    buttons = []

    for index, task in enumerate(tasks, 1):
        emoji, _ = IMPORTANCE[task["importance"]]
        deadline = datetime.fromisoformat(task["deadline"]).astimezone(tz)

        lines.append(
            f"{index}. {emoji} <b>#{task['id']}</b> "
            f"{html.escape(task['title'])}\n"
            f"     {status_of(task, tz).lower()} · {deadline:%d.%m %H:%M}"
        )

        if not task["done"]:
            buttons.append([
                InlineKeyboardButton(
                    f"✅ #{task['id']}", callback_data=f"done:{task['id']}"
                ),
                InlineKeyboardButton(
                    f"🗑 #{task['id']}", callback_data=f"del:{task['id']}"
                ),
            ])

    title = "🗂 <b>Все задачи</b>" if include_done else "📋 <b>Активные задачи</b>"
    keyboard = InlineKeyboardMarkup(buttons) if buttons else None
    return title + "\n\n" + "\n\n".join(lines), keyboard
