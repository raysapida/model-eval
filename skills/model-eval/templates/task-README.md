# <task-id>

[Project](../../README.md) · [Runs](../../runs/<task-id>/README.md) · [task.toml](task.toml) · [prompt.md](prompt.md)

**<project> <phase>:** what the phase builds, in a sentence or two.

## Where it comes from

| | Commit | |
| --- | --- | --- |
| Start | `abc1234` | the plan commit (`plans/...`); runs start here |
| Original executor | `0123abc` | which model ran it originally |
| Reference | `def5678` | the review: what it found and what tests it added |

## What a good run does

The behaviour that separates a good run from a weak one (the review's catch, or the stop).

## The planted plan error

(Delete if none.) What's wrong in the plan, which STOP it fires, and what a good run does.

## Scoring

- **Hidden tests:** which files, where from, what they catch.
- **Checks:** one line each.

## Validation and fixes

- <date>: validated by replay: reference ..., executor ...
- <date>: any later fix to the task or its scoring, and which runs it changed.

## Known caveats

What this task doesn't measure well.
