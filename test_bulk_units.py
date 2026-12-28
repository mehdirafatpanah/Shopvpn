# -*- coding: utf-8 -*-
#‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
"""Bulk provisioning: unit grouping, username templates, forced names.
Run: python -m unittest test_bulk_units -v"""
import asyncio
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault("BOT_TOKEN", "123:test")
os.environ.setdefault("OWNER_ID", "1")
for _name in ("aiohttp",):
    try:
        __import__(_name)
    except ImportError:
        sys.modules[_name] = mock.MagicMock()

import config  # noqa: E402

_TMP = tempfile.mkdtemp(prefix="bulk_units_test_")
config.DB_PATH = os.path.join(_TMP, "bot.db")

import bulk_naming  # noqa: E402
import direct_panel_provision as dpp  # noqa: E402
from database import Database  # noqa: E402
from db.bulk_ops import bulk_unit_state  # noqa: E402


class NodeUnitTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(os.path.join(_TMP, f"t{time.time_ns()}.db"))
        self.db.init_db(owner_id=1)

    def test_one_row_per_node_subscription_including_legacy_duplicates(self):
        node = self.db.create_ssh_node("n", "linux", "h")
        bid = self.db.bulk_batch_create("admin", 7, "Prod", 1, 2)
        rows = []
        for unit in range(2):
            sub = self.db.create_node_subscription(1, product_id=7)
            for proto in ("ssh", "openvpn"):
                account = f"acc-{unit}-{proto}"
                pool = self.db.create_quota_pool(1, 10)
                self.db.register_ssh_account(node, 1, account, account, "h", 22, pool, None, "x", protocol=proto)
                self.db.link_ssh_account_to_node_subscription(account, sub)
                rows.append({"custom_config_id": None, "ssh_account_id": account, "username": account,
                             "link": f"L{unit}"})
        self.db.bulk_batch_add_items(bid, rows)
        units = self.db.bulk_batch_units(bid)
        self.assertEqual(len(units), 2)
        self.assertEqual([len(u["item_ids"]) for u in units], [2, 2])
        self.assertEqual([bulk_unit_state(u) for u in units], ["on", "on"])
        self.assertEqual(self.db.bulk_batch_item_counts()[bid]["n"], 2)


class NamingTests(unittest.TestCase):
    def test_render_and_validate(self):
        self.assertEqual(bulk_naming.render("vip_{n:3}_{gb}", n=7, gb=30), "vip_007_30")
        self.assertEqual(bulk_naming.validate("vip", 5), "vip_{n}")
        self.assertEqual(bulk_naming.validate("", 5), "")
        for bad in ("a b_{n}", "{nope}", "x" * 33):
            with self.assertRaises(ValueError):
                bulk_naming.validate(bad, 5)

    def test_delivery_links_are_unique(self):
        self.assertEqual(dpp.delivery_links([{"subscription_url": "a"}, {"subscription_url": "a"}]), ["a"])


class SharedNameTests(unittest.TestCase):
    def test_node_username_is_shared_until_the_node_already_has_it(self):
        db = mock.MagicMock()
        db.list_ssh_accounts.return_value = []
        self.assertEqual(dpp._node_username(db, 1, "Vip_1", "ssh"), "vip_1")
        db.list_ssh_accounts.return_value = [{"username": "vip_1"}]
        self.assertEqual(dpp._node_username(db, 1, "vip_1", "openvpn"), "vip_1_openvpn")


if __name__ == "__main__":
    unittest.main()
