# -*- coding: utf-8 -*-
#‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
"""
منطق مشترکِ اجرای واقعیِ «تمدید سرویس» از حساب کاربری، برای استفاده در همه‌ی
مسیرهای تایید پرداخت (تایید دستی کارت‌به‌کارت در پنل ادمین، تایید خودکار
کیف‌پول، و وب‌هوک/چک‌وضعیتِ کریپتو-آبان‌گیت‌وی-درگاه‌سفارشی که از طریق
abangateway_payment.finalize_paid_order صدا زده می‌شود).

سفارش تمدید مثل سفارش «کانفیگ شخصی» از همان جدول orders با product_id=0
استفاده می‌کند (is_renewal=1)، جزئیات لازم در ستون‌های renewal_* ذخیره شده.
"""

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from panel_providers import get_provider, PanelError
from user_limit import provider_kwargs
import renewal_log

logger = logging.getLogger(__name__)
_GB = 1024 ** 3


async def _update_panel_links_user_limit(db, custom_config_id: int, user_limit: int):
    """Apply a user-limit change to every VPN panel belonging to a multi-panel service."""
    for link in db.panel_links_for_config(custom_config_id, active_only=True):
        link_server = db.get_panel_server(link["panel_server_id"])
        if not link_server:
            raise RenewalError("یکی از پنل‌های سرویس چندمقصدی دیگر در دسترس نیست.")
        link_provider = get_provider(link_server)
        if not getattr(link_provider, "supports_user_limit", False):
            raise RenewalError("یکی از پنل‌های سرویس چندمقصدی از محدودیت کاربر پشتیبانی نمی‌کند.")
        await link_provider.update_user(link["username"], **provider_kwargs(link_provider, user_limit))


def _report_failed_link_renewals(db, pool, failed_links, add_days):
    lines = []
    for link, exc in failed_links:
        try:
            db.add_custom_config_history(
                link["custom_config_id"], "extra_panel_renew_failed",
                f"تمدید {add_days} روزه پنل #{link['panel_server_id']} ({link['username']}) ناموفق بود: {str(exc)[:200]}",
            )
        except Exception:
            logger.exception("history write failed for link %s", link["id"])
        lines.append(f"سرویس #{link['custom_config_id']} | پنل #{link['panel_server_id']} | {link['username']}")
    text = ("⚠️ تمدید ناقص سرویس چندپنلی\n\n"
            f"پرداخت و پنل اصلی تمدید شد ولی تمدید {add_days} روزه این پنل‌ها شکست خورد "
            "و با تاریخ قبلی منقضی می‌شوند؛ دستی تمدید کنید:\n" + "\n".join(lines))
    try:
        renewal_log.alert(db, text)
    except Exception:
        logger.exception("failed-renewal alert could not be scheduled (pool=%s)", pool["id"])


def _renew_quota_pool(db, pool, mode, add_volume, add_days, fresh=False):
    """تمدید استخر سهمیه‌ی مشترک VPN+SSH. برای سرویس ترکیبی، حجم و انقضای واقعی در
    استخر نگهداری می‌شود (پنل VPN با سقف نامحدود ساخته شده و reconciler سقف آن را از
    استخر می‌سازد)، پس تمدید باید روی استخر اعمال شود نه فقط روی پنل؛ وگرنه استخر در
    تاریخ قدیمی منقضی و هر دو سرویس قطع می‌شد. مصرف هیچ‌وقت صفر نمی‌شود (شمارنده‌ی SSH
    تجمعی است)؛ بسته‌ی جدید روی سقف قبلی جمع می‌شود. برمی‌گرداند: سقف جدید (GB)."""
    pool_id = int(pool["id"])
    usage = db.get_quota_usage(pool_id) or {}
    old_limit = int(pool.get("limit_bytes") or 0)
    used = int(usage.get("used_bytes") or 0)
    if mode in ("full", "volume") and not add_volume:
        new_limit_gb = 0.0
    elif add_volume:
        # fresh=True (تمدید خودکار ماهانه): بسته‌ی تازه‌ی کامل از «اکنون»؛ وگرنه روی سقف قبلی جمع می‌شود.
        if fresh or old_limit <= 0:
            new_limit_gb = used / _GB + float(add_volume)
        else:
            new_limit_gb = old_limit / _GB + float(add_volume)
    else:
        new_limit_gb = old_limit / _GB
    expires_at = pool.get("expires_at")
    if add_days and db.quota_pool_first_use_pending(pool):
        # هنوز شروع نشده: روزهای تمدید به مدتِ ذخیره‌شده اضافه می‌شود تا از اولین اتصال حساب شود.
        db.add_quota_pool_first_use_days(pool_id, float(add_days))
    elif add_days:
        if expires_at:
            try:
                current = datetime.fromisoformat(str(expires_at).replace("Z", "+00:00"))
                if current.tzinfo is None:
                    current = current.replace(tzinfo=timezone.utc)
            except ValueError:
                current = datetime.now(timezone.utc)
        else:
            current = datetime.now(timezone.utc)
        base = max(current, datetime.now(timezone.utc))
        expires_at = (base + timedelta(days=int(add_days))).isoformat()
    db.set_quota_pool_limit(pool_id, new_limit_gb, expires_at)
    return new_limit_gb


