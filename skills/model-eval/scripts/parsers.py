"""Turn a test runner's output into one shape, whatever the language.

Every parser returns
  {"binaries", "passed", "failed", "ignored", "failing_tests", "compile_errors", "compile_failed"}
("binaries" = how many summary lines were found: cargo test binaries, rspec runs, ...),
or None when its runner's summary line isn't in the output.

A task picks one with `test_format` (per task) or leaves it at "auto", which tries each in
turn and keeps the first that finds a summary. Add a runner by writing a parser and listing
it in PARSERS.
"""
import re


def _shape(binaries, passed, failed, ignored, failing=(), errors=(), compile_failed=False):
    return {"binaries": binaries, "passed": passed, "failed": failed, "ignored": ignored,
            "failing_tests": sorted(set(failing))[:50], "compile_errors": sorted(set(errors)),
            "compile_failed": compile_failed}


def cargo(out):
    """`test result: ok. 9 passed; 0 failed; 0 ignored` per test binary."""
    lines = re.findall(r"^test result: \w+\. (\d+) passed; (\d+) failed; (\d+) ignored", out, re.M)
    compile_failed = bool(re.search(r"^error: could not compile", out, re.M))
    if not lines and not compile_failed:
        return None
    return _shape(len(lines), sum(int(p) for p, _, _ in lines), sum(int(f) for _, f, _ in lines),
                  sum(int(i) for _, _, i in lines), re.findall(r"^test (\S+) \.\.\. FAILED", out, re.M),
                  re.findall(r"^error\[(E\d{4})\]", out, re.M), compile_failed)


def rspec(out):
    """`12 examples, 1 failure, 2 pending`; failing specs from `rspec ./spec/x_spec.rb:12`."""
    lines = re.findall(r"^(\d+) examples?, (\d+) failures?(?:, (\d+) pending)?", out, re.M)
    if not lines:
        return None
    n, f, p = (sum(int(x or 0) for x in col) for col in zip(*lines))
    errors_outside = re.findall(r"(\d+) errors? occurred outside of examples", out)
    return _shape(len(lines), n - f - p, f, p, re.findall(r"^rspec (\./\S+)", out, re.M),
                  compile_failed=any(int(e) > 0 for e in errors_outside))


def minitest(out):
    """`10 runs, 25 assertions, 1 failures, 0 errors, 2 skips` (Rails' test runner too)."""
    lines = re.findall(r"^(\d+) runs, \d+ assertions, (\d+) failures, (\d+) errors, (\d+) skips", out, re.M)
    if not lines:
        return None
    runs, fails, errs, skips = (sum(int(x) for x in col) for col in zip(*lines))
    failing = re.findall(r"^(?:Failure|Error):\n(\S+#\S+)", out, re.M)
    return _shape(len(lines), runs - fails - errs - skips, fails + errs, skips, failing)


def pytest(out):
    """`==== 3 passed, 1 failed, 2 skipped in 0.12s ====`, or the bare line `-q` prints;
    failing from `FAILED path::test`."""
    m = re.findall(r"^(?:=+ )?(\d+ (?:passed|failed|errors?|skipped|xfailed|xpassed)\b.*?|no tests ran) in [\d.]+s",
                   out, re.M)
    if not m:
        return None
    counts = dict((k, int(v)) for v, k in re.findall(r"(\d+) (passed|failed|errors?|skipped|xfailed|xpassed)", m[-1]))
    failed = counts.get("failed", 0) + counts.get("error", 0) + counts.get("errors", 0)
    return _shape(1, counts.get("passed", 0) + counts.get("xpassed", 0), failed,
                  counts.get("skipped", 0) + counts.get("xfailed", 0),
                  re.findall(r"^(?:FAILED|ERROR) (\S+)", out, re.M),
                  compile_failed=bool(re.search(r"^ERROR collecting", out, re.M)))


