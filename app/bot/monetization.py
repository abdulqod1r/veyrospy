from __future__ import annotations

import datetime as dt
from typing import Final

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy import select

from app.config import settings
from app.access import as_utc, utc_now
from app.database import session_scope
from app.models import AccessGrant, Payment, PaymentStatus

router = Router(name="monetization")

class PaymentState(StatesGroup):
    waiting_proof = State()


def _fmt_amount(amount: int) -> str:
    return f"{amount:,}".replace(",", " ")


def buy_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"💳 {settings.plan_name} — {_fmt_amount(settings.plan_price)} {settings.plan_currency}", callback_data="pay:buy")],
        [InlineKeyboardButton(text="❌ Bekor qilish", callback_data="pay:cancel")],
    ])


def review_kb(payment_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ APPROVE", callback_data=f"pay:approve:{payment_id}"),
        InlineKeyboardButton(text="❌ REJECT", callback_data=f"pay:reject:{payment_id}"),
    ]])


def admin_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📊 Dashboard", callback_data="admin:stats")],
        [InlineKeyboardButton(text="⏳ Pending payments", callback_data="admin:pending")],
        [InlineKeyboardButton(text="👥 Active access", callback_data="admin:access")],
        [InlineKeyboardButton(text="🔄 Refresh", callback_data="admin:stats")],
    ])


def is_admin(user_id: int | None) -> bool:
    return user_id is not None and user_id in settings.admin_ids


@router.message(Command("buy"))
@router.message(Command("payment"))
async def cmd_buy(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        f"💳 <b>{settings.plan_name}</b>\n\n"
        f"Narx: <b>{_fmt_amount(settings.plan_price)} {settings.plan_currency}</b>\n"
        f"Muddat: <b>{settings.plan_days} kun</b>\n\n"
        f"{settings.payment_instructions}\n\n"
        "To'lov qilgach, chek yoki screenshot yuboring.",
        reply_markup=buy_kb(),
    )


