# -*- coding: utf-8 -*-
"""ترمیم کاربران قدیمی پنل بعد از تغییر نود/هاست/گروه روی خود پنل."""
import asyncio
import logging
import time

from panel_providers import get_provider
from panel_providers._http import load_json

logger = logging.getLogger(__name__)

HEAL_COOLDOWN = 600
_last_heal: dict = {}


def _server_for(db, cc):
    sid = cc["panel_server_id"] if "panel_server_id" in cc.keys() else None
    return db.get_panel_server(int(sid)) if sid else None


def _effective_server(server, cc):
    """مقصد (اینباند/گروه/interface) انتخاب‌شده‌ی محصول را که هنگام ساخت روی خود سرویس snapshot شده
    روی ردیف سرور اعمال می‌کند. بدون این، همگام‌سازی قالب، به‌جای مقصد محصول، «همه‌ی» مقصدهای قالب
    سرور را روی کاربر می‌نویسد (علت ارسال همه‌ی اینباندهای W-UI). NULL یعنی محصول قدیمی و قالب سرور."""
    try:
        raw = cc["panel_target_config"]
    except (KeyError, IndexError, TypeError):
        return server
    if not raw:
        return server
    from product_targets import apply_target_config
    return apply_target_config(server, raw)


def _snapshot_ok(provider, cc) -> bool:
    """پنل‌هایی که resync آن‌ها مجموعه‌ی مقصد را جایگزین میکند (W-UI) فقط برای سرویسی که مقصدش هنگام ساخت ثبت شده همگام میشوند.
    سرویس بدون snapshot (قدیمی/ساخته‌شده از مسیر بدون محصول) دست‌نخورده میماند، نه اینکه با قالب کل سرور بازنویسی شود."""
    if not getattr(provider, "resync_needs_snapshot", False):
        return True
    try:
        if not cc["panel_target_config"]:
            return False
    except (KeyError, IndexError, TypeError):
        return False
    try:
        ids = load_json(provider.server["group_ids"], None)
    except (KeyError, IndexError, TypeError, AttributeError):
        return False
    return isinstance(ids, list) and bool(ids)


async def heal_config(db, cc) -> bool:
    """یک سرویس بدون کانفیگ را با قالب فعلی پنل هم‌گام می‌کند؛ True یعنی تغییری اعمال شد."""
    if isinstance(cc, dict) and cc.get("is_user_link"):
        return False
    cid = int(cc["id"])
    now = time.monotonic()
    if now - _last_heal.get(cid, -HEAL_COOLDOWN) < HEAL_COOLDOWN:
        return False
    _last_heal[cid] = now
    try:
        server = await asyncio.to_thread(_server_for, db, cc)
        if not server:
            return False
        provider = get_provider(_effective_server(server, cc))
        if not getattr(provider, "supports_template_resync", False):
            return False
        if not _snapshot_ok(provider, cc):
            return False
        changed = await provider.resync_user_template(cc["username"])
        if changed:
            logger.warning("panel-resync: config=%s user=%s group_ids repaired", cid, cc["username"])
        return bool(changed)
    except Exception as exc:
        logger.warning("panel-resync failed config=%s: %s", cid, type(exc).__name__)
        return False


async def resync_server(db, server_id: int) -> dict:
    """همه‌ی سرویس‌های فعال یک پنل را با قالب فعلی هم‌گام می‌کند."""
    def _rows():
        with db._get_conn() as conn:
            return conn.execute(
                "SELECT id,username,panel_target_config FROM custom_configs WHERE panel_server_id=? "
                "AND COALESCE(status,'active') NOT IN ('deleted','cancelled')", (int(server_id),)).fetchall()
    rows = await asyncio.to_thread(_rows)
    server = await asyncio.to_thread(db.get_panel_server, int(server_id))
    result = {"total": len(rows), "changed": 0, "failed": 0}
    if not server:
        return result
    if not getattr(get_provider(server), "supports_template_resync", False):
        return result
    for row in rows:
        try:
            provider = get_provider(_effective_server(server, row))
            if not _snapshot_ok(provider, row):
                continue
            if await provider.resync_user_template(row["username"]):
                result["changed"] += 1
        except Exception:
            result["failed"] += 1
    return result
