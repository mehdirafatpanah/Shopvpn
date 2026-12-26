# -*- coding: utf-8 -*-
"""هندلرهای سبد خرید در ربات."""
import asyncio
import logging

from aiogram import F
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

import cart
import payment_delivery
from i18n import tr
from states import BuyFlow

logger = logging.getLogger("cart_user")


PAGE_SIZE = 5


class CartFlow(StatesGroup):
    waiting_code = State()
    waiting_name = State()


def _btn(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=tr(text), callback_data=data)


async def _show(message: Message, text: str, markup=None):
    try:
        await message.edit_text(text, reply_markup=markup)
    except Exception:
        await message.answer(text, reply_markup=markup)


def register_cart_handlers(router, db, payment_kb, notify_admins):
    async def render(user_id: int, code: str = None, page: int = 0):
        q = await asyncio.to_thread(cart.quote, db, user_id, code)
        if not q["lines"]:
            return tr("🛒 سبد خرید شما خالی است."), InlineKeyboardMarkup(
                inline_keyboard=[[_btn("🛍 مشاهده‌ی محصولات", "back_categories")]])
        text, rows = tr("🛒 سبد خرید") + "\n\n", []
        pages = (len(q["lines"]) - 1) // PAGE_SIZE + 1
        page = max(0, min(page, pages - 1))
        for n, line in enumerate(q["lines"], start=1):
            pid = line["product_id"]
            detail = f"⛔️ {line['error']}" if line["error"] else f"{line['total']:,} {tr('تومان')}"
            if line["users"]:
                detail += f" | 👥 {line['users']}"
            if line["name_suffix"]:
                detail += f" | ✏️ {line['name_suffix']}"
            text += f"{n}) {line['name']} × {line['quantity']}\n    {detail}\n"
            if not (page * PAGE_SIZE < n <= (page + 1) * PAGE_SIZE):
                continue
            rows.append([_btn("➖", f"cart_dec:{pid}"),
                         InlineKeyboardButton(text=f"{n}) × {line['quantity']}", callback_data="noop"),
                         _btn("➕", f"cart_inc:{pid}"), _btn("🗑", f"cart_del:{pid}")])
            options = []
            if line["can_name"]:
                options.append(_btn(f"✏️ نام ({n})", f"cart_name:{pid}"))
            if line["max_users"]:
                options.append(_btn(f"👥 کاربر ({n})", f"cart_users:{pid}"))
            if options:
                rows.append(options)
        if pages > 1:
            rows.append([_btn("⬅️", f"cart_page:{(page - 1) % pages}"),
                         InlineKeyboardButton(text=f"{page + 1}/{pages}", callback_data="noop"),
                         _btn("➡️", f"cart_page:{(page + 1) % pages}")])
        if q["tier_discount"]:
            text += "\n" + tr(f"🏅 تخفیف سطح: {q['tier_discount']:,} تومان")
        if q["discount"]:
            text += "\n" + tr(f"🎟 تخفیف کد «{code}»: {q['discount']:,} تومان")
        elif q["discount_error"]:
            text += f"\n⚠️ {tr(q['discount_error'])}"
        text += "\n" + tr(f"💰 مبلغ قابل پرداخت: {q['payable']:,} تومان")
        rows.append([_btn("✅ ادامه و پرداخت", "cart_pay")])
        rows.append([_btn("🎟 کد تخفیف", "cart_code"), _btn("🧹 خالی کردن سبد", "cart_clear")])
        rows.append([_btn("🛍 ادامه‌ی خرید", "back_categories")])
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    async def refresh(call: CallbackQuery, state: FSMContext):
        data = await state.get_data()
        await _show(call.message, *await render(call.from_user.id, data.get("cart_code"), data.get("cart_page", 0)))

    @router.callback_query(F.data.startswith("cart_add:"))
    async def cb_add(call: CallbackQuery, state: FSMContext):
        _, product_id, quantity = call.data.split(":")
        try:
            data = await state.get_data()
            users = data.get("buy_users") if data.get("buy_users_pid") == int(product_id) else 0
            await asyncio.to_thread(cart.add, db, call.from_user.id, int(product_id), int(quantity), int(users or 0))
        except cart.CartError as e:
            await call.answer(str(e)[:200], show_alert=True)
            return
        await call.answer(tr("✅ به سبد خرید اضافه شد."))
        try:
            markup = call.message.reply_markup
            rows = [r for r in markup.inline_keyboard if r[0].callback_data != "cart_view"]
            rows.insert(len(rows) - 1, [_btn("🛒 مشاهده‌ی سبد خرید", "cart_view")])
            await call.message.edit_reply_markup(reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
        except Exception:
            pass

    @router.callback_query(F.data == "cart_view")
    async def cb_view(call: CallbackQuery, state: FSMContext):
        if str(await state.get_state() or "").startswith("CartFlow"):
            await state.set_state(None)  # متن بعدی نباید به‌عنوان نام/کد خوانده شود
        await call.answer()
        await refresh(call, state)

    @router.callback_query(F.data.regexp(r"^cart_(inc|dec|del):\d+$"))
    async def cb_change(call: CallbackQuery, state: FSMContext):
        action, product_id = call.data[5:].split(":")
        product_id = int(product_id)
        items = {r["product_id"]: r["quantity"] for r in await asyncio.to_thread(db.cart_items, call.from_user.id)}
        quantity = 0 if action == "del" else items.get(product_id, 0) + (1 if action == "inc" else -1)
        try:
            await asyncio.to_thread(cart.set_quantity, db, call.from_user.id, product_id, quantity)
        except cart.CartError as e:
            await call.answer(str(e)[:200], show_alert=True)
            return
        await call.answer()
        await refresh(call, state)

    @router.callback_query(F.data.regexp(r"^cart_page:\d+$"))
    async def cb_page(call: CallbackQuery, state: FSMContext):
        await state.update_data(cart_page=int(call.data.split(":")[1]))
        await call.answer()
        await refresh(call, state)

    @router.callback_query(F.data.regexp(r"^cart_name:\d+$"))
    async def cb_name(call: CallbackQuery, state: FSMContext):
        await state.set_state(CartFlow.waiting_name)
        await state.update_data(cart_name_pid=int(call.data.split(":")[1]))
        await call.answer()
        await _show(call.message, tr("✏️ نام کانفیگ را ارسال کنید (حروف انگلیسی، عدد و آندرلاین):"),
                    InlineKeyboardMarkup(inline_keyboard=[
                        [_btn("🎲 نام خودکار", "cart_name_auto")], [_btn("⬅️ بازگشت به سبد", "cart_back")]]))

    @router.callback_query(F.data == "cart_name_auto", StateFilter(CartFlow.waiting_name))
    async def cb_name_auto(call: CallbackQuery, state: FSMContext):
        data = await state.get_data()
        await asyncio.to_thread(cart.set_name, db, call.from_user.id, data["cart_name_pid"], "")
        await state.set_state(None)
        await call.answer()
        await refresh(call, state)

    @router.message(StateFilter(CartFlow.waiting_name), F.text, ~F.text.startswith("/"))
    async def msg_name(message: Message, state: FSMContext):
        data = await state.get_data()
        try:
            await asyncio.to_thread(cart.set_name, db, message.from_user.id, data["cart_name_pid"],
                                    message.text.strip())
        except cart.CartError as e:
            await message.answer(f"❌ {e}")
            return
        await state.set_state(None)
        text, markup = await render(message.from_user.id, data.get("cart_code"), data.get("cart_page", 0))
        await message.answer(text, reply_markup=markup)

    @router.callback_query(F.data.regexp(r"^cart_users:\d+$"))
    async def cb_users(call: CallbackQuery):
        pid = int(call.data.split(":")[1])
        q = await asyncio.to_thread(cart.quote, db, call.from_user.id)
        line = next((l for l in q["lines"] if l["product_id"] == pid), None)
        await call.answer()
        if not line:
            return
        buttons = [InlineKeyboardButton(text=f"👥 {n}", callback_data=f"cart_setusers:{pid}:{n}")
                   for n in range(1, line["max_users"] + 1)][:90]
        rows = [buttons[i:i + 4] for i in range(0, len(buttons), 4)]
        rows.append([_btn("⬅️ بازگشت به سبد", "cart_view")])
        await _show(call.message, tr("👥 تعداد کاربر همزمان را انتخاب کنید:"),
                    InlineKeyboardMarkup(inline_keyboard=rows))

    @router.callback_query(F.data.regexp(r"^cart_setusers:\d+:\d+$"))
    async def cb_set_users(call: CallbackQuery, state: FSMContext):
        _, pid, users = call.data.split(":")
        try:
            await asyncio.to_thread(cart.set_users, db, call.from_user.id, int(pid), int(users))
        except cart.CartError as e:
            await call.answer(str(e)[:200], show_alert=True)
            return
        await call.answer()
        await refresh(call, state)

    @router.callback_query(F.data == "cart_free", StateFilter(BuyFlow.waiting_receipt))
    async def cb_free(call: CallbackQuery, state: FSMContext, bot):
        order_id = (await state.get_data()).get("order_id")
        order = await asyncio.to_thread(db.get_order, order_id) if order_id else None
        if (not await asyncio.to_thread(db.is_senior_admin, call.from_user.id) or not order
                or order["user_id"] != call.from_user.id
                or not await asyncio.to_thread(db.free_cart_order, order_id)):
            await call.answer(tr("این سفارش دیگر قابل دریافت رایگان نیست."), show_alert=True)
            return
        await asyncio.to_thread(db.log_admin_action, call.from_user.id, "order_free",
                                f"دریافت رایگان سبد خرید #{order_id}", "order", order_id)
        await call.answer()
        await state.set_state(None)
        await _show(call.message, tr("✅ سبد به‌صورت رایگان ثبت شد؛ در حال تحویل..."))
        await payment_delivery.finalize_paid_order(db, bot, order_id, notify_admins)

    @router.callback_query(F.data == "cart_clear")
    async def cb_clear(call: CallbackQuery, state: FSMContext):
        await asyncio.to_thread(db.cart_clear, call.from_user.id)
        await state.update_data(cart_code=None)
        await call.answer()
        await refresh(call, state)

    @router.callback_query(F.data == "cart_code")
    async def cb_code(call: CallbackQuery, state: FSMContext):
        await state.set_state(CartFlow.waiting_code)
        await call.answer()
        await _show(call.message, tr("🎟 کد تخفیف را ارسال کنید:"),
                    InlineKeyboardMarkup(inline_keyboard=[[_btn("⬅️ بازگشت به سبد", "cart_back")]]))

    @router.callback_query(F.data == "cart_back")
    async def cb_back(call: CallbackQuery, state: FSMContext):
        await state.set_state(None)
        await call.answer()
        await refresh(call, state)

    @router.message(StateFilter(CartFlow.waiting_code), F.text, ~F.text.startswith("/"))
    async def msg_code(message: Message, state: FSMContext):
        code = message.text.strip()
        await state.set_state(None)
        await state.update_data(cart_code=code)
        text, markup = await render(message.from_user.id, code)
        await message.answer(text, reply_markup=markup)

    @router.callback_query(F.data.in_({"cart_pay", "cart_pay:use", "cart_pay:skip"}))
    async def cb_pay(call: CallbackQuery, state: FSMContext, bot):
        user_id = call.from_user.id
        data = await state.get_data()
        code = data.get("cart_code")
        if call.data == "cart_pay":
            q = await asyncio.to_thread(cart.quote, db, user_id, code)
            balance = (await asyncio.to_thread(db.get_wallet_status, user_id))["balance"]
            if balance > 0 and q["payable"] > 0 and not q["has_error"]:
                await call.answer()
                await _show(call.message, tr(f"💰 موجودی کیف پول شما: {balance:,} تومان\n\nچگونه پرداخت می‌کنید؟"),
                            InlineKeyboardMarkup(inline_keyboard=[
                                [_btn("💰 استفاده از کیف پول", "cart_pay:use")],
                                [_btn("💳 پرداخت بدون کیف پول", "cart_pay:skip")],
                                [_btn("⬅️ بازگشت به سبد", "cart_view")]]))
                return
        try:
            order = await asyncio.to_thread(cart.checkout, db, user_id, call.data != "cart_pay:skip", code)
        except cart.CartError as e:
            await call.answer(tr(str(e))[:200], show_alert=True)
            return
        await call.answer()
        await state.update_data(cart_code=None, order_id=order["id"])
        summary = await asyncio.to_thread(cart.summary_text, db, order["id"])
        if order["final_price"] <= 0:
            await state.set_state(None)
            await _show(call.message, tr("✅ مبلغ سبد کامل پوشش داده شد؛ در حال تحویل..."))
            await payment_delivery.finalize_paid_order(db, bot, order["id"], notify_admins)
            return
        await state.set_state(BuyFlow.waiting_receipt)
        text = tr(f"🛒 سفارش سبد خرید #{order['id']}") + f"\n\n{summary}\n\n"
        if order["discount_amount"]:
            text += tr(f"🎟 تخفیف کد: {order['discount_amount']:,} تومان") + "\n"
        if order["wallet_used"]:
            text += tr(f"👛 از کیف پول: {order['wallet_used']:,} تومان") + "\n"
        text += tr(f"💰 مبلغ نهایی: {order['final_price']:,} تومان") + "\n\n" + tr("روش پرداخت را انتخاب کنید:")
        try:
            markup = await asyncio.to_thread(payment_kb, order)
            await _show(call.message, text, markup)
        except Exception:
            logger.exception("cart payment screen failed for order %s", order["id"])
            await asyncio.to_thread(db.reject_order, order["id"])
            await state.clear()
            await _show(call.message, tr("⛔️ خطا در نمایش روش‌های پرداخت؛ دوباره تلاش کنید."))
