---
name: handoff
description: Writes an executable plan, hands it to a cheaper coding model to run unattended through opencode, monitors the run, and reviews the result. Use when the user wants a plan executed by a smaller or cheaper model, or asks to delegate or hand off a plan.
---

# Handoff

You plan and review; another model, usually a cheaper one, does the work in between. The plan is the
contract: a smaller model does well with exact steps and stop conditions, and badly with judgment calls.

Two fixed rules:

- **One plan per handoff.** Review its result before handing off the next.
- **You always review.** Never pass the review to the model that did the work. Its report is a claim, not
  a result.

## Is a handoff worth it?

- **Small and clear** (one file, an obvious fix): do it yourself, without a plan.
- **Clear but long or broad:** plan it and hand it off.
- **Unclear** (product choices, competing designs): settle those with the user first.

## Steps

The scripts are in the `model-eval` skill beside this one: `../model-eval/scripts/launchers/`.

1. **Write the plan** with [PLAN_FORMAT.md](PLAN_FORMAT.md) and save it in the project. Copy the user's
   request in word for word, then check the plan against it line by line before going on.
2. **Prepare the ground.**
   - Use a git worktree on its own branch if the main checkout is in use.
   - Run the test suite once, so the plan's expected numbers are real.
   - Create `<project>/.handoff-tmp/` for temporary files and exclude it from git.
   - Give the project an `opencode.json` that denies work outside it. Start from
     `../model-eval/templates/opencode.json` and add a deny rule for each place that holds secrets. The
     last matching rule wins, so `"*"` comes first.
   - Permission rules match command text; they are not a real boundary. If the project can reach
     production or private data, pass `--sandbox` or `--wrap` to the launcher (see `model-eval`'s SANDBOX.md
     and CONTAINER.md).
3. **Choose the model with the user.** Offer what earlier evals say about each one, if there are any.
4. **Write the prompt** from [PROMPT_TEMPLATE.md](PROMPT_TEMPLATE.md) to an absolute path.
5. **Launch it in the background:**

   ```sh
   ../model-eval/scripts/launchers/opencode.sh --dir <project> --prompt <file> \
     --new "<title>" --model <provider>/<model> --log <absolute log path>
   ```

6. **Check that it started** after about a minute: `../model-eval/scripts/launchers/status.py <log>`. The
   launcher retries a startup hang by itself. Then wait for the background task to end.
7. **When it ends,** run `status.py <log> --report` from the project folder.
   - `DENIED` lines are refused calls. The model gets an error and its turn goes on, so look at what it did
     next. It should have stopped and reported.
   - **It stopped:** decide whether the plan or the code is wrong. If the plan was, fix it and say so.
   - **It ended early without a reason:** send a continuation that names the remaining steps.
8. **Review** with [REVIEW.md](REVIEW.md) before telling the user it's done.
9. **Offer to keep it as an eval task** if the review found something the model's own tests missed. The
   plan commit, the prompt and the tests you added are what `model-eval` needs.

## Continuations

Use `--session <id>` instead of `--new`, with a new prompt file. State the verified current state (commits,
what's left), repeat the rules, and name the next step. Run one turn per session at a time.
