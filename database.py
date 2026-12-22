import logging
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

from config import DB_PATH, DEFAULT_TZ, SETTINGS_DEFAULTS
from utils import effective_deadline

logger = logging.getLogger("deadlines")


def _conn():
    conn = sqlite3.connect(DB_PATH, timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _migrate(conn, table, columns):
    existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
    for name, ddl in columns.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")
            logger.info("Миграция: добавлено %s.%s", table, name)


def init_db():
    with closing(_conn()) as conn, conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                deadline TEXT NOT NULL,
                importance TEXT NOT NULL,
                created_at TEXT NOT NULL,
                done INTEGER NOT NULL DEFAULT 0,
                deadline_notified INTEGER NOT NULL DEFAULT 0,
                category TEXT NOT NULL DEFAULT 'other',
                completed_at TEXT,
                buffer_hours INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_tasks_chat ON tasks(chat_id, done);
            CREATE TABLE IF NOT EXISTS settings (
                chat_id INTEGER PRIMARY KEY,
                tz TEXT NOT NULL,
                offsets TEXT NOT NULL DEFAULT '',
                buffer_hours INTEGER NOT NULL DEFAULT 0
            );
        """)
        _migrate(conn, "tasks", {
            "category": "TEXT NOT NULL DEFAULT 'other'",
            "completed_at": "TEXT",
            "buffer_hours": "INTEGER NOT NULL DEFAULT 0",
            "deadline_notified": "INTEGER NOT NULL DEFAULT 0",
        })
        _migrate(conn, "settings", {
            "offsets": "TEXT NOT NULL DEFAULT ''",
            "buffer_hours": "INTEGER NOT NULL DEFAULT 0",
        })


def add_task(chat_id, user_id, title, deadline_utc, importance,
             category="other", buffer_hours=0):
    with closing(_conn()) as conn, conn:
        cur = conn.execute(
            """INSERT INTO tasks
            (chat_id,user_id,title,deadline,importance,created_at,category,buffer_hours)
            VALUES (?,?,?,?,?,?,?,?)""",
            (chat_id, user_id, title, deadline_utc.isoformat(), importance,
             datetime.now(timezone.utc).isoformat(), category, buffer_hours),
        )
        return cur.lastrowid


def get_task(task_id):
    with closing(_conn()) as conn:
        return conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()


def all_tasks(chat_id):
    with closing(_conn()) as conn:
        return list(conn.execute("SELECT * FROM tasks WHERE chat_id=?", (chat_id,)))


def active_tasks_for(chat_id):
    with closing(_conn()) as conn:
        return list(conn.execute(
            "SELECT * FROM tasks WHERE chat_id=? AND done=0", (chat_id,)
        ))


def active_tasks():
    with closing(_conn()) as conn:
        return list(conn.execute("SELECT * FROM tasks WHERE done=0"))


def list_tasks(chat_id, category=None, include_done=False):
    sql, params = "SELECT * FROM tasks WHERE chat_id=?", [chat_id]
    if not include_done:
        sql += " AND done=0"
    if category:
        sql += " AND category=?"
        params.append(category)
    with closing(_conn()) as conn:
        rows = list(conn.execute(sql, params))
    rows.sort(key=lambda task: (task["done"], effective_deadline(task)))
    return rows[:20]


def mark_done(task_id):
    with closing(_conn()) as conn, conn:
        conn.execute(
            "UPDATE tasks SET done=1, completed_at=? WHERE id=?",
            (datetime.now(timezone.utc).isoformat(), task_id),
        )


def mark_deadline_notified(task_id):
    with closing(_conn()) as conn, conn:
        conn.execute("UPDATE tasks SET deadline_notified=1 WHERE id=?", (task_id,))


def delete_task(task_id):
    with closing(_conn()) as conn, conn:
        conn.execute("DELETE FROM tasks WHERE id=?", (task_id,))


def set_importance(task_id, importance):
    with closing(_conn()) as conn, conn:
        conn.execute("UPDATE tasks SET importance=? WHERE id=?", (importance, task_id))


def set_category(task_id, category):
    with closing(_conn()) as conn, conn:
        conn.execute("UPDATE tasks SET category=? WHERE id=?", (category, task_id))


def set_buffer(task_id, hours):
    with closing(_conn()) as conn, conn:
        conn.execute("UPDATE tasks SET buffer_hours=? WHERE id=?", (hours, task_id))


def get_settings(chat_id):
    with closing(_conn()) as conn:
        row = conn.execute("SELECT * FROM settings WHERE chat_id=?", (chat_id,)).fetchone()
    settings = dict(SETTINGS_DEFAULTS)
    if row:
        for key in settings:
            if key in row.keys() and row[key] is not None:
                settings[key] = row[key]
    return settings


def save_settings(chat_id, **kwargs):
    settings = get_settings(chat_id)
    settings.update({key: value for key, value in kwargs.items()
                     if key in SETTINGS_DEFAULTS})
    with closing(_conn()) as conn, conn:
        conn.execute("""
            INSERT INTO settings(chat_id,tz,offsets,buffer_hours) VALUES(?,?,?,?)
            ON CONFLICT(chat_id) DO UPDATE SET
                tz=excluded.tz, offsets=excluded.offsets,
                buffer_hours=excluded.buffer_hours
        """, (chat_id, settings["tz"], settings["offsets"],
              settings["buffer_hours"]))


def get_timezone(chat_id):
    from utils import resolve_timezone
    for name in (get_settings(chat_id)["tz"], DEFAULT_TZ, "UTC"):
        tz = resolve_timezone(name)
        if tz is not None:
            return tz
    from zoneinfo import ZoneInfo
    return ZoneInfo("UTC")


def set_timezone(chat_id, name):
    save_settings(chat_id, tz=name)
