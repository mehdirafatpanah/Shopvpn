import json
import os
import sys
import unittest
from unittest.mock import MagicMock

try:
    import aiohttp  # noqa: F401
except ImportError:
    sys.modules["aiohttp"] = MagicMock()

os.environ.setdefault("BOT_TOKEN", "123:test")
os.environ.setdefault("OWNER_ID", "1")

import dedicated_sub as ds
import referral_image
from panel_providers.doctordns_provider import ovpn_profiles


class ButtonTests(unittest.TestCase):
    def test_order_legacy_and_validation(self):
        settings = {"dsub_custom_btn_title": "one", "dsub_custom_btn_url": "https://a.test",
                    "dsub_buttons": json.dumps([{"t": "two", "u": "karing://x"}, {"t": "bad", "u": "javascript://x"}])}
        self.assertEqual([b["t"] for b in ds.custom_buttons(settings)], ["one", "two"])
        self.assertIsNotNone(ds.validate_custom_btn_value("dsub_buttons", settings["dsub_buttons"]))
        self.assertIsNone(ds.validate_custom_btn_value("dsub_buttons", '[{"t":"a","u":"tg://x"}]'))


class CaptionTests(unittest.TestCase):
    def test_long_text_fits_and_keeps_link(self):
        link = "https://t.me/bot?start=ref1"
        lines = ["title", "", f"link:\n{link}", "", "x" * 600, "y" * 600, "", "count", "wallet"]
        caption = referral_image.fit_caption(lines, link)
        self.assertLessEqual(len(caption), referral_image.CAPTION_LIMIT)
        for part in (link, "count", "wallet"):
            self.assertIn(part, caption)


class OvpnTests(unittest.TestCase):
    def test_profiles_are_found(self):
        profile = "client\nproto tcp\nremote 1.2.3.4 1194\n<ca>\nx\n</ca>\n"
        files = ovpn_profiles({"ok": True, "configs": [{"server": "1", "tcp": profile}]})
        self.assertEqual([f["filename"] for f in files], ["doctor-dns-1-tcp.ovpn"])
        self.assertEqual(ovpn_profiles({"ok": False}), [])


if __name__ == "__main__":
    unittest.main()
