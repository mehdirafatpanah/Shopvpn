import unittest

import dedicated_sub as ds


class KaringButtonTests(unittest.TestCase):
    def test_karing_link_is_accepted_and_kept_verbatim(self):
        url = "karing://install-config?url=https%3A%2F%2Fx.test%2Fs&name=a"
        self.assertIsNone(ds.validate_custom_btn_value("dsub_custom_btn_url", url))
        button = ds.custom_button({"dsub_custom_btn_title": "Karing", "dsub_custom_btn_url": url})
        self.assertEqual(button["u"], url)

    def test_unsafe_schemes_stay_blocked(self):
        for url in ("javascript://alert(1)", "data://x", "file:///etc/passwd"):
            self.assertIsNotNone(ds.validate_custom_btn_value("dsub_custom_btn_url", url))


if __name__ == "__main__":
    unittest.main()
