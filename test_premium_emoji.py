import copy
import json
import unittest

import premium_emoji as pe


class _Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)

    def model_copy(self, deep=False):
        return copy.deepcopy(self) if deep else copy.copy(self)


class _Default:
    def __init__(self, name):
        self.name = name


_Default.__name__ = "Default"


class _Bot:
    default = _Obj(parse_mode="HTML")


def _ent(**kw):
    return _Obj(**kw)


FIRE, STAR, HEART_FIRE = "🔥", "⭐", "❤️‍🔥"
MAP = {FIRE: "5368324170671202286", STAR: "5368324170671202287", "❤‍🔥": "5368324170671202288"}


def _cfg(buttons=True):
    return pe.build_config(True, buttons, json.dumps(MAP, ensure_ascii=False))


def _msg(**kw):
    base = dict(text="", entities=None, parse_mode=_Default("parse_mode"), reply_markup=None,
                business_connection_id=None, inline_message_id=None)
    base.update(kw)
    return _Obj(**base)


class _Db:
    def __init__(self):
        self.values = {}

    def get_setting(self, key, default=""):
        return self.values.get(key, default)

    def set_setting(self, key, value):
        self.values[key] = value


class PremiumEmojiTest(unittest.TestCase):
    def test_html_mode_wraps_outside_tags_only(self):
        m = _msg(text=f"{FIRE} <b>سلام {STAR}</b> <code>{FIRE}</code> <a href=\"x\">{STAR}</a> &amp; {FIRE}")
        out = pe.apply(_Bot(), m, _cfg(), factory=_ent)
        self.assertIsNotNone(out)
        t = out.text
        self.assertTrue(t.startswith(f'<tg-emoji emoji-id="{MAP[FIRE]}">{FIRE}</tg-emoji> <b>'))
        self.assertIn(f'<b>سلام <tg-emoji emoji-id="{MAP[STAR]}">{STAR}</tg-emoji></b>', t)
        self.assertIn(f"<code>{FIRE}</code>", t)
        self.assertIn(f'<a href="x">{STAR}</a>', t)
        self.assertEqual(t.count("<tg-emoji"), 3)
        self.assertEqual(m.text.count("<tg-emoji"), 0)

    def test_zwj_sequence_and_variation_selector(self):
        m = _msg(text=f"x {HEART_FIRE} y {STAR}\ufe0f")
        out = pe.apply(_Bot(), m, _cfg(), factory=_ent)
        self.assertEqual(out.text.count("<tg-emoji"), 2)
        self.assertIn(f">{HEART_FIRE}</tg-emoji>", out.text)

    def test_skin_tone_not_split(self):
        m = _msg(text="👍🏽 🔥🏽")
        self.assertIsNone(pe.apply(_Bot(), m, _cfg(), factory=_ent))

    def test_entity_mode_utf16_offsets(self):
        m = _msg(text=f"a😀{FIRE}b {STAR}", parse_mode=None)
        out = pe.apply(_Bot(), m, _cfg(), factory=_ent)
        got = [(e.offset, e.length, e.custom_emoji_id) for e in out.entities]
        self.assertEqual(got, [(3, 2, MAP[FIRE]), (7, 1, MAP[STAR])])

    def test_entity_mode_respects_existing_entities(self):
        text = f"{FIRE} link {STAR}"
        link = _ent(type="text_link", offset=7, length=2)
        bold = _ent(type="bold", offset=0, length=2)
        m = _msg(text=text, entities=[link, bold])
        out = pe.apply(_Bot(), m, _cfg(), factory=_ent)
        self.assertEqual(sum(1 for e in out.entities if e.type == "custom_emoji"), 1)
        self.assertEqual([e.offset for e in out.entities if e.type == "custom_emoji"], [0])

    def test_markdown_skipped(self):
        m = _msg(text=f"{FIRE} hi", parse_mode="Markdown")
        self.assertIsNone(pe.apply(_Bot(), m, _cfg(), factory=_ent))

    def test_inline_buttons_get_icon_and_original_untouched(self):
        b1 = _Obj(text=f"{FIRE} خرید", callback_data="a", icon_custom_emoji_id=None)
        b2 = _Obj(text="بدون ایموجی", callback_data="b", icon_custom_emoji_id=None)
        b3 = _Obj(text=FIRE, callback_data="c", icon_custom_emoji_id=None)
        b4 = _Obj(text=f"{STAR} ثابت", callback_data="d", icon_custom_emoji_id="999999")
        markup = _Obj(inline_keyboard=[[b1, b2], [b3, b4]])
        m = _msg(text="x", reply_markup=markup)
        out = pe.apply(_Bot(), m, _cfg(), factory=_ent)
        rows = out.reply_markup.inline_keyboard
        self.assertEqual((rows[0][0].text, rows[0][0].icon_custom_emoji_id), ("خرید", MAP[FIRE]))
        self.assertEqual(rows[0][1].icon_custom_emoji_id, None)
        self.assertEqual(rows[1][0].text, FIRE)
        self.assertEqual(rows[1][1].icon_custom_emoji_id, "999999")
        self.assertEqual(markup.inline_keyboard[0][0].text, f"{FIRE} خرید")

    def test_reply_keyboard_never_touched(self):
        b = _Obj(text=f"{FIRE} منو")
        m = _msg(text="x", reply_markup=_Obj(keyboard=[[b]]))
        self.assertIsNone(pe.apply(_Bot(), m, _cfg(), factory=_ent))
        self.assertEqual(b.text, f"{FIRE} منو")

    def test_buttons_toggle_off(self):
        b = _Obj(text=f"{FIRE} خرید", icon_custom_emoji_id=None)
        m = _msg(text="x", reply_markup=_Obj(inline_keyboard=[[b]]))
        self.assertIsNone(pe.apply(_Bot(), m, _cfg(buttons=False), factory=_ent))

    def test_caption_and_media_group(self):
        m = _Obj(caption=f"{FIRE} c", caption_entities=None, parse_mode=_Default("parse_mode"),
                 reply_markup=None, business_connection_id=None, inline_message_id=None)
        out = pe.apply(_Bot(), m, _cfg(), factory=_ent)
        self.assertIn("<tg-emoji", out.caption)
        item = _Obj(caption=f"{STAR} a", caption_entities=None, parse_mode=_Default("parse_mode"))
        group = _Obj(media=[item, _Obj(caption=None, caption_entities=None, parse_mode=None)],
                     reply_markup=None, business_connection_id=None, inline_message_id=None)
        out = pe.apply(_Bot(), group, _cfg(), factory=_ent)
        self.assertIn("<tg-emoji", out.media[0].caption)
        self.assertNotIn("<tg-emoji", item.caption)

    def test_answer_callback_text_ignored(self):
        m = _Obj(text=f"{FIRE} done", show_alert=False, reply_markup=None)
        self.assertIsNone(pe.apply(_Bot(), m, _cfg(), factory=_ent))

    def test_field_cap(self):
        m = _msg(text=FIRE * 80)
        out = pe.apply(_Bot(), m, _cfg(), factory=_ent)
        self.assertEqual(out.text.count("<tg-emoji"), pe.MAX_PER_FIELD)

    def test_extract_pairs_utf16(self):
        text = f"😀{FIRE}x{STAR}\ufe0f"
        ents = [_ent(type="custom_emoji", offset=2, length=2, custom_emoji_id="1111111"),
                _ent(type="custom_emoji", offset=5, length=2, custom_emoji_id="2222222"),
                _ent(type="bold", offset=0, length=1)]
        self.assertEqual(pe.extract_pairs(text, ents), [(FIRE, "1111111"), (STAR, "2222222")])

    def test_map_storage_roundtrip_and_validation(self):
        db = _Db()
        changed, rejected = pe.add_pairs(db, [(f"{FIRE}\ufe0f", "12345678"), ("bad", "abc"), (STAR, "87654321")])
        self.assertEqual((changed, rejected), (2, 0))
        self.assertEqual(pe.load_map(db), {FIRE: "12345678", STAR: "87654321"})
        self.assertEqual(pe.add_pairs(db, [(FIRE, "12345678")])[0], 0)
        self.assertEqual(pe.remove_keys(db, [FIRE, "🙂"]), 1)
        pe.clear_map(db)
        self.assertEqual(pe.load_map(db), {})

    def test_pack_first_wins_when_not_overwriting(self):
        db = _Db()
        pe.add_pairs(db, [(FIRE, "11111111"), (FIRE, "22222222")], overwrite=False)
        self.assertEqual(pe.load_map(db)[FIRE], "11111111")

    def test_suspend_after_failures(self):
        bot = _Bot()
        for _ in range(pe.SUSPEND_AFTER_FAILURES):
            pe.note_failure(bot)
        self.assertTrue(pe._suspended(bot))

    def test_business_and_inline_messages_skipped(self):
        import asyncio
        db = _Db()
        db.values.update({pe.KEY_ENABLED: "1", pe.KEY_MAP: json.dumps(MAP, ensure_ascii=False)})
        m = _msg(text=f"{FIRE} x", business_connection_id="bc")
        self.assertIsNone(asyncio.run(pe.prepare(_Bot(), m, db)))
        pe.invalidate()
        out = asyncio.run(pe.prepare(_Bot(), _msg(text=f"{FIRE} x"), db))
        self.assertIsNotNone(out)

    def test_emoji_error_detection(self):
        self.assertTrue(pe.is_emoji_error(Exception("Bad Request: can't parse entities")))
        self.assertFalse(pe.is_emoji_error(Exception("Bad Request: chat not found")))


if __name__ == "__main__":
    unittest.main()
