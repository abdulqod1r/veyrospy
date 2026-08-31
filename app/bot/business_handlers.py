"""
Telegram Business Bot update handlers.

The important reliability rules here are:
- Business updates are correlated by Telegram's business_connection_id.
- If the process restarted before receiving/caching a connection update,
  getBusinessConnection is used as a recovery path.
- Unknown connections are logged instead of being silently discarded.
- Original message snapshots are stored on first receipt; later edits create
  immutable versions and deletes preserve the last known content.
- Handler errors never acknowledge a business update as successfully captured
  in the database: the transaction is rolled back by session_scope().
"""
from __future__ import annotations

import datetime as dt
from typing import Any
from html import escape

from aiogram import Bot, Router
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.types import BusinessConnection, BusinessMessagesDeleted, Message

from app.config import settings
from app.access import ensure_trial, is_active, is_paid
from app.capture.logic import (
    EditedMessageData,
    IncomingMessageData,
    capture_deletions,
    capture_edit,
    capture_new_message,
)
from app.database import session_scope
from app.repositories import OwnerRepository, SettingsRepository
from app.models import AccessGrant
from sqlalchemy import select
from app.utils.formatting import format_deleted_detail, format_edited_detail
from app.utils.logging_setup import get_logger
from app.utils.timezone import get_default_timezone

router = Router(name="business")
logger = get_logger(__name__)
_TZ = get_default_timezone()


async def _send_archived_media(bot: Bot, chat_id: int, media_type: str | None, file_id: str | None, caption: str | None = None) -> bool:
    if not media_type or not file_id:
        return False
    try:
        if media_type == "photo": await bot.send_photo(chat_id, file_id, caption=caption)
        elif media_type == "voice": await bot.send_voice(chat_id, file_id, caption=caption)
        elif media_type == "video": await bot.send_video(chat_id, file_id, caption=caption)
        elif media_type == "video_note":
            await bot.send_video_note(chat_id, file_id)
            if caption: await bot.send_message(chat_id, caption)
        elif media_type == "audio": await bot.send_audio(chat_id, file_id, caption=caption)
        elif media_type == "document": await bot.send_document(chat_id, file_id, caption=caption)
        elif media_type == "animation": await bot.send_animation(chat_id, file_id, caption=caption)
        elif media_type == "sticker":
            await bot.send_sticker(chat_id, file_id)
            if caption: await bot.send_message(chat_id, caption)
        else: return False
        return True
    except Exception as exc:
        logger.warning("archived_media_resend_failed", media_type=media_type, error=str(exc))
        return False


def _dump_rights(rights: Any) -> dict[str, Any] | None:
    """Return non-sensitive BusinessBotRights data for diagnostics."""
    if rights is None:
        return None
    try:
        return rights.model_dump(exclude_none=True)
    except AttributeError:
        try:
            return rights.dict(exclude_none=True)
        except AttributeError:
            return {k: getattr(rights, k) for k in dir(rights) if k.startswith("can_")}


def _extract_media(message: Message) -> tuple[str | None, str | None, str | None]:
    """Return (type, human note, Telegram file_id) so media can be replayed.

    Telegram file_ids are stable identifiers for re-sending media through the
    bot API. Keeping the file_id (rather than a local path) also works on
    Railway/container restarts.
    """
    if message.photo:
        return "photo", None, message.photo[-1].file_id
    if message.voice:
        d = message.voice.duration
        return "voice", (f"{d}s" if d else None), message.voice.file_id
    if message.video_note:
        d = message.video_note.duration
        return "video_note", (f"{d}s" if d else None), message.video_note.file_id
    if message.video:
        parts = []
        if message.video.duration:
            parts.append(f"{message.video.duration}s")
        if message.video.file_name:
            parts.append(message.video.file_name)
        return "video", (", ".join(parts) or None), message.video.file_id
    if message.audio:
        parts = [p for p in (message.audio.performer, message.audio.title) if p]
        note = " - ".join(parts) if parts else message.audio.file_name
        return "audio", note, message.audio.file_id
    if message.animation:
        return "animation", None, message.animation.file_id
    if message.sticker:
        return "sticker", message.sticker.emoji, message.sticker.file_id
    if message.document:
        return "document", message.document.file_name, message.document.file_id
    return None, None, None


