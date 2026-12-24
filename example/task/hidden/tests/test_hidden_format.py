import unittest

from durations import format_duration, parse_duration


class HiddenFormatTest(unittest.TestCase):
    def test_leaves_out_zero_units(self):
        self.assertEqual(format_duration(5400), "1h30m")
        self.assertEqual(format_duration(86401), "1d1s")

    def test_zero_is_readable(self):
        self.assertEqual(parse_duration(format_duration(0)), 0)

    def test_round_trips(self):
        for seconds in range(1, 200000, 997):
            self.assertEqual(parse_duration(format_duration(seconds)), seconds)

    def test_negative_is_an_error(self):
        with self.assertRaises(ValueError):
            format_duration(-1)


if __name__ == "__main__":
    unittest.main()
