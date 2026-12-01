# -*- coding: utf-8 -*-
"""سبک‌های آماده‌ی پیام تحویل کانفیگ؛ انتخاب با تنظیم delivery_style."""

import html as html_lib
import math
import re
import time
from datetime import datetime

from jalali import to_jalali_str

STYLE_SETTING_KEY = "delivery_style"
STYLE_DEFAULT = "classic"
STYLE_OPTIONS = [
    ("classic", "🧾 کلاسیک (پیش‌فرض)"),
    ("status", "✅ کارت وضعیت سرویس"),
    ("compact", "⚡ فشرده"),
    ("usage", "📊 نوار مصرف"),
    ("detailed", "📋 کامل و دسته‌بندی‌شده"),
    ("link_only", "🔗 فقط لینک اتصال"),
    ("rich", "✨ پیام ریچ تلگرام (جدول و بخش جمع‌شونده)"),
]
STYLE_KEYS = tuple(key for key, _ in STYLE_OPTIONS)
STYLE_LABELS = dict(STYLE_OPTIONS)
_CAPTION_LIMIT = 1024
_CHUNK_LIMIT = 3800
_HINT = "با لمس کردن هر یک از لینک ها، خودکار کپی میشود"
_RULE = "━━━━━━━━━━━━━━"


def normalize_style(value) -> str:
    value = str(value or "").strip().lower()
    return value if value in STYLE_KEYS else STYLE_DEFAULT


def _h(value) -> str:
    return html_lib.escape(str(value), quote=False)


def _plain_len(markup: str) -> int:
    return len(html_lib.unescape(re.sub(r"<[^>]+>", "", markup)))


def _size(n) -> str:
    n = int(n or 0)
    if n >= 1024 ** 3:
        return f"{round(n / 1024 ** 3, 2):g} گیگ"
    return f"{round(n / 1024 ** 2):g} مگ"


class _Ctx:
    def __init__(self, svc, idx, total, sub_link_on, individual_on, alternates, L,
                 header_text, product_name, username, user_limit):
        self.svc = svc
        self.idx = idx
        self.total = total
        self.sub_link_on = sub_link_on
        self.individual_on = individual_on
        self.alternates = alternates or []
        self.L = L or (lambda t: t)
        self.header_text = header_text
        self.product_name = product_name or ""
        self.username = username or ""
        self.user_limit = user_limit
        self.total_b = svc.get("total_bytes")
        self.used_b = svc.get("used_bytes")
        self.expire_ts = svc.get("expire_ts")

    def title(self, default: str) -> str:
        text = _h(self.header_text) if self.header_text else self.L(default)
        if self.total > 1:
            text += f" ({self.idx}/{self.total})"
        return text

    def name(self):
        return self.product_name or self.svc.get("name") or None

    def status(self) -> str:
        L = self.L
        if self.expire_ts and int(self.expire_ts) <= time.time():
            return "🔴 " + L("منقضی شده")
        if self.total_b and self.total_b > 0 and self.used_b is not None and self.used_b >= self.total_b:
            return "🟠 " + L("حجم تمام شده")
        return "🟢 " + L("فعال")

    def remaining_time(self):
        L = self.L
        if self.expire_ts:
            rem = int(self.expire_ts) - int(time.time())
            if rem <= 0:
                return L("منقضی شده")
            if rem >= 86400:
                return f"{math.ceil(rem / 86400)} {L('روز')}"
            hours, minutes = rem // 3600, (rem % 3600) // 60
            if hours:
                return f"{hours} {L('ساعت')} {L('و')} {minutes} {L('دقیقه')}"
            return f"{max(1, minutes)} {L('دقیقه')}"
        if self.svc.get("duration") == "نامحدود":
            return L("نامحدود")
        return None

    def expire_date(self):
        if not self.expire_ts:
            return None
        try:
            return to_jalali_str(datetime.fromtimestamp(int(self.expire_ts)))
        except Exception:
            return None

    def volume_line(self):
        L = self.L
        if self.used_b is not None and self.total_b and self.total_b > 0:
            if self.total_b >= 1024 ** 3:
                used = f"{round(self.used_b / 1024 ** 3, 2):g}"
            else:
                used = f"{round(self.used_b / 1024 ** 2):g}"
            return f"{used} {L('از')} {L(_size(self.total_b))}"
        volume = self.svc.get("volume")
        return L(volume) if volume else None

    def remaining_volume(self):
        if self.used_b is None:
            return None
        if self.total_b and self.total_b > 0:
            return self.L(_size(max(0, self.total_b - self.used_b)))
        return self.L("نامحدود")

    def used_percent(self):
        if self.used_b is None or not self.total_b or self.total_b <= 0:
            return None
        return max(0, min(100, int(self.used_b * 100 / self.total_b)))

    def connections(self):
        if self.user_limit is None:
            return None
        return str(int(self.user_limit)) if int(self.user_limit) > 0 else self.L("نامحدود")

    def link_lines(self, bare=False):
        lines = self._link_lines()
        if bare and len(lines) == 1:
            return [re.sub(r"^[^<]*", "", lines[0])]
        return lines

    def _link_lines(self):
        svc = self.svc
        lines = []
        if svc["is_sub"]:
            if self.individual_on:
                lines += [f"💝 config : <code>{_h(c)}</code>" for c in svc["configs"]]
            if self.sub_link_on:
                lines.append(f"🌐 subscription : <code>{_h(svc['sub_url'])}</code>")
                lines += [f"🔁 subscription : <code>{_h(u)}</code>" for u in self.alternates]
        elif self.sub_link_on or self.individual_on:
            lines += [f"💝 config : <code>{_h(c)}</code>" for c in svc["configs"]]
        return lines


