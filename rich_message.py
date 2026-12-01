# -*- coding: utf-8 -*-
"""ارسال Rich Messages تلگرام (Bot API 10.x) با خاموش بودن پیش‌فرض و بازگشت خودکار به پیام کلاسیک."""

import logging
import time
from collections import OrderedDict
from typing import Optional

from aiogram import Router, F
from aiogram.filters import Command
from aiogram.methods import TelegramMethod
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

logger = logging.getLogger(__name__)

from rich_modes import (  # noqa: E402,F401
    SETTING_MODE, MODE_OFF, MODE_ADMINS, MODE_PRIVATE, MODE_ALL, MODE_OPTIONS, MODE_DEFAULT,
    USER_OFF_KEY, STAT_OK_KEY, STAT_FAIL_KEY, STAT_PLAIN_KEY, esc, get_mode, user_disabled,
    set_user_disabled, rich_allowed,
)

RICH_FIELD = "rich_message"
MAX_RICH_CHARS = 30000
_PLAIN_CACHE_MAX = 400
_plain_cache: "OrderedDict[str, str]" = OrderedDict()


class SendRichMessage(TelegramMethod[Message]):
    """sendRichMessage؛ بدون وابستگی به نسخه‌ی aiogram نصب‌شده."""

    __returning__ = Message
    __api_method__ = "sendRichMessage"

    chat_id: int
    rich_message: dict
    reply_markup: Optional[InlineKeyboardMarkup] = None


def _bump(db, key: str) -> None:
    try:
        db.set_setting(key, str(int(db.get_setting(key, "0") or 0) + 1))
    except Exception:
        logger.debug("ثبت آمار پیام ریچ ناموفق بود.", exc_info=True)


def _remember_plain(token: str, fallback_html: str) -> None:
    _plain_cache[token] = fallback_html
    _plain_cache.move_to_end(token)
    while len(_plain_cache) > _PLAIN_CACHE_MAX:
        _plain_cache.popitem(last=False)


def _with_plain_button(markup: Optional[InlineKeyboardMarkup], token: str) -> InlineKeyboardMarkup:
    from i18n import tr
    rows = [list(r) for r in (markup.inline_keyboard if markup else [])]
    rows.append([InlineKeyboardButton(text=tr("📄 نمایش ساده"), callback_data=f"rich_plain:{token}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def try_send_rich(bot, db, chat_id: int, html: str,
                        reply_markup: Optional[InlineKeyboardMarkup] = None,
                        protect_content: Optional[bool] = None):
    """فقط تلاش برای ارسال ریچ؛ پیام ارسال‌شده را برمی‌گرداند و در غیر این صورت None تا فراخواننده خودش نسخه‌ی کلاسیک را بفرستد."""
    if not (html and len(html) <= MAX_RICH_CHARS and rich_allowed(db, chat_id)):
        return None
    try:
        message = await bot(SendRichMessage(chat_id=chat_id, rich_message={"html": html},
                                            reply_markup=reply_markup, protect_content=protect_content))
        _bump(db, STAT_OK_KEY)
        return message
    except Exception as exc:
        _bump(db, STAT_FAIL_KEY)
        logger.warning("sendRichMessage برای چت %s ناموفق بود: %s", chat_id, exc)
        return None


async def send_rich(bot, db, chat_id: int, *, html: str, fallback_html: str,
                    reply_markup: Optional[InlineKeyboardMarkup] = None,
                    plain_button: bool = False) -> Message:
    """پیام ریچ می‌فرستد؛ در صورت خاموش بودن، طولانی بودن یا رد شدن توسط سرور، همان محتوا را کلاسیک می‌فرستد."""
    if rich_allowed(db, chat_id) and html and len(html) <= MAX_RICH_CHARS:
        markup = reply_markup
        if plain_button:
            token = f"{int(time.time()) % 100000000:x}{abs(hash((chat_id, html))) % 1000000:x}"
            _remember_plain(token, fallback_html)
            markup = _with_plain_button(reply_markup, token)
        try:
            message = await bot(SendRichMessage(chat_id=chat_id, rich_message={"html": html}, reply_markup=markup))
            _bump(db, STAT_OK_KEY)
            return message
        except Exception as exc:
            _bump(db, STAT_FAIL_KEY)
            logger.warning("sendRichMessage برای چت %s ناموفق بود؛ پیام کلاسیک ارسال شد: %s", chat_id, exc)
    return await bot.send_message(chat_id, fallback_html, parse_mode="HTML", reply_markup=reply_markup)


def create_router(db) -> Router:
    router = Router()

    @router.callback_query(F.data.startswith("rich_plain:"))
    async def rich_plain(call: CallbackQuery):
        from i18n import tr
        token = call.data.split(":", 1)[1]
        _bump(db, STAT_PLAIN_KEY)
        plain = _plain_cache.get(token)
        if not plain:
            await call.answer(tr("نسخه‌ی ساده در دسترس نیست؛ برای دریافت دوباره از بخش «سرویس‌های من» استفاده کنید."), show_alert=True)
            return
        await call.answer()
        try:
            await call.bot.send_message(call.from_user.id, plain, parse_mode="HTML")
        except Exception:
            logger.warning("ارسال نسخه‌ی ساده ناموفق بود.", exc_info=True)

    @router.message(Command("richmsg"))
    async def richmsg_toggle(message: Message):
        from i18n import tr
        uid = message.from_user.id
        off = not user_disabled(db, uid)
        await __import__("asyncio").to_thread(set_user_disabled, db, uid, off)
        await message.answer(tr("📄 نمایش پیشرفته‌ی پیام‌ها خاموش شد؛ پیام‌ها ساده ارسال می‌شوند. برای روشن کردن دوباره /richmsg را بزنید.")
                             if off else tr("✨ نمایش پیشرفته‌ی پیام‌ها روشن شد."))

    return router
