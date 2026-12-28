"""Shared campaign status for Telegram, the admin panel and the mini app."""
import json
import logging
import math
import re
import time

REMOTE_URLS = ('https://raw.githubusercontent.com/mehdirafatpanah/Shopvpn/main/donate.json',)
CACHE_SECONDS = 30
_cache = {'data': None, 'until': 0}

KEYS = 'title goal raised done updated pay refresh no_link no_goal intro'.split()
TEXTS = {
    'fa': ['حمایت از پروژه','هدف','جمع‌آوری‌شده','🎉 هدف محقق شد','بروزرسانی','❤️ حمایت با NOWPayments','🔄 بروزرسانی','ارتباط با درگاه برقرار نشد؛ اطلاعات ممکن است قدیمی باشد.','وضعیت در دسترس نیست','با حمایت خود به توسعه ShopVPN کمک کنید.'],
    'en': ['Support ShopVPN','Goal','Raised','🎉 Goal reached','Updated','❤️ Donate via NOWPayments','🔄 Refresh','Gateway unavailable. Data may be stale.','Status unavailable','Help develop ShopVPN.'],
    'ru': ['Поддержка ShopVPN','Цель','Собрано','🎉 Цель достигнута','Обновлено','❤️ Поддержать через NOWPayments','🔄 Обновить','Нет связи. Данные могут устареть.','Статус недоступен','Поддержите развитие ShopVPN.'],
    'zh': ['支持 ShopVPN','目标','已筹集','🎉 目标已达成','更新','❤️ 通过 NOWPayments 捐赠','🔄 刷新','连接失败，数据可能已过期。','暂无状态','支持 ShopVPN 的开发。'],
}


def parse(raw):
    d = json.loads(raw)
    url = d['donate_url'].rstrip('/')
    if not re.fullmatch(r'https://nowpayments\.io/donation(\?api_key=|/)[a-zA-Z0-9_-]+', url):
        raise ValueError('Invalid donation link')
    goal = float(d['goal'])
    if not math.isfinite(goal) or goal <= 0 or not re.fullmatch(r'[\w-]{1,64}', d['campaign_id'], re.ASCII):
        raise ValueError('Invalid campaign')
    current = d.get('active') == [d['campaign_id'], goal]
    raised = float(d['raised']) if current else 0
    if not math.isfinite(raised) or raised < 0:
        raise ValueError('Invalid amount')
    return dict(goal=goal, campaign_id=d['campaign_id'], donate_url=url if current else '',
                raised=raised, updated=d.get('updated','') if current else '',
                title=d.get('title') or {}, description=d.get('description') or {})


async def _fetch_remote():
    import aiohttp
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8), trust_env=True) as session:
        async with session.get(REMOTE_URLS[0]) as response:
            response.raise_for_status()
            return parse(await response.text())


async def load(force=False):
    if force or time.monotonic() >= _cache['until']:
        try:
            data = await _fetch_remote()
        except Exception:
            logging.getLogger(__name__).debug('Donation status unavailable', exc_info=True)
            data = dict(_cache['data'] or {}, donate_url='')
        _cache.update(data=data, until=time.monotonic()+CACHE_SECONDS)
    return _cache['data']


def format_amount(value):
    return f'{value:,.2f}'.rstrip('0').rstrip('.')


async def status(language='en', force=False):
    data = await load(force)
    lang = str(language).lower().replace('_','-').split('-')[0]
    labels = dict(zip(KEYS, TEXTS.get(lang, TEXTS['en'])))
    labels['menu'] = labels['title']
    goal, raised = data.get('goal',0), data.get('raised',0)
    return dict(title=data.get('title',{}).get(lang) or labels['title'],
                description=data.get('description',{}).get(lang) or labels['intro'],
                campaign_id=data.get('campaign_id'), goal=goal, raised=raised,
                percent=min(100,int(round(raised*100)/goal)) if goal else 0,
                goal_text=format_amount(goal)+' USD', raised_text=format_amount(raised)+' USD',
                updated=data.get('updated',''), labels=labels, donate_url=data['donate_url'])


def progress_bar(percent, width=12):
    filled = max(0,min(width,percent*width//100))
    return '▰'*filled+'▱'*(width-filled)
