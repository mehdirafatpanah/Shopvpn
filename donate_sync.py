"""Reconcile a donations-only NOWPayments account. Never publish payment details."""
import os, json, urllib.request
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path


def api(path, payload=None, headers=None):
    req = urllib.request.Request('https://api.nowpayments.io/v1/'+path,
        data=json.dumps(payload).encode() if payload else None,
        headers={'Content-Type':'application/json', **(headers or {})})
    with urllib.request.urlopen(req, timeout=30) as res:
        return json.load(res, parse_float=Decimal)


def payments():
    env=os.environ
    if env.get('DONATIONS_ONLY') != 'yes':
        raise RuntimeError('Confirm donations-only account first')
    missing=[k for k in ('NOWPAYMENTS_API_KEY','NP_EMAIL','NP_PASSWORD') if not env.get(k)]
    if missing:
        raise RuntimeError('Missing GitHub secrets: '+', '.join(missing))
    token=api('auth', {'email':env['NP_EMAIL'],'password':env['NP_PASSWORD']})['token']
    headers={'x-api-key':env['NOWPAYMENTS_API_KEY'].strip(),'Authorization':'Bearer '+token}
    count=None
    seen=set()
    for page in range(1000):
        result=api(f'payment/?limit=100&page={page}&sortBy=created_at&orderBy=asc',headers=headers)
        rows=result['data']
        if not isinstance(rows,list): raise ValueError('Unexpected response')
        if 'total' in result:
            if count is None: count=int(result['total'])
            if count!=int(result['total']): raise ValueError('List changed; retry')
        before=len(seen)
        for row in rows:
            seen.add(str(row['payment_id']))
            yield row
        if count is not None and len(seen)==count: return
        if not rows and count is None: return
        if len(seen)==before: raise ValueError('Incomplete payment list')
    raise ValueError('Pagination limit')


def date(s):
    dt=datetime.fromisoformat(s.replace('Z','+00:00'))
    if not dt.tzinfo: raise ValueError('UTC offset required')
    return dt


def reconcile(d,rows,now):
    key=[d['campaign_id'],d['goal']]
    if key!=d.get('active'):
        d.update(active=key,started=now,raised=0,updated=now)
    start=date(d['started'])
    amounts={}
    for p in rows:
        if date(p['created_at'])<start: continue
        pid=str(p['payment_id'])
        if not pid.isdigit(): raise ValueError('Bad payment ID')
        value=Decimal(0)
        if p['payment_status']=="finished":
            if p['price_currency'].lower()!='usd': raise ValueError('Expected USD invoice')
            value=Decimal(str(p['price_amount']))
            if not value.is_finite() or value<=0: raise ValueError('Invalid amount')
        if amounts.setdefault(pid,value)!=value: raise ValueError('Conflicting payment states')
    amount=float(sum(amounts.values(),Decimal(0)))
    if amount!=d.get('raised'): d.update(raised=amount,updated=now)
    return d


if __name__=='__main__':
    path=Path('donate.json')
    d=json.loads(path.read_text())
    reconcile(d,payments(),datetime.now(timezone.utc).isoformat())
    path.write_text(json.dumps(d,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
