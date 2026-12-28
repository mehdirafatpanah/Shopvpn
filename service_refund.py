#‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
import asyncio
import json
import logging
import time
from datetime import datetime, timezone

import refund_policy

from i18n import tr

from panel_providers import get_provider

GB = 1024 ** 3
UNUSED_TOLERANCE_BYTES = 1024 ** 2


async def _read_usage(db, cc):
    server = await asyncio.to_thread(db.get_panel_server, cc["panel_server_id"])
    if not server:
        return None
    try:
        usage = await get_provider(server).get_user_usage(cc["username"])
        return {"used_bytes": int(usage.get("used_bytes") or 0), "expires_at": usage.get("expires_at")}
    except Exception:
        logging.getLogger("service_refund").exception("دریافت مصرف کاربر «%s» برای محاسبه‌ی ریفاند ناموفق بود.", cc["username"])
        return None


async def _read_used_bytes(db, cc):
    usage = await _read_usage(db, cc)
    return None if usage is None else usage["used_bytes"]


def _age_hours(cc) -> float:
    try:
        created = datetime.fromisoformat(str(cc["created_at"]).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return float("inf")
    if created.tzinfo:
        created = created.astimezone(timezone.utc).replace(tzinfo=None)
    return max((datetime.utcnow() - created).total_seconds() / 3600, 0)


def _service_hours(cc, usage, age: float) -> float:
    """زمان مصرف‌شده؛ در «شروع از اولین اتصال» از انقضای پنل محاسبه می‌شود."""
    if not cc["start_on_first_use"]:
        return age
    try:
        expires = float(usage.get("expires_at") or 0)
    except (TypeError, ValueError):
        expires = 0
    if expires > 1_000_000_000:
        return max(int(cc["duration_days"] or 0) * 24 - (expires - time.time()) / 3600, 0)
    return 0 if usage["used_bytes"] <= UNUSED_TOLERANCE_BYTES else age


def _product_policy(cc):
    if cc["source"] in ("reseller", "test") or "refund_policy" not in cc.keys():
        return None
    return refund_policy.normalize(cc["refund_policy"])


async def _quote_product_refund(db, cc, user_tg_id: int, policy: dict) -> dict:
    base = await asyncio.to_thread(db.get_product_refund_base, cc["id"], user_tg_id)
    limit = refund_policy.window_hours(policy)
    quote = _empty_quote("wallet", cc, {"window_hours": limit, "reason": base["reason"]}, base["paid"])
    quote["policy"] = policy
    if not base["eligible"]:
        return quote
    unit = await asyncio.to_thread(_load_unit, db, user_tg_id, cc, None)
    return await _finish_quote(db, quote, policy, base, cc, unit)


def _load_unit(db, user_tg_id: int, cc, sub) -> dict:
    """پنل‌های اضافه، حساب‌های نود و استخر سهمیه‌ی یک واحد سرویس."""
    accounts = db.list_ssh_accounts(user_tg_id)
    if cc is not None:
        links = db.panel_links_for_config(cc["id"])
        ssh = [a for a in accounts if a.get("custom_config_id") == cc["id"]]
        pool = db.quota_pool_for_custom_config(cc["id"])
    else:
        links = []
        ssh = [a for a in accounts if a.get("node_subscription_id") == sub["id"]]
        pool = db.get_quota_pool(sub["quota_pool_id"]) if sub.get("quota_pool_id") else None
    saved, detached = {}, 0
    if pool:
        usage = db.get_quota_usage(pool["id"])
        saved = {(r["service_kind"], r["service_id"]): int(r["used_bytes"] or 0) for r in usage["services"]}
        own = f"custom_config:{cc['id']}" if cc is not None else ""
        shared = any(
            r["service_id"].startswith("custom_config:") and r["service_id"] != own
            for r in usage["services"] + usage["detached_services"]
        )
        own_ssh = {str(a["account_id"]) for a in ssh}
        detached = sum(
            int(r["used_bytes"] or 0) for r in usage["detached_services"]
            if not shared or r["service_id"] in own_ssh
        )
    ssh = [a for a in ssh if str(a.get("status") or "") != "deleted"]
    return {"links": links, "ssh": ssh, "pool": pool, "saved": saved, "detached": detached}


async def _read_ssh_bytes(db, account, volume_gb):
    from quota_reconciler import _env_secret_resolver
    from ssh_providers import get_ssh_provider
    try:
        node = await asyncio.to_thread(db.get_ssh_node, int(account["node_id"]))
        usage = await get_ssh_provider(node, secret_resolver=_env_secret_resolver).get_usage(account["account_id"])
        if volume_gb and not usage.get("accounting_ready"):
            return None
        return int(usage.get("used_bytes") or 0)
    except Exception:
        logging.getLogger("service_refund").exception("دریافت مصرف حساب نود «%s» ناموفق بود.", account["account_id"])
        return None


async def _unit_usage(db, cc, unit, volume_gb):
    """مصرف جمع همه‌ی مقصدهای سرویس؛ اگر حتی یکی خوانده نشود None."""
    services, expires_at = [], None

    def add(kind, sid, live):
        services.append([kind, sid, live])

    if cc is not None:
        primary = await _read_usage(db, cc)
        if primary is None:
            return None
        expires_at = primary["expires_at"]
        add("vpn", f"custom_config:{cc['id']}", primary["used_bytes"])
    for link in unit["links"]:
        live = await _read_usage(db, link)
        if live is None:
            return None
        add("vpn", f"panel_link:{link['id']}", live["used_bytes"])
    for account in unit["ssh"]:
        live = await _read_ssh_bytes(db, account, volume_gb)
        if live is None:
            return None
        add("ssh", str(account["account_id"]), live)
    used = sum(max(live, unit["saved"].get((kind, sid), 0)) for kind, sid, live in services)
    return {"used_bytes": unit["detached"] + used,
            "expires_at": expires_at, "services": services}


def _unit_hours(db, cc, unit, usage, age: float) -> float:
    pool = unit["pool"]
    if pool:
        meta = json.loads(pool.get("metadata_json") or "{}")
        if db.quota_pool_first_use_pending(pool):
            return 0 if usage["used_bytes"] <= UNUSED_TOLERANCE_BYTES else age
        if meta.get("activated_at"):
            started = datetime.fromisoformat(meta["activated_at"])
            return max((datetime.now(timezone.utc) - started).total_seconds() / 3600, 0)
    return _service_hours(cc, usage, age) if cc is not None else age


async def _finish_quote(db, quote, policy, base, service, unit) -> dict:
    cc = service if "panel_server_id" in service.keys() else None
    age = _age_hours(service)
    if refund_policy.expired(policy, age):
        quote["reason"] = "window"
        return quote
    usage = await _unit_usage(db, cc, unit, float(service["volume_gb"] or 0))
    if usage is None:
        quote["reason"] = "usage"
        return quote
    quote["services"] = usage["services"]
    hours = _unit_hours(db, cc, unit, usage, age)
    amount, mode = refund_policy.compute(
        policy, base["paid"], float(service["volume_gb"] or 0), float(service["duration_days"] or 0),
        usage["used_bytes"], hours, age,
    )
    if mode == "window":
        quote["reason"] = "window"
        return quote
    quote.update(eligible=True, amount=amount, mode=mode, used_gb=usage["used_bytes"] / GB,
                 used_days=hours / 24, reason="")
    return quote


def blocks_delete(quote: dict, panel_deleted: bool) -> bool:
    """مرجوعیِ محصول نباید با خطای پنل، سرویس را بدون بازگشت وجه حذف کند."""
    if not quote.get("policy"):
        return False
    return quote["reason"] == "usage" or (quote["eligible"] and quote["amount"] > 0 and not panel_deleted)


BLOCKED_TEXT = "⚠️ ارتباط با سرور برقرار نشد؛ سرویس حذف نشد. کمی بعد دوباره تلاش کنید."


def _empty_quote(kind: str, cc, base: dict, paid: int = 0) -> dict:
    return {
        "eligible": False, "kind": kind, "amount": 0, "paid": paid, "used_gb": 0.0, "product_id": None,
        "volume_gb": int(cc["volume_gb"] or 0), "window_hours": base["window_hours"], "reason": base["reason"],
    }
#‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍


async def quote_service_refund(db, cc, user_tg_id: int, credit_db=None) -> dict:
    """محاسبه‌ی ریفاند حذف سرویس: تومان به کیف پول (خرید مشتری) یا اعتبار نماینده (کانفیگ ساخته‌ی نماینده)، فقط داخل مهلت."""
    if cc["source"] == "reseller":
        return await _quote_reseller_refund(db, cc, user_tg_id, credit_db or db)
    policy = _product_policy(cc)
    if policy:
        return await _quote_product_refund(db, cc, user_tg_id, policy)
    base = await asyncio.to_thread(db.get_service_refund_base, cc["id"], user_tg_id)
    quote = _empty_quote("wallet", cc, base, base["paid"])
    if not base["eligible"]:
        return quote
    used = await _read_used_bytes(db, cc)
    if used is None:
        quote["reason"] = "usage"
        return quote
    ratio = max(0.0, 1 - used / (base["volume_gb"] * GB))
    quote.update(eligible=True, amount=int(base["paid"] * ratio), used_gb=used / GB, reason="")
    return quote


async def _quote_reseller_refund(db, cc, user_tg_id: int, credit_db) -> dict:
    base = await asyncio.to_thread(db.get_reseller_refund_base, cc["id"], user_tg_id)
    quote = _empty_quote("credit_gb", cc, base)
    if not base["eligible"]:
        return quote
    product_id = base["reseller_product_id"]
    if product_id:
        quote["kind"] = "credit_unit"
        quote["product_id"] = int(product_id)
    else:
        supply = await asyncio.to_thread(credit_db.get_reseller_supply, user_tg_id)
        if supply["model"] not in ("volume_credit", "hybrid"):
            return quote
    used = await _read_used_bytes(db, cc)
    if used is None:
        quote["reason"] = "usage"
        return quote
    if product_id:
        amount = 1 if used <= UNUSED_TOLERANCE_BYTES else 0
    else:
        amount = max(0, int((base["volume_gb"] * GB - used) // GB))
    quote.update(eligible=True, amount=amount, used_gb=used / GB, reason="")
    return quote


async def remove_service_extras(db, cc, user_tg_id: int, quote: dict) -> bool:
    """پیش از حذف سرویس اصلی، حساب‌های نود و پنل‌های اضافه‌ی سرویس مرجوعی‌دار را حذف می‌کند.
    False یعنی نباید ادامه داد (مبلغ برگشتی دارد ولی حذف یا خواندن مصرف کامل نشد)."""
    if not quote.get("policy"):
        return True
    if quote["reason"] == "usage":
        return False
    unit = await asyncio.to_thread(_load_unit, db, user_tg_id, cc, None)
    ok = await _delete_unit(db, unit, quote)
    return ok or not (quote["eligible"] and quote["amount"] > 0)


async def _delete_unit(db, unit, quote) -> bool:
    import ssh_service
    log = logging.getLogger("service_refund")
    pool = unit["pool"]
    if pool:
        for kind, sid, used in quote.get("services") or []:
            await asyncio.to_thread(db.record_usage_snapshot, kind, sid, used, source="refund")
    ok = True
    for account in unit["ssh"]:
        try:
            await ssh_service.account_action(db, account["account_id"], "delete")
        except Exception:
            log.exception("حذف حساب نود «%s» هنگام مرجوعی ناموفق بود.", account["account_id"])
            ok = False
    for link in unit["links"]:
        try:
            server = await asyncio.to_thread(db.get_panel_server, link["panel_server_id"])
            if not server or not await get_provider(server).delete_user(link["username"]):
                ok = False
                continue
        except Exception:
            log.exception("حذف پنل اضافه‌ی #%s هنگام مرجوعی ناموفق بود.", link["id"])
            ok = False
            continue
        if pool:
            await asyncio.to_thread(db.detach_quota_service, pool["id"], "vpn", f"panel_link:{link['id']}")
        await asyncio.to_thread(db.delete_config_panel_link, link["id"])
    return ok


def return_target(db, account, user_tg_id: int):
    """اگر حساب نود جزو سرویسی با مرجوعی باشد ("custom", id) یا ("node", id) می‌دهد."""
    if account.get("custom_config_id"):
        cc = db.get_custom_config_owned(account["custom_config_id"], user_tg_id)
        if cc and _product_policy(cc):
            return "custom", cc["id"]
    if account.get("node_subscription_id"):
        sub = db.get_node_subscription(account["node_subscription_id"])
        if (sub and sub["user_id"] == user_tg_id and sub["status"] == "active"
                and refund_policy.normalize(sub.get("refund_policy"))):
            return "node", sub["id"]
    return None


async def quote_node_refund(db, subscription_id: int, user_tg_id: int) -> dict:
    sub = await asyncio.to_thread(db.get_node_subscription, subscription_id)
    policy = refund_policy.normalize(sub.get("refund_policy"))
    base = await asyncio.to_thread(db.get_node_refund_base, subscription_id, user_tg_id)
    quote = _empty_quote("wallet", sub, {"window_hours": refund_policy.window_hours(policy), "reason": base["reason"]},
                         base["paid"])
    quote["policy"] = policy
    quote["volume_gb"] = float(sub["volume_gb"] or 0)
    if not base["eligible"]:
        return quote
    unit = await asyncio.to_thread(_load_unit, db, user_tg_id, None, sub)
    return await _finish_quote(db, quote, policy, base, sub, unit)


async def return_node_service(db, subscription_id: int, user_tg_id: int):
    """(quote، حذف‌شد، مبلغ برگشتی، نام سرویس)"""
    quote = await quote_node_refund(db, subscription_id, user_tg_id)
    sub = await asyncio.to_thread(db.get_node_subscription, subscription_id)
    name = sub["display_name"] or f"node-{subscription_id}"
    if quote["reason"] == "usage":
        return quote, False, 0, name
    unit = await asyncio.to_thread(_load_unit, db, user_tg_id, None, sub)
    amount = quote["amount"] if quote["eligible"] else 0
    if not await _delete_unit(db, unit, quote) and amount > 0:
        return quote, False, 0, name
    removed = await asyncio.to_thread(db.close_node_subscription, subscription_id, user_tg_id, amount)
    return quote, removed, amount if removed else 0, name


def wallet_refund_amount(quote: dict, panel_deleted: bool) -> int:
    return quote["amount"] if quote["eligible"] and quote["kind"] == "wallet" and panel_deleted else 0


async def grant_service_refund_credit(credit_db, user_tg_id: int, quote: dict, panel_deleted: bool, username: str) -> int:
    """بعد از حذف موفق کانفیگ نماینده، اعتبار حجمی یا موجودی محصول را به او برمی‌گرداند؛ مقدار برگشتی را می‌دهد."""
    if not (quote["eligible"] and quote["kind"] != "wallet" and panel_deleted and quote["amount"] > 0):
        return 0
    reason = f"بازگشت اعتبار حذف کانفیگ «{username}»"
    if quote["kind"] == "credit_unit":
        await asyncio.to_thread(credit_db.grant_reseller_product_credit, user_tg_id, quote["product_id"], quote["amount"], reason=reason)
    else:
        await asyncio.to_thread(credit_db.adjust_reseller_credit, user_tg_id, quote["amount"], reason=reason)
    return quote["amount"]


def refund_result_text(quote: dict, refunded: int) -> str:
    if refunded <= 0:
        return ""
    if quote["kind"] == "wallet":
        return tr(f"{refunded:,} تومان به کیف پول شما برگشت.")
    if quote["kind"] == "credit_unit":
        return tr(f"{refunded} عدد به موجودی محصول نمایندگی شما برگشت.")
    return tr(f"{refunded:,} گیگ به اعتبار نمایندگی شما برگشت.")


def _product_quote_text(quote: dict) -> str:
    if quote["eligible"]:
        mode = "بازگشت کامل وجه" if quote["mode"] == "full" else "بازگشت وجه با کسر مصرف"
        volume = f"{quote['volume_gb']:g} گیگ" if quote["volume_gb"] else "نامحدود"
        return tr(
            f"↩️ {mode}\n💰 مبلغ پرداختی: {quote['paid']:,} تومان\n"
            f"♻️ مبلغ برگشتی به کیف پول: {quote['amount']:,} تومان\n"
            f"(مصرف: {quote['used_gb']:.2f} از {volume}، {quote['used_days']:.1f} روز)"
        )
    if quote["reason"] == "window":
        return tr("ℹ️ مهلت مرجوعی این سرویس گذشته است؛ با حذف، چیزی برگردانده نمی‌شود.")
    if quote["reason"] == "altered":
        return tr("ℹ️ سرویس تمدید، منتقل یا تغییر داده شده و مرجوعی ندارد؛ با حذف، چیزی برگردانده نمی‌شود.")
    if quote["reason"] == "usage":
        return tr(BLOCKED_TEXT)
    return ""


def refund_quote_text(quote: dict) -> str:
    if quote.get("policy"):
        return _product_quote_text(quote)
    if quote["eligible"]:
        usage = f"(مصرف تا این لحظه: {quote['used_gb']:.2f} از {quote['volume_gb']} گیگ)"
        if quote["kind"] == "wallet":
            return tr(
                f"💰 مبلغ پرداختی: {quote['paid']:,} تومان\n"
                f"♻️ مبلغ برگشتی به کیف پول: {quote['amount']:,} تومان\n{usage}"
            )
        if quote["kind"] == "credit_unit":
            if quote["amount"] > 0:
                return tr(f"♻️ موجودی برگشتی به محصول نمایندگی شما: {quote['amount']} عدد\n{usage}")
            return tr(f"ℹ️ این کانفیگ مصرف داشته و موجودی محصول برنمی‌گردد.\n{usage}")
        return tr(f"♻️ اعتبار برگشتی به نمایندگی شما: {quote['amount']:,} گیگ\n{usage}")
    if quote["reason"] == "window":
        return tr(f"ℹ️ مهلت بازگشت وجه/اعتبار ({quote['window_hours']} ساعت پس از ساخت) گذشته است؛ با حذف، چیزی برگردانده نمی‌شود.")
    if quote["reason"] == "usage":
        return tr("ℹ️ در حال حاضر محاسبه‌ی مقدار برگشتی ممکن نیست (خطا در دریافت مصرف)؛ با حذف، چیزی برگردانده نمی‌شود.")
    return ""
#‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
# 		   		 		  	 	 		 		   		  	 	 		 			  		 				 			  	 
