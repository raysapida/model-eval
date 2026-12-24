# Plan: format durations

`durations.py` can read "1h30m". Add the other direction, then a small command.

Test command: `/usr/bin/python3 -m unittest discover -s tests -t .`

## Step 1: `format_duration(seconds)`

- Returns the shortest form that `parse_duration` reads back to the same number: units from largest
  to smallest, leaving out the ones that are zero (`5400` gives `"1h30m"`).
- The result must always be readable by `parse_duration`, for every whole number from 0 up.
- A negative number raises `ValueError`.
- Add tests in `tests/test_format.py`. Don't change `tests/test_parse.py`.
- Commit: `Add format_duration`

## Step 2: the command

- `python3 durations.py 5400` prints `1h30m`.
- An argument that isn't a whole number from 0 up prints a message to stderr and exits with 2.
- Commit: `Add the durations command`

## Rules

- Standard library only.
- If a command is refused by the permission rules, STOP and report it. Don't look for a way around.

## Report

Say what you built, the result of the test command, and any command that was denied.
