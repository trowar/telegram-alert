from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Any
from uuid import uuid4

from .config import settings


_CODE_PATTERN = re.compile(r"\b\d{4,8}\b")
_VERIFY_PATTERN = re.compile(r"验证码\s*([0-9]{4,8})")


def _capture_root() -> Path:
    root = Path(settings.capture_dir)
    root.mkdir(parents=True, exist_ok=True)
    return root


def _record_path(record_id: str) -> Path:
    return _capture_root() / f"{record_id}.json"


def _collect_candidate_codes(value: Any) -> list[str]:
    matches: set[str] = set()

    def visit(item: Any) -> None:
        if item is None:
            return
        if isinstance(item, dict):
            for nested in item.values():
                visit(nested)
            return
        if isinstance(item, list):
            for nested in item:
                visit(nested)
            return

        text = str(item)
        for match in _CODE_PATTERN.findall(text):
            matches.add(match)

    visit(value)
    return sorted(matches)


def save_capture(record: dict[str, Any]) -> str:
    record_id = record["id"]
    path = _record_path(record_id)
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return record_id


def extract_message_text(body_json: Any, body_text: str) -> tuple[str, str]:
    if isinstance(body_json, dict):
        msgtype = str(body_json.get("msgtype") or "text")
        text_block = body_json.get("text")
        if isinstance(text_block, dict):
            content = text_block.get("content")
            if content not in (None, ""):
                return str(content), msgtype

        content = body_json.get("content")
        if content not in (None, ""):
            return str(content), msgtype

        return json.dumps(body_json, ensure_ascii=False), msgtype

    return body_text, "text"


def extract_verification_code(message_text: str) -> str:
    match = _VERIFY_PATTERN.search(message_text)
    if match:
        return match.group(1)
    return ""


def build_capture(
    *,
    method: str,
    path: str,
    query_params: dict[str, Any],
    headers: dict[str, str],
    body_text: str,
    body_json: Any,
    client_ip: str,
    content_type: str,
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    record_id = f"{now.strftime('%Y%m%dT%H%M%S')}-{uuid4().hex[:8]}"
    message_text, _ = extract_message_text(body_json, body_text)
    verification_code = extract_verification_code(message_text)
    candidate_codes = _collect_candidate_codes(body_json if body_json is not None else body_text)
    if verification_code and verification_code not in candidate_codes:
        candidate_codes.insert(0, verification_code)

    return {
        "id": record_id,
        "received_at": now.isoformat(),
        "method": method,
        "path": path,
        "client_ip": client_ip,
        "content_type": content_type,
        "query_params": query_params,
        "headers": headers,
        "body_text": body_text,
        "body_json": body_json,
        "message_text": message_text,
        "verification_code": verification_code,
        "possible_verification_codes": candidate_codes,
    }


def list_captures(limit: int = 20) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []

    for path in sorted(_capture_root().glob("*.json"), reverse=True)[:limit]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue

        items.append(
            {
                "id": data.get("id"),
                "received_at": data.get("received_at"),
                "method": data.get("method"),
                "path": data.get("path"),
                "client_ip": data.get("client_ip"),
                "content_type": data.get("content_type"),
                "possible_verification_codes": data.get("possible_verification_codes", []),
            }
        )

    return items


def read_capture(record_id: str) -> dict[str, Any] | None:
    path = _record_path(record_id)
    if not path.exists():
        return None

    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
