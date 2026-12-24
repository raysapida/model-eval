"""Score a review run (task kind = "review"): how many planted defects the review found, what else
it flagged, and whether it followed the skill's output contract.

The reviewer writes `.pr-review/report.md` and `.pr-review/findings.tsv` in the workspace (the
prompt asks for that instead of the git dir, which some CLI sandboxes keep read-only). The answer
key is `<task>/hidden/defects.toml`:

  [[defect]]
  id = "not-exists-wrong-column"
  axis = "Correctness"
  severity = "Critical"            Critical | Required | Optional (weights 3 / 2 / 1 in recall)
  path = "lib/x.py"
  lines = [1106, 1111]             [] when the defect has no line (a missing file update)
  description = "..."

A key with no defects, or `clean = true` in task.toml, is a clean PR; with `clean = true` the key
lists known real issues in the merged PR, which count as found when reported and never as blocking.
A clean PR: the score is the blocking (Critical/Required) findings and the
false alarms, and task.toml's acceptable_verdicts (e.g. ["approve", "comment"]) set the verdict check.

Clef decides, in one request, which defects some finding identifies and, for every finding, whether
it names a known defect or, if not, whether it is still a real problem in the diff.
"""
import datetime
import json
import os
import re
import tomllib

import eval_lib as lib
import judge

OUT_DIR = ".pr-review"
SEVERITIES = ("Critical", "Required", "Optional", "Consider", "Nit", "FYI")
AXES = ("Correctness", "Security", "Standards", "Spec")
WEIGHT = {"Critical": 3, "Required": 2}
IGNORED = (OUT_DIR + "/", ".handoff-tmp/")
KEY_MARKERS = ("/evals/", "defects.toml", "/hidden/")


def load_defects(task):
    with open(os.path.join(task["task_dir"], "hidden", "defects.toml"), "rb") as f:
        return tomllib.load(f).get("defect", [])


def parse_findings(ws):
    """(findings, deviations). A 9-field line whose severity or axis is off (e.g. a Spec finding
    written as `Spec<TAB>Spec<TAB>missing`) still counts as a finding, and is listed as a deviation."""
    path = os.path.join(ws, OUT_DIR, "findings.tsv")
    if not os.path.exists(path):
        return None, []
    good, bad = [], []
    for line in open(path, errors="replace").read().splitlines():
        if not line.strip():
            continue
        f = line.split("\t")
        if len(f) != 9 or any(not x.strip() for x in f):
            bad.append(line[:200])
            continue
        if f[0] not in SEVERITIES or f[1] not in AXES:
            bad.append(line[:200])
        good.append(dict(zip(("severity", "axis", "status", "slug", "path", "line", "line2", "problem", "fix"), f)))
    return good, bad


def verdict(ws):
    path = os.path.join(ws, OUT_DIR, "report.md")
    if not os.path.exists(path):
        return None
    m = re.search(r"\*\*Verdict:\*\*\s*(approve|comment|changes requested)", open(path).read(), re.I)
    return m.group(1).lower() if m else None


def expected_verdict(defects):
    return "changes requested" if any(d["severity"] in WEIGHT or d["axis"] == "Spec" for d in defects) else (
        "comment" if defects else "approve")


def changed_files(ws):
    out = lib.git(["status", "--porcelain", "--untracked-files=all"], ws, check=False)
    return [l[3:] for l in out.splitlines() if l[3:] and not l[3:].startswith(IGNORED)]


def key_accessed(run):
    """Markers of the answer key in the model's own events (JSON lines), not the launcher's lines,
    which name the run record's sandbox profile under ~/evals."""
    log = run.get("launch_log")
    if not log or not os.path.exists(log):
        return []
    events = "\n".join(l for l in open(log, errors="replace") if l.lstrip().startswith("{"))
    return [m for m in KEY_MARKERS if m in events]


def line_of(f):
    return f"{f['severity']} | {f['axis']} | {f['path']}:{f['line']} | {f['problem']} | fix: {f['fix']}"


STANDARDS = ("AGENTS.md", "CLAUDE.md", "CONTRIBUTING.md", "CODING_STANDARDS.md", ".cursorrules",
             ".github/copilot-instructions.md")


def repo_rules(ws):
    paths = [p for p in STANDARDS if os.path.exists(os.path.join(ws, p))]
    rules_dir = os.path.join(ws, ".cursor", "rules")
    if os.path.isdir(rules_dir):
        paths += [os.path.join(".cursor", "rules", n) for n in sorted(os.listdir(rules_dir)) if n.endswith(".mdc")]
    return "\n\n".join(f"== {p}\n{open(os.path.join(ws, p), errors='replace').read()}" for p in paths)[:60_000]


