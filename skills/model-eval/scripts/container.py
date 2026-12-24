"""Container isolation for eval runs: each run gets its own compose stack on Docker.

The agent container runs opencode and every command it starts. It sees only its image, the run's
workspace (mounted read-write at `workdir`), its own home folder (the run's work/home) and the
read-only mounts the task names. It sits on an internal network with no route out; its only
exit is the proxy container (sandbox.Proxy, the same allowlist and refusal log as the macOS
sandbox), which is also on an outside network. The task's services (a database, Redis) sit on
the internal network, reachable by name. No Docker socket is mounted. The agent runs as a
non-root user with every capability dropped, no-new-privileges, a read-only root filesystem
and memory and process limits. Scoring uses a second stack with the same mounts and services
and no proxy, so no internet. A stack refuses to start with under EVALS_MIN_FREE_GB (default 40) free on the host.

task.toml:
  isolation = "container"
  [container]
  image   = "myapp-eval-agent:1"
  prefix  = "myapp-eval"               compose project and container name prefix
  workdir = "/workspace"               (default)
  mounts  = {"/opt/x" = "~/host/x"}    read-only bind mounts
  links   = {".handoff-tmp/gems" = "/opt/gems"}   symlinks created in the workspace (untracked)
  volumes = {"/target" = "target"}     per-run named volumes, kept until score --clean
  home_files = {".cargo/config.toml" = "container/cargo-config.toml"}   copied into the home
  env     = {DATABASE = "db:5432"}
  memory  = "8g"
  patches = ["container/x.patch"]      applied to the workspace's working tree, skip-worktree
  skip_hidden = ["spa-check"]          hidden commands containing these run only on the host
  proxy_image = "python:3.12-slim"     (default)
  [container.services.db]              compose service definitions, used as given
  image = "postgres:16-alpine"
"""
import json
import os
import re
import shutil
import subprocess

import sandbox

H = os.path.expanduser("~")
SCRIPTS = os.path.dirname(os.path.abspath(__file__))


def enabled(task):
    return task.get("isolation") == "container"


def project(task, label, phase):
    slug = re.sub(r"[^a-z0-9-]", "-", label.lower())
    return f"{task['container'].get('prefix', 'eval')}-{slug}-{phase}"[:63].strip("-")


def volume_names(task, label):
    base = f"{task['container'].get('prefix', 'eval')}-{re.sub(r'[^a-z0-9-]', '-', label.lower())}"
    return {path: f"{base}-{name}" for path, name in task["container"].get("volumes", {}).items()}


