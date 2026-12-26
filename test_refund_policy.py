# -*- coding: utf-8 -*-
import asyncio
import os
import tempfile
import unittest
from unittest import mock

import refund_policy as rp
import service_refund
from database import Database

GB = rp.GB


class ComputeTest(unittest.TestCase):
    def setUp(self):
        self.policy = rp.normalize({"full_hours": 48, "full_max_gb": 2, "usage_hours": -1, "basis": "max"})

    def calc(self, used_gb, age, policy=None):
        return rp.compute(policy or self.policy, 100000, 50, 30, int(used_gb * GB), age, age)

    def test_modes(self):
        self.assertEqual(self.calc(1, 10), (100000, "full"))
        self.assertEqual(self.calc(5, 10), (90000, "usage"))
        self.assertEqual(self.calc(10, 72), (80000, "usage"))
        self.assertEqual(self.calc(5, 72, dict(self.policy, basis="sum")), (80000, "usage"))
        self.assertEqual(self.calc(0, 72, dict(self.policy, usage_hours=0))[1], "window")
        self.assertIsNone(rp.normalize({"full_hours": 0, "usage_hours": 0}))


class FlowTest(unittest.TestCase):
    def setUp(self):
        self.db = Database(os.path.join(tempfile.mkdtemp(), "t.db"))
        self.db.init_db(owner_id=99)
        self.db.add_or_update_user(1, "u", "U")
        cat = self.db.add_category("c")
        self.server = self.db.add_panel_server("p", "marzban", "http://x", "a", "b")
        self.product = self.db.add_product(
            cat, "p", 100000, "", 30, True, 50, self.server,
            renew_rules={"refund_policy": {"full_hours": 48}},
        )

    def buy(self):
        order = self.db.create_order(1, self.product, 100000)
        self.db.approve_order_auto(order)
        cc = self.db.add_custom_config(1, self.server, f"u{order}", 50, 30, "http://s", order_id=order,
                                       source="direct_product")
        return next(c for c in self.db.get_custom_configs_for_user(1) if c["id"] == cc)

    def quote(self, cc):
        async def usage(db, row):
            return {"used_bytes": GB, "expires_at": None}
        with mock.patch.object(service_refund, "_read_usage", usage):
            return asyncio.run(service_refund.quote_service_refund(self.db, cc, 1))

    def test_snapshot_survives_product_change(self):
        cc = self.buy()
        self.db.set_product_refund_policy(self.product, None)
        quote = self.quote(cc)
        self.assertEqual((quote["eligible"], quote["amount"]), (True, 100000))
        self.assertIsNone(self.buy()["refund_policy"])

    def test_renewed_service_is_not_returnable(self):
        cc = self.buy()
        self.db.add_custom_config_history(cc["id"], "renewal", "x")
        self.assertEqual(self.quote(cc)["reason"], "altered")

    def test_second_delete_pays_nothing(self):
        cc = self.buy()
        self.assertIsNotNone(self.db.delete_owned_custom_config(cc["id"], 1, 100000))
        self.assertIsNone(self.db.delete_owned_custom_config(cc["id"], 1, 100000))