@router.callback_query(F.data == "pay:buy")
async def start_payment(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(PaymentState.waiting_proof)
    await callback.message.answer(
        "📸 Endi to'lov chek/screenshotini <b>rasm</b> yoki <b>document</b> sifatida yuboring.\n\n"
        "Bot uni adminlarga tekshirish uchun yuboradi."
    )
    await callback.answer()


@router.callback_query(F.data == "pay:cancel")
async def cancel_payment(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.message.answer("❌ To'lov jarayoni bekor qilindi.")
    await callback.answer()


@router.message(PaymentState.waiting_proof)
async def receive_payment_proof(message: Message, state: FSMContext) -> None:
    file_id = None
    kind = None
    if message.photo:
        file_id = message.photo[-1].file_id
        kind = "photo"
    elif message.document:
        file_id = message.document.file_id
        kind = "document"
    if not file_id:
        await message.answer("⚠️ Faqat screenshotni rasm yoki document qilib yuboring.")
        return

    async with session_scope() as session:
        payment = Payment(
            telegram_user_id=message.from_user.id,
            username=message.from_user.username,
            first_name=message.from_user.first_name,
            plan=settings.plan_name.lower(),
            amount=settings.plan_price,
            currency=settings.plan_currency,
            proof_file_id=file_id,
            proof_kind=kind,
            status=PaymentStatus.PENDING,
        )
        session.add(payment)
        await session.flush()
        payment_id = payment.id

    await state.clear()
    await message.answer("✅ Screenshot qabul qilindi. Admin tekshiruvini kuting.")

    text = (
        f"💰 <b>Yangi payment #{payment_id}</b>\n\n"
        f"👤 User: {message.from_user.full_name}\n"
        f"🆔 Telegram ID: <code>{message.from_user.id}</code>\n"
        f"🔗 Username: @{message.from_user.username if message.from_user.username else '—'}\n"
        f"📦 Plan: {settings.plan_name}\n"
        f"💵 Amount: {_fmt_amount(settings.plan_price)} {settings.plan_currency}\n"
        f"⏳ Status: PENDING"
    )
    for admin_id in settings.admin_ids:
        try:
            if kind == "photo":
                await message.bot.send_photo(admin_id, file_id, caption=text, reply_markup=review_kb(payment_id))
            else:
                await message.bot.send_document(admin_id, file_id, caption=text, reply_markup=review_kb(payment_id))
        except Exception:
            # One admin being unreachable must not break the payment record.
            pass


@router.message(Command("myid"))
async def cmd_myid(message: Message) -> None:
    await message.answer(f"🆔 Sizning Telegram ID: <code>{message.from_user.id}</code>")


@router.message(Command("admin"))
async def cmd_admin(message: Message) -> None:
    if not is_admin(message.from_user.id):
        await message.answer(
            "⛔ Admin huquqi yo'q.\n\n"
            "Admin ID ni tekshirish: /myid\n"
            "Keyin .env → ADMIN_TELEGRAM_IDS ga ID ni yozing va botni restart qiling."
        )
        return
    admins = ", ".join(str(x) for x in sorted(settings.admin_ids)) or "YO'Q"
    await message.answer(
        "🛠 <b>Admin Panel</b>\n\n"
        f"Sizning ID: <code>{message.from_user.id}</code>\n"
        f"Adminlar: <code>{admins}</code>",
        reply_markup=admin_menu(),
    )


@router.callback_query(F.data == "admin:stats")
async def admin_stats(callback: CallbackQuery) -> None:
    if not is_admin(callback.from_user.id):
        await callback.answer("Access denied", show_alert=True)
        return
    now = dt.datetime.now(dt.timezone.utc)
    async with session_scope() as session:
        payments = list((await session.execute(select(Payment))).scalars().all())
        access = list((await session.execute(select(AccessGrant))).scalars().all())
    pending_count = sum(1 for p in payments if p.status == PaymentStatus.PENDING)
    approved_count = sum(1 for p in payments if p.status == PaymentStatus.APPROVED)
    active_paid = sum(1 for a in access if as_utc(a.expires_at) > now and a.plan.lower() != "trial")
    active_trial = sum(1 for a in access if as_utc(a.expires_at) > now and a.plan.lower() == "trial")
    revenue = sum(p.amount for p in payments if p.status == PaymentStatus.APPROVED)
    await callback.message.answer(
        "📊 <b>Dashboard</b>\n\n"
        f"👥 Access records: <b>{len(access)}</b>\n"
        f"🎁 Active trial: <b>{active_trial}</b>\n"
        f"💎 Active PRO: <b>{active_paid}</b>\n"
        f"⏳ Pending payments: <b>{pending_count}</b>\n"
        f"✅ Approved payments: <b>{approved_count}</b>\n"
        f"💰 Revenue: <b>{_fmt_amount(revenue)} {settings.plan_currency}</b>",
        reply_markup=admin_menu(),
    )
    await callback.answer()


@router.callback_query(F.data == "admin:pending")
async def admin_pending(callback: CallbackQuery) -> None:
    if not is_admin(callback.from_user.id):
        await callback.answer("Access denied", show_alert=True)
        return
    async with session_scope() as session:
        rows = list((await session.execute(select(Payment).where(Payment.status == PaymentStatus.PENDING).order_by(Payment.created_at.asc()).limit(20))).scalars().all())
    if not rows:
        await callback.message.answer("⏳ Pending payment yo'q.")
        await callback.answer()
        return
    await callback.message.answer(f"⏳ Pending: {len(rows)} ta")
    for p in rows:
        text = (f"💰 <b>Payment #{p.id}</b>\n👤 {p.first_name or ''} @{p.username or '—'}\n"
                f"🆔 <code>{p.telegram_user_id}</code>\n📦 {p.plan}\n💵 {_fmt_amount(p.amount)} {p.currency}")
        try:
            if p.proof_kind == "photo":
                await callback.bot.send_photo(callback.from_user.id, p.proof_file_id, caption=text, reply_markup=review_kb(p.id))
            else:
                await callback.bot.send_document(callback.from_user.id, p.proof_file_id, caption=text, reply_markup=review_kb(p.id))
        except Exception:
            await callback.message.answer(text + "\n⚠️ Screenshotni Telegram qayta bera olmadi.", reply_markup=review_kb(p.id))
    await callback.answer()


async def _review_payment(callback: CallbackQuery, payment_id: int, approved: bool) -> None:
    if not is_admin(callback.from_user.id):
        await callback.answer("Access denied", show_alert=True)
        return
    async with session_scope() as session:
        payment = await session.get(Payment, payment_id)
        if payment is None:
            await callback.answer("Payment topilmadi", show_alert=True)
            return
        if payment.status != PaymentStatus.PENDING:
            await callback.answer(f"Allaqachon {payment.status.value}", show_alert=True)
            return
        payment.status = PaymentStatus.APPROVED if approved else PaymentStatus.REJECTED
        payment.reviewed_by = callback.from_user.id
        payment.reviewed_at = dt.datetime.now(dt.timezone.utc)
        if approved:
            access = await session.scalar(select(AccessGrant).where(AccessGrant.telegram_user_id == payment.telegram_user_id))
            now = dt.datetime.now(dt.timezone.utc)
            if access and access.plan.lower() != "trial" and as_utc(access.expires_at) > now:
                base = access.expires_at
            else:
                base = now
            expires = base + dt.timedelta(days=settings.plan_days)
            if access is None:
                access = AccessGrant(telegram_user_id=payment.telegram_user_id, plan=payment.plan, expires_at=expires, granted_by=callback.from_user.id, payment_id=payment.id)
                session.add(access)
            else:
                access.plan = payment.plan
                access.expires_at = expires
                access.granted_by = callback.from_user.id
                access.payment_id = payment.id
        status_text = "✅ APPROVED" if approved else "❌ REJECTED"
    try:
        if approved:
            await callback.bot.send_message(payment.telegram_user_id, f"🎉 <b>To'lov tasdiqlandi!</b>\n\n✅ {settings.plan_name} access berildi.\n📅 Muddat: {expires.strftime('%d.%m.%Y %H:%M')} UTC")
        else:
            await callback.bot.send_message(payment.telegram_user_id, "❌ To'lov tasdiqlanmadi. Screenshot/chekni qayta yuboring yoki admin bilan bog'laning.")
    except Exception:
        pass
    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.message.answer(f"Payment #{payment_id}: {status_text}")
    await callback.answer(status_text)


@router.callback_query(F.data.startswith("pay:approve:"))
async def approve_payment(callback: CallbackQuery) -> None:
    await _review_payment(callback, int(callback.data.rsplit(":", 1)[1]), True)


@router.callback_query(F.data.startswith("pay:reject:"))
async def reject_payment(callback: CallbackQuery) -> None:
    await _review_payment(callback, int(callback.data.rsplit(":", 1)[1]), False)


@router.callback_query(F.data == "admin:access")
async def admin_access(callback: CallbackQuery) -> None:
    if not is_admin(callback.from_user.id):
        await callback.answer("Access denied", show_alert=True)
        return
    now = dt.datetime.now(dt.timezone.utc)
    async with session_scope() as session:
        rows = list((await session.execute(
            select(AccessGrant).order_by(AccessGrant.expires_at.desc()).limit(100)
        )).scalars().all())
    rows = [r for r in rows if as_utc(r.expires_at) and as_utc(r.expires_at) > now]
    if not rows:
        await callback.message.answer("👥 Active access yo'q.")
    else:
        lines = [
            f"🟢 <code>{r.telegram_user_id}</code> — {r.plan} — {as_utc(r.expires_at).strftime('%d.%m.%Y %H:%M')}"
            for r in rows[:50]
        ]
        await callback.message.answer("👥 <b>Active access</b>\n\n" + "\n".join(lines))
    await callback.answer()
