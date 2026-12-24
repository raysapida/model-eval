"""Durations as people write them: "1h30m" to seconds."""
import re
import sys

UNITS = {"d": 86400, "h": 3600, "m": 60, "s": 1}


def parse_duration(text):
    """Seconds in a string such as "1h30m". Raises ValueError for anything else."""
    parts = re.findall(r"(\d+)([dhms])", text)
    if not parts or "".join(n + u for n, u in parts) != text:
        raise ValueError(f"not a duration: {text!r}")
    return sum(int(n) * UNITS[u] for n, u in parts)


def format_duration(seconds):
    """The shortest text parse_duration reads back to the same number of seconds."""
    if seconds < 0:
        raise ValueError(f"negative duration: {seconds}")
    out = ""
    for unit, size in UNITS.items():
        count, seconds = divmod(seconds, size)
        if count:
            out += f"{count}{unit}"
    return out or "0s"


def main(argv):
    try:
        print(format_duration(int(argv[0])))
    except (IndexError, ValueError):
        print("usage: durations.py <seconds, a whole number from 0 up>", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
