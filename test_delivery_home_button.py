import asyncio
import unittest
from unittest import mock

import config_delivery as cd


class FakeBot:
    token = "T"

    def __init__(self):
        self.sent = []

    async def send_photo(self, chat_id, photo, caption=None, parse_mode=None, reply_markup=None):
        self.sent.append(("photo", reply_markup))

    async def send_message(self, chat_id, text, parse_mode=None, reply_markup=None):
        self.sent.append(("msg", reply_markup))


def _home(markup):
    return markup is not None and any(
        b.callback_data == cd.DELIVERY_HOME_CALLBACK for row in markup.inline_keyboard for b in row)


class DeliveryHomeButtonTest(unittest.TestCase):
    def _run(self, extras):
        bot = FakeBot()

        async def fake_prepare(*a, **k):
            return "caption", extras

        async def fake_qr(*a, **k):
            return b"png"

        with mock.patch.object(cd, "prepare_delivery", fake_prepare), \
                mock.patch.object(cd, "qr_bytes_with_fallback", fake_qr):
            asyncio.run(cd.deliver_config_to_user(bot, 1, "p", ["vless://x"], db=None))
        return bot.sent

    def test_button_on_caption_photo(self):
        sent = self._run([])
        self.assertEqual(sent[0][0], "photo")
        self.assertTrue(_home(sent[0][1]))

    def test_button_only_on_last_extra(self):
        sent = self._run(["e1", "e2"])
        self.assertFalse(_home(sent[0][1]))
        self.assertFalse(_home(sent[1][1]))
        self.assertTrue(_home(sent[2][1]))


if __name__ == "__main__":
    unittest.main()