def _rows(ctx, rows) -> list:
    L = ctx.L
    return [f"{emoji} {L(label)}: {value}" for emoji, label, value in rows if value]


def _fit(head: str, link_lines: list, wrap, hint: str):
    if not link_lines:
        return head, []
    full = f"{head}\n\n{wrap(link_lines)}" + (f"\n\n{hint}" if hint else "")
    if _plain_len(full) <= _CAPTION_LIMIT:
        return full, []
    chunks, cur, cur_len = [], [], 0
    for line in link_lines:
        ln = _plain_len(line) + 2
        if cur and cur_len + ln > _CHUNK_LIMIT:
            chunks.append(cur)
            cur, cur_len = [], 0
        cur.append(line)
        cur_len += ln
    if cur:
        chunks.append(cur)
    extras = [wrap(c) for c in chunks]
    if hint:
        extras[-1] += f"\n\n{hint}"
    return head, extras


def _quote_wrap(ctx):
    title = f"<b>{ctx.L('لینک های اتصال')}</b>"
    return lambda lines: f"<blockquote>{title}\n\n" + "\n\n".join(lines) + "</blockquote>"


def _plain_wrap(ctx):
    title = f"{ctx.L('لینک اتصال')}:"
    return lambda lines: f"{title}\n" + "\n\n".join(lines)


def _build_status(ctx):
    L = ctx.L
    rows = [
        ("👤", "نام کاربری سرویس", f"<code>{_h(ctx.username)}</code>" if ctx.username else None),
        ("📋", "نام سرویس", _h(ctx.name()) if ctx.name() else None),
        ("📡", "پروتکل", _h(ctx.svc.get("protocol")) if ctx.svc.get("protocol") else None),
    ]
    remaining, date = ctx.remaining_time(), ctx.expire_date()
    if remaining:
        rows.append(("⏳", "مدت زمان مانده", f"{remaining} - {date}" if date else remaining))
    rows += [
        ("🌐", "حجم سرویس", ctx.volume_line()),
        ("🔌", "حداکثر تعداد اتصال", ctx.connections()),
    ]
    head = (f"✅ <b>{ctx.title('سرویس با موفقیت ایجاد شد')}</b>\n\n"
            f"{L('وضعیت سرویس')}: {ctx.status()}\n\n" + "\n".join(_rows(ctx, rows)))
    return _fit(head, ctx.link_lines(bare=True), _plain_wrap(ctx), "")


