#‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
from i18n import tr
# -*- coding: utf-8 -*-
"""مسیریابی گزارش‌ها به گروه فوروم تاپیک‌دار؛ بدون گروه یا هنگام خطا، ارسال مستقیم به مدیران."""

import asyncio
import html
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

import aiohttp
from aiogram import BaseMiddleware
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramRetryAfter
from aiogram.types import CallbackQuery, ForceReply, InlineKeyboardButton, InlineKeyboardMarkup, Message

logger = logging.getLogger(__name__)

SETTING_CHAT_ID = "report_chat_id"
SETTING_TOPIC_PREFS = "report_topic_prefs"
DEFAULT_TOPIC = "other"

# رنگ‌های مجاز آیکون تاپیک در تلگرام (createForumTopic.icon_color)
COLOR_BLUE, COLOR_YELLOW, COLOR_PURPLE = 0x6FB9F0, 0xFFD67E, 0xCB86DB
COLOR_GREEN, COLOR_PINK, COLOR_RED = 0x8EEE98, 0xFF93B2, 0xFB6F5F


@dataclass(frozen=True)
class TopicSpec:
    """مشخصات کامل یک تاپیک گزارش.

    key          شناسه‌ی ثابت (در کد و دیتابیس استفاده می‌شود؛ هرگز تغییر نکند)
    name         نام پیش‌فرض نمایشی (مدیر می‌تواند سفارشی کند)
    description  توضیح کاربرد؛ در منوی مدیریت و پیام پین‌شده‌ی خود تاپیک دیده می‌شود
    group        دسته‌ی نمایشی در منوی مدیریت
    color        رنگ آیکون تاپیک در تلگرام
    silent       True یعنی پیام‌ها بدون نوتیفیکیشن/صدا ارسال شوند (قابل override توسط مدیر)
    locked       True یعنی غیرفعال‌شدنی نیست (مثل «خطا» و «سایر»)
    profiles     در کدام پروفایل‌های آماده (minimal/standard) فعال است؛ «full» همه را فعال می‌کند
    """
    key: str
    name: str
    description: str
    group: str
    color: int = COLOR_BLUE
    silent: bool = False
    locked: bool = False
    profiles: tuple = ("minimal", "standard")


TOPIC_GROUPS = {
    "sales": "🛍 فروش و مالی",
    "customers": "👥 مشتریان و پشتیبانی",
    "ops": "🛠 عملیات و زیرساخت",
    "security": "🛡 امنیت و کنترل",
    "system": "⚙️ سیستم و گزارش‌ها",
}

TOPIC_SPECS = (
    # ---- فروش و مالی ----
    TopicSpec("purchase", "🛒 خرید", "سفارش‌های جدید، رسید کارت‌به‌کارت و نتیجه‌ی تایید/رد سفارش.", "sales", COLOR_GREEN),
    TopicSpec("delivered_stock", "📦 اشتراک‌های تحویل‌شده", "ثبت جزئیات هر اشتراک خریداری‌شده و تحویل‌شده به مشتری.", "sales", COLOR_GREEN, True),
    TopicSpec("renewal", "🔄 تمدید", "تمدیدهای انجام‌شده، یادآورهای تمدید و پیشنهادهای تمدید هوشمند.", "sales", COLOR_GREEN, True, profiles=("standard",)),
    TopicSpec("finance", "💰 مالی", "شارژ کیف پول، رسیدهای واریز و تراکنش‌های مالی.", "sales", COLOR_YELLOW),
    TopicSpec("payg", "📡 خریدهای پرداخت به‌ازای مصرف", "فعال‌سازی سرویس‌های PayG، جزئیات سرویس و گزارش کامل مصرف/هزینه روزانه کاربران.", "sales", COLOR_PURPLE, True, profiles=("standard",)),
    TopicSpec("gateway", "💳 درگاه‌های پرداخت", "خطاها و مشکلات درگاه‌های پرداخت اضافه (زرین‌پال، کریپتو، استارز و...).", "sales", COLOR_YELLOW, profiles=("standard",)),
    TopicSpec("refund", "↩️ بازگشت وجه", "بازگشت وجه به کیف پول بعد از حذف سرویس توسط کاربر یا نماینده.", "sales", COLOR_PINK, profiles=("standard",)),
    TopicSpec("discount", "🎴 گیفت‌کارت", "گیفت‌کارت‌های دریافت‌شده توسط کاربران (کیف پول یا کانفیگ).", "sales", COLOR_PINK, True, profiles=()),
    # ---- مشتریان و پشتیبانی ----
    TopicSpec("signup", "🆕 ثبت‌نام", "کاربران جدید و منبع ورودشان (رفرال، مینی‌اپ، کانال).", "customers", COLOR_BLUE, True),
    TopicSpec("referral", "🤝 رفرال", "دعوت‌های موفق و پاداش‌های زیرمجموعه‌گیری.", "customers", COLOR_BLUE, True, profiles=("standard",)),
    # کلید "support" عمداً ثابت مانده (در دیتابیس و تنظیمات گروه‌های موجود ذخیره شده)؛ فقط «تیکت‌ها» را نشان می‌دهد.
    TopicSpec("support", "🎫 تیکت‌ها", "فقط تیکت‌های پشتیبانی: تیکت جدید، پیام تازه‌ی کاربر روی تیکت و بازکردن دوباره‌ی تیکت. با ریپلای روی پیام هر تیکت، مستقیم از همین تاپیک پاسخ بدهید. چت زنده تاپیک جداگانه دارد.", "customers", COLOR_PURPLE),
    TopicSpec("live_chat", "💬 چت زنده", "فقط گفتگوهای چت زنده: پیام مستقیم کاربر به پشتیبانی و ارجاع دستیار هوشمند به انسان. با ریپلای روی پیام هر گفتگو، مستقیم از همین تاپیک پاسخ بدهید. تیکت‌ها تاپیک جداگانه دارند.", "customers", COLOR_PURPLE),
    TopicSpec("test", "🧪 تست", "کانفیگ‌های تست تحویل‌داده‌شده؛ فرصت پیگیری برای تبدیل به خرید.", "customers", COLOR_PURPLE, True, profiles=("standard",)),
    TopicSpec("reseller", "🏪 نمایندگی", "درخواست نمایندگی/ارتقای سطح، فعال‌سازی و خرید اعتبار نمایندگان.", "customers", COLOR_PURPLE),
    TopicSpec("prize", "🎁 جوایز", "گردونه‌ی شانس، قرعه‌کشی و هدیه‌ی ثبت‌نام.", "customers", COLOR_PINK, True, profiles=("standard",)),
    TopicSpec("churn", "📉 ریزش مشتری", "کاربران در خطر ریزش و نتیجه‌ی پیشنهادهای بازگشت.", "customers", COLOR_PINK, True, profiles=()),
    # ---- عملیات و زیرساخت ----
    TopicSpec("service", "🛠 سرویس", "رویدادهای عمومی سرویس‌ها و پاکسازی‌های خودکار.", "ops", COLOR_BLUE),
    TopicSpec("config_alert", "🗑 حذف/اتمام کانفیگ", "حذف، اتمام حجم یا انقضای کانفیگ کاربران.", "ops", COLOR_YELLOW, True),
    TopicSpec("panel", "🖥 پنل‌ها و سرورها", "سلامت پنل‌ها: قطعی، اتصال مجدد، کندی و خطای ارتباط با سرور.", "ops", COLOR_RED),
    TopicSpec("stock", "📦 موجودی و انبار", "کمبود و اتمام موجودی محصولات.", "ops", COLOR_YELLOW),
    TopicSpec("campaign", "📢 کمپین و کانال", "نتیجه‌ی ارسال همگانی زمان‌بندی‌شده و پست‌های زمان‌بندی‌شده‌ی کانال.", "ops", COLOR_BLUE, True, profiles=("standard",)),
    TopicSpec("ai", "🤖 هوش مصنوعی", "خطاهای غیرمنتظره‌ی دستیار هوشمند پشتیبانی (مثلاً قطعی سرویس AI).", "ops", COLOR_PURPLE, True, profiles=()),
    # ---- امنیت و کنترل ----
    TopicSpec("security", "🛡 امنیت", "بلاک/آنبلاک کاربران، رفرال مشکوک و هشدارهای امنیتی.", "security", COLOR_RED, locked=False),
    TopicSpec("leak", "🚨 نشت کانفیگ", "هشدار کانفیگ‌های نشت‌کرده در کانال‌ها و گروه‌های عمومی، با دکمه‌ی چرخاندن لینک، اخطار و نادیده‌گرفتن.", "security", COLOR_RED),
    TopicSpec("fraud", "🕵️ رسید مشکوک", "رسیدهای رد‌شده‌ی خودکار، فیش جعلی و تلاش‌های تقلب در پرداخت.", "security", COLOR_RED),
    TopicSpec("login", "🔐 ورود و نشست‌ها", "ورود موفق و تلاش‌های ناموفق ورود به پنل وب (با IP).", "security", COLOR_RED, profiles=("standard",)),
    TopicSpec("audit", "📝 لاگ مدیران", "ردپای کامل اقدامات مدیران (تغییر تنظیمات، قیمت‌ها، موجودی، کلیدها و...).", "security", COLOR_PURPLE, True, profiles=("standard",)),
    # ---- سیستم و گزارش‌ها ----
    TopicSpec("error", "🚨 خطا", "خطاهای پردازش‌نشده‌ی بات و مسیرهای پرداخت؛ همیشه فعال.", "system", COLOR_RED, locked=True),
    TopicSpec("system", "⚙️ سیستم", "راه‌اندازی مجدد بات و نسخه‌ی در حال اجرا.", "system", COLOR_BLUE, True),
    TopicSpec("backup", "🗄 بکاپ", "نتیجه‌ی بکاپ‌های دوره‌ای و ارسال به مقصدهای جانبی.", "system", COLOR_GREEN, True),
    TopicSpec("nightly", "📊 گزارش شبانه", "خلاصه‌ی فروش و آمار روزانه.", "system", COLOR_GREEN, True),
    TopicSpec("business_ai", "🤖 هوش مصنوعی", "فعالیت‌های دستیار هوشمند: خطا، تحویل به انسان و رویدادهای مهم.", "system", COLOR_BLUE, True, profiles=("standard",)),
    TopicSpec("other", "📌 سایر", "هر گزارشی که تاپیک اختصاصی ندارد یا تاپیکش غیرفعال شده؛ همیشه فعال.", "system", COLOR_BLUE, locked=True),
)

