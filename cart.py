# -*- coding: utf-8 -*-
"""منطق مشترک سبد خرید برای ربات و مینی‌اپ."""
import logging
import re

import account_naming
import user_limit as ul
from db.cart import CART_MAX_LINES
from direct_panel_provision import planned_usernames
from i18n import tr

logger = logging.getLogger("cart")


class CartError(Exception):
    pass


def ineligible_reason(db, product) -> str:
    """دلیل این‌که محصول قابل افزودن به سبد نیست؛ رشته‌ی خالی یعنی مجاز است."""
    if not product or not product["is_active"]:
        return tr("این محصول موجود نیست.")
    if db.product_buy_blocked(product):
        return tr("خرید جدید این محصول در حال حاضر غیرفعال است.")
    if not product["is_auto_provision"] and db.count_available_configs(product["id"]) <= 0:
        return tr("موجودی این محصول تمام شده است.")
    return ""


def common_methods(db, product_ids) -> list:
    """روش‌های پرداخت مشترک همه‌ی محصولات؛ None یعنی بدون محدودیت و [] یعنی اشتراکی ندارند."""
    common = None
    for pid in product_ids:
        allowed = db.get_product_payment_methods(pid)
        if allowed is not None:
            common = list(allowed) if common is None else [m for m in common if m in allowed]
    return common


def order_methods(db, order_id: int) -> list:
    return common_methods(db, [l["product_id"] for l in db.order_cart_lines(order_id)])


def max_quantity(db, product) -> int:
    """همان سقف خرید تکی."""
    if product["is_auto_provision"]:
        return db.get_auto_provision_max_qty() or 999
    return db.count_available_configs(product["id"])


def naming_server(db, product):
    """سرور پنلی که نام کانفیگ برایش انتخاب‌پذیر است؛ None یعنی نام خودکار."""
    if not product or not product["is_auto_provision"] or not product["provision_server_id"]:
        return None
    server = db.get_panel_server(product["provision_server_id"])
    if not server or (account_naming.is_active(server) and not account_naming.needs_user_name(server)):
        return None
    return server


def build_config_name(db, user_id: int, product, quantity: int, suffix: str) -> tuple:
    """(نام پایه‌ی ذخیره‌شونده، نام‌های نهایی)؛ همان قواعد خرید تکی."""
    server = naming_server(db, product)
    if server is None:
        raise CartError(tr("این محصول نام دلخواه نمی‌پذیرد."))
    max_len = 20 if quantity == 1 else 16
    if not re.fullmatch(r"[A-Za-z0-9_]{3,%d}" % max_len, suffix):
        raise CartError(tr(f"نام نامعتبر است. فقط حروف انگلیسی، عدد و آندرلاین، بین ۳ تا {max_len} کاراکتر."))
    if account_naming.is_active(server):
        base = suffix
        planned = [] if account_naming.needs_counter(server) else [
            account_naming.build_username(db, server, user_id, suffix, unit, quantity) for unit in range(quantity)]
    else:
        prefix = db.get_custom_config_prefix()
        base = f"{prefix}-{suffix}" if prefix else suffix
        planned = planned_usernames(base, quantity)
    if any(db.is_custom_username_taken(name) for name in planned):
        raise CartError(tr("این نام قبلاً استفاده شده. لطفاً نام دیگری انتخاب کنید."))
    return base, planned


def _name_suffix(db, product, stored: str) -> str:
    server = naming_server(db, product)
    prefix = "" if server is None or account_naming.is_active(server) else db.get_custom_config_prefix()
    return stored[len(prefix) + 1:] if prefix and stored.startswith(prefix + "-") else stored


def set_name(db, user_id: int, product_id: int, suffix: str):
    """نام دلخواه یک ردیف؛ رشته‌ی خالی یعنی نام خودکار."""
    row = next((r for r in db.cart_items(user_id) if r["product_id"] == product_id), None)
    if row is None:
        raise CartError(tr("این محصول در سبد نیست."))
    base = None
    if suffix:
        base = build_config_name(db, user_id, db.get_product(product_id), row["quantity"], suffix)[0]
    db.cart_set_option(user_id, product_id, "config_name", base)


def set_users(db, user_id: int, product_id: int, users: int):
    product = db.get_product(product_id)
    maximum = ul.selectable_max_users(db, product) if product else 0
    if not maximum or not 1 <= users <= maximum:
        raise CartError(tr("این تعداد کاربر برای محصول مجاز نیست."))
    db.cart_set_option(user_id, product_id, "users", users)