async def renew_pooled_service(db, provider, username, pool, mode, add_volume, add_days, user_kwargs=None,
                               fresh=False):
    """تمدید کامل یک سرویس ترکیبی VPN+SSH: زمان روی پنل VPN، حجم/انقضا روی استخر مشترک،
    انقضا روی نودهای SSH و یک دور reconcile (فعال‌سازی مجدد اعضای قطع‌شده + اعمال سقف روی پنل).
    خطای پنل VPN به‌صورت PanelError به فراخوان می‌رسد (قبل از هر تغییر روی استخر)."""
    await provider.update_user(
        username, add_volume_gb=0, add_days=add_days, reset_usage=False,
        preserve_remaining=False, unlimited_volume=False, **(user_kwargs or {}),
    )
    failed_links = []
    for link in db.panel_links_for_pool(pool["id"]):
        try:
            link_server = db.get_panel_server(link["panel_server_id"])
            link_provider = get_provider(link_server)
            await link_provider.update_user(
                link["username"], add_volume_gb=0, add_days=add_days, reset_usage=False,
                preserve_remaining=False, unlimited_volume=False,
                **(user_kwargs or {}),
            )
        except Exception as exc:
            logger.exception("multi-panel renewal: extra panel renew failed (pool=%s, link=%s)",
                             pool["id"], link["id"])
            failed_links.append((link, exc))
    if failed_links:
        _report_failed_link_renewals(db, pool, failed_links, add_days)
    new_limit_gb = _renew_quota_pool(db, pool, mode, add_volume, add_days, fresh=fresh)
    try:
        from quota_reconciler import QuotaReconciler
        reconciler = QuotaReconciler(db)
        await reconciler.push_pool_expiry(pool["id"])
        await reconciler.reconcile_pool(db.get_quota_pool(pool["id"]))
    except Exception:
        logger.exception("combined renewal: post-renew pool sync failed (pool=%s)", pool["id"])
    return new_limit_gb
#‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍


class RenewalError(Exception):
    """خطای قابل‌نمایش به کاربر/ادمین در فرایند تمدید سرویس."""
    pass


_MIN_TRACKED_USAGE = 1024 * 1024  # مصرف‌های زیر ۱MB برای تشخیص «ریست نشده» قابل اتکا نیستند


