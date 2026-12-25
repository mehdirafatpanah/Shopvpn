"""ساب مرکزی برای لینک کاربران W-UI."""
import asyncio
import os
import tempfile
import unittest

import dedicated_sub as ds
from config_delivery import grouped_user_links
from database import Database
from sub_info import _decode_title


class WuiUserDsubTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(os.path.join(self.tmp.name, "t.db"))
        self.db.init_db(owner_id=1)
        self.db.set_setting("dsub_enabled", "1")
        self.db.set_setting("dsub_base_url", "https://sub.invalid")
        panel = self.db.add_panel_server("W", "wui", "https://p.invalid", "u", "p")
        self.cid = self.db.add_custom_config(1, panel, "u", 1, 30, "https://p.invalid/owner")
        self.urls = ["https://p.invalid/a", "https://p.invalid/b"]
        self.db.ds_sync_user_links(self.cid, self.urls)

    def tearDown(self):
        self.tmp.cleanup()

    def test_each_user_gets_own_central_link(self):
        links = [ds.dedicated_link_for_upstream(self.db, u) for u in self.urls]
        self.assertEqual(len(set(links)), 2)
        for url, link in zip(self.urls, links):
            self.assertTrue(link.startswith("https://sub.invalid/s/"), link)
            self.assertEqual(ds.upstream_for_link(self.db, link), url)

    def test_token_stays_after_resync(self):
        before = ds.dedicated_link_for_upstream(self.db, self.urls[0])
        self.db.ds_sync_user_links(self.cid, ["https://p.invalid/new"])
        self.assertEqual(ds.dedicated_link_for_upstream(self.db, "https://p.invalid/new"), before)
        self.assertIsNone(self.db.ds_user_link_by_upstream(self.urls[1]))

    def test_one_message_for_all_users(self):
        messages = grouped_user_links(self.db, self.urls)
        self.assertEqual(len(messages), 1)
        self.assertIn("کاربر اول", messages[0])
        self.assertIn("کاربر دوم", messages[0])
        self.assertNotIn("p.invalid", messages[0])

    def test_base64_title(self):
        self.assertEqual(_decode_title("base64:WkFQ"), "ZAP")
        self.assertEqual(_decode_title("ZAP"), "ZAP")


if __name__ == "__main__":
    unittest.main()