async def _upsert_owner_from_connection(event: BusinessConnection) -> int | None:
    """Persist the connection and ensure a first-use trial exists."""
    async with session_scope() as session:
        await ensure_trial(session, event.user.id)
        owner_repo = OwnerRepository(session)
        owner = await owner_repo.get_by_telegram_id(event.user.id)

        if not event.is_enabled:
            if owner is not None:
                await owner_repo.deactivate(owner.id)
                logger.info(
                    "owner_disconnected",
                    owner_id=owner.id,
                    telegram_id=event.user.id,
                    business_connection_id=event.id,
                )
            return None

        if owner is None:
            owner = await owner_repo.create(
                telegram_id=event.user.id,
                business_connection_id=event.id,
                username=event.user.username,
                first_name=event.user.first_name,
            )
            logger.info(
                "owner_connected",
                owner_id=owner.id,
                telegram_id=event.user.id,
                business_connection_id=event.id,
                rights=_dump_rights(getattr(event, "rights", None)),
            )
        else:
            await owner_repo.reactivate_with_new_connection(owner.id, event.id)
            logger.info(
                "owner_connection_refreshed",
                owner_id=owner.id,
                telegram_id=event.user.id,
                business_connection_id=event.id,
                rights=_dump_rights(getattr(event, "rights", None)),
            )

        return owner.id


@router.business_connection()
async def on_business_connection(event: BusinessConnection) -> None:
    try:
        await _upsert_owner_from_connection(event)
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "business_connection_handling_failed",
            error=str(exc),
            business_connection_id=event.id,
            telegram_id=event.user.id,
        )


async def _resolve_owner_id(
    business_connection_id: str,
    bot: Bot | None = None,
) -> int | None:
    """Resolve a connection to an active local owner.

    Normal path: use the local DB. Recovery path: if the bot restarted and
    missed the original business_connection update, call Telegram's official
    getBusinessConnection method, then cache the returned connection locally.
    """
    async with session_scope() as session:
        owner_repo = OwnerRepository(session)
        owner = await owner_repo.get_by_business_connection_id(business_connection_id)
        if owner is not None and owner.is_active:
            return owner.id

    if bot is None:
        logger.warning(
            "business_update_unknown_connection",
            business_connection_id=business_connection_id,
            recovery="unavailable_without_bot",
        )
        return None

    try:
        connection = await bot.get_business_connection(business_connection_id)
    except (TelegramBadRequest, TelegramForbiddenError) as exc:
        logger.warning(
            "business_connection_recovery_failed",
            business_connection_id=business_connection_id,
            error=str(exc),
        )
        return None
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "business_connection_recovery_unexpected_error",
            business_connection_id=business_connection_id,
            error=str(exc),
        )
        return None

    if not connection.is_enabled:
        logger.info(
            "business_connection_recovery_disabled",
            business_connection_id=business_connection_id,
            telegram_id=connection.user.id,
        )
        return None

    owner_id = await _upsert_owner_from_connection(connection)
    if owner_id is not None:
        logger.info(
            "business_connection_recovered",
            owner_id=owner_id,
            telegram_id=connection.user.id,
            business_connection_id=connection.id,
            rights=_dump_rights(getattr(connection, "rights", None)),
        )
    return owner_id



