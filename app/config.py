from dataclasses import dataclass
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR / ".config" / "runtime.env", override=True)


@dataclass(frozen=True)
class Settings:
    base_dir: Path
    alert_token: str
    debug_token: str
    capture_dir: str
    telegram_bot_token: str
    telegram_chat_id: str
    data_dir: Path
    db_path: Path
    templates_dir: Path
    static_dir: Path
    session_secret: str

    @classmethod
    def from_env(cls) -> "Settings":
        data_dir = Path(os.getenv("APP_DATA_DIR", BASE_DIR / "data"))
        return cls(
            base_dir=BASE_DIR,
            alert_token=os.getenv("ALERT_TOKEN", "").strip(),
            debug_token=os.getenv("DEBUG_TOKEN", "").strip(),
            capture_dir=os.getenv("CAPTURE_DIR", "captures").strip() or "captures",
            telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
            telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID", "").strip(),
            data_dir=data_dir,
            db_path=data_dir / "app.db",
            templates_dir=BASE_DIR / "templates",
            static_dir=BASE_DIR / "static",
            session_secret=os.getenv("SESSION_SECRET", "aliyun-alert-admin-secret").strip()
            or "aliyun-alert-admin-secret",
        )


settings = Settings.from_env()
