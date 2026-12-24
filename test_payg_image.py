import sys
import unittest
from unittest.mock import MagicMock

try:
    import aiohttp  # noqa: F401
except ImportError:
    sys.modules["aiohttp"] = MagicMock()

try:
    import aiogram  # noqa: F401
except ImportError:
    for name in ("aiogram", "aiogram.filters", "aiogram.types", "aiogram.exceptions", "aiogram.fsm",
                 "aiogram.fsm.context", "aiogram.fsm.state", "aiogram.client", "aiogram.client.default",
                 "aiogram.enums", "aiogram.utils", "aiogram.utils.keyboard"):
        sys.modules[name] = MagicMock()

import payg
from test_bulk_batches import make_db


class PaygCardSettingsTests(unittest.TestCase):
    def test_saved_color_and_photo_reach_miniapp(self):
        db = make_db()
        self.assertEqual(payg.miniapp_overview(db, 1)["image_version"], "")
        db.set_setting(payg.PAYG_COLOR_KEY, "danger")
        db.set_setting(payg.PAYG_DELIVERY_PHOTO_KEY, "file-1")
        info = payg.miniapp_overview(db, 1)
        self.assertEqual(info["button_color"], "danger")
        self.assertEqual(info["image_version"], payg.image_version(db))
        self.assertTrue(info["image_version"])


if __name__ == "__main__":
    unittest.main()
