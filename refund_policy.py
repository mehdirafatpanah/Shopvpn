# -*- coding: utf-8 -*-
"""مرجوعی هوشمند محصول: نرمال‌سازی سیاست، محاسبه‌ی مبلغ برگشتی و متن شرایط."""
import json
import math

GB = 1024 ** 3
UNTIL_END = -1
BASIS_LABELS = {
    "max": "بیشترینِ حجم یا زمان",
    "sum": "جمع حجم و زمان",
    "volume": "فقط حجم",
    "time": "فقط زمان",
}


def _num(value, cast=int):
    try:
        return cast(value or 0)
    except (TypeError, ValueError, OverflowError):
        return cast(0)


def normalize(raw):
    """خروجی None یعنی محصول مرجوعی ندارد."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return None
    if not isinstance(raw, dict):
        return None
    full_hours = max(_num(raw.get("full_hours")), 0)
    usage_hours = max(_num(raw.get("usage_hours")), UNTIL_END)
    if not full_hours and not usage_hours:
        return None
    basis = raw.get("basis")
    max_gb = _num(raw.get("full_max_gb"), float)
    return {
        "full_hours": full_hours,
        "full_max_gb": max_gb if 0 < max_gb < float("inf") else 0,
        "usage_hours": usage_hours,
        "basis": basis if basis in BASIS_LABELS else "max",
    }


def dumps(raw):
    policy = normalize(raw)
    return json.dumps(policy) if policy else None


def window_hours(policy) -> int:
    """آخرین مهلت مرجوعی به ساعت؛ -1 یعنی تا پایان سرویس."""
    if policy["usage_hours"] == UNTIL_END:
        return UNTIL_END
    return max(policy["full_hours"], policy["usage_hours"])


def expired(policy, age_hours: float) -> bool:
    limit = window_hours(policy)
    return limit != UNTIL_END and age_hours > limit


def compute(policy, paid: int, volume_gb: int, duration_days: int, used_bytes: int, days_used_hours: float,
            age_hours: float):
    """(مبلغ، حالت) برمی‌گرداند؛ حالت: full، usage یا window."""
    max_gb = policy["full_max_gb"]
    if policy["full_hours"] and age_hours <= policy["full_hours"] and (not max_gb or used_bytes <= max_gb * GB):
        return paid, "full"
    limit = policy["usage_hours"]
    if not limit or (limit != UNTIL_END and age_hours > limit):
        return 0, "window"
    volume = min(used_bytes / (volume_gb * GB), 1.0) if volume_gb > 0 else None
    time = min(math.ceil(max(days_used_hours, 0) / 24) / duration_days, 1.0) if duration_days > 0 else None
    basis = policy["basis"]
    if volume is None and time is None:
        return 0, "usage"
    if basis == "sum":
        ratio = (volume or 0) + (time or 0)
    elif basis == "volume" and volume is not None:
        ratio = volume
    elif basis == "time" and time is not None:
        ratio = time
    else:
        ratio = max(volume or 0, time or 0)
    return int(paid * max(1 - ratio, 0)), "usage"


def describe(policy) -> str:
    if not policy:
        return ""
    lines = ["🛡 شرایط مرجوعی:"]
    if policy["full_hours"]:
        limit = f" (تا {policy['full_max_gb']:g} گیگ مصرف)" if policy["full_max_gb"] else ""
        lines.append(f"• تا {policy['full_hours']} ساعت پس از خرید: بازگشت کامل وجه{limit}")
    if policy["usage_hours"]:
        until = "تا پایان سرویس" if policy["usage_hours"] == UNTIL_END else f"تا {policy['usage_hours']} ساعت پس از خرید"
        lines.append(f"• {until}: بازگشت وجه با کسر مصرف ({BASIS_LABELS[policy['basis']]})")
    lines.append("• مبلغ به کیف پول برمی‌گردد؛ سرویس تمدیدشده یا منتقل‌شده مرجوعی ندارد.")
    return "\n".join(lines)