@router.business_message()
async def on_business_message(message: Message) -> None:
    try:
        if message.chat.type != "private":
            logger.debug(
                "business_message_ignored_non_private",
                business_connection_id=message.business_connection_id,
                chat_id=message.chat.id,
            )
            return

        owner_id = await _resolve_owner_id(message.business_connection_id, getattr(message, "bot", None))
        if owner_id is None:
            return
        async with session_scope() as session:
            owner_repo = OwnerRepository(session)
            owner = await owner_repo.get_by_id(owner_id)
            access = await session.scalar(select(AccessGrant).where(AccessGrant.telegram_user_id == owner.telegram_id)) if owner else None
        if owner is None:
            return

        sender = message.from_user
        media_type, media_note, media_file_id = _extract_media(message)
        data = IncomingMessageData(
            chat_id=message.chat.id,
            chat_title=message.chat.first_name or message.chat.title,
            telegram_message_id=message.message_id,
            sender_telegram_id=sender.id if sender else None,
            sender_username=sender.username if sender else None,
            sender_first_name=sender.first_name if sender else None,
            sender_last_name=sender.last_name if sender else None,
            text=message.text or message.caption,
            media_type=media_type,
            media_note=media_note,
            media_file_id=media_file_id,
            sent_at=message.date,
        )

        async with session_scope() as session:
            captured = await capture_new_message(session, owner_id, data)
            logger.info(
                "business_message_processed",
                owner_id=owner_id,
                business_connection_id=message.business_connection_id,
                chat_id=message.chat.id,
                telegram_message_id=message.message_id,
                captured=captured is not None,
            )
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "business_message_capture_failed",
            error=str(exc),
            business_connection_id=getattr(message, "business_connection_id", None),
            chat_id=getattr(getattr(message, "chat", None), "id", None),
            telegram_message_id=getattr(message, "message_id", None),
        )


@router.edited_business_message()
async def on_edited_business_message(message: Message) -> None:
    try:
        if message.chat.type != "private":
            return

        owner_id = await _resolve_owner_id(message.business_connection_id, getattr(message, "bot", None))
        if owner_id is None:
            return
        async with session_scope() as session:
            owner = await OwnerRepository(session).get_by_id(owner_id)
            access = await session.scalar(select(AccessGrant).where(AccessGrant.telegram_user_id == owner.telegram_id)) if owner else None
        if owner is None:
            return

        media_type, media_note, media_file_id = _extract_media(message)
        edited_at = message.edit_date or dt.datetime.now(dt.timezone.utc)
        data = EditedMessageData(
            chat_id=message.chat.id,
            telegram_message_id=message.message_id,
            new_text=message.text or message.caption,
            new_media_type=media_type,
            new_media_note=media_note,
            new_media_file_id=media_file_id,
            edited_at=edited_at,
        )

        async with session_scope() as session:
            result = await capture_edit(session, owner_id, data)
            if result is None:
                logger.info(
                    "business_edit_duplicate_or_unchanged",
                    owner_id=owner_id,
                    business_connection_id=message.business_connection_id,
                    chat_id=message.chat.id,
                    telegram_message_id=message.message_id,
                )
                return

            updated_message, versions = result
            settings_repo = SettingsRepository(session)
            app_settings = await settings_repo.get(owner_id)
            owner_repo = OwnerRepository(session)
            owner = await owner_repo.get_by_id(owner_id)
            text = format_edited_detail(updated_message, versions.old, versions.new, _TZ)

            logger.info(
                "business_edit_captured",
                owner_id=owner_id,
                business_connection_id=message.business_connection_id,
                chat_id=message.chat.id,
                telegram_message_id=message.message_id,
                old_version=versions.old.version_number if versions.old else None,
                new_version=versions.new.version_number,
                had_original=versions.old is not None,
                notification_enabled=app_settings.notify_on_edit,
            )

        if owner is not None and app_settings.notify_on_edit:
            sender_name = updated_message.sender.display_name if updated_message.sender else "Kontakt"
            if not is_active(access):
                await message.bot.send_message(
                    chat_id=owner.telegram_id,
                    text=(f"✏️ <b>{escape(sender_name)}</b> xabari tahrirlandi.\n\n"
                          "🔒 To'liq oldingi va yangi mazmunni ko'rish uchun <b>PRO</b> oling."),
                )
                return
            await message.bot.send_message(chat_id=owner.telegram_id, text=text)
            if versions.old and versions.old.media_type and versions.old.media_file_id:
                await _send_archived_media(message.bot, owner.telegram_id, versions.old.media_type, versions.old.media_file_id, caption=f"✏️ Oldin • #{updated_message.id} • V{versions.old.version_number}")
            if versions.new.media_type and versions.new.media_file_id:
                await _send_archived_media(message.bot, owner.telegram_id, versions.new.media_type, versions.new.media_file_id, caption=f"✏️ Keyin • #{updated_message.id} • V{versions.new.version_number}")
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "business_message_edit_capture_failed",
            error=str(exc),
            business_connection_id=getattr(message, "business_connection_id", None),
            chat_id=getattr(getattr(message, "chat", None), "id", None),
            telegram_message_id=getattr(message, "message_id", None),
        )