def add(db, user_id: int, product_id: int, quantity: int = 1, users: int = 0):
    product = db.get_product(product_id)
    reason = ineligible_reason(db, product)
    if reason:
        raise CartError(reason)
    current = {r["product_id"]: r["quantity"] for r in db.cart_items(user_id)}.get(product_id, 0)
    set_quantity(db, user_id, product_id, current + max(1, quantity))
    if users and ul.selectable_max_users(db, product):
        set_users(db, user_id, product_id, users)


def set_quantity(db, user_id: int, product_id: int, quantity: int):
    if quantity > 0:
        product = db.get_product(product_id)
        reason = ineligible_reason(db, product)
        if reason:
            raise CartError(reason)
        maximum = max_quantity(db, product)
        if quantity > maximum:
            raise CartError(tr(f"حداکثر تعداد قابل خرید این محصول {maximum} عدد است."))
        others = [r["product_id"] for r in db.cart_items(user_id) if r["product_id"] != product_id]
        if common_methods(db, others + [product_id]) == []:
            raise CartError(tr("این محصول با بقیه‌ی سبد روش پرداخت مشترک ندارد؛ اول سبد فعلی را پرداخت کنید."))
    if not db.cart_set(user_id, product_id, quantity):
        raise CartError(tr(f"سبد خرید حداکثر {CART_MAX_LINES} محصول جا دارد."))


def quote(db, user_id: int, discount_code: str = None) -> dict:
    """قیمت‌گذاری سبد. محصول نامعتبر با error برمی‌گردد و خرید را متوقف می‌کند."""
    lines, names = [], set()
    for row in db.cart_items(user_id):
        product = db.get_product(row["product_id"])
        quantity = row["quantity"]
        error = ineligible_reason(db, product)
        if not error and quantity > max_quantity(db, product):
            error = tr(f"حداکثر تعداد قابل خرید {max_quantity(db, product)} عدد است.")
        max_users = ul.selectable_max_users(db, product) if product else 0
        suffix = ""
        if not error and row["config_name"] and naming_server(db, product) is not None:
            suffix = _name_suffix(db, product, row["config_name"])
            try:
                planned = set(build_config_name(db, user_id, product, quantity, suffix)[1])
                if planned & names:
                    raise CartError(tr("این نام در ردیف دیگری از سبد هم استفاده شده است."))
                names |= planned
            except CartError as e:
                error = str(e)
        line = {"product_id": row["product_id"], "name": product["name"] if product else tr("محصول حذف‌شده"),
                "quantity": quantity, "error": error, "total": 0, "tier_discount": 0, "discount": 0,
                "user_limit": None, "config_name": row["config_name"] if suffix else None, "name_suffix": suffix,
                "can_name": bool(product) and naming_server(db, product) is not None, "max_users": max_users,
                "users": 0}
        if not error:
            users = min(row["users"] or 0, max_users) if max_users else (ul.included_users(db, product) or 0)
            line["users"] = users or (1 if max_users else 0)
            tier = db.get_tier_price_info(user_id, ul.price_for_users(product, users), quantity)
            line.update(total=tier["total_after"], tier_discount=tier["amount"], user_limit=users or None)
        lines.append(line)

    total = sum(l["total"] for l in lines)
    discount_id, discount_error = None, ""
    if discount_code and total > 0:
        row = db.get_discount_code(discount_code)
        # کدهای مخصوص محصول/دسته فقط روی ردیف‌های مشمول اعمال می‌شوند
        eligible = [l for l in lines if not l["error"]
                    and not db.get_discount_invalid_reason(row, None, l["product_id"], user_id=user_id)]
        subtotal = sum(l["total"] for l in eligible)
        if not eligible:
            first = next(l for l in lines if not l["error"])
            discount_error = db.get_discount_invalid_reason(row, None, first["product_id"], user_id=user_id)
        else:
            discount_error = db.get_discount_invalid_reason(
                row, subtotal, eligible[0]["product_id"], user_id=user_id) or ""
        if not discount_error:
            amount = db.compute_discount_amount(row, subtotal)
            done = seen = 0
            for line in eligible:
                seen += line["total"]
                upto = amount * seen // subtotal if subtotal else 0
                line["discount"], done = upto - done, upto
            discount_id = row["id"]
    discount = sum(l["discount"] for l in lines)
    if not any(l["error"] for l in lines) and common_methods(db, [l["product_id"] for l in lines]) == []:
        discount_error = tr("اقلام سبد روش پرداخت مشترک ندارند.")
    return {"lines": lines, "total": total, "discount": discount, "payable": total - discount,
            "tier_discount": sum(l["tier_discount"] for l in lines), "discount_code_id": discount_id,
            "discount_error": discount_error, "has_error": any(l["error"] for l in lines)}


