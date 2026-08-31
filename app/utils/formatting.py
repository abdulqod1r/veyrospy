from __future__ import annotations

import datetime as dt
from html import escape
from zoneinfo import ZoneInfo

from app.models import Message, MessageVersion

MAX_PREVIEW_LEN = 500


def _fmt_time(value: dt.datetime, tz: ZoneInfo) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=dt.timezone.utc)
    return value.astimezone(tz).strftime("%d.%m.%Y %H:%M")


def _content_preview(text: str | None, media_type: str | None, media_note: str | None) -> str:
    media_label = None
    if media_type:
        icon_map = {
            "photo": "📷 Rasm",
            "video": "🎥 Video",
            "video_note": "🎥 Video xabar",
            "voice": "🎙 Ovozli xabar",
            "audio": "🎵 Audio",
            "document": "📄 Fayl",
            "sticker": "🧩 Stiker",
            "animation": "🎞 GIF",
        }
        media_label = icon_map.get(media_type, f"📎 {media_type}")
        if media_note:
            media_label += f" ({escape(media_note)})"

    if text:
        raw_preview = text.strip()
        if len(raw_preview) > MAX_PREVIEW_LEN:
            raw_preview = raw_preview[:MAX_PREVIEW_LEN] + "…"
        preview = escape(raw_preview)
        # Media with a caption -- show both, so the archive doesn't silently
        # drop the fact that a photo/video/etc. was attached.
        return f"{media_label}\n{preview}" if media_label else preview

    if media_label:
        return media_label

    return "(bo'sh xabar)"


def format_version_line(version: MessageVersion, tz: ZoneInfo) -> str:
    preview = _content_preview(version.text, version.media_type, version.media_note)
    return f"V{version.version_number} [{_fmt_time(version.captured_at, tz)}]:\n{preview}"


def format_incoming_line(message: Message, tz: ZoneInfo) -> str:
    sender = message.sender.display_name if message.sender else "Noma'lum"
    preview = _content_preview(message.text, message.media_type, message.media_note)
    status_icon = {"active": "📥", "edited": "✏️", "deleted": "🗑"}.get(message.status, "📥")
    time_str = _fmt_time(message.sent_at, tz)
    return f"{status_icon} #{message.id} [{time_str}] {escape(sender)}: {preview}"


def format_edited_detail(
    message: Message, old_version: MessageVersion | None, new_version: MessageVersion, tz: ZoneInfo
) -> str:
    sender = message.sender.display_name if message.sender else "Noma'lum"
    chat = escape(message.chat_title) if message.chat_title else str(message.chat_id)
    old_text = _content_preview(
        old_version.text if old_version else None,
        old_version.media_type if old_version else None,
        old_version.media_note if old_version else None,
    ) if old_version else "(dastlabki nusxa yo'q -- xabar tahrirlangandan keyin qo'lga olindi)"
    new_text = _content_preview(new_version.text, new_version.media_type, new_version.media_note)

    return (
        f"✏️ TAHRIRLANDI\n\n"
        f"👤 {escape(sender)}\n"
        f"💬 {chat}\n\n"
        f"Oldin:\n{old_text}\n\n"
        f"Keyin:\n{new_text}\n\n"
        f"🕐 {_fmt_time(new_version.captured_at, tz)}"
    )


def format_deleted_detail(message: Message, tz: ZoneInfo, ambiguous: bool = False) -> str:
    sender = message.sender.display_name if message.sender else "Noma'lum"
    chat = escape(message.chat_title) if message.chat_title else str(message.chat_id)
    content = _content_preview(message.text, message.media_type, message.media_note)
    deleted_time = _fmt_time(message.deleted_at, tz) if message.deleted_at else "-"

    text = (
        f"🗑 O'CHIRILDI\n\n"
        f"👤 {escape(sender)}\n"
        f"💬 {chat}\n\n"
        f"Asl xabar:\n{content}\n\n"
        f"🕐 O'chirilgan vaqt: {deleted_time}"
    )
    if ambiguous:
        text += (
            "\n\n⚠️ Eslatma: Telegram bu xabar qaysi chatda o'chirilganini "
            "aniq bermadi (bu Telegram protokolining shaxsiy chatlar uchun "
            "ma'lum cheklovi). Chat eng yaqin mos yozuv asosida taxminiy "
            "aniqlandi."
        )
    return text
