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

"""SQLite: подключение, миграции и операции с задачами."""
from config import *
from utils import effective_deadline

def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _migrate(c, table: str, columns: dict) -> None:
    existing = {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}
    for name, ddl in columns.items():
        if name not in existing:
            c.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")
            logger.info("Миграция: %s.%s добавлена", table, name)


def init_db() -> None:
    with closing(_conn()) as c, c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id           INTEGER NOT NULL,
                user_id           INTEGER NOT NULL,
                title             TEXT    NOT NULL,
                deadline          TEXT    NOT NULL,
                importance        TEXT    NOT NULL,
                created_at        TEXT    NOT NULL,
                done              INTEGER NOT NULL DEFAULT 0,
                deadline_notified INTEGER NOT NULL DEFAULT 0,
                category          TEXT    NOT NULL DEFAULT 'other',
                completed_at      TEXT,
                buffer_hours      INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_tasks_chat ON tasks(chat_id, done);
            CREATE TABLE IF NOT EXISTS settings (
                chat_id      INTEGER PRIMARY KEY,
                tz           TEXT NOT NULL,
                offsets      TEXT NOT NULL DEFAULT '',
                buffer_hours INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS watchers (
                task_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                PRIMARY KEY (task_id, user_id)
            );
            CREATE TABLE IF NOT EXISTS subtasks (
                id       INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id  INTEGER NOT NULL,
                title    TEXT    NOT NULL,
                done     INTEGER NOT NULL DEFAULT 0,
                position INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_subtasks_task ON subtasks(task_id);
            """
        )
        _migrate(c, "tasks", {
            "category": "TEXT NOT NULL DEFAULT 'other'",
            "completed_at": "TEXT",
            "buffer_hours": "INTEGER NOT NULL DEFAULT 0",
        })
        _migrate(c, "settings", {
            "offsets": "TEXT NOT NULL DEFAULT ''",
            "buffer_hours": "INTEGER NOT NULL DEFAULT 0",
            "loud": "INTEGER NOT NULL DEFAULT 0",
            "loud_minutes": "INTEGER NOT NULL DEFAULT 15",
            "loud_max": "INTEGER NOT NULL DEFAULT 4",
            "loud_window": "INTEGER NOT NULL DEFAULT 60",
            "quiet_from": "INTEGER NOT NULL DEFAULT -1",
            "quiet_to": "INTEGER NOT NULL DEFAULT -1",
        })


def add_task(chat_id: int, user_id: int, title: str, deadline_utc: datetime,
             importance: str, category: str = "other", buffer_hours: int = 0) -> int:
    with closing(_conn()) as c, c:
        cur = c.execute(
            "INSERT INTO tasks (chat_id, user_id, title, deadline, importance, created_at,"
            " category, buffer_hours) VALUES (?,?,?,?,?,?,?,?)",
            (chat_id, user_id, title, deadline_utc.isoformat(), importance,
             datetime.now(timezone.utc).isoformat(), category, buffer_hours))
        return int(cur.lastrowid)


def get_task(task_id: int) -> sqlite3.Row | None:
    with closing(_conn()) as c:
        return c.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()


def all_tasks(chat_id: int) -> list[sqlite3.Row]:
    with closing(_conn()) as c:
        return list(c.execute("SELECT * FROM tasks WHERE chat_id=?", (chat_id,)))


def active_tasks_for(chat_id: int) -> list[sqlite3.Row]:
    with closing(_conn()) as c:
        return list(c.execute("SELECT * FROM tasks WHERE chat_id=? AND done=0", (chat_id,)))


def active_tasks() -> list[sqlite3.Row]:
    with closing(_conn()) as c:
        return list(c.execute("SELECT * FROM tasks WHERE done=0"))


def list_tasks(chat_id: int, category=None, include_done=False) -> list[sqlite3.Row]:
    sql, params = "SELECT * FROM tasks WHERE chat_id=?", [chat_id]
    if not include_done:
        sql += " AND done=0"
    if category:
        sql += " AND category=?"
        params.append(category)
    with closing(_conn()) as c:
        rows = list(c.execute(sql, params))
    rows.sort(key=lambda t: (t["done"], effective_deadline(t)))
    return rows[:20]


def mark_done(task_id: int) -> None:
    with closing(_conn()) as c, c:
        c.execute("UPDATE tasks SET done=1, completed_at=? WHERE id=?",
                  (datetime.now(timezone.utc).isoformat(), task_id))


def mark_deadline_notified(task_id: int) -> None:
    with closing(_conn()) as c, c:
        c.execute("UPDATE tasks SET deadline_notified=1 WHERE id=?", (task_id,))


def delete_task(task_id: int) -> None:
    with closing(_conn()) as c, c:
        c.execute("DELETE FROM tasks WHERE id=?", (task_id,))
        c.execute("DELETE FROM watchers WHERE task_id=?", (task_id,))
        c.execute("DELETE FROM subtasks WHERE task_id=?", (task_id,))


def set_importance(task_id: int, importance: str) -> None:
    with closing(_conn()) as c, c:
        c.execute("UPDATE tasks SET importance=? WHERE id=?", (importance, task_id))


def set_category(task_id: int, category: str) -> None:
    with closing(_conn()) as c, c:
        c.execute("UPDATE tasks SET category=? WHERE id=?", (category, task_id))


def set_buffer(task_id: int, hours: int) -> None:
    with closing(_conn()) as c, c:
        c.execute("UPDATE tasks SET buffer_hours=? WHERE id=?", (hours, task_id))


def add_watcher(task_id: int, user_id: int) -> None:
    with closing(_conn()) as c, c:
        c.execute("INSERT OR IGNORE INTO watchers (task_id, user_id) VALUES (?,?)",
                  (task_id, user_id))


def remove_watcher(task_id: int, user_id: int) -> None:
    with closing(_conn()) as c, c:
        c.execute("DELETE FROM watchers WHERE task_id=? AND user_id=?", (task_id, user_id))


def watchers_of(task_id: int) -> list[int]:
    with closing(_conn()) as c:
        return [r["user_id"] for r in
                c.execute("SELECT user_id FROM watchers WHERE task_id=?", (task_id,))]


def add_subtask(task_id: int, title: str) -> int:
    with closing(_conn()) as c, c:
        pos = c.execute("SELECT COALESCE(MAX(position), 0) + 1 AS p FROM subtasks WHERE task_id=?",
                        (task_id,)).fetchone()["p"]
        cur = c.execute("INSERT INTO subtasks (task_id, title, position) VALUES (?,?,?)",
                        (task_id, title, pos))
        return int(cur.lastrowid)


def subtasks_of(task_id: int) -> list[sqlite3.Row]:
    with closing(_conn()) as c:
        return list(c.execute("SELECT * FROM subtasks WHERE task_id=? ORDER BY position, id",
                              (task_id,)))


def get_subtask(sub_id: int) -> sqlite3.Row | None:
    with closing(_conn()) as c:
        return c.execute("SELECT * FROM subtasks WHERE id=?", (sub_id,)).fetchone()


def toggle_subtask(sub_id: int) -> None:
    with closing(_conn()) as c, c:
        c.execute("UPDATE subtasks SET done = 1 - done WHERE id=?", (sub_id,))


def delete_subtask(sub_id: int) -> None:
    with closing(_conn()) as c, c:
        c.execute("DELETE FROM subtasks WHERE id=?", (sub_id,))


def subtask_progress(task_id: int) -> tuple:
    with closing(_conn()) as c:
        row = c.execute("SELECT COUNT(*) AS total, COALESCE(SUM(done),0) AS done"
                        " FROM subtasks WHERE task_id=?", (task_id,)).fetchone()
    return int(row["done"]), int(row["total"])


def get_settings(chat_id: int) -> dict:
    with closing(_conn()) as c:
        row = c.execute("SELECT * FROM settings WHERE chat_id=?", (chat_id,)).fetchone()
    s = dict(SETTINGS_DEFAULTS)
    if row:
        keys = row.keys()
        for key in s:
            if key in keys and row[key] is not None:
                s[key] = row[key]
    return s


def save_settings(chat_id: int, **kwargs) -> None:
    s = get_settings(chat_id)
    s.update({k: v for k, v in kwargs.items() if k in SETTINGS_DEFAULTS})
    with closing(_conn()) as c, c:
        c.execute(
            "INSERT INTO settings (chat_id, tz, offsets, buffer_hours, loud, loud_minutes,"
            " loud_max, loud_window, quiet_from, quiet_to) VALUES (?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(chat_id) DO UPDATE SET tz=excluded.tz, offsets=excluded.offsets,"
            " buffer_hours=excluded.buffer_hours, loud=excluded.loud,"
            " loud_minutes=excluded.loud_minutes, loud_max=excluded.loud_max,"
            " loud_window=excluded.loud_window, quiet_from=excluded.quiet_from,"
            " quiet_to=excluded.quiet_to",
            (chat_id, s["tz"], s["offsets"], s["buffer_hours"], s["loud"], s["loud_minutes"],
             s["loud_max"], s["loud_window"], s["quiet_from"], s["quiet_to"]))


def get_timezone(chat_id: int) -> ZoneInfo:
    for name in (get_settings(chat_id)["tz"], DEFAULT_TZ, "UTC"):
        tz = resolve_timezone(name)
        if tz is not None:
            return tz
    return ZoneInfo("UTC")


def set_timezone(chat_id: int, name: str) -> None:
    save_settings(chat_id, tz=name)


def can_touch(task, update: Update) -> bool:
    """Задачу может менять её чат или личный подписчик общего дедлайна."""
    return (task["chat_id"] == update.effective_chat.id
            or update.effective_user.id in watchers_of(task["id"]))

