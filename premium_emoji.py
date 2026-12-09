# -*- coding: utf-8 -*-
"""ایموجی پرمیوم تلگرام: جایگزینی خودکار ایموجی‌های معمولی با custom emoji در همه‌ی پیام‌ها و دکمه‌های خروجی بات."""
import asyncio
import json
import logging
import re
import time

logger = logging.getLogger(__name__)

KEY_ENABLED = "premium_emoji_enabled"
KEY_BUTTONS = "premium_emoji_buttons"
KEY_MAP = "premium_emoji_map"

MAX_MAP_SIZE = 600
MAX_PER_FIELD = 50
CACHE_TTL = 60.0
SUSPEND_AFTER_FAILURES = 5
SUSPEND_SECONDS = 600

VS16 = "\ufe0f"
_ID_RE = re.compile(r"^\d{5,32}$")
_TAG_RE = re.compile(r"(<[^>]*>)")
_TAG_NAME_RE = re.compile(r"^<\s*(/?)\s*([A-Za-z][A-Za-z0-9-]*)")
_SKIP_TAGS = {"pre", "code", "tg-emoji", "a"}
_NESTABLE_ENTITIES = {"bold", "italic", "underline", "strikethrough", "spoiler", "blockquote", "expandable_blockquote"}
_EMOJI_ERROR_RE = re.compile(r"emoji|entit|icon|document_invalid", re.I)
_SKIN_TONES = "\U0001F3FB-\U0001F3FF"


class Config:
    __slots__ = ("enabled", "buttons", "mapping", "rx")

    def __init__(self, enabled=False, buttons=True, mapping=None, rx=None):
        self.enabled = enabled
        self.buttons = buttons
        self.mapping = mapping or {}
        self.rx = rx


EMPTY = Config()
_cache = {}


def norm(emoji: str) -> str:
    return (emoji or "").replace(VS16, "").strip()


def utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def parse_map(raw) -> dict:
    try:
        data = json.loads(raw) if isinstance(raw, str) and raw.strip() else {}
    except ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    out = {}
    for key, value in data.items():
        key = norm(str(key))
        value = str(value).strip()
        if key and _ID_RE.match(value):
            out[key] = value
    return out


def dump_map(mapping: dict) -> str:
    return json.dumps(mapping, ensure_ascii=False, separators=(",", ":"))


def build_regex(mapping: dict):
    if not mapping:
        return None
    keys = sorted(mapping, key=len, reverse=True)
    parts = ["".join(re.escape(ch) + VS16 + "?" for ch in key) for key in keys]
    return re.compile("(?:" + "|".join(parts) + ")(?![" + _SKIN_TONES + "\u200d])")


def build_config(enabled: bool, buttons: bool, raw) -> Config:
    mapping = parse_map(raw)
    return Config(enabled, buttons, mapping, build_regex(mapping))


def _read(db) -> Config:
    return build_config(
        (db.get_setting(KEY_ENABLED, "0") or "0") == "1",
        (db.get_setting(KEY_BUTTONS, "1") or "1") == "1",
        db.get_setting(KEY_MAP, "") or "",
    )


def _cache_key(db):
    return getattr(db, "db_path", None) or id(db)


async def get_config(db) -> Config:
    key = _cache_key(db)
    now = time.monotonic()
    hit = _cache.get(key)
    if hit and now - hit[0] < CACHE_TTL:
        return hit[1]
    try:
        cfg = await asyncio.to_thread(_read, db)
    except Exception:
        logger.debug("خواندن تنظیمات ایموجی پرمیوم ناموفق بود.", exc_info=True)
        cfg = hit[1] if hit else EMPTY
    _cache[key] = (now, cfg)
    return cfg


def invalidate(db=None) -> None:
    if db is None:
        _cache.clear()
    else:
        _cache.pop(_cache_key(db), None)


def load_map(db) -> dict:
    return parse_map(db.get_setting(KEY_MAP, "") or "")


def save_map(db, mapping: dict) -> None:
    db.set_setting(KEY_MAP, dump_map(mapping))
    invalidate(db)


def add_pairs(db, pairs, overwrite=True) -> tuple:
    """جفت‌های (ایموجی، آیدی) را ذخیره می‌کند؛ خروجی: (تعداد افزوده/تغییرکرده، تعداد ردشده به‌خاطر سقف)."""
    mapping = load_map(db)
    changed = rejected = 0
    seen = set()
    for key, emoji_id in pairs:
        key = norm(key)
        emoji_id = str(emoji_id).strip()
        if not key or not _ID_RE.match(emoji_id):
            continue
        if not overwrite and (key in seen):
            continue
        seen.add(key)
        if key not in mapping and len(mapping) >= MAX_MAP_SIZE:
            rejected += 1
            continue
        if mapping.get(key) != emoji_id:
            mapping[key] = emoji_id
            changed += 1
    if changed:
        save_map(db, mapping)
    return changed, rejected


