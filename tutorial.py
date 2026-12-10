# -*- coding: utf-8 -*-
#‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
"""ارسال آموزش‌ها به کاربر (متن/عکس/ویدیو، قدم‌به‌قدم).

هر آموزش یک عنوان و چند مرحله دارد (database.py: tutorial_devices/tutorial_steps)
و از طریق tutorial_hub.py به منوی «آموزش»، بعد از خرید موفق یا هر دکمه/بخش
دلخواه بات متصل می‌شود؛ این ماژول فقط مسئول نمایش آن‌ها به کاربر است.
"""

import asyncio
import html
import logging

import rich_message
import tutorial_hub

_log = logging.getLogger("tutorial")
#‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍

_CAPTION_LIMIT = 1000
_TEXT_LIMIT = 4000


async def _send_nav(bot, chat_id: int, db) -> None:
    import keyboards as kb
    try:
        general = await asyncio.to_thread(db.get_tutorials_for_target, tutorial_hub.GENERAL)
        await bot.send_message(chat_id, kb.tr("✅ پایان آموزش"), reply_markup=kb.tutorial_nav_kb(bool(general)))
    except Exception:
        _log.exception("ارسال دکمه‌های بازگشت آموزش برای chat_id=%s ناموفق بود.", chat_id)


async def send_device_steps(bot, chat_id: int, db, device_id: int) -> bool:
    """مراحل یک آموزش را با عنوانش به‌ترتیب برای کاربر می‌فرستد.
    اگر آموزش مرحله‌ای نداشته باشد False برمی‌گرداند."""
    steps = await asyncio.to_thread(db.get_tutorial_steps, device_id)
    if not steps:
        return False
    device = await asyncio.to_thread(db.get_tutorial_device, device_id)
    header = ""
    if device:
        header = f"{html.escape(device['emoji'] or '📚')} <b>{html.escape(device['name'] or '')}</b>"
    use_rich = rich_message.rich_allowed(db, chat_id)
    pending = []

    async def flush_pending(with_header: bool) -> None:
        if not pending:
            return
        group, pending[:] = list(pending), []
        sent = False
        if len(group) > 1:
            items = "".join(f"<li><b>{i + 1}.</b> {(s['text'] or '').replace(chr(10), '<br>')}</li>" for i, s in group)
            title = f"<h2>{header}</h2>" if with_header and header else ""
            sent = await rich_message.try_send_rich(bot, db, chat_id, f"{title}<ul>{items}</ul>")
        if sent:
            return
        for index, s in group:
            lead = header if (with_header and index == 0) else ""
            text = f"{lead}\n\n{s['text']}".strip() if lead else s["text"]
            if lead and len(text) > _TEXT_LIMIT:
                await bot.send_message(chat_id, lead)
                text = s["text"]
            try:
                await bot.send_message(chat_id, text)
            except Exception:
                _log.exception("ارسال مرحله #%s آموزش #%s ناموفق بود.", s["id"], device_id)

    for index, s in enumerate(steps):
        body = s["text"] or ""
        lead = header if index == 0 else ""
        has_media = s["video_file_id"] or s["photo_file_id"] or s["document_file_id"]
        if use_rich and not has_media and body:
            pending.append((index, s))
            continue
        await flush_pending(with_header=bool(pending) and pending[0][0] == 0)
        try:
            if has_media:
                caption = f"{lead}\n\n{body}".strip() if lead else body
                if lead and len(caption) > _CAPTION_LIMIT:
                    await bot.send_message(chat_id, lead)
                    caption = body
                    lead = ""
                caption = caption or None
                if s["video_file_id"]:
                    await bot.send_video(chat_id, s["video_file_id"], caption=caption)
                elif s["document_file_id"]:
                    await bot.send_document(chat_id, s["document_file_id"], caption=caption)
                else:
                    await bot.send_photo(chat_id, s["photo_file_id"], caption=caption)
            elif body or lead:
                text = f"{lead}\n\n{body}".strip() if lead else body
                if lead and len(text) > _TEXT_LIMIT:
                    await bot.send_message(chat_id, lead)
                    text = body
                await bot.send_message(chat_id, text)
        except Exception:
            _log.exception("ارسال مرحله #%s آموزش #%s ناموفق بود.", s["id"], device_id)
    await flush_pending(with_header=bool(pending) and pending[0][0] == 0)
    await _send_nav(bot, chat_id, db)
    return True


async def send_target_tutorials(bot, chat_id: int, db, target_key: str, intro: str = None,
                                direct_if_single: bool = False) -> bool:
    """آموزش‌های متصل به یک مقصد را می‌فرستد: اگر direct_if_single و فقط یکی بود
    خودِ آموزش، وگرنه منوی انتخاب عنوان. اگر آموزشی نباشد False برمی‌گرداند."""
    import keyboards as kb
    tutorials = await asyncio.to_thread(db.get_tutorials_for_target, target_key)
    if not tutorials:
        return False
    if direct_if_single and len(tutorials) == 1:
        return await send_device_steps(bot, chat_id, db, tutorials[0]["id"])
    text = intro or "📚 یک آموزش را انتخاب کنید:"
    try:
        await bot.send_message(chat_id, text, reply_markup=kb.tutorial_devices_user_kb(tutorials))
    except Exception:
        _log.exception("ارسال منوی آموزش (%s) برای chat_id=%s ناموفق بود.", target_key, chat_id)
        return False
    return True


async def send_device_picker(bot, chat_id: int, db, intro: str = None) -> bool:
    """منوی آموزش‌های «بعد از خرید موفق» را می‌فرستد و اگر آموزشی متصل نباشد
    کاری نمی‌کند (False) - برای فراخوانی بی‌خطر بلافاصله بعد از هر خرید."""
    return await send_target_tutorials(
        bot, chat_id, db, tutorial_hub.POST_PURCHASE,
        intro=intro or "📚 برای اتصال بدون مشکل، آموزش مورد نظرت رو انتخاب کن:",
    )
#‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
# 		   		 		  	 	 		 		   		  	 	 		 			  		 				 			  	 
