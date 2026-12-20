# -*- coding: utf-8 -*-
"""هدیه‌ی عضویت: زمان انتظار بر حسب روز/ساعت/دقیقه یا بلافاصله.
اجرا: python -m unittest test_signup_gift_delay -v"""
import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta

os.environ.setdefault("BOT_TOKEN", "123:test")
os.environ.setdefault("OWNER_ID", "1")

import config  # noqa: E402

_TMP = tempfile.mkdtemp(prefix="signup_gift_delay_test_")
config.DB_PATH = os.path.join(_TMP, "bot.db")

import extra_settings_schema as xs  # noqa: E402
import signup_gift as sg  # noqa: E402
from database import Database  # noqa: E402


def _ts(minutes_ago: int) -> str:
    return (datetime.utcnow() - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%d %H:%M:%S")


class ParseTests(unittest.TestCase):
    def test_parse(self):
        p = sg.parse_delay_minutes
        self.assertEqual(p("0"), 0)
        self.assertEqual(p("فوری"), 0)
        self.assertEqual(p("بلافاصله"), 0)
        self.assertEqual(p("30m"), 30)
        self.assertEqual(p("2h"), 120)
        self.assertEqual(p("3d"), 3 * 1440)
        self.assertEqual(p("3"), 3 * 1440)  # بدون واحد = روز (سازگار با قبل)
        self.assertEqual(p("۲ ساعت"), 120)
        self.assertEqual(p("1d 12h"), 1440 + 720)
        self.assertEqual(p("2 ساعت و 30 دقیقه"), 150)
        self.assertEqual(p("1.5h"), 90)
        self.assertIsNone(p(""))
        self.assertIsNone(p("abc"))
        self.assertIsNone(p("2x"))
        self.assertIsNone(p("-1"))
        self.assertIsNone(p("999d"))

    def test_split_and_format(self):
        self.assertEqual(sg.split_delay(0), (0, 0, 0))
        self.assertEqual(sg.split_delay(1440 + 150), (1, 2, 30))
        self.assertIn("بلافاصله", sg.format_delay(0))
        self.assertIn("2 ساعت", sg.format_delay(120))
        self.assertIn("1 روز", sg.format_delay(1440 + 120))

    def test_schema_has_hour_and_minute_fields(self):
        keys = {f["key"] for sec in xs.EXTRA_SETTINGS_GROUPS if sec["id"] == "signup_gift" for f in sec["fields"]} \
            if hasattr(xs, "EXTRA_SETTINGS_GROUPS") else set()
        if keys:
            self.assertTrue({"signup_gift_delay_days", "signup_gift_delay_hours", "signup_gift_delay_minutes"} <= keys)


class GrantTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(os.path.join(_TMP, f"t{time.time_ns()}.db"))
        self.db.init_db(owner_id=1)
        with self.db._get_conn() as conn:
            conn.execute("DELETE FROM users")
        self.db.set_setting("signup_gift_enabled", "1")
        self.db.set_setting("signup_gift_amount", "5000")
        sg.save_delay(self.db, 0)

    def _user(self, uid, minutes_ago, given=0):
        with self.db._get_conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO users (telegram_id, joined_at, signup_gift_given) VALUES (?, ?, ?)",
                (uid, _ts(minutes_ago), given),
            )

    def test_total_delay_minutes(self):
        sg.save_delay(self.db, 1440 + 150)
        self.assertEqual(self.db.get_signup_gift_delay_minutes(), 1440 + 150)
        sg.save_delay(self.db, 0)
        self.assertEqual(self.db.get_signup_gift_delay_minutes(), 0)

    def test_immediate_gives_to_brand_new_user_once(self):
        self._user(101, 0)
        got = self.db.grant_pending_signup_gifts()
        self.assertEqual([g["user_id"] for g in got], [101])
        self.assertEqual(self.db.grant_pending_signup_gifts(), [])  # فقط یک‌بار

    def test_hours_delay_respects_hour_precision(self):
        sg.save_delay(self.db, 120)
        self._user(201, 30)    # ۳۰ دقیقه پیش: هنوز زود است
        self._user(202, 119)   # ۱۱۹ دقیقه: هنوز زود است
        self._user(203, 121)   # بیش از ۲ ساعت: واجد شرایط
        got = sorted(g["user_id"] for g in self.db.grant_pending_signup_gifts())
        self.assertEqual(got, [203])

    def test_days_still_work_same_day_bug_fixed(self):
        sg.save_delay(self.db, 3 * 1440)
        self._user(301, 3 * 1440 - 60)   # ۱ ساعت مانده به ۳ روز
        self._user(302, 3 * 1440 + 60)
        got = sorted(g["user_id"] for g in self.db.grant_pending_signup_gifts())
        self.assertEqual(got, [302])

    def test_buyers_and_given_are_skipped(self):
        self._user(401, 10, given=1)
        self._user(402, 10)
        self._user(403, 10)   # خریدار: نباید هدیه بگیرد
        with self.db._get_conn() as conn:
            conn.execute("PRAGMA foreign_keys=OFF")
            conn.execute("INSERT INTO orders (user_id, product_id, status) VALUES (?, 1, 'approved')", (403,))
        got = sorted(g["user_id"] for g in self.db.grant_pending_signup_gifts())
        self.assertEqual(got, [402])

    def test_disabled_or_zero_amount(self):
        self._user(501, 10)
        self.db.set_setting("signup_gift_enabled", "0")
        self.assertEqual(self.db.grant_pending_signup_gifts(), [])
        self.db.set_setting("signup_gift_enabled", "1")
        self.db.set_setting("signup_gift_amount", "0")
        self.assertEqual(self.db.grant_pending_signup_gifts(), [])

    def test_loop_interval(self):
        sg.save_delay(self.db, 0)
        self.assertEqual(sg._next_sleep(self.db, 900), 60)
        sg.save_delay(self.db, 120)
        self.assertEqual(sg._next_sleep(self.db, 900), 60)
        sg.save_delay(self.db, 3 * 1440)
        self.assertEqual(sg._next_sleep(self.db, 900), 900)


if __name__ == "__main__":
    unittest.main()
