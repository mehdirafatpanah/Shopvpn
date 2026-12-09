# -*- coding: utf-8 -*-
"""تمدید کامل با ریست: اگر پنل (هر نوعی) ریست مصرف را بی‌صدا اعمال نکند، engine باید تکرار کند یا خطا بدهد."""
import asyncio
import pytest

import renewal_engine as eng

GB = 1024 ** 3
BEFORE = {"total_bytes": 30 * GB, "remaining_bytes": int(0.15 * GB), "unlimited": False, "seconds_left": 1000}


class FakeProvider:
    def __init__(self, used, effective_from):
        self.used, self.effective_from, self.updates, self.kwargs = used, effective_from, 0, []

    async def get_user_usage(self, username):
        return {"used_bytes": self.used, "data_limit_bytes": 30 * GB}

    async def update_user(self, username, **kw):
        self.updates += 1
        self.kwargs.append(kw)
        if self.updates >= self.effective_from:
            self.used = 0


def _run(provider, monkeypatch):
    async def _nosleep(*a, **k):
        return None
    monkeypatch.setattr(eng.asyncio, "sleep", _nosleep)
    kw = dict(add_volume_gb=30, add_days=16, reset_usage=True, preserve_remaining=False, unlimited_volume=False)
    asyncio.run(eng._ensure_usage_reset(provider, "u1", BEFORE, kw))


def test_ok_when_usage_already_reset(monkeypatch):
    p = FakeProvider(used=0, effective_from=1)
    _run(p, monkeypatch)
    assert p.updates == 0


def test_retries_without_adding_days_until_reset_applies(monkeypatch):
    p = FakeProvider(used=(30 * GB - int(0.15 * GB)), effective_from=1)
    _run(p, monkeypatch)
    assert p.updates == 1 and p.used == 0
    assert p.kwargs[0]["add_days"] == 0 and p.kwargs[0]["reset_usage"] is True


def test_raises_if_reset_never_applies(monkeypatch):
    p = FakeProvider(used=(30 * GB - int(0.15 * GB)), effective_from=99)
    with pytest.raises(eng.RenewalError):
        _run(p, monkeypatch)
    assert p.updates == 2


def test_skips_when_before_state_unknown(monkeypatch):
    p = FakeProvider(used=(30 * GB - int(0.15 * GB)), effective_from=99)
    async def _nosleep(*a, **k): return None
    monkeypatch.setattr(eng.asyncio, "sleep", _nosleep)
    asyncio.run(eng._ensure_usage_reset(p, "u1", {"total_bytes": None, "remaining_bytes": None}, {}))
    assert p.updates == 0
