# SQLite.
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from config import DB_PATH, DEFAULT_TZ
from utils import resolve_timezone


def connect():
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    return db


def init_db():
    with closing(connect()) as db, db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                deadline TEXT NOT NULL,
                importance TEXT NOT NULL,
                created_at TEXT NOT NULL,
                done INTEGER NOT NULL DEFAULT 0,
                deadline_notified INTEGER NOT NULL DEFAULT 0
            );

            CREATE INDEX IF NOT EXISTS idx_tasks_chat
            ON tasks(chat_id, done);

            CREATE TABLE IF NOT EXISTS settings (
                chat_id INTEGER PRIMARY KEY,
                tz TEXT NOT NULL
            );
        """)


def add_task(chat_id, user_id, title, deadline_utc, importance):
    with closing(connect()) as db, db:
        cursor = db.execute(
            """INSERT INTO tasks
               (chat_id, user_id, title, deadline, importance, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                chat_id, user_id, title, deadline_utc.isoformat(), importance,
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        return int(cursor.lastrowid)


def get_task(task_id):
    with closing(connect()) as db:
        return db.execute(
            "SELECT * FROM tasks WHERE id = ?", (task_id,)
        ).fetchone()


def list_tasks(chat_id, include_done=False):
    sql = "SELECT * FROM tasks WHERE chat_id = ?"
    if not include_done:
        sql += " AND done = 0"
    sql += " ORDER BY done, deadline LIMIT 20"

    with closing(connect()) as db:
        return list(db.execute(sql, (chat_id,)))


def active_tasks():
    with closing(connect()) as db:
        return list(db.execute("SELECT * FROM tasks WHERE done = 0"))


def mark_done(task_id):
    with closing(connect()) as db, db:
        db.execute("UPDATE tasks SET done = 1 WHERE id = ?", (task_id,))


def mark_deadline_notified(task_id):
    with closing(connect()) as db, db:
        db.execute(
            "UPDATE tasks SET deadline_notified = 1 WHERE id = ?", (task_id,)
        )


def delete_task(task_id):
    with closing(connect()) as db, db:
        db.execute("DELETE FROM tasks WHERE id = ?", (task_id,))


def set_importance(task_id, importance):
    with closing(connect()) as db, db:
        db.execute(
            "UPDATE tasks SET importance = ? WHERE id = ?",
            (importance, task_id),
        )


def get_timezone(chat_id):
    with closing(connect()) as db:
        row = db.execute(
            "SELECT tz FROM settings WHERE chat_id = ?", (chat_id,)
        ).fetchone()

    names = (row["tz"] if row else None, DEFAULT_TZ, "UTC")
    for name in names:
        zone = resolve_timezone(name) if name else None
        if zone:
            return zone
    return ZoneInfo("UTC")


def set_timezone(chat_id, name):
    with closing(connect()) as db, db:
        db.execute(
            """INSERT INTO settings (chat_id, tz) VALUES (?, ?)
               ON CONFLICT(chat_id) DO UPDATE SET tz = excluded.tz""",
            (chat_id, name),
        )
