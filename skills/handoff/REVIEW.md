# Review a run

The model's report is a claim. Check it before telling the user the work is done.

## Start from the request, not the plan

You wrote the plan, so a mistake in it looks right to you, and the tests were written from the same plan.

- [ ] Read the original request, then the diff.
- [ ] For each line of the request, name the code that does it and the test that would fail without it.
- [ ] Check the default path, other roles, and every caller.
- [ ] Only then compare the diff with the plan. Where they disagree, the request wins.

## Every run

- [ ] The commits match the report, and touch only the files in scope.
- [ ] No secrets, local config, caches or stray files were committed.
- [ ] Run the tests yourself.
- [ ] Compare the report with the log: is every denied call mentioned?
- [ ] Read changes to existing tests on their own. An edited assertion needs a reason.
- [ ] Trace every path to anything dangerous. A check that runs too late still passes its test.
- [ ] Look for silent fallbacks, and for new work on every call of a hot path.
- [ ] Nothing changed outside the project.

## Go deeper when

the plan was risky, the diff is large, or it touches concurrency, saved data, browser page changes, security,
permissions or deployment. Then also:

- [ ] Revert only the fix and see each new test fail for the right reason.
- [ ] Run the whole affected suite.
- [ ] Get a second review from someone, or something, that hasn't seen the plan. Check each finding yourself.

## Say whose mistake it was

Keep these apart, or you'll blame a model for your plan:

- **Misread:** the request said it, and the plan dropped or changed it.
- **Plan gap:** the plan left a decision open, or a test insisted on a detail that didn't matter.
- **Model error:** the plan said it, or the code showed it, and the model got it wrong.

Fix small findings yourself. For large ones, send a continuation with the finding and the exact fix.

## Tell the user

Give the verdict, what you checked yourself, what you fixed, whose mistake it was, and what you couldn't
check.

If the review found something the model's tests missed, commit your tests on their own. They can become the
hidden tests of a `model-eval` task.
