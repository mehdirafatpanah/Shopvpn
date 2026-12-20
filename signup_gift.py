#‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
from i18n import tr
from notification_i18n import send_telegram
# -*- coding: utf-8 -*-
"""هدیه‌ی عضویت (بند ۴۶ اسپک).

به‌صورت دوره‌ای بررسی می‌کند کدام کاربران از «زمان انتظار» قبل عضو شده‌اند
(signup_gift_delay_days روز + signup_gift_delay_hours ساعت + signup_gift_delay_minutes دقیقه؛
هر سه صفر = بلافاصله) و تا الان هیچ خریدی نکرده‌اند؛ به هر کدام دقیقاً یک‌بار مبلغ ثابت
«signup_gift_amount» به کیف پول اضافه می‌شود (منطق واقعی در
Database.grant_pending_signup_gifts) و پیام اطلاع‌رسانی برایش ارسال می‌شود.
"""

import asyncio
import logging
import re

import report_router
#‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍

logger = logging.getLogger(__name__)

_UNITS = {
    "m": 1, "min": 1, "دقیقه": 1, "دقيقه": 1,
    "h": 60, "hr": 60, "ساعت": 60,
    "d": 1440, "day": 1440, "روز": 1440,
}
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_IMMEDIATE_WORDS = {"now", "instant", "immediate", "بلافاصله", "فوری", "فوري", "همین‌الان", "همینالان"}
_TERM = re.compile(r"\s*(\d+(?:\.\d+)?)\s*([a-zا-ی]*)\s*(?:\+|,|،|و)?")
MAX_DELAY_MINUTES = 60 * 24 * 365


def parse_delay_minutes(text: str):
    """زمان انتظار را به دقیقه برمی‌گرداند؛ نامعتبر → None.

    «0» یا «فوری/بلافاصله/now» = بلافاصله. «3d» = ۳ روز، «2h» = ۲ ساعت، «30m» = ۳۰ دقیقه،
    ترکیبی مثل «1d 12h» یا «2 ساعت و 30 دقیقه» هم پذیرفته می‌شود (فارسی/انگلیسی).
    عدد بدون واحد = روز (سازگار با نسخه‌ی قبلی این تنظیم)."""
    raw = (text or "").strip().lower().translate(_DIGITS).replace("٫", ".")
    if not raw:
        return None
    if raw in _IMMEDIATE_WORDS:
        return 0
    pos, total, terms = 0, 0.0, 0
    while pos < len(raw):
        match = _TERM.match(raw, pos)
        if not match or match.end() == pos:
            return None
        unit = match.group(2) or "d"
        if unit not in _UNITS:
            return None
        total += float(match.group(1)) * _UNITS[unit]
        terms += 1
        pos = match.end()
    if not terms:
        return None
    minutes = int(round(total))
    return minutes if 0 <= minutes <= MAX_DELAY_MINUTES else None


def split_delay(minutes: int) -> tuple:
    """دقیقه → (روز، ساعت، دقیقه) برای ذخیره در سه تنظیم جدا."""
    minutes = max(0, int(minutes or 0))
    days, rest = divmod(minutes, 1440)
    hours, mins = divmod(rest, 60)
    return days, hours, mins


def format_delay(minutes: int) -> str:
    """متن خوانا برای نمایش به ادمین، مثل «۱ روز و ۲ ساعت بعد از عضویت (بدون خرید)»."""
    days, hours, mins = split_delay(minutes)
    if not (days or hours or mins):
        return "بلافاصله بعد از عضویت"
    parts = []
    if days:
        parts.append(f"{days} روز")
    if hours:
        parts.append(f"{hours} ساعت")
    if mins:
        parts.append(f"{mins} دقیقه")
    return " و ".join(parts) + " بعد از عضویت (بدون خرید)"


def save_delay(db, minutes: int) -> None:
    """زمان انتظار را در سه تنظیم روز/ساعت/دقیقه ذخیره می‌کند."""
    days, hours, mins = split_delay(minutes)
    db.set_setting("signup_gift_delay_days", str(days))
    db.set_setting("signup_gift_delay_hours", str(hours))
    db.set_setting("signup_gift_delay_minutes", str(mins))


async def _notify(bot, db, user_id: int, amount: int):
    try:
        await send_telegram(
            bot, db, user_id,
            tr(f"🎁 هدیه‌ی عضویت شما فعال شد!\n{amount:,} تومان به کیف پولت اضافه شد، همین حالا سرویس بگیر."),
        )
    except Exception as exc:
        logger.info("ارسال پیام هدیه‌ی عضویت به کاربر %s ناموفق بود: %s", user_id, exc)


async def _report_granted(bot, db, granted: list) -> None:
    """خلاصه‌ی هدیه‌های عضویتِ این دور را به تاپیک «جوایز» می‌فرستد (فقط گروه، بدون پیام خصوصی)."""
    lines = ["🎁 هدیه‌ی عضویت اعطا شد", ""]
    for item in granted[:30]:
        uid = item["user_id"]
        lines.append(f'👤 <a href="tg://user?id={uid}">{uid}</a> - {item["amount"]:,} تومان')
    if len(granted) > 30:
        lines.append(f"... و {len(granted) - 30} کاربر دیگر")
    lines.append("")
    lines.append(f"جمع: {sum(int(i['amount']) for i in granted):,} تومان برای {len(granted)} کاربر")
    try:
        await report_router.send_text(bot, db, "prize", "\n".join(lines))
    except Exception as exc:
        logger.info("ارسال گزارش هدیه‌ی عضویت به تاپیک جوایز ناموفق بود: %s", exc)


async def signup_gift_once(bot, db) -> list:
    granted = await asyncio.to_thread(db.grant_pending_signup_gifts)
    for item in granted:
        await _notify(bot, db, item["user_id"], item["amount"])
    if granted:
        await _report_granted(bot, db, granted)
    return granted


def _next_sleep(db, slow_interval: int) -> int:
    """فاصله‌ی دور بعدی: اگر زمان انتظار کمتر از یک روز (یا بلافاصله) باشد هر ۶۰ ثانیه چک می‌شود
    تا هدیه‌ی «بلافاصله/چند ساعته» به‌موقع برسد؛ در غیر این صورت دورِ کند (پیش‌فرض ۱۵ دقیقه)."""
    try:
        if db.get_setting("signup_gift_enabled", "0") != "1":
            return max(60, int(slow_interval))
        if db.get_signup_gift_delay_minutes() < 1440:
            return 60
    except Exception:
        pass
    return max(60, int(slow_interval))


async def signup_gift_loop(bot, db, interval: int = 900):
    """حلقه‌ی دوره‌ای؛ تنظیمات هر دور دوباره از دیتابیس خوانده می‌شوند.
    `interval` فاصله‌ی دورِ کند است (زمان انتظار ≥ ۱ روز یا غیرفعال)؛ برای زمان‌های کوتاه‌تر هر ۶۰ ثانیه."""
    while True:
        try:
            await signup_gift_once(bot, db)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("خطا در حلقه‌ی هدیه‌ی عضویت")
        await asyncio.sleep(await asyncio.to_thread(_next_sleep, db, interval))
#‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
# 		   		 		  	 	 		 		   		  	 	 		 			  		 				 			  	 
