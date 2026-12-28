#‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
from i18n import tr
# -*- coding: utf-8 -*-
"""
تحویل حرفه‌ای کانفیگ به کاربر

این ماژول منطق مشترک تحویل کانفیگ را برای هر سه مسیر فراهم می‌کند:
  ۱) خرید از کیف پول/کد تخفیف که به‌صورت خودکار تایید می‌شود (handlers_user.py)
  ۲) خرید با رسید کارت‌به‌کارت که ادمین از داخل خودِ بات تایید می‌کند (handlers_admin.py)
  ۳) خرید/سفارش شخصی که ادمین از پنل وب مستقل تایید می‌کند (admin_panel/server.py)

خروجی شامل: عکس QR کد لینک اشتراک، مشخصات کامل سفارش، و پیام تشکر است.

ساخت QR و متن کپشن (build_qr_bytes / build_delivery_caption) عمداً بدون وابستگی
به aiogram نوشته شده‌اند تا پنل وب مستقل (که نمونه‌ای از Bot در اختیار ندارد و
مستقیم با Bot API خام کار می‌کند) هم بتواند از همین منطق برای ارسال همان پیام
«شیک» استفاده کند، نه فقط یک لینک خشک و ساده.
"""

import asyncio
import html as html_lib
import logging
import math
import os
import re
import time
import urllib.parse
from datetime import datetime
from io import BytesIO

import qrcode

logger = logging.getLogger(__name__)

import dedicated_sub
import delivery_extras
import delivery_styles
import rich_message
from aiogram import Bot
from aiogram.types import BufferedInputFile, CopyTextButton, InlineKeyboardButton, InlineKeyboardMarkup

import config
from jalali import to_jalali_str
from sub_info import fetch_individual_links, fetch_sub_info, _CONFIG_SCHEMES, panel_sub_info
from notification_i18n import localized, user_language

# -----------------------------------------------------------------------
# تصویر پس‌زمینه‌ی سفارشی برای کد QR کانفیگ (فعلاً فقط از داخل خودِ بات اصلی
# قابل تنظیم است - در handlers_admin.py، بخش «تنظیمات ارسال کانفیگ»).
# خودِ کد QR همیشه روی یک کادر کاملاً سفید قرار می‌گیرد تا قابل‌اسکن بودنش
# تضمین شود؛ تصویر انتخابی ادمین فقط به‌عنوان تزئین دور این کادر استفاده
# می‌شود. چون این تابع‌ها بدون وابستگی به aiogram نوشته شده‌اند، پنل وب
# مستقل (admin_panel/config_delivery_web.py) هم می‌تواند از همین منطق
# (و همین پس‌زمینه‌ی مشترکِ ذخیره‌شده در settings) استفاده کند.
QR_BACKGROUND_PATH = os.path.join(config.BASE_DIR, "qr_background.png")
QR_BACKGROUND_SETTING_KEY = "qr_background_enabled"

QR_CANVAS_SIZE = 1000       # اندازه‌ی نهایی تصویر مربعی خروجی (پیکسل)
QR_PANEL_RATIO = 0.62       # نسبت عرض کادر سفید حامل QR به کل تصویر‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
QR_PANEL_PADDING_RATIO = 0.09  # حاشیه‌ی سفید داخل کادر، دور خودِ QR
QR_PANEL_RADIUS_RATIO = 0.06   # شعاع گردی گوشه‌های کادر سفید


def has_qr_background() -> bool:
    """آیا ادمین تا الان تصویر پس‌زمینه‌ای برای QR آپلود کرده؟"""
    return os.path.isfile(QR_BACKGROUND_PATH)


def qr_background_enabled(db) -> bool:
    """آیا استفاده از پس‌زمینه فعال است؟ (هم باید فایلی آپلود شده باشد، هم سوییچ روشن باشد)."""
    if db is None or not has_qr_background():
        return False
    return db.get_setting(QR_BACKGROUND_SETTING_KEY, "1") != "0"
#‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍


def save_qr_background(source_path: str) -> None:
    """تصویر آپلودشده توسط ادمین (هر فرمتی) را می‌خواند، به RGB تبدیل و به‌صورت
    یک PNG ثابت ذخیره می‌کند تا همیشه یک مسیر واحد و قابل‌پیش‌بینی داشته باشیم."""
    from PIL import Image
    with Image.open(source_path) as img:
        img = img.convert("RGB")
        img.save(QR_BACKGROUND_PATH, format="PNG")


QR_BACKGROUND_MAX_BYTES = 8 * 1024 * 1024
QR_BACKGROUND_MIN_SIDE = 300


def save_qr_background_bytes(data: bytes) -> None:
    """مثل مسیر آپلود داخل بات (handlers_admin.on_qr_background_photo)، ولی از روی بایت‌ها؛
    برای پنل وب و مینی‌اپ. در صورت مشکل ValueError با پیام فارسی می‌دهد."""
    import tempfile
    from io import BytesIO as _BytesIO
    from PIL import Image
    if not data:
        raise ValueError(tr("فایلی ارسال نشد."))
    if len(data) > QR_BACKGROUND_MAX_BYTES:
        raise ValueError(tr("حجم تصویر نباید بیشتر از ۸ مگابایت باشد."))
    try:
        with Image.open(_BytesIO(data)) as probe:
            probe.verify()
        with Image.open(_BytesIO(data)) as probe:
            width, height = probe.size
    except Exception:
        raise ValueError(tr("فایل تصویر سالم نیست؛ یک JPG یا PNG بفرستید."))
    if width < QR_BACKGROUND_MIN_SIDE or height < QR_BACKGROUND_MIN_SIDE:
        raise ValueError(tr("ابعاد تصویر خیلی کوچک است (حداقل ۳۰۰×۳۰۰؛ ۵۰۰×۵۰۰ یا بیشتر پیشنهاد می‌شود)."))
    with tempfile.TemporaryDirectory(prefix="qr_bg_") as tmp_dir:
        tmp_path = os.path.join(tmp_dir, "uploaded")
        with open(tmp_path, "wb") as f:
            f.write(data)
        save_qr_background(tmp_path)


def remove_qr_background() -> bool:
    """حذف تصویر پس‌زمینه‌ی فعلی (اگر وجود داشته باشد)."""
    if has_qr_background():
        os.remove(QR_BACKGROUND_PATH)
        return True
    return False


