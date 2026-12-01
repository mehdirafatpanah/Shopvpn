# -*- coding: utf-8 -*-
"""فایل ضمیمه‌ی مرحله‌ی آموزش.
اجرا: python -m unittest test_tutorial_documents -v"""
import asyncio
import os
import sqlite3
import tempfile
import time
import unittest

os.environ.setdefault("BOT_TOKEN", "123:test")
os.environ.setdefault("OWNER_ID", "1")

import config  # noqa: E402

_TMP = tempfile.mkdtemp(prefix="tut_doc_test_")
config.DB_PATH = os.path.join(_TMP, "bot.db")

import tutorial  # noqa: E402
from database import Database  # noqa: E402


class FakeBot:
    def __init__(self):
        self.calls = []

    async def send_message(self, chat_id, text, **kw):
        self.calls.append(("message", text))

    async def send_document(self, chat_id, file_id, caption=None, **kw):
        self.calls.append(("document", file_id, caption))

    async def send_photo(self, chat_id, file_id, caption=None, **kw):
        self.calls.append(("photo", file_id, caption))

    async def send_video(self, chat_id, file_id, caption=None, **kw):
        self.calls.append(("video", file_id, caption))


class TutorialDocumentTests(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(_TMP, f"t{time.time_ns()}.db")
        self.db = Database(self.path)
        self.db.init_db(owner_id=1)
        self.dev = self.db.add_tutorial_device("اندروید", "📱")

    def test_document_step_is_stored_and_sent(self):
        self.db.add_tutorial_step(self.dev, "نصب کن", document_file_id="DOC1", document_name="app.apk")
        self.db.add_tutorial_step(self.dev, "متن ساده")
        steps = self.db.get_tutorial_steps(self.dev)
        self.assertEqual(steps[0]["document_file_id"], "DOC1")
        self.assertEqual(steps[0]["document_name"], "app.apk")
        bot = FakeBot()
        self.assertTrue(asyncio.run(tutorial.send_device_steps(bot, 5, self.db, self.dev)))
        self.assertEqual(bot.calls[0][0], "document")
        self.assertEqual(bot.calls[0][1], "DOC1")
        self.assertIn("نصب کن", bot.calls[0][2])
        self.assertEqual(bot.calls[1][0], "message")

    def test_old_database_gets_document_columns(self):
        conn = sqlite3.connect(self.path)
        conn.execute("ALTER TABLE tutorial_steps DROP COLUMN document_file_id")
        conn.execute("ALTER TABLE tutorial_steps DROP COLUMN document_name")
        conn.commit()
        conn.close()
        db = Database(self.path)
        db.init_db(owner_id=1)
        db.add_tutorial_step(self.dev, None, document_file_id="D2")
        self.assertEqual(db.get_tutorial_steps(self.dev)[0]["document_file_id"], "D2")


if __name__ == "__main__":
    unittest.main()
