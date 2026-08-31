from __future__ import annotations

import datetime as dt

from app.capture.logic import (
    EditedMessageData,
    IncomingMessageData,
    capture_edit,
    capture_new_message,
)
from app.models import MessageStatus
from app.repositories import MessageRepository

NOW = dt.datetime.now(dt.timezone.utc)


async def test_edit_after_delete_does_not_resurrect(session, owner_id):
    await capture_new_message(
        session,
        owner_id,
        IncomingMessageData(
            chat_id=101,
            chat_title="Customer",
            telegram_message_id=7,
            sender_telegram_id=9,
            sender_username="customer",
            sender_first_name="Customer",
            sender_last_name=None,
            text="original",
            media_type=None,
            media_note=None,
            sent_at=NOW,
        ),
    )
    repo = MessageRepository(session)
    message = await repo.get_by_telegram_ref(owner_id, 101, 7)
    assert message is not None
    await repo.mark_deleted(message, NOW)
    await session.commit()

    result = await capture_edit(
        session,
        owner_id,
        EditedMessageData(
            chat_id=101,
            telegram_message_id=7,
            new_text="late edit",
            new_media_type=None,
            new_media_note=None,
            edited_at=NOW,
        ),
    )
    assert result is None
    await session.commit()

    message = await repo.get_by_telegram_ref(owner_id, 101, 7)
    assert message is not None
    assert message.status == MessageStatus.DELETED
    assert message.text == "original"


async def test_multiple_edits_preserve_full_version_history(session, owner_id):
    await capture_new_message(
        session,
        owner_id,
        IncomingMessageData(
            chat_id=202,
            chat_title="Customer",
            telegram_message_id=8,
            sender_telegram_id=10,
            sender_username=None,
            sender_first_name="Customer",
            sender_last_name=None,
            text="v1",
            media_type=None,
            media_note=None,
            sent_at=NOW,
        ),
    )
    await capture_edit(session, owner_id, EditedMessageData(202, 8, "v2", None, None, NOW))
    await capture_edit(session, owner_id, EditedMessageData(202, 8, "v3", None, None, NOW))
    await session.commit()

    repo = MessageRepository(session)
    versions = await repo.get_versions(owner_id, 8)
    assert [v.text for v in versions] == ["v1", "v2", "v3"]


async def test_duplicate_delete_lookup_is_idempotent(session, owner_id):
    await capture_new_message(
        session,
        owner_id,
        IncomingMessageData(
            chat_id=303,
            chat_title="Customer",
            telegram_message_id=9,
            sender_telegram_id=11,
            sender_username=None,
            sender_first_name="Customer",
            sender_last_name=None,
            text="delete me",
            media_type=None,
            media_note=None,
            sent_at=NOW,
        ),
    )
    await session.commit()

    repo = MessageRepository(session)
    message = await repo.get_by_telegram_ref(owner_id, 303, 9)
    assert message is not None
    await repo.mark_deleted(message, NOW)
    await session.commit()

    candidates = await repo.find_active_by_telegram_message_id(owner_id, 9, chat_id=303)
    assert candidates == []