def checkout(db, user_id: int, use_wallet: bool = True, discount_code: str = None):
    """سفارش مادر سبد را می‌سازد (کیف پول و کد تخفیف همین‌جا رزرو می‌شوند) و ردیف سفارش را برمی‌گرداند."""
    q = quote(db, user_id, discount_code)
    if not q["lines"]:
        raise CartError(tr("سبد خرید خالی است."))
    if q["has_error"]:
        raise CartError(next(f"{l['name']}: {l['error']}" for l in q["lines"] if l["error"]))
    if q["discount_error"]:
        raise CartError(q["discount_error"])
    methods = common_methods(db, [l["product_id"] for l in q["lines"]])
    plan = db.plan_wallet_spend(user_id, q["payable"], use_wallet and (methods is None or "wallet" in methods))
    if plan["blocked"]:
        raise CartError(plan["message"])
    if q["discount_code_id"] and not db.claim_discount_use(q["discount_code_id"], user_id):
        raise CartError(tr("این کد تخفیف دیگر برای شما قابل استفاده نیست."))
    wallet_used = plan["wallet_used"]
    if wallet_used > 0:
        wallet_used = db.deduct_wallet_credit(user_id, wallet_used)
    try:
        order_id = db.create_cart_order(user_id, q["lines"], wallet_used, q["discount_code_id"])
    except Exception:
        if wallet_used:
            db.add_wallet_credit(user_id, wallet_used, "order_refund", "بازگشت وجه سبد خرید ناموفق")
        raise
    single = next((l for l in q["lines"] if l["quantity"] == 1), None)
    if single:
        db.gift_register_order(user_id, order_id)
    order = db.get_order(order_id)
    if order["final_price"] > 0 and not db.has_any_payable_method(order["final_price"], methods):
        db.reject_order(order_id)
        raise CartError(tr("در حال حاضر هیچ روش پرداخت فعالی برای این مبلغ در دسترس نیست."))
    return order


def summary_text(db, order_id: int) -> str:
    lines = db.order_cart_lines(order_id)
    gifted = db.gift_get_order(order_id)
    target = next((l["id"] for l in lines if l["quantity"] == 1), None) if gifted else None
    out = []
    for l in lines:
        text = f"▫️ {l['name'] or l['product_id']} × {l['quantity']} — {l['base_price']:,} تومان"
        if l["user_limit"]:
            text += f" | 👥 {l['user_limit']}"
        if l["config_name"]:
            text += f" | ✏️ {l['config_name']}"
        if l["id"] == target:
            text += " | 🎁 هدیه"
        out.append(text)
    return "\n".join(out)


async def deliver_cart(db, bot, order, notify_admins_fn=None) -> str:
    """بعد از claim شدن سفارش مادر: تقسیم و تحویل تک‌تک سفارش‌ها با مسیر معمول تحویل."""
    import payment_delivery

    order_id = order["id"]
    children = db.split_cart_order(order_id)
    if not children:
        db.release_order_claim(order_id)
        return tr("⚠️ پردازش سبد ناموفق بود؛ دوباره تلاش کنید.")
    failed = []
    for child_id in children:
        try:
            await payment_delivery.finalize_paid_order(db, bot, child_id, notify_admins_fn)
        except Exception:
            logger.exception("cart child order #%s failed", child_id)
            db.release_order_claim(child_id)
        if db.get_order(child_id)["status"] != "approved":
            failed.append(child_id)
    if not failed:
        return tr("✅ پرداخت تایید شد و همه‌ی اقلام سبد خرید تحویل داده شد.")
    ids = "، ".join(f"#{i}" for i in failed)
    message = f"⚠️ سبد خرید #{order_id}: تحویل سفارش‌های {ids} ناموفق بود و منتظر بررسی ادمین است."
    for chat_id in [order["user_id"], *db.list_admins()]:
        try:
            await bot.send_message(chat_id, message)
        except Exception:
            logger.warning("cart failure notice not sent to %s", chat_id)
    return message
