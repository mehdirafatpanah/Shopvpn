# -*- coding: utf-8 -*-
"""تست: پیام سرویسی پین و پیام‌های خودِ بات در چت خصوصی نباید به هندلرها/ضداسپم برسند."""
import asyncio
import unittest
from datetime import datetime

from aiogram.types import Chat, Message, User

from service_message_guard import ServiceMessageGuardMiddleware, is_self_or_service_message

BOT = User(id=777, is_bot=True, first_name="ShopBot")
HUMAN = User(id=42, is_bot=False, first_name="Ali")
PRIVATE = Chat(id=42, type="private")


def _msg(**kw):
    base = dict(message_id=1, date=datetime.now(), chat=PRIVATE, from_user=HUMAN, text="سلام")
    base.update(kw)
    return Message(**base)


class FakeBot:
    id = 777


class GuardTests(unittest.TestCase):
    def test_normal_user_message_passes(self):
        self.assertFalse(is_self_or_service_message(_msg(), FakeBot()))

    def test_pin_service_message_is_ignored(self):
        pin = _msg(from_user=BOT, text=None, pinned_message=_msg(message_id=5))
        self.assertTrue(is_self_or_service_message(pin, FakeBot()))

    def test_message_from_bot_itself_is_ignored(self):
        self.assertTrue(is_self_or_service_message(_msg(from_user=BOT), FakeBot()))

    def test_user_pin_in_private_chat_is_ignored(self):
        pin = _msg(text=None, pinned_message=_msg(message_id=5))
        self.assertTrue(is_self_or_service_message(pin, FakeBot()))

    def test_group_messages_untouched(self):
        group = Chat(id=-100, type="supergroup")
        self.assertFalse(is_self_or_service_message(_msg(chat=group, from_user=BOT), FakeBot()))

    def test_middleware_blocks_handler_for_service_and_runs_it_for_users(self):
        calls = []

        async def handler(event, data):
            calls.append(event)
            return "ok"

        mw = ServiceMessageGuardMiddleware()
        pin = _msg(from_user=BOT, text=None, pinned_message=_msg(message_id=5))
        self.assertIsNone(asyncio.run(mw(handler, pin, {"bot": FakeBot()})))
        self.assertEqual(calls, [])
        self.assertEqual(asyncio.run(mw(handler, _msg(), {"bot": FakeBot()})), "ok")
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
