from __future__ import annotations

import datetime as dt

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import (
    AppSettings,
    DeletionEvent,
    EditEvent,
    Message,
    MessageStatus,
    MessageVersion,
    Owner,
    User,
)


class OwnerRepository:
    """Owners are the people who have connected their own Telegram account
    to this tool. Every other repository's queries are scoped by owner_id
    so that one owner's archive is never visible to another."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_telegram_id(self, telegram_id: int) -> Owner | None:
        result = await self.session.execute(
            select(Owner).where(Owner.telegram_id == telegram_id)
        )
        return result.scalar_one_or_none()

    async def get_by_business_connection_id(
        self, business_connection_id: str
    ) -> Owner | None:
        result = await self.session.execute(
            select(Owner).where(Owner.business_connection_id == business_connection_id)
        )
        return result.scalar_one_or_none()

    async def get_by_id(self, owner_id: int) -> Owner | None:
        result = await self.session.execute(select(Owner).where(Owner.id == owner_id))
        return result.scalar_one_or_none()

    async def create(
        self,
        telegram_id: int,
        business_connection_id: str,
        username: str | None = None,
        first_name: str | None = None,
    ) -> Owner:
        owner = Owner(
            telegram_id=telegram_id,
            business_connection_id=business_connection_id,
            username=username,
            first_name=first_name,
        )
        self.session.add(owner)
        await self.session.flush()
        return owner

    async def list_active(self) -> list[Owner]:
        result = await self.session.execute(select(Owner).where(Owner.is_active.is_(True)))
        return list(result.scalars().all())

    async def deactivate(self, owner_id: int) -> None:
        owner = await self.get_by_id(owner_id)
        if owner is not None:
            owner.is_active = False
            await self.session.flush()

    async def reactivate_with_new_connection(
        self, owner_id: int, business_connection_id: str
    ) -> None:
        """Telegram issues a fresh business_connection_id each time an
        owner reconnects the bot from Settings -> Business -> Chatbots
        (e.g. after having previously disconnected it)."""
        owner = await self.get_by_id(owner_id)
        if owner is not None:
            owner.business_connection_id = business_connection_id
            owner.is_active = True
            owner.last_connected_at = dt.datetime.now(dt.timezone.utc)
            await self.session.flush()

    async def touch_last_connected(self, owner_id: int) -> None:
        owner = await self.get_by_id(owner_id)
        if owner is not None:
            owner.last_connected_at = dt.datetime.now(dt.timezone.utc)
            await self.session.flush()


class UserRepository:
    """Senders encountered across ALL owners' inboxes. This table only ever
    stores public profile info (username/name) a sender already shows
    anyone who messages them on Telegram -- never message content -- so it
    is intentionally shared/global rather than per-owner: it's just a
    display-name lookup, and every actual message row is still strictly
    scoped to the owner who received it."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_or_create(
        self,
        telegram_id: int,
        username: str | None = None,
        first_name: str | None = None,
        last_name: str | None = None,
    ) -> User:
        result = await self.session.execute(
            select(User).where(User.telegram_id == telegram_id)
        )
        user = result.scalar_one_or_none()
        if user is None:
            user = User(
                telegram_id=telegram_id,
                username=username,
                first_name=first_name,
                last_name=last_name,
            )
            self.session.add(user)
            await self.session.flush()
        else:
            user.username = username or user.username
            user.first_name = first_name or user.first_name
            user.last_name = last_name or user.last_name
            user.last_seen_at = dt.datetime.now(dt.timezone.utc)
        return user


class MessageRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_telegram_ref(
        self, owner_id: int, chat_id: int, telegram_message_id: int
    ) -> Message | None:
        result = await self.session.execute(
            select(Message)
            .options(selectinload(Message.sender))
            .where(
                Message.owner_id == owner_id,
                Message.chat_id == chat_id,
                Message.telegram_message_id == telegram_message_id,
            )
        )
        return result.scalar_one_or_none()

    async def find_active_by_telegram_message_id(
        self, owner_id: int, telegram_message_id: int, chat_id: int | None = None
    ) -> list[Message]:
        """Used when Telegram's delete event doesn't tell us the chat: find
        all non-deleted messages with this message ID FOR THIS OWNER ONLY,
        optionally narrowed to a known chat. Caller decides how to handle
        >1 candidate (ambiguous)."""
        stmt = (
            select(Message)
            .options(selectinload(Message.sender))
            .where(
                Message.owner_id == owner_id,
                Message.telegram_message_id == telegram_message_id,
                Message.status != MessageStatus.DELETED,
            )
        )
        if chat_id is not None:
            stmt = stmt.where(Message.chat_id == chat_id)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def create_captured(
        self,
        owner_id: int,
        chat_id: int,
        chat_title: str | None,
        telegram_message_id: int,
        sender: "User | None",
        text: str | None,
        media_type: str | None,
        media_note: str | None,
        sent_at: dt.datetime,
        media_file_id: str | None = None,
        captured_incomplete: bool = False,
    ) -> tuple[Message, MessageVersion]:
        message = Message(
            owner_id=owner_id,
            chat_id=chat_id,
            chat_title=chat_title,
            telegram_message_id=telegram_message_id,
            sender=sender,  # assign the object directly (not just sender_id) so
            # `.sender` is already populated in-memory -- no lazy-load needed
            # by callers that format this message right after creating it.
            text=text,
            media_type=media_type,
            media_note=media_note,
            media_file_id=media_file_id,
            sent_at=sent_at,
            status=MessageStatus.ACTIVE,
            current_version_number=1,
            captured_incomplete=captured_incomplete,
        )
        self.session.add(message)
        await self.session.flush()

        version = MessageVersion(
            message_id=message.id,
            version_number=1,
            text=text,
            media_type=media_type,
            media_note=media_note,
            media_file_id=media_file_id,
        )
        self.session.add(version)
        await self.session.flush()
        return message, version

    async def add_edit_version(
        self,
        message: Message,
        new_text: str | None,
        new_media_type: str | None,
        new_media_note: str | None,
        edited_at: dt.datetime,
        new_media_file_id: str | None = None,
    ) -> tuple[MessageVersion | None, MessageVersion, EditEvent]:
        """Returns (old_version_or_None, new_version, edit_event) -- version
        objects are returned directly rather than relying on lazy-loading
        `message.versions` later, which is unsafe once the async session
        that created them has moved on."""
        result = await self.session.execute(
            select(MessageVersion)
            .where(MessageVersion.message_id == message.id)
            .order_by(MessageVersion.version_number.desc())
            .limit(1)
        )
        old_version = result.scalar_one_or_none()

        next_version_number = message.current_version_number + 1
        new_version = MessageVersion(
            message_id=message.id,
            version_number=next_version_number,
            text=new_text,
            media_type=new_media_type,
            media_note=new_media_note,
            media_file_id=new_media_file_id,
        )
        self.session.add(new_version)
        await self.session.flush()

        edit_event = EditEvent(
            message_id=message.id,
            old_version_id=old_version.id if old_version else None,
            new_version_id=new_version.id,
            edited_at=edited_at,
        )
        self.session.add(edit_event)

        message.text = new_text
        message.media_type = new_media_type
        message.media_note = new_media_note
        message.media_file_id = new_media_file_id
        message.status = MessageStatus.EDITED
        message.current_version_number = next_version_number
        await self.session.flush()

        return old_version, new_version, edit_event

    async def mark_deleted(
        self,
        message: Message,
        deleted_at: dt.datetime,
        ambiguous: bool = False,
    ) -> DeletionEvent:
        message.status = MessageStatus.DELETED
        message.deleted_at = deleted_at

        deletion_event = DeletionEvent(
            message_id=message.id,
            telegram_message_id=message.telegram_message_id,
            chat_id=message.chat_id,
            chat_id_ambiguous=ambiguous,
            deleted_at=deleted_at,
        )
        self.session.add(deletion_event)
        await self.session.flush()
        return deletion_event

    async def list_incoming(self, owner_id: int, limit: int = 20) -> list[Message]:
        result = await self.session.execute(
            select(Message)
            .options(selectinload(Message.sender))
            .where(Message.owner_id == owner_id)
            .order_by(Message.sent_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def list_edited(self, owner_id: int, limit: int = 20) -> list[Message]:
        result = await self.session.execute(
            select(Message)
            .options(selectinload(Message.sender))
            .where(Message.owner_id == owner_id, Message.status == MessageStatus.EDITED)
            .order_by(Message.updated_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def list_deleted(self, owner_id: int, limit: int = 20) -> list[Message]:
        result = await self.session.execute(
            select(Message)
            .options(selectinload(Message.sender))
            .where(Message.owner_id == owner_id, Message.status == MessageStatus.DELETED)
            .order_by(Message.deleted_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def search(self, owner_id: int, query: str, limit: int = 20) -> list[Message]:
        """Simple case-insensitive substring search across current message
        text and all historical version text, scoped to one owner -- good
        enough for a personal tool's data volume."""
        needle = f"%{query.lower()}%"
        stmt = (
            select(Message)
            .options(selectinload(Message.sender))
            .join(MessageVersion, MessageVersion.message_id == Message.id, isouter=True)
            .where(
                Message.owner_id == owner_id,
                or_(
                    Message.text.ilike(needle),
                    MessageVersion.text.ilike(needle),
                ),
            )
            .order_by(Message.sent_at.desc())
            .distinct()
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().unique().all())

    async def get_versions(self, owner_id: int, message_id: int) -> list[MessageVersion]:
        """Joins back through Message so an owner can never pull another
        owner's version history just by guessing a message_id."""
        stmt = (
            select(MessageVersion)
            .join(Message, Message.id == MessageVersion.message_id)
            .where(Message.owner_id == owner_id, MessageVersion.message_id == message_id)
            .order_by(MessageVersion.version_number)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())


class SettingsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, owner_id: int) -> AppSettings:
        result = await self.session.execute(
            select(AppSettings).where(AppSettings.owner_id == owner_id)
        )
        settings_row = result.scalar_one_or_none()
        if settings_row is None:
            settings_row = AppSettings(owner_id=owner_id)
            self.session.add(settings_row)
            await self.session.flush()
        return settings_row

    async def update(
        self,
        owner_id: int,
        notify_on_edit: bool | None = None,
        notify_on_delete: bool | None = None,
    ) -> AppSettings:
        settings_row = await self.get(owner_id)
        if notify_on_edit is not None:
            settings_row.notify_on_edit = notify_on_edit
        if notify_on_delete is not None:
            settings_row.notify_on_delete = notify_on_delete
        await self.session.flush()
        return settings_row
