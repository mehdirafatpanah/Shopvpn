"""Regression tests for product-scoped W-UI subscription output."""
import os
import unittest
from unittest.mock import AsyncMock, patch

os.environ.setdefault("BOT_TOKEN", "123:test")
os.environ.setdefault("OWNER_ID", "1")

from sub_server import server as sub_server
from panel_providers.wui_provider import WUIProvider
from contextlib import asynccontextmanager


class WUISubscriptionTargetTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        sub_server._wui_cache.clear()

    async def test_product_snapshot_is_applied_and_client_resynced_before_zip(self):
        cc = {
            "id": 987654,
            "username": "product-user",
            "panel_target_config": '{"field":"group_ids","value":[22],"panel_server_id":5}',
        }
        base_server = {"id": 5, "panel_type": "wui", "group_ids": "[10,11]"}
        effective_server = {"id": 5, "panel_type": "wui", "group_ids": "[22]"}
        provider = type("FakeWUIProvider", (), {})()
        provider.resync_needs_snapshot = True
        provider.resync_user_template = AsyncMock(return_value=True)
        provider.get_config_files = AsyncMock(return_value=[{
            "kind": "wireguard", "filename": "product-user.conf", "text": "[Interface]\\nPrivateKey=x"
        }])
        provider.get_sub_info = AsyncMock(return_value={})
        provider.get_login_profiles = AsyncMock(return_value=[])

        with patch.object(sub_server, "_wui_server", new=AsyncMock(return_value=base_server)), \
             patch.object(sub_server.panel_resync, "_effective_server", return_value=effective_server) as apply_target, \
             patch.object(sub_server.panel_resync, "_snapshot_ok", return_value=True), \
             patch.object(sub_server, "get_provider", return_value=provider) as get_provider:
            result = await sub_server._wui_bundle(cc, ttl=0)

        apply_target.assert_called_once_with(base_server, cc)
        get_provider.assert_called_once_with(effective_server)
        provider.resync_user_template.assert_awaited_once_with("product-user")
        provider.get_config_files.assert_awaited_once_with("product-user")
        self.assertTrue(result["live"])
        self.assertEqual(len(result["wg"]), 1)

    async def test_create_user_repairs_panel_sample_interfaces(self):
        class FakeWUI(WUIProvider):
            def __init__(self):
                super().__init__({
                    "api_url": "https://wui.invalid", "api_password": "token",
                    "group_ids": "[22]", "start_on_first_use": 0,
                })
                self.actual_ids = [11]  # simulate W-UI applying the first sample client's interfaces
                self.calls = []

            @asynccontextmanager
            async def _session(self):
                yield object()

            async def _lookup(self, session, username):
                return None

            async def _api(self, session, method, path, action, **kwargs):
                self.calls.append((method, path, kwargs.get("json")))
                if method == "POST":
                    self.actual_ids = [11]
                    return {"id": 42}
                if method == "PATCH":
                    self.actual_ids = list(kwargs["json"]["interfaceIds"])
                    return {"id": 42}
                if path == "clients/42/subscription/users":
                    return {"users": [{"user": 1, "device": "phone", "link": "/sub/user-one"}]}
                return {}

            async def _full(self, session, client_id):
                return {"id": client_id, "accounts": [{"interfaceId": i} for i in self.actual_ids]}

            async def _link(self, session, client_id):
                return "https://wui.invalid/sub/token"

        provider = FakeWUI()
        result = await provider.create_user("product-user", 5, 30)
        self.assertEqual(provider.actual_ids, [22])
        self.assertTrue(any(call[0] == "PATCH" and call[2] == {"interfaceIds": [22]} for call in provider.calls))
        self.assertEqual(result.subscription_url, "https://wui.invalid/sub/token")

    def _fake_provider(self, **over):
        provider = type("FakeWUIProvider", (), {})()
        provider.resync_needs_snapshot = False
        provider.get_config_files = AsyncMock(return_value=[])
        provider.get_sub_info = AsyncMock(return_value={"upload": 1, "download": 2, "total": 0, "expire": 0})
        provider.get_login_profiles = AsyncMock(return_value=[])
        provider.resync_user_template = AsyncMock(return_value=False)
        for key, value in over.items():
            setattr(provider, key, value)
        return provider

    async def _bundle(self, provider, cc=None):
        cc = cc or {"id": 55, "username": "u55"}
        with patch.object(sub_server, "_wui_server", new=AsyncMock(return_value={"id": 5, "panel_type": "wui"})), \
             patch.object(sub_server.panel_resync, "_effective_server", side_effect=lambda s, c: s), \
             patch.object(sub_server.panel_resync, "_snapshot_ok", return_value=True), \
             patch.object(sub_server, "get_provider", return_value=provider):
            return await sub_server._wui_bundle(cc, ttl=0)

    async def test_configs_failure_does_not_blank_usage_info(self):
        provider = self._fake_provider(get_config_files=AsyncMock(side_effect=RuntimeError("zip bad")))
        result = await self._bundle(provider)
        self.assertTrue(result["live"])
        self.assertEqual(result["info"]["download"], 2)
        self.assertEqual(result["wg"], [])

    async def test_resync_failure_keeps_info_but_hides_unverified_files(self):
        provider = self._fake_provider(
            resync_needs_snapshot=True,
            resync_user_template=AsyncMock(side_effect=RuntimeError("patch rejected")),
            get_config_files=AsyncMock(return_value=[{"kind": "wireguard", "filename": "a.conf", "text": "x"}]))
        cc = {"id": 56, "username": "u56", "panel_target_config": '{"field":"group_ids","value":[1]}'}
        result = await self._bundle(provider, cc)
        self.assertTrue(result["live"])
        self.assertEqual(result["wg"], [])
        provider.get_config_files.assert_not_awaited()

    async def test_all_parts_failing_returns_not_live(self):
        provider = self._fake_provider(
            get_sub_info=AsyncMock(side_effect=RuntimeError("x")),
            get_config_files=AsyncMock(side_effect=RuntimeError("x")),
            get_login_profiles=AsyncMock(side_effect=RuntimeError("x")))
        result = await self._bundle(provider, {"id": 57, "username": "u57"})
        self.assertFalse(result["live"])

    async def test_empty_configs_response_is_not_an_error(self):
        class Resp:
            def __init__(self, status, body): self.status, self._b = status, body
            async def read(self): return self._b
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return False

        class Sess:
            def __init__(self, status, body): self.r = Resp(status, body)
            def request(self, *a, **k): return self.r
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return False

        for status, body in ((200, b""), (204, b""), (404, b"not found")):
            class P(WUIProvider):
                def __init__(self):
                    super().__init__({"api_url": "https://w.invalid", "api_password": "t", "group_ids": "[1]"})
                def _session(self): return Sess(status, body)
                async def _find(self, session, username): return {"id": 1}
            self.assertEqual(await P().get_config_files("u"), [], (status, body))


