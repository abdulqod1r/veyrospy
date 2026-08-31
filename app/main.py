"""
tg-msg-audit entrypoint (Business Bot edition).

Run with:
    python -m app.main

A single aiogram bot handles everything:
  - Owners connect/disconnect entirely from their own Telegram Settings ->
    Business -> Chatbots screen -- no phone number, code, or password is
    ever entered into this bot.
  - The same bot receives business_message / edited_business_message /
    deleted_business_messages updates for every connected owner and routes
    each one to that owner's own archive (see app/bot/business_handlers.py).
  - The same bot also serves the menu/search UI, scoped per requester.

This is significantly simpler than a per-owner Telethon session manager:
one bot process, one set of credentials (BOT_TOKEN), no session files.
"""
from __future__ import annotations

import asyncio

from app.bot.bot import build_bot_and_dispatcher
from app.config import settings
from app.database import engine, init_models
from app.utils.logging_setup import configure_logging, get_logger

logger = get_logger(__name__)


async def main() -> None:
    configure_logging()

    if not settings.bot_token:
        raise RuntimeError(
            "BOT_TOKEN is not set. Copy .env.example to .env and fill it in."
        )

    if settings.database_url.startswith("sqlite"):
        await init_models()
        logger.info("sqlite_tables_created")

    bot, dispatcher = build_bot_and_dispatcher()

    # Be explicit about Business Bot update types. This avoids relying on
    # framework/router auto-discovery and makes edit/delete delivery visible
    # in startup logs.
    allowed_updates = dispatcher.resolve_used_update_types()
    logger.info(
        "tg_msg_audit_started",
        allowed_updates=sorted(allowed_updates),
    )
    try:
        await bot.delete_webhook(drop_pending_updates=False)
        await dispatcher.start_polling(bot, allowed_updates=allowed_updates)
    finally:
        await bot.session.close()
        await engine.dispose()
        logger.info("tg_msg_audit_shutdown_complete")


if __name__ == "__main__":
    asyncio.run(main())
