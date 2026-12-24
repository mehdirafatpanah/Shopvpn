# -*- coding: utf-8 -*-
"""اعمال مقصدهای فعلی محصول (اینباند/گروه/پنل/نود) روی سرویس‌هایی که قبلاً ساخته شده‌اند."""
import asyncio
import json
import logging
import math
from datetime import datetime, timezone

import panel_resync
from panel_providers import get_provider
from product_targets import apply_target_config

logger = logging.getLogger(__name__)

_locks: dict = {}
_tasks: set = set()
_DEAD = "('deleted','cancelled','expired')"


def _col(row, key, default=None):
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return default


def _rows(db, sql, params):
    with db._get_conn() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def _services(db, product_id):
    return _rows(db, (
        "SELECT * FROM custom_configs WHERE source='direct_product' "
        f"AND COALESCE(status,'active') NOT IN {_DEAD} AND ("
        "source_product_id=? "
        "OR order_id IN (SELECT id FROM orders WHERE product_id=?) "
        "OR id IN (SELECT i.custom_config_id FROM bulk_batch_items i "
        "JOIN bulk_batches b ON b.id=i.batch_id WHERE b.product_id=?)) ORDER BY id"
    ), (product_id, product_id, product_id))


def _remaining_days(expires_at, duration_days):
    """(روز باقی‌مانده، منقضی؟)؛ صفر روز یعنی نامحدود یا هنوز شروع‌نشده."""
    if not expires_at:
        return float(duration_days or 0), False
    end = datetime.fromisoformat(str(expires_at).replace("Z", "+00:00"))
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    seconds = (end - datetime.now(timezone.utc)).total_seconds()
    return max(seconds, 0) / 86400, seconds <= 0


def _pool_expiry(db, pool_id, fallback):
    pool = db.get_quota_pool(pool_id) if pool_id else None
    return (pool or {}).get("expires_at") or fallback


def _inbounds(server):
    try:
        ids = json.loads(_col(server, "xui_inbound_ids") or "[]")
    except (TypeError, ValueError):
        ids = []
    if not ids and _col(server, "xui_inbound_id"):
        ids = [_col(server, "xui_inbound_id")]
    return [int(i) for i in ids]


async def _sync_binding(db, server_id, username, new_config, old_config) -> bool:
    server = db.get_panel_server(int(server_id))
    if not server:
        return False
    server = dict(server)
    effective = dict(apply_target_config(server, new_config))
    provider = get_provider(effective)
    if str(server.get("panel_type") or "").lower() in ("3xui", "threexui"):
        wanted = _inbounds(effective)
        previous = _inbounds(apply_target_config(server, old_config)) if old_config else []
        return await provider.sync_inbounds(username, wanted, [i for i in previous if i not in wanted])
    if not getattr(provider, "supports_template_resync", False):
        return False
    if not panel_resync._snapshot_ok(provider, {"panel_target_config": new_config}):
        return False
    return bool(await provider.resync_user_template(username))


def _dump(config):
    if not config:
        return None
    return config if isinstance(config, str) else json.dumps(config, ensure_ascii=False)


def _ensure_pool(db, service) -> int:
    pool = db.quota_pool_for_custom_config(service["id"])
    if pool:
        return int(pool["id"])
    pending = not service.get("expires_at") and service.get("start_on_first_use") and service.get("duration_days")
    pool_id = db.create_quota_pool(
        int(service["user_id"]), float(service.get("volume_gb") or 0), service.get("expires_at"),
        label=f"sync #{service['id']}",
        metadata={"first_use_pending": True, "first_use_days": float(service["duration_days"])} if pending else None)
    try:
        db.attach_custom_config_to_quota_pool(pool_id, service["id"])
    except Exception:
        db.delete_quota_pool(pool_id)
        raise
    return int(pool_id)


async def _add_panel(db, product, service, server_id, config, days, first_use):
    import dedicated_sub
    from direct_panel_provision import _provision_vpn, ProvisionError
    off = dedicated_sub.panels_dsub_off_message(db, [server_id])
    if off:
        raise ProvisionError(off)
    item = dict(product)
    item["duration_days"] = math.ceil(days)
    item["auto_provision_volume_gb"] = service.get("volume_gb") or 0
    built = (await _provision_vpn(
        db, item, quantity=1, user_id=service["user_id"], order_id=service.get("order_id"),
        shared_pool=True, server_id=server_id, register=False,
        target_config_override=_dump(config), first_use_override=first_use))[0]
    link_id = None
    try:
        pool_id = _ensure_pool(db, service)
        link_id = db.add_config_panel_link(service["id"], server_id, built["username"],
                                           built["subscription_url"], target_config=config)
        db.attach_quota_service(pool_id, "vpn", f"panel_link:{link_id}", node_id=server_id)
    except Exception:
        if link_id:
            db.delete_config_panel_link(link_id)
        await get_provider(db.get_panel_server(server_id)).delete_user(built["username"])
        raise


