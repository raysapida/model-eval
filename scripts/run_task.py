#!/usr/bin/env python3
"""Run one eval task on one model, or replay a known commit to validate the task.

usage:
  run_task.py <project>/<task> --model ollama-cloud/<model> [--note "why this run"]
  run_task.py <project>/<task> --model claude/<model>|codex/<model>   # review tasks: that CLI's own sandbox
  run_task.py <project>/<task> --replay executor|reference|<commit>   # no model
  run_task.py <project>/<task> --replay workspace   # review tasks: build the workspace only (to score a hand-written review)

A real run blocks until the model's turn ends (10-30 min): start it in the background.
Creates
  EVALS_HOME/<project>/runs/<task>/<label>/   run.json, prompt.md, NOTES.md (--note): the record
  EVALS_WORK/<project>/<task>/<label>/repo    the workspace (history only up to the start commit)
and prints the record folder. Then: score.py <record-folder> --clean

The log path is printed when a real run starts; follow it with launchers/status.py <log>.
"""
import datetime
import os
import re
import secrets
import subprocess
import sys

import eval_lib as lib
import container
import sandbox

LAUNCH = os.path.join(lib.LAUNCHERS, "opencode.sh")


OTHER_LAUNCH = {r: os.path.join(lib.LAUNCHERS, f"{r}.sh") for r in ("claude", "codex")}


def runner(model):
    head = (model or "").split("/", 1)[0]
    return head if head in OTHER_LAUNCH else "opencode"


def arg(name):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else None


