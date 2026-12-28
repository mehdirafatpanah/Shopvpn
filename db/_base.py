# -*- coding: utf-8 -*-
#‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
from .constants import *

class DatabaseBase:
    _SETTINGS_CACHE_TTL = 8
    _ADMIN_CACHE_TTL = 5

    def __init__(self, db_path: str):
        self.db_path = db_path
        self._conn = None
        self._settings_cache = None
        self._settings_cache_loaded_at = 0.0
        # is_admin()/get_admin_role() قبلاً به ازای *هر* پیام و *هر* کلیک هر
        # کاربر (چه ادمین چه غیرادمین) مستقیماً یک SELECT synchronous به
        # sqlite می‌زدند (در BlockedUserMiddleware، AdminPresenceMiddleware و
        # داخل خود هندلرها - گاهی چندبار برای یک کلیک). چون این کوئری‌ها روی
        # همان event loop تک‌رشته‌ای اجرا می‌شوند، هر برخورد با قفل نوشتن
        # (مثلاً هم‌زمان با Mini App) کل بات را فریز می‌کرد. جدول admins بسیار
        # کم‌تغییر است، پس مثل تنظیمات کش می‌شود؛ بعد از add/set_role/remove
        # فوراً invalidate می‌شود تا تغییرات همین پردازش بلافاصله اعمال شوند.
        self._admin_cache = None
        self._admin_cache_loaded_at = 0.0
        # مینی‌اپ (FastAPI) توابع sync را در threadpool اجرا می‌کند، یعنی
        # ممکن است چند ریکوئست هم‌زمان از تردهای مختلف به همین یک Database
        # (مثلاً main_db) دسترسی داشته باشند. بات‌های aiogram هم در یک
        # event loop تک‌رشته‌ای هستند، پس این لاک برای آن‌ها overhead
        # واقعی ندارد ولی برای مینی‌اپ لازم است.
        self._lock = threading.Lock()
        self._read_local = threading.local()
        self._read_gen = 0

    async def cache_autorefresh_loop(self, interval: float = 2.0):
        """فقط برای پردازش بات (aiogram) استفاده می‌شود، نه مینی‌اپ/پنل وب.

        is_admin()/get_setting() وقتی TTL کش تمام شده باشد، یک بار خودشان
        مستقیم (synchronous) کش را دوباره می‌خوانند - این خواندن چون روی
        همان event loop مشترک تمام بات‌ها اجرا می‌شود، اگر درست همان لحظه
        فایل دیتابیس توسط پردازش دیگری (مینی‌اپ/پنل وب) قفل باشد، کل بات را
        تا چند ثانیه (busy_timeout) برای همه‌ی کاربران فریز می‌کند - از دید
        ادمین دقیقاً شبیه «کرش‌کردن دکمه‌ها»ست، بدون این‌که هیچ Exception ای
        لاگ شود چون در نهایت با موفقیت (بعد از انتظار) تمام می‌شود.

        این تابع در پس‌زمینه، با فاصله‌ی کوتاه‌تر از TTL کش، خودش را با
        asyncio.to_thread (یعنی روی یک ترد جدا، نه event loop اصلی) تازه
        نگه می‌دارد؛ در نتیجه وقتی is_admin()/get_setting() صدا زده می‌شوند،
        کش تقریباً همیشه هنوز تازه است و آن‌ها هرگز مجبور به خواندن مستقیم و
        بلوکه‌کننده از sqlite روی event loop اصلی نمی‌شوند."""
        while True:
            try:
                await asyncio.to_thread(self._load_settings_cache)
            except Exception:  # intentional broad catch: top-level loop must not crash
                logger.exception("تازه‌سازی پس‌زمینه‌ی کش تنظیمات ناموفق بود (db_path=%s).", self.db_path)
            try:
                await asyncio.to_thread(self._load_admin_cache)
            except Exception:  # intentional broad catch: top-level loop must not crash
                logger.exception("تازه‌سازی پس‌زمینه‌ی کش ادمین‌ها ناموفق بود (db_path=%s).", self.db_path)
            await asyncio.sleep(interval)

    # -----------------------------------------------------------------------
    # اتصال
    # -----------------------------------------------------------------------
    # به‌جای باز و بسته‌کردن یک اتصال جدید sqlite در هر کوئری (که overhead
    # قابل توجهی داشت، مخصوصاً چون فیلترهای روتر aiogram به ازای هر پیام
    # ورودی صدا زده می‌شوند)، یک اتصال persistent نگه می‌داریم.
    # check_same_thread=False + لاک، چون همین نمونه ممکن است بین تردهای
    # threadpool مینی‌اپ مشترک باشد.


    def _connect(self):
        conn = sqlite3.connect(self.db_path, check_same_thread=False, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        # WAL باعث می‌شود خواندن‌ها همزمان با نوشتن قفل نشوند (بات + مینی‌اپ + پنل ادمین)
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        # بدون busy_timeout، وقتی بات و مینی‌اپ (دو پروسه‌ی جدا) هم‌زمان روی همین
        # فایل دیتابیس می‌نویسند، هر کوئری که با یک نوشتن هم‌زمان تداخل کند فوراً
        # با خطای «database is locked» شکست می‌خورد.
        #
        # نکته‌ی مهم: این PRAGMA باعث نمی‌شود انتظار async/غیربلوکه باشد؛
        # sqlite3.Connection.execute() یک تابع synchronous است و در طول این
        # انتظار، کل event loop تک‌رشته‌ای aiogram (که همه‌ی بات‌ها - اصلی و
        # نمایندگی‌ها - در bot_manager.py روی آن اجرا می‌شوند) بلوکه می‌ماند؛
        # یعنی هیچ کلیدی برای هیچ کاربری پردازش نمی‌شود تا این انتظار تمام شود.
        # قبلاً این مقدار ۳۰۰۰۰ (۳۰ ثانیه) بود که باعث می‌شد یک برخورد قفل ساده
        # (مثلاً هم‌زمانی با یک نوشتن از Mini App) کل بات را تا ۳۰ ثانیه برای
        # همه فریز کند - دقیقاً همان «همه‌چیز قفل می‌شود» که از دید کاربر شبیه
        # کرش‌کردن دکمه‌هاست. مقدار پایین‌تر این حداکثر زمان فریز را محدود
        # می‌کند؛ اگر قفل زودتر باز نشود، به‌جای فریز طولانی یک خطای
        # «database is locked» می‌دهد که توسط try/except هر هندلر یا هندلر
        # سراسری خطا (_global_error_handler) گرفته و به کاربر پیام کوتاه نشان
        # داده می‌شود - جایگزینی بسیار بهتر از فریز چندثانیه‌ای کل بات.
        conn.execute("PRAGMA busy_timeout = 4000")
        return conn


    @contextmanager
    def _get_conn(self):
        with self._lock:
            if self._conn is None:
                self._conn = self._connect()
            try:
                yield self._conn
                self._conn.commit()
            except Exception:  # intentional broad catch: any DB error must rollback + re-raise
                self._conn.rollback()
                raise


    @contextmanager
    def _get_read_conn(self):
        """Per-thread read-only connection so reads do not queue behind the shared writer lock (WAL allows concurrent readers)."""
        local = self._read_local
        conn = getattr(local, "conn", None)
        if conn is not None and getattr(local, "gen", -1) != self._read_gen:
            try:
                conn.close()
            except Exception:
                pass
            conn = None
        if conn is None:
            conn = sqlite3.connect(self.db_path, timeout=5)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout = 4000")
            conn.execute("PRAGMA query_only = ON")
            local.conn = conn
            local.gen = self._read_gen
        yield conn


    def close(self):
        """اتصال persistent فعلی را می‌بندد و کش تنظیمات را پاک می‌کند. فراخوانی
        بعدی هر متدی خودش دوباره یک اتصال تازه باز می‌کند. لازم قبل از
        جایگزین‌کردن فایل دیتابیس (بازیابی بکاپ)."""
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except (sqlite3.Error, OSError):  # close may fail if connection already broken
                    pass
                self._conn = None
            self._settings_cache = None
            self._admin_cache = None
            self._read_gen += 1


    def replace_file(self, uploaded_file_path: str) -> str:
        """فایل دیتابیس را با فایل بکاپ آپلودشده جایگزین می‌کند (برای «بازیابی از
        فایل بکاپ»). قبل از جایگزینی یک نسخه‌ی «قبل از بازیابی» گرفته می‌شود.

        نکته‌ی مهم (باگ قبلی): قبلاً این عملیات با یک `db.close()` جدا و بعد
        یک `shutil.copyfile` جدا انجام می‌شد، بدون این‌که لاک را بین این دو
        نگه دارد. در همین فاصله‌ی کوتاه، حلقه‌ی پس‌زمینه‌ی
        `cache_autorefresh_loop` (که هر ۲ ثانیه یک‌بار روی یک ترد جدا اجرا
        می‌شود) می‌توانست دقیقاً وسط جایگزینی فایل، یک اتصال sqlite تازه به
        فایلی که هنوز کامل نوشته نشده بود باز کند و آن را برای همیشه به‌عنوان
        `self._conn` نگه دارد - نتیجه‌اش این بود که بعد از بازیابی، همه‌ی
        دستورهای بعدی (حتی /start) تا ری‌استارت دستی پروسه با خطا مواجه
        می‌شدند، بدون این‌که خود عملیات بازیابی خطایی نشان بدهد.

        الان کل عملیات (بستن اتصال قدیمی + جایگزینی فایل) زیر یک لاک واحد
        انجام می‌شود، پس هیچ ترد دیگری نمی‌تواند در همین فاصله یک اتصال به
        فایل نیمه‌نوشته باز کند؛ اولین `_get_conn()` بعدی (که خودش هم منتظر
        همین لاک می‌ماند) یک اتصال تازه و سالم به فایل جدید باز خواهد کرد.
        """
        backup_dir = os.path.join(os.path.dirname(os.path.abspath(self.db_path)), "backups")
        os.makedirs(backup_dir, exist_ok=True)
        timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        pre_restore_path = os.path.join(backup_dir, f"pre_restore_{timestamp}.db")

        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except Exception:
                    pass
                self._conn = None
            self._settings_cache = None
            self._admin_cache = None
            self._read_gen += 1

            if os.path.exists(self.db_path):
                src = sqlite3.connect(self.db_path)
                try:
                    dst = sqlite3.connect(pre_restore_path)
                    try:
                        src.backup(dst)
                    finally:
                        dst.close()
                finally:
                    src.close()

            # پاک‌کردن فایل‌های کمکی WAL دیتابیس فعلی، وگرنه ممکن است داده‌ی
            # commit‌نشده‌ی قدیمی با دیتابیس جدید قاطی شود
            for suffix in ("-wal", "-shm"):
                stale = self.db_path + suffix
                if os.path.exists(stale):
                    os.remove(stale)

            shutil.copyfile(uploaded_file_path, self.db_path)
            # عمداً اتصال تازه اینجا باز نمی‌کنیم؛ self._conn همچنان None
            # می‌ماند تا اولین _get_conn() بعدی (زیر همین لاک) آن را بسازد.

        return pre_restore_path


    def init_db(self, owner_id: int):
        """owner_id: آیدی عددی کسی که مالک/ادمین اصلی همین یک نمونه از بات است
        (برای بات اصلی همان مالک بات، برای هر بات نمایندگی همان نماینده)."""
        with self._get_conn() as conn:
            c = conn.cursor()
            c.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    telegram_id INTEGER UNIQUE NOT NULL,
                    username TEXT,
                    first_name TEXT,
                    is_blocked INTEGER DEFAULT 0,
                    test_used INTEGER DEFAULT 0,
                    test_limit_override INTEGER,
                    referred_by INTEGER,
                    referral_credit INTEGER DEFAULT 0,
                    referral_first_purchase_rewarded INTEGER DEFAULT 0,
                    referral_renewal_rewarded_count INTEGER DEFAULT 0,
                    referral_topup_rewarded_count INTEGER DEFAULT 0,
                    referral_invite_bonus_given INTEGER DEFAULT 0,
                    referral_free_config_given INTEGER DEFAULT 0,
                    owner_reseller_id INTEGER,
                    inline_reseller_enabled INTEGER DEFAULT 0,
                    inline_reseller_commission_percent INTEGER,
                    reseller_discount_percent INTEGER,
                    reseller_supply_model TEXT DEFAULT 'volume_credit',
                    fixed_product_main_id INTEGER,
                    reseller_expires_at TEXT,
                    reseller_reminder_sent TEXT DEFAULT '',
                    score INTEGER DEFAULT 0,
                    phone_number TEXT,
                    phone_verified INTEGER DEFAULT 0,
                    referral_fraud_suspended INTEGER DEFAULT 0,
                    signup_gift_given INTEGER DEFAULT 0,
                    joined_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS admins (
                    telegram_id INTEGER PRIMARY KEY
                );

                CREATE TABLE IF NOT EXISTS lottery_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    lottery_date TEXT NOT NULL UNIQUE,
                    winners_json TEXT NOT NULL,
                    prize_type TEXT NOT NULL,
                    prizes_json TEXT NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS categories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    is_active INTEGER DEFAULT 1,
                    sort_order INTEGER DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS products (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    category_id INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    price INTEGER NOT NULL,
                    description TEXT DEFAULT '',
                    is_active INTEGER DEFAULT 1,
                    is_hidden INTEGER DEFAULT 0,
                    payment_methods TEXT,
                    FOREIGN KEY(category_id) REFERENCES categories(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS configs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    product_id INTEGER NOT NULL,
                    link TEXT NOT NULL,
                    is_used INTEGER DEFAULT 0,
                    assigned_user_id INTEGER,
                    assigned_at TEXT,
                    FOREIGN KEY(product_id) REFERENCES products(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS test_configs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    link TEXT NOT NULL,
                    is_used INTEGER DEFAULT 0,
                    assigned_user_id INTEGER,
                    assigned_at TEXT
                );

                -- «کانفیگ تست» چندمدلی: هر ردیف مثل یک محصول است (نام، پیشوند نام
                -- کاربری، پنل مقصد، حجم به مگابایت و مدت به ساعت - برای پشتیبانی از
                -- مقادیر زیر ۱ گیگ/۱ روز). قانون «هر کاربر فقط یک بار تست» سراسری است
                -- (users.test_used) و مستقل از تعداد پلن‌هاست.
                CREATE TABLE IF NOT EXISTS test_config_plans (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    name_prefix TEXT NOT NULL DEFAULT 'test',
                    panel_server_id INTEGER REFERENCES panel_servers(id),
                    volume_mb INTEGER NOT NULL DEFAULT 1024,
                    duration_hours INTEGER NOT NULL DEFAULT 24,
                    is_active INTEGER DEFAULT 1,
                    sort_order INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    provision_ssh_node_id INTEGER,
                    provision_ssh_protocol TEXT DEFAULT 'ssh',
                    provision_target_config TEXT,
                    base_users INTEGER DEFAULT 0,
                    extra_user_price INTEGER DEFAULT 0,
                    max_users INTEGER DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_test_plans_active ON test_config_plans(is_active);

                -- جوایز گردونه شانس: هر ردیف یک جایزه با درصد شانس مستقل خودش است.
                -- kind='discount' فقط discount_percent دارد؛ kind='config' مثل پلن تست
                -- (پیشوند نام، پنل، حجم به مگابایت، مدت به ساعت) یک کانفیگ واقعی می‌سازد.
                CREATE TABLE IF NOT EXISTS wheel_prizes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL DEFAULT 'discount',
                    title TEXT NOT NULL DEFAULT '',
                    chance REAL NOT NULL DEFAULT 0,
                    discount_percent INTEGER,
                    name_prefix TEXT,
                    panel_server_id INTEGER REFERENCES panel_servers(id),
                    volume_mb INTEGER,
                    duration_hours INTEGER,
                    is_active INTEGER DEFAULT 1,
                    sort_order INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS orders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    product_id INTEGER NOT NULL,
                    status TEXT DEFAULT 'pending',
                    receipt_file_id TEXT,
                    receipt_type TEXT DEFAULT 'photo',
                    config_id INTEGER,
                    admin_chat_id INTEGER,
                    admin_message_id INTEGER,
                    base_price INTEGER,
                    wallet_used INTEGER DEFAULT 0,
                    discount_code_id INTEGER,
                    discount_amount INTEGER DEFAULT 0,
                    final_price INTEGER,
                    cashback_paid INTEGER DEFAULT 0,
                    cashback_amount INTEGER DEFAULT 0,
                    cashback_type TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT
                );

                CREATE TABLE IF NOT EXISTS smart_subscriptions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    token TEXT UNIQUE NOT NULL,
                    source_urls_json TEXT NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    is_active INTEGER DEFAULT 1
                );
                CREATE INDEX IF NOT EXISTS idx_smart_subscriptions_user ON smart_subscriptions(user_id);

                CREATE TABLE IF NOT EXISTS scheduled_broadcasts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    admin_id INTEGER NOT NULL,
                    message_text TEXT NOT NULL DEFAULT '',
                    source_chat_id INTEGER,
                    source_message_id INTEGER,
                    source_message_ids TEXT NOT NULL DEFAULT '',
                    target TEXT NOT NULL DEFAULT 'all',
                    scheduled_at TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    sent_count INTEGER DEFAULT 0,
                    failed_count INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    sent_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_scheduled_broadcasts_status_time ON scheduled_broadcasts(status, scheduled_at);

                CREATE TABLE IF NOT EXISTS channel_posts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    admin_id INTEGER,
                    channel_id TEXT,
                    message_id INTEGER,
                    status TEXT NOT NULL DEFAULT 'draft',
                    angle TEXT,
                    caption TEXT NOT NULL,
                    button_text TEXT,
                    deeplink TEXT,
                    photo_id TEXT,
                    is_pinned INTEGER DEFAULT 0,
                    error TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    sent_at TEXT,
                    scheduled_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_channel_posts_status ON channel_posts(status, id);

                CREATE TABLE IF NOT EXISTS channel_post_clicks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    post_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    clicked_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_channel_post_clicks_post ON channel_post_clicks(post_id);
                CREATE INDEX IF NOT EXISTS idx_channel_post_clicks_user ON channel_post_clicks(user_id, clicked_at);

                CREATE TABLE IF NOT EXISTS wallet_transfers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    sender_id INTEGER NOT NULL,
                    receiver_id INTEGER NOT NULL,
                    amount INTEGER NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT
                );

                CREATE TABLE IF NOT EXISTS languages (
                    code TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    native_name TEXT NOT NULL,
                    flag TEXT DEFAULT '',
                    rtl INTEGER DEFAULT 0,
                    enabled INTEGER NOT NULL DEFAULT 0,
                    generated INTEGER NOT NULL DEFAULT 0,
                    translation_auto_quarantined INTEGER NOT NULL DEFAULT 0,
                    translation_retry_count INTEGER NOT NULL DEFAULT 0,
                    translation_last_failure TEXT,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS translations (
                    language_code TEXT NOT NULL,
                    source_text TEXT NOT NULL,
                    translated_text TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'machine',
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY(language_code, source_text),
                    FOREIGN KEY(language_code) REFERENCES languages(code) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_translations_language ON translations(language_code);

                CREATE TABLE IF NOT EXISTS translation_manifests (
                    language_code TEXT PRIMARY KEY,
                    catalog_version TEXT NOT NULL DEFAULT '',
                    source_count INTEGER NOT NULL DEFAULT 0,
                    translated_count INTEGER NOT NULL DEFAULT 0,
                    missing_count INTEGER NOT NULL DEFAULT 0,
                    obsolete_count INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'pending',
                    last_sync_at TEXT,
                    last_error TEXT,
                    FOREIGN KEY(language_code) REFERENCES languages(code) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS translation_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    language_code TEXT NOT NULL,
                    catalog_version TEXT NOT NULL,
                    source_count INTEGER NOT NULL,
                    translated_count INTEGER NOT NULL,
                    generated_count INTEGER NOT NULL DEFAULT 0,
                    obsolete_count INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(language_code) REFERENCES languages(code) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_translation_history_lang ON translation_history(language_code, id);

                -- قابلیت ۵۰: رجیستری متن‌های ربات، خودکار با اسکن کد (نگاه کن:
                -- text_scanner.py) در _sync_text_registry پر می‌شود. مقدار
                -- ویرایش‌شده (override) در همین جدول settings با پیشوند
                -- msgtext__ ذخیره می‌شود (نگاه کن: get_text/set_text/reset_text).
                CREATE TABLE IF NOT EXISTS bot_text_registry (
                    key TEXT PRIMARY KEY,
                    category TEXT,
                    default_text TEXT,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS discount_codes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    code TEXT UNIQUE NOT NULL,
                    percent INTEGER,
                    fixed_amount INTEGER,
                    max_discount_amount INTEGER,
                    max_uses INTEGER DEFAULT 0,
                    used_count INTEGER DEFAULT 0,
                    is_active INTEGER DEFAULT 1,
                    sort_order INTEGER DEFAULT 0,
                    product_ids TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS discount_redemptions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    code_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    order_id INTEGER,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_discount_redemptions_code_user ON discount_redemptions(code_id, user_id);
                CREATE INDEX IF NOT EXISTS idx_discount_redemptions_order ON discount_redemptions(order_id);

                CREATE TABLE IF NOT EXISTS wallet_gift_codes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    code_hash TEXT UNIQUE NOT NULL,
                    amount INTEGER NOT NULL,
                    max_uses INTEGER DEFAULT 1,
                    used_count INTEGER DEFAULT 0,
                    expires_at TEXT,
                    is_active INTEGER DEFAULT 1,
                    created_by INTEGER,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS wallet_gift_redemptions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    gift_code_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    amount INTEGER NOT NULL,
                    redeemed_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(gift_code_id, user_id),
                    FOREIGN KEY(gift_code_id) REFERENCES wallet_gift_codes(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_wallet_gift_redemptions_user ON wallet_gift_redemptions(user_id);

                CREATE TABLE IF NOT EXISTS panel_health (
                    server_id INTEGER PRIMARY KEY,
                    status TEXT NOT NULL DEFAULT 'up',
                    fail_count INTEGER NOT NULL DEFAULT 0,
                    last_check TEXT,
                    last_change TEXT,
                    last_error TEXT,
                    last_alert TEXT
                );

                CREATE TABLE IF NOT EXISTS panel_health_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    server_id INTEGER NOT NULL,
                    kind TEXT NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS report_topics (
                    chat_id INTEGER NOT NULL,
                    topic_key TEXT NOT NULL,
                    thread_id INTEGER NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (chat_id, topic_key)
                );

                CREATE TABLE IF NOT EXISTS report_topic_labels (
                    chat_id INTEGER NOT NULL,
                    topic_key TEXT NOT NULL,
                    custom_name TEXT NOT NULL,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (chat_id, topic_key)
                );

                CREATE TABLE IF NOT EXISTS report_topic_stats (
                    chat_id INTEGER NOT NULL,
                    topic_key TEXT NOT NULL,
                    day TEXT NOT NULL,
                    count INTEGER NOT NULL DEFAULT 0,
                    last_at TEXT,
                    PRIMARY KEY (chat_id, topic_key, day)
                );

                CREATE TABLE IF NOT EXISTS wallet_topups (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    amount INTEGER NOT NULL,
                    cashback_paid INTEGER DEFAULT 0,
                    cashback_amount INTEGER DEFAULT 0,
                    referral_reward_amount INTEGER DEFAULT 0,
                    referral_reward_to INTEGER,
                    status TEXT DEFAULT 'pending',
                    receipt_file_id TEXT,
                    receipt_type TEXT DEFAULT 'photo',
                    admin_chat_id INTEGER,
                    admin_message_id INTEGER,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT
                );

                CREATE TABLE IF NOT EXISTS crypto_invoices (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    txn_id TEXT UNIQUE NOT NULL,
                    kind TEXT NOT NULL,              -- 'order' یا 'wallet_topup'
                    ref_id INTEGER NOT NULL,         -- order_id یا topup_id
                    user_id INTEGER NOT NULL,
                    amount_toman INTEGER NOT NULL,
                    source_amount_usd REAL NOT NULL,
                    currency TEXT,                   -- ارز انتخابی کاربر (مثلاً BTC, USDT_TRX)
                    invoice_url TEXT,
                    status TEXT DEFAULT 'new',        -- new/pending/completed/expired/error/cancelled
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT
                );

                CREATE TABLE IF NOT EXISTS reseller_bots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    bot_token TEXT UNIQUE NOT NULL,
                    bot_username TEXT,
                    owner_telegram_id INTEGER NOT NULL,
                    owner_name TEXT,
                    db_path TEXT NOT NULL,
                    is_active INTEGER DEFAULT 1,
                    link_slug TEXT UNIQUE,
                    has_live_bot INTEGER DEFAULT 1,
                    miniapp_enabled INTEGER DEFAULT 1,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS pending_db_purges (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    bot_token TEXT NOT NULL,
                    db_path TEXT NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS support_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    sender TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    is_read_by_user INTEGER DEFAULT 0,
                    is_read_by_admin INTEGER DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS support_conversations (
                    user_id INTEGER PRIMARY KEY,
                    assigned_admin_id INTEGER,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS ai_support_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    role TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS business_connections (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    connection_id TEXT UNIQUE NOT NULL,
                    user_id INTEGER NOT NULL,
                    user_chat_id INTEGER,
                    user_name TEXT DEFAULT '',
                    username TEXT DEFAULT '',
                    can_reply INTEGER DEFAULT 1,
                    can_read INTEGER DEFAULT 0,
                    is_enabled INTEGER DEFAULT 1,
                    auto_reply INTEGER DEFAULT 1,
                    first_message TEXT DEFAULT '',
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS business_exceptions (
                    conn_row INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    PRIMARY KEY (conn_row, user_id)
                );

                CREATE TABLE IF NOT EXISTS business_chats (
                    conn_row INTEGER NOT NULL,
                    chat_id INTEGER NOT NULL,
                    mode TEXT DEFAULT 'auto',
                    greeted INTEGER DEFAULT 0,
                    first_name TEXT DEFAULT '',
                    username TEXT DEFAULT '',
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (conn_row, chat_id)
                );

                CREATE TABLE IF NOT EXISTS business_ai_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conn_row INTEGER NOT NULL,
                    chat_id INTEGER NOT NULL,
                    role TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE INDEX IF NOT EXISTS idx_business_ai_chat ON business_ai_messages (conn_row, chat_id, id);

                CREATE TABLE IF NOT EXISTS business_message_log (
                    conn_row INTEGER NOT NULL,
                    chat_id INTEGER NOT NULL,
                    message_id INTEGER NOT NULL,
                    from_user_id INTEGER,
                    text TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (conn_row, chat_id, message_id)
                );

                CREATE TABLE IF NOT EXISTS userbot_chats (
                    chat_id INTEGER PRIMARY KEY,
                    mode TEXT DEFAULT 'auto',
                    greeted INTEGER DEFAULT 0,
                    first_name TEXT DEFAULT '',
                    username TEXT DEFAULT '',
                    msg_count INTEGER DEFAULT 0,
                    ai_count INTEGER DEFAULT 0,
                    human_since TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS userbot_ai_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id INTEGER NOT NULL,
                    role TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE INDEX IF NOT EXISTS idx_userbot_ai_chat ON userbot_ai_messages (chat_id, id);

                CREATE TABLE IF NOT EXISTS userbot_exceptions (
                    user_id INTEGER PRIMARY KEY,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS userbot_stats (
                    day TEXT NOT NULL,
                    key TEXT NOT NULL,
                    n INTEGER DEFAULT 0,
                    PRIMARY KEY (day, key)
                );

                CREATE TABLE IF NOT EXISTS credential_index (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    hash TEXT NOT NULL,
                    kind TEXT NOT NULL DEFAULT 'secret',
                    panel_server_id INTEGER,
                    username TEXT,
                    user_id INTEGER,
                    config_id INTEGER NOT NULL,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE (config_id, hash)
                );

                CREATE INDEX IF NOT EXISTS idx_credential_index_hash ON credential_index (hash);

                CREATE TABLE IF NOT EXISTS leak_channels (
                    channel_id INTEGER PRIMARY KEY,
                    title TEXT DEFAULT '',
                    username TEXT DEFAULT '',
                    active INTEGER DEFAULT 1,
                    last_post_id INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS leak_seen_posts (
                    channel_id INTEGER NOT NULL,
                    post_id INTEGER NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (channel_id, post_id)
                );

                CREATE TABLE IF NOT EXISTS leak_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    config_id INTEGER NOT NULL,
                    channel_id INTEGER DEFAULT 0,
                    channel_title TEXT DEFAULT '',
                    post_link TEXT NOT NULL,
                    matched_kind TEXT DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'new',
                    warn_count INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    resolved_at TEXT,
                    UNIQUE (config_id, post_link)
                );

                CREATE INDEX IF NOT EXISTS idx_leak_events_user ON leak_events (user_id);

                -- کشف هوشمند: استخر کاندیداها (کانال/گروه‌هایی که خود اسکنر پیدا کرده) و
                -- کلیدواژه‌های جستجو با آمار بازدهی هرکدام (برای یادگیری)
                CREATE TABLE IF NOT EXISTS leak_candidates (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    key TEXT NOT NULL UNIQUE,
                    channel_id INTEGER DEFAULT 0,
                    username TEXT DEFAULT '',
                    invite_hash TEXT DEFAULT '',
                    title TEXT DEFAULT '',
                    members INTEGER DEFAULT 0,
                    kind TEXT DEFAULT '',
                    source TEXT DEFAULT '',
                    source_query TEXT DEFAULT '',
                    state TEXT NOT NULL DEFAULT 'new',
                    score REAL DEFAULT 0,
                    config_posts INTEGER DEFAULT 0,
                    reason TEXT DEFAULT '',
                    seen_count INTEGER DEFAULT 1,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    joined_at TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_leak_candidates_state ON leak_candidates (state, score);

                CREATE TABLE IF NOT EXISTS leak_queries (
                    query TEXT PRIMARY KEY,
                    source TEXT DEFAULT 'seed',
                    runs INTEGER DEFAULT 0,
                    new_found INTEGER DEFAULT 0,
                    good_found INTEGER DEFAULT 0,
                    last_run_at REAL DEFAULT 0,
                    active INTEGER DEFAULT 1,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS ai_faq_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    question TEXT NOT NULL,
                    answer TEXT NOT NULL,
                    sort_order INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS tutorial_devices (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    emoji TEXT DEFAULT '📱',
                    sort_order INTEGER DEFAULT 0,
                    is_active INTEGER DEFAULT 1,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS tutorial_steps (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    device_id INTEGER NOT NULL REFERENCES tutorial_devices(id) ON DELETE CASCADE,
                    step_order INTEGER DEFAULT 0,
                    text TEXT,
                    photo_file_id TEXT,
                    video_file_id TEXT,
                    document_file_id TEXT,
                    document_name TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS tutorial_bindings (
                    tutorial_id INTEGER NOT NULL REFERENCES tutorial_devices(id) ON DELETE CASCADE,
                    target_key TEXT NOT NULL,
                    PRIMARY KEY (tutorial_id, target_key)
                );

                CREATE TABLE IF NOT EXISTS custom_menu_buttons (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    style TEXT DEFAULT '',
                    kind TEXT NOT NULL DEFAULT 'url',
                    url TEXT DEFAULT '',
                    parts TEXT DEFAULT '[]',
                    is_active INTEGER DEFAULT 1,
                    sort_order INTEGER DEFAULT 0,
                    clicks INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS admin_presence (
                    telegram_id INTEGER PRIMARY KEY,
                    last_seen TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS tickets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    subject TEXT NOT NULL,
                    status TEXT DEFAULT 'open',
                    claimed_by INTEGER,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS ticket_departments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    is_active INTEGER DEFAULT 1,
                    sort_order INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS ticket_department_admins (
                    department_id INTEGER NOT NULL,
                    admin_id INTEGER NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (department_id, admin_id),
                    FOREIGN KEY (department_id) REFERENCES ticket_departments(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS ticket_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticket_id INTEGER NOT NULL,
                    sender TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    is_read_by_user INTEGER DEFAULT 0,
                    is_read_by_admin INTEGER DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS admin_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    admin_id INTEGER NOT NULL,
                    action TEXT NOT NULL,
                    details TEXT DEFAULT '',
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS config_activity (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    config_id INTEGER NOT NULL,
                    user_id INTEGER,
                    action TEXT NOT NULL,
                    details TEXT DEFAULT '',
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE INDEX IF NOT EXISTS idx_config_activity_config_id ON config_activity(config_id, created_at DESC);

                CREATE INDEX IF NOT EXISTS idx_users_telegram_id ON users(telegram_id);
                CREATE INDEX IF NOT EXISTS idx_users_referred_by ON users(referred_by);
                CREATE INDEX IF NOT EXISTS idx_products_category_id ON products(category_id);
                CREATE INDEX IF NOT EXISTS idx_configs_product_id ON configs(product_id);
                CREATE INDEX IF NOT EXISTS idx_configs_product_unused ON configs(product_id, is_used);
                CREATE INDEX IF NOT EXISTS idx_configs_assigned_user_id ON configs(assigned_user_id);
                CREATE INDEX IF NOT EXISTS idx_test_configs_unused ON test_configs(is_used);
                CREATE INDEX IF NOT EXISTS idx_test_configs_assigned_user_id ON test_configs(assigned_user_id);
                CREATE INDEX IF NOT EXISTS idx_orders_user_id ON orders(user_id);
                CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status);
                CREATE INDEX IF NOT EXISTS idx_orders_product_id ON orders(product_id);
                CREATE INDEX IF NOT EXISTS idx_discount_codes_code ON discount_codes(code);
                CREATE INDEX IF NOT EXISTS idx_wallet_topups_user_id ON wallet_topups(user_id);
                CREATE INDEX IF NOT EXISTS idx_wallet_topups_status ON wallet_topups(status);
                CREATE INDEX IF NOT EXISTS idx_support_messages_user_id ON support_messages(user_id);
                CREATE INDEX IF NOT EXISTS idx_tickets_user_id ON tickets(user_id);
                CREATE INDEX IF NOT EXISTS idx_tickets_status ON tickets(status);
                CREATE INDEX IF NOT EXISTS idx_ticket_department_admins_admin ON ticket_department_admins(admin_id);
                CREATE INDEX IF NOT EXISTS idx_ticket_messages_ticket_id ON ticket_messages(ticket_id);
                CREATE INDEX IF NOT EXISTS idx_reseller_bots_active ON reseller_bots(is_active);
                CREATE INDEX IF NOT EXISTS idx_crypto_invoices_txn ON crypto_invoices(txn_id);
                CREATE INDEX IF NOT EXISTS idx_crypto_invoices_ref ON crypto_invoices(kind, ref_id);

                CREATE TABLE IF NOT EXISTS abangateway_invoices (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    invoice_id TEXT UNIQUE NOT NULL,  -- شناسه‌ی فاکتور در سمت آبان گیت وی (مثل inv_xxx)
                    kind TEXT NOT NULL,                -- 'order' یا 'wallet_topup'
                    ref_id INTEGER NOT NULL,           -- order_id یا topup_id
                    user_id INTEGER NOT NULL,
                    amount_toman INTEGER NOT NULL,
                    amount_rial INTEGER NOT NULL,
                    payable_rial INTEGER,              -- مبلغ دقیقی که باید واریز شود (کمی بیشتر از amount_rial)
                    payment_url TEXT,
                    status TEXT DEFAULT 'new',          -- new/pending/paid/completed/expired/cancelled/error
                    expires_at TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_abangateway_invoices_invoice_id ON abangateway_invoices(invoice_id);
                CREATE INDEX IF NOT EXISTS idx_abangateway_invoices_ref ON abangateway_invoices(kind, ref_id);

                CREATE TABLE IF NOT EXISTS blupal_invoices (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    invoice_id TEXT UNIQUE NOT NULL,  -- شناسه‌ی فاکتور در سمت بلوپال (invoice_id عددی)
                    kind TEXT NOT NULL,                -- 'order' یا 'wallet_topup'
                    ref_id INTEGER NOT NULL,           -- order_id یا topup_id
                    user_id INTEGER NOT NULL,
                    amount_toman INTEGER NOT NULL,
                    amount_rial INTEGER NOT NULL,
                    final_amount_rial INTEGER,          -- مبلغ دقیقی که باید واریز شود (amount + عدد تصادفی ۳ رقمی)
                    payment_url TEXT,
                    status TEXT DEFAULT 'new',          -- new/pending/completed/expired/cancelled/error
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_blupal_invoices_invoice_id ON blupal_invoices(invoice_id);
                CREATE INDEX IF NOT EXISTS idx_blupal_invoices_ref ON blupal_invoices(kind, ref_id);

                CREATE TABLE IF NOT EXISTS noapay_invoices (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    invoice_token TEXT UNIQUE NOT NULL,
                    kind TEXT NOT NULL,
                    ref_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    amount_toman INTEGER NOT NULL,
                    stars_count INTEGER NOT NULL,
                    quoted_total_toman INTEGER,
                    payment_url TEXT,
                    status TEXT DEFAULT 'new',
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_noapay_invoices_token ON noapay_invoices(invoice_token);
                CREATE INDEX IF NOT EXISTS idx_noapay_invoices_ref ON noapay_invoices(kind, ref_id);

                CREATE TABLE IF NOT EXISTS extra_gateway_invoices (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    gateway TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    ref_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    amount_toman INTEGER NOT NULL,
                    payable_amount INTEGER,
                    remote_id TEXT,
                    order_number TEXT UNIQUE,
                    payment_url TEXT,
                    meta TEXT,
                    status TEXT DEFAULT 'new',
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_extra_gw_invoices_remote ON extra_gateway_invoices(gateway, remote_id);
                CREATE INDEX IF NOT EXISTS idx_extra_gw_invoices_ref ON extra_gateway_invoices(kind, ref_id);


                -- ===================== ساخت کانفیگ شخصی (پنل‌های VPN) =====================
                -- ===== درگاه‌های پرداخت سفارشی/پویا (تعریف‌شده توسط ادمین، بدون کد) =====
                CREATE TABLE IF NOT EXISTS custom_gateways (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    gateway_key TEXT UNIQUE NOT NULL,   -- اسلاگ یکتا، مثلاً 'zarinpal' یا 'mygate'
                    name TEXT NOT NULL,                 -- نام نمایشی برای کاربر/ادمین
                    config_json TEXT NOT NULL,          -- کل تنظیمات (اعتبارنامه، create/verify/webhook)
                    enabled INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT
                );

                CREATE TABLE IF NOT EXISTS custom_gateway_invoices (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    gateway_id INTEGER NOT NULL,
                    txn_id TEXT NOT NULL,               -- شناسه‌ی داخلی ما (merchant ref) - از قبل مشخص
                    gateway_ref TEXT,                    -- شناسه‌ی فاکتور/تراکنش که خودِ درگاه برمی‌گرداند (اختیاری)
                    kind TEXT NOT NULL,                 -- 'order' یا 'wallet_topup'
                    ref_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    amount_toman INTEGER NOT NULL,
                    invoice_url TEXT,
                    status TEXT DEFAULT 'new',          -- new/pending/completed/failed/expired/cancelled
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_custom_gw_invoices_txn ON custom_gateway_invoices(gateway_id, txn_id);
                CREATE INDEX IF NOT EXISTS idx_custom_gw_invoices_ref ON custom_gateway_invoices(gateway_id, kind, ref_id);
                CREATE INDEX IF NOT EXISTS idx_custom_gw_invoices_kind_ref ON custom_gateway_invoices(kind, ref_id);

                -- ===== کارت‌به‌کارت با تایید خودکار (پیامک بانک از اپ BankSmsForwarder) =====
                CREATE TABLE IF NOT EXISTS card_to_card_cards (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    card_number TEXT NOT NULL,
                    holder_name TEXT,
                    bank_name TEXT,
                    is_active INTEGER DEFAULT 1,
                    sort_order INTEGER DEFAULT 0,
                    last_used_at TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                -- ===== چند شماره کارت (کارت‌به‌کارت دستی) با درصد نمایش =====
                CREATE TABLE IF NOT EXISTS payment_cards (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    card_number TEXT NOT NULL,
                    holder_name TEXT,
                    bank_name TEXT,
                    weight INTEGER DEFAULT 1,           -- سهم نمایش؛ نسبت به جمع وزن کارت‌های فعال نرمال می‌شود
                    is_active INTEGER DEFAULT 1,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS payment_card_assignments (
                    user_id INTEGER PRIMARY KEY,
                    card_id INTEGER NOT NULL,
                    assigned_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS card_to_card_invoices (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    card_id INTEGER NOT NULL,
                    kind TEXT NOT NULL,                 -- 'order' یا 'wallet_topup'
                    ref_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    base_amount_toman INTEGER NOT NULL, -- مبلغ واقعی فاکتور (بدون رقم یکتاساز)
                    amount_toman INTEGER NOT NULL,      -- مبلغی که باید کاربر دقیقاً واریز کند (یکتا)
                    status TEXT DEFAULT 'pending',      -- pending/completed/manual_review
                    matched_sender TEXT,
                    matched_body TEXT,
                    matched_device_id TEXT,
                    expires_at TEXT NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT
                );

                -- مبلغ فقط در بین فاکتورهای «در انتظار» باید یکتا باشد (پیامک بانک فقط
                -- مبلغ را گزارش می‌دهد، نه این‌که برای کدام کارت ماست؛ پس یکتایی باید
                -- سراسری باشد، نه فقط به‌ازای هر کارت).
                CREATE UNIQUE INDEX IF NOT EXISTS idx_card_to_card_amount_pending
                    ON card_to_card_invoices(amount_toman) WHERE status = 'pending';
                CREATE INDEX IF NOT EXISTS idx_card_to_card_ref ON card_to_card_invoices(kind, ref_id);

                CREATE TABLE IF NOT EXISTS panel_categories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    sort_order INTEGER DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS panel_servers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    panel_type TEXT NOT NULL DEFAULT 'pasarguard',
                    api_url TEXT NOT NULL,
                    api_username TEXT,
                    api_password TEXT,
                    template_username TEXT,
                    group_ids TEXT,
                    proxy_settings TEXT,
                    default_group TEXT,
                    socks_proxy TEXT,
                    used_for_custom_config INTEGER DEFAULT 1,
                    used_for_test_config INTEGER DEFAULT 0,
                    start_on_first_use INTEGER DEFAULT 0,
                    max_services INTEGER,
                    capacity_alert_sent INTEGER DEFAULT 0,
                    transfer_price INTEGER DEFAULT 0,
                    allow_transfer_target INTEGER DEFAULT 0,
                    is_active INTEGER DEFAULT 1,
                    sort_order INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS custom_config_pricing_tiers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    from_gb INTEGER NOT NULL,
                    to_gb INTEGER,
                    price_per_gb INTEGER NOT NULL,
                    sort_order INTEGER DEFAULT 0
                );

                -- چندمحصولی‌کردن «ساخت کانفیگ شخصی»: هر محصول پنل/اینباند، بازه‌ی
                -- حجم/مدت و قیمت‌گذاری خودش را دارد. تنظیمات سراسری و
                -- custom_config_pricing_tiers بالا برای سازگاری با نصب‌های قبلی
                -- حذف نشده‌اند و به‌عنوان منبع مهاجرت محصول پیش‌فرض استفاده می‌شوند.
                CREATE TABLE IF NOT EXISTS custom_config_products (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    icon TEXT DEFAULT '🛠',
                    panel_server_id INTEGER NOT NULL REFERENCES panel_servers(id),
                    min_gb INTEGER NOT NULL DEFAULT 5,
                    max_gb INTEGER NOT NULL DEFAULT 1000,
                    duration_mode TEXT NOT NULL DEFAULT 'fixed',
                    duration_days INTEGER NOT NULL DEFAULT 30,
                    min_days INTEGER,
                    max_days INTEGER,
                    pricing_mode TEXT NOT NULL DEFAULT 'flat',
                    flat_price_per_gb INTEGER,
                    payment_methods TEXT,
                    is_active INTEGER DEFAULT 1,
                    sort_order INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS custom_config_product_pricing_tiers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    product_id INTEGER NOT NULL REFERENCES custom_config_products(id) ON DELETE CASCADE,
                    from_gb INTEGER NOT NULL,
                    to_gb INTEGER,
                    price_per_gb INTEGER NOT NULL,
                    sort_order INTEGER DEFAULT 0
                );

                CREATE INDEX IF NOT EXISTS idx_ccp_active ON custom_config_products(is_active);
                CREATE INDEX IF NOT EXISTS idx_ccp_tiers_product ON custom_config_product_pricing_tiers(product_id);

                CREATE TABLE IF NOT EXISTS custom_configs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    order_id INTEGER,
                    user_id INTEGER NOT NULL,
                    panel_server_id INTEGER NOT NULL,
                    username TEXT NOT NULL,
                    volume_gb INTEGER NOT NULL,
                    duration_days INTEGER NOT NULL DEFAULT 30,
                    subscription_url TEXT,
                    status TEXT DEFAULT 'active',
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    expires_at TEXT,
                    start_on_first_use INTEGER DEFAULT 0,
                    FOREIGN KEY(panel_server_id) REFERENCES panel_servers(id)
                );

                CREATE INDEX IF NOT EXISTS idx_panel_servers_active ON panel_servers(is_active);
                CREATE INDEX IF NOT EXISTS idx_custom_configs_user_id ON custom_configs(user_id);
                CREATE INDEX IF NOT EXISTS idx_custom_configs_order_id ON custom_configs(order_id);

                -- استخر سهمیه‌ی مشترک VPN و SSH؛ limit_bytes=0 یعنی نامحدود.
                CREATE TABLE IF NOT EXISTS quota_pools (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    label TEXT NOT NULL DEFAULT '',
                    limit_bytes INTEGER NOT NULL DEFAULT 0,
                    expires_at TEXT,
                    status TEXT NOT NULL DEFAULT 'active',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_quota_pools_user ON quota_pools(user_id,status);

                CREATE TABLE IF NOT EXISTS quota_pool_members (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    pool_id INTEGER NOT NULL REFERENCES quota_pools(id) ON DELETE CASCADE,
                    service_kind TEXT NOT NULL CHECK(service_kind IN ('vpn','ssh')),
                    service_id TEXT NOT NULL,
                    node_id INTEGER,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(service_kind,service_id)
                );
                CREATE INDEX IF NOT EXISTS idx_quota_members_pool ON quota_pool_members(pool_id);

                -- مصرف نهایی سرویس‌های جداشده از pool؛ از حذف سرویس، مصرف تاریخی پاک نمی‌شود.
                CREATE TABLE IF NOT EXISTS quota_pool_adjustments (
                    pool_id INTEGER NOT NULL REFERENCES quota_pools(id) ON DELETE CASCADE,
                    service_kind TEXT NOT NULL CHECK(service_kind IN ('vpn','ssh')),
                    service_id TEXT NOT NULL,
                    used_bytes INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY(pool_id,service_kind,service_id)
                );

                -- وضعیت اعمال سهمیه؛ مشخص می‌کند کدام سرویس را خود reconciler غیرفعال کرده است.
                CREATE TABLE IF NOT EXISTS quota_enforcement_state (
                    pool_id INTEGER NOT NULL REFERENCES quota_pools(id) ON DELETE CASCADE,
                    service_kind TEXT NOT NULL CHECK(service_kind IN ('vpn','ssh')),
                    service_id TEXT NOT NULL,
                    is_disabled INTEGER NOT NULL DEFAULT 0,
                    reason TEXT,
                    last_error TEXT,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY(pool_id,service_kind,service_id)
                );

                -- آخرین شمارنده‌ی تجمعی هر سرویس؛ UPSERT مانع دوباره‌شماری poll می‌شود.
                CREATE TABLE IF NOT EXISTS usage_snapshots (
                    service_kind TEXT NOT NULL CHECK(service_kind IN ('vpn','ssh')),
                    service_id TEXT NOT NULL,
                    used_bytes INTEGER NOT NULL DEFAULT 0,
                    source_used_bytes INTEGER NOT NULL DEFAULT 0,
                    counter_offset_bytes INTEGER NOT NULL DEFAULT 0,
                    uploaded_bytes INTEGER NOT NULL DEFAULT 0,
                    downloaded_bytes INTEGER NOT NULL DEFAULT 0,
                    source TEXT NOT NULL DEFAULT 'unknown',
                    reported_at TEXT,
                    event_id TEXT,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY(service_kind,service_id)
                );

                CREATE TABLE IF NOT EXISTS ssh_nodes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    node_type TEXT NOT NULL CHECK(node_type IN ('linux','ssh_panel')),
                    host TEXT NOT NULL,
                    port INTEGER NOT NULL DEFAULT 22,
                    auth_type TEXT NOT NULL DEFAULT 'ssh_key',
                    username TEXT NOT NULL DEFAULT 'root',
                    panel_type TEXT,
                    panel_url TEXT,
                    secret_ref TEXT,
                    config_json TEXT NOT NULL DEFAULT '{}',
                    status TEXT NOT NULL DEFAULT 'pending',
                    last_error TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_ssh_nodes_status ON ssh_nodes(status,node_type);

                CREATE TABLE IF NOT EXISTS ssh_accounts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    node_id INTEGER NOT NULL REFERENCES ssh_nodes(id),
                    user_id INTEGER NOT NULL,
                    quota_pool_id INTEGER REFERENCES quota_pools(id),
                    account_id TEXT NOT NULL,
                    username TEXT NOT NULL,
                    host TEXT NOT NULL,
                    port INTEGER NOT NULL DEFAULT 22,
                    status TEXT NOT NULL DEFAULT 'pending',
                    expires_at TEXT,
                    credential_enc TEXT,
                    custom_config_id INTEGER,
                    node_subscription_id INTEGER,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(node_id,account_id),
                    UNIQUE(node_id,username)
                );
                CREATE INDEX IF NOT EXISTS idx_ssh_accounts_user ON ssh_accounts(user_id,status);

                CREATE TABLE IF NOT EXISTS node_subscriptions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    token TEXT UNIQUE,
                    user_id INTEGER NOT NULL,
                    order_id INTEGER,
                    product_id INTEGER,
                    quota_pool_id INTEGER,
                    display_name TEXT NOT NULL DEFAULT '',
                    volume_gb REAL NOT NULL DEFAULT 0,
                    duration_days REAL NOT NULL DEFAULT 0,
                    expires_at TEXT,
                    status TEXT NOT NULL DEFAULT 'active',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_node_subscriptions_user ON node_subscriptions(user_id,status);
                CREATE INDEX IF NOT EXISTS idx_node_subscriptions_pool ON node_subscriptions(quota_pool_id);

                CREATE TABLE IF NOT EXISTS product_extra_targets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    product_id INTEGER NOT NULL,
                    kind TEXT NOT NULL CHECK(kind IN ('panel','ssh')),
                    target_id INTEGER NOT NULL,
                    position INTEGER NOT NULL DEFAULT 0,
                    target_config TEXT,
                    UNIQUE(product_id,kind,target_id)
                );
                CREATE INDEX IF NOT EXISTS idx_product_extra_targets_product ON product_extra_targets(product_id);

                CREATE TABLE IF NOT EXISTS config_panel_links (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    custom_config_id INTEGER NOT NULL,
                    panel_server_id INTEGER NOT NULL,
                    username TEXT NOT NULL,
                    subscription_url TEXT NOT NULL,
                    target_config TEXT,
                    status TEXT NOT NULL DEFAULT 'active',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_config_panel_links_cc ON config_panel_links(custom_config_id);

                CREATE TABLE IF NOT EXISTS custom_config_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    custom_config_id INTEGER NOT NULL,
                    event_type TEXT NOT NULL,
                    detail TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_custom_config_history_config_id ON custom_config_history(custom_config_id);

                CREATE TABLE IF NOT EXISTS service_ratings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    custom_config_id INTEGER NOT NULL,
                    panel_server_id INTEGER,
                    rating INTEGER NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT,
                    UNIQUE(user_id, custom_config_id)
                );
                CREATE INDEX IF NOT EXISTS idx_service_ratings_panel ON service_ratings(panel_server_id);

                CREATE TABLE IF NOT EXISTS location_change_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    custom_config_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    old_panel_server_id INTEGER NOT NULL,
                    new_panel_server_id INTEGER NOT NULL,
                    fee_toman INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'pending',
                    old_username TEXT,
                    new_username TEXT,
                    old_volume_gb INTEGER,
                    new_volume_gb INTEGER,
                    old_expires_at TEXT,
                    old_subscription_url TEXT,
                    new_expires_at TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    completed_at TEXT,
                    detail TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_location_change_log_user ON location_change_log(user_id, created_at);

                CREATE TABLE IF NOT EXISTS bulk_gift_jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    admin_id INTEGER NOT NULL,
                    panel_server_id INTEGER,
                    params_json TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    total INTEGER NOT NULL DEFAULT 0,
                    done INTEGER NOT NULL DEFAULT 0,
                    failed INTEGER NOT NULL DEFAULT 0,
                    note TEXT DEFAULT '',
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    started_at TEXT,
                    finished_at TEXT
                );
                CREATE TABLE IF NOT EXISTS bulk_gift_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id INTEGER NOT NULL REFERENCES bulk_gift_jobs(id) ON DELETE CASCADE,
                    custom_config_id INTEGER NOT NULL,
                    panel_server_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    username TEXT NOT NULL,
                    start_on_first_use INTEGER DEFAULT 0,
                    expires_at TEXT,
                    status TEXT NOT NULL DEFAULT 'pending',
                    error TEXT,
                    claimed_at TEXT,
                    completed_at TEXT,
                    UNIQUE(job_id, custom_config_id)
                );
                CREATE TABLE IF NOT EXISTS bulk_batches (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    admin_username TEXT,
                    product_id INTEGER,
                    product_name TEXT,
                    owner_id INTEGER,
                    label TEXT,
                    total INTEGER NOT NULL DEFAULT 0,
                    done INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'queued',
                    error TEXT,
                    created_at INTEGER,
                    finished_at INTEGER
                );
                CREATE TABLE IF NOT EXISTS bulk_batch_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    batch_id INTEGER NOT NULL,
                    custom_config_id INTEGER,
                    ssh_account_id INTEGER,
                    username TEXT,
                    link TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_bulk_batch_items_batch ON bulk_batch_items(batch_id);

                CREATE TABLE IF NOT EXISTS price_change_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    scope TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    undone_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_price_change_log_created ON price_change_log(created_at);

                CREATE INDEX IF NOT EXISTS idx_bulk_gift_items_job_status ON bulk_gift_items(job_id, status);
                CREATE INDEX IF NOT EXISTS idx_bulk_gift_jobs_status ON bulk_gift_jobs(status);

                CREATE TABLE IF NOT EXISTS reseller_credit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    delta_gb INTEGER NOT NULL,
                    reason TEXT,
                    admin_id INTEGER,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_reseller_credit_log_user ON reseller_credit_log(user_id);

                CREATE TABLE IF NOT EXISTS welcome_gift_queue (
                    user_id INTEGER PRIMARY KEY,
                    due_at INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    error TEXT,
                    result_json TEXT,
                    updated_at INTEGER,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_welcome_gift_queue_due ON welcome_gift_queue(status, due_at);

                CREATE TABLE IF NOT EXISTS welcome_gift_options (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    product_id INTEGER NOT NULL,
                    volume_gb TEXT NOT NULL DEFAULT '',
                    days TEXT NOT NULL DEFAULT '',
                    is_active INTEGER NOT NULL DEFAULT 1,
                    sort_order INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS welcome_gift_resends (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    option_id INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    error TEXT,
                    result_json TEXT,
                    due_at INTEGER NOT NULL,
                    updated_at INTEGER,
                    requested_by INTEGER,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_welcome_gift_resends_due ON welcome_gift_resends(status, due_at);

                CREATE TABLE IF NOT EXISTS product_waitlist (
                    product_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (product_id, user_id)
                );

                CREATE TABLE IF NOT EXISTS order_surveys (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    order_id INTEGER NOT NULL UNIQUE,
                    user_id INTEGER NOT NULL,
                    panel_server_id INTEGER,
                    rating INTEGER,
                    sent_by INTEGER,
                    sent_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    answered_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_order_surveys_panel ON order_surveys(panel_server_id);

                CREATE TABLE IF NOT EXISTS reseller_requests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    volume_gb INTEGER NOT NULL,
                    request_text TEXT,
                    status TEXT NOT NULL DEFAULT 'pending_review',
                    price_toman INTEGER,
                    panel_server_id INTEGER,
                    receipt_file_id TEXT,
                    receipt_type TEXT DEFAULT 'photo',
                    bot_token TEXT,
                    bot_username TEXT,
                    owner_telegram_id INTEGER,
                    reject_reason TEXT,
                    reviewed_by INTEGER,
                    wants_custom_config INTEGER DEFAULT 0,
                    supply_model TEXT DEFAULT 'volume_credit',
                    supply_product_id INTEGER,
                    supply_qty INTEGER,
                    bot_choice TEXT DEFAULT 'dedicated',
                    wants_web_panel INTEGER DEFAULT 0,
                    wants_miniapp INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_reseller_requests_user ON reseller_requests(user_id);
                CREATE INDEX IF NOT EXISTS idx_reseller_requests_status ON reseller_requests(status);

                CREATE TABLE IF NOT EXISTS membership_events (
                    id INTEGER PRIMARY KEY, uid INTEGER NOT NULL, tier TEXT NOT NULL,
                    action TEXT NOT NULL, actor TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
                    amount INTEGER NOT NULL DEFAULT 0, days INTEGER NOT NULL DEFAULT 0,
                    expiry TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS membership_history ON membership_events(uid,id);
                CREATE TABLE IF NOT EXISTS membership_stops (
                    uid INTEGER PRIMARY KEY, bots TEXT NOT NULL, expiry TEXT,
                    supply INTEGER, commission INTEGER, paused_at TEXT
                );
                CREATE TABLE IF NOT EXISTS reseller_product_credit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    reseller_id INTEGER NOT NULL,
                    product_id INTEGER NOT NULL,
                    qty_remaining INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(reseller_id, product_id)
                );
                CREATE INDEX IF NOT EXISTS idx_reseller_product_credit_reseller ON reseller_product_credit(reseller_id);

                -- هشدار زیرمجموعه‌گیری فیک (بند ۴۳): هر رویداد تشخیص‌داده‌شده روی یک
                -- دعوت‌کننده‌ی مشکوک، تا زمانی که ادمین آن را بررسی/رفع کند، در این
                -- جدول باقی می‌ماند؛ برای جلوگیری از اسپم هشدار، به‌ازای هر دعوت‌کننده
                -- فقط یک ردیف باز (resolved=0) همزمان می‌تواند وجود داشته باشد.
                CREATE TABLE IF NOT EXISTS referral_fraud_flags (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    referrer_id INTEGER NOT NULL,
                    reason TEXT NOT NULL,
                    invited_total INTEGER DEFAULT 0,
                    zero_purchase_count INTEGER DEFAULT 0,
                    burst_count INTEGER DEFAULT 0,
                    resolved INTEGER DEFAULT 0,
                    resolved_by INTEGER,
                    resolved_at TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_referral_fraud_flags_referrer ON referral_fraud_flags(referrer_id);
                CREATE INDEX IF NOT EXISTS idx_referral_fraud_flags_resolved ON referral_fraud_flags(resolved);

                -- نمایندگی کمیسیونی (لینک اختصاصی داخل بات اصلی) - مستقل کامل از
                -- reseller_requests (بدون حجم، بدون محصول آماده؛ فقط درصد کمیسیون
                -- روی همه‌ی خریدهای دائمی مشتریان زیرمجموعه، تا زمان غیرفعال‌سازی).
                CREATE TABLE IF NOT EXISTS commission_reseller_requests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    proposed_percent INTEGER NOT NULL,
                    request_text TEXT,
                    status TEXT NOT NULL DEFAULT 'pending',
                    approved_percent INTEGER,
                    reject_reason TEXT,
                    reviewed_by INTEGER,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_commission_reseller_requests_user ON commission_reseller_requests(user_id);
                CREATE INDEX IF NOT EXISTS idx_commission_reseller_requests_status ON commission_reseller_requests(status);

                CREATE TABLE IF NOT EXISTS reseller_tiers (
                    code TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    icon TEXT NOT NULL DEFAULT '',
                    model TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    description TEXT NOT NULL DEFAULT '',
                    is_enabled INTEGER NOT NULL DEFAULT 1,
                    sort_order INTEGER NOT NULL DEFAULT 0,
                    commission_min INTEGER,
                    commission_max INTEGER,
                    permanent_discount_percent INTEGER,
                    min_qty INTEGER,
                    min_volume_gb INTEGER,
                    membership_fee_toman INTEGER NOT NULL DEFAULT 0,
                    duration_days INTEGER,
                    has_miniapp INTEGER NOT NULL DEFAULT 0,
                    has_web_panel INTEGER NOT NULL DEFAULT 0,
                    has_dedicated_bot INTEGER NOT NULL DEFAULT 0,
                    auto_approve INTEGER NOT NULL DEFAULT 0,
                    cap_commission INTEGER,
                    cap_discount INTEGER,
                    personal_discount INTEGER,
                    panel_analytics INTEGER,
                    panel_discounts INTEGER,
                    accepts_new INTEGER,
                    allowed_product_ids TEXT,
                    default_panel_id INTEGER
                );

                CREATE TABLE IF NOT EXISTS reseller_tier_qty_discounts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tier_code TEXT NOT NULL,
                    min_qty INTEGER NOT NULL,
                    discount_percent INTEGER NOT NULL,
                    UNIQUE (tier_code, min_qty)
                );

                CREATE TABLE IF NOT EXISTS reseller_tier_requests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    tier_code TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    reviewed_by INTEGER,
                    reject_reason TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_reseller_tier_requests_user ON reseller_tier_requests(user_id, status);

                CREATE TABLE IF NOT EXISTS reseller_inline_commission_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    owner_reseller_id INTEGER NOT NULL,
                    buyer_id INTEGER NOT NULL,
                    paid_amount INTEGER NOT NULL,
                    commission_amount INTEGER NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_reseller_inline_commission_owner ON reseller_inline_commission_log(owner_reseller_id);

                -- ===================== پنل مدیریت وب مستقل (خارج از تلگرام) =====================
                CREATE TABLE IF NOT EXISTS web_admins (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'admin',
                    is_active INTEGER DEFAULT 1,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    last_login TEXT,
                    language_code TEXT DEFAULT 'fa',
                    totp_secret TEXT,
                    totp_enabled INTEGER DEFAULT 0,
                    totp_backup_codes TEXT,
                    totp_last_step INTEGER DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_web_admins_username ON web_admins(username);

                CREATE TABLE IF NOT EXISTS payment_webhook_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    gateway TEXT NOT NULL,        -- 'plisio' / 'abangateway' / 'blupal' / 'custom:<gateway_key>'
                    txn_id TEXT,
                    verified INTEGER DEFAULT 0,   -- آیا امضا/اعتبارسنجی تایید شد؟
                    status TEXT,                  -- وضعیتی که کال‌بک اعلام کرده (completed/pending/...)
                    error TEXT,                   -- در صورت رد شدن یا خطا، دلیل
                    raw_body TEXT,                -- بدنه‌ی خام کال‌بک (برای دیباگ)
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE INDEX IF NOT EXISTS idx_webhook_logs_created ON payment_webhook_logs(created_at);

                CREATE TABLE IF NOT EXISTS web_push_subscriptions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    admin_id INTEGER NOT NULL,
                    endpoint TEXT UNIQUE NOT NULL,
                    p256dh TEXT NOT NULL,
                    auth TEXT NOT NULL,
                    user_agent TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_push_subs_admin ON web_push_subscriptions(admin_id);

                -- ===================== اپ موبایل مدیریت (Personal Access Token + FCM) =====================
                CREATE TABLE IF NOT EXISTS mobile_app_tokens (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    admin_id INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    token_hash TEXT UNIQUE NOT NULL,
                    token_prefix TEXT NOT NULL,
                    scope TEXT NOT NULL DEFAULT 'read,users,orders',
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    last_used_at TEXT,
                    revoked_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_mobile_tokens_hash ON mobile_app_tokens(token_hash);
                CREATE INDEX IF NOT EXISTS idx_mobile_tokens_admin ON mobile_app_tokens(admin_id);

                CREATE TABLE IF NOT EXISTS mobile_fcm_tokens (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    admin_id INTEGER NOT NULL,
                    mobile_token_id INTEGER,
                    fcm_token TEXT UNIQUE NOT NULL,
                    device_label TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_fcm_tokens_admin ON mobile_fcm_tokens(admin_id);

                CREATE TABLE IF NOT EXISTS temp_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id INTEGER NOT NULL,
                    message_id INTEGER NOT NULL,
                    delete_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_temp_messages_delete_at ON temp_messages(delete_at);

                CREATE TABLE IF NOT EXISTS broadcast_pins (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    batch INTEGER NOT NULL,
                    chat_id INTEGER NOT NULL,
                    message_id INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_broadcast_pins_batch ON broadcast_pins(batch);
                """
            )

            from i18n import LANGUAGE_CATALOG
            for _code, _meta in LANGUAGE_CATALOG.items():
                c.execute(
                    "INSERT OR IGNORE INTO languages (code,name,native_name,flag,rtl,enabled,generated) VALUES (?,?,?,?,?,?,?)",
                    (_code, _meta["name"], _meta["native_name"], _meta["flag"], int(_meta["rtl"]), 1 if _code in ("fa", "en") else 0, 1 if _code in ("fa", "en") else 0),
                )

            c.execute("INSERT OR IGNORE INTO admins (telegram_id) VALUES (?)", (owner_id,))

            for k, v in DEFAULT_SETTINGS.items():
                c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v))

            self._migrate_columns(conn)

            c.execute("CREATE TABLE IF NOT EXISTS cart_items (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                      "user_id INTEGER NOT NULL, product_id INTEGER NOT NULL, quantity INTEGER NOT NULL, "
                      "UNIQUE(user_id, product_id))")
            c.execute("CREATE TABLE IF NOT EXISTS order_cart_items (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                      "order_id INTEGER NOT NULL, product_id INTEGER NOT NULL, quantity INTEGER NOT NULL, "
                      "base_price INTEGER NOT NULL, tier_discount INTEGER NOT NULL DEFAULT 0, "
                      "discount_amount INTEGER NOT NULL DEFAULT 0, user_limit INTEGER)")
            for table, column, ddl in (("cart_items", "config_name", "TEXT"), ("cart_items", "users", "INTEGER"),
                                       ("order_cart_items", "config_name", "TEXT")):
                if not self._column_exists(conn, table, column):
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
            from .purchase_intents import SCHEMA as INTENT_SCHEMA
            for statement in INTENT_SCHEMA:
                c.execute(statement)

            # Keep a manifest row for every known language. The manifest is the
            # versioned source-of-truth for automatic translation synchronization.
            for _code in LANGUAGE_CATALOG:
                c.execute(
                    "INSERT OR IGNORE INTO translation_manifests(language_code) VALUES (?)",
                    (_code,),
                )

            # رفع باگ: این ایندکس قبلا داخل executescript بالا بود، اما روی
            # دیتابیس‌های قدیمی (قبل از اضافه‌شدن ستون owner_reseller_id) جدول
            # users از قبل وجود داشت، پس CREATE TABLE IF NOT EXISTS کاری نمی‌کرد
            # و ساخت این ایندکس با OperationalError: no such column می‌شکست -
            # قبل از این‌که _migrate_columns اصلا فرصت اضافه‌کردن ستون را پیدا کند.
            # حالا بعد از migrate_columns ساخته می‌شود که ستون تضمینا موجود است.
            c.execute("CREATE INDEX IF NOT EXISTS idx_users_owner_reseller_id ON users(owner_reseller_id)")

            c.execute(
                "CREATE TABLE IF NOT EXISTS wallet_transactions ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, delta INTEGER NOT NULL, "
                "balance_before INTEGER NOT NULL, balance_after INTEGER NOT NULL, kind TEXT, note TEXT, "
                "created_at TEXT DEFAULT CURRENT_TIMESTAMP)"
            )
            c.execute("CREATE INDEX IF NOT EXISTS idx_wallet_transactions_user ON wallet_transactions(user_id, id)")
            c.execute(
                "CREATE TABLE IF NOT EXISTS wallet_tx_label (user_id INTEGER PRIMARY KEY, kind TEXT, note TEXT)"
            )
            c.execute(
                "CREATE TABLE IF NOT EXISTS coin_batches (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, "
                "amount INTEGER NOT NULL, remaining INTEGER NOT NULL, created_at TEXT NOT NULL, expires_at TEXT)"
            )
            c.execute("CREATE INDEX IF NOT EXISTS idx_coin_batches_user ON coin_batches(user_id, remaining)")
            c.execute(
                "CREATE TABLE IF NOT EXISTS coin_wallet_credits (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, "
                "amount INTEGER NOT NULL, remaining INTEGER NOT NULL, tx_id INTEGER NOT NULL, created_at TEXT NOT NULL, expires_at TEXT)"
            )
            c.execute("CREATE INDEX IF NOT EXISTS idx_coin_wallet_credits_user ON coin_wallet_credits(user_id, remaining)")
            c.execute(
                "CREATE TRIGGER IF NOT EXISTS trg_wallet_transactions AFTER UPDATE OF referral_credit ON users "
                "WHEN COALESCE(OLD.referral_credit,0) <> COALESCE(NEW.referral_credit,0) BEGIN "
                "INSERT INTO wallet_transactions (user_id, delta, balance_before, balance_after, kind, note) "
                "VALUES (NEW.telegram_id, COALESCE(NEW.referral_credit,0) - COALESCE(OLD.referral_credit,0), "
                "COALESCE(OLD.referral_credit,0), COALESCE(NEW.referral_credit,0), "
                "(SELECT kind FROM wallet_tx_label WHERE user_id=NEW.telegram_id), "
                "(SELECT note FROM wallet_tx_label WHERE user_id=NEW.telegram_id)); END"
            )

            self._seed_default_custom_config_product(conn)
            self._seed_default_test_config_plan(conn)
            self._seed_wheel_prizes(conn)
            self._seed_default_reseller_tiers(conn)
            self._backfill_renewal_tier_discount_v1(conn)
            self._backfill_commission_enabled_v1(conn)

            # رفع باگ: این فایل دیتابیس ممکن است از یک بات نمایندگیِ حذف‌شده‌ی قبلی
            # باقی مانده باشد (مثلاً ادمین موقع حذف نماینده گزینه‌ی «پاک نشود» را
            # زده، و یک نماینده‌ی تازه بعداً با همان یوزرنیم بات ثبت‌نام کرده - چون
            # مسیر فایل فقط از روی یوزرنیم بات ساخته می‌شود). قبلاً چون همه‌جا از
            # CREATE TABLE IF NOT EXISTS استفاده شده، owner قدیمی در admins دست‌نخورده‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
            # می‌ماند و INSERT OR IGNORE بالا owner جدید را فقط *اضافه* می‌کند - نتیجه
            # دو ردیف با role='owner' بود و get_owner_telegram_id() (که LIMIT 1 می‌زند)
            # می‌توانست owner قدیمی و غلط را برگرداند، یعنی کل اعتبار حجمی/تشخیص
            # مالکیت این بات نماینده به فرد اشتباه (نماینده‌ی حذف‌شده‌ی قبلی) می‌رفت.
            # این چک باید بعد از _migrate_columns باشد چون ستون role در نصب‌های
            # خیلی قدیمی/دیتابیس تازه‌ساز با ALTER TABLE همان‌جا اضافه می‌شود، نه در
            # CREATE TABLE بالا. اگر owner ثبت‌شده‌ی فعلی با owner_id تازه فرق دارد،
            # یعنی این قطعاً داده‌ی یک نصب/مالک دیگر است - جدول admins برای این
            # instance از صفر ساخته می‌شود تا مالکیت همیشه بدون ابهام مشخص باشد
            # (نگه‌داشتن کاربران/سفارش‌های قدیمی به‌عنوان «پشتیبان» به‌عهده‌ی خودِ
            # فایل دیتابیس است، نه این تابع).
            existing_owner = conn.execute(
                "SELECT telegram_id FROM admins WHERE role='owner' LIMIT 1"
            ).fetchone()
            if existing_owner and existing_owner["telegram_id"] != owner_id:
                logger.warning(
                    "init_db: owner قدیمی (%s) این دیتابیس با owner تازه (%s) فرق دارد؛ "
                    "احتمالاً فایل از یک نماینده‌ی حذف‌شده‌ی قبلی باقی مانده - جدول admins بازسازی می‌شود.",
                    existing_owner["telegram_id"], owner_id,
                )
                conn.execute("DELETE FROM admins")
                conn.execute("INSERT INTO admins (telegram_id) VALUES (?)", (owner_id,))

            # اطمینان از این‌که همیشه مالک اصلی (از env) نقش «owner» را داشته باشد،
            # چه در نصب تازه و چه در ارتقای نصب‌های قدیمی‌تر که این ستون را نداشتند.
            conn.execute("UPDATE admins SET role='owner' WHERE telegram_id=?", (owner_id,))

                # مهاجرت زبان کاربران برای نصب‌های قدیمی.
        try:
            conn.execute("ALTER TABLE users ADD COLUMN language_code TEXT DEFAULT 'fa'")
        except sqlite3.OperationalError as exc:
            if "duplicate column name" not in str(exc).lower():
                raise
        conn.execute("UPDATE users SET language_code='fa' WHERE language_code IS NULL OR language_code=''")

        # آیا کاربر خودش زبان را انتخاب کرده؟ برای کاربران قبل از این مهاجرت
        # (که قبلاً وارد بات شده‌اند) روی ۱ گذاشته می‌شود تا دوباره سوال نشوند؛
        # فقط کاربران تازه (پیش‌فرض ۰) در /start اول زبان را می‌پرسند.
        try:
            conn.execute("ALTER TABLE users ADD COLUMN language_selected INTEGER DEFAULT 0")
            conn.execute("UPDATE users SET language_selected=1")
        except sqlite3.OperationalError as exc:
            if "duplicate column name" not in str(exc).lower():
                raise

        # پرچم «کارت ثبت‌نام به تاپیک گزارش ارسال شده». کاربران فعلی روی ۱ گذاشته
        # می‌شوند تا کارت ثبت‌نام قدیمی‌ها دوباره ارسال نشود؛ فقط کاربران تازه (۰).
        try:
            conn.execute("ALTER TABLE users ADD COLUMN signup_reported INTEGER DEFAULT 0")
            conn.execute("UPDATE users SET signup_reported=1")
        except sqlite3.OperationalError as exc:
            if "duplicate column name" not in str(exc).lower():
                raise

# هم‌گام‌سازی محدودیت کاربر محصولات با Capability واقعی پنل‌ها.
        # این مرحله بعد از commit شدن schema اجرا می‌شود تا lock بازگشتی روی _get_conn نداشته باشیم.
        try:
            repaired = self.repair_product_capabilities()
            if repaired:
                logger.info("%d product user-limit records repaired against panel capabilities", repaired)
        except Exception:
            logger.exception("ترمیم محدودیت کاربر محصولات ناموفق بود")

        # قابلیت ۵۰: هر بار این نمونه از بات بالا می‌آید، کد را برای فراخوانی‌های
        # get_text(...) اسکن می‌کند تا متن‌های جدید خودکار در پنل وب ظاهر شوند
        # (نگاه کن: text_scanner.py، _sync_text_registry).
        self._sync_text_registry()

        # صف هدیه باید بعد از هر ری‌استارت خودکار ادامه پیدا کند. worker خودش
        # فقط یک نمونه برای هر فایل DB اجرا می‌کند.
        try:
            from bulk_gifts import ensure_worker
            ensure_worker(self)
        except Exception:
            logger.exception("شروع worker هدیه‌ی گروهی ناموفق بود")

    # جدول‌هایی که «داده‌ی فروشگاه» این نمونه‌ی بات محسوب می‌شوند و در factory
    # reset کامل پاک می‌شوند. reseller_bots و pending_db_purges عمداً اینجا
    # نیستند: این‌ها ثبت بات‌های زیرمجموعه/صف حذف فایل هستند، نه داده‌ی خودِ
    # این بات، و factory reset یک بات نباید بات‌های نماینده‌ی دیگرش را قطع کند.
    FACTORY_RESET_TABLES = (
        "users", "categories", "products", "configs", "config_activity", "test_configs",
        "test_config_plans", "wheel_prizes", "orders", "discount_codes", "discount_redemptions", "wallet_topups",
        "crypto_invoices", "support_messages", "support_conversations", "welcome_gift_queue", "welcome_gift_options", "welcome_gift_resends",
        "admin_presence", "tickets", "ticket_messages", "ticket_departments", "ticket_department_admins", "admin_logs",
        "abangateway_invoices", "blupal_invoices", "noapay_invoices", "extra_gateway_invoices", "custom_gateways", "custom_gateway_invoices",
        "card_to_card_cards", "card_to_card_invoices", "payment_cards", "payment_card_assignments", "quota_enforcement_state", "quota_pool_members", "quota_pool_adjustments",
        "usage_snapshots", "ssh_accounts", "ssh_nodes", "quota_pools",
        "panel_servers", "panel_health", "panel_health_events", "report_topics", "report_topic_stats",
        "custom_config_pricing_tiers", "custom_config_products",
        "custom_config_product_pricing_tiers", "custom_configs",
        "custom_config_history", "location_change_log", "bulk_gift_jobs", "bulk_gift_items", "bulk_batches", "bulk_batch_items", "price_change_log", "lottery_log", "reseller_credit_log", "wallet_transactions", "wallet_tx_label", "coin_batches", "coin_wallet_credits", "reseller_requests",
        "reseller_product_credit", "reseller_inline_commission_log", "reseller_tiers",
        "reseller_tier_qty_discounts", "reseller_tier_requests", "membership_events", "membership_stops",
        "payment_webhook_logs", "web_push_subscriptions", "temp_messages", "broadcast_pins", "order_surveys", "channel_posts", "channel_post_clicks",
        "referral_fraud_flags",
        "settings",
    )


    def factory_reset(self, owner_id: int = None):
        """بازگشت این نمونه از دیتابیس (بات اصلی یا یک بات نمایندگی) به وضعیت
        روز اول نصب: تمام داده‌ی فروشگاه (کاربران، سفارش‌ها، محصولات، کیف پول،
        تیکت‌ها، تنظیمات و ...) پاک می‌شود. فقط خودِ صاحب این نمونه در جدول
        admins/web_admins نگه داشته می‌شود تا بعد از ریست قفل نشود؛ بقیه‌ی
        ادمین‌ها/کاربران پنل حذف می‌شوند چون در روز اول نصب وجود نداشتند.
        بات‌های نماینده‌ی این بات (در صورت وجود) دست‌نخورده باقی می‌مانند.
        اگر owner_id داده نشود، از همان ردیف role='owner' موجود در admins
        همین دیتابیس خوانده می‌شود (هر نمونه از قبل دقیقاً یک owner دارد)."""
        with self._get_conn() as conn:
            c = conn.cursor()
            if owner_id is None:
                row = c.execute("SELECT telegram_id FROM admins WHERE role='owner' LIMIT 1").fetchone()
                if not row:
                    raise ValueError("این دیتابیس هیچ owner ثبت‌شده‌ای ندارد؛ factory_reset ناممکن است.")
                owner_id = row["telegram_id"]
            c.execute("PRAGMA foreign_keys = OFF")
            for table in self.FACTORY_RESET_TABLES:
                if table not in self.FACTORY_RESET_TABLES:
                    raise ValueError(f"factory_reset: جدول نامعتبر {table!r}")
                c.execute(f"DELETE FROM {table}")  # table از FACTORY_RESET_TABLES (whitelist داخلی)
            c.execute("DELETE FROM admins WHERE telegram_id != ?", (owner_id,))
            c.execute("DELETE FROM web_admins WHERE role != 'owner'")
            c.execute("PRAGMA foreign_keys = ON")

            c.execute("INSERT OR IGNORE INTO admins (telegram_id) VALUES (?)", (owner_id,))
            c.execute("UPDATE admins SET role='owner' WHERE telegram_id=?", (owner_id,))
            for k, v in DEFAULT_SETTINGS.items():
                c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v))

            self._seed_default_custom_config_product(conn)
            self._seed_default_test_config_plan(conn)
            self._seed_wheel_prizes(conn)
            self._seed_default_reseller_tiers(conn)

        self._settings_cache = None
        self._admin_cache = None


    def _column_exists(self, conn, table: str, column: str) -> bool:
        cols = [r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
        return column in cols


    TEST_PLAN_PRODUCT_COLUMNS = (
        ("provision_ssh_node_id", "INTEGER"),
        ("provision_ssh_protocol", "TEXT DEFAULT 'ssh'"),
        ("provision_target_config", "TEXT"),
        ("base_users", "INTEGER DEFAULT 0"),
        ("extra_user_price", "INTEGER DEFAULT 0"),
        ("max_users", "INTEGER DEFAULT 0"),
        ("emoji", "TEXT"),
        ("btn_style", "TEXT DEFAULT ''"),
    )

    def _migrate_test_config_plans(self, conn):
        if not self._column_exists(conn, "test_config_plans", "id"):
            return
        info = {r["name"]: r for r in conn.execute("PRAGMA table_info(test_config_plans)").fetchall()}
        if info["panel_server_id"]["notnull"]:
            old_cols = ["id", "name", "name_prefix", "panel_server_id", "volume_mb", "duration_hours",
                        "is_active", "sort_order", "created_at"]
            conn.execute("DROP TABLE IF EXISTS test_config_plans_new")
            conn.execute(
                "CREATE TABLE test_config_plans_new ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, "
                "name_prefix TEXT NOT NULL DEFAULT 'test', "
                "panel_server_id INTEGER REFERENCES panel_servers(id), "
                "volume_mb INTEGER NOT NULL DEFAULT 1024, duration_hours INTEGER NOT NULL DEFAULT 24, "
                "is_active INTEGER DEFAULT 1, sort_order INTEGER DEFAULT 0, "
                "created_at TEXT DEFAULT CURRENT_TIMESTAMP, "
                "provision_ssh_node_id INTEGER, provision_ssh_protocol TEXT DEFAULT 'ssh', "
                "provision_target_config TEXT, base_users INTEGER DEFAULT 0, "
                "extra_user_price INTEGER DEFAULT 0, max_users INTEGER DEFAULT 0, emoji TEXT, btn_style TEXT DEFAULT '')"
            )
            cols = ", ".join(old_cols)
            conn.execute(f"INSERT INTO test_config_plans_new ({cols}) SELECT {cols} FROM test_config_plans")
            conn.execute("DROP TABLE test_config_plans")
            conn.execute("ALTER TABLE test_config_plans_new RENAME TO test_config_plans")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_test_plans_active ON test_config_plans(is_active)")
            return
        for col, ddl in self.TEST_PLAN_PRODUCT_COLUMNS:
            if col not in info:
                conn.execute(f"ALTER TABLE test_config_plans ADD COLUMN {col} {ddl}")

    def _migrate_columns(self, conn):
        self._migrate_test_config_plans(conn)
        if self._column_exists(conn, "ticket_departments", "id") and not self._column_exists(conn, "ticket_departments", "emoji"):
            conn.execute("ALTER TABLE ticket_departments ADD COLUMN emoji TEXT NOT NULL DEFAULT ''")
        if self._column_exists(conn, "ticket_departments", "id") and not self._column_exists(conn, "ticket_departments", "button_color"):
            conn.execute("ALTER TABLE ticket_departments ADD COLUMN button_color TEXT NOT NULL DEFAULT ''")
        if self._column_exists(conn, "scheduled_broadcasts", "id"):
            for _col, _ddl in (("source_chat_id", "INTEGER"), ("source_message_id", "INTEGER"), ("source_message_ids", "TEXT NOT NULL DEFAULT ''"), ("target", "TEXT NOT NULL DEFAULT 'all'")):
                if not self._column_exists(conn, "scheduled_broadcasts", _col):
                    conn.execute(f"ALTER TABLE scheduled_broadcasts ADD COLUMN {_col} {_ddl}")
        # Optional descriptive/media fields; additive so existing customer databases remain intact.
        for _table, _column, _ddl in (
            ("categories", "description", "TEXT NOT NULL DEFAULT ''"),
            ("categories", "description_media", "TEXT NOT NULL DEFAULT ''"),
            ("payment_cards", "photo_file_id", "TEXT"),
            ("payment_cards", "description_template", "TEXT NOT NULL DEFAULT ''"),
            ("card_to_card_cards", "photo_file_id", "TEXT"),
            ("card_to_card_cards", "description_template", "TEXT NOT NULL DEFAULT ''"),
        ):
            if self._column_exists(conn, _table, "id") and not self._column_exists(conn, _table, _column):
                conn.execute(f"ALTER TABLE {_table} ADD COLUMN {_column} {_ddl}")
        if self._column_exists(conn, "product_extra_targets", "id") and not self._column_exists(conn, "product_extra_targets", "target_config"):
            conn.execute("ALTER TABLE product_extra_targets ADD COLUMN target_config TEXT")

        if self._column_exists(conn, "config_panel_links", "id") and not self._column_exists(conn, "config_panel_links", "target_config"):
            conn.execute("ALTER TABLE config_panel_links ADD COLUMN target_config TEXT")

        if self._column_exists(conn, "ssh_accounts", "id") and not self._column_exists(conn, "ssh_accounts", "credential_enc"):
            conn.execute("ALTER TABLE ssh_accounts ADD COLUMN credential_enc TEXT")
        if self._column_exists(conn, "ssh_accounts", "id") and not self._column_exists(conn, "ssh_accounts", "custom_config_id"):
            conn.execute("ALTER TABLE ssh_accounts ADD COLUMN custom_config_id INTEGER")
        if self._column_exists(conn, "ssh_accounts", "id") and not self._column_exists(conn, "ssh_accounts", "protocol"):
            conn.execute("ALTER TABLE ssh_accounts ADD COLUMN protocol TEXT NOT NULL DEFAULT 'ssh'")
        if self._column_exists(conn, "ssh_accounts", "id") and not self._column_exists(conn, "ssh_accounts", "node_subscription_id"):
            conn.execute("ALTER TABLE ssh_accounts ADD COLUMN node_subscription_id INTEGER")
        conn.execute("CREATE TABLE IF NOT EXISTS node_subscriptions (id INTEGER PRIMARY KEY AUTOINCREMENT, token TEXT UNIQUE, user_id INTEGER NOT NULL, order_id INTEGER, product_id INTEGER, quota_pool_id INTEGER, display_name TEXT NOT NULL DEFAULT '', volume_gb REAL NOT NULL DEFAULT 0, duration_days REAL NOT NULL DEFAULT 0, expires_at TEXT, status TEXT NOT NULL DEFAULT 'active', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_node_subscriptions_user ON node_subscriptions(user_id,status)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_node_subscriptions_pool ON node_subscriptions(quota_pool_id)")

        for _column, _ddl in (("name_template", "TEXT NOT NULL DEFAULT ''"), ("name_start", "INTEGER NOT NULL DEFAULT 1")):
            if self._column_exists(conn, "bulk_batches", "id") and not self._column_exists(conn, "bulk_batches", _column):
                conn.execute(f"ALTER TABLE bulk_batches ADD COLUMN {_column} {_ddl}")

        # Additive migration for unified quota counter epochs. Older DBs stored
        # only the provider's raw used_bytes, which could move backwards after a panel reset.
        if not self._column_exists(conn, "usage_snapshots", "source_used_bytes"):
            conn.execute("ALTER TABLE usage_snapshots ADD COLUMN source_used_bytes INTEGER NOT NULL DEFAULT 0")
            conn.execute("UPDATE usage_snapshots SET source_used_bytes=used_bytes")
        if not self._column_exists(conn, "usage_snapshots", "counter_offset_bytes"):
            conn.execute("ALTER TABLE usage_snapshots ADD COLUMN counter_offset_bytes INTEGER NOT NULL DEFAULT 0")

        conn.execute("""CREATE TABLE IF NOT EXISTS translation_manifests (
            language_code TEXT PRIMARY KEY, catalog_version TEXT NOT NULL DEFAULT '',
            source_count INTEGER NOT NULL DEFAULT 0, translated_count INTEGER NOT NULL DEFAULT 0,
            missing_count INTEGER NOT NULL DEFAULT 0, obsolete_count INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'pending', last_sync_at TEXT, last_error TEXT,
            FOREIGN KEY(language_code) REFERENCES languages(code) ON DELETE CASCADE
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS translation_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT, language_code TEXT NOT NULL,
            catalog_version TEXT NOT NULL, source_count INTEGER NOT NULL, translated_count INTEGER NOT NULL,
            generated_count INTEGER NOT NULL DEFAULT 0, obsolete_count INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(language_code) REFERENCES languages(code) ON DELETE CASCADE
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_translation_history_lang ON translation_history(language_code, id)")

        # تشخیص رسید جعلی/تکراری با هوش مصنوعی (receipt_ai_check.py): هش هر
        # رسید ارسالی (order یا topup) ذخیره می‌شود تا اگر همان عکس دوباره
        # برای سفارش دیگری ارسال شد - بدون نیاز به هیچ فراخوانی AI - فوراً
        # به‌عنوان رسید تکراری پرچم بخورد.
        conn.execute("""CREATE TABLE IF NOT EXISTS receipt_hashes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            file_hash TEXT NOT NULL,
            ref_kind TEXT NOT NULL,
            ref_id INTEGER NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_receipt_hashes_hash ON receipt_hashes(file_hash)")
        conn.execute("""CREATE TABLE IF NOT EXISTS receipt_ai_feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ref_kind TEXT NOT NULL,
            ref_id INTEGER NOT NULL,
            user_id INTEGER,
            votes_json TEXT,
            fields_json TEXT,
            bank_key TEXT,
            ref_number TEXT,
            risk_score INTEGER DEFAULT 0,
            weighted_score REAL DEFAULT 0,
            auto_rejected INTEGER DEFAULT 0,
            final_decision TEXT,
            decided_at TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(ref_kind, ref_id)
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_receipt_ai_feedback_decision ON receipt_ai_feedback(final_decision)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_receipt_ai_feedback_bank ON receipt_ai_feedback(bank_key, final_decision)")
        # Translation health/recovery state. These columns are additive so
        # existing installations keep their language data untouched.
        for _col, _typ in [
            ("translation_auto_quarantined", "INTEGER NOT NULL DEFAULT 0"),
            ("translation_retry_count", "INTEGER NOT NULL DEFAULT 0"),
            ("translation_last_failure", "TEXT"),
        ]:
            if not self._column_exists(conn, "languages", _col):
                conn.execute(f"ALTER TABLE languages ADD COLUMN {_col} {_typ}")

        migrations = [
            ("receipt_hashes", "ref_number", "TEXT"),
            ("receipt_hashes", "phash", "TEXT"),
            ("receipt_hashes", "bank_key", "TEXT"),
            ("tutorial_steps", "document_file_id", "TEXT"),
            ("tutorial_steps", "document_name", "TEXT"),
            ("users", "referred_by", "INTEGER"),
            ("users", "owner_reseller_id", "INTEGER"),
            ("users", "inline_reseller_enabled", "INTEGER DEFAULT 0"),
            ("users", "inline_reseller_commission_percent", "INTEGER"),
            ("users", "reseller_discount_percent", "INTEGER"),
            ("users", "reseller_discount_percent_prev", "INTEGER"),
            ("users", "reseller_supply_model", "TEXT DEFAULT 'volume_credit'"),
            ("users", "fixed_product_main_id", "INTEGER"),
            ("users", "referral_credit", "INTEGER DEFAULT 0"),
            ("users", "credit_limit", "INTEGER DEFAULT 0"),
            ("users", "referral_first_purchase_rewarded", "INTEGER DEFAULT 0"),
            ("users", "referral_renewal_rewarded_count", "INTEGER DEFAULT 0"),
            ("users", "referral_topup_rewarded_count", "INTEGER DEFAULT 0"),
            ("users", "referral_invite_bonus_given", "INTEGER DEFAULT 0"),
            ("users", "referral_free_config_given", "INTEGER DEFAULT 0"),
            ("users", "referral_fraud_suspended", "INTEGER DEFAULT 0"),
            ("users", "signup_gift_given", "INTEGER DEFAULT 0"),
            ("users", "score", "INTEGER DEFAULT 0"),
            ("users", "coin_mode", "TEXT DEFAULT 'wallet'"),
            ("users", "coin_credit_synced_tx", "INTEGER DEFAULT 0"),
            ("panel_health", "last_alert", "TEXT"),
            ("orders", "status", "TEXT DEFAULT 'pending'"),
            ("orders", "base_price", "INTEGER"),
            ("orders", "wallet_used", "INTEGER DEFAULT 0"),
            ("orders", "discount_code_id", "INTEGER"),
            ("orders", "discount_amount", "INTEGER DEFAULT 0"),
            ("orders", "final_price", "INTEGER"),
            ("orders", "cashback_paid", "INTEGER DEFAULT 0"),
            ("orders", "cashback_amount", "INTEGER DEFAULT 0"),
            ("orders", "cashback_type", "TEXT"),
            ("orders", "receipt_type", "TEXT DEFAULT 'photo'"),
            ("wallet_topups", "receipt_type", "TEXT DEFAULT 'photo'"),
            ("wallet_topups", "cashback_paid", "INTEGER DEFAULT 0"),
            ("wallet_topups", "cashback_amount", "INTEGER DEFAULT 0"),
            ("wallet_topups", "referral_reward_amount", "INTEGER DEFAULT 0"),
            ("wallet_topups", "referral_reward_to", "INTEGER"),
            ("users", "last_wheel_spin_at", "TEXT"),
            ("discount_codes", "expires_at", "TEXT"),
            ("discount_codes", "source", "TEXT"),
            ("discount_codes", "min_purchase", "INTEGER"),
            ("discount_codes", "max_purchase", "INTEGER"),
            ("discount_codes", "product_id", "INTEGER"),
            ("discount_codes", "category_id", "INTEGER"),
            ("discount_codes", "per_user_limit", "INTEGER"),
            ("discount_codes", "first_purchase_only", "INTEGER DEFAULT 0"),
            ("discount_codes", "audience", "TEXT DEFAULT 'all'"),
            ("discount_codes", "max_discount_amount", "INTEGER"),
            ("discount_codes", "product_ids", "TEXT"),
            ("discount_codes", "auto_disabled", "INTEGER DEFAULT 0"),
            ("products", "duration_days", "INTEGER DEFAULT 30"),
            ("products", "refund_policy", "TEXT"),
            ("custom_configs", "refund_policy", "TEXT"),
            ("node_subscriptions", "refund_policy", "TEXT"),
            ("ssh_accounts", "delete_pending", "INTEGER DEFAULT 0"),
            ("users", "test_limit_override", "INTEGER"),
            ("welcome_gift_queue", "result_json", "TEXT"),
            ("welcome_gift_queue", "option_id", "INTEGER"),
            ("welcome_gift_options", "emoji", "TEXT"),
            ("welcome_gift_options", "btn_style", "TEXT DEFAULT ''"),
            ("products", "is_hidden", "INTEGER DEFAULT 0"),
            ("products", "btn_style", "TEXT DEFAULT ''"),
            ("products", "product_kind", "TEXT DEFAULT 'config'"),
            ("configs", "panel_url", "TEXT"),
            ("configs", "panel_user", "TEXT"),
            ("configs", "panel_pass", "TEXT"),
            ("configs", "panel_info", "TEXT"),
            ("categories", "parent_id", "INTEGER"),
            ("categories", "emoji", "TEXT"),
            ("categories", "product_emoji", "TEXT"),
            ("categories", "button_color", "TEXT"),
            ("panel_servers", "panel_category_id", "INTEGER"),
            ("configs", "expires_at", "TEXT"),
            ("configs", "renewal_reminder_sent", "INTEGER DEFAULT 0"),
            ("configs", "volume_reminder_sent", "INTEGER DEFAULT 0"),
            ("products", "low_stock_alert_sent", "INTEGER DEFAULT 0"),
            ("admins", "role", "TEXT DEFAULT 'admin'"),
            ("mobile_app_tokens", "scope", "TEXT NOT NULL DEFAULT 'read,users,orders'"),
            ("support_messages", "is_read_by_admin", "INTEGER DEFAULT 0"),
            ("tickets", "claimed_by", "INTEGER"),
            ("channel_posts", "scheduled_at", "TEXT"),
            ("channel_posts", "kind", "TEXT DEFAULT 'post'"),
            ("channel_posts", "poll_json", "TEXT"),
            ("tickets", "department_id", "INTEGER"),
            # اولویت (low|medium|high) و اشاره به یکی از سرویس‌های خریداری‌شده‌ی کاربر
            # برای تیکت و چت زنده + وضعیت باز/بسته‌ی چت زنده
            ("tickets", "priority", "TEXT DEFAULT 'medium'"),
            ("tickets", "ref_kind", "TEXT"),
            ("tickets", "ref_id", "INTEGER"),
            ("tickets", "ref_label", "TEXT"),
            ("support_conversations", "status", "TEXT DEFAULT 'open'"),
            ("support_conversations", "priority", "TEXT DEFAULT 'medium'"),
            ("support_conversations", "ref_kind", "TEXT"),
            ("support_conversations", "ref_id", "INTEGER"),
            ("support_conversations", "ref_label", "TEXT"),
            ("support_conversations", "closed_at", "TEXT"),
            ("orders", "quantity", "INTEGER DEFAULT 1"),
            ("orders", "config_name", "TEXT"),
            ("configs", "order_id", "INTEGER"),
            ("reseller_bots", "link_slug", "TEXT"),
            ("reseller_bots", "web_panel_enabled", "INTEGER DEFAULT 0"),
            ("reseller_bots", "web_panel_setup_token", "TEXT"),
            ("reseller_bots", "web_panel_setup_token_created_at", "TEXT"),
            ("reseller_bots", "has_live_bot", "INTEGER DEFAULT 1"),
            ("reseller_bots", "miniapp_enabled", "INTEGER DEFAULT 1"),
            ("crypto_invoices", "expires_at", "TEXT"),
            # ساخت کانفیگ شخصی: سفارش‌های این نوع از همان جدول orders رد می‌شوند
            # (تا کارت‌به‌کارت/کیف‌پول/کریپتو بدون تغییر کار کنند) و product_id
            # برایشان 0 (سنتینل، بدون FK) ذخیره می‌شود؛ جزئیات واقعی در ستون‌های زیر است.
            ("orders", "is_custom_config", "INTEGER DEFAULT 0"),
            ("orders", "custom_volume_gb", "INTEGER"),
            ("orders", "custom_username", "TEXT"),
            ("orders", "custom_panel_server_id", "INTEGER"),
            ("panel_servers", "naming_mode", "TEXT DEFAULT ''"),
            ("panel_servers", "naming_prefix", "TEXT DEFAULT ''"),
            ("panel_servers", "naming_suffix", "TEXT DEFAULT ''"),
            ("panel_servers", "naming_counter", "INTEGER DEFAULT 0"),
            ("panel_servers", "dsub_enabled", "INTEGER DEFAULT 1"),
            ("panel_servers", "allow_buy", "INTEGER DEFAULT 1"),
            ("panel_servers", "allow_renew", "INTEGER DEFAULT 1"),
            ("panel_servers", "allow_single_config", "INTEGER DEFAULT 1"),
            ("panel_servers", "dsub_profile_id", "INTEGER"),
            ("panel_servers", "api_key", "TEXT"),
            ("panel_servers", "api_username", "TEXT"),
            ("panel_servers", "api_password", "TEXT"),
            ("panel_servers", "template_username", "TEXT"),
            ("panel_servers", "group_ids", "TEXT"),
            ("panel_servers", "proxy_settings", "TEXT"),
            ("panel_servers", "socks_proxy", "TEXT"),
            ("panel_servers", "used_for_custom_config", "INTEGER DEFAULT 1"),
            ("panel_servers", "used_for_test_config", "INTEGER DEFAULT 0"),
            ("panel_servers", "start_on_first_use", "INTEGER DEFAULT 0"),
            ("panel_servers", "wui_send_zip", "INTEGER DEFAULT 0"),
            ("panel_servers", "max_services", "INTEGER"),
            ("panel_servers", "transfer_price", "INTEGER DEFAULT 0"),
            ("panel_servers", "allow_transfer_target", "INTEGER DEFAULT 0"),
            ("users", "location_change_count", "INTEGER DEFAULT 0"),
            ("location_change_log", "old_subscription_url", "TEXT"),
            ("panel_servers", "capacity_alert_sent", "INTEGER DEFAULT 0"),
            ("panel_servers", "used_for_reseller", "INTEGER DEFAULT 0"),
            ("panel_servers", "geo_cc", "TEXT"),
            ("panel_servers", "geo_city", "TEXT"),
            ("panel_servers", "geo_city_fa", "TEXT"),
            ("panel_servers", "geo_lat", "REAL"),
            ("panel_servers", "geo_lon", "REAL"),
            ("panel_servers", "geo_manual", "INTEGER DEFAULT 0"),
            ("panel_servers", "xui_inbound_id", "INTEGER"),
            ("panel_servers", "xui_sub_base_url", "TEXT"),
            ("panel_servers", "xui_sub_base_urls", "TEXT"),
            # چند-inbound برای 3X-UI: از این به بعد یک سرور می‌تواند همزمان چند
            # inbound برای ساخت کاربر جدید داشته باشد (JSON array از id ها، مثلاً
            # "[1,2,3]"). ستون قدیمی xui_inbound_id (تک‌مقداری) برای سازگاری با
            # نصب‌های قبلی حذف نشده و به‌عنوان fallback خوانده می‌شود.
            ("panel_servers", "xui_inbound_ids", "TEXT"),
            ("users", "phone_number", "TEXT"),
            ("users", "phone_verified", "INTEGER DEFAULT 0"),
            ("products", "is_auto_provision", "INTEGER DEFAULT 0"),
            ("products", "auto_provision_volume_gb", "INTEGER"),
            ("products", "provision_server_id", "INTEGER"),
            # مقصدهای مستقل هر محصول؛ NULL یعنی استفاده از تنظیمات legacy سرور.
            ("products", "provision_target_config", "TEXT"),
            ("products", "provision_ssh_node_id", "INTEGER"),
            ("products", "provision_ssh_protocol", "TEXT DEFAULT 'ssh'"),
            ("products", "extra_user_price", "INTEGER DEFAULT 0"),
            ("products", "max_users", "INTEGER DEFAULT 0"),
            ("products", "base_users", "INTEGER DEFAULT 0"),
            ("products", "ai_description", "TEXT DEFAULT ''"),
            # متن و استیکر اختصاصی تحویل هر محصول (file_id استیکر تلگرام)؛ خالی = ندارد.
            ("products", "delivery_text", "TEXT DEFAULT ''"),
            ("products", "delivery_sticker", "TEXT DEFAULT ''"),
            # تأخیر (ثانیه، ۰ تا ۶۰) قبل از ارسال متن/استیکر اختصاصی تحویل محصول؛ ۰ = فوری.
            ("products", "delivery_text_delay", "INTEGER DEFAULT 0"),
            # قیمت قبل از تخفیف (فقط نمایشی: خط‌خورده کنار قیمت فعلی). 0 یعنی بدون تخفیف.
            ("products", "compare_price", "INTEGER DEFAULT 0"),
            # محدودیت تخفیف محصول: انقضا (UTC ISO)، سقف تعداد خرید و شمارنده‌ی خریدهای انجام‌شده.
            # هر کدام زودتر برسد تخفیف خودکار تمام می‌شود و قیمت به قیمت اصلی برمی‌گردد.
            ("products", "discount_expires_at", "TEXT"),
            ("products", "discount_max_uses", "INTEGER DEFAULT 0"),
            ("products", "discount_used_count", "INTEGER DEFAULT 0"),
            ("orders", "user_limit", "INTEGER"),
            ("orders", "renewal_user_limit", "INTEGER"),
            # قوانین «تمدید کامل» هر محصول (renewal_rules.py)؛ پیش‌فرض‌ها رفتار قبلی را حفظ می‌کنند.
            ("products", "renew_full_enabled", "INTEGER DEFAULT 1"),
            ("products", "renew_same_type_only", "INTEGER DEFAULT 1"),
            ("products", "renew_reset", "INTEGER DEFAULT 0"),
            ("products", "renew_carry_volume", "INTEGER DEFAULT 1"),
            ("products", "renew_carry_time", "INTEGER DEFAULT 1"),
            # snapshot قوانین انتقال روی سفارش تمدید (NULL = رفتار قدیمی: هر دو منتقل شوند)
            ("orders", "renewal_carry_volume", "INTEGER"),
            ("orders", "renewal_carry_time", "INTEGER"),
            ("custom_configs", "user_limit", "INTEGER"),
            # مقصد اصلی سرویس برای تمدید/ترمیم؛ برای سرویس‌های قدیمی NULL می‌ماند.
            ("custom_configs", "panel_target_config", "TEXT"),
            ("users", "is_reseller", "INTEGER DEFAULT 0"),
            ("users", "reseller_credit_gb", "INTEGER DEFAULT 0"),
            ("custom_configs", "renewal_reminder_sent", "INTEGER DEFAULT 0"),
            ("custom_configs", "volume_reminder_sent", "INTEGER DEFAULT 0"),
            ("custom_configs", "source", "TEXT DEFAULT 'custom_config'"),
            ("custom_configs", "reseller_product_id", "INTEGER"),
            ("custom_configs", "enabled", "INTEGER DEFAULT 1"),
            ("custom_configs", "auto_renew", "INTEGER DEFAULT 0"),
            ("custom_configs", "auto_renew_alert_date", "TEXT"),
            ("custom_configs", "display_name", "TEXT"),
            ("custom_configs", "sub_token", "TEXT"),
            ("custom_configs", "source_product_id", "INTEGER"),
            ("users", "reseller_panel_id", "INTEGER"),
            # نصب‌های قدیمی‌تر ممکن است جدول reseller_requests را قبل از اضافه‌شدن
            # این ستون‌ها ساخته باشند (چون CREATE TABLE IF NOT EXISTS در آن حالت
            # هیچ ستونی اضافه نمی‌کند)؛ برای جلوگیری از خطای «no column named ...»
            # موقع ثبت درخواست نمایندگی، این ستون‌ها را هم مهاجرت می‌کنیم.
            ("reseller_requests", "volume_gb", "INTEGER DEFAULT 0"),
            ("reseller_requests", "tier_code", "TEXT"),
            ("users", "reseller_tier", "TEXT"),
            ("users", "reseller_expires_at", "TEXT"),
            ("users", "reseller_reminder_sent", "TEXT DEFAULT ''"),
            ("reseller_tiers", "membership_fee_toman", "INTEGER NOT NULL DEFAULT 0"),
            ("reseller_tiers", "duration_days", "INTEGER"),
            ("reseller_tiers", "credit_limit_toman", "INTEGER NOT NULL DEFAULT 0"),
            ("reseller_tiers", "cap_commission", "INTEGER"),
            ("reseller_tiers", "cap_discount", "INTEGER"),
            ("reseller_tiers", "personal_discount", "INTEGER"),
            ("reseller_tiers", "panel_analytics", "INTEGER"),
            ("reseller_tiers", "panel_discounts", "INTEGER"),
            ("reseller_tiers", "accepts_new", "INTEGER"),
            ("reseller_tiers", "allowed_product_ids", "TEXT"),
            ("reseller_tiers", "default_panel_id", "INTEGER"),
            ("orders", "tier_discount_amount", "INTEGER DEFAULT 0"),
            ("reseller_requests", "request_text", "TEXT"),
            ("reseller_requests", "status", "TEXT DEFAULT 'pending_review'"),
            ("reseller_requests", "price_toman", "INTEGER"),
            ("reseller_requests", "panel_server_id", "INTEGER"),
            ("reseller_requests", "receipt_file_id", "TEXT"),
            ("reseller_requests", "receipt_type", "TEXT DEFAULT 'photo'"),
            ("reseller_requests", "bot_token", "TEXT"),
            ("reseller_requests", "bot_username", "TEXT"),
            ("reseller_requests", "owner_telegram_id", "INTEGER"),
            ("reseller_requests", "reject_reason", "TEXT"),
            ("reseller_requests", "reviewed_by", "INTEGER"),
            ("reseller_requests", "created_at", "TEXT"),
            ("reseller_requests", "updated_at", "TEXT"),
            ("reseller_requests", "wants_custom_config", "INTEGER DEFAULT 0"),
            ("reseller_requests", "supply_model", "TEXT DEFAULT 'volume_credit'"),
            ("reseller_requests", "supply_product_id", "INTEGER"),
            ("reseller_requests", "supply_qty", "INTEGER"),
            ("reseller_requests", "bot_choice", "TEXT DEFAULT 'dedicated'"),
            ("reseller_requests", "wants_web_panel", "INTEGER DEFAULT 0"),
            ("reseller_requests", "wants_miniapp", "INTEGER DEFAULT 0"),
            ("reseller_requests", "payment_method", "TEXT"),
            ("reseller_requests", "payment_methods", "TEXT"),
            ("reseller_requests", "proposed_percent", "INTEGER"),
            ("reseller_requests", "commission_percent", "INTEGER"),
            ("reseller_requests", "discount_percent", "INTEGER"),
            # دیتابیس‌های قدیمی جدول reseller_tier_requests را بدون متن درخواست ساخته‌اند؛
            # مهاجرت یکپارچه‌ی درخواست‌ها پایین‌تر r.request_text را می‌خواند، پس این ستون
            # باید قبل از اجرای seed/migration اضافه شود.
            ("reseller_tier_requests", "request_text", "TEXT"),
            # رفع باگ: قبلاً وضعیت pending_review در طول کل مراحل «انتخاب پنل» و
            # «تعیین قیمت» ثابت می‌ماند، پس اگر دو ادمین senior هم‌زمان روی یک
            # درخواست کار می‌کردند، هر دو می‌توانستند پنل انتخاب کنند و قیمت
            # بفرستند بدون این‌که از کار همدیگر خبردار شوند (آخری بی‌سروصدا
            # رونویسی می‌کرد). claimed_by یک قفل خوش‌بینانه‌ی ساده است: اولین
            # ادمینی که «تایید و تعیین هزینه» را می‌زند این درخواست را claim
            # می‌کند و تا وقتی قیمت را نهایی نکند یا خودش/ادمین دیگری آن را رد
            # نکند، ادمین دوم پیام «توسط ادمین دیگری در حال بررسی است» می‌بیند.
            ("reseller_requests", "claimed_by", "INTEGER"),
            ("web_admins", "permissions", "TEXT"),
            ("web_admins", "totp_secret", "TEXT"),
            ("web_admins", "totp_enabled", "INTEGER DEFAULT 0"),
            ("web_admins", "totp_backup_codes", "TEXT"),
            ("web_admins", "totp_last_step", "INTEGER DEFAULT 0"),
            ("admin_logs", "record_type", "TEXT"),
            ("admin_logs", "record_id", "TEXT"),
            # حذف کانفیگ/سفارش توسط خود کاربر (از منوی «سفارش‌های من» در بات یا
            # مینی‌اپ)؛ سفارش‌هایی که همه‌ی کانفیگ‌هایشان حذف شده به این صورت از
            # لیست کاربر مخفی می‌شوند ولی برای گزارش‌های ادمین دست‌نخورده می‌مانند.‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
            ("orders", "user_deleted", "INTEGER DEFAULT 0"),
            ("users", "force_join_exempt", "INTEGER DEFAULT 0"),
            ("users", "terms_accepted_at", "TEXT"),
            ("users", "acquisition_source", "TEXT"),
            # محدودسازی روش پرداخت مجاز به ازای هر محصول: JSON آرایه‌ای از
            # کلیدهای روش (مثلاً ["wallet","card"])؛ NULL/خالی یعنی همه‌ی
            # روش‌های پرداخت فعال، برای این محصول هم مجازند (رفتار پیش‌فرض/قدیم).
            ("products", "payment_methods", "TEXT"),
            # حداقل مبلغ واریزی مجاز برای هر درگاه سفارشی/پویا (به تومان).
            ("custom_gateways", "min_amount", "INTEGER DEFAULT 0"),
            # تمدید سرویس از حساب کاربری: مثل is_custom_config از همان جدول orders
            # با product_id=0 سنتینل استفاده می‌کند تا همه‌ی روش‌های پرداخت
            # (کارت/کیف‌پول/کریپتو/آبان‌گیت‌وی/درگاه سفارشی) بدون تغییر کار کنند.
            ("orders", "is_renewal", "INTEGER DEFAULT 0"),
            # خرید «صندوق شانس» مثل یک محصول: از همان جدول orders با product_id=0 سنتینل
            # استفاده می‌کند (مثل تمدید) تا همه‌ی روش‌های پرداخت بدون تغییر کار کنند؛
            # lootbox_type_id به lootbox_types اشاره می‌کند و quantity تعداد صندوق است.
            ("orders", "lootbox_type_id", "INTEGER"),
            # سبد خرید: سفارش مادر (product_id=0) و سفارش‌های تقسیم‌شده از آن
            ("orders", "is_cart", "INTEGER NOT NULL DEFAULT 0"),
            ("orders", "cart_parent_id", "INTEGER"),
            ("orders", "renewal_target_kind", "TEXT"),
            ("orders", "renewal_target_id", "INTEGER"),
            ("orders", "renewal_mode", "TEXT"),
            ("orders", "renewal_add_volume_gb", "INTEGER DEFAULT 0"),
            ("orders", "renewal_add_days", "INTEGER DEFAULT 0"),
            # چندمحصولی‌کردن «ساخت کانفیگ شخصی»: NULL یعنی سفارش/کانفیگ از
            # مسیر سراسری قدیمی ساخته شده (پیش از وجود جدول محصولات).
            ("orders", "custom_product_id", "INTEGER"),
            ("orders", "custom_duration_days", "INTEGER"),
            ("custom_configs", "product_id", "INTEGER"),
            ("custom_configs", "product_label", "TEXT"),
            # غیرفعال‌سازی اداری یک کانفیگ بانکی توسط ادمین (بدون حذف کامل)؛ وقتی
            # فعال باشد، لینک دیگر به کاربر (در بات/مینی‌اپ) نمایش داده نمی‌شود.
            ("configs", "is_disabled", "INTEGER DEFAULT 0"),
            # هشدار اتصال / عدم‌اتصال به کانفیگ: یک‌بار برای هر سرویس ارسال
            # می‌شوند (مثل renewal_reminder_sent/volume_reminder_sent).
            # activated_at مبنای شمارش «N ساعت از فعال‌سازی» برای هشدار
            # عدم‌اتصال است؛ برای configs از assigned_at موجود استفاده می‌شود،
            # برای custom_configs از created_at موجود - نیازی به ستون جدید نیست.
            ("configs", "connect_alert_sent", "INTEGER DEFAULT 0"),
            ("configs", "no_connect_alert_sent", "INTEGER DEFAULT 0"),
            ("custom_configs", "connect_alert_sent", "INTEGER DEFAULT 0"),
            ("custom_configs", "no_connect_alert_sent", "INTEGER DEFAULT 0"),
            ("custom_configs", "start_on_first_use", "INTEGER DEFAULT 0"),
            ("custom_configs", "cleanup_soft_disabled_at", "TEXT"),
            ("custom_configs", "cleanup_warning_sent_at", "TEXT"),
            ("custom_configs", "cleanup_deleted_at", "TEXT"),
            ("custom_configs", "service_alert_expired_sent_at", "TEXT"),
            # آینه‌ی محلیِ پنل اعتبار حجمی نمایندگی (رفع باگ): بات‌های نمایندگی هر
            # کدام دیتابیس sqlite جدای خودشان را دارند و panel_servers.id بین این
            # دو دیتابیس هیچ ارتباطی ندارد. reseller_auto_provision.py برای ساخت
            # کاربر واقعی از پنلِ ثبت‌شده در دیتابیس بات اصلی استفاده می‌کند، ولی
            # add_custom_config باید رکورد را در دیتابیس همین بات نمایندگی (که
            # FOREIGN KEY(panel_server_id) به panel_servers خودش دارد) ذخیره کند.
            # قبلاً همان id عددی بات اصلی مستقیم پاس داده می‌شد که تقریباً همیشه در
            # جدول panel_servers بات نمایندگی وجود نداشت (این بات‌ها معمولاً هیچ
            # پنلی از خودشان ندارند) و INSERT با FOREIGN KEY constraint failed شکست
            # می‌خورد - چون داخل try/except بی‌صدا بود، مشتری اکانتش را واقعاً
            # می‌گرفت ولی هیچ‌جای بات نمایندگی ثبت نمی‌شد (نه در «سرویس‌های من»، نه
            # در یادآورهای تمدید/اتمام حجم). get_or_create_mirror_panel_server یک
            # ردیف محلی معادل همان پنل می‌سازد/به‌روز می‌کند و mirror_source_id
            # ارتباط پایدار بین دو دیتابیس را نگه می‌دارد.
            ("panel_servers", "mirror_source_id", "INTEGER"),
            ("panel_servers", "is_mirror", "INTEGER DEFAULT 0"),
            ("panel_servers", "sort_order", "INTEGER DEFAULT 0"),
            # قابلیت #253: ترتیب نمایش محصولات داخل هر دسته (پیش از این فقط بر
            # اساس id/ترتیب ساخت مرتب می‌شدند).
            ("products", "sort_order", "INTEGER DEFAULT 0"),
            ("products", "start_on_first_use", "INTEGER"),
            # تشخیص رسید جعلی با هوش مصنوعی: نتیجه‌ی بررسی (یا دلیل عدم بررسی،
            # مثلاً کلید API تنظیم نشده/خطای سرویس) روی خود سفارش/شارژ می‌ماند.
            ("orders", "receipt_ai_note", "TEXT"),
            ("wallet_topups", "receipt_ai_note", "TEXT"),
            ("orders", "close_reason", "TEXT"),
            ("wallet_topups", "close_reason", "TEXT"),
            # تشخیص نشت: متادیتای کانال‌های زیر نظر (کشف هوشمند)
            ("leak_channels", "source", "TEXT DEFAULT 'manual'"),
            ("leak_channels", "joined", "INTEGER DEFAULT 0"),
            ("leak_channels", "auto_joined", "INTEGER DEFAULT 0"),
            ("leak_channels", "joined_at", "TEXT"),
            ("leak_channels", "score", "REAL DEFAULT 0"),
            ("leak_channels", "members", "INTEGER DEFAULT 0"),
            ("leak_channels", "config_posts", "INTEGER DEFAULT 0"),
            ("leak_channels", "leak_hits", "INTEGER DEFAULT 0"),
            ("leak_channels", "last_scan_ts", "REAL DEFAULT 0"),
            ("leak_queries", "active", "INTEGER DEFAULT 1"),
        ]
        for table, col, coltype in migrations:
            if not self._column_exists(conn, table, col):
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {coltype}")

        # ایندکس ستون ref_number باید بعد از migrations بالا اضافه شود چون
        # روی نصب‌های قدیمی این ستون همین بالا با ALTER TABLE اضافه می‌شود.
        conn.execute("CREATE INDEX IF NOT EXISTS idx_receipt_hashes_ref ON receipt_hashes(ref_number)")
        # phash: هش ادراکی (perceptual hash) رسید - برخلاف file_hash که با کوچک‌ترین
        # فشرده‌سازی/کراپ مجدد کاملاً عوض می‌شود، این هش تصویر را از نظر بصری مقایسه
        # می‌کند تا رسید تکراری‌ای که کمی ویرایش/فشرده/برش خورده هم لو برود.
        conn.execute("CREATE INDEX IF NOT EXISTS idx_receipt_hashes_phash ON receipt_hashes(phash)")
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='index' AND name='uq_receipt_hashes_hash_ref'").fetchone():
            conn.execute(
                "DELETE FROM receipt_hashes WHERE id NOT IN "
                "(SELECT MAX(id) FROM receipt_hashes GROUP BY file_hash, ref_kind, ref_id)"
            )
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_receipt_hashes_hash_ref ON receipt_hashes(file_hash, ref_kind, ref_id)"
            )

        # مهاجرت نقش‌های ثابت قدیمی (owner/admin/mid/support) به مجموعه
        # مجوزهای granular. فقط رکوردهایی که هنوز permissions ندارند پر می‌شوند
        # تا override دستی مالک روی حساب‌های موجود دست‌نخورده بماند.
        if not self._column_exists(conn, "web_admins", "language_code"):
            conn.execute("ALTER TABLE web_admins ADD COLUMN language_code TEXT DEFAULT 'fa'")
            conn.execute("UPDATE web_admins SET language_code='fa' WHERE language_code IS NULL OR language_code=''")

        if self._column_exists(conn, "web_admins", "permissions"):
            legacy_rows = conn.execute(
                "SELECT id, role FROM web_admins WHERE permissions IS NULL"
            ).fetchall()
            for row in legacy_rows:
                perms = ROLE_PERMISSION_PRESETS.get(row["role"], ROLE_PERMISSION_PRESETS["support"])
                conn.execute(
                    "UPDATE web_admins SET permissions=? WHERE id=?",
                    (json.dumps(perms), row["id"]),
                )

        # مهاجرت وضعیت درخواست‌های نمایندگی از نسخه‌های قدیمی.
        # در نسخه‌های قدیمی ممکن است درخواست جدید با status='pending' ذخیره شده
        # باشد، در حالی که منطق فعلی مدیر فقط 'pending_review' را معتبر می‌داند؛
        # در نتیجه با زدن «تأیید و تعیین هزینه» پیام «این درخواست دیگر معتبر نیست»
        # نمایش داده می‌شد. این تبدیل فقط روی جدول reseller_requests اعمال می‌شود
        # و وضعیت‌های معتبر نسخه فعلی را دست‌نخورده باقی می‌گذارد.
        if self._column_exists(conn, "reseller_requests", "status"):
            conn.execute(
                "UPDATE reseller_requests SET status='pending_review' "
                "WHERE status IN ('pending', '') OR status IS NULL"
            )

        # مهاجرت یک‌باره: تغییر نام دکمه‌ی «سفارش‌های من» به مقدار جدید پیش‌فرض
        # («🧾 حساب کاربری من»). چون تنظیمات با INSERT OR IGNORE ذخیره می‌شوند،
        # نصب‌های قدیمی‌تر که این مقدار را از قبل در دیتابیس داشتند با آپدیت کد
        # به‌تنهایی متنشان عوض نمی‌شد. این مهاجرت فقط یک‌بار (به ازای هر نصب)
        # اجرا می‌شود؛ اگر ادمین بعداً دستی متن دکمه را عوض کند، دیگر توسط
        # آپدیت‌های بعدی بازنویسی نخواهد شد.
        if conn.execute(
            "SELECT 1 FROM settings WHERE key='_migrated_btn_my_orders_rename'"
        ).fetchone() is None:
            conn.execute(
                "UPDATE settings SET value=? WHERE key='btn_my_orders'",
                (DEFAULT_SETTINGS["btn_my_orders"],),
            )
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES ('_migrated_btn_my_orders_rename', '1')"
            )

        if conn.execute(
            "SELECT 1 FROM settings WHERE key='_migrated_tutorial_bindings'"
        ).fetchone() is None:
            conn.execute(
                "INSERT OR IGNORE INTO tutorial_bindings (tutorial_id, target_key) "
                "SELECT d.id, t.k FROM tutorial_devices d "
                "JOIN (SELECT 'general' k UNION ALL SELECT 'post_purchase' UNION ALL SELECT 'svc_detail') t"
            )
            conn.execute(
                "UPDATE settings SET value=? WHERE key='btn_tutorial' AND value=?",
                ("📚 آموزش", "📚 آموزش اتصال"),
            )
            conn.execute(
                "UPDATE settings SET value=? WHERE key='acct_tutorial_text' AND value=?",
                ("📚 آموزش", "📚 آموزش اتصال"),
            )
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES ('_migrated_tutorial_bindings', '1')"
            )

        conn.execute("CREATE INDEX IF NOT EXISTS idx_tickets_department_id ON tickets(department_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_configs_order_id ON configs(order_id)")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_admin_logs_record ON admin_logs(record_type, record_id)"
        )

        # ساب اختصاصی: توکن لینک هر سرویس + لاگ دسترسی + تاریخچه‌ی مصرف (نمودار صفحه‌ی وب)
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_custom_configs_sub_token "
            "ON custom_configs(sub_token) WHERE sub_token IS NOT NULL"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS sub_user_links ("
            "token TEXT PRIMARY KEY, config_id INTEGER NOT NULL, user_no INTEGER NOT NULL, "
            "upstream_url TEXT NOT NULL, UNIQUE(config_id, user_no))"
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_sub_user_links_url ON sub_user_links(upstream_url)")
        # پروفایل‌های ساب اختصاصی (چند دامنه، هر کدام با تنظیمات مستقل)؛ ساب مرکزی همان تنظیمات settings است
        conn.execute(
            "CREATE TABLE IF NOT EXISTS dsub_profiles ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, base_url TEXT NOT NULL DEFAULT '', "
            "enabled INTEGER NOT NULL DEFAULT 1, settings TEXT NOT NULL DEFAULT '{}', "
            "ssl_status TEXT DEFAULT '', created_at TEXT DEFAULT CURRENT_TIMESTAMP)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS sub_access_log ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, config_id INTEGER, ts INTEGER NOT NULL, "
            "ip TEXT, ua TEXT, kind TEXT, status INTEGER)"
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_sub_access_log_ts ON sub_access_log(ts)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_sub_access_log_cfg ON sub_access_log(config_id, ts)")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS sub_usage_log ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, config_id INTEGER NOT NULL, ts INTEGER NOT NULL, used INTEGER NOT NULL)"
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_sub_usage_log_cfg ON sub_usage_log(config_id, ts)")


    def _sqlite_retry(self, operation, attempts: int = 4, delay: float = 0.15):
        """اجرای عملیات SQLite با retry کوتاه برای برخوردهای موقت database is locked/busy."""
        last_error = None
        for attempt in range(attempts):
            try:
                return operation()
            except sqlite3.OperationalError as exc:
                last_error = exc
                if "locked" not in str(exc).lower() and "busy" not in str(exc).lower():
                    raise
                if attempt == attempts - 1:
                    raise
                time.sleep(delay * (attempt + 1))
        raise last_error

    # -----------------------------------------------------------------------
    # ادمین‌ها
    # -----------------------------------------------------------------------

#‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
# 		   		 		  	 	 		 		   		  	 	 		 			  		 				 			  	 
