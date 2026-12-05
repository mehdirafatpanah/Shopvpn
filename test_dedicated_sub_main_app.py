# -*- coding: utf-8 -*-
"""تست «نرم‌افزار اصلی» صفحه‌ی ساب: پیش‌فرض، ویرایش ادمین، اعتبارسنجی، ارث‌بری و استقلال هر ساب اختصاصی."""
import unittest

import dedicated_sub as ds
from test_dedicated_sub import VLESS, make_db

CC = {"username": "a", "enabled": 1, "status": "active", "duration_days": 30, "created_at": "2026-10-01 10:00:00"}
LINE = "android|MyApp|توضیح من|myapp://add?url=|https://example.com/dl"


class MainAppTests(unittest.TestCase):
    def data(self, **over):
        s = dict(ds.DSUB_DEFAULTS, **over)
        return ds.build_page_data(CC, {}, [VLESS], s, "Shop", "https://sub.example.com/s/T", None)

    def test_default_is_recommended_app(self):
        d = self.data()
        self.assertTrue(d["main"]["show"])
        self.assertEqual(d["main"]["title"], "نرم‌افزار اصلی")
        self.assertEqual(set(d["main"]["apps"]), set(ds.PLATFORMS))
        self.assertEqual(d["main"]["apps"]["android"]["n"], d["apps"]["android"][0]["n"])

    def test_admin_override_name_and_download_link(self):
        d = self.data(dsub_main_apps=LINE, dsub_main_app_title="برنامه‌ی ما")
        main = d["main"]["apps"]
        self.assertEqual((main["android"]["n"], main["android"]["dl"], main["android"]["d"]),
                         ("MyApp", "https://example.com/dl", "توضیح من"))
        self.assertEqual(d["main"]["title"], "برنامه‌ی ما")
        self.assertNotEqual(main["ios"]["n"], "MyApp")

    def test_override_keeps_builtin_format_flag(self):
        sr = next((p, a) for p in ds.PLATFORMS for a in ds.BUILTIN_APPS[p] if a.get("fmt"))
        line = f"{sr[0]}|{sr[1]['n']}|x|{sr[1]['add']}|https://example.com/x"
        main = ds.resolve_main_apps({"dsub_main_apps": line})
        self.assertEqual(main[sr[0]]["fmt"], sr[1]["fmt"])

    def test_hide_card(self):
        self.assertFalse(self.data(dsub_main_app_show="0")["main"]["show"])

    def test_validation(self):
        for bad in ("android|X|d|-|-", "android|X|d|https://evil.com/|https://e.com", "beos|X|d|-|https://e.com",
                    "android|X|d|-|ftp://e.com", "android|A|d|-|https://a.com\nandroid|B|d|-|https://b.com"):
            self.assertTrue(ds.parse_main_apps(bad)[1], bad)
        self.assertEqual(ds.parse_main_apps("ios|Ok|d|-|https://e.com/x")[1], [])

    def test_prefill_roundtrip_equals_default(self):
        filled = ds.with_prefill({"dsub_main_apps": ""})["dsub_main_apps"]
        self.assertEqual(len(filled.splitlines()), len(ds.PLATFORMS))
        self.assertEqual(ds.canonical_prefill("dsub_main_apps", filled), ("", []))
        value, errors = ds.canonical_prefill("dsub_main_apps", filled + "\n" + LINE.replace("android|", "android|", 1))
        self.assertTrue(errors)
        edited = "\n".join(LINE if ln.startswith("android|") else ln for ln in filled.splitlines())
        value, errors = ds.canonical_prefill("dsub_main_apps", edited)
        self.assertEqual((value, errors), (LINE, []))

    def test_profile_is_independent_from_central(self):
        db = make_db()
        db.set_setting("dsub_main_apps", LINE)
        pid = db.dsp_create("Iran", "https://iran.example.com", True)
        self.assertIn("dsub_main_apps", ds.PROFILE_SETTING_KEYS)
        prof = db.dsp_get(pid)
        self.assertEqual(ds.resolve_main_apps(ds.all_settings(db, prof))["android"]["n"], "MyApp")
        own = ds.merge_profile_settings(prof["settings"], {"dsub_main_apps": "android|IranApp|d|-|https://iran.example.com/app"})
        db.dsp_set_settings(pid, own)
        prof = db.dsp_get(pid)
        self.assertEqual(ds.resolve_main_apps(ds.all_settings(db, prof))["android"]["dl"], "https://iran.example.com/app")
        self.assertEqual(ds.resolve_main_apps(ds.all_settings(db))["android"]["n"], "MyApp")
        db.dsp_set_settings(pid, ds.merge_profile_settings(prof["settings"], {}, ["dsub_main_apps"]))
        self.assertEqual(ds.resolve_main_apps(ds.all_settings(db, db.dsp_get(pid)))["android"]["n"], "MyApp")


if __name__ == "__main__":
    unittest.main()
