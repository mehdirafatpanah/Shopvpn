# -*- coding: utf-8 -*-
#‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
from typing import Optional
from .constants import *  # noqa: F403
from .constants import _wallet_tag
#‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍

class OrdersMixin:
    def _charge_wallet_atomic(self, conn, user_tg_id: int, amount: int) -> bool:
        if amount <= 0:
            return True
        with _wallet_tag(conn, user_tg_id, "membership_fee", "هزینه‌ی عضویت نمایندگی"):
            cur = conn.execute(
                "UPDATE users SET referral_credit=referral_credit-? WHERE telegram_id=? AND referral_credit>=?",
                (int(amount), user_tg_id, int(amount)),
            )
        return cur.rowcount == 1


    def transfer_wallet(self, sender_id: int, receiver_id: int, amount: int) -> bool:
        amount=int(amount)
        if amount<=0 or sender_id==receiver_id:
            return False
        with self._get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            sender=conn.execute("SELECT referral_credit FROM users WHERE telegram_id=?", (sender_id,)).fetchone()
            receiver=conn.execute("SELECT telegram_id FROM users WHERE telegram_id=?", (receiver_id,)).fetchone()
            if not sender or not receiver or int(sender["referral_credit"] or 0)<amount:
                return False
            with _wallet_tag(conn, sender_id, "transfer_out", f"انتقال به کاربر {receiver_id}"):
                conn.execute("UPDATE users SET referral_credit=referral_credit-? WHERE telegram_id=?", (amount,sender_id))
            with _wallet_tag(conn, receiver_id, "transfer_in", f"دریافت از کاربر {sender_id}"):
                conn.execute("UPDATE users SET referral_credit=referral_credit+? WHERE telegram_id=?", (amount,receiver_id))
            conn.execute("INSERT INTO wallet_transfers(sender_id,receiver_id,amount) VALUES(?,?,?)", (sender_id,receiver_id,amount))
            return True


    def get_menu_order(self) -> list:
        """ترتیب کلیدهای دکمه‌های منوی اصلی را برمی‌گرداند. کلیدهای جدیدی که در
        تنظیمات ذخیره‌شده نیستند (مثلاً بعد از آپدیت پروژه) به انتهای لیست اضافه می‌شوند
        تا هیچ دکمه‌ای گم نشود."""
        import json
        raw = self.get_setting("menu_order", "")
        custom_keys = [f"custom_menu:{b['id']}" for b in self.cm_list()]
        valid = set(DEFAULT_MENU_ORDER) | set(custom_keys)
        order = []
        if raw:
            try:
                order = [k for k in json.loads(raw) if k in valid]
            except (ValueError, TypeError):
                order = []
        if not order:
            order = list(DEFAULT_MENU_ORDER)
        for k in DEFAULT_MENU_ORDER + custom_keys:
            if k not in order:
                order.append(k)
        return order


    def set_menu_order(self, order: list):
        import json
        clean = [k for k in order if k in DEFAULT_MENU_ORDER or str(k).startswith("custom_menu:")]
        for k in DEFAULT_MENU_ORDER:
            if k not in clean:
                clean.append(k)
        self.set_setting("menu_order", json.dumps(clean, ensure_ascii=False))


    def get_custom_order(self, group: str, valid_keys: list) -> list:
        import json
        raw = self.get_setting(f"btncustom_order__{group}", "")
        order = []
        if raw:
            try:
                order = [k for k in json.loads(raw) if k in valid_keys]
            except (ValueError, TypeError):
                order = []
        for k in valid_keys:
            if k not in order:
                order.append(k)
        return order


    def set_custom_order(self, group: str, order: list, valid_keys: list):
        import json
        clean = [k for k in order if k in valid_keys]
        for k in valid_keys:
            if k not in clean:
                clean.append(k)
        self.set_setting(f"btncustom_order__{group}", json.dumps(clean, ensure_ascii=False))

    def get_group_row_breaks(self, group: str):
        import json
        raw = self.get_setting(f"btncustom_breaks__{group}", "")
        if not raw:
            return None
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            return None
        if not isinstance(data, list):
            return None
        return [k for k in data if isinstance(k, str)]

    def set_group_row_breaks(self, group: str, keys: list, valid_keys: list):
        import json
        clean = [k for k in keys if k in valid_keys]
        self.set_setting(f"btncustom_breaks__{group}", json.dumps(clean, ensure_ascii=False))

    def get_admin_item_cat_overrides(self) -> dict:
        import json
        raw = self.get_setting("btncustom_admin_item_cat", "")
        if not raw:
            return {}
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            return {}
        if not isinstance(data, dict):
            return {}
        return {str(k): str(v) for k, v in data.items()}

    def set_admin_item_cat_overrides(self, mapping: dict):
        import json
        self.set_setting("btncustom_admin_item_cat", json.dumps(mapping, ensure_ascii=False))

    # -----------------------------------------------------------------------
    # بنرهای کاروسل بالای صفحه‌ی خانه‌ی مینی‌اپ
    # -----------------------------------------------------------------------


    def get_user_full_stats(self, tg_id: int) -> dict:
        """جزئیات کامل آمار یک کاربر برای گزارش ادمین: کیف‌پول، سفارش‌ها،
        سرویس‌های فعال، رفرال و وضعیت نمایندگی."""
        now = datetime.utcnow().isoformat()
        with self._get_conn() as conn:
            user = conn.execute("SELECT * FROM users WHERE telegram_id=?", (tg_id,)).fetchone()
            if not user:
                return None
            orders = conn.execute(
                "SELECT o.status, COALESCE(o.final_price, p.price) AS price "
                "FROM orders o JOIN products p ON o.product_id=p.id WHERE o.user_id=?",
                (tg_id,),
            ).fetchall()
            approved = [o for o in orders if o["status"] == "approved"]
            pending_c = conn.execute(
                "SELECT COUNT(*) FROM orders o WHERE o.user_id=? AND " + self._AWAITING_REVIEW_SQL,
                (tg_id,),
            ).fetchone()[0]
            rejected_c = sum(1 for o in orders if o["status"] == "rejected")
            total_spent = sum(o["price"] or 0 for o in approved)
            total_topup = conn.execute(
                "SELECT COALESCE(SUM(amount),0) s FROM wallet_topups WHERE user_id=? AND status='approved'",
                (tg_id,),
            ).fetchone()["s"]
            active_services = conn.execute(
                "SELECT (SELECT COUNT(*) FROM configs c WHERE c.assigned_user_id=? AND c.is_used=1 "
                "AND (c.expires_at IS NULL OR c.expires_at > ?)) + "
                "(SELECT COUNT(*) FROM custom_configs cc WHERE cc.user_id=? AND cc.status='active' "
                "AND cc.source != 'test') AS c",
                (tg_id, now, tg_id),
            ).fetchone()["c"]
        referral = self.get_referral_stats(tg_id)
        return {
            "user": user,
            "status": self.get_user_status(tg_id),
            "approved_orders": len(approved),
            "pending_orders": pending_c,
            "rejected_orders": rejected_c,
            "total_spent": total_spent,
            "total_topup": total_topup,
            "active_services": active_services,
            "active_configs": active_services,
            "referral_count": referral["count"],
            "is_reseller": self.is_reseller(tg_id),
            "agent_tier": self.get_agent_tier(tg_id),
        }


    def create_order(
        self,
        user_tg_id: int,
        product_id: int,
        base_price: int,
        wallet_used: int = 0,
        discount_code_id: int = None,
        discount_amount: int = 0,
        quantity: int = 1,
        config_name: str = None,
        tier_discount_amount: int = 0,
        user_limit: int = None,
    ) -> int:
        final_price = max(base_price - wallet_used - discount_amount, 0)
        with self._get_conn() as conn:
            cur = conn.execute(
                "INSERT INTO orders (user_id, product_id, status, base_price, wallet_used, "
                "discount_code_id, discount_amount, final_price, quantity, config_name, tier_discount_amount, "
                "user_limit) VALUES (?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (user_tg_id, product_id, base_price, wallet_used, discount_code_id, discount_amount, final_price,
                 quantity, config_name, tier_discount_amount, user_limit),
            )
            order_id = cur.lastrowid
            if discount_code_id:
                conn.execute(
                    "UPDATE discount_redemptions SET order_id=? WHERE id=("
                    "SELECT MAX(id) FROM discount_redemptions WHERE code_id=? AND user_id=? AND order_id IS NULL)",
                    (order_id, discount_code_id, user_tg_id),
                )
            return order_id


    def create_renewal_order(
        self,
        user_tg_id: int,
        target_kind: str,
        target_id: int,
        mode: str,
        add_volume_gb: int,
        add_days: int,
        base_price: int,
        wallet_used: int = 0,
        user_limit: int = None,
        discount_code_id: int = None,
        discount_amount: int = 0,
        carry_volume: int = None,
        carry_time: int = None,
        tier_discount_amount: int = 0,
    ) -> int:
        """سفارش «تمدید سرویس» از حساب کاربری - مثل is_custom_config از همان جدول
        orders با product_id=0 سنتینل استفاده می‌کند تا همه‌ی روش‌های پرداخت
        (کارت/کیف‌پول/کریپتو/آبان‌گیت‌وی/درگاه سفارشی) بدون تغییر کار کنند.
        discount_code_id/discount_amount (قابلیت ۵۱) فقط برای «تمدید کامل» پر
        می‌شوند؛ رفتارشان مثل create_order است (کسر از final_price + ثبت
        استفاده‌ی کد تخفیف روی همین سفارش)."""
        final_price = max(base_price - wallet_used - discount_amount, 0)
        with self._get_conn() as conn:
            cur = conn.execute(
                "INSERT INTO orders (user_id, product_id, status, base_price, wallet_used, final_price, "
                "quantity, is_renewal, renewal_target_kind, renewal_target_id, renewal_mode, "
                "renewal_add_volume_gb, renewal_add_days, renewal_user_limit, discount_code_id, discount_amount, "
                "renewal_carry_volume, renewal_carry_time, tier_discount_amount) "
                "VALUES (?, 0, 'pending', ?, ?, ?, 1, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (user_tg_id, base_price, wallet_used, final_price, target_kind, target_id, mode, add_volume_gb, add_days,
                 user_limit, discount_code_id, discount_amount, carry_volume, carry_time, tier_discount_amount),
            )
            order_id = cur.lastrowid
            if discount_code_id:
                conn.execute(
                    "UPDATE discount_redemptions SET order_id=? WHERE id=("
                    "SELECT MAX(id) FROM discount_redemptions WHERE code_id=? AND user_id=? AND order_id IS NULL)",
                    (order_id, discount_code_id, user_tg_id),
                )
            return order_id



    def list_node_subscription_renewals(self, subscription_id: int, user_id: int, limit: int = 10):
        """Recent renewal orders for a node subscription, scoped to its owner."""
        with self._get_conn() as conn:
            rows = conn.execute(
                "SELECT id,status,created_at,updated_at,base_price,wallet_used,final_price,renewal_mode, "
                "renewal_add_volume_gb,renewal_add_days FROM orders "
                "WHERE is_renewal=1 AND renewal_target_kind='node' AND renewal_target_id=? AND user_id=? "
                "ORDER BY id DESC LIMIT ?",
                (int(subscription_id), int(user_id), max(1, min(int(limit or 10), 50))),
            ).fetchall()
            return [dict(row) for row in rows]

    def approve_renewal_order(self, order_id: int) -> bool:
        """تایید اتمیک تمدید و پرداخت یک‌باره‌ی کش‌بک؛ فقط از مبلغ پرداخت‌شده‌ی
        غیرکیف‌پول محاسبه می‌شود تا کش‌بک باعث چرخه‌ی کیف‌پول نشود."""
        now = datetime.utcnow().isoformat()
        percent = max(0, min(int(self.get_setting("renewal_cashback_percent", "0") or 0), 100))
        renewal_points = self.get_score_points("renewal")
        coin_days = self.get_coin_settings()["expiry_days"]
        with self._get_conn() as conn:
            row = conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
            if not row or not row["is_renewal"]:
                return False
            cur = conn.execute(
                "UPDATE orders SET status='approved', updated_at=? WHERE id=? AND status IN ('pending','processing')",
                (now, order_id),
            )
            if cur.rowcount == 0:
                return False
            eligible = max(int(row["final_price"] or 0), 0)
            amount = (eligible * percent) // 100
            if amount > 0:
                cur2 = conn.execute(
                    "UPDATE orders SET cashback_paid=1, cashback_amount=?, cashback_type='renewal' "
                    "WHERE id=? AND cashback_paid=0", (amount, order_id)
                )
                if cur2.rowcount:
                    with _wallet_tag(conn, row["user_id"], "cashback", f"کش‌بک تمدید (سفارش #{order_id})"):
                        conn.execute(
                            "UPDATE users SET referral_credit=MAX(referral_credit + ?, MIN(referral_credit,0)) WHERE telegram_id=?",
                            (amount, row["user_id"]),
                        )
            self._grant_coins(conn, row["user_id"], renewal_points, coin_days)
            buyer_id = row["user_id"]
            commission_base = int(row["base_price"] or row["final_price"] or 0)
        try:
            self._apply_inline_reseller_commission(buyer_id, commission_base)
        except Exception:
            import logging
            logging.getLogger("orders").exception("پرداخت کارمزد نماینده روی تمدید سفارش #%s ناموفق بود.", order_id)
        return True


    def get_order_cashback(self, order_id: int):
        with self._get_conn() as conn:
            row = conn.execute(
                "SELECT cashback_paid, cashback_amount, cashback_type FROM orders WHERE id=?",
                (order_id,),
            ).fetchone()
        return dict(row) if row else {"cashback_paid": 0, "cashback_amount": 0, "cashback_type": None}


    def set_order_receipt(self, order_id: int, file_id: str, receipt_type: str = "photo"):
        with self._get_conn() as conn:
            conn.execute(
                "UPDATE orders SET receipt_file_id=?, receipt_type=? WHERE id=?",
                (file_id, receipt_type, order_id),
            )


    def set_order_receipt_ai_note(self, order_id: int, note: Optional[str]):
        """قابلیت تشخیص رسید جعلی: نتیجه‌ی بررسی هوش مصنوعی (یا دلیل عدم بررسی)
        روی سفارش ذخیره می‌شود تا هم در پیام ادمین دیده شود و هم برای رسیدگی
        بعدی در دیتابیس بماند. note=None یعنی چیزی مشکوک/غیرعادی نبوده."""
        with self._get_conn() as conn:
            conn.execute(
                "UPDATE orders SET receipt_ai_note=? WHERE id=?",
                (note, order_id),
            )


    def set_order_admin_message(self, order_id: int, admin_chat_id: int, admin_message_id: int):
        with self._get_conn() as conn:
            conn.execute(
                "UPDATE orders SET admin_chat_id=?, admin_message_id=? WHERE id=?",
                (admin_chat_id, admin_message_id, order_id),
            )


    def get_order(self, order_id: int):
        with self._get_conn() as conn:
            return conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()


    def get_order_survey_by_order(self, order_id: int):
        with self._get_conn() as conn:
            return conn.execute("SELECT * FROM order_surveys WHERE order_id=?", (order_id,)).fetchone()


    def create_order_survey(self, order_id: int, sent_by: int = None) -> dict:
        """نظرسنجی سفارش را می‌سازد (یا اگر بی‌پاسخ مانده دوباره فعال می‌کند). خروجی: {ok, survey_id, reason}."""
        with self._get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            order = conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
            if not order:
                return {"ok": False, "reason": "not_found"}
            if order["status"] != "approved":
                return {"ok": False, "reason": "not_approved"}
            existing = conn.execute("SELECT * FROM order_surveys WHERE order_id=?", (order_id,)).fetchone()
            if existing:
                if existing["rating"] is not None:
                    return {"ok": False, "reason": "answered"}
                conn.execute(
                    "UPDATE order_surveys SET sent_by=?, sent_at=CURRENT_TIMESTAMP WHERE id=?", (sent_by, existing["id"])
                )
                return {"ok": True, "survey_id": existing["id"], "user_id": existing["user_id"]}
            cur = conn.execute(
                "INSERT INTO order_surveys (order_id, user_id, panel_server_id, sent_by) VALUES (?, ?, ?, ?)",
                (order_id, order["user_id"], self._order_panel_server_id(conn, order), sent_by),
            )
            return {"ok": True, "survey_id": cur.lastrowid, "user_id": order["user_id"]}


    def record_survey_rating(self, survey_id: int, user_id: int, rating: int) -> str:
        """امتیاز ۱ تا ۵ را فقط یک بار و فقط از خودِ خریدار ثبت می‌کند: ok | already | not_found | invalid."""
        if not 1 <= int(rating) <= 5:
            return "invalid"
        with self._get_conn() as conn:
            cur = conn.execute(
                "UPDATE order_surveys SET rating=?, answered_at=CURRENT_TIMESTAMP "
                "WHERE id=? AND user_id=? AND rating IS NULL",
                (int(rating), survey_id, user_id),
            )
            if cur.rowcount:
                return "ok"
            row = conn.execute("SELECT rating FROM order_surveys WHERE id=? AND user_id=?", (survey_id, user_id)).fetchone()
            return "already" if row else "not_found"


    def get_survey_summary(self) -> list:
        """میانگین امتیاز به تفکیک پنل؛ ضعیف‌ترین پنل‌ها اول می‌آیند."""
        with self._get_conn() as conn:
            rows = conn.execute(
                "SELECT s.panel_server_id AS panel_id, COALESCE(p.name, 'بانک کانفیگ / نامشخص') AS panel_name, "
                "COUNT(*) AS sent, COUNT(s.rating) AS answered, AVG(s.rating) AS avg_rating "
                "FROM order_surveys s LEFT JOIN panel_servers p ON p.id = s.panel_server_id "
                "GROUP BY s.panel_server_id ORDER BY avg_rating IS NULL, avg_rating ASC, sent DESC"
            ).fetchall()
        return [
            {"panel_id": r["panel_id"], "panel_name": r["panel_name"], "sent": r["sent"], "answered": r["answered"],
             "avg_rating": round(r["avg_rating"], 2) if r["avg_rating"] is not None else None}
            for r in rows
        ]


    def claim_order(self, order_id: int) -> bool:
        """قبل از اجرای عملیات جانبی (تمدید روی پنل، ساخت کانفیگ) صدا زده می‌شود تا از
        اجرای همزمان دو تایید برای یک سفارش (مثلاً کال‌بک تکراری درگاه) جلوگیری شود.
        اگر سفارش pending باشد آن را processing می‌کند و True برمی‌گرداند، وگرنه False."""
        with self._get_conn() as conn:
            cur = conn.execute(
                "UPDATE orders SET status='processing', updated_at=? WHERE id=? AND status='pending'",
                (datetime.utcnow().isoformat(), order_id),
            )
            return cur.rowcount > 0


    def release_order_claim(self, order_id: int):
        """در صورت شکست عملیات جانبی بعد از claim_order، سفارش را به pending برمی‌گرداند
        تا قابل تلاش مجدد (توسط ادمین یا وب‌هوک بعدی) باشد."""
        with self._get_conn() as conn:
            conn.execute(
                "UPDATE orders SET status='pending', updated_at=? WHERE id=? AND status='processing'",
                (datetime.utcnow().isoformat(), order_id),
            )


    def approve_order(self, order_id: int, config_ids) -> bool:
        """config_ids می‌تواند یک id تکی یا لیستی از id ها باشد (برای سفارش با تعداد بیشتر از ۱).
        config_id ستون سفارش برای سازگاری با کدهای قدیمی، همیشه اولین کانفیگ را نگه می‌دارد؛
        برای گرفتن همه‌ی کانفیگ‌های یک سفارش از get_order_configs استفاده کن.
        فقط اگر سفارش pending یا processing (بعد از claim_order) باشد اعمال می‌شود."""
        if isinstance(config_ids, int):
            config_ids = [config_ids]
        purchase_points = self.get_score_points("purchase")
        coin_days = self.get_coin_settings()["expiry_days"]
        with self._get_conn() as conn:
            cur = conn.execute(
                "UPDATE orders SET status='approved', config_id=?, updated_at=? WHERE id=? AND status IN ('pending','processing')",
                (config_ids[0], datetime.utcnow().isoformat(), order_id),
            )
            if cur.rowcount == 0:
                return False
            self._mark_receipt_decision(conn, "order", order_id, "approved")
            conn.executemany(
                "UPDATE configs SET order_id=? WHERE id=?",
                [(order_id, cid) for cid in config_ids],
            )
            self._award_order_score(conn, order_id, purchase_points, coin_days)
            buyer_id = conn.execute("SELECT user_id FROM orders WHERE id=?", (order_id,)).fetchone()["user_id"]
        if len(config_ids) == 1:
            try:
                self.gift_attach_order(order_id, config_ids[0], buyer_id, kind="stock")
            except Exception:
                import logging
                logging.getLogger("orders").exception("gift attach failed for order %s", order_id)
        return True


    def approve_order_auto(self, order_id: int) -> bool:
        """تایید سفارش محصولات is_auto_provision که کانفیگشان لحظه‌ی خرید و بدون
        استفاده از بانک کانفیگ ساخته می‌شود (بدون config_id).
        فقط اگر سفارش pending یا processing (بعد از claim_order) باشد اعمال می‌شود."""
        purchase_points = self.get_score_points("purchase")
        coin_days = self.get_coin_settings()["expiry_days"]
        with self._get_conn() as conn:
            cur = conn.execute(
                "UPDATE orders SET status='approved', updated_at=? WHERE id=? AND status IN ('pending','processing')",
                (datetime.utcnow().isoformat(), order_id),
            )
            if cur.rowcount:
                self._mark_receipt_decision(conn, "order", order_id, "approved")
                self._award_order_score(conn, order_id, purchase_points, coin_days)
            return cur.rowcount > 0


    def create_admin_grant_order(self, user_tg_id: int, product_id: int, quantity: int = 1) -> int:
        """سفارش رایگان «اختصاص محصول توسط ادمین»؛ از ابتدا processing است تا در لیست سفارش‌های در انتظار نیاید."""
        with self._get_conn() as conn:
            cur = conn.execute(
                "INSERT INTO orders (user_id, product_id, status, base_price, wallet_used, discount_amount, "
                "final_price, quantity, updated_at) VALUES (?, ?, 'processing', 0, 0, 0, 0, ?, ?)",
                (user_tg_id, product_id, quantity, datetime.utcnow().isoformat()),
            )
            return cur.lastrowid


    def finish_admin_grant_order(self, order_id: int, config_ids=None) -> bool:
        """تایید سفارش اختصاصی ادمین بدون امتیاز خرید؛ config_ids فقط برای محصولات بانک کانفیگ است."""
        if isinstance(config_ids, int):
            config_ids = [config_ids]
        with self._get_conn() as conn:
            cur = conn.execute(
                "UPDATE orders SET status='approved', config_id=?, updated_at=? WHERE id=? AND status='processing'",
                (config_ids[0] if config_ids else None, datetime.utcnow().isoformat(), order_id),
            )
            if cur.rowcount == 0:
                return False
            if config_ids:
                conn.executemany("UPDATE configs SET order_id=? WHERE id=?", [(order_id, cid) for cid in config_ids])
            return True


    def discard_admin_grant_order(self, order_id: int) -> None:
        """حذف سفارش اختصاصی ناموفق (هنوز processing) تا در تاریخچه‌ی کاربر اثری از آن نماند."""
        with self._get_conn() as conn:
            conn.execute("DELETE FROM orders WHERE id=? AND status='processing' AND final_price=0", (order_id,))


    def get_user_approved_product_ids(self, user_tg_id: int) -> set:
        with self._get_conn() as conn:
            rows = conn.execute(
                "SELECT DISTINCT product_id FROM orders WHERE user_id=? AND status='approved'", (user_tg_id,)
            ).fetchall()
        return {int(r["product_id"]) for r in rows}


    def fake_receipt_order(self, order_id: int):
        """رسید جعلی: سفارش pending را رد می‌کند، کانفیگ‌های متصل به همان سفارش را
        حذف می‌کند و کاربر را بلاک می‌کند. فقط همان سفارش هدف قرار می‌گیرد؛ سایر
        سرویس‌ها/کانفیگ‌های کاربر دست‌نخورده می‌مانند. در صورت رد سفارش، سهم کیف‌پول
        و مصرف کد تخفیف نیز مانند رد عادی سفارش برگشت داده می‌شود."""
        if not self.reject_order(order_id, "fake"):
            return None
        with self._get_conn() as conn:
            order = conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
            if not order:
                return None
            cur = conn.execute("DELETE FROM configs WHERE order_id=?", (order_id,))
            deleted_configs = cur.rowcount
            conn.execute("UPDATE users SET is_blocked=1 WHERE telegram_id=?", (order["user_id"],))
            return {
                "order_id": order_id,
                "user_id": order["user_id"],
                "deleted_configs": deleted_configs,
            }


    def reject_order(self, order_id: int, reason: str = "") -> bool:
        """فقط سفارش pending را رد می‌کند (نه processing/approved)، تا با یک تایید
        هم‌زمان (claim_order) تداخل نکند. در صورت رد شدن، مبلغ کیف پول را برمی‌گرداند."""
        with self._get_conn() as conn:
            cur = conn.execute(
                "UPDATE orders SET status='rejected', close_reason=?, updated_at=? WHERE id=? AND status='pending'",
                (reason or "", datetime.utcnow().isoformat(), order_id),
            )
            if cur.rowcount == 0:
                return False
            if reason != "user_cancel":
                self._mark_receipt_decision(conn, "order", order_id, "rejected")
        order = self.get_order(order_id)
        if order:
            refund = order["wallet_used"] or 0
            if order["cart_parent_id"]:
                # سفارش تقسیم‌شده از سبد یعنی پول دریافت شده؛ سهم درگاه هم به کیف پول برمی‌گردد
                refund += order["final_price"] or 0
            if refund:
                self.add_wallet_credit(order["user_id"], refund, "order_refund", f"بازگشت وجه سفارش #{order_id}")
            if order["discount_code_id"]:
                self.decrement_discount_usage(order["discount_code_id"], order_id=order_id)
        return True


    def expire_stale_discount_orders(self, timeout_minutes: int) -> list:
        """قابلیت ۸۶: تا قبل از این، کد تخفیف همان لحظه‌ی ثبت سفارش (قبل از هر
        پرداختی) رزرو/مصرف می‌شد؛ اگر کاربر روش کارت‌به‌کارت را انتخاب می‌کرد و
        بعد از دیدن شماره کارت هیچ‌وقت رسیدی نمی‌فرستاد، سفارش برای همیشه
        pending می‌ماند (هیچ‌کس - نه ادمین، نه سیستم - آن را رد نمی‌کرد) و کد
        تخفیف تا ابد گیر می‌کرد. این تابع، سفارش‌های pendingِ رهاشده‌ای که کد
        تخفیف دارند و بعد از گذشت timeout_minutes از ثبتشان هنوز نه رسیدی
        فرستاده شده نه فاکتور هیچ درگاه آنی/خودکاری برایشان باز است را
        'expired' می‌کند: مبلغ کیف‌پولِ کسرشده (اگر بود) برمی‌گردد و مصرف کد
        تخفیف آزاد می‌شود. سفارش‌هایی که final_price<=0 بوده‌اند (پرداخت کامل
        از کیف‌پول/کد) از قبل هنگام ثبت خودکار 'approved' شده‌اند، پس اصلاً
        pending نمی‌مانند و اینجا هم دیده نمی‌شوند. شناسه‌ی سفارش‌های
        expired‌شده را برمی‌گرداند (برای اطلاع‌رسانی به کاربر توسط صدازننده)."""
        cutoff = (datetime.utcnow() - timedelta(minutes=max(timeout_minutes, 1))).isoformat()
        with self._get_conn() as conn:
            rows = conn.execute(
                "SELECT o.id FROM orders o "
                "WHERE o.status='pending' AND o.discount_code_id IS NOT NULL "
                "AND o.receipt_file_id IS NULL AND o.created_at<=? "
                "AND NOT EXISTS (SELECT 1 FROM crypto_invoices ci WHERE ci.kind='order' AND ci.ref_id=o.id) "
                "AND NOT EXISTS (SELECT 1 FROM abangateway_invoices gi WHERE gi.kind='order' AND gi.ref_id=o.id AND gi.status IN ('new','pending')) "
                "AND NOT EXISTS (SELECT 1 FROM blupal_invoices gi WHERE gi.kind='order' AND gi.ref_id=o.id AND gi.status IN ('new','pending')) "
                "AND NOT EXISTS (SELECT 1 FROM noapay_invoices gi WHERE gi.kind='order' AND gi.ref_id=o.id AND gi.status IN ('new','pending')) "
                "AND NOT EXISTS (SELECT 1 FROM extra_gateway_invoices gi WHERE gi.kind='order' AND gi.ref_id=o.id AND gi.status IN ('new','pending')) "
                "AND NOT EXISTS (SELECT 1 FROM custom_gateway_invoices gi WHERE gi.kind='order' AND gi.ref_id=o.id AND gi.status IN ('new','pending')) "
                "AND NOT EXISTS (SELECT 1 FROM card_to_card_invoices gi WHERE gi.kind='order' AND gi.ref_id=o.id AND gi.status='pending')",
                (cutoff,),
            ).fetchall()
            order_ids = [r["id"] for r in rows]
            if order_ids:
                now = datetime.utcnow().isoformat()
                conn.executemany(
                    "UPDATE orders SET status='expired', updated_at=? WHERE id=? AND status='pending'",
                    [(now, oid) for oid in order_ids],
                )
        for order_id in order_ids:
            order = self.get_order(order_id)
            if not order:
                continue
            if order["wallet_used"]:
                self.add_wallet_credit(
                    order["user_id"], order["wallet_used"], "order_refund",
                    f"بازگشت وجه سفارش منقضی‌شده #{order_id}",
                )
            if order["discount_code_id"]:
                self.decrement_discount_usage(order["discount_code_id"], order_id=order_id)
        return order_ids


    def search_orders(self, status: str = "pending", query: str = "", product_id: int | None = None, date_from: str = "", date_to: str = "", limit: int = 500):
        """فیلتر سفارشات پنل مدیریت بر اساس وضعیت، کاربر/شناسه سفارش، محصول و بازه تاریخ."""
        where = ["o.status=?"]
        params = [status]
        if status == "pending":
            where.append("(" + self._AWAITING_REVIEW_SQL + ")")
        if query:
            q = str(query).strip()
            if q.isdigit():
                where.append("(o.id=? OR o.user_id=? OR u.username LIKE ? OR u.first_name LIKE ?)")
                params.extend([int(q), int(q), f"%{q}%", f"%{q}%"])
            else:
                where.append("(u.username LIKE ? OR u.first_name LIKE ? OR CAST(o.user_id AS TEXT) LIKE ?)")
                params.extend([f"%{q}%", f"%{q}%", f"%{q}%"])
        if product_id is not None:
            where.append("o.product_id=?")
            params.append(product_id)
        if date_from:
            where.append("o.created_at>=?")
            params.append(date_from.strip() + " 00:00:00")
        if date_to:
            where.append("o.created_at<=?")
            params.append(date_to.strip() + " 23:59:59")
        sql = ("SELECT o.* FROM orders o LEFT JOIN users u ON u.telegram_id=o.user_id "
               "WHERE " + " AND ".join(where) + " ORDER BY o.id DESC LIMIT ?")
        params.append(max(1, min(int(limit), 1000)))
        with self._get_conn() as conn:
            return conn.execute(sql, tuple(params)).fetchall()


    def get_orders_by_status(self, status: str, limit: int = 200):
        with self._get_conn() as conn:
            return conn.execute(
                "SELECT * FROM orders WHERE status=? ORDER BY id DESC LIMIT ?", (status, limit)
            ).fetchall()


    def get_pending_orders(self):
        """سفارش‌های نیازمند بررسی دستی؛ سفارش‌هایی که برایشان فاکتور کریپتو ساخته شده‌اند
        اینجا نمی‌آیند، و همین‌طور سفارش‌هایی که یک درگاه «تایید آنی» (آبان‌گیت‌وی/بلوپال/
        نوپی/درگاه سفارشی/کارت‌به‌کارت خودکار) برایشان فاکتور ساخته ولی هنوز new/pending
        است - چون این‌ها منتظر تاییدِ خودکار (وب‌هوک/پیامک) هستند، نه بررسی ادمین؛ همین که
        فاکتور به حالت گیرافتاده/ناموفق (هر چیزی جز new/pending) برسد دوباره اینجا دیده
        می‌شوند تا ادمین متوجه‌ی معطل‌ماندنشان بشود."""
        with self._get_conn() as conn:
            return conn.execute(
                "SELECT o.* FROM orders o "
                "WHERE o.status='pending' "
                "AND NOT EXISTS (SELECT 1 FROM crypto_invoices ci WHERE ci.kind='order' AND ci.ref_id=o.id) "
                "AND NOT EXISTS (SELECT 1 FROM abangateway_invoices gi WHERE gi.kind='order' AND gi.ref_id=o.id AND gi.status IN ('new','pending')) "
                "AND NOT EXISTS (SELECT 1 FROM blupal_invoices gi WHERE gi.kind='order' AND gi.ref_id=o.id AND gi.status IN ('new','pending')) "
                "AND NOT EXISTS (SELECT 1 FROM noapay_invoices gi WHERE gi.kind='order' AND gi.ref_id=o.id AND gi.status IN ('new','pending')) "
                "AND NOT EXISTS (SELECT 1 FROM extra_gateway_invoices gi WHERE gi.kind='order' AND gi.ref_id=o.id AND gi.status IN ('new','pending')) "
                "AND NOT EXISTS (SELECT 1 FROM custom_gateway_invoices gi WHERE gi.kind='order' AND gi.ref_id=o.id AND gi.status IN ('new','pending')) "
                "AND NOT EXISTS (SELECT 1 FROM card_to_card_invoices gi WHERE gi.kind='order' AND gi.ref_id=o.id AND gi.status='pending') "
                "ORDER BY o.id"
            ).fetchall()


    # سفارشی «در انتظار بررسی ادمین» است که کاربر خرید را تا انتها پیش برده و رسیدش را فرستاده باشد.
    # سفارش pending بدون رسید یعنی کاربر هنوز وسط خرید است (روش پرداخت را انتخاب نکرده، منتظر درگاه است،
    # یا بخشی از مبلغ را با کیف پول پرداخته و باقی را هنوز نپرداخته) و نباید برای ادمین تایید/رد بیاید.
    # وجود رسید یعنی کاربر ادعای پرداخت دستی دارد؛ فاکتور درگاه/کریپتویی که قبلش ساخته و رها
    # کرده نباید سفارش را از صف ادمین پنهان کند (تایید هم‌زمان را claim_order کنترل می‌کند).
    # همه‌ی فهرست‌ها و شمارنده‌های «در انتظار تایید» باید فقط از همین شرط استفاده کنند.
    _AWAITING_REVIEW_SQL = (
        "o.status='pending' AND o.receipt_file_id IS NOT NULL AND o.receipt_file_id != '' "
        "AND COALESCE(o.final_price, 1) > 0"
    )

    def count_orders_awaiting_review(self) -> int:
        with self._get_read_conn() as conn:
            return conn.execute(
                "SELECT COUNT(*) FROM orders o WHERE " + self._AWAITING_REVIEW_SQL
            ).fetchone()[0]


    def get_orders_awaiting_review(self):
        """سفارش‌هایی که واقعاً منتظر تایید/رد دستی ادمین هستند: رسید ثبت شده و مبلغ باقی‌مانده مثبت است.
        سفارش‌های نیمه‌کاره (بدون رسید)، سفارش‌های پرداخت‌شده با کیف پول و سفارش‌های منتظر درگاه اینجا نمی‌آیند."""
        with self._get_conn() as conn:
            return conn.execute(
                "SELECT o.* FROM orders o WHERE " + self._AWAITING_REVIEW_SQL + " ORDER BY o.id"
            ).fetchall()


    def get_latest_pending_order_awaiting_receipt(self, user_tg_id: int):
        """آخرین سفارش (عادی یا کانفیگ شخصی) این کاربر که هنوز pending است و رسیدی
        برایش ثبت نشده - برای fallback بازیابی رسیدهایی که به‌خاطر گم‌شدن FSM state
        (مثلاً ری‌استارت بات) به هندلر state-دار اصلی نرسیده‌اند."""
        with self._get_conn() as conn:
            return conn.execute(
                "SELECT * FROM orders WHERE user_id=? AND status='pending' "
                "AND receipt_file_id IS NULL "
                "AND NOT EXISTS (SELECT 1 FROM crypto_invoices ci WHERE ci.kind='order' AND ci.ref_id=orders.id) "
                "ORDER BY id DESC LIMIT 1",
                (user_tg_id,),
            ).fetchone()


    def get_user_orders(self, user_tg_id: int):
        with self._get_conn() as conn:
            return conn.execute(
                "SELECT * FROM orders WHERE user_id=? AND (user_deleted IS NULL OR user_deleted=0) "
                "AND status!='split' ORDER BY id DESC",
                (user_tg_id,),
            ).fetchall()


    def get_stats(self):
        with self._get_conn() as conn:
            users_c = conn.execute("SELECT COUNT(*) c FROM users").fetchone()["c"]
            pending_c = conn.execute("SELECT COUNT(*) c FROM orders o WHERE " + self._AWAITING_REVIEW_SQL).fetchone()["c"]
            approved_c = conn.execute("SELECT COUNT(*) c FROM orders WHERE status='approved'").fetchone()["c"]
            rejected_c = conn.execute("SELECT COUNT(*) c FROM orders WHERE status='rejected'").fetchone()["c"]
            revenue = conn.execute(
                "SELECT COALESCE(SUM(COALESCE(o.final_price, p.price)),0) s FROM orders o "
                "JOIN products p ON o.product_id=p.id WHERE o.status='approved'"
            ).fetchone()["s"]
            # شارژ کیف پول تاییدشده هم ورودی واقعی پول است و جزو درآمد حساب می‌شود.
            # (final_price سفارش‌ها = base_price - wallet_used - discount است، یعنی
            # سهم کیف پول در آن نیست و با شارژ دوباره شمرده نمی‌شود.)
            revenue += conn.execute(
                "SELECT COALESCE(SUM(amount),0) s FROM wallet_topups WHERE status='approved'"
            ).fetchone()["s"] or 0
            return {
                "users": users_c,
                "pending": pending_c,
                "approved": approved_c,
                "rejected": rejected_c,
                "revenue": revenue,
            }


    def get_user_stats_breakdown(self) -> dict:
        """آمار دقیق کاربران ربات: کل، غیرفعال، خریدار، مسدود، تست‌کننده، نماینده.
        خریدار: کاربری که حداقل یک سفارش تاییدشده دارد.
        غیرفعال: مکمل خریدار (هیچ‌وقت سفارش تاییدشده‌ای نداشته).
        تست‌کننده: کاربری که حداقل یک کانفیگ تست (custom_configs.source='test') گرفته.
        نماینده: is_reseller=1 یا reseller_tier ست‌شده.
        این دسته‌ها مستقل‌اند و می‌توانند هم‌پوشانی داشته باشند (مثلاً نماینده‌ای که خریدار هم هست)."""
        with self._get_conn() as conn:
            total = conn.execute("SELECT COUNT(*) c FROM users").fetchone()["c"]
            buyers = conn.execute(
                "SELECT COUNT(DISTINCT user_id) c FROM orders WHERE status='approved'"
            ).fetchone()["c"]
            blocked = conn.execute("SELECT COUNT(*) c FROM users WHERE is_blocked=1").fetchone()["c"]
            testers = conn.execute(
                "SELECT COUNT(DISTINCT user_id) c FROM custom_configs WHERE source='test'"
            ).fetchone()["c"]
            resellers = conn.execute(
                "SELECT COUNT(*) c FROM users WHERE is_reseller=1 OR reseller_tier IS NOT NULL"
            ).fetchone()["c"]
        return {
            "total": total,
            "inactive": max(total - buyers, 0),
            "buyers": buyers,
            "blocked": blocked,
            "testers": testers,
            "resellers": resellers,
        }


    def get_sales_stats(self, start_date: str = None, end_date: str = None):
        """آمار فروش کامل برای یک بازه‌ی زمانی دلخواه.
        start_date/end_date به فرمت 'YYYY-MM-DD' (شامل خود آن روزها).
        اگر داده نشوند، پیش‌فرض ۱۴ روز اخیر است.
        شامل: کارت‌های خلاصه، مقایسه با بازه‌ی هم‌طول قبلی، نرخ تبدیل، میانگین سبد خرید،
        روند روزانه، تفکیک درآمد بر اساس دسته‌بندی، سهم رفرال در مقابل خرید مستقیم،
        و پرفروش‌ترین محصولات (همه محدود به همان بازه)."""
        with self._get_conn() as conn:
            if not end_date:
                end_date = conn.execute("SELECT date('now') d").fetchone()["d"]
            if not start_date:
                start_date = conn.execute("SELECT date(?, '-13 days') d", (end_date,)).fetchone()["d"]

            length_days = conn.execute(
                "SELECT CAST(julianday(?) - julianday(?) AS INTEGER) + 1 d", (end_date, start_date)
            ).fetchone()["d"]
            if length_days < 1:
                length_days = 1

            prev_end = conn.execute("SELECT date(?, '-1 day') d", (start_date,)).fetchone()["d"]
            prev_start = conn.execute(
                "SELECT date(?, ?) d", (prev_end, f"-{length_days - 1} days")
            ).fetchone()["d"]

            def _period_totals(s, e):
                row = conn.execute(
                    "SELECT "
                    "SUM(CASE WHEN o.status='approved' THEN 1 ELSE 0 END) approved_c, "
                    "SUM(CASE WHEN o.status='rejected' THEN 1 ELSE 0 END) rejected_c, "
                    "COALESCE(SUM(CASE WHEN o.status='approved' THEN COALESCE(o.final_price, p.price) ELSE 0 END),0) revenue "
                    "FROM orders o JOIN products p ON o.product_id=p.id "
                    "WHERE date(o.created_at) BETWEEN ? AND ?",
                    (s, e),
                ).fetchone()
                approved = row["approved_c"] or 0
                pending = conn.execute(
                    "SELECT COUNT(*) FROM orders o WHERE " + self._AWAITING_REVIEW_SQL
                    + " AND date(o.created_at) BETWEEN ? AND ?",
                    (s, e),
                ).fetchone()[0]
                rejected = row["rejected_c"] or 0
                orders_revenue = row["revenue"] or 0
                topup_row = conn.execute(
                    "SELECT COUNT(*) c, COALESCE(SUM(amount),0) s FROM wallet_topups "
                    "WHERE status='approved' AND date(created_at) BETWEEN ? AND ?",
                    (s, e),
                ).fetchone()
                topup_revenue = topup_row["s"] or 0
                topup_count = topup_row["c"] or 0
                # درآمد = فروش سفارش‌ها + شارژهای تاییدشده‌ی کیف پول
                revenue = orders_revenue + topup_revenue
                decided = approved + rejected
                conversion = round(approved / decided * 100, 1) if decided else 0.0
                # میانگین سبد خرید فقط روی سفارش‌هاست، نه شارژ کیف پول
                aov = round(orders_revenue / approved) if approved else 0
                return {
                    "approved": approved, "pending": pending, "rejected": rejected,
                    "revenue": revenue, "orders_revenue": orders_revenue,
                    "topup_revenue": topup_revenue, "topup_count": topup_count,
                    "conversion_rate": conversion, "aov": aov,
                }

            current = _period_totals(start_date, end_date)
            previous = _period_totals(prev_start, prev_end)

            def _pct_change(cur, prev):
                if prev == 0:
                    return None if cur == 0 else 100.0
                return round((cur - prev) / prev * 100, 1)

            current["revenue_change_pct"] = _pct_change(current["revenue"], previous["revenue"])
            current["orders_change_pct"] = _pct_change(current["approved"], previous["approved"])
            current["prev_revenue"] = previous["revenue"]
            current["prev_approved"] = previous["approved"]

            new_users = conn.execute(
                "SELECT COUNT(*) c FROM users WHERE date(joined_at) BETWEEN ? AND ?", (start_date, end_date)
            ).fetchone()["c"]
            current["new_users"] = new_users

            daily_rows = conn.execute(
                "SELECT date(o.created_at) d, "
                "COALESCE(SUM(CASE WHEN o.status='approved' THEN COALESCE(o.final_price, p.price) ELSE 0 END),0) revenue, "
                "SUM(CASE WHEN o.status='approved' THEN 1 ELSE 0 END) orders "
                "FROM orders o JOIN products p ON o.product_id=p.id "
                "WHERE date(o.created_at) BETWEEN ? AND ? "
                "GROUP BY date(o.created_at)",
                (start_date, end_date),
            ).fetchall()
            daily_map = {r["d"]: {"revenue": r["revenue"], "orders": r["orders"]} for r in daily_rows}
            topup_daily_map = {
                r["d"]: r["s"] for r in conn.execute(
                    "SELECT date(created_at) d, COALESCE(SUM(amount),0) s FROM wallet_topups "
                    "WHERE status='approved' AND date(created_at) BETWEEN ? AND ? "
                    "GROUP BY date(created_at)",
                    (start_date, end_date),
                ).fetchall()
            }
            daily_series = []
            for i in range(length_days):
                d = conn.execute("SELECT date(?, ?) d", (start_date, f"+{i} days")).fetchone()["d"]
                entry = daily_map.get(d, {"revenue": 0, "orders": 0})
                topup_d = topup_daily_map.get(d, 0) or 0
                daily_series.append({
                    "date": d, "revenue": (entry["revenue"] or 0) + topup_d,
                    "orders": entry["orders"], "topup": topup_d,
                })

            category_rows = conn.execute(
                "SELECT c.name name, COUNT(*) orders, COALESCE(SUM(COALESCE(o.final_price, p.price)),0) revenue "
                "FROM orders o JOIN products p ON o.product_id=p.id JOIN categories c ON p.category_id=c.id "
                "WHERE o.status='approved' AND date(o.created_at) BETWEEN ? AND ? "
                "GROUP BY c.id ORDER BY revenue DESC",
                (start_date, end_date),
            ).fetchall()
            category_breakdown = [
                {"name": r["name"], "orders": r["orders"], "revenue": r["revenue"]} for r in category_rows
            ]

            referral_row = conn.execute(
                "SELECT "
                "COALESCE(SUM(CASE WHEN u.referred_by IS NOT NULL THEN COALESCE(o.final_price, p.price) ELSE 0 END),0) referral_revenue, "
                "COALESCE(SUM(CASE WHEN u.referred_by IS NULL THEN COALESCE(o.final_price, p.price) ELSE 0 END),0) direct_revenue "
                "FROM orders o JOIN products p ON o.product_id=p.id JOIN users u ON o.user_id=u.telegram_id "
                "WHERE o.status='approved' AND date(o.created_at) BETWEEN ? AND ?",
                (start_date, end_date),
            ).fetchone()
            current["referral_revenue"] = referral_row["referral_revenue"] or 0
            current["direct_revenue"] = referral_row["direct_revenue"] or 0

            top_products = conn.execute(
                "SELECT p.name name, COUNT(*) c, COALESCE(SUM(COALESCE(o.final_price, p.price)),0) s "
                "FROM orders o JOIN products p ON o.product_id=p.id "
                "WHERE o.status='approved' AND date(o.created_at) BETWEEN ? AND ? "
                "GROUP BY p.id ORDER BY c DESC LIMIT 5",
                (start_date, end_date),
            ).fetchall()

            total_users = conn.execute("SELECT COUNT(*) c FROM users").fetchone()["c"]
            # کارت «کانفیگ‌های فعال» در داشبورد: قبلاً فقط جدول configs (انبار
            # کانفیگ ثابت) را می‌شمرد و custom_configs (کانفیگ‌های ساخته‌شده
            # مستقیم روی پنل‌های Marzban/3X-UI/Hiddify/... که امروز اکثر
            # فروشگاه‌ها فقط از همین روش استفاده می‌کنند) را نادیده می‌گرفت؛
            # به همین دلیل همیشه صفر یا عددی خیلی کمتر از واقعیت نشان می‌داد.
            active_configs_c = conn.execute(
                "SELECT "
                "(SELECT COUNT(*) FROM configs WHERE is_used=1) + "
                "(SELECT COUNT(*) FROM custom_configs WHERE status='active' AND source != 'test') AS c"
            ).fetchone()["c"]
            open_tickets_c = conn.execute(
                "SELECT COUNT(*) c FROM tickets WHERE status IN ('open','answered')"
            ).fetchone()["c"]
            wallet_total = conn.execute("SELECT COALESCE(SUM(MAX(referral_credit,0)),0) s FROM users").fetchone()["s"]

            current.update({
                "start_date": start_date,
                "end_date": end_date,
                "total_users": total_users,
                "active_configs": active_configs_c,
                "open_tickets": open_tickets_c,
                "wallet_total": wallet_total,
                "daily_series": daily_series,
                "category_breakdown": category_breakdown,
                "top_products": [{"name": r["name"], "orders": r["c"], "revenue": r["s"]} for r in top_products],
            })
            return current


    def get_full_stats(self, start_date: str = None, end_date: str = None) -> dict:
        """آمار کامل: get_sales_stats به‌علاوه‌ی موجودی انبار، تیکت‌ها و مشتریان تکراری.
        منبع واحد برای بات، مینی‌اپ و پنل وب تا هر سه دقیقاً یک عدد نشان دهند."""
        stats = self.get_sales_stats(start_date, end_date)
        s, e = stats["start_date"], stats["end_date"]
        threshold = int(self.get_setting("low_stock_threshold", "3") or 3)
        with self._get_conn() as conn:
            inventory_rows = conn.execute(
                "SELECT p.id, p.name name, "
                "SUM(CASE WHEN c.is_used=0 THEN 1 ELSE 0 END) unused, "
                "SUM(CASE WHEN c.is_used=1 THEN 1 ELSE 0 END) used "
                "FROM products p LEFT JOIN configs c ON c.product_id=p.id "
                "WHERE p.is_active=1 GROUP BY p.id ORDER BY p.name"
            ).fetchall()
            inventory = [
                {
                    "product_id": r["id"], "name": r["name"],
                    "unused": r["unused"] or 0, "used": r["used"] or 0,
                    "low_stock": (r["unused"] or 0) <= threshold,
                }
                for r in inventory_rows
            ]
            low_stock_products = [i for i in inventory if i["low_stock"]]

            ticket_row = conn.execute(
                "SELECT COUNT(*) c, SUM(CASE WHEN status='open' THEN 1 ELSE 0 END) open_c, "
                "SUM(CASE WHEN status='closed' THEN 1 ELSE 0 END) closed_c "
                "FROM tickets WHERE date(created_at) BETWEEN ? AND ?", (s, e),
            ).fetchone()
            first_response_rows = conn.execute(
                "SELECT t.created_at t_created, MIN(m.created_at) first_admin_reply "
                "FROM tickets t JOIN ticket_messages m ON m.ticket_id=t.id AND m.sender='admin' "
                "WHERE date(t.created_at) BETWEEN ? AND ? GROUP BY t.id", (s, e),
            ).fetchall()
            response_minutes = [
                (conn.execute("SELECT (julianday(?) - julianday(?)) * 1440 d",
                               (r["first_admin_reply"], r["t_created"])).fetchone()["d"])
                for r in first_response_rows
            ]
            avg_response_minutes = round(sum(response_minutes) / len(response_minutes), 1) if response_minutes else None

            repeat_customers = conn.execute(
                "SELECT COUNT(*) c FROM (SELECT user_id FROM orders WHERE status='approved' "
                "GROUP BY user_id HAVING COUNT(*) > 1)"
            ).fetchone()["c"]
            total_customers = conn.execute(
                "SELECT COUNT(DISTINCT user_id) c FROM orders WHERE status='approved'"
            ).fetchone()["c"]
            repeat_rate = round(repeat_customers / total_customers * 100, 1) if total_customers else 0.0

            discount_row = conn.execute(
                "SELECT COALESCE(SUM(discount_amount),0) total, COUNT(*) c FROM orders "
                "WHERE status='approved' AND discount_code_id IS NOT NULL AND date(created_at) BETWEEN ? AND ?",
                (s, e),
            ).fetchone()

        stats.update({
            "inventory": inventory,
            "low_stock_products": low_stock_products,
            "tickets_created": ticket_row["c"] or 0,
            "tickets_open": ticket_row["open_c"] or 0,
            "tickets_closed": ticket_row["closed_c"] or 0,
            "avg_ticket_response_minutes": avg_response_minutes,
            "repeat_customers": repeat_customers,
            "total_customers": total_customers,
            "repeat_customer_rate": repeat_rate,
            "total_discount_given": discount_row["total"] or 0,
            "discount_orders_count": discount_row["c"] or 0,
        })
        return stats


    def get_advanced_stats(self, start_date: str = None, end_date: str = None,
                            granularity: str = "day", churn_days: int = 60) -> dict:
        """آمار پیشرفته‌ی فروشگاه: مکمل get_full_stats با چهار بخشی که آن‌جا نبود -
        روند فروش با تفکیک بازه (روزانه/هفتگی/ماهانه)، عملکرد و نرخ موفقیت هر
        درگاه پرداخت، عملکرد منابع ورودی/کمپین و نمایندگان داخلی، و قیف تبدیل
        کاربر به‌همراه مشتریان بازگشتی/ریزش‌کرده و نقشه‌ی ساعتی فعالیت.
        همین یک تابع منبع واحد هر سه رابط (بات، مینی‌اپ، پنل وب) است - دقیقاً
        مثل get_full_stats - تا هرگز عدد متفاوتی در جاهای مختلف نشان داده نشود."""
        with self._get_conn() as conn:
            if not end_date:
                end_date = conn.execute("SELECT date('now') d").fetchone()["d"]
            if not start_date:
                start_date = conn.execute("SELECT date(?, '-13 days') d", (end_date,)).fetchone()["d"]

            # ---------------------------------------------------------------
            # ۱) روند فروش با تفکیک بازه (برای دوره‌های طولانی، نمودار روزانه
            # خیلی شلوغ و غیرقابل‌خواندن می‌شود؛ هفتگی/ماهانه هم موجود است)
            # ---------------------------------------------------------------
            bucket_expr = {
                "week": "strftime('%Y-W%W', o.created_at)",
                "month": "strftime('%Y-%m', o.created_at)",
            }.get(granularity, "date(o.created_at)")
            trend_rows = conn.execute(
                f"SELECT {bucket_expr} bucket, "
                "COALESCE(SUM(CASE WHEN o.status='approved' THEN COALESCE(o.final_price, p.price) ELSE 0 END),0) revenue, "
                "SUM(CASE WHEN o.status='approved' THEN 1 ELSE 0 END) orders "
                "FROM orders o JOIN products p ON o.product_id=p.id "
                "WHERE date(o.created_at) BETWEEN ? AND ? "
                f"GROUP BY {bucket_expr} ORDER BY bucket",
                (start_date, end_date),
            ).fetchall()
            trend_map = {
                r["bucket"]: {"bucket": r["bucket"], "revenue": r["revenue"] or 0, "orders": r["orders"] or 0, "topup": 0}
                for r in trend_rows
            }
            # شارژ کیف پول تاییدشده هم در همان بازه‌ی روزانه/هفتگی/ماهانه جمع می‌شود
            topup_bucket_expr = bucket_expr.replace("o.created_at", "created_at")
            topup_trend_rows = conn.execute(
                f"SELECT {topup_bucket_expr} bucket, COALESCE(SUM(amount),0) s FROM wallet_topups "
                "WHERE status='approved' AND date(created_at) BETWEEN ? AND ? "
                f"GROUP BY {topup_bucket_expr}",
                (start_date, end_date),
            ).fetchall()
            for r in topup_trend_rows:
                pt = trend_map.setdefault(
                    r["bucket"], {"bucket": r["bucket"], "revenue": 0, "orders": 0, "topup": 0}
                )
                pt["revenue"] += r["s"] or 0
                pt["topup"] += r["s"] or 0
            revenue_trend = {
                "granularity": granularity if granularity in ("week", "month") else "day",
                "points": [trend_map[k] for k in sorted(trend_map)],
            }

            # ---------------------------------------------------------------
            # ۲) تفکیک درگاه پرداخت: هر درگاه جدول فاکتور خودش را دارد (بدون
            # ستون مشترک روی orders)، پس با UNION ALL یکی می‌شوند. «موفق» یعنی
            # status در ('completed','paid') - این دو مقدار بین درگاه‌های
            # مختلف پروژه پوشش کامل «پرداخت تکمیل‌شده» را می‌دهند.
            # ---------------------------------------------------------------
            gateway_union = (
                "SELECT 'کارت به کارت' gw, status, amount_toman amt, created_at ca "
                "FROM card_to_card_invoices WHERE kind='order' "
                "UNION ALL "
                "SELECT 'آبان‌گیت‌وی', status, amount_toman, created_at FROM abangateway_invoices WHERE kind='order' "
                "UNION ALL "
                "SELECT 'بلوپال', status, amount_toman, created_at FROM blupal_invoices WHERE kind='order' "
                "UNION ALL "
                "SELECT 'استارز تلگرام', status, amount_toman, created_at FROM noapay_invoices WHERE kind='order' "
                "UNION ALL "
                "SELECT 'ارز دیجیتال', status, amount_toman, created_at FROM crypto_invoices WHERE kind='order' "
                "UNION ALL "
                + self._extra_gateway_stats_select() +
                " UNION ALL "
                "SELECT cg.name, cgi.status, cgi.amount_toman, cgi.created_at "
                "FROM custom_gateway_invoices cgi JOIN custom_gateways cg ON cg.id=cgi.gateway_id "
                "WHERE cgi.kind='order'"
            )
            gw_rows = conn.execute(
                f"SELECT gw, COUNT(*) attempts, "
                "SUM(CASE WHEN status IN ('completed','paid') THEN 1 ELSE 0 END) success, "
                "COALESCE(SUM(CASE WHEN status IN ('completed','paid') THEN amt ELSE 0 END),0) revenue "
                f"FROM ({gateway_union}) WHERE date(ca) BETWEEN ? AND ? "
                "GROUP BY gw",
                (start_date, end_date),
            ).fetchall()
            gateway_breakdown = []
            for r in gw_rows:
                attempts = r["attempts"] or 0
                success = r["success"] or 0
                gateway_breakdown.append({
                    "gateway": r["gw"], "attempts": attempts, "success": success,
                    "failed": attempts - success,
                    "success_rate": round(success / attempts * 100, 1) if attempts else 0.0,
                    "revenue": r["revenue"] or 0,
                })
            # سفارش‌هایی که کامل با کیف پول (بدون هیچ درگاهی) پرداخت شدند، در
            # هیچ‌کدام از جدول‌های بالا ردی ندارند؛ جدا شمرده می‌شوند تا جمع
            # درآمدِ این بخش با کارت «💰 درآمد» بالای گزارش match شود.
            wallet_row = conn.execute(
                "SELECT COUNT(*) c, COALESCE(SUM(COALESCE(o.final_price, p.price)),0) rev "
                "FROM orders o JOIN products p ON o.product_id=p.id "
                "WHERE o.status='approved' AND date(o.created_at) BETWEEN ? AND ? "
                "AND o.wallet_used > 0 AND o.wallet_used >= COALESCE(o.final_price, p.price)",
                (start_date, end_date),
            ).fetchone()
            if wallet_row["c"]:
                gateway_breakdown.append({
                    "gateway": "کیف پول", "attempts": wallet_row["c"], "success": wallet_row["c"],
                    "failed": 0, "success_rate": 100.0, "revenue": wallet_row["rev"] or 0,
                })
            topup_gw = conn.execute(
                "SELECT COUNT(*) attempts, "
                "SUM(CASE WHEN status='approved' THEN 1 ELSE 0 END) success, "
                "COALESCE(SUM(CASE WHEN status='approved' THEN amount ELSE 0 END),0) rev "
                "FROM wallet_topups WHERE date(created_at) BETWEEN ? AND ?",
                (start_date, end_date),
            ).fetchone()
            if topup_gw["attempts"]:
                t_att = topup_gw["attempts"] or 0
                t_ok = topup_gw["success"] or 0
                gateway_breakdown.append({
                    "gateway": "شارژ کیف پول", "attempts": t_att, "success": t_ok,
                    "failed": t_att - t_ok,
                    "success_rate": round(t_ok / t_att * 100, 1) if t_att else 0.0,
                    "revenue": topup_gw["rev"] or 0,
                })
            gateway_breakdown.sort(key=lambda x: x["revenue"], reverse=True)

            # ---------------------------------------------------------------
            # ۳) منبع ورودی کاربر (کمپین/لینک اختصاصی ثبت‌شده در acquisition_source)
            # فقط برای کاربرانی که در همین بازه عضو شده‌اند - یعنی «این کمپین
            # امسال/این‌هفته چند کاربر تازه با چه نرخ تبدیلی آورد».
            # ---------------------------------------------------------------
            camp_rows = conn.execute(
                "SELECT COALESCE(NULLIF(u.acquisition_source,''),'نامشخص/مستقیم') src, "
                "COUNT(DISTINCT u.telegram_id) new_users, "
                "COUNT(DISTINCT CASE WHEN o.status='approved' THEN o.user_id END) buyers, "
                "COALESCE(SUM(CASE WHEN o.status='approved' THEN COALESCE(o.final_price, p.price) ELSE 0 END),0) revenue "
                "FROM users u "
                "LEFT JOIN orders o ON o.user_id=u.telegram_id "
                "LEFT JOIN products p ON o.product_id=p.id "
                "WHERE date(u.joined_at) BETWEEN ? AND ? "
                "GROUP BY src ORDER BY revenue DESC, new_users DESC",
                (start_date, end_date),
            ).fetchall()
            campaign_performance = [
                {
                    "source": r["src"], "new_users": r["new_users"], "buyers": r["buyers"],
                    "revenue": r["revenue"],
                    "conversion_rate": round(r["buyers"] / r["new_users"] * 100, 1) if r["new_users"] else 0.0,
                }
                for r in camp_rows
            ]

            # ---------------------------------------------------------------
            # ۴) عملکرد نمایندگان داخلی (لینک اختصاصی داخل همین بات - reseller
            # سطح دیگری که دیتابیس جدا دارد، اینجا نیست، چون در این دیتابیس‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
            # قابل‌کوئری نیست؛ آن یکی از پنل «نمایندگی‌ها» خودش گزارش می‌شود)
            # ---------------------------------------------------------------
            reseller_rows = conn.execute(
                "SELECT r.telegram_id tg_id, r.username, r.first_name, "
                "r.inline_reseller_commission_percent pct, "
                "COUNT(DISTINCT c.telegram_id) customers, "
                "COUNT(DISTINCT CASE WHEN o.status='approved' THEN o.id END) orders, "
                "COALESCE(SUM(CASE WHEN o.status='approved' THEN COALESCE(o.final_price, p.price) ELSE 0 END),0) revenue "
                "FROM users r "
                "JOIN users c ON c.owner_reseller_id = r.telegram_id "
                "LEFT JOIN orders o ON o.user_id = c.telegram_id AND date(o.created_at) BETWEEN ? AND ? "
                "LEFT JOIN products p ON o.product_id = p.id "
                "WHERE r.inline_reseller_enabled = 1 "
                "GROUP BY r.telegram_id "
                "HAVING orders > 0 "
                "ORDER BY revenue DESC LIMIT 15",
                (start_date, end_date),
            ).fetchall()
            commission_rows = conn.execute(
                "SELECT owner_reseller_id, COALESCE(SUM(commission_amount),0) c "
                "FROM reseller_inline_commission_log WHERE date(created_at) BETWEEN ? AND ? "
                "GROUP BY owner_reseller_id",
                (start_date, end_date),
            ).fetchall()
            commission_map = {r["owner_reseller_id"]: r["c"] for r in commission_rows}
            reseller_performance = [
                {
                    "telegram_id": r["tg_id"],
                    "name": r["username"] or r["first_name"] or str(r["tg_id"]),
                    "commission_percent": r["pct"],
                    "customers": r["customers"], "orders": r["orders"], "revenue": r["revenue"],
                    "commission_paid": commission_map.get(r["tg_id"], 0),
                }
                for r in reseller_rows
            ]

            # ---------------------------------------------------------------
            # ۵) قیف تبدیل: از بین کاربرانی که در همین بازه به بات ملحق شدند،
            # چند درصد اصلاً سفارشی ثبت کردند و چند درصد به خرید تایید‌شده رسیدند.
            # ---------------------------------------------------------------
            cohort_row = conn.execute(
                "SELECT COUNT(*) total, "
                "COUNT(DISTINCT CASE WHEN o.id IS NOT NULL THEN u.telegram_id END) attempted, "
                "COUNT(DISTINCT CASE WHEN o.status='approved' THEN u.telegram_id END) purchased "
                "FROM users u LEFT JOIN orders o ON o.user_id = u.telegram_id "
                "WHERE date(u.joined_at) BETWEEN ? AND ?",
                (start_date, end_date),
            ).fetchone()
            total_new = cohort_row["total"] or 0
            attempted = cohort_row["attempted"] or 0
            purchased = cohort_row["purchased"] or 0
            funnel = {
                "new_users": total_new,
                "attempted_purchase": attempted,
                "completed_purchase": purchased,
                "start_to_attempt_rate": round(attempted / total_new * 100, 1) if total_new else 0.0,
                "attempt_to_purchase_rate": round(purchased / attempted * 100, 1) if attempted else 0.0,
                "overall_conversion_rate": round(purchased / total_new * 100, 1) if total_new else 0.0,
            }

            # مشتریان بازگشتی در برابر مشتریانِ اولین‌خریدشان در همین بازه، به‌علاوه
            # مشتریانی که قبلاً خرید کرده‌اند ولی این چند روز اخیر (churn_days) برنگشته‌اند.
            returning_row = conn.execute(
                "SELECT COUNT(DISTINCT o.user_id) c FROM orders o "
                "WHERE o.status='approved' AND date(o.created_at) BETWEEN ? AND ? "
                "AND o.user_id IN ("
                "  SELECT o2.user_id FROM orders o2 WHERE o2.status='approved' AND date(o2.created_at) < ?"
                ")",
                (start_date, end_date, start_date),
            ).fetchone()
            period_buyers_row = conn.execute(
                "SELECT COUNT(DISTINCT o.user_id) c FROM orders o "
                "WHERE o.status='approved' AND date(o.created_at) BETWEEN ? AND ?",
                (start_date, end_date),
            ).fetchone()
            churn_row = conn.execute(
                "SELECT COUNT(DISTINCT user_id) c FROM orders WHERE status='approved' "
                "AND user_id NOT IN ("
                "  SELECT user_id FROM orders WHERE status='approved' AND date(created_at) >= date('now', ?)"
                ")",
                (f"-{churn_days} days",),
            ).fetchone()
            returning = returning_row["c"] or 0
            period_buyers = period_buyers_row["c"] or 0
            retention = {
                "returning_customers": returning,
                "first_time_customers": max(period_buyers - returning, 0),
                "churned_customers": churn_row["c"] or 0,
                "churn_window_days": churn_days,
            }

            # ---------------------------------------------------------------
            # ۶) نقشه‌ی ساعتی/روزهفته‌ی سفارش‌های تایید‌شده - برای دانستن شلوغ‌ترین
            # ساعات (مثلاً برای برنامه‌ریزی پشتیبانی). created_at به وقت UTC ذخیره
            # می‌شود، پس با +۳:۳۰ به وقت تهران تبدیل می‌شود.
            # ---------------------------------------------------------------
            heat_rows = conn.execute(
                "SELECT CAST(strftime('%w', o.created_at, '+3 hours', '+30 minutes') AS INTEGER) dow, "
                "CAST(strftime('%H', o.created_at, '+3 hours', '+30 minutes') AS INTEGER) hour, "
                "COUNT(*) c "
                "FROM orders o WHERE o.status='approved' AND date(o.created_at) BETWEEN ? AND ? "
                "GROUP BY dow, hour",
                (start_date, end_date),
            ).fetchall()
            heat_map = [[0] * 24 for _ in range(7)]
            for r in heat_rows:
                heat_map[r["dow"]][r["hour"]] = r["c"]

            return {
                "start_date": start_date, "end_date": end_date,
                "revenue_trend": revenue_trend,
                "gateway_breakdown": gateway_breakdown,
                "campaign_performance": campaign_performance,
                "reseller_performance": reseller_performance,
                "funnel": funnel,
                "retention": retention,
                "hourly_heatmap": heat_map,  # هفت ردیف (شنبه=۰..جمعه=۶ به وقت sqlite) × ۲۴ ساعت، وقت تهران
            }


    def get_orders_for_export(self, start_date: str = None, end_date: str = None):
        """لیست خام سفارش‌ها برای خروجی CSV، در بازه‌ی زمانی داده‌شده."""
        with self._get_conn() as conn:
            if not end_date:
                end_date = conn.execute("SELECT date('now') d").fetchone()["d"]
            if not start_date:
                start_date = conn.execute("SELECT date(?, '-13 days') d", (end_date,)).fetchone()["d"]
            rows = conn.execute(
                "SELECT o.id, o.created_at, o.status, o.user_id, u.username, u.first_name, "
                "p.name as product_name, COALESCE(o.final_price, p.price) as amount, "
                "o.wallet_used, o.discount_amount, COALESCE(o.quantity, 1) as quantity "
                "FROM orders o "
                "JOIN products p ON o.product_id=p.id "
                "LEFT JOIN users u ON o.user_id=u.telegram_id "
                "WHERE date(o.created_at) BETWEEN ? AND ? "
                "ORDER BY o.id DESC",
                (start_date, end_date),
            ).fetchall()
            return rows

    # -----------------------------------------------------------------------
    # زیرمجموعه‌گیری (رفرال) و کیف پول اعتباری
    # -----------------------------------------------------------------------


    def get_referral_stats(self, user_tg_id: int) -> dict:
        with self._get_conn() as conn:
            count = conn.execute(
                "SELECT COUNT(*) c FROM users WHERE referred_by=?", (user_tg_id,)
            ).fetchone()["c"]
            row = conn.execute(
                "SELECT referral_credit FROM users WHERE telegram_id=?", (user_tg_id,)
            ).fetchone()
            credit = row["referral_credit"] if row else 0
            return {"count": count, "credit": credit}


    def get_wallet_credit(self, user_tg_id: int) -> int:
        with self._get_conn() as conn:
            row = conn.execute(
                "SELECT referral_credit FROM users WHERE telegram_id=?", (user_tg_id,)
            ).fetchone()
            return row["referral_credit"] if row else 0


    def add_wallet_credit(self, user_tg_id: int, delta: int, kind: str = None, note: str = None):
        with self._get_conn() as conn:
            with _wallet_tag(conn, user_tg_id, kind, note):
                conn.execute(
                    "UPDATE users SET referral_credit = MAX(referral_credit + ?, MIN(referral_credit, 0)) WHERE telegram_id=?",
                    (delta, user_tg_id),
                )
        # PayG must regain quota immediately after a successful top-up rather
        # than waiting for the next 10-minute billing tick.
        if int(delta or 0) > 0:
            try:
                from payg import refresh_payg_quota
                refresh_payg_quota(self, int(user_tg_id))
            except Exception:
                import logging
                logging.getLogger(__name__).exception(
                    "Could not refresh PayG quota after wallet top-up (user=%s)", user_tg_id
                )


    def deduct_wallet_credit(self, user_tg_id: int, amount: int, exact: bool = False) -> int:
        """کسر اتمیک از کیف پول با احتساب سقف اعتبار پس‌پرداخت؛ مقدار واقعاً کسرشده را برمی‌گرداند (در حالت exact اگر موجودی و اعتبار کم باشد ۰)."""
        amount = int(amount)
        if amount <= 0:
            return 0
        with self._get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            balance, limit = self._wallet_balance_and_limit(conn, user_tg_id)
            if balance + limit >= amount:
                take = amount
            else:
                take = 0 if exact else max(min(amount, balance), 0)
            if take > 0:
                with _wallet_tag(conn, user_tg_id, "purchase"):
                    conn.execute(
                        "UPDATE users SET referral_credit = referral_credit - ? WHERE telegram_id=?",
                        (take, user_tg_id),
                    )
            return take


    @staticmethod
    def _wallet_balance_and_limit(conn, user_tg_id: int):
        """موجودی و سقف اعتبار مؤثر: سقف اختصاصی کاربر، وگرنه سقف پیش‌فرض سطح نمایندگی او."""
        row = conn.execute(
            "SELECT COALESCE(u.referral_credit, 0) AS c, "
            "CASE WHEN COALESCE(u.credit_limit, 0) > 0 THEN u.credit_limit "
            "ELSE COALESCE(t.credit_limit_toman, 0) END AS l "
            "FROM users u LEFT JOIN reseller_tiers t ON t.code = u.reseller_tier WHERE u.telegram_id=?",
            (user_tg_id,),
        ).fetchone()
        if not row:
            return 0, 0
        return int(row["c"]), max(int(row["l"]), 0)


    def get_wallet_status(self, user_tg_id: int) -> dict:
        """موجودی، سقف اعتبار پس‌پرداخت، بدهی فعلی و اعتبار قابل استفاده‌ی کاربر."""
        self.expire_wallet_credits(user_tg_id)
        with self._get_conn() as conn:
            balance, limit = self._wallet_balance_and_limit(conn, user_tg_id)
        return {
            "balance": balance,
            "limit": limit,
            "debt": max(-balance, 0),
            "spendable": balance + limit,
        }

    WALLET_TX_KIND_LABELS = {
        "purchase": "خرید/تمدید سرویس", "order_refund": "بازگشت وجه سفارش", "service_refund": "بازگشت وجه حذف سرویس",
        "topup": "شارژ کیف پول", "transfer_out": "انتقال به کاربر دیگر", "transfer_in": "دریافت انتقال",
        "gift_code": "گیفت‌کد", "cashback": "کش‌بک", "referral_reward": "پاداش زیرمجموعه",
        "referral_invite": "پاداش دعوت", "reseller_commission": "کارمزد نمایندگی", "membership_fee": "هزینه‌ی عضویت نمایندگی",
        "lottery": "قرعه‌کشی", "location_fee": "تغییر لوکیشن", "location_refund": "بازگشت هزینه‌ی تغییر لوکیشن",
        "coin_convert": "تبدیل سکه", "coin_expire": "انقضای موجودی حاصل از سکه", "admin_adjust": "تنظیم دستی ادمین", "admin_bulk_deduct": "کاهش گروهی توسط ادمین",
        "gift_card_out": "ساخت کارت هدیه", "gift_card_in": "دریافت کارت هدیه", "gift_card_refund": "بازگشت کارت هدیه",
        "season_prize": "جایزه فصل رقابتی",
        "lootbox_buy": "خرید صندوق شانس", "lootbox_prize": "جایزه صندوق شانس", "milestone_prize": "جایزه نقطه عطف پیشرفت",
    }


    @staticmethod
    def _bulk_wallet_where(status_filter: str, user_type_filter: str, now: str):
        """شروط WHERE مشترک برای پیش‌نمایش/اجرای کاهش گروهی موجودی کیف پول.
        status_filter: 'all' | 'active' | 'expired' | 'blocked'
        user_type_filter: 'all' | 'reseller' | 'normal'
        خروجی: (conditions, params) — params شامل now برای active/expired است."""
        conditions = []
        params = []
        if status_filter == "blocked":
            conditions.append("u.is_blocked=1")
        elif status_filter == "active":
            conditions.append(
                "EXISTS (SELECT 1 FROM configs c WHERE c.assigned_user_id=u.telegram_id AND c.is_used=1 "
                "AND (c.expires_at IS NULL OR c.expires_at > ?))"
            )
            params.append(now)
        elif status_filter == "expired":
            conditions.append(
                "EXISTS (SELECT 1 FROM configs c WHERE c.assigned_user_id=u.telegram_id AND c.is_used=1) "
                "AND NOT EXISTS (SELECT 1 FROM configs c2 WHERE c2.assigned_user_id=u.telegram_id AND c2.is_used=1 "
                "AND (c2.expires_at IS NULL OR c2.expires_at > ?))"
            )
            params.append(now)
        if user_type_filter == "reseller":
            conditions.append("(u.is_reseller=1 OR u.reseller_tier IS NOT NULL)")
        elif user_type_filter == "normal":
            conditions.append("NOT (u.is_reseller=1 OR u.reseller_tier IS NOT NULL)")
        return conditions, params


    def preview_bulk_wallet_deduct(self, status_filter: str = "all", user_type_filter: str = "all", amount: int = 0):
        """پیش‌نمایش کاهش گروهی موجودی کیف پول: لیست کاربران match‌شده با فیلتر + موجودی قبل/بعد
        (بدون سقف؛ موجودی می‌تواند منفی/بدهکار شود)."""
        amount = int(amount)
        now = datetime.utcnow().isoformat()
        conditions, params = self._bulk_wallet_where(status_filter, user_type_filter, now)
        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
        with self._get_conn() as conn:
            rows = conn.execute(
                f"SELECT u.telegram_id, u.username, u.first_name, COALESCE(u.referral_credit,0) AS balance "
                f"FROM users u {where} ORDER BY u.id",
                params,
            ).fetchall()
        return [
            {
                "telegram_id": r["telegram_id"], "username": r["username"], "first_name": r["first_name"],
                "balance_before": r["balance"], "balance_after": r["balance"] - amount,
            }
            for r in rows
        ]


    def apply_bulk_wallet_deduct(self, user_ids: list, amount: int, note: str = None) -> int:
        """کاهش مبلغ ثابت از موجودی کیف پول لیست کاربران؛ بدون سقف (می‌تواند بدهکار کند).
        تعداد کاربرانی که واقعاً به‌روزرسانی شدند را برمی‌گرداند."""
        amount = int(amount)
        if amount <= 0 or not user_ids:
            return 0
        updated = 0
        with self._get_conn() as conn:
            for uid in user_ids:
                with _wallet_tag(conn, uid, "admin_bulk_deduct", note):
                    cur = conn.execute(
                        "UPDATE users SET referral_credit = referral_credit - ? WHERE telegram_id=?",
                        (amount, uid),
                    )
                    updated += cur.rowcount
        return updated


    def admin_adjust_wallet(self, tg_id: int, amount: int, note: str = None):
        """موجودی کیف‌پول یک کاربر مشخص را به‌صورت دستی توسط ادمین تغییر می‌دهد
        (amount می‌تواند مثبت یا منفی باشد؛ بدون سقف، می‌تواند کاربر را بدهکار
        کند). موجودی جدید را برمی‌گرداند، یا None اگر کاربر یافت نشد."""
        amount = int(amount)
        if amount == 0:
            return None
        with self._get_conn() as conn:
            with _wallet_tag(conn, tg_id, "admin_adjust", note):
                cur = conn.execute(
                    "UPDATE users SET referral_credit = referral_credit + ? WHERE telegram_id=?",
                    (amount, tg_id),
                )
                if cur.rowcount == 0:
                    return None
            row = conn.execute(
                "SELECT referral_credit FROM users WHERE telegram_id=?", (tg_id,)
            ).fetchone()
            return row["referral_credit"] if row else None


    def get_wallet_transactions(self, user_tg_id: int, limit: int = 10):
        with self._get_conn() as conn:
            return conn.execute(
                "SELECT * FROM wallet_transactions WHERE user_id=? ORDER BY id DESC LIMIT ?",
                (user_tg_id, max(int(limit), 1)),
            ).fetchall()


    def get_wallet_transaction_entries(self, user_tg_id: int, limit: int = 50) -> list:
        """لاگ کیف پول به‌صورت لیست دیکشنری (با برچسب فارسی نوع تراکنش) برای پنل وب و مینی‌اپ."""
        return [
            {
                "id": r["id"], "delta": r["delta"], "balance_before": r["balance_before"],
                "balance_after": r["balance_after"], "kind": r["kind"],
                "label": self.WALLET_TX_KIND_LABELS.get(r["kind"], "سایر"),
                "note": r["note"] or "", "created_at": r["created_at"],
            }
            for r in self.get_wallet_transactions(user_tg_id, limit)
        ]


    def wallet_transactions_text(self, rows) -> str:
        """متن ساده‌ی لاگ تراکنش‌های کیف پول با موجودی قبل و بعد از هر تراکنش."""
        from jalali import to_jalali_str
        if not rows:
            return "هنوز تراکنشی ثبت نشده است."
        blocks = []
        for r in rows:
            label = self.WALLET_TX_KIND_LABELS.get(r["kind"], "سایر")
            icon = "🟢" if r["delta"] > 0 else "🔴"
            lines = [
                f"{icon} {label}: {r['delta']:+,} تومان",
                f"   موجودی: {r['balance_before']:,} ← {r['balance_after']:,}",
            ]
            if r["note"]:
                lines.append(f"   {r['note']}")
            lines.append(f"   🗓 {to_jalali_str(r['created_at'], with_time=True)}")
            blocks.append("\n".join(lines))
        return "\n\n".join(blocks)


    def plan_wallet_spend(self, user_tg_id: int, price: int, allowed: bool = True) -> dict:
        """سهم کیف پول از خرید (با اعتبار پس‌پرداخت) و مسدودی کاربر بدهکاری که مبلغ از سقفش بیشتر است."""
        price = max(int(price), 0)
        if not allowed or price <= 0:
            return {"wallet_used": 0, "blocked": False, "message": ""}
        st = self.get_wallet_status(user_tg_id)
        balance, limit, spendable = st["balance"], st["limit"], st["spendable"]
        if (limit > 0 or balance < 0) and price <= spendable:
            return {"wallet_used": price, "blocked": False, "message": ""}
        if balance < 0:
            return {
                "wallet_used": 0,
                "blocked": True,
                "message": (
                    "⛔️ سقف اعتبار پس‌پرداخت شما برای این خرید کافی نیست.\n"
                    f"💳 بدهی فعلی: {st['debt']:,} تومان | سقف اعتبار: {limit:,} تومان\n"
                    "ابتدا کیف پول خود را شارژ کنید و سپس دوباره تلاش کنید."
                ),
            }
        return {"wallet_used": min(balance, price), "blocked": False, "message": ""}


    @staticmethod
    def _wallet_gift_code_hash(code: str) -> str:
        import hashlib
        return hashlib.sha256(code.strip().upper().encode("utf-8")).hexdigest()


    def create_wallet_gift_code(self, code: str, amount: int, max_uses: int = 1, expires_at: str = None, created_by: int = None):
        code = code.strip().upper()
        if not code or amount <= 0 or max_uses < 1:
            raise ValueError("مقادیر کد هدیه نامعتبر است")
        code_hash = self._wallet_gift_code_hash(code)
        with self._get_conn() as conn:
            cur = conn.execute(
                "INSERT INTO wallet_gift_codes(code_hash, amount, max_uses, expires_at, created_by) VALUES(?,?,?,?,?)",
                (code_hash, int(amount), int(max_uses), expires_at, created_by),
            )
            return cur.lastrowid


    def list_wallet_gift_codes(self, active_only: bool = False):
        with self._get_conn() as conn:
            sql = "SELECT * FROM wallet_gift_codes"
            if active_only:
                sql += " WHERE is_active=1"
            sql += " ORDER BY id DESC"
            return conn.execute(sql).fetchall()


    def toggle_wallet_gift_code(self, code_id: int):
        with self._get_conn() as conn:
            conn.execute("UPDATE wallet_gift_codes SET is_active=CASE WHEN is_active=1 THEN 0 ELSE 1 END WHERE id=?", (code_id,))


    def delete_wallet_gift_code(self, code_id: int):
        with self._get_conn() as conn:
            conn.execute("DELETE FROM wallet_gift_codes WHERE id=?", (code_id,))


    def redeem_wallet_gift_code(self, user_tg_id: int, code: str) -> dict:
        from datetime import datetime, timezone
        code_hash = self._wallet_gift_code_hash(code)
        with self._get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM wallet_gift_codes WHERE code_hash=?", (code_hash,)).fetchone()
            if not row or not row["is_active"]:
                raise ValueError("کد هدیه نامعتبر یا غیرفعال است")
            if row["expires_at"]:
                try:
                    exp = datetime.fromisoformat(str(row["expires_at"]).replace("Z", "+00:00"))
                    if exp.tzinfo is None:
                        exp = exp.replace(tzinfo=timezone.utc)
                    if exp <= datetime.now(timezone.utc):
                        conn.execute("UPDATE wallet_gift_codes SET is_active=0 WHERE id=?", (row["id"],))
                        raise ValueError("اعتبار این کد هدیه تمام شده است")
                except ValueError:
                    raise
                except Exception:
                    pass
            if row["used_count"] >= row["max_uses"]:
                conn.execute("UPDATE wallet_gift_codes SET is_active=0 WHERE id=?", (row["id"],))
                raise ValueError("ظرفیت استفاده از این کد هدیه تمام شده است")
            already = conn.execute(
                "SELECT 1 FROM wallet_gift_redemptions WHERE gift_code_id=? AND user_id=?",
                (row["id"], user_tg_id),
            ).fetchone()
            if already:
                raise ValueError("این کد هدیه را قبلاً استفاده کرده‌ای")
            cur = conn.execute(
                "UPDATE wallet_gift_codes SET used_count=used_count+1, is_active=CASE WHEN used_count+1>=max_uses THEN 0 ELSE is_active END WHERE id=? AND is_active=1 AND used_count<max_uses",
                (row["id"],),
            )
            if cur.rowcount != 1:
                raise ValueError("کد هدیه هم‌زمان توسط کاربر دیگری مصرف شد؛ دوباره امتحان کن")
            conn.execute(
                "INSERT INTO wallet_gift_redemptions(gift_code_id,user_id,amount) VALUES(?,?,?)",
                (row["id"], user_tg_id, row["amount"]),
            )
            with _wallet_tag(conn, user_tg_id, "gift_code", "استفاده از گیفت‌کد"):
                conn.execute(
                    "UPDATE users SET referral_credit=MAX(referral_credit+?, MIN(referral_credit,0)) WHERE telegram_id=?",
                    (row["amount"], user_tg_id),
                )
            new_balance = conn.execute("SELECT referral_credit FROM users WHERE telegram_id=?", (user_tg_id,)).fetchone()["referral_credit"]
            return {"amount": row["amount"], "new_balance": new_balance, "remaining_uses": max(0, row["max_uses"] - row["used_count"] - 1)}


    def create_discount_code(
        self, code: str, percent: int = None, fixed_amount: int = None, max_uses: int = 0,
        expires_at: str = None, source: str = "admin", min_purchase: int = None,
        max_purchase: int = None, product_id: int = None, category_id: int = None,
        per_user_limit: int = None, first_purchase_only: bool = False, audience: str = "all",
        max_discount_amount: int = None, product_ids: list = None,
    ) -> int:
        per_user_limit = int(per_user_limit) if per_user_limit and int(per_user_limit) > 0 else None
        audience = audience if audience in ("all", "normal", "reseller") else "all"
        product_ids_value = json.dumps([int(p) for p in product_ids], ensure_ascii=False) if product_ids else None
        with self._get_conn() as conn:
            cur = conn.execute(
                "INSERT INTO discount_codes (code, percent, fixed_amount, max_uses, expires_at, source, "
                "min_purchase, max_purchase, product_id, category_id, per_user_limit, first_purchase_only, audience, "
                "max_discount_amount, product_ids) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    code.strip().upper(), percent, fixed_amount, max_uses, expires_at, source,
                    min_purchase or None, max_purchase or None, product_id or None, category_id or None,
                    per_user_limit, 1 if first_purchase_only else 0, audience,
                    max_discount_amount or None, product_ids_value,
                ),
            )
            return cur.lastrowid


    def update_discount_code(
        self, code_id: int, min_purchase: int = None, max_purchase: int = None,
        product_id: int = None, category_id: int = None, expires_at: str = None,
        max_discount_amount: int = None, product_ids: list = None,
    ) -> None:
        """ویرایش محدودیت‌های یک کد تخفیف موجود (حداقل/حداکثر خرید، سقف مبلغ
        تخفیف، محصول/دسته‌ی اختصاصی یا چند محصول خاص، تاریخ انقضا). مقادیر
        None یعنی «بدون محدودیت» برای همان فیلد."""
        product_ids_value = json.dumps([int(p) for p in product_ids], ensure_ascii=False) if product_ids else None
        with self._get_conn() as conn:
            conn.execute(
                "UPDATE discount_codes SET min_purchase=?, max_purchase=?, product_id=?, "
                "category_id=?, expires_at=?, max_discount_amount=?, product_ids=? WHERE id=?",
                (
                    min_purchase or None, max_purchase or None, product_id or None, category_id or None,
                    expires_at, max_discount_amount or None, product_ids_value, code_id,
                ),
            )


    def update_discount_code_full(self, code_id: int, **fields) -> None:
        """ویرایش کامل یک کد تخفیف موجود (برای پنل وب). فقط کلیدهای داده‌شده تغییر می‌کنند؛
        used_count و سابقه‌ی مصرف دست‌نخورده می‌ماند. چون اعتبارسنجی کد در هر استفاده از روی
        همین ردیف خوانده می‌شود، تنظیمات جدید از استفاده‌ی بعدی اعمال می‌شود.
        ValueError با پیام فارسی برای ورودی نامعتبر یا کد تکراری."""
        row = self.get_discount_code_by_id(code_id)
        if not row:
            raise ValueError("کد تخفیف پیدا نشد.")
        sets, params = [], []

        def put(col, val):
            sets.append(f"{col}=?")
            params.append(val)

        if "code" in fields:
            new_code = self._normalize_discount_input(fields["code"])
            if not new_code:
                raise ValueError("متن کد نمی‌تواند خالی باشد.")
            with self._get_conn() as conn:
                dup = conn.execute(
                    "SELECT id FROM discount_codes WHERE code COLLATE NOCASE=? AND id<>?", (new_code, code_id)
                ).fetchone()
            if dup:
                raise ValueError("این کد قبلاً وجود دارد.")
            put("code", new_code)
        if "percent" in fields or "fixed_amount" in fields:
            percent = fields.get("percent", row["percent"])
            fixed = fields.get("fixed_amount", row["fixed_amount"])
            percent = int(percent) if percent else None
            fixed = int(fixed) if fixed else None
            if percent and fixed:
                raise ValueError("فقط یکی از «درصد» یا «مبلغ ثابت» را وارد کنید.")
            if not percent and not fixed:
                raise ValueError("درصد یا مبلغ ثابت تخفیف را وارد کنید.")
            if percent and not 1 <= percent <= 100:
                raise ValueError("درصد تخفیف باید بین ۱ تا ۱۰۰ باشد.")
            if fixed and fixed < 1:
                raise ValueError("مبلغ ثابت تخفیف نامعتبر است.")
            put("percent", percent)
            put("fixed_amount", fixed)
        if "max_uses" in fields:
            put("max_uses", max(int(fields["max_uses"] or 0), 0))
        for col in ("max_discount_amount", "min_purchase", "max_purchase", "product_id", "category_id"):
            if col in fields:
                val = int(fields[col]) if fields[col] else None
                put(col, val if val and val > 0 else None)
        if "product_ids" in fields:
            ids = fields["product_ids"]
            put("product_ids", json.dumps([int(x) for x in ids], ensure_ascii=False) if ids else None)
        if "expires_at" in fields:
            put("expires_at", (fields["expires_at"] or None))
        if "per_user_limit" in fields:
            lim = fields["per_user_limit"]
            put("per_user_limit", int(lim) if lim and int(lim) > 0 else None)
        if "first_purchase_only" in fields:
            put("first_purchase_only", 1 if fields["first_purchase_only"] else 0)
        if "audience" in fields:
            put("audience", fields["audience"] if fields["audience"] in ("all", "normal", "reseller") else "all")
        if "is_active" in fields:
            active = 1 if fields["is_active"] else 0
            # فرم ویرایش وضعیت فعلی را هم می‌فرستد؛ فقط تغییر واقعی، تصمیم دستی مدیر حساب می‌شود
            if active != row["is_active"]:
                put("is_active", active)
                put("auto_disabled", 0)
        if not sets:
            return
        params.append(code_id)
        with self._get_conn() as conn:
            conn.execute(f"UPDATE discount_codes SET {', '.join(sets)} WHERE id=?", params)

    @staticmethod
    def _normalize_discount_input(code: str) -> str:
        """Normalize user-typed discount code: drop invisible chars, ASCII digits, uppercase."""
        text = str(code or "")
        for ch in ("\u200c", "\u200d", "\u200e", "\u200f", "\ufeff", "\u00a0"):
            text = text.replace(ch, "")
        text = text.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
        return text.strip().upper()

    def sync_discount_code_states(self) -> None:
        """کد منقضی یا پرشده را غیرفعال می‌کند؛ اگر دوباره قابل استفاده شد (آزاد شدن یک مصرف
        یا تمدید توسط مدیر) فعالش می‌کند. کدی که مدیر دستی خاموش کرده دست‌نخورده می‌ماند."""
        spent = ("((COALESCE(max_uses,0)>0 AND used_count>=max_uses) "
                 "OR (COALESCE(expires_at,'')<>'' AND expires_at < ?))")
        now = datetime.utcnow().isoformat()
        with self._get_conn() as conn:
            conn.execute(f"UPDATE discount_codes SET is_active=0, auto_disabled=1 WHERE is_active=1 AND {spent}", (now,))
            conn.execute(f"UPDATE discount_codes SET is_active=1, auto_disabled=0 WHERE auto_disabled=1 AND NOT {spent}", (now,))

    def get_discount_code(self, code: str):
        self.sync_discount_code_states()
        raw = str(code or "").strip()
        normalized = self._normalize_discount_input(code)
        if not normalized:
            return None
        with self._get_conn() as conn:
            return conn.execute(
                "SELECT * FROM discount_codes WHERE code COLLATE NOCASE IN (?, ?) "
                "ORDER BY (code=?) DESC LIMIT 1",
                (normalized, raw, normalized),
            ).fetchone()


    def get_discount_code_by_id(self, code_id: int):
        self.sync_discount_code_states()
        with self._get_conn() as conn:
            return conn.execute("SELECT * FROM discount_codes WHERE id=?", (code_id,)).fetchone()


    def list_discount_codes(self, exclude_source: str = None):
        """لیست کدهای تخفیف. exclude_source برای پنهان‌کردن کدهای گروهیِ تک‌کاربره
        (source='bulk_admin') از صفحات مدیریتی که هر کد را با دکمه‌ی جدا نشان
        می‌دهند - چون تعدادشان می‌تواند صدها/هزاران باشد و کیبورد تلگرام را
        بشکند؛ خودِ کدها در دیتابیس و در گزارش‌ها/API دست‌نخورده می‌مانند."""
        self.sync_discount_code_states()
        with self._get_conn() as conn:
            if exclude_source:
                return conn.execute(
                    "SELECT * FROM discount_codes WHERE source IS NOT ? ORDER BY id DESC", (exclude_source,)
                ).fetchall()
            return conn.execute("SELECT * FROM discount_codes ORDER BY id DESC").fetchall()


    def toggle_discount_code(self, code_id: int):
        with self._get_conn() as conn:
            row = conn.execute("SELECT is_active FROM discount_codes WHERE id=?", (code_id,)).fetchone()
            if row:
                conn.execute(
                    "UPDATE discount_codes SET is_active=?, auto_disabled=0 WHERE id=?",
                    (0 if row["is_active"] else 1, code_id),
                )


    def delete_discount_code(self, code_id: int):
        with self._get_conn() as conn:
            conn.execute("DELETE FROM discount_codes WHERE id=?", (code_id,))

    def delete_all_discount_codes(self) -> int:
        with self._get_conn() as conn:
            cur = conn.execute("DELETE FROM discount_codes")
            return cur.rowcount

    def delete_discount_codes_by_category(self, category_id: int | None) -> int:
        with self._get_conn() as conn:
            if category_id is None:
                cur = conn.execute(
                    "DELETE FROM discount_codes WHERE category_id IS NULL OR category_id=0"
                )
            else:
                cur = conn.execute(
                    "DELETE FROM discount_codes WHERE category_id=?", (category_id,)
                )
            return cur.rowcount

    def list_discount_code_sources(self):
        """منابع واقعی تولید کدهای تخفیف، همراه با تعداد هر نوع."""
        with self._get_conn() as conn:
            return conn.execute(
                "SELECT COALESCE(source, 'admin') AS source, COUNT(*) AS count "
                "FROM discount_codes GROUP BY COALESCE(source, 'admin') ORDER BY count DESC, source"
            ).fetchall()

    def delete_discount_codes_by_source(self, source: str) -> int:
        """حذف فقط کدهایی که توسط یک منبع/روش تولید مشخص ساخته شده‌اند."""
        with self._get_conn() as conn:
            cur = conn.execute(
                "DELETE FROM discount_codes WHERE COALESCE(source, 'admin')=?", (source,)
            )
            return cur.rowcount


    def increment_discount_usage(self, code_id: int):
        with self._get_conn() as conn:
            conn.execute("UPDATE discount_codes SET used_count = used_count + 1 WHERE id=?", (code_id,))


    def decrement_discount_usage(self, code_id: int, order_id: int = None):
        with self._get_conn() as conn:
            if order_id is not None:
                conn.execute(
                    "DELETE FROM discount_redemptions WHERE code_id=? AND order_id=?", (code_id, order_id)
                )
            conn.execute(
                "UPDATE discount_codes SET used_count = MAX(used_count - 1, 0) WHERE id=?", (code_id,)
            )
        self.sync_discount_code_states()


    def claim_discount_use(self, code_id: int, user_id: int) -> bool:
        """مصرف یک بار کد را اتمیک رزرو می‌کند (سقف کلی و سقف هر کاربر)؛ در صورت پر بودن سقف False."""
        with self._get_conn() as conn:
            cur = conn.execute(
                "UPDATE discount_codes SET used_count = used_count + 1 WHERE id=? AND is_active=1 "
                "AND (COALESCE(max_uses, 0) = 0 OR used_count < max_uses) "
                "AND (COALESCE(expires_at, '') = '' OR expires_at >= ?) "
                "AND (COALESCE(per_user_limit, 0) = 0 OR "
                "(SELECT COUNT(*) FROM discount_redemptions WHERE code_id=? AND user_id=?) < per_user_limit)",
                (code_id, datetime.utcnow().isoformat(), code_id, user_id),
            )
            if cur.rowcount == 0:
                return False
            conn.execute(
                "INSERT INTO discount_redemptions (code_id, user_id) VALUES (?, ?)", (code_id, user_id)
            )
        self.sync_discount_code_states()
        return True


    def _discount_user_invalid_reason(self, row, user_id: int):
        keys = row.keys()
        audience = (row["audience"] if "audience" in keys else None) or "all"
        first_only = bool(row["first_purchase_only"]) if "first_purchase_only" in keys else False
        per_user_limit = (row["per_user_limit"] if "per_user_limit" in keys else None) or 0
        with self._get_conn() as conn:
            if audience != "all":
                u = conn.execute(
                    "SELECT is_reseller, reseller_tier FROM users WHERE telegram_id=?", (user_id,)
                ).fetchone()
                is_reseller = bool(u and (u["is_reseller"] or u["reseller_tier"]))
                if audience == "normal" and is_reseller:
                    return "این کد تخفیف فقط برای کاربران عادی معتبر است."
                if audience == "reseller" and not is_reseller:
                    return "این کد تخفیف فقط برای نمایندگان معتبر است."
            if first_only:
                has_order = conn.execute(
                    "SELECT 1 FROM orders WHERE user_id=? AND status IN ('pending','processing','approved') LIMIT 1",
                    (user_id,),
                ).fetchone()
                if has_order:
                    return "این کد تخفیف فقط برای اولین خرید معتبر است."
            if per_user_limit:
                used = conn.execute(
                    "SELECT COUNT(*) c FROM discount_redemptions WHERE code_id=? AND user_id=?",
                    (row["id"], user_id),
                ).fetchone()["c"]
                if used >= per_user_limit:
                    if per_user_limit == 1:
                        return "شما قبلاً از این کد تخفیف استفاده کرده‌اید."
                    return "سقف استفاده‌ی شما از این کد تخفیف تمام شده است."
        return None


    def get_discount_invalid_reason(
        self, row, price: int = None, product_id: int = None, category_id: int = None,
        user_id: int = None,
    ) -> str:
        """اگر کد تخفیف معتبر نباشد، دلیل قابل‌نمایش به کاربر را برمی‌گرداند؛
        اگر معتبر باشد None برمی‌گردد. price/product_id در صورت وجود، شرط‌های
        حداقل/حداکثر خرید و محصول/دسته‌ی اختصاصی را هم چک می‌کنند."""
        if not row:
            return "کد تخفیف یافت نشد."
        if row["max_uses"] and row["used_count"] >= row["max_uses"]:
            return "سقف استفاده از این کد تخفیف تمام شده است."
        expires_at = row["expires_at"] if "expires_at" in row.keys() else None
        if expires_at and datetime.utcnow().isoformat() > expires_at:
            return "این کد تخفیف منقضی شده است."
        if not row["is_active"]:
            return "این کد تخفیف غیرفعال است."

        row_product_id = row["product_id"] if "product_id" in row.keys() else None
        row_category_id = row["category_id"] if "category_id" in row.keys() else None
        row_product_ids_raw = row["product_ids"] if "product_ids" in row.keys() else None
        if row_product_ids_raw:
            try:
                allowed_product_ids = {int(p) for p in json.loads(row_product_ids_raw)}
            except (ValueError, TypeError):
                allowed_product_ids = set()
            if product_id is None or int(product_id) not in allowed_product_ids:
                return "این کد تخفیف فقط برای چند محصول خاص معتبر است."
        elif row_product_id:
            if product_id is None or int(product_id) != int(row_product_id):
                return "این کد تخفیف فقط برای یک محصول خاص معتبر است."
        elif row_category_id:
            effective_cat_id = category_id
            if effective_cat_id is None and product_id is not None:
                product = self.get_product(product_id)
                effective_cat_id = product["category_id"] if product else None
            if effective_cat_id is None or int(effective_cat_id) != int(row_category_id):
                return "این کد تخفیف فقط برای یک دسته‌بندی خاص معتبر است."

        min_purchase = row["min_purchase"] if "min_purchase" in row.keys() else None
        max_purchase = row["max_purchase"] if "max_purchase" in row.keys() else None
        if price is not None:
            if min_purchase and price < min_purchase:
                return f"حداقل مبلغ خرید برای این کد {min_purchase:,} تومان است."
            if max_purchase and price > max_purchase:
                return f"این کد فقط برای خریدهای تا سقف {max_purchase:,} تومان معتبر است."
        if user_id is not None:
            return self._discount_user_invalid_reason(row, int(user_id))
        return None


    def is_discount_code_valid(
        self, row, price: int = None, product_id: int = None, category_id: int = None, user_id: int = None,
    ) -> bool:
        return self.get_discount_invalid_reason(row, price, product_id, category_id, user_id) is None


    def compute_discount_amount(self, row, price: int) -> int:
        if row["percent"]:
            amount = (price * row["percent"]) // 100
            max_discount_amount = row["max_discount_amount"] if "max_discount_amount" in row.keys() else None
            if max_discount_amount:
                amount = min(amount, max_discount_amount)
            return min(amount, price)
        if row["fixed_amount"]:
            return min(row["fixed_amount"], price)
        return 0


    def get_discount_product_ids(self, row) -> list:
        """لیست شناسه‌ی محصولاتِ حالت «چند محصول خاص» یک کد تخفیف (ستون
        product_ids، JSON)؛ اگر تنظیم نشده باشد لیست خالی برمی‌گرداند."""
        raw = row["product_ids"] if "product_ids" in row.keys() else None
        if not raw:
            return []
        try:
            return [int(p) for p in json.loads(raw)]
        except (ValueError, TypeError):
            return []


    def get_discount_product_names(self, row) -> list:
        names = []
        for pid in self.get_discount_product_ids(row):
            product = self.get_product(pid)
            if product:
                names.append(product["name"])
        return names

    # -----------------------------------------------------------------------
    # شارژ کیف پول
    # -----------------------------------------------------------------------


    def create_topup(self, user_tg_id: int, amount: int) -> int:
        with self._get_conn() as conn:
            cur = conn.execute(
                "INSERT INTO wallet_topups (user_id, amount, status) VALUES (?, ?, 'pending')",
                (user_tg_id, amount),
            )
            return cur.lastrowid


    def set_topup_receipt(self, topup_id: int, file_id: str, receipt_type: str = "photo"):
        with self._get_conn() as conn:
            conn.execute(
                "UPDATE wallet_topups SET receipt_file_id=?, receipt_type=? WHERE id=?",
                (file_id, receipt_type, topup_id),
            )


    def set_topup_receipt_ai_note(self, topup_id: int, note: Optional[str]):
        """معادل set_order_receipt_ai_note برای درخواست‌های شارژ کیف پول."""
        with self._get_conn() as conn:
            conn.execute(
                "UPDATE wallet_topups SET receipt_ai_note=? WHERE id=?",
                (note, topup_id),
            )


    # -----------------------------------------------------------------------
    # تشخیص رسید جعلی/تکراری با هوش مصنوعی (receipt_ai_check.py)
    # -----------------------------------------------------------------------

    _RECEIPT_HARD_CLOSE_REASONS = ("fake",)

    @classmethod
    def _receipt_reuse_is_soft(cls, prior_status, close_reason) -> bool:
        """استفاده‌ی دوباره از رسید وقتی «نرم» است که رکورد قبلی منقضی شده، خودِ کاربر
        لغوش کرده، ادمین یا سیستم خودکار رد کرده باشد (هر دو ممکن است اشتباه کرده باشند)؛
        در این حالت رسید دوباره کامل بررسی می‌شود ولی صرفِ تکراری بودن رد قطعی نیست.
        فقط رسیدی که ادمین به‌عنوان جعلی علامت زده هرگز نرم نیست."""
        if prior_status == "expired":
            return True
        if prior_status == "rejected":
            return (close_reason or "") not in cls._RECEIPT_HARD_CLOSE_REASONS
        return False

    def _find_receipt_reuse(self, conn, column: str, value: str, ref_kind: str, ref_id: int, bank_key: str = None):
        """رکورد قبلیِ دیگری با همین هش/شماره مرجع؛ رکوردِ تاییدنشده/فعال بر رد/منقضی‌شده ارجحیت دارد."""
        rows = conn.execute(
            f"SELECT h.*, CASE h.ref_kind WHEN 'order' THEN o.status ELSE t.status END AS prior_status, "
            f"CASE h.ref_kind WHEN 'order' THEN o.close_reason ELSE t.close_reason END AS prior_close_reason "
            f"FROM receipt_hashes h "
            f"LEFT JOIN orders o ON h.ref_kind='order' AND o.id=h.ref_id "
            f"LEFT JOIN wallet_topups t ON h.ref_kind<>'order' AND t.id=h.ref_id "
            f"WHERE h.{column}=? AND NOT (h.ref_kind=? AND h.ref_id=?) ORDER BY h.id",
            (value, ref_kind, ref_id),
        ).fetchall()
        if bank_key:
            rows = [r for r in rows if not r["bank_key"] or r["bank_key"] == bank_key]
        if not rows:
            return None
        for row in rows:
            if not self._receipt_reuse_is_soft(row["prior_status"], row["prior_close_reason"]):
                return {**dict(row), "soft": False}
        return {**dict(rows[0]), "soft": True}


    def claim_receipt_hash(self, file_hash: str, ref_kind: str, ref_id: int, phash: str = None):
        """هش رسید را اتمیک ثبت می‌کند و رکورد قبلیِ دیگر با همین هش را (اگر بود) برمی‌گرداند."""
        with self._get_conn() as conn:
            found = self._find_receipt_reuse(conn, "file_hash", file_hash, ref_kind, ref_id)
            conn.execute(
                "INSERT OR IGNORE INTO receipt_hashes (file_hash, ref_kind, ref_id, phash) VALUES (?, ?, ?, ?)",
                (file_hash, ref_kind, ref_id, phash or None),
            )
            return found


    def claim_receipt_ref(self, ref_number: str, file_hash: str, ref_kind: str, ref_id: int, bank_key: str = None):
        """شماره مرجع را اتمیک روی رکورد همین رسید ثبت می‌کند و رکورد قبلیِ دیگر با همین شماره را برمی‌گرداند."""
        if not ref_number:
            return None
        with self._get_conn() as conn:
            found = self._find_receipt_reuse(conn, "ref_number", ref_number, ref_kind, ref_id, bank_key)
            conn.execute(
                "INSERT OR IGNORE INTO receipt_hashes (file_hash, ref_kind, ref_id) VALUES (?, ?, ?)",
                (file_hash, ref_kind, ref_id),
            )
            conn.execute(
                "UPDATE receipt_hashes SET ref_number=?, bank_key=? WHERE file_hash=? AND ref_kind=? AND ref_id=?",
                (ref_number, bank_key or None, file_hash, ref_kind, ref_id),
            )
            return found


    def get_receipt_card_candidates(self, since_utc_iso: str) -> list:
        """کارت‌هایی که پس از since جایگزین شده‌اند + همه‌ی کارت‌های جدول card_to_card_cards."""
        try:
            since = datetime.fromisoformat(str(since_utc_iso))
        except (TypeError, ValueError):
            since = datetime.utcnow() - timedelta(hours=24)
        try:
            history = json.loads(self.get_setting("card_number_history", "") or "[]")
        except ValueError:
            history = []
        cards = []
        for item in history:
            try:
                until = datetime.fromisoformat(str(item.get("until")))
            except (TypeError, ValueError, AttributeError):
                continue
            if until >= since and item.get("card"):
                cards.append(str(item["card"]))
        try:
            with self._get_conn() as conn:
                rows = conn.execute("SELECT card_number FROM card_to_card_cards").fetchall()
                rows2 = conn.execute("SELECT card_number FROM payment_cards").fetchall()
            cards.extend(str(r["card_number"]) for r in [*rows, *rows2] if r["card_number"])
        except sqlite3.Error:
            pass
        return list(dict.fromkeys(cards))


    def find_receipt_phash_candidates(self, ref_kind: str, ref_id: int):
        """همه‌ی رسیدهای قبلی که phash دارند (برای مقایسه‌ی فاصله‌ی همینگ در
        پایتون - چون فاصله‌ی همینگ را نمی‌شود مستقیم توی SQL محاسبه کرد).
        ردیف‌های خودِ همین ref_kind/ref_id حذف شده‌اند."""
        with self._get_conn() as conn:
            return conn.execute(
                "SELECT * FROM receipt_hashes WHERE phash IS NOT NULL AND phash<>'' "
                "AND NOT (ref_kind=? AND ref_id=?) ORDER BY id DESC LIMIT 500",
                (ref_kind, ref_id),
            ).fetchall()

    def _mark_receipt_decision(self, conn, ref_kind: str, ref_id: int, decision: str):
        """تصمیم نهایی (تایید/رد) یک سفارش/شارژ را روی ردیف بازخورد رسید ثبت
        می‌کند تا دقت هر مدل با داده‌ی واقعی سنجیده شود. رد خودکارِ خود سیستم
        با برچسب auto_rejected جدا نگه داشته می‌شود چون تصمیم انسانی نیست.
        بدون ردیف بازخورد (پرداخت‌های غیررسیدی) اثری ندارد و هرگز خطا نمی‌دهد."""
        try:
            conn.execute(
                "UPDATE receipt_ai_feedback SET "
                "final_decision=CASE WHEN ?='rejected' AND auto_rejected=1 THEN 'auto_rejected' ELSE ? END, "
                "decided_at=? WHERE ref_kind=? AND ref_id=? AND final_decision IS NULL",
                (decision, decision, datetime.utcnow().isoformat(), ref_kind, ref_id),
            )
        except Exception:  # intentional broad catch: feedback logging must never block an approve/reject
            pass


    def record_receipt_ai_feedback(self, ref_kind: str, ref_id: int, user_id, votes: list, fields: dict,
                                   bank_key: str, ref_number: str, risk_score: int,
                                   weighted_score: float, auto_rejected: bool):
        """رأی هر مدل، وضعیت اجماع فیلدها و امتیازها را برای یک رسید ذخیره
        می‌کند؛ تصمیم ادمین بعداً توسط approve/reject روی همین ردیف می‌نشیند."""
        import json as _json
        with self._get_conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO receipt_ai_feedback (ref_kind, ref_id, user_id, votes_json, fields_json, "
                "bank_key, ref_number, risk_score, weighted_score, auto_rejected) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (ref_kind, ref_id, user_id, _json.dumps(votes, ensure_ascii=False),
                 _json.dumps(fields, ensure_ascii=False), bank_key or None, ref_number or None,
                 int(risk_score or 0), float(weighted_score or 0), 1 if auto_rejected else 0),
            )


    def get_receipt_feedback_labeled(self, limit: int = 2000):
        """جدیدترین رسیدهایی که ادمین درباره‌شان تصمیم نهایی گرفته (approved/rejected)."""
        with self._get_conn() as conn:
            return conn.execute(
                "SELECT ref_kind, ref_id, votes_json, weighted_score, final_decision FROM receipt_ai_feedback "
                "WHERE final_decision IN ('approved','rejected') ORDER BY id DESC LIMIT ?",
                (int(limit),),
            ).fetchall()


    def get_receipt_feedback_counts(self) -> dict:
        with self._get_conn() as conn:
            rows = conn.execute(
                "SELECT COALESCE(final_decision,'pending') AS d, COUNT(*) AS n FROM receipt_ai_feedback GROUP BY d"
            ).fetchall()
        return {r["d"]: int(r["n"]) for r in rows}


    def get_receipt_bank_ref_samples(self, bank_key: str, limit: int = 300) -> list:
        """شماره‌های پیگیریِ رسیدهای تاییدشده‌ی یک بانک/اپ، برای یادگیری الگوی طول/پیشوند."""
        if not bank_key:
            return []
        with self._get_conn() as conn:
            rows = conn.execute(
                "SELECT ref_number FROM receipt_ai_feedback WHERE bank_key=? AND final_decision='approved' "
                "AND ref_number IS NOT NULL AND ref_number<>'' ORDER BY id DESC LIMIT ?",
                (bank_key, int(limit)),
            ).fetchall()
        return [r["ref_number"] for r in rows]


    def get_receipt_behavior(self, ref_kind: str, ref_id: int) -> dict:
        """سیگنال‌های رفتاری صاحب رسید: سن اکانت، سابقه‌ی خرید/رد، و زمان ساخت
        سفارش (فقط برای سفارش؛ شارژ کیف پول هنگام ارسال رسید ساخته می‌شود)."""
        table = "orders" if ref_kind == "order" else "wallet_topups"
        with self._get_conn() as conn:
            ref = conn.execute(f"SELECT user_id, created_at FROM {table} WHERE id=?", (ref_id,)).fetchone()
            if not ref:
                return {}
            uid = ref["user_id"]
            user = conn.execute("SELECT joined_at FROM users WHERE telegram_id=?", (uid,)).fetchone()
            approved = conn.execute(
                "SELECT (SELECT COUNT(*) FROM orders WHERE user_id=? AND status='approved' AND id<>?) + "
                "(SELECT COUNT(*) FROM wallet_topups WHERE user_id=? AND status='approved' AND id<>?)",
                (uid, ref_id if ref_kind == "order" else -1, uid, ref_id if ref_kind != "order" else -1),
            ).fetchone()[0]
            rejected = conn.execute(
                "SELECT (SELECT COUNT(*) FROM orders WHERE user_id=? AND status='rejected' AND id<>?) + "
                "(SELECT COUNT(*) FROM wallet_topups WHERE user_id=? AND status='rejected' AND id<>?)",
                (uid, ref_id if ref_kind == "order" else -1, uid, ref_id if ref_kind != "order" else -1),
            ).fetchone()[0]
            ai_rejected = conn.execute(
                "SELECT COUNT(*) FROM receipt_ai_feedback WHERE user_id=? AND auto_rejected=1 "
                "AND NOT (ref_kind=? AND ref_id=?)",
                (uid, ref_kind, ref_id),
            ).fetchone()[0]
        return {
            "user_id": uid,
            "joined_at": user["joined_at"] if user else None,
            "ref_created_at": ref["created_at"] if ref_kind == "order" else None,
            "approved_count": int(approved or 0),
            "rejected_count": int(rejected or 0),
            "ai_rejected_count": int(ai_rejected or 0),
        }


    def set_topup_admin_message(self, topup_id: int, admin_chat_id: int, admin_message_id: int):
        with self._get_conn() as conn:
            conn.execute(
                "UPDATE wallet_topups SET admin_chat_id=?, admin_message_id=? WHERE id=?",
                (admin_chat_id, admin_message_id, topup_id),
            )


    def get_topup(self, topup_id: int):
        with self._get_conn() as conn:
            return conn.execute("SELECT * FROM wallet_topups WHERE id=?", (topup_id,)).fetchone()


    def get_latest_pending_topup_awaiting_receipt(self, user_tg_id: int):
        """آخرین درخواست شارژ کیف‌پول این کاربر که هنوز pending است و رسیدی
        برایش ثبت نشده - برای fallback بازیابی رسیدهایی که FSM state‌شان گم شده."""
        with self._get_conn() as conn:
            return conn.execute(
                "SELECT * FROM wallet_topups WHERE user_id=? AND status='pending' "
                "AND receipt_file_id IS NULL "
                "AND NOT EXISTS (SELECT 1 FROM crypto_invoices ci WHERE ci.kind='wallet_topup' AND ci.ref_id=wallet_topups.id) "
                "ORDER BY id DESC LIMIT 1",
                (user_tg_id,),
            ).fetchone()


    def approve_topup(self, topup_id: int) -> bool:
        """تایید شارژ کیف پول و اعمال کش‌بک یک‌باره در صورت فعال بودن."""
        topup = self.get_topup(topup_id)
        if not topup:
            return False
        percent = max(0, min(int(self.get_setting("topup_cashback_percent", "0") or 0), 100))
        cashback = (int(topup["amount"] or 0) * percent) // 100
        with self._get_conn() as conn:
            cur = conn.execute(
                "UPDATE wallet_topups SET status='approved', updated_at=?, cashback_paid=1, cashback_amount=? "
                "WHERE id=? AND status='pending'",
                (datetime.utcnow().isoformat(), cashback, topup_id),
            )
            if cur.rowcount == 0:
                return False
            self._mark_receipt_decision(conn, "topup", topup_id, "approved")
            with _wallet_tag(conn, topup["user_id"], "topup", f"شارژ کیف پول #{topup_id}"):
                conn.execute(
                    "UPDATE users SET referral_credit=MAX(referral_credit + ?, MIN(referral_credit,0)) WHERE telegram_id=?",
                    (int(topup["amount"]) + cashback, topup["user_id"]),
                )
        try:
            info = self.reward_referrer_on_topup(topup["user_id"], int(topup["amount"] or 0))
        except Exception:
            info = None
        if info:
            with self._get_conn() as conn:
                conn.execute(
                    "UPDATE wallet_topups SET referral_reward_amount=?, referral_reward_to=? WHERE id=?",
                    (int(info[0]), int(info[1]), topup_id),
                )
        return True


    def get_topup_referral_reward(self, topup_id: int):
        """(مبلغ، معرف) پورسانت شارژ یا None."""
        with self._get_conn() as conn:
            row = conn.execute(
                "SELECT referral_reward_amount, referral_reward_to FROM wallet_topups WHERE id=?", (topup_id,),
            ).fetchone()
        if row and row["referral_reward_to"] and int(row["referral_reward_amount"] or 0) > 0:
            return int(row["referral_reward_amount"]), int(row["referral_reward_to"])
        return None


    def get_topup_cashback(self, topup_id: int) -> int:
        with self._get_conn() as conn:
            row = conn.execute("SELECT cashback_amount FROM wallet_topups WHERE id=?", (topup_id,)).fetchone()
        return int(row["cashback_amount"] or 0) if row else 0


    def reject_topup(self, topup_id: int, reason: str = "") -> bool:
        """فقط topup pending را رد می‌کند (نه processing/approved)."""
        with self._get_conn() as conn:
            cur = conn.execute(
                "UPDATE wallet_topups SET status='rejected', close_reason=?, updated_at=? WHERE id=? AND status='pending'",
                (reason or "", datetime.utcnow().isoformat(), topup_id),
            )
            if cur.rowcount and reason != "user_cancel":
                self._mark_receipt_decision(conn, "topup", topup_id, "rejected")
            return cur.rowcount > 0


    def get_topups_by_status(self, status: str, limit: int = 200):
        with self._get_conn() as conn:
            return conn.execute(
                "SELECT * FROM wallet_topups WHERE status=? ORDER BY id DESC LIMIT ?", (status, limit)
            ).fetchall()


    _PENDING_TOPUPS_WHERE = (
        "t.status='pending' "
        "AND ((t.receipt_file_id IS NOT NULL AND t.receipt_file_id != '') OR (NOT EXISTS (SELECT 1 FROM crypto_invoices ci WHERE ci.kind='wallet_topup' AND ci.ref_id=t.id) "
        "AND NOT EXISTS (SELECT 1 FROM abangateway_invoices gi WHERE gi.kind='wallet_topup' AND gi.ref_id=t.id AND gi.status IN ('new','pending')) "
        "AND NOT EXISTS (SELECT 1 FROM blupal_invoices gi WHERE gi.kind='wallet_topup' AND gi.ref_id=t.id AND gi.status IN ('new','pending')) "
        "AND NOT EXISTS (SELECT 1 FROM noapay_invoices gi WHERE gi.kind='wallet_topup' AND gi.ref_id=t.id AND gi.status IN ('new','pending')) "
        "AND NOT EXISTS (SELECT 1 FROM extra_gateway_invoices gi WHERE gi.kind='wallet_topup' AND gi.ref_id=t.id AND gi.status IN ('new','pending')) "
        "AND NOT EXISTS (SELECT 1 FROM custom_gateway_invoices gi WHERE gi.kind='wallet_topup' AND gi.ref_id=t.id AND gi.status IN ('new','pending')) "
        "AND NOT EXISTS (SELECT 1 FROM card_to_card_invoices gi WHERE gi.kind='wallet_topup' AND gi.ref_id=t.id AND gi.status='pending'))) "
    )

    def get_pending_topups(self):
        """شارژهای نیازمند بررسی دستی؛ شارژهای دارای فاکتور کریپتو، یا فاکتور فعال
        new/pending نزد یک درگاه «تایید آنی» دیگر (آبان‌گیت‌وی/بلوپال/نوپی/درگاه
        سفارشی/کارت‌به‌کارت خودکار)، اینجا نمی‌آیند - رجوع به توضیح get_pending_orders."""
        with self._get_conn() as conn:
            return conn.execute(
                "SELECT t.* FROM wallet_topups t WHERE " + self._PENDING_TOPUPS_WHERE + " ORDER BY t.id"
            ).fetchall()


    def count_pending_topups(self) -> int:
        with self._get_read_conn() as conn:
            return conn.execute(
                "SELECT COUNT(*) FROM wallet_topups t WHERE " + self._PENDING_TOPUPS_WHERE
            ).fetchone()[0]

    # -----------------------------------------------------------------------
    # ثبت‌نام بات‌های نمایندگی (فقط در دیتابیس بات اصلی معنا دارد)
    # -----------------------------------------------------------------------


    @staticmethod
    def _db_now() -> str:
        return datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")


    @staticmethod
    def _db_after_days(days: int):
        if int(days) <= 0:
            return None
        return (datetime.utcnow() + timedelta(days=int(days))).strftime("%Y-%m-%d %H:%M:%S")


    def _grant_coins(self, conn, user_tg_id: int, points: int, expiry_days: int):
        """points و expiry_days باید قبل از باز کردن conn محاسبه شوند."""
        if points <= 0:
            return
        conn.execute("UPDATE users SET score=COALESCE(score,0)+? WHERE telegram_id=?", (int(points), user_tg_id))
        conn.execute(
            "INSERT INTO coin_batches (user_id, amount, remaining, created_at, expires_at) VALUES (?,?,?,?,?)",
            (user_tg_id, int(points), int(points), self._db_now(), self._db_after_days(expiry_days)),
        )


    def add_score(self, user_tg_id: int, points: int = 1) -> int:
        """افزایش اتمیک سکه؛ مقدار منفی مجاز نیست."""
        if self.get_setting("score_enabled", "1") != "1" or points <= 0:
            return self.get_user_score(user_tg_id)
        expiry_days = self.get_coin_settings()["expiry_days"]
        with self._get_conn() as conn:
            self._grant_coins(conn, user_tg_id, int(points), expiry_days)
            row = conn.execute("SELECT COALESCE(score,0) score FROM users WHERE telegram_id=?", (user_tg_id,)).fetchone()
        return int(row["score"]) if row else 0


    def get_score_points(self, kind: str) -> int:
        """امتیاز هر رویداد (purchase/renewal/referral)؛ با خاموش بودن امتیاز یا مقدار صفر، صفر برمی‌گرداند."""
        if self.get_setting("score_enabled", "1") != "1":
            return 0
        default = {"purchase": 2, "renewal": 1, "referral": 1}.get(kind, 0)
        try:
            return max(0, min(int(self.get_setting(f"score_{kind}_points", str(default)) or 0), 1000))
        except (TypeError, ValueError):
            return default


    def _award_order_score(self, conn, order_id: int, points: int, expiry_days: int = 0):
        """points و expiry_days باید قبل از باز کردن conn محاسبه شوند؛ get_setting داخل قفل _get_conn ممکن است deadlock بدهد."""
        self._count_product_discount_use(conn, order_id)
        if points > 0:
            row = conn.execute("SELECT user_id FROM orders WHERE id=?", (order_id,)).fetchone()
            if row:
                self._grant_coins(conn, row["user_id"], points, expiry_days)


    @staticmethod
    def _lottery_participant_clause(include_agents: bool, min_coins: int) -> str:
        agent = "" if include_agents else "AND COALESCE(reseller_tier,'') = '' AND COALESCE(inline_reseller_enabled,0)=0"
        return f"is_blocked=0 AND COALESCE(coin_mode,'wallet')='lottery' AND COALESCE(score,0)>={max(1, int(min_coins))} {agent}"


    def get_score_leaderboard(self, limit: int = 10, include_agents: bool = True):
        self.expire_coins()
        clause = self._lottery_participant_clause(include_agents, self.get_coin_settings()["lottery_min"])
        with self._get_conn() as conn:
            return conn.execute(
                "SELECT telegram_id, username, first_name, COALESCE(score,0) score FROM users "
                f"WHERE {clause} ORDER BY score DESC, telegram_id LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()


    def count_score_participants(self, include_agents: bool = True) -> int:
        self.expire_coins()
        clause = self._lottery_participant_clause(include_agents, self.get_coin_settings()["lottery_min"])
        with self._get_conn() as conn:
            row = conn.execute(f"SELECT COUNT(*) c FROM users WHERE {clause}").fetchone()
        return int(row["c"]) if row else 0


    def get_coin_settings(self) -> dict:
        def _int(key, default):
            try:
                return max(0, int(self.get_setting(key, str(default)) or 0))
            except (TypeError, ValueError):
                return default
        return {
            "enabled": self.get_setting("score_enabled", "1") == "1",
            "value": _int("coin_value_toman", 0),
            "convert_min": max(1, _int("coin_convert_min", 1)),
            "convert_max": _int("coin_convert_max", 0),
            "lottery_min": max(1, _int("lottery_min_coins", 1)),
            "expiry_days": min(_int("coin_expiry_days", 7), 3650),
            "wallet_expiry_days": min(_int("coin_wallet_expiry_days", 7), 3650),
        }


    def get_user_coin_mode(self, user_tg_id: int) -> str:
        with self._get_conn() as conn:
            row = conn.execute("SELECT coin_mode FROM users WHERE telegram_id=?", (user_tg_id,)).fetchone()
        return "lottery" if row and row["coin_mode"] == "lottery" else "wallet"


    def set_user_coin_mode(self, user_tg_id: int, mode: str) -> str:
        mode = "lottery" if mode == "lottery" else "wallet"
        with self._get_conn() as conn:
            conn.execute("UPDATE users SET coin_mode=? WHERE telegram_id=?", (mode, user_tg_id))
        return mode


    def convert_coins_to_wallet(self, user_tg_id: int, coins: int) -> dict:
        """تبدیل اتمیک سکه به موجودی کیف پول؛ در خطا ValueError با پیام فارسی می‌دهد."""
        s = self.get_coin_settings()
        coins = int(coins)
        if not s["enabled"]:
            raise ValueError("سیستم سکه غیرفعال است.")
        if s["value"] <= 0:
            raise ValueError("تبدیل سکه به موجودی هنوز فعال نشده است.")
        if coins < s["convert_min"]:
            raise ValueError(f"حداقل تعداد سکه برای تبدیل {s['convert_min']:,} است.")
        if s["convert_max"] and coins > s["convert_max"]:
            raise ValueError(f"حداکثر تعداد سکه برای هر تبدیل {s['convert_max']:,} است.")
        amount = coins * s["value"]
        self.expire_coins(user_tg_id)
        self.expire_wallet_credits(user_tg_id)
        expires_at = self._db_after_days(s["wallet_expiry_days"])
        with self._get_conn() as conn:
            row = conn.execute(
                "SELECT COALESCE(score,0) score, COALESCE(coin_mode,'wallet') coin_mode FROM users WHERE telegram_id=?",
                (user_tg_id,),
            ).fetchone()
            if not row:
                raise ValueError("کاربر پیدا نشد.")
            if row["coin_mode"] != "wallet":
                raise ValueError("برای تبدیل، ابتدا حالت سکه‌ها را روی «تبدیل به کیف پول» بگذارید.")
            if row["score"] < coins:
                raise ValueError("تعداد سکه‌های شما کافی نیست.")
            cur = conn.execute(
                "UPDATE users SET score=score-? WHERE telegram_id=? AND COALESCE(score,0)>=?",
                (coins, user_tg_id, coins),
            )
            if cur.rowcount == 0:
                raise ValueError("تعداد سکه‌های شما کافی نیست.")
            self._consume_coin_batches(conn, user_tg_id, coins)
            with _wallet_tag(conn, user_tg_id, "coin_convert", f"تبدیل {coins:,} سکه"):
                conn.execute(
                    "UPDATE users SET referral_credit=MAX(COALESCE(referral_credit,0)+?, MIN(COALESCE(referral_credit,0),0)) WHERE telegram_id=?",
                    (amount, user_tg_id),
                )
            tx_id = conn.execute("SELECT COALESCE(MAX(id),0) FROM wallet_transactions WHERE user_id=?", (user_tg_id,)).fetchone()[0]
            conn.execute(
                "INSERT INTO coin_wallet_credits (user_id, amount, remaining, tx_id, created_at, expires_at) VALUES (?,?,?,?,?,?)",
                (user_tg_id, amount, amount, int(tx_id), self._db_now(), expires_at),
            )
        return {"coins": coins, "amount": amount, "coins_left": int(row["score"]) - coins, "expires_at": expires_at}


    @staticmethod
    def _consume_coin_batches(conn, user_tg_id: int, coins: int):
        need = int(coins)
        rows = conn.execute(
            "SELECT id, remaining FROM coin_batches WHERE user_id=? AND remaining>0 "
            "ORDER BY (expires_at IS NULL), expires_at, id",
            (user_tg_id,),
        ).fetchall()
        for r in rows:
            if need <= 0:
                break
            take = min(need, int(r["remaining"]))
            conn.execute("UPDATE coin_batches SET remaining=remaining-? WHERE id=?", (take, r["id"]))
            need -= take


    def expire_coins(self, user_tg_id: int = None) -> list:
        """سکه‌های منقضی‌شده را کم می‌کند و [(user_id, تعداد)] برمی‌گرداند؛ سکه‌ی بدون دسته (قدیمی) از همین لحظه مهلت می‌گیرد."""
        now = self._db_now()
        expiry_days = self.get_coin_settings()["expiry_days"]
        user_filter = "" if user_tg_id is None else "AND u.telegram_id=?"
        params = () if user_tg_id is None else (user_tg_id,)
        expired = []
        with self._get_conn() as conn:
            orphans = conn.execute(
                "SELECT u.telegram_id uid, COALESCE(u.score,0) - COALESCE((SELECT SUM(b.remaining) FROM coin_batches b WHERE b.user_id=u.telegram_id),0) diff "
                "FROM users u WHERE COALESCE(u.score,0)>0 "
                "AND COALESCE(u.score,0) > COALESCE((SELECT SUM(b.remaining) FROM coin_batches b WHERE b.user_id=u.telegram_id),0) "
                f"{user_filter}",
                params,
            ).fetchall()
            for o in orphans:
                conn.execute(
                    "INSERT INTO coin_batches (user_id, amount, remaining, created_at, expires_at) VALUES (?,?,?,?,?)",
                    (o["uid"], o["diff"], o["diff"], now, self._db_after_days(expiry_days)),
                )
            due_filter = "" if user_tg_id is None else "AND user_id=?"
            due = conn.execute(
                "SELECT id, user_id, remaining FROM coin_batches WHERE remaining>0 AND expires_at IS NOT NULL AND expires_at<=? "
                f"{due_filter}",
                (now,) + params,
            ).fetchall()
            totals = {}
            for d in due:
                totals[d["user_id"]] = totals.get(d["user_id"], 0) + int(d["remaining"])
                conn.execute("UPDATE coin_batches SET remaining=0 WHERE id=?", (d["id"],))
            for uid, total in totals.items():
                conn.execute("UPDATE users SET score=MAX(COALESCE(score,0)-?,0) WHERE telegram_id=?", (total, uid))
                expired.append((uid, total))
        return expired


    @staticmethod
    def _sync_wallet_credits(conn, user_tg_id: int):
        """برداشت‌های کیف پول را از دفتر تراکنش‌ها روی موجودی حاصل از سکه اعمال می‌کند؛ اول موجودی زودتر منقضی‌شونده خرج می‌شود."""
        row = conn.execute("SELECT COALESCE(coin_credit_synced_tx,0) FROM users WHERE telegram_id=?", (user_tg_id,)).fetchone()
        synced = int(row[0]) if row else 0
        txs = conn.execute(
            "SELECT id, delta, created_at FROM wallet_transactions WHERE user_id=? AND id>? AND delta<0 "
            "AND COALESCE(kind,'')<>'coin_expire' ORDER BY id",
            (user_tg_id, synced),
        ).fetchall()
        for tx in txs:
            need = -int(tx["delta"])
            credits = conn.execute(
                "SELECT id, remaining FROM coin_wallet_credits WHERE user_id=? AND remaining>0 AND tx_id<? "
                "AND (expires_at IS NULL OR expires_at>=?) ORDER BY (expires_at IS NULL), expires_at, id",
                (user_tg_id, tx["id"], tx["created_at"]),
            ).fetchall()
            for c in credits:
                if need <= 0:
                    break
                take = min(need, int(c["remaining"]))
                conn.execute("UPDATE coin_wallet_credits SET remaining=remaining-? WHERE id=?", (take, c["id"]))
                need -= take
        last = conn.execute("SELECT COALESCE(MAX(id),0) FROM wallet_transactions WHERE user_id=?", (user_tg_id,)).fetchone()[0]
        conn.execute("UPDATE users SET coin_credit_synced_tx=? WHERE telegram_id=?", (int(last), user_tg_id))


    def expire_wallet_credits(self, user_tg_id: int = None) -> list:
        """موجودی منقضی‌شده‌ی حاصل از تبدیل سکه را از کیف پول کم می‌کند و [(user_id, مبلغ)] برمی‌گرداند."""
        now = self._db_now()
        expired = []
        with self._get_conn() as conn:
            if user_tg_id is None:
                uids = [r[0] for r in conn.execute("SELECT DISTINCT user_id FROM coin_wallet_credits WHERE remaining>0").fetchall()]
            else:
                uids = [user_tg_id]
            for uid in uids:
                if not conn.execute("SELECT 1 FROM coin_wallet_credits WHERE user_id=? AND remaining>0 LIMIT 1", (uid,)).fetchone():
                    continue
                self._sync_wallet_credits(conn, uid)
                due = conn.execute(
                    "SELECT id, remaining FROM coin_wallet_credits WHERE user_id=? AND remaining>0 "
                    "AND expires_at IS NOT NULL AND expires_at<=?",
                    (uid, now),
                ).fetchall()
                if not due:
                    continue
                total = sum(int(d["remaining"]) for d in due)
                for d in due:
                    conn.execute("UPDATE coin_wallet_credits SET remaining=0 WHERE id=?", (d["id"],))
                balance = int(conn.execute("SELECT COALESCE(referral_credit,0) FROM users WHERE telegram_id=?", (uid,)).fetchone()[0])
                deduct = min(total, max(balance, 0))
                if deduct > 0:
                    with _wallet_tag(conn, uid, "coin_expire", "انقضای موجودی حاصل از تبدیل سکه"):
                        conn.execute("UPDATE users SET referral_credit=referral_credit-? WHERE telegram_id=?", (deduct, uid))
                    last = conn.execute("SELECT COALESCE(MAX(id),0) FROM wallet_transactions WHERE user_id=?", (uid,)).fetchone()[0]
                    conn.execute("UPDATE users SET coin_credit_synced_tx=? WHERE telegram_id=?", (int(last), uid))
                    expired.append((uid, deduct))
        return expired


    def get_coin_expiry_lines(self, user_tg_id: int, limit: int = 3) -> list:
        """[(تاریخ میلادی, تعداد)] نزدیک‌ترین انقضای سکه‌های کاربر."""
        self.expire_coins(user_tg_id)
        with self._get_conn() as conn:
            rows = conn.execute(
                "SELECT date(expires_at) d, SUM(remaining) n FROM coin_batches WHERE user_id=? AND remaining>0 "
                "AND expires_at IS NOT NULL GROUP BY d ORDER BY d LIMIT ?",
                (user_tg_id, int(limit)),
            ).fetchall()
        return [(r["d"], int(r["n"])) for r in rows]


    def get_wallet_credit_expiry_lines(self, user_tg_id: int, limit: int = 3) -> list:
        """[(تاریخ میلادی, مبلغ)] نزدیک‌ترین انقضای موجودی حاصل از سکه."""
        self.expire_wallet_credits(user_tg_id)
        with self._get_conn() as conn:
            balance = conn.execute("SELECT COALESCE(referral_credit,0) FROM users WHERE telegram_id=?", (user_tg_id,)).fetchone()
            rows = conn.execute(
                "SELECT date(expires_at) d, SUM(remaining) n FROM coin_wallet_credits WHERE user_id=? AND remaining>0 "
                "AND expires_at IS NOT NULL GROUP BY d ORDER BY d LIMIT ?",
                (user_tg_id, int(limit)),
            ).fetchall()
        cap = max(int(balance[0]), 0) if balance else 0
        lines = []
        for r in rows:
            amount = min(int(r["n"]), cap)
            cap -= amount
            if amount > 0:
                lines.append((r["d"], amount))
        return lines


    def get_cashback_totals(self) -> dict:
        with self._get_conn() as conn:
            renewal = conn.execute(
                "SELECT COALESCE(SUM(cashback_amount),0) t, COUNT(*) c FROM orders WHERE cashback_paid=1 AND COALESCE(cashback_amount,0)>0"
            ).fetchone()
            topup = conn.execute(
                "SELECT COALESCE(SUM(cashback_amount),0) t, COUNT(*) c FROM wallet_topups WHERE cashback_paid=1 AND COALESCE(cashback_amount,0)>0"
            ).fetchone()
        return {
            "renewal_total": int(renewal["t"]), "renewal_count": int(renewal["c"]),
            "topup_total": int(topup["t"]), "topup_count": int(topup["c"]),
        }


    def get_user_score(self, user_tg_id: int) -> int:
        self.expire_coins(user_tg_id)
        with self._get_conn() as conn:
            row = conn.execute("SELECT COALESCE(score,0) score FROM users WHERE telegram_id=?", (user_tg_id,)).fetchone()
        return int(row["score"]) if row else 0


    def get_lottery_settings(self) -> dict:
        raw = self.get_setting("lottery_prizes", "50000,30000,20000") or ""
        prizes = []
        for part in raw.split(","):
            try:
                value = int(part.strip())
                if value > 0:
                    prizes.append(value)
            except (TypeError, ValueError):
                pass
        prizes = (prizes + [50000, 30000, 20000])[:3]
        return {
            "enabled": self.get_setting("lottery_enabled", "1") == "1",
            "score_enabled": self.get_setting("score_enabled", "1") == "1",
            "agent_enabled": self.get_setting("lottery_agent_enabled", "0") == "1",
            "prize_type": self.get_setting("lottery_prize_type", "wallet") or "wallet",
            "prizes": prizes,
            "discount_expiry_hours": max(1, int(self.get_setting("lottery_discount_expiry_hours", "24") or 24)),
            "report_chat_id": self.get_setting("lottery_report_chat_id", "") or "",
            "min_coins": self.get_coin_settings()["lottery_min"],
        }


    def list_lottery_logs(self, limit: int = 10):
        with self._get_conn() as conn:
            return conn.execute("SELECT * FROM lottery_log ORDER BY id DESC LIMIT ?", (max(1, int(limit)),)).fetchall()


    def run_lottery_once(self, lottery_date: str = None) -> dict:
        """سه نفر اول را به‌صورت اتمیک انتخاب و سکه‌ی همه‌ی شرکت‌کنندگان را صفر می‌کند.
        INSERT UNIQUE روی lottery_date مانع اجرای دوباره در چند worker/process است."""
        from datetime import date as _date
        lottery_date = lottery_date or _date.today().isoformat()
        settings = self.get_lottery_settings()
        if not settings["enabled"] or not settings["score_enabled"]:
            return {"status": "disabled", "winners": [], "prizes": settings["prizes"]}
        self.expire_coins()
        import json as _json
        with self._get_conn() as conn:
            exists = conn.execute("SELECT id FROM lottery_log WHERE lottery_date=?", (lottery_date,)).fetchone()
            if exists:
                return {"status": "already_done", "winners": [], "prizes": settings["prizes"]}
            participant_clause = self._lottery_participant_clause(settings["agent_enabled"], settings["min_coins"])
            sql = f"SELECT telegram_id, username, first_name, COALESCE(score,0) score FROM users WHERE {participant_clause} ORDER BY score DESC, RANDOM() LIMIT 3"
            rows = conn.execute(sql).fetchall()
            winners = []
            for idx, row in enumerate(rows, 1):
                winners.append({"rank": idx, "user_id": int(row["telegram_id"]), "username": row["username"], "first_name": row["first_name"], "score": int(row["score"]), "prize": int(settings["prizes"][idx-1])})
            if not winners:
                return {"status": "no_winners", "winners": [], "prizes": settings["prizes"]}
            # ابتدا لاگ یکتا ثبت می‌شود تا دو پردازش همزمان نتوانند جایزه بدهند.‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
            conn.execute(
                "INSERT INTO lottery_log(lottery_date,winners_json,prize_type,prizes_json) VALUES(?,?,?,?)",
                (lottery_date, _json.dumps(winners, ensure_ascii=False), settings["prize_type"], _json.dumps(settings["prizes"]))
            )
            for winner in winners:
                if settings["prize_type"] == "wallet":
                    with _wallet_tag(conn, winner["user_id"], "lottery", "جایزه‌ی قرعه‌کشی"):
                        conn.execute("UPDATE users SET referral_credit=MAX(COALESCE(referral_credit,0)+?, MIN(COALESCE(referral_credit,0),0)) WHERE telegram_id=?", (winner["prize"], winner["user_id"]))
            conn.execute(
                f"UPDATE coin_batches SET remaining=0 WHERE remaining>0 AND user_id IN (SELECT telegram_id FROM users WHERE {participant_clause})"
            )
            conn.execute(f"UPDATE users SET score=0 WHERE {participant_clause}")
        # کد تخفیف خارج از transaction اصلی ساخته می‌شود؛ لاگ و صفرشدن امتیاز از قبل قطعی است.
        if settings["prize_type"] == "discount":
            for winner in winners:
                expires = (datetime.utcnow() + timedelta(hours=settings["discount_expiry_hours"])).isoformat()
                code = f"NIGHT{winner['user_id']}{secrets.randbelow(900000)+100000}"
                try:
                    self.create_discount_code(code, percent=winner["prize"], max_uses=1, expires_at=expires, source="lottery")
                    winner["code"] = code
                    winner["expires_at"] = expires
                except Exception:
                    winner["code"] = None
        return {"status": "completed", "winners": winners, "prizes": settings["prizes"], "prize_type": settings["prize_type"]}

    # -----------------------------------------------------------------------
    # گردونه شانس
    # -----------------------------------------------------------------------


    def _seed_wheel_prizes(self, conn):
        """مهاجرت یک‌باره: تنظیمات قدیمی گردونه (درصد برد کلی + لیست درصدهای تخفیف) به
        ردیف‌های wheel_prizes تبدیل می‌شود؛ شانس کل برد بین جوایز تخفیف تقسیم می‌شود."""
        def _setting(key, default):
            row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            return row["value"] if row and row["value"] is not None else default

        if _setting("wheel_prizes_seeded", "") == "1":
            return
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('wheel_prizes_seeded', '1')")
        if conn.execute("SELECT 1 FROM wheel_prizes LIMIT 1").fetchone() is not None:
            return
        try:
            win = float(_setting("wheel_win_percent", "10") or 0)
        except ValueError:
            win = 0.0
        percents = [int(p) for p in (_setting("wheel_prizes", "10,20,30,50") or "").split(",") if p.strip().isdigit()]
        if not percents or win <= 0:
            return
        each = round(min(win, 100.0) / len(percents), 2)
        for idx, percent in enumerate(percents):
            conn.execute(
                "INSERT INTO wheel_prizes (kind, title, chance, discount_percent, is_active, sort_order) "
                "VALUES ('discount', ?, ?, ?, 1, ?)",
                (f"کد تخفیف {percent}٪", each, percent, idx),
            )

    def get_wheel_settings(self) -> dict:
        rows = self.list_wheel_prizes(active_only=True)
        return {
            "enabled": self.get_setting("wheel_enabled", "1") == "1",
            "win_percent": int(round(sum(r["chance"] for r in rows))),
            "prizes": [int(r["discount_percent"]) for r in rows if r["kind"] == "discount" and r["discount_percent"]],
            "expiry_hours": int(self.get_setting("wheel_code_expiry_hours", "24") or 24),
            "cooldown_hours": int(self.get_setting("wheel_cooldown_hours", "24") or 24),
        }

    def list_wheel_prizes(self, active_only: bool = False):
        q = "SELECT * FROM wheel_prizes"
        if active_only:
            q += " WHERE is_active=1"
        q += " ORDER BY sort_order, id"
        with self._get_conn() as conn:
            return conn.execute(q).fetchall()

    def get_wheel_prize(self, prize_id: int):
        with self._get_conn() as conn:
            return conn.execute("SELECT * FROM wheel_prizes WHERE id=?", (prize_id,)).fetchone()

    def wheel_chance_total(self, exclude_id: int = None) -> float:
        with self._get_conn() as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(chance), 0) AS t FROM wheel_prizes WHERE is_active=1 AND id != ?",
                (exclude_id or 0,),
            ).fetchone()
        return float(row["t"] or 0)

    def create_wheel_prize(self, kind: str, title: str, chance: float, discount_percent: int = None,
                           name_prefix: str = None, panel_server_id: int = None,
                           volume_mb: int = None, duration_hours: int = None) -> int:
        with self._get_conn() as conn:
            order = conn.execute("SELECT COALESCE(MAX(sort_order), -1) AS m FROM wheel_prizes").fetchone()
            cur = conn.execute(
                "INSERT INTO wheel_prizes (kind, title, chance, discount_percent, name_prefix, panel_server_id, "
                "volume_mb, duration_hours, is_active, sort_order) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
                (kind, title, chance, discount_percent, name_prefix, panel_server_id,
                 volume_mb, duration_hours, order["m"] + 1),
            )
            return cur.lastrowid

    def update_wheel_prize(self, prize_id: int, **fields) -> None:
        allowed = {"title", "chance", "is_active"}
        sets, values = [], []
        for key, value in fields.items():
            if key in allowed:
                sets.append(f"{key}=?")
                values.append(value)
        if not sets:
            return
        values.append(prize_id)
        with self._get_conn() as conn:
            conn.execute(f"UPDATE wheel_prizes SET {', '.join(sets)} WHERE id=?", values)

    def delete_wheel_prize(self, prize_id: int) -> None:
        with self._get_conn() as conn:
            conn.execute("DELETE FROM wheel_prizes WHERE id=?", (prize_id,))

    def pick_wheel_prize(self, allow_config: bool = True):
        """یک جایزه‌ی فعال را با شانس مستقل خودش انتخاب می‌کند؛ اگر عدد تصادفی به هیچ
        جایزه‌ای نیفتد (مجموع شانس‌ها کمتر از ۱۰۰) None یعنی «باخت»."""
        import random as _random
        rows = [r for r in self.list_wheel_prizes(active_only=True)
                if r["chance"] > 0 and (allow_config or r["kind"] != "config")]
        roll = _random.uniform(0, 100)
        cumulative = 0.0
        for row in rows:
            cumulative += float(row["chance"])
            if roll < cumulative:
                return row
        return None

    def release_wheel_spin(self, user_tg_id: int):
        """اگر ساخت جایزه‌ی کانفیگ شکست خورد، چرخش کاربر برگردانده می‌شود تا دوباره بتواند بچرخاند."""
        with self._get_conn() as conn:
            conn.execute("UPDATE users SET last_wheel_spin_at=NULL WHERE telegram_id=?", (user_tg_id,))


    def set_wheel_prizes(self, prizes: list):
        """به‌روزرسانی جوایز تخفیف گردونه در جدول wheel_prizes براساس لیست درصدهای تخفیف.
        شانس کل برد (wheel_win_percent) بین جوایز تقسیم می‌شود."""
        win_percent = float(self.get_setting("wheel_win_percent", "10") or 10)
        win_percent = min(max(win_percent, 0.0), 100.0)
        
        if not prizes:
            # اگر لیست خالی است، همه‌ی جوایز تخفیف را غیرفعال می‌کنیم
            with self._get_conn() as conn:
                conn.execute("UPDATE wheel_prizes SET is_active=0 WHERE kind='discount'")
            return
        
        # محاسبه شانس هر جایزه (تقسیم مساوی شانس کل بین تعداد جوایز)
        chance_per_prize = round(win_percent / len(prizes), 2)
        
        with self._get_conn() as conn:
            # ابتدا همه‌ی جوایز تخفیف فعلی را غیرفعال می‌کنیم
            conn.execute("UPDATE wheel_prizes SET is_active=0 WHERE kind='discount'")
            
            # سپس برای هر درصد تخفیف، یک جایزه می‌سازیم یا به‌روز می‌کنیم
            for idx, discount_percent in enumerate(prizes):
                title = f"کد تخفیف {discount_percent}٪"
                
                # بررسی می‌کنیم آیا جایزه‌ای با همین درصد تخفیف وجود دارد
                existing = conn.execute(
                    "SELECT id FROM wheel_prizes WHERE kind='discount' AND discount_percent=?",
                    (discount_percent,)
                ).fetchone()
                
                if existing:
                    # به‌روزرسانی جایزه موجود
                    conn.execute(
                        "UPDATE wheel_prizes SET title=?, chance=?, is_active=1, sort_order=? WHERE id=?",
                        (title, chance_per_prize, idx, existing["id"])
                    )
                else:
                    # ساخت جایزه جدید
                    conn.execute(
                        "INSERT INTO wheel_prizes (kind, title, chance, discount_percent, is_active, sort_order) "
                        "VALUES ('discount', ?, ?, ?, 1, ?)",
                        (title, chance_per_prize, discount_percent, idx)
                    )
        
        # ذخیره‌ی نسخه‌ی قدیمی برای سازگاری با کد قدیمی (اگر نیاز باشد)
        self.set_setting("wheel_prizes", ",".join(str(p) for p in prizes))


    def can_spin_wheel(self, user_tg_id: int):
        """برمی‌گرداند (True, None) اگر مجاز به چرخش باشد، وگرنه (False, ساعات باقی‌مانده)."""
        cooldown_hours = int(self.get_setting("wheel_cooldown_hours", "24") or 24)
        with self._get_conn() as conn:
            row = conn.execute(
                "SELECT last_wheel_spin_at FROM users WHERE telegram_id=?", (user_tg_id,)
            ).fetchone()
        if not row or not row["last_wheel_spin_at"]:
            return True, None
        last_spin = datetime.fromisoformat(row["last_wheel_spin_at"])
        elapsed = datetime.utcnow() - last_spin
        remaining = cooldown_hours - (elapsed.total_seconds() / 3600)
        if remaining <= 0:
            return True, None
        return False, remaining


    def record_wheel_spin(self, user_tg_id: int):
        with self._get_conn() as conn:
            conn.execute(
                "UPDATE users SET last_wheel_spin_at=? WHERE telegram_id=?",
                (datetime.utcnow().isoformat(), user_tg_id),
            )


    def _create_unique_discount_code(self, prefix: str, user_tg_id: int, **kwargs) -> str:
        """کد تخفیف با پسوند تصادفی می‌سازد و در صورت برخورد با کد تکراری دوباره تلاش می‌کند."""
        last_exc = None
        for attempt in range(8):
            width = 4 if attempt < 2 else 6
            code = f"{prefix}{user_tg_id}{secrets.randbelow(9 * 10 ** (width - 1)) + 10 ** (width - 1)}"
            if self.get_discount_code(code):
                continue
            try:
                self.create_discount_code(code, **kwargs)
                return code
            except sqlite3.IntegrityError as exc:
                last_exc = exc
        raise last_exc or RuntimeError("ساخت کد تخفیف یکتا ناموفق بود.")

    def generate_wheel_prize_code(self, user_tg_id: int, percent: int) -> tuple:
        """یک کد تخفیف یکبارمصرف با تاریخ انقضا برای برنده‌ی گردونه می‌سازد و برمی‌گرداند (code, expires_at)."""
        settings = self.get_wheel_settings()
        expires_at = (datetime.utcnow() + timedelta(hours=settings["expiry_hours"])).isoformat()
        code = self._create_unique_discount_code(
            "LUCKY", user_tg_id, percent=percent, max_uses=1, expires_at=expires_at, source="wheel"
        )
        return code, expires_at

    def generate_bulk_discount_codes(
        self, user_ids: list, percent: int = None, fixed_amount: int = None, expires_at: str = None,
    ) -> list:
        """برای هر کاربر در user_ids یک کد تخفیف یکبارمصرف و یکتا می‌سازد (کد تخفیف
        گروهی بر اساس فیلتر، پنل مدیریت). هر کد فقط برای همان کاربر و فقط یک‌بار
        قابل استفاده است (max_uses=1, per_user_limit=1). خروجی: [(user_id, code), ...]
        - user_id هایی که به هر دلیل کد برایشان ساخته نشد (برخورد نام تصادفی پس از
        چند تلاش) در خروجی نمی‌آیند."""
        results = []
        for uid in user_ids:
            code = None
            for _ in range(5):
                candidate = f"BULK{uid}{secrets.randbelow(9000) + 1000}"
                if not self.get_discount_code(candidate):
                    code = candidate
                    break
            if not code:
                continue
            self.create_discount_code(
                code, percent=percent, fixed_amount=fixed_amount, max_uses=1,
                expires_at=expires_at, source="bulk_admin", per_user_limit=1,
            )
            results.append((uid, code))
        return results

    # -----------------------------------------------------------------------
    # یادآوری اتمام سرویس + کد تخفیف تشویقی تمدید
    # -----------------------------------------------------------------------


    def generate_renewal_discount_code(self, user_tg_id: int) -> tuple:
        """یک کد تخفیف یکبارمصرف و محدود به زمان برای یادآوری تمدید سرویس کاربر می‌سازد.
        خروجی: (code, expires_at, percent, expiry_hours)"""
        settings = self.get_renewal_settings()
        expires_at = (datetime.utcnow() + timedelta(hours=settings["discount_expiry_hours"])).isoformat()
        code = self._create_unique_discount_code(
            "RENEW", user_tg_id, percent=settings["discount_percent"], max_uses=1,
            expires_at=expires_at, source="renewal_reminder",
        )
        return code, expires_at, settings["discount_percent"], settings["discount_expiry_hours"]

    # -----------------------------------------------------------------------
    # یادآوری اتمام حجم + کد تخفیف تشویقی تمدید (مستقل از یادآوری تاریخ انقضا)
    # -----------------------------------------------------------------------


    def generate_volume_discount_code(self, user_tg_id: int) -> tuple:
        """یک کد تخفیف یکبارمصرف و محدود به زمان برای یادآوری اتمام حجم کاربر می‌سازد.
        خروجی: (code, expires_at, percent, expiry_hours)"""
        settings = self.get_volume_reminder_settings()
        expires_at = (datetime.utcnow() + timedelta(hours=settings["discount_expiry_hours"])).isoformat()
        code = self._create_unique_discount_code(
            "VOLUME", user_tg_id, percent=settings["discount_percent"], max_uses=1,
            expires_at=expires_at, source="volume_reminder",
        )
        return code, expires_at, settings["discount_percent"], settings["discount_expiry_hours"]

    # -----------------------------------------------------------------------
    # پیش‌بینی ریزش و پیشنهاد تمدید شخصی
    # -----------------------------------------------------------------------


    def get_churn_settings(self) -> dict:
        return {
            "enabled": self.get_setting("churn_offer_enabled", "0") == "1",
            "ai_enabled": self.get_setting("churn_offer_ai_enabled", "1") == "1",
            "min_score": max(1, min(int(self.get_setting("churn_offer_min_score", "60") or 60), 100)),
            "discount_percent": max(0, min(int(self.get_setting("churn_offer_discount_percent", "15") or 15), 100)),
            "max_discount_percent": max(0, min(int(self.get_setting("churn_offer_max_discount_percent", "25") or 25), 100)),
            "discount_expiry_hours": max(1, int(self.get_setting("churn_offer_expiry_hours", "72") or 72)),
            "cooldown_days": max(1, int(self.get_setting("churn_offer_cooldown_days", "30") or 30)),
            "max_per_run": max(1, int(self.get_setting("churn_offer_max_per_run", "20") or 20)),
            "default_cycle_days": max(7, int(self.get_setting("churn_offer_default_cycle_days", "30") or 30)),
        }


    def _ensure_churn_offers_table(self, conn):
        conn.execute(
            "CREATE TABLE IF NOT EXISTS churn_offers ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, score REAL, "
            "code TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP)"
        )
        existing = {r[1] for r in conn.execute("PRAGMA table_info(churn_offers)").fetchall()}
        for column, ddl in (("action", "TEXT"), ("reason", "TEXT"), ("ai", "INTEGER DEFAULT 0"), ("discount_percent", "INTEGER")):
            if column not in existing:
                conn.execute(f"ALTER TABLE churn_offers ADD COLUMN {column} {ddl}")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_churn_offers_user ON churn_offers(user_id, created_at)")


    def get_churn_candidates(self, cooldown_days: int, default_cycle_days: int, limit: int = 200) -> list:
        """کاربران دارای حداقل یک خرید تاییدشده که از ۹۰٪ فاصله‌ی معمول خریدهای خودشان بیشتر گذشته،
        در بازه‌ی cooldown پیشنهاد نگرفته‌اند و در ۳ روز اخیر هم AI آن‌ها را «بدون اقدام» ارزیابی نکرده است،
        به‌ترتیب بیشترین نسبت تأخیر."""
        with self._get_conn() as conn:
            self._ensure_churn_offers_table(conn)
            rows = conn.execute(
                "SELECT o.user_id AS user_id, COUNT(*) AS orders_count, "
                "julianday('now') - julianday(MAX(o.created_at)) AS days_since_last, "
                "CASE WHEN COUNT(*) > 1 THEN (julianday(MAX(o.created_at)) - julianday(MIN(o.created_at))) / (COUNT(*) - 1) "
                "ELSE ? END AS avg_interval_days, "
                "(SELECT p.name FROM orders o2 JOIN products p ON p.id = o2.product_id "
                " WHERE o2.user_id = o.user_id AND o2.status='approved' ORDER BY o2.created_at DESC, o2.id DESC LIMIT 1) AS last_product "
                "FROM orders o JOIN users u ON u.telegram_id = o.user_id "
                "WHERE o.status='approved' AND u.is_blocked=0 "
                "AND NOT EXISTS (SELECT 1 FROM churn_offers c WHERE c.user_id = o.user_id AND ("
                "  (COALESCE(c.action, 'offer') != 'skip' AND datetime(c.created_at) >= datetime('now', ?)) "
                "  OR (c.action = 'skip' AND datetime(c.created_at) >= datetime('now', '-3 days')))) "
                "GROUP BY o.user_id "
                "HAVING days_since_last >= 0.9 * MAX(avg_interval_days, 7) "
                "ORDER BY days_since_last / MAX(avg_interval_days, 7) DESC LIMIT ?",
                (float(default_cycle_days), f"-{int(cooldown_days)} days", int(limit)),
            ).fetchall()
            return [dict(r) for r in rows]


    def get_churn_user_facts(self, user_tg_id: int) -> dict:
        """داده‌های واقعیِ کاربر برای ارزیابی AI: تاریخچه‌ی خرید، حساسیت به تخفیف، کیف پول، تیکت و پیشنهادهای قبلی."""
        with self._get_conn() as conn:
            self._ensure_churn_offers_table(conn)
            orders = conn.execute(
                "SELECT o.created_at AS at, p.name AS product, COALESCE(o.final_price, o.base_price, p.price) AS price, "
                "CASE WHEN o.discount_code_id IS NOT NULL THEN 1 ELSE 0 END AS used_discount "
                "FROM orders o JOIN products p ON p.id = o.product_id "
                "WHERE o.user_id=? AND o.status='approved' ORDER BY o.created_at DESC, o.id DESC LIMIT 10",
                (user_tg_id,),
            ).fetchall()
            totals = conn.execute(
                "SELECT COUNT(*) AS n, COALESCE(SUM(COALESCE(final_price, base_price, 0)), 0) AS spent, "
                "COALESCE(SUM(CASE WHEN discount_code_id IS NOT NULL THEN 1 ELSE 0 END), 0) AS discounted "
                "FROM orders WHERE user_id=? AND status='approved'",
                (user_tg_id,),
            ).fetchone()
            tickets = conn.execute(
                "SELECT COUNT(*) AS n FROM tickets WHERE user_id=? AND datetime(created_at) >= datetime('now', '-90 days')",
                (user_tg_id,),
            ).fetchone()
            previous = conn.execute(
                "SELECT c.created_at AS at, c.discount_percent AS percent, "
                "(SELECT d.used_count FROM discount_codes d WHERE d.code = c.code) AS used "
                "FROM churn_offers c WHERE c.user_id=? AND COALESCE(c.action, 'offer') = 'offer' "
                "ORDER BY c.id DESC LIMIT 3",
                (user_tg_id,),
            ).fetchall()
        return {
            "orders": [dict(r) for r in orders],
            "orders_total": totals["n"],
            "total_spent": totals["spent"],
            "orders_with_discount": totals["discounted"],
            "tickets_90d": tickets["n"],
            "wallet_balance": self.get_wallet_credit(user_tg_id),
            "previous_offers": [dict(r) for r in previous],
        }


    def get_user_subscription_links(self, user_tg_id: int, limit: int = 5) -> list:
        """لینک Subscription سرویس‌های کاربر (انبار کانفیگ و کانفیگ‌های پنلی)، جدیدترین‌ها اول."""
        with self._get_conn() as conn:
            stock = conn.execute(
                "SELECT link FROM configs WHERE assigned_user_id=? AND is_used=1 "
                "AND link IS NOT NULL AND TRIM(link) != '' ORDER BY id DESC LIMIT ?",
                (user_tg_id, limit),
            ).fetchall()
            panel = conn.execute(
                "SELECT subscription_url AS link FROM custom_configs WHERE user_id=? AND source != 'test' "
                "AND subscription_url IS NOT NULL AND TRIM(subscription_url) != '' ORDER BY id DESC LIMIT ?",
                (user_tg_id, limit),
            ).fetchall()
        return [r["link"] for r in list(panel) + list(stock)][:limit]


    def record_churn_offer(
        self, user_tg_id: int, score: float, code: str = None, action: str = "offer",
        reason: str = "", ai: bool = False, discount_percent: int = None,
    ):
        with self._get_conn() as conn:
            self._ensure_churn_offers_table(conn)
            conn.execute(
                "INSERT INTO churn_offers (user_id, score, code, action, reason, ai, discount_percent) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (user_tg_id, float(score), code, action, (reason or "")[:500], 1 if ai else 0, discount_percent),
            )


    def generate_churn_discount_code(self, user_tg_id: int, percent: int = None, expiry_hours: int = None) -> tuple:
        """یک کد تخفیف یکبارمصرف و محدود به زمان برای پیشنهاد بازگشت کاربر در خطر ریزش.
        percent و expiry_hours اختیاری‌اند (پیشنهاد AI)؛ پیش‌فرض از تنظیمات خوانده می‌شود.
        خروجی: (code, expires_at, percent, expiry_hours)"""
        settings = self.get_churn_settings()
        percent = settings["discount_percent"] if percent is None else int(percent)
        expiry_hours = settings["discount_expiry_hours"] if expiry_hours is None else int(expiry_hours)
        expires_at = (datetime.utcnow() + timedelta(hours=expiry_hours)).isoformat()
        code = self._create_unique_discount_code(
            "BACK", user_tg_id, percent=percent, max_uses=1, expires_at=expires_at,
            source="churn_offer", per_user_limit=1,
        )
        return code, expires_at, percent, expiry_hours

    # -----------------------------------------------------------------------
    # هشدار اتصال / عدم‌اتصال به کانفیگ
    #
    # چون هیچ‌کدام از پنل‌های VPN پشتیبانی‌شده وضعیت «آنلاین/آفلاین لحظه‌ای»
    # واقعی (handshake) را گزارش نمی‌کنند، «اتصال» از روی تغییر مصرف
    # (used_bytes) تشخیص داده می‌شود: اولین باری که مصرف سرویس از صفر (یا از
    # آستانه‌ی تنظیم‌شده) بیشتر شود، یعنی کاربر متصل شده. «عدم‌اتصال» یعنی بعد
    # از N ساعت از لحظه‌ی فعال‌سازی (assigned_at برای انبار کانفیگ،
    # created_at برای کانفیگ‌های ساخته‌شده مستقیم روی پنل)، مصرف هنوز به
    # آستانه نرسیده. متن پیام‌ها را ادمین تعیین می‌کند و می‌تواند از
    # placeholder های {used_gb} و {threshold_gb} استفاده کند.
    # -----------------------------------------------------------------------


    def get_early_full_renewal_discount_settings(self) -> dict:
        return {
            "enabled": self.get_setting("early_renewal_discount_enabled", "0") == "1",
            "days_before": int(self.get_setting("early_renewal_discount_days", "5") or 5),
            "percent": int(self.get_setting("early_renewal_discount_percent", "10") or 10),
        }


    def set_early_full_renewal_discount_settings(self, enabled: bool, days_before: int, percent: int):
        self.set_setting("early_renewal_discount_enabled", "1" if enabled else "0")
        self.set_setting("early_renewal_discount_days", str(int(days_before)))
        self.set_setting("early_renewal_discount_percent", str(int(percent)))

    # -----------------------------------------------------------------------
    # چت پشتیبانی (مینی‌اپ + بات، یکپارچه)
    # -----------------------------------------------------------------------

#‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
# 		   		 		  	 	 		 		   		  	 	 		 			  		 				 			  	 
