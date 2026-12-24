import unittest

from panel_providers.pasarguard_provider import PasarguardProvider


class FakeResponse:
    def __init__(self, status=200, payload=None, body=""):
        self.status = status
        self._payload = payload or {}
        self._body = body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def json(self):
        return self._payload

    async def text(self):
        return self._body


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if not self.responses:
            raise AssertionError(f"Unexpected GET: {url}")
        return self.responses.pop(0)


class PasarGuardCompatibilityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.provider = PasarguardProvider({
            "api_url": "https://panel.example",
            "api_username": "admin",
            "api_password": "secret",
            "group_ids": "[]",
            "proxy_settings": "{}",
        })

    def test_removes_deprecated_per_user_settings(self):
        cleaned = self.provider._clean_proxy_settings({
            "vless": {"flow": "xtls-rprx-vision", "encryption": "none", "id": "secret-id"},
            "shadowsocks": {"method": "aes-128-gcm", "password": "secret-pass"},
            "trojan": {"password": "secret"},
        })
        self.assertNotIn("flow", cleaned["vless"])
        self.assertNotIn("id", cleaned["vless"])
        self.assertEqual(cleaned["vless"]["encryption"], "none")
        self.assertNotIn("method", cleaned["shadowsocks"])
        self.assertNotIn("password", cleaned["shadowsocks"])
        self.assertNotIn("password", cleaned["trojan"])

    async def test_resolves_username_to_v5_id_endpoint(self):
        session = FakeSession([
            FakeResponse(payload={"users": [{"id": 42, "username": "alice"}], "total": 1}),
            FakeResponse(payload={"id": 42, "username": "alice"}),
        ])
        path = await self.provider._resolve_user_path(session, "token", "alice")
        self.assertEqual(path, "/api/user/by-id/42")
        self.assertIn("/api/users/simple", session.calls[0][0])
        self.assertIn("/api/user/by-id/42", session.calls[1][0])

    async def test_uses_future_id_route_when_by_id_is_removed(self):
        session = FakeSession([
            FakeResponse(payload={"users": [{"id": 7, "username": "bob"}], "total": 1}),
            FakeResponse(status=404),
            FakeResponse(payload={"id": 7, "username": "bob"}),
        ])
        path = await self.provider._resolve_user_path(session, "token", "bob")
        self.assertEqual(path, "/api/user/7")


if __name__ == "__main__":
    unittest.main()