def remove_keys(db, keys) -> int:
    mapping = load_map(db)
    removed = 0
    for key in keys:
        if mapping.pop(norm(key), None) is not None:
            removed += 1
    if removed:
        save_map(db, mapping)
    return removed


def clear_map(db) -> None:
    save_map(db, {})


def extract_pairs(text: str, entities) -> list:
    """از یک پیام حاوی ایموجی پرمیوم، جفت‌های (ایموجی معمولی، custom_emoji_id) را بیرون می‌کشد."""
    if not text or not entities:
        return []
    raw = text.encode("utf-16-le")
    out = []
    for ent in entities:
        if getattr(ent, "type", None) != "custom_emoji":
            continue
        emoji_id = getattr(ent, "custom_emoji_id", None)
        if not emoji_id:
            continue
        piece = raw[ent.offset * 2:(ent.offset + ent.length) * 2].decode("utf-16-le", errors="ignore")
        key = norm(piece)
        if key:
            out.append((key, emoji_id))
    return out


def find_plain_emojis(text: str, mapping: dict) -> list:
    rx = build_regex(mapping)
    if rx is None or not text:
        return []
    return [norm(m.group()) for m in rx.finditer(text)]


def _html_mode(text: str, cfg: Config) -> str:
    parts = _TAG_RE.split(text)
    skip = 0
    count = 0
    for idx, part in enumerate(parts):
        if idx % 2 == 1:
            tag = _TAG_NAME_RE.match(part)
            if tag and tag.group(2).lower() in _SKIP_TAGS and not part.rstrip().endswith("/>"):
                skip = max(0, skip - 1) if tag.group(1) else skip + 1
            continue
        if skip or not part:
            continue

        def repl(match):
            nonlocal count
            if count >= MAX_PER_FIELD:
                return match.group()
            count += 1
            return f'<tg-emoji emoji-id="{cfg.mapping[norm(match.group())]}">{match.group()}</tg-emoji>'

        parts[idx] = cfg.rx.sub(repl, part)
    return "".join(parts)


def _entity_mode(text: str, existing, cfg: Config, factory):
    existing = list(existing or [])
    blocked = [
        (e.offset, e.offset + e.length)
        for e in existing
        if getattr(e, "type", None) not in _NESTABLE_ENTITIES
    ]
    added = []
    for match in cfg.rx.finditer(text):
        if len(added) >= MAX_PER_FIELD:
            break
        start = utf16_len(text[:match.start()])
        length = utf16_len(match.group())
        if any(start < hi and start + length > lo for lo, hi in blocked):
            continue
        added.append(factory(
            type="custom_emoji", offset=start, length=length,
            custom_emoji_id=cfg.mapping[norm(match.group())],
        ))
    if not added:
        return None
    return sorted(existing + added, key=lambda e: e.offset)


def _resolve_parse_mode(bot, value):
    if value is None:
        return None
    if type(value).__name__ == "Default":
        try:
            value = getattr(bot.default, value.name, None)
        except Exception:
            return None
        if value is None:
            return None
    return str(getattr(value, "value", value))


def _fix_text(bot, holder, text_attr, ent_attr, cfg: Config, factory) -> bool:
    text = getattr(holder, text_attr, None)
    if not isinstance(text, str) or not text or not hasattr(holder, ent_attr):
        return False
    if not cfg.rx.search(text):
        return False
    entities = getattr(holder, ent_attr, None)
    mode = _resolve_parse_mode(bot, getattr(holder, "parse_mode", None))
    if entities or mode is None:
        new = _entity_mode(text, entities, cfg, factory)
        if new is None:
            return False
        setattr(holder, ent_attr, new)
        return True
    if mode.upper() == "HTML":
        new_text = _html_mode(text, cfg)
        if new_text == text:
            return False
        setattr(holder, text_attr, new_text)
        return True
    return False


def _fix_buttons(markup, cfg: Config) -> bool:
    rows = getattr(markup, "inline_keyboard", None)
    if not rows:
        return False
    changed = False
    for row in rows:
        for button in row:
            if getattr(button, "icon_custom_emoji_id", None):
                continue
            text = getattr(button, "text", None)
            if not isinstance(text, str):
                continue
            match = cfg.rx.match(text.lstrip())
            if not match:
                continue
            rest = text.lstrip()[match.end():].strip()
            if not rest:
                continue
            button.icon_custom_emoji_id = cfg.mapping[norm(match.group())]
            button.text = rest
            changed = True
    return changed


def _markup_has_match(markup, cfg: Config) -> bool:
    for row in getattr(markup, "inline_keyboard", None) or []:
        for button in row:
            text = getattr(button, "text", None)
            if isinstance(text, str) and cfg.rx.match(text.lstrip()):
                return True
    return False


def _default_factory(**kwargs):
    from aiogram.types import MessageEntity
    return MessageEntity(**kwargs)


def _media_items(method):
    media = getattr(method, "media", None)
    if isinstance(media, list):
        return media
    return [media] if media is not None and hasattr(media, "caption") else []


