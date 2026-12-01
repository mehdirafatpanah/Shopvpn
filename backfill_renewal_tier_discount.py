"""Refund missed reseller-tier discount on past full renewals. Dry-run unless --apply."""
import argparse
import sqlite3
import sys

from database import Database
from config import DB_PATH


def candidates(db_path, since):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        return conn.execute(
            "SELECT id, user_id, base_price, created_at FROM orders "
            "WHERE is_renewal=1 AND renewal_mode='full' AND status='approved' "
            "AND COALESCE(tier_discount_amount,0)=0 AND COALESCE(base_price,0)>0 "
            "AND date(created_at)>=date(?) ORDER BY id",
            (since,),
        ).fetchall()
    finally:
        conn.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DB_PATH)
    ap.add_argument("--since", required=True, help="YYYY-MM-DD, first date the bug existed")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    db = Database(args.db)
    total = 0
    for o in candidates(args.db, args.since):
        info = db.get_tier_price_info(o["user_id"], int(o["base_price"]), 1)
        amount = int(info["amount"])
        if amount <= 0:
            continue
        total += amount
        print(f"order #{o['id']} user {o['user_id']} base {o['base_price']} pct {info['percent']} refund {amount}")
        if args.apply:
            with db._get_conn() as conn:
                cur = conn.execute(
                    "UPDATE orders SET tier_discount_amount=? WHERE id=? AND COALESCE(tier_discount_amount,0)=0",
                    (amount, o["id"]),
                )
                if cur.rowcount != 1:
                    continue
            db.add_wallet_credit(o["user_id"], amount, kind="refund", note=f"tier discount refund order #{o['id']}")
    print(("applied" if args.apply else "dry-run") + f" total {total}")


if __name__ == "__main__":
    sys.exit(main())
