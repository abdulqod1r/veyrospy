from __future__ import annotations

import datetime as dt

from app.capture.logic import (
    EditedMessageData,
    IncomingMessageData,
    capture_deletions,
    capture_edit,
    capture_new_message,
)
from app.repositories import MessageRepository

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
        text="Payment will be tomorrow",
        media_type=None,
        media_note=None,
        sent_at=NOW,
    )
    defaults.update(overrides)
    return IncomingMessageData(**defaults)


async def test_search_finds_active_message_by_text(session, owner_id):
    await capture_new_message(session, owner_id, _incoming())
    await session.commit()

    repo = MessageRepository(session)
    results = await repo.search(owner_id, "payment")
    assert len(results) == 1


async def test_search_is_case_insensitive(session, owner_id):
    await capture_new_message(session, owner_id, _incoming())
    await session.commit()

    repo = MessageRepository(session)
    results = await repo.search(owner_id, "PAYMENT")
    assert len(results) == 1


async def test_search_finds_deleted_message(session, owner_id):
    message = await capture_new_message(
        session, owner_id, _incoming(text="Can you send the file?")
    )
    await session.commit()
    await capture_deletions(session, owner_id, [message.telegram_message_id], chat_id_hint=1001)
    await session.commit()

    repo = MessageRepository(session)
    results = await repo.search(owner_id, "send the file")
    assert len(results) == 1
    assert results[0].id == message.id


async def test_search_finds_old_version_text_after_edit(session, owner_id):
    await capture_new_message(session, owner_id, _incoming(text="Payment $100"))
    await session.commit()
    await capture_edit(
        session,
        owner_id,
        EditedMessageData(
            chat_id=1001,
            telegram_message_id=1,
            new_text="Payment $500",
            new_media_type=None,
            new_media_note=None,
            edited_at=NOW,
        ),
    )
    await session.commit()

    repo = MessageRepository(session)
    # Old value ($100) only exists in a historical MessageVersion now, not
    # in Message.text -- search must still find it there.
    old_results = await repo.search(owner_id, "$100")
    new_results = await repo.search(owner_id, "$500")

    assert len(old_results) == 1
    assert len(new_results) == 1
    assert old_results[0].id == new_results[0].id


async def test_search_no_match_returns_empty(session, owner_id):
    await capture_new_message(session, owner_id, _incoming())
    await session.commit()

    repo = MessageRepository(session)
    results = await repo.search(owner_id, "umuman boshqa narsa")
    assert results == []


async def test_search_never_returns_another_owners_messages(session):
    owner_a = await make_owner(session, telegram_id=8001)
    owner_b = await make_owner(session, telegram_id=8002)

    await capture_new_message(
        session, owner_a.id, _incoming(text="Owner A ning maxfiy xabari")
    )
    await capture_new_message(
        session, owner_b.id, _incoming(chat_id=2002, text="Owner B ning maxfiy xabari")
    )
    await session.commit()

    repo = MessageRepository(session)
    a_results = await repo.search(owner_a.id, "maxfiy")
    b_results = await repo.search(owner_b.id, "maxfiy")

    assert len(a_results) == 1
    assert len(b_results) == 1
    assert "A ning" in a_results[0].text
    assert "B ning" in b_results[0].text
