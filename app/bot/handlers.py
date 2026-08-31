from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message, InlineKeyboardButton, InlineKeyboardMarkup
from aiogram import Bot

from app.bot.keyboards import MAIN_MENU, settings_menu
from app.database import session_scope
from app.access import ensure_trial, is_active, is_paid, as_utc, utc_now
from app.config import settings
from app.repositories import MessageRepository, SettingsRepository
from app.utils.formatting import format_edited_detail, format_incoming_line, format_version_line
from app.utils.timezone import get_default_timezone

router = Router(name="main")

WELCOME_TEXT = (
    "👋 tg-msg-audit\n\n"
    "Bu sizning shaxsiy Telegram hisobingizga kelgan xabarlarni qayd qiladi. "
    "Agar keyinchalik ular tahrirlansa yoki o'chirilsa, avval qo'lga olingan "
    "nusxasini shu yerda ko'rishingiz mumkin.\n\n"
    "🔌 Ulash uchun (telefon raqami yoki parol KERAK EMAS):\n"
    "1. Telegram → Sozlamalar (Settings)\n"
    "2. Business → Chatbots\n"
    "3. Ushbu botning username'ini kiriting\n\n"
    "Shu qadamlardan so'ng, Telegram sizga ruxsat berganingizni tasdiqlaydi "
    "va kuzatuv avtomatik boshlanadi. Holatni tekshirish uchun /status "
    "yuboring.\n\n"
    "🎁 Yangi foydalanuvchi uchun 3 kunlik PRO trial mavjud."
)

NOT_CONNECTED_TEXT = (
    "🔌 Siz hali hisobingizni ulamagansiz.\n\n"
    "Sozlamalar → Business → Chatbots bo'limidan ushbu botni tanlang."
)

LIST_LIMIT = 15


async def _send_media(bot: Bot, chat_id: int, media_type: str | None, file_id: str | None, caption: str | None = None) -> bool:
    """Re-send captured Telegram media by file_id. Returns False if no media.

    Telegram file_ids are deliberately stored instead of local paths, so the
    archive survives Railway/container restarts.
    """
    if not media_type or not file_id:
        return False
    caption = caption or None
    try:
        if media_type == "photo":
            await bot.send_photo(chat_id, file_id, caption=caption)
        elif media_type == "voice":
            await bot.send_voice(chat_id, file_id, caption=caption)
        elif media_type == "video":
            await bot.send_video(chat_id, file_id, caption=caption)
        elif media_type == "video_note":
            await bot.send_video_note(chat_id, file_id)
            if caption:
                await bot.send_message(chat_id, caption)
        elif media_type == "audio":
            await bot.send_audio(chat_id, file_id, caption=caption)
        elif media_type == "document":
            await bot.send_document(chat_id, file_id, caption=caption)
        elif media_type == "animation":
            await bot.send_animation(chat_id, file_id, caption=caption)
        elif media_type == "sticker":
            await bot.send_sticker(chat_id, file_id)
            if caption:
                await bot.send_message(chat_id, caption)
        else:
            return False
        return True
    except Exception:
        return False


async def _send_message_with_media(bot: Bot, chat_id: int, message, text: str) -> None:
    """Send human-readable metadata and then the real archived media."""
    sent = await _send_media(bot, chat_id, message.media_type, message.media_file_id, text if message.media_type != "video_note" and message.media_type != "sticker" else None)
    if not sent:
        await bot.send_message(chat_id, text)



class SearchState(StatesGroup):
    waiting_for_query = State()


@router.message(CommandStart())
@router.message(Command("help"))
async def cmd_start(message: Message, state: FSMContext, owner_id: int | None) -> None:
    await state.clear()
    async with session_scope() as session:
        access = await ensure_trial(session, message.from_user.id)
    if owner_id is None:
        if is_active(access):
            remaining = max(0, int((as_utc(access.expires_at) - utc_now()).total_seconds() // 86400))
            status = f"🎁 Trial faol — taxminan {remaining + 1} kun qoldi." if access.plan == "trial" else "💎 PRO faol."
        else:
            status = "⚠️ Trial tugagan. Premium orqali davom eting."
        await message.answer(WELCOME_TEXT + f"\n\n{status}\n💳 Xarid qilish: /buy")
    else:
        if is_active(access):
            status = "🎁 3 kunlik Trial faol" if access.plan == "trial" else "💎 PRO faol"
        else:
            status = "🔒 Trial tugagan — eventlar keladi, to'liq tarix uchun PRO oling."
        if is_active(access):
            await message.answer(f"{status}\n\n📋 Asosiy menyu:", reply_markup=MAIN_MENU)
        else:
            await message.answer(
                f"{status}\n\n💎 To'liq tarix va media uchun PRO oling.",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="💳 PRO sotib olish", callback_data="pay:buy")],
                    [InlineKeyboardButton(text="📖 Qanday ishlaydi?", url=settings.tutorial_url)],
                ]),
            )