SPECS = {s.key: s for s in TOPIC_SPECS}
# سازگاری با کدهای قدیمی که TOPICS[key] را به‌صورت «نام پیش‌فرض» می‌خوانند.
TOPICS = {s.key: s.name for s in TOPIC_SPECS}

PROFILES = {
    "minimal": "🔹 پایه — فقط تاپیک‌های ضروری روزمره",
    "standard": "🔸 استاندارد — پیشنهادی برای اغلب فروشگاه‌ها",
    "full": "💠 کامل — همه‌ی تاپیک‌ها",
}
MISSING_THREAD_MARKERS = ("thread not found", "topic_id_invalid", "topic_deleted", "message thread not found", "message_thread_id is invalid", "forum topic not found", "topic not found")
GROUP_CALLBACK_PREFIXES = (
    "order_approve:", "order_reject:", "order_fake_receipt:",
    "topup_approve:", "topup_reject:",
    "qa_profile:", "qa_block:", "qa_block_go:", "qa_cancel", "qa_msg:",
    "lk:rot:", "lk:warn:", "lk:ign:",
    "adm_user_configs:",
    "grp_tk_view:", "grp_tk_reply:",
    "bizr:",
    "ubr:",
)
RETRY_AFTER_CAP = 30

# --- مدیریت محدودیت تلگرام در ساخت تاپیک ---------------------------------------------------
# هر تاپیک = createForumTopic + پیام راهنما + پین (سه پیام در گروه)؛ تلگرام حدود ۲۰ پیام در دقیقه برای هر گروه
# و محدودیت جداگانه برای createForumTopic دارد. ساخت پشت‌سرهم همه‌ی تاپیک‌ها 429 (Flood) می‌داد و
# راه‌اندازی گروه شکست می‌خورد. حالا: ساخت با فاصله، رعایت دقیق retry_after، و ادامه‌ی ساخت در پس‌زمینه.
TOPIC_CREATE_GAP = 4.0        # فاصله‌ی بین ساخت دو تاپیک (ثانیه)
FOREGROUND_BUDGET = 25.0      # حداکثر زمانی که دکمه‌ی مدیر منتظر می‌ماند؛ باقی در پس‌زمینه ساخته می‌شود
FOREGROUND_MAX_WAIT = 8       # در مسیر ارسال گزارش، بیشتر از این منتظر flood نمی‌مانیم (می‌رود «سایر»/پیام مدیران)
BG_MAX_WAIT = 3600            # سقف انتظار یک flood در کار پس‌زمینه
BG_MAX_RETRIES = 6

_flood_until: dict = {}       # chat_id -> زمان (monotonic) پایان محدودیت ساخت تاپیک
_bg_tasks: dict = {}          # chat_id -> کار پس‌زمینه‌ی در حال اجرا


def _flood_remaining(chat_id: int) -> float:
    return max(0.0, _flood_until.get(chat_id, 0.0) - time.monotonic())


def _note_flood(chat_id: int, seconds: float) -> None:
    _flood_until[chat_id] = max(_flood_until.get(chat_id, 0.0), time.monotonic() + float(seconds) + 1)

_topic_lock = asyncio.Lock()


class SetupError(Exception):
    """خطای راه‌اندازی گروه گزارش با پیام قابل نمایش به مدیر."""


async def _db(fn, *args, **kwargs):
    return await asyncio.to_thread(fn, *args, **kwargs)


def get_chat_id(db):
    raw = (db.get_setting(SETTING_CHAT_ID, "") or "").strip()
    try:
        return int(raw) if raw else None
    except ValueError:
        return None


def is_report_group_message(db, message) -> bool:
    """True اگر پیام داخل گروه گزارش باشد."""
    chat_id = get_chat_id(db)
    return chat_id is not None and message is not None and message.chat.id == chat_id


def topic_display_name(db, chat_id: int, topic_key: str) -> str:
    """نام قابل‌نمایش تاپیک: نام سفارشی که مدیر تنظیم کرده (فاز ۱)، وگرنه
    نام پیش‌فرض ثابت پروژه."""
    labels = db.get_report_topic_labels(chat_id)
    return labels.get(topic_key) or TOPICS.get(topic_key, topic_key)


# ---------------------------------------------------------------------------
# تنظیمات هر تاپیک (فعال/غیرفعال، بی‌صدا) و پروفایل‌های آماده
# ---------------------------------------------------------------------------

def _profile_keys(profile: str) -> set:
    if profile == "full":
        return {s.key for s in TOPIC_SPECS}
    return {s.key for s in TOPIC_SPECS if s.locked or profile in s.profiles}


def load_prefs(db) -> dict:
    """{topic_key: {"enabled": bool, "silent": bool}} - فقط کلیدهایی که مدیر دست زده."""
    raw = (db.get_setting(SETTING_TOPIC_PREFS, "") or "").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return {}
    return {k: v for k, v in data.items() if k in SPECS and isinstance(v, dict)} if isinstance(data, dict) else {}


def save_prefs(db, prefs: dict) -> None:
    db.set_setting(SETTING_TOPIC_PREFS, json.dumps(prefs, ensure_ascii=False, separators=(",", ":")))


def is_enabled(db, topic_key: str, prefs: dict = None) -> bool:
    spec = SPECS.get(topic_key)
    if spec is None:
        return False
    if spec.locked:
        return True
    prefs = load_prefs(db) if prefs is None else prefs
    if topic_key in prefs and "enabled" in prefs[topic_key]:
        return bool(prefs[topic_key]["enabled"])
    return "standard" in spec.profiles


def is_silent(db, topic_key: str, prefs: dict = None) -> bool:
    spec = SPECS.get(topic_key)
    if spec is None:
        return False
    prefs = load_prefs(db) if prefs is None else prefs
    if topic_key in prefs and "silent" in prefs[topic_key]:
        return bool(prefs[topic_key]["silent"])
    return spec.silent


def set_pref(db, topic_key: str, **changes) -> None:
    """enabled=/silent= را برای یک تاپیک ذخیره می‌کند؛ تاپیک قفل‌شده غیرفعال نمی‌شود."""
    spec = SPECS.get(topic_key)
    if spec is None:
        raise SetupError("تاپیک نامعتبر است.")
    if spec.locked and changes.get("enabled") is False:
        raise SetupError("این تاپیک ضروری است و قابل غیرفعال‌سازی نیست.")
    prefs = load_prefs(db)
    entry = dict(prefs.get(topic_key, {}))
    for k in ("enabled", "silent"):
        if k in changes:
            entry[k] = bool(changes[k])
    prefs[topic_key] = entry
    save_prefs(db, prefs)


def apply_profile(db, profile: str) -> int:
    """یکی از پروفایل‌های آماده را اعمال می‌کند (فقط وضعیت فعال/غیرفعال؛ حالت بی‌صدا دست‌نخورده)؛
    تعداد تاپیک‌های فعال را برمی‌گرداند."""
    if profile not in PROFILES:
        raise SetupError("پروفایل نامعتبر است.")
    keys = _profile_keys(profile)
    prefs = load_prefs(db)
    for spec in TOPIC_SPECS:
        entry = dict(prefs.get(spec.key, {}))
        entry["enabled"] = spec.key in keys
        prefs[spec.key] = entry
    save_prefs(db, prefs)
    return len(keys)


def resolve_topic(db, topic_key: str):
    """کلید نهایی مسیریابی و حالت بی‌صدا را برمی‌گرداند. کلید ناشناخته یا تاپیک
    غیرفعال به «سایر» می‌رود تا هیچ گزارشی گم نشود."""
    prefs = load_prefs(db)
    key = topic_key if topic_key in SPECS else DEFAULT_TOPIC
    if not is_enabled(db, key, prefs):
        key = DEFAULT_TOPIC
    return key, is_silent(db, key, prefs)


def intro_text(db, chat_id: int, topic_key: str) -> str:
    spec = SPECS[topic_key]
    name = topic_display_name(db, chat_id, topic_key)
    return (
        f"{name}\n\n"
        f"📖 کاربرد: {spec.description}\n"
        f"🗂 دسته: {TOPIC_GROUPS.get(spec.group, spec.group)}\n"
        f"🔔 نوتیفیکیشن: {'بی‌صدا' if is_silent(db, topic_key) else 'عادی'}\n\n"
        "ℹ️ این پیام را بات خودکار ساخته و پین کرده است. نام، بی‌صدا یا خاموش‌کردن این تاپیک از "
        "«پنل مدیریت ← گروه گزارش ← مدیریت تاپیک‌ها» انجام می‌شود."
    )


def _bump_stat(db, chat_id: int, topic_key: str) -> None:
    try:
        db.bump_report_topic_stat(chat_id, topic_key)
    except Exception:
        logger.debug("ثبت آمار تاپیک %s ناموفق بود.", topic_key, exc_info=True)