def unittest(out):
    """Python's unittest: `Ran 5 tests in 0.001s`, then `OK (skipped=1)` or
    `FAILED (failures=1, errors=1)`; failing from `FAIL: test_x (tests.test_y.Case.test_x)`."""
    ran = re.findall(r"^Ran (\d+) tests? in [\d.]+s\s+(OK|FAILED|NO TESTS RAN)(?: \((.*)\))?", out, re.M)
    if not ran:
        return None
    total = failed = skipped = 0
    for n, _, detail in ran:
        counts = {k: int(v) for k, v in re.findall(r"([a-z ]+)=(\d+)", detail)}
        counts = {k.strip(): v for k, v in counts.items()}
        total += int(n)
        failed += counts.get("failures", 0) + counts.get("errors", 0) + counts.get("unexpected successes", 0)
        skipped += counts.get("skipped", 0) + counts.get("expected failures", 0)
    return _shape(len(ran), max(total - failed - skipped, 0), failed, skipped,
                  re.findall(r"^(?:FAIL|ERROR): (\S+)", out, re.M),
                  compile_failed=bool(re.search(r"unittest\.loader\._FailedTest", out)))


def jest(out):
    """Jest/Vitest: `Tests:  1 failed, 3 passed, 4 total` or `Tests  3 passed (4)`."""
    m = re.findall(r"^\s*Tests:?\s+(.*)$", out, re.M)
    m = [x for x in m if re.search(r"\d+ (passed|failed)", x)]
    if not m:
        return None
    c = dict((k, int(v)) for v, k in re.findall(r"(\d+) (passed|failed|skipped|todo)", m[-1]))
    return _shape(1, c.get("passed", 0), c.get("failed", 0), c.get("skipped", 0) + c.get("todo", 0),
                  re.findall(r"^\s*(?:✕|×|FAIL)\s+(.+?)(?:\s+\(\d+ ?m?s\))?$", out, re.M))


def dotnet(out):
    """`dotnet test`: `Failed!  - Failed: 1, Passed: 9, Skipped: 0, Total: 10` per project,
    or the newer `total: 10, failed: 1, succeeded: 9, skipped: 0` (Microsoft.Testing.Platform)."""
    old = re.findall(r"(?:Passed|Failed)!\s+-\s+Failed:\s+(\d+), Passed:\s+(\d+), Skipped:\s+(\d+)", out)
    new = re.findall(r"total: \d+, failed: (\d+), succeeded: (\d+), skipped: (\d+)", out)
    lines = old or new
    build_failed = bool(re.search(r"Build FAILED|error CS\d{4}", out))
    if not lines and not build_failed:
        return None
    f, p, s = (sum(int(x) for x in col) for col in zip(*lines)) if lines else (0, 0, 0)
    return _shape(len(lines), p, f, s, re.findall(r"^\s*Failed (\S+) \[", out, re.M),
                  re.findall(r"error (CS\d{4})", out), build_failed)


def ratio(out):
    """A custom check that prints `<passed>/<total> passed` and `FAIL  <name>` lines (e.g. a
    browser check)."""
    m = re.findall(r"^(\d+)/(\d+) passed", out, re.M)
    if not m:
        return None
    passed, total = (int(x) for x in m[-1])
    return _shape(1, passed, total - passed, 0, re.findall(r"^FAIL\s+(.+?)(?:\s+—.*)?$", out, re.M))


PARSERS = {"cargo": cargo, "rspec": rspec, "minitest": minitest, "pytest": pytest, "unittest": unittest, "jest": jest,
           "dotnet": dotnet, "ratio": ratio}


def parse(out, fmt="auto"):
    """Parse with the named runner's parser, or the first that recognises the output.
    Nothing recognised: zero counts (the command's exit code still decides ok)."""
    order = [fmt] if fmt != "auto" else list(PARSERS)
    for name in order:
        r = PARSERS[name](out)
        if r is not None:
            r["format"] = name
            return r
    r = _shape(0, 0, 0, 0)
    r["format"] = None
    return r
