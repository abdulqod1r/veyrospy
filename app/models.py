from __future__ import annotations

import datetime as dt
import enum

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def _utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


class MessageStatus(str, enum.Enum):
    ACTIVE = "active"
    EDITED = "edited"
    DELETED = "deleted"


class Owner(Base):
    """A person who has connected this bot to their Telegram account via
    Telegram's own official "Business Chatbots" feature (Settings ->
    Business -> Chatbots -> type the bot's username).

    This requires NO phone number, login code, or password from the
    user -- Telegram itself issues a `business_connection` update to the
    bot once the owner grants access through their own Settings screen.
    We only ever store the resulting `business_connection_id` (a Telegram-
    issued token identifying that grant, revocable by the owner at any
    time from the same Settings screen) and the owner's own telegram_id.

    Every Owner's captured data (messages, versions, events, settings) is
    strictly scoped to that Owner's own `id` -- no query in this codebase
    is allowed to return another Owner's rows.
    """

    __tablename__ = "owners"

    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)
    username: Mapped[str | None] = mapped_column(String(255), nullable=True)
    first_name: Mapped[str | None] = mapped_column(String(255), nullable=True)

    business_connection_id: Mapped[str] = mapped_column(String(255), unique=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    """False once the owner disconnects the bot from Settings -> Business
    -> Chatbots -- Telegram notifies us via a `business_connection` update
    with is_enabled=False, and no new data is collected after that, but
    existing archived data is preserved until they explicitly request
    deletion."""

    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )
    last_connected_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )


class User(Base):
    """A Telegram user encountered as the sender of a captured message.

    This is NOT the tool's owner -- the owner connects their own account
    via Telegram's Business Chatbots feature (see the Owner model); this
    table just records who sent each captured incoming message, for
    display purposes.
    """

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)
    username: Mapped[str | None] = mapped_column(String(255), nullable=True)
    first_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_name: Mapped[str | None] = mapped_column(String(255), nullable=True)

    first_seen_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )
    last_seen_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )

    @property
    def display_name(self) -> str:
        if self.username:
            return f"@{self.username}"
        name = " ".join(filter(None, [self.first_name, self.last_name]))
        return name or str(self.telegram_id)


class Message(Base):
    """The current known state of one captured incoming message.

    Only ever created from a message we actually received -- never
    reconstructed after the fact. `telegram_message_id` + `chat_id` together
    uniquely identify a message on Telegram's side and are used to correlate
    later edit/delete events back to this row.
    """

    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint(
            "owner_id", "chat_id", "telegram_message_id", name="uq_owner_chat_message"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(
        ForeignKey("owners.id", ondelete="CASCADE"), index=True
    )

    chat_id: Mapped[int] = mapped_column(BigInteger, index=True)
    chat_title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    telegram_message_id: Mapped[int] = mapped_column(BigInteger, index=True)

    sender_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    sender: Mapped["User | None"] = relationship()

    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    media_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    media_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    media_file_id: Mapped[str | None] = mapped_column(String(1024), nullable=True)

    sent_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[MessageStatus] = mapped_column(
        String(20), default=MessageStatus.ACTIVE, index=True
    )
    current_version_number: Mapped[int] = mapped_column(Integer, default=1)

    captured_incomplete: Mapped[bool] = mapped_column(Boolean, default=False)
    """True if this row was first created from an EDIT event because we never
    saw the original message (e.g. the tool started after it was sent) --
    means there is no genuine 'before' version, only what we saw at capture
    time. Never fabricated; always explicit."""

    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )
    deleted_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    versions: Mapped[list["MessageVersion"]] = relationship(
        back_populates="message",
        cascade="all, delete-orphan",
        order_by="MessageVersion.version_number",
    )


class MessageVersion(Base):
    """One captured snapshot of a message's content, at a point in time.

    Version 1 is always what we captured when the message first arrived.
    Version 2+ are captured only when Telegram reports an edit.
    """

    __tablename__ = "message_versions"

    id: Mapped[int] = mapped_column(primary_key=True)
    message_id: Mapped[int] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"), index=True
    )
    version_number: Mapped[int] = mapped_column(Integer)

    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    media_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    media_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    media_file_id: Mapped[str | None] = mapped_column(String(1024), nullable=True)

    captured_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )

    message: Mapped["Message"] = relationship(back_populates="versions")


class EditEvent(Base):
    """Records that an edit happened, linking the old -> new version pair."""

    __tablename__ = "edit_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    message_id: Mapped[int] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"), index=True
    )
    old_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("message_versions.id"), nullable=True
    )
    new_version_id: Mapped[int] = mapped_column(ForeignKey("message_versions.id"))

    edited_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )


class DeletionEvent(Base):
    """Records that a captured message was deleted.

    `chat_id_ambiguous` is set True when Telegram's own delete update did not
    include which chat the deletion happened in (a known protocol-level gap
    for private chats/small groups) and we had to resolve it via best-effort
    matching against locally stored (chat_id, telegram_message_id) pairs.
    """

    __tablename__ = "deletion_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    message_id: Mapped[int] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"), index=True
    )
    telegram_message_id: Mapped[int] = mapped_column(BigInteger)
    chat_id: Mapped[int] = mapped_column(BigInteger)
    chat_id_ambiguous: Mapped[bool] = mapped_column(Boolean, default=False)

    deleted_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )


class AppSettings(Base):
    """Per-owner notification preferences. One row per Owner (unique on
    owner_id), created lazily on first access."""

    __tablename__ = "settings"

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(
        ForeignKey("owners.id", ondelete="CASCADE"), unique=True, index=True
    )

    notify_on_edit: Mapped[bool] = mapped_column(Boolean, default=True)
    notify_on_delete: Mapped[bool] = mapped_column(Boolean, default=True)

    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


class PaymentStatus(str, enum.Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class Payment(Base):
    """Manual payment proof submitted by a Telegram user. The screenshot is
    kept as a Telegram file_id so Railway/container restarts do not destroy it."""

    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_user_id: Mapped[int] = mapped_column(BigInteger, index=True)
    username: Mapped[str | None] = mapped_column(String(255), nullable=True)
    first_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    plan: Mapped[str] = mapped_column(String(50), default="pro")
    amount: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(10), default="UZS")
    proof_file_id: Mapped[str] = mapped_column(String(512))
    proof_kind: Mapped[str] = mapped_column(String(20), default="photo")
    status: Mapped[PaymentStatus] = mapped_column(String(20), default=PaymentStatus.PENDING, index=True)
    reviewed_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    reviewed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class AccessGrant(Base):
    """Paid access keyed by Telegram user id. This intentionally works even
    before the user connects Telegram Business, so purchase and connection
    can happen in either order."""

    __tablename__ = "access_grants"

    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_user_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)
    plan: Mapped[str] = mapped_column(String(50), default="pro")
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    granted_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    payment_id: Mapped[int | None] = mapped_column(ForeignKey("payments.id"), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)
