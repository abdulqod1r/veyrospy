from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

from app.repositories import SettingsRepository
from app.utils.formatting import format_deleted_detail, format_incoming_line
from app.capture.logic import IncomingMessageData, capture_new_message

from tests.conftest import make_owner

TZ = ZoneInfo("Asia/Tashkent")
NOW = dt.datetime.now(dt.timezone.utc)


async def test_settings_defaults_to_notifications_enabled(session, owner_id):
    repo = SettingsRepository(session)
    settings_row = await repo.get(owner_id)
    await session.commit()

    assert settings_row.notify_on_edit is True
    assert settings_row.notify_on_delete is True


async def test_settings_toggle_persists(session, owner_id):
    repo = SettingsRepository(session)
    await repo.update(owner_id, notify_on_edit=False)
    await session.commit()

    reloaded = await repo.get(owner_id)
    assert reloaded.notify_on_edit is False
    assert reloaded.notify_on_delete is True  # untouched


async def test_settings_is_singleton_row_per_owner(session, owner_id):
    repo = SettingsRepository(session)
    first = await repo.get(owner_id)
    second = await repo.get(owner_id)
    await session.commit()

    assert first.id == second.id


async def test_settings_never_leak_between_owners(session):
    owner_a = await make_owner(session, telegram_id=9101)
    owner_b = await make_owner(session, telegram_id=9102)

    repo = SettingsRepository(session)
    await repo.update(owner_a.id, notify_on_edit=False)
    await session.commit()

    a_settings = await repo.get(owner_a.id)
    b_settings = await repo.get(owner_b.id)

    assert a_settings.notify_on_edit is False
    assert b_settings.notify_on_edit is True  # owner B's default, untouched


async def test_format_incoming_line_includes_sender_and_preview(session, owner_id):
    data = IncomingMessageData(
        chat_id=1,
        chat_title="Test Chat",
        telegram_message_id=1,
        sender_telegram_id=42,
        sender_username="alice",
        sender_first_name="Alice",
        sender_last_name=None,
        text="Hello there",
        media_type=None,
        media_note=None,
        sent_at=NOW,
    )
    message = await capture_new_message(session, owner_id, data)
    await session.commit()

    line = format_incoming_line(message, TZ)
    assert "@alice" in line
    assert "Hello there" in line


async def test_format_deleted_detail_flags_ambiguous_chat():
    from app.models import Message, MessageStatus

    message = Message(
        chat_id=1,
        chat_title="Test",
        telegram_message_id=1,
        text="secret",
        sent_at=NOW,
        deleted_at=NOW,
        status=MessageStatus.DELETED,
    )
    text = format_deleted_detail(message, TZ, ambiguous=True)
    assert "aniq bermadi" in text or "taxminiy" in text


def test_content_preview_shows_media_icon_for_pure_media():
    from app.utils.formatting import _content_preview

    preview = _content_preview(None, "photo", None)
    assert "📷" in preview


def test_content_preview_combines_media_icon_and_caption():
    from app.utils.formatting import _content_preview

    preview = _content_preview("Qara bu yerga", "photo", None)
    assert "📷" in preview
    assert "Qara bu yerga" in preview


def test_content_preview_includes_media_note_with_caption():
    from app.utils.formatting import _content_preview

    preview = _content_preview("Hujjat", "document", "report.pdf")
    assert "report.pdf" in preview
    assert "Hujjat" in preview


def test_content_preview_plain_text_has_no_media_icon():
    from app.utils.formatting import _content_preview

    preview = _content_preview("Salom", None, None)
    assert preview == "Salom"
