from __future__ import annotations

import datetime as dt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models import AccessGrant

TRIAL_DAYS = 3


def utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def as_utc(value: dt.datetime | None) -> dt.datetime | None:
    """Normalize SQLite/SQLAlchemy datetimes to timezone-aware UTC.

    SQLite commonly returns DateTime(timezone=True) values as naive datetimes.
    Comparing those with an aware UTC datetime raises TypeError. Treat a naive
    database timestamp as UTC because this project writes all timestamps in UTC.
    """
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=dt.timezone.utc)
    return value.astimezone(dt.timezone.utc)


async def get_access(session: AsyncSession, telegram_user_id: int) -> AccessGrant | None:
    return await session.scalar(select(AccessGrant).where(AccessGrant.telegram_user_id == telegram_user_id))


async def ensure_trial(session: AsyncSession, telegram_user_id: int) -> AccessGrant:
    existing = await get_access(session, telegram_user_id)
    if existing is not None:
        return existing
    now = utc_now()
    grant = AccessGrant(
        telegram_user_id=telegram_user_id,
        plan="trial",
        expires_at=now + dt.timedelta(days=TRIAL_DAYS),
        granted_by=None,
        payment_id=None,
    )
    session.add(grant)
    await session.flush()
    return grant


def is_active(access: AccessGrant | None) -> bool:
    expires = as_utc(access.expires_at) if access else None
    return bool(expires and expires > utc_now())


def is_paid(access: AccessGrant | None) -> bool:
    return bool(is_active(access) and access and access.plan.lower() != "trial")
