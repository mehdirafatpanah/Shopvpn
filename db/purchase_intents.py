# -*- coding: utf-8 -*-
"""ردگیری خرید ناتمام برای یادآور. تریگرها همه‌ی مسیرهای ساخت/پرداخت سفارش و سبد را پوشش می‌دهند."""
import time

# سفارشی که قدیمی‌تر از این باشد دیگر یادآوری نمی‌شود (مثلاً وقتی قابلیت تازه روشن شده)
MAX_AGE_SECONDS = 2 * 86400

_TOUCH = """
    INSERT OR IGNORE INTO purchase_intents (user_id, last_activity) VALUES (NEW.user_id, 0);
    UPDATE purchase_intents SET pending=1, last_activity=CAST(strftime('%s','now') AS INTEGER)
     WHERE user_id=NEW.user_id;
"""

SCHEMA = (
    "CREATE TABLE IF NOT EXISTS purchase_intents (user_id INTEGER PRIMARY KEY, last_activity INTEGER NOT NULL, "
    "pending INTEGER NOT NULL DEFAULT 1, sent_at INTEGER NOT NULL DEFAULT 0)",
    "CREATE TRIGGER IF NOT EXISTS intent_order_new AFTER INSERT ON orders "
    f"WHEN NEW.status='pending' AND NEW.cart_parent_id IS NULL BEGIN {_TOUCH} END",
    "CREATE TRIGGER IF NOT EXISTS intent_order_done AFTER UPDATE OF status, receipt_file_id ON orders "
    "WHEN NEW.status IN ('approved','processing','split') "
    "OR (NEW.receipt_file_id IS NOT NULL AND OLD.receipt_file_id IS NULL) "
    "OR (NEW.status='rejected' AND COALESCE(NEW.close_reason,'')!='user_cancel') "
    "BEGIN UPDATE purchase_intents SET pending=0 WHERE user_id=NEW.user_id; END",
    f"CREATE TRIGGER IF NOT EXISTS intent_cart_add AFTER INSERT ON cart_items BEGIN {_TOUCH} END",
    f"CREATE TRIGGER IF NOT EXISTS intent_cart_change AFTER UPDATE ON cart_items BEGIN {_TOUCH} END",
    "CREATE TRIGGER IF NOT EXISTS intent_cart_empty AFTER DELETE ON cart_items "
    "WHEN NOT EXISTS (SELECT 1 FROM cart_items WHERE user_id=OLD.user_id) "
    "AND NOT EXISTS (SELECT 1 FROM orders WHERE user_id=OLD.user_id AND status='pending') "
    "BEGIN UPDATE purchase_intents SET pending=0 WHERE user_id=OLD.user_id; END",
)


class PurchaseIntentMixin:
    def touch_purchase_intent(self, user_id: int):
        with self._get_conn() as conn:
            conn.execute("INSERT OR IGNORE INTO purchase_intents (user_id, last_activity) VALUES (?, 0)", (user_id,))
            conn.execute("UPDATE purchase_intents SET pending=1, last_activity=? WHERE user_id=?",
                         (int(time.time()), user_id))

    def claim_due_purchase_intents(self, delay: int, cooldown: int, limit: int = 30) -> list:
        """کاربرانی که موعد یادآوری‌شان رسیده؛ اتمیک علامت می‌خورند تا پیام تکراری نرود."""
        now = int(time.time())
        with self._get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("UPDATE purchase_intents SET pending=0 WHERE pending=1 AND last_activity<?",
                         (now - delay - MAX_AGE_SECONDS,))
            rows = conn.execute(
                "SELECT i.user_id FROM purchase_intents i LEFT JOIN users u ON u.telegram_id=i.user_id "
                "WHERE i.pending=1 AND i.last_activity<=? AND i.sent_at<=? AND COALESCE(u.is_blocked,0)=0 LIMIT ?",
                (now - delay, now - cooldown, limit)).fetchall()
            users = [r["user_id"] for r in rows]
            conn.executemany("UPDATE purchase_intents SET pending=0, sent_at=? WHERE user_id=?",
                             [(now, uid) for uid in users])
        return users
