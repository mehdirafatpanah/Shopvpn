# -*- coding: utf-8 -*-
#‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
"""Username templates for web-panel bulk provisioning."""

import contextvars
import random
import re
import string
from datetime import datetime

from jalali import gregorian_to_jalali

forced_username = contextvars.ContextVar("bulk_forced_username", default="")

MAX_LEN = 32
_TOKEN_RE = re.compile(r"\{(n|rand|num|date|gdate|gb|days|user|batch)(?::(\d{1,2}))?\}")


def _jalali_stamp(now: datetime) -> str:
    year, month, day = gregorian_to_jalali(now.year, now.month, now.day)
    return f"{year % 100:02d}{month:02d}{day:02d}"


def _amount(value) -> str:
    number = float(value or 0)
    return "unl" if number <= 0 else f"{number:g}".replace(".", "_")


def render(template: str, *, n: int, gb=0, days=0, user: int = 0, batch: int = 0, now: datetime = None) -> str:
    now = now or datetime.now()

    def value(match):
        key, width = match.group(1), int(match.group(2) or 0)
        if key == "n":
            return str(n).zfill(width)
        if key in ("rand", "num"):
            pool = string.digits if key == "num" else string.ascii_lowercase + string.digits
            return "".join(random.choices(pool, k=min(width or 5, 16)))
        return {"date": _jalali_stamp(now), "gdate": now.strftime("%y%m%d"), "gb": _amount(gb),
                "days": _amount(days), "user": str(user), "batch": str(batch)}[key]

    return _TOKEN_RE.sub(value, template)


def validate(template: str, quantity: int, start: int = 1) -> str:
    """Return the normalized template; raise ValueError with a user-facing message."""
    template = (template or "").strip()
    if not template:
        return ""
    if not re.fullmatch(r"[A-Za-z0-9_]*", _TOKEN_RE.sub("", template)):
        raise ValueError("قالب نام فقط می‌تواند حروف انگلیسی، عدد، _ و متغیرهای مجاز داشته باشد.")
    if quantity > 1 and not re.search(r"\{(n|rand|num)(:\d+)?\}", template):
        template += "_{n}"
    sample = render(template, n=start + quantity - 1, gb=1000, days=3650, user=9999999999, batch=99999)
    if not 3 <= len(sample) <= MAX_LEN:
        raise ValueError(f"نام ساخته‌شده باید بین ۳ تا {MAX_LEN} کاراکتر باشد.")
    return template
