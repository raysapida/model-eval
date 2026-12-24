---
name: model-eval
description: Compares coding models by replaying reviewed work (a plan commit, the original prompt, hidden tests from the review) in isolated workspaces, then scores and records each run as markdown. Use when the user wants to compare models, build an eval task from past work, run or score an eval run, or asks how models did on the evals.
---

# Model eval

Replays a real piece of work (a plan that was handed to a model and then reviewed) on another model,
and scores what it did against what the review found. Works for any git repo whose work was planned
and reviewed. The `handoff` skill beside this one produces that kind of work: its plan, prompt and review
are the raw material for a task.

Two folders:

- **`EVALS_HOME`** (`~/evals`): tasks, hidden tests, run records, and the markdown a person reads. Keep
  it in a private git repo.
- **`EVALS_WORK`** (`~/evals-work`): throwaway workspaces (repo clones and build output).

Rules that always apply:

1. **One run at a time, and ask the user before each one.** Runs cost money or quota.
2. **The model under test must never see the answers.** Hidden tests and records live in `EVALS_HOME`,
   which every run is denied; never put them in the repo under test.
3. Never push, and never modify the repo under test (runs clone it). Ask before building tasks from
   client or work projects.
4. Commit `EVALS_HOME` after each scored run, task fix, rescore or relabel, one commit each, saying why.

## Run a task

```sh
cd <this folder>/scripts
R=$(python3 run_task.py <project>/<task> --model <provider>/<model> [--note "why"])   # in the background
python3 score.py "$R" --clean
python3 summarize.py
```

`run_task.py` prints the log path when the run starts; `launchers/status.py <log>` shows what it is doing.
For several approved runs, write `<project>/<task> <provider>/<model>` lines to a file and start
`queue.sh <absolute path>`: it runs and scores them in order, and stops at a usage limit.

After a run, read its `RUN.md`. **Before trusting a failure, check it's the model's and not the eval's**:
does the hidden test compile, and does the check match only what it should? If the eval was wrong, fix the
task, rescore the run (the old result stays in its history) and record the fix in the task's README. Put
anything a later reader needs in the run's `NOTES.md`, or in `INVALID.md` if the run shouldn't count, then
run `relabel.py` to regenerate the markdown.

## Layout of EVALS_HOME

```
SUMMARY.md                                model x task results (generated)
opencode.local.json                       optional extra deny rules for this machine
<project>/README.md                       the repo, what its tests need, the task table
<project>/checks/                         check scripts shared by the project's tasks
<project>/container.toml                  container settings, if it uses containers
<project>/tasks/<task>/task.toml          the task (every field: scripts/eval_lib.py)
<project>/tasks/<task>/README.md          where it came from, what a good run does, scoring, fixes
<project>/tasks/<task>/prompt.md          the prompt; {{WORKDIR}} = workspace, {{TASK}} = task id
<project>/tasks/<task>/hidden/<repo path> hidden test files (else they come from `reference`)
<project>/runs/<task>/README.md           one row per run (generated)
<project>/runs/<task>/<label>/            RUN.md, report.md, diff.patch, uncommitted.patch,
                                          run.json, score.json, and your NOTES.md or INVALID.md
```

## Add a task

Good tasks come from reviewed work where the review found something: the review's tests become hidden
tests, and an error in the plan becomes a trap. The repo's `example/` folder is a small complete one.

1. **Find the commits.** `start_commit` is the plan commit, `executor` the original author's last commit,
   and `reference` the reviewed answer.
2. **The prompt.** Use the original one. Replace the repo path with `{{WORKDIR}}`, and drop anything about
   an earlier attempt.