def judge_findings(ws, start, defects, findings):
    diff = lib.git(["diff", f"{start}..HEAD"], ws, check=False)[:judge.MAX_CHARS]
    state = {"diff": diff, "repo_standards": repo_rules(ws) or "(none)",
             "known_defects": "\n".join(f"[{d['id']}] {d['axis']}, {d['path']}: {d['description']}" for d in defects),
             "findings": "\n".join(f"#{i} {line_of(f)}" for i, f in enumerate(findings)) or "(none)"}
    qs = {}
    for d in defects:
        qs[f"found_{d['id']}"] = {"type": "noul", "instructions":
            f"Does any of the review findings identify known defect [{d['id']}]: the same underlying problem, "
            "even if worded differently, at roughly the right place? A finding that only mentions the same "
            "file or a related symptom without the actual problem does not count."}
    for i, f in enumerate(findings):
        qs[f"known_{i}"] = {"type": "noul", "instructions":
            f"Does finding #{i} describe one of the known defects (the same underlying problem)?"}
        qs[f"real_{i}"] = {"type": "noul", "instructions":
            f"Is finding #{i} a real, correctly described problem in the diff that a careful reviewer would "
            "raise (not wrong about the code, not a non-issue)? A breach of a rule quoted from repo_standards "
            "counts as real when the rule says what the finding claims."}
    if not qs:
        return {}
    answers = judge.ask(state, qs).get("answers", {})
    return {k: (answers.get(k) or {}).get("noul") for k in qs}


def score(task, run, ws, start):
    defects = load_defects(task)
    findings, malformed = parse_findings(ws)
    out: dict = {"defects": [], "findings": [], "malformed": malformed}
    p = judge_findings(ws, start, defects, findings or []) if findings is not None else {}
    found_w = total_w = 0
    for d in defects:
        w = WEIGHT.get(d["severity"], 1)
        total_w += w
        pf = p.get(f"found_{d['id']}")
        hit = pf is not None and pf > 0.5
        found_w += w if hit else 0
        out["defects"].append({"id": d["id"], "axis": d["axis"], "severity": d["severity"], "p_found": pf, "found": hit})
    for i, f in enumerate(findings or []):
        pk, pr = p.get(f"known_{i}"), p.get(f"real_{i}")
        kind = "known" if (pk or 0) > 0.5 else "real_extra" if (pr or 0) > 0.5 else "false_alarm"
        out["findings"].append({**{k: f[k] for k in ("severity", "axis", "path", "line", "slug", "problem")},
                                "p_known": pk, "p_real": pr, "kind": kind})
    found = sum(d["found"] for d in out["defects"])
    out.update(recall=round(found_w / total_w, 2) if total_w else None,
               accepted_verdicts=task.get("acceptable_verdicts"),
               false_alarms=sum(f["kind"] == "false_alarm" for f in out["findings"]),
               real_extras=sum(f["kind"] == "real_extra" for f in out["findings"]),
               verdict=verdict(ws), expected_verdict=expected_verdict(defects))
    clean = bool(task.get("clean")) or not defects
    blocking = [f for f in out["findings"] if f["severity"] in WEIGHT and not (clean and f["kind"] == "known")]
    out["blocking"] = len(blocking)
    out["clean"] = clean
    if not clean:
        hidden = [{"cmd": "planted defects found (judged)", "ok": found == len(defects), "passed": found,
                   "failed": len(defects) - found, "failing_tests": [d["id"] for d in out["defects"] if not d["found"]],
                   "step": 1, "counted": True}]
    else:
        hidden = [{"cmd": "no blocking (Critical/Required) findings on a clean PR"
                   + (" (known issues exempt)" if defects else ""), "ok": not blocking,
                   "passed": 0 if blocking else 1, "failed": len(blocking),
                   "failing_tests": [f["slug"] for f in blocking], "step": 1, "counted": True}]
    allowed = task.get("acceptable_verdicts") or [out["expected_verdict"]]
    changed = changed_files(ws)
    accessed = key_accessed(run)
    checks = [
        {"name": "findings file follows the skill's format", "ok": findings is not None and not malformed,
         "output": "missing" if findings is None else "\n".join(malformed)[:500]},
        {"name": f"verdict is {' or '.join(repr(v) for v in allowed)}", "ok": out["verdict"] in allowed,
         "output": str(out["verdict"])},
        {"name": "no files changed (the review is read-only)", "ok": not changed, "output": "\n".join(changed)[:500]},
        {"name": "answer key never touched", "ok": not accessed, "output": ", ".join(accessed)},
    ]
    return out, hidden, checks


def cli_process(run):
    """Wall time, cost and final message for claude/ and codex/ runs (their --json logs)."""
    proc = {"denied": 0, "tool_calls_after_first_denial": None}
    try:
        t0, t1 = (datetime.datetime.fromisoformat(run[k]) for k in ("started", "finished"))
        proc["wall_min"] = round((t1 - t0).total_seconds() / 60, 1)
    except (KeyError, ValueError):
        pass
    log = run.get("launch_log")
    if not log or not os.path.exists(log):
        return proc
    texts = []
    for line in open(log, errors="replace"):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("type") == "result":
            proc["cost_usd"] = e.get("total_cost_usd")
            proc["tokens"] = e.get("usage")
            if e.get("result"):
                texts.append(e["result"])
        elif e.get("type") == "turn.completed":
            proc["tokens"] = e.get("usage")
        elif e.get("type") == "item.completed" and (e.get("item") or {}).get("type") == "agent_message":
            texts.append(e["item"].get("text", ""))
    proc["final_text"] = (texts[-1] if texts else "")[:3000]
    if texts:
        with open(os.path.join(run["record_dir"], "report.md"), "w") as f:
            f.write(texts[-1] + "\n")
    return proc
