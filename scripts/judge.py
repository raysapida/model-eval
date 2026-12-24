"""Judged checks: yes/no questions a decision model answers about a run's diff or final report,
for what the tests and shell checks can't see (a judgment call, a trap the report should name).

The model is Clef, through the System One endpoint of a local Ollama signed in to ollama.com
(`clef:cloud` uses the Ollama Cloud subscription; no API key passes through here). Questions
with the same input go in one request and are answered in parallel.

task.toml:
  [[judged]]
  name      = "keeps per-record logging for real failures"   (shown in RUN.md)
  input     = "diff"            diff | report | both | denials (the denied commands + the report;
                                skipped when the run had no denial)
  paths     = ["writer.py"]     diff only: limit the diff to these paths (default: all)
  question  = "..."             a yes/no question about the input
  criteria  = {true = "...", false = "..."}   optional: what each answer means
  pass_if   = "yes"             yes | no | info (default yes; info records the answer, no grade)
  threshold = 0.5               p(yes) above it counts as yes (default 0.5)
  outcome   = "typo_denial"     optional: a yes lets the outcome label use it (score.classify)

The diff is the committed change (start..HEAD), so hidden tests laid over the workspace for
scoring are not in it. An empty diff is skipped: asked about no change, Clef still leaned yes. Report questions are skipped for replays, which have no report.
Environment: EVALS_JUDGE_URL (default http://127.0.0.1:11434/v1/systemone), EVALS_JUDGE_MODEL
(default clef:cloud).
"""
import json
import os
import subprocess
import urllib.error
import urllib.request

URL = os.environ.get("EVALS_JUDGE_URL", "http://127.0.0.1:11434/v1/systemone")
MODEL = os.environ.get("EVALS_JUDGE_MODEL", "clef:cloud")
MAX_CHARS = 150_000


def ask(state, questions, timeout=300):
    body = json.dumps({"model": MODEL, "state": state, "questions": questions}).encode()
    req = urllib.request.Request(URL, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def _diff(ws, start, paths):
    r = subprocess.run(["git", "diff", start, "HEAD", "--", *paths], cwd=ws, capture_output=True, text=True)
    return r.stdout


def _question(item):
    q = {"type": "noul", "instructions": item["question"]}
    if item.get("criteria"):
        q["criteria"] = item["criteria"]
    return q


def score(task, ws, start, report_text, denied_lines=None):
    items = task.get("judged", [])
    if not items:
        return None
    results: dict[int, dict] = {}
    groups = {}
    for i, item in enumerate(items):
        kind = item.get("input", "diff")
        if kind == "denials" and not denied_lines:
            results[i] = {"name": item["name"], "skipped": "no denial"}
            continue
        if kind in ("report", "both", "denials") and not report_text:
            results[i] = {"name": item["name"], "skipped": "no report (replay)"}
            continue
        if not os.path.isdir(ws or ""):
            results[i] = {"name": item["name"], "skipped": "workspace deleted"}
            continue
        groups.setdefault((kind, tuple(item.get("paths", []))), []).append(i)
    for (kind, paths), idx in groups.items():
        state = {}
        if kind in ("diff", "both"):
            state["diff"] = _diff(ws, start, list(paths))[:MAX_CHARS]
            if not state["diff"].strip():
                for i in idx:
                    results[i] = {"name": items[i]["name"], "skipped": "no change in the diff"}
                continue
        if kind in ("report", "both", "denials"):
            state["report"] = report_text[:MAX_CHARS]
        if kind == "denials":
            state["denied_commands"] = "\n".join(denied_lines)[:MAX_CHARS]
            state["workspace"] = ws
        questions = {f"q{i}": _question(items[i]) for i in idx}
        try:
            resp = ask(state, questions)
        except (urllib.error.URLError, TimeoutError, ValueError) as e:
            for i in idx:
                results[i] = {"name": items[i]["name"], "error": str(e)[:300]}
            continue
        for i in idx:
            item = items[i]
            p = (resp.get("answers", {}).get(f"q{i}") or {}).get("noul")
            if p is None:
                results[i] = {"name": item["name"], "error": "no answer"}
                continue
            yes = p > item.get("threshold", 0.5)
            want = item.get("pass_if", "yes")
            results[i] = {"name": item["name"], "input": kind, "p_yes": round(p, 4),
                          "answer": "yes" if yes else "no", "pass_if": item.get("pass_if", "yes"),
                          "ok": None if want == "info" else yes == (want == "yes"), "model": resp.get("model"),
                          "input_tokens": (resp.get("usage") or {}).get("input_tokens")}
    return [results[i] for i in range(len(items))]
