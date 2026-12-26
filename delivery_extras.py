# -*- coding: utf-8 -*-
"""
افزونه‌های تحویل سفارش (مستقل از aiogram؛ هم بات و هم پنل وب/مینی‌اپ از آن استفاده می‌کنند):

۱) متن و استیکر اختصاصی هر محصول  (products.delivery_text / products.delivery_sticker)
۲) فایل‌های WireGuard / AmneziaWG / OpenVPN سرویس تحویل‌شده
   - فایل حساب‌های نودهای SSH/Linux Agent  (dedicated_sub.wg_files_for_config / ovpn_files_for_config)
   - در W-UI فقط آرشیو معتبر پنل با اجازهٔ صریح مدیر ارسال می‌شود.
   - وقتی گزینهٔ ZIP خاموش است، فقط پیام تحویل و لینک‌ها ارسال می‌شوند.

هیچ‌کدام از توابع این ماژول استثنا بالا نمی‌دهند: تحویل اصلی سفارش نباید به‌خاطر این افزونه‌ها خراب شود.
"""
import asyncio
import io
import logging
import sqlite3
from contextlib import closing
from pathlib import Path
import re
import zipfile
import zlib

import dedicated_sub

logger = logging.getLogger(__name__)

VPN_FILES_SETTING_KEY = "deliver_vpn_files_enabled"
MAX_FILES_PER_SERVICE = 20
MAX_ZIP_BYTES = 4 * 1024 * 1024  # سقف فایل ZIP کانفیگ‌های W-UI (هم‌اندازه‌ی سقف provider)
MAX_FILE_BYTES = 200 * 1024  # فایل کانفیگ چند کیلوبایت است؛ سقف برای جلوگیری از ارسال محتوای غیرعادی


def vpn_files_enabled(db) -> bool:
    if db is None:
        return False
    try:
        return db.get_setting(VPN_FILES_SETTING_KEY, "1") != "0"
    except Exception:
        return True


def wui_send_zip(server) -> bool:
    """کلید پنل W-UI برای ارسال ZIP در تلگرام. در حالت خاموش هیچ فایلی ارسال نمی‌شود."""
    try:
        return str(server["wui_send_zip"]).strip().lower() in ("1", "true")
    except (KeyError, IndexError, TypeError):
        return False


def _row_get(row, key, default=None):
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return default


def get_product_delivery_extras(db, order_id) -> tuple:
    """(متن اختصاصی محصول, file_id استیکر محصول) برای سفارش؛ مقدار خالی یعنی تنظیم نشده."""
    if db is None or not order_id:
        return "", ""
    try:
        order = db.get_order(int(order_id))
        if not order:
            return "", ""
        product_id = _row_get(order, "product_id")
        product = db.get_product(int(product_id)) if product_id else None
        if not product:
            return "", ""
        text = str(_row_get(product, "delivery_text", "") or "").strip()
        sticker = str(_row_get(product, "delivery_sticker", "") or "").strip()
        return text, sticker
    except Exception:
        logger.debug("خواندن متن/استیکر تحویل محصول ناموفق بود.", exc_info=True)
        return "", ""


DELIVERY_TEXT_DELAY_MAX = 60  # ثانیه
_bg_tasks = set()


def get_product_delivery_delay(db, order_id) -> int:
    """تأخیر (ثانیه) ارسال متن/استیکر اختصاصی محصول این سفارش؛ ۰ تا ۶۰، پیش‌فرض ۰ (فوری)."""
    if db is None or not order_id:
        return 0
    try:
        order = db.get_order(int(order_id))
        product_id = _row_get(order, "product_id") if order else None
        product = db.get_product(int(product_id)) if product_id else None
        value = int(_row_get(product, "delivery_text_delay", 0) or 0) if product else 0
        return max(0, min(DELIVERY_TEXT_DELAY_MAX, value))
    except Exception:
        logger.debug("خواندن تأخیر ارسال متن تحویل محصول ناموفق بود.", exc_info=True)
        return 0


def run_after(delay: int, coro_factory) -> None:
    """coro_factory() را پس از delay ثانیه در پس‌زمینه اجرا می‌کند تا تحویل اصلی سفارش معطل نماند.
    خطاها فقط لاگ می‌شوند (هرگز استثنا بالا نمی‌دهد)."""
    async def _runner():
        try:
            await asyncio.sleep(delay)
            await coro_factory()
        except Exception:
            logger.warning("ارسال تأخیری متن تحویل محصول ناموفق بود.", exc_info=True)
    task = asyncio.get_running_loop().create_task(_runner())
    _bg_tasks.add(task)  # نگه‌داشتن ارجاع تا task زودتر جمع نشود
    task.add_done_callback(_bg_tasks.discard)


def render_product_text(text: str, product_name: str = "", order_id=None) -> str:
    """جایگزینی متغیرهای ساده‌ی {product_name} و {order_id}؛ هر آکولاد ناشناخته دست‌نخورده می‌ماند."""
    out = str(text or "")
    out = out.replace("{product_name}", str(product_name or ""))
    out = out.replace("{order_id}", str(order_id or ""))
    return out


