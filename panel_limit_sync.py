# -*- coding: utf-8 -*-
"""همگام‌سازی دوره‌ای تعداد کاربر مجاز (و حجم/انقضا) سرویس‌های Doctor DNS با پنل."""
import asyncio
import logging

from panel_providers import get_provider

logger = logging.getLogger(__name__)

SYNC_INTERVAL = 300


async def sync_once(db) -> int:
    changed = 0
    for row in await asyncio.to_thread(db.list_doctordns_configs):
        try:
            server = await asyncio.to_thread(db.get_panel_server, int(row["panel_server_id"]))
            usage = await asyncio.wait_for(get_provider(server).get_user_usage(row["username"]), timeout=10)
            if await asyncio.to_thread(db.sync_custom_config_from_panel, row["id"], usage):
                changed += 1
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.debug("sync of %s failed", row["username"], exc_info=True)
    return changed


async def panel_limit_sync_loop(db):
    while True:
        try:
            await sync_once(db)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Doctor DNS sync loop failed")
        await asyncio.sleep(SYNC_INTERVAL)