@router.deleted_business_messages()
async def on_deleted_business_messages(event: BusinessMessagesDeleted) -> None:
    try:
        if event.chat.type != "private":
            return

        owner_id = await _resolve_owner_id(event.business_connection_id, getattr(event, "bot", None))
        if owner_id is None:
            return
        async with session_scope() as session:
            owner = await OwnerRepository(session).get_by_id(owner_id)
            access = await session.scalar(select(AccessGrant).where(AccessGrant.telegram_user_id == owner.telegram_id)) if owner else None
        if owner is None:
            return

        message_ids = list(dict.fromkeys(event.message_ids))
        if not message_ids:
            return

        async with session_scope() as session:
            results = await capture_deletions(
                session,
                owner_id,
                message_ids,
                chat_id_hint=event.chat.id,
            )
            settings_repo = SettingsRepository(session)
            app_settings = await settings_repo.get(owner_id)
            owner_repo = OwnerRepository(session)
            owner = await owner_repo.get_by_id(owner_id)

            texts = (
                [format_deleted_detail(r.message, _TZ, ambiguous=r.ambiguous) for r in results]
                if app_settings.notify_on_delete
                else []
            )

            logger.info(
                "business_deletions_processed",
                owner_id=owner_id,
                business_connection_id=event.business_connection_id,
                chat_id=event.chat.id,
                requested_count=len(message_ids),
                captured_count=len(results),
                notification_enabled=app_settings.notify_on_delete,
            )

        if owner is not None:
            # SECURITY RULE: deletion notifications have exactly ONE recipient:
            # the Business-account owner who granted this business_connection.
            # Telegram does not provide a separate delete-actor user id in this
            # update, so we must never infer or notify the sender/actor.
            recipient_id = owner.telegram_id
            for result, text in zip(results, texts):
                m = result.message

                # If the archived message was sent by the owner, the owner is the
                # sender and recipient. Do not send a self-notification.
                if m.sender is not None and m.sender.telegram_id == recipient_id:
                    logger.info(
                        "self_sent_message_deletion_notification_suppressed",
                        owner_id=owner.id,
                        owner_telegram_id=recipient_id,
                        message_id=m.id,
                    )
                    continue

                if not is_active(access):
                    sender_name = m.sender.display_name if m.sender else "Kontakt"
                    await event.bot.send_message(
                        chat_id=recipient_id,
                        text=(f"🗑 <b>{escape(sender_name)}</b> xabari o'chirildi.\n\n"
                              "🔒 Xabarni ko'rish uchun <b>PRO</b> oling."),
                    )
                    continue

                await event.bot.send_message(chat_id=recipient_id, text=text)
                if m.media_type and m.media_file_id:
                    await _send_archived_media(
                        event.bot, recipient_id, m.media_type, m.media_file_id,
                        caption=f"🗑 Asl media • #{m.id}"
                    )
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "business_message_deletion_capture_failed",
            error=str(exc),
            business_connection_id=getattr(event, "business_connection_id", None),
            chat_id=getattr(getattr(event, "chat", None), "id", None),
            message_ids=getattr(event, "message_ids", None),
        )
