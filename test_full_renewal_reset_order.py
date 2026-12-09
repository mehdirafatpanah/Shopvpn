# -*- coding: utf-8 -*-
"""تمدید کامل با «ریست کامل»: مصرف باید قبل از سقف جدید ریست شود و سرویس فعال بماند (PasarGuard)."""
import asyncio
import pytest

from panel_providers import pasarguard_provider as pg

GB = 1024 ** 3


class _Resp:
    def __init__(self, status, body):
        self.status, self._body = status, body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def json(self):
        return self._body

    async def text(self):
        return str(self._body)


class FakePanel:
    """شبیه‌ساز رفتار پنل: اگر سقف جدید ≤ مصرف باشد کاربر بلافاصله limited می‌شود؛ ریست فقط مصرف را صفر می‌کند."""

    def __init__(self, used_gb, limit_gb, reset_ok=True):
        self.user = {"username": "u1", "status": "active", "used_traffic": int(used_gb * GB),
                     "data_limit": int(limit_gb * GB), "expire": 0, "subscription_url": "/sub/x"}
        self.reset_ok, self.calls = reset_ok, []

    def get(self, url, **kw):
        self.calls.append("GET")
        return _Resp(200, dict(self.user))

    def put(self, url, json=None, **kw):
        self.calls.append("PUT")
        self.user.update(json)
        if self.user["data_limit"] and self.user["used_traffic"] >= self.user["data_limit"]:
            self.user["status"] = "limited"
        return _Resp(200, dict(self.user))

    def post(self, url, **kw):
        self.calls.append("RESET")
        if not self.reset_ok:
            return _Resp(500, "boom")
        self.user["used_traffic"] = 0
        return _Resp(200, dict(self.user))


def _provider(panel):
    p = pg.PasarguardProvider.__new__(pg.PasarguardProvider)

    class _Ctx:
        async def __aenter__(s):
            return panel

        async def __aexit__(s, *a):
            return False

    p._session = lambda: _Ctx()
    p._base_url = lambda: "http://panel"
    p._auth = lambda t: {}

    async def _tok(session):
        return "t"
    p._get_token = _tok
    return p


def test_full_reset_resets_before_limit_and_user_stays_active():
    panel = FakePanel(used_gb=28.5, limit_gb=30)
    asyncio.run(_provider(panel).update_user("u1", add_volume_gb=10, add_days=30, reset_usage=True))
    assert panel.calls.index("RESET") < panel.calls.index("PUT")
    assert panel.user["used_traffic"] == 0
    assert panel.user["data_limit"] == 10 * GB
    assert panel.user["status"] == "active"


def test_reset_failure_is_not_swallowed_and_limit_untouched():
    panel = FakePanel(used_gb=28.5, limit_gb=30, reset_ok=False)
    with pytest.raises(pg.PanelError):
        asyncio.run(_provider(panel).update_user("u1", add_volume_gb=10, add_days=30, reset_usage=True))
    assert "PUT" not in panel.calls
    assert panel.user["data_limit"] == 30 * GB


def test_additive_renewal_does_not_reset():
    panel = FakePanel(used_gb=5, limit_gb=30)
    asyncio.run(_provider(panel).update_user("u1", add_volume_gb=10, add_days=30, reset_usage=False))
    assert "RESET" not in panel.calls
    assert panel.user["data_limit"] == 40 * GB


class StickyResetPanel(FakePanel):
    """ریست اولین بار 200 می‌دهد ولی مصرف را صفر نمی‌کند (باگ گزارش‌شده)؛ از ریست n‌ام به بعد اعمال می‌شود."""

    def __init__(self, *a, effective_from=2, **kw):
        super().__init__(*a, **kw)
        self.effective_from, self.resets = effective_from, 0

    def post(self, url, **kw):
        self.calls.append("RESET")
        self.resets += 1
        if self.resets >= self.effective_from:
            self.user["used_traffic"] = 0
        return _Resp(200, dict(self.user))


def test_silent_reset_failure_is_retried_until_usage_is_zero(monkeypatch):
    async def _nosleep(*a, **k):
        return None
    monkeypatch.setattr(pg.asyncio, "sleep", _nosleep)
    panel = StickyResetPanel(used_gb=29.8, limit_gb=30, effective_from=2)
    asyncio.run(_provider(panel).update_user("u1", add_volume_gb=30, add_days=30, reset_usage=True))
    assert panel.user["used_traffic"] == 0
    assert panel.user["data_limit"] == 30 * GB
    assert panel.calls.count("RESET") >= 2


def test_reset_never_applied_raises_instead_of_reporting_success(monkeypatch):
    async def _nosleep(*a, **k):
        return None
    monkeypatch.setattr(pg.asyncio, "sleep", _nosleep)
    panel = StickyResetPanel(used_gb=29.8, limit_gb=30, effective_from=99)
    with pytest.raises(pg.PanelError):
        asyncio.run(_provider(panel).update_user("u1", add_volume_gb=30, add_days=30, reset_usage=True))
