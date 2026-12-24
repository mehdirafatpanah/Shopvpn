import asyncio
import unittest

import bulk_sender


class BulkSenderTests(unittest.TestCase):
    def setUp(self):
        bulk_sender.SEND_INTERVAL = 0

    def test_rate_limit_waits_and_resumes_from_same_recipient(self):
        calls = []

        async def send(uid):
            calls.append(uid)
            if uid == 2 and calls.count(2) == 1:
                raise bulk_sender.RateLimited(0)
            if uid == 3:
                raise ValueError("blocked")

        result = asyncio.run(bulk_sender.broadcast("t", [1, 2, 3, 4], send))
        self.assertEqual(result, (3, 1))
        self.assertEqual(calls, [1, 2, 2, 3, 4])

    def test_jobs_of_one_bot_run_one_after_another(self):
        order = []

        async def main():
            async def send(uid):
                await asyncio.sleep(0.01)
                order.append(uid)
            await asyncio.gather(bulk_sender.broadcast("t", [1, 2], send),
                                 bulk_sender.broadcast("t", [3, 4], send))

        asyncio.run(main())
        self.assertEqual(order, [1, 2, 3, 4])

    def test_raw_429_only_raises_inside_queue(self):
        bulk_sender.check_429(429, {})


if __name__ == "__main__":
    unittest.main()
