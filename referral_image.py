"""تصویر پیام دعوت رفرال: ادمین یک تصویر تعیین می‌کند و ربات هنگام نمایش پیام دعوت،
همان تصویر را همراه لینک رفرال خودِ کاربر می‌فرستد تا کاربر هر دو را یک‌جا فوروارد/اشتراک کند.
فایل مشترک بین ربات و پنل وب است (مثل پس‌زمینه‌ی QR)."""
import os
from io import BytesIO

import config
from i18n import tr

REFERRAL_IMAGE_PATH = os.path.join(config.BASE_DIR, "referral_invite_image.jpg")
MAX_BYTES = 8 * 1024 * 1024
MAX_SIDE = 2560  # بزرگ‌تر از این برای ارسال تلگرام کوچک می‌شود
DEFAULT_CAPTION = "🤝 برای عضویت در فروشگاه از لینک زیر استفاده کنید:"


def has_image() -> bool:
    return os.path.isfile(REFERRAL_IMAGE_PATH)


def save_image_bytes(data: bytes) -> None:
    """تصویر را اعتبارسنجی و به‌صورت یک JPEG ثابت ذخیره می‌کند. خطا: ValueError با پیام فارسی."""
    from PIL import Image
    if not data:
        raise ValueError(tr("فایلی ارسال نشد."))
    if len(data) > MAX_BYTES:
        raise ValueError(tr("حجم تصویر نباید بیشتر از ۸ مگابایت باشد."))
    try:
        with Image.open(BytesIO(data)) as probe:
            probe.verify()
        with Image.open(BytesIO(data)) as img:
            img = img.convert("RGB")
            if max(img.size) > MAX_SIDE:
                img.thumbnail((MAX_SIDE, MAX_SIDE))
            tmp = REFERRAL_IMAGE_PATH + ".tmp"
            img.save(tmp, format="JPEG", quality=90)
    except Exception:
        raise ValueError(tr("فایل تصویر سالم نیست؛ یک JPG یا PNG بفرستید."))
    os.replace(tmp, REFERRAL_IMAGE_PATH)


def remove_image() -> bool:
    if has_image():
        os.remove(REFERRAL_IMAGE_PATH)
        return True
    return False


def read_image() -> bytes:
    with open(REFERRAL_IMAGE_PATH, "rb") as f:
        return f.read()


def build_caption(link: str) -> str:
    """کپشن قابل‌فوروارد: متن دعوت + لینک رفرال همان کاربر."""
    return f"{tr(DEFAULT_CAPTION)}\n{link}"


CAPTION_LIMIT = 1024


def fit_caption(lines: list, link: str) -> str:
    """همه‌ی اطلاعات رفرال در سقف کپشن تلگرام؛ در متن بلند، توضیح پاداش‌ها از آخر کم می‌شود."""
    def size(text):
        return len(text.encode("utf-16-le")) // 2

    parts = list(lines)
    start = next((i + 2 for i, line in enumerate(parts) if link in line), 0)
    while size("\n".join(parts)) > CAPTION_LIMIT - 100:
        rewards = [i for i in range(start, len(parts) - 3) if parts[i]]
        if not rewards:
            return build_caption(link)
        del parts[rewards[-1]]
    return "\n".join(parts)
