
import os
from dataclasses import dataclass
from typing import Set

from dotenv import load_dotenv

load_dotenv()


def _csv_ints(value: str | None) -> Set[int]:
    if not value:
        return set()

    result = set()

    for item in value.split(","):
        item = item.strip()
        if item:
            try:
                result.add(int(item))
            except ValueError as exc:
                raise ValueError(
                    f"Invalid integer in ADMIN_USER_IDS: {item}"
                ) from exc

    return result


def _env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)

    if value is None:
        return default

    value = value.strip().lower()

    if value in {"1", "true", "yes", "on"}:
        return True

    if value in {"0", "false", "no", "off"}:
        return False

    raise ValueError(f"Invalid boolean value for {name}: {value}")


def _env_required(name: str, *aliases: str) -> str:
    for key in (name, *aliases):
        value = os.getenv(key, "").strip()
        if value:
            return value

    raise RuntimeError(
        f"Missing required environment variable: {name}"
    )


@dataclass(frozen=True)
class Settings:
    telegram_bot_token: str
    telegram_channel_id: str

    ai_api_key: str
    ai_base_url: str
    ai_model: str

    admin_user_ids: Set[int]
    timezone: str
    database_path: str
    log_level: str
    ayrshare_api_key: str
    research_enabled: bool
    approval_required: bool


def load_settings() -> Settings:
    return Settings(
        telegram_bot_token=_env_required(
            "TELEGRAM_BOT_TOKEN"
        ),

        telegram_channel_id=_env_required(
            "TELEGRAM_CHANNEL_ID"
        ),

        ai_api_key=_env_required(
            "AI_API_KEY",
            "GEMINI_API_KEY",
            "DEEPSEEK_API_KEY",
        ),

        ai_base_url=(
            os.getenv(
                "AI_BASE_URL",
                os.getenv(
                    "GEMINI_BASE_URL",
                    "https://generativelanguage.googleapis.com/v1beta/openai",
                ),
            ).strip().rstrip("/")
        ),

        ai_model=os.getenv(
            "AI_MODEL",
            os.getenv("GEMINI_MODEL", ""),
        ).strip(),

        admin_user_ids=_csv_ints(
            os.getenv("ADMIN_USER_IDS", "")
        ),

        timezone=os.getenv("TIMEZONE", "UTC").strip(),

        database_path=os.getenv(
            "DATABASE_PATH",
            "data/bot.db",
        ).strip(),

        log_level=os.getenv(
            "LOG_LEVEL",
            "INFO",
        ).strip().upper(),

        ayrshare_api_key=os.getenv(
            "AYRSHARE_API_KEY",
            "",
        ).strip(),

        research_enabled=_env_bool(
            "RESEARCH_ENABLED",
            False,
        ),

        approval_required=_env_bool(
            "APPROVAL_REQUIRED",
            False,
        ),
    )
    
