# -*- coding: utf-8 -*-
"""پاک‌سازی شناسه‌ی پنل حذف‌شده از تنظیمات و پیام تعرفه‌ی پنل.
اجرا: python -m unittest test_panel_delete_tariff -v"""
import json
import os
import tempfile
import time
import unittest

os.environ.setdefault("BOT_TOKEN", "123:test")
os.environ.setdefault("OWNER_ID", "1")

import config  # noqa: E402

_TMP = tempfile.mkdtemp(prefix="panel_tariff_test_")
config.DB_PATH = os.path.join(_TMP, "bot.db")

import accounting  # noqa: E402
from database import Database  # noqa: E402


def make_db():
    db = Database(os.path.join(_TMP, f"t{time.time_ns()}.db"))
    db.init_db(owner_id=1)
    return db


class PanelDeleteTariffTests(unittest.TestCase):
    def setUp(self):
        self.db = make_db()
        self.old = self.db.add_panel_server("old", "marzban", "http://x", "u", "p")
        self.db.set_setting("payg_panel_server_ids", json.dumps([self.old]))
        self.db.set_setting("payg_panel_targets", json.dumps({str(self.old): {"field": "group", "value": "a"}}))
        self.db.set_setting("payg_panel_costs", json.dumps({str(self.old): {"*": {"gb_rate": 5}}}))
        self.db.set_setting("acct_panel_costs", json.dumps({str(self.old): {"*": {"gb_rate": 5}}}))

    def test_delete_purges_stale_panel_settings(self):
        self.db.delete_panel_server(self.old)
        self.assertEqual(json.loads(self.db.get_setting("payg_panel_server_ids")), [])
        for key in ("payg_panel_targets", "payg_panel_costs", "acct_panel_costs"):
            self.assertNotIn(str(self.old), json.loads(self.db.get_setting(key)))

    def test_error_names_current_panel_without_tariff(self):
        self.db.delete_panel_server(self.old)
        new = self.db.add_panel_server("new", "marzban", "http://y", "u", "p")
        cc = {"id": 999, "panel_server_id": new}
        with self.assertRaises(ValueError) as ctx:
            accounting.suggest_service_addon(self.db, cc, 1, "gb")
        self.assertIn(str(new), str(ctx.exception))
        self.assertNotIn(f"شماره {self.old}", str(ctx.exception).replace(f"شماره {new}", "")) if new != self.old else None


if __name__ == "__main__":
    unittest.main()
