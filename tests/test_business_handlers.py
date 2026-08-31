from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import app.database as appdb
from app.bot.business_handlers import (
    _extract_media,
    _resolve_owner_id,
    on_business_connection,
    on_business_message,
    on_deleted_business_messages,
    on_edited_business_message,
)
from app.repositories import MessageRepository, OwnerRepository

NOW = dt.datetime.now(dt.timezone.utc)


@pytest_asyncio.fixture(autouse=True)
async def patched_app_session(engine):
    """business_handlers.py calls app.database.session_scope() internally
    (it doesn't accept an injected session), which by default binds to the
    app's own module-level engine -- a *different* in-memory SQLite instance
    than the isolated `engine`/`session` fixtures this test file uses. This
    repoints app.database.AsyncSessionLocal at the same already-migrated
    engine for the duration of each test."""
    original = appdb.AsyncSessionLocal
    appdb.AsyncSessionLocal = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )
    yield
    appdb.AsyncSessionLocal = original


def _no_media_message(**overrides):
    defaults = dict(
        photo=None, voice=None, video_note=None, video=None,
        audio=None, animation=None, sticker=None, document=None,
    )
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def test_extract_media_photo():
    msg = _no_media_message(photo=["thumb", "full"])
    assert _extract_media(msg) == ("photo", None, None)


def test_extract_media_voice_with_duration():
    msg = _no_media_message(voice=SimpleNamespace(duration=7))
    assert _extract_media(msg) == ("voice", "7s", None)


def test_extract_media_document_with_filename():
    msg = _no_media_message(document=SimpleNamespace(file_name="contract.pdf"))
    assert _extract_media(msg) == ("document", "contract.pdf", None)


def test_extract_media_sticker_with_emoji():
    msg = _no_media_message(sticker=SimpleNamespace(emoji="🎉"))
    assert _extract_media(msg) == ("sticker", "🎉", None)


def test_extract_media_none_for_plain_text():
    msg = _no_media_message()
    assert _extract_media(msg) == (None, None, None)


class _FakeUser:
    def __init__(self, id, username=None, first_name=None, last_name=None):
        self.id = id
        self.username = username
        self.first_name = first_name
        self.last_name = last_name


class _FakeConnectionEvent:
    def __init__(self, id, user, is_enabled):
        self.id = id
        self.user = user
        self.is_enabled = is_enabled


async def test_business_connection_creates_owner_when_enabled(session):
    event = _FakeConnectionEvent(
        id="conn_abc", user=_FakeUser(111, username="alice"), is_enabled=True
    )
    await on_business_connection(event)

    owner_repo = OwnerRepository(session)
    owner = await owner_repo.get_by_telegram_id(111)
    assert owner is not None
    assert owner.business_connection_id == "conn_abc"
    assert owner.is_active is True


async def test_business_connection_disabled_deactivates_existing_owner(session):
    from tests.conftest import make_owner

    owner = await make_owner(session, telegram_id=222, business_connection_id="conn_xyz")

    event = _FakeConnectionEvent(
        id="conn_xyz", user=_FakeUser(222), is_enabled=False
    )
    await on_business_connection(event)
    await session.refresh(owner)  # the handler mutated this row via a different session

    assert owner.is_active is False


async def test_business_connection_reconnect_refreshes_connection_id(session):
    from tests.conftest import make_owner

    owner = await make_owner(session, telegram_id=333, business_connection_id="conn_old")

    event = _FakeConnectionEvent(
        id="conn_new", user=_FakeUser(333), is_enabled=True
    )
    await on_business_connection(event)
    await session.refresh(owner)  # the handler mutated this row via a different session

    assert owner.business_connection_id == "conn_new"
    assert owner.is_active is True


async def test_resolve_owner_id_returns_none_for_unknown_connection(session):
    result = await _resolve_owner_id("nonexistent_connection")
    assert result is None


async def test_resolve_owner_id_returns_none_for_inactive_owner(session):
    from tests.conftest import make_owner

    from app.repositories import OwnerRepository as _OR

    owner = await make_owner(session, telegram_id=444, business_connection_id="conn_inactive")
    repo = _OR(session)
    await repo.deactivate(owner.id)
    await session.commit()

    result = await _resolve_owner_id("conn_inactive")
    assert result is None


class _FakeChat:
    def __init__(self, id, type="private", first_name=None, title=None):
        self.id = id
        self.type = type
        self.first_name = first_name
        self.title = title


