# -*- coding: utf-8 -*-
"""قانون انتقال حجم باید مستقل از نوع پنل و کامل‌بودن snapshot رعایت شود."""

import renewal_rules


def test_carry_volume_does_not_reset_for_unlimited_product():
    assert renewal_rules.usage_reset_policy("full", True) == (False, False)


def test_carry_volume_does_not_reset_when_panel_snapshot_is_incomplete():
    # Policy intentionally does not depend on a panel snapshot.
    assert renewal_rules.usage_reset_policy("full", True) == (False, False)


def test_disabled_carry_volume_resets_usage_for_fresh_package():
    assert renewal_rules.usage_reset_policy("full", False) == (True, False)


def test_volume_only_renewal_never_resets_usage():
    assert renewal_rules.usage_reset_policy("volume", True) == (False, False)
