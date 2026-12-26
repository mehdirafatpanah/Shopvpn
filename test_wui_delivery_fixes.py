# -*- coding: utf-8 -*-
"""W-UI: delivery template, user-link downloads, ZIP toggle and ZIP integrity."""
import io
import os
import tempfile
import unittest
import zipfile
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("BOT_TOKEN", "123:test")
os.environ.setdefault("OWNER_ID", "1")
import config_delivery as cd
import delivery_extras
from database import Database
from panel_providers.base import PanelError
from panel_providers.wui_provider import WUIProvider, extract_config_files
from sub_server import server as sub_server

WG = "[Interface]\nPrivateKey = a\nAddress = 10.0.0.2/32\n[Peer]\nPublicKey = b\n"
OVPN = "client\nremote x 1194\n<ca>\nabc\n</ca>\n"


def make_zip(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(name, text)
    return out.getvalue()


class DbCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "t.db")
        self.db = Database(self.path)
        self.db.init_db(owner_id=1)
        self.panel = self.db.add_panel_server("W", "wui", "https://p.invalid", "u", "p")
        self.cid = self.db.add_custom_config(1, self.panel, "buyer", 1, 30, "https://p.invalid/owner")
        self.urls = ["https://p.invalid/a", "https://p.invalid/b"]
        self.db.ds_sync_user_links(self.cid, self.urls)

    def tearDown(self):
        self.tmp.cleanup()


class TemplateTests(DbCase):
    async def render(self, links):
        async def info(link, name=""):
            return {"is_sub": True, "sub_url": link, "configs": ["wireguard://" + link[-1]], "protocol": "wireguard",
                    "name": "n", "volume": "1", "duration": "30"}
        with patch.object(cd, "collect_service_info", side_effect=info), \
                patch.object(cd, "panel_sub_info", new=AsyncMock(return_value=None)):
            caption, extras = await cd.prepare_group_delivery(links, "Plan", 1, 1, self.db)
        return "\n\n".join([caption, *extras])

    async def test_custom_template_gets_every_link(self):
        self.db.set_setting("delivery_message_template_wui",
                            "🎁 <b>{product_name}</b> {username}\n<code>{subscription_link}</code>\n{config_links}")
        text = await self.render(self.urls)
        for part in ("🎁 <b>Plan</b> buyer", "<code>https://p.invalid/a</code>", "<code>https://p.invalid/b</code>",
                     "wireguard://a", "wireguard://b", "کاربر دوم"):
            self.assertIn(part, text)
        self.assertNotIn("{", text)

    async def test_default_template_and_invalid_template(self):
        for template in ("", "{unknown}"):
            self.db.set_setting("delivery_message_template_wui", template)
            text = await self.render(self.urls)
            self.assertIn("https://p.invalid/b", text)
            self.assertNotIn("{", text)

    async def test_long_message_keeps_links_and_tags(self):
        links = "".join(f"<code>link{n}</code>\n" for n in range(600))
        caption, extras = cd.split_custom_delivery_text(f"<blockquote>{links}</blockquote>")
        for part in [caption, *extras]:
            self.assertEqual(part.count("<blockquote>"), part.count("</blockquote>"))
            self.assertLessEqual(cd._visible_len(part), cd.CHUNK_LIMIT)
        self.assertEqual(sum(p.count("<code>") for p in [caption, *extras]), 600)

    async def test_panel_type_comes_from_link(self):
        self.assertEqual(cd._panel_type_for_link(self.db, self.urls[0]), "wui")

    async def test_bot_sends_one_templated_message(self):
        self.db.set_setting("delivery_message_template_wui", "MINE {subscription_link}")
        self.db.set_setting("deliver_vpn_files_enabled", "0")
        bot = MagicMock()
        bot.send_message = AsyncMock()
        bot.send_photo = AsyncMock()

        async def info(link, name=""):
            return {"is_sub": True, "sub_url": link, "configs": [], "protocol": None, "name": None,
                    "volume": None, "duration": None}
        with patch.object(cd, "collect_service_info", side_effect=info), \
                patch.object(cd, "panel_sub_info", new=AsyncMock(return_value=None)), \
                patch.object(cd, "notify_delivered_subscription", new=AsyncMock()):
            await cd.deliver_config_to_user(bot, 1, "Plan", self.urls, db=self.db)
        sent = [c.args[1] for c in bot.send_message.await_args_list if "p.invalid" in str(c.args[1])]
        self.assertEqual(len(sent), 1)
        self.assertTrue(sent[0].startswith("MINE "))


