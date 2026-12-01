# -*- coding: utf-8 -*-
"""سرور فروشگاه وب عمومی: uvicorn web_store.server:app --host 127.0.0.1 --port 8005"""
import html as html_lib
import os

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.routing import APIRoute
from starlette.middleware.gzip import GZipMiddleware

import miniapp.server as mini
from asset_versioning import ApiNoStoreMiddleware, static_version
from i18n import normalize_language, reset_language, set_language
from web_store import customize as wcustom
from web_store import maintenance_page
from web_store.routes import router

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
ASSETS_DIR = os.path.join(STATIC_DIR, "assets")
INDEX_PATH = os.path.join(STATIC_DIR, "index.html")

SCENE_MODES = ("off", "cinema", "particles", "globe", "network", "tunnel", "waves")

_TEXT = {
    "fa": {
        "title": "ShopVPN | خرید سریع سرویس VPN",
        "desc": "پلن را انتخاب کنید، پرداخت کنید و همان لحظه لینک اشتراک را دریافت کنید.",
    },
    "en": {
        "title": "ShopVPN | Buy a VPN service in minutes",
        "desc": "Pick a plan, pay, and get your subscription link instantly.",
    },
}

_MINIAPP_ROUTES = {
    ("GET", "/api/terms"), ("POST", "/api/terms/accept"), ("GET", "/api/me"), ("GET", "/api/sub-info"),
    ("GET", "/api/orders"), ("POST", "/api/orders"), ("GET", "/api/gateways"), ("GET", "/api/tier-quote"),
    ("POST", "/api/orders/{order_id}/receipt"),
    ("POST", "/api/orders/{order_id}/crypto-invoice"),
    ("POST", "/api/orders/{order_id}/abangateway-invoice"),
    ("POST", "/api/orders/{order_id}/blupal-invoice"),
    ("POST", "/api/orders/{order_id}/noapay-invoice"),
    ("POST", "/api/orders/{order_id}/extra-invoice/{gateway}"),
    ("POST", "/api/orders/{order_id}/custom-invoice/{gateway_key}"),
    ("POST", "/api/orders/{order_id}/card-auto-invoice"),
    ("GET", "/api/card-auto-invoice/{invoice_id}/status"),
    ("GET", "/api/custom-configs"),
    ("GET", "/api/custom-configs/{custom_config_id}/renewal-full-plans"),
    ("POST", "/api/custom-configs/{custom_config_id}/renew-full"),
    ("GET", "/api/tickets/departments"), ("GET", "/api/tickets"), ("POST", "/api/tickets"),
    ("GET", "/api/tickets/{ticket_id}/messages"), ("POST", "/api/tickets/{ticket_id}/messages"),
    ("POST", "/api/tickets/{ticket_id}/close"), ("POST", "/api/tickets/{ticket_id}/reopen"),
}

app = FastAPI(title="ShopVPN Web Store", docs_url=None, redoc_url=None, openapi_url=None)


def _csp() -> str:
    ancestors = "'self' " + os.getenv("SHOPVPN_WEB_FRAME_ANCESTORS", "").strip()
    return (
        "default-src 'self'; "
        "script-src 'self' https://challenges.cloudflare.com; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: https:; "
        "font-src 'self' data:; "
        "connect-src 'self' https://challenges.cloudflare.com; "
        "frame-src https://challenges.cloudflare.com; "
        "object-src 'none'; base-uri 'none'; form-action 'self'; "
        f"frame-ancestors {ancestors.strip()}"
    )


@app.middleware("http")
async def _security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.headers.setdefault("Content-Security-Policy", _csp())
    if not os.getenv("SHOPVPN_WEB_FRAME_ANCESTORS", "").strip():
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip() or request.url.scheme
    if proto == "https":
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return response


@app.middleware("http")
async def _maintenance_guard(request: Request, call_next):
    if wcustom.is_blocked_in_maintenance(request.method, request.url.path):
        get = lambda k, d="": mini.main_db.get_setting(k, d)
        if wcustom.maintenance_message(get):
            return JSONResponse({"detail": "Store is under maintenance."}, status_code=503)
    return await call_next(request)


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
app.add_middleware(GZipMiddleware, minimum_size=1024)


def _seo_base(request: Request) -> str:
    configured = os.getenv("SHOPVPN_SEO_SITE_URL", "").strip().rstrip("/")
    if configured:
        return configured
    proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip() or request.url.scheme
    host = request.headers.get("x-forwarded-host", "").split(",")[0].strip() or request.headers.get("host", "")
    return f"{proto}://{host}".rstrip("/")


