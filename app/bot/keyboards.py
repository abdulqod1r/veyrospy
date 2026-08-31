from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from app.config import settings

MAIN_MENU = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="📥 Incoming", callback_data="menu:incoming")],
        [InlineKeyboardButton(text="✏️ Edited", callback_data="menu:edited")],
        [InlineKeyboardButton(text="🗑 Deleted", callback_data="menu:deleted")],
        [InlineKeyboardButton(text="🔎 Search", callback_data="menu:search")],
        [InlineKeyboardButton(text="⚙️ Settings", callback_data="menu:settings")],
        [InlineKeyboardButton(text="📖 Qanday ishlaydi?", url=settings.tutorial_url)],
    ]
)


def settings_menu(notify_on_edit: bool, notify_on_delete: bool) -> InlineKeyboardMarkup:
    edit_label = f"✏️ Tahrir bildirishnomasi: {'✅ Yoqilgan' if notify_on_edit else '❌ O\u2019chirilgan'}"
    delete_label = f"🗑 O'chirish bildirishnomasi: {'✅ Yoqilgan' if notify_on_delete else '❌ O\u2019chirilgan'}"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=edit_label, callback_data="settings:toggle_edit")],
            [InlineKeyboardButton(text=delete_label, callback_data="settings:toggle_delete")],
            [InlineKeyboardButton(text="⬅️ Orqaga", callback_data="menu:root")],
        ]
    )


def message_detail_button(message_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🕘 Tarixni ko'rish", callback_data=f"history:{message_id}"
                )
            ]
        ]
    )
