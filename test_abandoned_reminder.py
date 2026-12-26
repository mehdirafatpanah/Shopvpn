# -*- coding: utf-8 -*-
"""یادآور خرید ناتمام."""
import os
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock

os.environ.setdefault("BOT_TOKEN", "123:test")
os.environ.setdefault("OWNER_ID", "1")

import abandoned_reminder
import extra_settings_schema
from database import Database


class ReminderTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(os.path.join(self.tmp.name, "t.db"))
        self.db.init_db(owner_id=1)
        extra_settings_schema.save_values(self.db, "web", {"abandoned_reminder_enabled": "1"})
        self.bot = MagicMock()
        self.bot.send_message = AsyncMock()
        self.bot.me = AsyncMock(return_value=MagicMock(username="shop_bot"))

    def tearDown(self):
        self.tmp.cleanup()

    def age(self, seconds=3600):
        with self.db._get_conn() as conn:
            conn.execute("UPDATE purchase_intents SET last_activity=last_activity-?, sent_at=0", (seconds,))

    async def send(self):
        return await abandoned_reminder.send_due_once(self.bot, self.db)

    async def test_unpaid_order_reminded_once_after_delay(self):
        self.db.create_order(5, 1, base_price=100)
        self.assertEqual(await self.send(), 0)  # هنوز زود است
        self.age()
        self.assertEqual(await self.send(), 1)
        self.assertEqual(await self.send(), 0)

    async def test_paid_or_receipt_is_not_reminded(self):
        paid = self.db.create_order(5, 1, base_price=100)
        self.db.claim_order(paid)
        receipt = self.db.create_order(6, 1, base_price=100)
        self.db.set_order_receipt(receipt, "f", "photo")
        self.age()
        self.assertEqual(await self.send(), 0)

    async def test_cart_and_emptied_cart(self):
        self.db.cart_set(5, 1, 1)
        self.db.cart_set(6, 1, 1)
        self.db.cart_clear(6)
        self.age()
        self.assertEqual(await self.send(), 1)
        self.assertEqual(self.bot.send_message.await_args.args[0], 5)

    async def test_disabled(self):
        self.db.set_setting("abandoned_reminder_enabled", "0")
        self.db.touch_purchase_intent(5)
        self.age()
        self.assertEqual(await self.send(), 0)


if __name__ == "__main__":
    unittest.main()
