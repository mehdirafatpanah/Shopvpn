# -*- coding: utf-8 -*-
"""سبک‌های پیام تحویل کانفیگ.
اجرا: python -m unittest test_delivery_styles -v"""
import re
import time
import unittest

import delivery_styles as ds
import extra_settings_schema as ess


def _svc(**over):
    base = {
        "is_sub": True, "sub_url": "https://sub.example.com/sub/abc", "configs": [],
        "protocol": "vless", "name": "Sample", "volume": "10 گیگ", "duration": "30 روز",
        "total_bytes": 10 * 1024 ** 3, "used_bytes": int(0.81 * 1024 ** 3),
        "expire_ts": int(time.time()) + 30 * 86400,
    }
    base.update(over)
    return base


def _render(style, svc=None, sub=True, indiv=False, **kw):
    return ds.render_style(style, svc or _svc(), 1, 1, sub, indiv, [], None, kw.pop("header_text", None),
                           product_name=kw.pop("product_name", "10 گیگ | 30 روز"),
                           username=kw.pop("username", "u_1"), user_limit=kw.pop("user_limit", 0))


class DeliveryStylesTest(unittest.TestCase):
    def test_classic_and_unknown_fall_back(self):
        self.assertIsNone(_render("classic"))
        self.assertIsNone(_render("nope"))
        self.assertEqual(ds.normalize_style("  STATUS "), "status")

    def test_every_style_contains_sub_link(self):
        for key in ds.STYLE_KEYS:
            if key == "classic":
                continue
            caption, extras = _render(key)
            self.assertIn("https://sub.example.com/sub/abc", caption + "".join(extras), key)

    def test_status_style_matches_sample_layout(self):
        caption, extras = _render("status")
        self.assertEqual(extras, [])
        self.assertIn("✅ <b>سرویس با موفقیت ایجاد شد</b>", caption)
        self.assertIn("0.81 از 10 گیگ", caption)
        self.assertIn("حداکثر تعداد اتصال: نامحدود", caption)
        self.assertIn("<code>u_1</code>", caption)
        self.assertRegex(caption, r"مدت زمان مانده: 30 روز - \d{4}/\d{2}/\d{2}")

    def test_missing_usage_is_never_invented(self):
        svc = _svc(used_bytes=None, total_bytes=None, expire_ts=None, volume=None, duration=None)
        caption, _ = _render("detailed", svc, user_limit=None)
        for label in ("مصرف‌شده", "تاریخ انقضا", "حداکثر تعداد اتصال", "حجم کل"):
            self.assertNotIn(label, caption)

    def test_hours_and_minutes_when_under_a_day(self):
        caption, _ = _render("status", _svc(expire_ts=int(time.time()) + 4 * 3600 + 39 * 60 + 30))
        self.assertRegex(caption, r"4 ساعت و 39 دقیقه")

    def test_status_flags(self):
        self.assertIn("🔴", _render("status", _svc(expire_ts=int(time.time()) - 5))[0])
        self.assertIn("🟠", _render("status", _svc(used_bytes=10 * 1024 ** 3))[0])
        self.assertIn("🟢", _render("status")[0])

    def test_usage_bar_percent(self):
        caption, _ = _render("usage", _svc(used_bytes=5 * 1024 ** 3))
        self.assertIn("▰▰▰▰▰▱▱▱▱▱ 50%", caption)

    def test_header_text_overrides_title(self):
        caption, _ = _render("status", header_text="🎁 هدیه‌ی عضویت شما")
        self.assertIn("🎁 هدیه‌ی عضویت شما", caption)
        self.assertNotIn("سرویس با موفقیت ایجاد شد", caption)

    def test_long_links_move_to_extra_messages(self):
        configs = [f"vless://{'x' * 400}{i}@h:443#c{i}" for i in range(6)]
        for key in ("status", "usage", "detailed", "compact", "link_only"):
            caption, extras = _render(key, _svc(configs=configs), indiv=True)
            self.assertLessEqual(len(re.sub(r"<[^>]+>", "", caption)), 1024, key)
            self.assertTrue(extras, key)

    def test_no_links_enabled_returns_head_only(self):
        caption, extras = _render("status", sub=False, indiv=False)
        self.assertEqual(extras, [])
        self.assertNotIn("<code>https://", caption)

    def test_schema_exposes_select_for_web_and_mini(self):
        group = next(g for g in ess.EXTRA_SETTINGS_GROUPS if g["id"] == "delivery")
        field = next(f for f in group["fields"] if f["key"] == ds.STYLE_SETTING_KEY)
        self.assertEqual(field["type"], "select")
        self.assertEqual([o[0] for o in field["options"]], list(ds.STYLE_KEYS))
        self.assertTrue(group["web"] and group["mini"])


if __name__ == "__main__":
    unittest.main()
