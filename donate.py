# -*- coding: utf-8 -*-
"""حمایت مالی از سازنده‌ی پروژه (برای ادمین‌هایی که Shopvpn را نصب کرده‌اند).

- آدرس‌ها همان آدرس‌های README هستند و عمداً داخل کد ثابت‌اند (از راه دور خوانده نمی‌شوند).
- هدف و مبلغ جمع‌شده از فایل donate.json مخزن رسمی خوانده می‌شود؛ سازنده فقط همان
  فایل را روی گیت‌هاب ویرایش می‌کند و همه‌ی نصب‌ها نوار وضعیت جدید را می‌بینند.
- هیچ اطلاعاتی از نصب‌کننده ارسال یا ذخیره نمی‌شود.
"""

import asyncio
import json
import logging
import math
import os
import time

logger = logging.getLogger(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOCAL_FILE = os.path.join(BASE_DIR, "donate.json")

# عمداً همیشه مخزن رسمی، حتی روی فورک‌ها (SHOPVPN_UPDATE_* اینجا اثری ندارد)
REMOTE_URLS = (
    "https://raw.githubusercontent.com/mehdirafatpanah/Shopvpn/main/donate.json",
    "https://cdn.jsdelivr.net/gh/mehdirafatpanah/Shopvpn@main/donate.json",
)

ADDRESSES = (
    {"label": "USDT - BNB Smart Chain (BEP20)", "address": "0x2850B81d6605e3A9880F113c0250c4340e5887B0"},
    {"label": "USDT - TRON (TRC20)", "address": "TNEj4RYrzxteaJYxu9i2BMYm47xoB5oixM"},
)

CACHE_SECONDS = 3600
RETRY_SECONDS = 300
_cache = {"data": None, "until": 0.0}

TEXTS = {
    "fa": {
        "menu": "❤️ حمایت از پروژه",
        "title": "حمایت از سازنده‌ی Shopvpn",
        "intro": "Shopvpn رایگان است. اگر برایت مفید بوده و دوست داشتی، می‌توانی از ادامه‌ی توسعه‌اش حمایت کنی. حمایت کاملاً اختیاری و ناشناس است.",
        "goal": "هدف",
        "raised": "جمع‌شده",
        "no_goal": "فعلاً هدفی تعیین نشده است.",
        "done": "🎉 هدف کامل شد، ممنون!",
        "updated": "آخرین به‌روزرسانی",
        "warning": "⚠️ فقط USDT و فقط روی همان شبکه‌ای که کنار آدرس نوشته شده بفرست.",
        "copy": "کپی",
        "copied": "کپی شد",
        "refresh": "🔄 به‌روزرسانی",
    },
    "en": {
        "menu": "❤️ Support the project",
        "title": "Support the Shopvpn developer",
        "intro": "Shopvpn is free. If it has been useful to you, you can support its development. Donating is entirely optional and anonymous.",
        "goal": "Goal",
        "raised": "Raised",
        "no_goal": "No goal has been set yet.",
        "done": "🎉 Goal reached, thank you!",
        "updated": "Last updated",
        "warning": "⚠️ Send USDT only, and only on the network shown next to the address.",
        "copy": "Copy",
        "copied": "Copied",
        "refresh": "🔄 Refresh",
    },
    "ru": {
        "menu": "❤️ Поддержать проект",
        "title": "Поддержать разработчика Shopvpn",
        "intro": "Shopvpn бесплатен. Если он вам полезен, вы можете поддержать его развитие. Пожертвование полностью добровольное и анонимное.",
        "goal": "Цель",
        "raised": "Собрано",
        "no_goal": "Цель пока не задана.",
        "done": "🎉 Цель достигнута, спасибо!",
        "updated": "Обновлено",
        "warning": "⚠️ Отправляйте только USDT и только в сети, указанной рядом с адресом.",
        "copy": "Копировать",
        "copied": "Скопировано",
        "refresh": "🔄 Обновить",
    },
    "zh": {
        "menu": "❤️ 支持本项目",
        "title": "支持 Shopvpn 开发者",
        "intro": "Shopvpn 是免费的。如果它对您有帮助，欢迎支持后续开发。捐赠完全自愿且匿名。",
        "goal": "目标",
        "raised": "已筹集",
        "no_goal": "暂未设定目标。",
        "done": "🎉 目标已达成，感谢支持！",
        "updated": "最后更新",
        "warning": "⚠️ 请仅发送 USDT，并且只使用地址旁标明的网络。",
        "copy": "复制",
        "copied": "已复制",
        "refresh": "🔄 刷新",
    },
}


def _lang(language) -> str:
    code = str(language or "en").lower().replace("_", "-").split("-")[0]
    return code if code in TEXTS else "en"


def _number(value) -> float:
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    return n if math.isfinite(n) and n > 0 else 0.0


def _localized(value) -> dict:
    if not isinstance(value, dict):
        return {}
    return {str(k): v.strip()[:600] for k, v in value.items() if isinstance(v, str) and v.strip()}


def parse(raw) -> dict:
    """متن donate.json را اعتبارسنجی می‌کند؛ ورودی خراب → ValueError."""
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("donate.json must be an object")
    return {
        "goal": _number(data.get("goal")),
        "raised": _number(data.get("raised")),
        "title": _localized(data.get("title")),
        "description": _localized(data.get("description")),
        "updated": str(data.get("updated") or "")[:32],
    }


async def _fetch_remote():
    try:
        import aiohttp
        timeout = aiohttp.ClientTimeout(total=8)
        async with aiohttp.ClientSession(timeout=timeout, trust_env=True) as session:
            for url in REMOTE_URLS:
                try:
                    async with session.get(url) as resp:
                        if resp.status != 200:
                            continue
                        return parse(await resp.text())
                except Exception:
                    logger.debug("donate.json fetch failed: %s", url, exc_info=True)
    except Exception:
        logger.debug("donate.json fetch failed", exc_info=True)
    return None


def _read_local() -> dict:
    try:
        with open(LOCAL_FILE, encoding="utf-8") as fh:
            return parse(fh.read())
    except (OSError, ValueError):
        return parse("{}")


async def load(force: bool = False) -> dict:
    now = time.monotonic()
    if not force and _cache["data"] is not None and now < _cache["until"]:
        return _cache["data"]
    remote = await _fetch_remote()
    if remote is not None:
        _cache.update(data=remote, until=now + CACHE_SECONDS)
    else:
        data = _cache["data"] or await asyncio.to_thread(_read_local)
        _cache.update(data=data, until=now + RETRY_SECONDS)
    return _cache["data"]


def format_amount(value: float) -> str:
    return f"{value:,.2f}".rstrip("0").rstrip(".")


async def status(language="en", force: bool = False) -> dict:
    """داده‌ی آماده‌ی نمایش برای ربات، وب پنل و مینی‌اپ."""
    data = await load(force)
    lang = _lang(language)
    texts = TEXTS[lang]
    goal, raised = data["goal"], data["raised"]
    percent = min(100, int(raised * 100 / goal)) if goal else 0
    return {
        "title": data["title"].get(lang) or texts["title"],
        "description": data["description"].get(lang) or texts["intro"],
        "goal": goal,
        "raised": raised,
        "goal_text": f"{format_amount(goal)} USDT",
        "raised_text": f"{format_amount(raised)} USDT",
        "percent": percent,
        "updated": data["updated"],
        "addresses": [dict(a) for a in ADDRESSES],
        "labels": texts,
    }


def progress_bar(percent: int, width: int = 12) -> str:
    filled = max(0, min(width, percent * width // 100))
    return "▰" * filled + "▱" * (width - filled)
