from __future__ import annotations

import os

os.environ.setdefault("BOT_TOKEN", "123456:test-token")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("TIMEZONE", "Asia/Tashkent")

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.database import Base
from app import models  # noqa: F401 -- registers tables on Base.metadata


@pytest_asyncio.fixture
async def engine():
    test_engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield test_engine
    await test_engine.dispose()


@pytest_asyncio.fixture
async def session(engine) -> AsyncSession:
    session_factory = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False
    )
    async with session_factory() as s:
        yield s


async def make_owner(session, telegram_id: int = 5000001, business_connection_id: str | None = None):
    """Test helper: create an Owner row directly (bypassing the real
    business_connection update Telegram sends, which isn't available in
    unit tests)."""
    from app.repositories import OwnerRepository

    repo = OwnerRepository(session)
    owner = await repo.create(
        telegram_id=telegram_id,
        business_connection_id=business_connection_id or f"test_conn_{telegram_id}",
    )
    await session.commit()
    return owner


@pytest_asyncio.fixture
async def owner_id(session) -> int:
    owner = await make_owner(session)
    return owner.id
