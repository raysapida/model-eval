import unittest

from durations import parse_duration


class ParseTest(unittest.TestCase):
    def test_units(self):
        self.assertEqual(parse_duration("1h30m"), 5400)
        self.assertEqual(parse_duration("2d"), 172800)

    def test_rejects_other_text(self):
        for text in ("", "soon", "1h 30m", "5"):
            with self.assertRaises(ValueError):
                parse_duration(text)


if __name__ == "__main__":
    unittest.main()
