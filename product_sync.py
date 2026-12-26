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


def _unsupported_nodes(db, node_ids, protocols) -> str:
    from ssh_service import node_protocols
    nodes = {int(n["id"]): n for n in db.list_ssh_nodes(active_only=True)}
    bad = [f"#{nid}" for nid in node_ids
           if nid not in nodes or not set(protocols) & set(node_protocols(nodes[nid]))]
    if not bad:
        return ""
    return f"نود {', '.join(bad)} غیرفعال است یا پروتکل‌های محصول را ندارد و اضافه نشد."


async def _remove_stale_nodes(db, targets, protocols, column, owner_id, keep_one=False) -> bool:
    """حساب‌های نود/پروتکلی که دیگر در محصول نیستند حذف می‌شوند؛ مصرف قبلی در استخر می‌ماند."""
    if not targets["ssh"] and not targets["panels"]:
        return False
    rows = _rows(db, f"SELECT * FROM ssh_accounts WHERE {column}=? AND status<>'deleted'", (owner_id,))
    stale = [r for r in rows if int(r["node_id"]) not in targets["ssh"] or r["protocol"] not in protocols]
    if not stale or (keep_one and len(stale) == len(rows)):
        return False
    from ssh_providers import get_ssh_provider
    from quota_reconciler import _env_secret_resolver
    nodes = {int(n["id"]): n for n in db.list_ssh_nodes()}
    for row in stale:
        node = nodes.get(int(row["node_id"]))
        if node:
            provider = get_ssh_provider(node, secret_resolver=_env_secret_resolver)
            await provider.delete_account(row["account_id"])
        if row.get("quota_pool_id"):
            db.detach_quota_service(int(row["quota_pool_id"]), "ssh", row["account_id"])
        db.delete_ssh_account_record(int(row["id"]))
    return True


async def _poll_usage(db, service_id):
    try:
        from quota_reconciler import QuotaReconciler
        await QuotaReconciler(db)._poll_vpn(service_id)
    except Exception:
        logger.warning("final usage poll failed: %s", service_id, exc_info=True)


async def _create_primary(db, product, service, server_id, config, days, first_use):
    from direct_panel_provision import _provision_vpn
    item = dict(product)
    item["duration_days"] = math.ceil(days)
    item["auto_provision_volume_gb"] = service.get("volume_gb") or 0
    return (await _provision_vpn(
        db, item, quantity=1, user_id=service["user_id"], order_id=service.get("order_id"),
        shared_pool=True, server_id=server_id, register=False,
        target_config_override=_dump(config), first_use_override=first_use))[0]


async def _move_primary(db, product, service, dest_id, config, link, days, first_use):
    """پنل اصلیِ حذف‌شده را با پنل جدید محصول جایگزین می‌کند؛ توکن لینک اختصاصی ثابت می‌ماند."""
    cc_id = int(service["id"])
    sid = f"custom_config:{cc_id}"
    _ensure_pool(db, service)
    await _poll_usage(db, sid)
    built = None
    if link:
        await _poll_usage(db, f"panel_link:{link['id']}")
        username, url = link["username"], link["subscription_url"]
    else:
        built = await _create_primary(db, product, service, dest_id, config, days, first_use)
        username, url = built["username"], built["subscription_url"]
    old = db.get_panel_server(int(service["panel_server_id"]))
    if old:
        try:
            await get_provider(old).delete_user(service["username"])
        except Exception:
            if built:
                await get_provider(db.get_panel_server(dest_id)).delete_user(username)
            raise
    if not _rows(db, "SELECT 1 FROM usage_snapshots WHERE service_kind='vpn' AND service_id=?", (sid,)):
        db.record_usage_snapshot("vpn", sid, 0)
    with db._get_conn() as conn:
        if link:
            lid = f"panel_link:{link['id']}"
            row = conn.execute("SELECT used_bytes,source_used_bytes FROM usage_snapshots "
                               "WHERE service_kind='vpn' AND service_id=?", (lid,)).fetchone()
            used, raw = (int(row["used_bytes"] or 0), int(row["source_used_bytes"] or 0)) if row else (0, 0)
            conn.execute("UPDATE usage_snapshots SET used_bytes=used_bytes+?, source_used_bytes=?, "
                         "counter_offset_bytes=used_bytes+?-? WHERE service_kind='vpn' AND service_id=?",
                         (used, raw, used, raw, sid))
            for table in ("usage_snapshots", "quota_pool_members", "quota_enforcement_state"):
                conn.execute(f"DELETE FROM {table} WHERE service_kind='vpn' AND service_id=?", (lid,))
            conn.execute("DELETE FROM config_panel_links WHERE id=?", (link["id"],))
        else:
            db.pm_rebase_snapshot(conn, sid)
        conn.execute("DELETE FROM quota_enforcement_state WHERE service_kind='vpn' AND service_id=?", (sid,))
        conn.execute("UPDATE custom_configs SET panel_server_id=?, username=?, subscription_url=?, "
                     "panel_target_config=? WHERE id=?", (dest_id, username, url or "", _dump(config), cc_id))
        conn.execute("DELETE FROM credential_index WHERE config_id=?", (cc_id,))
    db.add_custom_config_history(cc_id, "product_sync", f"پنل اصلی به #{dest_id} تغییر کرد")