async def _post_intro(bot, db, chat_id: int, topic_key: str, thread_id: int, patient: bool = False) -> None:
    """پیام راهنمای تاپیک را می‌فرستد و (در صورت داشتن دسترسی) پین می‌کند؛ best-effort.
    در حالت patient اگر تلگرام Flood بدهد صبر می‌کند و یک بار دیگر تلاش می‌کند."""
    async def _go(fn):
        try:
            return await fn()
        except TelegramRetryAfter as e:
            _note_flood(chat_id, e.retry_after)
            if not patient:
                raise
            await asyncio.sleep(min(e.retry_after, BG_MAX_WAIT) + 1)
            return await fn()

    try:
        text = await _db(intro_text, db, chat_id, topic_key)
        msg = await _go(lambda: bot.send_message(chat_id, text, message_thread_id=thread_id, disable_notification=True))
    except Exception:
        logger.debug("ارسال پیام راهنمای تاپیک %s ناموفق بود.", topic_key, exc_info=True)
        return
    try:
        await _go(lambda: bot.pin_chat_message(chat_id, msg.message_id, disable_notification=True))
    except Exception:
        logger.debug("پین پیام راهنمای تاپیک %s ناموفق بود (دسترسی Pin لازم است).", topic_key, exc_info=True)


async def _create_topic(bot, db, chat_id: int, topic_key: str, patient: bool = False) -> int:
    """یک تاپیک می‌سازد. در Flood تلگرام:
    patient=True  → دقیقاً به اندازه‌ی retry_after صبر و دوباره تلاش می‌کند (کار پس‌زمینه)؛
    patient=False → اگر انتظار بیشتر از FOREGROUND_MAX_WAIT ثانیه باشد، TelegramRetryAfter را بالا می‌دهد."""
    name = await _db(topic_display_name, db, chat_id, topic_key)
    spec = SPECS.get(topic_key)
    kwargs = {"icon_color": spec.color} if spec else {}
    created = None
    for attempt in range(BG_MAX_RETRIES if patient else 2):
        wait = _flood_remaining(chat_id)
        if wait > 0:
            if not patient and wait > FOREGROUND_MAX_WAIT:
                raise TelegramRetryAfter(method=None, message="flood", retry_after=int(wait))
            await asyncio.sleep(min(wait, BG_MAX_WAIT))
        try:
            try:
                created = await bot.create_forum_topic(chat_id, name, **kwargs)
            except TelegramBadRequest as e:
                if kwargs and "icon" in str(e).lower():
                    created = await bot.create_forum_topic(chat_id, name)
                else:
                    raise
            break
        except TelegramRetryAfter as e:
            _note_flood(chat_id, e.retry_after)
            logger.warning("تلگرام ساخت تاپیک %s را %ss محدود کرد (Flood).", topic_key, e.retry_after)
            if not patient and e.retry_after > FOREGROUND_MAX_WAIT:
                raise
    if created is None:
        raise TelegramRetryAfter(method=None, message="flood", retry_after=int(_flood_remaining(chat_id)) or 1)
    await _db(db.set_report_topic, chat_id, topic_key, created.message_thread_id)
    await _post_intro(bot, db, chat_id, topic_key, created.message_thread_id, patient=patient)
    return created.message_thread_id
async def rename_topic(bot, db, chat_id: int, topic_key: str, new_name: str) -> None:
    """نام تاپیک را هم در دیتابیس (برای ساخت‌های بعدی) و هم - در صورت وجود -
    روی خودِ تاپیک واقعی تلگرام (با edit_forum_topic) تغییر می‌دهد."""
    new_name = (new_name or "").strip()
    if not new_name:
        raise SetupError("نام تاپیک نمی‌تواند خالی باشد.")
    await _db(db.set_report_topic_label, chat_id, topic_key, new_name)
    thread_id = (await _db(db.get_report_topics, chat_id)).get(topic_key)
    if thread_id:
        try:
            await bot.edit_forum_topic(chat_id, thread_id, name=new_name)
        except TelegramAPIError as e:
            raise SetupError(f"نام در دیتابیس ذخیره شد ولی تغییر نام خودِ تاپیک در تلگرام ناموفق بود: {e}")


async def _thread_for(bot, db, chat_id: int, topic_key: str, refresh: bool = False) -> int:
    if not refresh:
        thread_id = (await _db(db.get_report_topics, chat_id)).get(topic_key)
        if thread_id:
            return thread_id
    async with _topic_lock:
        if not refresh:
            thread_id = (await _db(db.get_report_topics, chat_id)).get(topic_key)
            if thread_id:
                return thread_id
        if topic_key != DEFAULT_TOPIC and _flood_remaining(chat_id) > FOREGROUND_MAX_WAIT:
            # تلگرام موقتاً ساخت تاپیک را محدود کرده؛ گزارش گم نمی‌شود و فعلاً در «سایر» می‌نشیند.
            other = (await _db(db.get_report_topics, chat_id)).get(DEFAULT_TOPIC)
            if other:
                return other
        return await _create_topic(bot, db, chat_id, topic_key)


async def _attempt(factory, chat_id: int, thread_id: int):
    try:
        return await factory(chat_id, thread_id)
    except TelegramRetryAfter as e:
        await asyncio.sleep(min(e.retry_after, RETRY_AFTER_CAP) + 1)
        return await factory(chat_id, thread_id)


async def send_to_group(bot, db, topic_key: str, factory):
    """factory(chat_id, thread_id) پیام را می‌فرستد؛ اگر گروه تنظیم نباشد یا خطا بدهد None برمی‌گرداند.
    تاپیک غیرفعال/ناشناخته به «سایر» هدایت می‌شود."""
    chat_id = get_chat_id(db)
    if chat_id is None:
        return None
    topic_key, _silent = resolve_topic(db, topic_key)
    try:
        thread_id = await _thread_for(bot, db, chat_id, topic_key)
        try:
            sent = await _attempt(factory, chat_id, thread_id)
        except TelegramBadRequest as e:
            if not any(marker in str(e).lower() for marker in MISSING_THREAD_MARKERS):
                raise
            thread_id = await _thread_for(bot, db, chat_id, topic_key, refresh=True)
            sent = await _attempt(factory, chat_id, thread_id)
        if sent is not None:
            await _db(_bump_stat, db, chat_id, topic_key)
        return sent
    except Exception as e:
        logger.warning("ارسال گزارش «%s» به گروه %s ناموفق بود (%s)؛ ارسال مستقیم به مدیران.", topic_key, chat_id, e)
        return None


async def send_text(bot, db, topic_key: str, text: str, reply_markup=None):
    _key, silent = resolve_topic(db, topic_key)
    return await send_to_group(
        bot, db, topic_key,
        lambda chat_id, thread_id: bot.send_message(
            chat_id, text, message_thread_id=thread_id, reply_markup=reply_markup,
            disable_notification=silent,
        ),
    )


async def send_media(bot, db, topic_key: str, file_id: str, media_type: str, caption: str, reply_markup=None):
    """ارسال رسید/مدیای گزارش با رعایت سقف ۱۰۲۴ کاراکتری کپشن تلگرام.

    در صورت طولانی بودن کپشن، رسید با کپشن کوتاه و دکمه‌های همان گزارش ارسال
    می‌شود و متن کامل بلافاصله در پیام بعدی همان تاپیک قرار می‌گیرد. این کار
    باعث نمی‌شود خطای ``message caption is too long`` کل مسیر گزارش را متوقف کند.
    """
    max_caption = 1000
    _key, silent = resolve_topic(db, topic_key)

    async def _send_full_text(chat_id: int, thread_id: int):
        text = caption or ""
        for start in range(0, len(text), 4000):
            await bot.send_message(
                chat_id, text[start:start + 4000], message_thread_id=thread_id,
                disable_notification=silent,
            )

    def _factory(chat_id, thread_id):
        if len(caption or "") <= max_caption:
            if media_type == "document":
                return bot.send_document(chat_id, file_id, caption=caption, message_thread_id=thread_id, reply_markup=reply_markup, disable_notification=silent)
            return bot.send_photo(chat_id, file_id, caption=caption, message_thread_id=thread_id, reply_markup=reply_markup, disable_notification=silent)

        short_caption = (caption[:max_caption - 30].rstrip() +
                         "\n\n⚠️ ادامه جزئیات در پیام بعدی…")
        if media_type == "document":
            return bot.send_document(chat_id, file_id, caption=short_caption, message_thread_id=thread_id, reply_markup=reply_markup, disable_notification=silent)
        return bot.send_photo(chat_id, file_id, caption=short_caption, message_thread_id=thread_id, reply_markup=reply_markup, disable_notification=silent)

    sent = await send_to_group(bot, db, topic_key, _factory)
    if sent and len(caption or "") > max_caption:
        try:
            await _send_full_text(sent.chat.id, sent.message_thread_id or 0)
        except Exception:
            logger.exception("ارسال جزئیات کامل گزارش مدیا ناموفق بود؛ خود رسید ارسال شده است.")
    return sent


async def report(bot, db, topic_key: str, text: str, reply_markup=None, senior_only: bool = False) -> bool:
    """ارسال به تاپیک گروه گزارش و در غیاب آن پیام خصوصی به مدیران."""
    if await send_text(bot, db, topic_key, text, reply_markup):
        return True
    try:
        admin_ids = await _db(db.list_admins)
    except Exception:
        logger.exception("خواندن لیست ادمین‌ها برای ارسال گزارش ناموفق بود.")
        return False
    delivered = False
    for admin_id in admin_ids:
        if senior_only and not db.is_senior_admin(admin_id):
            continue
        try:
            await bot.send_message(admin_id, text, reply_markup=reply_markup)
            delivered = True
        except Exception:
            logger.warning("ارسال گزارش به ادمین %s ناموفق بود.", admin_id)
    return delivered


# ---------------------------------------------------------------------------
# قالب یکسان برای رویدادهای جدید + ارسال فقط-به-گروه (بدون فالبک پیام خصوصی)
# ---------------------------------------------------------------------------

AI_REPORTS_TO_TOPIC_KEY = "ai_reports_to_topic"


def ai_reports_to_topic(db) -> bool:
    return str(db.get_setting(AI_REPORTS_TO_TOPIC_KEY, "0")).strip() == "1"