@router.message(Command("status"))
async def cmd_status(message: Message, owner_id: int | None) -> None:
    if owner_id is None:
        await message.answer(NOT_CONNECTED_TEXT)
        return
    await message.answer("✅ Hisobingiz ulangan va xabarlar kuzatilmoqda.")


# --- main menu (only reachable once owner_id is set) -------------------


@router.callback_query(F.data == "menu:root")
async def show_root_menu(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.message.edit_text("📋 Asosiy menyu:", reply_markup=MAIN_MENU)
    await callback.answer()


@router.callback_query(F.data == "menu:incoming")
async def show_incoming(callback: CallbackQuery, owner_id: int) -> None:
    tz = get_default_timezone()
    async with session_scope() as session:
        repo = MessageRepository(session)
        messages = await repo.list_incoming(owner_id, limit=LIST_LIMIT)
        lines = [format_incoming_line(m, tz) for m in messages]

    if not lines:
        await callback.message.answer("📭 Hozircha kelgan xabarlar yo'q.")
    else:
        await callback.message.answer("📥 So'nggi kelgan xabarlar:\n\n" + "\n".join(lines))
        for m in messages:
            if m.media_type and m.media_file_id:
                await _send_media(callback.bot, callback.from_user.id, m.media_type, m.media_file_id, caption=f"#{m.id} • {m.media_type}")
    await callback.answer()


@router.callback_query(F.data == "menu:edited")
async def show_edited(callback: CallbackQuery, owner_id: int) -> None:
    tz = get_default_timezone()
    async with session_scope() as session:
        repo = MessageRepository(session)
        messages = await repo.list_edited(owner_id, limit=LIST_LIMIT)
        blocks: list[str] = []
        for message in messages:
            versions = await repo.get_versions(owner_id, message.id)
            if len(versions) >= 2:
                blocks.append(format_edited_detail(message, versions[-2], versions[-1], tz))
            elif versions:
                blocks.append(format_edited_detail(message, None, versions[-1], tz))

    if not blocks:
        await callback.message.answer("📭 Hozircha tahrirlangan xabarlar yo'q.")
    else:
        for block in blocks:
            await callback.message.answer(block)
        # Re-send every stored version's real media after the textual diff.
        async with session_scope() as session:
            repo2 = MessageRepository(session)
            for message in messages:
                versions2 = await repo2.get_versions(owner_id, message.id)
                for v in versions2:
                    if v.media_type and v.media_file_id:
                        await _send_media(callback.bot, callback.from_user.id, v.media_type, v.media_file_id, caption=f"#{message.id} • V{v.version_number} • {v.media_type}")
    await callback.answer()


@router.callback_query(F.data == "menu:deleted")
async def show_deleted(callback: CallbackQuery, owner_id: int) -> None:
    tz = get_default_timezone()
    async with session_scope() as session:
        repo = MessageRepository(session)
        messages = await repo.list_deleted(owner_id, limit=LIST_LIMIT)
        lines = [format_incoming_line(m, tz) for m in messages]

    if not lines:
        await callback.message.answer("📭 Hozircha o'chirilgan xabarlar yo'q.")
    else:
        await callback.message.answer("🗑 O'chirilgan xabarlar:\n\n" + "\n".join(lines))
        for m in messages:
            if m.media_type and m.media_file_id:
                await _send_media(callback.bot, callback.from_user.id, m.media_type, m.media_file_id, caption=f"🗑 #{m.id} • o'chirilgan media")
    await callback.answer()


@router.callback_query(F.data == "menu:search")
async def prompt_search(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(SearchState.waiting_for_query)
    await callback.message.answer("🔎 Qidiruv so'zini yuboring:")
    await callback.answer()


@router.message(StateFilter(SearchState.waiting_for_query))
async def handle_search_query(message: Message, state: FSMContext, owner_id: int) -> None:
    await state.clear()
    query = (message.text or "").strip()
    if not query:
        await message.answer("⚠️ Bo'sh so'rov. Qaytadan urinib ko'ring.")
        return

    tz = get_default_timezone()
    async with session_scope() as session:
        repo = MessageRepository(session)
        results = await repo.search(owner_id, query, limit=LIST_LIMIT)
        lines = [format_incoming_line(m, tz) for m in results]

    if not lines:
        await message.answer(f"🔍 \"{query}\" bo'yicha hech narsa topilmadi.")
    else:
        await message.answer(f"🔎 \"{query}\" bo'yicha natijalar:\n\n" + "\n".join(lines))
        for m in results:
            if m.media_type and m.media_file_id:
                await _send_media(message.bot, message.chat.id, m.media_type, m.media_file_id, caption=f"#{m.id} • {m.media_type}")


@router.message(Command("search"))
async def cmd_search(message: Message, owner_id: int) -> None:
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("✏️ Foydalanish: <code>/search [so'z]</code>")
        return

    tz = get_default_timezone()
    async with session_scope() as session:
        repo = MessageRepository(session)
        results = await repo.search(owner_id, parts[1], limit=LIST_LIMIT)
        lines = [format_incoming_line(m, tz) for m in results]

    if not lines:
        await message.answer(f"🔍 \"{parts[1]}\" bo'yicha hech narsa topilmadi.")
    else:
        await message.answer(f"🔎 \"{parts[1]}\" bo'yicha natijalar:\n\n" + "\n".join(lines))
        for m in results:
            if m.media_type and m.media_file_id:
                await _send_media(message.bot, message.chat.id, m.media_type, m.media_file_id, caption=f"#{m.id} • {m.media_type}")


@router.message(Command("history"))
async def cmd_history(message: Message, owner_id: int) -> None:
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip().lstrip("#").isdigit():
        await message.answer("✏️ Foydalanish: <code>/history [xabar ID raqami]</code>")
        return

    message_id = int(parts[1].strip().lstrip("#"))
    tz = get_default_timezone()

    async with session_scope() as session:
        repo = MessageRepository(session)
        versions = await repo.get_versions(owner_id, message_id)

    if not versions:
        await message.answer("🔍 Bu ID bo'yicha tarix topilmadi.")
        return

    lines = [f"🕘 Xabar #{message_id} tarixi:\n"]
    for v in versions:
        lines.append(format_version_line(v, tz))

    await message.answer("\n".join(lines))
    for v in versions:
        if v.media_type and v.media_file_id:
            await _send_media(message.bot, message.chat.id, v.media_type, v.media_file_id, caption=f"#{message_id} • V{v.version_number} • {v.media_type}")


@router.callback_query(F.data.startswith("history:"))
async def callback_history(callback: CallbackQuery, owner_id: int) -> None:
    try:
        message_id = int(callback.data.split(":", 1)[1])
    except (ValueError, AttributeError):
        await callback.answer("Noto'g'ri xabar ID", show_alert=True)
        return

    tz = get_default_timezone()
    async with session_scope() as session:
        repo = MessageRepository(session)
        versions = await repo.get_versions(owner_id, message_id)

    if not versions:
        await callback.answer("Bu xabar tarixi topilmadi", show_alert=True)
        return

    lines = [f"🕘 Xabar #{message_id} tarixi:\n"]
    lines.extend(format_version_line(v, tz) for v in versions)
    await callback.message.answer("\n".join(lines))
    for v in versions:
        if v.media_type and v.media_file_id:
            await _send_media(callback.bot, callback.from_user.id, v.media_type, v.media_file_id, caption=f"#{message_id} • V{v.version_number} • {v.media_type}")
    await callback.answer()


@router.callback_query(F.data == "menu:settings")
async def show_settings(callback: CallbackQuery, owner_id: int) -> None:
    async with session_scope() as session:
        repo = SettingsRepository(session)
        settings_row = await repo.get(owner_id)

    await callback.message.edit_text(
        "⚙️ Sozlamalar:",
        reply_markup=settings_menu(settings_row.notify_on_edit, settings_row.notify_on_delete),
    )
    await callback.answer()


@router.callback_query(F.data == "settings:toggle_edit")
async def toggle_edit_notifications(callback: CallbackQuery, owner_id: int) -> None:
    async with session_scope() as session:
        repo = SettingsRepository(session)
        current = await repo.get(owner_id)
        updated = await repo.update(owner_id, notify_on_edit=not current.notify_on_edit)

    await callback.message.edit_text(
        "⚙️ Sozlamalar:",
        reply_markup=settings_menu(updated.notify_on_edit, updated.notify_on_delete),
    )
    await callback.answer("Yangilandi")


@router.callback_query(F.data == "settings:toggle_delete")
async def toggle_delete_notifications(callback: CallbackQuery, owner_id: int) -> None:
    async with session_scope() as session:
        repo = SettingsRepository(session)
        current = await repo.get(owner_id)
        updated = await repo.update(owner_id, notify_on_delete=not current.notify_on_delete)

    await callback.message.edit_text(
        "⚙️ Sozlamalar:",
        reply_markup=settings_menu(updated.notify_on_edit, updated.notify_on_delete),
    )
    await callback.answer("Yangilandi")
