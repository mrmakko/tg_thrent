from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(db_path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS sessions (
            user_id INTEGER PRIMARY KEY,
            chat_id INTEGER NOT NULL,
            state TEXT NOT NULL,
            data_json TEXT NOT NULL,
            summary_message_id INTEGER,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS applications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            chat_id INTEGER NOT NULL,
            username TEXT,
            status TEXT NOT NULL,
            data_json TEXT NOT NULL,
            forwarded_chat_id TEXT,
            forwarded_message_id INTEGER,
            created_at TEXT NOT NULL
        );
        """
    )
    conn.commit()


def load_session(conn: sqlite3.Connection, user_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM sessions WHERE user_id = ?", (user_id,)).fetchone()
    if not row:
        return None
    return {
        "user_id": row["user_id"],
        "chat_id": row["chat_id"],
        "state": row["state"],
        "data": json.loads(row["data_json"]),
        "summary_message_id": row["summary_message_id"],
        "updated_at": row["updated_at"],
    }


def save_session(
    conn: sqlite3.Connection,
    user_id: int,
    chat_id: int,
    state: str,
    data: dict[str, Any],
    summary_message_id: int | None,
) -> None:
    conn.execute(
        """
        INSERT INTO sessions (user_id, chat_id, state, data_json, summary_message_id, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(user_id) DO UPDATE SET
            chat_id = excluded.chat_id,
            state = excluded.state,
            data_json = excluded.data_json,
            summary_message_id = excluded.summary_message_id,
            updated_at = excluded.updated_at
        """,
        (user_id, chat_id, state, json.dumps(data, ensure_ascii=True), summary_message_id, now_utc()),
    )
    conn.commit()


def clear_session(conn: sqlite3.Connection, user_id: int) -> None:
    conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
    conn.commit()


def add_application(
    conn: sqlite3.Connection,
    user_id: int,
    chat_id: int,
    username: str | None,
    data: dict[str, Any],
    status: str = "submitted",
    forwarded_chat_id: str | None = None,
    forwarded_message_id: int | None = None,
) -> int:
    cur = conn.execute(
        """
        INSERT INTO applications (
            user_id, chat_id, username, status, data_json, forwarded_chat_id, forwarded_message_id, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            chat_id,
            username,
            status,
            json.dumps(data, ensure_ascii=True),
            forwarded_chat_id,
            forwarded_message_id,
            now_utc(),
        ),
    )
    conn.commit()
    return int(cur.lastrowid)