async def ai_report(bot, db, topic_key: str, text: str, send_private, reply_markup=None) -> bool:
    """گزارش هوش مصنوعی دقیقاً به یک مقصد: تاپیک (گزینه روشن) یا چت خصوصی (خاموش).
    اگر ارسال به تاپیک ممکن نشود، به چت خصوصی می‌رود تا گزارش گم نشود."""
    if ai_reports_to_topic(db) and await notify(bot, db, topic_key, text, reply_markup):
        return True
    return bool(await send_private())


class Html(str):
    """رشته‌ای که قبلاً امن/HTML شده و دوباره escape نمی‌شود."""


def code(value) -> Html:
    return Html(f"<code>{html.escape(str(value))}</code>")


def user_link(user_id: int, name: str = "", username: str = "") -> Html:
    label = html.escape(name or str(user_id))
    handle = f" (@{html.escape(username)})" if username else ""
    return Html(f'<a href="tg://user?id={user_id}">{label}</a>{handle}')


def format_event(title: str, rows=(), *, icon: str = "", note: str = "", with_time: bool = True) -> str:
    """کارت استاندارد گزارش (HTML): عنوان پررنگ، ردیف‌های «برچسب: مقدار»، یادداشت و زمان شمسی.
    مقدارهای عادی escape می‌شوند؛ برای مقدار آماده از Html/code()/user_link() استفاده کن."""
    head = f"{icon} " if icon else ""
    lines = [f"{head}<b>{html.escape(title)}</b>", ""]
    for label, value in rows:
        if value is None or value == "":
            continue
        shown = value if isinstance(value, Html) else html.escape(str(value))
        lines.append(f"▫️ {html.escape(label)}: {shown}")
    if note:
        lines += ["", html.escape(note)]
    if with_time:
        try:
            from jalali import to_jalali_str
            lines += ["", f"🕒 {to_jalali_str(datetime.now(), with_time=True)}"]
        except Exception:
            lines += ["", f"🕒 {datetime.now().strftime('%Y-%m-%d %H:%M')}"]
    return "\n".join(lines)


def _subscription_details_html(details: str):
    """هر خط «برچسب: لینک» جدا نمایش داده می‌شود و خودِ لینک داخل code است (کپی با یک لمس)."""
    if not details:
        return ""
    out = []
    for line in str(details).splitlines():
        line = line.strip()
        if not line:
            continue
        label, sep, url = line.rpartition(": ")
        if sep and "://" in url:
            out.append(f"{html.escape(label)}:\n<code>{html.escape(url)}</code>")
        else:
            out.append(f"<code>{html.escape(line)}</code>")
    return Html("\n" + "\n".join(out))


def build_delivered_subscription_event(*, user_id: int, username: str = "", account_name: str = "",
                                        product_name: str = "", panel_name: str = "", volume: str = "",
                                        duration: str = "", order_id=None, amount=None, payment_method="",
                                        subscription_details: str = "") -> str:
    """گزارش کامل اشتراک تحویل‌شده؛ ورودی‌های متنی توسط format_event امن‌سازی می‌شوند."""
    return format_event("اشتراک خریداری‌شده و تحویل‌شده", [
        ("شناسه عددی کاربر", code(user_id)),
        ("یوزرنیم", ("@" + username.lstrip("@")) if username else "ندارد"),
        ("نام اکانت", account_name),
        ("محصول", product_name),
        ("پنل", panel_name),
        ("حجم", volume),
        ("مدت", duration),
        ("شماره سفارش", f"#{order_id}" if order_id else ""),
        ("مبلغ", f"{int(amount):,} تومان" if amount not in (None, "") else ""),
        ("روش پرداخت", payment_method),
        ("مشخصات اشتراک", _subscription_details_html(subscription_details)),
    ], icon="📦")


def build_refund_event(user_id: int, service_name: str, quote: dict, refunded: int, via: str) -> str:
    """کارت تاپیک «بازگشت وجه» برای حذف سرویس (بات، مینی‌اپ و پنل وب)."""
    unit = {"wallet": "تومان به کیف پول", "credit_unit": "عدد به موجودی محصول نماینده"}.get(
        quote.get("kind"), "گیگ به اعتبار نماینده")
    amount = f"{int(refunded):,} {unit}" if quote.get("kind") != "credit_unit" else f"{int(refunded)} {unit}"
    return format_event("بازگشت وجه بعد از حذف سرویس", [
        ("کاربر", user_link(user_id)),
        ("سرویس", service_name),
        ("مقدار برگشتی", amount),
        ("مسیر", via),
    ], icon="↩️")


def build_fraud_event(kind: str, ref_id, user_id: int, reason: str = "", amount=None, source: str = "") -> str:
    """کارت تاپیک «رسید مشکوک». kind: order_ai | topup_ai | order_manual"""
    titles = {
        "order_ai": "رسید سفارش — ردشده‌ی خودکار توسط هوش مصنوعی",
        "topup_ai": "رسید شارژ کیف پول — ردشده‌ی خودکار توسط هوش مصنوعی",
        "order_manual": "فیش فیک تایید‌شده توسط مدیر (کاربر بلاک شد)",
    }
    ref_label = "سفارش" if kind.startswith("order") else "شارژ"
    return format_event(titles.get(kind, "رسید مشکوک"), [
        (ref_label, code(f"#{ref_id}")),
        ("کاربر", user_link(user_id)),
        ("مبلغ", f"{int(amount):,} تومان" if amount else ""),
        ("دلیل", (reason or "")[:500]),
        ("مسیر", source),
    ], icon="🕵️")


_throttle_last: dict = {}


def fire_and_forget_raw(bot_token: str, db, topic_key: str, text: str, throttle_key: str = "", throttle_seconds: int = 60) -> None:
    """برای کدهای sync (مثل endpointهای def در FastAPI) که event loop در اختیار ندارند: ارسال را در یک
    thread جدا و بدون بلاک‌کردن کار اصلی انجام می‌دهد. throttle_key برای جلوگیری از سیل پیام
    (مثلاً brute-force ورود) است."""
    import threading
    import time as _time
    if throttle_key:
        now = _time.monotonic()
        if now - _throttle_last.get(throttle_key, 0) < throttle_seconds:
            return
        _throttle_last[throttle_key] = now
        if len(_throttle_last) > 2000:
            for k in [k for k, v in _throttle_last.items() if now - v > 3600]:
                _throttle_last.pop(k, None)

    def _run():
        try:
            asyncio.run(notify_raw(bot_token, db, topic_key, text))
        except Exception:
            logger.debug("fire_and_forget_raw(%s) ناموفق بود.", topic_key, exc_info=True)

    threading.Thread(target=_run, daemon=True).start()


async def notify(bot, db, topic_key: str, text: str, reply_markup=None) -> bool:
    """گزارش اطلاع‌رسانی فقط در تاپیک (بدون فالبک به پیام خصوصی)؛ هیچ‌وقت exception نمی‌دهد."""
    try:
        return (await send_text(bot, db, topic_key, text, reply_markup)) is not None
    except Exception:
        logger.warning("notify(%s) ناموفق بود.", topic_key, exc_info=True)
        return False


def ticket_group_kb(ticket_id: int) -> InlineKeyboardMarkup:
    """دکمه‌های زیر اعلان تیکت در تاپیک «تیکت‌ها»ی گروه: مشاهده کامل + پاسخ."""
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=tr("👁 مشاهده کامل تیکت"), callback_data=f"grp_tk_view:{ticket_id}"),
        InlineKeyboardButton(text=tr("↩️ پاسخ به تیکت"), callback_data=f"grp_tk_reply:{ticket_id}"),
    ]])


def ticket_group_kb_json(ticket_id: int) -> dict:
    """همان دکمه‌ها به‌صورت JSON خام برای پردازه‌هایی که شیء Bot ندارند (مینی‌اپ)."""
    return {"inline_keyboard": [[
        {"text": tr("👁 مشاهده کامل تیکت"), "callback_data": f"grp_tk_view:{ticket_id}"},
        {"text": tr("↩️ پاسخ به تیکت"), "callback_data": f"grp_tk_reply:{ticket_id}"},
    ]]}


def group_active(db) -> bool:
    """True اگر گروه گزارش (تاپیک‌ها) تنظیم شده باشد؛ در این حالت اعلان و پاسخ تیکت در گروه انجام می‌شود."""
    try:
        return get_chat_id(db) is not None
    except Exception:
        return False


SUPPORT_PRIVATE_KEY = "support_to_admin_private"


def support_to_private(db) -> bool:
    """True یعنی پیام‌های پشتیبانی (تیکت و چت زنده) فقط به چت خصوصی مدیر می‌رود، نه تاپیک گروه."""
    try:
        return str(db.get_setting(SUPPORT_PRIVATE_KEY, "0")).strip() == "1"
    except Exception:
        return False


def ticket_group_mode(db) -> bool:
    """True اگر اعلان و پاسخ تیکت باید از داخل گروه گزارش انجام شود (گروه فعال و گزینه‌ی چت خصوصی خاموش)."""
    return group_active(db) and not support_to_private(db)


LIVE_CHAT_GROUP_NOTE = "↩️ برای پاسخ، روی همین پیام ریپلای کنید."

# تاپیک‌های جداگانه: هر پیامِ گروه فقط در تاپیکِ هم‌نوع خودش می‌نشیند.
TICKET_TOPIC = "support"      # کلید قدیمیِ ثابت؛ نام نمایشی «تیکت‌ها»
LIVE_CHAT_TOPIC = "live_chat"