def _setting(key: str, default: str = "") -> str:
    return (mini.main_db.get_setting(key, default) or default).strip()


def _scene() -> dict:
    mode = _setting("web_3d_mode", "cinema").lower()
    if mode not in SCENE_MODES:
        mode = "cinema"
    styles = scripts = ""
    if mode != "off":
        v = static_version(ASSETS_DIR)
        styles = f'<link rel="stylesheet" href="/assets/cinema.css?v={v}">'
        scripts = "".join(
            f'<script src="/assets/{name}.js?v={v}" defer></script>'
            for name in ("hero-scene", "cinema", "scene-extra")
        )
    return {
        "mode": mode,
        "mobile": "0" if _setting("web_3d_mobile", "1") == "0" else "1",
        "lite": "0" if _setting("web_3d_auto_lite", "1") == "0" else "1",
        "styles": styles,
        "scripts": scripts,
    }


def _render_index(request: Request, lang: str) -> str:
    with open(INDEX_PATH, encoding="utf-8") as fh:
        page = fh.read()
    base = _seo_base(request)
    text = _TEXT[lang]
    title, desc = text["title"], text["desc"]
    if lang == "fa":
        title = _setting("web_store_seo_title") or title
        desc = _setting("web_store_seo_description") or desc
    head = wcustom.head_assets(lambda k, d="": mini.main_db.get_setting(k, d))
    scene = _scene()
    values = {
        "LANG": lang,
        "DIR": "rtl" if lang == "fa" else "ltr",
        "TITLE": title,
        "DESC": desc,
        "CANON": base + ("/" if lang == "fa" else "/en/"),
        "ALT_FA": base + "/",
        "ALT_EN": base + "/en/",
        "OG_IMAGE": head["og_image"] or base + "/assets/og-image.png",
        "FAVICON": head["favicon"] or "/assets/pwa-icon-512.png",
        "ASSET_VERSION": str(static_version(ASSETS_DIR)),
        "SCENE_MODE": scene["mode"],
        "SCENE_MOBILE": scene["mobile"],
        "SCENE_LITE": scene["lite"],
    }
    for key, value in values.items():
        page = page.replace("{{" + key + "}}", html_lib.escape(value, quote=True))
    page = page.replace("{{SCENE_STYLES}}", scene["styles"]).replace("{{SCENE_SCRIPTS}}", scene["scripts"])
    return page


def _page(request: Request, lang: str) -> Response:
    message = wcustom.maintenance_message(lambda k, d="": mini.main_db.get_setting(k, d))
    if message and request.query_params.get("preview") != "1":
        return HTMLResponse(
            maintenance_page.render(lang, message), status_code=503,
            headers={"Cache-Control": "no-store", "Retry-After": "600"},
        )
    return HTMLResponse(_render_index(request, lang), headers={"Cache-Control": "no-cache"})


@app.get("/", include_in_schema=False)
def home_fa(request: Request):
    return _page(request, "fa")


@app.get("/en", include_in_schema=False)
def home_en_redirect():
    return RedirectResponse("/en/", status_code=301)


@app.get("/en/", include_in_schema=False)
def home_en(request: Request):
    return _page(request, "en")


@app.get("/manifest.webmanifest", include_in_schema=False)
def manifest():
    with open(os.path.join(STATIC_DIR, "manifest.webmanifest"), "rb") as fh:
        return Response(fh.read(), media_type="application/manifest+json", headers={"Cache-Control": "public, max-age=3600"})


@app.get("/sw.js", include_in_schema=False)
def service_worker():
    with open(os.path.join(STATIC_DIR, "sw.js"), "rb") as fh:
        return Response(
            fh.read(), media_type="application/javascript",
            headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
        )


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return RedirectResponse("/assets/pwa-icon-512.png", status_code=302)


@app.get("/healthz", include_in_schema=False)
def healthz():
    return Response("ok", media_type="text/plain")


app.include_router(router)

for _route in mini.app.routes:
    if not isinstance(_route, APIRoute):
        continue
    if any((method, _route.path) in _MINIAPP_ROUTES for method in _route.methods):
        app.router.routes.append(_route)

app.mount("/assets", mini.NoCacheStaticFiles(directory=ASSETS_DIR), name="assets")