class ZipToggleTests(DbCase):
    async def collect(self):
        provider = MagicMock()
        files = {"a.conf": WG, "b.ovpn": OVPN}
        provider.get_config_zip = AsyncMock(return_value=make_zip(files))
        provider.get_config_files = AsyncMock(return_value=extract_config_files(make_zip(files)))
        with patch("panel_providers.get_provider", return_value=provider), \
                patch("panel_resync.heal_config", new=AsyncMock()):
            return await delivery_extras.collect_vpn_files(self.db, "https://p.invalid/owner")

    async def test_saved_setting_controls_delivery_and_persists(self):
        other = self.db.add_panel_server("W2", "wui", "https://q.invalid", "u", "p")
        for value in (1, 0, 1):
            self.db.update_panel_server(self.panel, wui_send_zip=value)
            names = [f["filename"] for f in await self.collect()]
            self.assertEqual(names, ["buyer-configs.zip"] if value else ["a.conf", "b.ovpn"])
        self.db = Database(self.path)
        self.assertTrue(delivery_extras.wui_send_zip(self.db.get_panel_server(self.panel)))
        self.assertFalse(delivery_extras.wui_send_zip(self.db.get_panel_server(other)))


class DownloadTests(unittest.IsolatedAsyncioTestCase):
    async def test_body_is_read_until_eof(self):
        resp = MagicMock()
        resp.content.read = AsyncMock(side_effect=[b"PK", b"rest", b""])
        self.assertEqual(await sub_server._read_capped(resp), b"PKrest")

    async def test_user_link_bundle(self):
        cc = {"id": 1, "username": "u", "user_no": 2, "subscription_url": "https://p.invalid/a", "is_user_link": 1}
        cases = [(make_zip({"a.conf": WG, "b.ovpn": OVPN}), 2), (WG.encode(), 1), (OVPN.encode(), 1),
                 (b"<html>error</html>", 0), (b'{"error":"x"}', 0), (b"PK\x03\x04broken", 0)]
        for body, count in cases:
            get = AsyncMock(return_value=sub_server.Upstream(200, {}, body))
            with patch.object(sub_server.cache, "get", new=get):
                bundle = await sub_server._user_link_bundle(cc, 0)
            self.assertEqual(len(bundle["wg"] + bundle["ovpn"]) if bundle else 0, count, body[:20])
            self.assertFalse(sub_server.ds._CLIENT_UA.search(get.await_args.args[1]))

    async def test_provider_retries_then_rejects_broken_zip(self):
        provider = WUIProvider({"api_url": "https://p.invalid", "api_password": "t"})
        provider._find = AsyncMock(return_value={"id": 1})
        provider._session = MagicMock()
        provider._session.return_value.__aenter__ = AsyncMock()
        provider._session.return_value.__aexit__ = AsyncMock(return_value=False)
        session = provider._session.return_value.__aenter__.return_value = MagicMock()
        response = session.request.return_value.__aenter__.return_value
        session.request.return_value.__aexit__ = AsyncMock(return_value=False)
        response.status = 200
        response.read = AsyncMock(return_value=b"PK\x03\x04broken")
        with patch("asyncio.sleep", new=AsyncMock()), patch("aiohttp.ClientError", OSError):
            with self.assertRaises(PanelError):
                await provider.get_config_zip("u")
        self.assertEqual(response.read.await_count, 3)

    def test_concatenated_configs_are_split(self):
        self.assertEqual(len(extract_config_files((WG + "\n" + WG).encode(), "u")), 2)


if __name__ == "__main__":
    unittest.main()
