# -*- coding: utf-8 -*-
#‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
"""
معادل admin_panel-ی تابع deliver_config_to_user در config_delivery.py؛ همان
پیام «شیک» (عکس QR + مشخصات کامل سفارش + پیام تشکر) را برای کاربر می‌فرستد،
اما چون پنل وب مستقل نمونه‌ای از Bot در اختیار ندارد، مستقیم با Bot API خام
(از طریق admin_panel.telegram_notify) کار می‌کند.
"""

import asyncio
from config_delivery import qr_bytes_with_fallback, build_summary_text, get_post_delivery_media, get_post_delivery_text, prepare_delivery, service_link_groups, prepare_group_delivery, strip_html, delivery_home_markup_dict, user_qr_photos
from admin_panel.telegram_notify import send_message as tg_send, send_photo as tg_send_photo, copy_message as tg_copy_message, send_document_bytes as tg_send_doc, send_sticker as tg_send_sticker
import delivery_extras
from config import BOT_TOKEN
#‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍


async def _send_individual_configs_web(user_tg_id: int, links: list, bot_token: str) -> None:
    """معادل پنل وب _send_individual_configs در config_delivery.py؛ کانفیگ‌های تکی
    استخراج‌شده از لینک اشتراک را (با رعایت سقف کاراکتری تلگرام) برای کاربر می‌فرستد.
    کاملاً silent-fail است تا مانع تحویل اصلی سفارش نشود."""
    header = "📋 کانفیگ‌های تکی این اشتراک (اگه لینک اشتراک رو نتونستی مستقیم اضافه کنی، هرکدوم از این‌ها رو تکی وارد کن):\n\n"
    chunk = header
    chunks = []
    for c in links:
        piece = f"`{c}`\n\n"
        if len(chunk) + len(piece) > 3800:
            chunks.append(chunk)
            chunk = ""
        chunk += piece
    if chunk.strip():
        chunks.append(chunk)

    for part in chunks:
        try:
            ok = await tg_send(bot_token, user_tg_id, part, parse_mode="Markdown")
            if not ok:
                await tg_send(bot_token, user_tg_id, part)
        except Exception:
            pass


async def _send_tutorial_picker_web(bot_token: str, user_tg_id: int, db) -> None:
    """معادل پنل وب تابع tutorial.send_device_picker (tutorial.py)؛ چون پنل وب
    مستقل نمونه‌ی Bot اَیوگرم در اختیار ندارد، همان کیبورد انتخاب آموزش را
    به‌صورت دیکشنری خام Bot API می‌سازد (دکمه‌ها با همان callback_data الگوی
    tut_pick:<tutorial_id> که در handlers_user.py هندل می‌شود) و مستقیم با
    admin_panel.telegram_notify ارسال می‌کند. کاملاً silent-fail است تا مانع
    تحویل اصلی سفارش نشود."""
    if db is None:
        return
    try:
        tutorials = db.get_tutorials_for_target("post_purchase")
        if not tutorials:
            return
        keyboard = {
            "inline_keyboard": [
                [{"text": f"{d['emoji']} {d['name']}", "callback_data": f"tut_pick:{d['id']}"}]
                for d in tutorials
            ] + [[{"text": "🏠 بازگشت به منوی اصلی", "callback_data": "go_home"}]]
        }
        await tg_send(
            bot_token, user_tg_id,
            "📚 برای اتصال بدون مشکل، آموزش مورد نظرت رو انتخاب کن:",
            reply_markup=keyboard,
        )
    except Exception:
        pass


async def _send_vpn_files_web(db, link, bot_token, user_tg_id, order_id=None):
    async def send_one(f, **options):
        return await tg_send_doc(bot_token, user_tg_id, f["content"], f["filename"], f["label"][:200], **options)

    try:
        files = await delivery_extras.collect_vpn_files(db, link, order_id)
        if files:
            await tg_send(bot_token, user_tg_id, "📎 فایل‌های اتصال این سرویس (WireGuard / OpenVPN):")
            await delivery_extras.send_vpn_documents(db, files, send_one)
    except Exception:
        # Attachments are optional. Never abort delivery of the order.
        pass


