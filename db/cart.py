# -*- coding: utf-8 -*-
"""سبد خرید: اقلام سبد و سفارش مادر (product_id=0 سنتینل) که بعد از پرداخت به سفارش هر محصول تقسیم می‌شود."""
from datetime import datetime

CART_MAX_LINES = 50


def _allocate(amount: int, weights: list) -> list:
    """تقسیم متناسب مبلغ صحیح؛ جمع خروجی دقیقاً برابر amount است (تا سقف جمع وزن‌ها)."""
    total = sum(weights)
    amount = max(0, min(int(amount), total))
    out, done, seen = [], 0, 0
    for weight in weights:
        seen += weight
        upto = amount * seen // total if total else 0
        out.append(upto - done)
        done = upto
    return out


class CartMixin:
    def cart_items(self, user_id: int) -> list:
        with self._get_conn() as conn:
            return conn.execute(
                "SELECT product_id, quantity, config_name, users FROM cart_items WHERE user_id=? ORDER BY id", (user_id,)
            ).fetchall()

    def cart_set(self, user_id: int, product_id: int, quantity: int) -> bool:
        """تعداد یک محصول را تنظیم می‌کند (۰ = حذف). False یعنی سبد پر است."""
        quantity = int(quantity)
        with self._get_conn() as conn:
            if quantity <= 0:
                conn.execute("DELETE FROM cart_items WHERE user_id=? AND product_id=?", (user_id, product_id))
                return True
            cur = conn.execute("UPDATE cart_items SET quantity=? WHERE user_id=? AND product_id=?",
                               (quantity, user_id, product_id))
            if cur.rowcount:
                return True
            count = conn.execute("SELECT COUNT(*) c FROM cart_items WHERE user_id=?", (user_id,)).fetchone()["c"]
            if count >= CART_MAX_LINES:
                return False
            conn.execute("INSERT INTO cart_items (user_id, product_id, quantity) VALUES (?, ?, ?)",
                         (user_id, product_id, quantity))
            return True

    def cart_set_option(self, user_id: int, product_id: int, column: str, value):
        if column not in ("config_name", "users"):
            raise ValueError(column)
        with self._get_conn() as conn:
            conn.execute(f"UPDATE cart_items SET {column}=? WHERE user_id=? AND product_id=?",
                         (value, user_id, product_id))

    def free_cart_order(self, order_id: int) -> bool:
        """دریافت رایگان مدیر: مبالغ سفارش مادر صفر می‌شود و کیف پول/کد تخفیف برمی‌گردد."""
        with self._get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            order = conn.execute("SELECT * FROM orders WHERE id=? AND is_cart=1 AND status='pending'",
                                 (order_id,)).fetchone()
            if not order:
                return False
            conn.execute("UPDATE orders SET base_price=0, wallet_used=0, discount_amount=0, discount_code_id=NULL, "
                         "tier_discount_amount=0, final_price=0 WHERE id=?", (order_id,))
            conn.execute("UPDATE order_cart_items SET base_price=0, discount_amount=0, tier_discount=0 "
                         "WHERE order_id=?", (order_id,))
        if order["wallet_used"]:
            self.add_wallet_credit(order["user_id"], order["wallet_used"], "order_refund",
                                   f"بازگشت وجه سفارش #{order_id}")
        if order["discount_code_id"]:
            self.decrement_discount_usage(order["discount_code_id"], order_id=order_id)
        return True

    def cart_clear(self, user_id: int):
        with self._get_conn() as conn:
            conn.execute("DELETE FROM cart_items WHERE user_id=?", (user_id,))

    def create_cart_order(self, user_id: int, lines: list, wallet_used: int = 0,
                          discount_code_id: int = None) -> int:
        base = sum(l["total"] for l in lines)
        discount = sum(l["discount"] for l in lines)
        order_id = self.create_order(
            user_id, 0, base_price=base, wallet_used=wallet_used, discount_code_id=discount_code_id,
            discount_amount=discount, tier_discount_amount=sum(l["tier_discount"] for l in lines),
        )
        with self._get_conn() as conn:
            conn.execute("UPDATE orders SET is_cart=1 WHERE id=?", (order_id,))
            conn.executemany(
                "INSERT INTO order_cart_items (order_id, product_id, quantity, base_price, tier_discount, "
                "discount_amount, user_limit, config_name) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [(order_id, l["product_id"], l["quantity"], l["total"], l["tier_discount"], l["discount"],
                  l["user_limit"], l.get("config_name")) for l in lines],
            )
        return order_id

    def order_cart_lines(self, order_id: int) -> list:
        with self._get_conn() as conn:
            return conn.execute(
                "SELECT i.*, p.name FROM order_cart_items i LEFT JOIN products p ON p.id=i.product_id "
                "WHERE i.order_id=? ORDER BY i.id", (order_id,)
            ).fetchall()

    def split_cart_order(self, order_id: int) -> list:
        """سفارش مادرِ claim‌شده را اتمیک به سفارش‌های pending هر محصول تقسیم می‌کند و سبد را خالی می‌کند."""
        now = datetime.utcnow().isoformat()
        with self._get_conn() as conn:
            cur = conn.execute(
                "UPDATE orders SET status='split', updated_at=? WHERE id=? AND is_cart=1 AND status='processing'",
                (now, order_id))
            if not cur.rowcount:
                return []
            self._mark_receipt_decision(conn, "order", order_id, "approved")
            parent = conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
            items = conn.execute("SELECT * FROM order_cart_items WHERE order_id=? ORDER BY id",
                                 (order_id,)).fetchall()
            payable = [i["base_price"] - i["discount_amount"] for i in items]
            wallet = _allocate(parent["wallet_used"], payable)
            children = []
            for item, pay, used in zip(items, payable, wallet):
                child = conn.execute(
                    "INSERT INTO orders (user_id, product_id, status, base_price, wallet_used, discount_amount, "
                    "final_price, quantity, tier_discount_amount, user_limit, cart_parent_id, receipt_file_id, config_name) "
                    "VALUES (?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (parent["user_id"], item["product_id"], item["base_price"], used, item["discount_amount"],
                     pay - used, item["quantity"], item["tier_discount"], item["user_limit"], order_id,
                     parent["receipt_file_id"], item["config_name"]),
                )
                children.append(child.lastrowid)
                conn.execute("DELETE FROM cart_items WHERE user_id=? AND product_id=?",
                             (parent["user_id"], item["product_id"]))
            self._move_gift_to_child(conn, order_id, items, children)
            return children

    def _move_gift_to_child(self, conn, order_id: int, items: list, children: list):
        """کارت هدیه‌ی ثبت‌شده روی سبد به اولین قلم تک‌عددی منتقل می‌شود."""
        target = next((child for item, child in zip(items, children) if item["quantity"] == 1), None)
        if target and conn.execute("SELECT 1 FROM sqlite_master WHERE name='gift_orders'").fetchone():
            conn.execute("UPDATE gift_orders SET order_id=? WHERE order_id=?", (target, order_id))
