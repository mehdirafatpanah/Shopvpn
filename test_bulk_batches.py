# -*- coding: utf-8 -*-
"""ذخیره‌ی دائمی دسته‌های عملیات گروهی و join زنده با سرویس‌ها.
اجرا: python -m unittest test_bulk_batches -v"""
import os
import tempfile
import time
import unittest

os.environ.setdefault("BOT_TOKEN", "123:test")
os.environ.setdefault("OWNER_ID", "1")

import config  # noqa: E402

_TMP = tempfile.mkdtemp(prefix="bulk_batches_test_")
config.DB_PATH = os.path.join(_TMP, "bot.db")

from database import Database  # noqa: E402


def make_db():
    db = Database(os.path.join(_TMP, f"t{time.time_ns()}.db"))
    db.init_db(owner_id=1)
    return db


class BulkBatchTests(unittest.TestCase):
    def setUp(self):
        self.db = make_db()
        self.panel = self.db.add_panel_server("p", "marzban", "http://x", "u", "p")

    def _cc(self, name):
        return self.db.add_custom_config(1, self.panel, name, 10, 30, f"http://x/sub/{name}", source="direct_product")

    def test_batch_roundtrip_and_counts(self):
        bid = self.db.bulk_batch_create("admin", 7, "Prod", 1, 3)
        ids = [self._cc(f"u{i}") for i in range(3)]
        self.db.bulk_batch_add_items(bid, [{"custom_config_id": c, "username": f"u{i}", "link": f"L{i}"} for i, c in enumerate(ids)])
        self.db.bulk_batch_update(bid, status="done", finished_at=int(time.time()))
        b = self.db.bulk_batch_get(bid)
        self.assertEqual((b["done"], b["status"], b["total"]), (3, "done", 3))
        rows = self.db.bulk_batch_items(bid)
        self.assertEqual([r["cc_username"] for r in rows], ["u0", "u1", "u2"])
        self.assertEqual(self.db.bulk_batch_item_counts()[bid], {"n": 3, "active": 3, "gone": 0})

    def test_deleted_service_is_reported_gone(self):
        bid = self.db.bulk_batch_create("admin", 7, "Prod", 1, 2)
        a, b = self._cc("a"), self._cc("b")
        self.db.bulk_batch_add_items(bid, [{"custom_config_id": a, "username": "a", "link": "La"},
                                           {"custom_config_id": b, "username": "b", "link": "Lb"}])
        self.db.delete_owned_custom_config(a, 1)
        counts = self.db.bulk_batch_item_counts()[bid]
        self.assertEqual((counts["n"], counts["active"], counts["gone"]), (2, 1, 1))
        gone = [r for r in self.db.bulk_batch_items(bid) if r["custom_config_id"] and not r["cc_id"]]
        self.assertEqual([r["item_username"] for r in gone], ["a"])

    def test_disabled_service_not_counted_active(self):
        bid = self.db.bulk_batch_create("admin", 7, "Prod", 1, 1)
        c = self._cc("x")
        self.db.bulk_batch_add_items(bid, [{"custom_config_id": c, "username": "x", "link": "L"}])
        self.db.set_custom_config_enabled(c, 1, False)
        self.assertEqual(self.db.bulk_batch_item_counts()[bid]["active"], 0)

    def test_label_remove_item_and_delete(self):
        bid = self.db.bulk_batch_create("admin", 7, "Prod", 1, 1)
        self.db.bulk_batch_add_items(bid, [{"custom_config_id": None, "ssh_account_id": 5, "username": "s", "link": "ssh://x"}])
        self.db.bulk_batch_update(bid, label="my batch")
        self.assertEqual(self.db.bulk_batch_get(bid)["label"], "my batch")
        item = self.db.bulk_batch_items(bid)[0]
        self.assertIsNone(item["cc_id"])
        self.assertEqual(item["saved_link"], "ssh://x")
        self.db.bulk_batch_remove_item(bid, item["item_id"])
        self.assertEqual(self.db.bulk_batch_items(bid), [])
        self.db.bulk_batch_delete(bid)
        self.assertIsNone(self.db.bulk_batch_get(bid))

    def test_done_accumulates_and_survives_item_removal(self):
        bid = self.db.bulk_batch_create("admin", 7, "Prod", 1, 5)
        self.db.bulk_batch_add_items(bid, [{"custom_config_id": self._cc("a"), "username": "a", "link": "La"},
                                           {"custom_config_id": self._cc("b"), "username": "b", "link": "Lb"}])
        self.db.bulk_batch_add_items(bid, [{"custom_config_id": self._cc("c"), "username": "c", "link": "Lc"}])
        self.assertEqual(self.db.bulk_batch_get(bid)["done"], 3)
        self.db.bulk_batch_remove_item(bid, self.db.bulk_batch_items(bid)[0]["item_id"])
        self.assertEqual(self.db.bulk_batch_get(bid)["done"], 3)
        self.assertEqual(len(self.db.bulk_batch_items(bid)), 2)

    def test_list_newest_first(self):
        first = self.db.bulk_batch_create("admin", 1, "A", 1, 1)
        second = self.db.bulk_batch_create("admin", 1, "B", 1, 1)
        self.assertEqual([b["id"] for b in self.db.bulk_batch_list()], [second, first])


if __name__ == "__main__":
    unittest.main()