async def _convert_node_subscription(db, product, sub, targets, extra_configs, days, first_use) -> int:
    """اشتراک فقط‌نودی را به سرویس پنلی تبدیل می‌کند تا پنل جدید روی همان لینک بیاید."""
    import dedicated_sub
    from direct_panel_provision import ProvisionError
    if not dedicated_sub.is_enabled(db):
        raise ProvisionError("برای افزودن پنل، ساب اختصاصی باید فعال باشد.")
    off = dedicated_sub.panels_dsub_off_message(db, targets["panels"])
    if off:
        raise ProvisionError(off)
    server_id = targets["panels"][0]
    config = (_col(product, "provision_target_config") if server_id == int(_col(product, "provision_server_id") or 0)
              else extra_configs.get(server_id))
    sub_id = int(sub["id"])
    db.ds_node_sub_get_or_create_token(sub_id)
    built = await _create_primary(db, product, sub, server_id, config, days, first_use)
    cc_id = None
    try:
        cc_id = db.add_custom_config(
            sub["user_id"], server_id, built["username"], sub.get("volume_gb") or 0,
            math.ceil(float(sub.get("duration_days") or 0)), built["subscription_url"],
            order_id=sub.get("order_id"), expires_at=_pool_expiry(db, sub["quota_pool_id"], sub.get("expires_at")),
            source="direct_product", start_on_first_use=first_use, panel_target_config=_dump(config))
        db.attach_custom_config_to_quota_pool(sub["quota_pool_id"], cc_id)
        with db._get_conn() as conn:
            token = conn.execute("SELECT token FROM node_subscriptions WHERE id=?", (sub_id,)).fetchone()["token"]
            conn.execute("UPDATE node_subscriptions SET token=NULL, status='converted' WHERE id=?", (sub_id,))
            conn.execute("UPDATE custom_configs SET source_product_id=?, sub_token=?, display_name=? WHERE id=?",
                         (int(product["id"]), token, sub.get("display_name") or None, cc_id))
            conn.execute("UPDATE custom_configs SET refund_policy=(SELECT refund_policy FROM node_subscriptions WHERE id=?), "
                         "created_at=(SELECT created_at FROM node_subscriptions WHERE id=?) WHERE id=?", (sub_id, sub_id, cc_id))
            conn.execute("UPDATE ssh_accounts SET custom_config_id=?, node_subscription_id=NULL "
                         "WHERE node_subscription_id=?", (cc_id, sub_id))
            conn.execute("UPDATE bulk_batch_items SET custom_config_id=? WHERE ssh_account_id IN "
                         "(SELECT account_id FROM ssh_accounts WHERE custom_config_id=?)", (cc_id, cc_id))
            conn.execute("UPDATE orders SET renewal_target_kind='custom', renewal_target_id=? "
                         "WHERE is_renewal=1 AND renewal_target_kind='node' AND renewal_target_id=?", (cc_id, sub_id))
    except Exception:
        if cc_id:
            with db._get_conn() as conn:
                conn.execute("DELETE FROM quota_pool_members WHERE service_kind='vpn' AND service_id=?",
                             (f"custom_config:{int(cc_id)}",))
                conn.execute("DELETE FROM custom_configs WHERE id=?", (cc_id,))
        await get_provider(db.get_panel_server(server_id)).delete_user(built["username"])
        raise
    return cc_id


async def _replace_primary(db, product, service, targets, extra_configs, links, days, allow_new, errors):
    import dedicated_sub
    cc_id, old_id = int(service["id"]), int(service["panel_server_id"])
    if _rows(db, "SELECT 1 FROM custom_config_history WHERE custom_config_id=? AND event_type='panel_migration'",
             (cc_id,)):
        return None
    if not allow_new or service.get("enabled") == 0:
        return None
    if not dedicated_sub.is_enabled(db) or not (
            dedicated_sub.panel_enabled(db, old_id) or dedicated_sub._is_multi_target_config(db, cc_id)):
        errors.append("پنل اصلی عوض نشد: کاربر لینک مستقیم پنل دارد و ساب اختصاصی برای آن خاموش است.")
        return None
    dest = targets["panels"][0]
    off = dedicated_sub.panels_dsub_off_message(db, [dest])
    if off:
        errors.append(off)
        return None
    config = (_col(product, "provision_target_config") if dest == int(_col(product, "provision_server_id") or 0)
              else extra_configs.get(dest))
    first_use = bool(not service.get("expires_at") and service.get("start_on_first_use") and days)
    try:
        await _move_primary(db, product, service, dest, config, links.get(dest), days, first_use)
    except Exception as exc:
        errors.append(f"تغییر پنل اصلی ناموفق بود: {exc}")
        return None
    links.pop(dest, None)
    return dest


