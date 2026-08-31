from __future__ import annotations

import datetime as dt

from app.capture.logic import IncomingMessageData, capture_deletions, capture_new_message
from app.models import MessageStatus

from tests.conftest import make_owner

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
        text="Salom, ertaga uchrashamiz",
        media_type=None,
        media_note=None,
        sent_at=NOW,
    )
    defaults.update(overrides)
    return IncomingMessageData(**defaults)


async def test_deletion_with_known_chat_id_marks_message_deleted(session, owner_id):
    message = await capture_new_message(session, owner_id, _incoming())
    await session.commit()

    results = await capture_deletions(
        session, owner_id, [message.telegram_message_id], chat_id_hint=1001
    )
    await session.commit()

    assert len(results) == 1
    assert results[0].message.id == message.id
    assert results[0].ambiguous is False
    assert message.status == MessageStatus.DELETED
    assert message.deleted_at is not None


async def test_deletion_preserves_original_content_locally(session, owner_id):
    message = await capture_new_message(session, owner_id, _incoming())
    await session.commit()

    await capture_deletions(session, owner_id, [message.telegram_message_id], chat_id_hint=1001)
    await session.commit()

    # The captured text must still be readable after "deletion" -- that's
    # the entire point of the tool.
    assert message.text == "Salom, ertaga uchrashamiz"


async def test_deletion_of_unknown_message_id_is_noop(session, owner_id):
    results = await capture_deletions(session, owner_id, [99999], chat_id_hint=1001)
    await session.commit()
    assert results == []


async def test_deletion_without_chat_hint_resolves_unique_candidate(session, owner_id):
    # Simulates Telegram's private-chat deletion event, which doesn't
    # include which chat it happened in.
    message = await capture_new_message(
        session, owner_id, _incoming(chat_id=42, telegram_message_id=7)
    )
    await session.commit()

    results = await capture_deletions(session, owner_id, [7], chat_id_hint=None)
    await session.commit()

    assert len(results) == 1
    assert results[0].message.id == message.id
    assert results[0].ambiguous is True
    assert message.status == MessageStatus.DELETED


async def test_deletion_without_chat_hint_and_colliding_ids_is_not_guessed(session, owner_id):
    # Two DIFFERENT chats both have a message with telegram_message_id=7 --
    # Telegram message IDs are only unique per-chat. Without a chat hint we
    # must not silently guess which one was deleted.
    msg_a = await capture_new_message(
        session, owner_id, _incoming(chat_id=1, telegram_message_id=7)
    )
    msg_b = await capture_new_message(
        session, owner_id, _incoming(chat_id=2, telegram_message_id=7)
    )
    await session.commit()

    results = await capture_deletions(session, owner_id, [7], chat_id_hint=None)
    await session.commit()

    assert results == []
    assert msg_a.status == MessageStatus.ACTIVE
    assert msg_b.status == MessageStatus.ACTIVE


async def test_batch_deletion_handles_multiple_ids(session, owner_id):
    m1 = await capture_new_message(
        session, owner_id, _incoming(chat_id=1001, telegram_message_id=10)
    )
    m2 = await capture_new_message(
        session, owner_id, _incoming(chat_id=1001, telegram_message_id=11)
    )
    await session.commit()

    results = await capture_deletions(session, owner_id, [10, 11], chat_id_hint=1001)
    await session.commit()

    assert len(results) == 2
    assert m1.status == MessageStatus.DELETED
    assert m2.status == MessageStatus.DELETED


async def test_already_deleted_message_not_redeleted(session, owner_id):
    message = await capture_new_message(session, owner_id, _incoming(telegram_message_id=20))
    await session.commit()

    await capture_deletions(session, owner_id, [20], chat_id_hint=1001)
    await session.commit()
    first_deleted_at = message.deleted_at

    # A redelivered/duplicate deletion event for the same message.
    results = await capture_deletions(session, owner_id, [20], chat_id_hint=1001)
    await session.commit()

    assert results == []  # already DELETED, so find_active_by_telegram_message_id excludes it
    assert message.deleted_at == first_deleted_at


async def test_deletion_never_crosses_owner_boundary(session):
    # Two DIFFERENT owners each captured a message with the same
    # (chat_id, telegram_message_id) -- e.g. both happen to be chatting
    # with someone whose message-ID counters line up. Deleting owner A's
    # message must never affect owner B's copy.
    owner_a = await make_owner(session, telegram_id=7001)
    owner_b = await make_owner(session, telegram_id=7002)

    msg_a = await capture_new_message(
        session, owner_a.id, _incoming(chat_id=1001, telegram_message_id=99)
    )
    msg_b = await capture_new_message(
        session, owner_b.id, _incoming(chat_id=1001, telegram_message_id=99)
    )
    await session.commit()

    results = await capture_deletions(session, owner_a.id, [99], chat_id_hint=1001)
    await session.commit()

    assert len(results) == 1
    assert results[0].message.id == msg_a.id
    assert msg_a.status == MessageStatus.DELETED
    assert msg_b.status == MessageStatus.ACTIVE  # untouched
