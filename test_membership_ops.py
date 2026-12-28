from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from tempfile import TemporaryDirectory
from database import Database


def test_membership_ops():
    with TemporaryDirectory() as d:
        db = Database(d + '/test.db')
        db.init_db(1)
        uid = 123
        db.add_or_update_user(uid, 'member', 'Member')
        tier = db.create_reseller_tier('Pro', 'vip')
        db.update_reseller_tier(tier, is_enabled=1, membership_fee_toman=1000, duration_days=30)
        assert db.activate_reseller_membership(uid, tier, charge_fee=False)['ok']
        member = lambda: db.membership_dashboard()['members'][0]
        def change(action, days=0):
            db.membership_change(uid, action, member()['version'], 'admin', 'test', days)
        initial = datetime.fromisoformat(member()['reseller_expires_at'])
        old = db.membership_offers(uid)[1]['token']
        db.set_membership_discounts([10,15,20])
        assert db.renew_reseller_membership(uid, token=old)['reason'] == 'stale_offer'
        q = db.membership_offers(uid)[1]
        assert q['fee'] == 2700 and q['days'] == 90
        assert db.renew_reseller_membership(uid, token=q['token'])['reason'] == 'insufficient_balance'
        with db._get_conn() as c:
            c.execute('UPDATE users SET referral_credit=10000 WHERE telegram_id=?', (uid,))
            for i in (0,1):
                c.execute('INSERT INTO reseller_bots(bot_token,owner_telegram_id,db_path,is_active) VALUES(?,?,?,?)',(str(i),uid,str(i),i))
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(lambda _: db.renew_reseller_membership(uid, token=q['token']), range(4)))
        assert sum(r['ok'] for r in results) == 1
        assert db.get_user(uid)['referral_credit'] == 7300
        assert member()['fees'] == 2700
        change('note')
        change('gift', 5)
        end = initial + timedelta(days=95)
        assert member()['reseller_expires_at'] == end.isoformat()
        change('pause')
        assert member()['status'] == 'paused' and not db.membership_offers(uid)
        assert not db.process_reseller_expiries()
        change('resume')
        assert db.is_reseller(uid) and sum(r['is_active'] for r in db.list_reseller_bots()) == 1
        assert len(db.membership_history(uid)) == 6
        end = datetime.fromisoformat(member()['reseller_expires_at'])
        for n in (7, 3, 1):
            when = end - timedelta(days=n)
            assert db.claim_reseller_expiry_reminders(when)[0]['days'] == n
            assert not db.claim_reseller_expiry_reminders(when)
        assert db.process_reseller_expiries(end)
        assert not db.process_reseller_expiries(end)
        change('gift', 1)
        assert db.is_reseller(uid) and sum(r['is_active'] for r in db.list_reseller_bots()) == 1


if __name__ == '__main__':
    test_membership_ops()
    print('OK')
