# -*- coding: utf-8 -*-
"""ترتیب، رنگ و ایموجی دکمه‌ی محصولات تست و هدیه‌ی عضویت.
اجرا: python -m unittest test_test_gift_button_look -v"""
import os
import tempfile
import time
import unittest

os.environ.setdefault("BOT_TOKEN", "123:test")
os.environ.setdefault("OWNER_ID", "1")

import config  # noqa: E402

_TMP = tempfile.mkdtemp(prefix="btn_look_test_")
config.DB_PATH = os.path.join(_TMP, "bot.db")

import emoji_prefs  # noqa: E402
from database import Database  # noqa: E402


def make_db():
    db = Database(os.path.join(_TMP, f"t{time.time_ns()}.db"))
    db.init_db(owner_id=1)
    return db


class ButtonLookTests(unittest.TestCase):
    def setUp(self):
        self.db = make_db()
        cat = self.db.add_category("اشتراک‌ها")
        panel = self.db.add_panel_server("پنل ۱", "marzban", "http://x", "u", "p")
        self.panel = panel
        self.product = self.db.add_product(cat, "A", 100000, provision_server_id=panel, is_auto_provision=True)

    def _plan(self, name):
        return self.db.create_test_config_plan(name, "test", self.panel, 1024, 24)

    def _names(self):
        return [p["name"] for p in self.db.get_test_config_plans()]

    def test_test_plan_move_up_down_and_edges(self):
        a, b, c = self._plan("A"), self._plan("B"), self._plan("C")
        self.assertEqual(self._names(), ["A", "B", "C"])
        self.assertTrue(self.db.move_test_config_plan(c, "up"))
        self.assertEqual(self._names(), ["A", "C", "B"])
        self.assertTrue(self.db.move_test_config_plan(a, "down"))
        self.assertEqual(self._names(), ["C", "A", "B"])
        self.assertFalse(self.db.move_test_config_plan(c, "up"))     # اولِ فهرست
        self.assertFalse(self.db.move_test_config_plan(b, "down"))   # آخرِ فهرست
        self.assertFalse(self.db.move_test_config_plan(9999, "up"))
        self.assertFalse(self.db.move_test_config_plan(a, "sideways"))
        self.assertEqual(self._names(), ["C", "A", "B"])

    def test_active_only_follows_saved_order(self):
        a, b, c = self._plan("A"), self._plan("B"), self._plan("C")
        self.db.move_test_config_plan(c, "up")
        self.db.move_test_config_plan(c, "up")
        self.db.toggle_test_config_plan(a)
        self.assertEqual([p["name"] for p in self.db.get_test_config_plans(True)], ["C", "B"])

    def test_move_with_legacy_duplicate_sort_orders(self):
        a, b, c = self._plan("A"), self._plan("B"), self._plan("C")
        with self.db._get_conn() as conn:
            conn.execute("UPDATE test_config_plans SET sort_order=0")
        self.assertTrue(self.db.move_test_config_plan(c, "up"))
        self.assertEqual(self._names(), ["A", "C", "B"])

    def test_test_plan_emoji_and_style(self):
        a = self._plan("A")
        plan = self.db.get_test_config_plan(a)
        self.assertEqual(emoji_prefs.button_style(plan), "")
        self.assertEqual(emoji_prefs.test_plan_emoji(self.db, plan), "🧪")
        self.db.update_test_config_plan(a, emoji="🔥", btn_style="danger")
        plan = self.db.get_test_config_plan(a)
        self.assertEqual(emoji_prefs.test_plan_emoji(self.db, plan), "🔥")
        self.assertEqual(emoji_prefs.button_style(plan), "danger")
        self.db.update_test_config_plan(a, emoji="-", btn_style="bogus")
        plan = self.db.get_test_config_plan(a)
        self.assertEqual(emoji_prefs.test_plan_emoji(self.db, plan), "")
        self.assertEqual(emoji_prefs.button_style(plan), "")

    def test_update_without_look_keeps_existing_look(self):
        a = self._plan("A")
        self.db.update_test_config_plan(a, emoji="🔥", btn_style="success")
        self.db.update_test_config_plan(a, name="A2", volume_mb=2048)
        plan = self.db.get_test_config_plan(a)
        self.assertEqual((plan["emoji"], plan["btn_style"]), ("🔥", "success"))

    def test_gift_option_order_emoji_style(self):
        o1 = self.db.add_welcome_gift_option("اول", self.product)
        o2 = self.db.add_welcome_gift_option("دوم", self.product, emoji="🎁", btn_style="success")
        o3 = self.db.add_welcome_gift_option("سوم", self.product, btn_style="nope")
        self.assertEqual([o["title"] for o in self.db.list_welcome_gift_options()], ["اول", "دوم", "سوم"])
        self.assertEqual(self.db.get_welcome_gift_option(o3)["btn_style"], "")
        self.assertTrue(self.db.move_welcome_gift_option(o3, "up"))
        self.assertTrue(self.db.move_welcome_gift_option(o3, "up"))
        self.assertEqual([o["title"] for o in self.db.list_welcome_gift_options()], ["سوم", "اول", "دوم"])
        self.assertFalse(self.db.move_welcome_gift_option(o3, "up"))
        self.assertFalse(self.db.move_welcome_gift_option(o2, "down"))
        self.assertEqual([c["title"] for c in self.db.get_welcome_gift_choices()], ["سوم", "اول", "دوم"])
        opt = self.db.get_welcome_gift_option(o2)
        self.assertEqual(emoji_prefs.wgift_option_emoji(opt), "🎁")
        self.assertEqual(emoji_prefs.button_style(opt), "success")

    def test_gift_update_none_keeps_look_and_values_change_it(self):
        o = self.db.add_welcome_gift_option("x", self.product, emoji="🎁", btn_style="danger")
        self.db.update_welcome_gift_option(o, "y", self.product)
        opt = self.db.get_welcome_gift_option(o)
        self.assertEqual((opt["title"], opt["emoji"], opt["btn_style"]), ("y", "🎁", "danger"))
        self.db.update_welcome_gift_option(o, "y", self.product, emoji="", btn_style="")
        opt = self.db.get_welcome_gift_option(o)
        self.assertEqual((opt["emoji"], opt["btn_style"]), (None, ""))
        self.assertEqual(emoji_prefs.wgift_option_emoji(opt), "")

    def test_keyboards_render_in_order_with_style(self):
        try:
            import keyboards as kb
        except Exception as exc:  # pragma: no cover - بدون وابستگی‌های ربات
            self.skipTest(f"keyboards import failed: {exc}")
        a, b = self._plan("A"), self._plan("B")
        self.db.update_test_config_plan(b, emoji="🔥", btn_style="success")
        self.db.move_test_config_plan(b, "up")
        markup = kb.test_plan_pick_kb(self.db.get_test_config_plans(True), self.db)
        first, second = markup.inline_keyboard[0][0], markup.inline_keyboard[1][0]
        self.assertIn("B", first.text)
        self.assertTrue(first.text.startswith("🔥"))
        self.assertEqual(first.style, "success")
        self.assertIsNone(second.style)

        o1 = self.db.add_welcome_gift_option("اول", self.product)
        o2 = self.db.add_welcome_gift_option("دوم", self.product, emoji="🎁", btn_style="danger")
        self.db.move_welcome_gift_option(o2, "up")
        markup = kb.welcome_gift_pick_kb(self.db.get_welcome_gift_choices(), "acct:hub")
        rows = markup.inline_keyboard
        self.assertEqual(rows[0][0].text, "🎁 دوم")
        self.assertEqual(rows[0][0].style, "danger")
        self.assertEqual(rows[1][0].text, "اول")
        self.assertIsNone(rows[1][0].style)
        self.assertEqual(rows[-1][0].callback_data, "acct:hub")


if __name__ == "__main__":
    unittest.main()
