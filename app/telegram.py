from __future__ import annotations

import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def send_telegram_message(*, bot_token: str, chat_id: str, text: str) -> tuple[bool, str]:
    if not bot_token or not chat_id:
        return False, "Telegram settings are incomplete"

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
    }

    request = Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urlopen(request, timeout=20) as response:
            body = response.read().decode("utf-8", "replace")
    except HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except URLError as exc:
        return False, f"Network error: {exc.reason}"

    try:
        parsed = json.loads(body)
    except json.JSONDecodeError:
        return False, "Telegram returned invalid JSON"

    if parsed.get("ok"):
        message_id = parsed.get("result", {}).get("message_id", "")
        return True, f"message_id={message_id}"

    description = parsed.get("description", "Telegram rejected the message")
    return False, description