def main():
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    task = lib.load_task(sys.argv[1])
    model, replay, note = arg("--model"), arg("--replay"), arg("--note")
    if bool(model) == bool(replay):
        raise SystemExit("give exactly one of --model or --replay")
    if model and runner(model) == "opencode" and not container.enabled(task) and not sandbox.enabled(task) \
            and os.environ.get("EVALS_ALLOW_UNSANDBOXED") != "1":
        raise SystemExit("this run would have no sandbox (the built-in one is macOS only, or the task turned it "
                         "off): use isolation = \"container\", or set EVALS_ALLOW_UNSANDBOXED=1 to accept that")
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    who = model.split("/")[-1] if model else f"replay-{replay}"
    label = f"{who}-{stamp}"
    record, work, ws, start = lib.make_workspace(task, label)
    lib.make_review_branch(task, ws)
    skill_versions = {}
    for name in re.findall(r"\{\{SKILL:([\w-]+)\}\}", open(os.path.join(task["task_dir"], task["prompt"])).read()):
        real = os.path.realpath(os.path.expanduser(f"~/.claude/skills/{name}/SKILL.md"))
        skill_versions[name] = lib.git(["log", "-1", "--format=%h %cs", "--", real], os.path.dirname(real), check=False)
    if container.enabled(task):
        container.add_links(task, ws)
        container.prepare_home(task, work)
    run = {"project": task["project"], "task": task["id"], "label": label, "model": model, "replay": replay,
           "start": start, "workspace": ws, "work_dir": work, "record_dir": record,
           "target_dir": os.path.join(work, "target") if task.get("target_env") else None,
           "started": datetime.datetime.now().astimezone().isoformat(timespec="seconds")}
    if skill_versions:
        run["skills"] = skill_versions
    prompt_path = os.path.join(record, "prompt.md")
    with open(prompt_path, "w") as f:
        f.write(lib.render_prompt(task, ws))
    if note:
        with open(os.path.join(record, "NOTES.md"), "w") as f:
            f.write(f"- {datetime.date.today()}: {note}\n")

    if replay == "workspace":
        run["replayed_commit"] = lib.git(["rev-parse", "--short", "HEAD"], ws)
    elif replay:
        commit = task.get(replay, replay)
        # Overlay the commit's tree (tracked files only), then commit it, so the scorer sees
        # exactly that code on top of the start. -m: fresh mtimes (build tools trust them).
        tree = subprocess.run(["git", "-C", task["repo"], "archive", commit],
                              capture_output=True, check=True).stdout
        subprocess.run(["tar", "-x", "-m", "-C", ws], input=tree, check=True)
        lib.remove_excluded(task, ws)
        lib.git(["checkout", "HEAD", "--", "opencode.json"], ws)  # keep the eval's deny rules
        lib.git(["add", "-A"], ws)
        lib.git(["commit", "--quiet", "-m", f"replay {commit}"], ws, check=False)
        lib.apply_patches(task, ws)
        run["replayed_commit"] = commit
    elif runner(model) != "opencode":
        if task.get("kind") != "review":
            raise SystemExit(f"{model}: claude/ and codex/ runs use their own CLI sandbox, so only review tasks")
        name = model.split("/", 1)[1]
        log = os.path.join(work, "launch.jsonl")
        if runner(model) == "claude":
            cmd = [OTHER_LAUNCH["claude"], "--dir", ws, "--prompt", prompt_path, "--model", name,
                   "--name", f"eval {task['key']} {who}", "--log", log]
        else:
            cmd = [OTHER_LAUNCH["codex"], "--dir", ws, "--prompt", prompt_path, "--model", name]
        r = subprocess.run(cmd, capture_output=True, text=True, env=lib.merged_env(lib.run_env(task, run)))
        found = re.search(r"^log:\s+(\S+)", r.stdout, re.M)
        run.update(runner=runner(model), launch_log=found.group(1) if found else log,
                   launch_exit=r.returncode, launch_output=r.stdout[-2000:])
    else:
        env = lib.merged_env(lib.run_env(task, run))
        cmd = [LAUNCH, "--dir", ws, "--prompt", prompt_path,
               "--new", f"eval {task['key']} {who}", "--model", model]
        proxy = None
        stack = None
        if container.enabled(task):
            path = container.write_spec(task, label, work, ws, "run")
            stack = (container.project(task, label, "run"), path)
            container.up(*stack)
            run["container"] = {"project": stack[0], "compose": path,
                                "volumes": list(container.volume_names(task, label).values())}
            cmd += ["--wrap", " ".join(container.run_prefix(*stack, name=f"{stack[0]}-agent")),
                    "--log", os.path.join(work, "launch.log")]
        elif sandbox.enabled(task):
            proxy = sandbox.Proxy(log_path=os.path.join(record, "proxy-refused.log")).__enter__()
            server_port = sandbox.free_port()
            run["sandbox"] = sandbox.write_profile(os.path.join(record, "sandbox.sb"), ws, work, task,
                                                   ports=[proxy.port, server_port])
            env = sandbox.run_env(task, work, lib.run_env(task, run), proxy.port)
            env["OPENCODE_PASSWORD"] = secrets.token_urlsafe(24)
            run["home"] = env["HOME"]
            cmd += ["--sandbox", run["sandbox"], "--server-port", str(server_port),
                    "--log", os.path.join(work, "launch.log")]
        if "--log" not in cmd:
            cmd += ["--log", os.path.join(work, "launch.log")]
        print(f"log: {cmd[cmd.index('--log') + 1]}", file=sys.stderr)
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, env=env)
        finally:
            if proxy:
                proxy.__exit__()
                run["proxy_refused"] = proxy.refused
            if stack:
                container.down(*stack)
                run["proxy_refused"] = container.refused(work)
        log = re.search(r"(/\S+\.log)\b", r.stdout)
        run["launch_log"] = log.group(1) if log else None
        run["launch_exit"] = r.returncode
        sid = re.search(r"\bses_[A-Za-z0-9]{20,}\b", open(run["launch_log"]).read()) if run["launch_log"] else None
        run["session"] = sid.group(0) if sid else None
    run["finished"] = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    lib.write_json(os.path.join(record, "run.json"), run)
    print(record)


if __name__ == "__main__":
    main()
