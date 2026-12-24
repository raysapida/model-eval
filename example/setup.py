#!/usr/bin/env python3
"""Build the example: a small made-up repo with a plan, a flawed answer and a reviewed answer, and
the eval task that tells them apart. No model is called.

usage: setup.py        writes EVALS_WORK/example-source/durations   (the repo under test)
                              EVALS_HOME/example/tasks/format-duration  (the task)

commits/ holds the repo's history as folders, each laid over the one before:
  1-base       a module that parses "1h30m" into seconds
  2-plan       the plan a model is handed: runs start here
  3-executor   what a first model wrote (on a side branch): passes its own tests, misses two cases
  4-reference  the reviewed answer
"""
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "skills", "model-eval", "scripts"))
import eval_lib as lib  # noqa: E402

REPO = os.path.join(lib.WORK, "example-source", "durations")
PROJECT = os.path.join(lib.HOME, "example")
TASK = os.path.join(PROJECT, "tasks", "format-duration")
WHO = {"GIT_AUTHOR_NAME": "Example", "GIT_AUTHOR_EMAIL": "example@localhost",
       "GIT_COMMITTER_NAME": "Example", "GIT_COMMITTER_EMAIL": "example@localhost"}


def git(*args):
    return subprocess.run(["git", *args], cwd=REPO, env={**os.environ, **WHO}, check=True,
                          capture_output=True, text=True).stdout.strip()


def commit(folder, message):
    shutil.copytree(os.path.join(HERE, "commits", folder), REPO, dirs_exist_ok=True)
    git("add", "-A")
    git("-c", "commit.gpgsign=false", "commit", "--quiet", "-m", message)
    return git("rev-parse", "--short", "HEAD")


def main():
    for path in (REPO, PROJECT):
        if os.path.exists(path):
            raise SystemExit(f"already exists: {path} (delete it to rebuild the example)")
    os.makedirs(REPO)
    git("init", "--quiet", "-b", "main")
    commit("1-base", "Parse durations")
    start = commit("2-plan", "Plan: format durations")
    git("checkout", "--quiet", "-b", "first-try")
    executor = commit("3-executor", "Add format_duration and the format command")
    git("checkout", "--quiet", "main")
    reference = commit("4-reference", "Add format_duration, reviewed")

    shutil.copytree(os.path.join(HERE, "task"), TASK)
    shutil.copy(os.path.join(HERE, "project-README.md"), os.path.join(PROJECT, "README.md"))
    path = os.path.join(TASK, "task.toml")
    with open(path) as f:
        text = f.read()
    for key, value in (("REPO", REPO), ("START", start), ("EXECUTOR", executor), ("REFERENCE", reference)):
        text = text.replace(f"@{key}@", value)
    with open(path, "w") as f:
        f.write(text)
    print(f"repo: {REPO}\ntask: {TASK}")


if __name__ == "__main__":
    main()
