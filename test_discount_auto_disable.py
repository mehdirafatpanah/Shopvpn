import sys
import unittest
from unittest.mock import MagicMock

try:
    import aiohttp  # noqa: F401
except ImportError:
    sys.modules["aiohttp"] = MagicMock()

from test_bulk_batches import make_db


class DiscountAutoDisableTests(unittest.TestCase):
    def setUp(self):
        self.db = make_db()

    def active(self, code_id):
        return self.db.get_discount_code_by_id(code_id)["is_active"]

    def test_usage_limit_disables_and_release_restores(self):
        cid = self.db.create_discount_code("ONE", percent=10, max_uses=1)
        self.assertTrue(self.db.claim_discount_use(cid, 1))
        self.assertEqual(self.active(cid), 0)
        self.assertFalse(self.db.claim_discount_use(cid, 2))
        self.assertIn("سقف", self.db.get_discount_invalid_reason(self.db.get_discount_code("one")))
        self.db.decrement_discount_usage(cid)
        self.assertEqual(self.active(cid), 1)

    def test_expiry_disables_and_extension_restores(self):
        cid = self.db.create_discount_code("OLD", percent=10, expires_at="2000-01-01T00:00:00")
        self.assertFalse(self.db.claim_discount_use(cid, 1))
        self.assertEqual(self.db.list_discount_codes()[0]["is_active"], 0)
        self.db.update_discount_code_full(cid, expires_at="2999-01-01T00:00:00", is_active=False)
        self.assertEqual(self.active(cid), 1)

    def test_manual_disable_is_not_undone(self):
        cid = self.db.create_discount_code("OFF", percent=10, max_uses=5)
        self.db.toggle_discount_code(cid)
        self.db.decrement_discount_usage(cid)
        self.assertEqual(self.active(cid), 0)


if __name__ == "__main__":
    unittest.main()