def _build_compact(ctx):
    L = ctx.L
    name = ctx.name()
    first = f"✅ <b>{_h(name)}</b>" if name else f"✅ <b>{ctx.title('سفارش جدید شما')}</b>"
    if ctx.total > 1 and name:
        first += f" ({ctx.idx}/{ctx.total})"
    parts = []
    if ctx.svc.get("volume"):
        parts.append(f"🔋 {_h(L(ctx.svc['volume']))}")
    if ctx.svc.get("duration"):
        parts.append(f"⏰ {_h(L(ctx.svc['duration']))}")
    head = first + ("\n" + "  •  ".join(parts) if parts else "")
    lines = ctx.link_lines()
    return _fit(head, lines, lambda ls: "\n".join(ls), "")


def _build_usage(ctx):
    L = ctx.L
    percent = ctx.used_percent()
    lines = [f"✅ <b>{ctx.title('سرویس شما آماده شد')}</b>", ""]
    if ctx.name():
        lines.append(f"📦 {_h(ctx.name())}")
    lines.append(f"{L('وضعیت سرویس')}: {ctx.status()}")
    lines.append("")
    if percent is not None:
        filled = round(percent / 10)
        bar = "▰" * filled + "▱" * (10 - filled)
        lines.append(f"📊 {L('مصرف')}: {bar} {percent}%")
        lines.append(f"      {ctx.volume_line()}")
    elif ctx.volume_line():
        lines.append(f"📊 {L('حجم سرویس')}: {ctx.volume_line()}")
    remaining, date = ctx.remaining_time(), ctx.expire_date()
    if remaining:
        lines.append(f"⏰ {L('زمان باقی‌مانده')}: {remaining}")
    if date:
        lines.append(f"📅 {L('تاریخ انقضا')}: {date}")
    return _fit("\n".join(lines).rstrip(), ctx.link_lines(), _quote_wrap(ctx), L(_HINT))


def _build_detailed(ctx):
    L = ctx.L
    account = _rows(ctx, [
        ("👤", "نام کاربری", f"<code>{_h(ctx.username)}</code>" if ctx.username else None),
        ("🔮", "نام سرویس", _h(ctx.name()) if ctx.name() else None),
        ("📡", "پروتکل", _h(ctx.svc.get("protocol")) if ctx.svc.get("protocol") else None),
    ])
    remaining = ctx.remaining_time()
    state = _rows(ctx, [
        ("🚦", "وضعیت", ctx.status()),
        ("🔋", "حجم کل", L(ctx.svc["volume"]) if ctx.svc.get("volume") else None),
        ("📉", "مصرف‌شده", _size(ctx.used_b) if ctx.used_b is not None else None),
        ("📈", "باقی‌مانده", ctx.remaining_volume()),
        ("⏰", "مدت باقی‌مانده", remaining),
        ("📅", "تاریخ انقضا", ctx.expire_date()),
        ("🔌", "حداکثر تعداد اتصال", ctx.connections()),
    ])
    head = [f"{_RULE}", f"✅ <b>{ctx.title('سفارش جدید شما')}</b>", f"{_RULE}"]
    if account:
        head += ["", f"<b>{L('مشخصات سرویس')}</b>"] + account
    if state:
        head += ["", f"<b>{L('وضعیت سرویس')}</b>"] + state
    return _fit("\n".join(head), ctx.link_lines(), _quote_wrap(ctx), L(_HINT))


