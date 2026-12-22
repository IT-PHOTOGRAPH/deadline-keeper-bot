import calendar as pycalendar
from datetime import date, datetime, timedelta, timezone

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from config import CATEGORIES, MONTHS_RU, WEEKDAYS_RU, IMPORTANCE
from database import (
    get_task, get_timezone, list_tasks, active_tasks_for, all_tasks,
)
from keyboards import FILTER_ROWS, task_card, task_keyboard, tasks_view
from utils import cat_of, effective_deadline, plural, progress_bar, status_of


def render_list(chat_id, flag="all"):
    tz = get_timezone(chat_id)
    if flag == "done":
        tasks, title = list_tasks(chat_id, include_done=True), "🗂 <b>Все задачи</b>"
    elif flag in CATEGORIES:
        tasks = list_tasks(chat_id, category=flag)
        title = f"{CATEGORIES[flag][0]} <b>{CATEGORIES[flag][1]}</b> — активные"
    else:
        tasks, title = list_tasks(chat_id), "📋 <b>Активные задачи</b>"
    return tasks_view(tasks, tz, title, FILTER_ROWS)


def today_view(chat_id):
    tz = get_timezone(chat_id)
    now = datetime.now(tz)
    active = active_tasks_for(chat_id)
    tasks = sorted(
        [t for t in active if effective_deadline(t).astimezone(tz).date() == now.date()],
        key=effective_deadline,
    )
    overdue = sorted(
        [t for t in active if effective_deadline(t).astimezone(tz) < now],
        key=effective_deadline,
    )
    text, keyboard = tasks_view(
        tasks, tz, f"📅 <b>Сегодня, {now:%d.%m}</b>",
        empty="На сегодня дедлайнов нет 🎉",
    )
    if overdue:
        lines = [
            f"{cat_of(t)[0]} #{t['id']} {t['title']} — "
            f"{effective_deadline(t).astimezone(tz):%d.%m %H:%M}"
            for t in overdue[:10]
        ]
        text += "\n\n⛔️ <b>Просрочено:</b>\n" + "\n".join(lines)
    return text, keyboard


def week_view(chat_id):
    tz = get_timezone(chat_id)
    today = datetime.now(tz).date()
    tasks = active_tasks_for(chat_id)
    lines = []
    for offset in range(7):
        day = today + timedelta(days=offset)
        items = sorted(
            [t for t in tasks if effective_deadline(t).astimezone(tz).date() == day],
            key=effective_deadline,
        )
        if not items:
            continue
        lines.append(f"\n<b>{day:%d.%m} ({WEEKDAYS_RU[day.weekday()]})</b>")
        for task in items:
            category_emoji = cat_of(task)[0]
            importance_emoji = IMPORTANCE[task["importance"]][0]
            lines.append(
                f"{category_emoji}{importance_emoji} #{task['id']} {task['title']} — "
                f"{effective_deadline(task).astimezone(tz):%H:%M}"
            )
    if not lines:
        return "🎉 На ближайшую неделю дедлайнов нет. Отдыхай!", None
    return "🗓 <b>Ближайшие 7 дней</b>\n" + "\n".join(lines), None


def calendar_view(chat_id, year, month):
    tz = get_timezone(chat_id)
    counts = {}
    for task in active_tasks_for(chat_id):
        day = effective_deadline(task).astimezone(tz).date()
        if (day.year, day.month) == (year, month):
            counts[day.day] = counts.get(day.day, 0) + 1

    previous = date(year, month, 1) - timedelta(days=1)
    following = (date(year, month, 1) + timedelta(days=32)).replace(day=1)
    rows = [
        [InlineKeyboardButton("‹", callback_data=f"view:cal:{previous:%Y-%m}"),
         InlineKeyboardButton(f"{MONTHS_RU[month]} {year}", callback_data="noop"),
         InlineKeyboardButton("›", callback_data=f"view:cal:{following:%Y-%m}")],
        [InlineKeyboardButton(day, callback_data="noop") for day in WEEKDAYS_RU],
    ]
    today = datetime.now(tz).date()
    for week in pycalendar.Calendar(firstweekday=0).monthdatescalendar(year, month):
        row = []
        for day in week:
            if day.month != month:
                row.append(InlineKeyboardButton("·", callback_data="noop"))
                continue
            count = counts.get(day.day, 0)
            label = f"{day.day}•{count}" if count else str(day.day)
            if day == today:
                label = f"[{label}]"
            row.append(InlineKeyboardButton(
                label, callback_data=f"view:day:{day.isoformat()}"
            ))
        rows.append(row)
    rows.append([InlineKeyboardButton(
        "📅 Сегодня", callback_data=f"view:day:{today.isoformat()}"
    )])
    return (
        f"🗓 <b>{MONTHS_RU[month]} {year}</b>\nДень с • — есть задачи. Нажми на день.",
        InlineKeyboardMarkup(rows),
    )