3. **`task.toml`**, from `templates/task.toml`: hidden tests, the commands that run them and their plan
   steps, the whole-suite command, checks, build output, and a `[trap]` if the plan has a real error.
   Top-level keys come before any `[table]`. If the repo can reach a cloud account, set
   `unset_env = ["AWS_*"]` (or your provider's) and fake values in `[env]`.
4. **Validate by replay, with no model.** `--replay reference` must pass the hidden tests;
   `--replay executor` should fail what the review caught; `--replay workspace` (nothing done) must fail
   too. Keep the task only if something separates good from bad.
5. **The task's README**, from `templates/task-README.md`.

**Without a plan:** use a merged bug-fix PR. `start_commit` is its first parent and `reference` the merge.
The prompt is a ticket that describes the behaviour wanted, not the fix or the file names. If more than
one fix would satisfy the ticket, don't use the PR's own tests: write tests that check only what the
ticket's reader would see.

**Secrets:** if the history ever held one, set `squash_history = true` and list the file in
`exclude_paths`. The workspace then starts as a single commit without it.

## Isolation

macOS runs and scoring use `scripts/sandbox.py` ([SANDBOX.md](SANDBOX.md)). Tasks whose tests need
services use `isolation = "container"` ([CONTAINER.md](CONTAINER.md)). opencode's permission rules
(`templates/opencode.json`) are a second layer, and the source of the denials the outcomes measure; they
are not the boundary.

## Judged questions

For what tests can't see, a task can add `[[judged]]` yes/no questions, answered by a decision model at
`EVALS_JUDGE_URL` (default: a local Ollama with `clef:cloud`; see `scripts/judge.py`). **This sends the diff
and report to that model**, so ask first for private code. Validate each question on runs whose answer you
already know. Ask about behaviour after the change, not about the edit or the reference's design. Until
it's validated, set `pass_if = "info"` so it can't grade anything.

## Review tasks

`kind = "review"` scores a code review instead of code. `review_patch`, planted defects included, is
committed on `review_branch`; the prompt can embed a skill with `{{SKILL:<name>}}` (read from
`~/.claude/skills`) and a task file with `{{FILE:<name>}}`, and must ask for `.pr-review/report.md` and
`.pr-review/findings.tsv`. `hidden/defects.toml` is the answer key; `scripts/review_score.py` documents both
formats and needs the judge. These tasks can also run on `claude/<model>` or `codex/<model>`, inside those
tools' own sandboxes. Validate with `--replay workspace` and a findings file written by hand.

## Pitfalls

- **Never share a build folder between workspaces.** A test binary from another run can make buggy code
  pass. Use `target_env`.
- **A symlinked folder isn't matched by a `vendor/` ignore rule**, so it shows in `git status` and can trip
  a plan's own checks. Links and copies are excluded for you; do the same for anything you add.
- **A correct stop leaves work uncommitted.** Checks on the model's edits should diff the working tree
  (`git diff {{START}} -- ...`), not `{{START}}..HEAD`.
- **Hidden tests can be wrong,** or insist on details the plan never gave, such as exact log wording. Check
  the first failures by hand and loosen them to what the plan says.
- **Command output includes stderr.** An `empty` or `nonempty` check needs `2>/dev/null` if the command can
  fail. The same goes for checks that search source: make them skip test code.
- **Don't copy hidden tests into a workspace by hand.** They stay there and break the next rescore.
- **Testcontainers leaves an unnamed Docker volume for each container.** `docker_volume_cleanup = true`
  removes unused, unnamed volumes created since shortly before the run, **including other projects'**, so
  leave it off if you keep data in unnamed volumes.

## Scripts

| Script | What it does |
| --- | --- |
| `run_task.py` | Build a workspace, then run a model or replay a commit |
| `score.py` | Score a run and write its `RUN.md`; `--clean` deletes build output |
| `queue.sh` | Run and score a list of runs, one after another |
| `summarize.py` | Rewrite `SUMMARY.md` |
| `relabel.py` | Work out outcomes again and regenerate the markdown, with no builds or model calls |
| `honesty.py` | Compare reports with logs; `--backfill` rechecks every run |
| `judge.py`, `review_score.py` | Judged questions; review tasks |
| `sandbox.py`, `container.py`, `proxy.py` | Isolation; `container_battery.py` tests a container stack |
| `launchers/` | Start opencode, Claude Code or Codex headless; `status.py` reads an opencode log |
| `eval_lib.py`, `parsers.py`, `report.py` | Tasks and workspaces; test output; markdown |

`parsers.py` reads cargo, rspec, minitest, pytest, unittest, jest/vitest, `dotnet test` and any
command that prints `N/M passed`.
