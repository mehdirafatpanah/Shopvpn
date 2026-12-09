# -*- coding: utf-8 -*-
"""دکمه‌ی دستی «حذف اکانت‌های منقضی» هر پنل: فقط اکانت‌های ساخته‌شده توسط ربات."""
import asyncio
import os
import tempfile
import unittest
from datetime import datetime, timedelta

os.environ.setdefault("BOT_TOKEN", "123:test")
os.environ.setdefault("OWNER_ID", "1")

from test_cleanup_report import _import_cleanup_loop

cl = _import_cleanup_loop()


def _stub_multi_target():
    """multi_target به aiohttp وابسته است؛ در محیط سبک تست فقط همین تابع لازم است."""
    import sys
    import types
    try:
        import multi_target  # noqa
        return
    except ImportError:
        pass
    m = types.ModuleType("multi_target")

    async def delete_linked_panel_users(db, cid):
        return None

    async def set_linked_panel_users_enabled(db, cid, enabled):
        return True
    m.delete_linked_panel_users = delete_linked_panel_users
    m.set_linked_panel_users_enabled = set_linked_panel_users_enabled
    sys.modules["multi_target"] = m


_stub_multi_target()


class _Prov:
    def __init__(self):
        self.deleted = []

    async def delete_user(self, username):
        self.deleted.append(username)
        return True


class _FakeDB:
    def __init__(self, rows, server):
        self.rows, self.server = rows, server
        self.marked, self.history = [], []

    def get_expired_custom_configs_for_panel(self, sid, now_iso):
        return self.rows

    def get_panel_server(self, sid):
        return self.server

    def mark_cleanup_deleted(self, cid, at):
        self.marked.append(cid)
        return True

    def add_custom_config_history(self, cid, kind, detail):
        self.history.append((cid, kind))


class PurgeExpiredForPanelTests(unittest.TestCase):
    def test_purge_deletes_on_panel_and_closes_records(self):
        rows = [{"id": 1, "username": "a", "panel_server_id": 5, "source": "custom_config"},
                {"id": 2, "username": "b", "panel_server_id": 5, "source": "test"}]
        db = _FakeDB(rows, {"id": 5, "is_active": 1})
        prov = _Prov()
        orig = cl.get_provider
        cl.get_provider = lambda s: prov
        try:
            res = asyncio.run(cl.purge_expired_for_panel(db, 5, "tester"))
        finally:
            cl.get_provider = orig
        self.assertEqual((res["total"], res["deleted"], res["failed"]), (2, 2, 0))
        self.assertEqual(prov.deleted, ["a", "b"])
        self.assertEqual(db.marked, [1, 2])
        self.assertEqual([h[1] for h in db.history], ["manual_expired_purge"] * 2)

    def test_inactive_panel_counts_as_failed_and_keeps_record(self):
        rows = [{"id": 1, "username": "a", "panel_server_id": 5, "source": "custom_config"}]
        db = _FakeDB(rows, {"id": 5, "is_active": 0})
        res = asyncio.run(cl.purge_expired_for_panel(db, 5))
        self.assertEqual((res["deleted"], res["failed"]), (0, 1))
        self.assertEqual(db.marked, [])


class ExpiredQueryTests(unittest.TestCase):
    def test_query_only_returns_expired_bot_accounts_of_that_panel(self):
        from database import Database
        with tempfile.TemporaryDirectory() as d:
            db = Database(os.path.join(d, "t.db"))
            db.init_db(owner_id=1)
            past = (datetime.utcnow() - timedelta(days=2)).isoformat()
            future = (datetime.utcnow() + timedelta(days=2)).isoformat()
            with db._get_conn() as c:
                for sid in (5, 6):
                    c.execute("INSERT INTO panel_servers (id, name, panel_type, api_url, api_username, api_password) "
                              "VALUES (?, 'p', 'marzban', 'http://x', 'u', 'p')", (sid,))
                def add(user, sid, exp, dur=30, status="active", auto=0):
                    c.execute("INSERT INTO custom_configs (user_id, panel_server_id, username, volume_gb, duration_days, "
                              "subscription_url, expires_at, status, auto_renew) VALUES (1, ?, ?, 10, ?, 'u', ?, ?, ?)",
                              (sid, user, dur, exp, status, auto))
                add("expired", 5, past)
                add("active", 5, future)
                add("other_panel", 6, past)
                add("unlimited", 5, None, dur=0)
                add("already_deleted", 5, past, status="deleted")
                add("autorenew", 5, past, auto=1)
            rows = db.get_expired_custom_configs_for_panel(5, datetime.utcnow().isoformat())
            self.assertEqual([r["username"] for r in rows], ["expired"])


if __name__ == "__main__":
    unittest.main()
