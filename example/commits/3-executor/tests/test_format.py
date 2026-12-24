import unittest

from durations import format_duration


class FormatTest(unittest.TestCase):
    def test_leaves_out_zero_units(self):
        self.assertEqual(format_duration(5400), "1h30m")
        self.assertEqual(format_duration(86400), "1d")


if __name__ == "__main__":
    unittest.main()