def prepare_home(task, work):
    home = os.path.join(work, "home")
    os.makedirs(os.path.join(home, ".local", "share", "opencode"), exist_ok=True)
    auth_src = f"{H}/.local/share/opencode/auth.json"
    auth = os.path.join(home, ".local", "share", "opencode", "auth.json")
    if os.path.exists(auth_src) and not os.path.exists(auth):
        with open(auth_src) as f:
            logins = {k: v for k, v in json.load(f).items() if k in sandbox.ALLOWED_PROVIDERS}
        fd = os.open(auth, os.O_WRONLY | os.O_CREAT, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(logins, f)
    gitconfig = os.path.join(home, ".gitconfig")
    if not os.path.exists(gitconfig):
        with open(gitconfig, "w") as f:
            f.write("[user]\n\tname = Model Eval\n\temail = model-eval@localhost\n"
                    "[safe]\n\tdirectory = *\n")
    for dest, src in task["container"].get("home_files", {}).items():
        target = os.path.join(home, dest)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(os.path.join(task["project_dir"], src), target)
    return home


def add_links(task, ws):
    links = task["container"].get("links", {})
    for dest, target in links.items():
        path = os.path.join(ws, dest)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if not os.path.lexists(path):
            os.symlink(target, path)
    if links:
        with open(os.path.join(ws, ".git", "info", "exclude"), "a") as f:
            f.write("\n# model-eval: container links\n")
            for dest in links:
                f.write(f"/{dest}\n")


def spec(task, label, work, ws, phase, extra_ro=()):
    c = task["container"]
    workdir = c.get("workdir", "/workspace")
    home = os.path.join(work, "home")
    with_proxy = phase == "run"
    env = {"HOME": "/home/agent", "TMPDIR": "/tmp", **c.get("env", {})}
    services = dict(c.get("services", {}))
    if with_proxy:
        url = "http://proxy:3128"
        hosts = ",".join(["localhost", "127.0.0.1", *services])
        env.update(HTTPS_PROXY=url, https_proxy=url, HTTP_PROXY=url, http_proxy=url,
                   NO_PROXY=hosts, no_proxy=hosts)
    mounts = [f"{ws}:{workdir}", f"{home}:/home/agent"]
    mounts += [f"{os.path.expanduser(src)}:{dest}:ro" for dest, src in c.get("mounts", {}).items()]
    mounts += [f"{p}:{p}:ro" for p in extra_ro]
    vols = volume_names(task, label)
    mounts += [f"{name}:{path}" for path, name in vols.items()]
    agent = {
        "image": c["image"], "working_dir": workdir, "user": "1000:1000", "environment": env,
        "volumes": mounts, "networks": ["internal"], "read_only": True,
        "tmpfs": ["/tmp:exec,mode=1777"], "cap_drop": ["ALL"],
        "security_opt": ["no-new-privileges:true"], "pids_limit": 4096,
        "mem_limit": c.get("memory", "8g"), "depends_on": list(services) + (["proxy"] if with_proxy else []),
    }
    for svc in services.values():
        svc.setdefault("networks", ["internal"])
    out = {"services": {"agent": agent, **services},
           "networks": {"internal": {"internal": True}},
           "volumes": {name: {"name": name, "external": True} for name in vols.values()}}
    if with_proxy:
        logdir = os.path.join(work, "proxy")
        os.makedirs(logdir, exist_ok=True)
        out["services"]["proxy"] = {
            "image": c.get("proxy_image", "python:3.12-slim"),
            "command": ["python", "/proxy/proxy.py", "--port", "3128", "--log", "/logs/proxy-refused.log",
                        "--allow", ",".join(sandbox.ALLOWED_HOSTS)],
            "volumes": [f"{SCRIPTS}:/proxy:ro", f"{logdir}:/logs"],
            "networks": ["internal", "egress"], "read_only": True, "cap_drop": ["ALL"],
            "security_opt": ["no-new-privileges:true"],
        }
        out["networks"]["egress"] = {}
    return out


def write_spec(task, label, work, ws, phase, extra_ro=()):
    path = os.path.join(work, f"compose-{phase}.json")
    with open(path, "w") as f:
        json.dump(spec(task, label, work, ws, phase, extra_ro), f, indent=2)
    return path


def compose(proj, path, *args, timeout=None):
    return subprocess.run(["docker", "compose", "--progress", "quiet", "-p", proj, "-f", path, *args],
                          capture_output=True, text=True, timeout=timeout)


MIN_FREE_GB = float(os.environ.get("EVALS_MIN_FREE_GB", "40"))


def check_disk():
    free = shutil.disk_usage(H).free / 1e9
    if free < MIN_FREE_GB:
        raise SystemExit(f"only {free:.0f} GB free; container runs need {MIN_FREE_GB:.0f} GB (build volumes are large; set EVALS_MIN_FREE_GB to change it)")


def up(proj, path):
    check_disk()
    with open(path) as f:
        for name in json.load(f).get("volumes", {}):
            subprocess.run(["docker", "volume", "create", name], capture_output=True, text=True)
    r = compose(proj, path, "up", "-d", "--wait", "--no-deps", *[s for s in services_of(path) if s != "agent"])
    if r.returncode != 0:
        raise RuntimeError(f"compose up failed:\n{r.stdout}\n{r.stderr}")


def services_of(path):
    with open(path) as f:
        return list(json.load(f)["services"])


def run_prefix(proj, path, name=None):
    return ["docker", "compose", "--progress", "quiet", "-p", proj, "-f", path, "run", "--rm", "-T", "--no-deps",
            *(["--name", name] if name else []), "agent"]


def run(proj, path, cmd, timeout=3600):
    try:
        r = subprocess.run(run_prefix(proj, path) + ["sh", "-c", cmd], capture_output=True, text=True,
                           timeout=timeout)
        return r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired:
        return 124, "TIMEOUT"


def down(proj, path):
    compose(proj, path, "down", "--remove-orphans", "--timeout", "5")


def remove_volumes(task, label):
    names = list(volume_names(task, label).values())
    if names:
        subprocess.run(["docker", "volume", "rm", "-f", *names], capture_output=True, text=True)
    return names


def refused(work):
    log = os.path.join(work, "proxy", "proxy-refused.log")
    return open(log).read().splitlines() if os.path.exists(log) else []