async def notify_live_chat(bot, db, user_id: int, text: str) -> bool:
    """اعلان چت زنده به تاپیک «چت زنده» گروه (با امکان پاسخ با ریپلای). اگر گزینه‌ی «ارسال به چت خصوصی مدیر»
    روشن باشد، گروه گزارش تنظیم نشده یا ارسال ناموفق باشد False برمی‌گرداند (فراخوان پیام خصوصی می‌فرستد)."""
    if support_to_private(db):
        return False
    try:
        sent = await send_text(bot, db, LIVE_CHAT_TOPIC, text)
        if sent is None:
            return False
        try:
            await _db(db.link_live_chat_group_message, sent.chat.id, sent.message_id, int(user_id))
        except Exception:
            logger.warning("ثبت پیام گروه برای چت زنده‌ی %s ناموفق بود.", user_id, exc_info=True)
        return True
    except Exception:
        logger.warning("notify_live_chat(%s) ناموفق بود.", user_id, exc_info=True)
        return False


async def notify_live_chat_raw(bot_token: str, db, user_id: int, text: str, parse_mode: str = "HTML") -> bool:
    """مثل notify_live_chat ولی با HTTP خام (برای مینی‌اپ و وب‌شاپ)."""
    if support_to_private(db):
        return False
    try:
        result = await send_raw_to_group(bot_token, db, LIVE_CHAT_TOPIC, text, parse_mode, want_result=True)
        if not result:
            return False
        if isinstance(result, dict) and result.get("message_id"):
            try:
                chat_id = (result.get("chat") or {}).get("id") or get_chat_id(db)
                await _db(db.link_live_chat_group_message, chat_id, result["message_id"], int(user_id))
            except Exception:
                logger.warning("ثبت پیام گروه برای چت زنده‌ی %s ناموفق بود.", user_id, exc_info=True)
        return True
    except Exception:
        logger.warning("notify_live_chat_raw(%s) ناموفق بود.", user_id, exc_info=True)
        return False


async def notify_ticket(bot, db, ticket_id: int, text: str, reply_markup=None) -> bool:
    """ارسال اعلان تیکت به تاپیک «تیکت‌ها» همراه با دکمه‌های «مشاهده کامل» و «پاسخ»؛ شناسه‌ی پیام برای
    پاسخ با ریپلای مدیران ثبت می‌شود. True یعنی اعلان واقعاً در گروه نشست (فراخوان دیگر پیام خصوصی نمی‌فرستد)."""
    if support_to_private(db):
        return False
    try:
        sent = await send_text(bot, db, TICKET_TOPIC, text, reply_markup or ticket_group_kb(ticket_id))
        if sent is None:
            return False
        try:
            await _db(db.link_ticket_group_message, sent.chat.id, sent.message_id, ticket_id)
        except Exception:
            logger.warning("ثبت پیام گروه برای تیکت #%s ناموفق بود.", ticket_id, exc_info=True)
        return True
    except Exception:
        logger.warning("notify_ticket(#%s) ناموفق بود.", ticket_id, exc_info=True)
        return False


async def notify_ticket_raw(bot_token: str, db, ticket_id: int, text: str, parse_mode: str = "HTML") -> bool:
    """مثل notify_ticket ولی با HTTP خام (برای مینی‌اپ). True یعنی اعلان در گروه نشست."""
    if support_to_private(db):
        return False
    try:
        result = await send_raw_to_group(
            bot_token, db, TICKET_TOPIC, text, parse_mode,
            reply_markup=ticket_group_kb_json(ticket_id), want_result=True,
        )
        if not result:
            return False
        if isinstance(result, dict) and result.get("message_id"):
            try:
                chat_id = (result.get("chat") or {}).get("id") or get_chat_id(db)
                await _db(db.link_ticket_group_message, chat_id, result["message_id"], ticket_id)
            except Exception:
                logger.warning("ثبت پیام گروه برای تیکت #%s ناموفق بود.", ticket_id, exc_info=True)
        return True
    except Exception:
        logger.warning("notify_ticket_raw(#%s) ناموفق بود.", ticket_id, exc_info=True)
        return False


async def handle_group_ticket_reply(bot, db, message) -> bool:
    """ریپلای یک مدیر روی اعلان تیکت داخل تاپیک «تیکت‌ها» را به‌عنوان پاسخ تیکت برای کاربر می‌فرستد.
    True یعنی پیام مربوط به یک تیکت بود و مصرف شد."""
    reply = message.reply_to_message
    user = message.from_user
    if reply is None or user is None or not message.text:
        return False
    ticket_id = await _db(db.get_ticket_id_by_group_message, message.chat.id, reply.message_id)
    if not ticket_id:
        return await _handle_group_live_chat_reply(bot, db, message)
    ticket = await _db(db.get_ticket, ticket_id)
    if not ticket:
        return False

    async def _say(text: str):
        try:
            await bot.send_message(
                message.chat.id, text, message_thread_id=message.message_thread_id,
                reply_to_message_id=message.message_id,
            )
        except Exception:
            logger.warning("ارسال وضعیت پاسخ تیکت #%s به گروه ناموفق بود.", ticket_id, exc_info=True)

    if not await _db(db.is_admin, user.id):
        return True
    allowed = await _db(db.list_ticket_admin_ids_for_department, ticket["department_id"])
    if user.id not in set(allowed) and not await _db(db.is_owner, user.id):
        await _say(tr("⛔️ شما به این بخش از تیکت‌ها دسترسی ندارید."))
        return True
    if ticket["status"] == "closed":
        await _say(tr("⛔️ این تیکت بسته شده است."))
        return True
    if ticket["claimed_by"] and ticket["claimed_by"] != user.id and not await _db(db.is_owner, user.id):
        await _say(tr("⛔️ این تیکت توسط ادمین دیگری در حال پاسخ است."))
        return True
    try:
        from notification_i18n import send_telegram
        await send_telegram(
            bot, db, ticket["user_id"],
            f"🎫 پاسخ پشتیبانی به تیکت «{ticket['subject']}» (#{ticket_id}):\n\n{message.html_text}",
        )
        await _db(db.claim_ticket_if_open, ticket_id, user.id)
        await _db(db.add_ticket_message, ticket_id, "admin", message.text)
    except Exception:
        logger.warning("ارسال پاسخ تیکت #%s از گروه ناموفق بود.", ticket_id, exc_info=True)
        await _say(tr("⛔️ ارسال پاسخ با خطا مواجه شد."))
        return True
    await _say(tr(f"✅ پاسخ به تیکت #{ticket_id} ارسال شد."))
    return True


async def _handle_group_live_chat_reply(bot, db, message) -> bool:
    """ریپلای مدیر روی اعلان چت زنده در تاپیک گروه را به‌عنوان پاسخ چت زنده برای کاربر می‌فرستد."""
    reply = message.reply_to_message
    user = message.from_user
    target_id = await _db(db.get_live_chat_user_by_group_message, message.chat.id, reply.message_id)
    if not target_id:
        return False

    async def _say(text: str):
        try:
            await bot.send_message(
                message.chat.id, text, message_thread_id=message.message_thread_id,
                reply_to_message_id=message.message_id,
            )
        except Exception:
            logger.warning("ارسال وضعیت پاسخ چت زنده %s به گروه ناموفق بود.", target_id, exc_info=True)

    if not await _db(db.is_admin, user.id):
        return True
    is_owner = await _db(db.is_owner, user.id)
    conv = await _db(db.get_support_conversation, target_id)
    assigned = conv["assigned_admin_id"] if conv else None
    if assigned and assigned != user.id and not is_owner:
        await _say(tr("⛔️ این گفتگو در حال حاضر توسط ادمین دیگری پاسخ داده می‌شود."))
        return True
    try:
        from notification_i18n import send_telegram
        await send_telegram(bot, db, target_id, f"📩 پاسخ پشتیبانی:\n\n{message.html_text}")
        if not is_owner:
            await _db(db.set_support_conversation_admin, target_id, user.id)
        await _db(db.add_support_message, target_id, "admin", message.text)
    except Exception:
        logger.warning("ارسال پاسخ چت زنده‌ی %s از گروه ناموفق بود.", target_id, exc_info=True)
        await _say(tr("⛔️ ارسال پاسخ با خطا مواجه شد."))
        return True
    await _say(tr("✅ پاسخ ارسال شد."))
    return True


async def _ticket_group_access_error(db, user_id: int, ticket, for_reply: bool):
    """متن خطا اگر این مدیر اجازه‌ی کار روی تیکت را ندارد، وگرنه None."""
    if not await _db(db.is_admin, user_id):
        return tr("⛔️ این دکمه‌ها فقط برای مدیران فعال است.")
    allowed = await _db(db.list_ticket_admin_ids_for_department, ticket["department_id"])
    is_owner = await _db(db.is_owner, user_id)
    if user_id not in set(allowed) and not is_owner:
        return tr("⛔️ شما به این بخش از تیکت‌ها دسترسی ندارید.")
    if for_reply:
        if ticket["status"] == "closed":
            return tr("⛔️ این تیکت بسته شده است.")
        if ticket["claimed_by"] and ticket["claimed_by"] != user_id and not is_owner:
            return tr("⛔️ این تیکت توسط ادمین دیگری در حال پاسخ است.")
    return None