class _FakeBusinessMessage:
    def __init__(self, chat, business_connection_id, message_id=1, text="Salom",
                 from_user=None, date=None, edit_date=None, caption=None):
        self.chat = chat
        self.business_connection_id = business_connection_id
        self.message_id = message_id
        self.text = text
        self.caption = caption
        self.from_user = from_user
        self.date = date or NOW
        self.edit_date = edit_date
        for attr in ("photo", "voice", "video_note", "video", "audio", "animation", "sticker", "document"):
            setattr(self, attr, None)


async def test_business_message_captured_for_connected_owner(session):
    from tests.conftest import make_owner

    owner = await make_owner(session, telegram_id=555, business_connection_id="conn_555")

    msg = _FakeBusinessMessage(
        chat=_FakeChat(id=555, first_name="Owner"),
        business_connection_id="conn_555",
        text="Salom, test xabar",
        from_user=_FakeUser(999, username="customer"),
    )
    await on_business_message(msg)

    repo = MessageRepository(session)
    messages = await repo.list_incoming(owner.id)
    assert len(messages) == 1
    assert messages[0].text == "Salom, test xabar"


async def test_business_message_ignored_for_unknown_connection(session):
    msg = _FakeBusinessMessage(
        chat=_FakeChat(id=555),
        business_connection_id="conn_does_not_exist",
        text="Kimningdir xabari",
    )
    await on_business_message(msg)

    # No owner exists for this connection -- nothing should be written.
    from sqlalchemy import select
    from app.models import Message

    result = await session.execute(select(Message))
    assert result.scalars().all() == []


async def test_business_message_ignored_for_non_private_chat(session):
    from tests.conftest import make_owner

    await make_owner(session, telegram_id=666, business_connection_id="conn_666")

    msg = _FakeBusinessMessage(
        chat=_FakeChat(id=-1001234567890, type="supergroup"),
        business_connection_id="conn_666",
        text="Guruh xabari",
    )
    await on_business_message(msg)

    from sqlalchemy import select
    from app.models import Message

    result = await session.execute(select(Message))
    assert result.scalars().all() == []


class _FakeDeletedEvent:
    def __init__(self, chat, business_connection_id, message_ids, bot=None):
        self.chat = chat
        self.business_connection_id = business_connection_id
        self.message_ids = message_ids
        self.bot = bot or SimpleNamespace(send_message=_noop_async)


async def _noop_async(*args, **kwargs):
    return None


async def test_deleted_business_messages_marks_message_deleted(session):
    from tests.conftest import make_owner
    from app.capture.logic import IncomingMessageData, capture_new_message

    owner = await make_owner(session, telegram_id=777, business_connection_id="conn_777")
    await capture_new_message(
        session,
        owner.id,
        IncomingMessageData(
            chat_id=888,
            chat_title="Customer",
            telegram_message_id=42,
            sender_telegram_id=999,
            sender_username=None,
            sender_first_name="Cust",
            sender_last_name=None,
            text="O'chiriladigan xabar",
            media_type=None,
            media_note=None,
            sent_at=NOW,
        ),
    )
    await session.commit()

    event = _FakeDeletedEvent(
        chat=_FakeChat(id=888), business_connection_id="conn_777", message_ids=[42]
    )
    await on_deleted_business_messages(event)

    repo = MessageRepository(session)
    deleted = await repo.list_deleted(owner.id)
    assert len(deleted) == 1
    assert deleted[0].text == "O'chiriladigan xabar"


async def test_edited_business_message_creates_version(session):
    from tests.conftest import make_owner
    from app.capture.logic import IncomingMessageData, capture_new_message

    owner = await make_owner(session, telegram_id=888, business_connection_id="conn_888")
    await capture_new_message(
        session,
        owner.id,
        IncomingMessageData(
            chat_id=900,
            chat_title="Customer",
            telegram_message_id=7,
            sender_telegram_id=111,
            sender_username=None,
            sender_first_name="C",
            sender_last_name=None,
            text="Eski matn",
            media_type=None,
            media_note=None,
            sent_at=NOW,
        ),
    )
    await session.commit()

    edited_msg = _FakeBusinessMessage(
        chat=_FakeChat(id=900),
        business_connection_id="conn_888",
        message_id=7,
        text="Yangi matn",
        edit_date=NOW,
    )
    edited_msg.bot = SimpleNamespace(send_message=_noop_async)
    await on_edited_business_message(edited_msg)

    repo = MessageRepository(session)
    edited = await repo.list_edited(owner.id)
    assert len(edited) == 1
    assert edited[0].text == "Yangi matn"
