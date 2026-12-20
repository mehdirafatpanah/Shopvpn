# -*- coding: utf-8 -*-
"""
Middleware نادیده‌گرفتن پیام‌های سرویسی/خودِ بات در چت خصوصی.

باگ قبلی: وقتی پیام همگانی با گزینه‌ی «پین بعد از ارسال» ارسال می‌شد، تلگرام در
چت هر کاربر یک پیام سرویسی «<بات> pinned a message» می‌ساخت که به خودِ بات هم
به‌صورت آپدیت می‌رسید و فرستنده‌اش خودِ بات بود. بقیه‌ی middlewareها آن را مثل
«یک کاربر عادی» پردازش می‌کردند:
  - خودِ بات به‌عنوان کاربر در جدول users ثبت می‌شد؛
  - چون قوانین را تأیید نکرده بود، در چت هر کاربر دوباره «تأیید قوانین» نمایش داده می‌شد؛
  - چون همه‌ی این رویدادها به نام یک «کاربر» (خودِ بات) شمرده می‌شد، ضداسپم
    (ThrottleMiddleware) آن را مسدود می‌کرد و بعد از آن برای هر پیام سرویسی
    در چت همه‌ی کاربران «حساب شما مسدود شده است» ارسال می‌شد.

این middleware باید اولین middleware روی dp.message باشد.
"""

import logging

from aiogram import BaseMiddleware
from aiogram.types import Message

logger = logging.getLogger(__name__)


def is_self_or_service_message(event, bot=None) -> bool:
    """True اگر پیام در چت خصوصی، سرویسی (پین) یا ساخته‌ی خودِ بات/بات دیگر باشد."""
    if not isinstance(event, Message):
        return False
    chat = getattr(event, "chat", None)
    if chat is None or getattr(chat, "type", None) != "private":
        return False
    if getattr(event, "pinned_message", None) is not None:
        return True
    sender = getattr(event, "from_user", None)
    if sender is None:
        return False
    if getattr(sender, "is_bot", False):
        return True
    bot_id = getattr(bot, "id", None)
    return bot_id is not None and sender.id == bot_id


class ServiceMessageGuardMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data: dict):
        if is_self_or_service_message(event, data.get("bot")):
            return None
        return await handler(event, data)