async def build_ticket_thread_html(db, ticket) -> str:
    """متن کامل گفتگوی تیکت (HTML امن)؛ اگر از سقف تلگرام بلندتر شد، قدیمی‌ترین پیام‌ها کوتاه می‌شوند."""
    messages = await _db(db.get_ticket_messages, ticket["id"])
    user = await _db(db.get_user, ticket["user_id"])
    department = await _db(db.get_ticket_department, ticket["department_id"]) if ticket["department_id"] else None
    keys = ticket.keys() if hasattr(ticket, "keys") else []
    prio_labels = {"high": "زیاد", "medium": "متوسط", "low": "کم"}
    status_labels = {"open": "باز", "answered": "پاسخ داده شده", "closed": "بسته"}
    head = [
        f"🎫 <b>تیکت #{ticket['id']}</b> — {html.escape(status_labels.get(ticket['status'], str(ticket['status'])))}",
        f"👤 کاربر: {user_link(ticket['user_id'], (user['first_name'] if user else '') or '', (user['username'] if user else '') or '')}",
        f"📌 موضوع: {html.escape(str(ticket['subject'] or ''))}",
        f"🧩 بخش: {html.escape(department['name'] if department else 'عمومی')}",
    ]
    if "priority" in keys and ticket["priority"]:
        head.append(f"🚦 اولویت: {prio_labels.get(ticket['priority'], '')}")
    if "ref_label" in keys and ticket["ref_label"]:
        head.append(f"📦 سرویس: {html.escape(str(ticket['ref_label']))}")
    body = []
    for m in messages:
        who = "👤 کاربر" if m["sender"] == "user" else "🛠 پشتیبانی"
        body.append(f"{who}: {html.escape(str(m['message'] or ''))}")
    limit = 3900 - sum(len(x) + 1 for x in head)
    kept, used = [], 0
    for line in reversed(body):
        if used + len(line) + 2 > limit:
            if not kept:
                kept.append(line[: max(0, limit - 1)] + "…")
            kept.append("… (پیام‌های قدیمی‌تر نمایش داده نشد)")
            break
        kept.append(line)
        used += len(line) + 2
    return "\n".join(head) + "\n\n" + "\n\n".join(reversed(kept))


async def handle_group_ticket_callback(bot, db, call) -> bool:
    """دکمه‌های «مشاهده کامل تیکت» و «پاسخ به تیکت» زیر اعلان تیکت در گروه. True یعنی مصرف شد."""
    data = call.data or ""
    action, _, raw_id = data.partition(":")
    if action not in ("grp_tk_view", "grp_tk_reply"):
        return False
    msg = call.message
    user = call.from_user
    if not raw_id.isdigit() or msg is None or user is None:
        await call.answer(tr("❌ درخواست نامعتبر است."), show_alert=True)
        return True
    ticket_id = int(raw_id)
    ticket = await _db(db.get_ticket, ticket_id)
    if not ticket:
        await call.answer(tr("تیکت یافت نشد."), show_alert=True)
        return True
    err = await _ticket_group_access_error(db, user.id, ticket, for_reply=(action == "grp_tk_reply"))
    if err:
        await call.answer(err, show_alert=True)
        return True
    thread_id = getattr(msg, "message_thread_id", None)

    async def _send(text: str, markup=None):
        sent = await bot.send_message(
            msg.chat.id, text, message_thread_id=thread_id, reply_to_message_id=msg.message_id,
            parse_mode="HTML", reply_markup=markup, disable_web_page_preview=True,
        )
        try:
            await _db(db.link_ticket_group_message, sent.chat.id, sent.message_id, ticket_id)
        except Exception:
            logger.warning("ثبت پیام گروه برای تیکت #%s ناموفق بود.", ticket_id, exc_info=True)
        return sent

    try:
        if action == "grp_tk_view":
            await _db(db.mark_ticket_read_by_admin, ticket_id)
            text = await build_ticket_thread_html(db, ticket)
            markup = None
            if ticket["status"] != "closed":
                markup = InlineKeyboardMarkup(inline_keyboard=[[
                    InlineKeyboardButton(text=tr("↩️ پاسخ به تیکت"), callback_data=f"grp_tk_reply:{ticket_id}"),
                ]])
            await _send(text, markup)
            await call.answer()
        else:
            label = html.escape(user.first_name or str(user.id))
            prompt = (
                f'<a href="tg://user?id={user.id}">{label}</a> '
                f"{html.escape(tr('پاسخ خود را برای تیکت'))} #{ticket_id} "
                f"{html.escape(tr('روی همین پیام ریپلای کنید و بنویسید.'))}"
            )
            await _send(prompt, ForceReply(selective=True, input_field_placeholder=tr(f"پاسخ تیکت #{ticket_id}…")))
            await call.answer()
    except Exception:
        logger.warning("پردازش دکمه‌ی تیکت #%s در گروه ناموفق بود.", ticket_id, exc_info=True)
        try:
            await call.answer(tr("⛔️ انجام عملیات با خطا مواجه شد."), show_alert=True)
        except Exception:
            pass
    return True


async def notify_raw(bot_token: str, db, topic_key: str, text: str, parse_mode: str = "HTML") -> bool:
    try:
        return bool(await send_raw_to_group(bot_token, db, topic_key, text, parse_mode))
    except Exception:
        logger.warning("notify_raw(%s) ناموفق بود.", topic_key, exc_info=True)
        return False


def build_block_toggle_text(user_row, tg_id: int, blocked: bool, actor_label: str) -> str:
    """متن کارت تاپیک «امنیت» برای بلاک/آنبلاک کاربر - مشترک بین بات، پنل وب
    و مینی‌اپ (سه مسیر مستقل تغییر وضعیت بلاک)."""
    name = html.escape((user_row["first_name"] if user_row else "") or "")
    username = (user_row["username"] if user_row else "") or ""
    handle = f" (@{html.escape(username)})" if username else ""
    icon = "🚫" if blocked else "✅"
    action = "بلاک شد" if blocked else "آنبلاک شد"
    return (
        f"{icon} کاربر {action}\n\n"
        f"👤 {name}{handle}\n"
        f"🆔 <code>{tg_id}</code>\n"
        f"👮 توسط: {html.escape(actor_label)}"
    )


async def notify_test_config(bot, db, user_id: int, name: str, username, detail_html: str) -> None:
    """اعلان تحویل کانفیگ تست به تاپیک «تست»؛ بدون گروه گزارش چیزی ارسال نمی‌شود."""
    handle = f" (@{html.escape(username)})" if username else ""
    from datetime import datetime
    from jalali import to_jalali_str
    text = (
        "🧪 کانفیگ تست تحویل داده شد\n\n"
        f"👤 <a href=\"tg://user?id={user_id}\">{html.escape(name or '')}</a>{handle}\n"
        f"🆔 <code>{user_id}</code>\n"
        f"{detail_html}\n\n"
        "💡 پیشنهاد: یه پیام براش بفرست و ترغیبش کن به خرید اکانت 😍\n"
        f"🕒 {to_jalali_str(datetime.now(), with_time=True)}"
    )
    try:
        import keyboards as _kb
        await send_text(bot, db, "test", text, _kb.user_quick_actions_kb(user_id))
    except Exception:
        logger.warning("ارسال اعلان کانفیگ تست ناموفق بود.", exc_info=True)


def build_prize_text(source_label: str, user_id: int, name: str, username, detail: str, html_mode: bool = True) -> str:
    """متن کارت تاپیک «جوایز» برای هر جایزه‌ای که به کاربر داده می‌شود (گردونه، قرعه‌کشی، هدیه‌ی عضویت)."""
    handle = f" (@{username})" if username else ""
    if html_mode:
        who = f'<a href="tg://user?id={user_id}">{html.escape(name or str(user_id))}</a>{html.escape(handle)}'
        return f"🎁 {html.escape(source_label)}\n\n👤 {who}\n🆔 <code>{user_id}</code>\n{detail}"
    return f"🎁 {source_label}\n\n👤 {name or user_id}{handle}\n🆔 {user_id}\n{detail}"


async def notify_prize(bot, db, source_label: str, user_id: int, name: str, username, detail_html: str) -> None:
    """گزارش جایزه به تاپیک «جوایز»؛ بدون گروه گزارش چیزی ارسال نمی‌شود."""
    try:
        await send_text(bot, db, "prize", build_prize_text(source_label, user_id, name, username, detail_html))
    except Exception:
        logger.warning("ارسال گزارش جایزه ناموفق بود.", exc_info=True)


async def notify_prize_raw(bot_token: str, db, source_label: str, user_id: int, name: str, username, detail_text: str) -> None:
    """مثل notify_prize برای مسیرهایی که فقط توکن بات دارند (متن ساده، بدون HTML)."""
    try:
        await send_raw_to_group(bot_token, db, "prize", build_prize_text(source_label, user_id, name, username, detail_text, html_mode=False))
    except Exception:
        logger.warning("ارسال گزارش جایزه (raw) ناموفق بود.", exc_info=True)


@dataclass
class SyncReport:
    created: int = 0
    reopened: int = 0
    recreated: int = 0
    skipped_disabled: int = 0
    failed: int = 0
    pending: int = 0
    pending_keys: list = field(default_factory=list)

    def summary(self) -> str:
        parts = [f"{self.created} تاپیک جدید", f"{self.recreated} بازسازی", f"{self.reopened} بازبازشده"]
        text = "، ".join(parts)
        if self.skipped_disabled:
            text += f" ({self.skipped_disabled} تاپیک غیرفعال ساخته نشد)"
        if self.pending:
            text += (f" — ⏳ {self.pending} تاپیک به‌خاطر محدودیت سرعت تلگرام در پس‌زمینه و با فاصله ساخته می‌شود "
                     "(نیازی به کار دیگری نیست)")
        if self.failed:
            text += f" — ⚠️ {self.failed} مورد ناموفق"
        return text


def _ordered_specs():
    """ضروری‌ها (قفل‌شده: «خطا» و «سایر») اول ساخته می‌شوند تا گزارش‌ها همیشه جایی برای نشستن داشته باشند."""
    return sorted(TOPIC_SPECS, key=lambda sp: 0 if sp.locked else 1)


async def _validate_group(bot, chat_id: int) -> None:
    try:
        chat = await bot.get_chat(chat_id)
    except TelegramAPIError:
        raise SetupError("چت پیدا نشد. بات را به گروه اضافه کن و آیدی عددی درست را بفرست.")
    if chat.type != "supergroup":
        raise SetupError("این چت سوپرگروه نیست. یک سوپرگروه بساز یا گروه را به سوپرگروه تبدیل کن.")
    if not getattr(chat, "is_forum", False):
        raise SetupError("حالت «تاپیک‌ها» (Topics) در تنظیمات گروه روشن نیست.")


