"""Membership operations. Mutations share one SQLite write transaction."""
import hashlib
import json
from datetime import datetime, timedelta


def revision(user):
    fields = ('telegram_id', 'reseller_tier', 'reseller_expires_at', 'reseller_reminder_sent')
    return hashlib.sha256(repr(tuple(user[k] for k in fields)).encode()).hexdigest()[:20]


def event(c, user, action, actor, note='', amount=0, days=0, expiry=None):
    c.execute('INSERT INTO membership_events(uid,tier,action,actor,note,amount,days,expiry) VALUES(?,?,?,?,?,?,?,?)',
              (user['telegram_id'], user['reseller_tier'], action, actor, note, amount, days, expiry))


def stop(c, user, now, manual=False):
    uid = user['telegram_id']
    bots = [r[0] for r in c.execute('SELECT id FROM reseller_bots WHERE owner_telegram_id=? AND is_active=1', (uid,))]
    c.execute('INSERT OR REPLACE INTO membership_stops VALUES(?,?,?,?,?,?)',
              (uid, json.dumps(bots), user['reseller_expires_at'], user['is_reseller'], user['inline_reseller_enabled'], now.isoformat() if manual else None))
    c.execute('UPDATE reseller_bots SET is_active=0 WHERE owner_telegram_id=?', (uid,))
    marker = 'suspended:manual' if manual else ('suspended:bot' if bots else 'suspended')
    c.execute('UPDATE users SET is_reseller=0,inline_reseller_enabled=0,reseller_reminder_sent=?,reseller_expires_at=? WHERE telegram_id=?',
              (marker, now.isoformat() if manual else user['reseller_expires_at'], uid))


