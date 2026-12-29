# -*- coding: utf-8 -*-
#‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
"""
پنل مدیریت وب کاملاً مستقل ShopVPN - خارج از تلگرام.

لاگین با یوزرنیم/پسورد (نه initData). روی دیتابیس بات اصلی کار می‌کند.
اجرا: uvicorn admin_panel.server:app --host 127.0.0.1 --port 8002
اولین حساب (owner) را با دستور زیر بساز:
    python -m admin_panel.create_admin <username> <password>
"""

import asyncio
import base64
import contextvars
import csv
import hmac
import io
import json
import zipfile
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
import tempfile
import subprocess
import shutil
from urllib.parse import urlparse
from urllib.parse import quote
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any

from i18n import tr, set_language, reset_language, normalize_language, LANGUAGE_CATALOG
from notification_i18n import localized_payload
from fastapi import FastAPI, Request, Response, Depends, HTTPException, UploadFile, File, Form, Query
from fastapi.responses import HTMLResponse, FileResponse, JSONResponse, PlainTextResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware


class NoCacheStaticFiles(StaticFiles):
    """StaticFiles که به مرورگر می‌گه هر بار فایل رو revalidate کنه (ETag/
    Last-Modified) و بدون سوال‌کردن از سرور کش نکنه. جواب سرور معمولاً با
    304 برمی‌گرده، پس ترافیک زیاد نمی‌شه، ولی هیچ نسخه‌ی قدیمی هم کش نمی‌مونه."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if response.status_code in (200, 304) and (
            b"v=" in scope.get("query_string", b"") or path.startswith("fonts/") and path.endswith(".woff2")
        ):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response
from pydantic import BaseModel

from config import DB_PATH, BOT_TOKEN, OWNER_ID, ADMIN_PANEL_SECRET, VAPID_PUBLIC_KEY, resolve_db_path, API_BASE_URL, RESELLER_DBS_DIR
import donate
import donate_guard

donate_guard.report()
from database import Database, WEB_ADMIN_PERMISSIONS, MENU_BUTTON_META
import button_registry
import extra_gateway_registry
import extra_settings_schema
import bot_profile
from admin_panel.security import (
    hash_password, verify_password, create_session_token, verify_session_token, refresh_session_token,
    generate_totp_secret, verify_totp, totp_uri, generate_backup_codes, hash_backup_code,
)
from admin_panel import mobile_auth
from asset_versioning import file_digest, static_version, ApiNoStoreMiddleware
from admin_panel.telegram_notify import (
    send_message as tg_send,
    send_photo as tg_send_photo,
    upload_photo_get_file_id as tg_upload_photo_get_file_id,
    upload_media_get_file_id as tg_upload_media_get_file_id,
    send_saved_part as tg_send_saved_part,
    send_voice as tg_send_voice,
    send_document as tg_send_document,
    fetch_telegram_file,
    get_me as tg_get_me,
)
from admin_panel.config_delivery_web import deliver_config_to_user_web
from admin_panel.webpush import PUSH_ENABLED, send_push
import fcm_client
import report_router
import premium_emoji
from reseller_auto_provision import provision_auto_config, is_volume_credit_bot, ProvisionError
from service_refund import quote_service_refund, refund_quote_text, grant_service_refund_credit, refund_result_text
from service_alerts import send_service_alert_sync
from direct_panel_provision import delivery_links, provision_direct, ProvisionError as DirectProvisionError
import bulk_naming
from db.bulk_ops import bulk_unit_state
from stock_alerts import check_and_notify_low_stock
import ai_support
from db.tickets import PRIORITIES as TICKET_PRIORITIES, normalize_priority as ticket_priority, norm_search, search_tokens
import web_assistant
from renewal_engine import execute_renewal, RenewalError
import leak_index
from panel_capabilities import product_capabilities, normalize_user_limit, USER_LIMIT, node_capabilities, all_panels_support
from panel_providers import (
    get_provider, PanelError, PanelUsernameTakenError, PANEL_TYPE_LABELS,
    PROVIDERS, SUB_BASE_URL_PANEL_TYPES, INBOUND_SELECT_PANEL_TYPES, TEMPLATE_BASED_PANEL_TYPES, connect_needs_template, panel_server_is_ready,
    SINGLE_INBOUND_PANEL_TYPES, TOKEN_ONLY_PANEL_TYPES, NO_SETUP_PANEL_TYPES, TEMPLATE_PROMPTS,
    parse_xui_inbound_ids,
)
from renewal_reminders import STATUS_KEY_LAST_RUN, STATUS_KEY_LAST_DATE_SENT, STATUS_KEY_LAST_VOLUME_SENT
from backup import create_backup, restore_backup, is_valid_sqlite_db, telegram_parts
import account_naming
import exchange_rate
import geo_scan
import world_map
import payment_engine
import custom_gateway_payment
import web_entry_gate

logger = logging.getLogger("admin_panel.server")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
COOKIE_NAME = "panel_session"
NOTIFY_POLL_SECONDS = 15

app = FastAPI(title="ShopVPN Admin Panel")

# Backend i18n: every API request gets a language context from the frontend header.
# The frontend sends X-Language based on its persisted sv-lang setting.
@app.middleware("http")
async def _i18n_request_language(request: Request, call_next):
    language = normalize_language(request.headers.get("x-language") or request.headers.get("accept-language"))
    token = set_language(language)
    try:
        response = await call_next(request)
        response.headers["Content-Language"] = language
        return response
    finally:
        reset_language(token)

app.add_middleware(ApiNoStoreMiddleware)
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=6)
main_db = Database(DB_PATH)
main_db.init_db(owner_id=OWNER_ID)

# ------------------------------------------------------- secret entry path --
# مسیر ورود مخفی (اختیاری، پیش‌فرض خاموش). جزئیات در web_entry_gate.py.
_GATE_PASS_PREFIXES = ("/api/", "/app/")


def _gate_secure(request: Request) -> bool:
    return request.headers.get("x-forwarded-proto", request.url.scheme) == "https"


def _gate_set_cookie(response: Response, request: Request, slug: str) -> None:
    response.set_cookie(
        web_entry_gate.COOKIE_NAME, web_entry_gate.cookie_value(ADMIN_PANEL_SECRET, slug),
        max_age=web_entry_gate.COOKIE_MAX_AGE, httponly=True, samesite="lax",
        secure=_gate_secure(request), path="/",
    )


def _gate_is_internal(request: Request) -> bool:
    client = request.client.host if request.client else ""
    proxied = request.headers.get("x-real-ip") or request.headers.get("x-forwarded-for")
    return client in ("127.0.0.1", "::1") and not proxied


def _gate_denied(request: Request) -> Response:
    """صفحه‌ی خطای طراحی‌شده برای مرورگر؛ JSON ساده برای درخواست‌های برنامه‌نویسی."""
    if web_entry_gate.is_document_navigation(request.headers):
        return HTMLResponse(
            web_entry_gate.ERROR_PAGE_HTML, status_code=404,
            headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow"},
        )
    return JSONResponse({"detail": "Not Found"}, status_code=404)


@app.middleware("http")
async def _entry_path_gate(request: Request, call_next):
    enabled, slug = web_entry_gate.get_config()
    if not enabled:
        return await call_next(request)
    path = request.url.path
    prefix = "/" + slug
    # ۱) آدرس با مسیر مخفی: همان‌جا (بدون ریدایرکت) سرو می‌شود تا مسیر در آدرس‌بار بماند.
    if path == prefix or path.startswith(prefix + "/"):
        rest = path[len(prefix):] or "/"
        request.scope["path"] = rest
        request.scope["raw_path"] = rest.encode()
        response = await call_next(request)
        _gate_set_cookie(response, request, slug)
        return response
    # ۲) بدون مسیر: باز کردن «صفحه» هرگز مجاز نیست (کوکی هم کافی نیست)؛
    #    فقط مسیرهای /api/ و /app/ (دانلود فایل، پل اپ موبایل) از این قاعده معافند.
    if web_entry_gate.is_document_navigation(request.headers) and not path.startswith(_GATE_PASS_PREFIXES):
        if not _gate_is_internal(request):
            return _gate_denied(request)
    if path == "/app/webview-bridge":
        response = await call_next(request)
        if response.status_code in (301, 302, 303, 307, 308):
            _gate_set_cookie(response, request, slug)
            loc = response.headers.get("location", "")
            if loc.startswith("/") and not loc.startswith("//") and not loc.startswith(prefix + "/") and loc != prefix:
                response.headers["location"] = prefix + loc  # مقصد هم باید زیر مسیر مخفی باشد
        return response
    # ۳) زیرمنابع صفحه (api / assets / manifest ...) با کوکی گیت
    if web_entry_gate.cookie_valid(ADMIN_PANEL_SECRET, slug, request.cookies.get(web_entry_gate.COOKIE_NAME, "")):
        return await call_next(request)
    if _gate_is_internal(request):
        return await call_next(request)
    if path.startswith("/api/") and request.headers.get("authorization", "").startswith("Bearer "):
        return await call_next(request)
    return _gate_denied(request)


# --------------------------------------------------------- multi-tenancy --
# پنل وب یک instance واحد است که هم بات اصلی و هم نماینده‌های «کامل» را سرو
# می‌کند. تننت جاری (دیتابیس + توکن بات + مسیر بکاپ) از payload توکن نشستِ
# لاگین‌شده استخراج و در یک contextvar برای طول همان درخواست نگه داشته می‌شود؛
# متغیرهای ماژول‌سطح db/BOT_TOKEN/BACKUP_DIR که کدِ قبلاً تک‌تننتی همه‌جا با
# آن‌ها کار می‌کند، بدون تغییر باقی می‌مانند ولی حالا به این contextvar وصل‌اند
# تا نیازی به بازنویسی تک‌تک endpointها نباشد.


@dataclass
class Tenant:
    slug: str          # "" یعنی بات اصلی
    bot_id: Optional[int]
    db: Database
    db_path: str
    bot_token: str
    backup_dir: str


MAIN_TENANT = Tenant(
    slug="", bot_id=None, db=main_db, db_path=DB_PATH, bot_token=BOT_TOKEN,
    backup_dir=os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), "backups"),
)

_current_tenant: contextvars.ContextVar[Tenant] = contextvars.ContextVar("current_tenant", default=MAIN_TENANT)


class _TenantDBProxy:
    """پروکسی شفاف که `db.xxx()` را به دیتابیسِ تننتِ جاریِ درخواست هدایت می‌کند."""

    def __getattr__(self, name):
        return getattr(_current_tenant.get().db, name)



db = _TenantDBProxy()

def _runtime_api_base_url() -> str:
    try:
        configured = (db.get_setting("miniapp_public_url", "") or "").strip()
        if configured:
            parsed = urlparse(configured)
            if parsed.scheme and parsed.netloc:
                return f"{parsed.scheme}://{parsed.netloc}"
    except Exception:
        pass
    return (API_BASE_URL or "").strip().rstrip("/")



def _bot_token() -> str:
    return _current_tenant.get().bot_token


def _backup_dir() -> str:
    return _current_tenant.get().backup_dir


def _lookup_reseller_bot_row(b: str):
    b = (b or "").strip()
    if not b:
        return None
    return main_db.get_reseller_bot(int(b)) if b.isdigit() else main_db.get_reseller_bot_by_slug(b)


def resolve_tenant_by_slug(slug: str) -> Optional[Tenant]:
    """نماینده‌های سطح ۱ (کامل) یا سطح ۲ که پنل وبشان صریحاً فعال شده (web_panel_enabled=1)
    اجازه‌ی ورود دارند؛ نماینده‌ی غیرفعال یا بدون پنل وب فعال، حتی با اسلاگ درست هم رد می‌شود.
    برای سطح ۲، فعال‌بودن web_panel_enabled یعنی خودِ نماینده هنگام درخواست نمایندگی
    گزینه‌ی «پنل وب» را انتخاب کرده (ر.ک. wants_web_panel در reseller_requests).
    مثل مینی‌اپ، هم اسلاگ دلخواه و هم آیدی عددی بات (وقتی هنوز اسلاگ ست نشده) قبول می‌شود."""
    slug = (slug or "").strip()
    if not slug:
        return MAIN_TENANT
    row = _lookup_reseller_bot_row(slug)
    if not row:
        return None
    if not row["is_active"] or not row["web_panel_enabled"]:
        return None
    resolved_path = resolve_db_path(row["db_path"])
    if not os.path.exists(resolved_path):
        return None
    return Tenant(
        slug=slug, bot_id=row["id"], db=Database(resolved_path), db_path=resolved_path,
        bot_token=row["bot_token"], backup_dir=os.path.join(os.path.dirname(resolved_path), "backups"),
    )

# ---------------------------------------------------- live push notifier --
# یک تسک پس‌زمینه‌ی سبک که هر چند ثانیه دیتابیس را برای سفارش/شارژ/تیکت جدید
# چک می‌کند و برای ادمین‌های مربوطه Push می‌فرستد؛ چون پنل وب مستقل است و
# instance ای از بات در اختیار ندارد، این ساده‌ترین راه برای تشخیص «جدید بودن»
# یک رکورد بدون دست‌کاری کد بات اصلی است. اگر کلیدهای VAPID تنظیم نشده باشند
# (PUSH_ENABLED=False) این تسک اصلاً استارت نمی‌شود.


async def _notify_admins(permission: str, payload: dict, category: str | None = None):
    subs = (await asyncio.to_thread(db.list_push_subscriptions_for_permission, permission))
    if subs:
        gone = []
        for s in subs:
            localized = localized_payload(db, int(s["admin_id"]), payload)
            result = await send_push(s, localized)
            if result == "gone":
                gone.append(s["endpoint"])
        if gone:
            (await asyncio.to_thread(db.delete_push_subscriptions_by_endpoints, gone))

    # پوش اپ موبایل (FCM) — مستقل از وب‌پوش. تنظیم‌بودنش هر بار زنده از
    # دیتابیس همین تننت چک می‌شود (نه یک پرچم ثابت زمان استارت)، تا وصل‌کردنش
    # از پنل وب فوری اثر کند و بدون ری‌استارت هم کار کند.
    # "category" باید دقیقاً با id همون تب در اپ اندروید یکی باشه؛ اپ از رویش
    # تشخیص می‌ده کاربر نوتیف همون بخش رو از تنظیمات خودش خاموش کرده یا نه
    # (نگاه کن به PushService.onMessageReceived در پروژه‌ی اندروید).
    # توجه: category با permission (پارامتر اول - برای فیلترکردن اینکه کدوم
    # ادمین‌ها اجازه‌ی دیدن این پوش رو دارن) یکی نیست؛ مثلاً شارژ کیف‌پول زیر
    # permission="orders" می‌ره (چون همون مجوز رو لازم داره) ولی توی اپ تب
    # جدا با id="topups" داره - قبلاً چون category رو مساوی permission
    # می‌ذاشتیم، خاموش‌کردن سوییچ "شارژ کیف‌پول" هیچ اثری نداشت.
    fcm_tokens = (await asyncio.to_thread(db.list_fcm_tokens_with_admins))
    if fcm_tokens:
        invalid = await fcm_client.send_to_admins(
            db, fcm_tokens, payload,
            data={"tag": payload.get("tag", ""), "category": category or permission},
        )
        for t in invalid:
            await asyncio.to_thread(db.delete_fcm_token, t)


# برچسب نوع تمدید، برای ساخت متن پوش سفارش‌های تمدید سرویس - همان مقادیر
# _RENEW_MODE_LABEL در handlers_user.py (اینجا هم لازم است چون آن دیکشنری
# private ماژول بات است و این پردازه‌ی جدا نمی‌تواند مستقیم به آن دسترسی
# داشته باشد).
_RENEW_MODE_LABEL = {"full": "تمدید کامل سرویس", "volume": "تمدید حجم سرویس", "time": "تمدید زمان سرویس", "users": "افزایش کاربر سرویس"}


def _describe_order(o) -> tuple[str, str]:
    """عنوان و توضیح نوعِ یک سفارش را برای متن پوش برمی‌گرداند - قبلاً پوش
    موبایل برای هر سفارشی (تمدید سرویس، کانفیگ شخصی، یا خرید عادی) همیشه یک
    متن یکسان و کلی می‌فرستاد («سفارش #N از فلانی») و هیچ نشانه‌ای نداشت که
    مثلاً سفارش تمدید است یا برای کدام پلن - دقیقاً همان چیزی که پیام تلگرامی
    ادمین (در handlers_user.py) از قبل نشان می‌دهد، اما پوش اپ اندروید نه."""
    if o["is_renewal"]:
        mode_label = _RENEW_MODE_LABEL.get(o["renewal_mode"], o["renewal_mode"] or "تمدید سرویس")
        target_label = {"custom": "کانفیگ شخصی", "node": "سرویس نودی", "bank": "کانفیگ بانک (استخر)"}.get(o["renewal_target_kind"], "سرویس")
        return (
            "🔄 سفارش تمدید سرویس",
            f"{mode_label} - {target_label} #{o['renewal_target_id']}",
        )
    if o["product_id"] == 0:
        return ("🛠 سفارش کانفیگ شخصی", "کانفیگ شخصی")
    product = None
    try:
        product = db.get_product(o["product_id"])
    except Exception:
        product = None
    fallback = "سبد خرید" if "is_cart" in o.keys() and o["is_cart"] else ""
    return ("🛒 سفارش جدید", (product["name"] if product else fallback) or "")


_STUCK_METHOD_LABELS = {
    "abangateway": "آبان‌گیت‌وی",
    "blupal": "بلوپال",
    "noapay": "NoapayBot",
    "card_auto": "کارت‌به‌کارت خودکار",
}

# شناسه‌های (روش/جدول، id فاکتور) که یک بار پوش «معطل‌مانده» برایشان رفته -
# تا هر دور دوباره اسپم نشوند. وقتی فاکتور از حالت new/pending خارج شود
# (تایید یا گیرافتاده/ناموفق)، دیگر توسط کوئری stuck برگردانده نمی‌شود و
# خودش از این‌جا هرس می‌شود.
_stuck_notified_ids = set()


async def _check_stuck_gateway_payments():
    still_stuck_ids = set()
    for method_key in _STUCK_METHOD_LABELS:
        minutes = (await asyncio.to_thread(db.get_payment_method_notify_timeout, method_key))
        if minutes <= 0:
            continue
        if not (await asyncio.to_thread(db.is_payment_method_push_enabled, method_key)):
            continue
        stuck = (await asyncio.to_thread(db.list_stuck_gateway_invoices, method_key, minutes))
        for inv in stuck:
            uid = (method_key, inv["id"])
            still_stuck_ids.add(uid)
            if uid in _stuck_notified_ids:
                continue
            _stuck_notified_ids.add(uid)
            is_topup = inv["kind"] == "wallet_topup"
            kind_label = "شارژ کیف پول" if is_topup else "سفارش"
            await _notify_admins("orders", {
                "title": "⏱ پرداخت معطل‌مانده",
                "body": f"{kind_label} #{inv['ref_id']} با {_STUCK_METHOD_LABELS[method_key]} "
                        f"بیش از {minutes} دقیقه تایید نشده - بررسی کن.",
                "tag": "stuck_payment",
            }, category="topups" if is_topup else "orders")

    for gw in (await asyncio.to_thread(db.list_custom_gateways)):
        method_key = f"custom:{gw['gateway_key']}"
        minutes = (await asyncio.to_thread(db.get_payment_method_notify_timeout, method_key))
        if minutes <= 0:
            continue
        if not (await asyncio.to_thread(db.is_payment_method_push_enabled, method_key)):
            continue
        stuck = (await asyncio.to_thread(db.list_stuck_custom_gateway_invoices, gw["id"], minutes))
        for inv in stuck:
            uid = ("custom", inv["id"])
            still_stuck_ids.add(uid)
            if uid in _stuck_notified_ids:
                continue
            _stuck_notified_ids.add(uid)
            is_topup = inv["kind"] == "wallet_topup"
            kind_label = "شارژ کیف پول" if is_topup else "سفارش"
            await _notify_admins("orders", {
                "title": "⏱ پرداخت معطل‌مانده",
                "body": f"{kind_label} #{inv['ref_id']} با درگاه «{gw['name']}» "
                        f"بیش از {minutes} دقیقه تایید نشده - بررسی کن.",
                "tag": "stuck_payment",
            }, category="topups" if is_topup else "orders")

    _stuck_notified_ids.intersection_update(still_stuck_ids)


async def _notifier_loop():
    init_orders = (await asyncio.to_thread(db.get_pending_orders))
    init_topups = (await asyncio.to_thread(db.get_pending_topups))
    init_tickets = (await asyncio.to_thread(db.get_all_tickets, "open"))
    last_order_id = max((o["id"] for o in init_orders), default=0)
    last_topup_id = max((t["id"] for t in init_topups), default=0)
    last_ticket_id = max((t["id"] for t in init_tickets), default=0)
    last_support_id = (await asyncio.to_thread(db.get_latest_user_support_message_id))
    last_panel_event_id = (await asyncio.to_thread(db.get_latest_panel_health_event_id))
    # سفارش/شارژهایی که دیده شده‌اند ولی هنوز روش پرداختشان مشخص نیست (نه
    # فاکتور درگاهی برایشان ساخته شده، نه رسیدی ارسال شده) - هر دور دوباره
    # چک می‌شوند تا همین که روش مشخص شد (و اگر پوش آن روش فعال بود) پوش برود.
    pending_order_methods = set()
    pending_topup_methods = set()
    while True:
        try:
            all_pending_orders = (await asyncio.to_thread(db.get_pending_orders))
            pending_order_methods &= {o["id"] for o in all_pending_orders}
            new_orders = [o for o in all_pending_orders if o["id"] > last_order_id]
            for o in [o for o in all_pending_orders if o["id"] in pending_order_methods] + new_orders:
                method = (await asyncio.to_thread(db.resolve_payment_method, "order", o["id"]))
                if method is None:
                    pending_order_methods.add(o["id"])
                    continue
                pending_order_methods.discard(o["id"])
                if not (await asyncio.to_thread(db.is_payment_method_push_enabled, method)):
                    continue
                user = (await asyncio.to_thread(db.get_user, o["user_id"]))
                uname = (user["username"] if user else None) or o["user_id"]
                title, kind_detail = await asyncio.to_thread(_describe_order, o)
                body = f"سفارش #{o['id']} از {uname}"
                if kind_detail:
                    body += f" ({kind_detail})"
                body += " - در انتظار بررسی است."
                await _notify_admins("orders", {
                    "title": title,
                    "body": body,
                    "tag": "orders",
                })
            if new_orders:
                last_order_id = max(o["id"] for o in new_orders)

            all_pending_topups = (await asyncio.to_thread(db.get_pending_topups))
            pending_topup_methods &= {t["id"] for t in all_pending_topups}
            new_topups = [t for t in all_pending_topups if t["id"] > last_topup_id]
            for t in [t for t in all_pending_topups if t["id"] in pending_topup_methods] + new_topups:
                method = (await asyncio.to_thread(db.resolve_payment_method, "wallet_topup", t["id"]))
                if method is None:
                    pending_topup_methods.add(t["id"])
                    continue
                pending_topup_methods.discard(t["id"])
                if not (await asyncio.to_thread(db.is_payment_method_push_enabled, method)):
                    continue
                user = (await asyncio.to_thread(db.get_user, t["user_id"]))
                uname = (user["username"] if user else None) or t["user_id"]
                await _notify_admins("orders", {
                    "title": "💳 درخواست شارژ جدید",
                    "body": f"شارژ #{t['id']} از {uname} به مبلغ {t['amount']:,} تومان.",
                    "tag": "topups",
                }, category="topups")
            if new_topups:
                last_topup_id = max(t["id"] for t in new_topups)

            all_open_tickets = (await asyncio.to_thread(db.get_all_tickets, "open"))
            tickets = [tk for tk in all_open_tickets if tk["id"] > last_ticket_id]
            for tk in tickets:
                await _notify_admins("tickets", {
                    "title": "🎫 تیکت جدید",
                    "body": f"تیکت #{tk['id']}: {tk['subject']}",
                    "tag": "tickets",
                })
            if tickets:
                last_ticket_id = max(tk["id"] for tk in tickets)

            latest_support_id = (await asyncio.to_thread(db.get_latest_user_support_message_id))
            if latest_support_id > last_support_id:
                new_msgs = (await asyncio.to_thread(db.get_new_support_messages_since, last_support_id))
                for m in new_msgs:
                    user = (await asyncio.to_thread(db.get_user, m["user_id"]))
                    uname = (user["username"] if user else None) or (user["first_name"] if user else None) or m["user_id"]
                    preview = (m["message"] or "")[:120]
                    # توجه: این با permission="tickets" می‌ره (همون مجوزی که چت زنده
                    # لازم داره) ولی تب اپ اندروید برای چت زنده id="support" داره، نه
                    # "tickets" (نگاه کن به تعریف تب‌ها در api_app_config) - قبلاً چون
                    # category صریح نمی‌دادیم، این پیام‌ها هم مثل تیکت واقعی زیر دسته‌ی
                    # "tickets" می‌رفتن و خاموش‌کردن سوییچ "چت زنده" روشون اثر نداشت
                    # (همون باگی که در _notify_admins برای شارژ کیف‌پول مستند شده).
                    await _notify_admins("tickets", {
                        "title": "💬 پیام جدید در چت زنده",
                        "body": f"{uname}: {preview}",
                        "tag": "support",
                    }, category="support")
                last_support_id = latest_support_id

            panel_events = (await asyncio.to_thread(db.get_panel_health_events_since, last_panel_event_id))
            for ev in panel_events:
                is_down = ev["kind"] == "down"
                server_name = ev["server_name"] or f"#{ev['server_id']}"
                await _notify_admins("panels", {
                    "title": "🔴 قطعی پنل" if is_down else "🟢 پنل دوباره وصل شد",
                    "body": f"پنل «{server_name}» " + ("در دسترس نیست." if is_down else "دوباره در دسترس است."),
                    "tag": "panel_health",
                })
                last_panel_event_id = ev["id"]

            await _check_stuck_gateway_payments()
        except Exception:
            logger.exception("خطا در حلقه‌ی اعلان زنده‌ی پنل وب")
        await asyncio.sleep(NOTIFY_POLL_SECONDS)


# ------------------------------------------------------ server status watch --
# هر چند دقیقه (قابل‌تنظیم از پنل، کلید تنظیمات server_check_interval_min)
# کانفیگ‌های «لینک ساب مادر» را دوباره اسکن می‌کند (همان منطق دکمه‌ی «اسکن
# مجدد» نقشه‌ی جهانی سرورها) و اگر کانفیگی که قبلاً آنلاین/نامشخص بوده حالا
# آفلاین شده، یک Push می‌فرستد. برای جلوگیری از اسپم، هر کانفیگ فقط یک‌بار
# در لحظه‌ی *تغییر* وضعیت به آفلاین اعلان می‌گیرد، نه هر بار که هنوز آفلاین
# است؛ وقتی دوباره آنلاین شود هم یک اعلان بازیابی می‌فرستد.

# مقادیر پیش‌فرض وقتی هنوز از پنل چیزی تنظیم نشده باشد، و بازه‌ی مجاز برای
# جلوگیری از مقادیر بی‌معنی (مثلاً صفر یا خیلی بزرگ) وارد شده از پنل.
DEFAULT_SERVER_CHECK_INTERVAL_MIN = 3
DEFAULT_SERVER_OFFLINE_STREAK = 2
_MIN_CHECK_INTERVAL_MIN = 1
_MAX_CHECK_INTERVAL_MIN = 120
_MIN_OFFLINE_STREAK = 1
_MAX_OFFLINE_STREAK = 10


def _get_server_check_interval_seconds() -> int:
    try:
        minutes = int(db.get_setting("server_check_interval_min", str(DEFAULT_SERVER_CHECK_INTERVAL_MIN)))
    except (TypeError, ValueError):
        minutes = DEFAULT_SERVER_CHECK_INTERVAL_MIN
    minutes = max(_MIN_CHECK_INTERVAL_MIN, min(_MAX_CHECK_INTERVAL_MIN, minutes))
    return minutes * 60


def _get_server_offline_streak_threshold() -> int:
    try:
        streak = int(db.get_setting("server_offline_streak", str(DEFAULT_SERVER_OFFLINE_STREAK)))
    except (TypeError, ValueError):
        streak = DEFAULT_SERVER_OFFLINE_STREAK
    return max(_MIN_OFFLINE_STREAK, min(_MAX_OFFLINE_STREAK, streak))


async def _server_status_loop():
    # یک بار آفلاین دیدن TCP لزوماً یعنی سرور واقعاً قطعه؛ ممکنه جیتر لحظه‌ای
    # شبکه باشه. پس فقط وقتی یه کانفیگ چند دور متوالی (تعدادش از پنل قابل‌تنظیم
    # است) پشت‌سرهم آفلاین دیده بشه پوش قطعی می‌فرستیم؛ به‌محضی که یه دور
    # آنلاین ببینیم استریک ریست می‌شه. هر دو تنظیم (بازه‌ی هر دور اسکن و تعداد
    # دور لازم) در هر iteration از دیتابیس خوانده می‌شوند تا بدون ری‌استارت
    # سرویس قابل تغییر باشند.
    offline_streak: dict[str, int] = {}
    notified_offline: set[str] = set()
    while True:
        interval_seconds = _get_server_check_interval_seconds()
        try:
            streak_needed = _get_server_offline_streak_threshold()
            link = (await asyncio.to_thread(db.get_setting, "master_sub_link", "")).strip()
            if link:
                result = await geo_scan.scan_subscription(
                    link,
                    force_refresh=True,
                    check_status=True,
                    tcp_timeout=geo_scan.TCP_TIMEOUT_BACKGROUND,
                )
                if result.get("ok"):
                    current: dict[str, str] = {}
                    for s in result.get("servers", []):
                        key = s.get("remark") or s.get("ip") or ""
                        if not key:
                            continue
                        current[key] = s.get("status", "unknown")

                    for key, status in current.items():
                        if status == "offline":
                            offline_streak[key] = offline_streak.get(key, 0) + 1
                            if offline_streak[key] >= streak_needed and key not in notified_offline:
                                await _notify_admins("panels", {
                                    "title": "🔴 قطعی کانفیگ",
                                    "body": f"کانفیگ «{key}» آفلاین شده است.",
                                    "tag": f"server-status-{key}",
                                })
                                # قبلاً این هشدار فقط Web Push بود و به تلگرام نمی‌رسید؛
                                # این پروسه (پنل وب مستقل) شیء Bot از aiogram ندارد، پس
                                # با HTTP خام (توکن بات) به تاپیک «سرویس» ارسال می‌شود.
                                try:
                                    await report_router.send_raw_to_group(
                                        _bot_token(), db, "panel",
                                        f"🔴 قطعی کانفیگ\n\nکانفیگ «{key}» آفلاین شده است.",
                                    )
                                except Exception:
                                    logger.warning("ارسال هشدار قطعی کانفیگ به تلگرام ناموفق بود.", exc_info=True)
                                notified_offline.add(key)
                        else:
                            offline_streak[key] = 0
                            if status == "online" and key in notified_offline:
                                await _notify_admins("panels", {
                                    "title": "🟢 اتصال مجدد کانفیگ",
                                    "body": f"کانفیگ «{key}» دوباره آنلاین شد.",
                                    "tag": f"server-status-{key}",
                                })
                                try:
                                    await report_router.send_raw_to_group(
                                        _bot_token(), db, "panel",
                                        f"🟢 اتصال مجدد کانفیگ\n\nکانفیگ «{key}» دوباره آنلاین شد.",
                                    )
                                except Exception:
                                    logger.warning("ارسال اعلان بازیابی کانفیگ به تلگرام ناموفق بود.", exc_info=True)
                                notified_offline.discard(key)
        except Exception:
            logger.exception("خطا در حلقه‌ی بررسی وضعیت سرورها")
        await asyncio.sleep(interval_seconds)


async def _translation_sync_loop():
    """Keep enabled language catalogs current without admin intervention."""
    from translation_engine import prewarm_enabled_languages
    while True:
        try:
            await asyncio.to_thread(prewarm_enabled_languages, main_db)
            for row in await asyncio.to_thread(main_db.list_reseller_bots, active_only=True):
                try:
                    resolved_path = resolve_db_path(row["db_path"])
                    if not os.path.exists(resolved_path):
                        continue
                    tenant_db = Database(resolved_path)
                    tenant_db.init_db(owner_id=row["owner_telegram_id"])
                    await asyncio.to_thread(prewarm_enabled_languages, tenant_db)
                except Exception:
                    logger.exception("Automatic translation sync failed for reseller %s", row.get("id"))
        except Exception:
            logger.exception("Automatic translation sync loop failed")
        await asyncio.sleep(900)


def _build_assets_blocking():
    import shutil
    import subprocess
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "build_assets.sh")
    if not os.path.isfile(script) or not shutil.which("bash"):
        return
    try:
        res = subprocess.run(["bash", script, "--if-stale"], capture_output=True, text=True, timeout=420)
        out = (res.stdout or "").strip().splitlines()
        logger.info("build_assets: %s", out[0] if out else f"exit {res.returncode}")
    except Exception:
        logger.exception("build_assets failed (panel keeps serving source files)")


def _ensure_ssl_autorenew_blocking() -> bool:
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "deploy", "ensure-ssl-autorenew.sh")
    if not os.path.isfile(script) or not shutil.which("certbot"):
        return False
    try:
        res = subprocess.run(["bash", script], capture_output=True, text=True, timeout=60)
    except Exception:
        logger.exception("ensure_ssl_autorenew failed")
        return False
    return res.returncode == 0


@app.on_event("startup")
async def _ensure_ssl_autorenew_on_startup():
    asyncio.get_running_loop().run_in_executor(None, _ensure_ssl_autorenew_blocking)


@app.on_event("startup")
async def _auto_build_assets():
    # هر بار که پنل بالا می‌آید (ری‌استارت یا آپدیت)، اگر build با سورس نمی‌خواند در
    # پس‌زمینه دوباره ساخته می‌شود؛ تا آماده شدن، سرور خودش فایل‌های سورس را سرو می‌کند.
    asyncio.get_running_loop().run_in_executor(None, _build_assets_blocking)


@app.on_event("startup")
async def _start_notifier():
    # همیشه استارت می‌شود: این تسک هم پوش وب (VAPID) و هم پوش موبایل (FCM) را
    # می‌فرستد، و تنظیم‌بودن هرکدام حالا به‌صورت زنده (نه یک پرچم ثابت زمان
    # استارت پردازش) از تنظیمات همان تننت خوانده می‌شود؛ در نتیجه یک پرچم
    # سراسری واحد نمی‌تواند تشخیص بدهد که آیا لازم است این تسک اجرا شود یا نه
    # (هر تننت/نماینده می‌تواند مستقل از بقیه، فقط FCM یا فقط وب‌پوش را روشن
    # داشته باشد). هزینه‌ی این حلقه هم ناچیز است: فقط دیتابیس را برای سفارش/
    # شارژ/تیکت جدید پول می‌کند و اگر چیزی برای فرستادن نباشد کاری نمی‌کند.
    asyncio.create_task(_notifier_loop())
    asyncio.create_task(_notifier_supervisor())
    asyncio.create_task(_translation_sync_loop())
    asyncio.create_task(_server_status_loop())


# --------------------------------- اعلان زنده برای پنل نماینده‌های کامل --
# چون پنل وب یک پروسه‌ی جدا (systemd سرویس دیگر) است، فعال/غیرفعال شدن پنل
# یک نماینده از داخل بات بلافاصله به این پروسه اطلاع داده نمی‌شود؛ به‌جایش
# این supervisor هر ۲ دقیقه لیست نماینده‌های «کامل و فعال با پنل وب روشن» را
# از main_db می‌خواند و برای هرکدام یک تسک _notifier_loop مستقل (روی
# دیتابیس خودشان) نگه می‌دارد؛ با غیرفعال‌شدن پنل، تسک مربوطه هم کنسل می‌شود.

_tenant_notifier_tasks: dict[str, asyncio.Task] = {}


async def _run_tenant_notifier_loop(tenant: "Tenant"):
    _current_tenant.set(tenant)
    await asyncio.gather(_notifier_loop(), _server_status_loop())


async def _notifier_supervisor():
    while True:
        try:
            active_slugs = set()
            for row in (await asyncio.to_thread(main_db.list_reseller_bots, active_only=True)):
                # رفع باگ: شرط قبلی (`level != 1`) اعلان زنده‌ی پنل وب (سفارش/تیکت
                # جدید و ...) را فقط برای نماینده‌ی سطح ۱ (کامل) روشن می‌کرد، درحالی‌که
                # resolve_tenant_by_slug (بالاتر در همین فایل) صراحتاً به نماینده‌ی
                # سطح ۲ای هم که هنگام درخواست نمایندگی گزینه‌ی «پنل وب» را انتخاب کرده
                # (web_panel_enabled=1) اجازه‌ی ورود به پنل وب می‌دهد. نتیجه: چنین
                # نماینده‌ای وارد پنلش می‌شد ولی هیچ‌وقت پوش سفارش/تیکت جدید نمی‌گرفت.
                # معیار درست همان چیزی است که resolve_tenant_by_slug برای اجازه‌ی ورود
                # چک می‌کند: is_active (که همین حلقه با active_only=True تضمین کرده) و
                # web_panel_enabled - مستقل از سطح نمایندگی.
                enabled = bool(row["web_panel_enabled"]) if "web_panel_enabled" in row.keys() else False
                if not enabled:
                    continue
                resolved_path = resolve_db_path(row["db_path"])
                if not os.path.exists(resolved_path):
                    continue
                slug = row["link_slug"] or str(row["id"])
                active_slugs.add(slug)
                if slug in _tenant_notifier_tasks:
                    continue
                tenant = Tenant(
                    slug=slug, bot_id=row["id"], db=Database(resolved_path), db_path=resolved_path,
                    bot_token=row["bot_token"], backup_dir=os.path.join(os.path.dirname(resolved_path), "backups"),
                )
                _tenant_notifier_tasks[slug] = asyncio.create_task(_run_tenant_notifier_loop(tenant))
                logger.info("اعلان زنده‌ی پنل وب برای نماینده‌ی %s فعال شد.", slug)

            for slug in list(_tenant_notifier_tasks.keys()):
                if slug not in active_slugs:
                    _tenant_notifier_tasks.pop(slug).cancel()
                    logger.info("اعلان زنده‌ی پنل وب برای نماینده‌ی %s متوقف شد.", slug)
        except Exception:
            logger.exception("خطا در supervisor اعلان زنده‌ی نماینده‌ها")
        await asyncio.sleep(120)


# ------------------------------------------------------------------ auth --


class SSHNodeAutoInstallBody(BaseModel):
    name: str
    host: str
    ssh_port: int = 22
    username: str = "root"
    password: Optional[str] = None
    private_key: Optional[str] = None
    protocols: List[str] = ["ssh"]
    ovpn_port: int = 1194
    ovpn_proto: str = "udp"
    wg_port: int = 51820


class StealthNodeAutoInstallBody(BaseModel):
    name: str
    host: str
    ssh_port: int = 22
    username: str = "root"
    password: Optional[str] = None
    private_key: Optional[str] = None
    domain: str
    decoy: str = "movie"
    proxy_url: Optional[str] = None
    cert: str = "letsencrypt"
    email: str = ""
    transports: List[str] = ["ws", "httpupgrade", "grpc"]
    port: int = 443
    title: str = "Stealth"
    site_name: str = "CineVault"


class StealthNodeSettingsBody(BaseModel):
    title: Optional[str] = None
    fingerprint: Optional[str] = None
    sni: Optional[str] = None
    host: Optional[str] = None


class SSHNodeAddProtocolsBody(BaseModel):
    username: str = "root"
    password: str
    protocols: List[str]
    ovpn_port: int = 1194
    ovpn_proto: str = "udp"
    wg_port: int = 51820
    refresh: bool = False  # true = همان پروتکل‌های نصب‌شده را دوباره نصب کن (به‌روزرسانی Agent/فایروال)


class SSHNodeCreateBody(BaseModel):
    name: str
    host: str
    port: int = 22
    agent_url: str
    secret_env: str
    allow_insecure_http: bool = False


class SSHNodeRenameBody(BaseModel):
    name: str


class SSHHostBody(BaseModel):
    id: Optional[str] = None
    protocol: str
    remark: str = ""
    address: str
    port: Optional[int] = None
    enabled: bool = True


class SSHNodeHostsBody(BaseModel):
    hosts: List[SSHHostBody] = []


class SSHPortRangeBody(BaseModel):
    port_min: Optional[int] = None   # هر دو None = برگشت به پیش‌فرض 20000-39999
    port_max: Optional[int] = None


class SSHPoolCreateBody(BaseModel):
    user_id: int
    limit_gb: float = 0
    expires_at: Optional[str] = None
    label: str = "Shared VPN+SSH"


class SSHAccountCreateBody(BaseModel):
    node_id: int
    user_id: int
    username: str
    limit_gb: float = 0
    days: int = 30
    expires_at: Optional[str] = None
    quota_pool_id: Optional[int] = None
    protocol: str = "ssh"


class SSHAttachVPNBody(BaseModel):
    custom_config_id: int


class SSHAccountActionBody(BaseModel):
    action: str
    force: bool = False


class LoginBody(BaseModel):
    username: str
    password: str
    b: Optional[str] = None  # اسلاگ نماینده؛ خالی/غایب یعنی بات اصلی
    otp: Optional[str] = None


async def _authenticate_via_mobile_token(bearer_token: str):
    """اعتبارسنجی توکن دسترسی طولانی‌مدت اپ موبایل (Authorization: Bearer ...).
    برمی‌گرداند: dict ادمین در همان قالب get_current_admin، یا None اگر معتبر نبود."""
    tenant_slug = mobile_auth.extract_tenant_slug(bearer_token)
    if tenant_slug is None:
        return None
    tenant = resolve_tenant_by_slug(tenant_slug)
    if not tenant:
        return None
    token_hash = mobile_auth.hash_token(bearer_token)
    row = await asyncio.to_thread(tenant.db.get_mobile_token_by_hash, token_hash)
    if not row:
        return None
    admin = await asyncio.to_thread(tenant.db.get_web_admin, row["admin_id"])
    if not admin or not admin["is_active"]:
        return None
    _current_tenant.set(tenant)
    admin_language = admin["language_code"] if "language_code" in admin.keys() and admin["language_code"] else "fa"
    catalog = await asyncio.to_thread(tenant.db.translation_catalog, admin_language) if admin_language not in {"fa", "en"} else None
    set_language(admin_language, catalog)
    await asyncio.to_thread(tenant.db.touch_mobile_token, row["id"])
    return {
        "id": admin["id"],
        "username": admin["username"],
        "role": admin["role"],
        "permissions": (await asyncio.to_thread(tenant.db.get_web_admin_permissions, admin)),
        "tenant": tenant.slug,
        "mobile_token_id": row["id"],
    }


SESSION_IDLE_SETTING = "web_session_idle_minutes"
SESSION_IDLE_DEFAULT_MINUTES = 60
SESSION_IDLE_MIN_MINUTES = 5
SESSION_IDLE_MAX_MINUTES = 7 * 24 * 60
SESSION_COOKIE_SECONDS = 12 * 3600
SESSION_REFRESH_AFTER_SECONDS = 30

OTP_MAX_FAILS = 5
OTP_LOCK_SECONDS = 300
_otp_state: Dict[str, Dict[str, float]] = {}
_otp_lock = threading.Lock()


def _session_idle_minutes(tenant) -> int:
    raw = tenant.db.get_setting(SESSION_IDLE_SETTING, "")
    if raw in ("", None):
        return SESSION_IDLE_DEFAULT_MINUTES
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return SESSION_IDLE_DEFAULT_MINUTES
    if value <= 0:
        return 0
    return max(SESSION_IDLE_MIN_MINUTES, min(value, SESSION_IDLE_MAX_MINUTES))


def _otp_locked_seconds(key: str) -> int:
    with _otp_lock:
        st = _otp_state.get(key)
        if not st:
            return 0
        remaining = int(st.get("locked_until", 0) - time.time())
        if remaining <= 0 and st.get("locked_until"):
            _otp_state.pop(key, None)
            return 0
        return max(0, remaining)


def _otp_register_fail(key: str):
    with _otp_lock:
        st = _otp_state.setdefault(key, {"fails": 0, "locked_until": 0})
        st["fails"] += 1
        if st["fails"] >= OTP_MAX_FAILS:
            st["locked_until"] = time.time() + OTP_LOCK_SECONDS
            st["fails"] = 0


def _otp_clear(key: str):
    with _otp_lock:
        _otp_state.pop(key, None)


def _admin_totp_enabled(admin) -> bool:
    keys = admin.keys() if hasattr(admin, "keys") else []
    return "totp_enabled" in keys and bool(admin["totp_enabled"]) and bool(admin["totp_secret"])


def _verify_second_factor(tenant_db, admin, code: str, rate_key: str) -> str:
    """Return 'totp' or 'backup' on success; raise HTTPException otherwise."""
    if _otp_locked_seconds(rate_key):
        raise HTTPException(429, tr("تلاش‌های ناموفق زیاد بود؛ چند دقیقه بعد دوباره امتحان کنید."))
    step = verify_totp(admin["totp_secret"], code, admin["totp_last_step"] or 0)
    if step is not None:
        tenant_db.set_web_admin_totp_last_step(admin["id"], step)
        _otp_clear(rate_key)
        return "totp"
    if tenant_db.consume_web_admin_backup_code(admin["id"], hash_backup_code(code)):
        _otp_clear(rate_key)
        return "backup"
    _otp_register_fail(rate_key)
    raise HTTPException(401, tr("کد تأیید اشتباه است."))


def _qr_data_uri(text: str) -> str:
    try:
        import io
        import qrcode
        buf = io.BytesIO()
        qrcode.make(text, box_size=6, border=2).save(buf, format="PNG")
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        return ""


async def get_current_admin(request: Request, response: Response):
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        admin = await _authenticate_via_mobile_token(auth_header[7:].strip())
        if admin:
            return admin
        raise HTTPException(401, tr("توکن دسترسی نامعتبر یا باطل‌شده است."))

    token = request.cookies.get(COOKIE_NAME)
    payload = verify_session_token(ADMIN_PANEL_SECRET, token) if token else None
    if not payload:
        raise HTTPException(401, tr("نشست منقضی شده یا نامعتبر است."))

    # تننت همیشه از خودِ توکن امضاشده خوانده می‌شود، نه از کوئری URL؛ وگرنه
    # کسی با یک session کوکی معتبر می‌توانست با عوض‌کردن ?b= به دیتابیس تننت
    # دیگری دسترسی بگیرد.
    tenant = resolve_tenant_by_slug(payload.get("b", ""))
    if not tenant:
        raise HTTPException(401, tr("پنل وب این نماینده دیگر فعال نیست."))
    _current_tenant.set(tenant)

    idle_limit = await asyncio.to_thread(_session_idle_minutes, tenant)
    now_ts = int(time.time())
    last_active = int(payload.get("la") or now_ts)
    if idle_limit and now_ts - last_active > idle_limit * 60:
        raise HTTPException(401, tr("نشست به‌دلیل عدم فعالیت منقضی شد؛ دوباره وارد شوید."))
    try:
        client_idle = max(0, int(request.headers.get("x-idle-secs", "0")))
    except ValueError:
        client_idle = 0
    active_at = now_ts - client_idle
    if active_at - last_active >= SESSION_REFRESH_AFTER_SECONDS:
        response.set_cookie(
            COOKIE_NAME, refresh_session_token(ADMIN_PANEL_SECRET, payload, active_at),
            httponly=True, samesite="lax",
            max_age=max(60, int(payload.get("exp", now_ts)) - now_ts), path="/",
        )

    admin = (await asyncio.to_thread(tenant.db.get_web_admin, payload["id"]))
    if not admin or not admin["is_active"]:
        raise HTTPException(401, tr("حساب کاربری غیرفعال یا حذف شده است."))
    admin_language = admin["language_code"] if "language_code" in admin.keys() and admin["language_code"] else "fa"
    catalog = await asyncio.to_thread(tenant.db.translation_catalog, admin_language) if admin_language not in {"fa", "en"} else None
    set_language(admin_language, catalog)
    reseller_profile = None
    if tenant.slug and tenant.bot_id and not await asyncio.to_thread(tenant.db.is_unrestricted_full):
        rb = await asyncio.to_thread(main_db.get_reseller_bot, tenant.bot_id)
        if rb:
            owner_tg_id = int(rb["owner_telegram_id"])
            supply = await asyncio.to_thread(main_db.get_reseller_supply, owner_tg_id)
            tier_code = await asyncio.to_thread(main_db.get_agent_tier, owner_tg_id)
            tier = await asyncio.to_thread(main_db.get_reseller_tier, tier_code) if tier_code else None
            local_configs = await asyncio.to_thread(tenant.db.get_custom_configs_for_user, owner_tg_id)
            sales = {"configs": len(local_configs), "volume_gb": sum(int(x["volume_gb"] or 0) for x in local_configs)}
            revenue_summary = await asyncio.to_thread(tenant.db.get_bot_revenue_summary)
            reseller_profile = {
                "enabled": True,
                "has_live_bot": bool(rb["has_live_bot"]) if "has_live_bot" in rb.keys() else True,
                "inline_link_enabled": await asyncio.to_thread(main_db.is_inline_reseller, owner_tg_id),
                "web_panel_enabled": bool(rb["web_panel_enabled"]) if "web_panel_enabled" in rb.keys() else False,
                "miniapp_enabled": bool(rb["miniapp_enabled"]) if "miniapp_enabled" in rb.keys() else False,
                "owner_telegram_id": owner_tg_id,
                "supply_model": supply["model"],
                "fixed_product_id": supply["product_id"],
                "tier_code": tier_code or "gold",
                "tier_title": tier["title"] if tier else ("طلایی" if supply["model"] == "fixed_product" else "VIP"),
                "tier_icon": tier["icon"] if tier else ("🥇" if supply["model"] == "fixed_product" else "💎"),
                "tier_model": tier["model"] if tier else supply["model"],
                "panel_analytics": bool(tier["panel_analytics"]) if tier else supply["model"] != "fixed_product",
                "panel_discounts": bool(tier["panel_discounts"]) if tier else supply["model"] != "fixed_product",
                "revenue_toman": int(revenue_summary.get("revenue_toman", 0) or 0),
                "paid_orders": int(revenue_summary.get("paid_orders", 0) or 0),
                "configs_created": int(sales.get("configs", 0) or 0),
                "volume_sold_gb": int(sales.get("volume_gb", 0) or 0),
            }
    return {
        "id": admin["id"],
        "username": admin["username"],
        "role": admin["role"],
        "permissions": (await asyncio.to_thread(tenant.db.get_web_admin_permissions, admin)),
        "tenant": tenant.slug,
        "language": await asyncio.to_thread(tenant.db.get_web_admin_language, admin["id"]),
        "reseller_profile": reseller_profile,
        "totp_enabled": _admin_totp_enabled(admin),
        "session_idle_minutes": idle_limit,
    }


# مجوزهایی که حتی برای owner پنل یک نماینده هم معنی ندارند (مثلاً «نمایندگی‌ها»:
# پنل وب نماینده‌ی سطح ۱ نباید بتواند نماینده‌های خودش را مدیریت کند).
MAIN_TENANT_ONLY_PERMISSIONS = {"resellers"}
# مالک پنل یک نماینده owner است، اما owner بودن نباید او را به ادمین
# دیتابیس اصلی تبدیل کند. این مجوزها فقط در tenant اصلی معنی دارند؛ برای
# نماینده مسیرهای self-service پایین‌تر استفاده می‌شوند.
TENANT_BLOCKED_PERMISSIONS = {
    # A dedicated reseller is a near-complete copy of the main bot.  The one
    # intentional tenant restriction is managing/creating other resellers.
    "resellers",
}


def require_permission(permission: str):
    def _dep(admin=Depends(get_current_admin)):
        if admin.get("tenant") and permission in TENANT_BLOCKED_PERMISSIONS:
            raise HTTPException(403, tr("این قابلیت برای نمایندگی در دسترس نیست."))
        if permission in MAIN_TENANT_ONLY_PERMISSIONS and admin["tenant"]:
            raise HTTPException(403, tr("این بخش فقط در پنل بات اصلی در دسترس است."))
        if admin["role"] != "owner" and permission not in admin["permissions"]:
            raise HTTPException(403, tr("دسترسی کافی نیست."))
        return admin
    return _dep


def require_any_permission(*permissions: str):
    """مانند require_permission ولی کافی است ادمین یکی از این دسترسی‌ها را داشته باشد
    (مثلاً /api/payment-methods هم برای مدیریت کاتالوگ لازم است هم برای تنظیمات مالی)."""
    def _dep(admin=Depends(get_current_admin)):
        if admin["role"] == "owner":
            return admin
        if not any(p in admin["permissions"] for p in permissions):
            raise HTTPException(403, tr("دسترسی کافی نیست."))
        return admin
    return _dep


def require_owner(admin=Depends(get_current_admin)):
    if admin["role"] != "owner":
        raise HTTPException(403, tr("این بخش فقط برای مالک است."))
    return admin


def require_main_tenant(admin=Depends(get_current_admin)):
    """برای بخش‌هایی که حتی برای owner پنل نماینده هم معنی ندارند (مثلاً منابع سخت‌افزاری سرور)."""
    if admin["tenant"]:
        raise HTTPException(403, tr("این بخش فقط در پنل بات اصلی در دسترس است."))
    return admin


def require_full_access_tenant(admin=Depends(get_current_admin)):
    """بند ۳.۲ اسپک (ممیزی امنیتی): پنل‌های VPN شخصی، ساخت کانفیگ دستی و بانک لینک/قیمت‌گذاری
    آن، امکاناتی هستند که طرف بات فقط با is_full_access_bot (بات اصلی) در
    دسترس‌اند. تا قبل از این‌که پنل وب برای نماینده باز شود، همین که کاربر به این پنل وارد
    می‌شد یعنی حتماً سطح ۱ بود؛ حالا که سطح ۲ هم می‌تواند پنل وب داشته باشد، owner پنل او از چک
    require_permission معمولی عبور می‌کند (owner همیشه مجاز است) و باید همین‌جا صریحاً مسدود شود."""
    # Dedicated reseller tenants are full-access tenants; the separate
    # ``resellers`` permission remains main-tenant-only via require_permission.
    return admin


def _tenant_is_unrestricted() -> bool:
    """نماینده‌ی کامل واقعی (تبدیل‌شده با «تبدیل به نماینده کامل») = دقیقاً مثل بات اصلی."""
    try:
        return bool(_current_tenant.get().db.is_unrestricted_full())
    except Exception:
        return False


def _tenant_restricted(admin) -> bool:
    """tenant هست و «کامل واقعی» نیست؛ فقط این نمایندگی‌ها از اتصال مستقیم پنل/نود،
    بانک کانفیگ دستی و فروش پنل منع می‌شوند."""
    return bool(admin.get("tenant")) and not _tenant_is_unrestricted()


def _tenant_is_vip_credit() -> bool:
    tenant = _current_tenant.get()
    return is_volume_credit_bot(tenant.db, tenant.bot_id is None)


def require_bank_tenant(admin=Depends(get_current_admin)):
    """نمایندگی VIP (اعتبار حجمی) بانک کانفیگ ندارد."""
    if _tenant_is_vip_credit():
        raise HTTPException(403, tr("نمایندگی VIP بانک کانفیگ ندارد."))
    return admin


def _client_ip(request: Request) -> str:
    fwd = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    return fwd or (request.client.host if request.client else "") or "?"


@app.post("/api/login")
def api_login(body: LoginBody, response: Response, request: Request):
    tenant = resolve_tenant_by_slug(body.b or "")
    if not tenant:
        raise HTTPException(401, tr("این پنل در دسترس نیست."))
    admin = tenant.db.get_web_admin_by_username(body.username)
    if not admin or not admin["is_active"] or not verify_password(body.password, admin["password_hash"]):
        ip = _client_ip(request)
        report_router.fire_and_forget_raw(
            tenant.bot_token, tenant.db, "login",
            report_router.format_event("ورود ناموفق به پنل وب", [
                ("نام کاربری", report_router.code(body.username[:64])),
                ("IP", report_router.code(ip)),
                ("وضعیت حساب", "" if not admin else ("غیرفعال" if not admin["is_active"] else "رمز اشتباه")),
            ], icon="🚫", note="اگر این تلاش از شما نیست، رمز را عوض کنید."),
            throttle_key=f"login-fail:{tenant.slug}:{ip}", throttle_seconds=120,
        )
        raise HTTPException(401, tr("یوزرنیم یا پسورد اشتباه است."))
    if _admin_totp_enabled(admin):
        otp_code = (body.otp or "").strip()
        if not otp_code:
            return {"need_otp": True}
        ip = _client_ip(request)
        try:
            factor = _verify_second_factor(tenant.db, admin, otp_code, f"{tenant.slug}:{admin['id']}")
        except HTTPException as exc:
            if exc.status_code == 401:
                report_router.fire_and_forget_raw(
                    tenant.bot_token, tenant.db, "login",
                    report_router.format_event("کد دو مرحله‌ای اشتباه در ورود به پنل وب", [
                        ("مدیر", report_router.code(admin["username"])),
                        ("IP", report_router.code(ip)),
                    ], icon="🚫", note="رمز درست بود ولی کد تأیید نادرست؛ اگر این تلاش از شما نیست، رمز را عوض کنید."),
                    throttle_key=f"login-otp-fail:{tenant.slug}:{admin['id']}", throttle_seconds=120,
                )
            raise
        if factor == "backup":
            report_router.fire_and_forget_raw(
                tenant.bot_token, tenant.db, "login",
                report_router.format_event("ورود با کد پشتیبان دو مرحله‌ای", [
                    ("مدیر", report_router.code(admin["username"])),
                    ("IP", report_router.code(ip)),
                    ("کدهای پشتیبان باقی‌مانده", str(tenant.db.count_web_admin_backup_codes(admin["id"]))),
                ], icon="🔑"),
                throttle_key=f"login-backup:{tenant.slug}:{admin['id']}", throttle_seconds=60,
            )
    token = create_session_token(
        ADMIN_PANEL_SECRET, admin["id"], admin["username"], admin["role"], tenant=tenant.slug,
    )
    tenant.db.touch_web_admin_login(admin["id"])
    report_router.fire_and_forget_raw(
        tenant.bot_token, tenant.db, "login",
        report_router.format_event("ورود موفق به پنل وب", [
            ("مدیر", report_router.code(admin["username"])),
            ("نقش", admin["role"]),
            ("IP", report_router.code(_client_ip(request))),
        ], icon="🔐"),
        throttle_key=f"login-ok:{tenant.slug}:{admin['id']}", throttle_seconds=600,
    )
    response.set_cookie(
        COOKIE_NAME, token, httponly=True, samesite="lax", max_age=12 * 3600, path="/",
    )
    return {"id": admin["id"], "username": admin["username"], "role": admin["role"], "tenant": tenant.slug, "language": tenant.db.get_web_admin_language(admin["id"])}


@app.post("/api/logout")
def api_logout(response: Response):
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True}


# ------------------------------------------------------- reseller web panel setup --
# مسیرِ یک‌بارمصرفی که نماینده‌ی «کامل» بعد از این‌که مدیر اصلی از داخل بات
# «فعالسازی پنل وب» را زد، برای اولین‌بار یوزرنیم/پسورد خودش را ست می‌کند.
# بعد از اولین حساب owner در دیتابیس همان نماینده، توکن باطل می‌شود.


class SetupBody(BaseModel):
    b: str
    t: str
    username: str
    password: str


@app.get("/api/setup/info")
def api_setup_info(b: str, t: str):
    row = _lookup_reseller_bot_row(b)
    if not row or not row["web_panel_enabled"] or not row["web_panel_setup_token"]:
        raise HTTPException(404, tr("لینک راه‌اندازی نامعتبر یا منقضی‌شده است."))
    if not hmac.compare_digest(row["web_panel_setup_token"], t):
        raise HTTPException(404, tr("لینک راه‌اندازی نامعتبر یا منقضی‌شده است."))
    tenant_db = Database(resolve_db_path(row["db_path"]))
    if tenant_db.count_web_admins() > 0:
        raise HTTPException(400, tr("پنل این نماینده قبلاً راه‌اندازی شده؛ از صفحه‌ی ورود استفاده کن."))
    return {"bot_username": row["bot_username"] or "", "owner_name": row["owner_name"] or ""}


@app.post("/api/setup")
def api_setup_submit(body: SetupBody, response: Response):
    row = _lookup_reseller_bot_row(body.b)
    if not row or not row["web_panel_enabled"] or not row["web_panel_setup_token"]:
        raise HTTPException(404, tr("لینک راه‌اندازی نامعتبر یا منقضی‌شده است."))
    if not hmac.compare_digest(row["web_panel_setup_token"], body.t):
        raise HTTPException(404, tr("لینک راه‌اندازی نامعتبر یا منقضی‌شده است."))

    username = (body.username or "").strip().lower()
    if len(username) < 3:
        raise HTTPException(400, tr("یوزرنیم باید حداقل ۳ کاراکتر باشد."))
    if len(body.password or "") < 8:
        raise HTTPException(400, tr("پسورد باید حداقل ۸ کاراکتر باشد."))

    tenant_db = Database(resolve_db_path(row["db_path"]))
    if tenant_db.count_web_admins() > 0:
        raise HTTPException(400, tr("پنل این نماینده قبلاً راه‌اندازی شده؛ از صفحه‌ی ورود استفاده کن."))
    if tenant_db.get_web_admin_by_username(username):
        raise HTTPException(400, tr("این یوزرنیم قبلاً استفاده شده."))

    admin_id = tenant_db.create_web_admin(username, hash_password(body.password), role="owner")
    main_db.consume_reseller_web_panel_setup_token(row["id"])

    tenant_slug = row["link_slug"] or str(row["id"])
    token = create_session_token(ADMIN_PANEL_SECRET, admin_id, username, "owner", tenant=tenant_slug)
    tenant_db.touch_web_admin_login(admin_id)
    response.set_cookie(COOKIE_NAME, token, httponly=True, samesite="lax", max_age=12 * 3600, path="/")
    return {"id": admin_id, "username": username, "role": "owner", "tenant": tenant_slug}


class LanguageBody(BaseModel):
    language: str


@app.post("/api/language")
async def api_language(body: LanguageBody, admin=Depends(get_current_admin)):
    lang = normalize_language(body.language)
    tenant = _current_tenant.get()
    if not await asyncio.to_thread(tenant.db.get_language, lang):
        raise HTTPException(400, tr("زبان در حال حاضر در این پنل تعریف نشده است."))
    row = await asyncio.to_thread(tenant.db.get_language, lang)
    if not row["enabled"]:
        raise HTTPException(400, tr("این زبان در حال حاضر فعال نیست."))
    await asyncio.to_thread(tenant.db.set_web_admin_language, admin["id"], lang)
    return {"language": lang, "admin_id": admin["id"]}


@app.get("/api/languages")
async def api_languages(admin=Depends(get_current_admin)):
    tenant = _current_tenant.get()
    rows = await asyncio.to_thread(tenant.db.list_languages)
    return [{"code": r["code"], "name": r["name"], "native_name": r["native_name"], "flag": r["flag"], "rtl": bool(r["rtl"]), "enabled": bool(r["enabled"]), "generated": bool(r["generated"])} for r in rows]


@app.get("/api/i18n/catalog")
async def api_i18n_catalog(language: str = Query("en"), admin=Depends(get_current_admin)):
    tenant = _current_tenant.get()
    code = normalize_language(language)
    row = await asyncio.to_thread(tenant.db.get_language, code)
    if not row or not row["enabled"]:
        raise HTTPException(400, tr("این زبان در حال حاضر فعال نیست."))
    return {"language": code, "catalog": await asyncio.to_thread(tenant.db.translation_catalog, code) if code != "fa" else {}}


@app.post("/api/languages/{language}/enable")
async def api_enable_language(language: str, admin=Depends(require_permission("settings"))):
    tenant = _current_tenant.get()
    code = normalize_language(language)
    if code not in LANGUAGE_CATALOG or code in {"fa", "en"}:
        if code in {"fa", "en"}:
            await asyncio.to_thread(tenant.db.enable_language, code, True)
            return {"code": code, "enabled": True, "generated": True, "translated": 0}
        raise HTTPException(400, tr("این زبان در فهرست زبان‌های قابل پشتیبانی نیست."))
    from translation_engine import generate_language
    try:
        translated = await asyncio.to_thread(generate_language, tenant.db, code)
        status = await asyncio.to_thread(__import__("translation_engine", fromlist=["inspect_language"]).inspect_language, tenant.db, code)
        if status.get("missing_count"):
            raise RuntimeError(f"{status['missing_count']} translation(s) are still missing")
        await asyncio.to_thread(tenant.db.enable_language, code, True)
    except Exception as exc:
        await asyncio.to_thread(tenant.db.disable_language, code, automatic=True, error=str(exc)[:500])
        raise HTTPException(502, tr("ترجمه خودکار این زبان کامل نشد؛ زبان فعال نشد.")) from exc
    return {"code": code, "enabled": True, "generated": True, "translated": translated}


@app.post("/api/languages/{language}/disable")
async def api_disable_language(language: str, admin=Depends(require_permission("settings"))):
    tenant = _current_tenant.get()
    code = normalize_language(language)
    if code in {"fa", "en"}:
        raise HTTPException(400, tr("زبان فارسی و انگلیسی قابل غیرفعال‌سازی نیستند."))
    await asyncio.to_thread(tenant.db.disable_language, code)
    return {"code": code, "enabled": False}


@app.get("/api/i18n/status/{language}")
async def api_i18n_status(language: str, admin=Depends(get_current_admin)):
    tenant = _current_tenant.get()
    from translation_engine import inspect_language
    return await asyncio.to_thread(inspect_language, tenant.db, normalize_language(language))


@app.get("/api/i18n/health")
async def api_i18n_health(admin=Depends(get_current_admin)):
    tenant = _current_tenant.get()
    from translation_engine import translation_health
    return await asyncio.to_thread(translation_health, tenant.db)


@app.get("/api/i18n/health/{language}")
async def api_i18n_health_language(language: str, admin=Depends(get_current_admin)):
    tenant = _current_tenant.get()
    from translation_engine import translation_health
    return await asyncio.to_thread(translation_health, tenant.db, normalize_language(language))


@app.get("/api/i18n/providers")
def api_i18n_providers(admin=Depends(get_current_admin)):
    tenant = _current_tenant.get()
    from translation_engine import provider_status
    return {"providers": provider_status(tenant.db)}

@app.get("/api/i18n/dashboard")
async def api_i18n_dashboard(admin=Depends(get_current_admin)):
    """Compact translation operations dashboard for administrators.

    This is observational only: it never changes language state or translations.
    """
    tenant = _current_tenant.get()
    from translation_engine import translation_health, provider_status, catalog_version, source_catalog
    health = await asyncio.to_thread(translation_health, tenant.db)
    languages = await asyncio.to_thread(tenant.db.list_languages, False)
    manifests = {}
    histories = {}
    for row in languages:
        code = row["code"]
        manifest = await asyncio.to_thread(tenant.db.get_translation_manifest, code)
        manifests[code] = dict(manifest) if manifest else None
        if code not in {"fa", "en"}:
            histories[code] = [dict(x) for x in await asyncio.to_thread(tenant.db.list_translation_history, code, 5)]
    enabled_dynamic = [r for r in languages if r["code"] not in {"fa", "en"} and bool(r["enabled"])]
    warm = sum(1 for h in health if h["healthy"] and h["enabled"])
    quarantined = sum(1 for h in health if h["auto_quarantined"])
    pending = sum(1 for h in health if h["enabled"] and not h["healthy"])
    return {
        "catalog_version": catalog_version(source_catalog()),
        "source_count": len(source_catalog()),
        "providers": provider_status(tenant.db),
        "summary": {
            "total_languages": len(languages),
            "enabled_languages": sum(1 for r in languages if bool(r["enabled"])),
            "enabled_dynamic": len(enabled_dynamic),
            "warm_languages": warm,
            "pending_languages": pending,
            "quarantined_languages": quarantined,
        },
        "languages": health,
        "manifests": manifests,
        "history": histories,
    }


@app.get("/api/i18n/history/{language}")
async def api_i18n_history(language: str, limit: int = Query(20), admin=Depends(get_current_admin)):
    tenant = _current_tenant.get()
    rows = await asyncio.to_thread(tenant.db.list_translation_history, normalize_language(language), limit)
    return [dict(r) for r in rows]


@app.get("/api/i18n/logs/{language}")
async def api_i18n_logs(language: str, since: int = Query(0), admin=Depends(get_current_admin)):
    """Live progress log for an in-progress (or just-finished) language sync.

    The web panel polls this while a language is enabling/syncing so admins
    can see it moving instead of a plain unexplained wait; ``since`` is the
    last ``seq`` the client already has, so only new lines come back.
    """
    from translation_engine import get_progress
    code = normalize_language(language)
    return await asyncio.to_thread(get_progress, code, since)


@app.post("/api/i18n/sync/{language}")
async def api_i18n_sync(language: str, admin=Depends(require_permission("settings"))):
    tenant = _current_tenant.get()
    from translation_engine import sync_language
    code = normalize_language(language)
    if code in {"fa", "en"}:
        result = await asyncio.to_thread(sync_language, tenant.db, code, allow_network=False)
        return result
    try:
        result = await asyncio.to_thread(sync_language, tenant.db, code, allow_network=True)
    except Exception as exc:
        raise HTTPException(502, tr("ترجمه خودکار این زبان کامل نشد؛ زبان فعال نشد.")) from exc
    if result.get("missing_count"):
        await asyncio.to_thread(tenant.db.disable_language, code)
    return result


@app.post("/api/i18n/sync-all")
async def api_i18n_sync_all(admin=Depends(require_permission("settings"))):
    tenant = _current_tenant.get()
    from translation_engine import sync_enabled_languages
    return await asyncio.to_thread(sync_enabled_languages, tenant.db, allow_network=True)


@app.post("/api/i18n/translate-batch")
def api_i18n_translate_batch(payload: Dict[str, Any], auth=Depends(get_current_admin)):
    from translation_engine import translate_many
    admin = auth
    tenant = _current_tenant.get()
    db = tenant.db
    from i18n import is_language_enabled
    language = normalize_language(payload.get("language"))
    if not is_language_enabled(db, language):
        raise HTTPException(400, tr("این زبان در حال حاضر فعال نیست."))
    texts = [str(x) for x in (payload.get("texts") or [])][:50]
    if not texts:
        return {"language": language, "catalog": {}, "verbatim": []}
    if language == "fa":
        return {"language": language, "catalog": {x: x for x in texts}, "verbatim": []}
    if language == "en":
        from translation_engine import translate_many_to_english, runtime_limiter
        if not runtime_limiter.allow((db.db_path, admin["id"])):
            raise HTTPException(429, tr("درخواست‌های ترجمه بیش از حد مجاز است؛ کمی بعد دوباره تلاش کنید."))
        catalog = db.translation_catalog("en")
        missing = [x for x in texts if x not in catalog]
        if missing:
            try:
                generated = translate_many_to_english(missing, cached=catalog, db=db)
            except Exception as exc:
                raise HTTPException(503, tr("ترجمه این زبان در دسترس نیست؛ لطفاً کمی بعد دوباره تلاش کنید.")) from exc
            catalog.update(generated)
            db.upsert_translations("en", generated, source="machine-runtime")
        return {"language": "en", "catalog": {x: catalog.get(x, x) for x in texts}, "verbatim": []}
    from translation_engine import split_translatable, runtime_limiter
    texts, verbatim = split_translatable(texts)
    catalog = db.translation_catalog(language)
    missing = [x for x in texts if x not in catalog]
    if missing:
        if not runtime_limiter.allow((db.db_path, admin["id"])):
            raise HTTPException(429, tr("درخواست‌های ترجمه بیش از حد مجاز است؛ کمی بعد دوباره تلاش کنید."))
        try:
            generated = translate_many(missing, language, cached=catalog, db=db)
        except Exception as exc:
            raise HTTPException(503, tr("ترجمه این زبان در دسترس نیست؛ لطفاً کمی بعد دوباره تلاش کنید.")) from exc
        unresolved = [x for x in missing if not generated.get(x)]
        if unresolved:
            raise HTTPException(503, tr("ترجمه این زبان کامل نیست؛ لطفاً کمی بعد دوباره تلاش کنید."))
        catalog.update(generated)
        db.upsert_translations(language, {x: catalog[x] for x in missing}, source="machine-runtime")
    unresolved = [x for x in texts if not catalog.get(x)]
    if unresolved:
        raise HTTPException(503, tr("ترجمه این زبان کامل نیست؛ لطفاً کمی بعد دوباره تلاش کنید."))
    return {"language": language, "catalog": {x: catalog[x] for x in texts}, "verbatim": verbatim}


@app.get("/api/me")
def api_me(admin=Depends(get_current_admin)):
    return admin


@app.get("/api/donate")
async def api_donate(request: Request, refresh: int = 0, admin=Depends(require_main_tenant)):
    """حمایت از سازنده‌ی پروژه؛ فقط مالک و مدیر کامل پنل اصلی."""
    if admin["role"] not in ("owner", "admin"):
        raise HTTPException(403, tr("این بخش فقط برای مالک و مدیر کامل در دسترس است."))
    return await donate.status(request.headers.get("x-language", "fa"), force=bool(refresh))


# ============================================================================
#  اپ موبایل مدیریت (Native Android) — توکن دسترسی، پیکربندی SDUI، Push (FCM)
# ============================================================================

class MobileTokenCreateBody(BaseModel):
    name: str = "دستگاه من"


@app.post("/api/app/tokens")
async def api_app_create_token(body: MobileTokenCreateBody, request: Request, admin=Depends(get_current_admin)):
    """یک توکن دسترسی طولانی‌مدت جدید برای اپ موبایل می‌سازد.
    رشته‌ی خام توکن فقط همین یک‌بار در پاسخ برمی‌گردد و هیچ‌جا ذخیره نمی‌شود."""
    tenant = _current_tenant.get()
    full_token, token_hash, prefix = mobile_auth.generate_token(tenant.slug)
    token_id = await asyncio.to_thread(
        tenant.db.create_mobile_token, admin["id"], body.name, token_hash, prefix
    )
    return {
        "id": token_id,
        "token": full_token,  # فقط همین یک بار نمایش داده می‌شود
        "name": body.name,
        # نکته: قبلاً اینجا از API_BASE_URL (تنظیمات config.py) استفاده می‌شد که
        # در واقع آدرس دامنه‌ی مینی‌اپ/سرور FastAPI اصلی است (از MINIAPP_URL
        # مشتق می‌شود)، نه آدرس همین پنل مدیریت وب که ممکن است روی دامنه/ساب‌دامنه‌ی
        # جداگانه‌ای اجرا شود (مثلاً apanel.celenor.ir در برابر botmini.celenor.ir).
        # چون اپ موبایل ادمین باید دقیقاً همین پنل ادمین را صدا بزند نه مینی‌اپ را،
        # آدرس را از خودِ درخواست HTTP فعلی می‌گیریم که همیشه درست است.
        "server_url": str(request.base_url).rstrip("/"),
    }


@app.get("/api/app/tokens")
async def api_app_list_tokens(admin=Depends(get_current_admin)):
    tenant = _current_tenant.get()
    rows = await asyncio.to_thread(tenant.db.list_mobile_tokens, admin["id"])
    return [dict(r) for r in rows]


@app.delete("/api/app/tokens/{token_id}")
async def api_app_revoke_token(token_id: int, admin=Depends(get_current_admin)):
    """اگر توکن هنوز فعال است باطلش می‌کند؛ اگر قبلاً باطل شده، برای همیشه از لیست حذف می‌کند."""
    tenant = _current_tenant.get()
    ok = await asyncio.to_thread(tenant.db.revoke_mobile_token, token_id, admin["id"])
    if ok:
        return {"ok": True, "deleted": False}
    ok = await asyncio.to_thread(tenant.db.delete_mobile_token, token_id, admin["id"])
    if not ok:
        raise HTTPException(404, tr("توکن پیدا نشد."))
    return {"ok": True, "deleted": True}


class FcmTokenBody(BaseModel):
    fcm_token: str
    device_label: str = ""


@app.post("/api/app/fcm-token")
async def api_app_register_fcm(body: FcmTokenBody, admin=Depends(get_current_admin)):
    """اپ موبایل بعد از دریافت توکن Firebase، آن را اینجا ثبت می‌کند تا بات
    بتواند برای این ادمین نوتیفیکیشن پوش (سفارش جدید، تیکت جدید و ...) بفرستد."""
    tenant = _current_tenant.get()
    await asyncio.to_thread(
        tenant.db.save_fcm_token, admin["id"], admin.get("mobile_token_id"),
        body.fcm_token, body.device_label,
    )
    return {"ok": True}


@app.delete("/api/app/fcm-token")
async def api_app_unregister_fcm(body: FcmTokenBody, admin=Depends(get_current_admin)):
    tenant = _current_tenant.get()
    await asyncio.to_thread(tenant.db.delete_fcm_token, body.fcm_token)
    return {"ok": True}


@app.post("/api/app/push-test")
async def api_app_push_test(admin=Depends(get_current_admin)):
    """یک پوش واقعی به آخرین دستگاه ثبت‌شده‌ی همین ادمین می‌فرستد و خطای واقعی
    گوگل را برمی‌گرداند - تا مشخص شود مشکل سمت سرور/تنظیمات فایربیس است یا
    سمت گوشی (مجوز نوتیف/بهینه‌سازی باتری)، به‌جای حدس‌زدن از روی سکوت."""
    tenant = _current_tenant.get()
    tokens = await asyncio.to_thread(tenant.db.list_fcm_tokens, admin["id"])
    if not tokens:
        raise HTTPException(
            400,
            tr("هیچ دستگاهی برای این حساب ادمین ثبت نشده. یک‌بار از اپ اندروید خارج و دوباره وارد شو."),
        )
    result = await fcm_client.send_test(tenant.db, tokens[-1], admin_id=admin["id"])
    if result.get("reason") == "not_configured":
        raise HTTPException(400, tr("سرویس‌اکانت فایربیس روی سرور تنظیم نشده (تنظیمات > اپ موبایل)."))
    if not result.get("ok"):
        raise HTTPException(502, tr(f"ارسال ناموفق بود: {result.get('detail') or result.get('reason')}"))
    return {"ok": True}


@app.get("/app/webview-bridge")
async def app_webview_bridge(token: str, next: str = "/"):
    """پل بین PAT اپ موبایل و پنل وب کامل (که هنوز کوکی‌محور است): توکن را مثل
    get_current_admin معتبرسنجی می‌کند، یک کوکی سشن عادی برای همان تننت/ادمین
    می‌سازد و کاربر را به پنل وب (SPA تک‌صفحه‌ای، پیش‌فرض داشبورد که شامل
    نقشه‌ی سرورهاست) ریدایرکت می‌کند. توجه: پنل وب مسیر URL جدا برای هر تب
    ندارد (فقط "/" و "/setup")، پس اینجا همیشه "/" یا "/setup" معتبر است."""
    admin = await _authenticate_via_mobile_token(token)
    if not admin:
        raise HTTPException(401, tr("توکن نامعتبر است."))
    tenant = _current_tenant.get()
    session_token = create_session_token(
        ADMIN_PANEL_SECRET, admin["id"], admin["username"], admin["role"], tenant=tenant.slug,
    )
    response = RedirectResponse(url=next)
    response.set_cookie(COOKIE_NAME, session_token, httponly=True, samesite="lax", max_age=3600, path="/")
    return response


MINIAPP_THEME_OPTIONS = {
    "clean-light": "🌿 مینیمال روشن (پیش‌فرض)",
    "synthwave": "🌅 سینت‌ویو",
    "neon-mint": "🟢 نئون مینت",
    "royal-violet": "👑 بنفش سلطنتی",
    "blood-moon": "🔴 ماه خونین",
    "aurora-ice": "🧊 یخ شمالی",
}


@app.get("/api/app/config")
def api_app_config(admin=Depends(get_current_admin)):
    """پیکربندی Server-Driven UI برای اپ اندروید: تب‌های ناوبری پایین و نوع هر
    صفحه. اپ این JSON را می‌خواند و کامپوننت‌های Native متناظر را می‌سازد —
    اضافه/حذف/تغییر یک تب اینجا، بدون هیچ آپدیت اپ، همان لحظه در اپ اثر می‌کند."""
    perms = admin["permissions"]
    is_owner = admin["role"] == "owner"

    def allowed(perm: str) -> bool:
        return is_owner or perm in perms

    tabs = [
        {
            "id": "dashboard", "title": "داشبورد", "icon": "dashboard", "screen": "dashboard",
            "source": "/api/dashboard",
        }
    ]

    # ------------------------------------------------------------ عملیات مالی
    if allowed("orders"):
        tabs.append({
            "id": "orders", "title": "سفارش‌ها", "icon": "receipt", "screen": "list",
            "section": "عملیات مالی",
            "source": "/api/orders", "item_id_field": "id",
            "search": True,
            "detail_source": "/api/orders/{id}/full",
            "receipt_source": "/api/orders/{id}/receipt-base64",
            "filters": [{"key": "status", "label": "وضعیت", "options":
                         ["pending", "approved", "rejected", "expired"]}],
            "fields": [
                {"key": "id", "label": "#", "type": "text"},
                {"key": "product_name", "label": "محصول", "type": "title"},
                {"key": "amount", "label": "مبلغ", "type": "currency"},
                {"key": "status", "label": "وضعیت", "type": "badge"},
                {"key": "created_at", "label": "تاریخ", "type": "date"},
            ],
            "actions": [
                {"id": "approve", "label": "تایید", "method": "POST",
                 "endpoint": "/api/orders/{id}/approve", "style": "success", "confirm": True},
                {"id": "reject", "label": "رد", "method": "POST",
                 "endpoint": "/api/orders/{id}/reject", "style": "danger", "confirm": True},
                {"id": "fake_receipt", "label": "فیش فیک + بلاک", "method": "POST",
                 "endpoint": "/api/orders/{id}/fake-receipt", "style": "danger", "confirm": True},
            ],
        })
        # شارژ کیف‌پول هم زیر همان مجوز "orders" است (طبق تعریف WEB_ADMIN_PERMISSIONS)
        tabs.append({
            "id": "topups", "title": "شارژ کیف‌پول", "icon": "wallet", "screen": "list",
            "section": "عملیات مالی",
            "source": "/api/topups", "item_id_field": "id",
            "detail_source": "/api/topups/{id}/full",
            "receipt_source": "/api/topups/{id}/receipt-base64",
            "fields": [
                {"key": "id", "label": "#", "type": "text"},
                {"key": "amount", "label": "مبلغ", "type": "currency"},
                {"key": "status", "label": "وضعیت", "type": "badge"},
                {"key": "created_at", "label": "تاریخ", "type": "date"},
            ],
            "actions": [
                {"id": "approve", "label": "تایید", "method": "POST",
                 "endpoint": "/api/topups/{id}/approve", "style": "success", "confirm": True},
                {"id": "reject", "label": "رد", "method": "POST",
                 "endpoint": "/api/topups/{id}/reject", "style": "danger", "confirm": True},
            ],
        })

    # ------------------------------------------------------- کاربران و پشتیبانی
    if allowed("users"):
        tabs.append({
            "id": "users", "title": "کاربران", "icon": "people", "screen": "list",
            "section": "کاربران و پشتیبانی",
            "source": "/api/users", "item_id_field": "tg_id", "search": True,
            # معادل تب‌های وضعیت («همه/فعال/منقضی/مسدود») در دایرکتوری کاربران
            # پنل وب؛ چون این‌ها فیلترهای واقعی سمت سرور هستند (نه فقط جستجوی‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
            # محلی روی همان صفحه)، به همان endpoint با پارامتر status ارسال می‌شوند.
            "filters": [{"key": "status", "label": "وضعیت", "options":
                         ["active", "expired", "blocked"]}],
            "fields": [
                {"key": "tg_id", "label": "شناسه", "type": "text"},
                {"key": "full_name", "label": "نام", "type": "title"},
                {"key": "wallet_balance", "label": "کیف‌پول", "type": "currency"},
            ],
            "detail_source": "/api/users/{tg_id}",
            "detail_type": "user",
            "services_source": "/api/users/{tg_id}/custom-configs",
            # کانفیگ‌های «بانک محصول» (لینک‌های ساده‌ی اختصاص‌یافته به کاربر) که
            # قبلاً فقط در پنل وب دیده می‌شدند؛ حالا در جزئیات کاربر اپ هم هستند.
            "bank_configs_source": "/api/users/{tg_id}/configs",
            "wallet_endpoint": "/api/users/{tg_id}/wallet",
            # پیام مستقیم به همین کاربر (نه پیام همگانی)؛ معادل دکمه‌ی «ارسال
            # پیام» در جزئیات کاربر پنل وب.
            "message_endpoint": "/api/users/{tg_id}/message",
            "actions": [
                {"id": "block", "label": "مسدود", "method": "POST",
                 "endpoint": "/api/users/{tg_id}/block", "style": "danger", "confirm": True,
                 "visible_if_field": "is_blocked", "visible_if_value": "false"},
                {"id": "unblock", "label": "رفع مسدودی", "method": "POST",
                 "endpoint": "/api/users/{tg_id}/unblock", "style": "success", "confirm": True,
                 "visible_if_field": "is_blocked", "visible_if_value": "true"},
            ],
        })
    # تیکت‌ها صفحه‌ی اختصاصی native دارند تا جزئیات، پیام‌ها، پاسخ و بستن تیکت
    # در اپ هم دقیقاً مثل پنل وب کار کند.
    tabs.append({
        "id": "tickets", "title": "تیکت‌ها", "icon": "ticket", "screen": "tickets",
        "section": "کاربران و پشتیبانی",
        "source": "/api/tickets", "item_id_field": "id", "search": True,
        "filters": [{"key": "status", "label": "وضعیت", "options": ["open", "answered", "closed"]}],
    })
    # چت زنده هم مثل تب خودش در پنل وب برای هر ادمینی باز است؛ چون ماهیتش
    # زنده/رفت‌وبرگشتی است همان صفحه‌ی وب را در یک وب‌ویوی داخل اپ نشان می‌دهیم
    tabs.append({
        "id": "support", "title": "چت زنده", "icon": "chat", "screen": "support",
        "section": "کاربران و پشتیبانی", "source": "/api/support/conversations",
    })

    # ------------------------------------------------------- محصولات و بازاریابی
    if allowed("catalog"):
        tabs.append({
            "id": "products", "title": "محصولات", "icon": "box", "screen": "list",
            "section": "محصولات و بازاریابی",
            "source": "/api/products", "item_id_field": "id",
            "config_bank_source": "/api/products/{id}/configs",
            "fields": [
                {"key": "name", "label": "نام", "type": "title"},
                {"key": "price", "label": "قیمت", "type": "currency"},
                {"key": "is_active", "label": "فعال", "type": "toggle",
                 "toggle_endpoint": "/api/products/{id}/toggle"},
            ],
            "create_form": {
                "title": "افزودن محصول",
                "submit_url": "/api/products",
                "method": "POST",
                "fields": [
                    {"key": "category_id", "label": "دسته‌بندی", "type": "select_remote",
                     "options_source": "/api/categories", "option_value_key": "id", "option_label_key": "name"},
                    {"key": "name", "label": "نام محصول", "type": "text"},
                    {"key": "price", "label": "قیمت (تومان)", "type": "number"},
                    {"key": "description", "label": "توضیحات", "type": "textarea"},
                    {"key": "duration_days", "label": "مدت اعتبار (روز، ۰=نامحدود فقط با اتصال مستقیم)", "type": "number"},
                    {"key": "is_auto_provision", "label": "اتصال مستقیم به پنل (ساخت خودکار)", "type": "bool"},
                    {"key": "provision_server_id", "label": "پنل VPN", "type": "select_remote",
                     "options_source": "/api/panel-servers-lite", "option_value_key": "id", "option_label_key": "name",
                     "nullable": True, "depends_on": "is_auto_provision"},
                    {"key": "auto_provision_volume_gb", "label": "حجم (گیگ، ۰=نامحدود)", "type": "number",
                     "depends_on": "is_auto_provision"},
                ],
            },
            "edit_form": {
                "title": "ویرایش محصول",
                "submit_url": "/api/products/{id}",
                "method": "PUT",
                "fields": [
                    {"key": "name", "label": "نام محصول", "type": "text"},
                    {"key": "price", "label": "قیمت (تومان)", "type": "number"},
                    {"key": "description", "label": "توضیحات", "type": "textarea"},
                    {"key": "duration_days", "label": "مدت اعتبار (روز)", "type": "number"},
                    {"key": "source", "label": "منبع تأمین (خالی=بدون تغییر)", "type": "select",
                     "options": [["bank", "بانک کانفیگ"], ["direct", "اتصال مستقیم به پنل"]]},
                    {"key": "provision_server_id", "label": "پنل VPN (فقط اتصال مستقیم)", "type": "select_remote",
                     "options_source": "/api/panel-servers-lite", "option_value_key": "id", "option_label_key": "name",
                     "nullable": True},
                    {"key": "auto_provision_volume_gb", "label": "حجم (گیگ، فقط اتصال مستقیم)", "type": "number"},
                ],
            },
        })
    if allowed("discounts"):
        tabs.append({
            "id": "discounts", "title": "کدهای تخفیف", "icon": "discount", "screen": "list",
            "section": "محصولات و بازاریابی",
            "source": "/api/discounts", "item_id_field": "id",
            "fields": [
                {"key": "code", "label": "کد", "type": "title"},
                {"key": "percent", "label": "درصد", "type": "text"},
                {"key": "used_count", "label": "استفاده‌شده", "type": "text"},
                {"key": "is_active", "label": "فعال", "type": "toggle",
                 "toggle_endpoint": "/api/discounts/{id}/toggle"},
            ],
            "actions": [
                {"id": "delete", "label": "حذف", "method": "DELETE",
                 "endpoint": "/api/discounts/{id}", "style": "danger", "confirm": True},
            ],
            "edit_form": {
                "title": "ویرایش کد تخفیف",
                "submit_url": "/api/discounts/{id}",
                "method": "PUT",
                "fields": [
                    {"key": "code", "label": "کد تخفیف", "type": "text"},
                    {"key": "is_active", "label": "فعال", "type": "bool"},
                    {"key": "percent", "label": "درصد تخفیف (خالی=استفاده از مبلغ ثابت)", "type": "number", "nullable": True},
                    {"key": "fixed_amount", "label": "مبلغ ثابت تخفیف (تومان، خالی=استفاده از درصد)", "type": "number", "nullable": True},
                    {"key": "max_discount_amount", "label": "سقف مبلغ تخفیف (تومان، فقط برای تخفیف درصدی، خالی=بدون سقف)",
                     "type": "number", "nullable": True},
                    {"key": "max_uses", "label": "حداکثر تعداد استفاده (۰=نامحدود)", "type": "number"},
                    {"key": "per_user_limit", "label": "سقف استفاده‌ی هر کاربر (خالی=نامحدود)", "type": "number", "nullable": True},
                    {"key": "expires_at", "label": "تاریخ انقضا (خالی=بدون انقضا، فرمت: 2026-12-31T23:59:00)", "type": "text"},
                    {"key": "min_purchase", "label": "حداقل مبلغ خرید (تومان)", "type": "number", "nullable": True},
                    {"key": "max_purchase", "label": "حداکثر مبلغ خرید (تومان)", "type": "number", "nullable": True},
                    {"key": "audience", "label": "مخاطب", "type": "select",
                     "options": [["all", "همه‌ی کاربران"], ["normal", "فقط کاربران عادی"], ["reseller", "فقط نمایندگان"]]},
                    {"key": "first_purchase_only", "label": "فقط برای اولین خرید کاربر", "type": "bool"},
                    {"key": "product_id", "label": "محدود به یک محصول خاص (خالی=همه)", "type": "select_remote",
                     "options_source": "/api/products", "option_value_key": "id", "option_label_key": "name", "nullable": True},
                    {"key": "category_id", "label": "محدود به دسته‌بندی (خالی=همه)", "type": "select_remote",
                     "options_source": "/api/categories", "option_value_key": "id", "option_label_key": "name", "nullable": True},
                    {"key": "product_ids", "label": "محدود به چند محصول خاص (خالی=بدون محدودیت)", "type": "select_remote_multi",
                     "options_source": "/api/products", "option_value_key": "id", "option_label_key": "name", "nullable": True},
                ],
            },
            "create_form": {
                "title": "افزودن کد تخفیف",
                "submit_url": "/api/discounts",
                "method": "POST",
                "fields": [
                    {"key": "code", "label": "کد تخفیف", "type": "text"},
                    {"key": "percent", "label": "درصد تخفیف (خالی=استفاده از مبلغ ثابت)", "type": "number", "nullable": True},
                    {"key": "fixed_amount", "label": "مبلغ ثابت تخفیف (تومان، خالی=استفاده از درصد)", "type": "number", "nullable": True},
                    {"key": "max_discount_amount", "label": "سقف مبلغ تخفیف (تومان، فقط برای تخفیف درصدی، خالی=بدون سقف)",
                     "type": "number", "nullable": True},
                    {"key": "max_uses", "label": "حداکثر تعداد استفاده (۰=نامحدود)", "type": "number"},
                    {"key": "expires_at", "label": "تاریخ انقضا (خالی=بدون انقضا، فرمت: 2026-12-31T23:59:00)", "type": "text"},
                    {"key": "min_purchase", "label": "حداقل مبلغ خرید (تومان)", "type": "number", "nullable": True},
                    {"key": "max_purchase", "label": "حداکثر مبلغ خرید (تومان)", "type": "number", "nullable": True},
                    {"key": "product_id", "label": "محدود به یک محصول خاص (خالی=همه)", "type": "select_remote",
                     "options_source": "/api/products", "option_value_key": "id", "option_label_key": "name", "nullable": True},
                    {"key": "category_id", "label": "محدود به دسته‌بندی (خالی=همه)", "type": "select_remote",
                     "options_source": "/api/categories", "option_value_key": "id", "option_label_key": "name", "nullable": True},
                    {"key": "product_ids", "label": "محدود به چند محصول خاص (خالی=بدون محدودیت)", "type": "select_remote_multi",
                     "options_source": "/api/products", "option_value_key": "id", "option_label_key": "name", "nullable": True},
                ],
            },
        })
    if allowed("broadcast"):
        # فرم پیام همگانی (انتخاب مخاطب، ضمیمه و ...) در پنل وب پیاده شده؛
        # چون ذاتاً یک فرم غنی است همان صفحه را این‌جا هم نشان می‌دهیم
        tabs.append({
            "id": "broadcast", "title": "پیام همگانی", "icon": "campaign", "screen": "broadcast",
            "section": "محصولات و بازاریابی", "submit_url": "/api/broadcast",
        })
    if allowed("settings"):
        # آپلود تصویر بنر (multipart) در فرم وب پیاده شده؛ همان‌جا نگه می‌داریم
        tabs.append({
            "id": "banners", "title": "بنرها", "icon": "image", "screen": "banners",
            "section": "محصولات و بازاریابی", "source": "/api/banners", "submit_url": "/api/banners",
        })

    # ------------------------------------------------------------ شبکه و همکاران
    if allowed("resellers"):
        tabs.append({
            "id": "resellers", "title": "نمایندگی‌ها", "icon": "groups", "screen": "resellers",
            "section": "شبکه و همکاران", "source": "/api/resellers", "search": True,
        })
    if allowed("resellers"):
        tabs.append({
            "id": "reseller_tiers", "title": "سطوح نمایندگی", "icon": "groups", "screen": "list",
            "section": "شبکه و همکاران",
            "source": "/api/reseller-tiers", "item_id_field": "id",
            "fields": [
                {"key": "title", "label": "سطح", "type": "title"},
                {"key": "code", "label": "کد سطح (برای کپی تنظیمات)", "type": "text"},
                {"key": "model_label", "label": "مدل", "type": "badge"},
                {"key": "members_count", "label": "اعضا", "type": "text"},
                {"key": "is_enabled", "label": "فعال", "type": "toggle",
                 "toggle_endpoint": "/api/reseller-tiers/{id}/toggle"},
            ],
            "create_form": {
                "title": "ساخت سطح نمایندگی جدید",
                "submit_url": "/api/reseller-tiers",
                "method": "POST",
                "fields": [
                    {"key": "title", "label": "نام دلخواه سطح", "type": "text"},
                    {"key": "clone_from", "label": "کپی تنظیمات از کد سطح (اختیاری؛ خالی = سطح جدید)", "type": "text", "nullable": True},
                ],
            },
            "edit_form": {
                "title": "ویرایش سطح نمایندگی",
                "submit_url": "/api/reseller-tiers/{id}",
                "method": "PUT",
                "fields": [
                    {"key": "title", "label": "عنوان سطح", "type": "text"},
                    {"key": "icon", "label": "ایموجی", "type": "text"},
                    {"key": "summary", "label": "توضیح کوتاه (داخل لیست سطح‌ها)", "type": "text"},
                    {"key": "description", "label": "توضیح کامل (کارت جزئیات)", "type": "text"},
                    {"key": "sort_order", "label": "ترتیب نمایش", "type": "number"},
                    {"key": "supply_mode", "label": "مدل تأمین (خالی = بدون تأمین)", "type": "select", "options": [
                        ["", "بدون تأمین (کمیسیون/تخفیف)"], ["fixed_product", "خرید عمده محصول"],
                        ["volume_credit", "اعتبار حجمی"], ["hybrid", "ترکیبی: حجم و محصول"],
                    ]},
                    {"key": "cap_commission", "label": "فعال بودن کمیسیون", "type": "bool"},
                    {"key": "cap_discount", "label": "فعال بودن تخفیف خرید", "type": "bool"},
                    {"key": "personal_discount", "label": "تخفیف اختصاصی قابل تنظیم برای نماینده", "type": "bool"},
                    {"key": "panel_analytics", "label": "آمار پیشرفته نمایندگی", "type": "bool"},
                    {"key": "panel_discounts", "label": "امکانات تخفیف در پنل نماینده", "type": "bool"},
                    {"key": "accepts_new", "label": "پذیرش درخواست جدید", "type": "bool"},
                    {"key": "commission_min", "label": "حداقل درصد کمیسیون (خالی=بدون محدودیت)", "type": "number", "nullable": True},
                    {"key": "commission_max", "label": "حداکثر درصد کمیسیون (خالی=بدون محدودیت)", "type": "number", "nullable": True},
                    {"key": "permanent_discount_percent", "label": "تخفیف دائمی٪ (سطح تخفیفی)", "type": "number", "nullable": True},
                    {"key": "min_qty", "label": "حداقل تعداد خرید (خرید عمده محصول)", "type": "number", "nullable": True},
                    {"key": "min_volume_gb", "label": "حداقل حجم خرید به گیگ (اعتبار حجمی)", "type": "number", "nullable": True},
                    {"key": "credit_limit_toman", "label": "سقف اعتبار پس‌پرداخت به تومان (۰=بدون اعتبار)", "type": "number"},
                    {"key": "membership_fee_toman", "label": "هزینه عضویت/تمدید (تومان)", "type": "number"},
                    {"key": "duration_days", "label": "مدت عضویت به روز (۰=دائمی)", "type": "number", "nullable": True},
                    {"key": "allowed_product_ids", "label": "شناسه محصولات مجاز (با کاما جدا کنید؛ خالی=همه)", "type": "text", "nullable": True},
                    {"key": "default_panel_id", "label": "شناسه پنل پیش‌فرض (اختیاری)", "type": "number", "nullable": True},
                    {"key": "has_miniapp", "label": "مینی‌اپ اختصاصی", "type": "bool"},
                    {"key": "has_web_panel", "label": "پنل وب", "type": "bool"},
                    {"key": "has_dedicated_bot", "label": "بات مستقل", "type": "bool"},
                    {"key": "auto_approve", "label": "تایید خودکار (سطح تخفیفی)", "type": "bool"},
                ],
            },
        })
        tabs.append({
            "id": "reseller_tier_qty", "title": "پلکان تخفیف نقره‌ای", "icon": "discount", "screen": "list",
            "section": "شبکه و همکاران",
            "source": "/api/reseller-tiers/silver/qty-discounts", "item_id_field": "id",
            "fields": [
                {"key": "min_qty", "label": "از تعداد", "type": "title"},
                {"key": "discount_percent", "label": "درصد تخفیف", "type": "text"},
            ],
            "actions": [
                {"id": "delete", "label": "حذف", "method": "DELETE",
                 "endpoint": "/api/reseller-tiers/qty-discounts/{id}", "style": "danger", "confirm": True},
            ],
            "create_form": {
                "title": "افزودن پله‌ی تخفیف",
                "submit_url": "/api/reseller-tiers/silver/qty-discounts",
                "method": "POST",
                "fields": [
                    {"key": "min_qty", "label": "حداقل تعداد خرید یک‌جا", "type": "number"},
                    {"key": "discount_percent", "label": "درصد تخفیف", "type": "number"},
                ],
            },
        })
    if allowed("panels"):
        tabs.append({
            "id": "panels", "title": "پنل‌های VPN", "icon": "dns", "screen": "list",
            "section": "شبکه و همکاران",
            "source": "/api/panel-servers", "item_id_field": "id",
            "fields": [
                {"key": "name", "label": "نام", "type": "title"},
                {"key": "type_label", "label": "نوع", "type": "badge"},
                {"key": "is_active", "label": "فعال", "type": "toggle",
                 "toggle_endpoint": "/api/panel-servers/{id}/toggle"},
            ],
            # فقط پنل‌های خانواده‌ی PasarGuard/Marzban/Marzneshin (ساخت تک‌مرحله‌ای؛
            # گروه/اینباند موقع ساخت محصول انتخاب می‌شود). افزودن 3X-UI/Hiddify از اپ پشتیبانی
            # نمی‌شود چون بعد از اتصال «آدرس Subscription» هم می‌خواهند - فعلاً فقط از پنل وب.
            "create_form": {
                "title": "افزودن پنل (PasarGuard/Marzban/Marzneshin)",
                "submit_url": "/api/panel-servers",
                "method": "POST",
                "fields": [
                    {"key": "name", "label": "نام سرور", "type": "text"},
                    {"key": "panel_type", "label": "نوع پنل", "type": "select", "options": [
                        ["pasarguard", "PasarGuard"], ["marzban", "Marzban"], ["marzneshin", "Marzneshin"],
                    ]},
                    {"key": "api_url", "label": "آدرس پنل (API URL)", "type": "text"},
                    {"key": "api_username", "label": "نام کاربری ادمین پنل", "type": "text"},
                    {"key": "api_password", "label": "پسورد ادمین پنل", "type": "password"},
                    {"key": "default_group", "label": "گروه پیش‌فرض (اختیاری)", "type": "text", "nullable": True},
                ],
            },
            # ویرایش نام/آدرس/اطلاعات ورود پنل موجود؛ تغییر نوع پنل یا
            # inbound/آدرس Subscription (3X-UI/Hiddify) هنوز فقط از پنل وب است.
            "edit_form": {
                "title": "ویرایش پنل",
                "submit_url": "/api/panel-servers/{id}",
                "method": "PUT",
                "fields": [
                    {"key": "name", "label": "نام سرور", "type": "text", "nullable": True},
                    {"key": "api_url", "label": "آدرس پنل (API URL)", "type": "text", "nullable": True},
                    {"key": "api_username", "label": "نام کاربری ادمین پنل", "type": "text", "nullable": True},
                    {"key": "api_password", "label": "پسورد/توکن جدید (خالی=بدون تغییر)", "type": "password", "nullable": True},
                ],
            },
            "actions": [
                {"id": "test", "label": "تست اتصال", "method": "POST",
                 "endpoint": "/api/panel-servers/{id}/test", "style": "default", "confirm": True},
                {"id": "delete", "label": "حذف", "method": "DELETE",
                 "endpoint": "/api/panel-servers/{id}", "style": "danger", "confirm": True},
            ],
        })
    tabs.append({
        "id": "map", "title": "نقشه سرورها", "icon": "map", "screen": "server_map",
        "section": "شبکه و همکاران", "source": "/api/dashboard/servers-map",
        "map_source": "/api/dashboard/world-map",
    })
    if allowed("settings"):
        # لینک ساب مادر و فاصله/آستانه‌ی چک آنلاین‌بودن سرورها؛ قبلاً فقط از
        # پنل وب قابل تنظیم بود، هیچ فرمی برایشان در تب نقشه‌ی اپ نبود.
        tabs.append({
            "id": "map_settings", "title": "تنظیمات نقشه و مانیتورینگ", "icon": "map",
            "screen": "settings_group", "section": "شبکه و همکاران",
            "cards": [
                {"title": "لینک ساب مادر", "load_url": "/api/settings/master-sub",
                 "submit_url": "/api/settings/master-sub", "fields": [
                    {"key": "link", "label": "لینک ساب (http/https)", "type": "text"},
                ]},
                {"title": "بررسی آنلاین‌بودن سرورها", "load_url": "/api/settings/server-check",
                 "submit_url": "/api/settings/server-check", "fields": [
                    {"key": "interval_min", "label": "هر چند دقیقه چک شود", "type": "number"},
                    {"key": "offline_streak", "label": "تعداد شکست پیاپی برای آفلاین اعلام‌کردن", "type": "number"},
                ]},
            ],
        })

    # -------------------------------------------------------------- تنظیمات و سیستم
    if allowed("settings"):
        # نسخه‌ی native تنظیمات پایه؛ قبلاً این تب WebView بود و روی بعضی نسخه‌های
        # Android WebView به صفحه‌ی کاملاً خالی/سیاه می‌رسید.
        tabs.append({
            "id": "branding", "title": "تنظیمات و برندینگ", "icon": "brush", "screen": "form",
            "section": "تنظیمات و سیستم", "load_url": "/api/settings", "submit_url": "/api/settings",
            "form_sections": [
                {"title": "محتوا و برندینگ", "groups": [{"title": "متن‌های پایه", "fields": [
                    {"key": "store_name", "label": "نام فروشگاه", "type": "text"},
                    {"key": "welcome_text", "label": "متن خوش‌آمدگویی", "type": "textarea"},
                    {"key": "contact_text", "label": "متن ارتباط با پشتیبانی", "type": "textarea"},
                    {"key": "after_buy_text", "label": "متن راهنمای پرداخت", "type": "textarea"},
                ]}, {"title": "متن‌ها و ظاهر مینی‌اپ", "fields": [
                    {"key": "miniapp_banner_text", "label": "متن بنر مینی‌اپ (زیر نام کاربر)", "type": "text"},
                    {"key": "miniapp_theme", "label": "تم رنگی مینی‌اپ", "type": "select",
                     "options": [[k, v] for k, v in MINIAPP_THEME_OPTIONS.items()]},
                ]}]}
                # نکته: رنگ دکمه‌های مسیر خرید (انتخاب دسته/محصول/ادامه/کد تخفیف/بازگشت)
                # دیگر اینجا نیست؛ برای یکپارچه‌سازی به تب «دکمه‌های ربات» منتقل شد.
            ],
        })
        # نسخه‌ی native تنظیمات پرداخت و مالی؛ همان کلیدهایی که در پنل وب زیر
        # زیرتب «پرداخت» تنظیمات هستند (همه روی /api/settings ذخیره می‌شوند)،
        # اینجا هم با فرم native نمایش داده می‌شوند - بدون نیاز به آپدیت اپ.
        tabs.append({
            "id": "paymentsettings", "title": "پرداخت و مالی", "icon": "wallet", "screen": "form",
            "section": "تنظیمات و سیستم", "load_url": "/api/settings", "submit_url": "/api/settings",
            "form_sections": [
                {"title": "پرداخت و مالی", "groups": [{"title": "کارت بانکی", "fields": [
                    {"key": "card_number", "label": "شماره کارت", "type": "text"},
                    {"key": "card_holder", "label": "نام صاحب کارت", "type": "text"},
                    {"key": "card_bank_name", "label": "نام بانک", "type": "text"},
                ]}, {"title": "قابلیت ۸۶: انقضای سفارش‌های رهاشده با کد تخفیف", "fields": [
                    {"key": "discount_order_expiry_minutes",
                     "label": "مهلت لغو خودکار سفارش (دقیقه) اگر رسید کارت‌به‌کارت فرستاده نشود؛ ۰ = غیرفعال",
                     "type": "number"},
                ]}, {"title": "نرخ ارز پشتیبان (عمومی فروشگاه)", "fields": [
                    {"key": "manual_usd_rate_toman", "label": "نرخ دلار دستی (فقط اگر منابع زنده شکست بخورند)", "type": "number"},
                ]}, {"title": "🪙 پرداخت کریپتو (Plisio)", "fields": [
                    {"key": "crypto_payment_enabled", "label": "فعال بودن پرداخت کریپتو", "type": "bool"},
                    {"key": "plisio_api_key", "label": "کلید API درگاه Plisio", "type": "password"},
                ]}, {"title": "💳 آبان گیت‌وی (کارت به کارت خودکار)", "fields": [
                    {"key": "abangateway_payment_enabled", "label": "فعال بودن درگاه آبان گیت‌وی", "type": "bool"},
                    {"key": "abangateway_api_key", "label": "کلید API آبان گیت‌وی", "type": "password"},
                    {"key": "abangateway_webhook_secret", "label": "کلید مخفی وب‌هوک آبان گیت‌وی", "type": "password"},
                ]}, {"title": "💳 بلوپال (کارت به کارت خودکار)", "fields": [
                    {"key": "blupal_payment_enabled", "label": "فعال بودن درگاه بلوپال", "type": "bool"},
                    {"key": "blupal_api_key", "label": "کلید API بلوپال", "type": "password"},
                ]}, {"title": "⭐ NoapayBot - استارز تلگرام (تایید آنی)", "fields": [
                    {"key": "noapay_payment_enabled", "label": "فعال بودن درگاه NoapayBot", "type": "bool"},
                    {"key": "noapay_api_key", "label": "کلید API NoapayBot", "type": "password"},
                    {"key": "noapay_webhook_secret", "label": "رمز HMAC وب‌هوک (X-Starbot-Signature)", "type": "password"},
                    {"key": "noapay_rate_toman_per_star", "label": "نرخ تومان به‌ازای هر استارز", "type": "number"},
                ]}, *extra_gateway_registry.settings_groups(), {"title": "📡 کارت‌به‌کارت با تایید خودکار (پیامک بانک)", "fields": [
                    {"key": "card_to_card_auto_enabled", "label": "فعال بودن (نیازمند حداقل یک کارت فعال)", "type": "bool"},
                    {"key": "card_to_card_auto_timeout_minutes", "label": "مهلت هر مبلغ (دقیقه)", "type": "number"},
                    {"key": "card_to_card_auto_amount_digits", "label": "تعداد رقم آخر برای یکتاسازی مبلغ", "type": "number"},
                    {"key": "card_to_card_sms_amount_unit", "label": "واحد مبلغ داخل پیامک بانک", "type": "select",
                     "options": [["rial", "ریال (اکثر بانک‌ها)"], ["toman", "تومان"]]},
                ]}]}
            ],
        })
        # نسخه‌ی native مدیریت درگاه‌های سفارشی: فعال/غیرفعال، تست اتصال، حذف
        # و ساخت/ویرایش. چون config یک JSON DSL دلخواه است (credential_fields،
        # body با placeholder، verify/webhook mapping)، فیلد "config" با نوع
        # "json" نمایش داده می‌شود: یک ادیتور متنی چندخطی که کل شیء JSON را
        # خام می‌گیرد/نشان می‌دهد - همان چیزی که پنل وب هم برای ساخت اولیه
        # پیشنهاد می‌کند، فقط بدون UI مرحله‌به‌مرحله. مقادیر محرمانه‌ی
        # ماسک‌شده (که با "..." شروع می‌شوند) اگر دست‌نخورده بمانند توسط خودِ
        # /api/gateways سمت سرور با مقدار واقعی قبلی جایگزین می‌شوند.
        tabs.append({
            "id": "custom_gateways", "title": "درگاه‌های سفارشی", "icon": "dns", "screen": "list",
            "section": "تنظیمات و سیستم",
            "source": "/api/gateways", "item_id_field": "id",
            "fields": [
                {"key": "name", "label": "نام", "type": "title"},
                {"key": "key", "label": "کلید", "type": "text"},
                {"key": "enabled", "label": "فعال", "type": "toggle",
                 "toggle_endpoint": "/api/gateways/{id}/toggle"},
            ],
            "actions": [
                {"id": "test", "label": "تست اتصال", "method": "POST",
                 "endpoint": "/api/gateways/{id}/test", "style": "default", "confirm": True},
                {"id": "delete", "label": "حذف", "method": "DELETE",
                 "endpoint": "/api/gateways/{id}", "style": "danger", "confirm": True},
            ],
            "create_form": {
                "title": "افزودن درگاه سفارشی",
                "submit_url": "/api/gateways",
                "method": "POST",
                "fields": [
                    {"key": "key", "label": "کلید (فقط حروف/عدد انگلیسی، - و _)", "type": "text"},
                    {"key": "name", "label": "نام", "type": "text"},
                    {"key": "enabled", "label": "فعال", "type": "bool"},
                    {"key": "min_amount", "label": "حداقل مبلغ واریز (تومان، ۰=بدون محدودیت)", "type": "number"},
                    {"key": "config", "label": "تنظیمات (JSON)", "type": "json"},
                ],
            },
            "edit_form": {
                "title": "ویرایش درگاه سفارشی",
                "submit_url": "/api/gateways/{id}",
                "method": "PUT",
                "fields": [
                    {"key": "key", "label": "کلید", "type": "text"},
                    {"key": "name", "label": "نام", "type": "text"},
                    {"key": "enabled", "label": "فعال", "type": "bool"},
                    {"key": "min_amount", "label": "حداقل مبلغ واریز (تومان، ۰=بدون محدودیت)", "type": "number"},
                    {"key": "config", "label": "تنظیمات (JSON)", "type": "json"},
                ],
            },
        })
        # تنظیمات دستیار هوشمند (AI Support) قبلاً فقط از منوی ربات تلگرام
        # قابل تنظیم بود؛ نه در پنل وب، نه در اپ. اینجا معادل native آن اضافه
        # می‌شود: فعال/غیرفعال، انتخاب مسیر/مدل هر Provider، کلیدهای API
        # (چندخطی، هر خط یک کلید) و سوالات متداول.
        tabs.append({
            "id": "aisupport", "title": "دستیار هوشمند", "icon": "chat", "screen": "settings_group",
            "section": "تنظیمات و سیستم", "cards": [
                {"title": "عمومی", "load_url": "/api/settings/ai-support", "submit_url": "/api/settings/ai-support", "fields": [
                    {"key": "enabled", "label": "فعال بودن دستیار هوشمند", "type": "bool"},
                    {"key": "provider", "label": "مسیر انتخاب مدل", "type": "select", "options": [
                        ["auto", "خودکار (همه ارائه‌دهنده‌های تنظیم‌شده)"], ["gemini", "فقط Gemini"],
                        ["groq", "فقط Groq"], ["openrouter", "فقط OpenRouter"],
                        ["openai", "فقط OpenAI"], ["anthropic", "فقط Claude (Anthropic)"],
                        ["custom", "فقط ارائه‌دهنده‌های سفارشی"],
                    ]},
                ]},
                {"title": "🔷 Gemini", "load_url": "/api/settings/ai-support", "submit_url": "/api/settings/ai-support", "fields": [
                    {"key": "gemini_model", "label": "مدل", "type": "select", "options": [
                        [m, label] for m, label in ai_support.gemini_model_options(db)
                    ]},
                    {"key": "gemini_api_key", "label": "کلید(های) API (هر خط یک کلید؛ خالی=بدون تغییر)", "type": "textarea"},
                ]},
                {"title": "🚀 Groq", "load_url": "/api/settings/ai-support", "submit_url": "/api/settings/ai-support", "fields": [
                    {"key": "groq_model", "label": "مدل", "type": "select", "options": [
                        [m, label] for prov, m, label in ai_support.MODEL_CHOICES if prov == "groq"
                    ]},
                    {"key": "groq_api_key", "label": "کلید(های) API (هر خط یک کلید؛ خالی=بدون تغییر)", "type": "textarea"},
                ]},
                {"title": "🌐 OpenRouter", "load_url": "/api/settings/ai-support", "submit_url": "/api/settings/ai-support", "fields": [
                    {"key": "openrouter_model", "label": "مدل", "type": "select", "options": [
                        [m, label] for prov, m, label in ai_support.MODEL_CHOICES if prov == "openrouter"
                    ]},
                    {"key": "openrouter_api_key", "label": "کلید(های) API (هر خط یک کلید؛ خالی=بدون تغییر)", "type": "textarea"},
                ]},
                {"title": "🟢 OpenAI", "load_url": "/api/settings/ai-support", "submit_url": "/api/settings/ai-support", "fields": [
                    {"key": "openai_model", "label": "نام مدل (دقیقاً مطابق مستندات OpenAI)", "type": "text"},
                    {"key": "openai_api_key", "label": "کلید(های) API (هر خط یک کلید؛ خالی=بدون تغییر)", "type": "textarea"},
                ]},
                {"title": "🟠 Claude (Anthropic)", "load_url": "/api/settings/ai-support", "submit_url": "/api/settings/ai-support", "fields": [
                    {"key": "anthropic_model", "label": "نام مدل (دقیقاً مطابق مستندات Anthropic)", "type": "text"},
                    {"key": "anthropic_api_key", "label": "کلید(های) API (هر خط یک کلید؛ خالی=بدون تغییر)", "type": "textarea"},
                ]},
                {"title": "🧾 ایجنت‌های اضافی تشخیص رسید", "load_url": "/api/settings/ai-support", "submit_url": "/api/settings/ai-support", "fields": [
                    {"key": "mistral_api_key", "label": "Mistral - کلید API (هر خط یک کلید؛ خالی=بدون تغییر)", "type": "textarea"},
                    {"key": "cohere_api_key", "label": "Cohere - کلید API (هر خط یک کلید؛ خالی=بدون تغییر)", "type": "textarea"},
                    {"key": "cloudflare_api_token", "label": "Cloudflare Workers AI - توکن (هر خط یک کلید؛ خالی=بدون تغییر)", "type": "textarea"},
                    {"key": "cloudflare_account_id", "label": "Cloudflare Workers AI - Account ID", "type": "text"},
                    {"key": "cloudflare_model", "label": "Cloudflare Workers AI - مدل بینایی‌دار (🆓 رایگان، 💳 نیازمند پلن پولی)", "type": "select", "options": [
                        [m, label] for m, label in ai_support.cloudflare_model_options(db)
                    ]},
                ]},
            ],
        })
        tabs.append({
            "id": "aiproviders", "title": "ارائه‌دهنده‌های AI سفارشی", "icon": "dns", "screen": "list",
            "section": "تنظیمات و سیستم",
            "source": "/api/ai-providers", "item_id_field": "id",
            "fields": [
                {"key": "name", "label": "نام", "type": "title"},
                {"key": "base_url", "label": "آدرس API", "type": "text"},
                {"key": "model", "label": "مدل", "type": "text"},
            ],
            "actions": [
                {"id": "discover", "label": "دریافت مدل‌ها", "method": "POST",
                 "endpoint": "/api/ai-providers/{id}/discover", "style": "default", "confirm": False},
                {"id": "test", "label": "تست اتصال", "method": "POST",
                 "endpoint": "/api/ai-providers/{id}/test", "style": "default", "confirm": True},
                {"id": "delete", "label": "حذف", "method": "DELETE",
                 "endpoint": "/api/ai-providers/{id}", "style": "danger", "confirm": True},
            ],
            "create_form": {
                "title": "افزودن ارائه‌دهنده سفارشی (سازگار با OpenAI)",
                "submit_url": "/api/ai-providers",
                "method": "POST",
                "fields": [
                    {"key": "name", "label": "نام", "type": "text"},
                    {"key": "base_url", "label": "آدرس پایه API (مثلاً https://example.com/v1)", "type": "text"},
                    {"key": "model", "label": "نام مدل (اختیاری؛ اگر خالی باشد از /models خودکار انتخاب می‌شود)", "type": "text"},
                    {"key": "api_key", "label": "کلید(های) API (هر خط یک کلید)", "type": "textarea"},
                ],
            },
            "edit_form": {
                "title": "ویرایش ارائه‌دهنده سفارشی",
                "submit_url": "/api/ai-providers/{id}",
                "method": "PUT",
                "fields": [
                    {"key": "name", "label": "نام", "type": "text"},
                    {"key": "base_url", "label": "آدرس پایه API", "type": "text"},
                    {"key": "model", "label": "نام مدل", "type": "text"},
                    {"key": "api_key", "label": "کلید(های) API (خالی=بدون تغییر)", "type": "textarea"},
                ],
            },
        })
        tabs.append({
            "id": "aifaq", "title": "سوالات متداول دستیار", "icon": "chat", "screen": "list",
            "section": "تنظیمات و سیستم",
            "source": "/api/ai-faq", "item_id_field": "id",
            "fields": [
                {"key": "question", "label": "سوال", "type": "title"},
                {"key": "answer", "label": "جواب", "type": "text"},
            ],
            "actions": [
                {"id": "delete", "label": "حذف", "method": "DELETE",
                 "endpoint": "/api/ai-faq/{id}", "style": "danger", "confirm": True},
            ],
            "create_form": {
                "title": "افزودن سوال متداول",
                "submit_url": "/api/ai-faq",
                "method": "POST",
                "fields": [
                    {"key": "question", "label": "سوال", "type": "text"},
                    {"key": "answer", "label": "جواب", "type": "textarea"},
                ],
            },
        })
        tabs.append({
            "id": "buttons", "title": "دکمه‌های ربات", "icon": "tune", "screen": "buttons",
            "section": "تنظیمات و سیستم", "source": "/api/buttons",
        })
        tabs.append({
            "id": "salessettings", "title": "تنظیمات فروش", "icon": "sell", "screen": "settings_group",
            "section": "تنظیمات و سیستم", "cards": [
                {"title": "رفرال", "load_url": "/api/settings/referral", "submit_url": "/api/settings/referral", "fields": [
                    {"key": "enabled", "label": "فعال", "type": "bool"},
                    {"key": "percent", "label": "درصد پورسانت", "type": "number"},
                    {"key": "commission_max_count", "label": "سقف افراد پورسانت‌دار (۰=نامحدود)", "type": "number"},
                    {"key": "free_config_enabled", "label": "کانفیگ رایگان فعال", "type": "bool"},
                    {"key": "free_config_threshold", "label": "تعداد دعوت لازم", "type": "number"},
                    {"key": "free_config_product_id", "label": "شناسه محصول جایزه (خالی=بدون محصول)", "type": "select_int_nullable"},
                    {"key": "invite_bonus_enabled", "label": "شارژ ثابت برای دعوت فعال", "type": "bool"},
                    {"key": "invite_bonus_amount", "label": "مبلغ شارژ هر دعوت", "type": "number"},
                    {"key": "invite_bonus_max_count", "label": "سقف دعوت مشمول (۰=نامحدود)", "type": "number"},
                ]},
                {"title": "هشدار زیرمجموعه‌گیری فیک", "load_url": "/api/settings/referral-fraud", "submit_url": "/api/settings/referral-fraud", "fields": [
                    {"key": "detection_enabled", "label": "فعال", "type": "bool"},
                    {"key": "burst_count", "label": "تعداد دعوت که یعنی انبوه", "type": "number"},
                    {"key": "burst_minutes", "label": "بازه‌ی دعوت انبوه (دقیقه)", "type": "number"},
                    {"key": "min_invites", "label": "حداقل دعوت برای بررسی نرخ بی‌خریدی", "type": "number"},
                    {"key": "zero_purchase_ratio", "label": "درصد بی‌خریدی مشکوک", "type": "number"},
                    {"key": "auto_suspend", "label": "توقف خودکار پاداش تا بررسی دستی", "type": "bool"},
                ]},
                {"title": "گردونه شانس", "load_url": "/api/settings/wheel", "submit_url": "/api/settings/wheel", "fields": [
                    {"key": "enabled", "label": "فعال", "type": "bool"},
                    {"key": "expiry_hours", "label": "اعتبار کد (ساعت)", "type": "number"},
                    {"key": "cooldown_hours", "label": "فاصله چرخش (ساعت)", "type": "number"},
                ]},
                {"title": "یادآوری تمدید", "load_url": "/api/settings/renewal", "submit_url": "/api/settings/renewal", "fields": [
                    {"key": "enabled", "label": "فعال", "type": "bool"},
                    {"key": "send_discount_code", "label": "ارسال کد تخفیف همراه اعلان", "type": "bool"},
                    {"key": "days_before", "label": "چند روز قبل از انقضا", "type": "number"},
                    {"key": "discount_percent", "label": "درصد تخفیف", "type": "number"},
                    {"key": "discount_expiry_hours", "label": "اعتبار کد (ساعت)", "type": "number"},
                ]},
                {"title": "یادآوری حجم", "load_url": "/api/settings/volume-reminder", "submit_url": "/api/settings/volume-reminder", "fields": [
                    {"key": "enabled", "label": "فعال", "type": "bool"},
                    {"key": "send_discount_code", "label": "ارسال کد تخفیف همراه اعلان", "type": "bool"},
                    {"key": "mode", "label": "مبنا: percent یا gb", "type": "text"},
                    {"key": "percent", "label": "درصد آستانه", "type": "number"},
                    {"key": "gb_left", "label": "گیگ باقی‌مانده", "type": "number"},
                    {"key": "discount_percent", "label": "درصد تخفیف", "type": "number"},
                    {"key": "discount_expiry_hours", "label": "اعتبار کد (ساعت)", "type": "number"},
                ]},
                {"title": "هشدار اتصال به کانفیگ", "load_url": "/api/settings/connect-alert", "submit_url": "/api/settings/connect-alert", "fields": [
                    {"key": "connect_enabled", "label": "فعال", "type": "bool"},
                    {"key": "connect_threshold_mb", "label": "آستانه‌ی مصرف (مگابایت)", "type": "number"},
                    {"key": "connect_text", "label": "متن پیام (از {used_gb} می‌توانید استفاده کنید)", "type": "textarea"},
                ]},
                {"title": "هشدار عدم‌اتصال به کانفیگ", "load_url": "/api/settings/connect-alert", "submit_url": "/api/settings/connect-alert", "fields": [
                    {"key": "no_connect_enabled", "label": "فعال", "type": "bool"},
                    {"key": "no_connect_hours", "label": "مهلت بعد از فعال‌سازی (ساعت)", "type": "number"},
                    {"key": "no_connect_threshold_mb", "label": "آستانه‌ی مصرف (مگابایت)", "type": "number"},
                    {"key": "no_connect_text", "label": "متن پیام (از {used_gb} می‌توانید استفاده کنید)", "type": "textarea"},
                ]},
                {"title": "تخفیف تمدید کامل زودهنگام", "load_url": "/api/settings/early-renewal-discount", "submit_url": "/api/settings/early-renewal-discount", "fields": [
                    {"key": "enabled", "label": "فعال", "type": "bool"},
                    {"key": "days_before", "label": "حداکثر روز مانده به انقضا", "type": "number"},
                    {"key": "percent", "label": "درصد تخفیف", "type": "number"},
                ]},
                {"title": "عضویت اجباری", "load_url": "/api/settings/force-join", "submit_url": "/api/settings/force-join", "fields": [
                    {"key": "enabled", "label": "فعال", "type": "bool"},
                    {"key": "channel", "label": "آیدی کانال", "type": "text"},
                ]},
                {"title": "هشدار موجودی", "load_url": "/api/settings/stock-alert", "submit_url": "/api/settings/stock-alert", "fields": [
                    {"key": "threshold", "label": "آستانه هشدار", "type": "number"},
                ]},
                {"title": "کانفیگ تست", "load_url": "/api/settings/test-config", "submit_url": "/api/settings/test-config", "fields": [
                    {"key": "enabled", "label": "فعال", "type": "bool"},
                ], "danger_action": {"label": "بازنشانی برای همه کاربران", "endpoint": "/api/settings/test-config/reset-all", "method": "POST", "confirm_text": "امکان دریافت کانفیگ تست برای همه کاربران دوباره فعال شود؟"}},
            ],
        })
    if is_owner:
        _perm_labels = {
            "orders": "سفارش‌ها و شارژ کیف‌پول", "users": "کاربران", "catalog": "محصولات و بانک کانفیگ",
            "discounts": "کدهای تخفیف", "tickets": "تیکت و پشتیبانی", "broadcast": "پیام همگانی",
            "resellers": "نمایندگی‌ها", "panels": "پنل‌های VPN", "system": "سیستم و لاگ‌ها",
            "settings": "تنظیمات و برندینگ", "backup": "بکاپ فوری",
        }
        _assignable_perms = [p for p in WEB_ADMIN_PERMISSIONS if p not in MAIN_TENANT_ONLY_PERMISSIONS or not admin["tenant"]]
        tabs.append({
            "id": "webadmins", "title": "کاربران پنل", "icon": "admin", "screen": "list",
            "section": "تنظیمات و سیستم",
            "source": "/api/web-admins", "item_id_field": "id",
            "fields": [
                {"key": "username", "label": "نام کاربری", "type": "title"},
                {"key": "role", "label": "نقش", "type": "badge"},
            ],
            "create_form": {
                "title": "افزودن ادمین پنل",
                "submit_url": "/api/web-admins",
                "method": "POST",
                "fields": [
                    {"key": "username", "label": "نام کاربری", "type": "text"},
                    {"key": "password", "label": "پسورد (حداقل ۸ کاراکتر)", "type": "password"},
                    {"key": "role", "label": "نقش", "type": "select", "options": [
                        ["admin", "ادمین کامل"], ["mid", "ادمین میانی"], ["support", "پشتیبان"],
                    ]},
                    {"key": "permissions", "label": "مجوزها", "type": "multiselect",
                     "options": [[p, _perm_labels.get(p, p)] for p in _assignable_perms]},
                ],
            },
        })
        tabs.append({
            "id": "tgadmins", "title": "ادمین‌های ربات", "icon": "shield", "screen": "list",
            "section": "تنظیمات و سیستم",
            "source": "/api/telegram-admins", "item_id_field": "telegram_id",
            "fields": [
                {"key": "telegram_id", "label": "شناسه", "type": "title"},
                {"key": "role", "label": "نقش", "type": "badge"},
            ],
        })
    if allowed("system"):
        tabs.append({
            "id": "system", "title": "سیستم و نگهداری", "icon": "memory", "screen": "system_status",
            "section": "تنظیمات و سیستم", "source": "/api/system/stats",
            "jobs_source": "/api/system/jobs",
            "backup_status_source": "/api/system/backup/status",
            "backup_create_endpoint": "/api/system/backup/create",
            # بازیابی بکاپ و بازنشانی کارخانه‌ای هر دو مخرب/غیرقابل‌برگشت‌اند و
            # سمت سرور هم require_owner هستند؛ برای همین فقط برای owner در
            # پیکربندی اپ فرستاده می‌شوند (مثل خودِ پنل وب).
            **({
                "backup_restore_endpoint": "/api/system/backup/restore",
                "factory_reset_endpoint": "/api/system/factory-reset",
            } if is_owner else {}),
        })
        tabs.append({
            "id": "logs", "title": "لاگ فعالیت ادمین‌ها", "icon": "history", "screen": "list",
            "section": "تنظیمات و سیستم",
            "source": "/api/admin-logs", "item_id_field": "id",
            "fields": [
                {"key": "action", "label": "عملیات", "type": "title"},
                {"key": "record_type", "label": "نوع", "type": "badge"},
                {"key": "created_at", "label": "تاریخ", "type": "date"},
            ],
        })

    # ------------------------------------------------------------------ حساب کاربری
    tabs.append({
        "id": "account", "title": "حساب من", "icon": "account", "screen": "account",
        "section": "حساب کاربری", "submit_url": "/api/me/password",
    })
    tabs.append({
        "id": "device_settings", "title": "تنظیمات دستگاه", "icon": "settings", "screen": "settings",
        "section": "حساب کاربری",
    })

    return {
        "app_min_supported_version": 1,
        "server_name": "ShopVPN Admin",
        "tenant": admin["tenant"] or "main",
        "tabs": tabs,
        # مقادیر عمومی (غیرمحرمانه) پروژه‌ی فایربیس همین سرور -- از تنظیمات >
        # اپ موبایل در پنل وب. اپ اندروید این‌ها را در زمان اجرا به FirebaseOptions
        # می‌دهد؛ اگر خالی باشند، اپ فقط برای همین سرور پوش را غیرفعال می‌کند.
        "firebase_api_key": db.get_setting("firebase_api_key") or None,
        "firebase_app_id": db.get_setting("firebase_app_id") or None,
        "firebase_project_id": db.get_setting("firebase_project_id") or None,
        "firebase_sender_id": db.get_setting("firebase_sender_id") or None,
    }


@app.get("/api/notifications/summary")
def api_notifications_summary(admin=Depends(get_current_admin)):
    """شمارش موارد در انتظار برای بج‌های زنده‌ی منو (سفارش/شارژ/تیکت/چت زنده).
    چت زنده مثل تب خودش (role: 'any' در NAV) برای هر ادمین لاگین‌کرده‌ای نمایش
    داده می‌شود، چون خودِ endpointهای /api/support هم به مجوز خاصی گیر نخورده‌اند."""
    out = {}
    if admin["role"] == "owner" or "orders" in admin["permissions"]:
        out["orders"] = db.count_orders_awaiting_review()
        out["topups"] = db.count_pending_topups()
    if admin["role"] == "owner" or "tickets" in admin["permissions"]:
        out["tickets"] = db.count_tickets_by_status("open")
    out["support"] = db.count_unread_support_conversations()
    return out


# -------------------------------------------------------------- web push --


class PushSubscribeBody(BaseModel):
    endpoint: str
    keys: dict
    user_agent: Optional[str] = None


class PushUnsubscribeBody(BaseModel):
    endpoint: str


@app.get("/api/push/vapid-public-key")
def api_push_vapid_key(admin=Depends(get_current_admin)):
    return {"publicKey": VAPID_PUBLIC_KEY, "enabled": PUSH_ENABLED}


@app.get("/api/push/status")
def api_push_status(endpoint: str, admin=Depends(get_current_admin)):
    """بررسی می‌کند آیا این endpoint واقعاً برای همین ادمین در دیتابیس ذخیره شده یا نه
    (برای تشخیص حالتی که subscription محلی مرورگر با دیتابیس سرور ناهماهنگ شده)."""
    subs = db.list_push_subscriptions_for_admin(admin["id"])
    registered = any(s["endpoint"] == endpoint for s in subs)
    return {"registered": registered}


@app.post("/api/push/subscribe")
def api_push_subscribe(body: PushSubscribeBody, admin=Depends(get_current_admin)):
    if not PUSH_ENABLED:
        raise HTTPException(400, tr("اعلان Push روی سرور تنظیم نشده است."))
    p256dh = (body.keys or {}).get("p256dh")
    auth = (body.keys or {}).get("auth")
    if not p256dh or not auth:
        raise HTTPException(400, tr("اطلاعات subscription ناقص است."))
    db.save_push_subscription(admin["id"], body.endpoint, p256dh, auth, body.user_agent)
    return {"ok": True}


@app.post("/api/push/unsubscribe")
def api_push_unsubscribe(body: PushUnsubscribeBody, admin=Depends(get_current_admin)):
    db.delete_push_subscription_by_endpoint(body.endpoint)
    return {"ok": True}


@app.post("/api/push/test")
async def api_push_test(admin=Depends(get_current_admin)):
    if not PUSH_ENABLED:
        raise HTTPException(400, tr("اعلان Push روی سرور تنظیم نشده است."))
    subs = (await asyncio.to_thread(db.list_push_subscriptions_for_admin, admin["id"]))
    if not subs:
        raise HTTPException(400, tr("هنوز روی این دستگاه اعلان را فعال نکرده‌ای."))
    sent, gone = 0, []
    for s in subs:
        result = await send_push(s, {
            "title": "🔔 اعلان تست",
            "body": "این یک پیام آزمایشی از پنل مدیریت ShopVPN است.",
            "tag": "test",
        })
        if result == "ok":
            sent += 1
        elif result == "gone":
            gone.append(s["endpoint"])
    if gone:
        (await asyncio.to_thread(db.delete_push_subscriptions_by_endpoints, gone))
    if not sent:
        raise HTTPException(502, tr("ارسال اعلان تست ناموفق بود."))
    return {"ok": True, "sent": sent}


# --------------------------------------------------------------- helpers --


def row_to_dict(row):
    return dict(row) if row is not None else None


def rows_to_list(rows):
    return [dict(r) for r in rows]


async def notify_user(chat_id: int, text: str):
    asyncio.create_task(tg_send(_bot_token(), chat_id, text))


# --------------------------------------------------------------- dashboard --


@app.get("/api/dashboard")
def api_dashboard(start: Optional[str] = None, end: Optional[str] = None, admin=Depends(get_current_admin)):
    return db.get_full_stats(start, end)


@app.get("/api/dashboard/advanced")
def api_dashboard_advanced(
    start: Optional[str] = None,
    end: Optional[str] = None,
    granularity: str = "day",
    admin=Depends(get_current_admin),
):
    """روند فروش با تفکیک بازه، عملکرد و نرخ موفقیت درگاه‌های پرداخت، عملکرد
    کمپین‌ها/نمایندگان داخلی، قیف تبدیل و نقشه‌ی ساعتی فعالیت. مکمل /api/dashboard -
    منبع همین db.get_advanced_stats است که بات و مینی‌اپ هم از آن استفاده می‌کنند."""
    if granularity not in ("day", "week", "month"):
        raise HTTPException(400, tr("granularity باید یکی از day/week/month باشد."))
    return db.get_advanced_stats(start, end, granularity=granularity)


# ------------------------------------------------------------- servers map --
# نقشه‌ی جهان در داشبورد: بر اساس یک «لینک ساب مادر» که ادمین وارد می‌کند،
# کانفیگ‌های داخلش پارس و آدرس هرکدام جئولوکیت می‌شود.

class MasterSubBody(BaseModel):
    link: str


@app.get("/api/settings/master-sub")
def api_get_master_sub(admin=Depends(get_current_admin)):
    return {"link": db.get_setting("master_sub_link", "")}


@app.post("/api/settings/master-sub")
def api_set_master_sub(body: MasterSubBody, admin=Depends(require_permission("settings"))):
    link = (body.link or "").strip()
    if link and not (link.startswith("http://") or link.startswith("https://")):
        raise HTTPException(400, tr("لینک ساب باید با http:// یا https:// شروع شود."))
    db.set_setting("master_sub_link", link)
    return {"ok": True}


class ServerCheckSettingsBody(BaseModel):
    interval_min: int
    offline_streak: int


@app.get("/api/settings/server-check")
def api_get_server_check_settings(admin=Depends(get_current_admin)):
    return {
        "interval_min": int(db.get_setting("server_check_interval_min", str(DEFAULT_SERVER_CHECK_INTERVAL_MIN))),
        "offline_streak": int(db.get_setting("server_offline_streak", str(DEFAULT_SERVER_OFFLINE_STREAK))),
        "min_interval_min": _MIN_CHECK_INTERVAL_MIN,
        "max_interval_min": _MAX_CHECK_INTERVAL_MIN,
        "min_offline_streak": _MIN_OFFLINE_STREAK,
        "max_offline_streak": _MAX_OFFLINE_STREAK,
    }


@app.post("/api/settings/server-check")
def api_set_server_check_settings(body: ServerCheckSettingsBody, admin=Depends(require_permission("settings"))):
    if not (_MIN_CHECK_INTERVAL_MIN <= body.interval_min <= _MAX_CHECK_INTERVAL_MIN):
        raise HTTPException(400, tr(f"بازه‌ی هر دور اسکن باید بین {_MIN_CHECK_INTERVAL_MIN} تا {_MAX_CHECK_INTERVAL_MIN} دقیقه باشد."))
    if not (_MIN_OFFLINE_STREAK <= body.offline_streak <= _MAX_OFFLINE_STREAK):
        raise HTTPException(400, tr(f"تعداد دور متوالی باید بین {_MIN_OFFLINE_STREAK} تا {_MAX_OFFLINE_STREAK} باشد."))
    db.set_setting("server_check_interval_min", str(body.interval_min))
    db.set_setting("server_offline_streak", str(body.offline_streak))
    db.log_admin_action(
        admin["id"], "setting_change",
        f"server_check_interval_min={body.interval_min}, server_offline_streak={body.offline_streak} (پنل وب - {admin['username']})",
        "setting", "server_check",
    )
    return {"ok": True}


# ------------------------------------------------------------- AI support --
# قبلاً این تنظیمات فقط از منوی ادمین ربات تلگرام قابل تغییر بودند؛ اینجا
# معادل REST آن‌ها برای پنل وب و اپ اندروید اضافه می‌شود.


def _mask_key_lines(raw: str) -> str:
    keys = ai_support._split_keys(raw or "")
    return "\n".join((f"...{k[-4:]}" if len(k) > 4 else "•••") for k in keys)


class AiSupportSettingsBody(BaseModel):
    # Optional: این تنظیمات از ۴ کارت جدا (عمومی/Gemini/Groq/OpenRouter) روی
    # همین یک endpoint ذخیره می‌شوند؛ هر کارت فقط فیلدهای خودش را می‌فرستد.
    # با مقدار پیش‌فرض غیر-None، ذخیره‌ی مثلاً کارت Gemini به‌غلط enabled/provider
    # را به پیش‌فرض برمی‌گرداند.
    enabled: Optional[bool] = None
    stream_enabled: Optional[bool] = None
    provider: Optional[str] = None
    gemini_model: str = ""
    groq_model: str = ""
    openrouter_model: str = ""
    openai_model: str = ""
    anthropic_model: str = ""
    gemini_api_key: str = ""
    groq_api_key: str = ""
    openrouter_api_key: str = ""
    openai_api_key: str = ""
    anthropic_api_key: str = ""
    mistral_api_key: str = ""
    cohere_api_key: str = ""
    cloudflare_api_token: str = ""
    cloudflare_account_id: Optional[str] = None
    cloudflare_model: Optional[str] = None


@app.get("/api/settings/ai-support")
def api_get_ai_support_settings(admin=Depends(require_permission("settings"))):
    return {
        "enabled": db.get_setting("ai_support_enabled", "1") == "1",
        "stream_enabled": db.get_setting("ai_stream_enabled", "1") == "1",
        "provider": ai_support.resolve_provider_mode(db),
        "gemini_model": ai_support.resolve_gemini_model(db),
        "groq_model": ai_support.resolve_groq_model(db),
        "openrouter_model": ai_support.resolve_openrouter_model(db),
        "openai_model": ai_support.resolve_openai_model(db),
        "anthropic_model": ai_support.resolve_anthropic_model(db),
        # کلیدها هیچ‌وقت خام برنمی‌گردند، فقط ماسک‌شده - برای این‌که فرم نشان
        # بدهد کلیدی تنظیم شده یا نه. اگر ادمین این متن ماسک‌شده را دست‌نخورده
        # بگذارد، ذخیره تغییری در کلید نمی‌دهد.
        "gemini_api_key": _mask_key_lines(db.get_setting("gemini_api_key", "")),
        "groq_api_key": _mask_key_lines(db.get_setting("groq_api_key", "")),
        "openrouter_api_key": _mask_key_lines(db.get_setting("openrouter_api_key", "")),
        "openai_api_key": _mask_key_lines(db.get_setting("openai_api_key", "")),
        "anthropic_api_key": _mask_key_lines(db.get_setting("anthropic_api_key", "")),
        "mistral_api_key": _mask_key_lines(db.get_setting("mistral_api_key", "")),
        "cohere_api_key": _mask_key_lines(db.get_setting("cohere_api_key", "")),
        "cloudflare_api_token": _mask_key_lines(db.get_setting("cloudflare_api_token", "")),
        "cloudflare_account_id": db.get_setting("cloudflare_account_id", ""),
        "cloudflare_model": ai_support.resolve_cloudflare_model(db),
    }


@app.post("/api/settings/ai-support")
def api_set_ai_support_settings(body: AiSupportSettingsBody, admin=Depends(require_permission("settings"))):
    if body.provider is not None and body.provider not in ai_support.PROVIDER_LABELS:
        raise HTTPException(400, tr("مسیر انتخاب مدل نامعتبر است."))
    if body.enabled is not None:
        db.set_setting("ai_support_enabled", "1" if body.enabled else "0")
    if body.stream_enabled is not None:
        db.set_setting("ai_stream_enabled", "1" if body.stream_enabled else "0")
    if body.provider is not None:
        db.set_setting("ai_provider", body.provider)
    if body.gemini_model:
        db.set_setting("gemini_model", body.gemini_model)
    if body.groq_model:
        db.set_setting("groq_model", body.groq_model)
    if body.openrouter_model:
        db.set_setting("openrouter_model", body.openrouter_model)
    if body.openai_model.strip():
        db.set_setting("openai_model", body.openai_model.strip())
    if body.anthropic_model.strip():
        db.set_setting("anthropic_model", body.anthropic_model.strip())
    for field, setting_key in (
        ("gemini_api_key", "gemini_api_key"),
        ("groq_api_key", "groq_api_key"),
        ("openrouter_api_key", "openrouter_api_key"),
        ("openai_api_key", "openai_api_key"),
        ("anthropic_api_key", "anthropic_api_key"),
        ("mistral_api_key", "mistral_api_key"),
        ("cohere_api_key", "cohere_api_key"),
        ("cloudflare_api_token", "cloudflare_api_token"),
    ):
        raw = getattr(body, field)
        current_masked = _mask_key_lines(db.get_setting(setting_key, ""))
        if raw.strip() == current_masked.strip():
            continue  # دست‌نخورده مانده؛ کلید تغییر نکند
        db.set_setting(setting_key, "\n".join(ai_support._split_keys(raw)))
    if body.cloudflare_account_id is not None:
        db.set_setting("cloudflare_account_id", body.cloudflare_account_id.strip())
    if body.cloudflare_model is not None and body.cloudflare_model.strip():
        cf_model = body.cloudflare_model.strip()
        if len(cf_model) > 120 or any(ch.isspace() for ch in cf_model) or not cf_model.startswith(("@cf/", "@hf/")):
            raise HTTPException(400, tr("نام مدل Workers AI نامعتبر است."))
        db.set_setting("cloudflare_model", cf_model)
    db.log_admin_action(admin["id"], "ai_support_settings_change", f"تنظیمات دستیار هوشمند تغییر کرد (پنل وب - {admin['username']}).")
    return {"ok": True}


class AiCustomProviderBody(BaseModel):
    name: str = ""
    base_url: str = ""
    model: str = ""
    api_key: str = ""


def _custom_provider_view(row: dict) -> dict:
    return {
        "id": row["id"], "name": row["name"], "base_url": row["base_url"],
        "model": row["model"], "api_key": _mask_key_lines(row["api_key"]),
    }


@app.get("/api/ai-providers")
def api_list_ai_providers(admin=Depends(require_permission("settings"))):
    return [_custom_provider_view(r) for r in ai_support.custom_providers(db)]


@app.post("/api/ai-providers")
async def api_add_ai_provider(body: AiCustomProviderBody, admin=Depends(require_permission("settings"))):
    name, model = body.name.strip(), body.model.strip()
    if not name or not body.api_key.strip():
        raise HTTPException(400, tr("نام و کلید API الزامی هستند."))
    if not model:
        discovered = await ai_support.discover_openai_compatible_models(body.base_url, ai_support._split_keys(body.api_key)[0])
        if discovered:
            model = discovered[0][0]
        else:
            raise HTTPException(400, tr("مدل پیدا نشد؛ دریافت خودکار مدل ناموفق بود و باید مدل را دستی وارد کنید."))
    if not ai_support.normalize_chat_url(body.base_url):
        raise HTTPException(400, tr("آدرس API باید با http:// یا https:// شروع شود."))
    rows = ai_support.custom_providers(db)
    if len(rows) >= 10:
        raise HTTPException(400, tr("حداکثر ۱۰ ارائه‌دهنده سفارشی مجاز است."))
    slug = re.sub(r"[^a-z0-9_-]+", "-", name.lower()).strip("-")[:24] or "provider"
    taken = {r["id"] for r in rows}
    pid, n = slug, 2
    while pid in taken:
        pid = f"{slug}-{n}"
        n += 1
    rows.append({
        "id": pid, "name": name, "base_url": body.base_url.strip(), "model": model,
        "api_key": "\n".join(ai_support._split_keys(body.api_key)),
    })
    ai_support.save_custom_providers(db, rows)
    db.log_admin_action(admin["id"], "ai_provider_add", f"ارائه‌دهنده هوش مصنوعی سفارشی اضافه شد: {name} (پنل وب - {admin['username']}).")
    return {"ok": True, "id": pid}


@app.put("/api/ai-providers/{provider_id}")
def api_update_ai_provider(provider_id: str, body: AiCustomProviderBody, admin=Depends(require_permission("settings"))):
    rows = ai_support.custom_providers(db)
    row = next((r for r in rows if r["id"] == provider_id), None)
    if not row:
        raise HTTPException(404, tr("یافت نشد."))
    if body.name.strip():
        row["name"] = body.name.strip()
    if body.base_url.strip():
        if not ai_support.normalize_chat_url(body.base_url):
            raise HTTPException(400, tr("آدرس API باید با http:// یا https:// شروع شود."))
        row["base_url"] = body.base_url.strip()
    if body.model.strip():
        row["model"] = body.model.strip()
    if body.api_key.strip() and body.api_key.strip() != _mask_key_lines(row["api_key"]).strip():
        row["api_key"] = "\n".join(ai_support._split_keys(body.api_key))
    ai_support.save_custom_providers(db, rows)
    db.log_admin_action(admin["id"], "ai_provider_edit", f"ارائه‌دهنده هوش مصنوعی سفارشی ویرایش شد: {row['name']} (پنل وب - {admin['username']}).")
    return {"ok": True}


@app.delete("/api/ai-providers/{provider_id}")
def api_delete_ai_provider(provider_id: str, admin=Depends(require_permission("settings"))):
    rows = ai_support.custom_providers(db)
    if not any(r["id"] == provider_id for r in rows):
        raise HTTPException(404, tr("یافت نشد."))
    ai_support.save_custom_providers(db, [r for r in rows if r["id"] != provider_id])
    db.log_admin_action(admin["id"], "ai_provider_delete", f"ارائه‌دهنده هوش مصنوعی سفارشی حذف شد: {provider_id} (پنل وب - {admin['username']}).")
    return {"ok": True}


class AiModelDiscoveryBody(BaseModel):
    base_url: str = ""
    api_key: str = ""


@app.get("/api/settings/ai-support/models/{provider}")
async def api_discover_builtin_ai_models(provider: str, admin=Depends(require_permission("settings"))):
    allowed = {"gemini", "groq", "openrouter", "openai", "anthropic"}
    if provider not in allowed:
        raise HTTPException(400, tr("ارائه‌دهنده نامعتبر است."))
    rows = await ai_support.discover_provider_models(db, provider, force=True)
    return {"ok": bool(rows), "models": [{"id": m, "label": l} for m, l in rows]}


@app.post("/api/ai-providers/discover")
async def api_discover_ai_provider(body: AiModelDiscoveryBody, admin=Depends(require_permission("settings"))):
    keys = ai_support._split_keys(body.api_key)
    if not ai_support.normalize_base_url(body.base_url) or not keys:
        raise HTTPException(400, tr("آدرس API و کلید API الزامی هستند."))
    rows = await ai_support.discover_openai_compatible_models(body.base_url, keys[0], force=True)
    return {"ok": bool(rows), "models": [{"id": m, "label": l} for m, l in rows]}


@app.post("/api/ai-providers/{provider_id}/discover")
async def api_discover_saved_ai_provider(provider_id: str, admin=Depends(require_permission("settings"))):
    provider = ai_support.CUSTOM_PREFIX + provider_id
    entry = ai_support._custom_entry(db, provider)
    if not entry or not entry.get("keys"):
        raise HTTPException(404, tr("ارائه‌دهنده یا کلید API پیدا نشد."))
    rows = await ai_support.discover_provider_models(db, provider, force=True)
    return {"ok": bool(rows), "models": [{"id": m, "label": l} for m, l in rows]}


@app.post("/api/ai-providers/{provider_id}/test")
async def api_test_ai_provider(provider_id: str, admin=Depends(require_permission("settings"))):
    provider = ai_support.CUSTOM_PREFIX + provider_id
    keys = ai_support.resolve_provider_keys(db, provider)
    url = ai_support.resolve_provider_url(db, provider)
    model = ai_support.resolve_provider_model(db, provider)
    if not keys or not url or not model:
        raise HTTPException(404, tr("یافت نشد."))
    try:
        data = await ai_support._openai_chat(provider, keys[0], model, [{"role": "user", "content": "ping"}], [], url)
    except Exception as exc:
        raise HTTPException(502, str(exc)[:300])
    reply = (((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
    return {"ok": True, "reply": reply[:200]}


class AiFaqItemBody(BaseModel):
    question: str
    answer: str


@app.get("/api/ai-faq")
def api_list_ai_faq(admin=Depends(require_permission("settings"))):
    return [dict(row) for row in db.get_ai_faq_items()]


@app.post("/api/ai-faq")
def api_add_ai_faq(body: AiFaqItemBody, admin=Depends(require_permission("settings"))):
    question, answer = body.question.strip(), body.answer.strip()
    if not question or not answer:
        raise HTTPException(400, tr("سوال و جواب نمی‌توانند خالی باشند."))
    item_id = db.add_ai_faq_item(question, answer)
    db.log_admin_action(admin["id"], "ai_faq_add", f"سوال متداول دستیار اضافه شد (پنل وب - {admin['username']}).")
    return {"id": item_id, "ok": True}


@app.delete("/api/ai-faq/{item_id}")
def api_delete_ai_faq(item_id: int, admin=Depends(require_permission("settings"))):
    if not db.get_ai_faq_item(item_id):
        raise HTTPException(404, tr("یافت نشد."))
    db.delete_ai_faq_item(item_id)
    db.log_admin_action(admin["id"], "ai_faq_delete", f"سوال متداول دستیار حذف شد (پنل وب - {admin['username']}).")
    return {"ok": True}


class AssistantChatBody(BaseModel):
    text: str
    tab: Optional[str] = None
    nav: Optional[list] = None


class AssistantConfirmBody(BaseModel):
    token: str


async def _assistant_execute(action: str, admin: dict, p: dict):
    async def call(fn, *args, **kwargs):
        if asyncio.iscoroutinefunction(fn):
            return await fn(*args, **kwargs)
        return await asyncio.to_thread(fn, *args, **kwargs)

    if action == "block_user":
        return await call(api_block_user, p["tg_id"], admin=admin)
    if action == "unblock_user":
        return await call(api_unblock_user, p["tg_id"], admin=admin)
    if action == "adjust_wallet":
        return await call(api_adjust_wallet, p["tg_id"], WalletAdjustBody(delta=p["delta"]), admin=admin)
    if action == "message_user":
        return await call(api_message_user, p["tg_id"], UserMessageBody(text=p["text"]), admin=admin)
    if action == "approve_order":
        return await call(api_approve_order, p["order_id"], admin=admin)
    if action == "reject_order":
        return await call(api_reject_order, p["order_id"], admin=admin)
    if action == "approve_topup":
        return await call(api_approve_topup, p["topup_id"], admin=admin)
    if action == "reject_topup":
        return await call(api_reject_topup, p["topup_id"], admin=admin)
    if action == "toggle_product":
        return await call(api_toggle_product, p["product_id"], admin=admin)
    if action == "toggle_discount":
        return await call(api_toggle_discount, p["code_id"], admin=admin)
    if action == "create_discount":
        return await call(api_add_discount, DiscountBody(**p), admin=admin)
    if action == "toggle_panel_server":
        return await call(api_toggle_panel_server, p["server_id"], admin=admin)
    raise HTTPException(400, tr("اکشن نامعتبر است."))


@app.post("/api/assistant/chat")
async def api_assistant_chat(body: AssistantChatBody, admin=Depends(get_current_admin)):
    return await web_assistant.chat(db, admin, body.text, body.tab, body.nav)


@app.post("/api/assistant/reset")
async def api_assistant_reset(admin=Depends(get_current_admin)):
    web_assistant.reset(admin)
    return {"ok": True}


@app.post("/api/assistant/confirm")
async def api_assistant_confirm(body: AssistantConfirmBody, admin=Depends(get_current_admin)):
    taken = web_assistant.take_pending(admin, body.token)
    if not taken:
        raise HTTPException(400, tr("این درخواست منقضی شده یا قبلاً استفاده شده است."))
    action, params, label = taken
    await _assistant_execute(action, admin, params)
    await asyncio.to_thread(
        db.log_admin_action, admin["id"], "assistant_action",
        f"{label} (دستیار هوشمند پنل وب - {admin['username']})",
    )
    return {"ok": True, "label": label}


@app.get("/api/dashboard/servers-map")
async def api_dashboard_servers_map(refresh: bool = False, admin=Depends(get_current_admin)):
    link = (await asyncio.to_thread(db.get_setting, "master_sub_link", "")).strip()
    if not link:
        return {"ok": False, "error": "no_link"}
    return await geo_scan.scan_subscription(link, force_refresh=refresh)


@app.get("/api/dashboard/world-map")
async def api_dashboard_world_map(refresh: bool = False, admin=Depends(get_current_admin)):
    """خطوط ساحلی زمین برای پس‌زمینه‌ی نقشه — از خودِ سرور پنل serve می‌شود
    تا مرورگر ادمین دیگر لازم نباشد مستقیماً به CDNهای خارجی وصل شود."""
    return await world_map.get_world_map(force_refresh=refresh)


# ------------------------------------------------------------------ system --


@app.get("/api/system/stats")
def api_system_stats(admin=Depends(require_main_tenant)):
    """وضعیت لحظه‌ای منابع سرور (CPU / RAM / دیسک) - چون این منابع بین همه‌ی
    بات‌های میزبانی‌شده روی این سرور مشترک است، فقط در پنل بات اصلی نشان
    داده می‌شود (نه به نماینده‌ها)."""
    try:
        import psutil
    except ImportError:
        raise HTTPException(500, tr("psutil نصب نیست. دستور: pip install psutil"))

    cpu_percent = psutil.cpu_percent(interval=0.3)
    cpu_count = psutil.cpu_count(logical=True) or 1

    mem = psutil.virtual_memory()
    disk = psutil.disk_usage("/")

    try:
        load1, load5, load15 = os.getloadavg()
    except (OSError, AttributeError):
        load1 = load5 = load15 = None

    return {
        "cpu": {
            "percent": round(cpu_percent, 1),
            "cores": cpu_count,
            "load1": load1, "load5": load5, "load15": load15,
        },
        "ram": {
            "percent": round(mem.percent, 1),
            "used_gb": round(mem.used / (1024 ** 3), 1),
            "total_gb": round(mem.total / (1024 ** 3), 1),
        },
        "disk": {
            "percent": round(disk.percent, 1),
            "used_gb": round(disk.used / (1024 ** 3), 1),
            "total_gb": round(disk.total / (1024 ** 3), 1),
        },
    }


@app.get("/api/system/jobs")
def api_system_jobs(admin=Depends(require_permission("system"))):
    """وضعیت فقط‌خواندنیِ آخرین اجرای یادآوری‌های تمدید/حجم + وضعیت لحظه‌ای موجودی محصولات.
    زمان‌بندی این‌ها هاردکد است (renewal_reminder_loop در پردازش بات) و از اینجا قابل تغییر نیست."""
    return {
        "renewal": {
            "last_run": db.get_setting(STATUS_KEY_LAST_RUN, "") or None,
            "last_date_sent": int(db.get_setting(STATUS_KEY_LAST_DATE_SENT, "0") or 0),
            "last_volume_sent": int(db.get_setting(STATUS_KEY_LAST_VOLUME_SENT, "0") or 0),
        },
        "stock": db.get_low_stock_overview(),
    }


# -------------------------------------------------------------------- cron --


@app.get("/api/cron/status")
def api_cron_status(admin=Depends(require_permission("system")), _m=Depends(require_main_tenant)):
    """نتیجه‌ی آخرین اجرای کرون ساعتی (چک همه‌ی سیستم‌ها)؛ فقط‌خواندنی."""
    import cron_checks
    state = cron_checks.load_state(db)
    request = db.get_setting(cron_checks.REQUEST_KEY, "") or ""
    state["requested"] = bool(request) and request != state.get("handled_request", "")
    return state


@app.post("/api/cron/run")
def api_cron_run(admin=Depends(require_permission("system")), _m=Depends(require_main_tenant)):
    """درخواست اجرای فوری؛ حلقه‌ی کرون در پردازش بات ظرف چند ثانیه آن را اجرا می‌کند."""
    import cron_checks
    cron_checks.request_run(db)
    return {"ok": True}


# ------------------------------------------------------------------ backup --

@app.get("/api/system/backup/status")
def api_backup_status(admin=Depends(require_permission("system"))):
    """آخرین وضعیت بکاپ‌ها؛ فقط‌خواندنی، برای نمایش در پنل."""
    backup_dir = _backup_dir()
    if not os.path.isdir(backup_dir):
        return {"last_backup_at": None, "last_backup_size_mb": None, "count": 0}
    files = sorted(
        (f for f in os.listdir(backup_dir) if f.endswith(".db") and not f.startswith("pre_restore_")),
    )
    if not files:
        return {"last_backup_at": None, "last_backup_size_mb": None, "count": 0}
    last_path = os.path.join(backup_dir, files[-1])
    return {
        "last_backup_at": db.get_setting("_job_backup_last_at", "") or None,
        "last_backup_size_mb": round(os.path.getsize(last_path) / (1024 * 1024), 1),
        "count": len(files),
    }


@app.post("/api/system/backup/create")
async def api_backup_create(admin=Depends(require_permission("backup"))):
    """یک بکاپ فوری می‌سازد و به همه‌ی ادمین‌های تلگرامی همین بات ارسال می‌کند."""
    tenant = _current_tenant.get()
    backup_path = await asyncio.to_thread(create_backup, tenant.db_path, _backup_dir(), 14)
    if not backup_path:
        raise HTTPException(404, tr("فایل دیتابیس پیدا نشد."))

    size_mb = round(os.path.getsize(backup_path) / (1024 * 1024), 1)
    caption = f"🗄 بکاپ فوری دیتابیس (پنل وب - {admin['username']})"

    sent, failed = 0, 0
    for admin_tg_id in (await asyncio.to_thread(db.list_admins)):
        with telegram_parts(backup_path) as parts:
            ok = True
            for part, note in parts:
                ok = ok and await tg_send_document(_bot_token(), admin_tg_id, part, caption + note)
        sent += 1 if ok else 0
        failed += 0 if ok else 1

    (await asyncio.to_thread(db.set_setting, "_job_backup_last_at", datetime.now().isoformat()))
    (await asyncio.to_thread(db.log_admin_action, 
        admin["id"], "backup_create",
        f"بکاپ فوری ساخته شد ({os.path.basename(backup_path)}, {size_mb} مگابایت) — ارسال به {sent} ادمین "
        f"(پنل وب - {admin['username']})",
    ))
    return {"ok": True, "filename": os.path.basename(backup_path), "size_mb": size_mb, "sent": sent, "failed": failed}


@app.post("/api/system/backup/restore")
async def api_backup_restore(
    file: UploadFile = File(...), confirm_phrase: str = Form(""), admin=Depends(require_owner)
):
    """جایگزینی کامل دیتابیس با فایل بکاپ آپلودشده. چون این کار overwrite کامل و
    غیرقابل‌برگشت (به‌جز با بکاپ دیگر) است، علاوه بر تاییدیه‌ی دوگانه‌ی فرانت‌اند،
    سمت سرور هم عبارت تاییدی «RESTORE» را الزامی می‌کند."""
    if confirm_phrase.strip().upper() != "RESTORE":
        raise HTTPException(400, tr("برای تایید بازیابی، عبارت RESTORE را دقیقاً وارد کن."))
    if not file.filename or not file.filename.lower().endswith((".db", ".sqlite", ".sqlite3")):
        raise HTTPException(400, tr("فایل باید پسوند .db یا .sqlite داشته باشد."))

    tmp_dir = tempfile.mkdtemp(prefix="restore_")
    tmp_path = os.path.join(tmp_dir, "uploaded.db")
    content = await file.read()
    with open(tmp_path, "wb") as f:
        f.write(content)

    if not is_valid_sqlite_db(tmp_path):
        os.remove(tmp_path)
        os.rmdir(tmp_dir)
        raise HTTPException(400, tr("این فایل یک دیتابیس sqlite معتبر نیست."))

    try:
        pre_restore_path = await asyncio.to_thread(restore_backup, db, _current_tenant.get().db_path, tmp_path)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(500, tr(f"بازیابی ناموفق بود: {e}"))
    finally:
        try:
            os.remove(tmp_path)
            os.rmdir(tmp_dir)
        except OSError:
            pass

    (await asyncio.to_thread(db.log_admin_action, 
        admin["id"], "backup_restore",
        f"دیتابیس از فایل آپلودی بازیابی شد؛ نسخه‌ی قبلی: {os.path.basename(pre_restore_path)} "
        f"(پنل وب - {admin['username']})",
    ))
    return {"ok": True, "pre_restore_backup": os.path.basename(pre_restore_path)}


@app.post("/api/system/factory-reset")
async def api_factory_reset(confirm_phrase: str = Form(""), admin=Depends(require_owner)):
    """بازگشت این بات (اصلی یا نمایندگی) به وضعیت روز اول نصب: همه‌ی داده‌ی
    فروشگاه پاک می‌شود، فقط خودِ owner باقی می‌ماند. غیرقابل‌بازگشت به‌جز از
    روی بکاپ؛ به همین دلیل یک بکاپ ایمنی خودکار قبل از پاک‌سازی گرفته می‌شود
    و سمت سرور هم عبارت تاییدی الزامی است."""
    if confirm_phrase.strip().upper() != "RESET":
        raise HTTPException(400, tr("برای تایید بازگشت به حالت کارخانه، عبارت RESET را دقیقاً وارد کن."))

    tenant = _current_tenant.get()
    safety_backup = await asyncio.to_thread(create_backup, tenant.db_path, _backup_dir(), 14)

    await asyncio.to_thread(db.factory_reset)

    (await asyncio.to_thread(db.log_admin_action,
        admin["id"], "factory_reset",
        f"بازگشت کامل به حالت کارخانه (روز اول نصب)؛ بکاپ ایمنی قبل از پاک‌سازی: "
        f"{os.path.basename(safety_backup) if safety_backup else 'ناموفق'} (پنل وب - {admin['username']})",
    ))
    return {
        "ok": True,
        "safety_backup": os.path.basename(safety_backup) if safety_backup else None,
    }


# ------------------------------------------------------------------ orders --


@app.get("/api/orders")
def api_orders(status: str = "pending", q: str = "", product_id: Optional[int] = None, date_from: str = "", date_to: str = "", admin=Depends(get_current_admin)):
    if any((q.strip(), product_id is not None, date_from.strip(), date_to.strip())):
        rows = db.search_orders(status=status, query=q, product_id=product_id, date_from=date_from, date_to=date_to)
    else:
        rows = db.get_orders_awaiting_review() if status == "pending" else db.get_orders_by_status(status)
    out = []
    for o in rows:
        o = dict(o)
        product = row_to_dict(db.get_product(o["product_id"])) if o["product_id"] else None
        user = row_to_dict(db.get_user(o["user_id"]))
        o["product_name"] = product["name"] if product else ("ساخت کانفیگ شخصی" if o.get("is_custom_config") else "-")
        o["username"] = user["username"] if user else None
        survey = db.get_order_survey_by_order(o["id"]) if o.get("status") == "approved" else None
        o["survey_sent"] = bool(survey)
        o["survey_rating"] = survey["rating"] if survey else None
        out.append(o)
    return out


@app.get("/api/orders/{order_id}/receipt")
async def api_order_receipt(order_id: int, admin=Depends(get_current_admin)):
    order = (await asyncio.to_thread(db.get_order, order_id))
    if not order or not order["receipt_file_id"]:
        raise HTTPException(404, tr("رسیدی برای این سفارش ثبت نشده است."))
    result = await fetch_telegram_file(_bot_token(), order["receipt_file_id"])
    if not result:
        raise HTTPException(502, tr("دریافت رسید از تلگرام ناموفق بود."))
    content, content_type = result
    return Response(content=content, media_type=content_type)


@app.get("/api/orders/{order_id}/full")
async def api_order_full(order_id: int, admin=Depends(get_current_admin)):
    """جزئیات یک سفارش برای صفحه‌ی جزئیات اپ موبایل (detail_source).

    عمداً کل سطر خام دیتابیس برگردانده نمی‌شود: صفحه‌ی جزئیات اپ (DetailScreen)
    هر فیلد primitive که این endpoint برگرداند را (به‌جز چندتای معدود در
    HIDDEN_DETAIL_KEYS سمت اپ) مستقیم به‌صورت یک ردیف نشان می‌دهد؛ سطر خام
    سفارش پر از فیلدهای داخلی/فنی (توکن بات نمایندگی، جزئیات تمدید، فلگ‌های
    ساخت کانفیگ شخصی/نمایندگی و...) بود که هیچ‌کدام برای بررسی و تایید/رد یک
    سفارش به کار ادمین نمی‌آید و فقط صفحه را شلوغ می‌کرد. اینجا فقط همان
    فیلدهایی که واقعاً برای این کار لازم است ساخته و برگردانده می‌شود."""
    order = (await asyncio.to_thread(db.get_order, order_id))
    if not order:
        raise HTTPException(404, tr("سفارش یافت نشد."))
    o = dict(order)
    product = row_to_dict(db.get_product(o["product_id"])) if o.get("product_id") else None
    user = row_to_dict(db.get_user(o["user_id"])) if o.get("user_id") else None
    result = {
        "status": o.get("status"),
        "quantity": o.get("quantity"),
        "amount": o.get("final_price"),
        "username": (user or {}).get("username"),
        "full_name": (user or {}).get("full_name"),
        "created_at": o.get("created_at"),
        "has_receipt": bool(o.get("receipt_file_id")),
    }
    # سفارش تمدید سرویس با سفارش خرید عادی/کانفیگ شخصی فرق دارد: product_id
    # آن سنتینل ۰ است (محصول واقعی ندارد)، پس جزئیاتش باید از ستون‌های
    # renewal_* خودِ سفارش ساخته شود - وگرنه (باگ قبلی) اینجا فقط "-" نشان
    # داده می‌شد و معلوم نبود اصلاً سفارش تمدید است یا برای کدام سرویس.
    if o.get("is_renewal"):
        mode_label = _RENEW_MODE_LABEL.get(o.get("renewal_mode"), o.get("renewal_mode") or "-")
        target_label = {"custom": "کانفیگ شخصی", "node": "سرویس نودی", "bank": "کانفیگ بانک (استخر)"}.get(o.get("renewal_target_kind"), "سرویس")
        result["product_name"] = f"🔄 {mode_label}"
        result["renewal_target"] = f"{target_label} #{o.get('renewal_target_id')}"
        if o.get("renewal_add_volume_gb"):
            result["renewal_add_volume_gb"] = f"{o['renewal_add_volume_gb']} گیگابایت"
        if o.get("renewal_add_days"):
            result["renewal_add_days"] = f"{o['renewal_add_days']} روز"
    else:
        result["product_name"] = product["name"] if product else ("ساخت کانفیگ شخصی" if o.get("is_custom_config") else "-")
    return result


SURVEY_ERRORS = {
    "not_found": "سفارش یافت نشد.",
    "not_approved": "نظرسنجی فقط برای سفارش‌های تایید‌شده ارسال می‌شود.",
    "answered": "کاربر قبلاً به نظرسنجی این سفارش پاسخ داده است.",
}


@app.post("/api/orders/{order_id}/survey")
async def api_send_order_survey(order_id: int, admin=Depends(require_permission("orders"))):
    result = await asyncio.to_thread(db.create_order_survey, order_id, admin["id"])
    if not result["ok"]:
        raise HTTPException(400, SURVEY_ERRORS.get(result["reason"], tr("ارسال نظرسنجی ممکن نیست.")))
    survey_id = result["survey_id"]
    markup = {"inline_keyboard": [[{"text": f"{n}⭐", "callback_data": f"svy:{survey_id}:{n}"} for n in range(1, 6)]]}
    text = f"🗳 نظرسنجی\n\nکیفیت سرویس سفارش #{order_id} را چطور ارزیابی می‌کنی؟\n(۱ = ضعیف تا ۵ = عالی)"
    if not await tg_send(_bot_token(), result["user_id"], text, reply_markup=markup):
        raise HTTPException(502, tr("ارسال پیام به کاربر ناموفق بود (شاید بات را بلاک کرده)."))
    (await asyncio.to_thread(db.log_admin_action,
        admin["id"], "order_survey_send", f"سفارش #{order_id} | کاربر {result['user_id']} (پنل وب - {admin['username']})",
        "order", order_id,
    ))
    return {"ok": True}


@app.get("/api/order-surveys/summary")
def api_order_survey_summary(admin=Depends(get_current_admin)):
    return db.get_survey_summary()


@app.get("/api/orders/{order_id}/receipt-base64")
async def api_order_receipt_base64(order_id: int, admin=Depends(get_current_admin)):
    """نسخه‌ی JSON/base64 رسید، مخصوص اپ موبایل (که به‌جای کوکی از Bearer
    توکن استفاده می‌کند و نمی‌تواند مستقیماً از یک <img src> با هدر سفارشی
    عکس بارگذاری کند)."""
    order = (await asyncio.to_thread(db.get_order, order_id))
    if not order or not order["receipt_file_id"]:
        raise HTTPException(404, tr("رسیدی برای این سفارش ثبت نشده است."))
    result = await fetch_telegram_file(_bot_token(), order["receipt_file_id"])
    if not result:
        raise HTTPException(502, tr("دریافت رسید از تلگرام ناموفق بود."))
    content, content_type = result
    return {"content_type": content_type, "data_base64": base64.b64encode(content).decode("ascii")}


async def _sync_review_message_in_group(kind: str, row, outcome: str, admin) -> None:
    """وقتی رسید از «پنل وب» تایید/رد می‌شود، پیام همان رسید در گروه مدیریت هم به‌روز می‌شود:
    دکمه‌های تایید/رد برداشته می‌شوند (مثل تایید از داخل ربات) و زیر پیام نتیجه و نام مدیر درج می‌شود.
    best-effort است؛ خطای تلگرام هرگز نتیجه‌ی تایید/رد را خراب نمی‌کند.
    kind: order | topup؛ outcome: approved | rejected | fake"""
    try:
        chat_id = row["admin_chat_id"] if "admin_chat_id" in row.keys() else None
        message_id = row["admin_message_id"] if "admin_message_id" in row.keys() else None
        if not chat_id or not message_id:
            return
        token = _bot_token()
        label = {"approved": "✅ تایید شد", "rejected": "❌ رد شد", "fake": "🚫 فیش فیک؛ رد شد و کاربر بلاک شد"}[outcome]
        what = "سفارش" if kind == "order" else "شارژ"
        user_id = row["user_id"]
        quick = [[
            {"text": "👤 پروفایل", "callback_data": f"qa_profile:{user_id}"},
            {"text": "🚫 بلاک", "callback_data": f"qa_block:{user_id}"},
            {"text": "✉️ پیام", "callback_data": f"qa_msg:{user_id}"},
        ]]
        await report_router._raw_api(token, "editMessageReplyMarkup", {
            "chat_id": chat_id, "message_id": message_id, "reply_markup": {"inline_keyboard": quick},
        })
        await report_router._raw_api(token, "sendMessage", {
            "chat_id": chat_id, "reply_to_message_id": message_id, "allow_sending_without_reply": True,
            "disable_notification": True,
            "text": f"{label} — {what} #{row['id']}\n👤 توسط {admin['username']} (پنل وب)",
        })
    except Exception:
        logger.warning("به‌روزرسانی پیام %s #%s در گروه مدیریت ناموفق بود.", kind, row["id"] if row else "?", exc_info=True)


@app.post("/api/orders/{order_id}/approve")
async def api_approve_order(order_id: int, admin=Depends(require_permission("orders"))):
    result = await _approve_order_core(order_id, admin)
    order = await asyncio.to_thread(db.get_order, order_id)
    if order:
        await _sync_review_message_in_group("order", order, "approved", admin)
    return result


async def _approve_order_core(order_id: int, admin):
    order = (await asyncio.to_thread(db.get_order, order_id))
    if not order or order["status"] != "pending":
        raise HTTPException(400, tr("سفارش یافت نشد یا قبلاً بررسی شده."))
    if order["is_cart"]:
        import payment_delivery
        bot = premium_emoji.new_bot(_bot_token(), db)
        try:
            message = await payment_delivery.finalize_paid_order(db, bot, order_id)
        finally:
            await bot.session.close()
        await asyncio.to_thread(db.log_admin_action, admin["id"], "order_approve",
                                f"سبد خرید #{order_id} | مبلغ: {order['final_price']:,} (پنل وب - {admin['username']})",
                                "order", order_id)
        return {"ok": True, "message": message}
    if not (await asyncio.to_thread(db.claim_order, order_id)):
        raise HTTPException(400, tr("سفارش یافت نشد یا قبلاً بررسی شده."))

    if order["is_renewal"]:
        try:
            result_text = await execute_renewal(db, order)
        except RenewalError as e:
            await asyncio.to_thread(db.release_order_claim, order_id)
            raise HTTPException(400, tr(f"تمدید ناموفق بود: {e}"))
        except Exception:
            logger.exception("خطای غیرمنتظره در execute_renewal برای سفارش تمدید #%s (پنل وب)", order_id)
            await asyncio.to_thread(db.release_order_claim, order_id)
            raise HTTPException(400, tr("خطای غیرمنتظره‌ای در تمدید رخ داد. سفارش برای بررسی دوباره آزاد شد؛ لاگ سرور را بررسی کن."))
        (await asyncio.to_thread(db.approve_renewal_order, order_id))
        (await asyncio.to_thread(db.log_admin_action,
            admin["id"], "renewal_approve",
            f"سفارش تمدید #{order_id} | کاربر {order['user_id']} | مبلغ: {order['final_price']:,} (پنل وب - {admin['username']})",
            "order", order_id,
        ))
        await notify_user(order["user_id"], result_text)
        return {"ok": True}

    if order["is_custom_config"]:
        server = (await asyncio.to_thread(db.get_panel_server, order["custom_panel_server_id"]))
        if not server or not server["is_active"]:
            await asyncio.to_thread(db.release_order_claim, order_id)
            raise HTTPException(400, tr("سرور پنل مربوطه یافت نشد یا غیرفعال است."))

        try:
            provider = get_provider(server)
            from reseller_auto_provision import reseller_volume_charge
            with reseller_volume_charge(db, order["custom_volume_gb"], f"کانفیگ شخصی - سفارش #{order_id}"):
                result = await provider.create_user(
                    username=order["custom_username"],
                    volume_gb=order["custom_volume_gb"],
                    duration_days=(await asyncio.to_thread(db.get_custom_config_settings))["duration_days"],
                )
        except PanelUsernameTakenError:
            await asyncio.to_thread(db.release_order_claim, order_id)
            raise HTTPException(400, tr("این نام کاربری روی پنل تکراری است؛ از کاربر بخواه نام دیگری انتخاب کند."))
        except PanelError as e:
            await asyncio.to_thread(db.release_order_claim, order_id)
            raise HTTPException(400, tr(f"خطا در ارتباط با پنل: {e}"))

        (await asyncio.to_thread(db.approve_custom_config_order, order_id))
        (await asyncio.to_thread(db.add_custom_config, 
            user_id=order["user_id"],
            panel_server_id=server["id"],
            username=result.username,
            volume_gb=order["custom_volume_gb"],
            duration_days=db.get_custom_config_settings()["duration_days"],
            subscription_url=result.subscription_url,
            order_id=order_id,
        ))
        (await asyncio.to_thread(db.log_admin_action, 
            admin["id"], "order_approve",
            f"سفارش شخصی #{order_id} | کاربر {order['user_id']} | یوزرنیم «{result.username}» | "
            f"{order['custom_volume_gb']} گیگ | مبلغ: {order['final_price']:,} (پنل وب - {admin['username']})",
            "order", order_id,
        ))
        await notify_user(order["user_id"], "✅ کانفیگ شخصی شما ساخته شد!")
        asyncio.create_task(deliver_config_to_user_web(
            order["user_id"], "کانفیگ شخصی", result.subscription_url,
            final_price=order["final_price"], order_id=order_id, db=db, bot_token=_bot_token(),
        ))
        return {"ok": True}

    product = (await asyncio.to_thread(db.get_product, order["product_id"]))
    quantity = order["quantity"] or 1

    if product and product["is_auto_provision"]:
        try:
            if product["provision_server_id"] or product["provision_ssh_node_id"]:
                results = await provision_direct(db, product, quantity, user_id=order["user_id"], order_id=order_id)
            else:
                results = await provision_auto_config(db, product, quantity, user_id=order["user_id"], order_id=order_id)
        except (ProvisionError, DirectProvisionError) as e:
            await asyncio.to_thread(db.release_order_claim, order_id)
            raise HTTPException(400, str(e))
        (await asyncio.to_thread(db.approve_order_auto, order_id))
        (await asyncio.to_thread(db.log_admin_action, 
            admin["id"], "order_approve",
            f"سفارش #{order_id} (خودکار) | کاربر {order['user_id']} | محصول «{product['name']}» (پنل وب - {admin['username']})",
            "order", order_id,
        ))
        links = delivery_links(results)
        await notify_user(order["user_id"], "✅ خرید شما تایید شد!")
        asyncio.create_task(deliver_config_to_user_web(
            order["user_id"], product["name"], links,
            final_price=order["final_price"], order_id=order_id, db=db, bot_token=_bot_token(),
        ))
        return {"ok": True}

    results = (await asyncio.to_thread(db.take_unused_configs, order["product_id"], order["user_id"], quantity))
    if not results:
        await asyncio.to_thread(db.release_order_claim, order_id)
        raise HTTPException(400, tr("موجودی این محصول تمام شده است."))
    (await asyncio.to_thread(db.approve_order, order_id, [r["id"] for r in results]))
    (await asyncio.to_thread(db.log_admin_action, 
        admin["id"], "order_approve",
        f"سفارش #{order_id} | کاربر {order['user_id']} | محصول «{product['name'] if product else '---'}» (پنل وب - {admin['username']})",
        "order", order_id,
    ))
    await check_and_notify_low_stock(
        lambda aid, text: tg_send(_bot_token(), aid, text), db, order["product_id"], bot_token=_bot_token(),
    )
    (await asyncio.to_thread(db.reward_referrer_if_first_purchase, order["user_id"], order["final_price"] or (product["price"] if product else 0)))
    links = [r["link"] for r in results]
    await notify_user(order["user_id"], "✅ خرید شما تایید شد!")
    asyncio.create_task(deliver_config_to_user_web(
        order["user_id"], product["name"] if product else "", links,
        final_price=order["final_price"], order_id=order_id, db=db, bot_token=_bot_token(),
    ))
    return {"ok": True}


@app.post("/api/orders/{order_id}/fake-receipt")
async def api_fake_receipt_order(order_id: int, admin=Depends(require_permission("orders"))):
    order = (await asyncio.to_thread(db.get_order, order_id))
    if not order or order["status"] != "pending":
        raise HTTPException(400, tr("سفارش یافت نشد یا قبلاً بررسی شده."))
    result = await asyncio.to_thread(db.fake_receipt_order, order_id)
    if not result:
        raise HTTPException(400, tr("سفارش یافت نشد یا قبلاً بررسی شده."))
    await asyncio.to_thread(
        db.log_admin_action,
        admin["id"],
        "order_fake_receipt",
        f"فیش فیک سفارش #{order_id} | کاربر {order['user_id']} | {result['deleted_configs']} کانفیگ حذف شد و کاربر بلاک شد (پنل وب - {admin['username']})",
        "order", order_id,
    )
    await notify_user(
        order["user_id"],
        "🚫 فیش فیک تشخیص داده شد.\n\n"
        "⛔️ سفارش شما رد شد و حساب کاربری‌تان بلاک شد.\n"
        "در صورت اشتباه، برای بررسی موضوع با پشتیبانی تماس بگیرید.",
    )
    await _sync_review_message_in_group("order", order, "fake", admin)
    return {"ok": True, "deleted_configs": result["deleted_configs"], "blocked": True}


@app.post("/api/orders/{order_id}/reject")
async def api_reject_order(order_id: int, admin=Depends(require_permission("orders"))):
    order = (await asyncio.to_thread(db.get_order, order_id))
    if not order or order["status"] != "pending":
        raise HTTPException(400, tr("سفارش یافت نشد یا قبلاً بررسی شده."))
    if not (await asyncio.to_thread(db.reject_order, order_id, "admin")):
        raise HTTPException(400, tr("سفارش یافت نشد یا قبلاً بررسی شده."))
    (await asyncio.to_thread(db.log_admin_action, admin["id"], "order_reject", f"سفارش #{order_id} رد شد (پنل وب - {admin['username']})", "order", order_id))
    await notify_user(order["user_id"], "⛔️ سفارش شما رد شد. در صورت کسر از کیف پول، مبلغ برگشت داده شد.")
    await _sync_review_message_in_group("order", order, "rejected", admin)
    return {"ok": True}


# ------------------------------------------------------------------ topups --


@app.get("/api/topups")
def api_topups(status: str = "pending", admin=Depends(get_current_admin)):
    rows = db.get_pending_topups() if status == "pending" else db.get_topups_by_status(status)
    out = []
    for t in rows:
        t = dict(t)
        user = row_to_dict(db.get_user(t["user_id"]))
        t["username"] = user["username"] if user else None
        t["has_receipt"] = bool(t.get("receipt_file_id"))
        out.append(t)
    return out


@app.get("/api/topups/{topup_id}/receipt")
async def api_topup_receipt(topup_id: int, admin=Depends(get_current_admin)):
    topup = (await asyncio.to_thread(db.get_topup, topup_id))
    if not topup or not topup["receipt_file_id"]:
        raise HTTPException(404, tr("رسیدی برای این شارژ ثبت نشده است."))
    result = await fetch_telegram_file(_bot_token(), topup["receipt_file_id"])
    if not result:
        raise HTTPException(502, tr("دریافت رسید از تلگرام ناموفق بود."))
    content, content_type = result
    return Response(content=content, media_type=content_type)


@app.get("/api/topups/{topup_id}/full")
async def api_topup_full(topup_id: int, admin=Depends(get_current_admin)):
    """جزئیات یک درخواست شارژ کیف‌پول برای صفحه‌ی جزئیات اپ موبایل (detail_source)،
    مشابه /api/orders/{id}/full."""
    topup = (await asyncio.to_thread(db.get_topup, topup_id))
    if not topup:
        raise HTTPException(404, tr("درخواست شارژ یافت نشد."))
    t = dict(topup)
    user = row_to_dict(db.get_user(t["user_id"])) if t.get("user_id") else None
    return {
        "status": t.get("status"),
        "amount": t.get("amount"),
        "username": (user or {}).get("username"),
        "full_name": (user or {}).get("full_name"),
        "created_at": t.get("created_at"),
        "has_receipt": bool(t.get("receipt_file_id")),
    }


@app.get("/api/topups/{topup_id}/receipt-base64")
async def api_topup_receipt_base64(topup_id: int, admin=Depends(get_current_admin)):
    """نسخه‌ی JSON/base64 رسید، مخصوص اپ موبایل (مشابه /api/orders/{id}/receipt-base64)."""
    topup = (await asyncio.to_thread(db.get_topup, topup_id))
    if not topup or not topup["receipt_file_id"]:
        raise HTTPException(404, tr("رسیدی برای این شارژ ثبت نشده است."))
    result = await fetch_telegram_file(_bot_token(), topup["receipt_file_id"])
    if not result:
        raise HTTPException(502, tr("دریافت رسید از تلگرام ناموفق بود."))
    content, content_type = result
    return {"content_type": content_type, "data_base64": base64.b64encode(content).decode("ascii")}


@app.post("/api/topups/{topup_id}/approve")
async def api_approve_topup(topup_id: int, admin=Depends(require_permission("orders"))):
    topup = (await asyncio.to_thread(db.get_topup, topup_id))
    if not topup:
        raise HTTPException(404, tr("یافت نشد."))
    if not (await asyncio.to_thread(db.approve_topup, topup_id)):
        raise HTTPException(400, tr("قبلاً بررسی شده است."))
    (await asyncio.to_thread(db.log_admin_action, admin["id"], "topup_approve", f"شارژ #{topup_id} تایید شد (پنل وب - {admin['username']})", "topup", topup_id))
    await notify_user(topup["user_id"], f"✅ شارژ کیف پول شما به مبلغ {topup['amount']:,} تومان تایید شد.")
    await _sync_review_message_in_group("topup", topup, "approved", admin)
    return {"ok": True}


@app.post("/api/topups/{topup_id}/reject")
async def api_reject_topup(topup_id: int, admin=Depends(require_permission("orders"))):
    topup = (await asyncio.to_thread(db.get_topup, topup_id))
    if not topup or topup["status"] != "pending":
        raise HTTPException(400, tr("یافت نشد یا قبلاً بررسی شده."))
    if not (await asyncio.to_thread(db.reject_topup, topup_id, "admin")):
        raise HTTPException(400, tr("یافت نشد یا قبلاً بررسی شده."))
    (await asyncio.to_thread(db.log_admin_action, admin["id"], "topup_reject", f"شارژ #{topup_id} رد شد (پنل وب - {admin['username']})", "topup", topup_id))
    await notify_user(topup["user_id"], "⛔️ درخواست شارژ کیف پول شما رد شد.")
    await _sync_review_message_in_group("topup", topup, "rejected", admin)
    return {"ok": True}


# ------------------------------------------------------------------- users --


@app.get("/api/users")
def api_users(q: str = "", status: str = "all", page: int = 1, sort: str = "newest", admin=Depends(get_current_admin)):
    limit = 25
    rows, total = db.search_users(q, status, limit=limit, offset=(page - 1) * limit, sort=sort)
    items = []
    for r in rows:
        row = dict(r)
        # alias‌های زیر فقط برای فرمت لیست ساده‌ی اپ اندروید (tg_id/full_name/wallet_balance)
        # هستند؛ ستون واقعی جدول users به همان شکل هم برای صفحه‌ی جزئیات کاربر باقی می‌ماند.
        row["tg_id"] = row["telegram_id"]
        row["full_name"] = row.get("first_name") or (f"@{row['username']}" if row.get("username") else str(row["telegram_id"]))
        row["wallet_balance"] = row.get("referral_credit", 0)
        # برای اینکه چیپ‌های فیلتر وضعیت در اپ اندروید (که بعد از فچ سرور یک
        # بارِ دیگر هم لوکال چک می‌کنند) با پاسخ سرور ناسازگار نشوند.
        row["status"] = db.get_user_status(row["telegram_id"])
        # is_blocked در دیتابیس INTEGER (0/1) است؛ اینجا به bool واقعی تبدیل
        # می‌شود تا هم در JSON به‌صورت true/false برسد (نه 0/1) و هم دکمه‌ی
        # نمایش‌شرطی «مسدود/رفع مسدودی» در اپ اندروید درست کار کند.
        row["is_blocked"] = bool(row.get("is_blocked"))
        items.append(row)
    return {"items": items, "total": total, "page": page, "limit": limit}


@app.get("/api/subscriptions")
def api_subscriptions(q: str = "", kind: str = "all", status: str = "active", sort: str = "newest",
                      page: int = 1, admin=Depends(get_current_admin)):
    """لیست سراسری اشتراک‌ها (شخصی/پنل مستقیم، بانک کانفیگ و SSH) با جستجو بر اساس
    نام اشتراک، آی‌دی عددی کاربر یا یوزرنیم تلگرام. شمارنده‌ی وضعیت‌ها هم برگردانده می‌شود."""
    limit = 25
    page = max(1, int(page or 1))
    rows, total, counts = db.search_subscriptions(q, kind, status, sort, limit=limit, offset=(page - 1) * limit)
    items = []
    for r in rows:
        d = dict(r)
        items.append({
            "kind": d["kind"],
            "id": d["rid"],
            "sid": d["sid"],
            "user_id": d["user_id"],
            "user_username": d.get("user_username"),
            "user_first_name": d.get("user_first_name"),
            "user_blocked": bool(d.get("user_blocked")),
            "user_wallet": d.get("user_wallet") or 0,
            "name": d.get("name") or "",
            "raw_name": d.get("raw_name") or "",
            "volume_gb": d.get("volume_gb"),
            "duration_days": d.get("duration_days"),
            "link": d.get("link"),
            "created_at": d.get("created_at"),
            "expires_at": d.get("expires_at"),
            "state": d["state"],
            "auto_renew": bool(d.get("auto_renew")),
            "is_test": bool(d.get("is_test")),
            "extra": d.get("extra") or "",
        })
    return {"items": items, "total": total, "page": page, "limit": limit, "counts": counts}


class SubscriptionSshActionBody(BaseModel):
    action: str
    force: bool = False


@app.post("/api/subscriptions/ssh/{account_id}/action")
async def api_subscription_ssh_action(account_id: str, body: SubscriptionSshActionBody,
                                      admin=Depends(require_permission("users")),
                                      _fa=Depends(require_full_access_tenant)):
    """فعال/غیرفعال/حذف حساب SSH از صفحه‌ی اشتراک‌ها (با دسترسی «کاربران»)."""
    import ssh_service
    try:
        status = await ssh_service.account_action(db, account_id, body.action, force=bool(body.force))
    except ssh_service.SSHServiceError as exc:
        raise HTTPException(exc.status, str(exc))
    db.log_admin_action(
        admin["id"], f"ssh_account_{body.action.strip().lower()}",
        f"SSH account {account_id}" + (" (force, node unreachable)" if body.force else "") + f" (پنل وب - {admin['username']})",
        "ssh",
    )
    return {"ok": True, "account_id": account_id, "status": status}


class UserGroupBody(BaseModel):
    name: str
    description: str = ""
    rules: dict = {}


class UserGroupActionBody(BaseModel):
    action: str
    user_ids: List[int] = []
    message: str = ""
    amount: int = 0


@app.get("/api/user-groups")
def api_user_groups(admin=Depends(get_current_admin)):
    return rows_to_list(db.list_user_groups())


@app.post("/api/user-groups")
def api_create_user_group(body: UserGroupBody, admin=Depends(require_permission("users"))):
    try:
        group_id = db.create_user_group(body.name, body.description, body.rules, admin["id"])
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, tr("گروهی با این نام از قبل وجود دارد.")) from exc
    db.log_admin_action(admin["id"], "user_group_create", f"گروه کاربران «{body.name.strip()}» ساخته شد", "user_group", group_id)
    return db.get_user_group(group_id)


@app.put("/api/user-groups/{group_id}")
def api_update_user_group(group_id: int, body: UserGroupBody, admin=Depends(require_permission("users"))):
    try:
        ok = db.update_user_group(group_id, body.name, body.description, body.rules)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, tr("گروهی با این نام از قبل وجود دارد.")) from exc
    if not ok:
        raise HTTPException(404, tr("گروه کاربران پیدا نشد."))
    db.log_admin_action(admin["id"], "user_group_update", f"گروه کاربران #{group_id} ویرایش شد", "user_group", group_id)
    return db.get_user_group(group_id)


@app.delete("/api/user-groups/{group_id}")
def api_delete_user_group(group_id: int, admin=Depends(require_permission("users"))):
    group = db.get_user_group(group_id)
    if not group:
        raise HTTPException(404, tr("گروه کاربران پیدا نشد."))
    db.delete_user_group(group_id)
    db.log_admin_action(admin["id"], "user_group_delete", f"گروه کاربران «{group['name']}» حذف شد", "user_group", group_id)
    return {"ok": True}


@app.get("/api/user-groups/{group_id}/members")
def api_user_group_members(group_id: int, q: str = "", page: int = 1, admin=Depends(get_current_admin)):
    limit = 25
    rows, total = db.search_user_group_members(group_id, q, limit=limit, offset=(max(1, page) - 1) * limit)
    if rows is None:
        raise HTTPException(404, tr("گروه کاربران پیدا نشد."))
    return {"items": rows_to_list(rows), "total": total, "page": max(1, page), "limit": limit}


@app.post("/api/user-groups/{group_id}/actions")
async def api_user_group_action(group_id: int, body: UserGroupActionBody, admin=Depends(require_permission("users"))):
    group = db.get_user_group(group_id)
    if not group:
        raise HTTPException(404, tr("گروه کاربران پیدا نشد."))
    ids = list(dict.fromkeys(int(x) for x in body.user_ids if int(x) > 0))
    if not ids or len(ids) > 500:
        raise HTTPException(400, tr("حداقل یک کاربر و حداکثر ۵۰۰ کاربر را انتخاب کن."))
    members = set(db.filter_user_group_member_ids(group_id, ids) or [])
    if members != set(ids):
        raise HTTPException(400, tr("همه‌ی کاربران انتخاب‌شده عضو فعلی این گروه نیستند؛ فهرست را تازه‌سازی کن."))

    action = (body.action or "").strip().lower()
    succeeded = failed = 0
    if action in ("block", "unblock"):
        blocked = action == "block"
        for uid in ids:
            try:
                db.set_user_blocked(uid, blocked)
                succeeded += 1
            except Exception:
                failed += 1
        db.log_admin_action(admin["id"], "user_group_" + action, f"{succeeded} کاربر در گروه «{group['name']}» {'مسدود' if blocked else 'رفع مسدودی'} شدند", "user_group", group_id)
    elif action == "wallet":
        amount = int(body.amount)
        if amount == 0 or abs(amount) > 100_000_000:
            raise HTTPException(400, tr("مبلغ باید غیرصفر و حداکثر ۱۰۰ میلیون تومان باشد."))
        for uid in ids:
            try:
                db.add_wallet_credit(uid, amount, "admin_group_adjust", f"تنظیم گروهی توسط ادمین ({admin['username']})")
                succeeded += 1
            except Exception:
                failed += 1
        db.log_admin_action(admin["id"], "user_group_wallet", f"تغییر کیف پول {succeeded} کاربر به میزان {amount:,} تومان برای هر نفر؛ گروه «{group['name']}»", "user_group", group_id)
    elif action == "message":
        message = (body.message or "").strip()
        if not message or len(message) > 4000:
            raise HTTPException(400, tr("متن پیام باید بین ۱ تا ۴۰۰۰ کاراکتر باشد."))
        import bulk_sender
        token = _bot_token()
        succeeded, failed = await bulk_sender.broadcast(
            token, ids, lambda uid: tg_send(token, uid, f"📩 پیام از پشتیبانی:\n\n{message}"), queued=False)
        db.log_admin_action(admin["id"], "user_group_message", f"پیام گروهی به {succeeded} نفر از گروه «{group['name']}» ارسال شد؛ ناموفق: {failed}", "user_group", group_id)
    else:
        raise HTTPException(400, tr("عملیات گروهی نامعتبر است."))
    return {"ok": True, "selected": len(ids), "succeeded": succeeded, "failed": failed}


@app.get("/api/users/{tg_id}")
def api_user_detail(tg_id: int, admin=Depends(get_current_admin)):
    user = db.get_user(tg_id)
    if not user:
        raise HTTPException(404, tr("کاربر یافت نشد."))
    history = db.get_user_full_history(tg_id)
    user_dict = dict(user)
    # همان تبدیل is_blocked به bool واقعی که در /api/users انجام می‌شود، اینجا
    # هم لازم است تا صفحه‌ی جزئیات کاربر (وب و اندروید) وضعیت را درست بخواند.
    user_dict["is_blocked"] = bool(user_dict.get("is_blocked"))
    return {
        "user": user_dict,
        "orders": rows_to_list(history["orders"]),
        "topups": rows_to_list(history["topups"]),
        "wallet_transactions": db.get_wallet_transaction_entries(tg_id, 50),
        "referral": db.get_referral_stats(tg_id),
        "is_reseller": db.is_reseller(tg_id),
        "agent_tier": db.get_agent_tier(tg_id),
        "reseller_credit": db.get_reseller_credit(tg_id),
        "wallet_status": db.get_wallet_status(tg_id),
    }


async def _notify_block_change_from_web(tg_id: int, blocked: bool, actor_label: str) -> None:
    try:
        user_row = await asyncio.to_thread(db.get_user, tg_id)
        text = report_router.build_block_toggle_text(user_row, tg_id, blocked, actor_label)
        await report_router.send_raw_to_group(_bot_token(), db, "security", text, "HTML")
    except Exception:
        logger.warning("ارسال کارت بلاک/آنبلاک (پنل وب) به گروه گزارش ناموفق بود.", exc_info=True)


@app.post("/api/users/{tg_id}/block")
async def api_block_user(tg_id: int, admin=Depends(require_permission("users"))):
    db.set_user_blocked(tg_id, True)
    db.log_admin_action(admin["id"], "user_block", f"کاربر {tg_id} مسدود شد (پنل وب - {admin['username']})", "user", tg_id)
    await _notify_block_change_from_web(tg_id, True, f"{admin['username']} (پنل وب)")
    return {"ok": True}


@app.post("/api/users/{tg_id}/unblock")
async def api_unblock_user(tg_id: int, admin=Depends(require_permission("users"))):
    db.set_user_blocked(tg_id, False)
    db.log_admin_action(admin["id"], "user_unblock", f"کاربر {tg_id} رفع مسدودیت شد (پنل وب - {admin['username']})", "user", tg_id)
    await _notify_block_change_from_web(tg_id, False, f"{admin['username']} (پنل وب)")
    return {"ok": True}


class UserMessageBody(BaseModel):
    text: str


@app.post("/api/users/{tg_id}/message")
async def api_message_user(tg_id: int, body: UserMessageBody, admin=Depends(require_permission("users"))):
    """پیام مستقیم به یک کاربر خاص (نه پیام همگانی) - معادل همین قابلیت در مینی‌اپ."""
    text = (body.text or "").strip()
    if not text:
        raise HTTPException(400, tr("متن پیام نمی‌تواند خالی باشد."))
    if len(text) > 4000:
        raise HTTPException(400, tr("متن پیام بیش از حد طولانی است."))
    user = row_to_dict(db.get_user(tg_id))
    if not user:
        raise HTTPException(404, tr("کاربری با این آیدی عددی پیدا نشد."))
    ok = await tg_send(_bot_token(), tg_id, f"📩 پیام از پشتیبانی:\n\n{text}")
    if not ok:
        raise HTTPException(502, tr("ارسال پیام به کاربر ناموفق بود (شاید بات را بلاک کرده)."))
    (await asyncio.to_thread(db.log_admin_action,
        admin["id"], "user_message", f"پیام مستقیم به کاربر {tg_id} ارسال شد (پنل وب - {admin['username']})",
        "user", tg_id,
    ))
    return {"ok": True}


class WalletAdjustBody(BaseModel):
    delta: int


def _referrals_payload(tg_id: int) -> dict:
    items = db.list_referrals_for_admin(tg_id)
    amount = int(db.get_setting("referral_invite_bonus_amount", "0") or 0)
    return {
        "items": items,
        "total": len(items),
        "pending_bonus_count": sum(1 for r in items if not r["bonus_given"]),
        "bonus_amount": amount,
        "bonus_enabled": db.get_setting("referral_invite_bonus_enabled", "0") == "1",
        "suspended": db.is_referral_fraud_suspended(tg_id),
    }


@app.get("/api/users/{tg_id}/referrals")
def api_user_referrals(tg_id: int, admin=Depends(get_current_admin)):
    if not db.get_user(tg_id):
        raise HTTPException(404, tr("کاربر یافت نشد."))
    return _referrals_payload(tg_id)


@app.post("/api/users/{tg_id}/referrals/pay-pending")
async def api_pay_pending_referral_bonus(tg_id: int, admin=Depends(require_permission("users"))):
    if not db.get_user(tg_id):
        raise HTTPException(404, tr("کاربر یافت نشد."))
    res = await asyncio.to_thread(db.pay_pending_invite_bonuses, tg_id)
    if res["paid_count"] <= 0:
        raise HTTPException(400, tr("پاداشی برای پرداخت وجود ندارد (مبلغ پاداش صفر است، سقف پر شده یا همه پرداخت شده‌اند)."))
    await asyncio.to_thread(db.log_admin_action,
        admin["id"], "referral_bonus_manual", f"پاداش دعوت {res['paid_count']} زیرمجموعه ({res['total']:,} تومان) برای کاربر {tg_id} پرداخت شد (پنل وب - {admin['username']})",
        "user", tg_id,
    )
    await notify_user(tg_id, f"🤝 پاداش دعوت {res['paid_count']} زیرمجموعه‌ی شما پرداخت شد.\n💰 {res['total']:,} تومان به کیف پول شما اضافه شد.")
    return {"ok": True, **res, **_referrals_payload(tg_id)}


@app.post("/api/users/{tg_id}/wallet")
async def api_adjust_wallet(tg_id: int, body: WalletAdjustBody, admin=Depends(require_permission("users"))):
    (await asyncio.to_thread(db.add_wallet_credit, tg_id, body.delta, "admin_adjust", f"تنظیم دستی توسط ادمین ({admin['username']})"))
    (await asyncio.to_thread(db.log_admin_action, 
        admin["id"], "wallet_adjust", f"کیف پول کاربر {tg_id} به میزان {body.delta:,} تغییر کرد (پنل وب - {admin['username']})",
        "user", tg_id,
    ))
    if body.delta:
        sign = "افزایش" if body.delta > 0 else "کاهش"
        await notify_user(tg_id, f"💰 موجودی کیف پول شما {sign} یافت: {abs(body.delta):,} تومان")
    return {"ok": True}


MAX_CREDIT_LIMIT_TOMAN = 10_000_000_000


class CreditLimitBody(BaseModel):
    amount: int


@app.put("/api/users/{tg_id}/credit-limit")
async def api_set_user_credit_limit(tg_id: int, body: CreditLimitBody, admin=Depends(require_permission("resellers"))):
    if not 0 <= body.amount <= MAX_CREDIT_LIMIT_TOMAN:
        raise HTTPException(400, tr("سقف اعتبار باید بین ۰ تا ۱۰ میلیارد تومان باشد."))
    if not await asyncio.to_thread(db.set_credit_limit, tg_id, body.amount):
        raise HTTPException(404, tr("کاربر یافت نشد."))
    (await asyncio.to_thread(db.log_admin_action,
        admin["id"], "reseller_credit_limit", f"کاربر {tg_id} | سقف اعتبار پس‌پرداخت {body.amount:,} تومان (پنل وب - {admin['username']})",
        "user", tg_id,
    ))
    return {"ok": True, "wallet_status": await asyncio.to_thread(db.get_wallet_status, tg_id)}


# ---------------------------------------------------------------- user services --
# مدیریت سرویس‌های مستقیم-پنل یک کاربر خاص از سمت ادمین؛ معادل دکمه‌های
# «سرویس‌های من» در ربات (svc_toggle/svc_rename/svc_autorenew/svc_transfer/
# svc_hist/svc_cut در handlers_user.py) که تا امروز فقط خودِ کاربر در ربات
# به آن‌ها دسترسی داشت. همان توابع دیتابیس/پروایدر اینجا هم استفاده می‌شوند.

def _admin_get_custom_config_or_404(custom_config_id: int):
    row = db.get_custom_config_by_id(custom_config_id)
    if not row:
        raise HTTPException(404, tr("کانفیگ یافت نشد."))
    return row


@app.get("/api/users/{tg_id}/custom-configs")
def api_user_custom_configs(tg_id: int, admin=Depends(get_current_admin)):
    configs = db.get_custom_configs_for_user(tg_id)
    return [
        {
            "id": c["id"],
            "username": c["username"],
            "display_name": c["display_name"] or c["username"],
            "product_name": (c["product_label"] if "product_label" in c.keys() else None) or None,
            "volume_gb": c["volume_gb"],
            "duration_days": c["duration_days"],
            "subscription_url": c["subscription_url"],
            "created_at": c["created_at"],
            "expires_at": c["expires_at"],
            "is_test": c["source"] == "test",
            "enabled": (c["enabled"] if "enabled" in c.keys() else 1) == 1,
            "auto_renew": (c["auto_renew"] if "auto_renew" in c.keys() else 0) == 1,
        }
        for c in configs
    ]


# کانفیگ‌های «بانک محصول» (لینک‌های ساده‌ی از پیش‌آماده که به کاربر اختصاص
# یافته‌اند - نه سرویس‌های مستقیم-پنل بالا) که پیش‌تر فقط از پنل ادمین داخل
# مینی‌اپ قابل مشاهده/غیرفعال‌سازی/حذف بودند؛ همان توابع دیتابیس اینجا هم
# استفاده می‌شوند تا رفتار دقیقاً یکسان باشد.

@app.get("/api/users/{tg_id}/configs")
def api_user_bank_configs(tg_id: int, admin=Depends(get_current_admin)):
    rows = db.get_bank_configs_for_user(tg_id)
    return [
        {
            "id": c["id"],
            "product_name": c["product_name"] or "نامشخص",
            "order_id": c["order_display_id"],
            "link": c["link"],
            "assigned_at": c["assigned_at"],
            "expires_at": c["expires_at"] if "expires_at" in c.keys() else None,
            "is_used": bool(c["is_used"]),
            "is_disabled": bool(c["is_disabled"]) if "is_disabled" in c.keys() else False,
            "last_activity": (lambda a: {"action": a["action"], "details": a["details"], "created_at": a["created_at"]} if a else None)(db.get_last_config_activity(c["id"])),
        }
        for c in rows
    ]


@app.get("/api/user-configs/{config_id}/activity")
def api_user_config_activity(config_id: int, admin=Depends(get_current_admin)):
    row = db.get_config_by_id(config_id)
    if not row:
        raise HTTPException(404, tr("کانفیگ یافت نشد."))
    return [dict(a) for a in db.get_config_activity(config_id)]


class ConfigDisableBody(BaseModel):
    disabled: bool


@app.post("/api/user-configs/{config_id}/disable")
def api_user_config_disable(config_id: int, body: ConfigDisableBody, admin=Depends(require_permission("users"))):
    row = db.get_config_by_id(config_id)
    if not row:
        raise HTTPException(404, tr("کانفیگ یافت نشد."))
    db.set_config_disabled(config_id, body.disabled)
    db.log_admin_action(
        admin["id"], "config_disable" if body.disabled else "config_enable",
        f"کانفیگ #{config_id} کاربر {row['assigned_user_id']} {'غیرفعال' if body.disabled else 'فعال'} شد (پنل وب - {admin['username']})",
        "user", row["assigned_user_id"],
    )
    return {"status": "ok", "is_disabled": body.disabled}


@app.delete("/api/user-configs/{config_id}")
def api_user_config_delete(config_id: int, admin=Depends(require_permission("users"))):
    row = db.admin_delete_bank_config(config_id)
    if not row:
        raise HTTPException(404, tr("کانفیگ یافت نشد."))
    db.log_admin_action(
        admin["id"], "config_delete_admin",
        f"کانفیگ #{config_id} کاربر {row['assigned_user_id']} حذف شد (پنل وب - {admin['username']})",
        "user", row["assigned_user_id"],
    )
    return {"status": "ok"}


@app.post("/api/custom-configs/{custom_config_id}/toggle")
async def api_admin_custom_config_toggle(custom_config_id: int, admin=Depends(require_permission("users"))):
    cc = _admin_get_custom_config_or_404(custom_config_id)
    if cc["source"] == "test":
        raise HTTPException(403, tr("این قابلیت برای کانفیگ تست در دسترس نیست."))
    new_enabled = not ((cc["enabled"] if "enabled" in cc.keys() else 1) == 1)
    server = (await asyncio.to_thread(db.get_panel_server, cc["panel_server_id"])) if cc["panel_server_id"] else None
    if not server or not server["is_active"]:
        raise HTTPException(409, tr("سرور پنل مربوط به این سرویس یافت نشد یا غیرفعال است."))
    try:
        provider = get_provider(server)
        await provider.set_enabled(cc["username"], new_enabled)
    except PanelError as e:
        raise HTTPException(502, tr(f"ناموفق بود: {e}"))
    (await asyncio.to_thread(db.set_custom_config_enabled, cc["id"], cc["user_id"], new_enabled))
    (await asyncio.to_thread(db.add_custom_config_history, cc["id"], "toggle",
        f"{'فعال' if new_enabled else 'غیرفعال'} شد (پنل وب - {admin['username']})"))
    (await asyncio.to_thread(db.log_admin_action, admin["id"], "custom_config_toggle",
        f"سرویس «{cc['username']}» کاربر {cc['user_id']} {'فعال' if new_enabled else 'غیرفعال'} شد (پنل وب)",
        "user", cc["user_id"]))
    return {"status": "ok", "enabled": new_enabled}


class AdminSvcRenameBody(BaseModel):
    new_name: str


@app.post("/api/custom-configs/{custom_config_id}/rename")
async def api_admin_custom_config_rename(custom_config_id: int, body: AdminSvcRenameBody,
                                          admin=Depends(require_permission("users"))):
    cc = _admin_get_custom_config_or_404(custom_config_id)
    if cc["source"] == "test":
        raise HTTPException(403, tr("این قابلیت برای کانفیگ تست در دسترس نیست."))
    new_label = (body.new_name or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_]{3,20}", new_label):
        raise HTTPException(400, tr("نامعتبر است. فقط حروف انگلیسی، عدد و آندرلاین، بین ۳ تا ۲۰ کاراکتر."))
    current_label = cc["display_name"] or cc["username"]
    if new_label == current_label:
        raise HTTPException(400, tr("این نام همان نام فعلی است."))
    if (await asyncio.to_thread(db.is_custom_username_taken, new_label)):
        raise HTTPException(409, tr("این نام قبلاً استفاده شده. نام دیگری انتخاب کنید."))
    server = (await asyncio.to_thread(db.get_panel_server, cc["panel_server_id"])) if cc["panel_server_id"] else None
    panel_username = None
    note = "فقط نام نمایشی داخل بات تغییر کرد؛ لینک/کانفیگ فعلی روی پنل بدون تغییر کار می‌کند."
    if server and server["is_active"]:
        try:
            provider = get_provider(server)
            await provider.rename_user(cc["username"], new_label)
            panel_username = new_label
            note = "روی خودِ پنل هم اعمال شد."
        except PanelError:
            pass
    (await asyncio.to_thread(db.rename_custom_config, cc["id"], cc["user_id"], new_label, panel_username))
    (await asyncio.to_thread(db.add_custom_config_history, cc["id"], "rename",
        f"{current_label} ← {new_label} ({note}) (پنل وب - {admin['username']})"))
    (await asyncio.to_thread(db.log_admin_action, admin["id"], "custom_config_rename",
        f"سرویس «{current_label}» کاربر {cc['user_id']} به «{new_label}» تغییر نام کرد (پنل وب)",
        "user", cc["user_id"]))
    return {"status": "ok", "display_name": new_label, "note": note}


class AdminSvcAutoRenewBody(BaseModel):
    enabled: bool


@app.post("/api/custom-configs/{custom_config_id}/auto-renew")
async def api_admin_custom_config_auto_renew(custom_config_id: int, body: AdminSvcAutoRenewBody,
                                              admin=Depends(require_permission("users"))):
    cc = _admin_get_custom_config_or_404(custom_config_id)
    if cc["source"] == "test":
        raise HTTPException(403, tr("این قابلیت برای کانفیگ تست در دسترس نیست."))
    if (cc["duration_days"] or 0) <= 0:
        raise HTTPException(400, tr("این کانفیگ نامحدود است و نیازی به تمدید خودکار ندارد."))
    (await asyncio.to_thread(db.set_custom_config_auto_renew, cc["id"], cc["user_id"], body.enabled))
    (await asyncio.to_thread(db.add_custom_config_history, cc["id"], "auto_renew_toggle",
        f"{'فعال' if body.enabled else 'غیرفعال'} شد (پنل وب - {admin['username']})"))
    (await asyncio.to_thread(db.log_admin_action, admin["id"], "custom_config_auto_renew",
        f"تمدید خودکار سرویس «{cc['username']}» کاربر {cc['user_id']} {'فعال' if body.enabled else 'غیرفعال'} شد (پنل وب)",
        "user", cc["user_id"]))
    return {"status": "ok", "auto_renew": body.enabled}


class AdminSvcTransferBody(BaseModel):
    target_telegram_id: int


@app.post("/api/custom-configs/{custom_config_id}/transfer")
async def api_admin_custom_config_transfer(custom_config_id: int, body: AdminSvcTransferBody,
                                            admin=Depends(require_permission("users"))):
    cc = _admin_get_custom_config_or_404(custom_config_id)
    if cc["source"] == "test":
        raise HTTPException(403, tr("این قابلیت برای کانفیگ تست در دسترس نیست."))
    target_id = body.target_telegram_id
    if target_id == cc["user_id"]:
        raise HTTPException(400, tr("این کانفیگ همین الان مال همین کاربر است."))
    target_user = (await asyncio.to_thread(db.get_user, target_id))
    if not target_user:
        raise HTTPException(404, tr("این کاربر بات را استارت نکرده یا آی‌دی نادرست است."))
    from_user_id = cc["user_id"]
    ok = (await asyncio.to_thread(db.transfer_custom_config, cc["id"], from_user_id, target_id))
    if not ok:
        raise HTTPException(409, tr("انتقال ناموفق بود."))
    label = cc["display_name"] or cc["username"]
    (await asyncio.to_thread(db.add_custom_config_history, cc["id"], "transfer",
        f"از {from_user_id} به {target_id} (پنل وب - {admin['username']})"))
    (await asyncio.to_thread(db.log_admin_action, admin["id"], "custom_config_transfer",
        f"سرویس «{label}» از کاربر {from_user_id} به {target_id} منتقل شد (پنل وب)",
        "user", from_user_id))
    await notify_user(target_id, f"📦 یک کانفیگ («{label}») از طرف مدیریت به حساب شما منتقل شد.\n"
                                  "برای مشاهده، حساب کاربری ← سرویس‌ها و سفارش‌های من را ببینید.")
    return {"status": "ok"}


class AdminSvcMigrateBody(BaseModel):
    dest_id: int = 0
    product_kind: str = ""
    product_id: int = 0
    notify_users: bool = True
    disable_old: bool = False
    delete_old: bool = True


@app.get("/api/custom-configs/{custom_config_id}/panel-targets")
async def api_admin_custom_config_panel_targets(custom_config_id: int, admin=Depends(require_permission("users")),
                                                _t=Depends(require_full_access_tenant)):
    cc = _admin_get_custom_config_or_404(custom_config_id)
    if cc["source"] == "test":
        raise HTTPException(403, tr("این قابلیت برای کانفیگ تست در دسترس نیست."))
    current = int(cc["panel_server_id"] or 0)
    servers = await asyncio.to_thread(db.get_panel_servers, True)
    return {
        "current_id": current,
        "destinations": [{"id": s["id"], "name": s["name"],
                          "type_label": PANEL_TYPE_LABELS.get(s["panel_type"], s["panel_type"])}
                         for s in servers if int(s["id"]) != current],
        "products": await asyncio.to_thread(db.pm_dest_products),
    }


@app.post("/api/custom-configs/{custom_config_id}/migrate-panel")
async def api_admin_custom_config_migrate_panel(custom_config_id: int, body: AdminSvcMigrateBody,
                                                admin=Depends(require_permission("users")),
                                                _t=Depends(require_full_access_tenant)):
    import panel_migration as pm
    cc = _admin_get_custom_config_or_404(custom_config_id)
    if cc["source"] == "test":
        raise HTTPException(403, tr("این قابلیت برای کانفیگ تست در دسترس نیست."))
    opts = pm.Options(notify_users=body.notify_users, retarget_sales=False, disable_old=body.disable_old,
                      delete_old=body.delete_old)
    product, dest_id = None, int(body.dest_id or 0)
    if body.product_id:
        product = await asyncio.to_thread(db.pm_resolve_product, body.product_kind, body.product_id)
        if not product or not product["panel_id"]:
            raise HTTPException(400, tr("محصول مقصد پیدا نشد یا به پنلی وصل نیست."))
        product["kind"] = body.product_kind
        dest_id = int(product["panel_id"])
    if not dest_id:
        raise HTTPException(400, tr("پنل یا محصول مقصد را انتخاب کنید."))
    if product and dest_id == int(cc["panel_server_id"] or 0):
        await asyncio.to_thread(db.pm_apply_product, cc["id"], body.product_kind, product["id"], product["name"])
        label = cc["display_name"] or cc["username"]
        await asyncio.to_thread(db.log_admin_action, admin["id"], "custom_config_panel_migration",
                                f"محصول سرویس «{label}» به «{product['name']}» تغییر کرد (همان پنل، پنل وب)",
                                "user", cc["user_id"])
        return {"status": "ok", "source_name": None, "dest_name": None, "product_name": product["name"],
                "notified": 0, "estimated": False}
    bot = None
    token = _bot_token()
    if opts.notify_users and token:
        from aiogram import Bot
        bot = Bot(token=token)
    try:
        report = await pm.migrate_single(db, cc["id"], dest_id, opts, bot=bot, admin_id=admin["id"], product=product)
    finally:
        if bot is not None:
            try:
                await bot.session.close()
            except Exception:
                pass
    if not report.get("ok"):
        raise HTTPException(409, report.get("error") or tr("انتقال ناموفق بود."))
    label = cc["display_name"] or cc["username"]
    await asyncio.to_thread(db.log_admin_action, admin["id"], "custom_config_panel_migration",
                            f"سرویس «{label}» از «{report['source_name']}» به «{report['dest_name']}»"
                            + (f" (محصول «{report['product_name']}»)" if report.get("product_name") else "")
                            + " منتقل شد (پنل وب)",
                            "user", cc["user_id"])
    return {"status": "ok", **{k: report.get(k) for k in ("source_name", "dest_name", "product_name", "notified", "estimated",
                                                   "old_deleted", "old_delete_failed")}}


@app.get("/api/custom-configs/{custom_config_id}/history")
def api_admin_custom_config_history(custom_config_id: int, admin=Depends(get_current_admin)):
    cc = _admin_get_custom_config_or_404(custom_config_id)
    rows = db.get_custom_config_history(cc["id"])
    return [
        {"event_type": r["event_type"], "detail": r["detail"], "created_at": r["created_at"]}
        for r in rows
    ]


@app.post("/api/custom-configs/{custom_config_id}/cut-access")
async def api_admin_custom_config_cut_access(custom_config_id: int, admin=Depends(require_permission("users"))):
    cc = _admin_get_custom_config_or_404(custom_config_id)
    if cc["source"] == "test":
        raise HTTPException(403, tr("این قابلیت برای کانفیگ تست در دسترس نیست."))
    server = (await asyncio.to_thread(db.get_panel_server, cc["panel_server_id"])) if cc["panel_server_id"] else None
    if not server or not server["is_active"]:
        raise HTTPException(409, tr("سرور پنل مربوط به این سرویس یافت نشد یا غیرفعال است."))
    try:
        provider = get_provider(server)
        result = await provider.revoke_credentials(cc["username"])
    except PanelError as e:
        raise HTTPException(502, tr(f"قطع دسترسی ناموفق بود: {e}"))
    if result.subscription_url:
        (await asyncio.to_thread(db.update_custom_config_subscription_url, cc["id"], result.subscription_url))
    leak_index.schedule_refresh(db, cc["id"])
    (await asyncio.to_thread(db.add_custom_config_history, cc["id"], "cut_access",
        f"دسترسی قطع و لینک جدید صادر شد (پنل وب - {admin['username']})"))
    (await asyncio.to_thread(db.log_admin_action, admin["id"], "custom_config_cut_access",
        f"دسترسی سرویس «{cc['username']}» کاربر {cc['user_id']} قطع و لینک جدید صادر شد (پنل وب)",
        "user", cc["user_id"]))
    return {"status": "ok", "subscription_url": result.subscription_url}


@app.delete("/api/custom-configs/{custom_config_id}")
async def api_admin_custom_config_delete(custom_config_id: int, admin=Depends(require_permission("users"))):
    """حذف کامل یک سرویس مستقیم-پنل: هم از روی خودِ پنل VPN (best-effort) و هم
    از دیتابیس. برخلاف «قطع دسترسی» که فقط لینک را عوض می‌کند، این عملیات
    برگشت‌ناپذیر است و کاربر را کاملاً از این سرویس محروم می‌کند."""
    cc = _admin_get_custom_config_or_404(custom_config_id)
    # حذف سرویس تست (به‌خصوص منقضی یا بعد از حذف پنل) باید مثل بقیه‌ی سرویس‌ها ممکن باشد؛
    # سهمیه‌ی تست کاربر (users.test_used) شمارنده است و با حذف رکورد برنمی‌گردد.
    if cc["panel_server_id"]:
        server = await asyncio.to_thread(db.get_panel_server, cc["panel_server_id"])
        if server:
            try:
                provider = get_provider(server)
                await provider.delete_user(cc["username"])
            except Exception:
                logging.getLogger("admin_panel").exception(
                    "حذف کاربر «%s» از پنل سرور #%s ناموفق بود؛ در هر صورت از دیتابیس حذف می‌شود.",
                    cc["username"], cc["panel_server_id"],
                )
    from multi_target import delete_linked_panel_users
    await delete_linked_panel_users(db, custom_config_id)
    (await asyncio.to_thread(db.delete_owned_custom_config, custom_config_id, cc["user_id"]))
    (await asyncio.to_thread(db.log_admin_action, admin["id"], "custom_config_delete_admin",
        f"سرویس «{cc['username']}» کاربر {cc['user_id']} حذف شد (پنل وب - {admin['username']})",
        "user", cc["user_id"]))
    return {"status": "ok"}


# ======================================================================
# مدیریت کامل کاربر و اشتراک در وب (معادل کامل منوی «مدیریت کاربر/کانفیگ»
# ادمین در ربات: adm_user_* و adm_cfg_*). همه‌ی این مسیرها از همان توابع
# دیتابیس/پروایدر استفاده می‌کنند که ربات استفاده می‌کند تا رفتار یکسان باشد.
# ======================================================================

def _fmt_gb_bytes(value_bytes) -> float:
    return round((value_bytes or 0) / (1024 ** 3), 2)


def _admin_cfg_server_or_409(cc):
    server = db.get_panel_server(cc["panel_server_id"]) if cc["panel_server_id"] else None
    if not server or not server["is_active"]:
        raise HTTPException(409, tr("سرور پنل مربوط به این سرویس یافت نشد یا غیرفعال است."))
    try:
        from product_targets import apply_target_config
        server = apply_target_config(server, cc["panel_target_config"])
    except (KeyError, IndexError, TypeError, ImportError):
        pass
    return server


@app.get("/api/users/{tg_id}/overview")
def api_user_overview(tg_id: int, admin=Depends(get_current_admin)):
    """آمار کامل کاربر (معادل «🔍 آمار کامل کاربر» ربات) + سهمیه‌ی تست."""
    user = db.get_user(tg_id)
    if not user:
        raise HTTPException(404, tr("کاربر یافت نشد."))
    stats = db.get_user_full_stats(tg_id)
    stats = dict(stats)
    stats["user"] = dict(stats["user"]) if stats.get("user") is not None else dict(user)
    keys = user.keys()
    override = user["test_limit_override"] if "test_limit_override" in keys else None
    stats["test_limit_override"] = override
    stats["test_limit_global"] = db.get_setting("test_max_per_user", "1")
    stats["test_used"] = user["test_used"] if "test_used" in keys else 0
    try:
        import dedicated_sub
        stats["dsub_enabled"] = bool(dedicated_sub.is_enabled(db))
    except Exception:
        stats["dsub_enabled"] = False
    return stats


class UserTestLimitBody(BaseModel):
    value: Optional[int] = None  # None = پیروی از تنظیم عمومی


@app.put("/api/users/{tg_id}/test-limit")
async def api_user_test_limit(tg_id: int, body: UserTestLimitBody, admin=Depends(require_permission("users"))):
    if body.value is not None and not 0 <= body.value <= 1000:
        raise HTTPException(400, tr("عدد باید بین ۰ تا ۱۰۰۰ باشد."))
    ok = await asyncio.to_thread(db.set_user_test_limit_override, tg_id, body.value)
    if not ok:
        raise HTTPException(404, tr("کاربر یافت نشد."))
    await asyncio.to_thread(db.log_admin_action, admin["id"], "user_test_limit",
                            f"user={tg_id}, limit={body.value} (پنل وب - {admin['username']})", "user", tg_id)
    return {"ok": True, "value": body.value}


class UserToggleAllBody(BaseModel):
    enabled: Optional[bool] = None  # None = خودکار (اگر حتی یکی فعال باشد → غیرفعال‌کردن همه)


@app.post("/api/users/{tg_id}/configs-toggle-all")
async def api_user_configs_toggle_all(tg_id: int, body: UserToggleAllBody, admin=Depends(require_permission("users"))):
    """فعال/غیرفعال‌سازی دسته‌جمعی سرویس‌های مستقیم-پنل (غیر تست) یک کاربر."""
    if not await asyncio.to_thread(db.get_user, tg_id):
        raise HTTPException(404, tr("کاربر یافت نشد."))
    configs = await asyncio.to_thread(db.get_custom_configs_for_user, tg_id)
    eligible = [cc for cc in configs if cc["source"] != "test" and cc["panel_server_id"]]
    if not eligible:
        raise HTTPException(400, tr("این کاربر هیچ سرویس مستقیم‌-پنلی (غیر تست) ندارد که بشود دسته‌جمعی فعال/غیرفعال کرد."))
    enabled_count = sum(1 for cc in eligible if (cc["enabled"] if "enabled" in cc.keys() else 1) == 1)
    new_enabled = body.enabled if body.enabled is not None else (enabled_count == 0)
    ok_count, failed = 0, []
    for cc in eligible:
        current = (cc["enabled"] if "enabled" in cc.keys() else 1) == 1
        name = cc["display_name"] or cc["username"]
        if current == new_enabled:
            ok_count += 1
            continue
        server = await asyncio.to_thread(db.get_panel_server, cc["panel_server_id"])
        if not server or not server["is_active"]:
            failed.append(f"{name} (سرور پنل یافت نشد/غیرفعال)")
            continue
        try:
            await get_provider(server).set_enabled(cc["username"], new_enabled)
        except PanelError as e:
            failed.append(f"{name} ({e})")
            continue
        await asyncio.to_thread(db.set_custom_config_enabled, cc["id"], tg_id, new_enabled)
        await asyncio.to_thread(db.add_custom_config_history, cc["id"], "toggle",
                                f"{'فعال شد' if new_enabled else 'غیرفعال شد'} (دسته‌جمعی - پنل وب - {admin['username']})")
        ok_count += 1
    await asyncio.to_thread(db.log_admin_action, admin["id"], "user_bulk_toggle_configs",
                            f"کاربر {tg_id} ← {'فعال' if new_enabled else 'غیرفعال'} ({ok_count}/{len(eligible)}) (پنل وب)",
                            "user", tg_id)
    return {"ok": True, "enabled": new_enabled, "done": ok_count, "total": len(eligible), "failed": failed}


class UserDiscountBody(BaseModel):
    kind: str  # percent | fixed
    value: int
    expiry_days: int = 0


@app.post("/api/users/{tg_id}/discount-code")
async def api_user_discount_code(tg_id: int, body: UserDiscountBody, admin=Depends(require_permission("users"))):
    """کد تخفیف اختصاصی یک‌بارمصرف برای همین کاربر + ارسال آن به تلگرام او."""
    if not await asyncio.to_thread(db.get_user, tg_id):
        raise HTTPException(404, tr("کاربر یافت نشد."))
    kind = (body.kind or "").lower()
    if kind not in ("percent", "fixed"):
        raise HTTPException(400, tr("نوع تخفیف باید percent یا fixed باشد."))
    if body.value <= 0 or (kind == "percent" and body.value > 100):
        raise HTTPException(400, tr("مقدار تخفیف نامعتبر است."))
    if not 0 <= body.expiry_days <= 3650:
        raise HTTPException(400, tr("تعداد روز انقضا نامعتبر است."))
    percent = body.value if kind == "percent" else None
    fixed = body.value if kind == "fixed" else None
    expires_at = (datetime.utcnow() + timedelta(days=body.expiry_days)).isoformat() if body.expiry_days > 0 else None
    pairs = await asyncio.to_thread(db.generate_bulk_discount_codes, [tg_id], percent, fixed, expires_at)
    if not pairs:
        raise HTTPException(500, tr("ساخت کد ناموفق بود؛ دوباره تلاش کنید."))
    code = pairs[0][1]
    value_txt = f"{percent}%" if percent else f"{fixed:,} تومان"
    if expires_at:
        from jalali import to_jalali_str
        expiry_txt = f"تا {to_jalali_str(datetime.fromisoformat(expires_at))} معتبر است"
    else:
        expiry_txt = "بدون تاریخ انقضا"
    text = ("🎁 یک کد تخفیف اختصاصی برای شما صادر شد!\n\n"
            f"🎟 کد: {code}\n💰 تخفیف: {value_txt}\n⏳ {expiry_txt}\n\n"
            "این کد فقط یک‌بار و فقط برای شما قابل استفاده است.")
    sent = await tg_send(_bot_token(), tg_id, text)
    await asyncio.to_thread(db.log_admin_action, admin["id"], "user_exclusive_discount",
                            f"کاربر {tg_id} | کد «{code}» | تخفیف: {value_txt} (پنل وب - {admin['username']})", "user", tg_id)
    return {"ok": True, "code": code, "value": value_txt, "sent": bool(sent)}


class UserAssignProductBody(BaseModel):
    product_id: int
    quantity: int = 1


def _grant_product_kind(product) -> str:
    """panel = ساخت روی پنل/SSH، stock = برداشتن از بانک کانفیگ، unsupported = قابل اختصاص از پنل وب نیست."""
    targets = db.product_target_counts(product)
    if targets["panels"] or targets["ssh"]:
        return "panel"
    if product["is_auto_provision"]:
        return "unsupported"
    return "stock"


@app.get("/api/users/{tg_id}/assignable-products")
def api_user_assignable_products(tg_id: int, admin=Depends(require_permission("users"))):
    if not db.get_user(tg_id):
        raise HTTPException(404, tr("کاربر یافت نشد."))
    owned = db.get_user_approved_product_ids(tg_id)
    paths = db.get_category_path_names()
    items = []
    for product in db.get_all_products():
        if not product["is_active"]:
            continue
        kind = _grant_product_kind(product)
        if kind == "unsupported":
            continue
        stock = db.count_available_configs(product["id"]) if kind == "stock" else None
        if stock is not None and stock <= 0:
            continue
        items.append({
            "id": product["id"],
            "name": product["name"],
            "category": paths.get(product["category_id"], product["category_name"]),
            "kind": kind,
            "stock": stock,
            "owned": int(product["id"]) in owned,
        })
    return items


@app.post("/api/users/{tg_id}/assign-product")
async def api_user_assign_product(tg_id: int, body: UserAssignProductBody, admin=Depends(require_permission("users"))):
    """اختصاص رایگان یک محصول به کاربر؛ مثل خرید تاییدشده‌ی صفر تومانی تحویل می‌شود (بدون امتیاز خرید و پاداش دعوت)."""
    if not await asyncio.to_thread(db.get_user, tg_id):
        raise HTTPException(404, tr("کاربر یافت نشد."))
    product = await asyncio.to_thread(db.get_product, body.product_id)
    if not product or not product["is_active"]:
        raise HTTPException(404, tr("محصول یافت نشد یا غیرفعال است."))
    quantity = body.quantity
    if not 1 <= quantity <= 20:
        raise HTTPException(400, tr("تعداد باید بین ۱ تا ۲۰ باشد."))
    kind = await asyncio.to_thread(_grant_product_kind, product)
    if kind == "unsupported":
        raise HTTPException(400, tr("این محصول به پنل یا نود وصل نیست و بانک کانفیگ ندارد؛ از اینجا قابل اختصاص نیست."))
    if kind == "stock":
        stock = await asyncio.to_thread(db.count_available_configs, product["id"])
        if stock < quantity:
            raise HTTPException(400, tr(f"موجودی بانک کانفیگ کافی نیست (موجودی: {stock})."))

    order_id = await asyncio.to_thread(db.create_admin_grant_order, tg_id, product["id"], quantity)
    try:
        if kind == "panel":
            results = await provision_direct(db, product, quantity, user_id=tg_id, order_id=order_id)
            links = delivery_links(results)
            await asyncio.to_thread(db.finish_admin_grant_order, order_id)
        else:
            rows = await asyncio.to_thread(db.take_unused_configs, product["id"], tg_id, quantity)
            if not rows:
                raise HTTPException(400, tr("موجودی این محصول تمام شده است."))
            await asyncio.to_thread(db.finish_admin_grant_order, order_id, [r["id"] for r in rows])
            links = [r["link"] for r in rows]
    except (ProvisionError, DirectProvisionError) as e:
        await asyncio.to_thread(db.discard_admin_grant_order, order_id)
        raise HTTPException(400, str(e))
    except Exception:
        await asyncio.to_thread(db.discard_admin_grant_order, order_id)
        raise

    await asyncio.to_thread(
        db.log_admin_action, admin["id"], "user_assign_product",
        f"کاربر {tg_id} | محصول «{product['name']}» × {quantity} | سفارش #{order_id} (پنل وب - {admin['username']})",
        "user", tg_id,
    )
    await notify_user(tg_id, "🎁 یک محصول توسط مدیر برای شما فعال شد!")
    asyncio.create_task(deliver_config_to_user_web(
        tg_id, product["name"], links, final_price=0, order_id=order_id, db=db, bot_token=_bot_token(),
    ))
    if kind == "stock":
        await check_and_notify_low_stock(
            lambda aid, text: tg_send(_bot_token(), aid, text), db, product["id"], bot_token=_bot_token(),
        )
    return {"ok": True, "order_id": order_id, "count": len(links)}


@app.get("/api/users/{tg_id}/invoice-items")
def api_user_invoice_items(tg_id: int, admin=Depends(get_current_admin)):
    if not db.get_user(tg_id):
        raise HTTPException(404, tr("کاربر یافت نشد."))
    return db.get_user_invoice_items(tg_id)


class UserInvoiceBody(BaseModel):
    service_kind: Optional[str] = None
    service_id: Optional[int] = None


@app.post("/api/users/{tg_id}/invoice")
async def api_user_send_invoice(tg_id: int, body: UserInvoiceBody, admin=Depends(require_permission("users"))):
    """صدور فاکتور (کلی یا تکی) و ارسال آن در تلگرام کاربر، مثل «🧾 فاکتور» در ربات."""
    import html as _html
    items = await asyncio.to_thread(db.get_user_invoice_items, tg_id)
    if body.service_kind and body.service_id is not None:
        items = [x for x in items if x["service_kind"] == body.service_kind and int(x["service_id"]) == int(body.service_id)]
    if not items:
        raise HTTPException(404, tr("برای این کاربر سرویس خریداری‌شده‌ای جهت صدور فاکتور پیدا نشد."))
    user = await asyncio.to_thread(db.get_user, tg_id)
    total = sum(int(x.get("amount") or 0) for x in items)
    code = f"SV-{tg_id}-{int(time.time())}"
    lines = ["🧾 <b>فاکتور خدمات</b>", f"شماره فاکتور: <code>{code}</code>", f"شناسه مشتری: <code>{tg_id}</code>",
             f"نام مشتری: {_html.escape((user['first_name'] or user['username'] or str(tg_id)) if user else str(tg_id))}",
             "━━━━━━━━━━━━━━"]
    for n, item in enumerate(items, 1):
        name = _html.escape(str(item.get("service_name") or item.get("product_name") or "سرویس"))
        det = []
        if item.get("volume_gb") is not None:
            det.append(f"{item['volume_gb']} GB")
        if item.get("duration_days") is not None:
            det.append(f"{item['duration_days']} روز")
        lines.append(
            f"{n}. <b>{name}</b>\nشناسه سرویس: <code>{item['service_kind']}:{item['service_id']}</code>\n"
            f"سفارش: #{item.get('order_id') or '—'} | مبلغ: {int(item.get('amount') or 0):,} تومان"
            + (f" | {' / '.join(det)}" if det else "")
            + (f"\nتاریخ: {_html.escape(str(item.get('created_at') or '—'))}" if item.get("created_at") else "")
            + (f" | انقضا: {_html.escape(str(item.get('expires_at')))}" if item.get("expires_at") else ""))
    lines.extend(["━━━━━━━━━━━━━━", f"<b>جمع کل: {total:,} تومان</b>",
                  "این فاکتور بر اساس سفارش‌های ثبت‌شده در سامانه صادر شده است."])
    ok = await tg_send(_bot_token(), tg_id, "\n\n".join(lines), parse_mode="HTML")
    if not ok:
        raise HTTPException(502, tr("ارسال فاکتور ناموفق بود (شاید کاربر ربات را بلاک کرده)."))
    await asyncio.to_thread(db.log_admin_action, admin["id"], "user_invoice",
                            f"user={tg_id}, items={len(items)}, total={total} (پنل وب - {admin['username']})", "user", tg_id)
    return {"ok": True, "items": len(items), "total": total}


@app.get("/api/custom-configs/{custom_config_id}/detail")
async def api_admin_custom_config_detail(custom_config_id: int, admin=Depends(get_current_admin)):
    """جزئیات کامل یک سرویس + مصرف زنده از خود پنل + لینک ساب پنل/اختصاصی
    (معادل صفحه‌ی «🛠 کانفیگ» ادمین در ربات)."""
    cc = _admin_get_custom_config_or_404(custom_config_id)
    keys = cc.keys()
    server = (await asyncio.to_thread(db.get_panel_server, cc["panel_server_id"])) if cc["panel_server_id"] else None
    owner = await asyncio.to_thread(db.get_user, cc["user_id"])
    out = {
        "id": cc["id"], "owner_id": cc["user_id"],
        "owner_username": owner["username"] if owner else None,
        "owner_name": owner["first_name"] if owner else None,
        "username": cc["username"], "display_name": cc["display_name"] or cc["username"],
        "is_test": cc["source"] == "test",
        "enabled": (cc["enabled"] if "enabled" in keys else 1) == 1,
        "auto_renew": (cc["auto_renew"] if "auto_renew" in keys else 0) == 1,
        "volume_gb": cc["volume_gb"], "duration_days": cc["duration_days"],
        "created_at": cc["created_at"], "expires_at": cc["expires_at"],
        "order_id": cc["order_id"] if "order_id" in keys else None,
        "start_on_first_use": bool(cc["start_on_first_use"]) if "start_on_first_use" in keys else False,
        "panel_name": server["name"] if server else None,
        "product_name": (cc["product_label"] if "product_label" in keys else None) or None,
        "subscription_url": cc["subscription_url"],
        "dsub_enabled": False, "dsub_link": None,
        "in_quota_pool": False, "usage": None, "usage_error": None,
    }
    try:
        import dedicated_sub
        if dedicated_sub.is_enabled(db):
            out["dsub_enabled"] = True
            out["dsub_link"] = await asyncio.to_thread(dedicated_sub.link_for_config, db, cc["id"])
    except Exception:
        pass
    try:
        out["in_quota_pool"] = bool(await asyncio.to_thread(db.quota_pool_for_custom_config, cc["id"]))
    except Exception:
        pass
    if server and server["is_active"]:
        try:
            usage = await asyncio.wait_for(get_provider(server).get_user_usage(cc["username"]), timeout=8)
            limit = int(usage.get("data_limit_bytes") or 0)
            used = int(usage.get("used_bytes") or 0)
            out["usage"] = {"used_gb": _fmt_gb_bytes(used), "limit_gb": _fmt_gb_bytes(limit) if limit else None,
                            "unlimited": not limit}
        except Exception as e:
            out["usage_error"] = str(e)[:200]
    return out


class AdminSvcAdjustBody(BaseModel):
    volume_gb: float = 0
    days: int = 0


async def _admin_adjust_custom_config(custom_config_id: int, body: AdminSvcAdjustBody, admin, sign: int):
    cc = _admin_get_custom_config_or_404(custom_config_id)
    vol, days = float(body.volume_gb or 0), int(body.days or 0)
    if vol < 0 or days < 0 or (vol == 0 and days == 0):
        raise HTTPException(400, tr("حجم یا روز را به‌صورت عدد مثبت وارد کنید."))
    if vol > 100000 or days > 3650:
        raise HTTPException(400, tr("مقدار واردشده بیش از حد مجاز است."))
    pool = await asyncio.to_thread(db.quota_pool_for_custom_config, cc["id"])
    if pool and sign < 0:
        raise HTTPException(409, tr("این سرویس ترکیبی VPN+SSH با سهمیه‌ی مشترک است؛ از بخش مربوط به سهمیه‌ی مشترک تغییر دهید."))
    if vol and (cc["volume_gb"] or 0) <= 0:
        raise HTTPException(400, tr("حجم این سرویس نامحدود است."))
    if days:
        if (cc["duration_days"] or 0) <= 0:
            raise HTTPException(400, tr("مدت این سرویس نامحدود است."))
        if sign < 0 and not cc["expires_at"]:
            raise HTTPException(400, tr("این سرویس هنوز شروع نشده (On-hold)."))
        if sign > 0 and cc["start_on_first_use"] and not cc["expires_at"]:
            raise HTTPException(400, tr("این سرویس هنوز شروع نشده (On-hold)."))
    server = await asyncio.to_thread(_admin_cfg_server_or_409, cc)
    provider = get_provider(server)
    if sign < 0:
        if vol:
            try:
                usage = await asyncio.wait_for(provider.get_user_usage(cc["username"]), timeout=15)
            except Exception as e:
                raise HTTPException(502, tr(f"خواندن مصرف از پنل ناموفق بود: {e}"))
            limit, used = int(usage.get("data_limit_bytes") or 0), int(usage.get("used_bytes") or 0)
            if limit <= 0:
                raise HTTPException(400, tr("حجم این سرویس روی پنل نامحدود است."))
            max_reduce = min((limit - used) / (1024 ** 3), float(cc["volume_gb"] or 0))
            if vol >= max_reduce:
                raise HTTPException(400, tr(f"حداکثر کاهش مجاز کمتر از {max(max_reduce, 0):.2f} گیگ است (حجم باقیمانده کاربر)."))
        if days:
            try:
                expires = datetime.fromisoformat(cc["expires_at"]).replace(tzinfo=None)
            except (TypeError, ValueError):
                raise HTTPException(400, tr("تاریخ انقضای این سرویس معتبر نیست."))
            remaining = (expires - datetime.utcnow()).total_seconds() / 86400
            max_reduce = min(remaining, float(cc["duration_days"] or 0))
            if days >= max_reduce:
                raise HTTPException(400, tr(f"حداکثر کاهش مجاز کمتر از {max(max_reduce, 0):.1f} روز است (زمان باقیمانده)."))
    try:
        from contextlib import nullcontext
        from reseller_auto_provision import reseller_volume_charge
        with reseller_volume_charge(db, sign * vol, f"افزودن حجم به «{cc['username']}»") if (sign * vol) > 0 else nullcontext():
            if pool:
                from renewal_engine import add_to_pooled_config
                await add_to_pooled_config(db, cc, pool, vol, days)
            else:
                await provider.update_user(cc["username"], add_volume_gb=sign * vol, add_days=sign * days,
                                           reset_usage=False, preserve_remaining=False)
    except PanelError as e:
        raise HTTPException(502, tr(f"ناموفق بود: {e}"))
    if sign > 0:
        if not pool:
            await asyncio.to_thread(db.apply_custom_config_renewal, cc["id"], vol, days)
    else:
        await asyncio.to_thread(db.apply_custom_config_reduction, cc["id"], vol, days)
    parts = []
    if vol:
        parts.append(f"{'+' if sign > 0 else '-'}{vol:g} گیگ")
    if days:
        parts.append(f"{'+' if sign > 0 else '-'}{days} روز")
    label = " ".join(parts)
    await asyncio.to_thread(db.add_custom_config_history, cc["id"], "admin_extend" if sign > 0 else "admin_reduce",
                            f"{label} (توسط ادمین {admin['id']} - پنل وب - {admin['username']})")
    await asyncio.to_thread(db.log_admin_action, admin["id"],
                            "custom_config_admin_extend" if sign > 0 else "custom_config_admin_reduce",
                            f"سرویس «{cc['username']}» کاربر {cc['user_id']}: {label} (پنل وب)", "user", cc["user_id"])
    fresh = db.get_custom_config_by_id(cc["id"])
    return {"ok": True, "label": label, "volume_gb": fresh["volume_gb"], "duration_days": fresh["duration_days"],
            "expires_at": fresh["expires_at"]}


@app.post("/api/custom-configs/{custom_config_id}/extend")
async def api_admin_custom_config_extend(custom_config_id: int, body: AdminSvcAdjustBody, admin=Depends(require_permission("users"))):
    """افزودن حجم و/یا روز به سرویس (روی پنل VPN و دیتابیس)."""
    return await _admin_adjust_custom_config(custom_config_id, body, admin, +1)


@app.post("/api/custom-configs/{custom_config_id}/reduce")
async def api_admin_custom_config_reduce(custom_config_id: int, body: AdminSvcAdjustBody, admin=Depends(require_permission("users"))):
    """کاهش حجم و/یا روز سرویس؛ هرگز از مقدار باقیمانده‌ی کاربر بیشتر نمی‌شود."""
    return await _admin_adjust_custom_config(custom_config_id, body, admin, -1)


@app.post("/api/custom-configs/{custom_config_id}/dsub-regenerate")
async def api_admin_custom_config_dsub_regen(custom_config_id: int, admin=Depends(require_permission("users"))):
    cc = _admin_get_custom_config_or_404(custom_config_id)
    import dedicated_sub
    if not dedicated_sub.is_enabled(db):
        raise HTTPException(409, tr("ساب اختصاصی روشن نیست."))
    token = await asyncio.to_thread(db.ds_regenerate_token, cc["id"])
    if not token:
        raise HTTPException(500, tr("ساخت توکن ناموفق بود."))
    await asyncio.to_thread(db.add_custom_config_history, cc["id"], "dsub_regen",
                            f"توکن ساب اختصاصی تازه شد (توسط ادمین {admin['id']} - پنل وب - {admin['username']})")
    await asyncio.to_thread(db.log_admin_action, admin["id"], "custom_config_dsub_regen",
                            f"توکن ساب اختصاصی سرویس «{cc['username']}» کاربر {cc['user_id']} تازه شد (پنل وب)",
                            "user", cc["user_id"])
    return {"ok": True, "dsub_link": dedicated_sub.link_for_token(db, token)}


# ------------------------------------------------------------- bulk operations --
BULK_MAX_QUANTITY = 500
BULK_ACTION_CONCURRENCY = 3
BULK_LIST_LIMIT = 100
BULK_ACTIONS = ("enable", "disable", "extend", "reduce", "delete", "regen", "prune")
_bulk_running: set = set()
_bulk_actions: dict = {}


class BulkProvisionBody(BaseModel):
    product_id: int
    quantity: int
    user_id: Optional[int] = None
    name_template: str = ""
    name_start: int = 1


class BulkActionBody(BaseModel):
    action: str
    volume_gb: float = 0
    days: int = 0
    item_ids: Optional[List[int]] = None


class BulkLabelBody(BaseModel):
    label: str = ""


def _bulk_direct_product_or_400(tdb, product_id: int):
    product = tdb.get_product(product_id)
    if not product:
        raise HTTPException(404, tr("محصول یافت نشد."))
    if not product["is_auto_provision"] or not (product["provision_server_id"] or product["provision_ssh_node_id"]):
        raise HTTPException(400, tr("فقط محصولات «اتصال مستقیم به پنل/نود» قابل ساخت گروهی هستند (محصول بانک کانفیگ ساخته نمی‌شود)."))
    return product


def _bulk_batch_or_404(tdb, slug: str, batch_id: int):
    batch = tdb.bulk_batch_get(batch_id)
    if not batch:
        raise HTTPException(404, tr("عملیات یافت نشد."))
    if batch["status"] in ("queued", "running") and (slug, batch_id) not in _bulk_running:
        tdb.bulk_batch_update(
            batch_id, status="partial" if batch["done"] else "failed",
            error=batch["error"] or "ساخت با ری‌استارت سرور قطع شد؛ سرویس‌های ساخته‌شده تا اینجا حفظ شده‌اند.",
            finished_at=int(time.time()))
        batch = tdb.bulk_batch_get(batch_id)
    return batch


def _bulk_public_batch(batch, counts: Optional[dict] = None) -> dict:
    counts = counts or {}
    return {
        "id": batch["id"], "product_id": batch["product_id"], "product_name": batch["product_name"],
        "owner_id": batch["owner_id"], "label": batch["label"] or "", "total": batch["total"],
        "done": min(batch["done"], batch["total"]), "status": batch["status"], "error": batch["error"],
        "created_at": batch["created_at"], "finished_at": batch["finished_at"],
        "admin": batch["admin_username"], "items": counts.get("n", batch["done"]),
        "name_template": batch["name_template"], "name_start": batch["name_start"],
        "enabled_count": counts.get("active", 0), "gone_count": counts.get("gone", 0),
    }


def _bulk_row_link(tdb, row) -> str:
    import dedicated_sub
    if row["cc_id"]:
        try:
            return dedicated_sub.display_link(tdb, row["cc_id"], row["subscription_url"]) or row["saved_link"] or ""
        except Exception:
            return row["subscription_url"] or row["saved_link"] or ""
    return row["saved_link"] or ""


def _bulk_batch_detail(tdb, batch) -> dict:
    out = _bulk_public_batch(batch)
    items, links, usernames = [], [], []
    for r in tdb.bulk_batch_units(batch["id"]):
        state = bulk_unit_state(r)
        gone = state == "gone"
        node = not r["custom_config_id"]
        name = r["item_username"] or ""
        if not gone and not node:
            name = r["display_name"] or r["cc_username"] or name
        link = "" if gone else _bulk_row_link(tdb, r)
        items.append({
            "item_id": r["item_id"], "username": name, "link": link, "gone": gone, "node": node,
            "manageable": bool(r["cc_id"]) or (bool(r["ns_id"]) and not gone),
            "enabled": None if state in ("gone", "unknown") else state == "on",
            "expires_at": r["ns_expires_at"] if node else r["expires_at"],
            "volume_gb": r["ns_volume_gb"] if node else r["volume_gb"],
            "duration_days": r["ns_duration_days"] if node else r["duration_days"],
        })
        if link:
            links.append(link)
            usernames.append(name)
    out.update({"items_detail": items, "links": links, "usernames": usernames, "items": len(items),
                "gone_count": sum(1 for i in items if i["gone"]),
                "enabled_count": sum(1 for i in items if i["enabled"])})
    return out


async def _bulk_run_job(tdb, slug: str, batch_id: int, product, owner_id: int, total: int, admin: dict):
    import dedicated_sub
    from direct_panel_provision import provision_direct, ProvisionError as _ProvErr
    key = (slug, batch_id)
    _bulk_running.add(key)
    error = None
    try:
        await asyncio.to_thread(tdb.bulk_batch_update, batch_id, status="running", error=None, finished_at=None)
        batch = await asyncio.to_thread(tdb.bulk_batch_get, batch_id)
        done = int(batch["done"])
        template, start = batch["name_template"], int(batch["name_start"] or 1)
        while done < total:
            bulk_naming.forced_username.set(bulk_naming.render(
                template, n=start + done, gb=product["auto_provision_volume_gb"],
                days=product["duration_days"], user=owner_id, batch=batch_id) if template else "")
            try:
                built = await provision_direct(tdb, product, 1, user_id=owner_id, order_id=None)
            except (_ProvErr, DirectProvisionError) as e:
                error = str(e)
                break
            except Exception as e:
                logger.exception("bulk provision failed (product=%s)", product["id"])
                error = f"خطای غیرمنتظره: {e}"
                break
            # یک واحد ممکن است چند حساب نود برگرداند؛ همه زیر یک لینک و یک ردیف ثبت می‌شوند.
            item = built[0]
            cc_id = item.get("custom_config_id")
            try:
                if cc_id:
                    link = dedicated_sub.display_link(tdb, cc_id, item["subscription_url"])
                else:
                    link = dedicated_sub.dedicated_link_for_upstream(tdb, item["subscription_url"])
            except Exception:
                link = item.get("subscription_url")
            await asyncio.to_thread(tdb.bulk_batch_add_items, batch_id, [{
                "custom_config_id": cc_id, "ssh_account_id": item.get("account_id"),
                "username": item.get("username") or "", "link": link or item.get("subscription_url") or ""}])
            done += 1
    except Exception as e:
        logger.exception("bulk provision job crashed (batch=%s)", batch_id)
        error = error or f"خطای غیرمنتظره: {e}"
    finally:
        bulk_naming.forced_username.set("")
        _bulk_running.discard(key)
        try:
            batch = await asyncio.to_thread(tdb.bulk_batch_get, batch_id)
            done = batch["done"] if batch else 0
            status = "done" if done >= total and not error else ("partial" if done else "failed")
            await asyncio.to_thread(tdb.bulk_batch_update, batch_id, status=status, error=error,
                                    finished_at=int(time.time()))
            await asyncio.to_thread(
                tdb.log_admin_action, admin["id"], "bulk_provision",
                f"ساخت گروهی «{product['name']}»: {done}/{total} سرویس برای کاربر {owner_id} "
                f"(پنل وب - {admin['username']})", "product", product["id"])
        except Exception:
            logger.exception("bulk provision: finalize failed (batch=%s)", batch_id)


@app.get("/api/bulk/products")
async def api_bulk_products(admin=Depends(require_permission("catalog"))):
    """محصولات قابل ساخت گروهی (فقط اتصال مستقیم به پنل/نود)."""
    import dedicated_sub
    out = []
    for p in await asyncio.to_thread(db.get_all_products):
        if not p["is_auto_provision"] or not (p["provision_server_id"] or p["provision_ssh_node_id"]):
            continue
        panel_name = None
        if p["provision_server_id"]:
            srv = db.get_panel_server(p["provision_server_id"])
            panel_name = srv["name"] if srv else None
        out.append({
            "id": p["id"], "name": p["name"], "category_name": p["category_name"],
            "volume_gb": p["auto_provision_volume_gb"], "duration_days": p["duration_days"],
            "is_active": bool(p["is_active"]), "panel_name": panel_name,
            "is_ssh": bool(p["provision_ssh_node_id"] and not p["provision_server_id"]),
        })
    return {
        "products": out, "max_quantity": BULK_MAX_QUANTITY,
        "default_user_id": _tenant_owner_chat_id(),
        "dsub_enabled": bool(dedicated_sub.is_enabled(db)),
    }


@app.post("/api/bulk/provision")
async def api_bulk_provision(body: BulkProvisionBody, admin=Depends(require_permission("catalog"))):
    tenant = _current_tenant.get()
    tdb = tenant.db
    if not 1 <= body.quantity <= BULK_MAX_QUANTITY:
        raise HTTPException(400, tr(f"تعداد باید بین ۱ تا {BULK_MAX_QUANTITY} باشد."))
    product = await asyncio.to_thread(_bulk_direct_product_or_400, tdb, body.product_id)
    if any(k[0] == tenant.slug for k in _bulk_running):
        raise HTTPException(409, tr("یک عملیات گروهی هنوز در حال اجراست؛ تا پایانش صبر کن."))
    owner_id = int(body.user_id) if body.user_id else _tenant_owner_chat_id()
    start = max(0, min(int(body.name_start), 10**9))
    try:
        template = bulk_naming.validate(body.name_template, body.quantity, start)
    except ValueError as e:
        raise HTTPException(400, tr(str(e)))
    if any(k[0] == tenant.slug for k in _bulk_running):
        raise HTTPException(409, tr("یک عملیات گروهی هنوز در حال اجراست؛ تا پایانش صبر کن."))
    _bulk_running.add((tenant.slug, 0))
    try:
        batch_id = await asyncio.to_thread(
            tdb.bulk_batch_create, admin["username"], product["id"], product["name"], owner_id,
            body.quantity, template, start)
        _bulk_running.add((tenant.slug, batch_id))
    finally:
        _bulk_running.discard((tenant.slug, 0))
    asyncio.create_task(_bulk_run_job(tdb, tenant.slug, batch_id, product, owner_id, body.quantity, admin))
    batch = await asyncio.to_thread(tdb.bulk_batch_get, batch_id)
    out = _bulk_public_batch(batch)
    out.update({"links": [], "usernames": [], "items_detail": []})
    return out


@app.get("/api/bulk/jobs")
async def api_bulk_jobs(admin=Depends(require_permission("catalog"))):
    tenant = _current_tenant.get()
    tdb = tenant.db

    def _load():
        batches = [_bulk_batch_or_404(tdb, tenant.slug, b["id"]) for b in tdb.bulk_batch_list(BULK_LIST_LIMIT)]
        counts = tdb.bulk_batch_item_counts()
        return [_bulk_public_batch(b, counts.get(b["id"])) for b in batches]
    return await asyncio.to_thread(_load)


@app.get("/api/bulk/jobs/{job_id}")
async def api_bulk_job(job_id: int, admin=Depends(require_permission("catalog"))):
    tenant = _current_tenant.get()
    tdb = tenant.db

    def _load():
        return _bulk_batch_detail(tdb, _bulk_batch_or_404(tdb, tenant.slug, job_id))
    return await asyncio.to_thread(_load)


@app.post("/api/bulk/jobs/{job_id}/resume")
async def api_bulk_job_resume(job_id: int, admin=Depends(require_permission("catalog"))):
    tenant = _current_tenant.get()
    tdb = tenant.db
    batch = await asyncio.to_thread(_bulk_batch_or_404, tdb, tenant.slug, job_id)
    if batch["status"] not in ("partial", "failed"):
        raise HTTPException(400, tr("فقط دسته‌ی ناقص یا ناموفق قابل ادامه است."))
    remaining = int(batch["total"]) - int(batch["done"])
    if remaining <= 0:
        raise HTTPException(400, tr("همه‌ی سرویس‌های این دسته ساخته شده است."))
    if any(k[0] == tenant.slug for k in _bulk_running):
        raise HTTPException(409, tr("یک عملیات گروهی هنوز در حال اجراست؛ تا پایانش صبر کن."))
    product = await asyncio.to_thread(_bulk_direct_product_or_400, tdb, batch["product_id"])
    _bulk_running.add((tenant.slug, job_id))
    asyncio.create_task(_bulk_run_job(tdb, tenant.slug, job_id, product, batch["owner_id"], batch["total"], admin))
    fresh = await asyncio.to_thread(tdb.bulk_batch_get, job_id)
    return _bulk_public_batch(fresh)


@app.put("/api/bulk/jobs/{job_id}/label")
async def api_bulk_job_label(job_id: int, body: BulkLabelBody, admin=Depends(require_permission("catalog"))):
    tenant = _current_tenant.get()
    tdb = tenant.db
    await asyncio.to_thread(_bulk_batch_or_404, tdb, tenant.slug, job_id)
    label = (body.label or "").strip()[:60]
    await asyncio.to_thread(tdb.bulk_batch_update, job_id, label=label)
    return {"ok": True, "label": label}


@app.delete("/api/bulk/jobs/{job_id}")
async def api_bulk_job_delete_record(job_id: int, admin=Depends(require_permission("catalog"))):
    tenant = _current_tenant.get()
    tdb = tenant.db
    await asyncio.to_thread(_bulk_batch_or_404, tdb, tenant.slug, job_id)
    if (tenant.slug, job_id) in _bulk_running or _bulk_actions.get((tenant.slug, job_id), {}).get("state") == "running":
        raise HTTPException(409, tr("این عملیات هنوز در حال اجراست."))
    await asyncio.to_thread(tdb.bulk_batch_delete, job_id)
    _bulk_actions.pop((tenant.slug, job_id), None)
    return {"ok": True}


def _bulk_node_accounts(tdb, **match) -> list:
    (key, value), = match.items()
    return [a for a in tdb.list_ssh_accounts()
            if a.get(key) == value and a.get("status") != "deleted"]


async def _bulk_nodes_action(tdb, accounts: list, action: str):
    import ssh_service
    for account in accounts:
        try:
            await ssh_service.account_action(tdb, account["account_id"], action)
        except ssh_service.SSHServiceError as e:
            raise HTTPException(502, str(e))


async def _bulk_set_enabled(tdb, row, enabled: bool, admin: dict):
    action = "enable" if enabled else "disable"
    if not row["cc_id"]:
        await _bulk_nodes_action(tdb, _bulk_node_accounts(tdb, node_subscription_id=row["ns_id"]), action)
        return
    current = (row["enabled"] if row["enabled"] is not None else 1) == 1
    if current == enabled:
        return
    server = (await asyncio.to_thread(tdb.get_panel_server, row["panel_server_id"])) if row["panel_server_id"] else None
    if not server or not server["is_active"]:
        raise HTTPException(409, tr("سرور پنل مربوط به این سرویس یافت نشد یا غیرفعال است."))
    try:
        await get_provider(server).set_enabled(row["cc_username"], enabled)
    except PanelError as e:
        raise HTTPException(502, str(e))
    from multi_target import set_linked_panel_users_enabled
    if not await set_linked_panel_users_enabled(tdb, row["cc_id"], enabled):
        raise HTTPException(502, tr("پنل اصلی تغییر کرد ولی حداقل یکی از پنل‌های دیگر ناموفق بود."))
    await _bulk_nodes_action(tdb, _bulk_node_accounts(tdb, custom_config_id=row["cc_id"]), action)
    await asyncio.to_thread(tdb.set_custom_config_enabled, row["cc_id"], row["user_id"], enabled)
    await asyncio.to_thread(tdb.add_custom_config_history, row["cc_id"], "toggle",
                            f"{'فعال شد' if enabled else 'غیرفعال شد'} (عملیات گروهی - پنل وب - {admin['username']})")


async def _bulk_extend(tdb, row, volume_gb: float, days: int, admin: dict):
    pool = (tdb.quota_pool_for_custom_config(row["cc_id"]) if row["cc_id"]
            else tdb.get_quota_pool(row["ns_pool_id"]) if row["ns_pool_id"] else None)
    if not pool:
        if not row["cc_id"]:
            raise HTTPException(409, tr("سهمیه‌ی این سرویس نودی پیدا نشد."))
        await _admin_adjust_custom_config(
            row["cc_id"], AdminSvcAdjustBody(volume_gb=volume_gb, days=days), admin, +1)
        return
    if volume_gb and int(pool.get("limit_bytes") or 0) <= 0:
        raise HTTPException(400, tr("حجم این سرویس نامحدود است."))
    if days and not pool.get("expires_at") and not tdb.quota_pool_first_use_pending(pool):
        raise HTTPException(400, tr("مدت این سرویس نامحدود است."))
    import renewal_engine
    mode = "full" if volume_gb and days else ("volume" if volume_gb else "time")
    if row["cc_id"]:
        server = await asyncio.to_thread(_admin_cfg_server_or_409,
                                         {"panel_server_id": row["panel_server_id"]})
        try:
            await renewal_engine.renew_pooled_service(
                tdb, get_provider(server), row["cc_username"], pool, mode, volume_gb, days)
        except PanelError as e:
            raise HTTPException(502, str(e))
        await asyncio.to_thread(tdb.apply_custom_config_renewal, row["cc_id"], volume_gb, days)
        return
    from quota_reconciler import QuotaReconciler
    new_limit = renewal_engine._renew_quota_pool(tdb, pool, mode, volume_gb, days)
    fresh = tdb.get_quota_pool(pool["id"])
    with tdb._get_conn() as conn:
        conn.execute("UPDATE node_subscriptions SET volume_gb=?, expires_at=? WHERE id=?",
                     (new_limit, fresh["expires_at"], row["ns_id"]))
    reconciler = QuotaReconciler(tdb)
    await reconciler.push_pool_expiry(pool["id"])
    await reconciler.reconcile_pool(fresh)


async def _bulk_delete(tdb, batch_id: int, row, admin: dict):
    if row["cc_id"]:
        await api_admin_custom_config_delete(row["cc_id"], admin)
    else:
        await _bulk_nodes_action(tdb, _bulk_node_accounts(tdb, node_subscription_id=row["ns_id"]), "delete")
        await asyncio.to_thread(tdb.close_node_subscription, row["ns_id"], row["ns_user_id"])
    for item_id in row["item_ids"]:
        await asyncio.to_thread(tdb.bulk_batch_remove_item, batch_id, item_id)


async def _bulk_run_action(tdb, slug: str, batch_id: int, body: BulkActionBody, rows: list, admin: dict):
    key = (slug, batch_id)
    state = _bulk_actions[key]
    sem = asyncio.Semaphore(BULK_ACTION_CONCURRENCY)

    async def one(row):
        name = row["display_name"] or row["cc_username"] or row["item_username"]
        async with sem:
            try:
                if body.action in ("enable", "disable"):
                    await _bulk_set_enabled(tdb, row, body.action == "enable", admin)
                elif body.action == "extend":
                    await _bulk_extend(tdb, row, float(body.volume_gb or 0), int(body.days or 0), admin)
                elif body.action == "reduce":
                    if not row["cc_id"]:
                        raise HTTPException(409, tr("کاهش برای سرویس نودی پشتیبانی نمی‌شود."))
                    await _admin_adjust_custom_config(
                        row["cc_id"], AdminSvcAdjustBody(volume_gb=body.volume_gb, days=body.days), admin, -1)
                elif body.action == "regen":
                    if not row["cc_id"]:
                        raise HTTPException(409, tr("تازه‌سازی لینک برای سرویس نودی پشتیبانی نمی‌شود."))
                    await api_admin_custom_config_dsub_regen(row["cc_id"], admin)
                elif body.action == "delete":
                    await _bulk_delete(tdb, batch_id, row, admin)
                state["ok"] += 1
            except HTTPException as e:
                state["failed"].append(f"{name}: {e.detail}")
            except Exception as e:
                logger.exception("bulk action %s failed (item=%s)", body.action, row["item_id"])
                state["failed"].append(f"{name}: {e}")
            finally:
                state["done"] += 1

    try:
        await asyncio.gather(*(one(r) for r in rows))
    finally:
        state["state"] = "finished"
        state["finished_at"] = int(time.time())
        try:
            await asyncio.to_thread(
                tdb.log_admin_action, admin["id"], f"bulk_batch_{body.action}",
                f"عملیات گروهی #{batch_id} ({body.action}): {state['ok']}/{state['total']} موفق (پنل وب - {admin['username']})",
                "product", None)
        except Exception:
            logger.exception("bulk action: log_admin_action failed")


@app.get("/api/bulk/jobs/{job_id}/usage")
async def api_bulk_job_usage(job_id: int, admin=Depends(require_permission("catalog"))):
    tenant = _current_tenant.get()
    tdb = tenant.db
    await asyncio.to_thread(_bulk_batch_or_404, tdb, tenant.slug, job_id)
    sem = asyncio.Semaphore(5)
    out = {}

    async def one(row):
        async with sem:
            try:
                pool = (tdb.quota_pool_for_custom_config(row["cc_id"]) if row["cc_id"]
                        else {"id": row["ns_pool_id"]} if row["ns_pool_id"] else None)
                if pool:
                    usage = tdb.get_quota_usage(pool["id"])
                    used, limit = usage["used_bytes"], usage["limit_bytes"]
                else:
                    server = tdb.get_panel_server(row["panel_server_id"])
                    usage = await asyncio.wait_for(
                        get_provider(server).get_user_usage(row["cc_username"]), timeout=15)
                    used, limit = usage.get("used_bytes"), usage.get("data_limit_bytes")
                out[row["item_id"]] = {"used_gb": _fmt_gb_bytes(used), "limit_gb": _fmt_gb_bytes(limit)}
            except Exception:
                logger.warning("bulk usage read failed (item=%s)", row["item_id"], exc_info=True)

    rows = await asyncio.to_thread(tdb.bulk_batch_units, job_id)
    await asyncio.gather(*(one(r) for r in rows if bulk_unit_state(r) in ("on", "off")))
    return out


@app.post("/api/bulk/jobs/{job_id}/action")
async def api_bulk_job_action(job_id: int, body: BulkActionBody,
                              admin=Depends(require_permission("catalog")),
                              _users=Depends(require_permission("users"))):
    tenant = _current_tenant.get()
    tdb = tenant.db
    key = (tenant.slug, job_id)
    await asyncio.to_thread(_bulk_batch_or_404, tdb, tenant.slug, job_id)
    if body.action not in BULK_ACTIONS:
        raise HTTPException(400, tr("عملیات نامعتبر است."))
    if key in _bulk_running:
        raise HTTPException(409, tr("ساخت این دسته هنوز تمام نشده است."))
    if _bulk_actions.get(key, {}).get("state") == "running":
        raise HTTPException(409, tr("یک عملیات روی این دسته در حال اجراست."))
    if body.action in ("extend", "reduce"):
        vol, days = float(body.volume_gb or 0), int(body.days or 0)
        if vol < 0 or days < 0 or (vol == 0 and days == 0):
            raise HTTPException(400, tr("حجم یا روز را به‌صورت عدد مثبت وارد کنید."))
        if vol > 100000 or days > 3650:
            raise HTTPException(400, tr("مقدار واردشده بیش از حد مجاز است."))
    if body.action == "regen":
        import dedicated_sub
        if not dedicated_sub.is_enabled(db):
            raise HTTPException(409, tr("ساب اختصاصی روشن نیست."))
    wanted = set(body.item_ids) if body.item_ids else None
    all_rows = await asyncio.to_thread(tdb.bulk_batch_units, job_id)
    if body.action == "prune":
        stale = [r for r in all_rows if bulk_unit_state(r) == "gone"]
        for row in stale:
            for item_id in row["item_ids"]:
                await asyncio.to_thread(tdb.bulk_batch_remove_item, job_id, item_id)
        return {"state": "finished", "action": "prune", "total": len(stale), "done": len(stale),
                "ok": len(stale), "failed": [], "skipped": 0}
    rows = [r for r in all_rows if bulk_unit_state(r) in ("on", "off")
            and (wanted is None or r["item_id"] in wanted)]
    if not rows:
        raise HTTPException(400, tr("سرویس قابل مدیریتی در این انتخاب وجود ندارد."))
    _bulk_actions[key] = {"state": "running", "action": body.action, "total": len(rows), "done": 0, "ok": 0,
                          "failed": [], "started_at": int(time.time()), "finished_at": None,
                          "skipped": len(all_rows) - len(rows) if wanted is None else 0}
    asyncio.create_task(_bulk_run_action(tdb, tenant.slug, job_id, body, rows, admin))
    return _bulk_actions[key]


@app.get("/api/bulk/jobs/{job_id}/action-status")
async def api_bulk_job_action_status(job_id: int, admin=Depends(require_permission("catalog"))):
    return _bulk_actions.get((_current_tenant.get().slug, job_id)) or {"state": "idle"}


# ------------------------------------------------------- reseller self-service --
# پنل وب نماینده «مدیریت کاتالوگ» نیست؛ یک فضای عملیاتی شخصی است.
# نماینده فقط موجودی‌ای را که مدیر به او داده مصرف می‌کند و هرگز به محصولات/پنل‌های
# اصلی برای ویرایش، حذف یا ساخت دسترسی پیدا نمی‌کند.


def _require_reseller_admin(admin):
    if not admin.get("tenant"):
        raise HTTPException(403, tr("این بخش فقط از پنل نمایندگی در دسترس است."))
    return admin.get("reseller_profile") or {}


def _reseller_owner_id_or_404():
    tenant = _current_tenant.get()
    if not tenant.bot_id:
        raise HTTPException(403, tr("نمایندگی معتبر نیست."))
    row = main_db.get_reseller_bot(tenant.bot_id)
    if not row or not row["is_active"]:
        raise HTTPException(403, tr("نمایندگی غیرفعال است."))
    return int(row["owner_telegram_id"]), row


def _reseller_product_view(p, qty=0):
    return {
        "id": int(p["id"]), "name": p["name"], "description": p["description"] or "",
        "price": int(p["price"] or 0), "duration_days": int(p["duration_days"] or 0),
        "volume_gb": int(p["auto_provision_volume_gb"] or 0),
        "provision_server_id": p["provision_server_id"], "qty": int(qty or 0),
        "is_active": bool(p["is_active"]),
    }


@app.get("/api/reseller/dashboard-chart")
async def api_reseller_dashboard_chart(admin=Depends(get_current_admin)):
    """چارت فروش (روند ۱۴ روز اخیر) و موجودی/اعتبار نمایندگی برای داشبورد پنل نمایندگی وب (تیر گلد/VIP)."""
    _require_reseller_admin(admin)
    owner_id, _ = await asyncio.to_thread(_reseller_owner_id_or_404)
    advanced = await asyncio.to_thread(db.get_advanced_stats)
    supply = await asyncio.to_thread(main_db.get_reseller_supply, owner_id)
    balance = {"model": supply["model"]}
    if supply["model"] in ("fixed_product", "hybrid"):
        inventory = await asyncio.to_thread(main_db.get_reseller_product_inventory, owner_id)
        balance["products"] = [
            {"name": row["name"], "qty_remaining": int(row["qty_remaining"] or 0)}
            for row in inventory if row["is_active"]
        ]
    if supply["model"] != "fixed_product":
        credit = await asyncio.to_thread(main_db.get_reseller_credit, owner_id)
        balance["credit_gb"] = int(credit or 0)
    return {"sales_trend": advanced["revenue_trend"], "balance": balance}


@app.get("/api/reseller/self-service")
async def api_reseller_self_service(admin=Depends(get_current_admin)):
    profile = _require_reseller_admin(admin)
    owner_id, _ = await asyncio.to_thread(_reseller_owner_id_or_404)
    supply = await asyncio.to_thread(main_db.get_reseller_supply, owner_id)
    credit = await asyncio.to_thread(main_db.get_reseller_credit, owner_id)
    inventory = await asyncio.to_thread(main_db.get_reseller_product_inventory, owner_id)
    tenant_db = _current_tenant.get().db
    services = await asyncio.to_thread(tenant_db_get_custom_configs, tenant_db, owner_id)
    fixed = []
    for row in inventory:
        if int(row["qty_remaining"] or 0) > 0 and row["is_active"] and row["is_auto_provision"]:
            fixed.append(_reseller_product_view(row, row["qty_remaining"]))
    settings = await asyncio.to_thread(main_db.get_custom_config_settings)
    membership = await asyncio.to_thread(main_db.get_reseller_membership, owner_id)
    stats = await asyncio.to_thread(main_db.get_inline_reseller_stats, owner_id) if admin['role'] == 'owner' else None
    return {
        "profile": profile,
        "membership": membership,
        "commission_stats": stats,
        "supply": {"model": supply["model"], "fixed_product_id": supply["product_id"], "credit_gb": int(credit or 0)},
        "inventory": fixed,
        "custom_limits": {"min_gb": int(settings["min_gb"]), "max_gb": int(settings["max_gb"])},
        "services": services,
    }


def tenant_db_get_custom_configs(tenant_db: Database, owner_id: int):
    # برای نماینده بدون بات، owner دیتابیس محلی همان کاربر اصلی است.
    rows = tenant_db.get_custom_configs_for_user(owner_id)
    return [
        {"id": c["id"], "username": c["username"], "display_name": c["display_name"] or c["username"],
         "volume_gb": c["volume_gb"], "duration_days": c["duration_days"],
         "subscription_url": c["subscription_url"], "created_at": c["created_at"], "expires_at": c["expires_at"],
         "enabled": (c["enabled"] if "enabled" in c.keys() else 1) == 1,
         "auto_renew": (c["auto_renew"] if "auto_renew" in c.keys() else 0) == 1}
        for c in rows
    ]


class ResellerSelfBuildBody(BaseModel):
    volume_gb: int
    duration_days: int = 30
    username: Optional[str] = None


class ResellerSelfFixedBody(BaseModel):
    product_id: int
    quantity: int = 1


async def _build_reseller_self_config(owner_id: int, product, volume_gb: int, duration_days: int,
                                      username: Optional[str], consume_fixed: bool, quantity: int = 1):
    if volume_gb < 0:
        raise HTTPException(400, tr("حجم نامعتبر است."))
    if duration_days < 0 or duration_days > 3650:
        raise HTTPException(400, tr("مدت باید بین ۰ تا ۳۶۵۰ روز باشد؛ ۰ یعنی نامحدود."))
    if not username:
        prefix = (await asyncio.to_thread(main_db.get_custom_config_prefix)) or "r"
        username = f"{prefix}-r{secrets.token_hex(4)}" if prefix else f"r{secrets.token_hex(4)}"
    username = username.strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]{3,64}", username):
        raise HTTPException(400, tr("نام کاربری فقط می‌تواند شامل حروف انگلیسی، عدد، نقطه، خط تیره و زیرخط باشد (۳ تا ۶۴ کاراکتر)."))

    server = None
    if product is not None and product["provision_server_id"]:
        server = await asyncio.to_thread(main_db.get_panel_server, product["provision_server_id"])
    if not server or not server["is_active"]:
        server = await asyncio.to_thread(main_db.get_reseller_panel, owner_id)
    if not server or not server["is_active"]:
        raise HTTPException(400, tr("هیچ پنل فعالی برای ساخت کانفیگ نمایندگی تنظیم نشده است."))

    provider = get_provider(server)
    try:
        result = await provider.create_user(username, volume_gb, duration_days)
    except PanelUsernameTakenError:
        raise HTTPException(400, tr("این نام کاربری روی پنل وجود دارد؛ نام دیگری انتخاب کنید."))
    except PanelError as e:
        raise HTTPException(400, tr(f"ساخت کانفیگ روی پنل ناموفق بود: {e}"))

    # مصرف اعتبار فقط بعد از ساخت موفق؛ اگر مصرف هم‌زمان شکست خورد، اکانت واقعی را rollback کن.
    if consume_fixed:
        if not await asyncio.to_thread(main_db.consume_reseller_product_credit, owner_id, int(product["id"]), quantity):
            try: await provider.delete_user(result.username)
            except Exception: logger.exception("rollback fixed reseller config failed: %s", result.username)
            raise HTTPException(409, tr("موجودی محصول هم‌زمان مصرف شد؛ دوباره تلاش کنید."))
    else:
        if not await asyncio.to_thread(main_db.consume_reseller_credit, owner_id, volume_gb * quantity,
                                       f"ساخت کانفیگ شخصی از پنل وب نماینده"):
            try: await provider.delete_user(result.username)
            except Exception: logger.exception("rollback volume reseller config failed: %s", result.username)
            raise HTTPException(409, tr("اعتبار حجمی هم‌زمان مصرف شد؛ دوباره تلاش کنید."))

    tenant_db = _current_tenant.get().db
    try:
        local_panel_id = await asyncio.to_thread(tenant_db.get_or_create_mirror_panel_server, server)
        await asyncio.to_thread(tenant_db.add_custom_config, owner_id, local_panel_id, result.username,
                                volume_gb, duration_days, result.subscription_url,
                                source="reseller", reseller_product_id=int(product["id"]) if consume_fixed else None)
    except Exception:
        # اگر ثبت محلی شکست خورد، اکانت و اعتبار را rollback می‌کنیم تا نماینده سرویس گمشده نداشته باشد.
        try: await provider.delete_user(result.username)
        except Exception: logger.exception("rollback after local reseller record failure: %s", result.username)
        if consume_fixed:
            await asyncio.to_thread(main_db.adjust_reseller_product_credit, owner_id, int(product["id"]), quantity,
                                    reason="rollback ساخت کانفیگ نماینده")
        else:
            await asyncio.to_thread(main_db.adjust_reseller_credit, owner_id, volume_gb * quantity,
                                    reason="rollback ساخت کانفیگ نماینده")
        raise HTTPException(500, tr("ثبت سرویس در پنل نماینده ناموفق بود؛ عملیات برگشت داده شد."))
    return {"username": result.username, "subscription_url": result.subscription_url,
            "volume_gb": volume_gb, "duration_days": duration_days}


@app.post("/api/reseller/self-service/fixed")
async def api_reseller_self_fixed(body: ResellerSelfFixedBody, admin=Depends(get_current_admin)):
    _require_reseller_admin(admin)
    if body.quantity != 1:
        raise HTTPException(400, tr("در حال حاضر هر بار فقط یک محصول برای استفاده شخصی دریافت می‌شود."))
    owner_id, _ = await asyncio.to_thread(_reseller_owner_id_or_404)
    supply = await asyncio.to_thread(main_db.get_reseller_supply, owner_id)
    if supply["model"] not in ("fixed_product", "hybrid"):
        raise HTTPException(403, tr("این محصول به موجودی نمایندگی شما اختصاص داده نشده است."))
    product = await asyncio.to_thread(main_db.get_product, body.product_id)
    if not product or not product["is_active"] or not product["is_auto_provision"]:
        raise HTTPException(400, tr("محصول در دسترس نیست."))
    qty = await asyncio.to_thread(main_db.get_reseller_product_credit, owner_id, body.product_id)
    if qty < 1:
        raise HTTPException(400, tr("موجودی این محصول تمام شده است."))
    result = await _build_reseller_self_config(owner_id, product, int(product["auto_provision_volume_gb"] or 0),
                                               int(product["duration_days"] if product["duration_days"] is not None else 30),
                                               None, True, 1)
    await asyncio.to_thread(main_db.log_admin_action, admin["id"], "reseller_self_fixed",
                            f"نماینده {owner_id} محصول #{body.product_id} را برای خود مصرف کرد (پنل وب)", "reseller", owner_id)
    return result


@app.post("/api/reseller/self-service/custom")
async def api_reseller_self_custom(body: ResellerSelfBuildBody, admin=Depends(get_current_admin)):
    profile = _require_reseller_admin(admin)
    owner_id, _ = await asyncio.to_thread(_reseller_owner_id_or_404)
    if profile.get("supply_model") not in ("volume_credit", "hybrid"):
        raise HTTPException(403, tr("ساخت آزاد کانفیگ فقط برای نمایندگی دارای اعتبار حجمی فعال است."))
    settings = await asyncio.to_thread(main_db.get_custom_config_settings)
    if body.volume_gb < int(settings["min_gb"]) or body.volume_gb > int(settings["max_gb"]):
        raise HTTPException(400, tr(f"حجم باید بین {settings['min_gb']} تا {settings['max_gb']} گیگابایت باشد."))
    credit = await asyncio.to_thread(main_db.get_reseller_credit, owner_id)
    if credit < body.volume_gb:
        raise HTTPException(400, tr(f"اعتبار کافی نیست؛ موجودی فعلی {credit:,} گیگ است."))
    result = await _build_reseller_self_config(owner_id, None, body.volume_gb, body.duration_days, body.username, False, 1)
    await asyncio.to_thread(main_db.log_admin_action, admin["id"], "reseller_self_custom",
                            f"نماینده {owner_id} کانفیگ شخصی {body.volume_gb}GB/{body.duration_days}d ساخت (پنل وب)", "reseller", owner_id)
    return result


@app.get("/api/reseller/self-service/services")
async def api_reseller_self_services(admin=Depends(get_current_admin)):
    _require_reseller_admin(admin)
    owner_id, _ = await asyncio.to_thread(_reseller_owner_id_or_404)
    return await asyncio.to_thread(tenant_db_get_custom_configs, _current_tenant.get().db, owner_id)


@app.post("/api/reseller/self-service/services/{config_id}/toggle")
async def api_reseller_self_toggle(config_id: int, admin=Depends(get_current_admin)):
    _require_reseller_admin(admin)
    owner_id, _ = await asyncio.to_thread(_reseller_owner_id_or_404)
    cc = db.get_custom_config_owned(config_id, owner_id)
    if not cc or cc["source"] != "reseller": raise HTTPException(404, tr("سرویس یافت نشد."))
    enabled = not ((cc["enabled"] if "enabled" in cc.keys() else 1) == 1)
    if not db.set_custom_config_enabled(config_id, owner_id, enabled): raise HTTPException(400, tr("تغییر وضعیت ناموفق بود."))
    return {"ok": True, "enabled": enabled}


@app.post("/api/reseller/self-service/services/{config_id}/rename")
async def api_reseller_self_rename(config_id: int, body: dict, admin=Depends(get_current_admin)):
    _require_reseller_admin(admin)
    owner_id, _ = await asyncio.to_thread(_reseller_owner_id_or_404)
    cc = db.get_custom_config_owned(config_id, owner_id)
    if not cc or cc["source"] != "reseller": raise HTTPException(404, tr("سرویس یافت نشد."))
    name = str(body.get("name") or "").strip()
    if not name or len(name) > 80: raise HTTPException(400, tr("نام نامعتبر است."))
    if not db.rename_custom_config(config_id, owner_id, name): raise HTTPException(400, tr("تغییر نام ناموفق بود."))
    return {"ok": True}


def _reseller_service_or_404(config_id: int, owner_id: int):
    cc = db.get_custom_config_owned(config_id, owner_id)
    if not cc or cc["source"] != "reseller":
        raise HTTPException(404, tr("سرویس یافت نشد."))
    return cc


@app.get("/api/reseller/self-service/services/{config_id}/delete-quote")
async def api_reseller_self_delete_quote(config_id: int, admin=Depends(get_current_admin)):
    """مقدار اعتبار/موجودی برگشتی احتمالی قبل از حذف سرویس نماینده."""
    _require_reseller_admin(admin)
    owner_id, _ = await asyncio.to_thread(_reseller_owner_id_or_404)
    cc = await asyncio.to_thread(_reseller_service_or_404, config_id, owner_id)
    quote = await quote_service_refund(db, cc, owner_id, main_db)
    return {**quote, "text": refund_quote_text(quote)}


@app.delete("/api/reseller/self-service/services/{config_id}")
async def api_reseller_self_delete(config_id: int, admin=Depends(get_current_admin)):
    """حذف سرویس نماینده از پنل VPN و دیتابیس و برگرداندن اعتبار/موجودی در صورت واجد شرایط بودن."""
    _require_reseller_admin(admin)
    owner_id, _ = await asyncio.to_thread(_reseller_owner_id_or_404)
    cc = await asyncio.to_thread(_reseller_service_or_404, config_id, owner_id)
    quote = await quote_service_refund(db, cc, owner_id, main_db)
    panel_deleted = False
    if cc["panel_server_id"]:
        server = await asyncio.to_thread(db.get_panel_server, cc["panel_server_id"])
        if server:
            try:
                panel_deleted = bool(await get_provider(server).delete_user(cc["username"]))
            except Exception:
                logger.exception("حذف کاربر «%s» از پنل سرور #%s ناموفق بود؛ در هر صورت از لیست نماینده حذف می‌شود.",
                                 cc["username"], cc["panel_server_id"])
    from multi_target import delete_linked_panel_users
    await delete_linked_panel_users(db, config_id)
    removed = await asyncio.to_thread(db.delete_owned_custom_config, config_id, owner_id)
    if not removed:
        raise HTTPException(404, tr("سرویس یافت نشد."))
    refunded = await grant_service_refund_credit(main_db, owner_id, quote, panel_deleted, cc["username"])
    if refunded > 0:
        await report_router.notify_raw(_bot_token(), db, "refund", report_router.build_refund_event(
            owner_id, cc["username"], quote, refunded, "پنل وب نماینده"))
    await asyncio.to_thread(main_db.log_admin_action, admin["id"], "reseller_self_delete",
                            f"نماینده {owner_id} سرویس «{cc['username']}» را حذف کرد؛ برگشتی: {refunded} (پنل وب)",
                            "reseller", owner_id)
    return {"ok": True, "refunded": refunded, "refund_text": refund_result_text(quote, refunded)}


# ------------------------------------------------------- categories/products --


class CategoryBody(BaseModel):
    name: str
    parent_id: Optional[int] = None  # دسته‌ی والد (تو در تو)؛ خالی = دسته‌ی اصلی
    emoji: Optional[str] = None  # خالی = پیش‌فرض سراسری، "-" = بدون ایموجی
    product_emoji: Optional[str] = None
    button_color: Optional[str] = None  # خالی/default = پیش‌فرض، primary (آبی)، success (سبز)، danger (قرمز)
    description: Optional[str] = None  # توضیح دسته/زیردسته که در بات و مینی‌اپ بالای منو نشان داده می‌شود


def _body_fields_set(body) -> set:
    return set(getattr(body, "model_fields_set", None) or getattr(body, "__fields_set__", set()) or ())


@app.get("/api/categories")
def api_categories(admin=Depends(require_permission("catalog"))):
    paths = db.get_category_path_names()
    out = []
    for c in rows_to_list(db.get_categories(active_only=False)):
        path = paths.get(c["id"], c["name"])
        c["path"] = path
        c["depth"] = path.count(" › ")
        media = db.get_category_description_media(c["id"])
        c["has_image"] = any(it["type"] == "photo" for it in media)
        c["media_count"] = len(media)
        out.append(c)
    return out


@app.post("/api/categories")
def api_add_category(body: CategoryBody, admin=Depends(require_permission("catalog"))):
    if not (body.name or "").strip():
        raise HTTPException(400, tr("نام دسته‌بندی نمی‌تواند خالی باشد."))
    desc = (body.description or "").strip()
    if len(desc) > 2000:
        raise HTTPException(400, tr("توضیح دسته‌بندی حداکثر ۲۰۰۰ کاراکتر می‌تواند باشد."))
    try:
        cat_id = db.add_category(body.name.strip(), parent_id=body.parent_id)
        if desc:
            db.set_category_description(cat_id, desc)
    except ValueError as e:
        raise HTTPException(400, tr(str(e)))
    db.log_admin_action(admin["id"], "category_add", body.name, "category", cat_id)
    return {"id": cat_id}


@app.put("/api/categories/{cat_id}")
def api_edit_category(cat_id: int, body: CategoryBody, admin=Depends(require_permission("catalog"))):
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(400, tr("نام دسته‌بندی نمی‌تواند خالی باشد."))
    if not db.get_category(cat_id):
        raise HTTPException(404, tr("دسته‌بندی یافت نشد."))
    try:
        if "parent_id" in _body_fields_set(body):
            db.edit_category(cat_id, name, parent_id=body.parent_id)
        else:
            db.edit_category(cat_id, name)
    except ValueError as e:
        raise HTTPException(400, tr(str(e)))
    fields = _body_fields_set(body)
    for field in ("emoji", "product_emoji"):
        if field in fields:
            value = (getattr(body, field) or "").strip()
            if len(value) > 16:
                raise HTTPException(400, tr("ایموجی خیلی بلند است."))
            db.set_category_emoji(cat_id, field, value)
    if "button_color" in fields:
        color = (body.button_color or "").strip().lower()
        if color in ("", "default"):
            color = None
        if color not in (None, "primary", "success", "danger"):
            raise HTTPException(400, tr("رنگ دکمه نامعتبر است."))
        try:
            db.set_category_button_color(cat_id, color)
        except ValueError as e:
            raise HTTPException(400, tr(str(e)))
    if "description" in fields:
        try:
            db.set_category_description(cat_id, body.description or "")
        except ValueError as e:
            raise HTTPException(400, tr("توضیح دسته‌بندی حداکثر ۲۰۰۰ کاراکتر می‌تواند باشد."))
    db.log_admin_action(admin["id"], "category_edit", body.name, "category", cat_id)
    return {"ok": True}


# عکس دسته/زیردسته: در همان ستون description_media (فقط یک عکسِ مدیریت‌شده از وب؛ سایر
# رسانه‌هایی که از ربات اضافه شده‌اند دست‌نخورده می‌مانند) ذخیره می‌شود تا ربات هم همان را نشان دهد.
def _tenant_owner_chat_id() -> int:
    with db._get_conn() as conn:
        row = conn.execute("SELECT telegram_id FROM admins WHERE role='owner' LIMIT 1").fetchone()
    return int(row["telegram_id"]) if row else int(OWNER_ID)


@app.post("/api/categories/{cat_id}/image")
async def api_category_set_image(cat_id: int, photo: UploadFile = File(...), admin=Depends(require_permission("catalog"))):
    import category_media
    if not await asyncio.to_thread(db.get_category, cat_id):
        raise HTTPException(404, tr("دسته‌بندی یافت نشد."))
    ctype = (photo.content_type or "").lower()
    if ctype not in ("image/jpeg", "image/png", "image/webp"):
        raise HTTPException(400, tr("فقط تصویر JPG، PNG یا WEBP مجاز است."))
    content = await photo.read()
    if not content:
        raise HTTPException(400, tr("فایل انتخاب‌شده خالی است."))
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(400, tr("حجم تصویر نباید بیشتر از ۱۰ مگابایت باشد."))
    file_id = await tg_upload_photo_get_file_id(_bot_token(), _tenant_owner_chat_id(), content,
                                                filename=photo.filename or "category.jpg", content_type=ctype)
    if not file_id:
        raise HTTPException(502, tr("آپلود تصویر در تلگرام ناموفق بود. ربات باید روشن باشد و مالک ربات را استارت کرده باشد."))
    items = [it for it in await asyncio.to_thread(db.get_category_description_media, cat_id) if it["type"] != "photo"]
    items = ([{"type": "photo", "file_id": file_id}] + items)[:category_media.MAX_ITEMS]
    await asyncio.to_thread(db.set_category_description_media, cat_id, items)
    await asyncio.to_thread(db.log_admin_action, admin["id"], "category_image", f"دسته‌بندی #{cat_id} (پنل وب - {admin['username']})", "category", cat_id)
    return {"ok": True}


@app.delete("/api/categories/{cat_id}/image")
async def api_category_delete_image(cat_id: int, admin=Depends(require_permission("catalog"))):
    if not await asyncio.to_thread(db.get_category, cat_id):
        raise HTTPException(404, tr("دسته‌بندی یافت نشد."))
    items = [it for it in await asyncio.to_thread(db.get_category_description_media, cat_id) if it["type"] != "photo"]
    await asyncio.to_thread(db.set_category_description_media, cat_id, items)
    await asyncio.to_thread(db.log_admin_action, admin["id"], "category_image_delete", f"دسته‌بندی #{cat_id} (پنل وب - {admin['username']})", "category", cat_id)
    return {"ok": True}


@app.get("/api/categories/{cat_id}/image")
async def api_category_get_image(cat_id: int, admin=Depends(require_permission("catalog"))):
    items = await asyncio.to_thread(db.get_category_description_media, cat_id)
    photo = next((it for it in items if it["type"] == "photo"), None)
    if not photo:
        raise HTTPException(404, tr("برای این دسته‌بندی عکسی ثبت نشده است."))
    result = await fetch_telegram_file(_bot_token(), photo["file_id"])
    if not result:
        raise HTTPException(502, tr("دریافت تصویر از تلگرام ناموفق بود."))
    content, content_type = result
    return Response(content=content, media_type=content_type, headers={"Cache-Control": "private, max-age=300"})


class CategoryMoveBody(BaseModel):
    direction: str  # "up" | "down"


@app.post("/api/categories/{cat_id}/move")
def api_move_category(cat_id: int, body: CategoryMoveBody, admin=Depends(require_permission("catalog"))):
    if body.direction not in ("up", "down"):
        raise HTTPException(400, tr("جهت نامعتبر است."))
    if not db.get_category(cat_id):
        raise HTTPException(404, tr("دسته‌بندی یافت نشد."))
    moved = db.move_category(cat_id, body.direction)
    if moved:
        db.log_admin_action(admin["id"], "category_move", f"{cat_id} {body.direction}", "category", cat_id)
    return {"ok": True, "moved": bool(moved)}


@app.post("/api/categories/{cat_id}/toggle")
def api_toggle_category(cat_id: int, admin=Depends(require_permission("catalog"))):
    db.toggle_category(cat_id)
    db.log_admin_action(admin["id"], "category_toggle", str(cat_id), "category", cat_id)
    return {"ok": True}


@app.delete("/api/categories/{cat_id}")
def api_delete_category(cat_id: int, admin=Depends(require_permission("catalog"))):
    db.delete_category(cat_id)
    db.log_admin_action(admin["id"], "category_delete", str(cat_id), "category", cat_id)
    return {"ok": True}


class ProductBody(BaseModel):
    category_id: int
    name: str
    price: int
    btn_style: Optional[str] = None  # رنگ دکمه در بات: primary/success/danger یا خالی=پیش‌فرض
    description: str = ""
    duration_days: int = 30
    is_auto_provision: bool = False
    auto_provision_volume_gb: Optional[int] = None
    provision_server_id: Optional[int] = None
    provision_target_values: Optional[List[str]] = None
    extra_panel_target_values: Optional[Dict[str, List[str]]] = None
    provision_ssh_node_id: Optional[int] = None
    provision_ssh_protocol: Optional[str] = None
    extra_panel_ids: Optional[List[int]] = None
    extra_ssh_node_ids: Optional[List[int]] = None
    payment_methods: Optional[List[str]] = None
    compare_price: Optional[int] = None  # قیمت قبل از تخفیف (نمایشی)
    discount_days: Optional[int] = None  # مدت اعتبار تخفیف (روز)؛ 0 = بدون محدودیت زمانی
    discount_max_uses: Optional[int] = None  # سقف تعداد خرید با تخفیف؛ 0 = بدون سقف
    base_users: int = 0
    extra_user_price: int = 0
    max_users: int = 0
    renew_rules: Optional[dict] = None  # قوانین تمدید کامل (renewal_rules.py)
    ai_description: str = ""  # توضیح برای راهنمای خرید هوشمند (به کاربر نمایش داده نمی‌شود)
    product_kind: str = "config"  # config | panel_account (فقط هنگام ساخت)
    start_on_first_use: Optional[bool] = None  # True=زمان از اولین اتصال، False=از لحظه خرید، None=طبق تنظیم پنل


def _checked_product_first_use(value, server_id, ssh_node_id=None, multi=False, extra_panel_ids=None):
    """None برای محصول بدون مقصد مستقیم (اثری ندارد)؛ وگرنه bool معتبر.
    برای محصول چندپنلی/نودی همه‌ی پنل‌های VPN باید On-hold را پشتیبانی کنند (نودها محدودیتی ندارند)."""
    if value is None:
        return None
    if not server_id and not ssh_node_id:
        return None
    if value:
        for sid in ([server_id] if server_id else []) + [int(x) for x in (extra_panel_ids or [])]:
            server = db.get_panel_server(int(sid))
            if server and server["panel_type"] not in PANEL_ONHOLD_TYPES:
                raise HTTPException(400, tr("این نوع پنل شروع زمان از اولین اتصال را پشتیبانی نمی‌کند."))
    return bool(value)


@app.get("/api/products")
def api_products(admin=Depends(require_permission("catalog"))):
    products = rows_to_list(db.get_all_products())
    _paths = db.get_category_path_names()
    for _p in products:
        _p["category_name"] = _paths.get(_p.get("category_id"), _p.get("category_name"))
    for p in products:
        p["stock"] = db.count_available_configs(p["id"])
        extra = db.get_product_extra_targets(p["id"])
        p["extra_panel_ids"] = extra["panels"]
        p["extra_ssh_node_ids"] = extra["ssh"]
        p["extra_panel_target_configs"] = extra.get("panel_target_configs", {})
        p["capabilities"] = product_capabilities(db, p)
        if p.get("provision_server_id"):
            _provision_panel = db.get_panel_server(p["provision_server_id"])
            p["provision_panel_type"] = _provision_panel["panel_type"] if _provision_panel else None
            if p.get("start_on_first_use") is None:
                p["start_on_first_use_effective"] = bool(_provision_panel and _provision_panel["start_on_first_use"])
            else:
                p["start_on_first_use_effective"] = bool(p["start_on_first_use"])
        else:
            p["provision_panel_type"] = None
    return products


@app.get("/api/products/multi-target-info")
def api_products_multi_target_info(admin=Depends(require_any_permission("catalog", "settings"))):
    """چند پنل/نود برای یک محصول (و ترکیب پنل+نود) فقط وقتی ساب اختصاصی فعال است ممکن است."""
    import dedicated_sub
    return {"dsub_enabled": bool(dedicated_sub.is_enabled(db))}


@app.get("/api/panel-servers-lite")
def api_panel_servers_lite(admin=Depends(require_permission("catalog"))):
    """لیست سبک پنل‌ها (فقط id/name) برای انتخاب پنل موقع ساخت محصول اتصال مستقیم."""
    from panel_capabilities import provider_capabilities
    return [{"id": s["id"], "name": s["name"], "panel_type": s["panel_type"],
             "supports_user_limit": provider_capabilities(s["panel_type"])[USER_LIMIT],
             "onhold_supported": s["panel_type"] in PANEL_ONHOLD_TYPES,
             "start_on_first_use": bool(_row_get(s, "start_on_first_use", 0)),
             "dsub_enabled": bool(_row_get(s, "dsub_profile_id", None)) or _row_get(s, "dsub_enabled", 1) is None or int(_row_get(s, "dsub_enabled", 1)) != 0}
            for s in db.get_panel_servers(active_only=True)]

@app.get("/api/panel-servers/{server_id}/product-targets")
async def api_panel_product_targets(server_id: int, admin=Depends(require_any_permission("catalog", "settings"))):
    """Fetch live selectable destinations for one connected VPN panel."""
    server = db.get_panel_server(server_id)
    if not server or not server["is_active"]:
        raise HTTPException(404, tr("پنل فعال یافت نشد."))
    try:
        from product_targets import list_product_targets
        return await list_product_targets(server)
    except Exception as exc:
        logger.warning("web admin product-target discovery failed for panel %s: %s", server_id, exc)
        raise HTTPException(400, tr(f"دریافت فهرست مقصدهای پنل ناموفق بود: {str(exc)[:220]}"))


class PaygSettingsBody(BaseModel):
    enabled: Optional[bool] = None
    rate: Optional[int] = None
    cycle_seconds: Optional[int] = None
    max_services: Optional[int] = None
    delivery_text: Optional[str] = None
    status_text_active: Optional[str] = None
    status_text_inactive: Optional[str] = None
    min_balance: Optional[int] = None
    alert1_mode: Optional[str] = None
    alert1_value: Optional[int] = None
    alert1_text: Optional[str] = None
    alert2_mode: Optional[str] = None
    alert2_value: Optional[int] = None
    alert2_text: Optional[str] = None
    alert3_mode: Optional[str] = None
    alert3_value: Optional[int] = None
    alert3_text: Optional[str] = None
    payg_name: Optional[str] = None
    payg_emoji: Optional[str] = None
    payg_color: Optional[str] = None
    retention_days: Optional[int] = None


class PaygTargetBody(BaseModel):
    values: List[str] = []


class PaygPanelCostsBody(BaseModel):
    entries: List[Dict[str, Any]] = []


class AccountingConfigBody(BaseModel):
    constants: Dict[str, Any] = {}
    formulas: Dict[str, str] = {}
    round_to: int = 1000
    calc_mode: str = "precise"


class AccountingNodeCostsBody(BaseModel):
    entries: List[Dict[str, Any]] = []


class AccountingSuggestBody(BaseModel):
    kind: str
    panels: List[Dict[str, Any]] = []
    node_ids: List[int] = []
    gb: float = 0
    days: float = 0
    users: float = 1


class PaygModeBody(BaseModel):
    mode: str


class PaygSshBody(BaseModel):
    node_ids: List[int] = []
    protocols: List[str] = []


def _payg_gib() -> int:
    return 1024 ** 3


def _payg_month_key() -> str:
    import payg
    return payg._month_key()


def _payg_prepare():
    import payg
    payg.ensure_schema(db)
    return payg


def _payg_panel_rows(payg) -> list:
    import dedicated_sub
    selected = set(payg.get_payg_panel_ids(db))
    targets = payg.get_payg_targets(db)
    dsub_off = {int(server["id"]) for server in db.get_panel_servers(True)
                if not dedicated_sub.panel_enabled(db, int(server["id"]))}
    rows = []
    for server in db.get_panel_servers(True):
        sid = int(server["id"])
        info = db.get_panel_capacity_info(sid) or {}
        rows.append({
            "id": sid,
            "name": server["name"],
            "panel_type": server["panel_type"],
            "selected": sid in selected,
            "dsub_enabled": sid not in dsub_off,
            "has_target": sid in targets,
            "target_count": payg._target_count(targets[sid]) if sid in targets else 0,
            "active_services": int(info.get("active_services") or 0),
            "max_services": info.get("max_services"),
        })
    return rows


def _payg_ssh_rows(payg) -> list:
    import ssh_service
    picked = set(payg.get_payg_ssh_nodes(db))
    rows = []
    for node in db.list_ssh_nodes(True):
        if node.get("node_type") != "linux":
            continue
        rows.append({
            "id": int(node["id"]),
            "name": node.get("name") or f"#{node['id']}",
            "host": node.get("host") or "",
            "protocols": ssh_service.node_protocols(node),
            "selected": int(node["id"]) in picked,
        })
    return rows


@app.get("/api/payg/overview")
def api_payg_overview(admin=Depends(require_permission("catalog")), _mt=Depends(require_full_access_tenant)):
    payg = _payg_prepare()
    import dedicated_sub
    from ssh_service import SUPPORTED_PROTOCOLS
    month = _payg_month_key()
    with db._get_conn() as conn:
        stats = conn.execute(
            "SELECT COUNT(*) total, "
            "SUM(CASE WHEN status='active' THEN 1 ELSE 0 END) active, "
            "SUM(CASE WHEN status='suspended_admin' THEN 1 ELSE 0 END) suspended, "
            "SUM(CASE WHEN status='active' AND last_balance<=0 THEN 1 ELSE 0 END) zero_balance "
            "FROM payg_accounts").fetchone()
        revenue = conn.execute(
            "SELECT COALESCE(SUM(amount),0) n FROM payg_transactions WHERE strftime('%Y-%m',created_at,'+3 hours','+30 minutes')=?",
            (month,)).fetchone()["n"]
        used = conn.execute(
            "SELECT COALESCE(SUM(month_used_bytes),0) n FROM payg_accounts WHERE month_key=?",
            (month,)).fetchone()["n"]
    return {
        "enabled": db.get_setting("payg_enabled", "1") == "1",
        "rate": payg.get_rates(db)[0],
        "legacy_tiered": len(set(payg.get_rates(db))) > 1,
        "cycle_seconds": max(60, int(db.get_setting("payg_cycle_seconds", "600") or 600)),
        "max_services": int(db.get_setting("payg_max_services_per_user", "5") or 5),
        "min_balance": payg.get_min_balance(db),
        "alert1_mode": payg.get_first_alert(db)[0],
        "alert1_value": payg.get_first_alert(db)[1],
        "alert1_text": db.get_setting(payg.PAYG_ALERT1_TEXT_KEY, "") or "",
        "alert1_text_max": payg.PAYG_ALERT1_TEXT_MAX,
        "alert2_mode": payg.get_alert(db, 2)[0],
        "alert2_value": payg.get_alert(db, 2)[1],
        "alert2_text": db.get_setting(payg.PAYG_ALERT2_TEXT_KEY, "") or "",
        "alert3_mode": payg.get_alert(db, 3)[0],
        "alert3_value": payg.get_alert(db, 3)[1],
        "alert3_text": db.get_setting(payg.PAYG_CUT_TEXT_KEY, "") or "",
        "payg_name": (db.get_setting(payg.PAYG_NAME_KEY, "") or "").strip(),
        "retention_days": payg.get_retention_days(db),
        "payg_emoji": (db.get_setting(payg.PAYG_EMOJI_KEY, "") or "").strip(),
        "payg_color": payg.get_payg_color(db),
        "payg_emoji_default": payg.PAYG_EMOJI_DEFAULT,
        "payg_emoji_max": payg.PAYG_EMOJI_MAX,
        "payg_name_default": payg._DEFAULT_NAME,
        "payg_name_max": payg.PAYG_NAME_MAX,
        "delivery_text": db.get_setting(payg.PAYG_DELIVERY_TEXT_KEY, "") or "",
        "delivery_has_photo": bool(db.get_setting(payg.PAYG_DELIVERY_PHOTO_KEY, "")),
        "delivery_text_max": payg.PAYG_DELIVERY_TEXT_MAX,
        # فیلد «متن صفحه»: اگر متنی ذخیره نشده، متن پیش‌فرض فعال ربات داخل فیلد نشان داده می‌شود
        "status_text_active": (db.get_setting(payg.PAYG_STATUS_TEXT_ACTIVE_KEY, "") or "").strip() or payg.default_status_template(True),
        "status_text_inactive": (db.get_setting(payg.PAYG_STATUS_TEXT_INACTIVE_KEY, "") or "").strip() or payg.default_status_template(False),
        "status_text_active_default": payg.default_status_template(True),
        "status_text_inactive_default": payg.default_status_template(False),
        "status_text_max": payg.PAYG_STATUS_TEXT_MAX,
        "mode": payg.get_payg_mode(db),
        "dsub_enabled": bool(dedicated_sub.is_enabled(db)),
        "ssh_protocols": payg.get_payg_ssh_protocols(db),
        "supported_protocols": list(SUPPORTED_PROTOCOLS),
        "panels": _payg_panel_rows(payg),
        "ssh_nodes": _payg_ssh_rows(payg),
        "stats": {
            "total": int(stats["total"] or 0),
            "active": int(stats["active"] or 0),
            "suspended": int(stats["suspended"] or 0),
            "zero_balance": int(stats["zero_balance"] or 0),
            "month_used_bytes": int(used or 0),
            "month_revenue": int(revenue or 0),
        },
    }


@app.post("/api/payg/settings")
def api_payg_settings(body: PaygSettingsBody, admin=Depends(require_permission("catalog")), _mt=Depends(require_full_access_tenant)):
    payg = _payg_prepare()
    changes = []
    if body.rate is not None:
        rate = int(body.rate)
        if not 1 <= rate <= 10**9:
            raise HTTPException(400, tr("قیمت هر گیگ باید عددی مثبت باشد."))
        db.set_setting("payg_rates", json.dumps([rate] * 4))
        changes.append(f"rate={rate}")
    if body.cycle_seconds is not None:
        if not 60 <= int(body.cycle_seconds) <= 86400:
            raise HTTPException(400, tr("چرخه تسویه باید بین ۶۰ تا ۸۶۴۰۰ ثانیه باشد."))
        db.set_setting("payg_cycle_seconds", str(int(body.cycle_seconds)))
        changes.append(f"cycle_seconds={int(body.cycle_seconds)}")
    if body.max_services is not None:
        if not 1 <= int(body.max_services) <= 100:
            raise HTTPException(400, tr("حداکثر سرویس هر کاربر باید بین ۱ تا ۱۰۰ باشد."))
        db.set_setting("payg_max_services_per_user", str(int(body.max_services)))
        changes.append(f"max_services={int(body.max_services)}")
    if body.enabled is not None:
        db.set_setting("payg_enabled", "1" if body.enabled else "0")
        changes.append(f"enabled={int(bool(body.enabled))}")
    if body.min_balance is not None:
        if not 0 <= int(body.min_balance) <= payg.PAYG_MIN_BALANCE_MAX:
            raise HTTPException(400, tr("حداقل موجودی باید عددی بین ۰ و ۱۰ میلیارد تومان باشد."))
        db.set_setting(payg.PAYG_MIN_BALANCE_KEY, str(int(body.min_balance)))
        changes.append(f"min_balance={int(body.min_balance)}")
    if body.retention_days is not None:
        if not 0 <= int(body.retention_days) <= payg.PAYG_RETENTION_MAX:
            raise HTTPException(400, tr("مهلت نگهداری باید بین ۰ تا ۳۶۵۰ روز باشد."))
        db.set_setting(payg.PAYG_RETENTION_KEY, str(int(body.retention_days)))
        changes.append(f"retention_days={int(body.retention_days)}")
    if body.payg_name is not None:
        name = " ".join(body.payg_name.split())
        if len(name) > payg.PAYG_NAME_MAX:
            raise HTTPException(400, tr(f"نام اشتراک نمی‌تواند بیشتر از {payg.PAYG_NAME_MAX} نویسه باشد."))
        db.set_setting(payg.PAYG_NAME_KEY, name)
        payg._name_state["at"] = 0.0
        changes.append("payg_name")
    if body.payg_emoji is not None:
        emoji = "".join(body.payg_emoji.split())
        if len(emoji) > payg.PAYG_EMOJI_MAX:
            raise HTTPException(400, tr(f"ایموجی نمی‌تواند بیشتر از {payg.PAYG_EMOJI_MAX} نویسه باشد."))
        db.set_setting(payg.PAYG_EMOJI_KEY, emoji)
        changes.append("payg_emoji")
    if body.payg_color is not None:
        color = body.payg_color.strip().lower()
        if color == "default":
            color = payg.PAYG_COLOR_DEFAULT
        if color != "" and color not in payg.PAYG_COLORS:
            raise HTTPException(400, tr("رنگ دکمه نامعتبر است."))
        db.set_setting(payg.PAYG_COLOR_KEY, color)
        changes.append("payg_color")
    for n in (1, 2, 3):
        b_mode, b_value, b_text = (getattr(body, f"alert{n}_mode"), getattr(body, f"alert{n}_value"), getattr(body, f"alert{n}_text"))
        mode_key, value_key, text_key = payg._ALERT_KEYS[n][:3]
        if b_mode is not None or b_value is not None:
            mode = (b_mode if b_mode is not None else payg.get_alert(db, n)[0]).strip()
            if mode not in ("percent", "toman"):
                raise HTTPException(400, tr("نوع آستانه هشدار باید درصد یا تومان باشد."))
            value = int(b_value if b_value is not None else payg.get_alert(db, n)[1])
            cap = 100 if mode == "percent" else payg.PAYG_MIN_BALANCE_MAX
            if not 0 <= value <= cap:
                raise HTTPException(400, tr("آستانه هشدار باید بین ۰ تا ۱۰۰ درصد باشد." if mode == "percent" else "مبلغ آستانه هشدار باید عددی مثبت (یا ۰ برای خاموش) باشد."))
            db.set_setting(mode_key, mode)
            db.set_setting(value_key, str(value))
            changes.append(f"alert{n}={mode}:{value}")
        if b_text is not None:
            text = b_text.strip()
            if len(text) > payg.PAYG_ALERT1_TEXT_MAX:
                raise HTTPException(400, tr(f"متن هشدار نمی‌تواند بیشتر از {payg.PAYG_ALERT1_TEXT_MAX} نویسه باشد."))
            db.set_setting(text_key, text)
            changes.append(f"alert{n}_text")
    if body.delivery_text is not None:
        text = body.delivery_text.strip()
        if len(text) > payg.PAYG_DELIVERY_TEXT_MAX:
            raise HTTPException(400, tr(f"متن پیام نمی‌تواند بیشتر از {payg.PAYG_DELIVERY_TEXT_MAX} نویسه باشد."))
        db.set_setting(payg.PAYG_DELIVERY_TEXT_KEY, text)
        changes.append("delivery_text")
    for field, key in (("status_text_active", payg.PAYG_STATUS_TEXT_ACTIVE_KEY),
                       ("status_text_inactive", payg.PAYG_STATUS_TEXT_INACTIVE_KEY)):
        value = getattr(body, field)
        if value is not None:
            value = value.strip()
            if len(value) > payg.PAYG_STATUS_TEXT_MAX:
                raise HTTPException(400, tr(f"متن صفحه‌ی وضعیت نمی‌تواند بیشتر از {payg.PAYG_STATUS_TEXT_MAX} نویسه باشد."))
            # برابر با متن پیش‌فرض = «خالی» (پیام پیش‌فرض ربات، با ترجمه‌ی خودکار برای زبان‌های دیگر)
            if value.replace("\r\n", "\n") == payg.default_status_template(field == "status_text_active").strip():
                value = ""
            db.set_setting(key, value)
            changes.append(field)
    if changes:
        db.log_admin_action(admin["id"], "payg_settings_change", f"{', '.join(changes)} (پنل وب - {admin['username']})", "setting", "payg")
    return {"ok": True}


@app.post("/api/payg/delivery-photo")
async def api_payg_delivery_photo_set(photo: UploadFile = File(...), admin=Depends(require_permission("catalog")), _mt=Depends(require_full_access_tenant)):
    payg = _payg_prepare()
    ctype = (photo.content_type or "").lower()
    if ctype not in ("image/jpeg", "image/png", "image/webp"):
        raise HTTPException(400, tr("فقط تصویر JPG، PNG یا WEBP مجاز است."))
    content = await photo.read()
    if not content:
        raise HTTPException(400, tr("فایل انتخاب‌شده خالی است."))
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(400, tr("حجم تصویر نباید بیشتر از ۱۰ مگابایت باشد."))
    file_id = await tg_upload_photo_get_file_id(_bot_token(), _tenant_owner_chat_id(), content,
                                                filename=photo.filename or "payg.jpg", content_type=ctype)
    if not file_id:
        raise HTTPException(502, tr("آپلود تصویر در تلگرام ناموفق بود. ربات باید روشن باشد و مالک ربات را استارت کرده باشد."))
    await asyncio.to_thread(db.set_setting, payg.PAYG_DELIVERY_PHOTO_KEY, file_id)
    await asyncio.to_thread(db.log_admin_action, admin["id"], "payg_delivery_photo_set", f"(پنل وب - {admin['username']})", "setting", "payg")
    return {"ok": True}


@app.delete("/api/payg/delivery-photo")
async def api_payg_delivery_photo_delete(admin=Depends(require_permission("catalog")), _mt=Depends(require_full_access_tenant)):
    payg = _payg_prepare()
    await asyncio.to_thread(db.set_setting, payg.PAYG_DELIVERY_PHOTO_KEY, "")
    await asyncio.to_thread(db.log_admin_action, admin["id"], "payg_delivery_photo_delete", f"(پنل وب - {admin['username']})", "setting", "payg")
    return {"ok": True}


@app.get("/api/payg/delivery-photo")
async def api_payg_delivery_photo_get(admin=Depends(require_permission("catalog")), _mt=Depends(require_full_access_tenant)):
    payg = _payg_prepare()
    file_id = await asyncio.to_thread(db.get_setting, payg.PAYG_DELIVERY_PHOTO_KEY, "")
    if not file_id:
        raise HTTPException(404, tr("عکسی ثبت نشده است."))
    result = await fetch_telegram_file(_bot_token(), file_id)
    if not result:
        raise HTTPException(502, tr("دریافت تصویر از تلگرام ناموفق بود."))
    content, content_type = result
    return Response(content=content, media_type=content_type, headers={"Cache-Control": "private, max-age=300"})


def _payg_save_panels(payg, ids: set, targets: dict):
    import dedicated_sub
    ordered = dedicated_sub.sort_panel_ids(db, ids)
    db.set_setting("payg_panel_server_ids", json.dumps(ordered))
    db.set_setting("payg_panel_server_id", str(ordered[0]) if ordered else "")
    payg._save_payg_targets(db, targets)


@app.put("/api/payg/targets/{server_id}")
async def api_payg_set_target(server_id: int, body: PaygTargetBody, admin=Depends(require_permission("catalog")), _mt=Depends(require_full_access_tenant)):
    payg = _payg_prepare()
    server = db.get_panel_server(server_id)
    if not server or not server["is_active"]:
        raise HTTPException(404, tr("پنل فعال یافت نشد."))
    import dedicated_sub
    off_message = dedicated_sub.panels_dsub_off_message(db, [server_id])
    if off_message:
        raise HTTPException(400, tr(off_message))
    try:
        from product_targets import list_product_targets, build_target_config
        info = await list_product_targets(server)
    except Exception as exc:
        raise HTTPException(400, tr(f"دریافت فهرست مقصدهای پنل ناموفق بود: {str(exc)[:220]}"))
    ids = set(payg.get_payg_panel_ids(db))
    targets = payg.get_payg_targets(db)
    if not (info.get("choices") or []):
        ids.add(server_id)
        targets.pop(server_id, None)
    else:
        if not body.values:
            raise HTTPException(400, tr("حداقل یک اینباند یا گروه انتخاب کنید."))
        norm = {"field": info.get("field", "group_ids"), "kind": info.get("kind", "list"), "choices": info.get("choices") or []}
        try:
            targets[server_id] = build_target_config(server, body.values, norm)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        ids.add(server_id)
    _payg_save_panels(payg, ids, targets)
    db.log_admin_action(admin["id"], "payg_target_set", f"panel={server_id} targets={len(body.values)} (پنل وب - {admin['username']})", "setting", "payg")
    return {"ok": True}


@app.delete("/api/payg/targets/{server_id}")
def api_payg_remove_target(server_id: int, admin=Depends(require_permission("catalog")), _mt=Depends(require_full_access_tenant)):
    payg = _payg_prepare()
    ids = set(payg.get_payg_panel_ids(db))
    ids.discard(server_id)
    targets = payg.get_payg_targets(db)
    targets.pop(server_id, None)
    _payg_save_panels(payg, ids, targets)
    db.log_admin_action(admin["id"], "payg_target_remove", f"panel={server_id} (پنل وب - {admin['username']})", "setting", "payg")
    return {"ok": True}


@app.get("/api/payg/targets/{server_id}")
async def api_payg_get_target(server_id: int, admin=Depends(require_permission("catalog")), _mt=Depends(require_full_access_tenant)):
    payg = _payg_prepare()
    server = db.get_panel_server(server_id)
    if not server or not server["is_active"]:
        raise HTTPException(404, tr("پنل فعال یافت نشد."))
    try:
        from product_targets import list_product_targets
        info = await list_product_targets(server)
    except Exception as exc:
        raise HTTPException(400, tr(f"دریافت فهرست مقصدهای پنل ناموفق بود: {str(exc)[:220]}"))
    choices = info.get("choices") or []
    cfg = payg.get_payg_targets(db).get(server_id)
    value = (cfg or {}).get("value")
    if isinstance(value, dict):
        selected = [f"{proto}::{item}" for proto, items in value.items() for item in (items or [])]
    elif isinstance(value, list):
        selected = [str(x) for x in value]
    elif value in (None, ""):
        selected = []
    else:
        selected = [str(value)]
    allowed = {str(c.get("value")) for c in choices}
    return {
        "choices": choices,
        "selected": [v for v in selected if v in allowed],
        "is_member": server_id in set(payg.get_payg_panel_ids(db)),
    }


async def _panel_cost_payload(configured: dict) -> dict:
    from product_targets import list_product_targets
    result = []
    for server_row in db.get_panel_servers(active_only=True):
        server = dict(server_row)
        sid = int(server["id"])
        info = {}
        try:
            info = await list_product_targets(server)
            choices = info.get("choices") or []
        except Exception as exc:
            logger.warning("PAYG cost target discovery failed for panel %s: %s", sid, exc)
            choices = []
        panel_costs = configured.get(str(sid), {})
        rows = []
        # The panel-wide default is also used by the legacy personal-plan flow,
        # where the customer selects a panel but not a specific inbound/group.
        rates = panel_costs.get("*", {})
        rows.append({"target_key": "*", "label": "تعرفه پیش‌فرض پنل",
                     "gb_rate": int(rates.get("gb_rate", 0) or 0),
                     "day_rate": int(rates.get("day_rate", 0) or 0),
                     "user_rate": int(rates.get("user_rate", 0) or 0)})
        for choice in choices:
            key = str(choice.get("value", ""))
            if not key:
                continue
            rates = panel_costs.get(key, {})
            rows.append({"target_key": key, "label": str(choice.get("label") or key),
                         "gb_rate": int(rates.get("gb_rate", 0) or 0),
                         "day_rate": int(rates.get("day_rate", 0) or 0),
                         "user_rate": int(rates.get("user_rate", 0) or 0)})
        result.append({"id": sid, "name": server.get("name") or f"#{sid}",
                       "target_label": info.get("kind") or info.get("field") or "گروه / اینباند",
                       "rows": rows})
    return {"panels": result}




@app.get("/api/payg/costs")
async def api_payg_costs(admin=Depends(require_permission("catalog")), _mt=Depends(require_full_access_tenant)):
    """Read live group/inbound choices and their independent sales tariffs."""
    payg = _payg_prepare()
    return await _panel_cost_payload(payg.get_panel_costs(db))


@app.get("/api/accounting/panel-costs")
async def api_accounting_panel_costs(admin=Depends(require_permission("catalog")), _mt=Depends(require_full_access_tenant)):
    import accounting
    return await _panel_cost_payload(accounting.panel_costs(db))


@app.put("/api/accounting/panel-costs/{server_id}")
async def api_accounting_save_panel_costs(server_id: int, body: PaygPanelCostsBody, admin=Depends(require_permission("catalog")), _mt=Depends(require_full_access_tenant)):
    import accounting
    server = db.get_panel_server(server_id)
    if not server:
        raise HTTPException(404, tr("پنل یافت نشد."))
    from product_targets import list_product_targets
    try:
        info = await list_product_targets(server)
        allowed = {"*"} | {str(x.get("value")) for x in (info.get("choices") or []) if isinstance(x, dict) and x.get("value") not in (None, "")}
        if any(str(x.get("target_key", "")) not in allowed for x in body.entries if isinstance(x, dict)):
            raise ValueError("یکی از گروه‌ها یا اینباندهای انتخاب‌شده معتبر نیست؛ فهرست مقصدها را دوباره بارگذاری کنید.")
        saved = accounting.save_panel_costs(db, server_id, body.entries)
    except ValueError as exc:
        raise HTTPException(400, tr(str(exc)))
    db.log_admin_action(admin["id"], "accounting_panel_costs_change", f"panel={server_id} targets={len(saved)} (پنل وب - {admin['username']})", "setting", "accounting")
    return {"ok": True, "count": len(saved)}


@app.get("/api/accounting/suggest-tariff/{server_id}")
def api_accounting_suggest_tariff(server_id: int, admin=Depends(require_permission("catalog")), _mt=Depends(require_full_access_tenant)):
    import accounting
    return {"rates": accounting.suggest_tariff(db, server_id)}


@app.put("/api/payg/costs/{server_id}")
async def api_payg_save_costs(server_id: int, body: PaygPanelCostsBody, admin=Depends(require_permission("catalog")), _mt=Depends(require_full_access_tenant)):
    payg = _payg_prepare()
    server = db.get_panel_server(server_id)
    if not server:
        raise HTTPException(404, tr("پنل یافت نشد."))
    from product_targets import list_product_targets
    try:
        info = await list_product_targets(server)
        allowed = {"*"} | {str(x.get("value")) for x in (info.get("choices") or []) if isinstance(x, dict) and x.get("value") not in (None, "")}
        invalid = [str(x.get("target_key", "")) for x in body.entries if isinstance(x, dict) and str(x.get("target_key", "")) not in allowed]
        if invalid:
            raise ValueError("یکی از گروه‌ها یا اینباندهای انتخاب‌شده معتبر نیست؛ فهرست مقصدها را دوباره بارگذاری کنید.")
        saved = payg.save_panel_costs(db, server_id, body.entries)
    except ValueError as exc:
        raise HTTPException(400, tr(str(exc)))
    db.log_admin_action(admin["id"], "payg_panel_costs_change",
                        f"panel={server_id} targets={len(saved)} (پنل وب - {admin['username']})", "setting", "payg")
    return {"ok": True, "count": len(saved)}


@app.get("/api/accounting/config")
def api_accounting_config(admin=Depends(require_permission("catalog")), _mt=Depends(require_full_access_tenant)):
    import accounting
    return accounting.get_config(db)


@app.put("/api/accounting/config")
def api_accounting_save_config(body: AccountingConfigBody, admin=Depends(require_permission("catalog")), _mt=Depends(require_full_access_tenant)):
    import accounting
    try:
        cfg = accounting.save_config(db, body.dict())
    except ValueError as exc:
        raise HTTPException(400, tr(str(exc)))
    db.log_admin_action(admin["id"], "accounting_formulas_change", f"(پنل وب - {admin['username']})", "setting", "accounting")
    return cfg


@app.get("/api/accounting/node-costs")
def api_accounting_node_costs(admin=Depends(require_permission("catalog")), _mt=Depends(require_full_access_tenant)):
    import accounting
    costs = accounting.get_node_costs(db)
    nodes = []
    for node in db.list_ssh_nodes(active_only=True):
        row = dict(node)
        if row.get("node_type") != "linux":
            continue
        nodes.append({"id": int(row["id"]), "name": row.get("name") or f"#{row['id']}",
                      **{f: int((costs.get(str(row["id"])) or {}).get(f, 0) or 0) for f in accounting.RATE_FIELDS}})
    return {"nodes": nodes}


@app.put("/api/accounting/node-costs")
def api_accounting_save_node_costs(body: AccountingNodeCostsBody, admin=Depends(require_permission("catalog")), _mt=Depends(require_full_access_tenant)):
    import accounting
    try:
        saved = accounting.save_node_costs(db, body.entries)
    except (ValueError, TypeError) as exc:
        raise HTTPException(400, tr(str(exc)))
    db.log_admin_action(admin["id"], "accounting_node_costs_change", f"nodes={len(saved)} (پنل وب - {admin['username']})", "setting", "accounting")
    return {"ok": True, "count": len(saved)}


@app.post("/api/accounting/suggest")
def api_accounting_suggest(body: AccountingSuggestBody, admin=Depends(require_permission("catalog")), _mt=Depends(require_full_access_tenant)):
    import accounting
    try:
        return accounting.suggest(db, body.kind, body.panels, body.node_ids, body.gb, body.days, body.users)
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(400, tr(str(exc)))


@app.get("/api/accounting/suggest-payg")
def api_accounting_suggest_payg(admin=Depends(require_permission("catalog")), _mt=Depends(require_full_access_tenant)):
    import accounting
    try:
        return accounting.suggest_payg_rate(db)
    except ValueError as exc:
        raise HTTPException(400, tr(str(exc)))


@app.post("/api/payg/mode")
def api_payg_mode(body: PaygModeBody, admin=Depends(require_permission("catalog")), _mt=Depends(require_full_access_tenant)):
    _payg_prepare()
    if body.mode not in ("balance", "all"):
        raise HTTPException(400, tr("حالت نامعتبر است."))
    if body.mode == "all":
        import dedicated_sub
        if not dedicated_sub.is_enabled(db):
            raise HTTPException(400, tr("برای حالت «همه مقصدها» ابتدا ساب اختصاصی را روشن کنید."))
    db.set_setting("payg_target_mode", body.mode)
    db.log_admin_action(admin["id"], "payg_mode_change", f"mode={body.mode} (پنل وب - {admin['username']})", "setting", "payg")
    return {"ok": True}


@app.put("/api/payg/ssh")
def api_payg_ssh(body: PaygSshBody, admin=Depends(require_permission("catalog")), _mt=Depends(require_full_access_tenant)):
    _payg_prepare()
    from ssh_service import SUPPORTED_PROTOCOLS
    valid_nodes = {int(n["id"]) for n in db.list_ssh_nodes(True) if n.get("node_type") == "linux"}
    node_ids = sorted({int(x) for x in body.node_ids if int(x) in valid_nodes})
    protocols = [p for p in SUPPORTED_PROTOCOLS if p in {str(x).strip().lower() for x in body.protocols}]
    if not protocols:
        protocols = ["ssh"]
    db.set_setting("payg_ssh_node_ids", json.dumps(node_ids))
    db.set_setting("payg_ssh_protocols", json.dumps(protocols))
    db.log_admin_action(admin["id"], "payg_ssh_change", f"nodes={node_ids} protocols={protocols} (پنل وب - {admin['username']})", "setting", "payg")
    return {"ok": True}


@app.post("/api/payg/clear")
def api_payg_clear(admin=Depends(require_permission("catalog")), _mt=Depends(require_full_access_tenant)):
    payg = _payg_prepare()
    _payg_save_panels(payg, set(), {})
    db.set_setting("payg_ssh_node_ids", "[]")
    db.log_admin_action(admin["id"], "payg_targets_clear", f"(پنل وب - {admin['username']})", "setting", "payg")
    return {"ok": True}


@app.get("/api/payg/accounts")
def api_payg_accounts(offset: int = 0, limit: int = 25, q: str = "", admin=Depends(require_permission("catalog")), _mt=Depends(require_full_access_tenant)):
    _payg_prepare()
    limit = max(1, min(int(limit), 100))
    offset = max(0, int(offset))
    where, args = "", []
    term = (q or "").strip()
    if term.isdigit():
        where, args = "WHERE a.user_id=?", [int(term)]
    with db._get_conn() as conn:
        total = conn.execute(f"SELECT COUNT(*) n FROM payg_accounts a {where}", args).fetchone()["n"]
        rows = conn.execute(
            "SELECT a.user_id,a.status,a.month_used_bytes,a.month_cost,a.last_balance,a.updated_at,"
            "(SELECT COUNT(*) FROM payg_services s WHERE s.user_id=a.user_id) services "
            f"FROM payg_accounts a {where} ORDER BY a.updated_at DESC LIMIT ? OFFSET ?",
            args + [limit, offset]).fetchall()
    items = []
    for r in rows:
        items.append({
            "user_id": int(r["user_id"]),
            "status": r["status"],
            "month_used_bytes": int(r["month_used_bytes"] or 0),
            "month_cost": int(r["month_cost"] or 0),
            "balance": int(db.get_wallet_credit(int(r["user_id"])) or 0),
            "services": int(r["services"] or 0),
            "updated_at": r["updated_at"],
        })
    return {"items": items, "total": int(total or 0), "offset": offset, "limit": limit}


@app.get("/api/payg/accounts/{user_id}")
def api_payg_account_detail(user_id: int, admin=Depends(require_permission("catalog")), _mt=Depends(require_full_access_tenant)):
    _payg_prepare()
    with db._get_conn() as conn:
        row = conn.execute("SELECT * FROM payg_accounts WHERE user_id=?", (user_id,)).fetchone()
        if not row:
            raise HTTPException(404, tr("برای این کاربر حساب PayG ثبت نشده است."))
        services = conn.execute(
            "SELECT ps.id,ps.service_kind,ps.service_id,ps.last_billed_bytes,ps.panel_server_id,ps.target_key,ps.user_capacity,ps.charged_users,ps.is_active,ps.day_billed_until,s.used_bytes,s.reported_at,s.source "
            "FROM payg_services ps LEFT JOIN usage_snapshots s ON s.service_kind=ps.service_kind AND s.service_id=ps.service_id "
            "WHERE ps.user_id=?", (user_id,)).fetchall()
        txs = conn.execute(
            "SELECT service_kind,service_id,used_bytes,amount,rate_snapshot,created_at FROM payg_transactions WHERE user_id=? ORDER BY id DESC LIMIT 50",
            (user_id,)).fetchall()
        spent = conn.execute(
            "SELECT COUNT(*) n,COALESCE(SUM(amount),0) spent FROM payg_transactions WHERE user_id=?", (user_id,)).fetchone()
    pool = db.get_quota_usage(int(row["quota_pool_id"])) if row["quota_pool_id"] else None
    return {
        "user_id": user_id,
        "status": row["status"],
        "balance": int(db.get_wallet_credit(user_id) or 0),
        "month_used_bytes": int(row["month_used_bytes"] or 0),
        "month_cost": int(row["month_cost"] or 0),
        "total_spent": int(spent["spent"] or 0),
        "tx_count": int(spent["n"] or 0),
        "pool": ({"limit_bytes": int(pool["limit_bytes"]), "used_bytes": int(pool["used_bytes"])} if pool else None),
        "services": [{
            "id": int(s["id"]), "kind": s["service_kind"], "service_id": s["service_id"],
            "used_bytes": int(s["used_bytes"] or 0), "billed_bytes": int(s["last_billed_bytes"] or 0),
            "panel_id": s["panel_server_id"], "target_key": s["target_key"],
            "user_capacity": int(s["user_capacity"] or 1), "charged_users": int(s["charged_users"] or 0),
            "is_active": bool(s["is_active"]), "day_billed_until": s["day_billed_until"],
            "reported_at": s["reported_at"], "source": s["source"],
        } for s in services],
        "transactions": [{
            "kind": t["service_kind"], "service_id": t["service_id"], "used_bytes": int(t["used_bytes"]),
            "amount": int(t["amount"]), "rate_snapshot": t["rate_snapshot"], "created_at": t["created_at"],
        } for t in txs],
    }


@app.post("/api/payg/accounts/{user_id}/suspend")
def api_payg_account_suspend(user_id: int, admin=Depends(require_permission("catalog")), _mt=Depends(require_full_access_tenant)):
    payg = _payg_prepare()
    with db._get_conn() as conn:
        row = conn.execute("SELECT quota_pool_id FROM payg_accounts WHERE user_id=?", (user_id,)).fetchone()
        if not row:
            raise HTTPException(404, tr("حساب پیدا نشد."))
        conn.execute("UPDATE payg_accounts SET status='suspended_admin',updated_at=? WHERE user_id=?", (payg._now(), user_id))
    if row["quota_pool_id"]:
        usage = db.get_quota_usage(int(row["quota_pool_id"]))
        used = int((usage or {}).get("used_bytes") or 0)
        db.set_quota_pool_limit(int(row["quota_pool_id"]), max(1, used) / _payg_gib())
    db.log_admin_action(admin["id"], "payg_account_suspend", f"user={user_id} (پنل وب - {admin['username']})", "user", str(user_id))
    return {"ok": True}


@app.post("/api/payg/accounts/{user_id}/resume")
def api_payg_account_resume(user_id: int, admin=Depends(require_permission("catalog")), _mt=Depends(require_full_access_tenant)):
    payg = _payg_prepare()
    with db._get_conn() as conn:
        row = conn.execute("SELECT * FROM payg_accounts WHERE user_id=?", (user_id,)).fetchone()
    if not row:
        raise HTTPException(404, tr("حساب پیدا نشد."))
    balance = int(db.get_wallet_credit(user_id) or 0)
    if balance <= 0:
        raise HTTPException(400, tr("برای فعال‌سازی مجدد ابتدا کاربر باید کیف پولش را شارژ کند."))
    with db._get_conn() as conn:
        conn.execute("UPDATE payg_accounts SET status='active',last_alert_level=0,updated_at=? WHERE user_id=?", (payg._now(), user_id))
    if row["quota_pool_id"]:
        rates = [int(x) for x in json.loads(row["month_rates"] or json.dumps(payg.get_rates(db)))]
        limit = payg._affordable_payg_limit(db, user_id, balance, payg._billing_base_bytes(db, user_id), int(row["month_used_bytes"] or 0), rates)
        db.set_quota_pool_limit(int(row["quota_pool_id"]), limit / _payg_gib())
    db.log_admin_action(admin["id"], "payg_account_resume", f"user={user_id} (پنل وب - {admin['username']})", "user", str(user_id))
    return {"ok": True}


@app.get("/api/payg/report")
def api_payg_report(admin=Depends(require_permission("catalog")), _mt=Depends(require_full_access_tenant)):
    _payg_prepare()
    month = _payg_month_key()
    with db._get_conn() as conn:
        kinds = conn.execute(
            "SELECT service_kind,COUNT(*) tx,COALESCE(SUM(used_bytes),0) bytes,COALESCE(SUM(amount),0) amount "
            "FROM payg_transactions WHERE strftime('%Y-%m',created_at,'+3 hours','+30 minutes')=? GROUP BY service_kind", (month,)).fetchall()
        months = conn.execute(
            "SELECT strftime('%Y-%m',created_at,'+3 hours','+30 minutes') m,COALESCE(SUM(used_bytes),0) bytes,COALESCE(SUM(amount),0) amount "
            "FROM payg_transactions GROUP BY m ORDER BY m DESC LIMIT 6").fetchall()
        current_txs = conn.execute(
            "SELECT service_kind,amount,rate_snapshot FROM payg_transactions "
            "WHERE strftime('%Y-%m',created_at,'+3 hours','+30 minutes')=?", (month,)).fetchall()
    panel_totals = {}
    charge_totals = {"traffic": 0, "days": 0, "users": 0, "legacy": 0}
    for tx in current_txs:
        try:
            snap = json.loads(tx["rate_snapshot"] or "{}")
        except Exception:
            snap = {}
        kind = str(snap.get("type") or "legacy")
        if kind not in charge_totals: kind = "legacy"
        charge_totals[kind] += int(tx["amount"] or 0)
        panel_id = snap.get("panel_id")
        if panel_id:
            key = str(int(panel_id))
            item = panel_totals.setdefault(key, {"panel_id": int(panel_id), "traffic": 0, "days": 0, "users": 0, "total": 0})
            bucket = kind if kind in ("traffic", "days", "users") else "traffic"
            item[bucket] += int(tx["amount"] or 0)
            item["total"] += int(tx["amount"] or 0)
    return {
        "month": month,
        "kinds": [{"kind": r["service_kind"], "tx": int(r["tx"]), "bytes": int(r["bytes"]), "amount": int(r["amount"])} for r in kinds],
        "months": [{"month": r["m"], "bytes": int(r["bytes"]), "amount": int(r["amount"])} for r in months],
        "panels": list(panel_totals.values()), "charges": charge_totals,
    }


@app.get("/api/ssh/nodes-lite")
def api_ssh_nodes_lite(admin=Depends(require_any_permission("catalog", "settings")), _fa=Depends(require_full_access_tenant)):
    """Only active Linux Agent nodes can currently be attached to paid SSH products."""
    import ssh_service
    from panel_capabilities import node_capabilities
    result = []
    for n in db.list_ssh_nodes(active_only=True):
        if n.get("node_type") != "linux":
            continue
        protocols = ssh_service.node_protocols(n)
        if "ssh" not in protocols:
            continue
        result.append({"id": int(n["id"]), "name": n["name"], "host": n["host"],
                       "protocols": protocols, "capabilities": node_capabilities(n, protocols)})
    return result


class ProductReorderBody(BaseModel):
    category_id: int
    product_ids: List[int]


@app.post("/api/products/reorder")
def api_reorder_products(body: ProductReorderBody, admin=Depends(require_permission("catalog"))):
    try:
        db.reorder_products(body.category_id, body.product_ids)
    except ValueError as e:
        raise HTTPException(400, str(e))
    db.log_admin_action(admin["id"], "product_reorder", ",".join(map(str, body.product_ids)), "product")
    return {"ok": True}


@app.post("/api/products")
async def api_add_product(body: ProductBody, admin=Depends(require_permission("catalog"))):
    if body.duration_days < 0:
        raise HTTPException(400, tr("مدت اعتبار نامعتبر است."))
    # هر دو مقصد همزمان مجاز است: محصول ترکیبی VPN+SSH با سهمیه مشترک.
    if body.provision_server_id:
        vpn_server = db.get_panel_server(body.provision_server_id)
        if not vpn_server or not vpn_server["is_active"]:
            raise HTTPException(400, "پنل VPN فعال پیدا نشد.")
    ssh_node = None
    if body.provision_ssh_node_id:
        ssh_node = next((n for n in db.list_ssh_nodes(active_only=True) if int(n["id"]) == int(body.provision_ssh_node_id)), None)
        if not ssh_node or ssh_node.get("node_type") != "linux":
            raise HTTPException(400, "فقط نود Linux Agent فعال برای محصول SSH پشتیبانی می‌شود.")
    ssh_protocol = _checked_ssh_protocol(
        body.provision_ssh_protocol, body.provision_server_id, ssh_node,
        multi=bool(body.extra_panel_ids or body.extra_ssh_node_ids))
    direct_target = bool(body.provision_server_id or body.provision_ssh_node_id)
    target_config = None
    if body.provision_server_id:
        try:
            from product_targets import list_product_targets, build_target_config
            target_info = await list_product_targets(vpn_server)
            choices = target_info.get("choices") or []
            if choices:
                if body.provision_target_values:
                    target_config = build_target_config(vpn_server, body.provision_target_values, target_info)
                elif not (body.extra_panel_ids or body.extra_ssh_node_ids):
                    raise ValueError("برای این پنل حداقل یک گروه یا Inbound انتخاب کنید.")
                # In multi-panel mode the UI submits a separate target list for the
                # primary panel; extra panels are validated independently below.
            elif body.provision_target_values:
                raise ValueError("این پنل مقصد قابل انتخاب زنده‌ای ارائه نمی‌کند.")
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        except Exception as exc:
            logger.warning("product target validation failed for panel %s: %s", body.provision_server_id, exc)
            raise HTTPException(400, tr(f"بررسی مقصدهای پنل ناموفق بود: {str(exc)[:220]}"))
    extra_panels, extra_nodes = _checked_extra_targets(
        body.provision_server_id, body.provision_ssh_node_id, body.extra_panel_ids, body.extra_ssh_node_ids,
        ssh_protocol, admin)
    extra_panel_target_configs = {}
    if extra_panels:
        from product_targets import list_product_targets, build_target_config
        supplied = body.extra_panel_target_values or {}
        for extra_sid in extra_panels:
            extra_server = db.get_panel_server(extra_sid)
            try:
                info = await list_product_targets(extra_server)
                choices = info.get("choices") or []
                values = supplied.get(str(extra_sid), supplied.get(extra_sid))
                if choices and not values:
                    raise ValueError(f"برای پنل {extra_server['name']} باید مقصد مستقل انتخاب کنید.")
                if values:
                    extra_panel_target_configs[int(extra_sid)] = build_target_config(extra_server, values, info)
            except ValueError as exc:
                raise HTTPException(400, str(exc))
            except Exception as exc:
                raise HTTPException(400, tr(f"دریافت مقصدهای پنل {extra_sid} ناموفق بود: {str(exc)[:180]}"))
    # محدودیت کاربر از Capability مرکزی محاسبه می‌شود؛ نودهای SSH عمداً در این
    # تصمیم دخالت ندارند و همهٔ پنل‌های VPN باید این قابلیت را داشته باشند.
    target_panel_ids = ([int(body.provision_server_id)] if body.provision_server_id else []) + [int(x) for x in (extra_panels or [])]
    panel_rows = [db.get_panel_server(pid) for pid in target_panel_ids]
    supports_limit = all_panels_support(panel_rows, USER_LIMIT)
    try:
        base_users, extra_user_price, max_users = normalize_user_limit(
            body.base_users, body.extra_user_price, body.max_users, supported=supports_limit
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    if body.duration_days == 0 and not direct_target:
        raise HTTPException(400, tr("مدت نامحدود فقط برای محصولات با اتصال مستقیم ممکن است."))
    if direct_target:
        if body.auto_provision_volume_gb is None or body.auto_provision_volume_gb < 0:
            raise HTTPException(400, tr("برای محصول مستقیم باید حجم (گیگابایت) را مشخص کنید."))
    if _tenant_restricted(admin):
        # نمایندگی (بند ۳.۲ اسپک): نه پنل شخصی دارد، نه بانک کانفیگ دستی؛ فقط
        # محصول خودکار از اعتبار حجمی/موجودی خودش مجاز است (مطابق منطق طرف بات).
        if direct_target:
            raise HTTPException(403, tr("اتصال مستقیم به پنل یا نود SSH فقط برای بات اصلی مجاز است."))
        if not body.is_auto_provision:
            raise HTTPException(403, tr("این نمایندگی فقط می‌تواند محصول خودکار (از اعتبار حجمی) بسازد؛ نه بانک کانفیگ دستی."))
    if not (body.is_auto_provision or direct_target) and _tenant_is_vip_credit():
        raise HTTPException(403, tr("نمایندگی VIP بانک کانفیگ ندارد؛ محصول باید از اعتبار حجمی ساخته شود."))
    is_panel_kind = body.product_kind == "panel_account"
    if is_panel_kind:
        if _tenant_restricted(admin) or _tenant_is_vip_credit():
            raise HTTPException(403, tr("فروش پنل فقط برای بات اصلی مجاز است."))
        if body.is_auto_provision or direct_target:
            raise HTTPException(400, tr("محصول فروش پنل نمی‌تواند خودکار یا مستقیم باشد."))
        body.duration_days = 0
    pid = db.add_product(
        body.category_id, body.name, body.price, body.description, body.duration_days,
        body.is_auto_provision or direct_target, body.auto_provision_volume_gb,
        body.provision_server_id, payment_methods=body.payment_methods,
        compare_price=max(int(body.compare_price or 0), 0),
        provision_ssh_node_id=body.provision_ssh_node_id, provision_ssh_protocol=ssh_protocol,
        base_users=base_users, extra_user_price=extra_user_price, max_users=max_users,
        extra_panel_ids=extra_panels, extra_ssh_node_ids=extra_nodes,
        provision_target_config=target_config, extra_panel_target_configs=extra_panel_target_configs,
        renew_rules=body.renew_rules, ai_description=body.ai_description,
        btn_style=(body.btn_style or ""),
        product_kind="panel_account" if is_panel_kind else "config",
        start_on_first_use=_checked_product_first_use(
            body.start_on_first_use, body.provision_server_id, body.provision_ssh_node_id,
            multi=bool(extra_panels or extra_nodes), extra_panel_ids=extra_panels),
    )
    if int(body.compare_price or 0) > 0 and (body.discount_days is not None or body.discount_max_uses is not None):
        db.edit_product(pid, compare_price=int(body.compare_price),
                        discount_days=max(int(body.discount_days or 0), 0),
                        discount_max_uses=max(int(body.discount_max_uses or 0), 0))
    pm_log = "همه" if not body.payment_methods else "، ".join(body.payment_methods)
    db.log_admin_action(admin["id"], "product_add", f"{body.name} | پرداخت: {pm_log} (پنل وب - {admin['username']})", "product", pid)
    return {"id": pid}


def _require_edit_panel(server_id, old_product, missing_status, missing_detail):
    server = db.get_panel_server(server_id)
    if not server:
        raise HTTPException(status_code=missing_status, detail=tr(missing_detail))
    if int(server_id) != int(old_product["provision_server_id"] or 0) and not server["is_active"]:
        raise HTTPException(status_code=400, detail=tr("پنل VPN فعال پیدا نشد."))


def _checked_extra_targets(server_id, node_id, extra_panels, extra_nodes, protocol, admin, changed=True):
    """مقصدهای اضافه‌ی محصول را اعتبارسنجی و پاک‌سازی می‌کند و قفل «ساب اختصاصی» را اعمال می‌کند:
    بیش از یک مقصد (چند پنل، چند نود، یا ترکیب پنل و نود) فقط با ساب اختصاصی فعال مجاز است.
    changed=False یعنی ویرایش، مقصدها را تغییر نمی‌دهد و فقط وضعیت فعلی محاسبه می‌شود."""
    import dedicated_sub
    import ssh_service
    panels = [int(x) for x in dict.fromkeys(extra_panels or []) if int(x) > 0 and int(x) != int(server_id or 0)]
    nodes = [int(x) for x in dict.fromkeys(extra_nodes or []) if int(x) > 0 and int(x) != int(node_id or 0)]
    if changed and (panels or nodes) and not (server_id or node_id):
        raise HTTPException(400, tr("ابتدا مقصد اصلی محصول را انتخاب کنید."))
    total = (1 if server_id else 0) + (1 if node_id else 0) + len(panels) + len(nodes)
    if total <= 1 or not changed:
        return panels, nodes
    if _tenant_restricted(admin):
        raise HTTPException(403, tr("اتصال مستقیم به پنل یا نود فقط برای بات اصلی مجاز است."))
    if not dedicated_sub.is_enabled(db):
        raise HTTPException(400, tr("اتصال چند پنل/نود یا ترکیب پنل و نود به یک محصول فقط وقتی ساب اختصاصی فعال است ممکن است؛ ابتدا ساب اختصاصی را فعال کنید."))
    off_message = dedicated_sub.panels_dsub_off_message(db, ([server_id] if server_id else []) + panels)
    if off_message:
        raise HTTPException(400, tr(off_message))
    if not (server_id or node_id):
        raise HTTPException(400, tr("ابتدا مقصد اصلی محصول را انتخاب کنید."))
    for sid in panels:
        server = db.get_panel_server(sid)
        if not server or not server["is_active"]:
            raise HTTPException(400, tr("پنل VPN فعال پیدا نشد."))
    active_nodes = {int(n["id"]): n for n in db.list_ssh_nodes(active_only=True)}
    wanted_list = _split_ssh_protocols(protocol)
    all_nodes = ([int(node_id)] if node_id else []) + nodes
    all_panel_count = (1 if server_id else 0) + len(panels)
    node_objs = []
    for nid in all_nodes:
        node = active_nodes.get(int(nid))
        if not node or node.get("node_type") != "linux":
            raise HTTPException(400, "فقط نود Linux Agent فعال برای محصول SSH پشتیبانی می‌شود.")
        node_objs.append(node)
        # هر نود باید حداقل یکی از پروتکل‌های انتخابی را داشته باشد (فقط همان‌ها روی آن ساخته می‌شود).
        if not any(p in ssh_service.node_protocols(node) for p in wanted_list):
            raise HTTPException(400, f"هیچ‌یک از پروتکل‌های انتخابی روی نود «{node.get('name')}» نصب نشده است.")
    for p in wanted_list:
        if node_objs and not any(p in ssh_service.node_protocols(n) for n in node_objs):
            raise HTTPException(400, f"پروتکل {p} روی هیچ‌یک از نودهای انتخابی نصب نشده است.")
    if any(p in ("openvpn", "wireguard") for p in wanted_list) and not (server_id or panels):
        raise HTTPException(400, "فایل OpenVPN/WireGuard حداقل یک پنل VPN در محصول لازم دارد.")
    return panels, nodes


def _split_ssh_protocols(value) -> list:
    """رشته‌ی کاما‌جدا یا لیست پروتکل‌ها را به لیست مرتب و یکتا تبدیل می‌کند."""
    items = value if isinstance(value, (list, tuple, set)) else str(value or "ssh").split(",")
    picked = {str(x).strip().lower() for x in items if str(x).strip()}
    return [p for p in ("ssh", "openvpn", "wireguard") if p in picked] or ["ssh"]


def _checked_ssh_protocol(requested, server_id, node, multi: bool = False) -> str:
    """پروتکل(های) حساب سمت SSH محصول؛ OpenVPN/WireGuard فقط در محصول ترکیبی (فایل داخل ساب اختصاصی) و روی نودی که نصب شده است.
    انتخاب چند پروتکل فقط در محصول «چند پنل / چند نود» (multi=True) مجاز است. خروجی رشته‌ی کاما‌جدا است.
    در حالت multi، پوشش پروتکل‌ها روی نودها در _checked_extra_targets بررسی می‌شود."""
    import ssh_service
    raw = requested if isinstance(requested, (list, tuple, set)) else str(requested or "ssh").split(",")
    names = {str(x).strip().lower() for x in raw if str(x).strip()}
    if not names <= {"ssh", "openvpn", "wireguard"}:
        raise HTTPException(400, "پروتکل نامعتبر است.")
    wanted_list = _split_ssh_protocols(names)
    multi = bool(multi or (server_id and node))  # پنل+نود هم با چند پروتکل به مسیر چندمقصدی می‌رود
    if len(wanted_list) > 1 and not multi:
        raise HTTPException(400, tr("انتخاب چند پروتکل فقط در محصول «چند پنل / چند نود» ممکن است."))
    if not node:
        return "ssh"
    if not multi:
        for wanted in wanted_list:
            if wanted not in ssh_service.node_protocols(node):
                raise HTTPException(400, f"پروتکل {wanted} روی این نود نصب نشده است.")
    if any(p in ("openvpn", "wireguard") for p in wanted_list) and not server_id:
        wanted = next(p for p in wanted_list if p in ("openvpn", "wireguard"))
        label = "WireGuard" if wanted == "wireguard" else "OpenVPN"
        raise HTTPException(400, f"{label} فقط در محصول ترکیبی VPN + SSH ممکن است؛ فایل آن داخل لینک ساب اختصاصی تحویل می‌شود.")
    return ",".join(wanted_list)


PRODUCT_DELIVERY_TEXT_MAX = 3500
POST_DELIVERY_TEXT_KEY = "post_delivery_custom_text"


def _clean_product_delivery_text(value) -> str:
    text = str(value or "").strip()
    if len(text) > PRODUCT_DELIVERY_TEXT_MAX:
        raise HTTPException(400, tr(f"متن تحویل کانفیگ نمی‌تواند بیشتر از {PRODUCT_DELIVERY_TEXT_MAX} نویسه باشد."))
    return text


def _clean_delivery_delay(value) -> int:
    try:
        delay = int(value)
    except (TypeError, ValueError):
        raise HTTPException(400, tr("تأخیر ارسال متن باید عددی بین ۰ تا ۶۰ ثانیه باشد."))
    if delay < 0 or delay > 60:
        raise HTTPException(400, tr("تأخیر ارسال متن باید عددی بین ۰ تا ۶۰ ثانیه باشد."))
    return delay


class DeliveryTextBody(BaseModel):
    text: str = ""


@app.get("/api/products/delivery-text")
def api_get_post_delivery_text(admin=Depends(require_permission("catalog"))):
    """متن تحویل کانفیگِ عمومی (پیش‌فرض همه‌ی محصولات) که قبلاً در «تنظیمات تکمیلی ← نحوه‌ی تحویل کانفیگ» بود."""
    from config_delivery import get_post_delivery_media
    return {
        "text": db.get_setting(POST_DELIVERY_TEXT_KEY, "") or "",
        "max": PRODUCT_DELIVERY_TEXT_MAX,
        "default_text": "",  # پیش‌فرض ربات: بدون متن اضافه بعد از تحویل
        "media_overrides": bool(get_post_delivery_media(db)),
    }


@app.put("/api/products/delivery-text")
def api_set_post_delivery_text(body: DeliveryTextBody, admin=Depends(require_permission("catalog"))):
    text = _clean_product_delivery_text(body.text)
    db.set_setting(POST_DELIVERY_TEXT_KEY, text)
    db.log_admin_action(admin["id"], "post_delivery_text_change",
                        "متن بعد از تحویل کانفیگ " + ("حذف شد" if not text else "تغییر کرد") + f" (پنل وب - {admin['username']})",
                        "setting", POST_DELIVERY_TEXT_KEY)
    return {"ok": True}


class ProductEditBody(BaseModel):
    category_id: Optional[int] = None
    name: Optional[str] = None
    price: Optional[int] = None
    description: Optional[str] = None
    duration_days: Optional[int] = None
    btn_style: Optional[str] = None  # None=بدون تغییر؛ ""=پیش‌فرض
    # اگر ارسال شود ("bank" یا "direct")، منبع تأمین محصول تغییر می‌کند (امکانی که
    # قبلاً فقط موقع «ساخت» محصول بود و بعد از آن دیگر قابل تغییر نبود).
    source: Optional[str] = None
    provision_server_id: Optional[int] = None
    provision_target_values: Optional[List[str]] = None
    extra_panel_target_values: Optional[Dict[str, List[str]]] = None
    provision_ssh_node_id: Optional[int] = None
    provision_ssh_protocol: Optional[str] = None
    extra_panel_ids: Optional[List[int]] = None
    extra_ssh_node_ids: Optional[List[int]] = None
    auto_provision_volume_gb: Optional[int] = None
    compare_price: Optional[int] = None  # 0 یعنی حذف تخفیف
    discount_days: Optional[int] = None
    discount_max_uses: Optional[int] = None
    base_users: Optional[int] = None
    extra_user_price: Optional[int] = None
    max_users: Optional[int] = None
    renew_rules: Optional[dict] = None
    ai_description: Optional[str] = None
    start_on_first_use: Optional[bool] = None
    delivery_text: Optional[str] = None  # متن تحویل کانفیگ اختصاصی محصول؛ None=بدون تغییر، ""=حذف
    delivery_text_delay: Optional[int] = None  # تأخیر ارسال متن تحویل (ثانیه، ۰ تا ۶۰)؛ None=بدون تغییر


@app.put("/api/products/{product_id}")
async def api_edit_product(product_id: int, body: ProductEditBody, admin=Depends(require_permission("catalog"))):
    old_product = db.get_product(product_id)
    if not old_product:
        raise HTTPException(status_code=404, detail=tr("محصول یافت نشد."))

    if body.category_id is not None and not db.get_category(body.category_id):
        raise HTTPException(status_code=404, detail=tr("دسته‌بندی یافت نشد."))

    if body.source is not None and body.source not in ("bank", "direct"):
        raise HTTPException(status_code=400, detail=tr("منبع تأمین نامعتبر است."))
    if body.source == "bank" and _tenant_is_vip_credit():
        raise HTTPException(status_code=403, detail=tr("نمایندگی VIP بانک کانفیگ ندارد."))

    # سنتینل Ellipsis یعنی «بدون تغییر» (به db.edit_product پاس داده می‌شود).
    is_auto_provision = ...
    provision_server_id = ...
    provision_ssh_node_id = ...
    auto_provision_volume_gb = ...

    if body.source == "direct":
        if _tenant_restricted(admin):
            raise HTTPException(status_code=403, detail=tr("اتصال مستقیم به پنل فقط برای بات اصلی مجاز است."))
        if body.provision_server_id and body.provision_ssh_node_id:
            # محصول ترکیبی VPN+SSH (سهمیه مشترک)
            _require_edit_panel(body.provision_server_id, old_product, 404, "پنل VPN یافت نشد.")
            node = next((n for n in db.list_ssh_nodes(active_only=True) if int(n["id"]) == int(body.provision_ssh_node_id)), None)
            if not node or node.get("node_type") != "linux":
                raise HTTPException(status_code=404, detail="نود Linux Agent فعال پیدا نشد.")
            provision_server_id = body.provision_server_id
            provision_ssh_node_id = int(body.provision_ssh_node_id)
        elif body.provision_ssh_node_id:
            node = next((n for n in db.list_ssh_nodes(active_only=True) if int(n["id"]) == int(body.provision_ssh_node_id)), None)
            if not node or node.get("node_type") != "linux":
                raise HTTPException(status_code=404, detail="نود Linux Agent فعال پیدا نشد.")
            provision_ssh_node_id = int(body.provision_ssh_node_id)
            provision_server_id = None
        elif body.provision_server_id and db.get_panel_server(body.provision_server_id):
            _require_edit_panel(body.provision_server_id, old_product, 404, "پنل VPN یافت نشد.")
            provision_server_id = body.provision_server_id
            provision_ssh_node_id = None
        else:
            raise HTTPException(status_code=404, detail=tr("پنل VPN یا نود SSH یافت نشد."))
        if body.auto_provision_volume_gb is None or body.auto_provision_volume_gb < 0:
            raise HTTPException(status_code=400, detail=tr("برای محصول مستقیم باید حجم (گیگابایت) را مشخص کنید."))
        if _tenant_restricted(admin):
            raise HTTPException(status_code=403, detail=tr("محصول مستقیم فقط برای بات اصلی مجاز است."))
        is_auto_provision = True
        auto_provision_volume_gb = body.auto_provision_volume_gb
    elif body.source == "bank":
        if body.duration_days is None and old_product["duration_days"] == 0:
            raise HTTPException(status_code=400, detail=tr("برای برگرداندن به «بانک کانفیگ» باید مدت اعتبار (روز) را هم مشخص کنید."))
        is_auto_provision = False
        provision_server_id = None
        provision_ssh_node_id = None
        auto_provision_volume_gb = None
    elif body.provision_server_id is not None or body.provision_ssh_node_id is not None or body.auto_provision_volume_gb is not None:
        # سازگاری با نسخه‌ی قبلی: ویرایش تک‌فیلدیِ سرور/حجم روی محصولی که از قبل
        # «اتصال مستقیم به پنل» بوده (بدون تغییر صریح source).
        if not old_product["is_auto_provision"]:
            raise HTTPException(status_code=400, detail=tr("این محصول به‌صورت خودکار ساخته نمی‌شود."))
        if body.provision_server_id is not None:
            if _tenant_restricted(admin):
                raise HTTPException(status_code=403, detail=tr("اتصال مستقیم فقط برای بات اصلی مجاز است."))
            _require_edit_panel(body.provision_server_id, old_product, 404, "سرور پنل یافت نشد.")
            provision_server_id = body.provision_server_id
            provision_ssh_node_id = None
        if body.provision_ssh_node_id is not None:
            if _tenant_restricted(admin):
                raise HTTPException(status_code=403, detail="اتصال مستقیم SSH فقط برای بات اصلی مجاز است.")
            node = next((n for n in db.list_ssh_nodes(active_only=True) if int(n["id"]) == int(body.provision_ssh_node_id)), None)
            if not node or node.get("node_type") != "linux":
                raise HTTPException(status_code=404, detail="نود Linux Agent فعال پیدا نشد.")
            provision_ssh_node_id = int(body.provision_ssh_node_id)
            provision_server_id = None
        if body.auto_provision_volume_gb is not None:
            if body.auto_provision_volume_gb < 0:
                raise HTTPException(status_code=400, detail=tr("حجم نامعتبر است."))
            auto_provision_volume_gb = body.auto_provision_volume_gb

    effective_server_id = (
        provision_server_id if provision_server_id is not ... else old_product["provision_server_id"]
    )
    effective_ssh_node_id = (
        provision_ssh_node_id if provision_ssh_node_id is not ... else old_product["provision_ssh_node_id"]
    )

    target_config_update = ...
    if body.source == "bank" or not effective_server_id:
        if body.source == "bank" or (provision_server_id is not ... and not effective_server_id):
            target_config_update = None
    elif body.provision_target_values is not None:
        server = db.get_panel_server(effective_server_id)
        try:
            from product_targets import list_product_targets, build_target_config
            target_info = await list_product_targets(server)
            choices = target_info.get("choices") or []
            if choices:
                target_config_update = build_target_config(server, body.provision_target_values, target_info)
            elif body.provision_target_values:
                raise ValueError("این پنل مقصد قابل انتخاب زنده‌ای ارائه نمی‌کند.")
            else:
                target_config_update = None
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        except Exception as exc:
            raise HTTPException(400, tr(f"بررسی مقصدهای پنل ناموفق بود: {str(exc)[:220]}"))
    elif provision_server_id is not ... and int(effective_server_id or 0) != int(old_product["provision_server_id"] or 0):
        # A changed panel must not silently fall back when it exposes selectable targets.
        try:
            from product_targets import list_product_targets
            changed_target_info = await list_product_targets(db.get_panel_server(effective_server_id))
            if changed_target_info.get("choices"):
                raise ValueError("پنل محصول تغییر کرده است؛ فهرست مقصدها را بارگذاری و حداقل یک گروه یا Inbound انتخاب کنید.")
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        except Exception as exc:
            raise HTTPException(400, tr(f"بررسی مقصدهای پنل جدید ناموفق بود: {str(exc)[:220]}"))
        target_config_update = None

    ssh_protocol = ...
    if effective_ssh_node_id:
        if body.provision_ssh_protocol is not None:
            requested_protocol = body.provision_ssh_protocol
        elif provision_ssh_node_id is not ... or provision_server_id is not ...:
            requested_protocol = old_product["provision_ssh_protocol"] or "ssh"
        else:
            requested_protocol = None
        if requested_protocol is not None:
            ssh_node = next((n for n in db.list_ssh_nodes(active_only=True) if int(n["id"]) == int(effective_ssh_node_id)), None)
            _pre_extra = db.get_product_extra_targets(product_id)
            _multi_now = bool(
                (body.extra_panel_ids if body.extra_panel_ids is not None else
                 ([] if (provision_server_id is not ... or provision_ssh_node_id is not ...) else _pre_extra["panels"]))
                or (body.extra_ssh_node_ids if body.extra_ssh_node_ids is not None else
                    ([] if (provision_server_id is not ... or provision_ssh_node_id is not ...) else _pre_extra["ssh"])))
            ssh_protocol = _checked_ssh_protocol(requested_protocol, effective_server_id, ssh_node, multi=_multi_now)
    elif provision_ssh_node_id is not ...:
        ssh_protocol = "ssh"

    if body.duration_days is not None:
        if body.duration_days < 0:
            raise HTTPException(status_code=400, detail=tr("مدت اعتبار نامعتبر است."))
        if body.duration_days == 0 and not (effective_server_id or effective_ssh_node_id):
            raise HTTPException(status_code=400, detail=tr("مدت نامحدود فقط برای محصولات با اتصال مستقیم ممکن است."))

    old_extra = db.get_product_extra_targets(product_id)
    effective_protocol = ssh_protocol if ssh_protocol is not ... else (old_product["provision_ssh_protocol"] or "ssh")
    if body.source == "bank" or not (effective_server_id or effective_ssh_node_id):
        final_extra_panels, final_extra_nodes, extras_changed = [], [], bool(old_extra["panels"] or old_extra["ssh"])
    else:
        primaries_replaced = provision_server_id is not ... or provision_ssh_node_id is not ...
        requested_panels = body.extra_panel_ids if body.extra_panel_ids is not None else ([] if primaries_replaced else old_extra["panels"])
        requested_nodes = body.extra_ssh_node_ids if body.extra_ssh_node_ids is not None else ([] if primaries_replaced else old_extra["ssh"])
        final_extra_panels, final_extra_nodes = _checked_extra_targets(
            effective_server_id, effective_ssh_node_id, requested_panels, requested_nodes,
            effective_protocol, admin, changed=False)
        extras_changed = (
            sorted(final_extra_panels) != sorted(old_extra["panels"])
            or sorted(final_extra_nodes) != sorted(old_extra["ssh"])
        )
        targets_changed = (
            extras_changed
            or int(effective_server_id or 0) != int(old_product["provision_server_id"] or 0)
            or int(effective_ssh_node_id or 0) != int(old_product["provision_ssh_node_id"] or 0)
            or (ssh_protocol is not ... and ssh_protocol != (old_product["provision_ssh_protocol"] or "ssh"))
        )
        if targets_changed:
            final_extra_panels, final_extra_nodes = _checked_extra_targets(
                effective_server_id, effective_ssh_node_id, requested_panels, requested_nodes,
                effective_protocol, admin, changed=True)

    # مقصد مستقل هر پنل اضافه: تنظیمات قبلی برای پنل‌های بدون تغییر حفظ می‌شود.
    final_extra_target_configs = dict(old_extra.get("panel_target_configs") or {})
    if body.extra_panel_target_values is not None:
        from product_targets import list_product_targets, build_target_config
        supplied = body.extra_panel_target_values or {}
        final_extra_target_configs = {}
        for extra_sid in final_extra_panels:
            extra_server = db.get_panel_server(extra_sid)
            values = supplied.get(str(extra_sid), supplied.get(extra_sid))
            if values is None and int(extra_sid) in (old_extra.get("panel_target_configs") or {}):
                final_extra_target_configs[int(extra_sid)] = old_extra["panel_target_configs"][int(extra_sid)]
                continue
            try:
                info = await list_product_targets(extra_server)
                choices = info.get("choices") or []
                if choices and not values:
                    raise ValueError(f"برای پنل {extra_server['name']} باید مقصد مستقل انتخاب کنید.")
                if values:
                    final_extra_target_configs[int(extra_sid)] = build_target_config(extra_server, values, info)
            except ValueError as exc:
                raise HTTPException(400, str(exc))
            except Exception as exc:
                raise HTTPException(400, tr(f"دریافت مقصدهای پنل {extra_sid} ناموفق بود: {str(exc)[:180]}"))
    else:
        # پنل‌های جدیدی که به محصول اضافه می‌شوند باید مقصدشان مشخص شود؛ پنل‌های قدیمی
        # بدون override به‌صورت Legacy حفظ می‌شوند تا محصولات قدیمی خراب نشوند.
        added_panel_ids = set(final_extra_panels) - set(old_extra["panels"])
        if added_panel_ids:
            from product_targets import list_product_targets
            for extra_sid in added_panel_ids:
                try:
                    info = await list_product_targets(db.get_panel_server(extra_sid))
                    if info.get("choices"):
                        raise HTTPException(400, f"برای پنل جدید #{extra_sid} مقصد مستقل انتخاب کنید.")
                except HTTPException:
                    raise
                except Exception as exc:
                    raise HTTPException(400, tr(f"دریافت مقصدهای پنل {extra_sid} ناموفق بود: {str(exc)[:180]}"))

    # مقدار جدید را از درخواست یا مقدار قبلی می‌گیریم؛ سپس بعد از ذخیره‌ی مقصدها،
    # Capability واقعی همان محصول را دوباره محاسبه می‌کنیم تا تغییر پنل هم نتواند
    # یک limit ناسازگار در دیتابیس باقی بگذارد.
    desired_base = body.base_users if body.base_users is not None else old_product["base_users"]
    desired_extra = body.extra_user_price if body.extra_user_price is not None else old_product["extra_user_price"]
    desired_max = body.max_users if body.max_users is not None else old_product["max_users"]

    pre_panel_ids = list(dict.fromkeys(
        ([int(effective_server_id)] if effective_server_id else []) + [int(x) for x in final_extra_panels]))
    try:
        bu, eup, mu = normalize_user_limit(
            desired_base, desired_extra, desired_max,
            supported=all_panels_support([db.get_panel_server(pid) for pid in pre_panel_ids], USER_LIMIT),
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc))

    db.edit_product(
        product_id, body.name, body.price, body.description, body.duration_days,
        is_auto_provision=is_auto_provision, provision_server_id=provision_server_id,
        provision_ssh_node_id=provision_ssh_node_id, provision_ssh_protocol=ssh_protocol,
        auto_provision_volume_gb=auto_provision_volume_gb, category_id=body.category_id,
        compare_price=(max(int(body.compare_price), 0) if body.compare_price is not None else ...),
        discount_days=(max(int(body.discount_days), 0) if body.discount_days is not None else ...),
        discount_max_uses=(max(int(body.discount_max_uses), 0) if body.discount_max_uses is not None else ...),
        provision_target_config=target_config_update, ai_description=body.ai_description,
        btn_style=(body.btn_style if body.btn_style is not None else ...),
        delivery_text=(_clean_product_delivery_text(body.delivery_text) if body.delivery_text is not None else ...),
        delivery_text_delay=(_clean_delivery_delay(body.delivery_text_delay) if body.delivery_text_delay is not None else ...),
        start_on_first_use=(
            _checked_product_first_use(
                body.start_on_first_use, effective_server_id, effective_ssh_node_id,
                multi=bool(final_extra_panels or final_extra_nodes), extra_panel_ids=final_extra_panels)
            if body.start_on_first_use is not None else ...),
    )
    if extras_changed or body.extra_panel_target_values is not None or body.source is not None or provision_server_id is not ... or provision_ssh_node_id is not ...:
        db.set_product_extra_targets(product_id, final_extra_panels, final_extra_nodes, final_extra_target_configs)

    db.set_product_user_limit(product_id, eup, mu, bu)
    if body.renew_rules is not None:
        db.set_product_renew_rules(product_id, body.renew_rules)

    db.log_admin_action(admin["id"], "product_edit", f"#{product_id} (پنل وب - {admin['username']})", "product", product_id)
    import product_sync
    product_sync.schedule_sync(_current_tenant.get().db, product_id, admin["id"])
    return {"ok": True}


@app.post("/api/products/{product_id}/toggle")
async def api_toggle_product(product_id: int, admin=Depends(require_permission("catalog"))):
    new_state = await asyncio.to_thread(db.toggle_product, product_id)
    await asyncio.to_thread(db.log_admin_action, admin["id"], "product_toggle", str(product_id), "product", product_id)
    if new_state:
        import product_waitlist
        asyncio.create_task(product_waitlist.notify_waitlist(
            db, product_id, product_waitlist.token_sender(tg_send, _bot_token())
        ))
    return {"ok": True}


@app.delete("/api/products/{product_id}")
def api_delete_product(product_id: int, admin=Depends(require_permission("catalog"))):
    db.delete_product(product_id)
    db.log_admin_action(admin["id"], "product_delete", str(product_id), "product", product_id)
    return {"ok": True}


@app.get("/api/products/{product_id}/payment-methods")
def api_get_product_payment_methods(product_id: int, admin=Depends(require_permission("catalog"))):
    """None/[] یعنی «همه‌ی روش‌ها مجازند» (بدون محدودیت)."""
    return {"allowed": db.get_product_payment_methods(product_id)}


class ProductPaymentMethodsBody(BaseModel):
    methods: Optional[List[str]] = None


@app.post("/api/products/{product_id}/payment-methods")
def api_set_product_payment_methods(product_id: int, body: ProductPaymentMethodsBody,
                                     admin=Depends(require_permission("catalog"))):
    """محدودسازی این‌که این محصول با کدام روش‌های پرداخت (کیف پول/کارت/آبان‌گیت‌وی/
    کریپتو/درگاه سفارشی) قابل خرید باشد. methods=null یا [] یعنی حذف محدودیت
    (همه‌ی روش‌های فعال مجازند) - دقیقاً همان چیزی که بات از منوی خودش می‌سازد."""
    db.set_product_payment_methods(product_id, body.methods or None)
    db.log_admin_action(admin["id"], "product_payment_methods",
                         f"#{product_id} -> {body.methods or 'همه'} (پنل وب - {admin['username']})",
                         "product", product_id)
    return {"ok": True}


# ------------------------------------------------------------- config bank --


class ConfigsAddBody(BaseModel):
    links: str  # هر خط یک لینک


@app.get("/api/products/{product_id}/configs")
def api_product_configs(product_id: int, admin=Depends(require_permission("catalog")), _fa=Depends(require_bank_tenant)):
    stats = db.get_config_stats(product_id)
    return {"items": rows_to_list(db.get_unused_configs(product_id)), "used_count": stats["used"], "product_kind": "panel_account" if db.is_panel_account_product(product_id) else "config"}


@app.get("/api/products/{product_id}/configs/used")
def api_product_used_configs(product_id: int, admin=Depends(require_permission("catalog")), _fa=Depends(require_bank_tenant)):
    return {"items": rows_to_list(db.get_used_configs(product_id))}


@app.delete("/api/products/{product_id}/configs/{config_id}/used")
def api_delete_used_config(product_id: int, config_id: int, admin=Depends(require_permission("catalog")), _fa=Depends(require_bank_tenant)):
    row = db.admin_delete_bank_config(config_id)
    if not row or row["product_id"] != product_id:
        raise HTTPException(404, tr("کانفیگ یافت نشد."))
    db.log_admin_action(
        admin["id"], "config_delete_admin",
        f"کانفیگ ناموجود #{config_id} از بانک محصول #{product_id} حذف شد (پنل وب - {admin['username']})",
        "product", product_id,
    )
    return {"ok": True}


@app.post("/api/products/{product_id}/configs")
def api_add_configs(product_id: int, body: ConfigsAddBody, admin=Depends(require_permission("catalog")), _fa=Depends(require_bank_tenant)):
    links = [l.strip() for l in body.links.splitlines() if l.strip()]
    if db.is_panel_account_product(product_id):
        items, invalid = [], 0
        for line in links:
            parts = [x.strip() for x in line.split("|")]
            if len(parts) < 3 or not all(parts[:3]):
                invalid += 1
                continue
            items.append({"url": parts[0], "user": parts[1], "password": parts[2], "info": " | ".join(parts[3:])})
        if not items:
            raise HTTPException(400, tr("هیچ خط معتبری پیدا نشد. فرمت: آدرس | یوزر | پسورد | توضیحات"))
        added, duplicates = db.add_panel_accounts(product_id, items)
        db.log_admin_action(admin["id"], "configs_add", f"{added} پنل به محصول #{product_id} (پنل وب - {admin['username']})", "product", product_id)
        return {"added": added, "duplicates": duplicates, "invalid": invalid}
    added, duplicates = db.add_configs(product_id, links)
    db.log_admin_action(admin["id"], "configs_add", f"{added} لینک به محصول #{product_id} (پنل وب - {admin['username']})", "product", product_id)
    return {"added": added, "duplicates": duplicates}


@app.delete("/api/configs/{config_id}")
def api_delete_config(config_id: int, admin=Depends(require_permission("catalog")), _fa=Depends(require_bank_tenant)):
    row = db.get_config_by_id(config_id) if hasattr(db, "get_config_by_id") else None
    db.delete_config(config_id)
    if row:
        send_service_alert_sync(BOT_TOKEN, db, f"🗑 حذف کانفیگ توسط ادمین\n\n🔗 کانفیگ #{config_id}\n📦 محصول: {row['product_id']}")
    db.log_admin_action(admin["id"], "config_delete", str(config_id), "config", config_id)
    return {"ok": True}


# --------------------------------------------------------------- discounts --


class DiscountBody(BaseModel):
    code: str
    percent: Optional[int] = None
    fixed_amount: Optional[int] = None
    max_discount_amount: Optional[int] = None
    max_uses: int = 0
    expires_at: Optional[str] = None
    min_purchase: Optional[int] = None
    max_purchase: Optional[int] = None
    product_id: Optional[int] = None
    category_id: Optional[int] = None
    product_ids: Optional[List[int]] = None
    per_user_limit: Optional[int] = None
    first_purchase_only: bool = False
    audience: str = "all"


@app.get("/api/discounts")
def api_discounts(admin=Depends(require_permission("discounts"))):
    rows = rows_to_list(db.list_discount_codes())
    for r in rows:
        raw = r.get("product_ids")
        try:
            r["product_ids"] = json.loads(raw) if raw else []
        except (ValueError, TypeError):
            r["product_ids"] = []
    return rows


@app.post("/api/discounts")
def api_add_discount(body: DiscountBody, admin=Depends(require_permission("discounts"))):
    code_id = db.create_discount_code(
        body.code, body.percent, body.fixed_amount, body.max_uses, body.expires_at,
        min_purchase=body.min_purchase, max_purchase=body.max_purchase,
        product_id=body.product_id, category_id=body.category_id,
        per_user_limit=body.per_user_limit, first_purchase_only=body.first_purchase_only,
        audience=body.audience, max_discount_amount=body.max_discount_amount,
        product_ids=body.product_ids,
    )
    db.log_admin_action(admin["id"], "discount_add", body.code, "discount", code_id)
    return {"id": code_id}


class DiscountUpdateBody(BaseModel):
    """ویرایش کامل کد تخفیف؛ فقط فیلدهای ارسال‌شده تغییر می‌کنند (null = بدون محدودیت برای فیلدهای اختیاری)."""
    code: Optional[str] = None
    percent: Optional[int] = None
    fixed_amount: Optional[int] = None
    max_discount_amount: Optional[int] = None
    max_uses: Optional[int] = None
    expires_at: Optional[str] = None
    min_purchase: Optional[int] = None
    max_purchase: Optional[int] = None
    product_id: Optional[int] = None
    category_id: Optional[int] = None
    product_ids: Optional[List[int]] = None
    per_user_limit: Optional[int] = None
    first_purchase_only: Optional[bool] = None
    audience: Optional[str] = None
    is_active: Optional[bool] = None


@app.put("/api/discounts/{code_id}")
def api_update_discount(code_id: int, body: DiscountUpdateBody, admin=Depends(require_permission("discounts"))):
    if not db.get_discount_code_by_id(code_id):
        raise HTTPException(404, "کد تخفیف پیدا نشد.")
    fields = {k: getattr(body, k) for k in (getattr(body, "model_fields_set", None) or getattr(body, "__fields_set__", set()))}
    # تاریخ خالی از فرم موبایل ("") یعنی بدون انقضا
    if "expires_at" in fields and not fields["expires_at"]:
        fields["expires_at"] = None
    try:
        db.update_discount_code_full(code_id, **fields)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    db.log_admin_action(admin["id"], "discount_edit", ",".join(sorted(fields)), "discount", code_id)
    return {"ok": True}


class DiscountBulkDeleteBody(BaseModel):
    category_id: Optional[int] = None


@app.post("/api/discounts/delete-all")
def api_delete_all_discounts(admin=Depends(require_permission("discounts"))):
    count = db.delete_all_discount_codes()
    db.log_admin_action(admin["id"], "discount_delete_all", f"حذف همه کدهای تخفیف ({count})", "discount", None)
    return {"ok": True, "deleted": count}
#‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍


@app.post("/api/discounts/delete-category")
def api_delete_category_discounts(
    body: DiscountBulkDeleteBody,
    admin=Depends(require_permission("discounts")),
):
    count = db.delete_discount_codes_by_category(body.category_id)
    label = f"دسته #{body.category_id}" if body.category_id is not None else "بدون دسته‌بندی"
    db.log_admin_action(admin["id"], "discount_delete_category", f"حذف کدهای {label} ({count})", "discount", body.category_id)
    return {"ok": True, "deleted": count}


@app.post("/api/discounts/{code_id}/toggle")
def api_toggle_discount(code_id: int, admin=Depends(require_permission("discounts"))):
    db.toggle_discount_code(code_id)
    db.log_admin_action(admin["id"], "discount_toggle", str(code_id), "discount", code_id)
    return {"ok": True}


@app.delete("/api/discounts/{code_id}")
def api_delete_discount(code_id: int, admin=Depends(require_permission("discounts"))):
    db.delete_discount_code(code_id)
    db.log_admin_action(admin["id"], "discount_delete", str(code_id), "discount", code_id)
    return {"ok": True}


# ------------------------------------------------------------------ tickets --


def _ticket_view(t: dict, deps: dict = None) -> dict:
    """فیلدهای نمایشی مشترک تیکت (اولویت، دسته‌بندی، سرویس مرتبط) برای پنل وب."""
    t["priority"] = ticket_priority(t.get("priority"))
    t["ref_label"] = t.get("ref_label") or ""
    dep_id = t.get("department_id")
    if deps is None:
        dep = row_to_dict(db.get_ticket_department(dep_id)) if dep_id else None
        t["department_name"] = (dep or {}).get("name") or ""
    else:
        t["department_name"] = deps.get(dep_id, "") if dep_id else ""
    return t


_TICKET_SORTS = {
    "updated_desc", "updated_asc", "created_desc", "created_asc",
    "priority_desc", "priority_asc", "unread_first", "messages_desc", "id_desc", "id_asc", "user",
}
_SUPPORT_SORTS = {
    "last_desc", "last_asc", "unread_first", "priority_desc", "priority_asc", "name", "messages_desc",
}
_PRIORITY_RANK = {"low": 0, "medium": 1, "high": 2}
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _clean_date(value: Optional[str]) -> str:
    value = (value or "").strip()
    return value if _DATE_RE.match(value) else ""


def _in_date_range(value, date_from: str, date_to: str) -> bool:
    day = str(value or "")[:10]
    if date_from and day < date_from:
        return False
    if date_to and day > date_to:
        return False
    return True


def _pick_sort(requested: Optional[str], allowed: set, configured: str, fallback: str) -> str:
    """ترتیب درخواستی؛ اگر خالی/نامعتبر بود ترتیب پیش‌فرضِ تنظیم‌شده در پنل وب، و در نهایت fallback."""
    if requested in allowed:
        return requested
    return configured if configured in allowed else fallback


def _search_in_messages_enabled() -> bool:
    return db.get_setting("ticket_search_in_messages", "1") != "0"


def _sort_ticket_rows(rows: list, sort: str) -> list:
    upd = lambda t: str(t.get("updated_at") or "")
    crt = lambda t: str(t.get("created_at") or "")
    if sort == "updated_asc":
        return sorted(rows, key=upd)
    if sort == "created_desc":
        return sorted(rows, key=crt, reverse=True)
    if sort == "created_asc":
        return sorted(rows, key=crt)
    if sort == "priority_desc":
        return sorted(rows, key=lambda t: (_PRIORITY_RANK[t["priority"]], upd(t)), reverse=True)
    if sort == "priority_asc":
        return sorted(rows, key=lambda t: (_PRIORITY_RANK[t["priority"]], upd(t)))
    if sort == "unread_first":
        return sorted(rows, key=lambda t: (t.get("unread", 0), upd(t)), reverse=True)
    if sort == "messages_desc":
        return sorted(rows, key=lambda t: (t.get("messages_count", 0), upd(t)), reverse=True)
    if sort == "id_desc":
        return sorted(rows, key=lambda t: t["id"], reverse=True)
    if sort == "id_asc":
        return sorted(rows, key=lambda t: t["id"])
    if sort == "user":
        return sorted(rows, key=lambda t: norm_search(t.get("username") or t.get("user_name") or t["user_id"]))
    return sorted(rows, key=upd, reverse=True)


@app.get("/api/tickets")
def api_tickets(status: Optional[str] = None, priority: Optional[str] = None, q: Optional[str] = None,
                department_id: Optional[str] = None, service: Optional[str] = None,
                unread: Optional[int] = None, date_from: Optional[str] = None, date_to: Optional[str] = None,
                sort: Optional[str] = None, admin=Depends(get_current_admin)):
    """لیست تیکت‌ها با جستجو (نام‌کاربری، نام، آیدی، شماره‌ی تیکت، موضوع، دسته، سرویس، متن پیام‌ها)،
    فیلتر (وضعیت، اولویت، دسته، سرویس مرتبط، خوانده‌نشده، بازه‌ی تاریخ ایجاد) و ترتیب‌بندی."""
    tickets = rows_to_list(db.get_all_tickets(status))
    deps = {d["id"]: d["name"] for d in db.list_ticket_departments(False)}
    names = db.get_user_names([t["user_id"] for t in tickets])
    stats = db.get_ticket_message_stats()
    date_from, date_to = _clean_date(date_from), _clean_date(date_to)
    sort = _pick_sort(sort, _TICKET_SORTS, db.get_setting("tickets_default_sort", "updated_desc"), "updated_desc")
    tokens = search_tokens(q)
    exact_ids = {}
    for w in norm_search(q).split():
        word = w.lstrip("@#")
        if w.startswith("#") and word.isdigit():
            exact_ids[word] = int(word)
    body_hits = [set() if tok in exact_ids else db.find_ticket_ids_by_text(tok) for tok in tokens] \
        if tokens and _search_in_messages_enabled() else []
    out = []
    for t in tickets:
        if priority and ticket_priority(t.get("priority")) != priority:
            continue
        dep_id = t.get("department_id")
        if department_id == "none":
            if dep_id:
                continue
        elif department_id and str(dep_id or "") != str(department_id):
            continue
        if service == "yes" and not t.get("ref_label"):
            continue
        if service == "no" and t.get("ref_label"):
            continue
        if not _in_date_range(t.get("created_at"), date_from, date_to):
            continue
        st = stats.get(t["id"], {})
        if unread and not st.get("unread"):
            continue
        info = names.get(t["user_id"], {})
        t["username"] = info.get("username") or None
        t["user_name"] = info.get("first_name") or ""
        t["messages_count"] = st.get("total", 0)
        t["unread"] = st.get("unread", 0)
        t["last_sender"] = st.get("last_sender", "")
        _ticket_view(t, deps)
        if tokens:
            hay = norm_search(" ".join(str(x) for x in (
                f"#{t['id']}", t["id"], t["user_id"], t["username"] or "", t["user_name"], t.get("subject") or "",
                t["department_name"], t["ref_label"])))
            if not all(
                (t["id"] == exact_ids[tok]) if tok in exact_ids
                else (tok in hay or (i < len(body_hits) and t["id"] in body_hits[i]))
                for i, tok in enumerate(tokens)
            ):
                continue
        out.append(t)
    return _sort_ticket_rows(out, sort)


@app.get("/api/tickets/{ticket_id}/messages")
def api_ticket_messages(ticket_id: int, admin=Depends(get_current_admin)):
    ticket = db.get_ticket(ticket_id)
    if not ticket:
        raise HTTPException(404, tr("یافت نشد."))
    return {"ticket": _ticket_view(dict(ticket)), "messages": rows_to_list(db.get_ticket_messages(ticket_id))}


class TicketReplyBody(BaseModel):
    message: str


@app.post("/api/tickets/{ticket_id}/reply")
async def api_ticket_reply(ticket_id: int, body: TicketReplyBody, admin=Depends(require_permission("tickets"))):
    ticket = (await asyncio.to_thread(db.get_ticket, ticket_id))
    if not ticket:
        raise HTTPException(404, tr("یافت نشد."))
    if ticket["status"] == "closed":
        raise HTTPException(400, tr("این تیکت بسته است؛ برای پاسخ‌دادن ابتدا آن را باز کنید."))
    (await asyncio.to_thread(db.claim_ticket_if_open, ticket_id, admin["id"]))
    (await asyncio.to_thread(db.add_ticket_message, ticket_id, "admin", body.message))
    await notify_user(ticket["user_id"], f"📩 پاسخ پشتیبانی برای تیکت «{ticket['subject']}»:\n\n{body.message}")
    (await asyncio.to_thread(db.log_admin_action, admin["id"], "ticket_reply", f"تیکت #{ticket_id} (پنل وب - {admin['username']})", "ticket", ticket_id))
    return {"ok": True}


@app.post("/api/tickets/{ticket_id}/close")
async def api_ticket_close(ticket_id: int, admin=Depends(require_permission("tickets"))):
    ticket = db.get_ticket(ticket_id)
    if not ticket:
        raise HTTPException(404, tr("یافت نشد."))
    db.close_ticket(ticket_id)
    db.log_admin_action(admin["id"], "ticket_close", f"تیکت #{ticket_id} (پنل وب - {admin['username']})", "ticket", ticket_id)
    await notify_user(ticket["user_id"], f"🔒 تیکت #{ticket_id} «{ticket['subject']}» توسط پشتیبانی بسته شد.\nاگر هنوز مشکل دارید، از بخش «تیکت‌های من» می‌توانید آن را دوباره باز کنید.")
    return {"ok": True}


@app.post("/api/tickets/{ticket_id}/reopen")
async def api_ticket_reopen(ticket_id: int, admin=Depends(require_permission("tickets"))):
    ticket = db.get_ticket(ticket_id)
    if not ticket:
        raise HTTPException(404, tr("یافت نشد."))
    changed = db.reopen_ticket(ticket_id)
    if changed:
        db.log_admin_action(admin["id"], "ticket_reopen", f"تیکت #{ticket_id} (پنل وب - {admin['username']})", "ticket", ticket_id)
        await notify_user(ticket["user_id"], f"🔓 تیکت #{ticket_id} «{ticket['subject']}» دوباره باز شد.")
    return {"ok": True, "changed": changed}


class TicketPriorityBody(BaseModel):
    priority: str


@app.post("/api/tickets/{ticket_id}/priority")
def api_ticket_priority(ticket_id: int, body: TicketPriorityBody, admin=Depends(require_permission("tickets"))):
    if body.priority not in TICKET_PRIORITIES:
        raise HTTPException(400, tr("اولویت نامعتبر است."))
    if not db.get_ticket(ticket_id):
        raise HTTPException(404, tr("یافت نشد."))
    db.set_ticket_priority(ticket_id, body.priority)
    db.log_admin_action(admin["id"], "ticket_priority", f"تیکت #{ticket_id} → {body.priority} (پنل وب - {admin['username']})", "ticket", ticket_id)
    return {"ok": True}


class TicketDepartmentMoveBody(BaseModel):
    department_id: Optional[int] = None


@app.post("/api/tickets/{ticket_id}/department")
def api_ticket_move_department(ticket_id: int, body: TicketDepartmentMoveBody, admin=Depends(require_permission("tickets"))):
    if not db.get_ticket(ticket_id):
        raise HTTPException(404, tr("یافت نشد."))
    if body.department_id is not None and not db.get_ticket_department(body.department_id):
        raise HTTPException(404, tr("دسته‌بندی یافت نشد."))
    db.set_ticket_department(ticket_id, body.department_id)
    db.log_admin_action(admin["id"], "ticket_department", f"تیکت #{ticket_id} → دسته {body.department_id} (پنل وب - {admin['username']})", "ticket", ticket_id)
    return {"ok": True}


@app.delete("/api/tickets/{ticket_id}")
def api_ticket_delete(ticket_id: int, admin=Depends(require_permission("tickets"))):
    if not db.delete_ticket(ticket_id):
        raise HTTPException(404, tr("یافت نشد."))
    db.log_admin_action(admin["id"], "ticket_delete", f"تیکت #{ticket_id} (پنل وب - {admin['username']})", "ticket", ticket_id)
    return {"ok": True}


@app.post("/api/tickets/delete-closed")
def api_tickets_delete_closed(admin=Depends(require_permission("tickets"))):
    count = db.delete_closed_tickets()
    db.log_admin_action(admin["id"], "ticket_delete_closed", f"{count} تیکت بسته حذف شد (پنل وب - {admin['username']})", "ticket", 0)
    return {"ok": True, "count": count}


# -------------------------------------------------- ticket categories --------


class TicketDepartmentBody(BaseModel):
    name: Optional[str] = None
    emoji: Optional[str] = None
    button_color: Optional[str] = None
    is_active: Optional[bool] = None
    sort_order: Optional[int] = None


def _department_view(d) -> dict:
    row = dict(d)
    row["ticket_count"] = db.count_tickets_in_department(row["id"])
    return row


@app.get("/api/ticket-departments")
def api_ticket_departments(admin=Depends(get_current_admin)):
    return [_department_view(d) for d in db.list_ticket_departments(False)]


@app.post("/api/ticket-departments")
def api_ticket_department_create(body: TicketDepartmentBody, admin=Depends(require_permission("tickets"))):
    try:
        dep_id = db.create_ticket_department(body.name or "", body.sort_order, body.emoji or "", body.button_color or "")
    except ValueError as exc:
        raise HTTPException(400, tr(str(exc)))
    db.log_admin_action(admin["id"], "ticket_department_create", f"{body.name} (پنل وب - {admin['username']})", "ticket_department", dep_id)
    return {"ok": True, "id": dep_id}


@app.put("/api/ticket-departments/{department_id}")
def api_ticket_department_update(department_id: int, body: TicketDepartmentBody, admin=Depends(require_permission("tickets"))):
    try:
        found = db.update_ticket_department(department_id, name=body.name, is_active=body.is_active, sort_order=body.sort_order, emoji=body.emoji,
                                          button_color=body.button_color)
    except ValueError as exc:
        raise HTTPException(400, tr(str(exc)))
    if not found:
        raise HTTPException(404, tr("دسته‌بندی یافت نشد."))
    db.log_admin_action(admin["id"], "ticket_department_edit", f"دسته #{department_id} (پنل وب - {admin['username']})", "ticket_department", department_id)
    return {"ok": True}


@app.delete("/api/ticket-departments/{department_id}")
def api_ticket_department_delete(department_id: int, admin=Depends(require_permission("tickets"))):
    if not db.delete_ticket_department(department_id):
        raise HTTPException(404, tr("دسته‌بندی یافت نشد."))
    db.log_admin_action(admin["id"], "ticket_department_delete", f"دسته #{department_id} (پنل وب - {admin['username']})", "ticket_department", department_id)
    return {"ok": True}


# -------------------------------------------------------------- broadcast --


class BroadcastBody(BaseModel):
    message: str = ""
    media_type: str = ""


@app.post("/api/broadcast")
async def api_broadcast(
    message: str = Form(""),
    media_type: str = Form(""),
    file: UploadFile | None = File(None),
    discount: str = Form(""),
    admin=Depends(require_permission("broadcast")),
):
    text = (message or "").strip()
    media_type = (media_type or "").strip().lower()
    if len(text) > 4000:
        raise HTTPException(400, tr("متن پیام بیش از حد طولانی است."))

    media_bytes = None
    filename = None
    content_type = None
    if file is not None:
        filename = file.filename or "media"
        content_type = file.content_type or "application/octet-stream"
        media_bytes = await file.read()
        if not media_bytes:
            raise HTTPException(400, tr("فایل انتخاب‌شده خالی است."))
        if media_type not in ("photo", "voice"):
            raise HTTPException(400, tr("نوع فایل پیام همگانی نامعتبر است."))
        if len(text) > 1024:
            raise HTTPException(400, tr("متن همراه عکس/ویس در تلگرام حداکثر ۱۰۲۴ کاراکتر می‌تواند باشد."))
        max_size = 10 * 1024 * 1024 if media_type == "photo" else 50 * 1024 * 1024
        if len(media_bytes) > max_size:
            raise HTTPException(400, tr("حجم فایل بیش از حد مجاز است."))

    if not text and media_bytes is None:
        raise HTTPException(400, tr("متن یا فایل پیام نمی‌تواند خالی باشد."))

    import broadcast_discount
    spec = None
    if (discount or "").strip():
        if admin["role"] != "owner" and "discounts" not in admin["permissions"]:
            raise HTTPException(403, tr("برای ارسال کد تخفیف دسترسی «کدهای تخفیف» لازم است."))
        try:
            spec = await asyncio.to_thread(broadcast_discount.parse, db, discount)
        except ValueError as exc:
            raise HTTPException(400, tr(str(exc)))

    import bulk_sender
    user_ids = await asyncio.to_thread(db.get_all_user_ids)
    token, database = _bot_token(), db
    code_text = None
    if spec:
        code, _ = await asyncio.to_thread(broadcast_discount.create, db, spec)
        percent = f" {spec['percent']}٪" if spec.get("percent") else ""
        code_text = f"🎁 کد تخفیف{percent}:\n{code}"
        if spec.get("hours"):
            code_text += f"\n⏳ اعتبار: {spec['hours']} ساعت"

    async def send_main(uid):
        if media_bytes is None:
            return await tg_send(token, uid, text)
        if media_type == "photo":
            return await tg_send_photo(token, uid, media_bytes, filename=filename,
                                       caption=text, content_type=content_type)
        return await tg_send_voice(token, uid, media_bytes, filename=filename, caption=text)

    async def send_one(uid):
        result = await send_main(uid)
        if code_text and result is not False:
            try:
                await bulk_sender.deliver(token, lambda: tg_send(token, uid, code_text))
            except Exception:
                logger.warning("broadcast discount code failed for user %s", uid)
        return result

    async def job():
        success, failed = await bulk_sender.broadcast(token, user_ids, send_one, concurrency=8)
        await asyncio.to_thread(
            database.log_admin_action, admin["id"], "broadcast",
            f"ارسال {media_type or 'متن'} به {len(user_ids)} کاربر | موفق: {success} | ناموفق: {failed} "
            f"(پنل وب - {admin['username']})",
        )

    bulk_sender.start(job())
    return {"total": len(user_ids), "queued": True}


# --------------------------------------------------------- live support chat --


def _support_lock_label(assigned_admin_id):
    """assigned_admin_id مثبت یعنی قفل روی ادمین تلگرام (بات/میان‌اپ)، منفی یعنی
    قفل روی ادمین وب (چون ادمین‌های وب آیدی تلگرام ندارند، با -admin_id ذخیره می‌شوند)."""
    if not assigned_admin_id:
        return None
    if assigned_admin_id < 0:
        wa = db.get_web_admin(-assigned_admin_id)
        return f"{wa['username']} (پنل وب)" if wa else "ادمین وب"
    return f"ادمین تلگرام #{assigned_admin_id}"


def _sort_support_rows(rows: list, sort: str) -> list:
    last = lambda c: str(c.get("last_at") or "")
    if sort == "last_asc":
        return sorted(rows, key=last)
    if sort == "priority_desc":
        return sorted(rows, key=lambda c: (_PRIORITY_RANK[c["priority"]], last(c)), reverse=True)
    if sort == "priority_asc":
        return sorted(rows, key=lambda c: (_PRIORITY_RANK[c["priority"]], last(c)))
    if sort == "unread_first":
        return sorted(rows, key=lambda c: (c.get("unread", 0), last(c)), reverse=True)
    if sort == "messages_desc":
        return sorted(rows, key=lambda c: (c.get("messages_count", 0), last(c)), reverse=True)
    if sort == "name":
        return sorted(rows, key=lambda c: norm_search(c.get("user_name") or c.get("user_username") or c["user_id"]))
    return sorted(rows, key=last, reverse=True)


@app.get("/api/support/conversations")
def api_support_conversations(status: Optional[str] = None, priority: Optional[str] = None, q: Optional[str] = None,
                              unread: Optional[int] = None, assigned: Optional[str] = None,
                              service: Optional[str] = None, last_sender: Optional[str] = None,
                              date_from: Optional[str] = None, date_to: Optional[str] = None,
                              sort: Optional[str] = None, admin=Depends(get_current_admin)):
    """لیست چت‌های زنده با جستجو (نام‌کاربری، نام، آیدی، سرویس مرتبط، متن پیام‌ها)،
    فیلتر (وضعیت، اولویت، خوانده‌نشده، قفل/پاسخ‌دهنده، سرویس مرتبط، آخرین فرستنده، بازه‌ی آخرین پیام) و ترتیب‌بندی."""
    my_lock_id = -admin["id"]
    is_owner = admin["role"] == "owner"
    convs = rows_to_list(db.list_support_conversations())
    names = db.get_user_names([c["user_id"] for c in convs])
    date_from, date_to = _clean_date(date_from), _clean_date(date_to)
    sort = _pick_sort(sort, _SUPPORT_SORTS, db.get_setting("support_default_sort", "last_desc"), "last_desc")
    tokens = search_tokens(q)
    body_hits = [db.find_support_user_ids_by_text(tok) for tok in tokens] if tokens and _search_in_messages_enabled() else []
    out = []
    for c in convs:
        c["status"] = c.get("status") or "open"
        if status and c["status"] != status:
            continue
        if priority and c["priority"] != priority:
            continue
        if unread and not c.get("unread"):
            continue
        assigned_id = c.get("assigned_admin_id")
        if assigned == "mine" and assigned_id != my_lock_id:
            continue
        if assigned == "other" and (not assigned_id or assigned_id == my_lock_id):
            continue
        if assigned == "free" and assigned_id:
            continue
        if service == "yes" and not c.get("ref_label"):
            continue
        if service == "no" and c.get("ref_label"):
            continue
        if last_sender in ("user", "admin") and c.get("last_sender") != last_sender:
            continue
        if not _in_date_range(c.get("last_at"), date_from, date_to):
            continue
        info = names.get(c["user_id"], {})
        c["user_name"] = info.get("first_name") or ""
        c["user_username"] = info.get("username") or ""
        c["locked_by"] = _support_lock_label(assigned_id)
        c["locked_for_me"] = bool(assigned_id) and assigned_id != my_lock_id and not is_owner
        if tokens:
            hay = norm_search(" ".join(str(x) for x in (
                c["user_id"], c["user_name"], c["user_username"], c.get("ref_label") or "", c.get("last_message") or "")))
            if not all(tok in hay or (i < len(body_hits) and c["user_id"] in body_hits[i]) for i, tok in enumerate(tokens)):
                continue
        out.append(c)
    return _sort_support_rows(out, sort)


@app.get("/api/support/{user_id}/messages")
def api_support_messages(user_id: int, since_id: int = 0, admin=Depends(get_current_admin)):
    user = db.get_user(user_id)
    if not user:
        raise HTTPException(404, tr("کاربر یافت نشد."))
    db.mark_support_read_by_admin(user_id)
    rows = rows_to_list(db.get_support_messages(user_id, since_id=since_id))
    conv = db.get_support_conversation(user_id)
    assigned = conv["assigned_admin_id"] if conv else None
    my_lock_id = -admin["id"]
    is_owner = admin["role"] == "owner"
    state = db.get_support_conversation_state(user_id)
    return {
        "user": {
            "user_id": user_id,
            "user_name": (user["first_name"] if user else "") or "",
            "user_username": (user["username"] if user else "") or "",
            "locked_by": _support_lock_label(assigned),
            "locked_for_me": bool(assigned) and assigned != my_lock_id and not is_owner,
            "status": state["status"],
            "priority": state["priority"],
            "ref_label": state["ref_label"],
        },
        "messages": [
            {"id": m["id"], "sender": m["sender"], "message": m["message"], "created_at": m["created_at"]}
            for m in rows
        ],
    }


class SupportReplyBody(BaseModel):
    message: str


@app.post("/api/support/{user_id}/messages")
async def api_support_send(user_id: int, body: SupportReplyBody, admin=Depends(get_current_admin)):
    user = (await asyncio.to_thread(db.get_user, user_id))
    if not user:
        raise HTTPException(404, tr("کاربر یافت نشد."))
    text = (body.message or "").strip()
    if not text:
        raise HTTPException(400, tr("پیام نمی‌تواند خالی باشد."))
    if len(text) > 2000:
        raise HTTPException(400, tr("پیام بیش از حد طولانی است."))
    if (await asyncio.to_thread(db.get_support_conversation_state, user_id))["status"] == "closed":
        raise HTTPException(400, tr("این گفتگو بسته است؛ برای پاسخ‌دادن ابتدا آن را باز کنید."))

    # قفل مکالمه: چون ادمین‌های وب آیدی تلگرام ندارند، با -admin_id در همان
    # ستون assigned_admin_id ذخیره می‌شود (که با آیدی‌های واقعی تلگرام تداخل ندارد).
    my_lock_id = -admin["id"]
    is_owner = admin["role"] == "owner"
    conv = (await asyncio.to_thread(db.get_support_conversation, user_id))
    assigned = conv["assigned_admin_id"] if conv else None
    if assigned and assigned != my_lock_id and not is_owner:
        raise HTTPException(
            403,
            tr(f"این گفتگو در حال حاضر توسط {_support_lock_label(assigned)} در حال پاسخ‌دهی است."),
        )
    if not is_owner:
        (await asyncio.to_thread(db.set_support_conversation_admin, user_id, my_lock_id))

    dup_id = await asyncio.to_thread(db.find_recent_duplicate_admin_reply, user_id, text)
    if dup_id:
        return {"ok": True, "id": dup_id, "duplicate": True}
    msg_id = (await asyncio.to_thread(db.add_support_message, user_id, "admin", text))
    await notify_user(user_id, f"💬 پشتیبانی:\n\n{text}")
    (await asyncio.to_thread(db.log_admin_action, admin["id"], "support_reply", f"پاسخ چت زنده به کاربر {user_id} (پنل وب - {admin['username']})", "user", user_id))
    return {"ok": True, "id": msg_id}


def _assert_support_unlocked(user_id: int, admin) -> None:
    """ادمین غیرمالک نمی‌تواند چتی را که روی ادمین دیگری قفل است مدیریت کند."""
    conv = db.get_support_conversation(user_id)
    assigned = conv["assigned_admin_id"] if conv else None
    if assigned and assigned != -admin["id"] and admin["role"] != "owner":
        raise HTTPException(403, tr(f"این گفتگو در اختیار {_support_lock_label(assigned)} است."))


@app.post("/api/support/{user_id}/close")
async def api_support_close(user_id: int, admin=Depends(require_permission("tickets"))):
    if not db.get_user(user_id):
        raise HTTPException(404, tr("کاربر یافت نشد."))
    _assert_support_unlocked(user_id, admin)
    db.set_support_status(user_id, "closed")
    db.mark_support_read_by_admin(user_id)
    db.log_admin_action(admin["id"], "support_close", f"بستن چت زنده کاربر {user_id} (پنل وب - {admin['username']})", "user", user_id)
    await notify_user(user_id, "🔒 گفتگوی پشتیبانی بسته شد.\nاگر هنوز سؤالی دارید، کافی است پیام جدیدی بفرستید تا گفتگو دوباره باز شود.")
    return {"ok": True}


@app.post("/api/support/{user_id}/reopen")
async def api_support_reopen(user_id: int, admin=Depends(require_permission("tickets"))):
    if not db.get_user(user_id):
        raise HTTPException(404, tr("کاربر یافت نشد."))
    _assert_support_unlocked(user_id, admin)
    db.set_support_status(user_id, "open")
    db.log_admin_action(admin["id"], "support_reopen", f"بازکردن چت زنده کاربر {user_id} (پنل وب - {admin['username']})", "user", user_id)
    await notify_user(user_id, "🔓 گفتگوی پشتیبانی دوباره باز شد.")
    return {"ok": True}


class SupportPriorityBody(BaseModel):
    priority: str


@app.post("/api/support/{user_id}/priority")
def api_support_priority(user_id: int, body: SupportPriorityBody, admin=Depends(require_permission("tickets"))):
    if body.priority not in TICKET_PRIORITIES:
        raise HTTPException(400, tr("اولویت نامعتبر است."))
    if not db.get_user(user_id):
        raise HTTPException(404, tr("کاربر یافت نشد."))
    _assert_support_unlocked(user_id, admin)
    db.set_support_priority(user_id, body.priority)
    db.log_admin_action(admin["id"], "support_priority", f"چت زنده کاربر {user_id} → {body.priority} (پنل وب - {admin['username']})", "user", user_id)
    return {"ok": True}


@app.delete("/api/support/{user_id}")
def api_support_delete(user_id: int, admin=Depends(require_permission("tickets"))):
    _assert_support_unlocked(user_id, admin)
    count = db.delete_support_conversation(user_id)
    db.log_admin_action(admin["id"], "support_delete", f"حذف چت زنده کاربر {user_id} ({count} پیام) (پنل وب - {admin['username']})", "user", user_id)
    return {"ok": True, "deleted_messages": count}


# -------------------------------------------------------------- resellers --


def _resolved_admin_panel_url(request: Request) -> str:
    saved = (db.get_setting("admin_panel_url", "") or "").strip().rstrip("/")
    if saved:
        return web_entry_gate.with_entry_path(saved)
    return web_entry_gate.with_entry_path(f"{request.url.scheme}://{request.url.netloc}")


async def _deliver_reseller_webpanel_link(bot_id: int, request: Request) -> bool:
    reseller_bot = (await asyncio.to_thread(main_db.get_reseller_bot, bot_id))
    if not reseller_bot or not reseller_bot["web_panel_setup_token"]:
        return False
    panel_url = _resolved_admin_panel_url(request)
    b_value = reseller_bot["link_slug"] or str(bot_id)
    link = f"{panel_url}/setup?b={b_value}&t={reseller_bot['web_panel_setup_token']}"
    text = (
        "🌐 لینک راه‌اندازی پنل وب نمایندگی شما:\n\n"
        f"{link}\n\n"
        "این لینک یک‌بارمصرف است؛ با باز کردنش یک یوزرنیم/پسورد دلخواه برای پنل وب "
        "خودت تنظیم می‌کنی."
    )
    # نماینده‌ی بدون بات توکن واقعی تلگرام ندارد و با no-bot:* ذخیره می‌شود؛‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
    # لینک چنین نماینده‌ای باید با بات اصلی ارسال شود.
    send_token = reseller_bot["bot_token"]
    if str(send_token or "").startswith("no-bot:"):
        send_token = BOT_TOKEN
    return await tg_send(send_token, reseller_bot["owner_telegram_id"], text)


def _set_main_bot_fsm_state(chat_id: int, state: Optional[str], data: Optional[dict] = None) -> bool:
    """مستقیم روی فایل SQLite استوریج FSM بات اصلی می‌نویسد - چون این پروسه‌ی پنل وب
    مستقل است و به Dispatcher زنده‌ی بات اصلی دسترسی ندارد. دقیقاً همان اسکیمای
    fsm_storage.SQLiteStorage را می‌سازد/به‌روزرسانی می‌کند (bot_manager.reconcile
    هم دقیقاً به همین شکل با پروسه‌های جدا هماهنگ می‌شود)."""
    try:
        bot_id = int(BOT_TOKEN.split(":")[0])
        conn = sqlite3.connect(f"{DB_PATH}.fsm.sqlite3", timeout=10)
        try:
            conn.execute("PRAGMA busy_timeout=4000")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS fsm_storage (
                    bot_id INTEGER NOT NULL,
                    chat_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    thread_id INTEGER,
                    business_connection_id TEXT,
                    destiny TEXT NOT NULL DEFAULT 'default',
                    state TEXT,
                    data TEXT,
                    PRIMARY KEY (bot_id, chat_id, user_id, thread_id, business_connection_id, destiny)
                )
                """
            )
            conn.execute(
                "INSERT INTO fsm_storage "
                "(bot_id, chat_id, user_id, thread_id, business_connection_id, destiny, state, data) "
                "VALUES (?, ?, ?, 0, '', 'default', ?, ?) "
                "ON CONFLICT (bot_id, chat_id, user_id, thread_id, business_connection_id, destiny) "
                "DO UPDATE SET state=excluded.state, data=excluded.data",
                (bot_id, chat_id, chat_id, state, json.dumps(data or {}, ensure_ascii=False)),
            )
            conn.commit()
        finally:
            conn.close()
        return True
    except Exception:
        logger.exception("تنظیم FSM state بات اصلی برای %s ناموفق بود.", chat_id)
        return False


@app.get("/api/reseller-panels-lite")
def api_reseller_panels_lite(admin=Depends(require_permission("resellers"))):
    """لیست سبک پنل‌ها (فقط id/name) برای انتخاب‌گرها؛ بدون نیاز به مجوز «panels»."""
    return [{"id": s["id"], "name": s["name"]} for s in db.get_panel_servers(active_only=True) if s["used_for_reseller"]]


# ------------------------------------------------- reseller bots (سطح ۱/کامل) --


@app.get("/api/reseller-bots")
def api_reseller_bots(admin=Depends(require_permission("resellers"))):
    bots = rows_to_list(db.list_reseller_bots())
    for b in bots:
        try:
            rdb = Database(resolve_db_path(b["db_path"]))
            b.update(rdb.get_bot_revenue_summary())
        except Exception:
            b["revenue_toman"] = 0
            b["paid_orders"] = 0
        b.pop("bot_token", None)
        b.pop("web_panel_setup_token", None)
    return bots


@app.get("/api/reseller-bots/revenue")
def api_reseller_bots_revenue(start: Optional[str] = None, end: Optional[str] = None, bot_id: Optional[int] = None,
                              admin=Depends(require_permission("resellers"))):
    """فروش سفارش‌های تاییدشده‌ی نماینده‌های کامل در بازه‌ی دلخواه (وقت تهران)، به تفکیک نماینده؛ با bot_id به تفکیک روز."""
    from datetime import date, datetime, timedelta, timezone
    today = (datetime.now(timezone.utc) + timedelta(hours=3, minutes=30)).date()
    try:
        d_end = date.fromisoformat(end) if end else today
        d_start = date.fromisoformat(start) if start else d_end - timedelta(days=6)
    except ValueError:
        raise HTTPException(status_code=400, detail=tr("تاریخ نامعتبر است."))
    if d_end < d_start or (d_end - d_start).days > 730:
        raise HTTPException(status_code=400, detail=tr("بازه نامعتبر است."))
    s_iso, e_iso = d_start.isoformat(), d_end.isoformat()
    bots_out = []
    days = None
    for b in db.list_reseller_bots():
        if bot_id is not None and b["id"] != bot_id:
            continue
        try:
            daily = Database(resolve_db_path(b["db_path"])).get_bot_daily_revenue(s_iso, e_iso)
        except Exception:
            logger.exception("reseller revenue failed for bot %s", b["id"])
            daily = {}
        bots_out.append({
            "id": b["id"], "owner_name": b["owner_name"], "bot_username": b["bot_username"],
            "revenue": sum(v["revenue"] for v in daily.values()), "orders": sum(v["orders"] for v in daily.values()),
        })
        if bot_id is not None:
            days = []
            d = d_end
            while d >= d_start:
                v = daily.get(d.isoformat(), {"revenue": 0, "orders": 0})
                days.append({"date": d.isoformat(), "revenue": v["revenue"], "orders": v["orders"]})
                d -= timedelta(days=1)
    bots_out.sort(key=lambda x: x["revenue"], reverse=True)
    return {
        "start": s_iso, "end": e_iso,
        "total": {"revenue": sum(x["revenue"] for x in bots_out), "orders": sum(x["orders"] for x in bots_out)},
        "bots": bots_out, "days": days,
    }


@app.post("/api/reseller-bots/{bot_id}/toggle")
def api_toggle_reseller_bot(bot_id: int, admin=Depends(require_permission("resellers"))):
    reseller_bot = db.get_reseller_bot(bot_id)
    if not reseller_bot:
        raise HTTPException(404, tr("یافت نشد."))
    db.toggle_reseller_bot(bot_id)
    db.log_admin_action(
        admin["id"], "reseller_bot_toggle", f"نماینده #{bot_id} (پنل وب - {admin['username']})", "reseller_bot", bot_id
    )
    return {"ok": True}


class ResellerBotEditBody(BaseModel):
    owner_name: Optional[str] = None
    owner_telegram_id: Optional[int] = None


@app.put("/api/reseller-bots/{bot_id}")
def api_edit_reseller_bot(bot_id: int, body: ResellerBotEditBody, admin=Depends(require_permission("resellers"))):
    reseller_bot = db.get_reseller_bot(bot_id)
    if not reseller_bot:
        raise HTTPException(404, tr("یافت نشد."))
    # رفع باگ: قبلاً اینجا فقط edit_reseller_bot صدا زده می‌شد که صرفاً ستون‌های
    # reseller_bots را عوض می‌کرد - یعنی تغییر owner_telegram_id از این مسیر کاملاً
    # ظاهری بود (مالکیت واقعی/اعتبار حجمی همچنان مال مالک قبلی می‌ماند؛ جزئیات در
    # database.transfer_reseller_ownership). حالا وقتی owner_telegram_id واقعاً عوض
    # شده باشد، از تابعی استفاده می‌شود که مالکیت را کامل (فلگ‌های نمایندگی در
    # دیتابیس اصلی + role='owner' در دیتابیس محلی بات) منتقل می‌کند.
    if body.owner_telegram_id is not None and body.owner_telegram_id != reseller_bot["owner_telegram_id"]:
        db.transfer_reseller_ownership(bot_id, body.owner_telegram_id, new_owner_name=body.owner_name)
    elif body.owner_name is not None:
        db.edit_reseller_bot(bot_id, owner_name=body.owner_name)
    db.log_admin_action(
        admin["id"], "reseller_bot_edit", f"نماینده #{bot_id} (پنل وب - {admin['username']})", "reseller_bot", bot_id
    )
    return {"ok": True}


@app.delete("/api/reseller-bots/{bot_id}")
def api_delete_reseller_bot(bot_id: int, purge_db: bool = False, admin=Depends(require_permission("resellers"))):
    reseller_bot = db.get_reseller_bot(bot_id)
    if not reseller_bot:
        raise HTTPException(404, tr("یافت نشد."))
    db.delete_reseller_bot(bot_id)
    db.purge_reseller_leftovers(reseller_bot["owner_telegram_id"])
    if purge_db:
        db.queue_db_purge(reseller_bot["bot_token"], resolve_db_path(reseller_bot["db_path"]))
    db.log_admin_action(
        admin["id"], "reseller_bot_delete",
        f"نماینده #{bot_id} (@{reseller_bot['bot_username'] or ''}) (پنل وب - {admin['username']})",
        "reseller_bot", bot_id,
    )
    return {"ok": True}


@app.get("/api/resellers/inline-commissions")
def api_list_inline_resellers(admin=Depends(require_permission("resellers"))):
    """دید ادمین به نماینده‌های «لینک اختصاصی داخل بات اصلی» و کارمزدشان
    (بند ۴ از موارد باقی‌مانده - چون خودِ نماینده فقط /reseller_link دارد و
    پنل مدیریتی جدا برایش ساخته نشده)."""
    rows = rows_to_list(db.list_inline_resellers())
    return {"items": rows}


class CommissionResellerDirectBody(BaseModel):
    owner_telegram_id: int
    percent: int


class CommissionResellerPercentBody(BaseModel):
    percent: int


class CommissionResellerRejectBody(BaseModel):
    reason: str


@app.post("/api/resellers/inline-commissions")
def api_create_inline_reseller(body: CommissionResellerDirectBody, admin=Depends(require_permission("resellers"))):
    """ساخت مستقیم یک نماینده‌ی کمیسیونی توسط ادمین (بدون نیاز به درخواست
    قبلی از سمت کاربر) - نمایندگی کمیسیونی نه حجم دارد نه محصول آماده،
    فقط یک درصد کمیسیون دائمی تا زمان غیرفعال‌سازی."""
    if not (1 <= body.percent <= 100):
        raise HTTPException(400, tr("درصد باید بین ۱ تا ۱۰۰ باشد."))
    user_row = db.get_user(body.owner_telegram_id)
    if not user_row:
        raise HTTPException(404, tr("این کاربر هنوز با بات /start نزده است."))
    if db.is_inline_reseller(body.owner_telegram_id):
        raise HTTPException(400, tr("این کاربر همین الان هم نماینده‌ی کمیسیونی فعال است."))
    db.enable_inline_reseller(body.owner_telegram_id, body.percent)
    db.log_admin_action(
        admin["id"], "commission_reseller_direct_create",
        f"کاربر {body.owner_telegram_id} | {body.percent}٪ (پنل وب - {admin['username']})",
    )
    asyncio.create_task(tg_send(
        _bot_token(), body.owner_telegram_id,
        "🎉 شما توسط ادمین به‌عنوان نماینده‌ی کمیسیونی تعیین شدید!\n\n"
        f"روی هر خرید مشتریانی که با لینک اختصاصی‌تان وارد شوند، {body.percent}٪ کارمزد به کیف پول شما اضافه "
        "می‌شود - تا وقتی ادمین نمایندگی‌تان را غیرفعال کند.\n"
        "برای دیدن لینک و آمار، دستور /reseller_link را در بات بفرستید.",
    ))
    return {"ok": True}


@app.put("/api/resellers/inline-commissions/{telegram_id}")
def api_edit_inline_reseller_percent(telegram_id: int, body: CommissionResellerPercentBody, admin=Depends(require_permission("resellers"))):
    if not (1 <= body.percent <= 100):
        raise HTTPException(400, tr("درصد باید بین ۱ تا ۱۰۰ باشد."))
    if not db.is_inline_reseller(telegram_id):
        raise HTTPException(404, tr("این کاربر نماینده‌ی کمیسیونی فعال نیست."))
    db.set_inline_reseller_commission_percent(telegram_id, body.percent)
    db.log_admin_action(
        admin["id"], "commission_reseller_edit_percent",
        f"کاربر {telegram_id} → {body.percent}٪ (پنل وب - {admin['username']})",
    )
    asyncio.create_task(tg_send(_bot_token(), telegram_id, f"📊 درصد کمیسیون نمایندگی شما به {body.percent}٪ تغییر کرد."))
    return {"ok": True}


@app.delete("/api/resellers/inline-commissions/{telegram_id}")
def api_disable_inline_reseller(telegram_id: int, admin=Depends(require_permission("resellers"))):
    if not db.is_inline_reseller(telegram_id):
        raise HTTPException(404, tr("این کاربر نماینده‌ی کمیسیونی فعال نیست."))
    db.disable_inline_reseller(telegram_id)
    db.log_admin_action(
        admin["id"], "commission_reseller_disable", f"کاربر {telegram_id} (پنل وب - {admin['username']})",
    )
    asyncio.create_task(tg_send(_bot_token(), telegram_id, "⛔️ نمایندگی کمیسیونی شما توسط ادمین غیرفعال شد."))
    return {"ok": True}


@app.get("/api/resellers/commission-requests")
def api_list_commission_reseller_requests(status: str = "pending", admin=Depends(require_permission("resellers"))):
    rows = rows_to_list(db.list_commission_reseller_requests(status or None))
    for r in rows:
        u = db.get_user(r["user_id"])
        r["username"] = u["username"] if u else None
        r["first_name"] = u["first_name"] if u else None
    return {"items": rows}


@app.post("/api/resellers/commission-requests/{request_id}/approve")
def api_approve_commission_reseller_request(request_id: int, admin=Depends(require_permission("resellers"))):
    req = db.get_commission_reseller_request(request_id)
    if not req or req["status"] != "pending":
        raise HTTPException(404, tr("این درخواست دیگر معتبر نیست."))
    approved = db.approve_commission_reseller_request(request_id, req["proposed_percent"], admin["id"])
    if not approved:
        raise HTTPException(409, tr("این درخواست همین الان بررسی شد."))
    db.log_admin_action(
        admin["id"], "commission_reseller_approve",
        f"درخواست #{request_id} | کاربر {req['user_id']} | {req['proposed_percent']}٪ (پنل وب - {admin['username']})",
    )
    asyncio.create_task(tg_send(
        _bot_token(), req["user_id"],
        "✅ درخواست نمایندگی کمیسیونی شما تایید شد!\n\n"
        f"روی هر خرید مشتریانی که با لینک اختصاصی‌تان وارد شوند، {req['proposed_percent']}٪ کارمزد به کیف پول شما "
        "اضافه می‌شود - تا وقتی ادمین نمایندگی‌تان را غیرفعال کند.\n"
        "برای دیدن لینک و آمار، دستور /reseller_link را در بات بفرستید.",
    ))
    return {"ok": True}


@app.post("/api/resellers/commission-requests/{request_id}/reject")
def api_reject_commission_reseller_request(request_id: int, body: CommissionResellerRejectBody, admin=Depends(require_permission("resellers"))):
    req = db.get_commission_reseller_request(request_id)
    if not req or req["status"] != "pending":
        raise HTTPException(404, tr("این درخواست دیگر معتبر نیست."))
    rejected = db.reject_commission_reseller_request(request_id, body.reason, admin["id"])
    if not rejected:
        raise HTTPException(409, tr("این درخواست همین الان بررسی شد."))
    db.log_admin_action(
        admin["id"], "commission_reseller_reject",
        f"درخواست #{request_id} | کاربر {req['user_id']} | دلیل: {body.reason} (پنل وب - {admin['username']})",
    )
    asyncio.create_task(tg_send(
        _bot_token(), req["user_id"],
        f"❌ متاسفانه درخواست نمایندگی کمیسیونی شما (#{request_id}) رد شد.\n\nدلیل: {body.reason}",
    ))
    return {"ok": True}


_RESELLER_AXIS_SETTING_KEYS = (
    "reseller_axis_bot_dedicated_enabled", "reseller_axis_bot_inline_link_enabled",
    "reseller_axis_bot_none_enabled", "reseller_axis_webpanel_enabled", "reseller_axis_miniapp_enabled",
    "reseller_axis_supply_volume_enabled", "reseller_axis_supply_fixed_product_enabled",
)


@app.get("/api/resellers/axis-settings")
async def api_get_reseller_axis_settings(admin=Depends(require_permission("resellers"))):
    """وضعیت روشن/خاموش سراسری ۴ محور فرم درخواست نمایندگی + لیست محصولات
    مجاز برای مدل تامین «محصول آماده» (بند ۶ اسپک)."""
    settings = {k: (await asyncio.to_thread(db.get_setting, k, "1")) == "1" for k in _RESELLER_AXIS_SETTING_KEYS}
    raw_ids = (await asyncio.to_thread(db.get_setting, "reseller_fixed_product_ids", "")) or ""
    allowed_ids = {int(x) for x in raw_ids.split(",") if x.strip().isdigit()}
    products = (await asyncio.to_thread(db.get_all_products))
    return {
        "ok": True,
        "axes": settings,
        "products": [
            {"id": p["id"], "name": p["name"], "category_name": p["category_name"],
             "is_active": bool(p["is_active"]), "allowed_for_fixed_product": p["id"] in allowed_ids}
            for p in products
        ],
    }


class ResellerAxisSettingsBody(BaseModel):
    axes: dict = {}
    fixed_product_ids: Optional[list] = None


@app.post("/api/resellers/axis-settings")
async def api_set_reseller_axis_settings(body: ResellerAxisSettingsBody, admin=Depends(require_permission("resellers"))):
    for key, value in (body.axes or {}).items():
        if key not in _RESELLER_AXIS_SETTING_KEYS:
            continue
        (await asyncio.to_thread(db.set_setting, key, "1" if value else "0"))
    if body.fixed_product_ids is not None:
        clean_ids = ",".join(str(int(x)) for x in body.fixed_product_ids)
        (await asyncio.to_thread(db.set_setting, "reseller_fixed_product_ids", clean_ids))
    (await asyncio.to_thread(db.log_admin_action, 
        admin["id"], "reseller_axis_settings_update", f"تنظیمات محورهای نمایندگی (پنل وب - {admin['username']})",
    ))
    return {"ok": True}


@app.post("/api/reseller-bots/{bot_id}/web-panel/enable")
async def api_enable_reseller_webpanel(bot_id: int, request: Request, admin=Depends(require_permission("resellers"))):
    reseller_bot = (await asyncio.to_thread(db.get_reseller_bot, bot_id))
    if not reseller_bot:
        raise HTTPException(404, tr("یافت نشد."))
    if reseller_bot["web_panel_enabled"]:
        raise HTTPException(400, tr("قبلاً فعال است؛ برای لینک جدید از «ساخت لینک جدید» استفاده کنید."))
    (await asyncio.to_thread(db.enable_reseller_web_panel, bot_id))
    (await asyncio.to_thread(db.log_admin_action, 
        admin["id"], "reseller_webpanel_enable", f"نماینده #{bot_id} (پنل وب - {admin['username']})",
        "reseller_bot", bot_id,
    ))
    sent = await _deliver_reseller_webpanel_link(bot_id, request)
    return {"ok": True, "sent_to_owner": sent}


@app.post("/api/reseller-bots/{bot_id}/web-panel/regenerate")
async def api_regen_reseller_webpanel(bot_id: int, request: Request, admin=Depends(require_permission("resellers"))):
    reseller_bot = (await asyncio.to_thread(db.get_reseller_bot, bot_id))
    if not reseller_bot:
        raise HTTPException(404, tr("یافت نشد."))
    (await asyncio.to_thread(db.regenerate_reseller_web_panel_token, bot_id))
    (await asyncio.to_thread(db.log_admin_action, 
        admin["id"], "reseller_webpanel_regen", f"نماینده #{bot_id} (پنل وب - {admin['username']})",
        "reseller_bot", bot_id,
    ))
    sent = await _deliver_reseller_webpanel_link(bot_id, request)
    return {"ok": True, "sent_to_owner": sent}


@app.post("/api/reseller-bots/{bot_id}/web-panel/disable")
def api_disable_reseller_webpanel(bot_id: int, admin=Depends(require_permission("resellers"))):
    reseller_bot = db.get_reseller_bot(bot_id)
    if not reseller_bot:
        raise HTTPException(404, tr("یافت نشد."))
    db.disable_reseller_web_panel(bot_id)
    db.log_admin_action(
        admin["id"], "reseller_webpanel_disable", f"نماینده #{bot_id} (پنل وب - {admin['username']})",
        "reseller_bot", bot_id,
    )
    return {"ok": True}


@app.get("/api/reseller-bots/{bot_id}/web-panel/login-link")
def api_reseller_webpanel_login_link(bot_id: int, request: Request, admin=Depends(require_permission("resellers"))):
    reseller_bot = db.get_reseller_bot(bot_id)
    if not reseller_bot:
        raise HTTPException(404, tr("یافت نشد."))
    panel_url = _resolved_admin_panel_url(request)
    b_value = reseller_bot["link_slug"] or str(bot_id)
    return {"login_link": f"{panel_url}/?b={b_value}"}


# --------------------------------------------- resellers (سطح ۲ / اعتبار حجمی) --


@app.get("/api/resellers")
def api_resellers(admin=Depends(require_permission("resellers"))):
    rows = rows_to_list(db.get_resellers())
    sales = db.get_reseller_sales_map()
    for r in rows:
        s = sales.get(r["telegram_id"], {"configs": 0, "volume_gb": 0})
        r["sold_configs"] = s["configs"]
        r["sold_volume_gb"] = s["volume_gb"]
    return rows


TIER_MODEL_LABELS = {
    "commission": "کمیسیون",
    "discount": "تخفیف دائمی و خرید عمده",
    "fixed_product": "خرید عمده محصول",
    "volume_credit": "خرید عمده حجم",
    "hybrid": "حجم + محصول",
}
TIER_FLAG_KEYS = ("is_enabled", "accepts_new", "has_miniapp", "has_web_panel", "has_dedicated_bot", "auto_approve", "cap_commission", "cap_discount", "personal_discount", "panel_analytics", "panel_discounts")


class TierBody(BaseModel):
    title: Optional[str] = None
    icon: Optional[str] = None
    summary: Optional[str] = None
    description: Optional[str] = None
    is_enabled: Optional[bool] = None
    sort_order: Optional[int] = None
    commission_min: Optional[int] = None
    commission_max: Optional[int] = None
    permanent_discount_percent: Optional[int] = None
    min_qty: Optional[int] = None
    min_volume_gb: Optional[int] = None
    has_miniapp: Optional[bool] = None
    has_web_panel: Optional[bool] = None
    has_dedicated_bot: Optional[bool] = None
    auto_approve: Optional[bool] = None
    credit_limit_toman: Optional[int] = None
    membership_fee_toman: Optional[int] = None
    duration_days: Optional[int] = None
    supply_mode: Optional[str] = None
    accepts_new: Optional[bool] = None
    allowed_product_ids: Optional[str] = None
    default_panel_id: Optional[int] = None
    cap_commission: Optional[bool] = None
    cap_discount: Optional[bool] = None
    personal_discount: Optional[bool] = None
    panel_analytics: Optional[bool] = None
    panel_discounts: Optional[bool] = None


class TierCreateBody(BaseModel):
    title: str
    clone_from: Optional[str] = None


class TierQtyDiscountBody(BaseModel):
    min_qty: int
    discount_percent: int


def _tier_view(row):
    d = row_to_dict(row)
    d["id"] = d["code"]
    d["supply_mode"] = d["model"] if d["model"] in Database.RESELLER_SUPPLY_MODELS else ""
    d["builtin"] = d["code"] in Database.BUILTIN_RESELLER_TIERS
    labels = [TIER_MODEL_LABELS[d["supply_mode"]]] if d["supply_mode"] else []
    labels += [TIER_MODEL_LABELS[k] for k, cap in (("commission", "cap_commission"), ("discount", "cap_discount")) if d[cap]]
    d["model_label"] = " + ".join(labels)
    if d.get("accepts_new") is None:
        d["accepts_new"] = 1
    for key in TIER_FLAG_KEYS:
        d[key] = bool(d[key])
    return d


def _tier_or_404(code: str):
    row = db.get_reseller_tier(code)
    if not row:
        raise HTTPException(status_code=404, detail=tr("سطح پیدا نشد."))
    return row


class MembershipChange(BaseModel):
    version: str
    action: str
    days: int = 0
    note: str = ''


@app.get('/api/membership-ops')
def membership_overview(admin=Depends(require_permission('resellers'))):
    return db.membership_dashboard()


@app.post('/api/membership-ops/discounts')
def membership_discounts(body: dict, admin=Depends(require_permission('resellers'))):
    values = body.get('values')
    if not isinstance(values, list):
        raise HTTPException(400, 'درصدهای تخفیف نامعتبر است.')
    try:
        db.set_membership_discounts(values)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {'ok': True}


@app.get('/api/membership-ops/{uid}')
def membership_details(uid: int, admin=Depends(require_permission('resellers'))):
    return db.membership_history(uid)


@app.post('/api/membership-ops/{uid}')
def membership_action(uid: int, body: MembershipChange, admin=Depends(require_permission('resellers'))):
    if len(body.note) > 1000:
        raise HTTPException(400, 'یادداشت حداکثر هزار نویسه است.')
    try:
        db.membership_change(uid, body.action, body.version, admin['username'], body.note.strip(), body.days)
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {'ok': True}


@app.get("/api/reseller-tiers")
def api_reseller_tiers(admin=Depends(require_permission("resellers"))):
    out = []
    report = db.get_reseller_tier_report()
    for row in db.list_reseller_tiers():
        d = _tier_view(row)
        d["report"] = report.get(row["code"], {})
        d["qty_discounts"] = rows_to_list(db.list_tier_qty_discounts(row["code"]))
        d["members_count"] = len(db.list_tier_members(row["code"]))
        out.append(d)
    return out


@app.post("/api/reseller-tiers")
def api_create_reseller_tier(body: TierCreateBody, admin=Depends(require_permission("resellers"))):
    try:
        code = db.create_reseller_tier(body.title, body.clone_from)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    db.log_admin_action(admin["id"], "reseller_tier_create", code, "reseller_tier", None)
    return {"ok": True, "code": code}


@app.delete("/api/reseller-tiers/{code}")
def api_delete_reseller_tier(code: str, admin=Depends(require_permission("resellers"))):
    _tier_or_404(code)
    try:
        db.delete_reseller_tier(code)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    db.log_admin_action(admin["id"], "reseller_tier_delete", code, "reseller_tier", None)
    return {"ok": True}


@app.put("/api/reseller-tiers/{code}")
def api_update_reseller_tier(code: str, body: TierBody, admin=Depends(require_permission("resellers"))):
    _tier_or_404(code)
    nullable = set(Database.RESELLER_TIER_NULLABLE_FIELDS)
    fields = {k: v for k, v in body.dict(exclude_unset=True).items() if v is not None or k in nullable}
    if "title" in fields and not str(fields["title"]).strip():
        raise HTTPException(status_code=400, detail=tr("عنوان سطح نمی‌تواند خالی باشد."))
    if "credit_limit_toman" in fields and not 0 <= int(fields["credit_limit_toman"]) <= MAX_CREDIT_LIMIT_TOMAN:
        raise HTTPException(status_code=400, detail=tr("سقف اعتبار باید بین ۰ تا ۱۰ میلیارد تومان باشد."))
    if not 0 <= int(fields.get("membership_fee_toman") or 0) <= MAX_CREDIT_LIMIT_TOMAN:
        raise HTTPException(status_code=400, detail=tr("هزینه‌ی تمدید باید بین ۰ تا ۱۰ میلیارد تومان باشد."))
    if not 0 <= int(fields.get("duration_days") or 0) <= 3650:
        raise HTTPException(status_code=400, detail=tr("مدت دوره باید بین ۰ تا ۳۶۵۰ روز باشد."))
    try:
        db.update_reseller_tier(code, **fields)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    db.log_admin_action(admin["id"], "reseller_tier_update", code, "reseller_tier", None)
    return {"ok": True}


@app.post("/api/reseller-tiers/{code}/toggle")
def api_toggle_reseller_tier(code: str, admin=Depends(require_permission("resellers"))):
    row = _tier_or_404(code)
    db.update_reseller_tier(code, is_enabled=0 if row["is_enabled"] else 1)
    db.log_admin_action(admin["id"], "reseller_tier_toggle", code, "reseller_tier", None)
    return {"ok": True}


@app.get("/api/reseller-tiers/{code}/qty-discounts")
def api_tier_qty_discounts(code: str, admin=Depends(require_permission("resellers"))):
    _tier_or_404(code)
    return rows_to_list(db.list_tier_qty_discounts(code))


@app.post("/api/reseller-tiers/{code}/qty-discounts")
def api_add_tier_qty_discount(code: str, body: TierQtyDiscountBody, admin=Depends(require_permission("resellers"))):
    _tier_or_404(code)
    try:
        discount_id = db.set_tier_qty_discount(code, body.min_qty, body.discount_percent)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    db.log_admin_action(admin["id"], "reseller_tier_qty_discount", f"{code}: {body.min_qty}+ = {body.discount_percent}%", "reseller_tier", None)
    return {"id": discount_id}


@app.delete("/api/reseller-tiers/qty-discounts/{discount_id}")
def api_delete_tier_qty_discount(discount_id: int, admin=Depends(require_permission("resellers"))):
    if not db.delete_tier_qty_discount(discount_id):
        raise HTTPException(status_code=404, detail=tr("ردیف پیدا نشد."))
    db.log_admin_action(admin["id"], "reseller_tier_qty_discount_delete", str(discount_id), "reseller_tier", None)
    return {"ok": True}


@app.get("/api/reseller-tiers/{code}/members")
def api_tier_members(code: str, admin=Depends(require_permission("resellers"))):
    _tier_or_404(code)
    return rows_to_list(db.list_tier_members(code))


class TierMemberBody(BaseModel):
    telegram_id: int
    discount_percent: Optional[int] = None


@app.post("/api/reseller-tiers/{code}/members")
async def api_add_tier_member(code: str, body: TierMemberBody, admin=Depends(require_permission("resellers"))):
    tier = _tier_or_404(code)
    if tier["model"] in Database.RESELLER_SUPPLY_MODELS:
        raise HTTPException(status_code=400, detail=tr("برای سطح دارای تأمین از «نماینده کردن» در صفحه‌ی کاربر استفاده کنید."))
    tg_id = body.telegram_id
    if not (await asyncio.to_thread(db.get_user, tg_id)):
        raise HTTPException(status_code=404, detail=tr("کاربر یافت نشد."))
    current = await asyncio.to_thread(db.get_agent_tier, tg_id) or await asyncio.to_thread(db.get_suspended_tier, tg_id)
    if current == code:
        raise HTTPException(status_code=400, detail=tr("این کاربر همین الان عضو این سطح است."))
    if current:
        raise HTTPException(status_code=400, detail=tr("این کاربر همین الان نماینده‌ی سطح دیگری است."))
    discount_percent = body.discount_percent
    if tier["personal_discount"]:
        if discount_percent is None:
            raise HTTPException(status_code=400, detail=tr("درصد تخفیف را مشخص کنید."))
        if not 1 <= int(discount_percent) <= 100:
            raise HTTPException(status_code=400, detail=tr("درصد تخفیف باید بین ۱ تا ۱۰۰ باشد."))
    elif discount_percent is not None:
        raise HTTPException(status_code=400, detail=tr("درصد تخفیف فقط برای سطح نقره‌ای قابل تنظیم است."))
    await asyncio.to_thread(db.set_user_reseller_tier, tg_id, code, discount_percent)
    await asyncio.to_thread(db.log_admin_action, admin["id"], "reseller_tier_member_add", f"{code}: {tg_id}", "user", tg_id)
    await notify_user(
        tg_id,
        f"✅ شما توسط مدیریت در سطح {tier['icon']} {tier['title']} قرار گرفتید. "
        "تخفیف‌ها هنگام «خرید کانفیگ» خودکار اعمال می‌شود.",
    )
    return {"ok": True}


@app.delete("/api/reseller-tiers/{code}/members/{user_id}")
def api_remove_tier_member(code: str, user_id: int, admin=Depends(require_permission("resellers"))):
    tier = _tier_or_404(code)
    if db.get_user_reseller_tier(user_id) != code:
        raise HTTPException(status_code=404, detail=tr("این کاربر عضو این سطح نیست."))
    if tier["model"] in Database.RESELLER_SUPPLY_MODELS:
        raise HTTPException(status_code=400, detail=tr("این نماینده را از صفحه‌ی مدیریت نماینده‌ها حذف کنید."))
    db.set_user_reseller_tier(user_id, None)
    if tier["cap_commission"]:
        db.disable_inline_reseller(user_id)
    db.log_admin_action(admin["id"], "reseller_tier_member_remove", f"{code}: {user_id}", "user", user_id)
    return {"ok": True}


@app.get("/api/reseller-tier-requests")
def api_tier_requests(status: Optional[str] = "pending", admin=Depends(require_permission("resellers"))):
    out = []
    for req in rows_to_list(db.list_tier_requests(status or None)):
        user = row_to_dict(db.get_user(req["user_id"])) or {}
        tier = db.get_reseller_tier(req["tier_code"])
        req["tier_title"] = tier["title"] if tier else req["tier_code"]
        req["username"] = user.get("username")
        req["first_name"] = user.get("first_name")
        out.append(req)
    return out


async def _decide_tier_request_web(request_id: int, admin, approve: bool):
    req = db.get_tier_request(request_id)
    if not req:
        raise HTTPException(status_code=404, detail=tr("درخواست پیدا نشد."))
    done = db.approve_tier_request(request_id, 0) if approve else db.reject_tier_request(request_id, 0)
    if not done:
        raise HTTPException(status_code=409, detail=tr("این درخواست دیگر در انتظار بررسی نیست."))
    tier = db.get_reseller_tier(req["tier_code"])
    label = f"{tier['icon']} {tier['title']}" if tier else req["tier_code"]
    db.log_admin_action(
        admin["id"], "tier_request_approve" if approve else "tier_request_reject",
        f"درخواست #{request_id} | کاربر {req['user_id']} | سطح {req['tier_code']}", "user", req["user_id"],
    )
    text = (
        f"✅ درخواست شما برای سطح {label} تایید شد. تخفیف‌ها هنگام «خرید کانفیگ» خودکار اعمال می‌شود."
        if approve else f"❌ متاسفانه درخواست شما برای سطح {label} رد شد."
    )
    await tg_send(_bot_token(), req["user_id"], text)
    return {"ok": True}


@app.post("/api/reseller-tier-requests/{request_id}/approve")
async def api_approve_tier_request(request_id: int, admin=Depends(require_permission("resellers"))):
    return await _decide_tier_request_web(request_id, admin, True)


@app.post("/api/reseller-tier-requests/{request_id}/reject")
async def api_reject_tier_request(request_id: int, admin=Depends(require_permission("resellers"))):
    return await _decide_tier_request_web(request_id, admin, False)


class ResellerCreditBody(BaseModel):
    delta_gb: int
    reason: Optional[str] = None


@app.post("/api/resellers/{tg_id}/credit")
async def api_adjust_reseller_credit(tg_id: int, body: ResellerCreditBody, admin=Depends(require_permission("resellers"))):
    if body.delta_gb == 0:
        raise HTTPException(400, tr("مقدار اعتبار نمی‌تواند صفر باشد."))
    if not db.is_reseller(tg_id):
        raise HTTPException(400, tr("این کاربر نماینده فعال نیست."))
    try:
        await asyncio.to_thread(
            db.adjust_reseller_credit, tg_id, body.delta_gb,
            admin_id=admin["id"], reason=body.reason or "تنظیم از پنل وب",
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    (await asyncio.to_thread(db.log_admin_action, 
        admin["id"], "reseller_credit_adjust",
        f"نماینده {tg_id} به میزان {body.delta_gb:,} گیگ (پنل وب - {admin['username']})",
        "reseller", tg_id,
    ))
    await notify_user(tg_id, f"📦 اعتبار حجمی نمایندگی شما تغییر کرد: {body.delta_gb:+,} گیگابایت")
    return {"ok": True}


@app.get("/api/resellers/{tg_id}/log")
def api_reseller_log(tg_id: int, admin=Depends(require_permission("resellers"))):
    return rows_to_list(db.get_reseller_credit_log(tg_id, limit=50))


class ResellerToggleBody(BaseModel):
    enabled: bool


@app.post("/api/resellers/{tg_id}/status")
def api_reseller_status(tg_id: int, body: ResellerToggleBody, admin=Depends(require_permission("resellers"))):
    db.set_reseller_status(tg_id, body.enabled)
    db.log_admin_action(admin["id"], "reseller_status_toggle", f"نماینده {tg_id} -> {body.enabled}", "reseller", tg_id)
    return {"ok": True}


class ResellerPanelBody(BaseModel):
    panel_server_id: Optional[int] = None


@app.post("/api/resellers/{tg_id}/panel")
def api_set_reseller_panel(tg_id: int, body: ResellerPanelBody, admin=Depends(require_permission("resellers"))):
    db.set_reseller_panel(tg_id, body.panel_server_id)
    db.log_admin_action(
        admin["id"], "reseller_panel_set",
        f"نماینده {tg_id} -> پنل {body.panel_server_id or 'پیش‌فرض خودکار'} (پنل وب - {admin['username']})",
        "reseller", tg_id,
    )
    return {"ok": True}


class ResellerManageBody(BaseModel):
    owner_name: Optional[str] = None
    enabled: Optional[bool] = None
    supply_model: Optional[str] = None
    supply_product_id: Optional[int] = None
    supply_products: Optional[list] = None
    panel_server_id: Optional[int] = None


@app.get("/api/resellers/{tg_id}/manage")
def api_reseller_manage(tg_id: int, admin=Depends(require_permission("resellers"))):
    user = row_to_dict(db.get_user(tg_id))
    if not user:
        raise HTTPException(404, tr("کاربر یافت نشد."))
    supply = db.get_reseller_supply(tg_id)
    inventory = rows_to_list(db.get_reseller_product_inventory(tg_id))
    bot_rows = [dict(x) for x in db.list_reseller_bots() if x["owner_telegram_id"] == tg_id]
    for b in bot_rows:
        b.pop("bot_token", None); b.pop("web_panel_setup_token", None)
    return {"user": user, "supply": supply, "inventory": inventory, "bots": bot_rows}


@app.patch("/api/resellers/{tg_id}")
def api_edit_reseller(tg_id: int, body: ResellerManageBody, admin=Depends(require_permission("resellers"))):
    user = db.get_user(tg_id)
    if not user:
        raise HTTPException(404, tr("کاربر یافت نشد."))
    if body.supply_model is not None and body.supply_model not in Database.RESELLER_SUPPLY_MODELS:
        raise HTTPException(400, tr("مدل تامین نامعتبر است."))
    if body.supply_model in ("fixed_product", "hybrid"):
        items = body.supply_products or []
        if not items and body.supply_product_id:
            items = [{"product_id": body.supply_product_id, "qty": 1}]
        normalized = []; seen = set()
        for item in items:
            try: pid, qty = int(item.get("product_id")), int(item.get("qty"))
            except Exception: raise HTTPException(400, tr("فهرست محصولات نامعتبر است."))
            if pid in seen or qty < 0: raise HTTPException(400, tr("محصول تکراری یا تعداد نامعتبر است."))
            product = db.get_product(pid)
            if not product or not product["is_active"] or not product["is_auto_provision"]:
                raise HTTPException(400, tr(f"محصول #{pid} فعال یا خودکار-ساز نیست."))
            seen.add(pid); normalized.append((pid, qty))
        if not normalized and body.supply_model == "fixed_product": raise HTTPException(400, tr("حداقل یک محصول را انتخاب کنید."))
    panel_was_sent = "panel_server_id" in getattr(body, "model_fields_set", set())
    if panel_was_sent and body.panel_server_id is not None:
        panel = db.get_panel_server(body.panel_server_id)
        if not panel or not panel["is_active"] or not panel["used_for_reseller"]:
            raise HTTPException(400, tr("پنل انتخاب‌شده فعال نیست یا برای نمایندگی مجاز نشده است."))
    if body.owner_name is not None:
        db.update_user_profile(tg_id, first_name=body.owner_name)
    if body.enabled is not None:
        db.set_reseller_status(tg_id, body.enabled)
    if body.supply_model is not None:
        normalized = normalized if body.supply_model in ("fixed_product", "hybrid") else []
        db.set_reseller_supply_model(tg_id, body.supply_model, normalized[0][0] if normalized else None)
        if body.supply_model in ("fixed_product", "hybrid") and "supply_products" in getattr(body, "model_fields_set", set()):
            # تنظیم مستقیم موجودی چندمحصولی؛ هر محصول مقدار دقیقاً انتخاب‌شده را می‌گیرد.
            existing = {int(x["product_id"]): int(x["qty_remaining"] or 0) for x in db.get_reseller_product_inventory(tg_id)}
            wanted = {pid: qty for pid, qty in normalized}
            for pid in set(existing) | set(wanted):
                target = wanted.get(pid, 0)
                current = existing.get(pid, 0)
                if target != current:
                    db.adjust_reseller_product_credit(tg_id, pid, target - current, admin_id=admin["id"], reason="تنظیم چندمحصولی نمایندگی از پنل مدیریت")
    if panel_was_sent:
        db.set_reseller_panel(tg_id, body.panel_server_id)
    elif body.supply_model is not None:
        # تغییر مدل تامین بدون ارسال پنل، پنل فعلی را دست‌نخورده نگه می‌دارد.
        pass
    db.log_admin_action(admin["id"], "reseller_level2_edit", f"ویرایش نماینده {tg_id} (پنل وب - {admin['username']})", "reseller", tg_id)
    return {"ok": True}


class ResellerProductInventoryBody(BaseModel):
    delta: int
    reason: Optional[str] = None


@app.post("/api/resellers/{tg_id}/products/{product_id}/inventory")
def api_adjust_reseller_product_inventory(tg_id: int, product_id: int, body: ResellerProductInventoryBody, admin=Depends(require_permission("resellers"))):
    if not db.is_reseller(tg_id):
        raise HTTPException(400, tr("این کاربر نماینده فعال نیست."))
    product = db.get_product(product_id)
    if not product or not product["is_active"] or not product["is_auto_provision"]:
        raise HTTPException(400, tr("محصول معتبر یا خودکار-ساز نیست."))
    try:
        qty = db.adjust_reseller_product_credit(tg_id, product_id, body.delta, admin_id=admin["id"], reason=body.reason)
    except ValueError as e:
        raise HTTPException(400, str(e))
    db.log_admin_action(admin["id"], "reseller_product_inventory", f"نماینده {tg_id} | محصول {product_id} | {body.delta:+d}", "reseller", tg_id)
    return {"ok": True, "qty_remaining": qty}


@app.delete("/api/resellers/{tg_id}")
def api_delete_reseller(tg_id: int, admin=Depends(require_permission("resellers"))):
    if not db.get_user(tg_id):
        raise HTTPException(404, tr("کاربر یافت نشد."))
    # حذف کامل باید دقیقاً از همان موتور مرکزی حذف نمایندگی استفاده کند تا
    # فایل DB اختصاصی، اعتبار، پنل، بات و لینک/کمیسیون همگی پاک شوند.
    db.wipe_agent_state(tg_id)
    db.log_admin_action(admin["id"], "reseller_level2_delete", f"حذف نماینده {tg_id} (پنل وب - {admin['username']})", "reseller", tg_id)
    return {"ok": True}


@app.get("/api/resellers/analytics/cohort")
def api_reseller_cohort(days: int = 30, months: int = 6, admin=Depends(require_permission("resellers"))):
    """تحلیل کوهورت (نگهداشت ماهانه) و ریزش (churn) نمایندگی‌ها."""
    days = max(1, min(days, 365))
    months = max(1, min(months, 12))
    return db.get_reseller_cohort_churn(inactivity_days=days, months=months)


@app.get("/api/resellers/orphans")
def api_reseller_orphans(admin=Depends(require_permission("resellers"))):
    return rows_to_list(db.list_orphaned_reseller_users())


@app.post("/api/resellers/{tg_id}/purge")
def api_purge_reseller_leftovers(tg_id: int, admin=Depends(require_permission("resellers"))):
    db.purge_reseller_leftovers(tg_id)
    db.log_admin_action(
        admin["id"], "reseller_orphan_purge", f"کاربر {tg_id} (پنل وب - {admin['username']})", "reseller", tg_id
    )
    return {"ok": True}


# ------------------------------------------------------ reseller payment config --

@app.get("/api/reseller-tiers/{code}/payment-methods")
def api_reseller_payment_methods(code: str, admin=Depends(require_permission("resellers"))):
    tier = db.get_reseller_tier(code)
    if not tier:
        raise HTTPException(404, tr("سطح نمایندگی پیدا نشد."))
    allowed = db.get_reseller_payment_methods(code)
    catalog = [x for x in db.get_payment_methods_catalog() if x["key"] != "wallet"]
    keys = {x["key"] for x in catalog}
    selected = [k for k in (allowed if allowed is not None else keys) if k in keys]
    return {"methods": catalog, "selected": selected, "all_enabled_by_default": allowed is None}

class ResellerPaymentMethodsBody(BaseModel):
    methods: List[str]

@app.put("/api/reseller-tiers/{code}/payment-methods")
def api_set_reseller_payment_methods(code: str, body: ResellerPaymentMethodsBody, admin=Depends(require_permission("resellers"))):
    tier = db.get_reseller_tier(code)
    if not tier:
        raise HTTPException(404, tr("سطح نمایندگی پیدا نشد."))
    catalog = [x for x in db.get_payment_methods_catalog() if x["key"] != "wallet"]
    valid = {x["key"] for x in catalog}
    methods = [m for m in body.methods if m in valid]
    if not methods:
        raise HTTPException(400, tr("حداقل یک روش پرداخت انتخاب کنید."))
    db.set_reseller_payment_methods(code, methods)
    db.log_admin_action(admin["id"], "reseller_payment_methods_update", f"سطح {code}: {', '.join(methods)}")
    return {"ok": True, "selected": methods}

# ------------------------------------------------------------ reseller requests --


@app.get("/api/reseller-requests")
def api_reseller_requests(status: Optional[str] = None, admin=Depends(require_permission("resellers"))):
    rows = db.list_reseller_requests(status)
    out = []
    for r in rows:
        r = dict(r)
        user = row_to_dict(db.get_user(r["user_id"]))
        r["username"] = user["username"] if user else None
        r["first_name"] = user["first_name"] if user else None
        tier = db.get_reseller_tier(r.get("tier_code")) if r.get("tier_code") else None
        r["tier_title"] = f"{tier['icon']} {tier['title']}" if tier else r.get("tier_code")
        out.append(r)
    return out


@app.get("/api/reseller-requests/{request_id}/receipt")
async def api_reseller_request_receipt(request_id: int, admin=Depends(require_permission("resellers"))):
    req = (await asyncio.to_thread(db.get_reseller_request, request_id))
    if not req or not req["receipt_file_id"]:
        raise HTTPException(404, tr("رسیدی برای این درخواست ثبت نشده است."))
    result = await fetch_telegram_file(_bot_token(), req["receipt_file_id"])
    if not result:
        raise HTTPException(502, tr("دریافت رسید از تلگرام ناموفق بود."))
    content, content_type = result
    return Response(content=content, media_type=content_type)


@app.get("/api/reseller-requests/{request_id}/receipt-base64")
async def api_reseller_request_receipt_base64(request_id: int, admin=Depends(require_permission("resellers"))):
    """نسخه‌ی JSON/base64 رسید، مخصوص اپ موبایل (مشابه /api/orders/{id}/receipt-base64)."""
    req = (await asyncio.to_thread(db.get_reseller_request, request_id))
    if not req or not req["receipt_file_id"]:
        raise HTTPException(404, tr("رسیدی برای این درخواست ثبت نشده است."))
    result = await fetch_telegram_file(_bot_token(), req["receipt_file_id"])
    if not result:
        raise HTTPException(502, tr("دریافت رسید از تلگرام ناموفق بود."))
    content, content_type = result
    return {"content_type": content_type, "data_base64": base64.b64encode(content).decode("ascii")}


class ResellerRequestQuoteBody(BaseModel):
    price_toman: int
    panel_server_id: Optional[int] = None
    commission_percent: Optional[int] = None
    discount_percent: Optional[int] = None
    payment_methods: Optional[List[str]] = None


@app.post("/api/reseller-requests/{request_id}/quote")
async def api_quote_reseller_request(request_id: int, body: ResellerRequestQuoteBody, admin=Depends(require_permission("resellers"))):
    req = (await asyncio.to_thread(db.get_reseller_request, request_id))
    if not req or req["status"] != "pending_review":
        raise HTTPException(400, tr("این درخواست دیگر معتبر نیست."))
    if body.price_toman <= 0:
        raise HTTPException(400, tr("هزینه باید عددی مثبت باشد."))
    tier = (await asyncio.to_thread(db.get_reseller_tier, req["tier_code"])) if req["tier_code"] else None
    if tier and tier["cap_commission"]:
        low = int(tier["commission_min"] or 1)
        high = int(tier["commission_max"] or 100)
        if body.commission_percent is None:
            raise HTTPException(400, tr("درصد کمیسیون را مشخص کنید."))
        if not (low <= body.commission_percent <= high):
            raise HTTPException(400, tr(f"درصد کمیسیون باید بین {low} تا {high} باشد."))
    if tier and tier["personal_discount"]:
        if body.discount_percent is None:
            raise HTTPException(400, tr("درصد تخفیف را مشخص کنید."))
        if not (1 <= body.discount_percent <= 100):
            raise HTTPException(400, tr("درصد تخفیف باید بین ۱ تا ۱۰۰ باشد."))
    payment_methods = None
    if body.payment_methods is not None:
        valid = {x["key"] for x in (await asyncio.to_thread(db.get_payment_methods_catalog)) if x["key"] != "wallet"}
        payment_methods = [m for m in body.payment_methods if m in valid]
        if not payment_methods:
            raise HTTPException(400, tr("حداقل یک روش پرداخت انتخاب کنید."))
    try:
        await asyncio.to_thread(db.quote_reseller_request, request_id, body.price_toman, body.panel_server_id, admin["id"], body.commission_percent, body.discount_percent, payment_methods)
    except ValueError as e:
        raise HTTPException(400, str(e))
    (await asyncio.to_thread(db.log_admin_action, 
        admin["id"], "reseller_request_quote",
        f"درخواست #{request_id} | کاربر {req['user_id']} | هزینه: {body.price_toman:,} (پنل وب - {admin['username']})",
    ))
    tier_title = f"{tier['icon']} {tier['title']}" if tier else "نمایندگی"
    commission_note = f"\n📈 کمیسیون: {body.commission_percent}٪" if body.commission_percent is not None else ""
    discount_note = f"\n🏷 تخفیف نماینده: {body.discount_percent}٪" if body.discount_percent is not None else ""
    await tg_send(
        _bot_token(), req["user_id"],
        f"🏪 درخواست نمایندگی #{request_id} شما تایید شد!\n\n"
        f"🏅 سطح: {tier_title}\n"
        f"💰 هزینه‌ی نمایندگی: {body.price_toman:,} تومان{commission_note}{discount_note}\n\n"
        "روش پرداخت را انتخاب کنید:",
        reply_markup={"inline_keyboard": [[{"text": "💳 انتخاب روش پرداخت", "callback_data": f"resreq_pay:{request_id}"}]]},
    )
    return {"ok": True}


@app.post("/api/reseller-requests/{request_id}/approve-payment")
async def api_approve_reseller_request_payment(request_id: int, request: Request, admin=Depends(require_permission("resellers"))):
    req = (await asyncio.to_thread(db.get_reseller_request, request_id))
    if not req or req["status"] != "awaiting_payment_review":
        raise HTTPException(400, tr("این درخواست دیگر معتبر نیست."))
    # رفع باگ ریس‌کاندیشن: approve_reseller_request_payment حالا اتمیک است؛ اگر
    # هم‌زمان از یک سطح دیگر (بات/مینی‌اپ) همین درخواست تایید شده باشد، False
    # برمی‌گردد و اینجا متوقف می‌شویم تا اعتبار/بات نماینده دوبار ساخته نشود.
    if not (await asyncio.to_thread(db.approve_reseller_request_payment, request_id, admin["id"])):
        raise HTTPException(400, tr("این درخواست همین الان از جای دیگری تایید شد."))
    (await asyncio.to_thread(db.log_admin_action, 
        admin["id"], "reseller_request_payment_approve",
        f"درخواست #{request_id} | کاربر {req['user_id']} | هزینه: {(req['price_toman'] or 0):,} (پنل وب - {admin['username']})",
    ))

    req = (await asyncio.to_thread(db.get_reseller_request, request_id))
    if req and req["status"] == "completed":
        tier = await asyncio.to_thread(db.get_reseller_tier, req["tier_code"]) if req["tier_code"] else None
        label = f"{tier['icon']} {tier['title']}" if tier else "نمایندگی"
        await tg_send(_bot_token(), req["user_id"], f"✅ پرداخت هزینه {label} تایید شد و نمایندگی شما فعال شد.")
        return {"ok": True}
    bot_choice = req["bot_choice"] if "bot_choice" in req.keys() else "dedicated"
    if bot_choice == "dedicated":
        _set_main_bot_fsm_state(req["user_id"], "ResellerRequestFlow:waiting_bot_token", {"resreq_request_id": request_id})
        await notify_user(
            req["user_id"],
            "✅ پرداخت شما تایید شد!\n\nحالا توکن بات نماینده‌ی خودتان را ارسال کنید (همانی که از @BotFather گرفته‌اید):",
        )
    else:
        # «لینک اختصاصی داخل بات اصلی» یا «بدون بات»: نیازی به توکن/آیدی مالک نیست،
        # نمایندگی همین‌جا تکمیل می‌شود (معادل _finalize_no_bot_reseller_request
        # در handlers_admin.py، ولی با HTTP خام چون این پروسه aiogram Bot ندارد).
        req = (await asyncio.to_thread(db.get_reseller_request, request_id))
        await _finalize_no_bot_reseller_request_web(req, request)
    return {"ok": True}


async def _finalize_no_bot_reseller_request_web(req, request: Request = None):
    """معادل _finalize_no_bot_reseller_request در handlers_admin.py، برای وقتی که
    تایید پرداخت از پنل وب مستقل انجام می‌شود (نه از تلگرام). هر تغییری در منطق
    تکمیل درخواست باید در هر دو جا اعمال شود."""
    owner_id = req["user_id"]
    bot_token = _bot_token()
    if req["wants_web_panel"] or req["wants_miniapp"]:
        os.makedirs(RESELLER_DBS_DIR, exist_ok=True)
        fake_slug = f"noBot_{req['id']}_{owner_id}"
        fake_token = f"no-bot:{req['id']}:{owner_id}"
        db_path = os.path.join(RESELLER_DBS_DIR, f"{fake_slug}.db")
        # قبلاً اینجا req["request_text"] (متن آزادِ توضیحِ درخواست) به‌جای اسم
        # صاحب بات ذخیره می‌شد؛ get_reseller_owner_display_name اسم/یوزرنیم واقعی را برمی‌گرداند.
        owner_name = (await asyncio.to_thread(db.get_reseller_owner_display_name, owner_id))
        reseller_bot_id = (await asyncio.to_thread(
            db.register_reseller_bot, fake_token, fake_slug, owner_id,
            owner_name, db_path, has_live_bot=0,
        ))
        if req["wants_web_panel"]:
            (await asyncio.to_thread(db.enable_reseller_web_panel, reseller_bot_id))
        (await asyncio.to_thread(db.set_reseller_miniapp_enabled, reseller_bot_id, bool(req["wants_miniapp"])))
        reseller_db = Database(db_path)
        (await asyncio.to_thread(reseller_db.init_db, owner_id=owner_id))
        if req["wants_miniapp"]:
            (await asyncio.to_thread(reseller_db.set_setting, "miniapp_tenant_id", str(reseller_bot_id)))
        (await asyncio.to_thread(reseller_db.set_setting, "custom_config_enabled", "0"))

    (await asyncio.to_thread(db.set_reseller_status, owner_id, True))
    (await asyncio.to_thread(db.set_reseller_supply_model, owner_id, req["supply_model"], req["supply_product_id"]))
    if req["supply_model"] == "fixed_product":
        items = _decode_reseller_supply_items(req.get("request_text") if hasattr(req, "get") else req["request_text"])
        if not items and req["supply_product_id"] and req["supply_qty"]:
            items = [{"product_id": int(req["supply_product_id"]), "quantity": int(req["supply_qty"])}]
        for item in items:
            (await asyncio.to_thread(
                db.set_reseller_product_credit, owner_id, item["product_id"], item["quantity"],
                admin_id=req["reviewed_by"],
                reason=f"تخصیص خودکار پس از تایید درخواست نمایندگی #{req['id']} (پنل وب)",
            ))
    else:
        (await asyncio.to_thread(db.adjust_reseller_credit, 
            owner_id, req["volume_gb"], admin_id=req["reviewed_by"],
            reason=f"تخصیص خودکار پس از تایید درخواست نمایندگی #{req['id']} (پنل وب)",
        ))
    if req["panel_server_id"]:
        (await asyncio.to_thread(db.set_reseller_panel, owner_id, req["panel_server_id"]))
    (await asyncio.to_thread(db.complete_reseller_request, req["id"], owner_id))

    # در مسیر تایید از پنل وب، لینک setup باید در همان پیام نهایی به مالک برسد.
    # ارسال جداگانه‌ی لینک قبلاً ممکن بود بی‌صدا شکست بخورد و مالک فقط «رابط: پنل وب» را ببیند.
    web_panel_note = ""
    if req["wants_web_panel"] and reseller_bot_id:
        try:
            row = await asyncio.to_thread(db.get_reseller_bot, reseller_bot_id)
            if row:
                setup_token = row["web_panel_setup_token"]
                if not setup_token:
                    setup_token = await asyncio.to_thread(
                        db.regenerate_reseller_web_panel_token, reseller_bot_id
                    )
                panel_url = _resolved_admin_panel_url(request) if request is not None else ""
                if setup_token and panel_url:
                    b_value = row["link_slug"] or str(reseller_bot_id)
                    setup_link = f"{panel_url}/setup?b={b_value}&t={setup_token}"
                    login_link = f"{panel_url}/?b={b_value}"
                    web_panel_note = (
                        "\n\n🌐 لینک اولیه فعال‌سازی پنل وب نمایندگی:\n"
                        f"{setup_link}\n\n"
                        "این لینک یک‌بارمصرف است؛ با باز کردن آن یوزرنیم و رمز پنل را خودت تعیین می‌کنی.\n"
                        f"🔗 لینک ورود بعدی: {login_link}"
                    )
                else:
                    web_panel_note = (
                        "\n\n⚠️ پنل وب فعال شد، اما لینک فعال‌سازی ساخته نشد. "
                        "از مدیریت نماینده‌ها گزینه «تولید مجدد لینک راه‌اندازی» را بزنید."
                    )
        except Exception:
            logger.exception("ساخت لینک اولیه پنل وب نماینده #%s ناموفق بود", reseller_bot_id)
            web_panel_note = (
                "\n\n⚠️ پنل وب فعال شد، اما ساخت لینک فعال‌سازی با خطا مواجه شد. "
                "از مدیریت نماینده‌ها لینک راه‌اندازی را مجدداً تولید کنید."
            )

    interface_bits = []
    if req["wants_web_panel"]:
        interface_bits.append("پنل وب")
    if req["wants_miniapp"]:
        interface_bits.append("مینی‌اپ")
    interface_label = " و ".join(interface_bits) if interface_bits else "بدون رابط (فقط اعتبار/موجودی)"
    note = ""
    if req["bot_choice"] == "inline_link":
        req_percent = req["commission_percent"] if "commission_percent" in req.keys() else None
        (await asyncio.to_thread(db.enable_inline_reseller, owner_id, int(req_percent) if req_percent else None))
        me = await tg_get_me(bot_token)
        username = (me or {}).get("username")
        if username:
            ref_link = f"https://t.me/{username}?start=resref_{owner_id}"
            percent = (await asyncio.to_thread(db.get_inline_reseller_stats, owner_id))["percent"]
            note = (
                f"\n\n🔗 لینک اختصاصی فروش شما داخل همین بات:\n{ref_link}\n\n"
                f"هر مشتری که با این لینک وارد شود و از شما خرید کند، {percent}٪ از مبلغ هر خرید "
                f"به‌صورت اعتبار کیف پول به شما تعلق می‌گیرد. برای دیدن آمار، دستور /reseller_link را بفرستید."
            )
    await notify_user(owner_id, f"✅ نمایندگی شما تکمیل شد.\n🧩 رابط: {interface_label}{note}{web_panel_note}")
    try:
        for a in (await asyncio.to_thread(db.list_admins_with_roles)):
            if a["role"] in ("owner", "admin"):
                await notify_user(a["telegram_id"], f"✅ نمایندگی #{req['id']} (بدون بات مستقل) تکمیل شد.\n👤 مالک: {owner_id}")
    except Exception:
        pass


@app.get("/api/reseller-fixed-products")
def api_reseller_fixed_products(tier: Optional[str] = None, admin=Depends(require_permission("resellers"))):
    """محصولات مجاز برای مدل تامین «محصول آماده»، همان لیستی که در فرم درخواست
    نمایندگی کاربر هم استفاده می‌شود."""
    return [{"id": p["id"], "name": p["name"]} for p in db.get_reseller_fixed_products(tier)]


def _decode_reseller_supply_items(request_text):
    """Read optional multi-product allocation metadata embedded by the admin make-reseller flow.
    Older requests have no marker and continue using supply_product_id/supply_qty.
    """
    import json as _json
    text = request_text or ""
    marker = "[[RESSELLER_SUPPLY_ITEMS:"
    if marker not in text:
        return []
    try:
        start = text.index(marker) + len(marker)
        end = text.index("]]", start)
        raw = text[start:end]
        items = _json.loads(raw)
        if not isinstance(items, list):
            return []
        out = []
        for item in items:
            if not isinstance(item, dict):
                continue
            pid = int(item.get("product_id") or 0)
            qty = int(item.get("quantity") or 0)
            if pid > 0 and qty > 0:
                out.append({"product_id": pid, "quantity": qty})
        return out
    except Exception:
        return []


class MakeResellerBody(BaseModel):
    tier_code: str
    percent: Optional[int] = None
    discount_percent: Optional[int] = None
    volume_gb: int = 0
    bot_choice: str = "none"
    wants_web_panel: bool = False
    wants_miniapp: bool = False
    supply_model: str = "volume_credit"
    supply_product_id: Optional[int] = None
    supply_qty: Optional[int] = None
    supply_products: Optional[list] = None
    supply_items: Optional[list[dict]] = None
    panel_server_id: Optional[int] = None
    note: Optional[str] = None


async def _provision_reseller_tier(tg_id: int, tier, body: "MakeResellerBody", request: Request, admin, *, is_change: bool = False):
    """منطق مشترک اعمال یک سطح نمایندگی روی کاربر - هم برای «نماینده کردن»ِ
    کاربر تازه و هم برای «تغییر سطح» یک نماینده‌ی موجود (که پیش از فراخوانیِ
    این تابع باید وضعیت نمایندگیِ قبلی‌اش پاک‌سازی شده باشد) استفاده می‌شود تا
    هر دو مسیر دقیقاً یک رفتار داشته باشند."""
    tier_label = f"{tier['icon']} {tier['title']}"
    if tier["model"] == "commission":
        percent = body.percent or 0
        low = tier["commission_min"] or 1
        high = tier["commission_max"] or 100
        if not (low <= percent <= high):
            raise HTTPException(400, tr(f"درصد کمیسیون باید بین {low} تا {high} باشد."))
        (await asyncio.to_thread(db.enable_inline_reseller, tg_id, percent))
        discount = None
        if tier["personal_discount"]:
            discount = int(body.discount_percent or 0)
            if not 1 <= discount <= 100:
                raise HTTPException(400, tr("درصد تخفیف باید بین ۱ تا ۱۰۰ باشد."))
        (await asyncio.to_thread(db.set_user_reseller_tier, tg_id, tier["code"], discount))
        (await asyncio.to_thread(db.log_admin_action,
            admin["id"], "reseller_change_tier" if is_change else "reseller_make_direct",
            f"کاربر {tg_id} {'به سطح جدید' if is_change else 'مستقیم در سطح'} {tier['code']} نماینده شد ({percent}٪) (پنل وب - {admin['username']})",
            "user", tg_id,
        ))
        await notify_user(
            tg_id,
            (f"✅ سطح نمایندگی شما توسط مدیریت به {tier_label} تغییر کرد!\n\n" if is_change
             else f"✅ شما توسط مدیریت به‌عنوان نماینده‌ی سطح {tier_label} انتخاب شدید!\n\n")
            + f"روی هر خرید مشتریانی که با لینک اختصاصی‌تان وارد شوند، {percent}٪ کارمزد به کیف پول شما اضافه می‌شود.\n"
            "برای دیدن لینک و آمار، دستور /reseller_link را در بات بفرستید.",
        )
        return {"ok": True}
    if tier["model"] == "discount":
        discount_percent = body.discount_percent
        if tier["personal_discount"]:
            if discount_percent is None:
                raise HTTPException(400, tr("درصد تخفیف را مشخص کنید."))
            if not 1 <= int(discount_percent) <= 100:
                raise HTTPException(400, tr("درصد تخفیف نقره‌ای باید بین ۱ تا ۱۰۰ باشد."))
        elif discount_percent is not None:
            raise HTTPException(400, tr("درصد تخفیف فقط برای سطح نقره‌ای قابل تنظیم است."))
        (await asyncio.to_thread(db.set_user_reseller_tier, tg_id, tier["code"], discount_percent))
        (await asyncio.to_thread(db.log_admin_action,
            admin["id"], "reseller_change_tier" if is_change else "reseller_make_direct",
            f"کاربر {tg_id} {'به سطح جدید' if is_change else 'مستقیم در سطح'} {tier['code']} نماینده شد | تخفیف: {discount_percent}% (پنل وب - {admin['username']})",
            "user", tg_id,
        ))
        await notify_user(
            tg_id,
            (f"✅ سطح نمایندگی شما توسط مدیریت به {tier_label} تغییر کرد.\n" if is_change else f"✅ شما توسط مدیریت در سطح {tier_label} قرار گرفتید.\n")
            + f"🏷 تخفیف اختصاصی نمایندگی: {discount_percent or tier['permanent_discount_percent'] or 0}٪\nتخفیف خرید عمده نیز در صورت رسیدن به پلکان مربوطه اعمال می‌شود.",
        )
        return {"ok": True}
    if tier["model"] not in Database.RESELLER_SUPPLY_MODELS:
        raise HTTPException(400, tr("مدل این سطح پشتیبانی نمی‌شود."))

    if tier["personal_discount"] and not 1 <= int(body.discount_percent or 0) <= 100:
        raise HTTPException(400, tr("درصد تخفیف باید بین ۱ تا ۱۰۰ باشد."))
    if tier["cap_commission"]:
        low, high = tier["commission_min"] or 1, tier["commission_max"] or 100
        if not low <= int(body.percent or 0) <= high:
            raise HTTPException(400, tr(f"درصد کمیسیون باید بین {low} تا {high} باشد."))
    body.supply_model = tier["model"]
    body.bot_choice = "dedicated" if tier["has_dedicated_bot"] else "none"
    body.wants_web_panel = bool(tier["has_web_panel"])
    body.wants_miniapp = bool(tier["has_miniapp"])

    fixed_items = []
    if body.supply_model == "fixed_product":
        # چند محصول مجاز است؛ برای سازگاری با درخواست‌های قدیمی، فیلد تکی هم پذیرفته می‌شود.
        if body.supply_items:
            for raw in body.supply_items:
                try:
                    pid = int(raw.get("product_id") or 0)
                    qty = int(raw.get("quantity") or 0)
                except Exception:
                    continue
                if pid > 0 and qty > 0:
                    fixed_items.append({"product_id": pid, "quantity": qty})
            # یک محصول تکراری را تجمیع کن.
            merged = {}
            for item in fixed_items:
                merged[item["product_id"]] = merged.get(item["product_id"], 0) + item["quantity"]
            fixed_items = [{"product_id": pid, "quantity": qty} for pid, qty in merged.items()]
        elif body.supply_product_id and body.supply_qty and body.supply_qty > 0:
            fixed_items = [{"product_id": int(body.supply_product_id), "quantity": int(body.supply_qty)}]
        if not fixed_items:
            raise HTTPException(400, tr("حداقل یک محصول و تعداد آن را انتخاب کنید."))
        allowed_ids = {p["id"] for p in db.get_reseller_fixed_products(tier["code"])}
        if any(item["product_id"] not in allowed_ids for item in fixed_items):
            raise HTTPException(400, tr("این محصول برای این سطح مجاز نیست."))
        for item in fixed_items:
            product = db.get_product(item["product_id"])
            if not product or not product["is_active"] or not product["is_auto_provision"]:
                raise HTTPException(400, tr(f"محصول #{item['product_id']} فعال یا خودکار-ساز نیست."))
        # ستون‌های فعلی درخواست فقط یک محصول را نگه می‌دارند؛ اولین محصول primary است
        # و لیست کامل در marker متنی برای ادامه‌ی flow ذخیره می‌شود.
        body.supply_product_id = fixed_items[0]["product_id"]
        body.supply_qty = fixed_items[0]["quantity"]
        volume_gb = 0
    else:
        if body.volume_gb <= 0:
            raise HTTPException(400, tr("حجم اعتبار اولیه باید عددی مثبت باشد."))
        volume_gb = body.volume_gb

    if body.panel_server_id is not None:
        panel = db.get_panel_server(body.panel_server_id)
        if not panel or not panel["is_active"] or not panel["used_for_reseller"]:
            raise HTTPException(400, tr("پنل انتخاب‌شده فعال نیست یا برای نمایندگی مجاز نشده است."))

    request_text = (body.note or "").strip() or "ثبت مستقیم توسط ادمین از پنل وب"
    if fixed_items:
        # متادیتای داخلی برای اینکه اگر بات مستقل بعداً توکن را فرستاد، تمام اقلام هم تخصیص یابند.
        import json as _json
        request_text = f"{request_text} [[RESSELLER_SUPPLY_ITEMS:{_json.dumps(fixed_items, separators=(',', ':'))}]]"
    request_id = (await asyncio.to_thread(
        db.create_reseller_request, tg_id, volume_gb, request_text, 0,
        body.supply_model, body.supply_product_id, body.supply_qty, body.bot_choice,
        int(body.wants_web_panel), int(body.wants_miniapp), tier["code"],
    ))
    if tier["cap_commission"]:
        (await asyncio.to_thread(db.set_reseller_request_commission, request_id, int(body.percent)))
    if tier["personal_discount"]:
        (await asyncio.to_thread(db.set_reseller_request_discount, request_id, int(body.discount_percent)))
    (await asyncio.to_thread(db.log_admin_action,
        admin["id"], "reseller_change_tier" if is_change else "reseller_make_direct",
        f"کاربر {tg_id} {'به سطح جدید نماینده شد' if is_change else 'مستقیم نماینده شد'} (درخواست #{request_id}) (پنل وب - {admin['username']})",
        "user", tg_id,
    ))

    if body.bot_choice == "dedicated":
        (await asyncio.to_thread(
            db.set_reseller_request_status, request_id, "awaiting_bot_info",
            reviewed_by=admin["id"], panel_server_id=body.panel_server_id,
        ))
        _set_main_bot_fsm_state(tg_id, "ResellerRequestFlow:waiting_bot_token", {"resreq_request_id": request_id})
        await notify_user(
            tg_id,
            (f"✅ سطح نمایندگی شما توسط مدیریت به {tier_label} تغییر کرد!\n\n" if is_change
             else f"✅ شما توسط مدیریت به‌عنوان نماینده‌ی سطح {tier_label} انتخاب شدید!\n\n")
            + "برای تکمیل، توکن بات نماینده‌ی خودتان را ارسال کنید (همانی که از @BotFather گرفته‌اید):",
        )
    else:
        (await asyncio.to_thread(
            db.set_reseller_request_status, request_id, "awaiting_payment_review",
            reviewed_by=admin["id"], panel_server_id=body.panel_server_id,
        ))
        req = (await asyncio.to_thread(db.get_reseller_request, request_id))
        await _finalize_no_bot_reseller_request_web(req, request)

    return {"ok": True, "request_id": request_id}


@app.post("/api/users/{tg_id}/make-reseller")
async def api_make_user_reseller(tg_id: int, body: MakeResellerBody, request: Request, admin=Depends(require_permission("resellers"))):
    """نماینده‌کردن مستقیم یک کاربر از پنل ادمین، با همان گزینه‌های چندسطحیِ فرم
    درخواست نمایندگی کاربر (بند ۶ اسپک) - بدون نیاز به این‌که خودِ کاربر
    درخواست بدهد. برای هر گزینه یک reseller_request با reviewed_by این ادمین ثبت
    می‌شود تا هم در تاریخچه‌ی «درخواست‌های نمایندگی» دیده شود و هم منطق تکمیل
    (اعتبار/موجودی، پنل وب، مینی‌اپ، لینک اینلاین) دقیقاً همان مسیر تاییدشده‌ی
    فعلی را طی کند - نه یک کپیِ جدا که ممکن است رفتارش با گذر زمان از مسیر اصلی
    جدا بیفتد."""
    tier = (await asyncio.to_thread(db.get_reseller_tier, body.tier_code))
    if not tier or not tier["is_enabled"]:
        raise HTTPException(400, tr("سطح نمایندگی نامعتبر یا غیرفعال است."))
    user = (await asyncio.to_thread(db.get_user, tg_id))
    if not user:
        raise HTTPException(404, tr("کاربر یافت نشد."))
    if (
        (await asyncio.to_thread(db.is_reseller, tg_id))
        or (await asyncio.to_thread(db.is_inline_reseller, tg_id))
        or (await asyncio.to_thread(db.get_agent_tier, tg_id))
    ):
        raise HTTPException(400, tr("این کاربر همین الان هم نماینده است."))
    if (await asyncio.to_thread(db.get_open_reseller_request, tg_id)):
        raise HTTPException(400, tr("این کاربر یک درخواست نمایندگی باز دارد؛ ابتدا از تب «درخواست‌های نمایندگی» آن را ببندید."))
    return await _provision_reseller_tier(tg_id, tier, body, request, admin, is_change=False)


@app.post("/api/users/{tg_id}/change-reseller-tier")
async def api_change_user_reseller_tier(tg_id: int, body: MakeResellerBody, request: Request, admin=Depends(require_permission("resellers"))):
    """تغییر سطح نمایندگیِ یک نماینده‌ی موجود (مثلاً برنزی -> طلایی)، بدون این‌که
    ادمین مجبور باشد اول کاملاً حذفش کند و بعد از نو بسازد: وضعیت نمایندگیِ
    قبلی (بات اختصاصی، اعتبار/موجودی، کمیسیون، سطح تخفیف) کامل با همان موتور
    مرکزیِ حذف نمایندگی (wipe_agent_state) پاک می‌شود و سپس سطح جدید درست مثل
    «نماینده کردن» از ابتدا برایش تنظیم می‌شود. کیف پول و سابقه‌ی مالی کاربر
    دست‌نخورده باقی می‌مانند."""
    tier = (await asyncio.to_thread(db.get_reseller_tier, body.tier_code))
    if not tier or not tier["is_enabled"]:
        raise HTTPException(400, tr("سطح نمایندگی نامعتبر یا غیرفعال است."))
    user = (await asyncio.to_thread(db.get_user, tg_id))
    if not user:
        raise HTTPException(404, tr("کاربر یافت نشد."))
    current_tier = await asyncio.to_thread(db.get_agent_tier, tg_id)
    if not current_tier:
        raise HTTPException(400, tr("این کاربر در حال حاضر نماینده‌ی هیچ سطحی نیست؛ از گزینه‌ی «نماینده کردن» استفاده کنید."))
    if current_tier == tier["code"]:
        raise HTTPException(400, tr("این کاربر همین الان هم در همین سطح است."))
    if (await asyncio.to_thread(db.get_open_reseller_request, tg_id)):
        raise HTTPException(400, tr("این کاربر یک درخواست نمایندگی باز دارد؛ ابتدا از تب «درخواست‌های نمایندگی» آن را ببندید."))
    await asyncio.to_thread(db.wipe_agent_state, tg_id)
    return await _provision_reseller_tier(tg_id, tier, body, request, admin, is_change=True)


class ResellerRequestRejectBody(BaseModel):
    reason: str
    kind: str = "rejected"


@app.post("/api/reseller-requests/{request_id}/reject")
async def api_reject_reseller_request(request_id: int, body: ResellerRequestRejectBody, admin=Depends(require_permission("resellers"))):
    if body.kind not in ("rejected", "payment_rejected"):
        raise HTTPException(400, tr("نوع رد نامعتبر است."))
    req = (await asyncio.to_thread(db.get_reseller_request, request_id))
    if not req or not (await asyncio.to_thread(db.is_reseller_request_open, req["status"])):
        raise HTTPException(400, tr("این درخواست دیگر باز نیست."))
    reason = (body.reason or "").strip()
    if not reason:
        raise HTTPException(400, tr("دلیل رد الزامی است."))
    (await asyncio.to_thread(db.reject_reseller_request, request_id, body.kind, admin["id"], reason))
    (await asyncio.to_thread(db.log_admin_action, 
        admin["id"], "reseller_request_reject",
        f"درخواست #{request_id} | کاربر {req['user_id']} | وضعیت: {body.kind} | دلیل: {reason} (پنل وب - {admin['username']})",
    ))
    label = "درخواست نمایندگی" if body.kind == "rejected" else "پرداخت درخواست نمایندگی"
    await notify_user(req["user_id"], f"❌ متاسفانه {label} شما (#{request_id}) رد شد.\n\nدلیل: {reason}")
    return {"ok": True}


@app.post("/api/reseller-requests/{request_id}/cancel")
async def api_cancel_reseller_request(request_id: int, admin=Depends(require_permission("resellers"))):
    req = (await asyncio.to_thread(db.get_reseller_request, request_id))
    if not req or not (await asyncio.to_thread(db.is_reseller_request_open, req["status"])):
        raise HTTPException(400, tr("این درخواست دیگر باز نیست."))
    (await asyncio.to_thread(db.admin_cancel_reseller_request, request_id, admin["id"]))
    if req["status"] == "awaiting_bot_info":
        _set_main_bot_fsm_state(req["user_id"], None, {})
    (await asyncio.to_thread(db.log_admin_action, 
        admin["id"], "reseller_request_admin_cancel", f"درخواست #{request_id} | کاربر {req['user_id']} (پنل وب - {admin['username']})",
    ))
    await notify_user(req["user_id"], f"⚪️ درخواست نمایندگی شما (#{request_id}) توسط مدیریت کنسل شد.")
    return {"ok": True}


# ---------------------------------------------------------------- panels --


class DoctorDNSAutoSetupBody(BaseModel):
    name: str
    host: str
    ssh_port: int = 22
    username: str = "root"
    password: Optional[str] = None
    private_key: Optional[str] = None
    panel_category_id: Optional[int] = None


class PanelServerBody(BaseModel):
    name: str
    panel_type: str
    api_url: str
    api_username: str = ""
    api_password: str
    default_group: Optional[str] = None
    template_username: Optional[str] = None  # لازم برای PasarGuard/Marzban/Marzneshin
    panel_category_id: Optional[int] = None


class PanelServerReorderBody(BaseModel):
    server_ids: List[int]


class PanelServerUpdateBody(BaseModel):
    name: Optional[str] = None
    api_url: Optional[str] = None
    api_username: Optional[str] = None
    api_password: Optional[str] = None
    xui_inbound_ids: Optional[List[int]] = None
    xui_sub_base_url: Optional[str] = None
    wui_send_zip: Optional[bool] = None


PANEL_ONHOLD_TYPES = {"marzban", "pasarguard", "rebecca", "marzneshin", "3xui", "threexui"}
PANEL_STATS_TYPES = {"3xui", "pasarguard"}
PANEL_BACKUP_TYPES = {"3xui"}
PANEL_USAGE_FIELDS = {
    "custom": "used_for_custom_config",
    "test": "used_for_test_config",
    "reseller": "used_for_reseller",
}


def _mask_proxy(value: str) -> str:
    return re.sub(r"://[^/@]*@", "://***@", value or "")


def _dsub_module():
    import dedicated_sub
    return dedicated_sub


def _row_get(row, key, default=None):
    try:
        return row[key] if key in row.keys() else default
    except (AttributeError, IndexError, KeyError, TypeError):
        return default


class PanelServerAdvancedBody(BaseModel):
    socks_proxy: Optional[str] = None
    transfer_price: Optional[int] = None
    allow_transfer_target: Optional[bool] = None
    allow_buy: Optional[bool] = None
    allow_renew: Optional[bool] = None
    allow_single_config: Optional[bool] = None
    wui_send_zip: Optional[bool] = None
    used_for_reseller: Optional[bool] = None
    start_on_first_use: Optional[bool] = None
    dsub_enabled: Optional[bool] = None
    max_services: Optional[int] = None
    clear_max_services: bool = False


class PanelNamingBody(BaseModel):
    mode: str
    prefix: Optional[str] = None
    suffix: Optional[str] = None


class PanelMigrationBody(BaseModel):
    dest_id: int
    notify_users: bool = True
    retarget_sales: bool = True
    disable_old: bool = False
    delete_old: bool = False
    allow_estimate: bool = True


class PanelServerTemplateBody(BaseModel):
    template_username: str


class PanelServerXuiConfigBody(BaseModel):
    inbound_ids: Optional[List[int]] = None
    sub_base_url: str


def _panel_server_public(s, health=None) -> dict:
    h = (health or {}).get(s["id"])
    is_sub_base_type = s["panel_type"] in SUB_BASE_URL_PANEL_TYPES
    xui_inbound_ids = parse_xui_inbound_ids(s) if s["panel_type"] in INBOUND_SELECT_PANEL_TYPES else []
    # اینباند/گروه دیگر در اتصال انتخاب نمی‌شود (در ساخت محصول انتخاب می‌شود)
    if is_sub_base_type:
        configured = bool(s["xui_sub_base_url"])
    elif s["panel_type"] in NO_SETUP_PANEL_TYPES:
        configured = True
    elif connect_needs_template(s["panel_type"]):
        configured = bool(s["group_ids"])
    else:
        configured = True
    return {
        "id": s["id"], "name": s["name"], "panel_type": s["panel_type"],
        "panel_category_id": s["panel_category_id"] if "panel_category_id" in s.keys() else None,
        "type_label": PANEL_TYPE_LABELS.get(s["panel_type"], s["panel_type"]),
        "api_url": s["api_url"], "template_username": s["template_username"],
        "has_template": bool(s["group_ids"] and s["proxy_settings"]),
        "xui_inbound_ids": xui_inbound_ids, "xui_sub_base_url": s["xui_sub_base_url"],
        "is_configured": configured,
        "used_for_custom_config": bool(s["used_for_custom_config"]),
        "used_for_test_config": bool(s["used_for_test_config"]),
        "default_group": s["default_group"], "is_active": bool(s["is_active"]),
        "health_status": h["status"] if h else None,
        "health_last_check": h["last_check"] if h else None,
        "health_last_change": h["last_change"] if h else None,
        "health_error": (h["last_error"] or None) if h else None,
        "sort_order": int(s["sort_order"] or 0),
        "used_for_reseller": bool(_row_get(s, "used_for_reseller", 0)),
        "socks_proxy": _mask_proxy(_row_get(s, "socks_proxy", "") or ""),
        "start_on_first_use": bool(_row_get(s, "start_on_first_use", 0)),
        "onhold_supported": s["panel_type"] in PANEL_ONHOLD_TYPES,
        "max_services": _row_get(s, "max_services", None),
        "allow_transfer_target": bool(_row_get(s, "allow_transfer_target", 0)),
        "allow_buy": _row_get(s, "allow_buy", 1) is None or bool(_row_get(s, "allow_buy", 1)),
        "allow_renew": _row_get(s, "allow_renew", 1) is None or bool(_row_get(s, "allow_renew", 1)),
        "allow_single_config": _row_get(s, "allow_single_config", 1) is None or bool(_row_get(s, "allow_single_config", 1)),
        "wui_send_zip": bool(int(_row_get(s, "wui_send_zip", 0) or 0)),
        "is_wui": s["panel_type"] == "wui",
        "dsub_enabled": bool(_row_get(s, "dsub_profile_id", None)) or _row_get(s, "dsub_enabled", 1) is None or int(_row_get(s, "dsub_enabled", 1)) != 0,
        "dsub_required": s["panel_type"] in _dsub_module().PANEL_DSUB_REQUIRED_TYPES,
        "transfer_price": int(_row_get(s, "transfer_price", 0) or 0),
        "naming_mode": account_naming.server_mode(s),
        "naming_prefix": account_naming.server_affix(s, "prefix"),
        "naming_suffix": account_naming.server_affix(s, "suffix"),
        "has_stats": s["panel_type"] in PANEL_STATS_TYPES,
        "has_backup": s["panel_type"] in PANEL_BACKUP_TYPES,
    }


# ------------------------------------------------------------ SSH / shared quota
@app.get("/api/ssh/overview")
def api_ssh_overview(admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    import ssh_service
    return ssh_service.overview(db)


@app.post("/api/ssh/nodes/auto-install")
async def api_ssh_auto_install(body: SSHNodeAutoInstallBody, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    """نصب خودکار نود: فقط IP و رمز root (یا کلید) لازم است."""
    name, host = body.name.strip(), body.host.strip()
    if not name or not re.fullmatch(r"[A-Za-z0-9.\-:]{3,255}", host):
        raise HTTPException(400, "نام و آدرس (IP یا دامنه) نود معتبر نیست.")
    if not 1 <= int(body.ssh_port) <= 65535:
        raise HTTPException(400, "پورت SSH نامعتبر است.")
    if not (body.password or body.private_key):
        raise HTTPException(400, "رمز root یا کلید خصوصی را وارد کنید.")
    import ssh_auto_install
    import ssh_service
    try:
        protocols = ssh_service.normalize_protocols(body.protocols)
        ovpn_port, ovpn_proto = ssh_service._validate_ovpn(body.ovpn_port, body.ovpn_proto) if "openvpn" in protocols else (1194, "udp")
        wg_port = ssh_service._validate_wg(body.wg_port) if "wireguard" in protocols else 51820
        job_id = ssh_auto_install.start_install(db, name=name, host=host, ssh_port=body.ssh_port,
            username=(body.username or "root").strip(), password=body.password, private_key=body.private_key,
            protocols=protocols, ovpn_port=ovpn_port, ovpn_proto=ovpn_proto, wg_port=wg_port)
    except (ssh_service.SSHServiceError, ssh_auto_install.InstallError) as exc:
        raise HTTPException(getattr(exc, "status", 400), str(exc))
    db.log_admin_action(admin["id"], "ssh_node_auto_install", f"SSH node auto-install started: {name} ({host}) [{','.join(protocols)}]", "ssh")
    return {"ok": True, "job_id": job_id}


@app.post("/api/stealth/nodes/auto-install")
async def api_stealth_auto_install(body: StealthNodeAutoInstallBody, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    """نصب خودکار نود Stealth VLESS: IP + رمز root + دامنه."""
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "نام نود الزامی است.")
    if not (body.password or body.private_key):
        raise HTTPException(400, "رمز root یا کلید خصوصی را وارد کنید.")
    import stealth_auto_install
    try:
        job_id = stealth_auto_install.start_install(
            db, name=name, host=body.host.strip(), ssh_port=body.ssh_port, password=body.password,
            private_key=body.private_key, domain=body.domain.strip().lower(), decoy=body.decoy,
            proxy_url=(body.proxy_url or "").strip() or None, cert=body.cert, email=body.email.strip(),
            transports=body.transports, port=body.port, title=body.title.strip(), site_name=body.site_name.strip())
    except stealth_auto_install.InstallError as exc:
        raise HTTPException(400, str(exc))
    db.log_admin_action(admin["id"], "stealth_node_auto_install", f"Stealth node auto-install started: {name} ({body.host.strip()}) [{body.domain.strip()}]", "panel")
    return {"ok": True, "job_id": job_id}


@app.get("/api/stealth/nodes/install-jobs/{job_id}")
def api_stealth_install_job(job_id: str, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    import stealth_auto_install
    job = stealth_auto_install.get_job(job_id)
    if not job:
        raise HTTPException(404, "کار نصب پیدا نشد.")
    return job


@app.get("/api/panel-servers/{server_id}/stealth-settings")
async def api_get_stealth_settings(server_id: int, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    server = db.get_panel_server(server_id)
    if not server or server["panel_type"] != "stealth":
        raise HTTPException(404, "نود VLESS پیدا نشد.")
    try:
        settings = await get_provider(server).get_settings()
        return settings
    except PanelError as exc:
        raise HTTPException(502, str(exc))


@app.put("/api/panel-servers/{server_id}/stealth-settings")
async def api_update_stealth_settings(server_id: int, body: StealthNodeSettingsBody, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    server = db.get_panel_server(server_id)
    if not server or server["panel_type"] != "stealth":
        raise HTTPException(404, "نود VLESS پیدا نشد.")
    payload = {k: v for k, v in body.dict(exclude_unset=True).items() if v is not None}
    try:
        settings = await get_provider(server).update_settings(payload)
    except PanelError as exc:
        raise HTTPException(400, str(exc))
    db.log_admin_action(admin["id"], "stealth_node_settings", f"VLESS node #{server_id} settings updated", "panel", server_id)
    return {"ok": True, "settings": settings}


@app.post("/api/ssh/nodes/{node_id}/add-protocols")
async def api_ssh_node_add_protocols(node_id: int, body: SSHNodeAddProtocolsBody, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    """نصب پروتکل‌های جدید (مثلاً OpenVPN یا WireGuard) روی نود موجود؛ رمز root فقط برای همین نصب استفاده می‌شود."""
    import ssh_service
    try:
        job_id = ssh_service.start_node_upgrade(db, node_id=node_id, username=body.username, password=body.password, protocols=body.protocols,
                                                ovpn_port=body.ovpn_port, ovpn_proto=body.ovpn_proto, wg_port=body.wg_port,
                                                refresh=body.refresh)
    except ssh_service.SSHServiceError as exc:
        raise HTTPException(exc.status, str(exc))
    db.log_admin_action(admin["id"], "ssh_node_add_protocols", f"SSH node #{node_id}: +{','.join(body.protocols)}", "ssh")
    return {"ok": True, "job_id": job_id}


@app.get("/api/ssh/nodes/{node_id}/diagnose")
async def api_ssh_node_diagnose(node_id: int, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    """عیب‌یابی لایه‌به‌لایه‌ی نود SSH: sshd، UDPGW، فایروال، ICMP، DNS، خروجی اینترنت و دسترسی پورت از بیرون."""
    import ssh_service
    try:
        return await ssh_service.diagnose_node(db, node_id)
    except ssh_service.SSHServiceError as exc:
        raise HTTPException(exc.status, str(exc))


@app.get("/api/ssh/nodes/install-jobs/{job_id}")
def api_ssh_install_job(job_id: str, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    import ssh_auto_install
    job = ssh_auto_install.get_job(job_id)
    if not job:
        raise HTTPException(404, "کار نصب پیدا نشد.")
    return job


@app.delete("/api/ssh/nodes/{node_id}")
async def api_ssh_delete_node(node_id: int, force: bool = False, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    import ssh_service
    try:
        result = await ssh_service.delete_node(db, node_id, force=force)
    except ssh_service.SSHServiceError as exc:
        raise HTTPException(exc.status, str(exc))
    db.log_admin_action(admin["id"], "ssh_node_delete", f"SSH node #{node_id}" + (" (force/local-only)" if force else " (remote cleanup)"), "ssh")
    return {"ok": True, "cleanup": result}


@app.post("/api/ssh/nodes/{node_id}/rename")
def api_ssh_rename_node(node_id: int, body: SSHNodeRenameBody, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    try:
        updated = db.update_ssh_node_name(node_id, body.name)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    if not updated:
        raise HTTPException(404, "نود پیدا نشد.")
    db.log_admin_action(admin["id"], "ssh_node_rename", f"SSH node #{node_id}: {body.name.strip()}", "ssh")
    return {"ok": True}


@app.get("/api/ssh/nodes/{node_id}/hosts")
def api_ssh_node_hosts(node_id: int, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    import ssh_service
    try:
        return ssh_service.get_node_hosts(db, node_id)
    except ssh_service.SSHServiceError as exc:
        raise HTTPException(exc.status, str(exc))


@app.put("/api/ssh/nodes/{node_id}/hosts")
def api_ssh_node_set_hosts(node_id: int, body: SSHNodeHostsBody, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    import ssh_service
    try:
        hosts = ssh_service.set_node_hosts(db, node_id, [h.model_dump() if hasattr(h, "model_dump") else h.dict() for h in body.hosts])
    except ssh_service.SSHServiceError as exc:
        raise HTTPException(exc.status, str(exc))
    db.log_admin_action(admin["id"], "ssh_node_hosts", f"SSH node #{node_id}: {len(hosts)} host(s)", "ssh")
    return {"ok": True, "hosts": hosts}


@app.put("/api/ssh/nodes/{node_id}/ssh-port-range")
async def api_ssh_node_set_port_range(node_id: int, body: SSHPortRangeBody, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    import ssh_service
    try:
        r = await ssh_service.set_ssh_port_range(db, node_id, body.port_min, body.port_max)
    except ssh_service.SSHServiceError as exc:
        raise HTTPException(exc.status, str(exc))
    db.log_admin_action(admin["id"], "ssh_node_port_range", f"SSH node #{node_id}: {r['ssh_port_min']}-{r['ssh_port_max']}", "ssh")
    return {"ok": True, **r}


@app.post("/api/ssh/nodes/{node_id}/test")
async def api_ssh_test_node(node_id: int, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    from ssh_providers import get_ssh_provider, SSHProviderError
    from quota_reconciler import _env_secret_resolver
    node = next((n for n in db.list_ssh_nodes() if int(n["id"]) == int(node_id)), None)
    if not node:
        raise HTTPException(404, "نود پیدا نشد.")
    try:
        provider = get_ssh_provider(node, secret_resolver=_env_secret_resolver)
        ok = await provider.test_connection()
        db.update_ssh_node_status(node_id, "active" if ok else "error", None if ok else "Agent response invalid")
        if ok:
            import ssh_service
            await ssh_service.sync_node_protocols(db, node_id, provider)
    except Exception as exc:
        db.update_ssh_node_status(node_id, "error", str(exc)[:500])
        raise HTTPException(400, str(exc)[:300])
    db.log_admin_action(admin["id"], "ssh_node_test", f"SSH node #{node_id}: {'ok' if ok else 'failed'}", "ssh")
    return {"ok": bool(ok), "status": "active" if ok else "error"}


@app.post("/api/ssh/pools")
def api_ssh_create_pool(body: SSHPoolCreateBody, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    if body.user_id <= 0 or body.limit_gb < 0:
        raise HTTPException(400, "شناسه کاربر یا سقف حجم نامعتبر است.")
    if not db.get_user(body.user_id):
        raise HTTPException(404, "کاربر در دیتابیس این ربات پیدا نشد.")
    try:
        pool_id = db.create_quota_pool(body.user_id, body.limit_gb, body.expires_at, body.label.strip() or "Shared VPN+SSH")
    except (ValueError, OverflowError) as exc:
        raise HTTPException(400, str(exc))
    db.log_admin_action(admin["id"], "ssh_pool_create", f"Shared quota pool #{pool_id} for user {body.user_id}", "ssh")
    return {"ok": True, "pool_id": pool_id}


@app.post("/api/ssh/pools/{pool_id}/attach-vpn")
def api_ssh_attach_vpn(pool_id: int, body: SSHAttachVPNBody, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    try:
        db.attach_custom_config_to_quota_pool(pool_id, body.custom_config_id)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(400, str(exc))
    db.log_admin_action(admin["id"], "ssh_pool_attach_vpn", f"Pool #{pool_id} <- custom_config:{body.custom_config_id}", "ssh")
    return {"ok": True, "service_id": f"custom_config:{body.custom_config_id}"}


@app.post("/api/ssh/accounts")
async def api_ssh_create_account(body: SSHAccountCreateBody, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    import ssh_service
    try:
        r = await ssh_service.create_account(db, node_id=body.node_id, user_id=body.user_id, username=body.username,
            limit_gb=body.limit_gb, days=body.days, expires_at=body.expires_at, quota_pool_id=body.quota_pool_id,
            protocol=body.protocol)
    except ssh_service.SSHServiceError as exc:
        raise HTTPException(exc.status, str(exc))
    db.log_admin_action(admin["id"], "ssh_account_create", f"SSH account #{r['id']} for user {body.user_id}", "ssh")
    if str(body.protocol or "ssh").lower() == "ssh":
        r["udpgw_port"] = 7300
        r["client_setup_note"] = "در اپ، UDPGW port را روی 7300 تنظیم کنید."
    return r


@app.post("/api/ssh/accounts/{account_id}/action")
async def api_ssh_account_action(account_id: str, body: SSHAccountActionBody, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    import ssh_service
    try:
        status = await ssh_service.account_action(db, account_id, body.action, force=bool(body.force))
    except ssh_service.SSHServiceError as exc:
        raise HTTPException(exc.status, str(exc))
    db.log_admin_action(admin["id"], f"ssh_account_{body.action.strip().lower()}", f"SSH account {account_id}" + (" (force, node unreachable)" if body.force else ""), "ssh")
    return {"ok": True, "account_id": account_id, "status": status}


@app.post("/api/ssh/reconcile-once")
async def api_ssh_reconcile_once(admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    from quota_reconciler import QuotaReconciler
    results = await QuotaReconciler(db).poll_once()
    db.log_admin_action(admin["id"], "ssh_quota_reconcile", f"Manual reconcile ({len(results)} pools)", "ssh")
    return {"ok": True, "results": results}


@app.get("/api/panel-servers")
def api_panel_servers(admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    health = db.list_panel_health()
    return [_panel_server_public(s, health) for s in db.get_panel_servers()]


# ------------------------------------------------------ panel categories --

class PanelCategoryBody(BaseModel):
    name: str


class PanelCategoryAssignBody(BaseModel):
    category_id: Optional[int] = None  # None/0 = بدون دسته


@app.get("/api/panel-categories")
def api_panel_categories(admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    return rows_to_list(db.get_panel_categories())


@app.post("/api/panel-categories")
def api_add_panel_category(body: PanelCategoryBody, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(400, tr("نام دسته‌بندی نمی‌تواند خالی باشد."))
    cid = db.add_panel_category(name)
    db.log_admin_action(admin["id"], "panel_category_add", name, "panel_category", cid)
    return {"id": cid}


@app.put("/api/panel-categories/{cat_id}")
def api_edit_panel_category(cat_id: int, body: PanelCategoryBody, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(400, tr("نام دسته‌بندی نمی‌تواند خالی باشد."))
    if not db.get_panel_category(cat_id):
        raise HTTPException(404, tr("دسته‌بندی یافت نشد."))
    db.edit_panel_category(cat_id, name)
    db.log_admin_action(admin["id"], "panel_category_edit", name, "panel_category", cat_id)
    return {"ok": True}


@app.post("/api/panel-categories/{cat_id}/move")
def api_move_panel_category(cat_id: int, body: CategoryMoveBody, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    if body.direction not in ("up", "down"):
        raise HTTPException(400, tr("جهت نامعتبر است."))
    if not db.get_panel_category(cat_id):
        raise HTTPException(404, tr("دسته‌بندی یافت نشد."))
    moved = db.move_panel_category(cat_id, body.direction)
    if moved:
        db.log_admin_action(admin["id"], "panel_category_move", f"{cat_id} {body.direction}", "panel_category", cat_id)
    return {"ok": True, "moved": bool(moved)}


@app.delete("/api/panel-categories/{cat_id}")
def api_delete_panel_category(cat_id: int, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    if not db.get_panel_category(cat_id):
        raise HTTPException(404, tr("دسته‌بندی یافت نشد."))
    db.delete_panel_category(cat_id)  # پنل‌های آن دسته به «بدون دسته» برمی‌گردند
    db.log_admin_action(admin["id"], "panel_category_delete", str(cat_id), "panel_category", cat_id)
    return {"ok": True}


@app.post("/api/panel-servers/{server_id}/category")
def api_set_panel_server_category(server_id: int, body: PanelCategoryAssignBody, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    if not db.get_panel_server(server_id):
        raise HTTPException(404, tr("یافت نشد."))
    cid = int(body.category_id) if body.category_id else None
    if cid and not db.get_panel_category(cid):
        raise HTTPException(404, tr("دسته‌بندی یافت نشد."))
    db.update_panel_server(server_id, panel_category_id=cid if cid else 0)
    db.log_admin_action(admin["id"], "panel_category_assign", f"{server_id} -> {cid}", "panel", server_id)
    return {"ok": True}


@app.post("/api/panel-servers/reorder")
def api_reorder_panel_servers(body: PanelServerReorderBody, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    try:
        db.reorder_panel_servers(body.server_ids)
    except ValueError as e:
        raise HTTPException(400, str(e))
    db.log_admin_action(admin["id"], "panel_reorder", ",".join(map(str, body.server_ids)), "panel")
    return {"ok": True}


@app.get("/api/panel-servers/panel-types")
def api_panel_server_types(admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    """لیست انواع پنل پشتیبانی‌شده - برای ساخت فرم افزودن سرور در فرانت."""
    return [
        {
            "type": k, "label": v,
            "needs_template": connect_needs_template(k),
            "needs_sub_base_url": k in SUB_BASE_URL_PANEL_TYPES,
            "needs_inbound_select": False,
            "single_inbound": k in SINGLE_INBOUND_PANEL_TYPES,
            "token_only": k in TOKEN_ONLY_PANEL_TYPES,
            "no_setup": k in NO_SETUP_PANEL_TYPES,
            "template_prompt": TEMPLATE_PROMPTS.get(k),
        }
        for k, v in PANEL_TYPE_LABELS.items()
    ]


@app.post("/api/panel-servers/doctordns/auto-setup")
async def api_doctordns_auto_setup(body: DoctorDNSAutoSetupBody,
                                   admin=Depends(require_permission("panels")),
                                   _fa=Depends(require_full_access_tenant)):
    """Bootstrap an already-installed Doctor DNS via SSH; persist only its scoped API key."""
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(400, "نام پنل الزامی است.")
    if not (body.password or body.private_key):
        raise HTTPException(400, "رمز SSH یا کلید خصوصی الزامی است.")
    import doctor_dns_ssh_setup
    try:
        result = await doctor_dns_ssh_setup.setup_existing_panel(
            host=body.host, ssh_port=body.ssh_port, username=(body.username or "root").strip(),
            password=body.password, private_key=body.private_key, panel_name=name)
    except doctor_dns_ssh_setup.DoctorDNSSetupError as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:
        logger.exception("Doctor DNS SSH bootstrap failed")
        raise HTTPException(500, "راه‌اندازی خودکار Doctor DNS ناموفق بود.") from exc

    server_id = db.add_panel_server(name, "doctordns", result["api_url"],
                                    result["api_username"], result["api_password"],
                                    panel_category_id=body.panel_category_id)
    try:
        provider = get_provider(db.get_panel_server(server_id))
        ok, err = await provider.check_connection()
        if not ok:
            db.delete_panel_server(server_id)
            raise HTTPException(400, "کلید ساخته شد اما تست اتصال ShopVPN ناموفق بود: " + str(err))
    except HTTPException:
        raise
    except Exception as exc:
        db.delete_panel_server(server_id)
        raise HTTPException(400, "تست اتصال Doctor DNS ناموفق بود: " + str(exc)) from exc
    db.log_admin_action(admin["id"], "doctordns_auto_setup",
                        f"Doctor DNS auto-connected: {name} ({body.host})", "panels")
    return {"ok": True, "id": server_id, "api_url": result["api_url"],
            "message": "Doctor DNS با موفقیت آماده و متصل شد."}


@app.post("/api/panel-servers")
async def api_add_panel_server(body: PanelServerBody, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    if not body.name.strip() or not body.api_url.strip() or not body.api_password.strip():
        raise HTTPException(400, tr("نام، آدرس و پسورد/توکن الزامی هستند."))
    if body.panel_type not in PROVIDERS:
        raise HTTPException(400, tr("نوع پنل پشتیبانی نمی‌شود."))

    username = body.api_username.strip()
    if body.panel_type in TOKEN_ONLY_PANEL_TYPES:
        username = username or TOKEN_ONLY_PANEL_TYPES[body.panel_type]
    if body.panel_type == "pasarguard" and not username and body.api_password.strip().startswith("pg_key_"):
        username = "apikey"

    if body.panel_type in NO_SETUP_PANEL_TYPES:
        # Stealth VLESS: فقط آدرس + توکن؛ اتصال تست و ذخیره می‌شود
        server_id = db.add_panel_server(body.name.strip(), body.panel_type, body.api_url.strip(), username, body.api_password, body.default_group, panel_category_id=body.panel_category_id)
        ok, err = await get_provider(db.get_panel_server(server_id)).check_connection()
        if not ok:
            db.delete_panel_server(server_id)
            raise HTTPException(400, tr("اتصال به نود ناموفق بود: ") + str(err))
        db.log_admin_action(admin["id"], "panel_add", f"سرور «{body.name}» (#{server_id}) از پنل وب")
        return {"id": server_id}

    if connect_needs_template(body.panel_type):
        # Rebecca / IBSng: لیست زنده‌ی سرویس/گروه ندارند؛ فقط برای همین دو، «کاربر نمونه» لازم است.
        if not body.template_username or not body.template_username.strip():
            raise HTTPException(400, tr("نام کاربری نمونه (برای دریافت قالب) الزامی است."))
        server_id = db.add_panel_server(body.name.strip(), body.panel_type, body.api_url.strip(), username, body.api_password, body.default_group, panel_category_id=body.panel_category_id)
        server = db.get_panel_server(server_id)
        try:
            provider = get_provider(server)
            template = await provider.fetch_template_from_user(body.template_username.strip())
        except PanelError as e:
            db.delete_panel_server(server_id)
            raise HTTPException(400, str(e))
        db.update_panel_server(
            server_id, group_ids=json.dumps(template["group_ids"]),
            proxy_settings=json.dumps(template["proxy_settings"]), template_username=body.template_username.strip(),
        )
        db.log_admin_action(admin["id"], "panel_add", f"سرور «{body.name}» (#{server_id}) از پنل وب")
        import dedicated_sub as _ds
        return {"id": server_id, "warning": _ds.wui_dsub_warning(db, body.panel_type)}

    # بقیه‌ی پنل‌ها: بدون اینباند/گروه/کاربر نمونه؛ فقط تست اتصال و ذخیره.
    # مقصد (گروه یا اینباند) موقع ساخت محصول از لیست زنده‌ی پنل انتخاب می‌شود.
    server_id = db.add_panel_server(body.name.strip(), body.panel_type, body.api_url.strip(), username, body.api_password, body.default_group, panel_category_id=body.panel_category_id)
    ok, err = await get_provider(db.get_panel_server(server_id)).check_connection()
    if not ok:
        db.delete_panel_server(server_id)
        raise HTTPException(400, tr("اتصال به پنل ناموفق بود: ") + str(err))
    db.log_admin_action(admin["id"], "panel_add", f"سرور «{body.name}» (#{server_id}) از پنل وب")
    import dedicated_sub as _ds
    result = {"id": server_id, "warning": _ds.wui_dsub_warning(db, body.panel_type)}
    if body.panel_type in SUB_BASE_URL_PANEL_TYPES:
        result["needs_sub_base_url"] = True
    return result


@app.get("/api/panel-servers/{server_id}/inbounds")
async def api_panel_server_inbounds(server_id: int, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    server = (await asyncio.to_thread(db.get_panel_server, server_id))
    if not server:
        raise HTTPException(404, tr("یافت نشد."))
    try:
        provider = get_provider(server)
        inbounds = await provider.list_inbounds()
    except PanelError as e:
        raise HTTPException(400, str(e))
    return inbounds


@app.post("/api/panel-servers/{server_id}/xui-config")
async def api_set_panel_server_xui_config(server_id: int, body: PanelServerXuiConfigBody, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    """تکمیل ساخت سرور برای پنل‌های نیازمند «آدرس پایه‌ی Subscription» (3X-UI/Hiddify)."""
    server = db.get_panel_server(server_id)
    if not server:
        raise HTTPException(404, tr("یافت نشد."))
    if server["panel_type"] not in SUB_BASE_URL_PANEL_TYPES:
        raise HTTPException(400, tr("این سرور به این تنظیمات نیاز ندارد."))
    # انتخاب inbound دیگر اینجا نیست (در ساخت محصول انتخاب می‌شود)
    if server["panel_type"] in SINGLE_INBOUND_PANEL_TYPES and len(body.inbound_ids or []) > 1:
        raise HTTPException(400, tr("برای این نوع پنل فقط یک inbound قابل انتخاب است."))
    url = body.sub_base_url.strip()
    if not url.startswith("http://") and not url.startswith("https://"):
        raise HTTPException(400, tr("آدرس Subscription باید با http:// یا https:// شروع شود."))
    update_kwargs = {"xui_sub_base_url": url}
    if body.inbound_ids:
        update_kwargs["xui_inbound_ids"] = json.dumps(body.inbound_ids)
    db.update_panel_server(server_id, **update_kwargs)
    db.log_admin_action(admin["id"], "panel_update", f"xui-config سرور #{server_id} (پنل وب)", "panel", server_id)
    return {"ok": True}


@app.post("/api/panel-servers/{server_id}/template")
async def api_set_panel_server_template(server_id: int, body: PanelServerTemplateBody, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    """گرفتن/به‌روزرسانی قالب (group_ids/proxy_settings) از روی یک کاربر نمونه‌ی
    دیگر روی پنل - برای پنل‌های خانواده‌ی PasarGuard/Marzban/Marzneshin."""
    server = db.get_panel_server(server_id)
    if not server:
        raise HTTPException(404, tr("یافت نشد."))
    try:
        provider = get_provider(server)
        template = await provider.fetch_template_from_user(body.template_username.strip())
    except PanelError as e:
        raise HTTPException(400, str(e))
    db.update_panel_server(
        server_id, group_ids=json.dumps(template["group_ids"]),
        proxy_settings=json.dumps(template["proxy_settings"]), template_username=body.template_username.strip(),
    )
    db.log_admin_action(admin["id"], "panel_update", f"template سرور #{server_id} (پنل وب)", "panel", server_id)
    return {"ok": True}


@app.post("/api/panel-servers/{server_id}/toggle")
def api_toggle_panel_server(server_id: int, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    server = db.get_panel_server(server_id)
    if not server:
        raise HTTPException(404, tr("یافت نشد."))
    db.update_panel_server(server_id, is_active=0 if server["is_active"] else 1)
    db.log_admin_action(admin["id"], "panel_toggle", f"سرور #{server_id} (پنل وب)", "panel", server_id)
    return {"ok": True}


@app.post("/api/panel-servers/{server_id}/usage/{kind}")
def api_toggle_panel_server_usage(server_id: int, kind: str, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    """مشخص‌کردن این‌که این سرور برای «کانفیگ شخصی» و/یا «کانفیگ تست» استفاده شود؛
    قبلاً این کلیدها فقط از داخل ربات/مینی‌اپ قابل تنظیم بودند."""
    field = PANEL_USAGE_FIELDS.get(kind)
    if not field:
        raise HTTPException(400, tr("نوع مصرف نامعتبر است."))
    server = db.get_panel_server(server_id)
    if not server:
        raise HTTPException(404, tr("یافت نشد."))
    if kind == "custom" and not server[field]:
        from panel_providers import server_has_default_target, CUSTOM_CONFIG_NEEDS_TARGET_MSG
        if not server_has_default_target(server):
            raise HTTPException(400, tr(CUSTOM_CONFIG_NEEDS_TARGET_MSG))
    db.update_panel_server(server_id, **{field: 0 if server[field] else 1})
    db.log_admin_action(admin["id"], "panel_usage_toggle", f"سرور #{server_id} | {field} (پنل وب)", "panel", server_id)
    return {"ok": True}


def _panel_saved_response(server):
    result = {"ok": True}
    if server["panel_type"] == "wui":
        # Echo the persisted state, including edits from a different admin session.
        saved = _panel_server_or_404(server["id"])
        result["wui_send_zip"] = bool(int(_row_get(saved, "wui_send_zip", 0) or 0))
    return result


@app.put("/api/panel-servers/{server_id}")
async def api_update_panel_server(server_id: int, body: PanelServerUpdateBody, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    server = db.get_panel_server(server_id)
    if not server:
        raise HTTPException(404, tr("یافت نشد."))
    fields = {k: v for k, v in body.dict().items() if v is not None}
    if server["panel_type"] in SINGLE_INBOUND_PANEL_TYPES and len(fields.get("xui_inbound_ids") or []) > 1:
        raise HTTPException(400, tr("برای این نوع پنل فقط یک inbound قابل انتخاب است."))
    if "wui_send_zip" in fields:
        if server["panel_type"] == "wui":
            fields["wui_send_zip"] = int(body.wui_send_zip)
        else:
            fields.pop("wui_send_zip")
    if "xui_inbound_ids" in fields:
        fields["xui_inbound_ids"] = json.dumps(fields["xui_inbound_ids"])
    if fields:
        db.update_panel_server(server_id, **fields)
    db.log_admin_action(admin["id"], "panel_update", str(server_id), "panel", server_id)
    return _panel_saved_response(server)


@app.delete("/api/panel-servers/{server_id}")
def api_delete_panel_server(server_id: int, force: bool = False, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    try:
        removed = db.delete_panel_server(server_id, force=force)
    except ValueError as e:
        raise HTTPException(409, str(e))
    db.log_admin_action(
        admin["id"], "panel_delete",
        str(server_id) + (f" + {removed} کانفیگ شخصی مرتبط" if removed else ""),
        "panel", server_id,
    )
    return {"ok": True, "removed_custom_configs": removed}


@app.get("/api/panel-servers/{server_id}/expired-accounts")
async def api_panel_expired_accounts(server_id: int, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    """تعداد اکانت‌های منقضی‌ی ساخته‌شده توسط ربات روی این پنل (پیش‌نمایش قبل از حذف دستی)."""
    if not await asyncio.to_thread(db.get_panel_server, server_id):
        raise HTTPException(404, tr("یافت نشد."))
    import cleanup_loop
    return await asyncio.to_thread(cleanup_loop.expired_accounts_summary, db, server_id)


@app.post("/api/panel-servers/{server_id}/purge-expired")
async def api_panel_purge_expired(server_id: int, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    """حذف دستی اکانت‌های منقضی‌شده‌ی این پنل؛ فقط اکانت‌هایی که از طریق ربات ساخته شده‌اند."""
    server = await asyncio.to_thread(db.get_panel_server, server_id)
    if not server:
        raise HTTPException(404, tr("یافت نشد."))
    import cleanup_loop
    result = await cleanup_loop.purge_expired_for_panel(db, server_id, admin["username"])
    await asyncio.to_thread(
        db.log_admin_action, admin["id"], "panel_purge_expired",
        f"پنل #{server_id}: {result['deleted']} حذف، {result['failed']} ناموفق از {result['total']} منقضی (پنل وب)",
        "panel", server_id,
    )
    return result


@app.post("/api/panel-servers/{server_id}/test")
async def api_test_panel_server(server_id: int, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    server = (await asyncio.to_thread(db.get_panel_server, server_id))
    if not server:
        raise HTTPException(404, tr("یافت نشد."))
    try:
        provider = get_provider(server)
        ok = await provider.test_connection()
    except PanelError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": ok}


def _panel_server_or_404(server_id: int):
    server = db.get_panel_server(server_id)
    if not server:
        raise HTTPException(404, tr("یافت نشد."))
    return server


def _panel_naming_state(server) -> dict:
    mode = account_naming.server_mode(server)
    return {
        "mode": mode,
        "mode_label": account_naming.mode_label(mode),
        "prefix": account_naming.server_affix(server, "prefix"),
        "suffix": account_naming.server_affix(server, "suffix"),
        "counter": int(_row_get(server, "naming_counter", 0) or 0),
        "needs_prefix": account_naming.needs_prefix(mode),
        "needs_suffix": account_naming.needs_suffix(mode),
        "needs_counter": account_naming.needs_counter(server),
        "needs_user_name": account_naming.needs_user_name(server),
        "preview": account_naming.preview(server, mode) if mode else "",
        "affix_max_len": account_naming.AFFIX_MAX_LEN,
        "modes": [{"key": k, "label": account_naming.mode_label(k), "prefix": account_naming.needs_prefix(k), "suffix": account_naming.needs_suffix(k)} for k in account_naming.MODE_ORDER],
    }


@app.get("/api/panel-servers/{server_id}/advanced")
async def api_panel_server_advanced(server_id: int, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    server = await asyncio.to_thread(_panel_server_or_404, server_id)
    cap = await asyncio.to_thread(db.get_panel_capacity_info, server_id)
    rating = await asyncio.to_thread(db.get_panel_rating_summary, server_id)
    public = _panel_server_public(server, await asyncio.to_thread(db.list_panel_health))
    public["socks_proxy"] = _row_get(server, "socks_proxy", "") or ""
    public["capacity"] = {
        "max_services": cap["max_services"] if cap else None,
        "active_services": cap["active_services"] if cap else 0,
        "percent": round(float(cap["percent"]), 1) if cap else 0,
        "near_limit": bool(cap and cap.get("near_limit")),
    }
    public["rating"] = {"avg": rating.get("avg"), "count": rating.get("count", 0)}
    public["naming"] = _panel_naming_state(server)
    public["migration_supported"] = not admin.get("tenant")
    return public


@app.put("/api/panel-servers/{server_id}/advanced")
async def api_panel_server_advanced_update(server_id: int, body: PanelServerAdvancedBody, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    server = await asyncio.to_thread(_panel_server_or_404, server_id)
    fields = {}
    notes = []
    if body.socks_proxy is not None:
        value = body.socks_proxy.strip()
        if value and not (value.startswith("socks5://") or value.startswith("socks4://")):
            raise HTTPException(400, tr("آدرس باید با socks5:// یا socks4:// شروع شود، یا خالی بماند."))
        fields["socks_proxy"] = value
        notes.append("socks_proxy=" + ("set" if value else "off"))
    if body.transfer_price is not None:
        if body.transfer_price < 0 or body.transfer_price > 10_000_000_000:
            raise HTTPException(400, tr("حداکثر مبلغ ۱۰ میلیارد تومان است."))
        fields["transfer_price"] = int(body.transfer_price)
        notes.append(f"transfer_price={int(body.transfer_price)}")
    if body.allow_transfer_target is not None:
        fields["allow_transfer_target"] = 1 if body.allow_transfer_target else 0
        notes.append(f"allow_transfer_target={fields['allow_transfer_target']}")
    if body.allow_buy is not None:
        fields["allow_buy"] = 1 if body.allow_buy else 0
        notes.append(f"allow_buy={fields['allow_buy']}")
    if body.allow_renew is not None:
        fields["allow_renew"] = 1 if body.allow_renew else 0
        notes.append(f"allow_renew={fields['allow_renew']}")
    if body.wui_send_zip is not None and server["panel_type"] == "wui":
        fields["wui_send_zip"] = 1 if body.wui_send_zip else 0
        notes.append(f"wui_send_zip={fields['wui_send_zip']}")
    if body.allow_single_config is not None:
        fields["allow_single_config"] = 1 if body.allow_single_config else 0
        notes.append(f"allow_single_config={fields['allow_single_config']}")
    if body.used_for_reseller is not None:
        fields["used_for_reseller"] = 1 if body.used_for_reseller else 0
        notes.append(f"used_for_reseller={fields['used_for_reseller']}")
    if body.dsub_enabled is not None:
        if not body.dsub_enabled and server["panel_type"] in _dsub_module().PANEL_DSUB_REQUIRED_TYPES:
            raise HTTPException(400, tr("این نوع پنل بدون ساب اختصاصی کار نمی‌کند؛ خاموش‌کردن آن مجاز نیست."))
        fields["dsub_enabled"] = 1 if body.dsub_enabled else 0
        if not body.dsub_enabled:
            fields["dsub_profile_id"] = None  # خاموش‌کردن ساب اختصاصی پنل = جداشدن از ساب اختصاصی
        notes.append(f"dsub_enabled={fields['dsub_enabled']}")
    if body.start_on_first_use is not None:
        if body.start_on_first_use and server["panel_type"] not in PANEL_ONHOLD_TYPES:
            raise HTTPException(400, tr("این نوع پنل از On-hold پشتیبانی نمی‌کند."))
        fields["start_on_first_use"] = 1 if body.start_on_first_use else 0
        notes.append(f"start_on_first_use={fields['start_on_first_use']}")
    if body.clear_max_services or body.max_services is not None:
        limit = 0 if body.clear_max_services else int(body.max_services or 0)
        if limit < 0:
            raise HTTPException(400, tr("لطفاً فقط یک عدد صحیح نامنفی بفرست."))
        cap = await asyncio.to_thread(db.get_panel_capacity_info, server_id)
        if cap and limit > 0 and limit < cap["active_services"]:
            raise HTTPException(400, tr("سقف نمی‌تواند کمتر از تعداد سرویس‌های فعال فعلی باشد.") + f" ({cap['active_services']})")
        fields["max_services"] = limit or None
        fields["capacity_alert_sent"] = 0
        notes.append(f"max_services={limit or 'unlimited'}")
    if not fields:
        raise HTTPException(400, tr("تغییری ارسال نشد."))
    await asyncio.to_thread(lambda: db.update_panel_server(server_id, **fields))
    db.log_admin_action(admin["id"], "panel_advanced_update", f"سرور #{server_id} | " + ", ".join(notes) + " (پنل وب)", "panel", server_id)
    return await asyncio.to_thread(_panel_saved_response, server)


@app.put("/api/panel-servers/{server_id}/naming")
async def api_panel_server_naming_update(server_id: int, body: PanelNamingBody, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    server = await asyncio.to_thread(_panel_server_or_404, server_id)
    key = (body.mode or "").strip()
    if key != "default" and key not in account_naming.MODES:
        raise HTTPException(400, tr("حالت نام‌گذاری نامعتبر است."))
    mode = account_naming.MODE_LEGACY if key == "default" else key
    fields = {"naming_mode": mode}
    for kind, value in (("prefix", body.prefix), ("suffix", body.suffix)):
        if value is None:
            continue
        value = value.strip()
        if value and not account_naming.valid_affix(value):
            raise HTTPException(400, tr("مقدار نامعتبر است. فقط حروف انگلیسی، عدد و آندرلاین، حداکثر") + f" {account_naming.AFFIX_MAX_LEN} " + tr("کاراکتر."))
        fields[f"naming_{kind}"] = value
    merged = dict(server)
    merged.update(fields)
    missing = account_naming.missing_affix(mode, merged)
    if missing:
        raise HTTPException(400, tr("برای این حالت پیشوند لازم است.") if missing == "prefix" else tr("برای این حالت پسوند لازم است."))
    await asyncio.to_thread(lambda: db.update_panel_server(server_id, **fields))
    db.log_admin_action(admin["id"], "panel_naming_mode", f"سرور #{server_id} ← {mode or 'default'} (پنل وب)", "panel", server_id)
    return _panel_naming_state(db.get_panel_server(server_id))


@app.post("/api/panel-servers/{server_id}/naming/reset-counter")
async def api_panel_server_naming_reset(server_id: int, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    await asyncio.to_thread(_panel_server_or_404, server_id)
    await asyncio.to_thread(db.reset_panel_naming_counter, server_id)
    db.log_admin_action(admin["id"], "panel_naming_counter_reset", f"سرور #{server_id} (پنل وب)", "panel", server_id)
    return {"ok": True}


@app.get("/api/panel-servers/{server_id}/stats")
async def api_panel_server_stats(server_id: int, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    server = await asyncio.to_thread(_panel_server_or_404, server_id)
    if server["panel_type"] not in PANEL_STATS_TYPES:
        raise HTTPException(400, tr("این قابلیت فقط برای سرور 3X-UI و PasarGuard است."))
    try:
        return await get_provider(server).get_panel_stats()
    except PanelError as e:
        raise HTTPException(400, str(e))


@app.get("/api/panel-servers/{server_id}/backup")
async def api_panel_server_backup(server_id: int, admin=Depends(require_owner), _fa=Depends(require_full_access_tenant)):
    server = await asyncio.to_thread(_panel_server_or_404, server_id)
    if server["panel_type"] not in PANEL_BACKUP_TYPES:
        raise HTTPException(400, tr("این قابلیت فقط برای سرور 3X-UI است."))
    try:
        data, _name = await get_provider(server).backup_panel()
    except PanelError as e:
        raise HTTPException(400, str(e))
    filename = f"3xui_panel_{server_id}_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.db"
    db.log_admin_action(admin["id"], "panel_server_backup", f"سرور #{server_id} (پنل وب)", "panel", server_id)
    return Response(content=data, media_type="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@app.post("/api/panel-servers/{server_id}/restore")
async def api_panel_server_restore(server_id: int, file: UploadFile = File(...), confirm: str = Form(""), admin=Depends(require_owner), _fa=Depends(require_full_access_tenant)):
    server = await asyncio.to_thread(_panel_server_or_404, server_id)
    if server["panel_type"] not in PANEL_BACKUP_TYPES:
        raise HTTPException(400, tr("این قابلیت فقط برای سرور 3X-UI است."))
    if confirm.strip() != "yes":
        raise HTTPException(400, tr("تایید بازیابی ارسال نشد."))
    if not (file.filename or "").lower().endswith(".db"):
        raise HTTPException(400, tr("فایل باید همان دیتابیس x-ui.db باشد (پسوند .db)."))
    data = await file.read(200 * 1024 * 1024 + 1)
    if len(data) > 200 * 1024 * 1024:
        raise HTTPException(413, tr("حجم فایل بیش از حد مجاز است."))
    import tempfile
    tmp_dir = tempfile.mkdtemp(prefix="xui_restore_")
    tmp_path = os.path.join(tmp_dir, "uploaded.db")
    try:
        with open(tmp_path, "wb") as fh:
            fh.write(data)
        if not await asyncio.to_thread(is_valid_sqlite_db, tmp_path):
            raise HTTPException(400, tr("این فایل یک دیتابیس sqlite معتبر نیست."))
        try:
            await get_provider(server).restore_panel(data)
        except PanelError as e:
            raise HTTPException(400, tr("بازیابی ناموفق بود: ") + str(e))
    finally:
        try:
            os.remove(tmp_path)
            os.rmdir(tmp_dir)
        except OSError:
            pass
    db.log_admin_action(admin["id"], "panel_server_restore", f"سرور #{server_id} (پنل وب)", "panel", server_id)
    return {"ok": True}


_PMIG_JOBS: dict = {}


def _pmig_plan_public(plan: dict) -> dict:
    out = {k: v for k, v in plan.items() if k not in ("source", "dest")}
    for key in ("source", "dest"):
        row = plan.get(key)
        if row:
            out[key] = {"id": row["id"], "name": row["name"], "panel_type": row["panel_type"],
                        "type_label": PANEL_TYPE_LABELS.get(row["panel_type"], row["panel_type"])}
    return out


@app.get("/api/panel-servers/{server_id}/migration")
async def api_panel_migration_info(server_id: int, admin=Depends(require_owner), _t=Depends(require_full_access_tenant)):
    import panel_migration as pm
    src = await asyncio.to_thread(_panel_server_or_404, server_id)
    primaries = await asyncio.to_thread(db.pm_list_primary, server_id)
    links = await asyncio.to_thread(db.pm_list_links, server_id)
    servers = [s for s in await asyncio.to_thread(db.get_panel_servers, True) if int(s["id"]) != server_id]
    job = _PMIG_JOBS.get(server_id)
    return {
        "source": {"id": src["id"], "name": src["name"], "type_label": PANEL_TYPE_LABELS.get(src["panel_type"], src["panel_type"])},
        "primary": len(primaries), "links": len(links),
        "destinations": [{"id": s["id"], "name": s["name"], "type_label": PANEL_TYPE_LABELS.get(s["panel_type"], s["panel_type"])} for s in servers],
        "running": pm.is_running(server_id),
        "job": job,
        "recent_runs": await asyncio.to_thread(db.pm_recent_runs, 5),
    }


@app.post("/api/panel-servers/{server_id}/migration/plan")
async def api_panel_migration_plan(server_id: int, body: PanelMigrationBody, admin=Depends(require_owner), _t=Depends(require_full_access_tenant)):
    import panel_migration as pm
    plan = await pm.build_plan(db, server_id, body.dest_id)
    return _pmig_plan_public(plan)


@app.post("/api/panel-servers/{server_id}/migration/run")
async def api_panel_migration_run(server_id: int, body: PanelMigrationBody, admin=Depends(require_owner), _t=Depends(require_full_access_tenant)):
    import panel_migration as pm
    if pm.is_running(server_id):
        raise HTTPException(409, tr("مهاجرت این پنل همین الان در حال اجراست."))
    plan = await pm.build_plan(db, server_id, body.dest_id)
    if not plan.get("ok"):
        raise HTTPException(400, plan.get("error") or tr("مهاجرت ممکن نیست."))
    opts = pm.Options(notify_users=body.notify_users, retarget_sales=body.retarget_sales,
                      disable_old=body.disable_old, allow_estimate=body.allow_estimate,
                      delete_old=body.delete_old)
    tenant_db = main_db
    admin_id = admin["id"]
    token = _bot_token()
    job = {"state": "running", "dest_id": body.dest_id, "done": 0, "total": int(plan.get("need") or 0),
           "ok": 0, "failed": 0, "skipped": 0, "report": None, "started_at": int(time.time())}
    _PMIG_JOBS[server_id] = job

    async def progress(done, total, ok, bad, skipped):
        job.update(done=done, total=total, ok=ok, failed=bad, skipped=skipped)

    async def _job():
        bot = None
        try:
            if opts.notify_users and token:
                from aiogram import Bot
                bot = Bot(token=token)
            report = await pm.run_migration(tenant_db, server_id, body.dest_id, opts, bot=bot, admin_id=admin_id, progress=progress)
            job["report"] = report
            job["state"] = "aborted" if report.get("aborted") else ("done" if report.get("ok", True) else "error")
        except Exception as exc:
            logger.exception("web panel-migration failed")
            job["state"] = "error"
            job["report"] = {"ok": False, "error": str(exc)[:300]}
        finally:
            if bot is not None:
                try:
                    await bot.session.close()
                except Exception:
                    pass

    task = asyncio.create_task(_job())
    _PMIG_TASKS.add(task)
    task.add_done_callback(_PMIG_TASKS.discard)
    db.log_admin_action(admin["id"], "panel_migration_start", f"سرور #{server_id} ← #{body.dest_id} (پنل وب)", "panel", server_id)
    return {"ok": True, "total": job["total"]}


_PMIG_TASKS: set = set()


@app.get("/api/panel-servers/{server_id}/migration/status")
async def api_panel_migration_status(server_id: int, admin=Depends(require_owner), _t=Depends(require_full_access_tenant)):
    import panel_migration as pm
    return {"running": pm.is_running(server_id), "job": _PMIG_JOBS.get(server_id)}


# ----------------------------------------------------------- exchange rate --


def _rate_response(ok: bool, status: dict, error: Optional[str] = None) -> dict:
    ts = status.get("ts") or 0
    return {
        "ok": ok,
        "rate": status.get("rate"),
        "source": status.get("source"),
        "updated_at": datetime.fromtimestamp(ts).isoformat(sep=" ") if ts else None,
        "cache_ttl_seconds": exchange_rate.CACHE_TTL_SECONDS,
        "error": error,
    }


def _manual_fallback_rate() -> Optional[float]:
    try:
        value = float(db.get_setting("manual_usd_rate_toman", "0") or 0)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


@app.get("/api/exchange-rate")
async def api_exchange_rate(admin=Depends(require_permission("panels"))):
    """نرخ فعلی دلار به تومان (از کش یا در صورت انقضا، از منابع خارجی) + نام منبع."""
    try:
        await exchange_rate.get_usd_to_toman_rate(manual_fallback=_manual_fallback_rate())
        return _rate_response(True, exchange_rate.get_cache_status())
    except Exception as e:
        # حتی اگر دریافت زنده شکست بخورد، هر مقدار کش‌شده‌ی قدیمی را نشان بده
        return _rate_response(False, exchange_rate.get_cache_status(), str(e))


@app.post("/api/exchange-rate/refresh")
async def api_exchange_rate_refresh(admin=Depends(require_permission("panels"))):
    """کش نرخ را باطل و دوباره از منابع خارجی (tgju/نوبیتکس/والکس/coingecko) دریافت می‌کند."""
    try:
        status = await exchange_rate.refresh_rate(manual_fallback=_manual_fallback_rate())
    except Exception as e:
        raise HTTPException(502, str(e))
    (await asyncio.to_thread(db.log_admin_action, 
        admin["id"], "exchange_rate_refresh",
        f"نرخ دلار به {status['rate']:,} تومان (منبع: {status['source']}) رفرش شد (پنل وب - {admin['username']})",
    ))
    return _rate_response(True, status)




# ---------------------------------------------------- link & SSL manager --
LINK_SETTING_KEYS = {
    "dedicated_sub_url": "dsub_base_url",
    "web_shop_url": "web_shop_base_url",
    "miniapp_url": "miniapp_public_url",
    "admin_panel_url": "admin_panel_public_url",
}
def _normalize_public_url(value: str, field: str, *, allow_path: bool = True) -> str:
    value = (value or "").strip().rstrip("/")
    if not value:
        return ""
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
        raise HTTPException(400, f"آدرس {field} باید با http:// یا https:// شروع شود و معتبر باشد.")
    try:
        port = parsed.port
    except ValueError:
        raise HTTPException(400, f"پورت آدرس {field} معتبر نیست.")
    if port and not (1 <= port <= 65535):
        raise HTTPException(400, f"پورت آدرس {field} معتبر نیست.")
    if not allow_path and parsed.path not in ("", "/"):
        raise HTTPException(400, f"برای {field} فقط دامنه و پورت مجاز است.")
    if any(ch.isspace() for ch in value):
        raise HTTPException(400, f"آدرس {field} شامل فاصله است.")
    return value

class LinksManagerBody(BaseModel):
    dedicated_sub_url: Optional[str] = None
    web_shop_url: Optional[str] = None
    miniapp_url: Optional[str] = None
    admin_panel_url: Optional[str] = None

class SSLIssueBody(BaseModel):
    domain: str
    email: str
    redirect_https: bool = True

@app.get("/api/links-ssl")
def api_links_ssl_get(admin=Depends(require_permission("settings"))):
    values = {key: (db.get_setting(dbkey, "") or "") for key, dbkey in LINK_SETTING_KEYS.items()}
    # Dedicated subscription URL is also consumed by dedicated_sub.py.
    values["dedicated_sub_url"] = values["dedicated_sub_url"] or ""
    certbot = shutil.which("certbot")
    certs = ""
    if certbot:
        try:
            proc = subprocess.run([certbot, "certificates"], capture_output=True, text=True, timeout=15)
            certs = (proc.stdout or proc.stderr or "")[-12000:]
        except Exception as exc:
            certs = f"خواندن وضعیت گواهی ناموفق بود: {exc}"
    return {"urls": values, "certbot_installed": bool(certbot), "certificates": certs}

@app.put("/api/links-ssl")
async def api_links_ssl_save(body: LinksManagerBody, admin=Depends(require_permission("settings"))):
    values = body.model_dump(exclude_none=True)
    for key, value in values.items():
        label = {"dedicated_sub_url":"ساب اختصاصی", "web_shop_url":"وب‌شاپ",
                 "miniapp_url":"مینی‌اپ", "admin_panel_url":"پنل وب ادمین"}[key]
        normalized = _normalize_public_url(value, label)
        db.set_setting(LINK_SETTING_KEYS[key], normalized)
    # Keep the existing dedicated-subscription setting in sync.
    import dedicated_sub
    if body.dedicated_sub_url is not None:
        db.set_setting("dsub_base_url", _normalize_public_url(body.dedicated_sub_url, "ساب اختصاصی"))
    # Telegram's global menu button supports changing the Mini App launch URL.
    menu_updated = False
    menu_error = ""
    if body.miniapp_url is not None and body.miniapp_url.strip():
        token = _bot_token()
        if token:
            try:
                import urllib.request
                payload = json.dumps({"menu_button": {"type":"web_app", "text":"ShopVPN", "web_app":{"url":_normalize_public_url(body.miniapp_url, "مینی‌اپ")}}}).encode()
                req = urllib.request.Request(f"https://api.telegram.org/bot{token}/setChatMenuButton",
                    data=payload, headers={"Content-Type":"application/json"}, method="POST")
                with urllib.request.urlopen(req, timeout=12) as resp:
                    result = json.loads(resp.read().decode("utf-8"))
                menu_updated = bool(result.get("ok"))
                if not menu_updated:
                    menu_error = str(result.get("description") or "Telegram API خطا داد.")
            except Exception as exc:
                menu_error = str(exc)
        else:
            menu_error = "توکن ربات در دسترس نیست."
    db.log_admin_action(admin["id"], "links_ssl_settings", "به‌روزرسانی آدرس‌های عمومی (پنل وب)", "setting", "links_ssl")
    return {"ok": True, "miniapp_menu_updated": menu_updated, "miniapp_menu_error": menu_error}

@app.post("/api/links-ssl/issue")
async def api_links_ssl_issue(body: SSLIssueBody, admin=Depends(require_permission("settings"))):
    domain = (body.domain or "").strip().lower().rstrip(".")
    email = (body.email or "").strip()
    if not re.fullmatch(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", domain):
        raise HTTPException(400, "دامنه معتبر نیست؛ فقط نام دامنه وارد کنید.")
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise HTTPException(400, "ایمیل معتبر برای صدور گواهی وارد کنید.")
    certbot = shutil.which("certbot")
    if not certbot:
        raise HTTPException(400, "Certbot روی سرور نصب نیست. ابتدا certbot و افزونه nginx را نصب کنید.")
    # Nginx plugin validates the HTTP challenge and can optionally install HTTPS config.
    cmd = [certbot, "--nginx", "-d", domain, "--non-interactive", "--agree-tos", "-m", email]
    if body.redirect_https:
        cmd.append("--redirect")
    try:
        proc = await asyncio.to_thread(subprocess.run, cmd, capture_output=True, text=True, timeout=180)
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "مهلت صدور گواهی تمام شد؛ وضعیت را در بخش گواهی‌ها بررسی کنید.")
    output = ((proc.stdout or "") + "\\n" + (proc.stderr or ""))[-10000:]
    if proc.returncode != 0:
        raise HTTPException(502, "صدور گواهی ناموفق بود:\\n" + output)
    autorenew = await asyncio.to_thread(_ensure_ssl_autorenew_blocking)
    db.log_admin_action(admin["id"], "ssl_certificate_issued", f"گواهی SSL برای {domain} صادر شد (پنل وب)", "setting", "ssl")
    return {"ok": True, "output": output, "autorenew": autorenew}

@app.post("/api/links-ssl/renew")
async def api_links_ssl_renew(admin=Depends(require_permission("settings"))):
    certbot = shutil.which("certbot")
    if not certbot:
        raise HTTPException(400, "Certbot روی سرور نصب نیست.")
    try:
        proc = await asyncio.to_thread(subprocess.run, [certbot, "renew", "--non-interactive"],
                                       capture_output=True, text=True, timeout=180)
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "مهلت تمدید گواهی تمام شد.")
    output = ((proc.stdout or "") + "\\n" + (proc.stderr or ""))[-10000:]
    if proc.returncode != 0:
        raise HTTPException(502, "تمدید گواهی ناموفق بود:\\n" + output)
    db.log_admin_action(admin["id"], "ssl_certificates_renewed", "تمدید گواهی‌های SSL (پنل وب)", "setting", "ssl")
    return {"ok": True, "output": output}


# --------------------------------------------------------------- settings --


_DELIVERY_TPL_PREFIX = "delivery_message_template_"


def _delivery_tpl_default(key: str):
    """اگر key از کلیدهای «قالب پیام تحویل بر اساس نوع پنل» باشد متن پیش‌فرضش، وگرنه None."""
    from config_delivery import DELIVERY_TEMPLATE_PANEL_KEYS, default_delivery_template
    if key.startswith(_DELIVERY_TPL_PREFIX) and key[len(_DELIVERY_TPL_PREFIX):] in DELIVERY_TEMPLATE_PANEL_KEYS:
        return default_delivery_template(key[len(_DELIVERY_TPL_PREFIX):])
    return None


@app.get("/api/settings/delivery-template-defaults")
def api_delivery_template_defaults(admin=Depends(require_permission("settings"))):
    """متن پیش‌فرض ربات برای هر قالب تحویل پنل (برای دکمه‌ی «بازگردانی به پیش‌فرض ربات»)."""
    from config_delivery import DELIVERY_TEMPLATE_PANEL_KEYS, default_delivery_template
    return {_DELIVERY_TPL_PREFIX + k: default_delivery_template(k) for k in DELIVERY_TEMPLATE_PANEL_KEYS}


@app.get("/api/settings")
def api_settings(admin=Depends(require_permission("settings"))):
    values = dict(db.get_all_settings())
    # قالب تحویل هر پنل: اگر ذخیره نشده، متن پیش‌فرض فعال ربات داخل فیلد نشان داده می‌شود
    from config_delivery import DELIVERY_TEMPLATE_PANEL_KEYS, default_delivery_template
    for pk in DELIVERY_TEMPLATE_PANEL_KEYS:
        k = _DELIVERY_TPL_PREFIX + pk
        if not str(values.get(k) or "").strip():
            values[k] = default_delivery_template(pk)
    import dedicated_sub as _ds
    return _ds.with_prefill(values)


# ------------------------------------------ socat / فوروارد پورت آدرس‌ها --
class PortForwardBody(BaseModel):
    target: Optional[str] = None
    method: Optional[str] = None
    proto: Optional[str] = None
    bind: Optional[str] = None
    listen_port: Optional[int] = None
    dest_host: Optional[str] = None
    dest_port: Optional[int] = None
    run_on: Optional[str] = None
    ssh_host: Optional[str] = None
    ssh_port: Optional[int] = None
    ssh_user: Optional[str] = None
    ssh_password: Optional[str] = None
    ssh_save_secret: Optional[bool] = None
    note: Optional[str] = None


class PortForwardActionBody(BaseModel):
    action: str
    ssh_password: Optional[str] = None
    ssh_key: Optional[str] = None
    force: bool = False


def _pf_guard(admin):
    if admin["tenant"]:
        raise HTTPException(403, "فوروارد پورت فقط در پنل بات اصلی در دسترس است.")


@app.get("/api/port-forwards")
def api_pf_list(admin=Depends(require_permission("settings"))):
    _pf_guard(admin)
    import port_forward
    return {"targets": port_forward.targets(db), "rules": port_forward.list_rules(db),
            "local_root": hasattr(os, "geteuid") and os.geteuid() == 0}


@app.post("/api/port-forwards")
def api_pf_create(body: PortForwardBody, admin=Depends(require_permission("settings"))):
    _pf_guard(admin)
    import port_forward
    try:
        rule = port_forward.create_rule(db, body.model_dump())
    except port_forward.PortForwardError as exc:
        raise HTTPException(400, str(exc))
    db.log_admin_action(admin["id"], "port_forward_create",
                        f"قانون فوروارد {rule['listen_port']}→{rule['dest_host']}:{rule['dest_port']} برای {rule['target']} ساخته شد", "setting", f"pf:{rule['id']}")
    return {"ok": True, "rule": rule}


@app.put("/api/port-forwards/{rule_id}")
def api_pf_update(rule_id: str, body: PortForwardBody, admin=Depends(require_permission("settings"))):
    _pf_guard(admin)
    import port_forward
    try:
        rule = port_forward.update_rule(db, rule_id, body.model_dump())
    except port_forward.PortForwardError as exc:
        raise HTTPException(400, str(exc))
    db.log_admin_action(admin["id"], "port_forward_update", f"قانون فوروارد {rule_id} ویرایش شد", "setting", f"pf:{rule_id}")
    return {"ok": True, "rule": rule}


@app.post("/api/port-forwards/{rule_id}/action")
async def api_pf_action(rule_id: str, body: PortForwardActionBody, admin=Depends(require_permission("settings"))):
    _pf_guard(admin)
    import port_forward
    try:
        result = await port_forward.act(db, rule_id, body.action, body.ssh_password, body.ssh_key, body.force)
    except port_forward.PortForwardError as exc:
        raise HTTPException(400, str(exc))
    except RuntimeError as exc:
        raise HTTPException(400, str(exc))
    if body.action != "status":
        await asyncio.to_thread(db.log_admin_action, admin["id"], f"port_forward_{body.action}",
                                f"قانون فوروارد {rule_id}: {body.action}", "setting", f"pf:{rule_id}")
    return {"ok": True, **result}


# ------------------------------------------------ ساب مرکزی و ساب‌های اختصاصی --
_DSP_DOMAIN_RE = re.compile(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
_DSP_NGINX_MARK = "# managed-by-shopvpn-dsub-profile"


def _dsp_guard(admin):
    if admin["tenant"]:
        raise HTTPException(403, "مدیریت ساب‌های اختصاصی فقط در پنل بات اصلی در دسترس است.")


def _dsp_clean_url(value: str, db_exclude_id: Optional[int] = None) -> str:
    """آدرس پروفایل: فقط https://دامنه (بدون مسیر)؛ یکتا بودن بین همه‌ی ساب‌ها چک می‌شود."""
    value = (value or "").strip().rstrip("/")
    if not value:
        return ""
    if "://" not in value:
        value = "https://" + value
    parsed = urlparse(value)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or not _DSP_DOMAIN_RE.fullmatch(host):
        raise HTTPException(400, "دامنه‌ی ساب معتبر نیست؛ مثلاً sub2.example.com")
    if parsed.path not in ("", "/") or parsed.port or parsed.query:
        raise HTTPException(400, "فقط دامنه مجاز است (بدون مسیر و پورت).")
    import dedicated_sub as ds
    central_host = (urlparse(ds.base_url(db)).hostname or "").lower()
    if host == central_host:
        raise HTTPException(400, "این دامنه همان ساب مرکزی است؛ برای ساب جدید دامنه‌ی دیگری بگذار.")
    for other in ds.list_profiles(db):
        if other["id"] != db_exclude_id and (urlparse(other["base_url"]).hostname or "").lower() == host:
            raise HTTPException(400, f"این دامنه قبلاً برای ساب «{other['name']}» ثبت شده است.")
    return f"{parsed.scheme}://{host}"


def _dsp_public(prof: dict) -> dict:
    return {"id": prof["id"], "name": prof["name"], "base_url": prof["base_url"], "enabled": prof["enabled"],
            "ssl_status": prof["ssl_status"], "panel_ids": db.dsp_panel_ids(prof["id"])}


class DspBody(BaseModel):
    name: Optional[str] = None
    base_url: Optional[str] = None
    enabled: Optional[bool] = None


class DspPanelsBody(BaseModel):
    panel_ids: List[int] = []


class DspSettingsBody(BaseModel):
    values: Dict[str, Any] = {}
    reset: List[str] = []  # کلیدهایی که باید به ارث‌بری از ساب مرکزی برگردند


class DspSSLBody(BaseModel):
    email: str
    enable: bool = True


@app.get("/api/dsub-profiles")
def api_dsp_list(admin=Depends(require_permission("settings"))):
    _dsp_guard(admin)
    import dedicated_sub as ds
    panels = [{"id": int(s["id"]), "name": s["name"], "panel_type": s["panel_type"],
               "profile_id": int(s["dsub_profile_id"]) if _row_get(s, "dsub_profile_id", None) else None}
              for s in db.get_panel_servers(True)]
    return {"central": {"base_url": ds.base_url(db), "enabled": bool(ds.is_enabled(db)), "master": ds.flag(db, "dsub_enabled")},
            "profiles": [_dsp_public(p) for p in ds.list_profiles(db)], "panels": panels}


@app.post("/api/dsub-profiles")
def api_dsp_create(body: DspBody, admin=Depends(require_permission("settings"))):
    _dsp_guard(admin)
    name = (body.name or "").strip()[:60]
    if not name:
        raise HTTPException(400, "نام ساب را وارد کن.")
    url = _dsp_clean_url(body.base_url or "")
    pid = db.dsp_create(name, url, bool(body.enabled) if body.enabled is not None else False)
    db.log_admin_action(admin["id"], "dsub_profile_create", f"ساب اختصاصی «{name}» ساخته شد ({url or 'بدون دامنه'})", "setting", f"dsub:{pid}")
    return {"ok": True, "id": pid}


@app.put("/api/dsub-profiles/{profile_id}")
def api_dsp_update(profile_id: int, body: DspBody, admin=Depends(require_permission("settings"))):
    _dsp_guard(admin)
    import dedicated_sub as ds
    prof = ds.get_profile(db, profile_id)
    if not prof:
        raise HTTPException(404, "ساب پیدا نشد.")
    fields: Dict[str, Any] = {}
    if body.name is not None:
        if not body.name.strip():
            raise HTTPException(400, "نام ساب خالی است.")
        fields["name"] = body.name.strip()[:60]
    if body.base_url is not None:
        new_url = _dsp_clean_url(body.base_url, profile_id)
        if new_url != prof["base_url"]:
            fields["base_url"] = new_url
            fields["ssl_status"] = ""
            if not new_url:
                fields["enabled"] = False
    if body.enabled is not None:
        if body.enabled and not (fields.get("base_url", prof["base_url"])):
            raise HTTPException(400, "برای روشن کردن ساب اول دامنه‌اش را تنظیم کن.")
        fields["enabled"] = bool(body.enabled)
    db.dsp_update(profile_id, **fields)
    db.log_admin_action(admin["id"], "dsub_profile_update", f"ساب اختصاصی «{prof['name']}» ویرایش شد", "setting", f"dsub:{profile_id}")
    return {"ok": True}


@app.delete("/api/dsub-profiles/{profile_id}")
def api_dsp_delete(profile_id: int, admin=Depends(require_permission("settings"))):
    _dsp_guard(admin)
    import dedicated_sub as ds
    prof = ds.get_profile(db, profile_id)
    if not prof:
        raise HTTPException(404, "ساب پیدا نشد.")
    db.dsp_delete(profile_id)
    db.log_admin_action(admin["id"], "dsub_profile_delete", f"ساب اختصاصی «{prof['name']}» حذف شد؛ پنل‌هایش به ساب مرکزی برگشتند", "setting", f"dsub:{profile_id}")
    return {"ok": True}


@app.put("/api/dsub-profiles/{profile_id}/panels")
def api_dsp_panels(profile_id: int, body: DspPanelsBody, admin=Depends(require_permission("settings"))):
    _dsp_guard(admin)
    import dedicated_sub as ds
    prof = ds.get_profile(db, profile_id)
    if not prof:
        raise HTTPException(404, "ساب پیدا نشد.")
    valid = {int(s["id"]) for s in db.get_panel_servers(True)}
    ids = [int(x) for x in body.panel_ids if int(x) in valid]
    db.dsp_set_panels(profile_id, ids)
    db.log_admin_action(admin["id"], "dsub_profile_panels", f"پنل‌های ساب «{prof['name']}»: {ids}", "setting", f"dsub:{profile_id}")
    return {"ok": True, "panel_ids": ids}


@app.get("/api/dsub-profiles/{profile_id}/settings")
def api_dsp_settings_get(profile_id: int, admin=Depends(require_permission("settings"))):
    _dsp_guard(admin)
    import dedicated_sub as ds
    prof = ds.get_profile(db, profile_id)
    if not prof:
        raise HTTPException(404, "ساب پیدا نشد.")
    return {"settings": ds.with_prefill(ds.all_settings(db, prof)), "central": ds.with_prefill(ds.all_settings(db)),
            "own_keys": sorted(k for k in (prof["settings"] or {}) if k in ds.PROFILE_SETTING_KEYS)}


@app.put("/api/dsub-profiles/{profile_id}/settings")
def api_dsp_settings_put(profile_id: int, body: DspSettingsBody, admin=Depends(require_permission("settings"))):
    _dsp_guard(admin)
    import dedicated_sub as ds
    prof = ds.get_profile(db, profile_id)
    if not prof:
        raise HTTPException(404, "ساب پیدا نشد.")
    clean: Dict[str, str] = {}
    for key, value in body.values.items():
        if key not in ds.PROFILE_SETTING_KEYS:
            continue
        value = "" if value is None else str(value)
        if key == "dsub_custom_template":
            err = ds.validate_custom_template(value)
            if err:
                raise HTTPException(400, err)
        if key in ("dsub_accent_color", "dsub_secondary_color") and value and not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            raise HTTPException(400, "رنگ نامعتبر است؛ کد HEX شش‌رقمی مثل #6366F1 لازم است.")
        if key in ("dsub_custom_btn_title", "dsub_custom_btn_url", "dsub_buttons"):
            err = ds.validate_custom_btn_value(key, value)
            if err:
                raise HTTPException(400, err)
            value = value.strip()
        if key != "dsub_custom_template" and len(value) > 420000:
            raise HTTPException(400, "مقدار بیش از حد بزرگ است.")
        value, _errs = ds.canonical_prefill(key, value)
        if _errs:
            raise HTTPException(400, "؛ ".join(_errs[:3]))
        clean[key] = value
    own = ds.merge_profile_settings(prof["settings"], clean, body.reset)
    db.dsp_set_settings(profile_id, own)
    db.log_admin_action(admin["id"], "dsub_profile_settings",
                        f"تنظیمات ساب «{prof['name']}» ذخیره شد ({len(clean)} تغییر، {len(body.reset)} بازگشت به مرکزی)",
                        "setting", f"dsub:{profile_id}")
    return {"ok": True}


def _dsp_priv(cmd: List[str]) -> List[str]:
    """روی سرور باید root باشیم؛ اگر نیستیم از sudo بدون رمز استفاده می‌کنیم."""
    if os.geteuid() == 0:
        return cmd
    sudo = shutil.which("sudo")
    if not sudo:
        raise HTTPException(400, "پنل وب با دسترسی root اجرا نمی‌شود و sudo هم نیست؛ SSL را با manage.sh بگیر.")
    return [sudo, "-n"] + cmd


def _dsp_run(cmd: List[str], timeout: int = 180, input_text: Optional[str] = None):
    return subprocess.run(_dsp_priv(cmd), capture_output=True, text=True, timeout=timeout, input=input_text)


@app.post("/api/dsub-profiles/{profile_id}/ssl")
async def api_dsp_ssl(profile_id: int, body: DspSSLBody, admin=Depends(require_permission("settings"))):
    """nginx server block برای دامنه‌ی ساب + گواهی SSL (certbot) و در صورت موفقیت روشن‌کردن همان ساب."""
    _dsp_guard(admin)
    import dedicated_sub as ds
    import socket
    prof = ds.get_profile(db, profile_id)
    if not prof:
        raise HTTPException(404, "ساب پیدا نشد.")
    domain = (urlparse(prof["base_url"]).hostname or "").lower()
    if not domain:
        raise HTTPException(400, "اول دامنه‌ی این ساب را ذخیره کن.")
    email = (body.email or "").strip()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise HTTPException(400, "ایمیل معتبر برای صدور گواهی وارد کن.")
    if not shutil.which("certbot") or not shutil.which("nginx"):
        raise HTTPException(400, "nginx/certbot روی سرور نصب نیست؛ اول سرور ساب اختصاصی را با manage.sh (گزینه ۳۷) نصب کن.")
    try:
        import config as _cfg
        port = int(getattr(_cfg, "DEDICATED_SUB_PORT", 8004))
    except Exception:
        port = 8004
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=2):
            pass
    except OSError:
        raise HTTPException(400, f"سرور ساب روی پورت {port} در حال اجرا نیست؛ اول آن را با manage.sh نصب/روشن کن.")
    try:
        await asyncio.to_thread(socket.getaddrinfo, domain, 80)
    except OSError:
        raise HTTPException(400, f"دامنه‌ی {domain} هنوز DNS ندارد؛ رکورد A آن را روی IP همین سرور بگذار و چند دقیقه بعد دوباره امتحان کن.")
    conf_path = f"/etc/nginx/sites-available/{domain}.conf"
    link_path = f"/etc/nginx/sites-enabled/{domain}.conf"
    exists = await asyncio.to_thread(_dsp_run, ["test", "-f", conf_path])
    if exists.returncode == 0:
        head = await asyncio.to_thread(_dsp_run, ["cat", conf_path])
        if _DSP_NGINX_MARK not in (head.stdout or ""):
            raise HTTPException(400, "برای این دامنه از قبل یک کانفیگ nginx وجود دارد که با این بخش ساخته نشده (مثلاً مینی‌اپ یا پنل)؛ دامنه‌ی دیگری انتخاب کن.")
    conf = f"""{_DSP_NGINX_MARK}
server {{
    listen 80;
    server_name {domain};
    client_max_body_size 1m;
    proxy_read_timeout 60s;
    proxy_send_timeout 60s;

    location / {{
        proxy_pass http://127.0.0.1:{port};
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
    }}
}}
"""
    out = ""
    try:
        w = await asyncio.to_thread(_dsp_run, ["tee", conf_path], 20, conf)
        if w.returncode != 0:
            raise HTTPException(500, "نوشتن کانفیگ nginx ناموفق بود: " + (w.stderr or "")[-500:])
        await asyncio.to_thread(_dsp_run, ["ln", "-sf", conf_path, link_path], 20)
        t = await asyncio.to_thread(_dsp_run, ["nginx", "-t"], 30)
        if t.returncode != 0:
            await asyncio.to_thread(_dsp_run, ["rm", "-f", link_path, conf_path], 20)
            raise HTTPException(500, "کانفیگ nginx خطا دارد:\n" + (t.stderr or "")[-800:])
        await asyncio.to_thread(_dsp_run, ["systemctl", "reload", "nginx"], 30)
        c = await asyncio.to_thread(_dsp_run, ["certbot", "--nginx", "-d", domain, "--non-interactive", "--agree-tos",
                                                "-m", email, "--redirect"], 180)
        out = ((c.stdout or "") + "\n" + (c.stderr or ""))[-4000:]
        if c.returncode != 0:
            raise HTTPException(502, "صدور گواهی ناموفق بود (DNS و باز بودن پورت ۸۰ را چک کن):\n" + out)
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "مهلت صدور گواهی تمام شد؛ بعداً دوباره امتحان کن.")
    await asyncio.to_thread(_ensure_ssl_autorenew_blocking)
    status = "issued " + datetime.utcnow().strftime("%Y-%m-%d")
    db.dsp_update(profile_id, ssl_status=status, enabled=True if body.enable else None)
    db.log_admin_action(admin["id"], "dsub_profile_ssl", f"SSL ساب «{prof['name']}» ({domain}) صادر شد", "setting", f"dsub:{profile_id}")
    return {"ok": True, "output": out, "enabled": bool(body.enable)}


def _sub_page_default_template_path() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sub_server", "sub_page.html")


@app.get("/api/settings/sub-page-template/default")
def api_sub_page_default_template(admin=Depends(require_permission("settings"))):
    """متن قالب پیش‌فرض صفحه‌ی ساب؛ نقطه‌ی شروع برای ساخت قالب اختصاصی."""
    with open(_sub_page_default_template_path(), "r", encoding="utf-8") as fh:
        return PlainTextResponse(fh.read())


_SUBTPL_CHUNK_MAX = 512 * 1024
_SUBTPL_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


@app.post("/api/settings/sub-page-template/chunk")
async def api_sub_page_template_chunk(
    upload_id: str = Form(...), index: int = Form(...), total: int = Form(...),
    profile_id: Optional[int] = Form(None), chunk: UploadFile = File(...),
    admin=Depends(require_permission("settings")),
):
    """آپلود تکه‌تکه‌ی قالب HTML ساب؛ با آخرین تکه، قالب اعتبارسنجی و ذخیره می‌شود."""
    import dedicated_sub as ds
    if not _SUBTPL_ID_RE.match(upload_id or ""):
        raise HTTPException(400, tr("شناسه‌ی آپلود نامعتبر است."))
    prof = None
    if profile_id:
        _dsp_guard(admin)
        prof = ds.get_profile(db, profile_id)
        if not prof:
            raise HTTPException(404, tr("ساب پیدا نشد."))
    data = await chunk.read(_SUBTPL_CHUNK_MAX + 1)
    if len(data) > _SUBTPL_CHUNK_MAX:
        raise HTTPException(400, tr("اندازه‌ی هر تکه بیش از حد مجاز است."))
    owner = f"{admin['id']}:{profile_id or 0}"
    done, text, err = ds.TEMPLATE_UPLOADS.add(owner, upload_id, index, total, data)
    if err:
        raise HTTPException(400, tr(err))
    if not done:
        return {"ok": True, "done": False}
    if prof:
        own = ds.merge_profile_settings(prof["settings"], {"dsub_custom_template": text})
        db.dsp_set_settings(profile_id, own)
        target = f"dsub:{profile_id}"
    else:
        db.set_setting("dsub_custom_template", text)
        target = "dsub_custom_template"
    db.log_admin_action(admin["id"], "setting_change", f"dsub_custom_template=<{len(text)} chars> (آپلود تکه‌ای - {admin['username']})", "setting", target)
    return {"ok": True, "done": True, "chars": len(text)}


@app.get("/api/settings/dsub-samples")
def api_dsub_samples(admin=Depends(get_current_admin)):
    import dedicated_sub as ds
    return ds.samples()


@app.get("/api/settings/sub-page-preview")
def api_sub_page_preview(profile: Optional[int] = Query(None), admin=Depends(require_permission("settings"))):
    """Render a safe, data-only mock of the subscription web page for the admin live preview."""
    import dedicated_sub as ds
    prof = ds.get_profile(db, profile) if profile and not admin["tenant"] else None
    settings = ds.all_settings(db, prof)
    template = ds.pick_template(settings)
    if template is None:
        with open(_sub_page_default_template_path(), "r", encoding="utf-8") as fh:
            template = fh.read()
    mock_cc = {
        "display_name": "سرویس نمونه", "username": "demo", "status": "active", "enabled": 1,
        "duration_days": 30, "created_at": datetime.utcnow().isoformat(),
        "expires_at": (datetime.utcnow()).isoformat(),
    }
    now = int(time.time())
    brand = (settings.get("dsub_brand") or db.get_setting("brand_name", "") or db.get_setting("shop_name", "")
             or "ShopVPN").strip()
    info = {"total": 50 * ds.GB, "upload": 2 * ds.GB, "download": 5 * ds.GB, "expire": now + 25 * 86400}
    # شکل واقعی خروجی ds.build_series: {'d': 12 بازه‌ی دوساعته, 'w': 7 روز, 'm': 30 روز} به GB
    series = {
        "d": [0.2, 0.4, 0.1, 0.0, 0.3, 0.6, 0.9, 0.5, 0.7, 1.1, 0.8, 0.4],
        "w": [1.2, 1.8, 2.1, 2.7, 3.4, 4.1, 5.0],
        "m": [round(0.3 + (i % 7) * 0.35 + i * 0.04, 2) for i in range(30)],
    }
    data = ds.build_page_data(mock_cc, info, [
        "vless://00000000-0000-0000-0000-000000000000@example.com:443?security=tls&type=tcp#🇩🇪%20Demo",
        "vmess://demo#🇳🇱%20Backup",
    ], settings, brand, "https://example.com/s/demo", series, now)
    data["live"] = True
    nonce = secrets.token_urlsafe(12)
    rendered = ds.render_page_html(template, data, "پیش‌نمایش صفحه لینک ساب", nonce)
    csp = ("default-src 'none'; script-src 'nonce-%s'; style-src 'unsafe-inline' https://fonts.googleapis.com; "
           "font-src https://fonts.gstatic.com; img-src 'self' data: https:; connect-src 'none'; "
           "frame-ancestors 'self'; base-uri 'none'; form-action 'none'" % nonce)
    return HTMLResponse(rendered, headers={
        "content-security-policy": csp, "cache-control": "no-store", "referrer-policy": "no-referrer",
        "x-content-type-options": "nosniff", "x-robots-tag": "noindex, nofollow",
    })


class SettingBody(BaseModel):
    key: str
    value: str


@app.post("/api/settings")
def api_set_setting(body: SettingBody, admin=Depends(require_permission("settings"))):
    if body.key == "dsub_custom_template":
        import dedicated_sub as _ds
        _err = _ds.validate_custom_template(body.value)
        if _err:
            raise HTTPException(400, _err)
    if body.key in ("dsub_custom_btn_title", "dsub_custom_btn_url", "dsub_buttons"):
        import dedicated_sub as _ds
        _err = _ds.validate_custom_btn_value(body.key, body.value)
        if _err:
            raise HTTPException(400, _err)
        body.value = (body.value or "").strip()
    if body.key == "netmap_locations" and (body.value or "").strip():
        import json as _json
        try:
            _data = _json.loads(body.value)
            assert isinstance(_data, list)
            for _o in _data:
                float(_o["lat"]); float(_o["lon"])
                if not (_o.get("product_ids") or _o.get("match")):
                    raise ValueError("product_ids")
        except Exception:
            raise HTTPException(400, "فرمت JSON نامعتبر است: لیستی از آبجکت‌ها با lat و lon و (product_ids یا match) لازم است")
    if body.key == "phone_verify_countries" and (body.value or "").strip():
        import json as _json
        try:
            _data = _json.loads(body.value)
            assert isinstance(_data, list)
            for _o in _data:
                assert isinstance(_o, dict) and str(_o.get("p", "")).isdigit() and str(_o.get("n", "")).strip()
        except Exception:
            raise HTTPException(400, "فرمت نامعتبر است: هر کشور باید پیش‌شماره‌ی عددی و نام داشته باشد")
    if body.key in ("dsub_faq", "dsub_custom_apps", "dsub_apps_rec", "dsub_main_apps"):
        import dedicated_sub as _ds
        body.value, _errs = _ds.canonical_prefill(body.key, body.value)
        if _errs:
            raise HTTPException(400, "؛ ".join(_errs[:3]))
    _tpl_default = _delivery_tpl_default(body.key)
    if _tpl_default is not None:
        if len(body.value or "") > 3500:
            raise HTTPException(400, tr("قالب تحویل نمی‌تواند بیشتر از ۳۵۰۰ نویسه باشد."))
        # متن برابر با پیش‌فرض = «خالی» (همان پیام پیش‌فرض ربات با QR و تقسیم خودکار لینک‌ها)
        if (body.value or "").strip().replace("\r\n", "\n") == _tpl_default.strip():
            body.value = ""
    db.set_setting(body.key, body.value)
    _logged = f"<{len(body.value)} chars>" if body.key == "dsub_custom_template" else body.value
    db.log_admin_action(admin["id"], "setting_change", f"{body.key}={_logged} (پنل وب - {admin['username']})", "setting", body.key)
    return {"ok": True}


class ExtraSettingsBody(BaseModel):
    values: Dict[str, Any]


@app.get("/api/settings/extra")
def api_get_extra_settings(admin=Depends(require_permission("settings"))):
    return {
        "groups": extra_settings_schema.groups_for("web", db),
        "values": extra_settings_schema.load_values(db, "web"),
    }


@app.post("/api/settings/extra")
def api_set_extra_settings(body: ExtraSettingsBody, admin=Depends(require_permission("settings"))):
    try:
        changed = extra_settings_schema.save_values(db, "web", body.values)
    except extra_settings_schema.SettingsValidationError as e:
        raise HTTPException(400, detail=str(e))
    # فقط نام کلیدها لاگ می‌شود؛ مقدار (مخصوصاً رمزها/کلیدها) هرگز.
    db.log_admin_action(admin["id"], "setting_change",
                        f"extra settings: {', '.join(changed)} (پنل وب - {admin['username']})",
                        "setting", "extra")
    resp = {"ok": True, "changed": changed}
    if bot_profile.has_profile_keys(changed):
        # اعمال روی تلگرام با توکن همین مستأجر؛ خطای تلگرام ذخیره را خراب نمی‌کند.
        resp["profile"] = bot_profile.apply_profile_sync(_bot_token(), db)
    return resp


# ---- پس‌زمینه‌ی QR (همان فایل مشترک qr_background.png که بات هم استفاده می‌کند) ----
def _qr_bg_status():
    import config_delivery as _cd
    return {"has": _cd.has_qr_background(), "enabled": _cd.qr_background_enabled(db)}


@app.get("/api/settings/qr-background")
def api_get_qr_background(admin=Depends(require_permission("settings"))):
    return _qr_bg_status()


@app.get("/api/settings/qr-background/preview")
def api_qr_background_preview(admin=Depends(require_permission("settings"))):
    import config_delivery as _cd
    if not _cd.has_qr_background():
        raise HTTPException(404, tr("هنوز تصویر پس‌زمینه‌ای آپلود نشده است."))
    png = _cd.build_qr_bytes("https://t.me/", db=db)
    return {"image": "data:image/png;base64," + base64.b64encode(png).decode("ascii")}


@app.post("/api/settings/qr-background")
async def api_set_qr_background(photo: UploadFile = File(...), admin=Depends(require_permission("settings"))):
    import config_delivery as _cd
    if not photo.content_type or not photo.content_type.startswith("image/"):
        raise HTTPException(400, tr("فقط فایل تصویری مجاز است."))
    content = await photo.read(_cd.QR_BACKGROUND_MAX_BYTES + 1)
    try:
        await asyncio.to_thread(_cd.save_qr_background_bytes, content)
    except ValueError as e:
        raise HTTPException(400, str(e))
    db.set_setting("qr_background_enabled", "1")
    db.log_admin_action(admin["id"], "qr_background_change",
                        f"تصویر پس‌زمینه‌ی QR تغییر کرد (پنل وب - {admin['username']})")
    return _qr_bg_status()


@app.delete("/api/settings/qr-background")
def api_delete_qr_background(admin=Depends(require_permission("settings"))):
    import config_delivery as _cd
    _cd.remove_qr_background()
    db.log_admin_action(admin["id"], "qr_background_remove",
                        f"تصویر پس‌زمینه‌ی QR حذف شد (پنل وب - {admin['username']})")
    return _qr_bg_status()


# ---- تصویر پیام دعوت رفرال (فایل مشترک با ربات؛ referral_image.py) ----
@app.get("/api/settings/referral-image")
def api_get_referral_image(admin=Depends(require_permission("settings"))):
    import referral_image as _ri
    if not _ri.has_image():
        return {"has": False, "image": None}
    return {"has": True, "image": "data:image/jpeg;base64," + base64.b64encode(_ri.read_image()).decode("ascii")}


@app.post("/api/settings/referral-image")
async def api_set_referral_image(photo: UploadFile = File(...), admin=Depends(require_permission("settings"))):
    import referral_image as _ri
    if not photo.content_type or not photo.content_type.startswith("image/"):
        raise HTTPException(400, tr("فقط فایل تصویری مجاز است."))
    content = await photo.read(_ri.MAX_BYTES + 1)
    try:
        await asyncio.to_thread(_ri.save_image_bytes, content)
    except ValueError as e:
        raise HTTPException(400, str(e))
    db.log_admin_action(admin["id"], "referral_image_change",
                        f"تصویر پیام دعوت رفرال تغییر کرد (پنل وب - {admin['username']})")
    return {"has": True, "image": "data:image/jpeg;base64," + base64.b64encode(_ri.read_image()).decode("ascii")}


@app.delete("/api/settings/referral-image")
def api_delete_referral_image(admin=Depends(require_permission("settings"))):
    import referral_image as _ri
    _ri.remove_image()
    db.log_admin_action(admin["id"], "referral_image_remove",
                        f"تصویر پیام دعوت رفرال حذف شد (پنل وب - {admin['username']})")
    return {"has": False, "image": None}


# قابلیت ۵۰: «متن‌های ربات» - رجیستری کامل (کاربر + ادمین) که با اسکن خودکار
# کد ساخته می‌شود (نگاه کن: text_scanner.py، Database.list_text_registry).
@app.get("/api/texts")
def api_list_texts(search: str = "", admin=Depends(require_permission("settings"))):
    return {"items": db.list_text_registry(search)}


class TextSetBody(BaseModel):
    key: str
    value: str


@app.post("/api/texts")
def api_set_text(body: TextSetBody, admin=Depends(require_permission("settings"))):
    db.set_text(body.key, body.value)
    db.log_admin_action(
        admin["id"], "setting_change", f"ویرایش متن ربات: {body.key} (پنل وب - {admin['username']})",
        "bot_text", body.key,
    )
    return {"ok": True}


class TextResetBody(BaseModel):
    key: str


@app.post("/api/texts/reset")
def api_reset_text(body: TextResetBody, admin=Depends(require_permission("settings"))):
    db.reset_text(body.key)
    db.log_admin_action(
        admin["id"], "setting_change", f"بازگردانی متن ربات به پیش‌فرض: {body.key} (پنل وب - {admin['username']})",
        "bot_text", body.key,
    )
    return {"ok": True}


# --------------------------------------------------- درگاه‌های پرداخت سفارشی/پویا -----
# هر API پرداختی که ادمین بخواهد (بدون نوشتن کد) از همین‌جا وصل می‌شود؛ خودِ
# فاکتور/چک‌اوت مشتری از داخل مینی‌اپ تلگرام انجام می‌شود (این پنل فقط تنظیمات
# را می‌سازد که هر دو سرویس، روی همان دیتابیس تننت، به‌اشتراک می‌گذارند).

def _gw_load(gateway_id: int = None, gateway_key: str = None):
    row = db.get_custom_gateway(gateway_id) if gateway_id else db.get_custom_gateway_by_key(gateway_key)
    if not row:
        raise HTTPException(status_code=404, detail=tr("این درگاه پیدا نشد."))
    try:
        config = json.loads(row["config_json"])
    except Exception:
        config = {}
    return row, config


def _gw_mask(row, config: dict) -> dict:
    creds = dict(config.get("credentials") or {})
    masked_creds = {}
    field_meta = {f.get("name"): f for f in (config.get("credential_fields") or [])}
    for k, v in creds.items():
        is_secret = field_meta.get(k, {}).get("secret", True)
        if is_secret and v:
            v = f"...{str(v)[-4:]}" if len(str(v)) > 4 else "•••"
        masked_creds[k] = v
    out_config = dict(config)
    out_config["credentials"] = masked_creds
    return {
        "id": row["id"], "key": row["gateway_key"], "name": row["name"],
        "enabled": bool(row["enabled"]), "config": out_config,
        # حداقل مبلغ مجاز واریز با این درگاه (تومان). 0 یعنی بدون محدودیت؛
        # همان چیزی که بات و مینی‌اپ هر دو موقع چک‌اوت اعمالش می‌کنند.
        "min_amount": int(row["min_amount"] or 0) if "min_amount" in row.keys() else 0,
        "created_at": row["created_at"], "updated_at": row["updated_at"],
    }


class CustomGatewayIn(BaseModel):
    key: str
    name: str
    enabled: bool = False
    config: dict
    min_amount: int = 0


@app.get("/api/gateways")
def api_list_gateways(admin=Depends(require_permission("settings"))):
    rows = db.list_custom_gateways()
    out = []
    for row in rows:
        try:
            config = json.loads(row["config_json"])
        except Exception:
            config = {}
        out.append(_gw_mask(row, config))
    return out


@app.get("/api/gateways/{gateway_id}")
def api_get_gateway(gateway_id: int, admin=Depends(require_permission("settings"))):
    row, config = _gw_load(gateway_id=gateway_id)
    return _gw_mask(row, config)


@app.post("/api/gateways")
def api_create_gateway(body: CustomGatewayIn, admin=Depends(require_permission("settings"))):
    key = "".join(ch for ch in body.key.strip().lower() if ch.isalnum() or ch in ("-", "_"))
    if not key:
        raise HTTPException(status_code=400, detail=tr("کلید درگاه نامعتبر است (فقط حروف/عدد انگلیسی، - و _)."))
    if db.get_custom_gateway_by_key(key):
        raise HTTPException(status_code=400, detail=tr("درگاهی با همین کلید قبلاً ثبت شده."))
    gateway_id = db.create_custom_gateway(key, body.name.strip() or key, body.config, body.enabled, max(0, body.min_amount or 0))
    db.log_admin_action(admin["id"], "custom_gateway_create", f"درگاه سفارشی «{body.name}» ({key}) اضافه شد (پنل وب - {admin['username']}).")
    row, config = _gw_load(gateway_id=gateway_id)
    return _gw_mask(row, config)


@app.put("/api/gateways/{gateway_id}")
def api_update_gateway(gateway_id: int, body: CustomGatewayIn, admin=Depends(require_permission("settings"))):
    row, existing_config = _gw_load(gateway_id=gateway_id)

    # مقادیر محرمانه‌ای که ادمین در فرم دست‌نخورده گذاشته (ماسک‌شده نمایش داده شده بودند)
    # با «...abcd» شروع می‌شوند؛ با مقدار واقعی قبلی جایگزین می‌شوند تا رمز از بین نرود.
    new_creds = dict((body.config or {}).get("credentials") or {})
    old_creds = dict(existing_config.get("credentials") or {})
    for k, v in list(new_creds.items()):
        if isinstance(v, str) and (v.startswith("...") or v == "•••") and k in old_creds:
            new_creds[k] = old_creds[k]
    body.config["credentials"] = new_creds

    db.update_custom_gateway(gateway_id, name=body.name.strip() or row["name"], config=body.config,
                              enabled=body.enabled, min_amount=max(0, body.min_amount or 0))
    db.log_admin_action(admin["id"], "custom_gateway_update", f"درگاه سفارشی «{row['name']}» ویرایش شد (پنل وب - {admin['username']}).")
    row, config = _gw_load(gateway_id=gateway_id)
    return _gw_mask(row, config)


@app.delete("/api/gateways/{gateway_id}")
def api_delete_gateway(gateway_id: int, admin=Depends(require_permission("settings"))):
    row, _ = _gw_load(gateway_id=gateway_id)
    db.delete_custom_gateway(gateway_id)
    db.log_admin_action(admin["id"], "custom_gateway_delete", f"درگاه سفارشی «{row['name']}» حذف شد (پنل وب - {admin['username']}).")
    return {"ok": True}


@app.post("/api/gateways/{gateway_id}/toggle")
def api_toggle_gateway(gateway_id: int, admin=Depends(require_permission("settings"))):
    """فعال/غیرفعال‌کردن سریع یک درگاه سفارشی بدون نیاز به ارسال کل config
    (برای اپ موبایل - جایی که فقط کلید enabled باید عوض شود)."""
    row, _ = _gw_load(gateway_id=gateway_id)
    db.update_custom_gateway(gateway_id, enabled=not bool(row["enabled"]))
    db.log_admin_action(admin["id"], "custom_gateway_toggle",
                         f"درگاه سفارشی «{row['name']}» {'فعال' if not row['enabled'] else 'غیرفعال'} شد (پنل وب - {admin['username']}).",
                         "gateway", gateway_id)
    return {"ok": True}


@app.get("/api/payment-methods")
def api_payment_methods(admin=Depends(require_any_permission("settings", "catalog"))):
    """کاتالوگ کامل روش‌های پرداخت (داخلی + درگاه‌های سفارشی) به‌همراه حداقل
    مبلغ هرکدام؛ منبع همان db.get_payment_methods_catalog است که بات و
    مینی‌اپ هم موقع چک‌اوت از آن می‌خوانند - برای نمایش/ویرایش یک‌جا در پنل."""
    return db.get_payment_methods_catalog()


@app.get("/api/wallet/payment-methods")
def api_get_wallet_payment_methods(admin=Depends(require_any_permission("settings", "catalog"))):
    """None/[] یعنی «همه‌ی روش‌ها مجازند» (بدون محدودیت). دقیقاً معادل
    /api/products/{id}/payment-methods اما مستقل از محصول - فقط روی
    شارژ کیف پول اثر دارد."""
    return {"allowed": db.get_wallet_topup_payment_methods()}


class WalletPaymentMethodsBody(BaseModel):
    methods: Optional[List[str]] = None


@app.post("/api/wallet/payment-methods")
def api_set_wallet_payment_methods(body: WalletPaymentMethodsBody,
                                    admin=Depends(require_permission("settings"))):
    """محدودسازی این‌که شارژ کیف پول با کدام روش‌های پرداخت (کارت/آبان‌گیت‌وی/
    کریپتو/بلوپال/نوآپی/درگاه سفارشی) ممکن باشد. methods=null یا [] یعنی حذف
    محدودیت (همه‌ی روش‌های فعال مجازند) - دقیقاً همان چیزی که بات از منوی
    خودش می‌سازد."""
    db.set_wallet_topup_payment_methods(body.methods or None)
    db.log_admin_action(admin["id"], "wallet_payment_methods",
                         f"{body.methods or 'همه'} (پنل وب - {admin['username']})",
                         "setting", "wallet_topup_payment_methods")
    return {"ok": True}


class PaymentMethodMinAmountBody(BaseModel):
    min_amount: int = 0


@app.post("/api/payment-methods/{method_key}/min-amount")
def api_set_payment_method_min_amount(method_key: str, body: PaymentMethodMinAmountBody,
                                       admin=Depends(require_permission("settings"))):
    """تعیین حداقل مبلغ مجاز برای یک روش پرداخت داخلی (card/abangateway/crypto)
    یا یک درگاه سفارشی (کلید 'custom:<key>'). همان تنظیمی که بات از داخل
    منوی خودش می‌سازد؛ اینجا معادل وب آن است."""
    value = max(0, body.min_amount or 0)
    if method_key.startswith("custom:"):
        gw = db.get_custom_gateway_by_key(method_key.split(":", 1)[1])
        if not gw:
            raise HTTPException(status_code=404, detail=tr("این درگاه پیدا نشد."))
        db.update_custom_gateway(gw["id"], min_amount=value)
    else:
        db.set_setting(f"min_amount_{method_key}", str(value))
    db.log_admin_action(admin["id"], "payment_method_min_amount",
                         f"{method_key}={value} (پنل وب - {admin['username']})", "setting", method_key)
    return {"ok": True}


class PaymentMethodPushBody(BaseModel):
    enabled: bool


@app.post("/api/payment-methods/{method_key}/push")
def api_set_payment_method_push(method_key: str, body: PaymentMethodPushBody,
                                 admin=Depends(require_permission("settings"))):
    """روشن/خاموش‌کردن پوش نوتیف ادمین برای یک روش پرداخت (داخلی یا
    درگاه سفارشی با کلید 'custom:<key>') - مستقل از بقیه‌ی روش‌ها."""
    if method_key.startswith("custom:") and not db.get_custom_gateway_by_key(method_key.split(":", 1)[1]):
        raise HTTPException(status_code=404, detail=tr("این درگاه پیدا نشد."))
    db.set_payment_method_push_enabled(method_key, body.enabled)
    db.log_admin_action(admin["id"], "payment_method_push",
                         f"{method_key} push={'on' if body.enabled else 'off'} (پنل وب - {admin['username']})",
                         "setting", method_key)
    return {"ok": True}


class PaymentMethodNotifyTimeoutBody(BaseModel):
    minutes: int = 0


@app.post("/api/payment-methods/{method_key}/notify-timeout")
def api_set_payment_method_notify_timeout(method_key: str, body: PaymentMethodNotifyTimeoutBody,
                                           admin=Depends(require_permission("settings"))):
    """مهلت (دقیقه) برای درگاه‌های «تایید آنی»: اگر فاکتور بیش از این مدت هنوز
    تایید نشده باشد، یک پوش «معطل‌مانده» جدا برای ادمین می‌رود. صفر یعنی خاموش."""
    if method_key.startswith("custom:") and not db.get_custom_gateway_by_key(method_key.split(":", 1)[1]):
        raise HTTPException(status_code=404, detail=tr("این درگاه پیدا نشد."))
    minutes = max(0, int(body.minutes or 0))
    db.set_payment_method_notify_timeout(method_key, minutes)
    db.log_admin_action(admin["id"], "payment_method_notify_timeout",
                         f"{method_key} timeout={minutes}m (پنل وب - {admin['username']})",
                         "setting", method_key)
    return {"ok": True}


class CustomGatewayTestRequest(BaseModel):
    amount_toman: int = 1000


@app.post("/api/gateways/{gateway_id}/test")
async def api_test_gateway(gateway_id: int, body: CustomGatewayTestRequest, admin=Depends(require_permission("settings"))):
    """یک فاکتور واقعی آزمایشی می‌سازد تا قبل از فعال‌کردن درگاه برای مشتری‌ها، مطمئن
    شوی URL/هدر/بدنه و مسیرهای پاسخ درست تنظیم شده‌اند. توجه: چون این یک درخواست واقعی
    به API درگاه است، ممکن است یک فاکتور واقعی نزد آن درگاه بسازد."""
    row, config = _gw_load(gateway_id=gateway_id)
    if not _runtime_api_base_url():
        return {"success": False, "error": tr("آدرس مینی‌اپ (MINIAPP_URL) روی سرور تنظیم نشده است.")}
    try:
        computed = await custom_gateway_payment.compute_send_amount(db, config, body.amount_toman)
    except custom_gateway_payment.CustomGatewayPaymentError as e:
        return {"success": False, "error": str(e)}
    gw = payment_engine.GenericGateway(config)
    tenant = _current_tenant.get()
    our_ref = f"test-{gateway_id}-{int(time.time())}"
    try:
        result = await gw.create_invoice(
            amount=computed["amount"], amount_toman=body.amount_toman,
            order_id=our_ref, currency=computed["currency"], description="تست اتصال درگاه",
            tenant_id=tenant.slug or "main",
            callback_url=f"{_runtime_api_base_url()}/api/pay/custom/{row['gateway_key']}/return?b={tenant.slug}&txn={our_ref}",
            webhook_url=f"{_runtime_api_base_url()}/api/webhooks/custom/{row['gateway_key']}?b={tenant.slug}",
        )
    except payment_engine.PaymentEngineError as e:
        return {"success": False, "error": str(e)}
    return {
        "success": True, "invoice_url": result.get("invoice_url"), "txn_id": result.get("txn_id"),
        "sent_amount": computed["amount"], "sent_currency": computed["currency"],
    }


# ------------------------------------- کارت‌به‌کارت با تایید خودکار (پیامک بانک) -----
# اپ اندروید BankSmsForwarder پیامک بانک را می‌خواند و به وب‌هوک زیر می‌فرستد؛
# چون مبلغ هر فاکتور یکتاست (مبلغ اصلی + چند رقم آخر تصادفی)، حتی با هزاران
# پرداخت هم‌زمان هم تشخیص فاکتورِ مربوطه بدون ابهام است.

class CardToCardCardIn(BaseModel):
    card_number: str
    holder_name: str = ""
    bank_name: str = ""
    sort_order: int = 0


def _clean_card_number(raw: str) -> str:
    number = re.sub(r"\D", "", raw or "")
    if len(number) != 16:
        raise HTTPException(status_code=400, detail=tr("شماره کارت باید ۱۶ رقم باشد."))
    return number


@app.get("/api/card-to-card/cards")
def api_list_c2c_cards(admin=Depends(require_permission("settings"))):
    return [dict(r) for r in db.list_card_to_card_cards()]


@app.post("/api/card-to-card/cards")
def api_create_c2c_card(body: CardToCardCardIn, admin=Depends(require_permission("settings"))):
    number = _clean_card_number(body.card_number)
    card_id = db.create_card_to_card_card(number, body.holder_name.strip(), body.bank_name.strip(), body.sort_order)
    db.log_admin_action(admin["id"], "card_to_card_card_create",
                         f"کارت با ۴ رقم آخر {number[-4:]} اضافه شد (پنل وب - {admin['username']}).")
    return dict(db.get_card_to_card_card(card_id))


@app.put("/api/card-to-card/cards/{card_id}")
def api_update_c2c_card(card_id: int, body: CardToCardCardIn, admin=Depends(require_permission("settings"))):
    if not db.get_card_to_card_card(card_id):
        raise HTTPException(status_code=404, detail=tr("این کارت پیدا نشد."))
    number = _clean_card_number(body.card_number)
    db.update_card_to_card_card(card_id, card_number=number, holder_name=body.holder_name.strip(),
                                 bank_name=body.bank_name.strip(), sort_order=body.sort_order)
    db.log_admin_action(admin["id"], "card_to_card_card_update",
                         f"کارت #{card_id} ویرایش شد (پنل وب - {admin['username']}).")
    return dict(db.get_card_to_card_card(card_id))


@app.post("/api/card-to-card/cards/{card_id}/toggle")
def api_toggle_c2c_card(card_id: int, admin=Depends(require_permission("settings"))):
    if not db.get_card_to_card_card(card_id):
        raise HTTPException(status_code=404, detail=tr("این کارت پیدا نشد."))
    db.toggle_card_to_card_card(card_id)
    return {"ok": True}


@app.delete("/api/card-to-card/cards/{card_id}")
def api_delete_c2c_card(card_id: int, admin=Depends(require_permission("settings"))):
    if not db.get_card_to_card_card(card_id):
        raise HTTPException(status_code=404, detail=tr("این کارت پیدا نشد."))
    db.delete_card_to_card_card(card_id)
    db.log_admin_action(admin["id"], "card_to_card_card_delete",
                         f"کارت #{card_id} حذف شد (پنل وب - {admin['username']}).")
    return {"ok": True}


@app.get("/api/settings/card-to-card")
def api_get_c2c_webhook_info(admin=Depends(require_permission("settings"))):
    """فقط اطلاعات وب‌هوک (که فیلد ساده‌ی تنظیمات نیست) را برمی‌گرداند؛ فعال‌بودن/مهلت/
    تعداد رقم/واحد مبلغ/حداقل مبلغ مثل بقیه‌ی تنظیمات پرداخت از همان اندپوینت عمومی
    /api/settings ذخیره و خوانده می‌شوند (تا همه‌ی روش‌های پرداخت یک‌جا مدیریت شوند)."""
    tenant = _current_tenant.get()
    token = db.get_setting("card_to_card_sms_webhook_token", "")
    return {
        "webhook_token_set": bool(token),
        "webhook_url": (f"{_runtime_api_base_url()}/api/webhooks/sms-forwarder?b={tenant.slug}"
                        if _runtime_api_base_url() else None),
    }


@app.post("/api/settings/card-to-card/regenerate-token")
def api_regen_c2c_token(admin=Depends(require_permission("settings"))):
    token = secrets.token_hex(24)
    db.set_setting("card_to_card_sms_webhook_token", token)
    db.log_admin_action(admin["id"], "card_to_card_token_regen",
                         f"توکن وب‌هوک کارت‌به‌کارت بازتولید شد (پنل وب - {admin['username']}).")
    return {"webhook_token": token}


@app.get("/api/card-to-card/invoices")
def api_list_c2c_invoices(status: Optional[str] = None, admin=Depends(require_permission("orders"))):
    return [dict(r) for r in db.list_card_to_card_invoices(status=status)]


# ------------------------------------------------------------- تنظیمات کامل فروش -----
# این بخش‌ها قبلاً فقط از داخل ربات یا مینی‌اپ قابل تنظیم بودند و در پنل وب
# مستقل اصلاً وجود نداشتند (رفرال، گردونه‌شانس، کریپتو، یادآوری تمدید/حجم،
# کانفیگ تست، عضویت اجباری کانال، هشدار موجودی، بنرها). این‌جا برای هماهنگی
# کامل با ربات و مینی‌اپ اضافه شده‌اند.


class ReferralSettingsBody(BaseModel):
    enabled: bool
    percent: int
    commission_max_count: int = 0
    free_config_enabled: bool = False
    free_config_threshold: int = 10
    free_config_product_id: Optional[int] = None
    invite_bonus_enabled: bool = False
    invite_bonus_amount: int = 0
    invite_bonus_max_count: int = 0


@app.get("/api/settings/referral")
def api_get_referral_settings(admin=Depends(require_permission("settings"))):
    fc_product_id = db.get_setting("referral_free_config_product_id", "") or ""
    return {
        "enabled": db.get_setting("referral_enabled", "1") == "1",
        "percent": int(db.get_setting("referral_percent", "10") or 0),
        "commission_max_count": int(db.get_setting("referral_commission_max_count", "0") or 0),
        "free_config_enabled": db.get_setting("referral_free_config_enabled", "0") == "1",
        "free_config_threshold": int(db.get_setting("referral_free_config_threshold", "10") or 0),
        "free_config_product_id": int(fc_product_id) if fc_product_id else None,
        "invite_bonus_enabled": db.get_setting("referral_invite_bonus_enabled", "0") == "1",
        "invite_bonus_amount": int(db.get_setting("referral_invite_bonus_amount", "0") or 0),
        "invite_bonus_max_count": int(db.get_setting("referral_invite_bonus_max_count", "0") or 0),
    }


@app.post("/api/settings/referral")
def api_set_referral_settings(body: ReferralSettingsBody, admin=Depends(require_permission("settings"))):
    if body.percent < 0 or body.percent > 100:
        raise HTTPException(400, tr("درصد باید بین ۰ تا ۱۰۰ باشد."))
    if body.commission_max_count < 0:
        raise HTTPException(400, tr("سقف تعداد نفرات نمی‌تواند منفی باشد."))
    if body.free_config_threshold < 0 or body.invite_bonus_amount < 0 or body.invite_bonus_max_count < 0:
        raise HTTPException(400, tr("مقادیر عددی نمی‌توانند منفی باشند."))

    product = None
    if body.free_config_product_id:
        product = db.get_product(body.free_config_product_id)
        if not product:
            raise HTTPException(400, tr("محصول جایزه یافت نشد."))
        if not product["is_auto_provision"] or not product["provision_server_id"]:
            raise HTTPException(400, tr("محصول جایزه باید «تحویل خودکار» داشته باشد و به یک پنل وصل باشد."))
    if body.free_config_enabled and (not body.free_config_product_id or body.free_config_threshold < 1):
        raise HTTPException(400, tr("برای فعال‌سازی کانفیگ رایگان، محصول جایزه و آستانه‌ی معتبر (حداقل ۱) لازم است."))
    if body.invite_bonus_enabled and body.invite_bonus_amount <= 0:
        raise HTTPException(400, tr("برای فعال‌سازی شارژ به‌ازای دعوت، مبلغ باید بزرگ‌تر از صفر باشد."))

    db.set_setting("referral_enabled", "1" if body.enabled else "0")
    db.set_setting("referral_percent", str(body.percent))
    db.set_setting("referral_commission_max_count", str(body.commission_max_count))
    db.set_setting("referral_free_config_enabled", "1" if body.free_config_enabled else "0")
    db.set_setting("referral_free_config_threshold", str(body.free_config_threshold))
    db.set_setting("referral_free_config_product_id", str(body.free_config_product_id) if body.free_config_product_id else "")
    db.set_setting("referral_invite_bonus_enabled", "1" if body.invite_bonus_enabled else "0")
    db.set_setting("referral_invite_bonus_amount", str(body.invite_bonus_amount))
    db.set_setting("referral_invite_bonus_max_count", str(body.invite_bonus_max_count))
    if body.enabled or body.free_config_enabled or body.invite_bonus_enabled:
        db.set_setting("referral_button_enabled", "1")
    db.log_admin_action(admin["id"], "setting_change", f"referral settings (پنل وب - {admin['username']})", "setting", "referral")
    return {"ok": True}


# ------------------------------------------------------- هشدار زیرمجموعه‌گیری فیک -----
# تشخیص صرفاً بر رفتار حساب‌ها (نه IP/دستگاه که تلگرام نمی‌دهد) - دعوت انبوه در
# یک بازه‌ی کوتاه یا نرخ بالای زیرمجموعه‌های بی‌خرید. بررسی خودِ پیام هر دعوت تازه
# در handlers_user.cmd_start انجام می‌شود؛ این بخش فقط تنظیمات و لیست/رفع فلگ‌ها را
# در پنل وب در اختیار ادمین می‌گذارد.

class ReferralFraudSettingsBody(BaseModel):
    detection_enabled: bool
    burst_count: int
    burst_minutes: int
    min_invites: int
    zero_purchase_ratio: int
    auto_suspend: bool


@app.get("/api/settings/referral-fraud")
def api_get_referral_fraud_settings(admin=Depends(require_permission("settings"))):
    return {
        "detection_enabled": db.get_setting("referral_fraud_detection_enabled", "1") == "1",
        "burst_count": int(db.get_setting("referral_fraud_burst_count", "5") or 0),
        "burst_minutes": int(db.get_setting("referral_fraud_burst_minutes", "60") or 0),
        "min_invites": int(db.get_setting("referral_fraud_min_invites", "5") or 0),
        "zero_purchase_ratio": int(db.get_setting("referral_fraud_zero_purchase_ratio", "80") or 0),
        "auto_suspend": db.get_setting("referral_fraud_auto_suspend", "1") == "1",
    }


@app.post("/api/settings/referral-fraud")
def api_set_referral_fraud_settings(body: ReferralFraudSettingsBody, admin=Depends(require_permission("settings"))):
    if body.burst_count < 1 or body.min_invites < 1:
        raise HTTPException(400, tr("تعداد دعوت انبوه و حداقل تعداد دعوت باید حداقل ۱ باشند."))
    if body.burst_minutes < 1:
        raise HTTPException(400, tr("بازه‌ی زمانی دعوت انبوه باید حداقل ۱ دقیقه باشد."))
    if body.zero_purchase_ratio < 1 or body.zero_purchase_ratio > 100:
        raise HTTPException(400, tr("درصد نرخ بی‌خریدی باید بین ۱ تا ۱۰۰ باشد."))

    db.set_setting("referral_fraud_detection_enabled", "1" if body.detection_enabled else "0")
    db.set_setting("referral_fraud_burst_count", str(body.burst_count))
    db.set_setting("referral_fraud_burst_minutes", str(body.burst_minutes))
    db.set_setting("referral_fraud_min_invites", str(body.min_invites))
    db.set_setting("referral_fraud_zero_purchase_ratio", str(body.zero_purchase_ratio))
    db.set_setting("referral_fraud_auto_suspend", "1" if body.auto_suspend else "0")
    db.log_admin_action(admin["id"], "setting_change", f"referral fraud settings (پنل وب - {admin['username']})", "setting", "referral_fraud")
    return {"ok": True}


@app.get("/api/referral-fraud/flags")
def api_list_referral_fraud_flags(resolved: bool = False, admin=Depends(require_permission("users"))):
    rows = rows_to_list(db.list_referral_fraud_flags(resolved=resolved))
    return {"items": rows}


@app.post("/api/referral-fraud/flags/{flag_id}/resolve")
def api_resolve_referral_fraud_flag(flag_id: int, admin=Depends(require_permission("users"))):
    resolved = db.resolve_referral_fraud_flag(flag_id, admin["id"])
    if not resolved:
        raise HTTPException(404, tr("این هشدار یافت نشد یا قبلاً رفع شده است."))
    db.log_admin_action(
        admin["id"], "referral_fraud_resolve",
        f"فلگ #{flag_id} | دعوت‌کننده {resolved['referrer_id']} (پنل وب - {admin['username']})",
    )
    return {"ok": True}


class WheelSettingsBody(BaseModel):
    # win_percent / prizes فیلدهای قدیمی‌اند و دیگر ذخیره نمی‌شوند (جوایز با endpointهای /prizes مدیریت می‌شوند)؛
    # فقط برای سازگاری با کش قدیمی مرورگر پذیرفته می‌شوند.
    enabled: bool
    expiry_hours: int
    cooldown_hours: int
    win_percent: Optional[float] = None
    prizes: Optional[list] = None


class WheelPrizeBody(BaseModel):
    kind: str = "discount"
    title: str = ""
    chance: float
    discount_percent: Optional[int] = None
    name_prefix: Optional[str] = None
    panel_server_id: Optional[int] = None
    volume_mb: Optional[int] = None
    duration_hours: Optional[int] = None


class WheelPrizeUpdateBody(BaseModel):
    title: Optional[str] = None
    chance: Optional[float] = None
    is_active: Optional[bool] = None


def _wheel_prize_view(r) -> dict:
    server = db.get_panel_server(r["panel_server_id"]) if r["panel_server_id"] else None
    return {
        "id": r["id"], "kind": r["kind"], "title": r["title"], "chance": float(r["chance"] or 0),
        "discount_percent": r["discount_percent"], "name_prefix": r["name_prefix"],
        "panel_server_id": r["panel_server_id"], "panel_name": server["name"] if server else None,
        "volume_mb": r["volume_mb"], "duration_hours": r["duration_hours"], "is_active": bool(r["is_active"]),
    }


def _wheel_payload() -> dict:
    """همان داده‌ای که ربات از جدول wheel_prizes و تنظیمات می‌خواند (منبع حقیقت واحد)."""
    s = db.get_wheel_settings()
    total = round(float(db.wheel_chance_total()), 2)
    return {
        "enabled": s["enabled"],
        "expiry_hours": s["expiry_hours"],
        "code_expiry_hours": s["expiry_hours"],
        "cooldown_hours": s["cooldown_hours"],
        "win_percent": total,
        "chance_total": total,
        "prizes": [_wheel_prize_view(r) for r in db.list_wheel_prizes()],
    }


def _wheel_check_chance(chance: float, exclude_id: Optional[int] = None) -> float:
    value = round(float(chance), 2)
    if value <= 0 or value > 100:
        raise HTTPException(400, tr("درصد شانس باید بیشتر از 0 و حداکثر 100 باشد."))
    if db.wheel_chance_total(exclude_id) + value > 100.0001:
        free = max(0.0, 100.0 - db.wheel_chance_total(exclude_id))
        raise HTTPException(400, tr(f"مجموع شانس جوایز فعال نمی‌تواند از 100٪ بیشتر شود. حداکثر شانس آزاد: {free:g}٪"))
    return value


@app.get("/api/settings/wheel")
def api_get_wheel_settings(admin=Depends(require_permission("settings"))):
    return _wheel_payload()


@app.post("/api/settings/wheel")
def api_set_wheel_settings(body: WheelSettingsBody, admin=Depends(require_permission("settings"))):
    if body.expiry_hours <= 0 or body.cooldown_hours <= 0:
        raise HTTPException(400, tr("مقادیر ساعت باید بزرگ‌تر از صفر باشند."))
    db.set_setting("wheel_enabled", "1" if body.enabled else "0")
    db.set_setting("wheel_code_expiry_hours", str(body.expiry_hours))
    db.set_setting("wheel_cooldown_hours", str(body.cooldown_hours))
    db.log_admin_action(admin["id"], "setting_change", f"wheel updated (پنل وب - {admin['username']})", "setting", "wheel")
    return {"ok": True}


@app.post("/api/settings/wheel/prizes")
def api_create_wheel_prize(body: WheelPrizeBody, admin=Depends(require_permission("settings"))):
    chance = _wheel_check_chance(body.chance)
    if body.kind == "discount":
        if not body.discount_percent or not (1 <= body.discount_percent <= 100):
            raise HTTPException(400, tr("درصد تخفیف باید عددی بین 1 تا 100 باشد."))
        prize_id = db.create_wheel_prize("discount", f"کد تخفیف {body.discount_percent}٪", chance, body.discount_percent)
    elif body.kind == "config":
        title = (body.title or "").strip()
        prefix = (body.name_prefix or "").strip()
        if not title:
            raise HTTPException(400, tr("نام جایزه الزامی است."))
        if not prefix or not prefix.isascii() or not prefix.replace("_", "").isalnum():
            raise HTTPException(400, tr("پیشوند باید فقط شامل حروف/عدد انگلیسی باشد."))
        if not body.panel_server_id or not db.get_panel_server(body.panel_server_id):
            raise HTTPException(400, tr("سرور پنل نامعتبر است."))
        if not body.volume_mb or body.volume_mb <= 0 or not body.duration_hours or body.duration_hours <= 0:
            raise HTTPException(400, tr("حجم و مدت باید عدد صحیح مثبت باشند."))
        prize_id = db.create_wheel_prize("config", title, chance, None, prefix, body.panel_server_id,
                                         body.volume_mb, body.duration_hours)
    else:
        raise HTTPException(400, tr("نوع جایزه نامعتبر است."))
    db.log_admin_action(admin["id"], "setting_change", f"wheel prize #{prize_id} created (پنل وب - {admin['username']})", "setting", "wheel")
    return {"ok": True, "id": prize_id}


@app.put("/api/settings/wheel/prizes/{prize_id}")
def api_update_wheel_prize(prize_id: int, body: WheelPrizeUpdateBody, admin=Depends(require_permission("settings"))):
    prize = db.get_wheel_prize(prize_id)
    if not prize:
        raise HTTPException(404, tr("جایزه پیدا نشد."))
    fields = {}
    if body.title is not None and prize["kind"] == "config":
        title = body.title.strip()
        if not title:
            raise HTTPException(400, tr("نام جایزه الزامی است."))
        fields["title"] = title
    will_be_active = bool(prize["is_active"]) if body.is_active is None else bool(body.is_active)
    if body.chance is not None:
        value = round(float(body.chance), 2)
        fields["chance"] = _wheel_check_chance(value, prize_id) if will_be_active else value
    if body.is_active is not None:
        if body.is_active and not prize["is_active"]:
            _wheel_check_chance(fields.get("chance", prize["chance"]), prize_id)
        fields["is_active"] = 1 if body.is_active else 0
    db.update_wheel_prize(prize_id, **fields)
    db.log_admin_action(admin["id"], "setting_change", f"wheel prize #{prize_id} updated (پنل وب - {admin['username']})", "setting", "wheel")
    return {"ok": True}


@app.delete("/api/settings/wheel/prizes/{prize_id}")
def api_delete_wheel_prize(prize_id: int, admin=Depends(require_permission("settings"))):
    if not db.get_wheel_prize(prize_id):
        raise HTTPException(404, tr("جایزه پیدا نشد."))
    db.delete_wheel_prize(prize_id)
    db.log_admin_action(admin["id"], "setting_change", f"wheel prize #{prize_id} deleted (پنل وب - {admin['username']})", "setting", "wheel")
    return {"ok": True}





class RenewalSettingsBody(BaseModel):
    enabled: bool
    send_discount_code: bool = True
    days_before: int
    discount_percent: int
    discount_expiry_hours: int


@app.get("/api/settings/renewal")
def api_get_renewal_settings(admin=Depends(require_permission("settings"))):
    return db.get_renewal_settings()


@app.post("/api/settings/renewal")
def api_set_renewal_settings(body: RenewalSettingsBody, admin=Depends(require_permission("settings"))):
    if body.discount_percent < 0 or body.discount_percent > 100:
        raise HTTPException(400, tr("درصد تخفیف باید بین ۰ تا ۱۰۰ باشد."))
    if body.days_before <= 0 or body.discount_expiry_hours <= 0:
        raise HTTPException(400, tr("مقادیر روز/ساعت باید بزرگ‌تر از صفر باشند."))
    db.set_setting("renewal_reminder_enabled", "1" if body.enabled else "0")
    db.set_setting("renewal_send_discount_code", "1" if body.send_discount_code else "0")
    db.set_setting("renewal_reminder_days_before", str(body.days_before))
    db.set_setting("renewal_discount_percent", str(body.discount_percent))
    db.set_setting("renewal_discount_expiry_hours", str(body.discount_expiry_hours))
    db.log_admin_action(admin["id"], "setting_change", "renewal settings updated (پنل وب)", "setting", "renewal")
    return {"ok": True}


class ChurnSettingsBody(BaseModel):
    enabled: bool
    ai_enabled: bool = True
    max_discount_percent: int = 25
    min_score: int
    discount_percent: int
    discount_expiry_hours: int
    cooldown_days: int
    max_per_run: int


@app.get("/api/settings/churn")
def api_get_churn_settings(admin=Depends(require_permission("settings"))):
    return db.get_churn_settings()


@app.post("/api/settings/churn")
def api_set_churn_settings(body: ChurnSettingsBody, admin=Depends(require_permission("settings"))):
    if not (1 <= body.min_score <= 100):
        raise HTTPException(400, tr("حداقل امتیاز ریزش باید بین ۱ تا ۱۰۰ باشد."))
    if not (0 <= body.discount_percent <= 100) or not (0 <= body.max_discount_percent <= 100):
        raise HTTPException(400, tr("درصد تخفیف باید بین ۰ تا ۱۰۰ باشد."))
    if body.discount_expiry_hours <= 0 or body.cooldown_days <= 0 or body.max_per_run <= 0:
        raise HTTPException(400, tr("مقادیر ساعت/روز/تعداد باید بزرگ‌تر از صفر باشند."))
    db.set_setting("churn_offer_enabled", "1" if body.enabled else "0")
    db.set_setting("churn_offer_ai_enabled", "1" if body.ai_enabled else "0")
    db.set_setting("churn_offer_max_discount_percent", str(body.max_discount_percent))
    db.set_setting("churn_offer_min_score", str(body.min_score))
    db.set_setting("churn_offer_discount_percent", str(body.discount_percent))
    db.set_setting("churn_offer_expiry_hours", str(body.discount_expiry_hours))
    db.set_setting("churn_offer_cooldown_days", str(body.cooldown_days))
    db.set_setting("churn_offer_max_per_run", str(body.max_per_run))
    db.log_admin_action(admin["id"], "setting_change", "churn offer settings updated (پنل وب)", "setting", "churn_offer")
    return {"ok": True}


class VolumeReminderSettingsBody(BaseModel):
    enabled: bool
    send_discount_code: bool = True
    mode: str
    percent: int
    gb_left: int
    discount_percent: int
    discount_expiry_hours: int


@app.get("/api/settings/volume-reminder")
def api_get_volume_reminder_settings(admin=Depends(require_permission("settings"))):
    return db.get_volume_reminder_settings()


@app.post("/api/settings/volume-reminder")
def api_set_volume_reminder_settings(body: VolumeReminderSettingsBody, admin=Depends(require_permission("settings"))):
    if body.mode not in ("percent", "gb"):
        raise HTTPException(400, tr("مبنای آستانه باید percent یا gb باشد."))
    if body.discount_percent < 0 or body.discount_percent > 100:
        raise HTTPException(400, tr("درصد تخفیف باید بین ۰ تا ۱۰۰ باشد."))
    if not (0 < body.percent < 100):
        raise HTTPException(400, tr("درصد آستانه باید بین ۱ تا ۹۹ باشد."))
    if body.gb_left <= 0:
        raise HTTPException(400, tr("آستانه‌ی گیگابایت باید بزرگ‌تر از صفر باشد."))
    if body.discount_expiry_hours <= 0:
        raise HTTPException(400, tr("اعتبار کد تخفیف باید بزرگ‌تر از صفر باشد."))
    db.set_setting("volume_reminder_enabled", "1" if body.enabled else "0")
    db.set_setting("volume_send_discount_code", "1" if body.send_discount_code else "0")
    db.set_setting("volume_reminder_mode", body.mode)
    db.set_setting("volume_reminder_percent", str(body.percent))
    db.set_setting("volume_reminder_gb_left", str(body.gb_left))
    db.set_setting("volume_discount_percent", str(body.discount_percent))
    db.set_setting("volume_discount_expiry_hours", str(body.discount_expiry_hours))
    db.log_admin_action(admin["id"], "setting_change", "volume reminder settings updated (پنل وب)", "setting", "volume_reminder")
    return {"ok": True}


class ConnectAlertSettingsBody(BaseModel):
    # همه‌ی فیلدها Optional هستند چون این تنظیمات از دو کارت جدا (اپ native:
    # «هشدار اتصال» و «هشدار عدم‌اتصال») روی همین یک endpoint ذخیره می‌شوند؛
    # هر کارت فقط فیلدهای خودش را می‌فرستد. اگر این‌ها مقدار پیش‌فرض غیر-None
    # داشته باشند، ذخیره‌ی یک کارت مقدار واقعی کارت دیگر را با پیش‌فرض/خالی
    # رونویسی می‌کند (و حتی می‌تواند به‌غلط خطای «متن خالی» بدهد).
    connect_enabled: Optional[bool] = None
    connect_threshold_mb: Optional[float] = None
    connect_text: Optional[str] = None
    no_connect_enabled: Optional[bool] = None
    no_connect_hours: Optional[int] = None
    no_connect_threshold_mb: Optional[float] = None
    no_connect_text: Optional[str] = None


@app.get("/api/settings/connect-alert")
def api_get_connect_alert_settings(admin=Depends(require_permission("settings"))):
    return db.get_connect_alert_settings()


@app.post("/api/settings/connect-alert")
def api_set_connect_alert_settings(body: ConnectAlertSettingsBody, admin=Depends(require_permission("settings"))):
    if body.connect_threshold_mb is not None and body.connect_threshold_mb <= 0:
        raise HTTPException(400, tr("آستانه‌ی مصرف باید بزرگ‌تر از صفر باشد."))
    if body.no_connect_threshold_mb is not None and body.no_connect_threshold_mb <= 0:
        raise HTTPException(400, tr("آستانه‌ی مصرف باید بزرگ‌تر از صفر باشد."))
    if body.no_connect_hours is not None and body.no_connect_hours <= 0:
        raise HTTPException(400, tr("مهلت هشدار عدم‌اتصال باید بزرگ‌تر از صفر باشد."))
    if body.connect_text is not None and not body.connect_text.strip():
        raise HTTPException(400, tr("متن پیام نمی‌تواند خالی باشد."))
    if body.no_connect_text is not None and not body.no_connect_text.strip():
        raise HTTPException(400, tr("متن پیام نمی‌تواند خالی باشد."))
    db.set_connect_alert_settings(**body.dict(exclude_none=True))
    db.log_admin_action(admin["id"], "setting_change", "connect alert settings updated (پنل وب)", "setting", "connect_alert")
    return {"ok": True}


class EarlyRenewalDiscountBody(BaseModel):
    enabled: bool = False
    days_before: int = 5
    percent: int = 10


@app.get("/api/settings/early-renewal-discount")
def api_get_early_renewal_discount_settings(admin=Depends(require_permission("settings"))):
    return db.get_early_full_renewal_discount_settings()


@app.post("/api/settings/early-renewal-discount")
def api_set_early_renewal_discount_settings(body: EarlyRenewalDiscountBody, admin=Depends(require_permission("settings"))):
    if body.days_before <= 0:
        raise HTTPException(400, tr("تعداد روز باید بزرگ‌تر از صفر باشد."))
    if not (0 < body.percent <= 100):
        raise HTTPException(400, tr("درصد تخفیف باید بین ۱ تا ۱۰۰ باشد."))
    db.set_early_full_renewal_discount_settings(body.enabled, body.days_before, body.percent)
    db.log_admin_action(admin["id"], "setting_change", "early renewal discount settings updated (پنل وب)", "setting", "early_renewal_discount")
    return {"ok": True}


class TestConfigToggleBody(BaseModel):
    enabled: bool


class TestPlanBody(BaseModel):
    name: str
    name_prefix: str
    panel_server_id: Optional[int] = None
    volume_mb: int
    duration_hours: int
    provision_target_values: Optional[List[str]] = None
    extra_panel_target_values: Optional[Dict[str, List[str]]] = None
    provision_ssh_node_id: Optional[int] = None
    provision_ssh_protocol: Optional[str] = None
    extra_panel_ids: Optional[List[int]] = None
    extra_ssh_node_ids: Optional[List[int]] = None
    base_users: int = 0
    extra_user_price: int = 0
    max_users: int = 0
    emoji: Optional[str] = None      # None=بدون تغییر؛ ""=پیش‌فرض سراسری؛ "-"=بدون ایموجی
    btn_style: Optional[str] = None  # None=بدون تغییر؛ ""=پیش‌فرض؛ primary/success/danger


class MoveBody(BaseModel):
    direction: str  # "up" یا "down"


def _btn_emoji_checked(raw: Optional[str]) -> Optional[str]:
    """ایموجی دکمه‌ی محصول تست/هدیه: None=دست‌نخورده، ""=پیش‌فرض، "-"=بدون ایموجی، وگرنه خود ایموجی."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return ""
    import emoji_prefs
    ok, value = emoji_prefs.parse_input(text)
    if not ok:
        raise HTTPException(400, tr("ایموجی نامعتبر است (حداکثر ۱۶ کاراکتر)."))
    return value


def _btn_style_checked(raw: Optional[str]) -> Optional[str]:
    """رنگ دکمه: None=دست‌نخورده، ""=پیش‌فرض، یا یکی از primary/success/danger."""
    if raw is None:
        return None
    text = str(raw).strip()
    if text not in ("", "primary", "success", "danger"):
        raise HTTPException(400, tr("رنگ دکمه نامعتبر است."))
    return text


@app.get("/api/settings/test-config")
def api_get_test_config_settings(admin=Depends(require_permission("settings"))):
    return {
        "enabled": db.get_setting("test_enabled", "1") == "1",
        "bank_stock": db.count_available_test_configs(),
    }


@app.post("/api/settings/test-config")
def api_set_test_config_settings(body: TestConfigToggleBody, admin=Depends(require_permission("settings"))):
    db.set_setting("test_enabled", "1" if body.enabled else "0")
    db.log_admin_action(admin["id"], "setting_change", "test config enabled/disabled (پنل وب)", "setting", "test_config")
    return {"ok": True}


@app.post("/api/settings/test-config/reset-all")
def api_reset_all_test_configs(admin=Depends(require_permission("settings"))):
    """معادل «بازنشانی کانفیگ تست برای همه» در ربات: امکان دریافت مجدد کانفیگ تست برای همه‌ی کاربران."""
    count = db.reset_all_test_usage()
    db.log_admin_action(admin["id"], "test_config_reset_all", f"{count} کاربر (پنل وب - {admin['username']})", "setting", "test_config")
    return {"ok": True, "count": count}


# --- پلن‌های کانفیگ تست (چندمدلی، مثل محصولات) ---

def _serialize_test_plan(p) -> dict:
    server = db.get_panel_server(p["panel_server_id"]) if p["panel_server_id"] else None
    extra = db.get_product_extra_targets(-int(p["id"]))
    node = None
    if p["provision_ssh_node_id"]:
        node = next((n for n in db.list_ssh_nodes() if int(n["id"]) == int(p["provision_ssh_node_id"])), None)
    try:
        target_config = json.loads(p["provision_target_config"]) if p["provision_target_config"] else None
    except (TypeError, ValueError):
        target_config = None
    return {
        "id": p["id"],
        "name": p["name"],
        "name_prefix": p["name_prefix"],
        "panel_server_id": p["panel_server_id"],
        "panel_server_name": server["name"] if server else None,
        "volume_mb": p["volume_mb"],
        "duration_hours": p["duration_hours"],
        "is_active": bool(p["is_active"]),
        "sort_order": p["sort_order"],
        "provision_ssh_node_id": p["provision_ssh_node_id"],
        "provision_ssh_node_name": node["name"] if node else None,
        "provision_ssh_protocol": p["provision_ssh_protocol"] or "ssh",
        "provision_target_config": target_config,
        "extra_panel_ids": extra["panels"],
        "extra_ssh_node_ids": extra["ssh"],
        "extra_panel_target_configs": extra.get("panel_target_configs", {}),
        "base_users": p["base_users"] or 0,
        "extra_user_price": p["extra_user_price"] or 0,
        "max_users": p["max_users"] or 0,
        "emoji": (p["emoji"] if "emoji" in p.keys() else "") or "",
        "btn_style": (p["btn_style"] if "btn_style" in p.keys() else "") or "",
    }


async def _test_plan_provision_spec(body: TestPlanBody, admin) -> dict:
    """همان اعتبارسنجی «ساخت محصول متصل به پنل» برای پلن تست: پنل VPN، نود SSH،
    گروه/Inbound مقصد، چندپنلی/ترکیبی و محدودیت کاربر."""
    if not body.name.strip():
        raise HTTPException(400, tr("نام پلن الزامی است."))
    if not re.fullmatch(r"[A-Za-z0-9_]+", body.name_prefix.strip()):
        raise HTTPException(400, tr("پیشوند نام کاربری فقط باید شامل حروف/عدد انگلیسی و آندرلاین باشد."))
    if body.volume_mb <= 0 or body.duration_hours <= 0:
        raise HTTPException(400, tr("حجم و مدت باید بزرگ‌تر از صفر باشند."))
    server_id = body.panel_server_id or None
    node_id = body.provision_ssh_node_id or None
    if not (server_id or node_id):
        raise HTTPException(400, tr("حداقل یک پنل VPN یا نود SSH انتخاب کنید."))
    vpn_server = None
    if server_id:
        vpn_server = db.get_panel_server(server_id)
        if not vpn_server or not vpn_server["is_active"]:
            raise HTTPException(400, tr("پنل انتخاب‌شده یافت نشد یا غیرفعال است."))
    ssh_node = None
    if node_id:
        if _tenant_restricted(admin):
            raise HTTPException(403, tr("اتصال مستقیم به پنل یا نود SSH فقط برای بات اصلی مجاز است."))
        ssh_node = next((n for n in db.list_ssh_nodes(active_only=True) if int(n["id"]) == int(node_id)), None)
        if not ssh_node or ssh_node.get("node_type") != "linux":
            raise HTTPException(400, tr("فقط نود Linux Agent فعال برای محصول SSH پشتیبانی می‌شود."))
    ssh_protocol = _checked_ssh_protocol(
        body.provision_ssh_protocol, server_id, ssh_node,
        multi=bool(body.extra_panel_ids or body.extra_ssh_node_ids))
    target_config = None
    if server_id:
        try:
            from product_targets import list_product_targets, build_target_config
            target_info = await list_product_targets(vpn_server)
            choices = target_info.get("choices") or []
            if choices:
                if body.provision_target_values:
                    target_config = build_target_config(vpn_server, body.provision_target_values, target_info)
                elif not (body.extra_panel_ids or body.extra_ssh_node_ids):
                    raise ValueError("برای این پنل حداقل یک گروه یا Inbound انتخاب کنید.")
            elif body.provision_target_values:
                raise ValueError("این پنل مقصد قابل انتخاب زنده‌ای ارائه نمی‌کند.")
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        except Exception as exc:
            logger.warning("test plan target validation failed for panel %s: %s", server_id, exc)
            raise HTTPException(400, tr(f"بررسی مقصدهای پنل ناموفق بود: {str(exc)[:220]}"))
    extra_panels, extra_nodes = _checked_extra_targets(
        server_id, node_id, body.extra_panel_ids, body.extra_ssh_node_ids, ssh_protocol, admin)
    extra_panel_target_configs = {}
    if extra_panels:
        from product_targets import list_product_targets, build_target_config
        supplied = body.extra_panel_target_values or {}
        for extra_sid in extra_panels:
            extra_server = db.get_panel_server(extra_sid)
            try:
                info = await list_product_targets(extra_server)
                choices = info.get("choices") or []
                values = supplied.get(str(extra_sid), supplied.get(extra_sid))
                if choices and not values:
                    raise ValueError(f"برای پنل {extra_server['name']} باید مقصد مستقل انتخاب کنید.")
                if values:
                    extra_panel_target_configs[int(extra_sid)] = build_target_config(extra_server, values, info)
            except ValueError as exc:
                raise HTTPException(400, str(exc))
            except Exception as exc:
                raise HTTPException(400, tr(f"دریافت مقصدهای پنل {extra_sid} ناموفق بود: {str(exc)[:180]}"))
    target_panel_ids = ([int(server_id)] if server_id else []) + [int(x) for x in (extra_panels or [])]
    supports_limit = all_panels_support([db.get_panel_server(pid) for pid in target_panel_ids], USER_LIMIT)
    try:
        base_users, extra_user_price, max_users = normalize_user_limit(
            body.base_users, body.extra_user_price, body.max_users, supported=supports_limit)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {
        "name": body.name.strip(), "name_prefix": body.name_prefix.strip(),
        "panel_server_id": server_id, "volume_mb": body.volume_mb, "duration_hours": body.duration_hours,
        "provision_ssh_node_id": node_id, "provision_ssh_protocol": ssh_protocol,
        "provision_target_config": target_config,
        "base_users": base_users, "extra_user_price": extra_user_price, "max_users": max_users,
        "extra_panel_ids": extra_panels, "extra_ssh_node_ids": extra_nodes,
        "extra_panel_target_configs": extra_panel_target_configs,
        **{k: v for k, v in (("emoji", _btn_emoji_checked(body.emoji)),
                              ("btn_style", _btn_style_checked(body.btn_style))) if v is not None},
    }


@app.get("/api/test-config/panel-servers-lite")
def api_test_config_panel_servers_lite(admin=Depends(require_permission("settings"))):
    """نسخه‌ی مخصوص تنظیمات کانفیگ تست از لیست سبک پنل‌ها، تا نیازی به
    دسترسی «کاتالوگ» برای مدیریت پلن‌های تست نباشد."""
    from panel_capabilities import provider_capabilities
    return [{"id": s["id"], "name": s["name"], "panel_type": s["panel_type"],
             "supports_user_limit": provider_capabilities(s["panel_type"])[USER_LIMIT]}
            for s in db.get_panel_servers(active_only=True)]


@app.get("/api/test-config/plans")
def api_list_test_plans(admin=Depends(require_permission("settings"))):
    return [_serialize_test_plan(p) for p in db.get_test_config_plans()]


@app.post("/api/test-config/plans")
async def api_create_test_plan(body: TestPlanBody, admin=Depends(require_permission("settings"))):
    spec = await _test_plan_provision_spec(body, admin)
    look = {k: spec.pop(k) for k in ("emoji", "btn_style") if k in spec}
    plan_id = db.create_test_config_plan(**spec)
    if look:
        db.update_test_config_plan(plan_id, **look)
    db.log_admin_action(admin["id"], "test_plan_create", f"پلن «{body.name}» (پنل وب)", "test_config_plan", str(plan_id))
    return _serialize_test_plan(db.get_test_config_plan(plan_id))


@app.put("/api/test-config/plans/{plan_id}")
async def api_update_test_plan(plan_id: int, body: TestPlanBody, admin=Depends(require_permission("settings"))):
    if not db.get_test_config_plan(plan_id):
        raise HTTPException(404, tr("این پلن یافت نشد."))
    spec = await _test_plan_provision_spec(body, admin)
    db.update_test_config_plan(plan_id, **spec)
    db.log_admin_action(admin["id"], "test_plan_update", f"پلن #{plan_id} (پنل وب)", "test_config_plan", str(plan_id))
    return _serialize_test_plan(db.get_test_config_plan(plan_id))


@app.post("/api/test-config/plans/{plan_id}/toggle")
def api_toggle_test_plan(plan_id: int, admin=Depends(require_permission("settings"))):
    if not db.get_test_config_plan(plan_id):
        raise HTTPException(404, tr("این پلن یافت نشد."))
    db.toggle_test_config_plan(plan_id)
    db.log_admin_action(admin["id"], "test_plan_toggle", f"پلن #{plan_id} (پنل وب)", "test_config_plan", str(plan_id))
    return _serialize_test_plan(db.get_test_config_plan(plan_id))


@app.post("/api/test-config/plans/{plan_id}/move")
def api_move_test_plan(plan_id: int, body: MoveBody, admin=Depends(require_permission("settings"))):
    """جابه‌جایی پلن تست در فهرست؛ ربات و مینی‌اپ پلن‌ها را به همین ترتیب به کاربر نشان می‌دهند."""
    if body.direction not in ("up", "down"):
        raise HTTPException(400, tr("جهت جابه‌جایی نامعتبر است."))
    if not db.get_test_config_plan(plan_id):
        raise HTTPException(404, tr("این پلن یافت نشد."))
    db.move_test_config_plan(plan_id, body.direction)
    db.log_admin_action(admin["id"], "test_plan_move", f"پلن #{plan_id} ({body.direction}) (پنل وب)", "test_config_plan", str(plan_id))
    return [_serialize_test_plan(p) for p in db.get_test_config_plans()]


@app.delete("/api/test-config/plans/{plan_id}")
def api_delete_test_plan(plan_id: int, admin=Depends(require_permission("settings"))):
    if not db.get_test_config_plan(plan_id):
        raise HTTPException(404, tr("این پلن یافت نشد."))
    db.delete_test_config_plan(plan_id)
    db.log_admin_action(admin["id"], "test_plan_delete", f"پلن #{plan_id} (پنل وب)", "test_config_plan", str(plan_id))
    return {"ok": True}



# --- اشتراک هدیه عضویت: گزینه‌ها، ریست همگانی، ارسال مجدد برای یک کاربر ---

class WelcomeGiftOptionBody(BaseModel):
    title: str
    product_id: int
    volume_gb: str = ""
    days: str = ""
    emoji: Optional[str] = None
    btn_style: Optional[str] = None


class WelcomeGiftResendBody(BaseModel):
    option_id: int = 0


def _wgift_guard(admin):
    if _tenant_restricted(admin):
        raise HTTPException(403, tr("اشتراک هدیه عضویت فقط برای بات اصلی قابل تنظیم است."))


def _wgift_amount(raw: str, label: str) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    try:
        value = float(text)
    except ValueError:
        raise HTTPException(400, tr(f"{label} باید عدد باشد (یا خالی)."))
    if value < 0 or value > 100000:
        raise HTTPException(400, tr(f"{label} نامعتبر است."))
    return str(int(value)) if value == int(value) else str(value)


def _wgift_checked_option(body: WelcomeGiftOptionBody) -> dict:
    import extra_settings_schema as _xs
    title = body.title.strip()
    if not title:
        raise HTTPException(400, tr("عنوان گزینه الزامی است."))
    product = db.get_product(body.product_id) if body.product_id > 0 else None
    if not product or not _xs._product_is_giftable(db, product):
        raise HTTPException(400, tr("محصول انتخاب‌شده معتبر نیست (باید به پنل/نود متصل باشد)."))
    return {
        "title": title[:60], "product_id": int(body.product_id),
        "volume_gb": _wgift_amount(body.volume_gb, tr("حجم")),
        "days": _wgift_amount(body.days, tr("مدت")),
        "emoji": _btn_emoji_checked(body.emoji),
        "btn_style": _btn_style_checked(body.btn_style),
    }


def _serialize_wgift_option(o: dict) -> dict:
    product = db.get_product(o["product_id"]) if o["product_id"] else None
    server = None
    if product and product["provision_server_id"]:
        server = db.get_panel_server(product["provision_server_id"])
    return {
        "id": o["id"], "title": o["title"], "product_id": o["product_id"],
        "product_name": product["name"] if product else None,
        "panel_server_name": server["name"] if server else None,
        "volume_gb": o["volume_gb"], "days": o["days"],
        "is_active": bool(o["is_active"]),
        "emoji": o.get("emoji") or "",
        "btn_style": o.get("btn_style") or "",
    }


@app.get("/api/welcome-gift")
def api_welcome_gift_overview(admin=Depends(require_permission("settings"))):
    import extra_settings_schema as _xs
    options = db.list_welcome_gift_options()
    return {
        "enabled": db.get_setting("welcome_gift_enabled", "0") == "1",
        "options": [_serialize_wgift_option(o) for o in options],
        "legacy_active": (not any(o["is_active"] for o in options)) and bool(db.get_welcome_gift_choices()),
        "stats": db.welcome_gift_stats(),
        "products": [{"id": int(v), "label": label} for v, label in _xs._giftable_product_options(db) if v != "0"],
    }


@app.post("/api/welcome-gift/options")
def api_create_welcome_gift_option(body: WelcomeGiftOptionBody, admin=Depends(require_permission("settings"))):
    _wgift_guard(admin)
    spec = _wgift_checked_option(body)
    option_id = db.add_welcome_gift_option(**spec)
    db.log_admin_action(admin["id"], "welcome_gift_option_create", f"«{spec['title']}» (پنل وب)", "welcome_gift_option", str(option_id))
    return _serialize_wgift_option(db.get_welcome_gift_option(option_id))


@app.put("/api/welcome-gift/options/{option_id}")
def api_update_welcome_gift_option(option_id: int, body: WelcomeGiftOptionBody, admin=Depends(require_permission("settings"))):
    _wgift_guard(admin)
    if not db.get_welcome_gift_option(option_id):
        raise HTTPException(404, tr("این گزینه یافت نشد."))
    db.update_welcome_gift_option(option_id, **_wgift_checked_option(body))
    db.log_admin_action(admin["id"], "welcome_gift_option_update", f"گزینه #{option_id} (پنل وب)", "welcome_gift_option", str(option_id))
    return _serialize_wgift_option(db.get_welcome_gift_option(option_id))


@app.post("/api/welcome-gift/options/{option_id}/toggle")
def api_toggle_welcome_gift_option(option_id: int, admin=Depends(require_permission("settings"))):
    _wgift_guard(admin)
    if not db.get_welcome_gift_option(option_id):
        raise HTTPException(404, tr("این گزینه یافت نشد."))
    db.toggle_welcome_gift_option(option_id)
    db.log_admin_action(admin["id"], "welcome_gift_option_toggle", f"گزینه #{option_id} (پنل وب)", "welcome_gift_option", str(option_id))
    return _serialize_wgift_option(db.get_welcome_gift_option(option_id))


@app.post("/api/welcome-gift/options/{option_id}/move")
def api_move_welcome_gift_option(option_id: int, body: MoveBody, admin=Depends(require_permission("settings"))):
    """جابه‌جایی گزینه‌ی هدیه در فهرست؛ ربات گزینه‌ها را به همین ترتیب به کاربر نشان می‌دهد."""
    _wgift_guard(admin)
    if body.direction not in ("up", "down"):
        raise HTTPException(400, tr("جهت جابه‌جایی نامعتبر است."))
    if not db.get_welcome_gift_option(option_id):
        raise HTTPException(404, tr("این گزینه یافت نشد."))
    db.move_welcome_gift_option(option_id, body.direction)
    db.log_admin_action(admin["id"], "welcome_gift_option_move", f"گزینه #{option_id} ({body.direction}) (پنل وب)", "welcome_gift_option", str(option_id))
    return [_serialize_wgift_option(o) for o in db.list_welcome_gift_options()]


@app.delete("/api/welcome-gift/options/{option_id}")
def api_delete_welcome_gift_option(option_id: int, admin=Depends(require_permission("settings"))):
    _wgift_guard(admin)
    if not db.get_welcome_gift_option(option_id):
        raise HTTPException(404, tr("این گزینه یافت نشد."))
    db.delete_welcome_gift_option(option_id)
    db.log_admin_action(admin["id"], "welcome_gift_option_delete", f"گزینه #{option_id} (پنل وب)", "welcome_gift_option", str(option_id))
    return {"ok": True}


@app.post("/api/welcome-gift/reset-all")
def api_reset_all_welcome_gifts(admin=Depends(require_permission("settings"))):
    """هر کاربری که قبلاً اشتراک هدیه گرفته، دوباره یک‌بار سهمیه‌ی دریافت پیدا می‌کند."""
    _wgift_guard(admin)
    count = db.reset_all_welcome_gifts()
    db.log_admin_action(admin["id"], "welcome_gift_reset_all", f"{count} کاربر (پنل وب - {admin['username']})", "setting", "welcome_gift")
    return {"ok": True, "count": count}


@app.get("/api/welcome-gift/choices")
def api_welcome_gift_choices(admin=Depends(require_permission("users"))):
    return [{"id": c["id"], "title": c["title"]} for c in db.get_welcome_gift_choices()]


@app.post("/api/users/{tg_id}/welcome-gift/resend")
def api_resend_welcome_gift(tg_id: int, body: WelcomeGiftResendBody, admin=Depends(require_permission("users"))):
    """هر بار فراخوانی یک اشتراک هدیه‌ی تازه برای همان کاربر در صف ربات می‌گذارد (بدون محدودیت تعداد، بدون مصرف سهمیه)."""
    _wgift_guard(admin)
    if not db.get_user(tg_id):
        raise HTTPException(404, tr("کاربر یافت نشد."))
    choices = db.get_welcome_gift_choices()
    if not choices:
        raise HTTPException(400, tr("هیچ گزینه‌ی هدیه‌ای تعریف نشده است."))
    if body.option_id > 0 and body.option_id not in {int(c["id"]) for c in choices}:
        raise HTTPException(400, tr("این گزینه فعال نیست."))
    job_id = db.enqueue_welcome_gift_resend(tg_id, body.option_id, admin["id"])
    db.log_admin_action(admin["id"], "welcome_gift_resend", f"کاربر {tg_id} (پنل وب - {admin['username']})", "user", str(tg_id))
    return {"ok": True, "job_id": job_id}



class ForceJoinSettingsBody(BaseModel):
    enabled: bool
    channel: str = ""


@app.get("/api/settings/force-join")
def api_get_force_join_settings(admin=Depends(require_permission("settings"))):
    return db.get_force_join_settings()


@app.post("/api/settings/force-join")
def api_set_force_join_settings(body: ForceJoinSettingsBody, admin=Depends(require_permission("settings"))):
    from force_join_channels import serialize_channels, invalid_entries
    if invalid_entries(body.channel or ""):
        raise HTTPException(400, tr("آیدی کانال باید با @ شروع شود (یا آیدی عددی باشد)؛ لینک دعوت خصوصی پشتیبانی نمی‌شود."))
    channel = serialize_channels(body.channel or "")  # هر تعداد کانال؛ جداشده با خط جدید/ویرگول
    if body.enabled and not channel:
        raise HTTPException(400, tr("برای فعال‌سازی، آیدی حداقل یک کانال الزامی است."))
    db.set_setting("force_join_enabled", "1" if body.enabled else "0")
    db.set_setting("force_join_channel", channel)
    db.log_admin_action(admin["id"], "setting_change", f"force_join_channel={channel.replace(chr(10), ',')} (پنل وب - {admin['username']})", "setting", "force_join")
    return {"ok": True}


class StockAlertSettingsBody(BaseModel):
    threshold: int


@app.get("/api/settings/stock-alert")
def api_get_stock_alert_settings(admin=Depends(require_permission("settings"))):
    # کلید واقعی‌ای که بات می‌خواند low_stock_threshold است (قبلاً اشتباهاً stock_alert_threshold ذخیره می‌شد و هیچ اثری نداشت)
    return {"threshold": int(db.get_setting("low_stock_threshold", "3") or 3)}


@app.post("/api/settings/stock-alert")
def api_set_stock_alert_settings(body: StockAlertSettingsBody, admin=Depends(require_permission("settings"))):
    if body.threshold < 0:
        raise HTTPException(400, tr("آستانه نمی‌تواند منفی باشد."))
    db.set_setting("low_stock_threshold", str(body.threshold))
    db.log_admin_action(admin["id"], "setting_change", f"low_stock_threshold={body.threshold} (پنل وب - {admin['username']})", "setting", "stock_alert")
    return {"ok": True}


# ------------------------------------------------------------------ بنرها --


BANNER_NAV_TARGETS = {
    "home", "store", "services", "profile", "wallet", "support", "referral", "test", "wheel",
}
MAX_BANNERS = 50


class BannerItemBody(BaseModel):
    id: Optional[str] = None
    kind: Optional[str] = None
    icon: str = ""
    title: str
    sub: str = ""
    cta: str = ""
    nav: str = "store"
    bg: str = ""
    image: Optional[str] = ""
    image_only: bool = False
    enabled: bool = True


class BannersUpdateBody(BaseModel):
    banners: list[BannerItemBody]


@app.get("/api/banners")
def api_get_banners(admin=Depends(require_permission("settings"))):
    return db.get_banners()


@app.post("/api/banners/upload-image")
async def api_upload_banner_image(photo: UploadFile = File(...), admin=Depends(require_permission("settings"))):
    """عکس را به‌صورت data URI برمی‌گرداند (همان قالبی که مینی‌اپ برای بنر می‌پذیرد)،
    تا بنر در مینی‌اپ هم بدون وابستگی به سرور پنل نمایش داده شود."""
    if not photo.content_type or not photo.content_type.startswith("image/"):
        raise HTTPException(400, tr("فقط فایل تصویری مجاز است."))
    content = await photo.read()
    if len(content) > 2 * 1024 * 1024:
        raise HTTPException(400, tr("حجم تصویر نباید بیشتر از ۲ مگابایت باشد."))
    data_uri = f"data:{photo.content_type};base64,{base64.b64encode(content).decode('ascii')}"
    return {"ok": True, "image": data_uri}


@app.post("/api/banners")
def api_save_banners(body: BannersUpdateBody, admin=Depends(require_permission("settings"))):
    if len(body.banners) > MAX_BANNERS:
        raise HTTPException(400, tr(f"حداکثر {MAX_BANNERS} بنر مجاز است."))
    clean = []
    for idx, b in enumerate(body.banners):
        n = idx + 1
        title = (b.title or "").strip()
        if not title:
            raise HTTPException(400, tr(f"عنوان بنر شماره {n} نمی‌تواند خالی باشد."))
        if len(title) > 40:
            raise HTTPException(400, tr(f"عنوان بنر شماره {n} بیش از حد طولانی است."))
        sub = (b.sub or "").strip()
        if len(sub) > 120:
            raise HTTPException(400, tr(f"توضیح بنر شماره {n} بیش از حد طولانی است."))
        cta = (b.cta or "").strip() or "مشاهده"
        if len(cta) > 30:
            raise HTTPException(400, tr(f"متن دکمه‌ی بنر شماره {n} بیش از حد طولانی است."))
        if b.nav not in BANNER_NAV_TARGETS:
            raise HTTPException(400, tr(f"مقصد بنر شماره {n} نامعتبر است."))
        image = (b.image or "").strip()
        if image and not image.startswith("data:image/"):
            raise HTTPException(400, tr(f"تصویر بنر شماره {n} نامعتبر است."))
        if len(image) > 2_900_000:
            raise HTTPException(400, tr(f"حجم تصویر بنر شماره {n} بیش از حد مجاز است."))
        clean.append({
            "kind": b.kind if b.kind in ("expiry", "referral") else None,
            "id": b.id or f"b_{secrets.token_hex(4)}",
            "icon": (b.icon or "✨").strip()[:8],
            "title": title,
            "sub": sub,
            "cta": cta,
            "nav": b.nav,
            "bg": (b.bg or "").strip() or "linear-gradient(120deg, #0d1420, #142845 55%, #1c3f6e)",
            "image": image,
            "image_only": bool(b.image_only) and bool(image),
            "enabled": bool(b.enabled),
        })
    db.set_banners(clean)
    db.log_admin_action(admin["id"], "setting_change", f"{len(clean)} بنر ذخیره شد (پنل وب - {admin['username']})", "setting", "banners")
    return {"ok": True, "banners": db.get_banners()}


# --------------------------------------------- نمایندگان اعتباری (Credit) --
# توجه: این قابلیت از قبل در همین پنل زیر مسیر /api/resellers پیاده‌سازی شده
# بود (adjust credit/status/panel/log/cohort/orphans) - همان‌جا کامل‌تر هم
# هست (شامل آمار فروش و purge). چیزی این‌جا اضافه نشد تا دو سیستم موازی
# ساخته نشود؛ گپ واقعی فقط در مینی‌اپ بود که در miniapp/server.py اضافه شد.


# ------------------------------------------------------------- منوی قیمت‌گذاری بازه‌ای و تنظیمات کانفیگ شخصی --
# معادل adm_pricing_tiers / تنظیمات custom_config در ربات و مینی‌اپ؛ در پنل
# وب مستقل اصلاً وجود نداشت.


class CustomConfigSettingsBody(BaseModel):
    enabled: bool
    min_gb: int
    max_gb: int
    duration_days: int


@app.get("/api/custom-config/settings")
def api_get_custom_config_settings(admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    return db.get_custom_config_settings()


@app.post("/api/custom-config/settings")
def api_set_custom_config_settings(body: CustomConfigSettingsBody, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    if body.min_gb <= 0 or body.max_gb <= 0 or body.min_gb > body.max_gb:
        raise HTTPException(400, tr("بازه‌ی حجم نامعتبر است."))
    if body.duration_days <= 0:
        raise HTTPException(400, tr("مدت باید بزرگ‌تر از صفر باشد."))
    db.set_setting("custom_config_enabled", "1" if body.enabled else "0")
    db.set_setting("custom_config_min_gb", str(body.min_gb))
    db.set_setting("custom_config_max_gb", str(body.max_gb))
    db.set_setting("custom_config_duration_days", str(body.duration_days))
    db.log_admin_action(admin["id"], "setting_change", "custom config settings updated (پنل وب)", "setting", "custom_config")
    return {"ok": True}


@app.get("/api/custom-config/pricing-tiers")
def api_get_pricing_tiers(admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    return rows_to_list(db.get_pricing_tiers())


class PricingTierBody(BaseModel):
    from_gb: int
    to_gb: Optional[int] = None
    price_per_gb: int


@app.post("/api/custom-config/pricing-tiers")
def api_add_pricing_tier(body: PricingTierBody, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    if body.from_gb < 0 or body.price_per_gb <= 0:
        raise HTTPException(400, tr("مقادیر نامعتبر است."))
    if body.to_gb is not None and body.to_gb <= body.from_gb:
        raise HTTPException(400, tr("سقف بازه باید بزرگ‌تر از کف بازه باشد."))
    tier_id = db.add_pricing_tier(body.from_gb, body.to_gb, body.price_per_gb)
    db.log_admin_action(admin["id"], "pricing_tier_add", f"{body.from_gb}-{body.to_gb} = {body.price_per_gb} (پنل وب)")
    return {"id": tier_id}


@app.get("/api/custom-config/payment-methods")
def api_get_custom_config_payment_methods(admin=Depends(require_any_permission("settings", "panels")), _fa=Depends(require_full_access_tenant)):
    return {"allowed": db.get_custom_config_payment_methods()}


class CustomConfigPaymentMethodsBody(BaseModel):
    methods: Optional[List[str]] = None


@app.post("/api/custom-config/payment-methods")
def api_set_custom_config_payment_methods(body: CustomConfigPaymentMethodsBody, admin=Depends(require_any_permission("settings", "panels")), _fa=Depends(require_full_access_tenant)):
    valid = {x["key"] for x in db.get_payment_methods_catalog()}
    methods = [m for m in (body.methods or []) if m in valid]
    if body.methods and not methods:
        raise HTTPException(400, tr("روش پرداخت نامعتبر است."))
    db.set_custom_config_payment_methods(methods or None)
    db.log_admin_action(admin["id"], "custom_config_payment_methods",
                        f"{methods or 'همه'} (پنل وب - {admin['username']})",
                        "setting", "custom_config_payment_methods")
    return {"ok": True}


@app.delete("/api/custom-config/pricing-tiers/{tier_id}")
def api_delete_pricing_tier(tier_id: int, admin=Depends(require_permission("panels")), _fa=Depends(require_full_access_tenant)):
    db.delete_pricing_tier(tier_id)
    db.log_admin_action(admin["id"], "pricing_tier_delete", str(tier_id), "setting", "pricing_tier")
    return {"ok": True}


# ------------------------------------------------------------- menu order --


@app.get("/api/settings/menu-order")
def api_menu_order_get(admin=Depends(require_permission("settings"))):
    settings = db.get_all_settings()
    order = db.get_menu_order()
    row_breaks = db.get_menu_row_breaks()
    break_set = set(row_breaks) if row_breaks is not None else None
    result = []
    try:
        customs = {f"custom_menu:{c['id']}": c for c in db.cm_list()}
    except Exception:
        customs = {}
    for key in order:
        custom = customs.get(key)
        if custom is not None:
            result.append({
                "key": key,
                "label": custom.get("title") or "کلید سفارشی",
                "admin_only": False,
                "togglable": True,
                "enabled": bool(custom.get("is_active", 1)),
                "has_text": True,
                "has_style": True,
                "text": custom.get("title") or "",
                "style": custom.get("style") or "",
                "break_before": (key in break_set) if break_set is not None else None,
                "custom_menu": True,
                "custom_kind": custom.get("kind") or "url",
                "custom_url": custom.get("url") or "",
                "custom_content": "\\n\\n".join(
                    str(part.get("text") or "") for part in (custom.get("parts") or [])
                    if part.get("type") == "text"
                ),
            })
            continue
        meta = MENU_BUTTON_META.get(key)
        if not meta:
            continue
        item = {
            "key": key, "label": meta["label"], "admin_only": meta["admin_only"],
            "togglable": meta["toggle_key"] is not None,
            "has_text": bool(meta.get("has_text")),
            "has_style": bool(meta.get("has_style")),
        }
        if meta["toggle_key"]:
            item["enabled"] = settings.get(meta["toggle_key"], "1") == "1"
        if meta.get("has_text"):
            item["text"] = settings.get(key, meta.get("default_text") or "")
        if meta.get("has_style"):
            item["style"] = settings.get(f"{key}_style", "")
        item["break_before"] = (key in break_set) if break_set is not None else None
        result.append(item)
    return result


class MenuButtonToggle(BaseModel):
    key: str
    enabled: Optional[bool] = None
    text: Optional[str] = None
    style: Optional[str] = None
    custom_kind: Optional[str] = None
    custom_url: Optional[str] = None
    custom_content: Optional[str] = None


def _apply_menu_button_toggles(buttons: Optional[list[MenuButtonToggle]]):
    for btn in buttons or []:
        if btn.key.startswith("custom_menu:"):
            try:
                custom_id = int(btn.key.split(":", 1)[1])
                fields = {}
                if btn.enabled is not None:
                    fields["is_active"] = 1 if btn.enabled else 0
                if btn.text is not None and btn.text.strip():
                    fields["title"] = btn.text.strip()[:40]
                if btn.style is not None and btn.style in ("", "primary", "success", "danger"):
                    fields["style"] = btn.style
                if btn.custom_kind is not None:
                    if btn.custom_kind not in ("url", "content"):
                        raise HTTPException(400, tr("نوع کلید نامعتبر است."))
                    fields["kind"] = btn.custom_kind
                if btn.custom_url is not None:
                    url = btn.custom_url.strip()
                    if re.fullmatch(r"@[A-Za-z0-9_]{4,32}", url):
                        url = "https://t.me/" + url[1:]
                    if url and not re.match(r"^(https?://|tg://)", url, re.I):
                        url = "https://" + url
                    if not url or len(url) > 512 or re.search(r"\s", url) or not re.match(r"^(https?://|tg://)", url, re.I):
                        raise HTTPException(400, tr("آدرس لینک نامعتبر است."))
                    fields["url"] = url
                if btn.custom_content is not None:
                    current = db.cm_get(custom_id) or {}
                    parts = current.get("parts") or []
                    # Keep media parts; replace only text content.
                    media = [p for p in parts if p.get("type") != "text"]
                    content = btn.custom_content.strip()
                    if len(content) > 4000:
                        raise HTTPException(400, tr("متن پیام حداکثر ۴۰۰۰ نویسه باشد."))
                    if content:
                        media.insert(0, {"type": "text", "text": content, "entities": []})
                    fields["parts"] = media
                db.cm_update(custom_id, **fields)
            except (ValueError, TypeError):
                pass
            continue
        meta = MENU_BUTTON_META.get(btn.key)
        if not meta:
            continue
        if meta["toggle_key"] and btn.enabled is not None:
            db.set_setting(meta["toggle_key"], "1" if btn.enabled else "0")
        if btn.text is not None and meta.get("has_text"):
            text = btn.text.strip()
            if text:
                db.set_setting(btn.key, text)
        if btn.style is not None and meta.get("has_style") and btn.style in button_registry.STYLE_CHOICES:
            db.set_setting(f"{btn.key}_style", btn.style)


class MenuOrderBody(BaseModel):
    order: list[str]
    buttons: Optional[list[MenuButtonToggle]] = None


@app.post("/api/settings/menu-order")
def api_menu_order_set(body: MenuOrderBody, admin=Depends(require_permission("settings"))):
    db.set_menu_order(body.order)
    db.cm_set_order([str(k).split(":", 1)[1] for k in body.order if str(k).startswith("custom_menu:")])
    _apply_menu_button_toggles(body.buttons)
    db.log_admin_action(admin["id"], "menu_order_change", f"ترتیب منوی ربات تغییر کرد (پنل وب - {admin['username']})", "setting", "menu_order")
    return {"ok": True}


class MenuLayoutBody(BaseModel):
    order: list[str]
    breaks: list[str]
    buttons: Optional[list[MenuButtonToggle]] = None


@app.post("/api/settings/menu-layout")
def api_menu_layout_set(body: MenuLayoutBody, admin=Depends(require_permission("settings"))):
    """مثل /settings/menu-order ولی علاوه بر ترتیب، چیدمان ردیف‌ها (کدام دکمه‌ها
    کنار هم و کدام‌ها در ردیف جدا قرار بگیرند) را هم ذخیره می‌کند - یعنی چیدمان
    آزاد (نه فقط بالا/پایین با تعداد ستون ثابت)."""
    # منوی اصلی می‌تواند شامل دکمه‌های سفارشی (custom_menu:<id>) هم باشد.
    # set_menu_order فقط کلیدهای ثابت را می‌پذیرد؛ بنابراین باید ترتیب دو نوع
    # دکمه جداگانه ذخیره شود، وگرنه دکمه‌های سفارشی بعد از بارگذاری مجدد به
    # انتهای فهرست برمی‌گردند.
    db.set_menu_order(body.order)
    db.cm_set_order([
        str(k).split(":", 1)[1]
        for k in body.order
        if str(k).startswith("custom_menu:")
    ])
    # شکست ردیف فعلاً فقط برای کلیدهای ثابت منوی اصلی پشتیبانی می‌شود.
    db.set_menu_row_breaks(body.breaks)
    _apply_menu_button_toggles(body.buttons)
    db.log_admin_action(admin["id"], "menu_order_change", f"چیدمان منوی ربات تغییر کرد (پنل وب - {admin['username']})", "setting", "menu_order")
    return {"ok": True}


# ------------------------------------- ساخت/حذف دکمه‌ی سفارشی منوی اصلی --
# تا قبل از این، ساخت دکمه‌ی سفارشی فقط از داخل بات ممکن بود و پنل وب فقط ویرایش و
# ترتیب را داشت. حالا ساخت و حذف هم از «استودیوی چیدمان دکمه‌های ربات» انجام می‌شود.

CM_MAX_BUTTONS = 30
CM_MAX_TITLE = 40
CM_MAX_TEXT = 4000


def _cm_clean_url(raw: str) -> str:
    url = (raw or "").strip()
    if re.fullmatch(r"@[A-Za-z0-9_]{4,32}", url):
        url = "https://t.me/" + url[1:]
    if url and not re.match(r"^(https?://|tg://)", url, re.I):
        url = "https://" + url
    ok_scheme = re.match(r"^tg://\S+$", url, re.I) or re.match(r"^https?://[^\s/:?#]+\.[^\s/:?#]+(:\d+)?([/?#]\S*)?$", url, re.I)
    if not url or len(url) > 512 or re.search(r"\s", url) or not ok_scheme:
        raise HTTPException(400, tr("آدرس لینک نامعتبر است."))
    return url


class CustomMenuButtonCreate(BaseModel):
    title: str
    kind: str = "url"
    url: str = ""
    content: str = ""
    style: str = ""


@app.post("/api/settings/custom-menu-buttons")
def api_custom_menu_button_create(body: CustomMenuButtonCreate, admin=Depends(require_permission("settings"))):
    title = (body.title or "").strip()
    if not title or len(title) > CM_MAX_TITLE:
        raise HTTPException(400, tr(f"متن دکمه باید بین ۱ تا {CM_MAX_TITLE} نویسه باشد."))
    if body.kind not in ("url", "content"):
        raise HTTPException(400, tr("نوع کلید نامعتبر است."))
    if body.style not in ("", "primary", "success", "danger"):
        raise HTTPException(400, tr("رنگ دکمه نامعتبر است."))
    if db.cm_count() >= CM_MAX_BUTTONS:
        raise HTTPException(400, tr(f"حداکثر {CM_MAX_BUTTONS} دکمه‌ی سفارشی مجاز است."))
    url, parts = "", []
    if body.kind == "url":
        url = _cm_clean_url(body.url)
    else:
        content = (body.content or "").strip()
        if not content:
            raise HTTPException(400, tr("متن پیام نمی‌تواند خالی باشد."))
        if len(content) > CM_MAX_TEXT:
            raise HTTPException(400, tr(f"متن پیام حداکثر {CM_MAX_TEXT} نویسه باشد."))
        parts = [{"type": "text", "text": content, "entities": []}]
    new_id = db.cm_create(title, body.kind, url, parts, body.style)
    db.log_admin_action(admin["id"], "cmb_create", f"دکمه‌ی سفارشی #{new_id}: {title} (پنل وب - {admin['username']})",
                        "setting", "custom_menu")
    return {"ok": True, "id": new_id, "key": f"custom_menu:{new_id}"}


@app.delete("/api/settings/custom-menu-buttons/{button_id}")
def api_custom_menu_button_delete(button_id: int, admin=Depends(require_permission("settings"))):
    btn = db.cm_get(button_id)
    if not btn:
        raise HTTPException(404, tr("این دکمه دیگر وجود ندارد."))
    db.cm_delete(button_id)
    # آیکون سفارشی کاشی مینی‌اپ این دکمه هم باید پاک شود تا در تنظیمات ماندگار نشود.
    try:
        icons = db.get_home_icons()
        if icons.pop(f"cm:{button_id}", None) is not None:
            db.set_home_icons(icons)
    except Exception:
        pass
    db.log_admin_action(admin["id"], "cmb_delete", f"دکمه‌ی سفارشی #{button_id}: {btn.get('title', '')} حذف شد (پنل وب - {admin['username']})",
                        "setting", "custom_menu")
    return {"ok": True}


CM_MEDIA_KINDS = ("photo", "video", "animation", "voice", "audio", "document", "sticker", "video_note")
CM_NO_CAPTION = ("sticker", "video_note")
CM_MAX_PARTS = 10
CM_MAX_PART_TEXT = 4096
CM_MAX_CAPTION = 1024
CM_MAX_UPLOAD = 50 * 1024 * 1024
CM_STYLES = ("", "primary", "success", "danger")
CM_MIME_RULES = {
    "photo": ("image/jpeg", "image/png", "image/webp"),
    "video": ("video/",),
    "animation": ("video/", "image/gif"),
    "voice": ("audio/ogg", "audio/opus"),
    "audio": ("audio/",),
    "sticker": ("image/webp", "video/webm"),
    "video_note": ("video/",),
}


def _cm_get_or_404(button_id: int) -> dict:
    btn = db.cm_get(button_id)
    if not btn:
        raise HTTPException(404, tr("این کلید دیگر وجود ندارد."))
    return btn


def _cm_content_or_400(button_id: int) -> dict:
    btn = _cm_get_or_404(button_id)
    if btn["kind"] != "content":
        raise HTTPException(400, tr("این کلید از نوع لینک است؛ ابتدا نوع آن را به «پیام» تغییر بده."))
    return btn


def _cm_part_or_404(parts: list, index: int) -> dict:
    if index < 0 or index >= len(parts):
        raise HTTPException(404, tr("این پیام دیگر وجود ندارد."))
    return parts[index]


def _cm_deliverable(btn: dict) -> bool:
    return bool(btn.get("url")) if btn.get("kind") == "url" else bool(btn.get("parts"))


def _cm_public(btn: dict, detail: bool = False) -> dict:
    parts = btn.get("parts") or []
    summary: dict = {}
    for p in parts:
        summary[p.get("type")] = summary.get(p.get("type"), 0) + 1
    out = {
        "id": btn["id"], "key": f"custom_menu:{btn['id']}", "title": btn.get("title") or "",
        "style": btn.get("style") or "", "kind": btn.get("kind") or "url", "url": btn.get("url") or "",
        "is_active": bool(btn.get("is_active")), "clicks": int(btn.get("clicks") or 0),
        "parts_count": len(parts), "summary": summary, "deliverable": _cm_deliverable(btn),
    }
    if detail:
        out["parts"] = [
            {"index": i, "type": p.get("type"), "text": p.get("text") or "",
             "has_file": bool(p.get("file_id")), "rich": bool(p.get("entities"))}
            for i, p in enumerate(parts)
        ]
    return out


def _cm_log(admin: dict, action: str, detail: str) -> None:
    db.log_admin_action(admin["id"], action, f"{detail} (پنل وب - {admin['username']})", "setting", "custom_menu")


@app.get("/api/custom-menu")
def api_cm_list(admin=Depends(require_permission("settings")), _mt=Depends(require_full_access_tenant)):
    by_key = {f"custom_menu:{b['id']}": b for b in db.cm_list()}
    return {
        "items": [_cm_public(by_key[k]) for k in db.get_menu_order() if k in by_key],
        "inline_enabled": db.get_setting("main_menu_inline_enabled", "0") == "1",
        "limits": {"buttons": CM_MAX_BUTTONS, "parts": CM_MAX_PARTS, "title": CM_MAX_TITLE,
                   "text": CM_MAX_PART_TEXT, "caption": CM_MAX_CAPTION, "upload_mb": CM_MAX_UPLOAD // (1024 * 1024)},
    }


@app.get("/api/custom-menu/{button_id}")
def api_cm_get(button_id: int, admin=Depends(require_permission("settings")), _mt=Depends(require_full_access_tenant)):
    return _cm_public(_cm_get_or_404(button_id), detail=True)


class CmCreateBody(BaseModel):
    title: str
    kind: str = "url"
    url: str = ""
    style: str = ""
    content: str = ""


@app.post("/api/custom-menu")
def api_cm_create(body: CmCreateBody, admin=Depends(require_permission("settings")), _mt=Depends(require_full_access_tenant)):
    title = (body.title or "").strip()
    if not title or len(title) > CM_MAX_TITLE:
        raise HTTPException(400, tr(f"متن دکمه باید بین ۱ تا {CM_MAX_TITLE} نویسه باشد."))
    if body.kind not in ("url", "content"):
        raise HTTPException(400, tr("نوع کلید نامعتبر است."))
    if body.style not in CM_STYLES:
        raise HTTPException(400, tr("رنگ دکمه نامعتبر است."))
    if db.cm_count() >= CM_MAX_BUTTONS:
        raise HTTPException(400, tr(f"حداکثر {CM_MAX_BUTTONS} دکمه‌ی سفارشی مجاز است."))
    url, parts = "", []
    if body.kind == "url":
        url = _cm_clean_url(body.url)
    else:
        content = (body.content or "").strip()
        if len(content) > CM_MAX_PART_TEXT:
            raise HTTPException(400, tr(f"متن پیام حداکثر {CM_MAX_PART_TEXT} نویسه باشد."))
        if content:
            parts = [{"type": "text", "text": content, "entities": []}]
    new_id = db.cm_create(title, body.kind, url, parts, body.style)
    if not parts and body.kind == "content":
        db.cm_update(new_id, is_active=0)
    _cm_log(admin, "cmb_create", f"دکمه‌ی سفارشی #{new_id}: {title}")
    return _cm_public(db.cm_get(new_id), detail=True)


class CmUpdateBody(BaseModel):
    title: Optional[str] = None
    style: Optional[str] = None
    is_active: Optional[bool] = None
    kind: Optional[str] = None
    url: Optional[str] = None


@app.put("/api/custom-menu/{button_id}")
def api_cm_update(button_id: int, body: CmUpdateBody, admin=Depends(require_permission("settings")),
                  _mt=Depends(require_full_access_tenant)):
    btn = _cm_get_or_404(button_id)
    fields: dict = {}
    if body.title is not None:
        title = body.title.strip()
        if not title or len(title) > CM_MAX_TITLE:
            raise HTTPException(400, tr(f"متن دکمه باید بین ۱ تا {CM_MAX_TITLE} نویسه باشد."))
        fields["title"] = title
    if body.style is not None:
        if body.style not in CM_STYLES:
            raise HTTPException(400, tr("رنگ دکمه نامعتبر است."))
        fields["style"] = body.style
    kind = body.kind or btn["kind"]
    if kind not in ("url", "content"):
        raise HTTPException(400, tr("نوع کلید نامعتبر است."))
    if kind != btn["kind"]:
        if kind == "url":
            fields.update(kind="url", url=_cm_clean_url(body.url or ""), parts=[])
        else:
            fields.update(kind="content", url="")
    elif kind == "url" and body.url is not None:
        fields["url"] = _cm_clean_url(body.url)
    merged = {**btn, **fields}
    if body.is_active is not None:
        if body.is_active and not _cm_deliverable(merged):
            raise HTTPException(400, tr("این کلید هنوز محتوایی ندارد؛ اول لینک یا پیام آن را ثبت کن."))
        fields["is_active"] = 1 if body.is_active else 0
    elif not _cm_deliverable(merged):
        fields["is_active"] = 0
    if fields:
        db.cm_update(button_id, **fields)
        _cm_log(admin, "cmb_edit", f"دکمه‌ی سفارشی #{button_id} ویرایش شد")
    return _cm_public(db.cm_get(button_id), detail=True)


@app.delete("/api/custom-menu/{button_id}")
def api_cm_delete(button_id: int, admin=Depends(require_permission("settings")), _mt=Depends(require_full_access_tenant)):
    return api_custom_menu_button_delete(button_id, admin)


class CmMoveBody(BaseModel):
    direction: str


@app.post("/api/custom-menu/{button_id}/move")
def api_cm_move(button_id: int, body: CmMoveBody, admin=Depends(require_permission("settings")),
                _mt=Depends(require_full_access_tenant)):
    if body.direction not in ("up", "down"):
        raise HTTPException(400, tr("جهت نامعتبر است."))
    _cm_get_or_404(button_id)
    order = db.get_menu_order()
    slots = [i for i, k in enumerate(order) if k.startswith("custom_menu:")]
    customs = [order[i] for i in slots]
    i = customs.index(f"custom_menu:{button_id}")
    j = i - 1 if body.direction == "up" else i + 1
    if 0 <= j < len(customs):
        customs[i], customs[j] = customs[j], customs[i]
        for slot, key in zip(slots, customs):
            order[slot] = key
        db.set_menu_order(order)
        db.cm_set_order([int(k.split(":", 1)[1]) for k in customs])
        _cm_log(admin, "cmb_edit", f"ترتیب دکمه‌ی سفارشی #{button_id} تغییر کرد")
    return {"ok": True}


class CmTextBody(BaseModel):
    text: str


def _cm_check_text(text: str, kind: str) -> str:
    text = (text or "").strip()
    if kind == "text" and not text:
        raise HTTPException(400, tr("متن پیام نمی‌تواند خالی باشد."))
    if kind in CM_NO_CAPTION and text:
        raise HTTPException(400, tr("این نوع پیام کپشن ندارد."))
    limit = CM_MAX_PART_TEXT if kind == "text" else CM_MAX_CAPTION
    if len(text) > limit:
        raise HTTPException(400, tr(f"حداکثر {limit} نویسه مجاز است."))
    return text


@app.post("/api/custom-menu/{button_id}/parts/text")
def api_cm_part_add_text(button_id: int, body: CmTextBody, admin=Depends(require_permission("settings")),
                         _mt=Depends(require_full_access_tenant)):
    btn = _cm_content_or_400(button_id)
    parts = list(btn["parts"])
    if len(parts) >= CM_MAX_PARTS:
        raise HTTPException(400, tr(f"حداکثر {CM_MAX_PARTS} پیام مجاز است."))
    parts.append({"type": "text", "text": _cm_check_text(body.text, "text"), "entities": []})
    db.cm_update(button_id, parts=parts)
    _cm_log(admin, "cmb_edit", f"پیام متنی به دکمه‌ی سفارشی #{button_id} اضافه شد")
    return _cm_public(db.cm_get(button_id), detail=True)


def _cm_check_media(kind: str, content_type: str, filename: str) -> None:
    rules = CM_MIME_RULES.get(kind)
    if rules is None:
        return
    ctype = (content_type or "").lower()
    if any(ctype.startswith(r) for r in rules):
        return
    if kind == "sticker" and (filename or "").lower().endswith(".tgs"):
        return
    raise HTTPException(400, tr("فرمت فایل با نوع پیام انتخاب‌شده سازگار نیست."))


@app.post("/api/custom-menu/{button_id}/parts/media")
async def api_cm_part_add_media(
    button_id: int, file: UploadFile = File(...), kind: str = Form(...), caption: str = Form(""),
    admin=Depends(require_permission("settings")), _mt=Depends(require_full_access_tenant),
):
    btn = await asyncio.to_thread(_cm_content_or_400, button_id)
    if len(btn["parts"]) >= CM_MAX_PARTS:
        raise HTTPException(400, tr(f"حداکثر {CM_MAX_PARTS} پیام مجاز است."))
    if kind not in CM_MEDIA_KINDS:
        raise HTTPException(400, tr("نوع پیام نامعتبر است."))
    caption = _cm_check_text(caption, kind)
    filename = file.filename or "file"
    _cm_check_media(kind, file.content_type, filename)
    data = await file.read(CM_MAX_UPLOAD + 1)
    if not data:
        raise HTTPException(400, tr("فایل انتخاب‌شده خالی است."))
    if len(data) > CM_MAX_UPLOAD:
        raise HTTPException(400, tr(f"حجم فایل نباید بیشتر از {CM_MAX_UPLOAD // (1024 * 1024)} مگابایت باشد."))
    file_id = await tg_upload_media_get_file_id(
        _bot_token(), _tenant_owner_chat_id(), kind, data, filename=filename,
        content_type=file.content_type or "application/octet-stream",
    )
    if not file_id:
        raise HTTPException(502, tr("آپلود فایل در تلگرام ناموفق بود. ربات باید روشن باشد و مالک ربات را استارت کرده باشد."))
    fresh = await asyncio.to_thread(_cm_content_or_400, button_id)
    parts = list(fresh["parts"])
    if len(parts) >= CM_MAX_PARTS:
        raise HTTPException(400, tr(f"حداکثر {CM_MAX_PARTS} پیام مجاز است."))
    parts.append({"type": kind, "file_id": file_id, "text": caption, "entities": []})
    await asyncio.to_thread(db.cm_update, button_id, parts=parts)
    await asyncio.to_thread(_cm_log, admin, "cmb_edit", f"پیام {kind} به دکمه‌ی سفارشی #{button_id} اضافه شد")
    return _cm_public(await asyncio.to_thread(db.cm_get, button_id), detail=True)


@app.put("/api/custom-menu/{button_id}/parts/{index}")
def api_cm_part_edit(button_id: int, index: int, body: CmTextBody, admin=Depends(require_permission("settings")),
                     _mt=Depends(require_full_access_tenant)):
    parts = list(_cm_content_or_400(button_id)["parts"])
    part = _cm_part_or_404(parts, index)
    text = _cm_check_text(body.text, part.get("type"))
    if text != (part.get("text") or ""):
        parts[index] = {**part, "text": text, "entities": []}
        db.cm_update(button_id, parts=parts)
        _cm_log(admin, "cmb_edit", f"پیام {index + 1} دکمه‌ی سفارشی #{button_id} ویرایش شد")
    return _cm_public(db.cm_get(button_id), detail=True)


@app.delete("/api/custom-menu/{button_id}/parts/{index}")
def api_cm_part_delete(button_id: int, index: int, admin=Depends(require_permission("settings")),
                       _mt=Depends(require_full_access_tenant)):
    btn = _cm_content_or_400(button_id)
    parts = list(btn["parts"])
    _cm_part_or_404(parts, index)
    parts.pop(index)
    fields = {"parts": parts}
    if not parts:
        fields["is_active"] = 0
    db.cm_update(button_id, **fields)
    _cm_log(admin, "cmb_edit", f"پیام {index + 1} دکمه‌ی سفارشی #{button_id} حذف شد")
    return _cm_public(db.cm_get(button_id), detail=True)


@app.post("/api/custom-menu/{button_id}/parts/{index}/move")
def api_cm_part_move(button_id: int, index: int, body: CmMoveBody, admin=Depends(require_permission("settings")),
                     _mt=Depends(require_full_access_tenant)):
    if body.direction not in ("up", "down"):
        raise HTTPException(400, tr("جهت نامعتبر است."))
    parts = list(_cm_content_or_400(button_id)["parts"])
    _cm_part_or_404(parts, index)
    j = index - 1 if body.direction == "up" else index + 1
    if 0 <= j < len(parts):
        parts[index], parts[j] = parts[j], parts[index]
        db.cm_update(button_id, parts=parts)
        _cm_log(admin, "cmb_edit", f"ترتیب پیام‌های دکمه‌ی سفارشی #{button_id} تغییر کرد")
    return _cm_public(db.cm_get(button_id), detail=True)


@app.get("/api/custom-menu/{button_id}/parts/{index}/file")
async def api_cm_part_file(button_id: int, index: int, admin=Depends(require_permission("settings")),
                           _mt=Depends(require_full_access_tenant)):
    btn = await asyncio.to_thread(_cm_get_or_404, button_id)
    part = _cm_part_or_404(btn["parts"], index)
    if not part.get("file_id"):
        raise HTTPException(404, tr("این پیام فایل ندارد."))
    result = await fetch_telegram_file(_bot_token(), part["file_id"])
    if not result:
        raise HTTPException(502, tr("دریافت فایل از تلگرام ناموفق بود."))
    content, content_type = result
    return Response(content=content, media_type=content_type,
                    headers={"Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff"})


@app.post("/api/custom-menu/{button_id}/preview")
async def api_cm_preview(button_id: int, admin=Depends(require_owner), _mt=Depends(require_full_access_tenant)):
    btn = await asyncio.to_thread(_cm_content_or_400, button_id)
    parts = btn["parts"]
    if not parts:
        raise HTTPException(400, tr("محتوایی برای پیش‌نمایش نیست."))
    chat_id = _tenant_owner_chat_id()
    sent = 0
    for part in parts:
        if await tg_send_saved_part(_bot_token(), chat_id, part):
            sent += 1
        await asyncio.sleep(0.05)
    if not sent:
        raise HTTPException(502, tr("ارسال پیش‌نمایش ناموفق بود. مالک ربات باید ربات را استارت کرده باشد."))
    return {"ok": True, "sent": sent, "total": len(parts)}


# ------------------------------------------------ بخش «مینی‌اپ» شخصی‌سازی وب --
# آیکون کاشی‌های صفحه‌ی خانه + ظاهر مینی‌اپ (تم، متن بنر، لوگوی هدر). همان داده‌ای که
# پنل مدیریت داخل خود مینی‌اپ ویرایش می‌کند (miniapp_home_icons / miniapp_theme / ...)؛
# بنرهای کاروسل هم در صفحه‌ی «بنرها» (همین پنل) ویرایش می‌شوند.

import home_tiles as _home_tiles

_MA_ICON_DATA_RE = re.compile(r"^data:image/(png|jpeg|webp|gif);base64,[A-Za-z0-9+/=]+$")
_MA_HEADER_MAX = 2 * 1024 * 1024


def _ma_clean_icon(value: str) -> str:
    v = (value or "").strip()
    if not v:
        return ""
    if v.startswith("data:image/"):
        if not _MA_ICON_DATA_RE.match(v) or len(v) > int(_home_tiles.MAX_HOME_ICON_BYTES * 1.4):
            raise HTTPException(400, tr("تصویر آیکون نامعتبر یا بیش از حد بزرگ است."))
        return v
    if len(v) > 16 or "<" in v or ">" in v:
        raise HTTPException(400, tr("آیکون باید یک ایموجی کوتاه یا یک تصویر باشد."))
    return v


def _ma_icon_items() -> list:
    icons = db.get_home_icons()
    items = [{"key": k, "label": label, "icon": icons.get(k, "")} for k, label in _home_tiles.HOME_TILE_LABELS.items()]
    # دکمه‌های سفارشی فقط روی بات اصلی در مینی‌اپ نمایش داده می‌شوند.
    if _current_tenant.get().slug:
        return items
    try:
        for b in db.cm_list():
            key = f"cm:{b['id']}"
            items.append({"key": key, "label": b.get("title") or "دکمه سفارشی", "icon": icons.get(key, ""), "custom": True})
    except Exception:
        pass
    return items


def _ma_state() -> dict:
    theme = db.get_setting("miniapp_theme", "clean-light")
    if theme not in _home_tiles.MINIAPP_THEMES:
        theme = "clean-light"
    return {
        "icons": _ma_icon_items(),
        "store_name": db.get_setting("store_name", "") or "",
        "banner_text": db.get_setting("miniapp_banner_text", "اتصال امن و پایدار برقرار است") or "",
        "theme": theme,
        "themes": [{"id": k, "label": v} for k, v in _home_tiles.MINIAPP_THEMES.items()],
        "header_image": db.get_setting("header_image_data", "") or "",
    }


@app.get("/api/settings/miniapp")
def api_miniapp_get(admin=Depends(require_permission("settings"))):
    return _ma_state()


class MiniappIconsBody(BaseModel):
    icons: Dict[str, str]


@app.post("/api/settings/miniapp/icons")
def api_miniapp_icons_save(body: MiniappIconsBody, admin=Depends(require_permission("settings"))):
    valid = {it["key"] for it in _ma_icon_items()}
    clean = {}
    for key, value in body.icons.items():
        if key not in valid:
            continue
        icon = _ma_clean_icon(value)
        if icon:
            clean[key] = icon
    db.set_home_icons(clean)
    db.log_admin_action(admin["id"], "setting_change", f"آیکون‌های مینی‌اپ ذخیره شد (پنل وب - {admin['username']})",
                        "setting", "miniapp_home_icons")
    return {"ok": True, "state": _ma_state()}


@app.post("/api/settings/miniapp/icons/upload")
async def api_miniapp_icon_upload(photo: UploadFile = File(...), admin=Depends(require_permission("settings"))):
    if photo.content_type not in ("image/png", "image/jpeg", "image/webp", "image/gif"):
        raise HTTPException(400, tr("فقط فایل PNG، JPG، WEBP یا GIF پذیرفته می‌شود."))
    data = await photo.read()
    if len(data) > _home_tiles.MAX_HOME_ICON_BYTES:
        raise HTTPException(400, tr("حجم آیکون نباید بیشتر از ۲۵۶ کیلوبایت باشد."))
    return {"ok": True, "image": f"data:{photo.content_type};base64,{base64.b64encode(data).decode('ascii')}"}


class MiniappBrandingBody(BaseModel):
    store_name: str
    banner_text: str
    theme: str


@app.post("/api/settings/miniapp/branding")
def api_miniapp_branding_save(body: MiniappBrandingBody, admin=Depends(require_permission("settings"))):
    store_name = body.store_name.strip()
    banner_text = body.banner_text.strip()
    if not store_name or len(store_name) > 40:
        raise HTTPException(400, tr("نام فروشگاه باید بین ۱ تا ۴۰ نویسه باشد."))
    if not banner_text or len(banner_text) > 80:
        raise HTTPException(400, tr("متن بنر باید بین ۱ تا ۸۰ نویسه باشد."))
    if body.theme not in _home_tiles.MINIAPP_THEMES:
        raise HTTPException(400, tr("این تم معتبر نیست."))
    db.set_setting("store_name", store_name)
    db.set_setting("miniapp_banner_text", banner_text)
    db.set_setting("miniapp_theme", body.theme)
    db.log_admin_action(admin["id"], "setting_change", f"ظاهر مینی‌اپ ذخیره شد (پنل وب - {admin['username']})",
                        "setting", "miniapp_branding")
    return {"ok": True, "state": _ma_state()}


@app.post("/api/settings/miniapp/header-image")
async def api_miniapp_header_upload(photo: UploadFile = File(...), admin=Depends(require_permission("settings"))):
    if not photo.content_type or not photo.content_type.startswith("image/") or "svg" in photo.content_type:
        raise HTTPException(400, tr("فقط فایل عکس (PNG، JPG، WEBP) پذیرفته می‌شود."))
    data = await photo.read()
    if len(data) > _MA_HEADER_MAX:
        raise HTTPException(400, tr("حجم عکس نباید بیشتر از ۲ مگابایت باشد."))
    uri = f"data:{photo.content_type};base64,{base64.b64encode(data).decode('ascii')}"
    db.set_setting("header_image_data", uri)
    db.log_admin_action(admin["id"], "setting_change", f"لوگوی هدر مینی‌اپ تغییر کرد (پنل وب - {admin['username']})",
                        "setting", "miniapp_header_image")
    return {"ok": True, "header_image": uri}


@app.delete("/api/settings/miniapp/header-image")
def api_miniapp_header_delete(admin=Depends(require_permission("settings"))):
    db.set_setting("header_image_data", "")
    return {"ok": True}


# ------------------------------------------------ لوگوی فروشگاه وب (آپلود) --
_WEB_LOGO_MAX = 1024 * 1024


def _sniff_logo_mime(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"GIF8":
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return ""


@app.get("/api/settings/web-store/logo")
def api_web_logo_get(admin=Depends(require_permission("settings"))):
    uri = (db.get_setting("web_store_logo_data", "") or "").strip()
    return {"has_upload": bool(uri), "preview": uri or None,
            "url": (db.get_setting("web_store_logo", "") or "").strip()}


@app.post("/api/settings/web-store/logo")
async def api_web_logo_upload(photo: UploadFile = File(...), admin=Depends(require_permission("settings"))):
    data = await photo.read()
    if len(data) > _WEB_LOGO_MAX:
        raise HTTPException(400, tr("حجم لوگو نباید بیشتر از ۱ مگابایت باشد."))
    mime = _sniff_logo_mime(data)
    if not mime:
        raise HTTPException(400, tr("فقط فایل PNG، JPG، WEBP یا GIF پذیرفته می‌شود."))
    uri = f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"
    db.set_setting("web_store_logo_data", uri)
    db.log_admin_action(admin["id"], "setting_change", f"لوگوی فروشگاه وب آپلود شد (پنل وب - {admin['username']})",
                        "setting", "web_store_logo")
    return {"ok": True, "preview": uri}


@app.delete("/api/settings/web-store/logo")
def api_web_logo_delete(admin=Depends(require_permission("settings"))):
    db.set_setting("web_store_logo_data", "")
    db.log_admin_action(admin["id"], "setting_change", f"لوگوی آپلودشده‌ی فروشگاه وب حذف شد (پنل وب - {admin['username']})",
                        "setting", "web_store_logo")
    return {"ok": True}


# ------------------------------------------------ تنظیمات کامل کارت بانکی --
# کارت‌به‌کارت دستی: وضعیت، کارت اصلی، عکس کارت، چند کارت با درصد نمایش، شرط نمایش
# کارت، مدت ثابت‌ماندن کارت برای خریدار و حذف خودکار پیام کارت. (کارت‌به‌کارت خودکار با
# پیامک بانک و ظاهر پیام کارت در بخش‌های خودشان در همین تب هستند.)

def _bc_normalize_number(raw: str) -> str:
    v = (raw or "").strip()
    v = v.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
    v = re.sub(r"[\s\-_]", "", v)
    if not v:
        return ""
    if re.fullmatch(r"\d{16}", v):
        return v
    if re.fullmatch(r"(?i)IR\d{24}", v):
        return v.upper()
    raise HTTPException(400, tr("شماره کارت باید ۱۶ رقم (یا شبا با IR و ۲۴ رقم) باشد."))


def _bc_card_row(r, pct: dict) -> dict:
    keys = r.keys()
    return {
        "id": r["id"], "card_number": r["card_number"], "holder_name": r["holder_name"] or "",
        "bank_name": r["bank_name"] or "", "weight": int(r["weight"] or 0), "is_active": bool(r["is_active"]),
        "percent": pct.get(r["id"]),
        "has_photo": bool(r["photo_file_id"]) if "photo_file_id" in keys else False,
        "description_template": (r["description_template"] if "description_template" in keys else "") or "",
    }


def _bc_state() -> dict:
    min_purchases, min_days = db.get_card_gate_settings()
    pct = db.payment_card_percentages()
    try:
        history = json.loads(db.get_setting("card_number_history", "") or "[]")
    except ValueError:
        history = []
    return {
        "enabled": db.get_setting("card_to_card_enabled", "1") == "1",
        "card_number": db.get_setting("card_number", "") or "",
        "card_holder": db.get_setting("card_holder", "") or "",
        "bank_name": db.get_setting("card_bank_name", "") or "",
        "has_photo": bool(db.get_setting("card_photo_file_id", "")),
        "sticky_minutes": int(db.get_setting("card_sticky_minutes", "60") or 60),
        "gate_min_purchases": min_purchases,
        "gate_min_days": min_days,
        "autodelete_seconds": int(db.get_setting("card_msg_autodelete_seconds", "0") or 0),
        "history": [h for h in history if isinstance(h, dict)][-10:],
        "cards": [_bc_card_row(r, pct) for r in db.list_payment_cards()],
    }


@app.get("/api/settings/bank-card")
def api_bank_card_get(admin=Depends(require_permission("settings"))):
    return _bc_state()


class BankCardSettingsBody(BaseModel):
    enabled: bool
    card_number: str = ""
    card_holder: str = ""
    bank_name: str = ""
    sticky_minutes: int = 60
    gate_min_purchases: int = 0
    gate_min_days: int = 0
    autodelete_seconds: int = 0


@app.post("/api/settings/bank-card")
def api_bank_card_save(body: BankCardSettingsBody, admin=Depends(require_permission("settings"))):
    number = _bc_normalize_number(body.card_number)
    if len(body.card_holder.strip()) > 80 or len(body.bank_name.strip()) > 40:
        raise HTTPException(400, tr("نام صاحب کارت یا نام بانک بیش از حد طولانی است."))
    if not 1 <= body.sticky_minutes <= 10080:
        raise HTTPException(400, tr("مدت ثابت‌ماندن کارت باید بین ۱ تا ۱۰۰۸۰ دقیقه باشد."))
    if not (0 <= body.gate_min_purchases <= 100000 and 0 <= body.gate_min_days <= 36500):
        raise HTTPException(400, tr("مقادیر شرط نمایش کارت نامعتبر است."))
    if not 0 <= body.autodelete_seconds <= 86400:
        raise HTTPException(400, tr("زمان حذف خودکار باید بین ۰ تا ۸۶۴۰۰ ثانیه باشد."))
    old_number = db.get_setting("card_number", "") or ""
    db.set_setting("card_to_card_enabled", "1" if body.enabled else "0")
    db.set_setting("card_number", number)  # تاریخچه‌ی کارت جایگزین‌شده داخل set_setting ثبت می‌شود
    db.set_setting("card_holder", body.card_holder.strip())
    db.set_setting("card_bank_name", body.bank_name.strip())
    db.set_setting("card_sticky_minutes", str(body.sticky_minutes))
    db.set_setting("card_gate_min_purchases", str(body.gate_min_purchases))
    db.set_setting("card_gate_min_days", str(body.gate_min_days))
    db.set_setting("card_msg_autodelete_seconds", str(body.autodelete_seconds))
    detail = "تنظیمات کارت بانکی ذخیره شد"
    if number != old_number:
        detail = f"شماره کارت جدید: {number} | به نام: {body.card_holder.strip()} | بانک: {body.bank_name.strip() or '-'}"
    db.log_admin_action(admin["id"], "card_change", f"{detail} (پنل وب - {admin['username']})", "setting", "card")
    return {"ok": True, "state": _bc_state()}


@app.post("/api/settings/bank-card/photo")
async def api_bank_card_photo_upload(photo: UploadFile = File(...), card_id: Optional[int] = Form(None),
                                     admin=Depends(require_permission("settings"))):
    ctype = (photo.content_type or "").lower()
    if ctype not in ("image/jpeg", "image/png", "image/webp"):
        raise HTTPException(400, tr("فقط تصویر JPG، PNG یا WEBP مجاز است."))
    content = await photo.read()
    if not content:
        raise HTTPException(400, tr("فایل انتخاب‌شده خالی است."))
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(400, tr("حجم تصویر نباید بیشتر از ۱۰ مگابایت باشد."))
    if card_id is not None and not db.get_payment_card(card_id):
        raise HTTPException(404, tr("کارت پیدا نشد."))
    file_id = await tg_upload_photo_get_file_id(_bot_token(), _tenant_owner_chat_id(), content,
                                                filename=photo.filename or "card.jpg", content_type=ctype)
    if not file_id:
        raise HTTPException(502, tr("آپلود تصویر در تلگرام ناموفق بود. ربات باید روشن باشد و مالک ربات را استارت کرده باشد."))
    if card_id is None:
        db.set_setting("card_photo_file_id", file_id)
    else:
        db.update_payment_card(card_id, photo_file_id=file_id)
    db.log_admin_action(admin["id"], "card_change", f"عکس کارت تغییر کرد (پنل وب - {admin['username']})", "setting", "card")
    return {"ok": True, "state": _bc_state()}


@app.delete("/api/settings/bank-card/photo")
def api_bank_card_photo_delete(card_id: Optional[int] = None, admin=Depends(require_permission("settings"))):
    if card_id is None:
        db.set_setting("card_photo_file_id", "")
    else:
        if not db.get_payment_card(card_id):
            raise HTTPException(404, tr("کارت پیدا نشد."))
        db.update_payment_card(card_id, photo_file_id=None)
    return {"ok": True, "state": _bc_state()}


class PaymentCardBody(BaseModel):
    card_number: str
    holder_name: str = ""
    bank_name: str = ""
    weight: int = 1
    description_template: str = ""


def _bc_validate_card(body: PaymentCardBody) -> tuple:
    number = _bc_normalize_number(body.card_number)
    if not number:
        raise HTTPException(400, tr("شماره کارت را وارد کنید."))
    if not 0 <= body.weight <= 1000:
        raise HTTPException(400, tr("وزن (سهم نمایش) باید بین ۰ تا ۱۰۰۰ باشد."))
    if len(body.holder_name.strip()) > 80 or len(body.bank_name.strip()) > 40:
        raise HTTPException(400, tr("نام صاحب کارت یا نام بانک بیش از حد طولانی است."))
    if len(body.description_template) > 1500:
        raise HTTPException(400, tr("توضیحات حداکثر ۱۵۰۰ نویسه باشد."))
    return number, body.holder_name.strip(), body.bank_name.strip(), body.weight, body.description_template.strip()


@app.post("/api/settings/bank-card/cards")
def api_bank_card_create(body: PaymentCardBody, admin=Depends(require_permission("settings"))):
    number, holder, bank, weight, desc = _bc_validate_card(body)
    card_id = db.create_payment_card(number, holder, bank, weight)
    if desc:
        db.update_payment_card(card_id, description_template=desc)
    db.log_admin_action(admin["id"], "payment_card_add", f"کارت #{card_id} با وزن {weight} اضافه شد (پنل وب - {admin['username']}).",
                        "setting", "card")
    return {"ok": True, "state": _bc_state()}


@app.put("/api/settings/bank-card/cards/{card_id}")
def api_bank_card_update(card_id: int, body: PaymentCardBody, admin=Depends(require_permission("settings"))):
    if not db.get_payment_card(card_id):
        raise HTTPException(404, tr("کارت پیدا نشد."))
    number, holder, bank, weight, desc = _bc_validate_card(body)
    db.update_payment_card(card_id, card_number=number, holder_name=holder, bank_name=bank, weight=weight,
                           description_template=desc)
    db.log_admin_action(admin["id"], "payment_card_update", f"کارت #{card_id} ویرایش شد (پنل وب - {admin['username']}).",
                        "setting", "card")
    return {"ok": True, "state": _bc_state()}


@app.post("/api/settings/bank-card/cards/{card_id}/toggle")
def api_bank_card_toggle(card_id: int, admin=Depends(require_permission("settings"))):
    if not db.get_payment_card(card_id):
        raise HTTPException(404, tr("کارت پیدا نشد."))
    db.toggle_payment_card(card_id)
    return {"ok": True, "state": _bc_state()}


@app.delete("/api/settings/bank-card/cards/{card_id}")
def api_bank_card_delete(card_id: int, admin=Depends(require_permission("settings"))):
    if not db.get_payment_card(card_id):
        raise HTTPException(404, tr("کارت پیدا نشد."))
    db.delete_payment_card(card_id)
    db.log_admin_action(admin["id"], "payment_card_delete", f"کارت #{card_id} حذف شد (پنل وب - {admin['username']}).",
                        "setting", "card")
    return {"ok": True, "state": _bc_state()}


# --------------------------------------------------- تب مستقل «دکمه‌های ربات» --
# رجیستری عمومی کاستوم‌سازی دکمه‌ها (button_registry.py): پنل مدیریت، مسیر
# خرید، حساب کاربری، روش‌های پرداخت + درگاه‌های سفارشی. منوی اصلی بات از قبل
# ویرایشگر مخصوص خودش را دارد (بالاتر: /api/settings/menu-order|menu-layout)
# و عمداً اینجا تکرار نشده.


@app.get("/api/buttons")
def api_buttons_registry(admin=Depends(require_permission("settings"))):
    return button_registry.build_registry(db)


class ButtonItemUpdateBody(BaseModel):
    group: str
    key: str
    text: Optional[str] = None
    style: Optional[str] = None
    enabled: Optional[bool] = None


@app.post("/api/buttons/item")
def api_buttons_update_item(body: ButtonItemUpdateBody, admin=Depends(require_permission("settings"))):
    try:
        button_registry.update_item(db, body.group, body.key, text=body.text, style=body.style, enabled=body.enabled)
    except ValueError as e:
        raise HTTPException(400, str(e))
    db.log_admin_action(
        admin["id"], "button_customize",
        f"دکمه‌ی «{body.key}» در گروه «{body.group}» ویرایش شد (پنل وب - {admin['username']})",
        "setting", f"{body.group}:{body.key}",
    )
    return {"ok": True}


class ButtonOrderUpdateBody(BaseModel):
    group: str
    order: list[str]


@app.post("/api/buttons/order")
def api_buttons_update_order(body: ButtonOrderUpdateBody, admin=Depends(require_permission("settings"))):
    try:
        button_registry.update_order(db, body.group, body.order)
    except ValueError as e:
        raise HTTPException(400, str(e))
    db.log_admin_action(
        admin["id"], "button_reorder",
        f"ترتیب گروه «{body.group}» تغییر کرد (پنل وب - {admin['username']})",
        "setting", body.group,
    )
    return {"ok": True}


class ButtonLayoutBody(BaseModel):
    group: str
    order: list[str]
    breaks: list[str] = []


@app.post("/api/buttons/layout")
def api_buttons_update_layout(body: ButtonLayoutBody, admin=Depends(require_permission("settings"))):
    try:
        button_registry.update_layout(db, body.group, body.order, body.breaks)
    except ValueError as e:
        raise HTTPException(400, str(e))
    db.log_admin_action(
        admin["id"], "button_reorder",
        f"چیدمان گروه «{body.group}» تغییر کرد (پنل وب - {admin['username']})",
        "setting", body.group,
    )
    return {"ok": True}


class AdminItemCategoriesBody(BaseModel):
    overrides: dict[str, str]


@app.post("/api/buttons/admin-item-categories")
def api_buttons_admin_item_categories(body: AdminItemCategoriesBody, admin=Depends(require_permission("settings"))):
    try:
        button_registry.set_admin_item_categories(db, body.overrides)
    except ValueError as e:
        raise HTTPException(400, str(e))
    db.log_admin_action(
        admin["id"], "button_reorder",
        f"دسته‌ی دکمه‌های پنل مدیریت جابجا شد (پنل وب - {admin['username']})",
        "setting", "admin_item_categories",
    )
    return {"ok": True}


# ------------------------------------------------------- main menu display --
# این سه تنظیم با «ترتیب منو»/«چیدمان منو» بالا فرق دارند: آن‌ها ترتیب و
# گروه‌بندی آیتم‌های منو را کنترل می‌کنند، این‌ها نوع نمایش منو (Reply در
# مقابل Inline) و چیدمان فیزیکی دکمه‌ها (تعداد دکمه در هر ردیف) را کنترل
# می‌کنند - معادل adm_main_menu_settings در ربات.


@app.get("/api/settings/main-menu-display")
def api_main_menu_display_get(admin=Depends(require_permission("settings"))):
    return {
        "reply_enabled": db.get_setting("main_menu_reply_enabled", "1") == "1",
        "inline_enabled": db.get_setting("main_menu_inline_enabled", "0") == "1",
        "columns": int(db.get_setting("main_menu_columns", "1") or "1"),
    }


class MainMenuDisplayBody(BaseModel):
    reply_enabled: bool
    inline_enabled: bool
    columns: int


@app.post("/api/settings/main-menu-display")
def api_main_menu_display_set(body: MainMenuDisplayBody, admin=Depends(require_permission("settings"))):
    # قانون محافظتی: هردو منو همزمان نباید خاموش باشند وگرنه کاربر هیچ راهی
    # برای پیمایش منو نخواهد داشت (همان چکی که در ربات هم هست).
    if not body.reply_enabled and not body.inline_enabled:
        raise HTTPException(400, tr("حداقل یکی از منوی پایین یا منوی شیشه‌ای بالا باید فعال باشد."))
    if body.columns not in (1, 2):
        raise HTTPException(400, tr("چیدمان باید ۱ یا ۲ ستون باشد."))

    db.set_setting("main_menu_reply_enabled", "1" if body.reply_enabled else "0")
    db.set_setting("main_menu_inline_enabled", "1" if body.inline_enabled else "0")
    if str(body.columns) != (db.get_setting("main_menu_columns", "1") or "1"):
        db.set_setting("main_menu_row_breaks", "")
    db.set_setting("main_menu_columns", str(body.columns))
    db.log_admin_action(
        admin["id"], "main_menu_display_change",
        f"نمایش منوی اصلی تغییر کرد: Reply={'روشن' if body.reply_enabled else 'خاموش'}, "
        f"Inline={'روشن' if body.inline_enabled else 'خاموش'}, ستون={body.columns} (پنل وب - {admin['username']})",
        "setting", "main_menu_display",
    )
    return {"ok": True}


# ----------------------------------------------------------------- logs ---


@app.get("/api/admin-logs")
def api_admin_logs(
    page: int = 1, action: Optional[str] = None, record_type: Optional[str] = None,
    record_id: Optional[str] = None, admin=Depends(require_permission("system")),
):
    limit = 40
    rows, total = db.get_admin_logs(
        limit=limit, offset=(page - 1) * limit,
        action=action or None, record_type=record_type or None, record_id=record_id or None,
    )
    return {"items": rows_to_list(rows), "total": total, "page": page, "limit": limit}


@app.get("/api/admin-logs/actions")
def api_admin_log_actions(admin=Depends(require_permission("system"))):
    return {"actions": db.list_admin_log_actions()}


# ----------------------------------------------------------- web admins ---


class WebAdminCreateBody(BaseModel):
    username: str
    password: str
    role: str = "admin"
    permissions: Optional[list] = None


_WEB_ADMIN_HIDDEN_FIELDS = ("password_hash", "totp_secret", "totp_backup_codes", "totp_last_step")


@app.get("/api/web-admins")
def api_web_admins(admin=Depends(require_owner)):
    rows = rows_to_list(db.list_web_admins())
    for r in rows:
        r["permissions"] = db.get_web_admin_permissions(r)
        r["totp_enabled"] = bool(r.get("totp_enabled")) and bool(r.get("totp_secret"))
        for field in _WEB_ADMIN_HIDDEN_FIELDS:
            r.pop(field, None)
    return rows


@app.get("/api/web-admins/permissions")
def api_web_admin_permission_keys(admin=Depends(require_owner)):
    perms = [p for p in WEB_ADMIN_PERMISSIONS if p not in MAIN_TENANT_ONLY_PERMISSIONS or not admin["tenant"]]
    return {"permissions": perms}


@app.post("/api/web-admins")
def api_create_web_admin(body: WebAdminCreateBody, admin=Depends(require_owner)):
    if db.get_web_admin_by_username(body.username):
        raise HTTPException(400, tr("این یوزرنیم قبلاً استفاده شده."))
    if len(body.password) < 8:
        raise HTTPException(400, tr("پسورد باید حداقل ۸ کاراکتر باشد."))
    new_id = db.create_web_admin(body.username, hash_password(body.password), body.role, body.permissions)
    db.log_admin_action(admin["id"], "web_admin_add", f"{body.username} ({body.role})", "webadmin", new_id)
    return {"id": new_id}


class WebAdminRoleBody(BaseModel):
    role: str


@app.post("/api/web-admins/{admin_id}/role")
def api_set_web_admin_role(admin_id: int, body: WebAdminRoleBody, admin=Depends(require_owner)):
    if not db.set_web_admin_role(admin_id, body.role):
        raise HTTPException(400, tr("امکان تغییر نقش این حساب نیست."))
    return {"ok": True}


class WebAdminPermissionsBody(BaseModel):
    permissions: list


@app.post("/api/web-admins/{admin_id}/permissions")
def api_set_web_admin_permissions(admin_id: int, body: WebAdminPermissionsBody, admin=Depends(require_owner)):
    if not db.set_web_admin_permissions(admin_id, body.permissions):
        raise HTTPException(400, tr("امکان تغییر مجوزهای این حساب نیست."))
    db.log_admin_action(admin["id"], "web_admin_permissions", f"admin#{admin_id} -> {body.permissions}", "webadmin", admin_id)
    return {"ok": True}


class WebAdminActiveBody(BaseModel):
    active: bool


@app.post("/api/web-admins/{admin_id}/active")
def api_set_web_admin_active(admin_id: int, body: WebAdminActiveBody, admin=Depends(require_owner)):
    if not db.set_web_admin_active(admin_id, body.active):
        raise HTTPException(400, tr("امکان تغییر وضعیت این حساب نیست."))
    db.log_admin_action(admin["id"], "web_admin_active", f"admin#{admin_id} -> {body.active}", "webadmin", admin_id)
    return {"ok": True}


@app.delete("/api/web-admins/{admin_id}")
def api_delete_web_admin(admin_id: int, admin=Depends(require_owner)):
    if not db.delete_web_admin(admin_id):
        raise HTTPException(400, tr("امکان حذف این حساب نیست."))
    db.log_admin_action(admin["id"], "web_admin_delete", f"admin#{admin_id}", "webadmin", admin_id)
    return {"ok": True}


# ------------------------------------------------------- telegram admins ---
# ادمین‌های تلگرامی ربات (جدول admins، بر اساس آیدی عددی) - جدا از وب‌ادمین‌ها
# که برای لاگین به همین پنل وب هستند.

TG_ADMIN_ROLES = ("admin", "mid", "support")


@app.get("/api/telegram-admins")
def api_telegram_admins(admin=Depends(require_owner)):
    return db.list_admins_with_roles()


class TelegramAdminAddBody(BaseModel):
    telegram_id: int
    role: str = "admin"


@app.post("/api/telegram-admins")
def api_add_telegram_admin(body: TelegramAdminAddBody, admin=Depends(require_owner)):
    if body.role not in TG_ADMIN_ROLES:
        raise HTTPException(400, tr("نقش نامعتبر است."))
    if db.get_admin_role(body.telegram_id):
        raise HTTPException(400, tr("این کاربر از قبل ادمین است."))
    db.add_admin(body.telegram_id, body.role)
    db.log_admin_action(admin["id"], "tg_admin_add", f"{body.telegram_id} ({body.role})", "tg_admin", str(body.telegram_id))
    return {"ok": True}


class TelegramAdminRoleBody(BaseModel):
    role: str


@app.post("/api/telegram-admins/{telegram_id}/role")
def api_set_telegram_admin_role(telegram_id: int, body: TelegramAdminRoleBody, admin=Depends(require_owner)):
    if body.role not in TG_ADMIN_ROLES:
        raise HTTPException(400, tr("نقش نامعتبر است."))
    if not db.set_admin_role(telegram_id, body.role):
        raise HTTPException(400, tr("امکان تغییر نقش این کاربر نیست (شاید مالک اصلی باشد یا اصلاً ادمین نباشد)."))
    db.log_admin_action(admin["id"], "tg_admin_role", f"{telegram_id} -> {body.role}", "tg_admin", str(telegram_id))
    return {"ok": True}


@app.delete("/api/telegram-admins/{telegram_id}")
def api_remove_telegram_admin(telegram_id: int, admin=Depends(require_owner)):
    if not db.remove_admin(telegram_id, protected_owner_id=OWNER_ID):
        raise HTTPException(400, tr("امکان حذف این کاربر نیست (شاید مالک اصلی باشد یا اصلاً ادمین نباشد)."))
    db.log_admin_action(admin["id"], "tg_admin_remove", str(telegram_id), "tg_admin", str(telegram_id))
    return {"ok": True}


# ---------------------------------------------------------- orphan db files --
# فایل‌های .db داخل پوشه‌ی reseller_dbs که هیچ رکورد نماینده‌ای (حتی حذف‌شده)
# در جدول reseller_bots به مسیرشان اشاره نمی‌کند.

def _find_orphan_reseller_db_files():
    if not os.path.isdir(RESELLER_DBS_DIR):
        return []
    referenced = set()
    for r in db.list_reseller_bots():
        try:
            referenced.add(os.path.normcase(os.path.abspath(resolve_db_path(r["db_path"]))))
        except Exception:
            continue
    orphans = []
    try:
        disk_files = sorted(os.listdir(RESELLER_DBS_DIR))
    except OSError:
        return []
    for fname in disk_files:
        if not fname.endswith(".db"):
            continue
        full_path = os.path.normcase(os.path.abspath(os.path.join(RESELLER_DBS_DIR, fname)))
        if full_path not in referenced:
            size = 0
            try:
                size = os.path.getsize(os.path.join(RESELLER_DBS_DIR, fname))
            except OSError:
                pass
            orphans.append({"filename": fname, "size": size})
    return orphans


@app.get("/api/orphan-db-files")
def api_orphan_db_files(admin=Depends(require_permission("system"))):
    return _find_orphan_reseller_db_files()


@app.delete("/api/orphan-db-files/{filename}")
def api_delete_orphan_db_file(filename: str, admin=Depends(require_permission("system"))):
    # ضدضربه: فقط اجازه‌ی حذف فایل مستقیماً داخل پوشه‌ی reseller_dbs را بده،
    # نه هر مسیر دلخواهی (جلوگیری از path traversal).
    if "/" in filename or "\\" in filename or filename in (".", ".."):
        raise HTTPException(400, tr("نام فایل نامعتبر است."))
    orphan_names = {o["filename"] for o in _find_orphan_reseller_db_files()}
    if filename not in orphan_names:
        raise HTTPException(400, tr("این فایل یتیم نیست یا وجود ندارد."))
    full_path = os.path.join(RESELLER_DBS_DIR, filename)
    try:
        os.remove(full_path)
    except OSError as e:
        raise HTTPException(500, tr(f"حذف فایل ناموفق بود: {e}"))
    db.log_admin_action(admin["id"], "orphan_db_delete", filename, "orphan_db", filename)
    return {"ok": True}


class MyPasswordBody(BaseModel):
    current_password: str
    new_password: str


@app.post("/api/me/password")
def api_change_my_password(body: MyPasswordBody, admin=Depends(get_current_admin)):
    row = db.get_web_admin(admin["id"])
    if not verify_password(body.current_password, row["password_hash"]):
        raise HTTPException(400, tr("پسورد فعلی اشتباه است."))
    if len(body.new_password) < 8:
        raise HTTPException(400, tr("پسورد جدید باید حداقل ۸ کاراکتر باشد."))
    db.set_web_admin_password(admin["id"], hash_password(body.new_password))
    return {"ok": True}


class MyUsernameBody(BaseModel):
    current_password: str
    new_username: str


@app.post("/api/me/username")
def api_change_my_username(body: MyUsernameBody, admin=Depends(get_current_admin)):
    row = db.get_web_admin(admin["id"])
    if not verify_password(body.current_password, row["password_hash"]):
        raise HTTPException(400, tr("پسورد فعلی اشتباه است."))
    new_username = (body.new_username or "").strip().lower()
    if len(new_username) < 3 or len(new_username) > 64:
        raise HTTPException(400, tr("یوزرنیم باید بین ۳ تا ۶۴ کاراکتر باشد."))
    if re.search(r"\s", new_username):
        raise HTTPException(400, tr("یوزرنیم نباید فاصله داشته باشد."))
    if new_username == row["username"]:
        raise HTTPException(400, tr("یوزرنیم جدید با یوزرنیم فعلی یکسان است."))
    if not db.set_web_admin_username(admin["id"], new_username):
        raise HTTPException(400, tr("این یوزرنیم قبلاً توسط حساب دیگری استفاده شده است."))
    db.log_admin_action(
        admin["id"], "web_admin_username_change",
        f"یوزرنیم پنل وب از «{row['username']}» به «{new_username}» تغییر کرد.",
        "web_admin", admin["id"],
    )
    return {"ok": True, "username": new_username}


class TwoFAPasswordBody(BaseModel):
    current_password: str


class TwoFACodeBody(BaseModel):
    code: str


class TwoFAConfirmBody(BaseModel):
    current_password: str
    code: str


def _require_password(row, password: str):
    if not verify_password(password or "", row["password_hash"]):
        raise HTTPException(400, tr("پسورد فعلی اشتباه است."))


def _twofa_rate_key(admin) -> str:
    tenant = _current_tenant.get()
    return f"{tenant.slug}:{admin['id']}"


@app.get("/api/me/2fa")
def api_my_2fa_status(admin=Depends(get_current_admin)):
    row = db.get_web_admin(admin["id"])
    enabled = _admin_totp_enabled(row)
    return {
        "enabled": enabled,
        "backup_codes_left": db.count_web_admin_backup_codes(admin["id"]) if enabled else 0,
    }


@app.post("/api/me/2fa/setup")
def api_my_2fa_setup(body: TwoFAPasswordBody, admin=Depends(get_current_admin)):
    row = db.get_web_admin(admin["id"])
    _require_password(row, body.current_password)
    if _admin_totp_enabled(row):
        raise HTTPException(400, tr("تأیید دو مرحله‌ای از قبل فعال است."))
    secret = generate_totp_secret()
    db.set_web_admin_totp_pending(admin["id"], secret)
    tenant = _current_tenant.get()
    account = row["username"] + (f"@{tenant.slug}" if tenant.slug else "")
    uri = totp_uri(secret, account)
    return {"secret": secret, "uri": uri, "qr": _qr_data_uri(uri)}


@app.post("/api/me/2fa/enable")
def api_my_2fa_enable(body: TwoFACodeBody, admin=Depends(get_current_admin)):
    row = db.get_web_admin(admin["id"])
    if _admin_totp_enabled(row) or not row["totp_secret"]:
        raise HTTPException(400, tr("ابتدا مرحله‌ی راه‌اندازی را انجام دهید."))
    key = _twofa_rate_key(admin)
    if _otp_locked_seconds(key):
        raise HTTPException(429, tr("تلاش‌های ناموفق زیاد بود؛ چند دقیقه بعد دوباره امتحان کنید."))
    step = verify_totp(row["totp_secret"], body.code, 0)
    if step is None:
        _otp_register_fail(key)
        raise HTTPException(400, tr("کد تأیید اشتباه است."))
    _otp_clear(key)
    plain, hashed = generate_backup_codes()
    db.enable_web_admin_totp(admin["id"], hashed, step)
    db.log_admin_action(admin["id"], "web_admin_2fa_enable", f"{row['username']}", "webadmin", admin["id"])
    return {"ok": True, "backup_codes": plain}


@app.post("/api/me/2fa/disable")
def api_my_2fa_disable(body: TwoFAConfirmBody, admin=Depends(get_current_admin)):
    row = db.get_web_admin(admin["id"])
    _require_password(row, body.current_password)
    if not _admin_totp_enabled(row):
        db.clear_web_admin_totp(admin["id"])
        return {"ok": True}
    _verify_second_factor(db, row, body.code, _twofa_rate_key(admin))
    db.clear_web_admin_totp(admin["id"])
    db.log_admin_action(admin["id"], "web_admin_2fa_disable", f"{row['username']}", "webadmin", admin["id"])
    return {"ok": True}


@app.post("/api/me/2fa/backup-codes")
def api_my_2fa_backup_codes(body: TwoFAConfirmBody, admin=Depends(get_current_admin)):
    row = db.get_web_admin(admin["id"])
    _require_password(row, body.current_password)
    if not _admin_totp_enabled(row):
        raise HTTPException(400, tr("تأیید دو مرحله‌ای فعال نیست."))
    _verify_second_factor(db, row, body.code, _twofa_rate_key(admin))
    plain, hashed = generate_backup_codes()
    db.set_web_admin_backup_codes(admin["id"], hashed)
    db.log_admin_action(admin["id"], "web_admin_2fa_backup_regen", f"{row['username']}", "webadmin", admin["id"])
    return {"ok": True, "backup_codes": plain}


@app.post("/api/web-admins/{admin_id}/2fa/reset")
def api_reset_web_admin_2fa(admin_id: int, admin=Depends(require_owner)):
    if admin_id == admin["id"]:
        raise HTTPException(400, tr("برای حساب خودتان از بخش امنیت حساب استفاده کنید."))
    target = db.get_web_admin(admin_id)
    if not target:
        raise HTTPException(404, tr("حساب پیدا نشد."))
    db.clear_web_admin_totp(admin_id)
    db.log_admin_action(admin["id"], "web_admin_2fa_reset", f"{target['username']}", "webadmin", admin_id)
    return {"ok": True}


class SessionSettingsBody(BaseModel):
    idle_minutes: int


@app.get("/api/security/session")
def api_get_session_settings(admin=Depends(require_owner)):
    tenant = _current_tenant.get()
    return {
        "idle_minutes": _session_idle_minutes(tenant),
        "default_minutes": SESSION_IDLE_DEFAULT_MINUTES,
        "min_minutes": SESSION_IDLE_MIN_MINUTES,
        "max_minutes": SESSION_IDLE_MAX_MINUTES,
    }


class EntryPathBody(BaseModel):
    enabled: bool
    path: str = ""


@app.get("/api/security/entry-path")
def api_get_entry_path(request: Request, admin=Depends(require_owner), _main=Depends(require_main_tenant)):
    enabled, slug = web_entry_gate.get_config(force=True)
    saved = (main_db.get_setting(web_entry_gate.KEY_PATH, "") or "").strip()
    return {
        "enabled": enabled,
        "path": slug or saved,
        "base_url": f"{request.url.scheme}://{request.url.netloc}",
    }


@app.post("/api/security/entry-path")
def api_set_entry_path(body: EntryPathBody, request: Request, admin=Depends(require_owner), _main=Depends(require_main_tenant)):
    slug = (body.path or "").strip().strip("/")
    if body.enabled:
        error = web_entry_gate.validate_slug(slug)
        if error:
            raise HTTPException(400, tr(error))
        main_db.set_setting(web_entry_gate.KEY_PATH, slug)
        main_db.set_setting(web_entry_gate.KEY_ENABLED, "1")
    else:
        main_db.set_setting(web_entry_gate.KEY_ENABLED, "0")
        if slug and not web_entry_gate.validate_slug(slug):
            main_db.set_setting(web_entry_gate.KEY_PATH, slug)
    web_entry_gate.invalidate()
    main_db.log_admin_action(
        admin["id"], "web_entry_path_set", "on" if body.enabled else "off", "setting", web_entry_gate.KEY_ENABLED,
    )
    enabled, saved_slug = web_entry_gate.get_config(force=True)
    response = JSONResponse({"ok": True, "enabled": enabled, "path": saved_slug})
    if enabled:
        _gate_set_cookie(response, request, saved_slug)
    return response


@app.post("/api/security/session")
def api_set_session_settings(body: SessionSettingsBody, admin=Depends(require_owner)):
    minutes = int(body.idle_minutes)
    if minutes != 0 and not SESSION_IDLE_MIN_MINUTES <= minutes <= SESSION_IDLE_MAX_MINUTES:
        raise HTTPException(
            400, tr(f"مقدار باید ۰ (غیرفعال) یا بین {SESSION_IDLE_MIN_MINUTES} تا {SESSION_IDLE_MAX_MINUTES} دقیقه باشد."),
        )
    db.set_setting(SESSION_IDLE_SETTING, str(minutes))
    db.log_admin_action(admin["id"], "web_session_idle_set", f"{minutes} min", "setting", SESSION_IDLE_SETTING)
    return {"ok": True, "idle_minutes": minutes}


# ------------------------------------------------------------------ static --

STATIC_DIR = os.path.join(BASE_DIR, "static")
app.mount("/assets", NoCacheStaticFiles(directory=STATIC_DIR), name="assets")


_CHUNK_FILES = {
    "app.js": "app.js",
    "i18n.js": "i18n.js",
    "app.min.js": os.path.join("built", "app.min.js"),
    "i18n.min.js": os.path.join("built", "i18n.min.js"),
}
_CHUNK_SIZE = 40000


@app.get("/_chunk/{name}/{index}")
def serve_asset_chunk(name: str, index: int, request: Request):
    """Fallback only: serves a big static script in small slices for clients whose connection drops large transfers."""
    rel = _CHUNK_FILES.get(name)
    if rel is None or index < 0:
        raise HTTPException(404)
    path = os.path.join(STATIC_DIR, rel)
    if not os.path.isfile(path):
        raise HTTPException(404)
    total = max(1, -(-os.path.getsize(path) // _CHUNK_SIZE))
    if index >= total:
        raise HTTPException(404)
    with open(path, "rb") as f:
        f.seek(index * _CHUNK_SIZE)
        data = f.read(_CHUNK_SIZE)
    cache = "public, max-age=31536000, immutable" if "v" in request.query_params else "no-cache"
    return Response(data, media_type="application/octet-stream", headers={"X-Chunks": str(total), "Cache-Control": cache})


@app.get("/sw.js")
def serve_service_worker():
    # عمداً روی ریشه‌ی دامنه سرو می‌شود (نه زیر /assets) تا scope پیش‌فرض
    # Service Worker کل پنل را بگیرد و بتواند برای هر صفحه‌ای اعلان Push نشان دهد.
    with open(os.path.join(STATIC_DIR, "sw.js"), "r", encoding="utf-8") as f:
        js = f.read().replace("__SV_BASE__", web_entry_gate.base_path())
    return Response(js, media_type="application/javascript", headers={"Cache-Control": "no-cache"})


@app.get("/manifest.json")
def serve_manifest(request: Request):
    """Web App Manifest برای قابلیت نصب (Add to Home Screen / PWA) روی اندروید
    و آیفون. چون پنل چندمستاجری است و هر نماینده با کوئری‌استرینگ ?b=... از
    بقیه جدا می‌شود، start_url باید همان b را نگه دارد وگرنه بعد از نصب،
    آیکون روی هوم‌اسکرین به پنل درست باز نمی‌شود. index.html این مسیر را با
    همان query string صفحه‌ی جاری صدا می‌زند (مثلا /manifest.json?b=xyz)."""
    b_value = request.query_params.get("b", "").strip()
    base = web_entry_gate.base_path()  # با مسیر مخفی: «/<مسیر>/» تا PWA نصب‌شده به صفحه‌ی خطا نخورد
    start_url = f"{base}?b={b_value}&source=pwa" if b_value else f"{base}?source=pwa"

    # رنگ اسپلش‌اسکرین/نوار وضعیت باید با تم و حالت روشن/تیره‌ی فعلی کاربر
    # هماهنگ باشد؛ index.html این دو را به‌صورت کوئری‌استرینگ می‌فرستد.
    # فقط تم اندروید حالت روشن پیش‌فرض دارد، بقیه‌ی تم‌ها تیره‌اند.
    theme = request.query_params.get("theme", "").strip()
    mode = request.query_params.get("mode", "").strip()
    android_colors = {"light": "#FEF7FF", "dark": "#141218"}
    pwa_color = android_colors.get(mode, "#141218") if theme == "android" else "#0B0C14"

    manifest = {
        "name": "پنل مدیریت ShopVPN",
        "short_name": "ShopVPN",
        "description": "پنل مدیریت وب ShopVPN",
        "start_url": start_url,
        "scope": "/",
        "display": "standalone",
        "orientation": "portrait-primary",
        "background_color": pwa_color,
        "theme_color": pwa_color,
        "dir": "rtl",
        "lang": "fa",
        "icons": [
            {"src": "/assets/icons/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": "/assets/icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": "/assets/icons/icon-maskable-192.png", "sizes": "192x192", "type": "image/png", "purpose": "maskable"},
            {"src": "/assets/icons/icon-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
    }
    return JSONResponse(manifest, media_type="application/manifest+json")


def _asset_version(filename: str) -> str:
    return file_digest(os.path.join(STATIC_DIR, filename))


_BUILT_MANIFEST = {"mtime": None, "data": {}}


def _built_manifest() -> dict:
    path = os.path.join(STATIC_DIR, "built", "manifest.json")
    try:
        mtime = os.stat(path).st_mtime_ns
    except OSError:
        return {}
    if _BUILT_MANIFEST["mtime"] != mtime:
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            data = {}
        _BUILT_MANIFEST["mtime"] = mtime
        _BUILT_MANIFEST["data"] = data
    return _BUILT_MANIFEST["data"]


def _asset_url(filename: str) -> str:
    """URL of the minified build when it matches the current source, otherwise of the source file itself."""
    entry = _built_manifest().get(filename)
    if entry and entry.get("src") == _asset_version(filename):
        out = os.path.join("built", entry["out"])
        if os.path.isfile(os.path.join(STATIC_DIR, out)):
            return f"/assets/built/{entry['out']}?v={file_digest(os.path.join(STATIC_DIR, out))}"
    return f"/assets/{filename}?v={_asset_version(filename)}"


_FONTS_BLOCK_RE = re.compile(r"<!--SV_FONTS_START-->.*?<!--SV_FONTS_END-->", re.S)


def _bust_asset_cache(html: str) -> str:
    app_url = _asset_url("app.js")
    i18n_url = _asset_url("i18n.js")
    html = html.replace('src="/assets/app.js"', f'src="{app_url}"')
    html = html.replace('data-app="/assets/app.js"', f'data-app="{app_url}"')
    html = html.replace('data-i18n="/assets/i18n.js"', f'data-i18n="{i18n_url}"')
    html = html.replace('href="/assets/style.css"', f'href="{_asset_url("style.css")}"')
    html = html.replace(
        "<!--SV_PRELOAD-->",
        f'<link rel="preload" as="script" href="{i18n_url}"><link rel="preload" as="script" href="{app_url}">',
    )
    local_fonts = os.path.join(STATIC_DIR, "fonts", "fonts.css")
    if os.path.isfile(local_fonts):
        html = _FONTS_BLOCK_RE.sub(
            f'<link rel="stylesheet" href="/assets/fonts/fonts.css?v={file_digest(local_fonts)}">', html, count=1
        )
    html = html.replace("{{ASSET_VERSION}}", static_version(STATIC_DIR))
    return html


@app.get("/api/app-version")
def app_version():
    return {"v": static_version(STATIC_DIR)}


@app.get("/", response_class=HTMLResponse)
def serve_index():
    with open(os.path.join(STATIC_DIR, "index.html"), "r", encoding="utf-8") as f:
        html = f.read()
    # کش‌شکن خودکار: هر بار app.js عوض شود mtime آن هم عوض می‌شود، پس
    # مرورگر دیگر نسخه‌ی قدیمیِ کش‌شده را اجرا نمی‌کند و مجبور به دانلود
    # مجدد است — بدون نیاز به دستی زیاد کردن شماره‌ی ورژن در هر دیپلوی.
    html = _bust_asset_cache(html)
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


@app.get("/setup", response_class=HTMLResponse)
def serve_setup_page():
    """همان SPA سرو می‌شود؛ خود فرانت مسیر /setup را تشخیص داده و فرم راه‌اندازی
    اولیه‌ی پنل نماینده را نشان می‌دهد."""
    with open(os.path.join(STATIC_DIR, "index.html"), "r", encoding="utf-8") as f:
        html = f.read()
    html = _bust_asset_cache(html)
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})

#‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
# 		   		 		  	 	 		 		   		  	 	 		 			  		 				 			  	 


# ===================================================== database manager ===
# This module is deliberately restricted to the primary tenant and owner.
_DB_ADMIN_HIDDEN_TABLES = {"_shopvpn_db_audit"}
_DB_ADMIN_SENSITIVE = re.compile(r"(token|secret|password|passwd|hash|config|credential|private.?key|api.?key)", re.I)
_DB_ADMIN_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _db_admin_resolve_path(tenant=""):
    """Resolve a database only from the main tenant registry, never from a client path."""
    if not tenant:
        return os.path.abspath(DB_PATH)
    if not str(tenant).isdigit():
        raise HTTPException(400, "شناسه تنانت معتبر نیست.")
    row = main_db.get_reseller_bot(int(tenant))
    if not row:
        raise HTTPException(404, "تنانت پیدا نشد.")
    path = resolve_db_path(row["db_path"])
    if not os.path.isfile(path):
        raise HTTPException(404, "فایل دیتابیس تنانت موجود نیست.")
    return os.path.abspath(path)


def _db_admin_conn(readonly=True, tenant=""):
    """Open an isolated SQLite connection; never reuse the bot's live connection."""
    path = _db_admin_resolve_path(tenant)
    if readonly:
        uri = "file:" + quote(path.replace("\\", "/"), safe="/:") + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=3)
    else:
        conn = sqlite3.connect(path, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=3000")
    return conn


def _db_admin_tables(conn):
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
    ).fetchall()
    return [r["name"] for r in rows if r["name"] not in _DB_ADMIN_HIDDEN_TABLES
            and not r["name"].startswith("sqlite_")]


def _db_admin_table(name, conn):
    if not isinstance(name, str) or name not in _db_admin_tables(conn):
        raise HTTPException(404, "جدول معتبر نیست.")
    return '"' + name.replace('"', '""') + '"'


def _db_admin_masked(row, columns):
    out = {}
    for col in columns:
        value = row[col]
        if _DB_ADMIN_SENSITIVE.search(col):
            out[col] = "••••••••" if value not in (None, "") else value
        elif isinstance(value, bytes):
            out[col] = f"[BLOB: {len(value)} bytes]"
        else:
            out[col] = value
    return out


def _db_admin_backup(tenant=''):
    db_path = _db_admin_resolve_path(tenant)
    backup_dir = os.path.join(os.path.dirname(db_path), "backups")
    os.makedirs(backup_dir, exist_ok=True)
    stamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S_%f")
    dest = os.path.join(backup_dir, f"db_manager_{stamp}.db")
    src_conn = _db_admin_conn(readonly=True, tenant=tenant)
    dst_conn = sqlite3.connect(dest)
    try:
        src_conn.backup(dst_conn, pages=256, sleep=0.05)
        dst_conn.commit()
    finally:
        dst_conn.close()
        src_conn.close()
    return dest


def _db_admin_audit(conn, admin, action, table, details):
    conn.execute("""CREATE TABLE IF NOT EXISTS _shopvpn_db_audit (
        id INTEGER PRIMARY KEY AUTOINCREMENT, admin_id INTEGER, username TEXT,
        action TEXT NOT NULL, table_name TEXT, details TEXT, created_at TEXT NOT NULL
    )""")
    conn.execute(
        "INSERT INTO _shopvpn_db_audit(admin_id,username,action,table_name,details,created_at) VALUES(?,?,?,?,?,?)",
        (admin["id"], admin["username"], action, table, json.dumps(details, ensure_ascii=False, default=str)[:4000],
         datetime.utcnow().isoformat(timespec="seconds") + "Z")
    )


@app.get("/api/database/tenants")
def db_admin_tenants_api(admin=Depends(require_owner), _main=Depends(require_main_tenant)):
    result = [{"id": "", "name": "بات اصلی", "db": os.path.basename(DB_PATH)}]
    for row in main_db.list_reseller_bots(active_only=False):
        try:
            path = resolve_db_path(row["db_path"])
            if os.path.isfile(path):
                label = row["bot_username"] or row["link_slug"] or row["owner_name"] or f"نمایندگی {row['id']}"
                result.append({"id": str(row["id"]), "name": label,
                               "db": os.path.basename(path)})
        except Exception:
            continue
    return {"tenants": result}


@app.get("/api/database/tables")
def db_admin_tables_api(tenant: str = Query(""), admin=Depends(require_owner), _main=Depends(require_main_tenant)):
    conn = _db_admin_conn(True, tenant)
    try:
        result = []
        for name in _db_admin_tables(conn):
            quoted = _db_admin_table(name, conn)
            count = conn.execute(f"SELECT COUNT(*) FROM {quoted}").fetchone()[0]
            result.append({"name": name, "rows": count})
        return {"tables": result, "database": os.path.basename(DB_PATH)}
    finally:
        conn.close()


@app.get("/api/database/table/{table_name}")
def db_admin_table_api(table_name: str, page: int = 1, page_size: int = 50,
                       search: str = "", sort: str = "", direction: str = "asc", tenant: str = Query(""),
                       admin=Depends(require_owner), _main=Depends(require_main_tenant)):
    page = max(1, min(int(page), 1000000))
    page_size = max(1, min(int(page_size), 200))
    conn = _db_admin_conn(True, tenant)
    try:
        table = _db_admin_table(table_name, conn)
        info = conn.execute(f"PRAGMA table_info({table})").fetchall()
        columns = [r["name"] for r in info]
        if not columns:
            raise HTTPException(400, "ساختار جدول قابل خواندن نیست.")
        where, params = "", []
        if search:
            terms = [f"CAST({chr(34)+c+chr(34)} AS TEXT) LIKE ?" for c in columns
                     if not _DB_ADMIN_SENSITIVE.search(c)]
            if terms:
                where = " WHERE (" + " OR ".join(terms) + ")"
                params = [f"%{search[:100]}%"] * len(terms)
        order = ""
        if sort and sort in columns:
            order = f' ORDER BY "{sort}" {"DESC" if direction.lower()=="desc" else "ASC"}'
        total = conn.execute(f"SELECT COUNT(*) FROM {table}{where}", params).fetchone()[0]
        rows = conn.execute(f"SELECT * FROM {table}{where}{order} LIMIT ? OFFSET ?",
                            params + [page_size, (page-1)*page_size]).fetchall()
        return {"table": table_name, "columns": columns,
                "rows": [_db_admin_masked(r, columns) for r in rows],
                "total": total, "page": page, "page_size": page_size}
    finally:
        conn.close()


@app.get("/api/database/schema/{table_name}")
def db_admin_schema_api(table_name: str, tenant: str = Query(""), admin=Depends(require_owner), _main=Depends(require_main_tenant)):
    conn = _db_admin_conn(True, tenant)
    try:
        table = _db_admin_table(table_name, conn)
        cols = [dict(r) for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
        indexes = [dict(r) for r in conn.execute(f"PRAGMA index_list({table})").fetchall()]
        return {"columns": cols, "indexes": indexes}
    finally:
        conn.close()


@app.get("/api/database/backup")
def db_admin_backup_api(tenant: str = Query(""), admin=Depends(require_owner), _main=Depends(require_main_tenant)):
    path = _db_admin_backup(tenant)
    return FileResponse(path, filename=os.path.basename(path), media_type="application/octet-stream")


@app.get("/api/database/export/{table_name}")
def db_admin_export_api(table_name: str, format: str = "json", tenant: str = Query(""),
                        admin=Depends(require_owner), _main=Depends(require_main_tenant)):
    conn = _db_admin_conn(True, tenant)
    try:
        table = _db_admin_table(table_name, conn)
        cols = [r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
        rows = conn.execute(f"SELECT * FROM {table} LIMIT 100000").fetchall()
        safe = [_db_admin_masked(r, cols) for r in rows]
        if format.lower() == "csv":
            output = io.StringIO()
            writer = csv.DictWriter(output, fieldnames=cols)
            writer.writeheader()
            writer.writerows(safe)
            return Response(output.getvalue(), media_type="text/csv; charset=utf-8",
                            headers={"Content-Disposition": f'attachment; filename="{table_name}.csv"'})
        if format.lower() != "json":
            raise HTTPException(400, "فرمت پشتیبانی نمی‌شود.")
        return JSONResponse({"table": table_name, "rows": safe},
                            headers={"Content-Disposition": f'attachment; filename="{table_name}.json"'})
    finally:
        conn.close()


@app.post("/api/database/query")
async def db_admin_query_api(request: Request, admin=Depends(require_owner), _main=Depends(require_main_tenant)):
    body = await request.json()
    tenant = str(body.get("tenant") or "")
    sql = str(body.get("sql") or "").strip()
    if not sql or len(sql) > 4000 or ";" in sql.rstrip(";"):
        raise HTTPException(400, "فقط یک دستور SELECT مجاز است.")
    sql = sql.rstrip(";").strip()
    if not re.match(r"(?is)^SELECT\b", sql):
        raise HTTPException(400, "کنسول فقط دستور SELECT را می‌پذیرد.")
    conn = _db_admin_conn(True, tenant)
    deadline = time.monotonic() + 2.0
    def authorizer(action, arg1, arg2, dbname, source):
        allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION,
                   getattr(sqlite3, "SQLITE_RECURSIVE", -1)}
        if action not in allowed:
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_FUNCTION and (arg2 or arg1 or "").lower() in {"load_extension"}:
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_READ and _DB_ADMIN_SENSITIVE.search(str(arg2 or "")):
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK
    conn.set_authorizer(authorizer)
    conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 1000)
    try:
        cur = conn.execute(f"SELECT * FROM ({sql}) AS _q LIMIT 501")
        cols = [d[0] for d in cur.description or []]
        rows = cur.fetchmany(501)
        return {"columns": cols, "rows": [_db_admin_masked(r, cols) for r in rows[:500]],
                "truncated": len(rows) > 500}
    except sqlite3.Error as e:
        raise HTTPException(400, f"خطای SQL: {str(e)[:300]}")
    finally:
        conn.close()


@app.post("/api/database/row")
async def db_admin_update_row(request: Request, admin=Depends(require_owner), _main=Depends(require_main_tenant)):
    body = await request.json()
    tenant = str(body.get("tenant") or "")
    table_name, values, pk = body.get("table"), body.get("values"), body.get("pk")
    if not isinstance(values, dict) or not values or not isinstance(pk, dict) or not pk:
        raise HTTPException(400, "اطلاعات ردیف ناقص است.")
    backup_path = _db_admin_backup(tenant)
    conn = _db_admin_conn(False, tenant)
    try:
        table = _db_admin_table(table_name, conn)
        info = conn.execute(f"PRAGMA table_info({table})").fetchall()
        columns = {r["name"] for r in info}
        pk_cols = [r["name"] for r in info if r["pk"]]
        if not pk_cols or set(pk) != set(pk_cols) or not set(values).issubset(columns):
            raise HTTPException(400, "کلید اصلی یا ستون‌های ارسالی معتبر نیستند.")
        if any(_DB_ADMIN_SENSITIVE.search(k) for k in pk_cols):
            raise HTTPException(403, "عملیات روی جدول با کلید اصلی حساس از این بخش مجاز نیست.")
        if any(_DB_ADMIN_SENSITIVE.search(k) for k in values):
            raise HTTPException(403, "ویرایش فیلدهای حساس از این بخش مجاز نیست.")
        set_sql = ", ".join('"' + k.replace('"','""') + '"=?' for k in values)
        where_sql = " AND ".join('"' + k.replace('"','""') + '" IS ?' for k in pk)
        cur = conn.execute(f"UPDATE {table} SET {set_sql} WHERE {where_sql}",
                           list(values.values()) + list(pk.values()))
        if cur.rowcount != 1:
            raise HTTPException(404, "ردیف پیدا نشد یا یکتا نیست.")
        _db_admin_audit(conn, admin, "update", table_name, {"pk": pk, "changed_columns": list(values)})
        conn.commit()
        return {"ok": True, "backup": os.path.basename(backup_path)}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@app.post("/api/database/delete-row")
async def db_admin_delete_row(request: Request, admin=Depends(require_owner), _main=Depends(require_main_tenant)):
    body = await request.json()
    tenant = str(body.get("tenant") or "")
    table_name, pk = body.get("table"), body.get("pk")
    if not isinstance(pk, dict) or not pk:
        raise HTTPException(400, "کلید اصلی ردیف مشخص نیست.")
    backup_path = _db_admin_backup(tenant)
    conn = _db_admin_conn(False, tenant)
    try:
        table = _db_admin_table(table_name, conn)
        info = conn.execute(f"PRAGMA table_info({table})").fetchall()
        pk_cols = [r["name"] for r in info if r["pk"]]
        if not pk_cols or set(pk) != set(pk_cols):
            raise HTTPException(400, "کلید اصلی معتبر نیست.")
        if any(_DB_ADMIN_SENSITIVE.search(k) for k in pk_cols):
            raise HTTPException(403, "عملیات روی جدول با کلید اصلی حساس از این بخش مجاز نیست.")
        where_sql = " AND ".join('"' + k.replace('"','""') + '" IS ?' for k in pk)
        cur = conn.execute(f"DELETE FROM {table} WHERE {where_sql}", list(pk.values()))
        if cur.rowcount != 1:
            raise HTTPException(404, "ردیف پیدا نشد یا یکتا نیست.")
        _db_admin_audit(conn, admin, "delete", table_name, {"pk": pk})
        conn.commit()
        return {"ok": True, "backup": os.path.basename(backup_path)}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@app.post("/api/database/vacuum")
async def db_admin_vacuum_api(request: Request, admin=Depends(require_owner), _main=Depends(require_main_tenant)):
    body = await request.json()
    tenant = str(body.get("tenant") or "")
    backup_path = _db_admin_backup(tenant)
    conn = _db_admin_conn(False, tenant)
    try:
        conn.execute("VACUUM")
        conn.close()
        return {"ok": True, "backup": os.path.basename(backup_path)}
    except Exception:
        conn.close()
        raise


@app.get("/api/database/audit")
def db_admin_audit_api(tenant: str = Query(""), admin=Depends(require_owner), _main=Depends(require_main_tenant)):
    conn = _db_admin_conn(True, tenant)
    try:
        exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='_shopvpn_db_audit'").fetchone()
        if not exists:
            return {"rows": []}
        rows = conn.execute("SELECT id,admin_id,username,action,table_name,details,created_at FROM _shopvpn_db_audit ORDER BY id DESC LIMIT 200").fetchall()
        return {"rows": [dict(r) for r in rows]}
    finally:
        conn.close()



@app.post("/api/database/import/{table_name}")
async def db_admin_import_api(table_name: str, request: Request,
                              admin=Depends(require_owner), _main=Depends(require_main_tenant)):
    body = await request.json()
    tenant = str(body.get("tenant") or "")
    rows = body.get("rows")
    if not isinstance(rows, list) or not rows or len(rows) > 5000:
        raise HTTPException(400, "فایل ورودی باید شامل ۱ تا ۵۰۰۰ ردیف باشد.")
    backup_path = _db_admin_backup(tenant)
    conn = _db_admin_conn(False, tenant)
    try:
        table = _db_admin_table(table_name, conn)
        info = conn.execute(f"PRAGMA table_info({table})").fetchall()
        allowed = {r["name"] for r in info}
        if not info:
            raise HTTPException(400, "جدول نامعتبر است.")
        for row in rows:
            if not isinstance(row, dict) or not row or not set(row).issubset(allowed):
                raise HTTPException(400, "ساختار یکی از ردیف‌ها معتبر نیست.")
            if any(_DB_ADMIN_SENSITIVE.search(k) for k in row):
                raise HTTPException(403, "ورود فیلدهای حساس از این بخش مجاز نیست.")
        cols = list(rows[0])
        if any(set(r) != set(cols) for r in rows):
            raise HTTPException(400, "ستون‌های تمام ردیف‌ها باید یکسان باشند.")
        names = ", ".join('"' + c.replace('"','""') + '"' for c in cols)
        marks = ", ".join("?" for _ in cols)
        conn.executemany(f"INSERT INTO {table} ({names}) VALUES ({marks})",
                         [[r[c] for c in cols] for r in rows])
        _db_admin_audit(conn, admin, "import", table_name, {"rows": len(rows), "columns": cols})
        conn.commit()
        return {"ok": True, "imported": len(rows), "backup": os.path.basename(backup_path)}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Accounting ledger API (manual income/expense book)
# ---------------------------------------------------------------------------

@app.get("/api/accounting/ledger/summary")
def api_accounting_ledger_summary(from_date: str = None, to_date: str = None,
                                  admin=Depends(require_permission("catalog")),
                                  _mt=Depends(require_full_access_tenant)):
    import accounting
    try:
        return accounting.ledger_summary(db, from_date, to_date)
    except ValueError as exc:
        raise HTTPException(400, tr(str(exc)))


@app.get("/api/accounting/ledger/entries")
def api_accounting_ledger_entries(from_date: str = None, to_date: str = None,
                                  entry_type: str = None, category: str = None,
                                  q: str = None, offset: int = 0, limit: int = 50,
                                  admin=Depends(require_permission("catalog")),
                                  _mt=Depends(require_full_access_tenant)):
    import accounting
    try:
        return accounting.list_ledger_entries(db, from_date, to_date, entry_type,
                                              category, q, offset, limit)
    except ValueError as exc:
        raise HTTPException(400, tr(str(exc)))


@app.post("/api/accounting/ledger/entries")
async def api_accounting_ledger_create(request: Request,
                                       admin=Depends(require_permission("catalog")),
                                       _mt=Depends(require_full_access_tenant)):
    import accounting
    try:
        body = await request.json()
        result = accounting.create_ledger_entry(db, body, admin.get("id"))
        db.log_admin_action(admin["id"], "accounting_ledger_create",
                            f"type={result['entry_type']} amount={result['amount']} (پنل وب - {admin['username']})",
                            "accounting_ledger", str(result["id"]))
        return {"ok": True, "item": result}
    except ValueError as exc:
        raise HTTPException(400, tr(str(exc)))


@app.put("/api/accounting/ledger/entries/{entry_id}")
async def api_accounting_ledger_update(entry_id: int, request: Request,
                                       admin=Depends(require_permission("catalog")),
                                       _mt=Depends(require_full_access_tenant)):
    import accounting
    try:
        body = await request.json()
        result = accounting.update_ledger_entry(db, entry_id, body)
        db.log_admin_action(admin["id"], "accounting_ledger_update",
                            f"entry={entry_id} amount={result['amount']} (پنل وب - {admin['username']})",
                            "accounting_ledger", str(entry_id))
        return {"ok": True, "item": result}
    except KeyError as exc:
        raise HTTPException(404, tr(str(exc)))
    except ValueError as exc:
        raise HTTPException(400, tr(str(exc)))


@app.delete("/api/accounting/ledger/entries/{entry_id}")
def api_accounting_ledger_delete(entry_id: int,
                                 admin=Depends(require_permission("catalog")),
                                 _mt=Depends(require_full_access_tenant)):
    import accounting
    if not accounting.delete_ledger_entry(db, entry_id):
        raise HTTPException(404, tr("سند مالی موردنظر پیدا نشد."))
    db.log_admin_action(admin["id"], "accounting_ledger_delete",
                        f"entry={entry_id} (پنل وب - {admin['username']})",
                        "accounting_ledger", str(entry_id))
    return {"ok": True}


@app.get("/api/accounting/ledger/export.csv")
def api_accounting_ledger_export(from_date: str = None, to_date: str = None,
                                 entry_type: str = None,
                                 admin=Depends(require_permission("catalog")),
                                 _mt=Depends(require_full_access_tenant)):
    import accounting
    try:
        content = accounting.export_ledger_csv(db, from_date, to_date, entry_type)
    except ValueError as exc:
        raise HTTPException(400, tr(str(exc)))
    return Response(content=content, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="shopvpn-accounting.csv"'})