class BundleTest(FlowTest):
    """چندپنلی، ترکیبی و نودی."""

    def setUp(self):
        super().setUp()
        self.node = self.db.create_ssh_node("n", "linux", "node.test", 22, config_json={"protocols": ["ssh"]})
        self.used = {}
        self.deleted = []
        self.failing = set()

    def panel(self):
        test = self

        class Panel:
            async def get_user_usage(self, name):
                return {"used_bytes": test.used.get(name, 0), "expires_at": None}

            async def delete_user(self, name):
                if name in test.failing:
                    return False
                test.deleted.append(name)
                return True

            async def get_usage(self, account_id):
                return {"used_bytes": test.used.get(account_id, 0), "accounting_ready": True}

            async def delete_account(self, account_id):
                return await self.delete_user(account_id)

        return Panel()

    def run_fake(self, coro):
        panel = self.panel()
        with mock.patch.object(service_refund, "get_provider", lambda server: panel), \
                mock.patch("ssh_providers.get_ssh_provider", lambda node, **kw: panel):
            return asyncio.run(coro)

    def bundle(self):
        cc = self.buy()
        pool = self.db.create_quota_pool(1, 50, None, "b")
        self.db.attach_custom_config_to_quota_pool(pool, cc["id"])
        link = self.db.add_config_panel_link(cc["id"], self.server, "extra", "http://e")
        self.db.attach_quota_service(pool, "vpn", f"panel_link:{link}")
        self.db.register_ssh_account(self.node, 1, "acc", "acc", "node.test", 22, pool, None, "x")
        self.db.link_ssh_account_to_config("acc", cc["id"])
        self.used = {cc["username"]: 10 * GB, "extra": 5 * GB, "acc": 5 * GB}
        self.db.set_product_refund_policy(self.product, None)
        with self.db._get_conn() as conn:
            conn.execute("UPDATE custom_configs SET refund_policy=? WHERE id=?",
                         (rp.dumps({"usage_hours": -1, "basis": "volume"}), cc["id"]))
        return self.db.get_custom_config_owned(cc["id"], 1), pool

    def quoted(self, cc):
        return self.run_fake(service_refund.quote_service_refund(self.db, cc, 1))

    def test_usage_of_all_targets_and_removal(self):
        cc, pool = self.bundle()
        quote = self.quoted(cc)
        self.assertEqual((quote["eligible"], quote["amount"]), (True, 60000))
        self.assertTrue(self.run_fake(service_refund.remove_service_extras(self.db, cc, 1, quote)))
        self.assertEqual(sorted(self.deleted), ["acc", "extra"])
        self.assertEqual(self.quoted(cc)["amount"], 60000)

    def test_failed_delete_blocks_and_retry_keeps_usage(self):
        cc, _ = self.bundle()
        self.failing = {"extra"}
        self.assertFalse(self.run_fake(service_refund.remove_service_extras(self.db, cc, 1, self.quoted(cc))))
        self.assertEqual(self.quoted(cc)["amount"], 60000)

    def test_node_subscription_refund_pays_once(self):
        self.db.set_product_refund_policy(self.product, {"full_hours": 48})
        order = self.db.create_order(1, self.product, 100000)
        self.db.approve_order_auto(order)
        pool = self.db.create_quota_pool(1, 8, None, "n")
        sub = self.db.create_node_subscription(1, order_id=order, product_id=self.product, quota_pool_id=pool,
                                               volume_gb=8, duration_days=30)
        self.db.register_ssh_account(self.node, 1, "n1", "n1", "node.test", 22, pool, None, "x")
        self.db.link_ssh_account_to_node_subscription("n1", sub)
        quote, removed, refunded, _ = self.run_fake(service_refund.return_node_service(self.db, sub, 1))
        self.assertEqual((removed, refunded, self.deleted), (True, 100000, ["n1"]))
        self.assertFalse(self.db.close_node_subscription(sub, 1, 100000))

    def test_plain_delete_removes_node_accounts_and_retries(self):
        import multi_target
        cc, _ = self.bundle()
        self.failing = {"acc"}
        panel = self.panel()
        with mock.patch.object(multi_target, "get_provider", lambda server: panel), \
                mock.patch("ssh_providers.get_ssh_provider", lambda node, **kw: panel):
            self.assertFalse(asyncio.run(multi_target.delete_linked_panel_users(self.db, cc["id"])))
            self.db.delete_owned_custom_config(cc["id"], 1)
            self.failing = set()
            self.assertEqual(asyncio.run(multi_target.retry_pending_link_deletes(self.db)), 1)
        self.assertIn("acc", self.deleted)
        self.assertEqual(self.db.pending_delete_ssh_accounts(), [])


if __name__ == "__main__":
    unittest.main()