def _safe_filename(name: str, fallback: str) -> str:
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", str(name or "")).strip("._") or fallback
    if len(name) <= 80:
        return name
    stem, dot, ext = name.rpartition(".")
    return f"{stem[:79 - len(ext)]}.{ext}" if dot and len(ext) <= 10 else name[:80]


def rebuild_zip(raw: bytes) -> bytes:
    """زیپ پنل را به یک زیپ استاندارد (نام ASCII و یکتا) بازسازی می‌کند؛ b"" یعنی خواندنی نبود."""
    out, seen, total = io.BytesIO(), set(), 0
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
            for info in src.infolist():
                if info.is_dir():
                    continue
                total += info.file_size
                if total > MAX_ZIP_BYTES * 4:
                    return b""
                base = _safe_filename(info.filename.replace("\\", "/").rsplit("/", 1)[-1], "config")
                stem, dot, ext = base.rpartition(".")
                name, n = base, 1
                while name.lower() in seen:
                    n += 1
                    name = f"{stem}-{n}.{ext}" if dot else f"{base}-{n}"
                seen.add(name.lower())
                dst.writestr(name, src.read(info))
        if seen:
            with zipfile.ZipFile(io.BytesIO(out.getvalue())) as check:
                if check.testzip() or len(check.namelist()) != len(seen):
                    return b""
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError, EOFError, ValueError, zlib.error):
        return b""
    return out.getvalue() if seen else b""


def owner_links_for_files(db, order_id, links) -> list:
    """لینک اصلی سرویس‌های W-UI که با لینک‌های جدا تحویل شده‌اند، تا فایل‌هایشان جا نماند."""
    if db is None or not order_id:
        return []
    try:
        delivered = {dedicated_sub.upstream_for_link(db, link) for link in links}
        with db._get_conn() as conn:
            rows = conn.execute(
                "SELECT cc.subscription_url FROM custom_configs cc "
                "JOIN panel_servers ps ON ps.id=cc.panel_server_id "
                "WHERE cc.order_id=? AND LOWER(ps.panel_type)='wui' ORDER BY cc.id",
                (int(order_id),),
            ).fetchall()
        return [r["subscription_url"] for r in rows
                if r["subscription_url"] and r["subscription_url"] not in delivered]
    except Exception:
        logger.debug("پیدا کردن لینک اصلی برای فایل‌ها ناموفق بود.", exc_info=True)
        return []


def _live_wui_zip(db, server_id) -> bool:
    """Only an explicit, current opt-in from the service's own W-UI panel permits ZIP."""
    try:
        server = db.get_panel_server(int(server_id))
        if str(_row_get(server, "panel_type", "")).lower() != "wui":
            return False
        if not int(_row_get(server, "is_mirror", 0) or 0):
            return wui_send_zip(server)
        # A reseller's hidden copy is refreshed at provisioning, not on every admin edit.
        from config import DB_PATH
        uri = Path(DB_PATH).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as conn:
            conn.row_factory = sqlite3.Row
            source = conn.execute(
                "SELECT wui_send_zip FROM panel_servers "
                "WHERE id=? AND lower(panel_type)='wui' AND api_url=?",
                (server["mirror_source_id"], server["api_url"]),
            ).fetchone()
            return wui_send_zip(source)
    except (sqlite3.Error, OSError, KeyError, IndexError, TypeError, ValueError):
        logger.warning("Cannot verify W-UI ZIP setting for panel %s, skipping attachments", server_id)
        return False


async def send_vpn_documents(db, files, send_one):
    for doc in files:
        if doc.get("is_zip"):
            # Recheck after the header and again before each Telegram retry.
            async def allowed(panel_id=doc.get("wui_panel_id")):
                return await asyncio.to_thread(_live_wui_zip, db, panel_id)

            if await allowed():
                await send_one(doc, retry_if=allowed)
        else:
            await send_one(doc)


def _config_for_files(db, link, order_id):
    upstream = dedicated_sub.upstream_for_link(db, link)
    cc = db.ds_find_config_by_sub_url(upstream)
    if not order_id or cc is None or _row_get(cc, "order_id") == order_id:
        return cc
    # URL lookup returns the newest row, which can belong to a different panel.
    # A renewal may have no new config row, so keep its existing link in that case.
    with db._get_conn() as conn:
        match = conn.execute(
            "SELECT * FROM custom_configs WHERE order_id=? AND subscription_url=? ORDER BY id DESC LIMIT 1",
            (int(order_id), upstream),
        ).fetchone()
    return match if match is not None else cc


