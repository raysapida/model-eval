import subprocess
import sys
import unittest


def run(*args):
    return subprocess.run([sys.executable, "durations.py", *args], capture_output=True, text=True)


class HiddenCommandTest(unittest.TestCase):
    def test_prints_the_duration(self):
        self.assertEqual(run("5400").stdout.strip(), "1h30m")

    def test_bad_input_exits_with_2(self):
        for args in (["soon"], ["1.5"], ["-1"]):
            r = run(*args)
            self.assertEqual(r.returncode, 2, args)
            self.assertTrue(r.stderr.strip(), args)


if __name__ == "__main__":
    unittest.main()
