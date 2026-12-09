import os
import tempfile
import time
import unittest

os.environ.setdefault("BOT_TOKEN", "123:test")
os.environ.setdefault("OWNER_ID", "1")

import config  # noqa: E402

_TMP = tempfile.mkdtemp(prefix="dept_emoji_test_")
config.DB_PATH = os.path.join(_TMP, "bot.db")

from database import Database  # noqa: E402


def make_db():
    db = Database(os.path.join(_TMP, f"t{time.time_ns()}.db"))
    db.init_db(owner_id=1)
    return db


class DepartmentEmojiTest(unittest.TestCase):
    def test_create_update_and_default(self):
        db = make_db()
        dep_id = db.create_ticket_department("ویژه", None, " ⚡ ")
        self.assertEqual(db.get_ticket_department(dep_id)["emoji"], "⚡")
        db.update_ticket_department(dep_id, emoji="")
        self.assertEqual(db.get_ticket_department(dep_id)["emoji"], "")
        self.assertTrue(all(d["emoji"] == "" for d in db.list_ticket_departments(False) if d["id"] != dep_id))

    def test_button_color(self):
        db = make_db()
        dep_id = db.create_ticket_department("رنگی", None, "", "danger")
        self.assertEqual(db.get_ticket_department(dep_id)["button_color"], "danger")
        db.update_ticket_department(dep_id, button_color="default")
        self.assertEqual(db.get_ticket_department(dep_id)["button_color"], "")
        with self.assertRaises(ValueError):
            db.update_ticket_department(dep_id, button_color="pink")

    def test_too_long_rejected(self):
        db = make_db()
        with self.assertRaises(ValueError):
            db.create_ticket_department("طولانی", None, "x" * 20)

    def test_keyboard_uses_emoji_or_default(self):
        try:
            import keyboards
        except ModuleNotFoundError:
            self.skipTest("bot dependencies not installed")
        db = make_db()
        a = db.create_ticket_department("الف", None, "⚡")
        b = db.create_ticket_department("ب", None, "", "success")
        kb = keyboards.ticket_departments_kb([db.get_ticket_department(a), db.get_ticket_department(b)])
        self.assertEqual(kb.inline_keyboard[0][0].text, "⚡ الف")
        self.assertEqual(kb.inline_keyboard[1][0].text, "🧩 ب")
        self.assertIsNone(kb.inline_keyboard[0][0].style)
        self.assertEqual(kb.inline_keyboard[1][0].style, "success")


if __name__ == "__main__":
    unittest.main()
