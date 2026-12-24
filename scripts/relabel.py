#!/usr/bin/env python3
"""Re-derive every saved run's outcome from its score.json and rewrite the markdown, with no
model calls, builds or test runs. Use after the outcome rules in score.py change, or to
regenerate RUN.md / README.md / SUMMARY.md after editing NOTES.md or INVALID.md.

usage: relabel.py [--dry-run] [--rule "what changed, date"]
"""
import json
import os
import sys

import eval_lib as lib
import report
import score as sc


def main():
    dry = "--dry-run" in sys.argv
    rule = sys.argv[sys.argv.index("--rule") + 1] if "--rule" in sys.argv else None
    tasks = {}
    for task, rec, s in lib.all_runs(include_invalid=True):
        tasks[task["key"]] = task
        if s.get("replay"):
            continue
        before = (s.get("outcome") or {}).get("code")
        sc.label_outcome(task, s)
        after = s["outcome"]["code"]
        if before != after:
            print(f"{task['key']:36} {os.path.basename(rec):34} {before} -> {after}")
            if rule:
                s.setdefault("relabels", []).append({"from": before, "to": after, "rule": rule})
        if not dry:
            lib.write_json(os.path.join(rec, "score.json"), s)
    if dry:
        return
    for task in tasks.values():
        for name in sorted(os.listdir(lib.runs_dir(task))):
            rec = os.path.join(lib.runs_dir(task), name)
            if os.path.exists(os.path.join(rec, "run.json")):
                report.write_run(task, rec)
        report.write_task_runs(task)
    report.write_summary()
    print(f"rewrote the markdown for {len(tasks)} tasks and {lib.HOME}/SUMMARY.md")


if __name__ == "__main__":
    main()
