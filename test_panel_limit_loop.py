import asyncio
import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

try:
    import aiohttp  # noqa: F401
except ImportError:
    sys.modules["aiohttp"] = MagicMock()

os.environ.setdefault("BOT_TOKEN", "123:test")
os.environ.setdefault("OWNER_ID", "1")

import config

config.DB_PATH = os.path.join(tempfile.mkdtemp(), "bot.db")

import panel_limit_sync
from database import Database


class Provider:
    async def get_user_usage(self, username):
        return {"user_limit": 4, "data_limit_bytes": 50 * 1024 ** 3}


class LoopTests(unittest.TestCase):
    def test_only_doctordns_configs_are_synced(self):
        db = Database(config.DB_PATH)
        db.init_db(owner_id=1)
        dns = db.add_panel_server("D", "doctordns", "https://d.example", "u", "p")
        wui = db.add_panel_server("W", "wui", "https://w.example", "u", "p")
        a = db.add_custom_config(1, dns, "a", 50, 30, "https://d/x", user_limit=2)
        b = db.add_custom_config(1, wui, "b", 50, 30, "https://w/x", user_limit=2)
        with patch.object(panel_limit_sync, "get_provider", lambda server: Provider()):
            self.assertEqual(asyncio.run(panel_limit_sync.sync_once(db)), 1)
        with db._get_conn() as conn:
            limits = dict(conn.execute("SELECT id, user_limit FROM custom_configs").fetchall())
        self.assertEqual((limits[a], limits[b]), (4, 2))


if __name__ == "__main__":
    unittest.main()
