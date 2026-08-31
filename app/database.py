from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy import text

from app.config import settings


class Base(DeclarativeBase):
    pass


def _make_engine(url: str):
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    return create_async_engine(url, echo=False, future=True, connect_args=connect_args)


engine = _make_engine(settings.database_url)

AsyncSessionLocal = async_sessionmaker(
    bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
)


@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def init_models() -> None:
    from app import models  # noqa: F401

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # Lightweight SQLite migration for installations created by older
        # versions. create_all() does not add columns to existing tables.
        if settings.database_url.startswith("sqlite"):
            # Non-destructive performance/security indexes. These are safe to
            # create repeatedly and keep owner-scoped lookups fast.
            await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_messages_owner_status_deleted ON messages(owner_id, status, deleted_at)"))
            await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_messages_owner_sent ON messages(owner_id, sent_at)"))
            await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_messages_owner_chat_msg ON messages(owner_id, chat_id, telegram_message_id)"))
            await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_versions_message_version ON message_versions(message_id, version_number)"))
            await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_deletion_events_message_created ON deletion_events(message_id, created_at)"))
            await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_edit_events_message_created ON edit_events(message_id, created_at)"))
            for table in ("messages", "message_versions"):
                result = await conn.execute(text(f"PRAGMA table_info({table})"))
                columns = {row[1] for row in result.fetchall()}
                if "media_file_id" not in columns:
                    await conn.execute(text(f"ALTER TABLE {table} ADD COLUMN media_file_id VARCHAR(1024)"))