def _build_link_only(ctx):
    L = ctx.L
    name = ctx.name()
    head = f"🔗 <b>{ctx.title('لینک اتصال شما')}</b>"
    if name:
        head += f"\n📦 {_h(name)}"
    return _fit(head, ctx.link_lines(), lambda ls: "\n\n".join(ls), L(_HINT))


_BUILDERS = {
    "status": _build_status,
    "compact": _build_compact,
    "usage": _build_usage,
    "detailed": _build_detailed,
    "link_only": _build_link_only,
}


def render_style(style: str, svc: dict, idx: int, total: int, sub_link_on: bool,
                 individual_on: bool, alternates=None, L=None, header_text=None,
                 product_name: str = "", username: str = "", user_limit=None):
    """خروجی (caption_html, [extra_html]) برای سبک انتخابی؛ None یعنی سبک کلاسیک."""
    builder = _BUILDERS.get(normalize_style(style))
    if builder is None:
        return None
    ctx = _Ctx(svc, idx, total, sub_link_on, individual_on, alternates, L,
               header_text, product_name, username, user_limit)
    return builder(ctx)


def render_rich(svc: dict, idx: int, total: int, sub_link_on: bool, individual_on: bool,
                alternates=None, L=None, header_text=None, product_name: str = "",
                username: str = "", user_limit=None) -> str:
    """HTML پیام ریچ: جدول مشخصات، لینک اشتراک در بلوک کد و کانفیگ‌های تکی در بخش جمع‌شونده."""
    ctx = _Ctx(svc, idx, total, sub_link_on, individual_on, alternates, L,
               header_text, product_name, username, user_limit)
    L = ctx.L
    percent = ctx.used_percent()
    rows = [
        ("👤 " + L("نام کاربری"), f"<code>{_h(ctx.username)}</code>" if ctx.username else None),
        ("📦 " + L("نام سرویس"), _h(ctx.name()) if ctx.name() else None),
        ("📡 " + L("پروتکل"), _h(svc.get("protocol")) if svc.get("protocol") else None),
        ("🚦 " + L("وضعیت"), ctx.status()),
        ("🔋 " + L("حجم"), ctx.volume_line() and _h(ctx.volume_line())),
        ("📊 " + L("مصرف"), f"{percent}%" if percent is not None else None),
        ("⏳ " + L("زمان باقی‌مانده"), _h(ctx.remaining_time()) if ctx.remaining_time() else None),
        ("📅 " + L("تاریخ انقضا"), _h(ctx.expire_date()) if ctx.expire_date() else None),
        ("🔌 " + L("حداکثر اتصال"), _h(ctx.connections()) if ctx.connections() else None),
    ]
    table = "".join(f"<tr><td>{k}</td><td>{v}</td></tr>" for k, v in rows if v)
    parts = [f"<h2>✅ {ctx.title('سرویس شما آماده شد')}</h2>"]
    if table:
        parts.append(f"<table><tr><th>{_h(L('مشخصه'))}</th><th>{_h(L('مقدار'))}</th></tr>{table}</table>")
    if svc.get("is_sub") and sub_link_on and svc.get("sub_url"):
        urls = [svc["sub_url"]] + list(ctx.alternates)
        parts.append(f"<p>🌐 <b>{_h(L('لینک اشتراک'))}</b></p>")
        parts.append("<pre>" + _h("\n".join(urls)) + "</pre>")
    if svc.get("is_sub"):
        configs = list(svc.get("configs") or []) if individual_on else []
    elif sub_link_on or individual_on:
        configs = list(svc.get("configs") or [])
    else:
        configs = []
    if configs:
        body = "<pre>" + _h("\n\n".join(configs)) + "</pre>"
        if len(configs) == 1:
            parts.append(f"<p>💝 <b>{_h(L('کانفیگ'))}</b></p>{body}")
        else:
            parts.append(f"<details><summary>💝 {_h(L('کانفیگ‌های تکی'))} ({len(configs)})</summary>{body}</details>")
    parts.append(f"<p>{_h(L(_HINT))}</p>")
    return "".join(parts)
