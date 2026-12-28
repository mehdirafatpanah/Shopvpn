import os
import tempfile

from database import Database


def main():
    db = Database(os.path.join(tempfile.mkdtemp(), "t.db"))
    db.init_db(1)
    for uid in (10, 11):
        db.add_or_update_user(uid, "u", "U")
    # Migration/compatibility guard: legacy built-in tiers remain present and usable.
    existing_codes = {t["code"] for t in db.list_reseller_tiers()}
    assert {"bronze", "silver", "gold", "vip"}.issubset(existing_codes)
    silver, vip = db.get_reseller_tier("silver"), db.get_reseller_tier("vip")
    assert silver["cap_discount"] and silver["personal_discount"] and vip["panel_analytics"]

    # A manager-created custom name is a first-class selectable request tier.
    custom = db.create_reseller_tier("سطح اختصاصی مدیر")
    db.update_reseller_tier(custom, is_enabled=1, accepts_new=1, cap_commission=1, commission_min=13)
    assert custom in {t["code"] for t in db.list_reseller_tiers(open_only=True)}
    assert db.get_reseller_tier(custom)["title"] == "سطح اختصاصی مدیر"

    code = db.create_reseller_tier("mix")
    db.update_reseller_tier(code, is_enabled=1, cap_discount=1, permanent_discount_percent=20, commission_min=7)
    assert db.activate_reseller_membership(10, code)["ok"]
    assert db.is_inline_reseller(10)
    assert db.get_tier_price_info(10, 1000)["total_after"] == 800

    store = db.create_reseller_tier("store", "vip")
    db.update_reseller_tier(store, is_enabled=1, cap_commission=1, cap_discount=1, permanent_discount_percent=10)
    assert db.get_reseller_tier(store)["model"] == "volume_credit"
    assert db.activate_reseller_membership(11, store)["ok"]
    assert db.is_inline_reseller(11) and db.is_reseller(11)
    assert db.get_tier_price_info(11, 1000)["total_after"] == 900

    for action in (lambda: db.delete_reseller_tier(code), lambda: db.update_reseller_tier(code, supply_mode="volume_credit")):
        try:
            action()
            raise AssertionError("guard")
        except ValueError:
            pass

    spare = db.create_reseller_tier("spare")
    assert db.delete_reseller_tier(spare)
    try:
        db.delete_reseller_tier("bronze")
        raise AssertionError("builtin")
    except ValueError:
        pass

    both = db.create_reseller_tier("both", "vip")
    db.update_reseller_tier(both, is_enabled=1, supply_mode="hybrid", cap_commission=1)
    db.add_or_update_user(12, "u", "U")
    assert db.activate_reseller_membership(12, both)["ok"]
    assert db.get_reseller_tier(both)["model"] == "hybrid" and db.is_reseller(12)
    db.update_reseller_tier(code, accepts_new=0)
    assert code not in [t["code"] for t in db.list_reseller_tiers(open_only=True)]
    assert db.get_tier_price_info(10, 1000)["total_after"] == 800

    db.add_or_update_user(13, "u", "U")
    flow = db.create_reseller_tier("flow", "silver")
    db.update_reseller_tier(flow, is_enabled=1, cap_commission=1)
    request_id = db.create_reseller_request(13, 0, "x", tier_code=flow)
    assert db.quote_reseller_request(request_id, 1000, None, 1, commission_percent=17, discount_percent=25) is not False
    with db._get_conn() as conn:
        conn.execute("UPDATE reseller_requests SET status='awaiting_payment' WHERE id=?", (request_id,))
    assert db.complete_reseller_request_gateway_payment(request_id)
    assert db.get_agent_tier(13) == flow and db.is_inline_reseller(13)
    with db._get_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE telegram_id=13").fetchone()
    assert row["inline_reseller_commission_percent"] == 17 and row["reseller_discount_percent"] == 25
    assert db.renew_reseller_membership(13)["ok"]
    with db._get_conn() as conn:
        conn.execute("UPDATE users SET reseller_expires_at='2000-01-01T00:00:00' WHERE telegram_id=13")
    assert db.process_reseller_expiries()
    assert db.get_agent_tier(13) is None and not db.is_inline_reseller(13)

    mixed = db.create_reseller_tier("mixed", "vip")
    db.update_reseller_tier(mixed, is_enabled=1, cap_commission=1, cap_discount=1, personal_discount=1, default_panel_id=999)
    db.add_or_update_user(14, "u", "U")
    request_id = db.create_reseller_request(14, 100, "x", supply_model="volume_credit", tier_code=mixed)
    db.quote_reseller_request(request_id, 1000, None, 1, commission_percent=12, discount_percent=30)
    db.complete_reseller_request(request_id, 14)
    assert db.get_agent_tier(14) == mixed
    with db._get_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE telegram_id=14").fetchone()
    assert row["reseller_discount_percent"] == 30 and row["inline_reseller_commission_percent"] == 12
    assert row["reseller_panel_id"] is None

    try:
        db.update_reseller_tier("silver", cap_discount=0, cap_commission=1)
        raise AssertionError("personal")
    except ValueError:
        pass

    paid = db.create_reseller_tier("paid", "silver")
    db.update_reseller_tier(paid, is_enabled=1, membership_fee_toman=5000)
    tier_request = db.create_tier_request(13 if db.get_agent_tier(13) else 10, paid)
    assert db.approve_tier_request(tier_request, 1)["reason"] == "insufficient_balance"
    assert db.get_agent_tier(10) == code

    assert db.get_reseller_tier(mixed)["duration_days"] == 30
    with db._get_conn() as conn:
        assert conn.execute("SELECT reseller_expires_at FROM users WHERE telegram_id=14").fetchone()[0]
        conn.execute("INSERT INTO reseller_bots (bot_token, bot_username, owner_telegram_id, owner_name, db_path) VALUES ('1:a','b',14,'n','x.db')")
        conn.execute("UPDATE users SET reseller_expires_at='2000-01-01T00:00:00', reseller_credit_gb=50 WHERE telegram_id=14")
    got = db.process_reseller_expiries()
    assert [x["user_id"] for x in got] == [14], got
    assert db.process_reseller_expiries() == []
    assert not db.is_reseller(14) and db.get_suspended_tier(14) == mixed
    assert db.get_reseller_credit(14) == 50 and not db.list_reseller_bots()[0]["is_active"]
    assert db.get_tier_price_info(14, 1000)["total_after"] == 1000
    assert db.renew_reseller_membership(14)["ok"]
    assert db.is_reseller(14) and db.is_inline_reseller(14) and db.list_reseller_bots()[0]["is_active"]
    assert db.get_suspended_tier(14) is None

    assert db.get_reseller_tier_report() is not None

    # default_panel_id سطح، fallback انتخاب پنل نماینده
    panel_id = db.add_panel_server("tier-panel", "marzban", "http://p", "u", "p")
    with db._get_conn() as conn:
        conn.execute("UPDATE users SET reseller_panel_id=NULL, reseller_expires_at=NULL WHERE telegram_id=10")
    db.update_reseller_tier(code, default_panel_id=panel_id)
    assert db.get_reseller_panel(10)["id"] == panel_id
    db.set_reseller_panel(10, panel_id)
    assert db.get_reseller_panel(10)["id"] == panel_id
    assert db.get_reseller_tier(mixed)["panel_discounts"] is not None
    print("OK")


main()
