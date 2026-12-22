import html
from datetime import datetime
from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from config import IMPORTANCE, CATEGORIES, WEEKDAYS_RU, MAIN_KEYBOARD
from database import get_settings, list_tasks
from utils import cat_of, effective_deadline, status_of, tz_label, offsets_for, reminders_description


def task_keyboard(task_id):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🟢 Низкий", callback_data=f"imp:{task_id}:low"),
         InlineKeyboardButton("🟡 Средний", callback_data=f"imp:{task_id}:medium"),
         InlineKeyboardButton("🔴 Высокий", callback_data=f"imp:{task_id}:high")],
        [InlineKeyboardButton("🎓 Учёба", callback_data=f"cat:{task_id}:study"),
         InlineKeyboardButton("💼 Работа", callback_data=f"cat:{task_id}:work"),
         InlineKeyboardButton("🏠 Личное", callback_data=f"cat:{task_id}:life")],
        [InlineKeyboardButton("🎯 −3ч", callback_data=f"buf:{task_id}:3"),
         InlineKeyboardButton("−1 день", callback_data=f"buf:{task_id}:24"),
         InlineKeyboardButton("−2 дня", callback_data=f"buf:{task_id}:48"),
         InlineKeyboardButton("↩️ как офиц.", callback_data=f"buf:{task_id}:0")],
        [InlineKeyboardButton("✅ Выполнено", callback_data=f"done:{task_id}"),
         InlineKeyboardButton("📋 К списку", callback_data="view:list")],
    ])


FILTER_ROWS = [
    [InlineKeyboardButton("🎓 Учёба", callback_data="view:list:study"),
     InlineKeyboardButton("💼 Работа", callback_data="view:list:work"),
     InlineKeyboardButton("🏠 Личное", callback_data="view:list:life")],
    [InlineKeyboardButton("📌 Без группы", callback_data="view:list:other"),
     InlineKeyboardButton("🗂 Выполненные", callback_data="view:list:done"),
     InlineKeyboardButton("📋 Все", callback_data="view:list:all")],
]


def tasks_view(tasks, tz, title, extra_rows=None, empty="🎉 Здесь пусто. Добавить — /add"):
    if not tasks:
        return title + "\n\n" + empty, (
            InlineKeyboardMarkup(extra_rows) if extra_rows else None
        )
    lines = []
    buttons = [list(row) for row in (extra_rows or [])]
    for index, task in enumerate(tasks, 1):
        importance_emoji = IMPORTANCE[task["importance"]][0]
        category_emoji = cat_of(task)[0]
        deadline = effective_deadline(task).astimezone(tz)
        lines.append(
            f"{index}. {category_emoji}{importance_emoji} <b>#{task['id']}</b> "
            f"{html.escape(task['title'])}\n"
            f"     {status_of(task, tz).lower()} · {deadline:%d.%m %H:%M}"
        )
        if not task["done"]:
            buttons.append([
                InlineKeyboardButton(f"✅ #{task['id']}", callback_data=f"done:{task['id']}"),
                InlineKeyboardButton(f"🗂 #{task['id']}", callback_data=f"view:task:{task['id']}"),
                InlineKeyboardButton(f"🗑 #{task['id']}", callback_data=f"del:{task['id']}"),
            ])
    return title + "\n\n" + "\n\n".join(lines), InlineKeyboardMarkup(buttons)


def task_card(task, tz):
    emoji, label = IMPORTANCE[task["importance"]]
    category_emoji, category_name = cat_of(task)
    official = datetime.fromisoformat(task["deadline"]).astimezone(tz)
    mine = effective_deadline(task).astimezone(tz)
    text = (
        f"{emoji} <b>#{task['id']} {html.escape(task['title'])}</b>\n"
        f"{category_emoji} {category_name} · важность: {label}\n"
        f"📅 Дедлайн: {official:%d.%m.%Y %H:%M} ({tz_label(tz)})"
    )
    if task["buffer_hours"]:
        text += (
            f"\n🎯 Мой дедлайн: <b>{mine:%d.%m.%Y %H:%M}</b>"
            f" (на {task['buffer_hours']} ч раньше)"
        )
    text += "\n" + status_of(task, tz)
    if not task["done"]:
        text += "\n\n🔔 Напомню: " + reminders_description(
            offsets_for(task["chat_id"], task["importance"])
        )
    return text
