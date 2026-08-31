"""
Pure business logic for capturing/correlating message events, deliberately
separated from the Telegram event-handler wiring (in
app/bot/business_handlers.py) so it can be
unit-tested with plain data instead of live Telegram connections.

Every function here takes an explicit `owner_id` and every database query it
triggers (via the repositories) is scoped to that owner_id -- one owner's
data is never visible to, or mixed with, another owner's.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Message, MessageStatus, MessageVersion
from app.repositories import MessageRepository, UserRepository
from app.utils.logging_setup import get_logger

logger = get_logger(__name__)


@dataclass
class MessageVersionsPair:
    old: "MessageVersion | None"
    new: "MessageVersion"


@dataclass
class IncomingMessageData:
    chat_id: int
    chat_title: str | None
    telegram_message_id: int
    sender_telegram_id: int | None
    sender_username: str | None
    sender_first_name: str | None
    sender_last_name: str | None
    text: str | None
    media_type: str | None
    media_note: str | None
    sent_at: dt.datetime
    media_file_id: str | None = None


@dataclass
class EditedMessageData:
    chat_id: int
    telegram_message_id: int
    new_text: str | None
    new_media_type: str | None
    new_media_note: str | None
    edited_at: dt.datetime
    new_media_file_id: str | None = None


@dataclass
class DeletionResult:
    message: Message
    ambiguous: bool


async def capture_new_message(
    session: AsyncSession, owner_id: int, data: IncomingMessageData
) -> Message | None:
    """Capture a newly received incoming message for this owner. Returns
    None (no-op) if this exact (owner_id, chat_id, telegram_message_id) was
    already captured, to guarantee idempotency if Telegram redelivers an
    update."""
    message_repo = MessageRepository(session)

    existing = await message_repo.get_by_telegram_ref(
        owner_id, data.chat_id, data.telegram_message_id
    )
    if existing is not None:
        logger.info(
            "duplicate_new_message_ignored",
            owner_id=owner_id,
            chat_id=data.chat_id,
            telegram_message_id=data.telegram_message_id,
        )
        return None

    sender = None
    if data.sender_telegram_id is not None:
        user_repo = UserRepository(session)
        sender = await user_repo.get_or_create(
            telegram_id=data.sender_telegram_id,
            username=data.sender_username,
            first_name=data.sender_first_name,
            last_name=data.sender_last_name,
        )

    message, _version = await message_repo.create_captured(
        owner_id=owner_id,
        chat_id=data.chat_id,
        chat_title=data.chat_title,
        telegram_message_id=data.telegram_message_id,
        sender=sender,
        text=data.text,
        media_type=data.media_type,
        media_note=data.media_note,
        media_file_id=data.media_file_id,
        sent_at=data.sent_at,
    )
    return message


async def capture_edit(
    session: AsyncSession, owner_id: int, data: EditedMessageData
) -> tuple[Message, MessageVersionsPair] | None:
    """Capture an edit to a previously captured message, scoped to owner_id.

    Returns (message, versions) where versions.old is None if we never
    captured the original (a fresh baseline Message is created instead --
    we never fabricate a "before" state).
    Returns None if this edit is a no-op duplicate (content unchanged from
    the message's current version, e.g. Telegram redelivering the same
    update).
    """
    message_repo = MessageRepository(session)

    existing = await message_repo.get_by_telegram_ref(
        owner_id, data.chat_id, data.telegram_message_id
    )

    if existing is not None and existing.status == MessageStatus.DELETED:
        # Telegram can deliver delayed/out-of-order updates. A delete is a
        # terminal archive state for this audit record; do not resurrect it
        # if an older edit arrives after the delete.
        logger.warning(
            "edit_after_delete_ignored",
            owner_id=owner_id,
            chat_id=data.chat_id,
            telegram_message_id=data.telegram_message_id,
        )
        return None

    if existing is None:
        # Never captured the original -- can't show a genuine diff. Create a
        # fresh baseline from what we see now, explicitly flagged.
        logger.info(
            "edit_received_for_uncaptured_message",
            owner_id=owner_id,
            chat_id=data.chat_id,
            telegram_message_id=data.telegram_message_id,
        )
        message, version = await message_repo.create_captured(
            owner_id=owner_id,
            chat_id=data.chat_id,
            chat_title=None,
            telegram_message_id=data.telegram_message_id,
            sender=None,
            text=data.new_text,
            media_type=data.new_media_type,
            media_note=data.new_media_note,
            media_file_id=data.new_media_file_id,
            sent_at=data.edited_at,
            captured_incomplete=True,
        )
        return message, MessageVersionsPair(old=None, new=version)

    if (
        existing.text == data.new_text
        and existing.media_type == data.new_media_type
        and existing.media_note == data.new_media_note
        and existing.media_file_id == data.new_media_file_id
    ):
        logger.info(
            "duplicate_edit_ignored",
            owner_id=owner_id,
            chat_id=data.chat_id,
            telegram_message_id=data.telegram_message_id,
        )
        return None

    old_version, new_version, _edit_event = await message_repo.add_edit_version(
        message=existing,
        new_text=data.new_text,
        new_media_type=data.new_media_type,
        new_media_note=data.new_media_note,
        edited_at=data.edited_at,
        new_media_file_id=data.new_media_file_id,
    )
    return existing, MessageVersionsPair(old=old_version, new=new_version)


async def capture_deletions(
    session: AsyncSession,
    owner_id: int,
    telegram_message_ids: list[int],
    chat_id_hint: int | None,
) -> list[DeletionResult]:
    """Handle a batch of deleted message IDs for this owner.

    `chat_id_hint` is the chat ID Telegram told us about, if any (channels
    always provide this; private chats/small groups usually do NOT -- a
    confirmed Telegram protocol limitation, not something we can fix).

    For each ID:
      - If chat_id_hint is known: look up directly, unambiguous.
      - If unknown: search across THIS OWNER's captured messages for that
        raw message ID. If exactly one active candidate exists, use it
        (ambiguous=True, since we're inferring). If zero or multiple
        candidates exist, skip it rather than guessing wrong -- multiple
        candidates means the ID collides across different chats (message IDs
        are only unique per-chat on Telegram's side) and we won't silently
        pick one.
    """
    message_repo = MessageRepository(session)
    results: list[DeletionResult] = []
    now = dt.datetime.now(dt.timezone.utc)

    for telegram_message_id in telegram_message_ids:
        candidates = await message_repo.find_active_by_telegram_message_id(
            owner_id, telegram_message_id, chat_id=chat_id_hint
        )

        if chat_id_hint is not None:
            if len(candidates) == 1:
                await message_repo.mark_deleted(candidates[0], now, ambiguous=False)
                results.append(DeletionResult(message=candidates[0], ambiguous=False))
            else:
                logger.info(
                    "deletion_no_local_record",
                    owner_id=owner_id,
                    chat_id=chat_id_hint,
                    telegram_message_id=telegram_message_id,
                )
            continue

        # No chat hint from Telegram -- best-effort correlation.
        if len(candidates) == 1:
            await message_repo.mark_deleted(candidates[0], now, ambiguous=True)
            results.append(DeletionResult(message=candidates[0], ambiguous=True))
        elif len(candidates) == 0:
            logger.info(
                "deletion_no_local_record_ambiguous",
                owner_id=owner_id,
                telegram_message_id=telegram_message_id,
            )
        else:
            logger.info(
                "deletion_ambiguous_multiple_candidates",
                owner_id=owner_id,
                telegram_message_id=telegram_message_id,
                candidate_count=len(candidates),
            )

    return results