def _compose_qr_with_background(qr_img) -> "Image.Image":
    """کد QR (تصویر PIL سیاه/سفید ساخته‌شده توسط کتابخانه‌ی qrcode) را روی یک
    کادر کاملاً سفید در مرکز تصویر پس‌زمینه‌ی ادمین می‌چسباند. خودِ پیکسل‌های
    QR هیچ‌وقت روی پس‌زمینه قرار نمی‌گیرند - فقط دور کادر سفید تزئین می‌شود -
    تا اسکن‌پذیری کد در هر شرایطی (هر عکسی که ادمین انتخاب کند) تضمین بماند."""
    from PIL import Image, ImageDraw

    with Image.open(QR_BACKGROUND_PATH) as bg_raw:
        bg = bg_raw.convert("RGB")
        # برش مرکزی به مربع، سپس تغییر اندازه به بومِ نهایی
        w, h = bg.size
        side = min(w, h)
        left = (w - side) // 2
        top = (h - side) // 2
        bg = bg.crop((left, top, left + side, top + side))
        bg = bg.resize((QR_CANVAS_SIZE, QR_CANVAS_SIZE), Image.LANCZOS)

    canvas = bg.convert("RGBA")

    # کادر سفید گردشده در مرکز، با سوپرسمپل برای لبه‌های صاف
    panel_size = int(QR_CANVAS_SIZE * QR_PANEL_RATIO)
    radius = int(panel_size * QR_PANEL_RADIUS_RATIO)
    scale = 4
    mask_big = Image.new("L", (panel_size * scale, panel_size * scale), 0)
    ImageDraw.Draw(mask_big).rounded_rectangle(
        (0, 0, panel_size * scale - 1, panel_size * scale - 1),
        radius=radius * scale,
        fill=255,
    )
    mask = mask_big.resize((panel_size, panel_size), Image.LANCZOS)

    panel = Image.new("RGBA", (panel_size, panel_size), (255, 255, 255, 255))
    panel_pos = ((QR_CANVAS_SIZE - panel_size) // 2, (QR_CANVAS_SIZE - panel_size) // 2)
    canvas.paste(panel, panel_pos, mask)

    # خودِ QR، با حاشیه‌ی سفید داخل کادر، دقیقاً وسط کادر
    padding = int(panel_size * QR_PANEL_PADDING_RATIO)
    qr_target = panel_size - 2 * padding
    qr_img = qr_img.convert("RGB").resize((qr_target, qr_target), Image.NEAREST)
    qr_pos = (panel_pos[0] + padding, panel_pos[1] + padding)
    canvas.paste(qr_img, qr_pos)

    return canvas.convert("RGB")


def build_qr_bytes(link: str, db=None) -> bytes:
    """ساخت بایت‌های تصویر PNG کد QR از روی لینک اشتراک (بدون وابستگی به aiogram).
    اگر ادمین پس‌زمینه‌ای برای QR تنظیم و فعال کرده باشد (db داده شده و
    qr_background_enabled(db) درست باشد)، همان تصویر دور کد QR چیده می‌شود؛
    در غیر این صورت همان کد QR ساده‌ی سیاه/سفید قبلی برگردانده می‌شود."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=3,
    )
    qr.add_data(link)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")

    buffer = BytesIO()
    if qr_background_enabled(db):
        try:
            final_img = _compose_qr_with_background(img)
            final_img.save(buffer, format="PNG")
        except Exception:
            buffer = BytesIO()
            img.save(buffer, format="PNG")
    else:
        img.save(buffer, format="PNG")
    buffer.seek(0)
    return buffer.read()


def _build_qr_photo(link: str, filename: str = "config_qr.png", db=None) -> BufferedInputFile:
    """نگاشت بایت‌های QR به فرمت قابل ارسال aiogram."""
    return BufferedInputFile(build_qr_bytes(link, db=db), filename=filename)


async def qr_bytes_with_fallback(link: str, db=None):
    """بایت‌های PNG کد QR یا None. QR فقط به قالب تحویل وابسته نیست: اول لینک ساب اختصاصی، بعد خودِ لینک،
    و اگر ساخت QR شکست خورد (مثلاً لینک خیلی بلند) از مشخصات خودِ سرویس (ساب/اولین کانفیگ) ساخته می‌شود."""
    candidates = []
    if db is not None and isinstance(link, str) and link.startswith(("http://", "https://")):
        try:
            candidates.append(await asyncio.to_thread(dedicated_sub.dedicated_link_for_upstream, db, link))
        except Exception:
            logger.debug("خواندن لینک ساب اختصاصی برای QR ناموفق بود.", exc_info=True)
    candidates.append(link)
    tried = set()

    async def _try(value):
        if not value or value in tried:
            return None
        tried.add(value)
        try:
            return await asyncio.to_thread(build_qr_bytes, value, db)
        except Exception:
            logger.warning("ساخت QR برای یک گزینه ناموفق بود.", exc_info=True)
            return None

    for cand in candidates:
        data = await _try(cand)
        if data:
            return data
    try:
        svc = await collect_service_info(link)
        for cand in [svc.get("sub_url")] + list(svc.get("configs") or [])[:3]:
            data = await _try(cand)
            if data:
                return data
    except Exception:
        logger.debug("ساخت QR از مشخصات سرویس ناموفق بود.", exc_info=True)
    return None


def build_delivery_caption(
    product_name: str,
    idx: int,
    total: int,
    order_id: int = None,
    jalali_ready_date: str = None,
    category_name: str = None,
) -> str:
    """متن کامل کپشن تحویل کانفیگ (مشخصات سفارش + راهنمای اتصال + پیام تشکر)."""
    if jalali_ready_date is None:
        jalali_ready_date = to_jalali_str(datetime.now(), with_time=True)

    caption = "🎉 با تشکر از خرید شما!\n\n"
    caption += "✅ کانفیگ شما با موفقیت صادر و آماده استفاده است.\n\n"
    caption += "🧾 مشخصات سفارش\n"
    if order_id:
        caption += f"┣ 🆔 شماره سفارش: #{order_id}\n"
    if category_name:
        caption += f"┣ 📂 دسته: {category_name}\n"
    caption += f"┣ 📦 پلن: {product_name}\n"
    if total > 1:
        caption += f"┣ 🔢 کانفیگ {idx} از {total}\n"
    caption += f"┗ 📅 تاریخ تحویل: {jalali_ready_date}\n\n"
    caption += (
        "📱 برای اتصال، کافیست تصویر QR بالا را با اپلیکیشن V2Ray خود اسکن کنید؛ "
        "یا لینک اشتراک را که در پیام بعدی برایتان ارسال می‌شود، کپی و در بخش "
        "«افزودن اشتراک/Subscription» اپلیکیشن وارد نمایید.\n\n"
        "🔒 این کانفیگ به‌صورت اختصاصی فقط برای شما صادر شده؛ لطفاً آن را با دیگران به اشتراک نگذارید "
        "تا کیفیت اتصال شما حفظ شود.\n\n"
        "📞 در صورت بروز هرگونه مشکل در اتصال، از بخش «ارتباط با پشتیبانی» با ما در تماس باشید.\n\n"
        "🙏 از اعتماد شما سپاسگزاریم و امیدواریم از سرویس‌مان راضی باشید."
    )
    return caption


def build_summary_text(final_price: int, total: int) -> str:
    summary = f"💰 مبلغ کل پرداخت‌شده: {final_price:,} تومان"
    if total > 1:
        summary += f" ({total} عدد کانفیگ)"
    return summary


async def send_individual_configs(bot: Bot, user_tg_id: int, links: list, db=None) -> None:
    """نسخه‌ی عمومی، برای استفاده از خارج این ماژول (مثلاً فلوی کانفیگ تست در handlers_user.py)."""
    await _send_individual_configs(bot, user_tg_id, links, db=db)


async def _send_individual_configs(bot: Bot, user_tg_id: int, links: list, db=None) -> None:
    """کانفیگ‌های تکی داخل یک اشتراک را در قالب یک یا چند پیام (با رعایت سقف
    ۴۰۹۶ کاراکتری تلگرام) ارسال می‌کند. خطای احتمالی (مثلاً پارس مارک‌داون)
    نباید مانع تحویل اصلی سفارش شود، پس کاملاً silent-fail است.
    """
    header = localized("📋 کانفیگ‌های تکی این اشتراک (اگه لینک اشتراک رو نتونستی مستقیم اضافه کنی، هرکدوم از این‌ها رو تکی وارد کن):\n\n", db, user_tg_id)
    chunk = header
    chunks = []
    for c in links:
        piece = f"`{c}`\n\n"
        if len(chunk) + len(piece) > 3800:
            chunks.append(chunk)
            chunk = ""
        chunk += piece
    if chunk.strip():
        chunks.append(chunk)

    for part in chunks:
        try:
            await bot.send_message(user_tg_id, localized(part, db, user_tg_id), parse_mode="Markdown")
        except Exception:
            try:
                await bot.send_message(user_tg_id, localized(part, db, user_tg_id))
            except Exception:
                pass


_USER_ORDINALS = ("اول", "دوم", "سوم", "چهارم", "پنجم", "ششم", "هفتم", "هشتم", "نهم", "دهم")


def wui_service_links(db, config_id, subscriptions=None):
    """Use the same numbered tokens as delivery, scoped to this service."""
    urls = [s['subscription_url'] for s in subscriptions or [] if s.get('subscription_url')]
    if urls:
        db.ds_sync_user_links(config_id, urls)
    with db._get_conn() as conn:
        rows = conn.execute('SELECT token, upstream_url FROM sub_user_links WHERE config_id=? ORDER BY user_no',
                            (config_id,)).fetchall()
    if rows and dedicated_sub.link_for_config(db, config_id):
        profile = dedicated_sub.profile_for_config(db, config_id)
        return [dedicated_sub.link_for_token(db, row['token'], profile) for row in rows]
    return [row['upstream_url'] for row in rows]


def user_links_messages(links: list, L=None) -> list:
    """لینک همه‌ی کاربران در یک پیام (در صورت عبور از سقف تلگرام، چند پیام)."""
    L = L or (lambda t: t)
    messages, chunk = [], ""
    for number, link in enumerate(links, start=1):
        label = _USER_ORDINALS[number - 1] if number <= len(_USER_ORDINALS) else str(number)
        piece = f"👤 {L('کاربر ' + label)}:\n<code>{_h(link)}</code>\n\n"
        if chunk and len(chunk) + len(piece) > 3800:
            messages.append(chunk.rstrip())
            chunk = ""
        chunk += piece
    if chunk:
        messages.append(chunk.rstrip())
    return messages


def service_link_groups(db, links: list) -> list:
    """Group the per-user links of one W-UI service together; every other link stays alone."""
    groups, by_config = [], {}
    merge = db is not None and _delivery_flags(db)[0]
    for link in links:
        row = None
        if merge:
            try:
                row = db.ds_user_link_by_upstream(dedicated_sub.upstream_for_link(db, link))
            except Exception:
                logger.warning("تشخیص لینک کاربران ناموفق بود.", exc_info=True)
        if row is None:
            groups.append([link])
        elif row["config_id"] in by_config:
            by_config[row["config_id"]].append(link)
        else:
            by_config[row["config_id"]] = group = [link]
            groups.append(group)
    return groups


def _panel_type_for_link(db, link: str) -> str:
    try:
        upstream = dedicated_sub.upstream_for_link(db, link)
        cc = db.ds_find_config_by_sub_url(upstream)
        if cc is None:
            user = db.ds_user_link_by_upstream(upstream)
            cc = db.ds_get_config(user["config_id"]) if user is not None else None
        server = db.get_panel_server(int(cc["panel_server_id"])) if cc is not None and cc["panel_server_id"] else None
        return str(server["panel_type"] or "") if server else ""
    except Exception:
        logger.debug("تشخیص پنل از روی لینک ناموفق بود.", exc_info=True)
        return ""


def _delivery_template(db, provider_key: str) -> str:
    template = (db.get_setting(f"delivery_message_template_{provider_key}", "") or "").strip()
    template = template or (db.get_setting("delivery_message_template_default", "") or "").strip()
    if provider_key == "wui":
        # Previously saved copies of the default template may promise a follow-up file.
        template = template.replace(_FILE_NOTICE, "").rstrip()
    return template


def _format_template(template: str, values: dict):
    try:
        text = template.format_map(values)
    except (KeyError, ValueError, IndexError, AttributeError, TypeError):
        logger.warning("قالب تحویل نامعتبر است؛ از قالب پیش‌فرض استفاده شد.")
        return None
    return text if text.strip() else None


def _user_block(links: list, L, code: bool) -> str:
    parts = []
    for number, link in enumerate(links, start=1):
        label = _USER_ORDINALS[number - 1] if number <= len(_USER_ORDINALS) else str(number)
        url = f"<code>{_h(link)}</code>" if code else _h(link)
        parts.append(f"👤 {L('کاربر ' + label)}:\n{url}")
    return "\n\n".join(parts)


async def prepare_group_delivery(links: list, product_name: str, idx: int, total: int,
                                 db, user_tg_id: int = None, panel_type: str = "") -> tuple:
    """One templated (caption, extras) message for all user links of a single service."""
    L = (lambda t: localized(t, db, user_tg_id)) if user_tg_id is not None else (lambda t: t)
    upstreams = [dedicated_sub.upstream_for_link(db, link) for link in links]
    shown = [dedicated_sub.dedicated_link_for_upstream(db, url) for url in upstreams]
    services = [await collect_service_info(url, product_name) for url in upstreams]
    svc = dict(services[0])
    info = await panel_sub_info(db, upstreams[0])
    if info:
        total_bytes = int(info.get("total") or 0)
        svc.update({"volume": _format_volume(total_bytes), "duration": _format_duration(info.get("expire")),
                    "total_bytes": total_bytes, "expire_ts": info.get("expire"),
                    "used_bytes": int(info.get("upload") or 0) + int(info.get("download") or 0)})
    _, individual_on = _delivery_flags(db)
    svc["configs"] = [c for s in services for c in s["configs"]] if individual_on else []
    user = db.ds_user_link_by_upstream(upstreams[0])
    username = str(user["username"] or "") if user is not None else ""
    values = {k: html_lib.escape(str(v)) for k, v in
              template_param_values(svc, product_name, idx, total, username).items()}
    panel_type = _panel_type_for_link(db, links[0]) or panel_type or "wui"
    key = re.sub(r"[^a-z0-9_]+", "_", panel_type.lower()).strip("_") or "wui"

    def render(template: str):
        current = dict(values)
        for name, urls in (("subscription_url", shown), ("subscription_link", shown), ("raw_link", upstreams)):
            template = template.replace("<code>{%s}</code>" % name, "{_coded_%s}" % name)
            current["_coded_" + name] = _user_block(urls, L, True)
            current[name] = _user_block(urls, L, False)
        return _format_template(template, current)

    custom = _delivery_template(db, key)
    text = (render(custom) if custom else None) or render(default_delivery_template(key))
    return split_custom_delivery_text(text)


async def user_qr_photos(links: list, db, user_tg_id: int = None):
    """(QR bytes, caption) for each user link of a multi-user service."""
    for number, link in enumerate(links, start=1):
        shown = dedicated_sub.dedicated_link_for_upstream(db, dedicated_sub.upstream_for_link(db, link))
        data = await qr_bytes_with_fallback(shown, db)
        if data:
            label = _USER_ORDINALS[number - 1] if number <= len(_USER_ORDINALS) else str(number)
            text = f"کاربر {label}"
            if user_tg_id is not None:
                text = localized(text, db, user_tg_id)
            yield data, f"👤 {text}"


def _delivery_flags(db) -> tuple:
    """خروجی: (ارسال لینک اشتراک فعال است؟, ارسال کانفیگ‌های تکی فعال است؟).
    اگر db داده نشود (فراخوانی قدیمی بدون این پارامتر)، هر دو پیش‌فرض فعال‌اند."""
    if db is None:
        return True, True
    sub_link_on = db.get_setting("deliver_sub_link_enabled", "1") != "0"
    individual_on = db.get_setting("deliver_individual_configs_enabled", "1") != "0"
    return sub_link_on, individual_on


def _post_delivery_media_for_prefix(db, prefix: str):
    """Return (source chat, ordered message ids); accepts legacy single-id settings."""
    import json
    chat_id = (db.get_setting(prefix + "_media_chat_id", "") or "").strip()
    raw_ids = (db.get_setting(prefix + "_media_message_ids", "") or "").strip()
    legacy_id = (db.get_setting(prefix + "_media_message_id", "") or "").strip()
    try:
        ids = json.loads(raw_ids) if raw_ids else ([int(legacy_id)] if legacy_id.isdigit() else [])
    except Exception:
        ids = [int(legacy_id)] if legacy_id.isdigit() else []
    ids = [int(x) for x in ids if str(x).lstrip("-").isdigit()]
    if chat_id and chat_id.lstrip("-").isdigit() and ids:
        return int(chat_id), ids
    return None


def get_post_delivery_media(db, is_test: bool = False):
    """پیام چندرسانه‌ای ذخیره‌شده؛ متن اختصاصی تست بر رسانه عمومی اولویت دارد."""
    if db is None:
        return None
    if is_test:
        test_media = _post_delivery_media_for_prefix(db, "test_post_delivery")
        if test_media:
            return test_media
        if (db.get_setting("test_post_delivery_text", "") or "").strip():
            return None
    return _post_delivery_media_for_prefix(db, "post_delivery_custom")


def get_post_delivery_text(db, is_test: bool = False) -> str:
    """متن دلخواه ادمین؛ رسانه‌ی تنظیم‌شده متن را از پیام اصلی کپی می‌کند."""
    if db is None:
        return ""
    if is_test:
        if _post_delivery_media_for_prefix(db, "test_post_delivery"):
            return ""
        test_text = (db.get_setting("test_post_delivery_text", "") or "").strip()
        if test_text:
            return test_text
    if _post_delivery_media_for_prefix(db, "post_delivery_custom"):
        return ""
    return (db.get_setting("post_delivery_custom_text", "") or "").strip()


# -----------------------------------------------------------------------
# قالب جدید پیام تحویل سفارش (یک پیام واحد: عکس QR + کپشن)
#
#   سفارش جدید شما 😍
#   ┃ اطلاعات سرویس: پروتکل / نام سرویس / حجم / مدت‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
#   ┃ لینک های اتصال: config / subscription
#   با لمس کردن هر یک از لینک ها، خودکار کپی میشود
#
# هر لینک داخل <code> است تا با یک لمس کپی شود. سقف کپشن تلگرام ۱۰۲۴ کاراکتر
# است؛ اگر لینک‌ها (مثلاً چند کانفیگ داخل یک اشتراک) جا نشدند، عکس QR فقط با
# بلوک «اطلاعات سرویس» ارسال می‌شود و بلوک «لینک های اتصال» بلافاصله به‌صورت
# پیام بعدی (با همان ظاهر) می‌آید. پارس‌مود همه‌جا HTML است.
# -----------------------------------------------------------------------
CAPTION_LIMIT = 1024
CHUNK_LIMIT = 3800


def _h(value) -> str:
    return html_lib.escape(str(value), quote=False)


def _visible_len(markup: str) -> int:
    """طول متنِ دیده‌شده (بعد از حذف تگ‌ها و decode شدن &amp; و...) - همان چیزی که تلگرام برای سقف کپشن می‌شمارد."""
    return len(html_lib.unescape(re.sub(r"<[^>]+>", "", markup)))


def strip_html(markup: str) -> str:
    return html_lib.unescape(re.sub(r"<[^>]+>", "", markup))


def _format_volume(total_bytes):
    if not total_bytes or total_bytes <= 0:
        return "نامحدود"
    gb = total_bytes / (1024 ** 3)
    if gb >= 1:
        return f"{round(gb, 2):g} گیگ"
    return f"{round(total_bytes / (1024 ** 2)):g} مگ"


def _format_duration(expire_ts):
    if not expire_ts:
        return "نامحدود"
    remaining = expire_ts - time.time()
    if remaining <= 0:
        return None
    return f"{max(1, math.ceil(remaining / 86400))} روز"


def _protocol_of(uri):
    if not uri or "://" not in uri:
        return None
    scheme = uri.split("://", 1)[0].lower()
    return {"hy2": "hysteria2"}.get(scheme, scheme)


def _remark_of(uri):
    if not uri or "#" not in uri:
        return None
    frag = urllib.parse.unquote(uri.rsplit("#", 1)[1]).strip()
    return frag or None


async def collect_service_info(link: str, product_name: str = "") -> dict:
    """مشخصات سرویس را مستقیماً از روی خودِ لینک اشتراک می‌خواند (مستقل از نوع پنل):
    پروتکل و نام از کانفیگ‌های داخل ساب، حجم و مدت از هدر subscription-userinfo.
    هر مقداری که پیدا نشود None می‌ماند و در پیام نمایش داده نمی‌شود (هیچ‌وقت عدد حدسی نشان نمی‌دهیم)."""
    is_sub = link.startswith(("http://", "https://"))
    configs, info = [], {}
    if is_sub:
        res = await asyncio.gather(
            fetch_individual_links(link), fetch_sub_info(link), return_exceptions=True,
        )
        configs = res[0] if isinstance(res[0], list) else []
        info = res[1] if isinstance(res[1], dict) and res[1].get("ok") else {}
    elif link.startswith(_CONFIG_SCHEMES):
        configs = [link]

    first = configs[0] if configs else None
    name = _remark_of(first) or (info.get("title") or "").strip() or (product_name or "").strip() or None
    return {
        "is_sub": is_sub,
        "sub_url": link if is_sub else None,
        "configs": configs,
        "protocol": _protocol_of(first),
        "name": name,
        "volume": _format_volume(info.get("total")) if info else None,
        "duration": _format_duration(info.get("expire")) if info else None,
        # مقادیر خام برای پارامترهای قالب تحویل (فقط وقتی هدر مصرف پنل موجود باشد)
        "total_bytes": int(info.get("total") or 0) if info else None,
        "used_bytes": (int(info.get("upload") or 0) + int(info.get("download") or 0)) if info else None,
        "expire_ts": info.get("expire") if info else None,
    }


def template_param_values(svc: dict, product_name: str, idx: int, total: int,
                          username: str = "", raw_link: str = "") -> dict:
    """پارامترهای قابل استفاده در «قالب پیام تحویل بر اساس نوع پنل»؛ مقدار ناموجود = رشته‌ی خالی.
    لیست باید با راهنمای پارامترها در پنل وب (DELIVERY_TEMPLATE_PARAMS در app.js) یکی بماند."""
    total_b = svc.get("total_bytes")
    used_b = svc.get("used_bytes")
    expire_ts = svc.get("expire_ts")
    if expire_ts:
        try:
            expire_date = to_jalali_str(datetime.fromtimestamp(int(expire_ts)))
            days_left = str(max(0, math.ceil((int(expire_ts) - time.time()) / 86400)))
        except Exception:
            expire_date, days_left = "", ""
    else:
        expire_date = "نامحدود" if svc.get("duration") else ""
        days_left = ""
    if used_b is not None:
        used = _format_used(used_b)
        remaining = _format_used(max(0, total_b - used_b)) if total_b and total_b > 0 else "نامحدود"
    else:
        used, remaining = "", ""
    return {
        "product_name": product_name or "", "protocol": svc.get("protocol") or "",
        "service_name": svc.get("name") or "", "volume": svc.get("volume") or "",
        "usage_limit": svc.get("volume") or "",
        "used": used, "remaining": remaining,
        "duration": svc.get("duration") or "", "expire_date": expire_date, "days_left": days_left,
        "index": idx, "total": total,
        "username": username or "",
        "subscription_url": svc.get("sub_url") or "", "subscription_link": svc.get("sub_url") or "",
        "raw_link": raw_link or "",
        "config_links": "\n".join(svc.get("configs") or []),
    }


# ---------------------------------------------------------------------------
# متن پیش‌فرض «قالب پیام تحویل بر اساس نوع پنل»
# وقتی ادمین قالبی ذخیره نکرده باشد ربات همان پیام غنی پیش‌فرض (با QR و تقسیم خودکار لینک‌های بلند)
# را می‌فرستد؛ متن‌های زیر معادل همان پیام‌اند و در پنل وب از ابتدا داخل فیلد پر می‌شوند تا
# ادمین نمونه‌ی استفاده از پارامترهای هر پنل را ببیند و مستقیم ویرایش کند. اگر متن ذخیره‌شده دقیقاً
# با پیش‌فرض یکی باشد به‌صورت «خالی» ذخیره می‌شود (یعنی همچنان پیام پیش‌فرض فعال است).
# ---------------------------------------------------------------------------
_TPL_INFO_BASE = ("<blockquote><b>اطلاعات سرویس</b>\n"
                  "📡 پروتکل: {protocol}\n🔮 نام سرویس: {service_name}\n"
                  "🔋 حجم سرویس: {volume}\n⏰ مدت سرویس: {duration}</blockquote>")
_FILE_NOTICE = "📎 فایل‌های اتصال این سرویس در پیام بعدی ارسال می‌شود."
_TPL_FOOT = "با لمس کردن هر یک از لینک ها، خودکار کپی میشود"

DELIVERY_TEMPLATE_PANEL_KEYS = (
    "default", "pasarguard", "3xui", "marzban", "marzneshin", "hiddify", "alireza", "rebecca",
    "sui", "wgdashboard", "mikrotik", "ibsng", "wui", "stealth", "doctordns",
)
_TPL_SUB_PANELS = ("pasarguard", "3xui", "marzban", "marzneshin", "hiddify", "alireza", "rebecca", "sui", "stealth")
_TPL_FILE_PANELS = ("wgdashboard", "wui", "doctordns")


def default_delivery_template(key: str) -> str:
    """نمونه/پیش‌فرض قالب تحویل برای یک نوع پنل (key همان پسوند delivery_message_template_*)."""
    key = str(key or "default")
    if key in _TPL_SUB_PANELS:
        # پنل‌های لینک اشتراک: نام کاربری و تاریخ انقضا هم کنار اطلاعات سرویس می‌آید
        return ("سفارش جدید شما 😍\n\n"
                "<blockquote><b>اطلاعات سرویس</b>\n"
                "👤 نام کاربری: {username}\n📡 پروتکل: {protocol}\n🔮 نام سرویس: {service_name}\n"
                "🔋 حجم سرویس: {volume}\n⏰ مدت سرویس: {duration}\n📅 تاریخ انقضا: {expire_date}</blockquote>\n\n"
                "<blockquote><b>لینک های اتصال</b>\n\n"
                "🌐 subscription : <code>{subscription_link}</code>\n\n"
                "💝 config : <code>{config_links}</code></blockquote>\n\n" + _TPL_FOOT)
    if key in _TPL_FILE_PANELS:
        # W-UI only announces a ZIP when it actually has one to send.
        return ("سفارش جدید شما 😍\n\n"
                "<blockquote><b>اطلاعات سرویس</b>\n"
                "👤 نام کاربری: {username}\n🔮 نام سرویس: {service_name}\n"
                "🔋 حجم سرویس: {volume}\n📅 تاریخ انقضا: {expire_date}</blockquote>\n\n"
                "<blockquote><b>لینک های اتصال</b>\n\n"
                "🌐 subscription : <code>{subscription_link}</code></blockquote>\n\n"
                + ("" if key == "wui" else _FILE_NOTICE)).rstrip()
    if key in ("mikrotik", "ibsng"):
        # پنل‌های حساب‌محور: اتصال با نام کاربری؛ لینک اشتراک ندارند
        return ("سفارش جدید شما 😍\n\n"
                "<blockquote><b>اطلاعات سرویس</b>\n"
                "👤 نام کاربری: {username}\n🔮 نام سرویس: {service_name}\n"
                "🔋 حجم سرویس: {volume}\n⏰ مدت سرویس: {duration}\n📅 تاریخ انقضا: {expire_date}</blockquote>\n\n"
                "<blockquote><b>اطلاعات اتصال</b>\n\n<code>{config_links}</code></blockquote>")
    # default: معادل پیام پیش‌فرض ربات
    return ("سفارش جدید شما 😍\n\n" + _TPL_INFO_BASE + "\n\n"
            "<blockquote><b>لینک های اتصال</b>\n\n"
            "🌐 subscription : <code>{subscription_link}</code>\n\n"
            "💝 config : <code>{config_links}</code></blockquote>\n\n" + _TPL_FOOT)


_TAG_RE = re.compile(r"<(/?)([a-zA-Z][\w-]*)([^>]*)>")


def _balance_tags(pieces: list) -> list:
    """Close tags left open at the end of each piece and reopen them in the next one."""
    out, stack = [], []
    for piece in pieces:
        text = "".join(tag for _, tag in stack) + piece
        for closing, name, attrs in _TAG_RE.findall(piece):
            name = name.lower()
            if not closing:
                stack.append((name, f"<{name}{attrs}>"))
            elif stack and stack[-1][0] == name:
                stack.pop()
        out.append(text + "".join(f"</{name}>" for name, _ in reversed(stack)))
    return out


def split_custom_delivery_text(text: str):
    """متن قالب سفارشی را به (کپشن ≤۱۰۲۴ نویسه، [پیام‌های بعدی]) تقسیم می‌کند تا ارسال عکس QR خطا ندهد."""
    text = str(text or "").strip()
    if _visible_len(text) <= CAPTION_LIMIT:
        return text, []
    units = []
    for paragraph in (p for p in re.split(r"\n\n+", text) if p.strip()):
        if _visible_len(paragraph) <= CAPTION_LIMIT:
            units.append(("\n\n", paragraph))
            continue
        separator = "\n\n"
        for line in paragraph.split("\n"):
            while len(line) > CHUNK_LIMIT:
                units.append((separator, line[:CHUNK_LIMIT]))
                line, separator = line[CHUNK_LIMIT:], ""
            units.append((separator, line))
            separator = "\n"
    pieces, current = [], ""
    for separator, unit in units:
        limit = CHUNK_LIMIT if pieces else CAPTION_LIMIT
        candidate = current + separator + unit if current else unit
        if current and _visible_len(candidate) > limit:
            pieces.append(current)
            current = unit
        else:
            current = candidate
    pieces.append(current)
    if _visible_len(pieces[0]) > CAPTION_LIMIT:
        pieces[0:1] = [pieces[0][:CAPTION_LIMIT], pieces[0][CAPTION_LIMIT:]]
    pieces = _balance_tags(pieces)
    return pieces[0], pieces[1:]


def _format_used(n):
    n = int(n or 0)
    if n >= 1024 ** 3:
        return f"{round(n / 1024 ** 3, 2):g} گیگ"
    return f"{round(n / 1024 ** 2):g} مگ"


def build_delivery_message(svc: dict, idx: int, total: int, sub_link_on: bool,
                           individual_on: bool, alternates=None, L=None, header_text=None):
    """خروجی: (caption_html, [extra_html_messages]). L تابع ترجمه‌ی برچسب‌های ثابت است."""
    L = L or (lambda t: t)
    alternates = alternates or []

    header = _h(header_text) if header_text else f"{L('سفارش جدید شما')} 😍"
    if total > 1:
        header += f" ({idx}/{total})"

    rows = [
        ("📡", "پروتکل", svc.get("protocol")),
        ("🔮", "نام سرویس", svc.get("name")),
        ("🔋", "حجم سرویس", L(svc["volume"]) if svc.get("volume") else None),
        ("⏰", "مدت سرویس", L(svc["duration"]) if svc.get("duration") else None),
    ]
    if svc.get("show_used"):
        rows.append(("📉", "حجم مصرف‌شده", _format_used(svc.get("used_bytes")) if svc.get("used_bytes") else "0"))
        if svc.get("expire_ts"):
            rows.append(("📅", "تاریخ انقضا", to_jalali_str(datetime.fromtimestamp(int(svc["expire_ts"])))))
    info_lines = [f"{emoji} {L(label)}: {_h(value)}" for emoji, label, value in rows if value]
    info_block = f"<blockquote><b>{L('اطلاعات سرویس')}</b>\n" + "\n".join(info_lines) + "</blockquote>"

    link_lines = []
    if svc["is_sub"]:
        if individual_on:
            link_lines += [f"💝 config : <code>{_h(c)}</code>" for c in svc["configs"]]
        if sub_link_on:
            link_lines.append(f"🌐 subscription : <code>{_h(svc['sub_url'])}</code>")
            link_lines += [f"🔁 subscription : <code>{_h(u)}</code>" for u in alternates]
    elif sub_link_on or individual_on:
        for c in svc["configs"]:
            link_lines.append(f"💝 config : <code>{_h(c)}</code>")

    title = f"<b>{L('لینک های اتصال')}</b>"
    hint = L("با لمس کردن هر یک از لینک ها، خودکار کپی میشود")

    if not link_lines:
        return f"{header}\n\n{info_block}", []

    full = f"{header}\n\n{info_block}\n\n<blockquote>{title}\n\n" + "\n\n".join(link_lines) + f"</blockquote>\n\n{hint}"
    if _visible_len(full) <= CAPTION_LIMIT:
        return full, []

    # جا نشد: کپشنِ عکس فقط اطلاعات سرویس، و لینک‌ها در پیام(های) بعدی
    chunks, cur, cur_len = [], [], 0
    for line in link_lines:
        ln = _visible_len(line) + 2
        if cur and cur_len + ln > CHUNK_LIMIT:
            chunks.append(cur)
            cur, cur_len = [], 0
        cur.append(line)
        cur_len += ln
    if cur:
        chunks.append(cur)
    extras = [f"<blockquote>{title}\n\n" + "\n\n".join(c) + "</blockquote>" for c in chunks]
    extras[-1] += f"\n\n{hint}"
    return f"{header}\n\n{info_block}", extras


async def prepare_delivery(link: str, product_name: str, idx: int, total: int,
                           db=None, user_tg_id: int = None, header_text=None, panel_type: str = "",
                           rich_out: dict = None):
    """مرحله‌ی مشترک بین بات (aiogram) و پنل وب: جمع‌آوری مشخصات و ساخت کپشن/پیام‌های اضافه."""
    sub_link_on, individual_on = _delivery_flags(db)
    if db is not None and user_tg_id is not None:
        L = lambda t: localized(t, db, user_tg_id)
    else:
        L = lambda t: t
    svc = await collect_service_info(link, product_name)
    if db is not None and svc["is_sub"]:
        info = await panel_sub_info(db, link)
        if info:
            total_bytes, used_bytes = int(info.get("total") or 0), int(info.get("upload") or 0) + int(info.get("download") or 0)
            svc.update({"volume": _format_volume(total_bytes), "duration": _format_duration(info.get("expire")),
                        "total_bytes": total_bytes, "used_bytes": used_bytes, "expire_ts": info.get("expire"),
                        "show_used": True})
    alternates = []
    if db is not None and svc["is_sub"]:
        # ساب اختصاصی: به‌جای آدرس پنل، لینک روی دامنه‌ی خودِ فروشگاه نمایش داده می‌شود
        dedicated = await asyncio.to_thread(dedicated_sub.dedicated_link_for_upstream, db, link)
        if dedicated != link:
            svc["sub_url"] = dedicated
    if db is not None and sub_link_on and svc["is_sub"] and svc["sub_url"] == link:
        try:
            alternates = await asyncio.to_thread(db.get_alternate_sub_urls, link)
        except Exception:
            alternates = []
    # Per-provider custom delivery text. Empty template keeps the full legacy rich message.
    if db is not None:
        panel_type = await asyncio.to_thread(_panel_type_for_link, db, link) or panel_type
        provider_key = re.sub(r"[^a-z0-9_]+", "_", str(panel_type or svc.get("protocol") or "default").lower()).strip("_") or "default"
        template = await asyncio.to_thread(_delivery_template, db, provider_key)
        if template:
            username, raw_link = "", ""
            if svc.get("is_sub"):
                try:
                    raw_link = await asyncio.to_thread(dedicated_sub.upstream_for_link, db, link)
                    cc = (await asyncio.to_thread(db.ds_find_config_by_sub_url, raw_link)
                          or await asyncio.to_thread(db.ds_user_link_by_upstream, raw_link))
                    if cc is not None:
                        username = str(cc["username"] or "")
                except Exception:
                    logger.debug("خواندن نام کاربری سرویس برای قالب تحویل ناموفق بود.", exc_info=True)
            safe_values = template_param_values(svc, product_name, idx, total, username, raw_link)
            custom = _format_template(template, {k: html_lib.escape(str(v)) for k, v in safe_values.items()})
            if custom:
                return split_custom_delivery_text(custom)
    if db is not None:
        try:
            style = await asyncio.to_thread(db.get_setting, delivery_styles.STYLE_SETTING_KEY, delivery_styles.STYLE_DEFAULT)
            if delivery_styles.normalize_style(style) != delivery_styles.STYLE_DEFAULT:
                username, user_limit = await asyncio.to_thread(_service_identity, db, link, svc)
                if delivery_styles.normalize_style(style) == "rich":
                    if rich_out is not None:
                        rich_out["html"] = delivery_styles.render_rich(
                            svc, idx, total, sub_link_on, individual_on, alternates, L, header_text,
                            product_name=product_name, username=username, user_limit=user_limit)
                        rich_out["sub_url"] = svc.get("sub_url") if svc.get("is_sub") else ""
                rendered = delivery_styles.render_style(
                    style, svc, idx, total, sub_link_on, individual_on, alternates, L, header_text,
                    product_name=product_name, username=username, user_limit=user_limit)
                if rendered:
                    return rendered
        except Exception:
            logger.warning("ساخت پیام تحویل با سبک انتخابی ناموفق بود؛ سبک کلاسیک استفاده شد.", exc_info=True)
    return build_delivery_message(svc, idx, total, sub_link_on, individual_on, alternates, L, header_text)


def sample_delivery_text(style: str) -> str:
    """پیش‌نمایش پیام تحویل با داده‌ی نمونه برای سبک انتخابی (برای منوی ادمین)."""
    svc = {
        "is_sub": True, "sub_url": "https://sub.example.com/sub/AbCdEf123456", "configs": [],
        "protocol": "vless", "name": "Sample_25347", "volume": "10 گیگ", "duration": "30 روز",
        "total_bytes": 10 * 1024 ** 3, "used_bytes": int(0.81 * 1024 ** 3),
        "expire_ts": int(time.time()) + 30 * 86400,
    }
    rendered = delivery_styles.render_style(
        style, svc, 1, 1, True, False, [], None, None,
        product_name="10 گیگ | 30 روز", username="user_25347", user_limit=0)
    if rendered is None:
        rendered = build_delivery_message(svc, 1, 1, True, False)
    return "\n\n".join([rendered[0], *rendered[1]])


def _service_identity(db, link: str, svc: dict) -> tuple:
    """(نام کاربری، سقف اتصال هم‌زمان) سرویس از روی لینک ساب؛ مقدار ناموجود = ("", None)."""
    if not svc.get("is_sub"):
        return "", None
    try:
        upstream = dedicated_sub.upstream_for_link(db, link)
        cc = db.ds_find_config_by_sub_url(upstream) or db.ds_user_link_by_upstream(upstream)
    except Exception:
        return "", None
    if cc is None:
        return "", None
    keys = cc.keys()
    limit = int(cc["user_limit"] or 0) if "user_limit" in keys else None
    return str(cc["username"] or ""), limit


DELIVERY_HOME_CALLBACK = "deliv_home"
DELIVERY_HOME_LABEL = "🏠 بازگشت به صفحه اصلی"


def delivery_home_markup(db=None, user_tg_id: int = None, extra_rows=None) -> InlineKeyboardMarkup:
    """کیبورد صفحه‌ی تحویل اشتراک: دکمه‌ی «بازگشت به صفحه اصلی» (+ ردیف‌های اضافه‌ی احتمالی بالای آن)."""
    label = localized(DELIVERY_HOME_LABEL, db, user_tg_id) if db is not None and user_tg_id is not None else DELIVERY_HOME_LABEL
    rows = [list(r) for r in (extra_rows or [])]
    rows.append([InlineKeyboardButton(text=label, callback_data=DELIVERY_HOME_CALLBACK)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def delivery_home_markup_dict(db=None, user_tg_id: int = None) -> dict:
    """همان دکمه به‌صورت دیکشنری خام Bot API (برای پنل وب که نمونه‌ی aiogram ندارد)."""
    label = localized(DELIVERY_HOME_LABEL, db, user_tg_id) if db is not None and user_tg_id is not None else DELIVERY_HOME_LABEL
    return {"inline_keyboard": [[{"text": label, "callback_data": DELIVERY_HOME_CALLBACK}]]}


async def _send_html(bot: Bot, chat_id: int, text: str, reply_markup=None) -> None:
    try:
        await bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=reply_markup)
    except Exception:
        try:
            await bot.send_message(chat_id, strip_html(text), reply_markup=reply_markup)
        except Exception:
            pass


async def _subscription_report_details(db, link_list, svc) -> tuple:
    """متن «مشخصات اشتراک» گزارش تاپیک: لینک اصلی پنل + لینک ساب اختصاصی + لینک همه‌ی پنل‌های
    یک محصول چندپنلی (هر سرویس جدا). خروجی: (متن, نام پنل‌های اضافه)."""
    lines, panel_names = [], []
    seen = set()

    def add(label, url):
        if url and url not in seen:
            seen.add(url)
            lines.append(f"{label}: {url}")

    for n, upstream in enumerate(link_list, start=1):
        prefix = f"[{n}] " if len(link_list) > 1 else ""
        upstream = await asyncio.to_thread(dedicated_sub.upstream_for_link, db, upstream)
        add(prefix + "🔗 لینک اصلی (پنل)", upstream)
        try:
            dedicated = await asyncio.to_thread(dedicated_sub.dedicated_link_for_upstream, db, upstream)
            if dedicated != upstream:
                add(prefix + "🌐 لینک اختصاصی", dedicated)
        except Exception:
            pass
        try:
            cc = await asyncio.to_thread(db.ds_find_config_by_sub_url, upstream)
            panel_links = await asyncio.to_thread(db.panel_links_for_config, cc["id"]) if cc is not None else []
            for pl in panel_links:
                try:
                    name = ""
                    srv = await asyncio.to_thread(db.get_panel_server, int(pl["panel_server_id"]))
                    if srv:
                        name = srv["name"] or ""
                    if name and name not in panel_names:
                        panel_names.append(name)
                    add(prefix + f"🔗 پنل {name or pl['panel_server_id']}", pl["subscription_url"])
                except Exception:
                    continue
        except Exception:
            logger.debug("خواندن پنل‌های اضافه‌ی سرویس برای گزارش ناموفق بود.", exc_info=True)
    if not lines:
        fallback = svc.get("sub_url") or ", ".join(svc.get("configs") or [])
        return fallback, panel_names
    return "\n".join(lines), panel_names


async def notify_delivered_subscription(bot_token: str, db, user_tg_id: int, product_name: str,
                                         links, final_price=None, order_id=None) -> None:
    """ثبت تحویل در تاپیک اختصاصی؛ از مسیر بات و پنل وب مشترک استفاده می‌شود."""
    if db is None:
        return
    try:
        import report_router
        from report_router import build_delivered_subscription_event
        link_list = [l for l in (links if isinstance(links, (list, tuple)) else [links]) if l]
        link = link_list[0] if link_list else ""
        svc = await collect_service_info(link, product_name) if link else {}
        user = await asyncio.to_thread(db.get_user, int(user_tg_id))
        order = await asyncio.to_thread(db.get_order, int(order_id)) if order_id else None
        product = await asyncio.to_thread(db.get_product, int(order["product_id"])) if order else None
        server_id = product["provision_server_id"] if product and "provision_server_id" in product.keys() else None
        server = await asyncio.to_thread(db.get_panel_server, int(server_id)) if server_id else None
        panel_type = server["panel_type"] if server else ""
        panel_name = server["name"] if server else panel_type
        details, extra_panel_names = await _subscription_report_details(db, link_list, svc)
        if extra_panel_names:
            panel_name = " + ".join([n for n in [panel_name] + extra_panel_names if n])
        event = build_delivered_subscription_event(
            user_id=user_tg_id, username=(user["username"] if user else "") or "",
            account_name=(user["first_name"] if user else "") or "", product_name=product_name,
            panel_name=panel_name or svc.get("protocol") or "نامشخص",
            volume=svc.get("volume") or "", duration=svc.get("duration") or "",
            order_id=order_id, amount=final_price,
            subscription_details=details,
        )
        await report_router.notify_raw(bot_token, db, "delivered_stock", event, parse_mode="HTML")
    except Exception:
        logger.exception("ثبت گزارش اشتراک تحویل‌شده ناموفق بود (user=%s, order=%s)", user_tg_id, order_id)


async def _send_vpn_files(bot: Bot, user_tg_id: int, link: str, db, order_id=None, *, service=None) -> None:
    """فایل‌های WireGuard/OpenVPN (نودها و پنل‌هایی مثل W-UI) را به‌صورت document می‌فرستد.
    silent-fail: مشکل در این مرحله نباید تحویل اصلی سفارش را خراب کند."""
    try:
        files = await delivery_extras.collect_vpn_files(db, link, order_id, service=service)
        if not files:
            return
        await bot.send_message(user_tg_id, localized("📎 فایل‌های اتصال این سرویس (WireGuard / OpenVPN):", db, user_tg_id))

        async def send_one(f, *, retry_if=None):
            try:
                for attempt in range(1, 4):
                    if attempt > 1 and retry_if is not None and not await retry_if():
                        return
                    try:
                        await bot.send_document(
                            user_tg_id, BufferedInputFile(f["content"], filename=f["filename"]),
                            caption=f["label"][:200],
                        )
                        break
                    except Exception as exc:
                        if attempt == 3:
                            raise
                        await asyncio.sleep(min(float(getattr(exc, "retry_after", attempt)), 30))
            except Exception:
                logger.warning("ارسال فایل %s به کاربر %s ناموفق بود.", f["filename"], user_tg_id, exc_info=True)

        await delivery_extras.send_vpn_documents(db, files, send_one)
    except Exception:
        logger.warning("ارسال فایل‌های VPN ناموفق بود.", exc_info=True)


async def _send_product_extras(bot: Bot, user_tg_id: int, db, order_id, product_name: str) -> None:
    """متن و استیکر اختصاصی محصول (اگر ادمین تعریف کرده باشد)."""
    text, sticker = await asyncio.to_thread(delivery_extras.get_product_delivery_extras, db, order_id)
    if not text and not sticker:
        return
    if text:
        text = delivery_extras.render_product_text(text, product_name, order_id)

    async def _send() -> None:
        if text:
            try:
                await bot.send_message(user_tg_id, text)
            except Exception:
                logger.warning("ارسال متن اختصاصی محصول ناموفق بود.", exc_info=True)
        if sticker:
            try:
                await bot.send_sticker(user_tg_id, sticker)
            except Exception:
                logger.warning("ارسال استیکر اختصاصی محصول ناموفق بود.", exc_info=True)

    delay = await asyncio.to_thread(delivery_extras.get_product_delivery_delay, db, order_id)
    if delay > 0:
        delivery_extras.run_after(delay, _send)  # تحویل کانفیگ معطل نمی‌ماند؛ متن بعد از تأخیر می‌رسد
    else:
        await _send()


def panel_account_messages(db, order_id, product_name):
    """پیام‌های HTML تحویل «فروش پنل» برای یک سفارش؛ None اگر محصول از نوع پنل نیست."""
    try:
        order_row = db.get_order(int(order_id))
        if not order_row or not db.is_panel_account_product(int(order_row["product_id"])):
            return None
        rows = db.get_order_configs(int(order_id))
    except Exception:
        logger.debug("تشخیص محصول پنل برای تحویل ناموفق بود.", exc_info=True)
        return None
    import html as _html
    total = len(rows)
    messages = []
    for idx, row in enumerate(rows, start=1):
        title = f"🔑 {_html.escape(str(product_name or ''))}" + (f" ({idx}/{total})" if total > 1 else "")
        lines = [
            f"<b>{title}</b>",
            "",
            f"🌐 آدرس پنل:\n<code>{_html.escape(row['panel_url'] or '')}</code>",
            f"👤 یوزرنیم:\n<code>{_html.escape(row['panel_user'] or '')}</code>",
            f"🔒 پسورد:\n<code>{_html.escape(row['panel_pass'] or '')}</code>",
        ]
        info = (row["panel_info"] or "").strip()
        if info:
            lines += ["", f"📝 اطلاعات تکمیلی:\n<blockquote>{_html.escape(info)}</blockquote>"]
        messages.append("\n".join(lines))
    return messages


async def _deliver_panel_accounts(bot, user_tg_id, product_name, order_id, final_price, db) -> bool:
    messages = await asyncio.to_thread(panel_account_messages, db, order_id, product_name)
    if messages is None:
        return False
    for text in messages:
        await _send_html(bot, user_tg_id, localized(text, db, user_tg_id))
    if final_price is not None:
        await bot.send_message(user_tg_id, localized(build_summary_text(final_price, len(messages)), db, user_tg_id))
    return True


async def deliver_config_to_user(
    bot: Bot,
    user_tg_id: int,
    product_name: str,
    links,
    final_price: int = None,
    order_id: int = None,
    db=None,
    header_text=None,
    is_test: bool = False,
) -> None:
    """
    ارسال کانفیگ(های) خریداری‌شده به کاربر در قالب یک پیام: عکس QR + کپشن
    («سفارش جدید شما» / «اطلاعات سرویس» / «لینک های اتصال»)؛ جزئیات در بالای همین بخش.
    links می‌تواند یک لینک تکی (str) یا لیستی از لینک‌ها باشد (خرید با تعداد بیشتر از ۱)؛
    در حالت لیست، برای هر کانفیگ یک پیام جدا (با شماره‌ی خودش) ارسال می‌شود.

    تنظیمات deliver_sub_link_enabled / deliver_individual_configs_enabled همچنان کنترل
    می‌کنند که خطوط «subscription» و «config» در بلوک لینک‌ها بیایند یا نه.

    (نسخه‌ی aiogram - برای فراخوانی از داخل خودِ بات. برای پنل وب مستقل از
    admin_panel.config_delivery_web.deliver_config_to_user_web استفاده کن.)
    """
    if db is not None and order_id is not None:
        from gift_card_handlers import deliver_gift_order
        if await deliver_gift_order(bot, db, order_id):
            return
    if db is not None and order_id is not None and not is_test:
        if await _deliver_panel_accounts(bot, user_tg_id, product_name, order_id, final_price, db):
            return
    if isinstance(links, str):
        links = [links]
    total = len(links)
    delivery_panel_type = ""
    delivery_panel_name = ""
    if db is not None and order_id:
        try:
            order_row = await asyncio.to_thread(db.get_order, int(order_id))
            product_row = await asyncio.to_thread(db.get_product, int(order_row["product_id"])) if order_row else None
            server_id = product_row["provision_server_id"] if product_row and "provision_server_id" in product_row.keys() else None
            server_row = await asyncio.to_thread(db.get_panel_server, int(server_id)) if server_id else None
            if server_row:
                delivery_panel_type = server_row["panel_type"] or ""
                delivery_panel_name = server_row["name"] or delivery_panel_type
        except Exception:
            logger.debug("تشخیص نوع پنل برای قالب تحویل ناموفق بود.", exc_info=True)

    if db is not None and order_id and not is_test:
        await _send_product_extras(bot, user_tg_id, db, order_id, product_name)

    groups = await asyncio.to_thread(service_link_groups, db, links)
    total = len(groups)
    for idx, group in enumerate(groups, start=1):
        link = group[0]
        if len(group) > 1:
            caption, extras = await prepare_group_delivery(group, product_name, idx, total, db,
                                                           user_tg_id, delivery_panel_type)
            parts = [caption, *extras]
            for part_no, part in enumerate(parts, start=1):
                await _send_html(bot, user_tg_id, part,
                                 reply_markup=delivery_home_markup(db, user_tg_id) if part_no == len(parts) else None)
            async for qr_data, qr_caption in user_qr_photos(group, db, user_tg_id):
                try:
                    await bot.send_photo(user_tg_id, BufferedInputFile(qr_data, filename="config_qr.png"),
                                         caption=qr_caption)
                except Exception:
                    logger.warning("ارسال QR کاربر ناموفق بود.", exc_info=True)
            continue
        rich_out = {} if (db is not None and rich_message.rich_allowed(db, user_tg_id)) else None
        caption, extras = await prepare_delivery(link, product_name, idx, total, db=db, user_tg_id=user_tg_id, header_text=header_text, panel_type=delivery_panel_type, rich_out=rich_out)

        if rich_out and rich_out.get("html"):
            qr_only = await qr_bytes_with_fallback(link, db)
            if qr_only:
                try:
                    await bot.send_photo(user_tg_id, BufferedInputFile(qr_only, filename="config_qr.png"))
                except Exception:
                    logger.warning("ارسال QR پیش از پیام ریچ ناموفق بود.", exc_info=True)
            copy_rows = []
            sub_url = rich_out.get("sub_url") or ""
            if sub_url and len(sub_url) <= 256:
                copy_rows = [[InlineKeyboardButton(
                    text=localized("📋 کپی لینک اشتراک", db, user_tg_id), copy_text=CopyTextButton(text=sub_url))]]
            fallback = caption + "".join("\n\n" + e for e in extras)
            if len(fallback) > 4000:
                fallback = caption
            else:
                extras = []
            # دکمه‌ی «بازگشت به صفحه اصلی» روی آخرین پیامِ همین کانفیگ می‌نشیند (پیام ریچ، یا آخرین پیام لینک‌ها)
            home_on_rich = not extras
            try:
                await rich_message.send_rich(
                    bot, db, user_tg_id, html=rich_out["html"], fallback_html=fallback,
                    reply_markup=delivery_home_markup(db, user_tg_id, copy_rows) if home_on_rich
                    else (InlineKeyboardMarkup(inline_keyboard=copy_rows) if copy_rows else None),
                    plain_button=True)
            except Exception:
                logger.warning("ارسال پیام تحویل ریچ و نسخه‌ی کلاسیک آن ناموفق بود.", exc_info=True)
            for e_i, extra in enumerate(extras):
                await _send_html(bot, user_tg_id, extra,
                                 reply_markup=delivery_home_markup(db, user_tg_id) if e_i == len(extras) - 1 else None)
            continue

        # QR هیچ‌وقت به‌خاطر کپشن قالب (HTML نامعتبر/بلند) از دست نمی‌رود: اگر تلگرام کپشن را نپذیرد،
        # عکس بدون کپشن فرستاده می‌شود و متن قالب جداگانه (با fallback متن ساده) می‌آید.
        home_markup = delivery_home_markup(db, user_tg_id)
        qr_bytes = await qr_bytes_with_fallback(link, db)
        caption_sent = False
        if qr_bytes:
            try:
                await bot.send_photo(user_tg_id, BufferedInputFile(qr_bytes, filename="config_qr.png"),
                                     caption=caption, parse_mode="HTML",
                                     reply_markup=home_markup if not extras else None)
                caption_sent = True
            except Exception:
                logger.warning("ارسال QR همراه کپشن ناموفق بود؛ بدون کپشن دوباره ارسال می‌شود.", exc_info=True)
                try:
                    await bot.send_photo(user_tg_id, BufferedInputFile(qr_bytes, filename="config_qr.png"))
                except Exception:
                    logger.warning("ارسال QR ناموفق بود.", exc_info=True)
        if not caption_sent:
            await _send_html(bot, user_tg_id, caption, reply_markup=home_markup if not extras else None)

        for e_i, extra in enumerate(extras):
            await _send_html(bot, user_tg_id, extra, reply_markup=home_markup if e_i == len(extras) - 1 else None)

    targets = await asyncio.to_thread(delivery_extras.delivery_file_targets, db, order_id, links, user_tg_id)
    for file_link, service in targets:
        await _send_vpn_files(bot, user_tg_id, file_link, db, order_id, service=service)

    if db is not None and not is_test:
        await notify_delivered_subscription(bot.token, db, user_tg_id, product_name, links, final_price, order_id)


    if final_price is not None:
        await bot.send_message(user_tg_id, localized(build_summary_text(final_price, total), db, user_tg_id))

    post_media = get_post_delivery_media(db, is_test=is_test)
    if post_media:
        try:
            from telegram_media import copy_messages as _copy_media_messages
            await _copy_media_messages(bot, user_tg_id, post_media[0], post_media[1])
        except Exception:
            logger.warning("کپی پیام چندرسانه‌ای بعد از تحویل ناموفق بود.", exc_info=True)
            post_text = get_post_delivery_text(db, is_test=is_test)
            if post_text:
                try: await bot.send_message(user_tg_id, post_text)
                except Exception: pass
    else:
        post_text = get_post_delivery_text(db, is_test=is_test)
        if post_text:
            try: await bot.send_message(user_tg_id, post_text)
            except Exception: pass

    if db is not None:
        try:
            import tutorial
            await tutorial.send_device_picker(bot, user_tg_id, db)
        except Exception:
            pass
#‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
# 		   		 		  	 	 		 		   		  	 	 		 			  		 				 			  	 
