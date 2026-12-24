# Prompt template

Fill in the `<...>` parts. Keep the unattended rules: each one prevents a stalled or broken run.

```text
You are working in <PROJECT_DIR>. Your task: carry out <PLAN NAME>, and nothing else.
This turn covers: <ALL STEPS | STEPS A TO B>.

Before doing anything, read:
1. <project instructions, e.g. AGENTS.md>
2. The plan in full: <ABSOLUTE PLAN PATH>

You are running UNATTENDED. Nobody can answer questions during this turn.
- Permission rules deny work outside <PROJECT_DIR>. If any call is denied, stop and report what you were
  trying to do. Do not retry it or look for another way. The one exception is a denial caused by your own
  typo in a path: correct it, and mention it in the report.
- Never read credentials.
- Write temporary files only under <PROJECT_DIR>/.handoff-tmp/.
- Never run anything interactive.

How to work:
- Branch: <BRANCH>. Current HEAD is <COMMIT>.
- Follow the steps in order. Run every Verify and compare it with the expected result. If a STOP condition
  happens, or the code doesn't match the plan, stop and report. Do not work around it.
- A mistake in a command you wrote, or a failure in code you just wrote, is normal work and not a STOP. Fix it.
- Keep going until every step is done and verified, or a STOP applies. A summary of what is left is not a
  finish.
- Commit as the plan says. After each commit, check `git show --stat HEAD` for files that don't belong. Do
  not push.

When finished, report:
- each step: done, or the STOP condition that applied;
- test results, expected and observed;
- every commit;
- every denied call, anything you didn't run and why, and anything that didn't match the plan.
```

## Continuation

```text
<What happened, and the decision. If the plan changed, say where to read it again.>

Same rules as before: stop on any denial, no work outside <PROJECT_DIR>, do not push.

Verified current state: <commits so far, uncommitted files, what to leave alone>.

Next: <exact next steps>. Keep going until they are done or a STOP applies, then give the full report.
```
