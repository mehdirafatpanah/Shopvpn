# -*- coding: utf-8 -*-
"""دکمه‌ی «بازگشت» منوی تشخیص نشت کانفیگ باید به هابِ «سرور و سرویس» برگردد.

اجرا: python -m unittest test_leak_back_button -v
"""
import os
import re
import sys
import unittest
from unittest import mock

os.environ.setdefault("BOT_TOKEN", "123:test")
os.environ.setdefault("OWNER_ID", "1")
try:
    import aiohttp  # noqa: F401
except ImportError:
    sys.modules["aiohttp"] = mock.MagicMock()

import keyboards as kb  # noqa: E402


class LeakBackButtonTests(unittest.TestCase):
    def test_main_menu_back_points_to_hub_of_leak_item(self):
        hub = next(key for key, _label, items in kb.ADMIN_PANEL_CATEGORIES if "adm_leak" in items)
        self.assertEqual(hub, "infra")
        src = open(os.path.join(os.path.dirname(__file__), "leak_admin.py"), encoding="utf-8").read()
        targets = re.findall(r'callback_data="adm_cat:(\w+)"', src)
        self.assertTrue(targets)
        self.assertTrue(all(kb.resolve_admin_category(t) == hub for t in targets), targets)


if __name__ == "__main__":
    unittest.main()
