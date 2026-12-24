import sqlite3
import unittest
from contextlib import contextmanager

from db.orders import OrdersMixin


class _Db(OrdersMixin):
    def __init__(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute(
            "CREATE TABLE discount_codes (id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT UNIQUE NOT NULL, "
            "percent INTEGER, fixed_amount INTEGER, max_discount_amount INTEGER, max_uses INTEGER DEFAULT 0, "
            "used_count INTEGER DEFAULT 0, is_active INTEGER DEFAULT 1, product_ids TEXT, expires_at TEXT, "
            "source TEXT, min_purchase INTEGER, max_purchase INTEGER, product_id INTEGER, category_id INTEGER, "
            "per_user_limit INTEGER, first_purchase_only INTEGER DEFAULT 0, audience TEXT DEFAULT 'all', auto_disabled INTEGER DEFAULT 0)")

    @contextmanager
    def _get_conn(self):
        yield self.conn
        self.conn.commit()


class DiscountEditTest(unittest.TestCase):
    def setUp(self):
        self.db = _Db()
        self.a = self.db.create_discount_code("AAA", percent=10, max_uses=5)
        self.b = self.db.create_discount_code("BBB", percent=20)
        self.db.conn.execute("UPDATE discount_codes SET used_count=3 WHERE id=?", (self.a,))

    def row(self, i):
        return self.db.get_discount_code_by_id(i)

    def test_edit_all_and_keep_used_count(self):
        self.db.update_discount_code_full(
            self.a, code="new1", percent=None, fixed_amount=5000, max_uses=9, is_active=False,
            per_user_limit=2, audience="reseller", first_purchase_only=True, product_ids=[1, 2],
            min_purchase=1000, max_discount_amount=None, expires_at="2027-01-01T00:00:00")
        r = self.row(self.a)
        self.assertEqual((r["code"], r["percent"], r["fixed_amount"], r["max_uses"], r["is_active"]),
                         ("NEW1", None, 5000, 9, 0))
        self.assertEqual((r["per_user_limit"], r["audience"], r["first_purchase_only"], r["min_purchase"]),
                         (2, "reseller", 1, 1000))
        self.assertEqual(r["product_ids"], "[1, 2]")
        self.assertEqual(r["used_count"], 3)

    def test_validation(self):
        with self.assertRaises(ValueError):
            self.db.update_discount_code_full(self.a, code="bbb")          # duplicate
        with self.assertRaises(ValueError):
            self.db.update_discount_code_full(self.a, percent=150)         # out of range
        with self.assertRaises(ValueError):
            self.db.update_discount_code_full(self.a, percent=10, fixed_amount=100)  # both
        with self.assertRaises(ValueError):
            self.db.update_discount_code_full(self.a, percent=None)        # neither
        self.assertEqual(self.row(self.a)["percent"], 10)

    def test_partial_update_leaves_rest(self):
        self.db.update_discount_code_full(self.a, is_active=False)
        r = self.row(self.a)
        self.assertEqual((r["is_active"], r["percent"], r["max_uses"]), (0, 10, 5))


if __name__ == "__main__":
    unittest.main()
