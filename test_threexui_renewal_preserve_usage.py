# -*- coding: utf-8 -*-
"""تمدید افزایشی/نامحدود 3x-ui نباید endpoint ریست ترافیک را اجرا کند."""
import asyncio

from panel_providers.threexui_provider import ThreeXUIProvider


def test_unlimited_full_renewal_can_preserve_usage_without_reset():
    provider = ThreeXUIProvider.__new__(ThreeXUIProvider)
    provider.server = {"xui_sub_base_url": "https://sub.example"}
    client = {"id": "uuid", "email": "user1", "expiryTime": 0,
              "totalGB": 20 * (1024 ** 3), "subId": "sub", "enable": True}
    calls = {"reset": 0, "updated": None}

    async def find(_session, _username):
        return [(dict(client), 1)]

    async def reset(_session, _username, _inbounds):
        calls["reset"] += 1

    async def update(_session, _username, _inbound_id, updated_client, _label):
        calls["updated"] = updated_client

    class Session:
        async def __aenter__(self):
            return object()
        async def __aexit__(self, *args):
            return False

    provider._session = lambda: Session()
    provider._find_client_all_inbounds = find
    provider._reset_traffic = reset
    provider._post_client_update = update

    asyncio.run(provider.update_user(
        "user1", add_volume_gb=0, add_days=30,
        reset_usage=False, preserve_remaining=False, unlimited_volume=True,
    ))

    assert calls["reset"] == 0
    assert calls["updated"]["totalGB"] == 0
    assert calls["updated"]["expiryTime"] > 0
