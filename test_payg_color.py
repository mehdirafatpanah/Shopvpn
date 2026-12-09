import unittest

try:
    import payg
except ModuleNotFoundError:
    payg = None


class _Db:
    def __init__(self, values):
        self.values = values

    def get_setting(self, key, default=""):
        return self.values.get(key, default)


class PaygColorTest(unittest.TestCase):
    def setUp(self):
        if payg is None:
            self.skipTest("bot dependencies not installed")

    def test_default_is_success(self):
        self.assertEqual(payg.get_payg_color(_Db({})), "success")

    def test_custom_and_none(self):
        self.assertEqual(payg.get_payg_color(_Db({"btn_payg_style": " Primary "})), "primary")
        self.assertEqual(payg.get_payg_color(_Db({"btn_payg_style": ""})), "")
        self.assertEqual(payg.get_payg_color(_Db({"btn_payg_style": "bogus"})), "")


if __name__ == "__main__":
    unittest.main()
