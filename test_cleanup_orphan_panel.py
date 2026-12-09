# -*- coding: utf-8 -*-
"""بند ۱۸: اشتراک منقضی‌ای که پنلش حذف شده باید با پاکسازی خودکار بسته/حذف شود، نه برای همیشه «ناموفق» بماند."""
import asyncio
import unittest

from test_cleanup_report import _import_cleanup_loop

cl = _import_cleanup_loop()


class _Row(dict):
    pass


class _DB:
    def __init__(self, server):
        self.server = server

    def get_panel_server(self, sid):
        return self.server


class OrphanPanelCleanupTests(unittest.TestCase):
    def _run(self, db, row, action):
        return asyncio.run(cl._primary_action(db, row, action))

    def test_deleted_panel_counts_as_success_for_delete_and_disable(self):
        row = _Row(id=1, username="u1", panel_server_id=77)
        for action in ("delete", "disable"):
            ok, _ = self._run(_DB(None), row, action)
            self.assertTrue(ok, action)

    def test_row_without_panel_id_counts_as_success(self):
        row = _Row(id=2, username="u2", panel_server_id=None)
        ok, _ = self._run(_DB(None), row, "delete")
        self.assertTrue(ok)

    def test_existing_but_inactive_panel_is_still_a_failure(self):
        row = _Row(id=3, username="u3", panel_server_id=5)
        ok, _ = self._run(_DB({"id": 5, "is_active": 0}), row, "delete")
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()


class _Prov:
    def __init__(self, delete_result=True, usage_exc=None, delete_exc=None):
        self.delete_result, self.usage_exc, self.delete_exc = delete_result, usage_exc, delete_exc

    async def delete_user(self, u):
        if self.delete_exc:
            raise self.delete_exc
        return self.delete_result

    async def set_enabled(self, u, e):
        return self.delete_result

    async def get_user_usage(self, u):
        if self.usage_exc:
            raise self.usage_exc
        return {}


class MissingUserOnPanelTests(unittest.TestCase):
    """بند ۱۹: تست منقضی‌ای که خود پنل قبلاً پاکش کرده نباید برای همیشه ناموفق بماند."""

    def _act(self, prov, action="delete"):
        server = {"id": 5, "is_active": 1}
        orig = cl.get_provider
        cl.get_provider = lambda s: prov
        try:
            return asyncio.run(cl._primary_action(_DB(server), _Row(id=1, username="t1", panel_server_id=5), action))
        finally:
            cl.get_provider = orig

    def test_delete_false_and_user_gone_is_success(self):
        for action in ("delete", "disable"):
            ok, _ = self._act(_Prov(False, usage_exc=Exception("خطا در دریافت اطلاعات کاربر (کد 404)")), action)
            self.assertTrue(ok, action)

    def test_delete_false_but_user_still_exists_is_failure(self):
        ok, _ = self._act(_Prov(False))
        self.assertFalse(ok)

    def test_connection_error_is_not_treated_as_gone(self):
        ok, _ = self._act(_Prov(False, usage_exc=Exception("خطا در اتصال به پنل: timeout")))
        self.assertFalse(ok)

    def test_delete_raises_404_and_user_gone_is_success(self):
        ok, _ = self._act(_Prov(delete_exc=Exception("HTTP 404"), usage_exc=Exception("کاربری با نام x پیدا نشد")))
        self.assertTrue(ok)

    def test_normal_success(self):
        ok, _ = self._act(_Prov(True))
        self.assertTrue(ok)