def _touches(method, cfg: Config) -> bool:
    for attr in ("text", "caption"):
        value = getattr(method, attr, None)
        if isinstance(value, str) and cfg.rx.search(value):
            return True
    for item in _media_items(method):
        value = getattr(item, "caption", None)
        if isinstance(value, str) and cfg.rx.search(value):
            return True
    if cfg.buttons and _markup_has_match(getattr(method, "reply_markup", None), cfg):
        return True
    return False


def apply(bot, method, cfg: Config, factory=_default_factory):
    """کپیِ اصلاح‌شده‌ی درخواست را برمی‌گرداند؛ اگر چیزی عوض نشود None. درخواست اصلی دست‌نخورده می‌ماند."""
    if cfg.rx is None or not _touches(method, cfg):
        return None
    clone = method.model_copy()
    changed = False
    if hasattr(clone, "text") and _fix_text(bot, clone, "text", "entities", cfg, factory):
        changed = True
    if hasattr(clone, "caption") and _fix_text(bot, clone, "caption", "caption_entities", cfg, factory):
        changed = True
    media = getattr(clone, "media", None)
    if isinstance(media, list):
        new_items = []
        for item in media:
            item = item.model_copy() if hasattr(item, "model_copy") else item
            if hasattr(item, "caption") and _fix_text(bot, item, "caption", "caption_entities", cfg, factory):
                changed = True
            new_items.append(item)
        clone.media = new_items
    elif media is not None and hasattr(media, "caption"):
        item = media.model_copy()
        if _fix_text(bot, item, "caption", "caption_entities", cfg, factory):
            clone.media = item
            changed = True
    markup = getattr(clone, "reply_markup", None)
    if cfg.buttons and markup is not None and _markup_has_match(markup, cfg):
        markup = markup.model_copy(deep=True)
        if _fix_buttons(markup, cfg):
            clone.reply_markup = markup
            changed = True
    return clone if changed else None


def _suspended(bot) -> bool:
    return time.monotonic() < getattr(bot, "_pe_suspend_until", 0.0)


async def prepare(bot, method, db):
    """درخواست خروجی را با ایموجی پرمیوم آماده می‌کند؛ None یعنی همان درخواست اصلی ارسال شود."""
    if _suspended(bot):
        return None
    if getattr(method, "business_connection_id", None) or getattr(method, "inline_message_id", None):
        return None
    cfg = await get_config(db)
    if not cfg.enabled or cfg.rx is None:
        return None
    return apply(bot, method, cfg)


def is_emoji_error(exc) -> bool:
    return bool(_EMOJI_ERROR_RE.search(str(exc)))


def note_success(bot) -> None:
    if getattr(bot, "_pe_failures", 0):
        bot._pe_failures = 0


def note_failure(bot) -> None:
    bot._pe_failures = getattr(bot, "_pe_failures", 0) + 1
    if bot._pe_failures >= SUSPEND_AFTER_FAILURES:
        bot._pe_failures = 0
        bot._pe_suspend_until = time.monotonic() + SUSPEND_SECONDS
        logger.warning("ایموجی پرمیوم به‌خاطر خطاهای پیاپی تلگرام به‌مدت %s ثانیه موقتاً کنار گذاشته شد.", SUSPEND_SECONDS)


async def send(bot, db, method, request_timeout, call):
    """ارسال درخواست با ایموجی پرمیوم؛ اگر تلگرام به‌خاطر آن رد کند، همان درخواست اصلی دوباره فرستاده می‌شود."""
    prepared = None
    if db is not None:
        try:
            prepared = await prepare(bot, method, db)
        except Exception:
            logger.debug("آماده‌سازی ایموجی پرمیوم ناموفق بود.", exc_info=True)
    if prepared is not None:
        try:
            result = await call(prepared, request_timeout=request_timeout)
        except Exception as exc:
            if type(exc).__name__ != "TelegramBadRequest" or not is_emoji_error(exc):
                raise
            note_failure(bot)
            logger.warning("ارسال با ایموجی پرمیوم رد شد؛ بدون آن دوباره ارسال می‌شود: %s", exc)
        else:
            note_success(bot)
            return result
    return await call(method, request_timeout=request_timeout)


_bot_cls = None


def new_bot(token: str, db, **kwargs):
    """بات یک‌بارمصرف (مینی‌اپ/پنل وب) که ارسال‌هایش هم ایموجی پرمیوم را اعمال می‌کند."""
    global _bot_cls
    if _bot_cls is None:
        from aiogram import Bot

        class PremiumBot(Bot):
            def __init__(self, *args, premium_db=None, **kw):
                super().__init__(*args, **kw)
                self._premium_db = premium_db

            async def __call__(self, method, request_timeout=None):
                return await send(self, self._premium_db, method, request_timeout, super().__call__)

        _bot_cls = PremiumBot
    if "default" not in kwargs:
        from aiogram.client.default import DefaultBotProperties
        from aiogram.enums import ParseMode
        kwargs["default"] = DefaultBotProperties(parse_mode=ParseMode.HTML)
    return _bot_cls(token=token, premium_db=db, **kwargs)