async def deliver_config_to_user_web(
    user_tg_id: int,
    product_name: str,
    links,
    final_price: int = None,
    order_id: int = None,
    db=None,
    bot_token: str = None,
) -> None:
    """نسخه‌ی پنل وب مستقل از تحویل کانفیگ؛ دقیقاً همان قالب پیام بات (عکس QR + کپشن HTML با
    «اطلاعات سرویس» و «لینک های اتصال») از طریق ماژول مشترک config_delivery.prepare_delivery.
    bot_token برای بات‌های نمایندگی (که توکن جدا دارند) باید صریحاً پاس داده شود؛ در غیر این صورت
    توکن بات اصلی استفاده می‌شود."""
    bot_token = bot_token or BOT_TOKEN
    gift_order = db.gift_get_order(order_id) if db is not None and order_id is not None else None
    if gift_order and gift_order["card_id"]:
        if db.gift_mark_order_delivered(order_id):
            await tg_send(bot_token, user_tg_id, "✅ خرید انجام شد و کانفیگ داخل کارت هدیه قرار گرفت. کارت را از «کیف پول ← 🎁 کارت هدیه ← کارت‌های من» ببینید و برای گیرنده بفرستید.")
        return
    if db is not None and order_id:
        from config_delivery import panel_account_messages
        panel_msgs = await asyncio.to_thread(panel_account_messages, db, order_id, product_name)
        if panel_msgs is not None:
            for text in panel_msgs:
                if not await tg_send(bot_token, user_tg_id, text, parse_mode="HTML"):
                    await tg_send(bot_token, user_tg_id, strip_html(text))
            if final_price is not None:
                await tg_send(bot_token, user_tg_id, build_summary_text(final_price, len(panel_msgs)))
            return
    if isinstance(links, str):
        links = [links]
    total = len(links)
    delivery_panel_type = ""
    if db is not None and order_id:
        try:
            order_row = db.get_order(int(order_id))
            product_row = db.get_product(int(order_row["product_id"])) if order_row else None
            server_id = product_row["provision_server_id"] if product_row and "provision_server_id" in product_row.keys() else None
            server_row = db.get_panel_server(int(server_id)) if server_id else None
            delivery_panel_type = server_row["panel_type"] if server_row else ""
        except Exception:
            delivery_panel_type = ""

    async def _send_html(text: str, reply_markup: dict = None) -> None:
        ok = await tg_send(bot_token, user_tg_id, text, parse_mode="HTML", reply_markup=reply_markup)
        if not ok:
            await tg_send(bot_token, user_tg_id, strip_html(text), reply_markup=reply_markup)

    if db is not None and order_id:
        try:
            p_text, p_sticker = await asyncio.to_thread(delivery_extras.get_product_delivery_extras, db, order_id)

            async def _send_extras() -> None:
                if p_text:
                    await tg_send(bot_token, user_tg_id, delivery_extras.render_product_text(p_text, product_name, order_id))
                if p_sticker:
                    await tg_send_sticker(bot_token, user_tg_id, p_sticker)

            if p_text or p_sticker:
                p_delay = await asyncio.to_thread(delivery_extras.get_product_delivery_delay, db, order_id)
                if p_delay > 0:
                    delivery_extras.run_after(p_delay, _send_extras)
                else:
                    await _send_extras()
        except Exception:
            pass

    groups = await asyncio.to_thread(service_link_groups, db, links)
    total = len(groups)
    for idx, group in enumerate(groups, start=1):
        link = group[0]
        if len(group) > 1:
            caption, extras = await prepare_group_delivery(group, product_name, idx, total, db,
                                                           user_tg_id, delivery_panel_type)
            parts = [caption, *extras]
            for part_no, part in enumerate(parts, start=1):
                await _send_html(part, reply_markup=delivery_home_markup_dict(db, user_tg_id) if part_no == len(parts) else None)
            async for qr_data, qr_caption in user_qr_photos(group, db, user_tg_id):
                try:
                    await tg_send_photo(bot_token, user_tg_id, qr_data, "config_qr.png", qr_caption)
                except Exception:
                    pass
            continue
        caption, extras = await prepare_delivery(link, product_name, idx, total, db=db, user_tg_id=user_tg_id, panel_type=delivery_panel_type)

        sent = False
        home_markup = delivery_home_markup_dict(db, user_tg_id)
        try:
            links_only = await asyncio.to_thread(delivery_extras.wui_links_only, db, link, order_id) if db is not None else False
            qr_bytes = None if links_only else await qr_bytes_with_fallback(link, db)
            if qr_bytes:
                sent = await tg_send_photo(bot_token, user_tg_id, qr_bytes, "config_qr.png", caption, parse_mode="HTML",
                                           reply_markup=home_markup if not extras else None)
                if not sent:
                    # کپشن قالب (HTML نامعتبر/بلند) نباید QR را از بین ببرد: عکس بدون کپشن، متن جدا
                    await tg_send_photo(bot_token, user_tg_id, qr_bytes, "config_qr.png")
        except Exception:
            sent = False
        if not sent:
            await _send_html(caption, reply_markup=home_markup if not extras else None)

        for e_i, extra in enumerate(extras):
            await _send_html(extra, reply_markup=home_markup if e_i == len(extras) - 1 else None)

        if db is not None:
            await _send_vpn_files_web(db, link, bot_token, user_tg_id, order_id)

    for owner_link in await asyncio.to_thread(delivery_extras.owner_links_for_files, db, order_id, links):
        await _send_vpn_files_web(db, owner_link, bot_token, user_tg_id, order_id)

    if final_price is not None:
        await tg_send(bot_token, user_tg_id, build_summary_text(final_price, total))


    if db is not None:
        try:
            from config_delivery import notify_delivered_subscription
            await notify_delivered_subscription(bot_token, db, user_tg_id, product_name, links, final_price, order_id)
        except Exception:
            pass

    post_media = get_post_delivery_media(db)
    if post_media:
        copied = await tg_copy_message(bot_token, user_tg_id, post_media[0], post_media[1])
        if not copied:
            post_text = get_post_delivery_text(db)
            if post_text:
                await tg_send(bot_token, user_tg_id, post_text)
    else:
        post_text = get_post_delivery_text(db)
        if post_text:
            try:
                await tg_send(bot_token, user_tg_id, post_text)
            except Exception:
                pass

    await _send_tutorial_picker_web(bot_token, user_tg_id, db)
#‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
# 		   		 		  	 	 		 		   		  	 	 		 			  		 				 			  	 
