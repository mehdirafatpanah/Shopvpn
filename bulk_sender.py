# -*- coding: utf-8 -*-
"""صف ارسال انبوه تلگرام: نرخ ثابت برای هر بات، صبر دقیق هنگام Rate Limit و ادامه از همان گیرنده."""
import asyncio
import contextvars
import logging

logger = logging.getLogger(__name__)

SEND_INTERVAL = 0.05  # حدود ۲۰ پیام در ثانیه؛ زیر سقف تلگرام و با جا برای پاسخ‌های عادی ربات
MAX_ATTEMPTS = 10

_states: dict = {}
_tasks: set = set()
_in_bulk = contextvars.ContextVar("bulk_send", default=False)


class RateLimited(Exception):
    def __init__(self, retry_after):
        super().__init__(f"rate limited for {retry_after}s")
        self.retry_after = retry_after


def check_429(status: int, data=None) -> None:
    """برای ارسال‌کننده‌های HTTP خام: فقط داخل صف، 429 را به صف خبر می‌دهد."""
    if status == 429 and _in_bulk.get():
        raise RateLimited(int(((data or {}).get("parameters") or {}).get("retry_after") or 5))


def _state(bot_or_token):
    key = bot_or_token if isinstance(bot_or_token, str) else (getattr(bot_or_token, "token", None) or str(id(bot_or_token)))
    key = (id(asyncio.get_running_loop()), key)
    if key not in _states:
        _states[key] = {"next": 0.0, "paused": 0.0, "queue": asyncio.Lock()}
    return _states[key]


def queue(bot_or_token) -> asyncio.Lock:
    """کارهای همگانی یک بات پشت‌سرهم اجرا می‌شوند (FIFO)."""
    return _state(bot_or_token)["queue"]


async def deliver(bot_or_token, call):
    """یک درخواست تلگرام را با رعایت نرخ اجرا می‌کند؛ روی Rate Limit همان درخواست دوباره تلاش می‌شود."""
    state = _state(bot_or_token)
    loop = asyncio.get_running_loop()
    for attempt in range(1, MAX_ATTEMPTS + 1):
        while True:
            wait = max(state["next"], state["paused"]) - loop.time()
            if wait <= 0:
                break
            await asyncio.sleep(wait)
        state["next"] = loop.time() + SEND_INTERVAL
        token = _in_bulk.set(True)
        try:
            return await call()
        except Exception as exc:
            retry_after = getattr(exc, "retry_after", None)
            if retry_after is None or attempt == MAX_ATTEMPTS:
                raise
            logger.warning("bulk send paused for %ss (Telegram rate limit)", retry_after)
            state["paused"] = max(state["paused"], loop.time() + float(retry_after) + 1)
        finally:
            _in_bulk.reset(token)


async def broadcast(bot_or_token, recipients, send_one, *, concurrency: int = 1, queued: bool = True):
    """send_one(uid) را برای همه اجرا می‌کند و (موفق، ناموفق) برمی‌گرداند."""
    pending = iter(list(recipients))
    counts = [0, 0]

    async def worker():
        for uid in pending:
            try:
                ok = await deliver(bot_or_token, lambda: send_one(uid)) is not False
            except Exception as exc:
                logger.info("bulk send to %s failed: %s", uid, exc)
                ok = False
            counts[0 if ok else 1] += 1

    async def run():
        await asyncio.gather(*[worker() for _ in range(max(concurrency, 1))])

    if queued:
        async with queue(bot_or_token):
            await run()
    else:
        await run()
    return counts[0], counts[1]


def start(coro):
    """اجرای پس‌زمینه با نگه‌داشتن ارجاع task (برای درخواست‌های وب)."""
    async def guarded():
        try:
            await coro
        except Exception:
            logger.exception("background broadcast failed")

    task = asyncio.get_running_loop().create_task(guarded())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return task
