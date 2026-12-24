import asyncio
import sys
import unittest
from unittest.mock import MagicMock

try:
    import aiogram  # noqa: F401
except ImportError:
    for name in ("aiogram", "aiogram.filters", "aiogram.types", "aiogram.exceptions", "aiogram.fsm",
                 "aiogram.fsm.context", "aiogram.fsm.state", "aiogram.client", "aiogram.client.default",
                 "aiogram.enums", "aiogram.utils", "aiogram.utils.keyboard"):
        sys.modules[name] = MagicMock()

for name in ("aiohttp",):
    try:
        __import__(name)
    except ImportError:
        sys.modules[name] = MagicMock()

import report_router


class Db:
    def __init__(self, value):
        self.value = value

    def get_setting(self, key, default=None):
        return self.value


class AiReportTargetTests(unittest.TestCase):
    def run_case(self, value, topic_ok):
        sent = []

        async def notify(*args):
            if topic_ok:
                sent.append("topic")
            return topic_ok

        async def private():
            sent.append("private")
            return True

        original, report_router.notify = report_router.notify, notify
        try:
            asyncio.run(report_router.ai_report(None, Db(value), "business_ai", "x", private))
        finally:
            report_router.notify = original
        return sent

    def test_each_report_goes_to_exactly_one_target(self):
        self.assertEqual(self.run_case("0", True), ["private"])
        self.assertEqual(self.run_case("1", True), ["topic"])
        self.assertEqual(self.run_case("1", False), ["private"])


if __name__ == "__main__":
    unittest.main()
