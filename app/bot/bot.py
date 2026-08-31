from __future__ import annotations

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

from app.bot.business_handlers import router as business_router
from app.bot.handlers import router
from app.bot.middlewares import MultiUserAuthMiddleware
from app.bot.monetization import router as monetization_router
from app.config import settings


def build_bot_and_dispatcher() -> tuple[Bot, Dispatcher]:
    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dispatcher = Dispatcher(storage=MemoryStorage())
    dispatcher.message.middleware(MultiUserAuthMiddleware())
    dispatcher.callback_query.middleware(MultiUserAuthMiddleware())
    # Business Bot updates (connection grants + captured messages) need no
    # auth middleware -- they're inherently scoped by Telegram's own
    # business_connection_id, verified inside business_handlers.py itself.
    dispatcher.include_router(business_router)
    dispatcher.include_router(monetization_router)
    dispatcher.include_router(router)
    return bot, dispatcher
