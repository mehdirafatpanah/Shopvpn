# -*- coding: utf-8 -*-
"""گزینه‌ی «ارسال فایل ZIP» پنل W-UI: روشن = آرشیو معتبر، خاموش = لینک و QR بدون فایل کانفیگ."""
import io
import os
import zipfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("BOT_TOKEN", "123:test")
os.environ.setdefault("OWNER_ID", "1")

try:  # محیط تست بدون aiohttp/starlette هم کار کند (شبکه‌ای استفاده نمی‌شود)
    import aiohttp  # noqa: F401
except ImportError:  # pragma: no cover
    import sys
    sys.modules["aiohttp"] = MagicMock()

import delivery_extras  # noqa: E402


class WuiSendZipTests(unittest.IsolatedAsyncioTestCase):
    def _run_args(self, server):
        db = MagicMock()
        db.get_setting.return_value = "1"
        db.ds_find_config_by_sub_url.return_value = {"id": 1, "username": "u1", "panel_server_id": 5}
        db.get_panel_server.return_value = server
        provider = MagicMock()
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("dir/کاربر.conf", "[Interface]\nPrivateKey=x")
            zf.writestr("b.ovpn", "client")
        provider.get_config_zip = AsyncMock(return_value=archive.getvalue())
        provider.get_config_files = AsyncMock(return_value=[
            {"kind": "wireguard", "filename": "a.conf", "text": "[Interface]\nPrivateKey=x"},
            {"kind": "openvpn", "filename": "b.ovpn", "text": "client\nremote x 1194"},
        ])
        return db, provider

    async def _collect(self, server):
        db, provider = self._run_args(server)
        with patch("delivery_extras.dedicated_sub.upstream_for_link", return_value="u"), \
             patch("delivery_extras.dedicated_sub.wg_files_for_config", return_value=[]), \
             patch("delivery_extras.dedicated_sub.ovpn_files_for_config", return_value=[]), \
             patch("panel_resync._effective_server", side_effect=lambda s, c: s), \
             patch("panel_resync.heal_config", new=AsyncMock()), \
             patch("panel_providers.get_provider", return_value=provider):
            files = await delivery_extras.collect_vpn_files(db, "https://x/s/t")
        return files, provider

    async def test_default_off_skips_all_files(self):
        for server in ({"panel_type": "wui", "wui_send_zip": 0}, {"panel_type": "wui", "wui_send_zip": None},
                       {"panel_type": "wui"}):
            files, provider = await self._collect(server)
            self.assertEqual(files, [])
            provider.get_config_files.assert_not_awaited()
            provider.get_config_zip.assert_not_awaited()

    async def test_on_sends_zip_only(self):
        files, provider = await self._collect({"panel_type": "wui", "wui_send_zip": 1})
        self.assertEqual(len(files), 1)
        self.assertTrue(files[0]["filename"].endswith(".zip"))
        with zipfile.ZipFile(io.BytesIO(files[0]["content"])) as zf:
            self.assertIsNone(zf.testzip())
            self.assertEqual(len(zf.namelist()), 2)
            self.assertTrue(all(n.isascii() and "/" not in n for n in zf.namelist()))
        provider.get_config_files.assert_not_awaited()

    async def test_on_with_empty_zip_sends_nothing(self):
        db, provider = self._run_args({"panel_type": "wui", "wui_send_zip": 1})
        provider.get_config_zip = AsyncMock(return_value=b"")
        with patch("delivery_extras.dedicated_sub.upstream_for_link", return_value="u"), \
             patch("delivery_extras.dedicated_sub.wg_files_for_config", return_value=[]), \
             patch("delivery_extras.dedicated_sub.ovpn_files_for_config", return_value=[]), \
             patch("panel_resync._effective_server", side_effect=lambda s, c: s), \
             patch("panel_resync.heal_config", new=AsyncMock()), \
             patch("panel_providers.get_provider", return_value=provider):
            self.assertEqual(await delivery_extras.collect_vpn_files(db, "l"), [])


if __name__ == "__main__":
    unittest.main()