def day_view(chat_id, day):
    tz = get_timezone(chat_id)
    tasks = sorted(
        [t for t in active_tasks_for(chat_id)
         if effective_deadline(t).astimezone(tz).date() == day],
        key=effective_deadline,
    )
    back = [[InlineKeyboardButton("‹ К календарю", callback_data=f"view:cal:{day:%Y-%m}")]]
    return tasks_view(
        tasks, tz, f"📅 <b>{day:%d.%m.%Y} ({WEEKDAYS_RU[day.weekday()]})</b>",
        back, "На этот день задач нет 🎉",
    )


def get_stats(chat_id, days=30):
    tz = get_timezone(chat_id)
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=days)
    rows = all_tasks(chat_id)
    active = [task for task in rows if not task["done"]]
    overdue = [task for task in active if effective_deadline(task) <= now]

    completed, dates = [], set()
    for task in rows:
        if not task["done"] or not task["completed_at"]:
            continue
        try:
            completed_at = datetime.fromisoformat(task["completed_at"])
        except ValueError:
            continue
        dates.add(completed_at.astimezone(tz).date())
        if completed_at >= start:
            completed.append((task, completed_at))

    on_time = [(task, when) for task, when in completed
               if when <= effective_deadline(task)]
    leads = [effective_deadline(task) - when for task, when in on_time]
    by_category = {}
    for task, _ in completed:
        key = task["category"] or "other"
        by_category[key] = by_category.get(key, 0) + 1

    streak = 0
    day = datetime.now(tz).date()
    if day not in dates:
        day -= timedelta(days=1)
    while day in dates:
        streak += 1
        day -= timedelta(days=1)

    total = len(completed)
    return {
        "days": days, "active": len(active), "overdue": len(overdue),
        "done": total, "on_time": len(on_time), "late": total - len(on_time),
        "last_minute": sum(1 for lead in leads if lead < timedelta(hours=1)),
        "avg_lead": sum(leads, timedelta(0)) / len(leads) if leads else None,
        "by_cat": by_category, "streak": streak,
        "percent": round(100 * len(on_time) / total) if total else 0,
    }


def stats_text(stats):
    text = (
        f"📊 <b>Статистика за {stats['days']} "
        f"{plural(stats['days'], 'день', 'дня', 'дней')}</b>\n\n"
        f"✅ Выполнено: <b>{stats['done']}</b> "
        f"(вовремя {stats['on_time']} · с опозданием {stats['late']})\n"
        f"🎯 Вовремя: <b>{stats['percent']}%</b> "
        f"{progress_bar(stats['percent'], 100)}\n"
    )
    if stats["avg_lead"] is not None:
        from utils import humanize
        text += f"⏱️ Средний запас: {humanize(stats['avg_lead'])}\n"
    text += (
        f"🔥 В последний момент (<1 часа): {stats['last_minute']}\n"
        f"📌 Активных сейчас: {stats['active']}, из них просрочено {stats['overdue']}\n"
        f"🏆 Серия: {stats['streak']} "
        f"{plural(stats['streak'], 'день', 'дня', 'дней')} подряд"
    )
    if stats["by_cat"]:
        text += "\n\n<b>Выполнено по группам:</b>"
        for key, count in sorted(stats["by_cat"].items(), key=lambda item: -item[1]):
            emoji, name = CATEGORIES.get(key, CATEGORIES["other"])
            text += f"\n{emoji} {name} — {count}"
    if not stats["done"]:
        text += "\n\nОтметь пару задач выполненными — и тут появится твоя статистика 💪"
    return text


def stats_keyboard():
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("7 дней", callback_data="view:stats:7"),
        InlineKeyboardButton("30 дней", callback_data="view:stats:30"),
        InlineKeyboardButton("90 дней", callback_data="view:stats:90"),
    ]])


def render_route(chat_id, route):
    try:
        parts = route.split(":")
        kind = parts[0]
        tz = get_timezone(chat_id)
        if kind == "task" and len(parts) > 1:
            task = get_task(int(parts[1]))
            if task is None or task["chat_id"] != chat_id:
                return "🤷 Задача не найдена или удалена.", None
            return task_card(task, tz), task_keyboard(task["id"])
        if kind == "cal" and len(parts) > 1:
            year, month = map(int, parts[1].split("-"))
            if not 1 <= month <= 12:
                raise ValueError("month")
            return calendar_view(chat_id, year, month)
        if kind == "day" and len(parts) > 1:
            return day_view(chat_id, date.fromisoformat(parts[1]))
        if kind == "today":
            return today_view(chat_id)
        if kind == "week":
            return week_view(chat_id)
        if kind == "stats":
            days = max(1, min(365, int(parts[1]))) if len(parts) > 1 else 30
            return stats_text(get_stats(chat_id, days)), stats_keyboard()
        return render_list(chat_id, parts[1] if len(parts) > 1 else "all")
    except Exception:
        from config import logger
        logger.exception("Не удалось собрать экран %s", route)
        return render_list(chat_id)