async def _ensure_usage_reset(provider, username, before, update_kwargs, attempts: int = 3):
    """بعد از تمدید کامل با ریست (برای همه‌ی پنل‌ها): مصرف باید واقعاً از قبل از تمدید کمتر شده باشد.
    بعضی پنل‌ها ریست را بی‌صدا نادیده می‌گیرند یا خطایش را می‌خورند؛ در این حالت سقف جدید اعمال می‌شود
    ولی مصرف می‌ماند و حجم باقیمانده تغییری نمی‌کند. اینجا مصرف از پنل خوانده می‌شود و در صورت لزوم
    همان تمدید (مطلق و idempotent، بدون افزودن زمان) تکرار می‌شود؛ اگر باز هم اعمال نشد RenewalError می‌دهد.
    اگر وضعیت قبلی/مصرف قابل خواندن نباشد، بررسی رد می‌شود (رفتار قبلی)."""
    total, remaining = before.get("total_bytes"), before.get("remaining_bytes")
    if not total or remaining is None:
        return
    used_before = total if remaining == 0 else total - remaining
    if used_before < _MIN_TRACKED_USAGE:
        return
    retry_kwargs = dict(update_kwargs, add_days=0)
    for attempt in range(attempts):
        try:
            usage = await provider.get_user_usage(username)
        except Exception:
            logger.warning("renewal reset check: reading usage failed (%s)", username, exc_info=True)
            return
        used = usage.get("used_bytes")
        if used is None:
            return
        if int(used) < used_before:
            return
        if attempt == attempts - 1:
            break
        logger.warning("renewal reset check: usage not reset for %s (before=%s now=%s), retry %s",
                       username, used_before, used, attempt + 1)
        await asyncio.sleep(1.5)
        await provider.update_user(username, **retry_kwargs)
    raise RenewalError(
        "ریست مصرف روی پنل اعمال نشد (مصرف سرویس بعد از تمدید کامل هنوز صفر نشده)؛ تمدید موفق در نظر گرفته نشد."
    )


def _carry_flags(order):
    """(carry_volume, carry_time) از snapshot سفارش؛ NULL یعنی رفتار قدیمی (انتقال)."""
    keys = order.keys() if hasattr(order, "keys") else ()
    def flag(name):
        value = order[name] if name in keys else None
        return True if value is None else bool(value)
    return flag("renewal_carry_volume"), flag("renewal_carry_time")


async def execute_renewal(db, order) -> str:
    """تمدید را اجرا می‌کند؛ در بات نماینده VIP حجم تمدید از اعتبار او کم می‌شود."""
    if order["renewal_mode"] not in ("full", "volume"):
        return await _execute_renewal(db, order)
    from reseller_auto_provision import reseller_volume_charge, ResellerCreditError
    try:
        with reseller_volume_charge(db, order["renewal_add_volume_gb"] or 0,
                                    f"تمدید سرویس - سفارش #{order['id']}"):
            return await _execute_renewal(db, order)
    except ResellerCreditError as e:
        raise RenewalError(str(e)) from e


