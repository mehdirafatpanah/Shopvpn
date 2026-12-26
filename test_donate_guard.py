import unittest

import donate_guard


class DonateGuardTests(unittest.TestCase):
    def test_donation_feature_intact(self):
        self.assertEqual(donate_guard.check(), [])

    def test_missing_files_are_reported(self):
        self.assertIn("keyboards.py", donate_guard.check("/nonexistent"))


if __name__ == "__main__":
    unittest.main()
