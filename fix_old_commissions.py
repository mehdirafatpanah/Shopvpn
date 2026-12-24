# -*- coding: utf-8 -*-
"""جبران کارمزدهای واریزنشده‌ی نماینده‌های کمیسیونی.

اول فقط گزارش می‌دهد و چیزی را تغییر نمی‌دهد:
    python3 fix_old_commissions.py
بعد از بررسی گزارش، واریز واقعی:
    python3 fix_old_commissions.py --apply
فقط یک نماینده:           --owner 123456
تاریخ شروع دستی (میلادی): --since 2026-10-01
"""
import argparse
import re

from config import DB_PATH
from database import Database


def _ts(value) -> str:
    return str(value or "").replace("T", " ")[:19]


def activation_date(conn, owner_id: int) -> str:
    """زودترین تاریخ تایید نمایندگی کمیسیونی؛ خالی اگر معلوم نباشد."""
    queries = (
        "SELECT MIN(updated_at) FROM commission_reseller_requests WHERE user_id=? AND status='approved'",
        "SELECT MIN(r.updated_at) FROM reseller_tier_requests r JOIN reseller_tiers t ON t.code=r.tier_code "
        "WHERE r.user_id=? AND r.status='approved' AND t.model='commission'",
        "SELECT MIN(r.updated_at) FROM reseller_requests r JOIN reseller_tiers t ON t.code=r.tier_code "
        "WHERE r.user_id=? AND r.status='completed' AND t.model='commission'",
    )
    dates = [_ts(conn.execute(q, (owner_id,)).fetchone()[0]) for q in queries]
    return min((d for d in dates if d), default="")


def purchases_of(conn, buyer_id: int) -> list:
    """همه‌ی خریدهای تسویه‌شده‌ی مشتری: (تاریخ، مبلغ پایه، مبالغ ممکن، عنوان)."""
    items = []
    for o in conn.execute(
        "SELECT * FROM orders WHERE user_id=? AND status='approved' AND lootbox_type_id IS NULL", (buyer_id,)
    ).fetchall():
        base = int(o["base_price"] or o["final_price"] or 0)
        if base <= 0:
            continue
        amounts = {base, int(o["final_price"] or 0)}
        product = conn.execute("SELECT price FROM products WHERE id=?", (o["product_id"],)).fetchone()
        if product:
            amounts.add(int(product["price"] or 0))
        items.append((_ts(o["updated_at"] or o["created_at"]), base, amounts, f"سفارش #{o['id']}"))
    # تمدید خودکار سفارش ندارد و مبلغش فقط در تاریخچه‌ی سرویس است.
    for h in conn.execute(
        "SELECT h.* FROM custom_config_history h JOIN custom_configs c ON c.id=h.custom_config_id "
        "WHERE c.user_id=? AND h.event_type='auto_renew'", (buyer_id,)
    ).fetchall():
        match = re.search(r"—\s*([\d,]+)\s*تومان", h["detail"] or "")
        if match:
            amount = int(match.group(1).replace(",", ""))
            items.append((_ts(h["created_at"]), amount, {amount}, "تمدید خودکار"))
    return sorted(items, key=lambda item: item[0])


def unpaid_for(db, owner_id: int, since: str) -> list:
    with db._get_conn() as conn:
        buyers = [r["telegram_id"] for r in conn.execute(
            "SELECT telegram_id FROM users WHERE owner_reseller_id=? "
            "OR (owner_reseller_id IS NULL AND referred_by=?)", (owner_id, owner_id)
        ).fetchall()]
        result = []
        for buyer in buyers:
            if buyer == owner_id:
                continue
            items = purchases_of(conn, buyer)
            paid = [r["paid_amount"] for r in conn.execute(
                "SELECT paid_amount FROM reseller_inline_commission_log WHERE owner_reseller_id=? AND buyer_id=?",
                (owner_id, buyer),
            ).fetchall()]
            leftover = 0
            for amount in paid:
                for index, item in enumerate(items):
                    if amount in item[2]:
                        del items[index]
                        break
                else:
                    leftover += 1
            # محافظه‌کارانه: هر کارمزدِ ثبت‌شده‌ی بدون تطبیق هم یک خرید را «پرداخت‌شده» حساب می‌کند.
            items = items[leftover:]
            result += [(buyer, date, base, label) for date, base, _, label in items if date >= since]
    return result


def run(db, apply: bool = False, owner: int = None, since: str = "") -> int:
    default_percent = int(db.get_setting("reseller_inline_commission_percent", "10") or 0)
    total = 0
    for reseller in db.list_inline_resellers():
        owner_id = reseller["telegram_id"]
        if owner and owner_id != owner:
            continue
        with db._get_conn() as conn:
            start = since or activation_date(conn, owner_id)
            row = conn.execute(
                "SELECT inline_reseller_commission_percent FROM users WHERE telegram_id=?", (owner_id,)
            ).fetchone()
        if not start:
            print(f"⚠️ {owner_id}: تاریخ فعال‌سازی معلوم نیست؛ با --owner {owner_id} --since YYYY-MM-DD اجرا کنید.")
            continue
        percent = row[0] if row and row[0] is not None else default_percent
        rows = [(b, d, a, label, a * int(percent) // 100) for b, d, a, label in unpaid_for(db, owner_id, start)]
        rows = [r for r in rows if r[4] > 0]
        if not rows:
            continue
        subtotal = sum(r[4] for r in rows)
        total += subtotal
        print(f"\nنماینده {owner_id} | {percent}٪ | از {start} | {len(rows)} خرید | {subtotal:,} تومان")
        for buyer, date, amount, label, commission in rows:
            print(f"  {date[:10]}  مشتری {buyer}  {label}  مبلغ {amount:,}  کارمزد {commission:,}")
            if apply:
                db.add_wallet_credit(owner_id, commission, "reseller_commission", f"جبران کارمزد - {label}")
                with db._get_conn() as conn:
                    conn.execute(
                        "INSERT INTO reseller_inline_commission_log "
                        "(owner_reseller_id, buyer_id, paid_amount, commission_amount) VALUES (?, ?, ?, ?)",
                        (owner_id, buyer, amount, commission),
                    )
    print(f"\nجمع کل: {total:,} تومان — {'واریز شد ✅' if apply else 'فقط گزارش؛ برای واریز --apply بزنید'}")
    return total


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--owner", type=int)
    parser.add_argument("--since", default="")
    args = parser.parse_args()
    run(Database(DB_PATH), apply=args.apply, owner=args.owner, since=args.since)


if __name__ == "__main__":
    main()
