from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import hmac
import json
import sqlite3
from typing import Any

from .config import settings
from .security import hash_password, verify_password


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _format_display_timestamp(value: str) -> str:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return value
    return parsed.astimezone().strftime("%Y-%m-%d %H:%M:%S")


def _connect() -> sqlite3.Connection:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(settings.db_path)
    connection.row_factory = sqlite3.Row
    return connection


def _parse_chat_ids(raw_value: str) -> list[str]:
    items: list[str] = []
    seen: set[str] = set()

    normalized = raw_value.replace(",", "\n")
    for part in normalized.splitlines():
        chat_id = part.strip()
        if chat_id and chat_id not in seen:
            seen.add(chat_id)
            items.append(chat_id)

    return items


def _mask_token(bot_token: str) -> str:
    if len(bot_token) <= 12:
        return bot_token
    return f"{bot_token[:8]}...{bot_token[-6:]}"


def _slug_candidates(bot_token: str) -> list[str]:
    digest = hmac.new(
        settings.session_secret.encode("utf-8"),
        bot_token.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    lengths = (8, 12, 16, 24, len(digest))
    return [digest[:length] for length in lengths]


def _build_robot_slug(
    connection: sqlite3.Connection,
    bot_token: str,
    current_robot_id: int | None = None,
) -> str:
    for slug in _slug_candidates(bot_token):
        existing = connection.execute(
            "SELECT id, bot_token FROM robots WHERE webhook_slug = ?",
            (slug,),
        ).fetchone()
        if existing is None or existing["id"] == current_robot_id:
            return slug

        if existing["bot_token"] == bot_token:
            return slug

    raise RuntimeError("Unable to derive a unique webhook slug for robot")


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
                webhook_slug TEXT UNIQUE,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS robot_chats (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                robot_id INTEGER NOT NULL,
                chat_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(robot_id, chat_id),
                FOREIGN KEY(robot_id) REFERENCES robots(id) ON DELETE CASCADE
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

        robot_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(robots)").fetchall()
        }
        if "webhook_slug" not in robot_columns:
            connection.execute("ALTER TABLE robots ADD COLUMN webhook_slug TEXT")

        now = _utc_now()
        connection.execute(
            """
            INSERT OR IGNORE INTO users (username, password_hash, created_at, updated_at)
            VALUES (?, ?, ?, ?)
            """,
            ("admin", hash_password("admin888"), now, now),
        )

        robot_count = connection.execute("SELECT COUNT(*) AS count FROM robots").fetchone()["count"]
        if robot_count == 0 and settings.telegram_bot_token:
            now = _utc_now()
            connection.execute(
                """
                INSERT OR IGNORE INTO robots (bot_token, webhook_slug, created_at, updated_at)
                VALUES (?, ?, ?, ?)
                """,
                (
                    settings.telegram_bot_token,
                    _build_robot_slug(connection, settings.telegram_bot_token),
                    now,
                    now,
                ),
            )

        legacy_token = connection.execute(
            "SELECT value FROM system_settings WHERE key = ?",
            ("telegram_bot_token",),
        ).fetchone()
        if legacy_token and legacy_token["value"].strip():
            now = _utc_now()
            cleaned_legacy_token = legacy_token["value"].strip()
            connection.execute(
                """
                INSERT OR IGNORE INTO robots (bot_token, webhook_slug, created_at, updated_at)
                VALUES (?, ?, ?, ?)
                """,
                (
                    cleaned_legacy_token,
                    _build_robot_slug(connection, cleaned_legacy_token),
                    now,
                    now,
                ),
            )

        legacy_chat = connection.execute(
            "SELECT value FROM system_settings WHERE key = ?",
            ("telegram_chat_id",),
        ).fetchone()
        if legacy_chat and legacy_chat["value"].strip():
            chat_ids = _parse_chat_ids(legacy_chat["value"])
            if chat_ids:
                robot_rows = connection.execute("SELECT id FROM robots").fetchall()
                now = _utc_now()
                for robot in robot_rows:
                    existing = connection.execute(
                        "SELECT COUNT(*) AS count FROM robot_chats WHERE robot_id = ?",
                        (robot["id"],),
                    ).fetchone()["count"]
                    if existing == 0:
                        for chat_id in chat_ids:
                            connection.execute(
                                """
                                INSERT OR IGNORE INTO robot_chats (robot_id, chat_id, created_at)
                                VALUES (?, ?, ?)
                                """,
                                (robot["id"], chat_id, now),
                            )

        robot_rows = connection.execute(
            """
            SELECT id, bot_token, webhook_slug
            FROM robots
            ORDER BY id ASC
            """
        ).fetchall()
        for robot in robot_rows:
            if not robot["webhook_slug"]:
                computed_slug = _build_robot_slug(connection, robot["bot_token"], robot["id"])
                connection.execute(
                    "UPDATE robots SET webhook_slug = ?, updated_at = ? WHERE id = ?",
                    (computed_slug, now, robot["id"]),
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
    with _connect() as connection:
        rows = connection.execute("SELECT key, value FROM system_settings").fetchall()

    return {row["key"]: row["value"] for row in rows}


def _robot_from_row(connection: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    chat_rows = connection.execute(
        """
        SELECT chat_id
        FROM robot_chats
        WHERE robot_id = ?
        ORDER BY id ASC
        """,
        (row["id"],),
    ).fetchall()
    chat_ids = [chat_row["chat_id"] for chat_row in chat_rows]

    return {
        "id": row["id"],
        "bot_token": row["bot_token"],
        "masked_bot_token": _mask_token(row["bot_token"]),
        "webhook_slug": row["webhook_slug"],
        "chat_ids": chat_ids,
        "chat_ids_text": "\n".join(chat_ids),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "created_at_display": _format_display_timestamp(row["created_at"]),
        "updated_at_display": _format_display_timestamp(row["updated_at"]),
    }


def list_robots() -> list[dict[str, Any]]:
    with _connect() as connection:
        rows = connection.execute(
            """
            SELECT id, bot_token, webhook_slug, created_at, updated_at
            FROM robots
            ORDER BY id DESC
            """
        ).fetchall()

        return [_robot_from_row(connection, row) for row in rows]


def get_robot(robot_id: int) -> dict[str, Any] | None:
    with _connect() as connection:
        row = connection.execute(
            """
            SELECT id, bot_token, webhook_slug, created_at, updated_at
            FROM robots
            WHERE id = ?
            """,
            (robot_id,),
        ).fetchone()
        if row is None:
            return None
        return _robot_from_row(connection, row)


def get_robot_by_slug(webhook_slug: str) -> dict[str, Any] | None:
    with _connect() as connection:
        row = connection.execute(
            """
            SELECT id, bot_token, webhook_slug, created_at, updated_at
            FROM robots
            WHERE webhook_slug = ?
            """,
            (webhook_slug,),
        ).fetchone()
        if row is None:
            return None
        return _robot_from_row(connection, row)


def add_robot(bot_token: str, chat_ids_text: str) -> None:
    cleaned = bot_token.strip()
    if not cleaned:
        return

    chat_ids = _parse_chat_ids(chat_ids_text)
    with _connect() as connection:
        now = _utc_now()
        cursor = connection.execute(
            """
            INSERT OR IGNORE INTO robots (bot_token, webhook_slug, created_at, updated_at)
            VALUES (?, ?, ?, ?)
            """,
            (cleaned, _build_robot_slug(connection, cleaned), now, now),
        )

        if cursor.lastrowid:
            robot_id = cursor.lastrowid
        else:
            row = connection.execute("SELECT id FROM robots WHERE bot_token = ?", (cleaned,)).fetchone()
            robot_id = row["id"]

        connection.execute("DELETE FROM robot_chats WHERE robot_id = ?", (robot_id,))
        for chat_id in chat_ids:
            connection.execute(
                """
                INSERT OR IGNORE INTO robot_chats (robot_id, chat_id, created_at)
                VALUES (?, ?, ?)
                """,
                (robot_id, chat_id, now),
            )


def update_robot(robot_id: int, bot_token: str, chat_ids_text: str) -> None:
    cleaned = bot_token.strip()
    if not cleaned:
        return

    chat_ids = _parse_chat_ids(chat_ids_text)
    with _connect() as connection:
        now = _utc_now()
        connection.execute(
            """
            UPDATE robots
            SET bot_token = ?, updated_at = ?
            WHERE id = ?
            """,
            (cleaned, now, robot_id),
        )
        connection.execute("DELETE FROM robot_chats WHERE robot_id = ?", (robot_id,))
        for chat_id in chat_ids:
            connection.execute(
                """
                INSERT OR IGNORE INTO robot_chats (robot_id, chat_id, created_at)
                VALUES (?, ?, ?)
                """,
                (robot_id, chat_id, now),
            )


def delete_robot(robot_id: int) -> None:
    with _connect() as connection:
        connection.execute("DELETE FROM robot_chats WHERE robot_id = ?", (robot_id,))
        connection.execute("DELETE FROM robots WHERE id = ?", (robot_id,))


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


def get_message(message_id: int) -> dict[str, Any] | None:
    with _connect() as connection:
        row = connection.execute(
            """
            SELECT
                id,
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
            FROM messages
            WHERE id = ?
            """,
            (message_id,),
        ).fetchone()

    if row is None:
        return None

    item = dict(row)
    try:
        item["raw_payload"] = json.loads(item["raw_payload"])
    except json.JSONDecodeError:
        item["raw_payload"] = {}
    item["received_at_display"] = _format_display_timestamp(item["received_at"])
    return item


def update_message_delivery_result(
    *,
    message_id: int,
    telegram_forwarded: bool,
    telegram_status: str,
    forwarded_robot_count: int,
) -> None:
    with _connect() as connection:
        connection.execute(
            """
            UPDATE messages
            SET
                telegram_forwarded = ?,
                telegram_status = ?,
                forwarded_robot_count = ?
            WHERE id = ?
            """,
            (1 if telegram_forwarded else 0, telegram_status, forwarded_robot_count, message_id),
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

    items = []
    for row in rows:
        item = dict(row)
        item["received_at_display"] = _format_display_timestamp(item["received_at"])
        items.append(item)
    return items
