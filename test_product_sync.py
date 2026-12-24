import asyncio
import json
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

try:
    import aiohttp  # noqa: F401
except ImportError:
    sys.modules["aiohttp"] = MagicMock()
    sys.modules["aiohttp_socks"] = MagicMock()

import dedicated_sub
import direct_panel_provision
import product_sync
import ssh_credentials
import ssh_providers
from panel_providers.base import PanelUserResult
from test_bulk_batches import make_db

CALLS = []
REAL_IS_ENABLED = dedicated_sub.is_enabled
REAL_OFF_MESSAGE = dedicated_sub.panels_dsub_off_message


class Fake:
    supports_template_resync = True

    def __init__(self, server):
        self.server = server

    async def resync_user_template(self, username):
        CALLS.append(("resync", username, self.server["group_ids"]))
        return True

    async def create_user(self, username, volume_gb, duration_days, **kw):
        CALLS.append(("create", username, volume_gb, duration_days))
        return PanelUserResult(username=username, subscription_url=f"http://x/{username}")

    async def delete_user(self, username):
        return True


class ProductSyncTests(unittest.TestCase):
    def test_new_inbound_and_panel_reach_existing_bulk_service(self):
        db = make_db()
        p1 = db.add_panel_server("a", "marzban", "http://a", "u", "p")
        p2 = db.add_panel_server("b", "marzban", "http://b", "u", "p")
        cat = db.add_category("c")
        pid = db.add_product(cat, "prod", 1000)
        db.edit_product(pid, is_auto_provision=True, provision_server_id=p1, auto_provision_volume_gb=10,
                        provision_target_config={"field": "group_ids", "value": {"vless": ["A", "B"]}})
        db.set_product_extra_targets(pid, [p2], [])
        cc = db.add_custom_config(1, p1, "old", 10, 30, "http://a/sub/old", source="direct_product",
                                  start_on_first_use=False)
        bid = db.bulk_batch_create("admin", pid, "prod", 1, 1)
        db.bulk_batch_add_items(bid, [{"custom_config_id": cc, "username": "old", "link": "L"}])
        CALLS.clear()
        product_sync.get_provider = direct_panel_provision.get_provider = Fake
        dedicated_sub.is_enabled = lambda db: True
        dedicated_sub.panels_dsub_off_message = lambda db, ids: ""

        first = asyncio.run(product_sync.sync_product_services(db, pid))
        self.assertEqual((first["total"], first["changed"], first["failed"]), (1, 1, 0), first)
        self.assertEqual(json.loads(CALLS[0][2]), {"vless": ["A", "B"]})
        links = db.panel_links_for_config(cc)
        self.assertEqual([l["panel_server_id"] for l in links], [p2])
        pool = db.quota_pool_for_custom_config(cc)
        self.assertEqual(pool["limit_bytes"], 10 * 1024 ** 3)
        self.assertEqual(len(db.panel_links_for_pool(pool["id"])), 1)

        CALLS.clear()
        asyncio.run(product_sync.sync_product_services(db, pid))
        self.assertEqual(len(db.panel_links_for_config(cc)), 1)
        self.assertFalse([c for c in CALLS if c[0] == "create"])


class FakeNode:
    def __init__(self, node):
        self.node = node

    async def create_account(self, username, limit, expires_at, protocol="ssh"):
        return SimpleNamespace(account_id=f"{self.node['id']}-{username}", username=username, host="h", port=22,
                               metadata={"password": "p"})

    async def get_usage(self, account_id):
        return {"accounting_ready": True, "source": "nftables_port_counters", "used_bytes": 0}

    async def delete_account(self, account_id):
        return True


class NodeSyncTests(unittest.TestCase):
    def setUp(self):
        self.db = make_db()
        ssh_providers.get_ssh_provider = lambda node, **kw: FakeNode(node)
        ssh_credentials.encrypt_credential = lambda value: "enc"
        product_sync.get_provider = direct_panel_provision.get_provider = Fake
        dedicated_sub.is_enabled = lambda db: True
        self.n1 = self.db.create_ssh_node("n1", "linux", "h1", secret_ref="env:X")
        self.n2 = self.db.create_ssh_node("n2", "linux", "h2", secret_ref="env:X")
        for node in (self.n1, self.n2):
            self.db.update_ssh_node_status(node, "active")

    def _product(self, **kw):
        pid = self.db.add_product(self.db.add_category("c"), "prod", 1000)
        self.db.edit_product(pid, is_auto_provision=True, auto_provision_volume_gb=10, **kw)
        return pid

    def _sync(self, pid):
        result = asyncio.run(product_sync.sync_product_services(self.db, pid))
        self.assertEqual(result["failed"], 0, result)
        return result

    def test_node_only_subscription_gets_new_node(self):
        pid = self._product(provision_ssh_node_id=self.n1)
        product = self.db.get_product(pid)
        built = asyncio.run(direct_panel_provision.provision_ssh_direct(self.db, product, user_id=1))
        sub = built[0]["node_subscription_id"]
        self.db.set_product_extra_targets(pid, [], [self.n2])
        self.assertEqual(self._sync(pid)["changed"], 1)
        self.assertEqual(len(self.db.ssh_accounts_for_node_subscription(sub)), 2)
        self.assertEqual(self._sync(pid)["changed"], 0)

    def test_bought_node_plus_panel_link_shows_added_node_on_refresh(self):
        self.db.set_setting("dsub_enabled", "1")
        self.db.set_setting("dsub_base_url", "https://sub.example.com")
        dedicated_sub.is_enabled = REAL_IS_ENABLED
        dedicated_sub.panels_dsub_off_message = REAL_OFF_MESSAGE
        ssh_credentials.decrypt_credential = lambda value: "p"
        panel = self.db.add_panel_server("a", "marzban", "http://a", "u", "p")
        pid = self._product(provision_server_id=panel, provision_ssh_node_id=self.n1)
        bought = asyncio.run(direct_panel_provision.provision_direct(self.db, self.db.get_product(pid), user_id=1))
        cc = bought[0]["custom_config_id"]
        link = dedicated_sub.link_for_config(self.db, cc)
        self.assertEqual(len(dedicated_sub.ssh_uris_for_config(self.db, cc)), 1)

        self.db.set_product_extra_targets(pid, [], [self.n2])
        self._sync(pid)

        self.assertEqual(dedicated_sub.link_for_config(self.db, cc), link)
        uris = dedicated_sub.ssh_uris_for_config(self.db, cc)
        self.assertEqual(len(uris), 2)
        body = dedicated_sub.merge_extra_uris(b"vless://x@h:443#p", uris)
        self.assertEqual(body.count(b"ssh://"), 2)

    def test_combined_service_gets_new_node(self):
        panel = self.db.add_panel_server("a", "marzban", "http://a", "u", "p")
        pid = self._product(provision_server_id=panel, provision_ssh_node_id=self.n1)
        cc = self.db.add_custom_config(1, panel, "old", 10, 30, "http://a/sub/old", source="direct_product",
                                       start_on_first_use=False)
        with self.db._get_conn() as conn:
            conn.execute("UPDATE custom_configs SET source_product_id=? WHERE id=?", (pid, cc))
        self.assertEqual(self._sync(pid)["changed"], 1)
        self.db.set_product_extra_targets(pid, [], [self.n2])
        self.assertEqual(self._sync(pid)["changed"], 1)
        self.assertEqual(len(self.db.ssh_accounts_for_config(cc)), 2)


if __name__ == "__main__":
    unittest.main()
