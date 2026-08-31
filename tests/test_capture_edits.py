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


def _edit(**overrides) -> EditedMessageData:
    defaults = dict(
        chat_id=1001,
        telegram_message_id=1,
        new_text="Salom, 11:00 da kelaman",
        new_media_type=None,
        new_media_note=None,
        edited_at=NOW + dt.timedelta(minutes=5),
    )
    defaults.update(overrides)
    return EditedMessageData(**defaults)


async def test_edit_creates_new_version_and_preserves_old(session, owner_id):
    original = await capture_new_message(session, owner_id, _incoming())
    await session.commit()

    result = await capture_edit(session, owner_id, _edit())
    await session.commit()

    assert result is not None
    message, versions = result
    assert message.id == original.id
    assert message.status == MessageStatus.EDITED
    assert message.text == "Salom, 11:00 da kelaman"
    assert versions.old is not None
    assert versions.old.text == "Salom, 10:00 da kelaman"
    assert versions.new.text == "Salom, 11:00 da kelaman"


async def test_edit_history_shows_both_versions(session, owner_id):
    await capture_new_message(session, owner_id, _incoming())
    await session.commit()
    message, _ = await capture_edit(session, owner_id, _edit())
    await session.commit()

    repo = MessageRepository(session)
    all_versions = await repo.get_versions(owner_id, message.id)
    assert [v.text for v in all_versions] == [
        "Salom, 10:00 da kelaman",
        "Salom, 11:00 da kelaman",
    ]


async def test_multiple_edits_accumulate_versions(session, owner_id):
    await capture_new_message(session, owner_id, _incoming())
    await session.commit()

    message, _ = await capture_edit(session, owner_id, _edit(new_text="Versiya 2"))
    await session.commit()
    message, _ = await capture_edit(
        session,
        owner_id,
        _edit(new_text="Versiya 3", edited_at=NOW + dt.timedelta(minutes=10)),
    )
    await session.commit()

    repo = MessageRepository(session)
    versions = await repo.get_versions(owner_id, message.id)
    assert [v.text for v in versions] == [
        "Salom, 10:00 da kelaman",
        "Versiya 2",
        "Versiya 3",
    ]
    assert message.current_version_number == 3


async def test_edit_of_never_captured_message_creates_baseline_without_fabricating_before(
    session, owner_id,
):
    # No prior capture_new_message call -- simulates the tool starting after
    # the original message was already sent.
    result = await capture_edit(session, owner_id, _edit(telegram_message_id=777))
    await session.commit()

    assert result is not None
    message, versions = result
    assert message.captured_incomplete is True
    assert versions.old is None
    assert versions.new.text == "Salom, 11:00 da kelaman"


async def test_duplicate_edit_with_identical_content_is_ignored(session, owner_id):
    await capture_new_message(session, owner_id, _incoming())
    await session.commit()

    same_content_edit = _edit(new_text="Salom, 10:00 da kelaman")  # unchanged
    result = await capture_edit(session, owner_id, same_content_edit)
    await session.commit()

    assert result is None
