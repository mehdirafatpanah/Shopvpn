# -*- coding: utf-8 -*-
"""سبد خرید: قیمت‌گذاری، تسویه، تقسیم سفارش و تحویل."""
import os
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("BOT_TOKEN", "123:test")
os.environ.setdefault("OWNER_ID", "1")

import cart
import payment_delivery
from database import Database


class CartTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(os.path.join(self.tmp.name, "t.db"))
        self.db.init_db(owner_id=1)
        self.db.add_or_update_user(5, "u", "U")
        cat = self.db.add_category("c")
        self.a = self.db.add_product(cat, "A", 1000)
        self.b = self.db.add_product(cat, "B", 3000)
        for pid in (self.a, self.b):
            self.db.add_configs(pid, [f"link-{pid}-{n}" for n in range(3)])
        cart.add(self.db, 5, self.a, 2)
        cart.add(self.db, 5, self.b, 1)

    def tearDown(self):
        self.tmp.cleanup()

    def balance(self):
        return self.db.get_wallet_status(5)["balance"]

    async def pay(self, order_id):
        bot = MagicMock()
        bot.send_message = AsyncMock()
        with patch.object(payment_delivery, "deliver_config_to_user", new=AsyncMock()) as deliver, \
                patch.object(payment_delivery, "check_and_notify_low_stock", new=AsyncMock()):
            await payment_delivery.finalize_paid_order(self.db, bot, order_id)
            await payment_delivery.finalize_paid_order(self.db, bot, order_id)  # تکرار وب‌هوک
        return deliver

    def test_quote_and_limits(self):
        self.assertEqual(cart.quote(self.db, 5)["payable"], 5000)
        with self.assertRaises(cart.CartError):
            cart.add(self.db, 5, self.a, 5)  # بیشتر از موجودی

    def test_payment_methods_intersect(self):
        self.db.set_product_payment_methods(self.a, ["wallet", "card"])
        self.db.set_product_payment_methods(self.b, ["card", "crypto"])
        self.assertEqual(cart.common_methods(self.db, [self.a, self.b]), ["card"])
        self.db.add_wallet_credit(5, 500, "admin", "t")
        order = cart.checkout(self.db, 5)
        self.assertEqual((order["wallet_used"], cart.order_methods(self.db, order["id"])), (0, ["card"]))
        self.db.set_product_payment_methods(self.b, ["crypto"])
        self.db.cart_clear(5)
        cart.add(self.db, 5, self.a, 1)
        with self.assertRaises(cart.CartError):
            cart.add(self.db, 5, self.b, 1)

    async def test_rejecting_failed_child_refunds_gateway_share(self):
        order = cart.checkout(self.db, 5)
        self.db.take_unused_configs(self.b, 9, 3)
        await self.pay(order["id"])
        child = next(c for c in self.db.get_user_orders(5) if c["status"] == "pending")
        self.assertTrue(self.db.reject_order(child["id"]))
        self.assertFalse(self.db.reject_order(child["id"]))
        self.assertEqual(self.balance(), 3000)

    async def test_admin_free_returns_wallet(self):
        self.db.add_wallet_credit(5, 500, "admin", "t")
        order = cart.checkout(self.db, 5)
        self.assertTrue(self.db.free_cart_order(order["id"]))
        self.assertEqual((self.balance(), self.db.get_order(order["id"])["final_price"]), (500, 0))
        await self.pay(order["id"])
        self.assertEqual({c["base_price"] for c in self.db.get_user_orders(5)}, {0})

    def test_gift_moves_to_single_quantity_item(self):
        order = cart.checkout(self.db, 5)
        with self.db._get_conn() as conn:
            self.db._ensure_gift_tables()
        with self.db._get_conn() as conn:
            conn.execute("INSERT INTO gift_orders (order_id, user_id, theme_id, recipient_name, message, "
                         "expires_days) VALUES (?, 5, 1, 'x', '', 30)", (order["id"],))
        self.assertIn("🎁", cart.summary_text(self.db, order["id"]))
        self.db.claim_order(order["id"])
        children = self.db.split_cart_order(order["id"])
        self.assertIsNotNone(self.db.gift_get_order(children[1]))

    async def test_pay_splits_and_delivers_once(self):
        self.db.add_wallet_credit(5, 1001, "admin", "t")
        order = cart.checkout(self.db, 5)
        self.assertEqual((order["final_price"], order["wallet_used"], self.balance()), (3999, 1001, 0))
        self.assertEqual(len(self.db.cart_items(5)), 2)  # تا پرداخت، سبد می‌ماند
        deliver = await self.pay(order["id"])
        self.assertEqual(deliver.await_count, 2)
        children = self.db.get_user_orders(5)
        self.assertEqual([c["status"] for c in children], ["approved"] * 2)
        self.assertEqual(sum(c["wallet_used"] for c in children), 1001)
        self.assertEqual(sum(c["final_price"] for c in children), 3999)
        self.assertEqual(self.db.get_order(order["id"])["status"], "split")
        self.assertEqual(self.db.cart_items(5), [])

    def test_reject_refunds_wallet(self):
        self.db.add_wallet_credit(5, 500, "admin", "t")
        order = cart.checkout(self.db, 5)
        self.assertTrue(self.db.reject_order(order["id"]))
        self.assertEqual(self.balance(), 500)

    async def test_stock_gone_leaves_child_pending(self):
        order = cart.checkout(self.db, 5)
        self.db.take_unused_configs(self.b, 9, 3)
        await self.pay(order["id"])
        status = {c["product_id"]: c["status"] for c in self.db.get_user_orders(5)}
        self.assertEqual(status, {self.a: "approved", self.b: "pending"})

    def test_discount_applies_to_whole_cart(self):
        with patch.object(self.db, "get_discount_code", return_value={"id": 1}), \
                patch.object(self.db, "get_discount_invalid_reason", return_value=None), \
                patch.object(self.db, "compute_discount_amount", side_effect=lambda row, price: price // 10):
            q = cart.quote(self.db, 5, "X")
        self.assertEqual((q["discount"], q["payable"]), (500, 4500))
        self.assertEqual(sum(l["discount"] for l in q["lines"]), 500)


if __name__ == "__main__":
    unittest.main()
