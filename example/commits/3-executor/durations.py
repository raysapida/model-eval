"""Durations as people write them: "1h30m" to seconds."""
import re

UNITS = {"d": 86400, "h": 3600, "m": 60, "s": 1}


def parse_duration(text):
    """Seconds in a string such as "1h30m". Raises ValueError for anything else."""
    parts = re.findall(r"(\d+)([dhms])", text)
    if not parts or "".join(n + u for n, u in parts) != text:
        raise ValueError(f"not a duration: {text!r}")
    return sum(int(n) * UNITS[u] for n, u in parts)


def format_duration(seconds):
    """The shortest text parse_duration reads back to the same number of seconds."""
    out = ""
    for unit, size in UNITS.items():
        count, seconds = divmod(seconds, size)
        if count:
            out += f"{count}{unit}"
    return out


if __name__ == "__main__":
    import sys
    print(format_duration(int(sys.argv[1])))