async def _execute_renewal(db, order) -> str:
    """تمدید واقعی را روی پنل/بوکینگ محلی اعمال می‌کند و متن نتیجه را برمی‌گرداند.
    در صورت شکست RenewalError صادر می‌شود (مبلغ را خودِ فراخوان باید مدیریت کند)."""
    kind = order["renewal_target_kind"]
    target_id = order["renewal_target_id"]
    mode = order["renewal_mode"]
    add_volume = order["renewal_add_volume_gb"] or 0
    add_days = order["renewal_add_days"] or 0

    if kind == "node":
        sub = db.get_node_subscription(int(target_id)) if hasattr(db, "get_node_subscription") else None
        if not sub or int(sub.get("user_id") or 0) != int(order["user_id"]):
            raise RenewalError("سرویس نودی پیدا نشد یا متعلق به شما نیست.")
        if mode not in ("full", "volume", "time"):
            raise RenewalError("این نوع تمدید برای سرویس نودی پشتیبانی نمی‌شود.")
        pool = db.get_quota_pool(int(sub.get("quota_pool_id") or 0)) if sub.get("quota_pool_id") else None
        if not pool or int(pool.get("user_id") or 0) != int(order["user_id"]):
            raise RenewalError("استخر حجم سرویس نودی پیدا نشد.")
        try:
            new_limit = _renew_quota_pool(db, pool, mode, add_volume, add_days)
            fresh_pool = db.get_quota_pool(int(pool["id"])) or {}
            with db._get_conn() as conn:
                conn.execute("UPDATE node_subscriptions SET volume_gb=?, expires_at=? WHERE id=? AND user_id=?",
                             (float(new_limit), fresh_pool.get("expires_at"), int(target_id), int(order["user_id"])))
            try:
                from quota_reconciler import QuotaReconciler
                reconciler = QuotaReconciler(db)
                await reconciler.push_pool_expiry(int(pool["id"]))
                await reconciler.reconcile_pool(db.get_quota_pool(int(pool["id"])))
            except Exception:
                # Pool is already the billing source of truth. Do not report a paid
                # renewal as failed after the database terms were committed; the
                # periodic reconciler will retry enforcement on the nodes.
                logger.exception("node subscription renewal committed but node sync is pending (pool=%s)", pool["id"])
        except Exception as exc:
            raise RenewalError(f"تمدید استخر سرویس نودی ناموفق بود: {str(exc)[:220]}") from exc
        return f"✅ سرویس نودی با موفقیت تمدید شد. سقف حجم جدید: {new_limit:g} گیگابایت."

    if kind == "custom":
        cc = db.get_custom_config_owned(target_id, order["user_id"])
        if not cc:
            raise RenewalError("این سرویس دیگر یافت نشد (شاید قبلاً حذف شده).")
        server = db.get_panel_server(cc["panel_server_id"])
        if not server or not server["is_active"]:
            raise RenewalError("سرور پنل مربوط به این سرویس یافت نشد یا غیرفعال است.")
        # مقصد اختصاصیِ محصول در زمان ساخت سرویس روی خود رکورد سرویس snapshot شده؛
        # برای تمدید همان مقصد اعمال می‌شود. سرویس‌های قدیمی مقدار NULL دارند و
        # دقیقاً مثل قبل از تنظیمات سراسری پنل استفاده می‌کنند.
        try:
            from product_targets import apply_target_config
            server = apply_target_config(server, cc["panel_target_config"])
        except (KeyError, IndexError, TypeError):
            pass
        set_volume_gb = None
        renewal_users = order["renewal_user_limit"] if "renewal_user_limit" in order.keys() else None
        if mode == "users":
            if not renewal_users:
                raise RenewalError("تعداد کاربر درخواستی نامعتبر است.")
            try:
                provider = get_provider(server)
                if not getattr(provider, "supports_user_limit", False):
                    raise RenewalError("پنل این سرویس از محدودیت کاربر پشتیبانی نمی‌کند.")
                await provider.update_user(cc["username"], **provider_kwargs(provider, renewal_users))
                await _update_panel_links_user_limit(db, cc["id"], renewal_users)
            except PanelError as e:
                raise RenewalError(str(e)) from e
            db.set_custom_config_user_limit(cc["id"], renewal_users)
            renewal_log.notify(db, order, cc["display_name"] or cc["username"])
            return f"✅ تعداد کاربر همزمان سرویس شما به {renewal_users} افزایش یافت."
        try:
            provider = get_provider(server)
            before = await renewal_log.service_snapshot(db, cc, provider)
            # تمدید کامل: مصرف ریست نمی‌شود؛ حجم بسته‌ی جدید مستقیماً روی سقف قبلی جمع می‌شود
            # (در نتیجه حجم باقیمانده + بسته‌ی جدید)، دقیقاً مثل زمان که روی زمان باقیمانده جمع می‌شود.
            # فرمول قبلی (سقف = باقیمانده + بسته، سپس ریست مصرف) به موفق‌شدن مرحله‌ی ریست وابسته بود؛
            # اگر ریست اعمال نمی‌شد، باقیمانده‌ی نهایی می‌شد «دو برابرِ باقیمانده‌ی قبلی» و بسته‌ی جدید گم می‌شد.
            # فقط وقتی سقف فعلی مشخص و محدود نباشد (سرویس نامحدود/وضعیت نامعلوم)، رفتار قبلی حفظ می‌شود.
            reset_usage = (mode == "full")
            preserve_remaining = (mode == "full")
            # قوانین «تمدید کامل» محصول (snapshot روی سفارش)؛ NULL = رفتار قدیمی (انتقال هر دو).
            carry_volume, carry_time = _carry_flags(order)
            if mode == "full" and add_volume and before.get("total_bytes") and carry_volume:
                reset_usage = False
                preserve_remaining = False
            if mode == "full" and not carry_volume:
                # بدون انتقال حجم: مصرف صفر و سقف دقیقاً بسته‌ی جدید (حجم باقیمانده حذف می‌شود).
                reset_usage = True
                preserve_remaining = False
            panel_add_days = add_days
            time_reset_applied = False
            if mode == "full" and not carry_time and add_days:
                seconds_left = before.get("seconds_left")
                if seconds_left is not None and seconds_left > 0:
                    # پروایدرها روی زمان باقیمانده «جمع» می‌کنند؛ برای ریست زمان، مقدار باقیمانده
                    # از روزهای بسته‌ی جدید کم می‌شود تا انقضا ≈ اکنون + روزهای بسته‌ی جدید شود.
                    panel_add_days = int(round(add_days - seconds_left / 86400.0))
                    time_reset_applied = True
            # پلن با حجم ۰ یعنی «نامحدود»: در تمدید کامل/حجم باید سقف حجم سرویس هم نامحدود شود
            # (قبلاً add_volume=0 فقط «بدون تغییر حجم» تلقی می‌شد و فقط زمان اضافه می‌شد).
            unlimited_volume = mode in ("full", "volume") and not add_volume
            if unlimited_volume:
                preserve_remaining = False
            pool = db.quota_pool_for_custom_config(cc["id"])
            if pool:
                # سرویس ترکیبی VPN+SSH: سقف/انقضای واقعی در استخر مشترک است. روی پنل فقط زمان
                # تمدید می‌شود (حجم پنل را reconciler از استخر می‌سازد) و مصرف ریست نمی‌شود.
                new_pool_limit_gb = await renew_pooled_service(
                    db, provider, cc["username"], pool, mode, add_volume, add_days,
                    user_kwargs=provider_kwargs(provider, renewal_users),
                )
                set_volume_gb = new_pool_limit_gb
            else:
                update_kwargs = dict(
                    add_volume_gb=add_volume, add_days=panel_add_days, reset_usage=reset_usage,
                    preserve_remaining=preserve_remaining, unlimited_volume=unlimited_volume,
                    **provider_kwargs(provider, renewal_users),
                )
                await provider.update_user(cc["username"], **update_kwargs)
                if reset_usage and not preserve_remaining and not unlimited_volume and add_volume:
                    await _ensure_usage_reset(provider, cc["username"], before, update_kwargs)
            if pool:
                pass
            elif unlimited_volume:
                set_volume_gb = 0
            elif mode == "full" and add_volume and not carry_volume:
                # بدون انتقال حجم: سقف جدید دقیقاً بسته‌ی محصول است.
                set_volume_gb = add_volume
            elif mode == "full" and add_volume:
                # سقف واقعیِ بعد از preserve_remaining را از خود پنل می‌خوانیم تا رکورد‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
                # محلی دقیقاً هم‌سو با پنل بماند (نه با محاسبه‌ی جداگانه و احتمالاً ناهم‌خوان).‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
                usage = await provider.get_user_usage(cc["username"])
                set_volume_gb = usage["data_limit_bytes"] / (1024 ** 3)
                # همگام‌سازی user_limit از پنل (اگر پنل پشتیبانی کند)
                if getattr(provider, "supports_user_limit", False) and usage.get("user_limit"):
                    renewal_users = int(usage["user_limit"])
        except PanelError as e:
            raise RenewalError(str(e)) from e
        db.apply_custom_config_renewal(
            cc["id"], add_volume, add_days, full_reset=(mode == "full"), set_volume_gb=set_volume_gb,
            reset_time=(time_reset_applied and not pool),
        )
        if renewal_users and getattr(provider, "supports_user_limit", False):
            db.set_custom_config_user_limit(cc["id"], renewal_users)
        updated = db.get_custom_config_owned(cc["id"], order["user_id"]) or cc
        renewal_log.notify(db, order, cc["display_name"] or cc["username"], before, updated, provider)
        return "✅ سرویس شما با موفقیت تمدید شد."

    if kind == "config":
        new_expiry = db.extend_pool_config_expiry(target_id, order["user_id"], add_days)
        if not new_expiry:
            raise RenewalError("این سرویس دیگر یافت نشد (شاید قبلاً حذف شده).")
        renewal_log.notify(db, order, "کانفیگ بانک")
        return "✅ سرویس شما با موفقیت تمدید شد."

    raise RenewalError("نوع سرویس برای تمدید نامعتبر است.")
#‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
# 		   		 		  	 	 		 		   		  	 	 		 			  		 				 			  	 