async def _add_node(db, product, service, node_id, protocol, days, first_use, pool_id):
    from direct_panel_provision import provision_ssh_direct
    item = dict(product)
    item["duration_days"] = days
    item["auto_provision_volume_gb"] = service.get("volume_gb") or 0
    return (await provision_ssh_direct(
        db, item, quantity=1, user_id=service["user_id"], order_id=service.get("order_id"),
        allow_openvpn=True, node_id=node_id, pool_id=pool_id, protocol=protocol,
        first_use=first_use, create_node_subscription=False))[0]


def _missing_nodes(db, node_ids, protocols, column, owner_id):
    from ssh_service import node_protocols
    have = {(int(r["node_id"]), r["protocol"]) for r in _rows(
        db, f"SELECT node_id,protocol FROM ssh_accounts WHERE {column}=? AND status<>'deleted'", (owner_id,))}
    nodes = {int(n["id"]): n for n in db.list_ssh_nodes(active_only=True)}
    return [(nid, p) for nid in node_ids if nid in nodes
            for p in protocols if p in node_protocols(nodes[nid]) and (nid, p) not in have]


async def _sync_service(db, product, service, targets, extra_configs, allow_new) -> bool:
    import dedicated_sub
    from direct_panel_provision import _product_ssh_protocols
    changed = False
    primary = int(service["panel_server_id"])
    pool = db.quota_pool_for_custom_config(service["id"])
    expires_at = (pool or {}).get("expires_at") or service.get("expires_at")
    days, expired = _remaining_days(expires_at, service.get("duration_days"))
    if expired:
        return False

    if primary == int(_col(product, "provision_server_id") or 0):
        config = _col(product, "provision_target_config")
        changed |= await _sync_binding(db, primary, service["username"], config,
                                       service.get("panel_target_config"))
        if config != service.get("panel_target_config"):
            with db._get_conn() as conn:
                conn.execute("UPDATE custom_configs SET panel_target_config=? WHERE id=?",
                             (config, service["id"]))

    links = {int(l["panel_server_id"]): l for l in db.panel_links_for_config(service["id"])}

    # مقصدی که از محصول حذف شده باید از سرویس‌های قبلی هم جدا شود؛ نگه‌داشتن
    # لینک/اکانت قدیمی باعث می‌شود کاربر بعد از ویرایش محصول همچنان به پنل قبلی وصل شود.
    for server_id, link in list(links.items()):
        if server_id in targets["panels"]:
            continue
        server = db.get_panel_server(server_id)
        if not server:
            # سرور از دیتابیس حذف شده؛ رکورد محلی دیگر قابل استفاده نیست.
            db.delete_config_panel_link(int(link["id"]))
            links.pop(server_id, None)
            changed = True
            continue
        try:
            deleted = await get_provider(server).delete_user(link["username"])
            if deleted is False:
                # کاربر از قبل روی پنل حذف شده است؛ پاکسازی رکورد محلی همچنان امن است.
                pass
            db.delete_config_panel_link(int(link["id"]))
            links.pop(server_id, None)
            changed = True
        except Exception as exc:
            # در صورت قطعی پنل، رکورد را نگه می‌داریم تا همگام‌سازی بعدی دوباره تلاش کند.
            try:
                db.mark_config_panel_link_delete_pending(int(link["id"]))
            except Exception:
                logger.warning("could not mark removed panel link pending: %s", link["id"], exc_info=True)
            raise RuntimeError(f"حذف سرویس از پنل حذف‌شده #{server_id} ناموفق بود: {exc}") from exc

    for server_id, link in links.items():
        config = extra_configs.get(server_id)
        changed |= await _sync_binding(db, server_id, link["username"], _dump(config), link.get("target_config"))
        with db._get_conn() as conn:
            conn.execute("UPDATE config_panel_links SET target_config=? WHERE id=?", (_dump(config), link["id"]))

    if not allow_new or service.get("enabled") == 0:
        return changed

    new_panels = [p for p in targets["panels"] if p != primary and p not in links]
    new_nodes = _missing_nodes(db, targets["ssh"], _product_ssh_protocols(product),
                               "custom_config_id", service["id"])
    if not new_panels and not new_nodes:
        return changed
    if not dedicated_sub.is_enabled(db):
        raise RuntimeError("برای افزودن پنل/نود به سرویس‌های قبلی، ساب اختصاصی باید فعال باشد.")
    service = dict(service, expires_at=expires_at)
    first_use = bool(not expires_at and service.get("start_on_first_use") and days)
    for server_id in new_panels:
        await _add_panel(db, product, service, server_id, extra_configs.get(server_id), days, first_use)
        changed = True
    for node_id, protocol in new_nodes:
        account = await _add_node(db, product, service, node_id, protocol, days, first_use,
                                  _ensure_pool(db, service))
        db.link_ssh_account_to_config(account["account_id"], service["id"])
        changed = True
    return changed


