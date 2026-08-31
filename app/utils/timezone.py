from __future__ import annotations

from zoneinfo import ZoneInfo

from app.config import settings


def get_default_timezone() -> ZoneInfo:
    return ZoneInfo(settings.timezone)
