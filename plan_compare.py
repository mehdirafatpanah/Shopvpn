# -*- coding: utf-8 -*-
"""جدول مقایسه‌ی پلن‌های یک دسته‌بندی برای کاربر (پیام ریچ، با متن ساده به‌عنوان جایگزین)."""

import asyncio
import html as html_lib

from aiogram import Router, F
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup

import rich_message
from i18n import tr
from price_display import price_label_plain

CALLBACK_PREFIX = "cmp:"


def _e(value) -> str:
    return html_lib.escape(str(value), quote=False)


def _row_values(db, product) -> tuple:
    keys = product.keys()
    volume = product["auto_provision_volume_gb"] if "auto_provision_volume_gb" in keys else None
    days = product["duration_days"] if "duration_days" in keys else None
    volume_text = f"{volume:g} گیگ" if volume else "—"
    days_text = f"{int(days)} روز" if days else "—"
    price_text = price_label_plain(product, suffix="")
    if product["is_auto_provision"]:
        stock_text = "✅"
    else:
        stock = db.count_available_configs(product["id"])
        stock_text = f"{stock}" if stock > 0 else "⛔️"
    return volume_text, days_text, price_text, stock_text


def build_compare(db, products) -> tuple:
    """خروجی: (html ریچ، متن ساده‌ی جایگزین)."""
    head = ["پلن", "حجم", "مدت", "قیمت (تومان)", "موجودی"]
    table_rows, plain_lines = [], []
    for p in products:
        volume, days, price, stock = _row_values(db, p)
        table_rows.append((p["name"], volume, days, price, stock))
        plain_lines.append(f"📦 {_e(p['name'])}\n   🔋 {volume}  ⏳ {days}\n   💰 {_e(price)}  📊 {stock}")
    rows = "".join("<tr>" + "".join(f"<td>{_e(c)}</td>" for c in r) + "</tr>" for r in table_rows)
    html = ("<h2>📊 مقایسه‌ی پلن‌ها</h2><table><tr>" + "".join(f"<th>{h}</th>" for h in head) + f"</tr>{rows}</table>")
    plain = "<b>📊 مقایسه‌ی پلن‌ها</b>\n\n" + "\n\n".join(plain_lines)
    return html, plain


def compare_button(db, category_id, product_count: int):
    """ردیف دکمه‌ی مقایسه برای صفحه‌ی محصولات؛ فقط وقتی پیام ریچ در تنظیمات روشن است و دست‌کم دو پلن هست."""
    if product_count < 2 or not category_id or rich_message.get_mode(db) == rich_message.MODE_OFF:
        return None
    return [InlineKeyboardButton(text=tr("📊 مقایسه‌ی پلن‌ها"), callback_data=f"{CALLBACK_PREFIX}{int(category_id)}")]


def create_router(db) -> Router:
    router = Router()

    @router.callback_query(F.data.startswith(CALLBACK_PREFIX))
    async def cb_compare(call: CallbackQuery):
        try:
            cat_id = int(call.data.split(":", 1)[1])
        except ValueError:
            await call.answer()
            return
        products = await asyncio.to_thread(db.get_products, cat_id, active_only=True)
        if not products:
            await call.answer(tr("محصولی در این دسته‌بندی موجود نیست."), show_alert=True)
            return
        html, plain = await asyncio.to_thread(build_compare, db, products)
        await call.answer()
        chat_id = call.message.chat.id
        await rich_message.send_rich(call.bot, db, chat_id, html=html, fallback_html=plain[:4000])

    return router
