import asyncio
import sys
import unittest
from unittest.mock import MagicMock

try:
    import aiohttp
except ImportError:
    aiohttp = sys.modules["aiohttp"] = MagicMock()
    sys.modules["aiohttp_socks"] = MagicMock()
    aiohttp.ClientError = type("ClientError", (Exception,), {})

from panel_providers.base import PanelError
from panel_providers.threexui_provider import ThreeXUIProvider


class Response:
    def __init__(self, status):
        self.status = status

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def text(self):
        return '{"success": true}' if self.status == 200 else ""


class Session:
    def __init__(self, supported):
        self.supported, self.calls = supported, []

    def post(self, url):
        path = url.split("/panel/api/")[1]
        self.calls.append(path)
        return Response(200 if path.startswith(self.supported) else 404)


class ResetTrafficTests(unittest.TestCase):
    def reset(self, supported):
        provider = ThreeXUIProvider.__new__(ThreeXUIProvider)
        provider._base_url = lambda: "http://p"
        session = Session(supported)
        asyncio.run(provider._reset_traffic(session, "u", [1]))
        return session.calls

    def test_new_panel(self):
        self.assertEqual(self.reset(("clients/",)), ["clients/resetTraffic/u"])

    def test_old_panel_fallback(self):
        self.assertEqual(self.reset(("inbounds/",)), ["clients/resetTraffic/u", "inbounds/1/resetClientTraffic/u"])

    def test_no_route_raises(self):
        with self.assertRaises(PanelError):
            self.reset(("nothing",))


if __name__ == "__main__":
    unittest.main()