if __name__ == "__main__":
    unittest.main()

class WUIMultiUserSubscriptionTests(unittest.IsolatedAsyncioTestCase):
    async def test_create_user_fetches_and_returns_one_subscription_per_user(self):
        class FakeWUI(WUIProvider):
            def __init__(self):
                super().__init__({
                    "api_url": "https://wui.invalid", "api_password": "token",
                    "group_ids": "[22]", "start_on_first_use": 0,
                })
                self.calls = []

            @asynccontextmanager
            async def _session(self):
                yield object()

            async def _lookup(self, session, username):
                return None

            async def _api(self, session, method, path, action, **kwargs):
                self.calls.append((method, path))
                if method == "POST":
                    return {"id": 42}
                if path == "clients/42/subscription/users":
                    return {"users": [
                        {"user": 2, "device": "phone-2", "link": "/sub/user-two"},
                        {"user": 1, "device": "phone-1", "link": "https://wui.invalid/sub/user-one"},
                    ]}
                return {}

            async def _full(self, session, client_id):
                return {"id": client_id, "accounts": [{"interfaceId": 22}]}

            async def _link(self, session, client_id):
                return "https://wui.invalid/sub/owner"

        provider = FakeWUI()
        result = await provider.create_user("multi-user", 10, 30, user_limit=2)
        self.assertEqual(result.subscription_url, "https://wui.invalid/sub/owner")
        self.assertEqual(
            result.raw["user_subscriptions"],
            [
                {"user": 1, "device": "phone-1", "subscription_url": "https://wui.invalid/sub/user-one"},
                {"user": 2, "device": "phone-2", "subscription_url": "https://wui.invalid/sub/user-two"},
            ],
        )
        self.assertIn(("GET", "clients/42/subscription/users"), provider.calls)

    async def test_user_link_count_comes_from_wui_not_device_limit(self):
        class FakeWUI(WUIProvider):
            def __init__(self):
                super().__init__({"api_url": "https://wui.invalid", "api_password": "token", "group_ids": "[22]"})
            @asynccontextmanager
            async def _session(self):
                yield object()
            async def _lookup(self, session, username): return None
            async def _api(self, session, method, path, action, **kwargs):
                if method == "POST": return {"id": 42}
                if path == "clients/42/subscription/users": return {"users": [{"user": 1, "link": "/sub/one"}]}
                return {}
            async def _full(self, session, client_id):
                return {"id": client_id, "accounts": [{"interfaceId": 22}]}
            async def _link(self, session, client_id): return "https://wui.invalid/sub/owner"
        result = await FakeWUI().create_user("multi-user", 10, 30, user_limit=2)
        self.assertEqual(len(result.raw["user_subscriptions"]), 1)
