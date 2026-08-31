"""
Configuration. All values come from environment variables / .env -- nothing
is hardcoded. Never log the raw values of api_hash, bot_token, or the
session file's contents.
"""
from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    bot_token: str = Field(default="", alias="BOT_TOKEN")

    database_url: str = Field(
        default="sqlite+aiosqlite:///./audit.db", alias="DATABASE_URL"
    )

    timezone: str = Field(default="Asia/Tashkent", alias="TIMEZONE")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    admin_telegram_ids: str = Field(default="", alias="ADMIN_TELEGRAM_IDS")
    admin_telegram_id: str = Field(default="", alias="ADMIN_TELEGRAM_ID")
    tutorial_url: str = Field(default="https://core.telegram.org/bots/features#business-bots", alias="TUTORIAL_URL")
    plan_name: str = Field(default="PRO", alias="PLAN_NAME")
    plan_price: int = Field(default=100000, alias="PLAN_PRICE")
    plan_currency: str = Field(default="UZS", alias="PLAN_CURRENCY")
    plan_days: int = Field(default=30, alias="PLAN_DAYS")
    payment_instructions: str = Field(
        default="To'lov rekvizitlarini ADMIN_TELEGRAM_IDS orqali belgilang.",
        alias="PAYMENT_INSTRUCTIONS",
    )

    @property
    def admin_ids(self) -> set[int]:
        result: set[int] = set()
        raw_values = [self.admin_telegram_ids, self.admin_telegram_id]
        # If a shell environment accidentally contains ADMIN_TELEGRAM_IDS=
        # while .env contains the real value, pydantic gives the shell value
        # precedence. Fall back to the local .env file rather than silently
        # disabling the admin panel.
        if not self.admin_telegram_ids.strip():
            try:
                from pathlib import Path
                env_path = Path(".env")
                if env_path.exists():
                    for line in env_path.read_text(encoding="utf-8").splitlines():
                        if line.strip().startswith("ADMIN_TELEGRAM_IDS="):
                            raw_values.append(line.split("=", 1)[1].strip())
                        elif line.strip().startswith("ADMIN_TELEGRAM_ID="):
                            raw_values.append(line.split("=", 1)[1].strip())
            except OSError:
                pass
        for raw in raw_values:
            for value in raw.split(","):
                value = value.strip()
                if value:
                    try:
                        result.add(int(value))
                    except ValueError:
                        continue
        return result

    def safe_dict(self) -> dict:
        data = self.model_dump()
        for key in ("telegram_api_hash", "bot_token"):
            if data.get(key):
                data[key] = "***REDACTED***"
        return data


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