async def sync_topics(bot, db, chat_id: int, rebuild_missing: bool = True,
                      budget: float = None, patient: bool = False) -> SyncReport:
    """تاپیک‌های فعال را کامل می‌کند: ناموجود می‌سازد، بسته‌شده را دوباره باز می‌کند و
    تاپیکی را که در تلگرام پاک شده از نو می‌سازد. تاپیک غیرفعال ساخته نمی‌شود.

    ساخت‌ها با فاصله‌ی TOPIC_CREATE_GAP انجام می‌شود. اگر budget (ثانیه) تمام شود یا تلگرام Flood بدهد
    (و patient=False باشد)، بقیه‌ی تاپیک‌ها حذف نمی‌شوند؛ در report_.pending_keys ثبت می‌شوند تا کار
    پس‌زمینه (schedule_background_sync) آن‌ها را کامل کند. patient=True یعنی منتظر Flood می‌ماند."""
    report_ = SyncReport()
    existing = await _db(db.get_report_topics, chat_id)
    prefs = await _db(load_prefs, db)
    deadline = (time.monotonic() + budget) if budget else None
    out_of_time = False
    for spec in _ordered_specs():
        key = spec.key
        if not is_enabled(db, key, prefs):
            report_.skipped_disabled += 1
            continue
        thread_id = existing.get(key)
        needs_create = not thread_id
        if out_of_time or (not patient and needs_create and _flood_remaining(chat_id) > FOREGROUND_MAX_WAIT) \
                or (deadline and time.monotonic() > deadline and needs_create):
            if needs_create:
                out_of_time = True
                report_.pending += 1
                report_.pending_keys.append(key)
                continue
        try:
            if needs_create:
                async with _topic_lock:
                    await _create_topic(bot, db, chat_id, key, patient=patient)
                report_.created += 1
                await asyncio.sleep(TOPIC_CREATE_GAP)
                continue
            try:
                await bot.reopen_forum_topic(chat_id, thread_id)
                report_.reopened += 1
            except TelegramRetryAfter as e:
                _note_flood(chat_id, e.retry_after)
                if patient:
                    await asyncio.sleep(min(e.retry_after, BG_MAX_WAIT) + 1)
            except TelegramBadRequest as e:
                msg = str(e).lower()
                if "not_modified" in msg or "not modified" in msg:
                    pass
                elif rebuild_missing and any(m in msg for m in MISSING_THREAD_MARKERS):
                    async with _topic_lock:
                        await _create_topic(bot, db, chat_id, key, patient=patient)
                    report_.recreated += 1
                    await asyncio.sleep(TOPIC_CREATE_GAP)
                else:
                    raise
            await asyncio.sleep(0.2)
        except TelegramRetryAfter as e:
            _note_flood(chat_id, e.retry_after)
            out_of_time = True
            report_.pending += 1
            report_.pending_keys.append(key)
        except TelegramBadRequest as e:
            if "rights" in str(e).lower():
                raise SetupError("بات دسترسی ساخت تاپیک ندارد. بات را ادمین گروه کن و گزینه‌ی Manage Topics را روشن کن.")
            logger.warning("همگام‌سازی تاپیک %s ناموفق بود: %s", key, e)
            report_.failed += 1
        except TelegramAPIError as e:
            logger.warning("همگام‌سازی تاپیک %s ناموفق بود: %s", key, e)
            report_.failed += 1
    return report_


async def _background_sync(bot, db, chat_id: int) -> None:
    """ساخت صبورانه‌ی تاپیک‌های باقی‌مانده؛ بین هر دو تاپیک فاصله می‌گذارد و Flood را به‌طور کامل صبر می‌کند."""
    try:
        for _round in range(3):
            rep = await sync_topics(bot, db, chat_id, patient=True)
            if not rep.pending and not rep.failed:
                break
            await asyncio.sleep(30)
        logger.info("ساخت پس‌زمینه‌ی تاپیک‌های گروه %s تمام شد.", chat_id)
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.warning("ساخت پس‌زمینه‌ی تاپیک‌های گروه %s ناموفق بود.", chat_id, exc_info=True)
    finally:
        _bg_tasks.pop(chat_id, None)


def schedule_background_sync(bot, db, chat_id: int) -> bool:
    """کار پس‌زمینه را (اگر در حال اجرا نیست) شروع می‌کند؛ True یعنی تازه شروع شد."""
    task = _bg_tasks.get(chat_id)
    if task and not task.done():
        return False
    _bg_tasks[chat_id] = asyncio.create_task(_background_sync(bot, db, chat_id))
    return True


async def setup_group(bot, db, chat_id: int) -> SyncReport:
    """گروه را اعتبارسنجی می‌کند و تاپیک‌های فعال ناموجود را می‌سازد (همه‌ی تاپیک‌ها؛ بخشی که به‌خاطر
    محدودیت تلگرام در همین لحظه ممکن نیست در پس‌زمینه کامل می‌شود). گزارش همگام‌سازی را برمی‌گرداند."""
    await _validate_group(bot, chat_id)
    try:
        rep = await sync_topics(bot, db, chat_id, budget=FOREGROUND_BUDGET)
    except TelegramBadRequest as e:
        raise SetupError(f"ساخت تاپیک ناموفق بود: {e}")

    previous = db.get_setting(SETTING_CHAT_ID, "") or ""
    await _db(db.set_setting, SETTING_CHAT_ID, str(chat_id))
    if rep.pending:
        schedule_background_sync(bot, db, chat_id)
    sent = await send_text(bot, db, DEFAULT_TOPIC, "✅ گروه گزارش فعال شد. از این پس گزارش‌ها در تاپیک مربوط به خودشان ارسال می‌شوند.")
    if sent is None and not rep.pending:
        await _db(db.set_setting, SETTING_CHAT_ID, previous)
        raise SetupError("ارسال پیام در گروه ناموفق بود. مطمئن شو بات ادمین گروه است و اجازه‌ی ارسال پیام دارد.")
    return rep


async def full_sync(bot, db, chat_id: int) -> SyncReport:
    """همگام‌سازی کامل برای دکمه‌ی «بررسی و ترمیم»؛ گزارش تفصیلی برمی‌گرداند. تاپیک‌هایی که در همین لحظه
    به‌خاطر محدودیت تلگرام ساخته نشدند در پس‌زمینه کامل می‌شوند."""
    await _validate_group(bot, chat_id)
    try:
        rep = await sync_topics(bot, db, chat_id, budget=FOREGROUND_BUDGET)
    except TelegramBadRequest as e:
        raise SetupError(f"همگام‌سازی ناموفق بود: {e}")
    if rep.pending:
        schedule_background_sync(bot, db, chat_id)
    return rep


async def send_test(bot, db, topic_key: str) -> bool:
    """پیام تست به همان تاپیک (بدون فالبک به پیام خصوصی)؛ برای دکمه‌ی «تست» مدیریت تاپیک."""
    if topic_key not in SPECS or get_chat_id(db) is None:
        return False
    name = await _db(topic_display_name, db, get_chat_id(db), topic_key)
    text = f"🧪 پیام تست — {name}\n🕒 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
    _key, silent = resolve_topic(db, topic_key)
    sent = await send_to_group(
        bot, db, topic_key,
        lambda chat_id, thread_id: bot.send_message(chat_id, text, message_thread_id=thread_id, disable_notification=True),
    )
    return sent is not None


async def rebuild_topic(bot, db, chat_id: int, topic_key: str) -> int:
    """تاپیک را از نو می‌سازد (مثلاً وقتی تاپیک قدیمی خراب/شلوغ شده). تاپیک قدیمی فقط بسته می‌شود
    تا تاریخچه‌اش پاک نشود."""
    if topic_key not in SPECS:
        raise SetupError("تاپیک نامعتبر است.")
    old = (await _db(db.get_report_topics, chat_id)).get(topic_key)
    if old:
        try:
            await bot.close_forum_topic(chat_id, old)
        except TelegramAPIError:
            pass
    try:
        async with _topic_lock:
            return await _create_topic(bot, db, chat_id, topic_key)
    except TelegramRetryAfter as e:
        raise SetupError(f"تلگرام موقتاً ساخت تاپیک را محدود کرده؛ {e.retry_after} ثانیه‌ی دیگر دوباره امتحان کن.")
    except TelegramAPIError as e:
        raise SetupError(f"ساخت دوباره‌ی تاپیک ناموفق بود: {e}")


async def clear_group(db) -> None:
    await _db(db.set_setting, SETTING_CHAT_ID, "")
    await _db(db.clear_report_topics)