async def _sync_service(db, product, service, targets, extra_configs, allow_new) -> bool:
    import dedicated_sub
    from direct_panel_provision import _product_ssh_protocols
    changed = False
    errors = []
    primary = int(service["panel_server_id"])
    pool = db.quota_pool_for_custom_config(service["id"])
    expires_at = (pool or {}).get("expires_at") or service.get("expires_at")
    days, expired = _remaining_days(expires_at, service.get("duration_days"))
    if expired:
        return False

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
            errors.append(f"حذف سرویس از پنل حذف‌شده #{server_id} ناموفق بود: {exc}")

    if targets["panels"] and primary not in targets["panels"]:
        moved = await _replace_primary(db, product, service, targets, extra_configs, links, days, allow_new, errors)
        if moved:
            primary, service, changed = moved, dict(db.ds_get_config(service["id"])), True
    elif not targets["panels"]:
        errors.append("همه‌ی پنل‌ها از محصول حذف شده‌اند؛ سرویس پنلی قبلی دست‌نخورده ماند.")

    if primary in targets["panels"]:
        config = (_col(product, "provision_target_config") if primary == int(_col(product, "provision_server_id") or 0)
                  else _dump(extra_configs.get(primary)))
        try:
            changed |= await _sync_binding(db, primary, service["username"], config,
                                           service.get("panel_target_config"))
            if config != service.get("panel_target_config"):
                with db._get_conn() as conn:
                    conn.execute("UPDATE custom_configs SET panel_target_config=? WHERE id=?",
                                 (config, service["id"]))
        except Exception as exc:
            errors.append(f"همگام‌سازی پنل اصلی ناموفق بود: {exc}")

    for server_id, link in links.items():
        if server_id == primary or server_id not in targets["panels"]:
            continue
        config = extra_configs.get(server_id)
        try:
            changed |= await _sync_binding(db, server_id, link["username"], _dump(config), link.get("target_config"))
            with db._get_conn() as conn:
                conn.execute("UPDATE config_panel_links SET target_config=? WHERE id=?", (_dump(config), link["id"]))
        except Exception as exc:
            errors.append(f"همگام‌سازی پنل #{server_id} ناموفق بود: {exc}")

    protocols = _product_ssh_protocols(product)

    async def done():
        nonlocal changed
        changed |= await _remove_stale_nodes(db, targets, protocols, "custom_config_id", service["id"])
        if errors:
            raise RuntimeError(" | ".join(errors))
        return changed

    if not allow_new or service.get("enabled") == 0:
        return await done()

    unsupported = _unsupported_nodes(db, targets["ssh"], protocols)
    if unsupported:
        errors.append(unsupported)
    new_panels = [p for p in targets["panels"] if p != primary and p not in links]
    new_nodes = _missing_nodes(db, targets["ssh"], protocols, "custom_config_id", service["id"])
    if not new_panels and not new_nodes:
        return await done()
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
    return await done()


async def _sync_node_subscription(db, product, sub, targets, extra_configs) -> bool:
    from direct_panel_provision import _product_ssh_protocols
    expires_at = _pool_expiry(db, sub.get("quota_pool_id"), sub.get("expires_at"))
    days, expired = _remaining_days(expires_at, sub.get("duration_days"))
    if expired or not sub.get("quota_pool_id"):
        return False
    if targets["panels"]:
        cc_id = await _convert_node_subscription(db, product, sub, targets, extra_configs, days,
                                                 bool(not expires_at and days))
        await _sync_service(db, product, dict(db.ds_get_config(cc_id)), targets, extra_configs, True)
        return True
    protocols = _product_ssh_protocols(product)
    missing = _missing_nodes(db, targets["ssh"], protocols, "node_subscription_id", sub["id"])
    service = {"user_id": sub["user_id"], "order_id": sub.get("order_id"), "volume_gb": sub.get("volume_gb")}
    for node_id, protocol in missing:
        account = await _add_node(db, product, service, node_id, protocol, days,
                                  bool(not expires_at and days), sub["quota_pool_id"])
        db.link_ssh_account_to_node_subscription(account["account_id"], int(sub["id"]))
    removed = await _remove_stale_nodes(db, targets, protocols, "node_subscription_id", sub["id"], keep_one=True)
    unsupported = _unsupported_nodes(db, targets["ssh"], protocols)
    if unsupported:
        raise RuntimeError(unsupported)
    return bool(missing) or removed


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
            jobs += [(_sync_node_subscription, s, (targets, extra_configs)) for s in _rows(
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