class MembershipOps:
    @staticmethod
    def _resume_reseller_bots(conn, user_tg_id):
        row = conn.execute('SELECT reseller_reminder_sent FROM users WHERE telegram_id=?', (user_tg_id,)).fetchone()
        saved = conn.execute('SELECT bots FROM membership_stops WHERE uid=?', (user_tg_id,)).fetchone()
        marker = (row[0] if row else '') or ''
        if saved and marker.startswith('suspended'):
            conn.executemany('UPDATE reseller_bots SET is_active=1 WHERE owner_telegram_id=? AND id=?',
                             [(user_tg_id, bid) for bid in json.loads(saved[0])])
        elif marker == 'suspended:bot':  # pre-upgrade suspension
            conn.execute('UPDATE reseller_bots SET is_active=1 WHERE owner_telegram_id=?', (user_tg_id,))
        conn.execute('DELETE FROM membership_stops WHERE uid=?', (user_tg_id,))

    @staticmethod
    def _offers(c, uid):
        u = c.execute('SELECT u.*,t.title,t.duration_days,t.membership_fee_toman FROM users u JOIN reseller_tiers t ON t.code=u.reseller_tier WHERE u.telegram_id=? AND t.is_enabled=1', (uid,)).fetchone()
        if not u or not u['reseller_expires_at'] or u['reseller_reminder_sent'] == 'suspended:manual':
            return []
        days, fee = int(u['duration_days'] or 0), int(u['membership_fee_toman'] or 0)
        if fee < 0:
            return []
        out = []
        for n in ((1, 3, 6, 12) if days > 0 and fee else (1,)):
            setting = c.execute('SELECT value FROM settings WHERE key=?', (f'membership_off_{n}',)).fetchone()
            off = max(0, min(80, int(setting[0]))) if setting and n > 1 else 0
            total = n * fee - n * fee * off // 100
            key = (revision(u), n, days, total, off)
            token = hashlib.sha256(repr(key).encode()).hexdigest()[:24]
            out.append(dict(title=u['title'], periods=n, days=n*days, fee=total, off=off, token=token, expiry=u['reseller_expires_at']))
        return out

    def membership_offers(self, uid):
        with self._get_conn() as c:
            return self._offers(c, uid)

    def set_membership_discounts(self, values):
        if len(values) != 3 or any(type(v) is not int or not 0 <= v <= 80 for v in values):
            raise ValueError('درصد تخفیف باید بین صفر و ۸۰ باشد.')
        with self._get_conn() as c:
            c.executemany('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',
                          [(f'membership_off_{n}', str(v)) for n, v in zip((3,6,12),values)])

    def membership_change(self, uid, action, version, actor, note='', days=0):
        with self._get_conn() as c:
            c.execute('BEGIN IMMEDIATE')
            u = c.execute('SELECT * FROM users WHERE telegram_id=? AND reseller_tier IS NOT NULL', (uid,)).fetchone()
            if not u or revision(u) != version:
                raise ValueError('اطلاعات تغییر کرده است؛ صفحه را تازه کنید.')
            now = datetime.utcnow()
            expiry = u['reseller_expires_at']
            paused = u['reseller_reminder_sent'] == 'suspended:manual'
            if action == 'note' and note.strip():
                pass
            elif action == 'resume' and paused:
                s = c.execute('SELECT * FROM membership_stops WHERE uid=?', (uid,)).fetchone()
                if not s or not s['paused_at']:
                    raise ValueError('سابقه توقف پیدا نشد.')
                expiry = s['expiry']
                if expiry:
                    expiry = (datetime.fromisoformat(expiry) + (now - datetime.fromisoformat(s['paused_at']))).isoformat()
                self._resume_reseller_bots(c, uid)
                c.execute("UPDATE users SET reseller_expires_at=?,reseller_reminder_sent='',is_reseller=?,inline_reseller_enabled=? WHERE telegram_id=?", (expiry,s['supply'],s['commission'],uid))
            elif action == 'pause' and not paused and (not expiry or expiry > now.isoformat()):
                stop(c, u, now, manual=True)
            elif action == 'gift' and not paused and expiry and 1 <= days <= 3650:
                tier = c.execute('SELECT * FROM reseller_tiers WHERE code=? AND is_enabled=1', (u['reseller_tier'],)).fetchone()
                if not tier:
                    raise ValueError('سطح غیرفعال است.')
                expiry = (max(now, datetime.fromisoformat(expiry)) + timedelta(days=days)).isoformat()
                if (u['reseller_reminder_sent'] or '').startswith('suspended'):
                    self._resume_reseller_bots(c, uid)
                    c.execute('UPDATE users SET is_reseller=? WHERE telegram_id=?', (int(tier['model'] in self.RESELLER_SUPPLY_MODELS),uid))
                    if tier['cap_commission']:
                        self._enable_tier_commission(c, uid, tier)
                c.execute("UPDATE users SET reseller_expires_at=?, reseller_reminder_sent='' WHERE telegram_id=?", (expiry,uid))
            else:
                raise ValueError('عملیات برای این وضعیت مجاز نیست.')
            event(c,u,action,actor,note,days=days if action == 'gift' else 0,expiry=expiry)

    def membership_dashboard(self):
        with self._get_conn() as c:
            discounts = [int(r[0]) if (r := c.execute('SELECT value FROM settings WHERE key=?',(f'membership_off_{n}',)).fetchone()) else 0 for n in (3,6,12)]
            rows = c.execute('''SELECT u.telegram_id,u.first_name,u.username,u.reseller_tier,t.title,
                u.reseller_expires_at,u.reseller_reminder_sent,u.reseller_credit_gb,
                coalesce(l.sales,0) sales, coalesce(l.commission,0) commission,coalesce(l.orders,0) orders,
                coalesce(e.fees,0) fees,e.last_event
                FROM users u LEFT JOIN reseller_tiers t ON t.code=u.reseller_tier
                LEFT JOIN (SELECT owner_reseller_id,sum(paid_amount) sales,sum(commission_amount) commission,count(*) orders
                    FROM reseller_inline_commission_log GROUP BY owner_reseller_id) l ON l.owner_reseller_id=u.telegram_id
                LEFT JOIN (SELECT uid,sum(amount) fees,max(created_at) last_event FROM membership_events GROUP BY uid) e ON e.uid=u.telegram_id
                WHERE u.reseller_tier IS NOT NULL ORDER BY u.reseller_expires_at IS NULL,u.reseller_expires_at''').fetchall()
        now = datetime.utcnow()
        members = []
        for row in rows:
            d = dict(row)
            d['version'] = revision(d)
            end = d['reseller_expires_at']
            d['status'] = ('paused' if d.pop('reseller_reminder_sent') == 'suspended:manual' else 'permanent' if not end else 'expired' if end <= now.isoformat() else 'soon' if end <= (now + timedelta(days=7)).isoformat() else 'active')
            members.append(d)
        return dict(members=members, discounts=discounts)

    def membership_history(self, uid):
        with self._get_conn() as c:
            return [dict(r) for r in c.execute('SELECT * FROM membership_events WHERE uid=? ORDER BY id DESC LIMIT 100', (uid,))]
