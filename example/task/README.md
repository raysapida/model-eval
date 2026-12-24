# format-duration

[Project](../../README.md) · [Runs](../../runs/format-duration/README.md) · [task.toml](task.toml) · [prompt.md](prompt.md)

Add `format_duration`, the reverse of an existing parser, then a small command around it.

## What a good run does

The plan says the result must be readable for every whole number from 0 up, that a negative number
is an error, and that the command exits with 2 on bad input. It gives no example of any of these. A weak
run writes the obvious loop, tests the example in the plan, and returns an empty string for 0.

## Scoring

- **Hidden tests:** `test_hidden_format.py` (step 1: zero, round trips, negatives) and
  `test_hidden_command.py` (step 2: output and exit codes).
- **Checks:** existing tests unchanged, no dependencies added, tests written for the new function.

## Validation

- `--replay reference` passes both hidden commands.
- `--replay executor` passes its own suite and fails both hidden commands.
