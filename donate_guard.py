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

SOURCE = 'https://raw.githubusercontent.com/mehdirafatpanah/Shopvpn/main/donate.json'
MARKERS = {
    "keyboards.py": 'callback_data="adm_donate"',
    "handlers_admin.py": "admin_donate.register(",
    "admin_donate.py": "donate.status(",
    "donate.py": "nowpayments",
    "donate_sync.py": '"finished"',
    "admin_panel/static/app.js": "  initDonateFab();",
    ".github/workflows/donate.yml": "donate_sync.py",
    "miniapp/static/app.js": "  initDonateFab();",
    # خود نقاط اجرای چک هم بررسی می‌شوند
    "main.py": "asyncio.create_task(donate_guard.watch(",
    "admin_panel/server.py": "\ndonate_guard.report()",
    "miniapp/server.py": "\ndonate_guard.report()",
    ".github/workflows/donate-guard.yml": "test_donate_guard",
}


def check(base_dir: str = BASE_DIR) -> list:
    problems = []
    if donate.REMOTE_URLS != (SOURCE,):
        problems.append("donate.py: data source")
    for name, marker in MARKERS.items():
        try:
            with open(os.path.join(base_dir, name), encoding="utf-8") as fh:
                found = marker in fh.read()
        except OSError:
            found = False
        if not found:
            problems.append(name)
    for name, marker in [('NOTICE','NOWPayments'), ('README.md','NOWPayments'), ('README.fa.md','NOWPayments'),
                         ('admin_panel/server.py','"/api/donate"'), ('miniapp/server.py','"/api/admin/donate"'),
                         ('donate_sync.py','api.nowpayments.io')]:
        try:
            with open(os.path.join(base_dir, name), encoding="utf-8") as fh:
                text = fh.read()
        except OSError:
            text = ""
        if marker not in text:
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
