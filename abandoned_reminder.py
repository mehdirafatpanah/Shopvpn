# -*- coding: utf-8 -*-
"""یادآور خرید ناتمام: پیام راهنمایی + دیپ‌لینک پشتیبانی برای کاربری که مسیر خرید را نیمه‌کاره رها کرده."""
import asyncio
import logging

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from i18n import tr
from notification_i18n import send_telegram

logger = logging.getLogger("abandoned_reminder")

DEFAULT_TEXT = ("👋 دیدیم خریدتان را کامل نکردید.\n\n"
                "اگر برای پرداخت یا انتخاب سرویس نیاز به راهنمایی دارید، با پشتیبانی تماس بگیرید.")
DEFAULT_BUTTON = "💬 تماس با پشتیبانی"


def _int(db, key: str, default: int) -> int:
    try:
        return max(1, int(db.get_setting(key, str(default)) or default))
    except (TypeError, ValueError):
        return default


async def send_due_once(bot, db) -> int:
    if db.get_setting("abandoned_reminder_enabled", "0") != "1":
        return 0
    users = await asyncio.to_thread(
        db.claim_due_purchase_intents,
        _int(db, "abandoned_reminder_minutes", 30) * 60,
        _int(db, "abandoned_reminder_cooldown_hours", 24) * 3600,
    )
    if not users:
        return 0
    text = (db.get_setting("abandoned_reminder_text", "") or "").strip() or tr(DEFAULT_TEXT)
    button = (db.get_setting("abandoned_reminder_button", "") or "").strip() or tr(DEFAULT_BUTTON)
    me = await bot.me()
    markup = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=button, url=f"https://t.me/{me.username}?start=support")]])
    sent = 0
    for user_id in users:
        try:
            await send_telegram(bot, db, user_id, text, reply_markup=markup, parse_mode=None)
            sent += 1
        except Exception:
            logger.info("abandoned reminder not delivered to %s", user_id)
        await asyncio.sleep(0.05)
    return sent


async def abandoned_reminder_loop(bot, db, interval: int = 60):
    while True:
        try:
            await send_due_once(bot, db)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("abandoned reminder loop failed")
        await asyncio.sleep(interval)
