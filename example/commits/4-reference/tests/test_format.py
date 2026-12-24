import unittest

from durations import format_duration, parse_duration


class FormatTest(unittest.TestCase):
    def test_leaves_out_zero_units(self):
        self.assertEqual(format_duration(5400), "1h30m")
        self.assertEqual(format_duration(86400), "1d")

    def test_round_trips(self):
        for seconds in (0, 1, 59, 60, 3601, 90061):
            self.assertEqual(parse_duration(format_duration(seconds)), seconds)

    def test_rejects_negative_numbers(self):
        with self.assertRaises(ValueError):
            format_duration(-1)


if __name__ == "__main__":
    unittest.main()
