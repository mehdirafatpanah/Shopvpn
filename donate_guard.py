# -*- coding: utf-8 -*-
"""چک یکپارچگی سیستم حمایت (LICENSE بند 8-f و 8-g).

فقط گزارش می‌دهد: چیزی را از کار نمی‌اندازد و داده‌ای به بیرون نمی‌فرستد.
"""

import asyncio
import logging
import os

import donate

logger = logging.getLogger(__name__)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

ADDRESSES = (
    "0x2850B81d6605e3A9880F113c0250c4340e5887B0",
    "TNEj4RYrzxteaJYxu9i2BMYm47xoB5oixM",
)
NOTICE_ADDRESSES = (
    "0x3c026D27DEbE24d659d6dDcF074b3063Fd47bc63",
    "TBm712Gdcbfp3Tkv1CpNgfwUfKuFNn8iWE",
)
SOURCE = "raw.githubusercontent.com/mehdirafatpanah/Shopvpn/"
MARKERS = {
    "keyboards.py": 'callback_data="adm_donate"',
    "handlers_admin.py": "admin_donate.register(",
    "admin_donate.py": "donate.status(",
    "admin_panel/server.py": '"/api/donate"',
    "admin_panel/static/app.js": "  initDonateFab();",
    "miniapp/server.py": '"/api/admin/donate"',
    "miniapp/static/app.js": "  initDonateFab();",
    # خود نقاط اجرای چک هم بررسی می‌شوند
    "main.py": "asyncio.create_task(donate_guard.watch(",
    "admin_panel/server.py": "\ndonate_guard.report()",
    "miniapp/server.py": "\ndonate_guard.report()",
    ".github/workflows/donate-guard.yml": "test_donate_guard",
}


def check(base_dir: str = BASE_DIR) -> list:
    problems = []
    if tuple(a.get("address") for a in donate.ADDRESSES) != ADDRESSES:
        problems.append("donate.py: addresses")
    if not donate.REMOTE_URLS or SOURCE not in donate.REMOTE_URLS[0]:
        problems.append("donate.py: data source")
    for name, marker in MARKERS.items():
        try:
            with open(os.path.join(base_dir, name), encoding="utf-8") as fh:
                found = marker in fh.read()
        except OSError:
            found = False
        if not found:
            problems.append(name)
    for name in ("NOTICE", "README.md", "README.fa.md"):
        try:
            with open(os.path.join(base_dir, name), encoding="utf-8") as fh:
                text = fh.read()
        except OSError:
            text = ""
        # NOTICE جفت آدرس مخصوص خودش را دارد
        expected = NOTICE_ADDRESSES if name == "NOTICE" else ADDRESSES
        if not all(a in text for a in expected):
            problems.append(name)
    return problems


def report() -> list:
    problems = check()
    if problems:
        logger.warning("Donation feature was modified (LICENSE 8-f): %s", ", ".join(problems))
    return problems


async def watch(token: str, owner_id: int, interval: int = 24 * 3600) -> None:
    while True:
        await notify(token, owner_id)
        await asyncio.sleep(interval)


async def notify(token: str, owner_id: int) -> None:
    problems = report()
    if not problems:
        return
    try:
        from aiogram import Bot
        bot = Bot(token=token)
        try:
            await bot.send_message(
                owner_id,
                "⚠️ سیستم حمایت از پروژه در این نصب دستکاری شده است.\n"
                "این کار نقض لایسنس ShopVPN (بند 8-f) است. فایل‌ها:\n" + "\n".join(problems),
            )
        finally:
            await bot.session.close()
    except Exception:
        logger.exception("Could not send the donation integrity warning")
