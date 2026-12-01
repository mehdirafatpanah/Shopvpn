# -*- coding: utf-8 -*-
"""تنظیمات و شرط‌های پیام ریچ؛ بدون وابستگی به aiogram تا در اسکیمای تنظیمات هم قابل استفاده باشد."""

import html as html_lib

SETTING_MODE = "rich_messages_mode"
MODE_OFF, MODE_ADMINS, MODE_PRIVATE, MODE_ALL = "off", "admins", "private", "all"
MODE_OPTIONS = [
    (MODE_OFF, "🔴 خاموش (پیش‌فرض)"),
    (MODE_ADMINS, "🛡 فقط ادمین‌ها"),
    (MODE_PRIVATE, "👤 فقط چت خصوصی"),
    (MODE_ALL, "🌐 همه"),
]
MODE_DEFAULT = MODE_OFF
USER_OFF_KEY = "rich_user_off_{}"
STAT_OK_KEY = "rich_stat_ok"
STAT_FAIL_KEY = "rich_stat_fail"
STAT_PLAIN_KEY = "rich_stat_plain_requests"

def esc(value) -> str:
    return html_lib.escape(str(value), quote=False)


def get_mode(db) -> str:
    try:
        mode = str(db.get_setting(SETTING_MODE, MODE_DEFAULT) or MODE_DEFAULT).strip().lower()
    except Exception:
        return MODE_DEFAULT
    return mode if mode in dict(MODE_OPTIONS) else MODE_DEFAULT


def user_disabled(db, chat_id: int) -> bool:
    try:
        return str(db.get_setting(USER_OFF_KEY.format(int(chat_id)), "0")) == "1"
    except Exception:
        return False


def set_user_disabled(db, chat_id: int, off: bool) -> None:
    db.set_setting(USER_OFF_KEY.format(int(chat_id)), "1" if off else "0")


def rich_allowed(db, chat_id: int) -> bool:
    if db is None:
        return False
    mode = get_mode(db)
    if mode == MODE_OFF:
        return False
    if user_disabled(db, chat_id):
        return False
    if mode == MODE_ADMINS:
        try:
            return bool(db.is_admin(int(chat_id)))
        except Exception:
            return False
    if mode == MODE_PRIVATE:
        return int(chat_id) > 0
    return True
