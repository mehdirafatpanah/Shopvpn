# -*- coding: utf-8 -*-
"""کمیسیون نماینده‌ی برنزی روی خرید مشتریان لینک معرفی/اختصاصی.
اجرا: python -m unittest test_bronze_commission -v"""
import os
import tempfile
import time
import unittest

os.environ.setdefault("BOT_TOKEN", "123:test")
os.environ.setdefault("OWNER_ID", "1")

import config  # noqa: E402

_TMP = tempfile.mkdtemp(prefix="bronze_comm_test_")
config.DB_PATH = os.path.join(_TMP, "bot.db")

from database import Database  # noqa: E402


def make_db():
    db = Database(os.path.join(_TMP, f"t{time.time_ns()}.db"))
    db.init_db(owner_id=1)
    return db


class BronzeCommissionTests(unittest.TestCase):
    def setUp(self):
        self.db = make_db()
        for uid in (100, 200, 300):
            self.db.add_or_update_user(uid, f"u{uid}", f"n{uid}")
        self.db.enable_inline_reseller(100, 25)

    def credit(self, uid):
        return self.db.get_user(uid)["referral_credit"]

    def test_resref_link_pays_on_every_purchase(self):
        self.db.set_owner_reseller_id(200, 100)
        self.db.reward_referrer_if_first_purchase(200, 100000)
        self.db.reward_referrer_if_first_purchase(200, 40000)
        self.assertEqual(self.credit(100), 25000 + 10000)

    def test_regular_ref_link_pays_commission_not_double(self):
        self.db.set_referred_by(200, 100)
        self.db.set_owner_reseller_id(200, 100)
        self.db.reward_referrer_if_first_purchase(200, 100000)
        self.assertEqual(self.credit(100), 25000)
        self.db.reward_referrer_if_first_purchase(200, 100000)
        self.assertEqual(self.credit(100), 50000)

    def test_previously_referred_user_without_owner_label(self):
        self.db.set_referred_by(300, 100)
        self.db.reward_referrer_if_first_purchase(300, 80000)
        self.assertEqual(self.credit(100), 20000)

    def test_stats_count_referred_customers(self):
        self.db.set_referred_by(300, 100)
        self.db.set_owner_reseller_id(200, 100)
        self.assertEqual(self.db.get_inline_reseller_stats(100)["customers"], 2)

    def test_disabled_reseller_gets_nothing(self):
        self.db.set_referred_by(200, 100)
        self.db.disable_inline_reseller(100)
        self.db.reward_referrer_if_first_purchase(200, 100000)
        self.assertEqual(self.credit(100), 10000)

    def test_customer_links_before_reseller_enabled(self):
        """مشتری از لینک استفاده می‌کند قبل از فعال‌شدن نماینده، سپس درخواست تایید می‌شود."""
        # ابتدا: نماینده 100 هنوز فعال نشده‌است، فقط در سیستم موجود است
        # (قبل از تایید درخواست)
        self.db.db.execute(
            "UPDATE users SET inline_reseller_enabled=0 WHERE telegram_id=100"
        )
        self.db.db.commit()
        # مشتری 200 از لینک resref_100 استفاده می‌کند
        self.db.set_owner_reseller_id(200, 100)
        # owner_reseller_id باید تنظیم شده‌باشد، حتی اگر نماینده فعال نشده‌باشد
        user_200 = self.db.get_user(200)
        self.assertEqual(user_200["owner_reseller_id"], 100)
        # حالا درخواست تایید می‌شود و نماینده فعال می‌شود
        self.db.enable_inline_reseller(100, 25)
        # مشتری خریداری می‌کند
        self.db.reward_referrer_if_first_purchase(200, 100000)
        # کمیسیون باید اعمال شده‌باشد
        self.assertEqual(self.credit(100), 25000)


if __name__ == "__main__":
    unittest.main()