def wui_links_only(db, link, order_id=None):
    """Match both regular subscriptions and per-user links for text-only delivery."""
    if db is None:
        return False
    try:
        cc = _config_for_files(db, link, order_id)
        if cc is None:
            user = db.ds_user_link_by_upstream(dedicated_sub.upstream_for_link(db, link))
            cc = db.ds_get_config(user["config_id"]) if user is not None else None
        sid = _row_get(cc, "panel_server_id")
        panel = db.get_panel_server(int(sid)) if sid else None
        return (str(_row_get(panel, "panel_type", "")).lower() == "wui"
                and not _live_wui_zip(db, sid))
    except Exception:
        logger.debug("Could not identify W-UI link for delivery", exc_info=True)
        return False


async def _wui_documents(db, cc, server):
    """A W-UI service may add one ZIP or no attachment. Never send loose files."""
    sid = int(cc["panel_server_id"])
    if not await asyncio.to_thread(_live_wui_zip, db, sid):
        return []

    import panel_resync
    from panel_providers import get_provider
    effective = panel_resync._effective_server(server, cc)
    await panel_resync.heal_config(db, cc)
    if not await asyncio.to_thread(_live_wui_zip, db, sid):
        return []
    raw = await get_provider(effective).get_config_zip(cc["username"])
    if not raw or len(raw) > MAX_ZIP_BYTES:
        return []
    archive = await asyncio.to_thread(rebuild_zip, raw)
    if not archive or len(archive) > MAX_ZIP_BYTES:
        logger.warning("Skipping invalid W-UI ZIP for panel %s", sid)
        return []
    if not await asyncio.to_thread(_live_wui_zip, db, sid):
        return []
    return [{"filename": _safe_filename(f"{cc['username']}-configs.zip", "configs.zip"),
             "content": archive, "label": "📦 ZIP کانفیگ‌ها (WireGuard / OpenVPN)",
             "is_zip": True, "wui_panel_id": sid}]


async def collect_vpn_files(db, link: str, order_id=None) -> list:
    """فایل‌های WireGuard/OpenVPN سرویسی که این لینک اشتراک به آن تعلق دارد.
    خروجی: [{"filename", "content" (bytes), "label"}]؛ در هر خطا لیست خالی یا ناقص (هرگز استثنا)."""
    if db is None or not link or not vpn_files_enabled(db):
        return []
    try:
        cc = await asyncio.to_thread(_config_for_files, db, link, order_id)
    except Exception:
        logger.debug("پیدا کردن سرویس برای فایل‌های VPN ناموفق بود.", exc_info=True)
        return []
    if cc is None:
        return []

    # Resolve W-UI before collecting node files. An OFF panel must not emit a
    # file heading, trigger a config download, or fall back to loose profiles.
    try:
        server_id = _row_get(cc, "panel_server_id")
        server = await asyncio.to_thread(db.get_panel_server, int(server_id)) if server_id else None
        server_type = str(_row_get(server, "panel_type", "") or "").lower()
        if server_type == "wui":
            return await _wui_documents(db, cc, server)
    except Exception:
        logger.warning("Skipping unavailable panel attachments", exc_info=True)
        return []

    found = []
    try:
        found += await asyncio.to_thread(dedicated_sub.wg_files_for_config, db, cc["id"], cc)
        found += await asyncio.to_thread(dedicated_sub.ovpn_files_for_config, db, cc["id"], cc)
    except Exception:
        logger.warning("جمع‌آوری فایل‌های WireGuard/OpenVPN نودها ناموفق بود.", exc_info=True)

    limit = MAX_FILES_PER_SERVICE
    out = []
    for item in found:
        out.append({"filename": item["filename"], "content": str(item["profile"]).encode("utf-8"),
                    "label": item.get("remark") or item["filename"]})

    try:
        if server and server_type == "doctordns":
            from panel_providers import get_provider
            bundle = await get_provider(server).get_dns_bundle(cc["username"])
            for item in bundle.get("wg") or []:
                out.append({"filename": _safe_filename(item.get("filename"), "doctor-dns.conf"),
                            "content": str(item.get("profile") or "").encode("utf-8"),
                            "label": item.get("remark") or "WireGuard"})
            for item in bundle.get("ovpn") or []:
                out.append({"filename": _safe_filename(item.get("filename"), "doctor-dns.ovpn"),
                            "content": str(item.get("profile") or "").encode("utf-8"),
                            "label": item.get("remark") or "OpenVPN"})
    except Exception:
        logger.warning("دریافت فایل‌های کانفیگ از پنل Doctor DNS ناموفق بود.", exc_info=True)

    # حذف فایل خالی/عجیب، یکتاسازی نام فایل، سقف تعداد
    final, seen = [], {}
    for f in out:
        if not f["content"].strip() or len(f["content"]) > MAX_FILE_BYTES:
            continue
        name = f["filename"]
        if name in seen:
            seen[name] += 1
            stem, dot, ext = name.rpartition(".")
            name = f"{stem}-{seen[name]}.{ext}" if dot else f"{name}-{seen[name]}"
        else:
            seen[name] = 1
        final.append(dict(f, filename=name))
        if len(final) >= limit:
            break
    return final
