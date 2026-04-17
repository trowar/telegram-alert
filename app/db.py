from __future__ import annotations

from datetime import datetime, timezone
import json
import sqlite3
from typing import Any

from .config import settings
from .security import hash_password, verify_password


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _connect() -> sqlite3.Connection:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(settings.db_path)
    connection.row_factory = sqlite3.Row
    return connection


def init_db() -> None:
    with _connect() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS system_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS robots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                bot_token TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                capture_id TEXT,
                source_ip TEXT NOT NULL,
                msgtype TEXT NOT NULL,
                content TEXT NOT NULL,
                verification_code TEXT,
                raw_payload TEXT NOT NULL,
                telegram_forwarded INTEGER NOT NULL DEFAULT 0,
                telegram_status TEXT NOT NULL DEFAULT '',
                forwarded_robot_count INTEGER NOT NULL DEFAULT 0,
                received_at TEXT NOT NULL
            );
            """
        )

        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(messages)").fetchall()
        }
        if "forwarded_robot_count" not in columns:
            connection.execute(
                "ALTER TABLE messages ADD COLUMN forwarded_robot_count INTEGER NOT NULL DEFAULT 0"
            )

        user = connection.execute("SELECT id FROM users WHERE username = ?", ("admin",)).fetchone()
        if user is None:
            now = _utc_now()
            connection.execute(
                """
                INSERT INTO users (username, password_hash, created_at, updated_at)
                VALUES (?, ?, ?, ?)
                """,
                ("admin", hash_password("admin888"), now, now),
            )

        for key, value in (("telegram_chat_id", settings.telegram_chat_id),):
            if value:
                connection.execute(
                    """
                    INSERT INTO system_settings (key, value, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(key) DO NOTHING
                    """,
                    (key, value, _utc_now()),
                )

        robot_count = connection.execute("SELECT COUNT(*) AS count FROM robots").fetchone()["count"]
        if robot_count == 0 and settings.telegram_bot_token:
            now = _utc_now()
            connection.execute(
                """
                INSERT OR IGNORE INTO robots (bot_token, created_at, updated_at)
                VALUES (?, ?, ?)
                """,
                (settings.telegram_bot_token, now, now),
            )

        legacy_token = connection.execute(
            "SELECT value FROM system_settings WHERE key = ?",
            ("telegram_bot_token",),
        ).fetchone()
        if legacy_token and legacy_token["value"].strip():
            now = _utc_now()
            connection.execute(
                """
                INSERT OR IGNORE INTO robots (bot_token, created_at, updated_at)
                VALUES (?, ?, ?)
                """,
                (legacy_token["value"].strip(), now, now),
            )


def authenticate_user(username: str, password: str) -> dict[str, Any] | None:
    with _connect() as connection:
        row = connection.execute(
            "SELECT id, username, password_hash FROM users WHERE username = ?",
            (username,),
        ).fetchone()

    if row is None or not verify_password(password, row["password_hash"]):
        return None

    return {"id": row["id"], "username": row["username"]}


def get_user_by_id(user_id: int) -> dict[str, Any] | None:
    with _connect() as connection:
        row = connection.execute("SELECT id, username FROM users WHERE id = ?", (user_id,)).fetchone()

    if row is None:
        return None

    return {"id": row["id"], "username": row["username"]}


def update_user_password(user_id: int, new_password: str) -> None:
    with _connect() as connection:
        connection.execute(
            "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
            (hash_password(new_password), _utc_now(), user_id),
        )


def get_runtime_settings() -> dict[str, str]:
    values = {
        "telegram_chat_id": settings.telegram_chat_id,
    }

    with _connect() as connection:
        rows = connection.execute("SELECT key, value FROM system_settings").fetchall()

    for row in rows:
        values[row["key"]] = row["value"]

    return values


def update_runtime_settings(*, telegram_chat_id: str) -> None:
    with _connect() as connection:
        connection.execute(
            """
            INSERT INTO system_settings (key, value, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value = excluded.value,
                updated_at = excluded.updated_at
            """,
            ("telegram_chat_id", telegram_chat_id.strip(), _utc_now()),
        )


def _mask_token(bot_token: str) -> str:
    if len(bot_token) <= 12:
        return bot_token
    return f"{bot_token[:8]}...{bot_token[-6:]}"


def list_robots() -> list[dict[str, Any]]:
    with _connect() as connection:
        rows = connection.execute(
            """
            SELECT id, bot_token, created_at, updated_at
            FROM robots
            ORDER BY id DESC
            """
        ).fetchall()

    items = []
    for row in rows:
        item = dict(row)
        item["masked_bot_token"] = _mask_token(item["bot_token"])
        items.append(item)
    return items


def add_robot(bot_token: str) -> None:
    cleaned = bot_token.strip()
    if not cleaned:
        return

    with _connect() as connection:
        now = _utc_now()
        connection.execute(
            """
            INSERT OR IGNORE INTO robots (bot_token, created_at, updated_at)
            VALUES (?, ?, ?)
            """,
            (cleaned, now, now),
        )


def add_message(
    *,
    capture_id: str | None,
    source_ip: str,
    msgtype: str,
    content: str,
    verification_code: str,
    raw_payload: dict[str, Any],
    telegram_forwarded: bool,
    telegram_status: str,
    forwarded_robot_count: int,
    received_at: str,
) -> None:
    with _connect() as connection:
        connection.execute(
            """
            INSERT INTO messages (
                capture_id,
                source_ip,
                msgtype,
                content,
                verification_code,
                raw_payload,
                telegram_forwarded,
                telegram_status,
                forwarded_robot_count,
                received_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                capture_id,
                source_ip,
                msgtype,
                content,
                verification_code,
                json.dumps(raw_payload, ensure_ascii=False),
                1 if telegram_forwarded else 0,
                telegram_status,
                forwarded_robot_count,
                received_at,
            ),
        )


def list_messages(limit: int = 200) -> list[dict[str, Any]]:
    with _connect() as connection:
        rows = connection.execute(
            """
            SELECT
                id,
                capture_id,
                source_ip,
                msgtype,
                content,
                verification_code,
                telegram_forwarded,
                telegram_status,
                forwarded_robot_count,
                received_at
            FROM messages
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

    return [dict(row) for row in rows]
