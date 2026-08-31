from __future__ import annotations

from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject

from app.database import session_scope
from app.repositories import OwnerRepository
from app.models import AccessGrant
from sqlalchemy import select
import datetime as dt
from app.utils.logging_setup import get_logger
from app.config import settings
from app.access import is_active

logger = get_logger(__name__)

# Commands usable before an account is connected -- everything else (the
# archive menu) requires a connected Owner row.
_PRE_CONNECT_ALLOWED_COMMANDS = {"/start", "/help", "/status", "/buy", "/payment", "/admin"}


class MultiUserAuthMiddleware(BaseMiddleware):
    """Looks up the requester's own Owner row (by their Telegram user id)
    and injects `owner_id` into handler data. Each Telegram user only ever
    sees data tied to their OWN Owner row.

    Connecting an account happens entirely outside this bot's control --
    the owner does it from their own Telegram Settings -> Business ->
    Chatbots screen, which triggers a `business_connection` update handled
    in app/bot/business_handlers.py. This middleware only ever reads that
    resulting state; it never grants access itself.
    """

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if user is None:
            return None

        text = getattr(event, "text", None) or ""
        command = text.split()[0] if text else ""
        callback_data = getattr(event, "data", None) or ""
        is_payment_media = bool(getattr(event, "photo", None) or getattr(event, "document", None))

        async with session_scope() as session:
            owner_repo = OwnerRepository(session)
            owner = await owner_repo.get_by_telegram_id(user.id)

        if owner is not None and owner.is_active:
            data["owner_id"] = owner.id
            data["owner_telegram_id"] = owner.telegram_id
            if user.id in settings.admin_ids:
                return await handler(event, data)
            async with session_scope() as session:
                access = await session.scalar(select(AccessGrant).where(AccessGrant.telegram_user_id == user.id))
            if is_active(access):
                data["access_active"] = True
                data["access_until"] = access.expires_at
                return await handler(event, data)
            data["access_active"] = False
            if command in _PRE_CONNECT_ALLOWED_COMMANDS:
                return await handler(event, data)
            await event.answer("🔒 Access faol emas. /buy orqali tarifni sotib oling.") if hasattr(event, "answer") else None
            return None

        data["owner_id"] = None
        if command in _PRE_CONNECT_ALLOWED_COMMANDS or callback_data.startswith(("pay:", "admin:")) or is_payment_media:
            return await handler(event, data)

        logger.info("unconnected_user_blocked", telegram_id=user.id)
        return None
