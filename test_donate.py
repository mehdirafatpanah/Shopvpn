import asyncio
import unittest

import donate
import donate_sync

try:
    import admin_donate
except ImportError:  # aiogram نصب نیست
    admin_donate = None


class DonateTests(unittest.TestCase):
    def setUp(self):
        self._fetch = donate._fetch_remote
        donate._cache.update(data=None, until=0.0)

    def tearDown(self):
        donate._fetch_remote = self._fetch
        donate._cache.update(data=None, until=0.0)

    def _remote(self, raw):
        async def fake():
            return None if raw is None else donate.parse(raw)
        donate._fetch_remote = fake

    def test_progress_and_overflow(self):
        self._remote('{"goal": 200, "raised": 50}')
        self.assertEqual(asyncio.run(donate.status("fa"))["percent"], 25)
        self._remote('{"goal": 200, "raised": 900}')
        self.assertEqual(asyncio.run(donate.status("fa", force=True))["percent"], 100)

    def test_bad_values_are_ignored(self):
        data = donate.parse('{"goal": "abc", "raised": -5, "title": "x", "addresses": ["evil"]}')
        self.assertEqual((data["goal"], data["raised"], data["title"]), (0, 0, {}))
        self.assertNotIn("addresses", data)

    def test_offline_uses_local_file(self):
        self._remote(None)
        info = asyncio.run(donate.status("de"))
        self.assertEqual(info["labels"], donate.TEXTS["en"])
        self.assertEqual(len(info["addresses"]), 2)

    @unittest.skipIf(admin_donate is None, "aiogram not installed")
    def test_bot_text_escapes_remote_strings(self):
        self._remote('{"goal": 10, "raised": 5, "title": {"en": "<b>x"}}')
        text, markup = asyncio.run(admin_donate.render("en"))
        self.assertIn("&lt;b&gt;x", text)
        self.assertIn("50%", text)
        self.assertEqual(len(markup.inline_keyboard), 2)

    def test_sync_counts_only_incoming(self):
        unit_b, unit_t = 10 ** 18, 10 ** 6
        data = {"goal": 10, "raised": 0}
        donate_sync.apply(data, {"bsc": 50 * unit_b, "tron": 0}, "d1")  # baseline
        self.assertEqual(data["raised"], 0)
        donate_sync.apply(data, {"bsc": 53 * unit_b, "tron": 2 * unit_t}, "d2")
        self.assertEqual(data["raised"], 5)
        donate_sync.apply(data, {"bsc": 0, "tron": 2 * unit_t}, "d3")  # withdrawal
        self.assertEqual(data["raised"], 5)
        self.assertFalse(donate_sync.apply(data, {"tron": 2 * unit_t}, "d4"))  # BSC down
        self.assertEqual(data["balances"]["bsc"], "0")

    def test_tron_address_checksum(self):
        self.assertEqual(len(donate_sync.tron_to_hex(donate_sync.TRON_ADDRESS)), 40)


if __name__ == "__main__":
    unittest.main()
