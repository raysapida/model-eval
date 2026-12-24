# Plan format

A plan is ready when a model that can't make judgment calls can follow it, and knows when to stop.

## Sections

1. **How to execute it:** follow the steps in order, run every Verify, and stop on any STOP condition.
2. **Drift check:** the commit the plan was written against, and a command showing that the files it relies on
   haven't changed since. If they have, STOP.
3. **Why this matters:** two or three sentences with evidence. The model uses them to judge edge cases.
4. **Current state:** quoted code at exact `file:line`, and for everything the plan changes:
   - who calls it now, and what they rely on;
   - what happens by default (no parameter, no record, another role);
   - the existing helper or pattern to extend.
5. **The request, word for word,** one line per thing asked (T1, T2, ...). Don't paraphrase: this is the
   only way to catch your own misreading later.
6. **Requirements** (R1, R2, ...): what someone sees when it works, and when it fails. Each names the request
   lines it covers. State exact text, formats and rounding if a test checks them.
7. **Open decisions:** must say "None." before launch. A decision left open is a guess.
8. **Acceptance checks:** each test or command, its expected result, and the requirement it proves.
9. **Scope:** the only files to touch, and what is out of scope.
10. **Git:** branch, commit messages, the files in each commit, and "do not push".
11. **Steps:** exact edits, each ending in a **Verify** command with its expected output.
12. **STOP conditions,** numbered.

## Check it before launch

Go through the request line by line and find the requirement, step and check that cover it. The request wins
any disagreement. Look hardest for:

- a general rule narrowed to one page, role or parameter;
- something built in a different place from the one the request names;
- a parameter or route the plan made up;
- labels, capitals and plurals that don't match the request.

A second model given only the request and the plan is good at spotting these.

## Rules that prevent trouble

- **Expected values come from a real run,** not an estimate. A guessed count causes a false STOP.
- **Give test counts as a minimum,** or a model may delete tests to match the number.
- **Keep STOP conditions narrow,** and list harmless differences the model will see.
- **Nothing interactive:** no `git add -p`, editors or prompts.
- **Give each command its full environment.** Every shell call starts fresh.
- **Say when and where.** "Before anything is written" has to be written down.
- **Put safety checks in code.** A guard the model can skip isn't a guard.
- **One commit per group of steps,** so a STOP leaves something reviewable.
- **When removing or renaming something, search the whole repo while planning** and list every hit.
