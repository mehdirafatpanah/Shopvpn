# -*- coding: utf-8 -*-
"""تعداد کاربر همزمان که ادمین مستقیم روی پنل (مثل W-UI) عوض کرده باید در رکورد محلی هم‌سو شود."""
import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta

os.environ.setdefault("BOT_TOKEN", "123:test")
os.environ.setdefault("OWNER_ID", "1")

import config  # noqa: E402

_TMP = tempfile.mkdtemp(prefix="ulsync_test_")
config.DB_PATH = os.path.join(_TMP, "bot.db")

from database import Database  # noqa: E402

GB = 1024 ** 3


class UserLimitSyncTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(os.path.join(_TMP, f"t{time.time_ns()}.db"))
        self.db.init_db(owner_id=1)
        pid = self.db.add_panel_server("P", "wui", "https://p.example.com", "u", "p")
        self.exp = (datetime.utcnow() + timedelta(days=10)).isoformat()
        self.cid = self.db.add_custom_config(100, pid, "alice", 50, 30, "https://p.example.com/s/x",
                                             expires_at=self.exp, user_limit=2)

    def usage(self, users):
        return {"used_bytes": 0, "data_limit_bytes": 50 * GB, "user_limit": users}

    def users(self):
        with self.db._get_conn() as conn:
            return conn.execute("SELECT user_limit FROM custom_configs WHERE id=?", (self.cid,)).fetchone()[0]

    def test_increase_and_decrease_are_synced(self):
        row = self.db.sync_custom_config_from_panel(self.cid, self.usage(5))
        self.assertEqual(int(row["user_limit"]), 5)
        self.assertEqual(self.users(), 5)
        row = self.db.sync_custom_config_from_panel(self.cid, self.usage(1))
        self.assertEqual(int(row["user_limit"]), 1)

    def test_unchanged_or_missing_value_changes_nothing(self):
        self.assertIsNone(self.db.sync_custom_config_from_panel(self.cid, self.usage(2)))
        self.assertIsNone(self.db.sync_custom_config_from_panel(self.cid, self.usage(0)))
        self.assertIsNone(self.db.sync_custom_config_from_panel(
            self.cid, {"used_bytes": 0, "data_limit_bytes": 50 * GB}))
        self.assertEqual(self.users(), 2)


if __name__ == "__main__":
    unittest.main()
