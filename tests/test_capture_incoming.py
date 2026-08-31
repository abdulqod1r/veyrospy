from __future__ import annotations

import datetime as dt

from app.capture.logic import IncomingMessageData, capture_new_message
from app.models import Message, MessageStatus
from app.repositories import MessageRepository

NOW = dt.datetime.now(dt.timezone.utc)


def _incoming(**overrides) -> IncomingMessageData:
    defaults = dict(
        chat_id=1001,
        chat_title="John",
        telegram_message_id=1,
        sender_telegram_id=555,
        sender_username="john_doe",
        sender_first_name="John",
        sender_last_name=None,
        text="Salom, 10:00 da kelaman",
        media_type=None,
        media_note=None,
        sent_at=NOW,
    )
    defaults.update(overrides)
    return IncomingMessageData(**defaults)


async def test_capture_new_message_persists(session, owner_id):
    result = await capture_new_message(session, owner_id, _incoming())
    await session.commit()

    assert result is not None
    assert result.text == "Salom, 10:00 da kelaman"
    assert result.status == MessageStatus.ACTIVE
    assert result.current_version_number == 1
    assert result.captured_incomplete is False


async def test_capture_new_message_creates_sender_user(session, owner_id):
    result = await capture_new_message(session, owner_id, _incoming())
    await session.commit()

    assert result.sender_id is not None


async def test_capture_new_message_creates_initial_version(session, owner_id):
    result = await capture_new_message(session, owner_id, _incoming())
    await session.commit()

    repo = MessageRepository(session)
    versions = await repo.get_versions(owner_id, result.id)
    assert len(versions) == 1
    assert versions[0].version_number == 1
    assert versions[0].text == result.text


async def test_duplicate_new_message_is_ignored(session, owner_id):
    first = await capture_new_message(session, owner_id, _incoming())
    await session.commit()

    duplicate = await capture_new_message(session, owner_id, _incoming())
    await session.commit()

    assert duplicate is None

    from sqlalchemy import select

    result = await session.execute(select(Message))
    all_messages = result.scalars().all()
    assert len(all_messages) == 1
    assert all_messages[0].id == first.id


async def test_same_message_id_different_chats_both_captured(session, owner_id):
    # Telegram message IDs are per-chat, so the same numeric ID in two
    # different chats must be treated as two distinct messages.
    await capture_new_message(session, owner_id, _incoming(chat_id=1001, telegram_message_id=5))
    await capture_new_message(session, owner_id, _incoming(chat_id=2002, telegram_message_id=5))
    await session.commit()

    from sqlalchemy import select

    result = await session.execute(select(Message))
    assert len(result.scalars().all()) == 2


async def test_capture_media_message_without_text(session, owner_id):
    result = await capture_new_message(
        session,
        owner_id,
        _incoming(text=None, media_type="photo", media_note=None, telegram_message_id=9),
    )
    await session.commit()

    assert result.text is None
    assert result.media_type == "photo"
