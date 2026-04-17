from dataclasses import dataclass
import os

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    alert_token: str
    debug_token: str
    capture_dir: str

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            alert_token=os.getenv("ALERT_TOKEN", "").strip(),
            debug_token=os.getenv("DEBUG_TOKEN", "").strip(),
            capture_dir=os.getenv("CAPTURE_DIR", "captures").strip() or "captures",
        )


settings = Settings.from_env()