async def _raw_api(bot_token: str, method: str, payload: dict, timeout: int = 10):
    """فراخوانی خام Bot API؛ dict پاسخ تلگرام (یا None در خطای شبکه) را برمی‌گرداند."""
    url = f"https://api.telegram.org/bot{bot_token}/{method}"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(url, json=payload, timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
                return await resp.json()
    except Exception:
        logger.warning("فراخوانی خام %s ناموفق بود.", method, exc_info=True)
        return None


def _raw_retry_after(data) -> int:
    """اگر پاسخ خام تلگرام 429 بود، retry_after را برمی‌گرداند؛ وگرنه 0."""
    if isinstance(data, dict) and not data.get("ok") and data.get("error_code") == 429:
        try:
            return int((data.get("parameters") or {}).get("retry_after") or 5)
        except (TypeError, ValueError):
            return 5
    return 0


async def _raw_create_topic(bot_token: str, chat_id: int, topic_key: str, name: str = None, db=None):
    spec = SPECS.get(topic_key)
    if _flood_remaining(chat_id) > FOREGROUND_MAX_WAIT:
        return None
    payload = {"chat_id": chat_id, "name": name or (spec.name if spec else TOPICS[topic_key])}
    if spec:
        payload["icon_color"] = spec.color
    data = await _raw_api(bot_token, "createForumTopic", payload)
    if data and not data.get("ok") and "icon" in str(data.get("description", "")).lower():
        payload.pop("icon_color", None)
        data = await _raw_api(bot_token, "createForumTopic", payload)
    ra = _raw_retry_after(data)
    if ra:
        _note_flood(chat_id, ra)
        if ra > FOREGROUND_MAX_WAIT:
            return None
        await asyncio.sleep(ra + 1)
        data = await _raw_api(bot_token, "createForumTopic", payload)
    if not data or not data.get("ok"):
        return None
    thread_id = data["result"]["message_thread_id"]
    if db is not None and spec and _flood_remaining(chat_id) <= 0:
        try:
            text = await _db(intro_text, db, chat_id, topic_key)
            sent = await _raw_api(bot_token, "sendMessage", {
                "chat_id": chat_id, "text": text, "message_thread_id": thread_id, "disable_notification": True,
            })
            if sent and sent.get("ok"):
                await _raw_api(bot_token, "pinChatMessage", {
                    "chat_id": chat_id, "message_id": sent["result"]["message_id"], "disable_notification": True,
                })
            elif _raw_retry_after(sent):
                _note_flood(chat_id, _raw_retry_after(sent))
        except Exception:
            logger.debug("ارسال/پین پیام راهنمای تاپیک %s (raw) ناموفق بود.", topic_key, exc_info=True)
    return thread_id


async def _raw_send_message(bot_token: str, chat_id: int, text: str, thread_id: int = None, parse_mode: str = None, silent: bool = False,
                            reply_markup: dict = None, want_result: bool = False):
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = {"chat_id": chat_id, "text": text}
    if thread_id:
        payload["message_thread_id"] = thread_id
    if parse_mode:
        payload["parse_mode"] = parse_mode
    if silent:
        payload["disable_notification"] = True
    if reply_markup:
        payload["reply_markup"] = reply_markup
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(url, json=payload, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status == 200:
                    if want_result:
                        try:
                            return (await resp.json()).get("result") or True
                        except Exception:
                            return True
                    return True
                body = (await resp.text()).lower()
                if thread_id and any(marker in body for marker in MISSING_THREAD_MARKERS):
                    return None
                return False
    except Exception:
        logger.warning("ارسال پیام HTTP خام به تلگرام ناموفق بود.", exc_info=True)
        return False


async def _raw_fallback_thread(db, chat_id: int, key: str):
    """وقتی تلگرام ساخت تاپیک را محدود کرده، گزارش موقتاً به تاپیک «سایر» (اگر ساخته شده) می‌رود."""
    if key == DEFAULT_TOPIC:
        return None
    return (await _db(db.get_report_topics, chat_id)).get(DEFAULT_TOPIC)


async def send_raw_to_group(bot_token: str, db, topic_key: str, text: str, parse_mode: str = None,
                            reply_markup: dict = None, want_result: bool = False):
    """فقط تلاش برای ارسال به تاپیک گروه گزارش با HTTP خام؛ اگر گروه تنظیم
    نباشد یا ارسال ناموفق باشد False برمی‌گرداند (بدون فالبک به پیام خصوصی -
    آن تصمیم به عهده‌ی فراخوان است). تاپیک غیرفعال به «سایر» می‌رود."""
    if not bot_token:
        return False
    chat_id = get_chat_id(db)
    if chat_id is None:
        return False
    key, silent = resolve_topic(db, topic_key)
    topics = await _db(db.get_report_topics, chat_id)
    thread_id = topics.get(key)

    async def _create():
        name = await _db(topic_display_name, db, chat_id, key)
        new_id = await _raw_create_topic(bot_token, chat_id, key, name, db)
        if new_id:
            await _db(db.set_report_topic, chat_id, key, new_id)
        return new_id

    if not thread_id:
        thread_id = await _create() or await _raw_fallback_thread(db, chat_id, key)
    if not thread_id:
        return False
    result = await _raw_send_message(bot_token, chat_id, text, thread_id, parse_mode, silent, reply_markup, want_result)
    if result is None:
        thread_id = await _create()
        if not thread_id:
            return False
        result = await _raw_send_message(bot_token, chat_id, text, thread_id, parse_mode, silent, reply_markup, want_result)
    if result:
        await _db(_bump_stat, db, chat_id, key)
    return result if want_result else bool(result)


async def _raw_send_photo(bot_token: str, chat_id: int, thread_id: int, caption: str, reply_markup: str,
                         photo_bytes: bytes, filename: str, content_type: str):
    form = aiohttp.FormData()
    form.add_field("chat_id", str(chat_id))
    form.add_field("message_thread_id", str(thread_id))
    form.add_field("caption", caption[:1000])
    if reply_markup:
        form.add_field("reply_markup", reply_markup)
    form.add_field("photo", photo_bytes, filename=filename, content_type=content_type)
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                f"https://api.telegram.org/bot{bot_token}/sendPhoto", data=form,
                timeout=aiohttp.ClientTimeout(total=30),
            ) as resp:
                data = await resp.json()
                if data.get("ok"):
                    return data["result"], True
                desc = str(data.get("description", "")).lower()
                return None, any(marker in desc for marker in MISSING_THREAD_MARKERS)
    except Exception:
        logger.warning("ارسال عکس رسید به گروه گزارش با HTTP خام ناموفق بود.", exc_info=True)
        return None, False


async def send_raw_photo_to_group(bot_token: str, db, topic_key: str, caption: str, reply_markup: str,
                                  photo_bytes: bytes, filename: str, content_type: str):
    """ارسال عکس رسید با HTTP خام به تاپیک گروه گزارش؛ پیام تلگرام یا None برمی‌گرداند."""
    if not bot_token:
        return None
    chat_id = get_chat_id(db)
    if chat_id is None:
        return None
    key, _silent = resolve_topic(db, topic_key)
    thread_id = (await _db(db.get_report_topics, chat_id)).get(key)

    async def _create():
        name = await _db(topic_display_name, db, chat_id, key)
        new_id = await _raw_create_topic(bot_token, chat_id, key, name, db)
        if new_id:
            await _db(db.set_report_topic, chat_id, key, new_id)
        return new_id

    if not thread_id:
        thread_id = await _create() or await _raw_fallback_thread(db, chat_id, key)
    if not thread_id:
        return None
    msg, thread_missing = await _raw_send_photo(bot_token, chat_id, thread_id, caption, reply_markup, photo_bytes, filename, content_type)
    if msg is None and thread_missing:
        thread_id = await _create()
        if not thread_id:
            return None
        msg, _ = await _raw_send_photo(bot_token, chat_id, thread_id, caption, reply_markup, photo_bytes, filename, content_type)
    if msg is not None:
        await _db(_bump_stat, db, chat_id, key)
    return msg


async def report_raw(bot_token: str, db, topic_key: str, text: str, senior_only: bool = True, parse_mode: str = None) -> bool:
    """مثل ``report()`` بالا، ولی برای پردازه‌هایی (مثل پنل وب مستقل) که شیء
    Bot از aiogram در اختیار ندارند و فقط توکن بات را دارند - با HTTP خام به
    Telegram Bot API وصل می‌شود. اول تلاش می‌کند در تاپیک مربوطه‌ی گروه گزارش
    پست کند؛ اگر گروه تنظیم نبود یا ارسال ناموفق بود، به پیام خصوصی ادمین‌های
    ارشد برمی‌گردد."""
    if await send_raw_to_group(bot_token, db, topic_key, text, parse_mode):
        return True
    try:
        admin_ids = await _db(db.list_admins)
    except Exception:
        logger.exception("خواندن لیست ادمین‌ها برای ارسال گزارش خام ناموفق بود.")
        return False
    delivered = False
    for admin_id in admin_ids:
        if senior_only and not db.is_senior_admin(admin_id):
            continue
        if await _raw_send_message(bot_token, admin_id, text, None, parse_mode):
            delivered = True
    return delivered


class ReportGroupGuardMiddleware(BaseMiddleware):
    """پیام‌های داخل گروه گزارش را نادیده می‌گیرد و دکمه‌های آن را فقط برای مدیران فعال نگه می‌دارد."""

    def __init__(self, db):
        super().__init__()
        self.db = db

    async def __call__(self, handler, event, data: dict):
        chat_id = get_chat_id(self.db)
        if chat_id is None:
            return await handler(event, data)
        if isinstance(event, Message):
            if event.chat.id == chat_id:
                bot = data.get("bot")
                if bot is not None:
                    try:
                        await handle_group_ticket_reply(bot, self.db, event)
                    except Exception:
                        logger.warning("پردازش ریپلای تیکت در گروه گزارش ناموفق بود.", exc_info=True)
                return None
        elif isinstance(event, CallbackQuery):
            message = event.message
            user = event.from_user
            if message is not None and message.chat.id == chat_id:
                if user is None or not self.db.is_admin(user.id):
                    try:
                        await event.answer(tr("⛔️ این دکمه‌ها فقط برای مدیران فعال است."), show_alert=True)
                    except Exception:
                        logger.warning("پاسخ به دکمه‌ی غیرمجاز در گروه گزارش ناموفق بود.", exc_info=True)
                    return None
                if (event.data or "").startswith(("grp_tk_view:", "grp_tk_reply:")):
                    bot = data.get("bot")
                    if bot is not None:
                        try:
                            await handle_group_ticket_callback(bot, self.db, event)
                        except Exception:
                            logger.warning("پردازش دکمه‌ی تیکت در گروه گزارش ناموفق بود.", exc_info=True)
                    return None
                if not (event.data or "").startswith(GROUP_CALLBACK_PREFIXES):
                    try:
                        await event.answer(tr("⛔️ منوی مدیریت در گروه گزارش در دسترس نیست؛ از پی‌وی بات استفاده کن."), show_alert=True)
                    except Exception:
                        logger.warning("پاسخ به دکمه‌ی خارج از لیست مجاز در گروه گزارش ناموفق بود.", exc_info=True)
                    return None
        return await handler(event, data)
#‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
# 		   		 		  	 	 		 		   		  	 	 		 			  		 				 			  	 
