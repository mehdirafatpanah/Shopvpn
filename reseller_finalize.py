# -*- coding: utf-8 -*-
"""Completes a paid reseller request that needs no dedicated bot (gateway and Mini App payment paths)."""
import logging
import os

import web_entry_gate
from config import ADMIN_PANEL_URL, RESELLER_DBS_DIR
from database import Database

logger = logging.getLogger(__name__)


def finalize_if_no_bot(db, request_id: int):
    """Return the owner message, or None when the request is completed or needs a dedicated bot."""
    req = db.get_reseller_request(request_id)
    if not req or req["status"] != "awaiting_bot_info" or (req["bot_choice"] or "dedicated") == "dedicated":
        return None
    try:
        return _finalize(db, req)
    except Exception:
        logger.exception("reseller finalize failed (request=%s)", request_id)
        return "⚠️ پرداخت ثبت شد، اما فعال‌سازی خودکار ناموفق بود؛ لطفاً با پشتیبانی تماس بگیرید."


def _finalize(db, req) -> str:
    owner_id = req["user_id"]
    bot_id = None
    if req["wants_web_panel"] or req["wants_miniapp"]:
        os.makedirs(RESELLER_DBS_DIR, exist_ok=True)
        slug = f"noBot_{req['id']}_{owner_id}"
        db_path = os.path.join(RESELLER_DBS_DIR, f"{slug}.db")
        if os.path.exists(db_path):
            os.remove(db_path)
        bot_id = db.register_reseller_bot(
            f"no-bot:{req['id']}:{owner_id}", slug, owner_id,
            db.get_reseller_owner_display_name(owner_id), db_path, has_live_bot=0)
        if req["wants_web_panel"]:
            db.enable_reseller_web_panel(bot_id)
        db.set_reseller_miniapp_enabled(bot_id, bool(req["wants_miniapp"]))
        reseller_db = Database(db_path)
        reseller_db.init_db(owner_id=owner_id)
        if req["wants_miniapp"]:
            reseller_db.set_setting("miniapp_tenant_id", str(bot_id))
        reseller_db.set_setting("custom_config_enabled", "1" if req["wants_custom_config"] else "0")

    db.set_reseller_status(owner_id, True)
    db.set_reseller_supply_model(owner_id, req["supply_model"], req["supply_product_id"])
    reason = f"تخصیص خودکار پس از پرداخت درخواست نمایندگی #{req['id']}"
    if req["supply_model"] == "fixed_product" and req["supply_product_id"] and req["supply_qty"]:
        db.set_reseller_product_credit(owner_id, req["supply_product_id"], req["supply_qty"],
                                       admin_id=req["reviewed_by"], reason=reason)
    else:
        db.adjust_reseller_credit(owner_id, req["volume_gb"], admin_id=req["reviewed_by"], reason=reason)
    if req["panel_server_id"]:
        db.set_reseller_panel(owner_id, req["panel_server_id"])
    db.complete_reseller_request(req["id"], owner_id)
    if req["bot_choice"] == "inline_link":
        db.enable_inline_reseller(owner_id, req["commission_percent"])

    text = "✅ پرداخت تایید شد و نمایندگی شما فعال شد."
    if req["wants_web_panel"] and bot_id:
        row = db.get_reseller_bot(bot_id)
        url = db.get_setting("admin_panel_url", "") or ADMIN_PANEL_URL or ""
        url = web_entry_gate.with_entry_path(url.strip().rstrip("/"))
        if url and row["web_panel_setup_token"]:
            slug = row["link_slug"] or str(bot_id)
            text += (f"\n\n🌐 لینک یک‌بارمصرف راه‌اندازی پنل وب:\n{url}/setup?b={slug}&t={row['web_panel_setup_token']}"
                     f"\n🔗 لینک ورود بعدی:\n{url}/?b={slug}")
        else:
            text += "\n\n⚠️ لینک پنل وب ساخته نشد؛ از مدیریت بخواهید آن را بسازد."
    return text