async def _sync_node_subscription(db, product, sub, targets) -> bool:
    from direct_panel_provision import _product_ssh_protocols
    expires_at = _pool_expiry(db, sub.get("quota_pool_id"), sub.get("expires_at"))
    days, expired = _remaining_days(expires_at, sub.get("duration_days"))
    if expired or not sub.get("quota_pool_id"):
        return False
    missing = _missing_nodes(db, targets["ssh"], _product_ssh_protocols(product),
                             "node_subscription_id", sub["id"])
    service = {"user_id": sub["user_id"], "order_id": sub.get("order_id"), "volume_gb": sub.get("volume_gb")}
    for node_id, protocol in missing:
        account = await _add_node(db, product, service, node_id, protocol, days,
                                  bool(not expires_at and days), sub["quota_pool_id"])
        db.link_ssh_account_to_node_subscription(account["account_id"], int(sub["id"]))
    return bool(missing)


async def sync_product_services(db, product_id: int) -> dict:
    """سرویس‌های زنده‌ی محصول را با مقصدهای فعلی هم‌گام می‌کند؛ مقصدهای حذف‌شده از لینک‌های پنل جدا می‌شوند و مقصدهای جدید افزوده می‌شوند."""
    from reseller_auto_provision import credit_owner_id
    product_id = int(product_id)
    result = {"total": 0, "changed": 0, "failed": 0, "errors": []}
    lock = _locks.setdefault((str(getattr(db, "db_path", id(db))), product_id), asyncio.Lock())
    async with lock:
        product = db.get_product(product_id)
        if not product or not product["is_auto_provision"]:
            return result
        targets = db.product_target_counts(product)
        extra_configs = db.get_product_extra_targets(product_id)["panel_target_configs"]
        allow_new = not credit_owner_id(db)
        jobs = [(_sync_service, s, (targets, extra_configs, allow_new)) for s in _services(db, product_id)]
        if allow_new:
            jobs += [(_sync_node_subscription, s, (targets,)) for s in _rows(
                db, "SELECT * FROM node_subscriptions WHERE product_id=? AND status='active'", (product_id,))]
        result["total"] = len(jobs)
        for func, row, args in jobs:
            try:
                if await func(db, product, row, *args):
                    result["changed"] += 1
            except Exception as exc:
                result["failed"] += 1
                if len(result["errors"]) < 5:
                    result["errors"].append(f"#{row['id']}: {exc}"[:200])
                logger.warning("product-sync product=%s service=%s failed: %s", product_id, row["id"], exc)
    return result


def schedule_sync(db, product_id: int, admin_id: int) -> None:
    """همگام‌سازی پس‌زمینه بعد از ویرایش محصول؛ نتیجه در لاگ عملیات ادمین ثبت می‌شود."""
    async def _run():
        try:
            r = await sync_product_services(db, product_id)
            if r["total"]:
                detail = f"محصول #{product_id}: {r['changed']} از {r['total']} سرویس آپدیت شد، {r['failed']} خطا"
                if r["errors"]:
                    detail += " | " + " | ".join(r["errors"])
                db.log_admin_action(admin_id, "product_sync", detail, "product", product_id)
        except Exception:
            logger.exception("product-sync crashed (product=%s)", product_id)

    task = asyncio.get_running_loop().create_task(_run())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
