import unittest
from pathlib import Path

from direct_panel_provision import delivery_links


class DeliveryLinksTest(unittest.TestCase):
    def test_multi_user_gets_individual_links(self):
        items = [{"subscription_url": "owner", "user_subscription_urls": ["u1", "u2"]}]
        self.assertEqual(delivery_links(items), ["u1", "u2"])

    def test_single_user_gets_individual_link(self):
        items = [{"subscription_url": "owner", "user_subscription_urls": ["u1"]}, {"subscription_url": "plain"}]
        self.assertEqual(delivery_links(items), ["u1", "plain"])

    def test_empty_individual_links_fall_back_to_main_link(self):
        items = [{"subscription_url": "owner", "user_subscription_urls": []}]
        self.assertEqual(delivery_links(items), ["owner"])

    def test_no_delivery_path_bypasses_helper(self):
        for name in ("payment_delivery.py", "handlers_user.py", "handlers_admin.py",
                     "admin_panel/server.py", "miniapp/server.py"):
            source = Path(name).read_text(encoding="utf-8")
            self.assertNotIn('[r["subscription_url"] for r in', source, name)


if __name__ == "__main__":
    unittest.main()
