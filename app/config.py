from dataclasses import dataclass
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR / ".config" / "runtime.env", override=True)


@dataclass(frozen=True)
class Settings:
    alert_token: str
    debug_token: str
    capture_dir: str
    telegram_bot_token: str
    telegram_chat_id: str

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            alert_token=os.getenv("ALERT_TOKEN", "").strip(),
            debug_token=os.getenv("DEBUG_TOKEN", "").strip(),
            capture_dir=os.getenv("CAPTURE_DIR", "captures").strip() or "captures",
            telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
            telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID", "").strip(),
        )


settings = Settings.from_env()
