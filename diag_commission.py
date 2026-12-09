# -*- coding: utf-8 -*-
"""عیب‌یابی کمیسیون نماینده‌ی کمیسیونی روی دیتابیس واقعی (فقط‌خواندنی، چیزی تغییر نمی‌دهد).

اجرا (روی سرور، کنار main.py):
    python3 diag_commission.py 98188978            # دیتابیس پیش‌فرض bot_database.db
    python3 diag_commission.py 98188978 /path/to/bot_database.db

برای هر مشتریِ نماینده، سفارش‌هایش را می‌خواند و می‌گوید چرا کارمزد واریز نشده است.
"""
import sqlite3
import sys


def main():
    if len(sys.argv) < 2 or not sys.argv[1].lstrip("-").isdigit():
        print(__doc__)
        return
    owner = int(sys.argv[1])
    path = sys.argv[2] if len(sys.argv) > 2 else "bot_database.db"
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row

    def setting(key, default=""):
        try:
            r = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            return r["value"] if r else default
        except sqlite3.Error:
            return default

    u = conn.execute("SELECT * FROM users WHERE telegram_id=?", (owner,)).fetchone()
    if not u:
        print(f"❌ کاربر {owner} در این دیتابیس نیست (دیتابیس درست است؟)")
        return
    print("== نماینده ==")
    print("inline_reseller_enabled      :", u["inline_reseller_enabled"], "  (باید 1 باشد)")
    print("inline_reseller_commission_% :", u["inline_reseller_commission_percent"])
    print("reseller_tier / is_reseller  :", u["reseller_tier"], "/", u["is_reseller"])
    print("reseller_expires_at          :", u["reseller_expires_at"])
    print("referral_credit (کیف پول)     :", u["referral_credit"])
    print("setting reseller_inline_commission_enabled:", setting("reseller_inline_commission_enabled", "1 (پیش‌فرض)"))
    print("setting reseller_inline_commission_percent (سراسری):", setting("reseller_inline_commission_percent", "10 (پیش‌فرض)"))

    logs = conn.execute(
        "SELECT * FROM reseller_inline_commission_log WHERE owner_reseller_id=? ORDER BY id", (owner,)
    ).fetchall()
    print(f"\n== ردیف‌های کارمزد ثبت‌شده: {len(logs)} ==")
    for r in logs[-10:]:
        print(" ", dict(r))

    custs = conn.execute(
        "SELECT * FROM users WHERE owner_reseller_id=? OR (owner_reseller_id IS NULL AND referred_by=?)",
        (owner, owner),
    ).fetchall()
    print(f"\n== مشتریان: {len(custs)} ==")
    for c in custs:
        print(f"\n-- مشتری {c['telegram_id']}  owner_reseller_id={c['owner_reseller_id']}  referred_by={c['referred_by']}")
        orders = conn.execute(
            "SELECT id,status,is_renewal,base_price,wallet_used,final_price,created_at,updated_at,product_id,lootbox_type_id "
            "FROM orders WHERE user_id=? ORDER BY id", (c["telegram_id"],)
        ).fetchall()
        if not orders:
            print("   هیچ سفارشی ندارد  ← کارمزدی هم نباید باشد (اگر مشتری از جای دیگری خریده، آن مسیر را بگو)")
        for o in orders:
            hint = ""
            if o["status"] != "approved":
                hint = f"وضعیت {o['status']}؛ فقط سفارش approved کارمزد دارد"
            elif o["lootbox_type_id"]:
                hint = "خرید صندوق شانس؛ کارمزد ندارد (مسیر approve_lootbox_order)"
            elif not o["base_price"]:
                hint = "base_price صفر/خالی است ← کارمزد صفر محاسبه می‌شود"
            else:
                hit = [l for l in logs if l["buyer_id"] == c["telegram_id"] and l["paid_amount"] == o["base_price"]]
                hint = "کارمزد ثبت شده ✅" if hit else "⚠️ approved و base_price دارد ولی ردیف کارمزد ندارد"
            print(f"   سفارش #{o['id']} {o['status']} renewal={o['is_renewal']} base={o['base_price']} "
                  f"wallet={o['wallet_used']} final={o['final_price']} | {hint}")


if __name__ == "__main__":
    main()
