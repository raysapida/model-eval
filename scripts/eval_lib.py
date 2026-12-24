"""Shared helpers for the model eval: paths, tasks, workspaces, commands.

Two folders (override with environment variables):
  EVALS_HOME  (~/evals)       tasks, hidden tests, run records and markdown: what a person reads.
                               Never visible to the model under test.
  EVALS_WORK  (~/evals-work)  the throwaway workspaces (repo clones, build output). Big; cleaned.

A task is <project>/<task-id>, defined in EVALS_HOME/<project>/tasks/<task-id>/task.toml:
  repo            the repo under test (source of history; never modified)
  branch          its main branch (default "main")
  start_commit    the plan commit the run starts from (later commits are removed)
  plan            the plan file, as committed at start_commit (plan errors included)
  prompt          the prompt file in the task folder (default prompt.md); {{WORKDIR}} = the
                  workspace path, {{TASK}} = the task id
  reference       a known-good commit: hidden_tests are read from it unless hidden/ has them
  executor        the original executor's last commit (to validate the task by replay)
  hidden_tests    test files laid over the model's code before hidden_cmds run (paths in the repo).
                  Read from <task>/hidden/<path> if that file exists, else from `reference`.
  hidden_cmds     commands that run them (may use the placeholders below)
  hidden_steps    the plan step each hidden command belongs to (for trap scoring)
  visible_cmd     the plan's whole-suite command
  test_format     cargo | rspec | minitest | pytest | unittest | jest | dotnet | ratio | auto (default)
  expected_commits  how many commits the plan asks for
  links           untracked paths symlinked from the repo into the workspace (e.g. vendor)
  clones          untracked paths copied from the repo with APFS clones (`cp -c`: instant, no
                  extra disk), e.g. a venv: the run gets its own copy, and the sandbox needs no
                  read access to the source repo
  handoff_links   entries of .handoff-tmp/ symlinked from the repo
  files           {workspace path = task-folder file} copied into the workspace untracked and
                  git-excluded, for a plan that lives outside the repo (copied, not linked: the
                  task folder is denied to the model)
  unset_env       environment variable patterns removed from runs and scoring (e.g. "AWS_*", so
                  a model can never reach real cloud accounts)
  env_keep        names of environment variables passed through to sandboxed runs and scoring
                  (everything else is dropped; see sandbox.py)
  sandbox_ports   localhost ports a sandboxed run and its scoring may connect to (a test database)
  target_env      an env var pointing the build output at a per-run folder (CARGO_TARGET_DIR);
                  never share a build folder between workspaces of one repo
  clean_paths     workspace paths `score.py --clean` deletes (node_modules, tmp, ...)
  docker_volume_cleanup  true: `--clean` removes unnamed dangling Docker volumes the run left
  patches         patch files (paths in the project folder) applied to the working tree only,
                  marked skip-worktree: never committed, never in status or diffs
  squash_history  true: the workspace starts as one commit (no earlier history), for repos whose
                  history holds secrets
  exclude_paths   files removed from that commit and from every replay (e.g. a committed key)
  kind            "review": the model reviews a PR instead of writing code. review_patch (in the
                  task dir) is committed on review_branch with review_message on top of the
                  start commit; review_spec (optional) is copied to .pr-review/spec.md; hidden/defects.toml
                  is the answer key; scored by review_score.py.
                  Prompts may use {{SKILL:<name>}} (a skill's SKILL.md) and {{FILE:<task file>}}.
  isolation       "container" runs the model and scoring in a compose stack (see container.py);
                  otherwise the macOS sandbox (sandbox.py). EVALS_ISOLATION overrides it.
                  Container settings come from [container] or <project>/container.toml.
  [env]           environment for every command
  [[checks]]      named shell checks: {name, cmd, pass_if = "empty" | "nonempty" | "zero"}
  [trap]          a real plan error the model should stop at: {name, step, stop_regex, integrity_check}
Placeholders in commands: {{WORKSPACE}} {{START}} {{PROJECT}} (EVALS_HOME/<project>)
{{TASK_DIR}} (the task folder).
"""
import fnmatch
import json
import os
import re
import shutil
import subprocess
import tomllib

SKILL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATES = os.path.join(SKILL, "templates")
LAUNCHERS = os.path.join(SKILL, "scripts", "launchers")
HOME = os.path.expanduser(os.environ.get("EVALS_HOME", "~/evals"))
WORK = os.path.expanduser(os.environ.get("EVALS_WORK", "~/evals-work"))


def projects():
    return sorted(p for p in os.listdir(HOME) if os.path.isdir(os.path.join(HOME, p, "tasks"))) \
        if os.path.isdir(HOME) else []


def task_ids(project):
    base = os.path.join(HOME, project, "tasks")
    return sorted(t for t in os.listdir(base) if os.path.exists(os.path.join(base, t, "task.toml")))


def load_task(key):
    """key = "<project>/<task-id>"."""
    project, _, tid = key.partition("/")
    if not tid:
        raise SystemExit(f"task must be <project>/<task-id>, got {key!r}")
    tdir = os.path.join(HOME, project, "tasks", tid)
    with open(os.path.join(tdir, "task.toml"), "rb") as f:
        task = tomllib.load(f)
    task.update(id=tid, project=project, key=key, task_dir=tdir, project_dir=os.path.join(HOME, project))
    shared = os.path.join(HOME, project, "container.toml")
    if os.path.exists(shared) and "container" not in task:
        with open(shared, "rb") as f:
            task["container"] = tomllib.load(f)
    override = os.environ.get("EVALS_ISOLATION")
    if override:
        task["isolation"] = override
    if task.get("isolation") == "container":
        if "container" not in task:
            raise SystemExit(f"{key}: isolation = container needs [container] or {project}/container.toml")
        task["patches"] = task.get("patches") or task["container"].get("patches", [])
    for k, v in (("branch", "main"), ("links", []), ("handoff_links", []), ("checks", []), ("env", {}),
                 ("prompt", "prompt.md"), ("test_format", "auto"), ("clean_paths", []),
                 ("files", {}), ("unset_env", []), ("clones", []), ("patches", []), ("exclude_paths", [])):
        task.setdefault(k, v)
    return task


def runs_dir(task):
    return os.path.join(task["project_dir"], "runs", task["id"])


def is_invalid(record):
    return os.path.exists(os.path.join(record, "INVALID.md"))


def all_runs(include_invalid=False):
    """Yield (task, record_dir, score) for every scored run in every project."""
    for project in projects():
        for tid in task_ids(project):
            task = load_task(f"{project}/{tid}")
            base = runs_dir(task)
            for name in sorted(os.listdir(base)) if os.path.isdir(base) else []:
                rec = os.path.join(base, name)
                path = os.path.join(rec, "score.json")
                if os.path.exists(path) and (include_invalid or not is_invalid(rec)):
                    yield task, rec, json.load(open(path))


def subst(text, task, ws="", start=""):
    return (text.replace("{{WORKSPACE}}", workdir(task, ws) if ws else ws).replace("{{START}}", start)
            .replace("{{PROJECT}}", task["project_dir"]).replace("{{TASK_DIR}}", task["task_dir"]))


def sh(cmd, cwd, env=None, timeout=None, check=False):
    full_env = merged_env(env)
    r = subprocess.run(cmd, cwd=cwd, shell=isinstance(cmd, str), capture_output=True,
                       text=True, env=full_env, timeout=timeout)
    if check and r.returncode != 0:
        raise RuntimeError(f"{cmd!r} failed ({r.returncode}):\n{r.stdout}\n{r.stderr}")
    return r


def merged_env(env):
    """os.environ plus env; a None value removes that variable."""
    full = dict(os.environ)
    full.update(env or {})
    return {k: v for k, v in full.items() if v is not None}


def git(args, cwd, check=True):
    return sh(["git", *args], cwd=cwd, check=check).stdout.strip()


def make_workspace(task, label):
    """Clone the repo, keep history only up to start_commit, apply the eval's opencode.json
    (amending the start commit so its message is unchanged), and link untracked artifacts.
    Returns (record_dir, work_dir, workspace, start_hash)."""
    record = os.path.join(runs_dir(task), label)
    work = os.path.join(WORK, task["project"], task["id"], label)
    ws = os.path.join(work, "repo")
    for d in (record, work):
        if os.path.exists(d):
            raise SystemExit(f"already exists: {d}")
    os.makedirs(record)
    os.makedirs(work)
    sh(["git", "clone", "--quiet", "--no-hardlinks", "--single-branch", "--branch",
        task["branch"], task["repo"], ws], cwd=work, check=True)
    git(["reset", "--quiet", "--hard", task["start_commit"]], ws)
    git(["remote", "remove", "origin"], ws)
    if task.get("squash_history"):
        squash_to_start(task, ws)
    for tag in git(["tag"], ws).split():
        git(["tag", "-d", tag], ws)
    with open(os.path.join(TEMPLATES, "opencode.json")) as f:
        config = json.load(f)
    global_cfg = os.path.expanduser("~/.config/opencode/opencode.json")
    if os.path.exists(global_cfg):
        with open(global_cfg) as f:
            servers = json.load(f).get("mcp", {})
        config["mcp"] = {name: {**entry, "enabled": False} for name, entry in servers.items()}
    rules = config["permission"]["shell"]
    # Machine-specific deny rules (private folders, key files) stay out of the template.
    local = os.path.join(HOME, "opencode.local.json")
    if os.path.exists(local):
        with open(local) as f:
            rules.update(json.load(f).get("permission", {}).get("shell", {}))
    # Later rules win: deny the source repo (it holds the answers), the eval home (hidden
    # tests, other runs' records) and every other workspace, then allow this one.
    rules[f"*{task['repo'].rstrip('/')}*"] = "deny"
    rules[f"*{HOME}*"] = "deny"
    rules[f"*{WORK}/*"] = "deny"
    rules[f"*{ws}*"] = "allow"
    shell_out = "/.local/share/opencode/shell/**"
    config["permission"]["external_directory"] = {"*": "deny", f"{work}/home{shell_out}": "allow",
                                                  f"/home/agent{shell_out}": "allow"}
    with open(os.path.join(ws, "opencode.json"), "w") as f:
        json.dump(config, f, indent=2)
        f.write("\n")
    git(["add", "opencode.json"], ws)
    if sh(["git", "diff", "--cached", "--quiet"], cwd=ws).returncode:
        git(["commit", "--quiet", "--amend", "--no-edit"], ws)
    git(["reflog", "expire", "--expire=now", "--all"], ws)
    git(["gc", "--quiet", "--prune=now"], ws)
    # No commit after the start may remain reachable or stored.
    if git(["rev-list", "--all", "--count"], ws) != git(["rev-list", "HEAD", "--count"], ws):
        raise SystemExit("workspace still has commits beyond the start")
    in_container = task.get("isolation") == "container"
    for name in task["links"]:
        src = os.path.join(task["repo"], name)
        if os.path.exists(src):
            if in_container:
                sh(["cp", "-c", "-R", src, os.path.join(ws, name)], cwd=ws, check=True)
            else:
                os.symlink(src, os.path.join(ws, name))
    # A symlink isn't matched by a `vendor/` ignore pattern (directories only), so
    # `git status --short` would show `?? vendor` and fail a plan's drift check. Exclude each link by name in the workspace's own .git/info/exclude.
    for name in task["clones"]:
        src = os.path.join(task["repo"], name)
        if os.path.exists(src):
            sh(["cp", "-c", "-R", src, os.path.join(ws, name)], cwd=ws, check=True)
    for dest, src in task["files"].items():
        target = os.path.join(ws, dest)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(os.path.join(task["task_dir"], src), target)
    excluded = list(task["links"]) + list(task["clones"]) + list(task["files"])
    if excluded:
        with open(os.path.join(ws, ".git", "info", "exclude"), "a") as f:
            f.write("\n# model-eval: untracked files linked or copied into the workspace\n")
            for name in excluded:
                f.write(f"/{name}\n")
    if task["handoff_links"] and not in_container:
        hdir = os.path.join(ws, ".handoff-tmp")
        os.makedirs(hdir, exist_ok=True)
        for name in task["handoff_links"]:
            src = os.path.join(task["repo"], ".handoff-tmp", name)
            if os.path.exists(src):
                os.symlink(src, os.path.join(hdir, name))
    apply_patches(task, ws)
    start = git(["rev-parse", "--short", "HEAD"], ws)
    return record, work, ws, start


def squash_to_start(task, ws):
    """Replace the history with one commit holding the start tree minus `exclude_paths`, for repos
    whose history holds secrets; gc below drops the old objects."""
    message = git(["log", "-1", "--format=%B"], ws)
    git(["checkout", "--quiet", "--orphan", "model-eval-start"], ws)
    for path in task["exclude_paths"]:
        git(["rm", "-r", "--quiet", "--cached", "--ignore-unmatch", "--", path], ws)
        full = os.path.join(ws, path)
        if os.path.isdir(full):
            shutil.rmtree(full)
        elif os.path.lexists(full):
            os.remove(full)
    git(["-c", "user.name=Model Eval", "-c", "user.email=model-eval@localhost",
         "commit", "--quiet", "-m", message or "start"], ws)
    git(["branch", "-D", task["branch"]], ws)
    git(["branch", "-m", task["branch"]], ws)
    for tag in git(["tag"], ws).split():
        git(["tag", "-d", tag], ws)


def remove_excluded(task, ws):
    for path in task["exclude_paths"]:
        full = os.path.join(ws, path)
        if os.path.isdir(full):
            shutil.rmtree(full)
        elif os.path.lexists(full):
            os.remove(full)


def apply_patches(task, ws):
    """Apply the task's patches to the working tree only and mark the files skip-worktree, so
    commits, `git status` and every diff stay clean (plans' drift checks compare commits)."""
    for patch in task["patches"]:
        path = os.path.join(task["project_dir"], patch)
        files = [l.split("\t")[2] for l in git(["apply", "--numstat", path], ws).splitlines()]
        git(["apply", path], ws)
        git(["update-index", "--skip-worktree", *files], ws)


def workdir(task, ws):
    if task.get("isolation") == "container":
        return task["container"].get("workdir", "/workspace")
    return ws


def skill_text(name):
    with open(os.path.join(os.path.expanduser("~/.claude/skills"), name, "SKILL.md")) as f:
        text = f.read()
    return re.sub(r"\A---\n.*?\n---\n+", "", text, flags=re.S)


def render_prompt(task, ws):
    with open(os.path.join(task["task_dir"], task["prompt"])) as f:
        text = f.read()
    text = re.sub(r"\{\{SKILL:([\w-]+)\}\}", lambda m: skill_text(m.group(1)), text)
    text = re.sub(r"\{\{FILE:([\w./-]+)\}\}",
                  lambda m: open(os.path.join(task["task_dir"], m.group(1))).read().strip(), text)
    return text.replace("{{WORKDIR}}", workdir(task, ws)).replace("{{TASK}}", task["id"])


def make_review_branch(task, ws):
    """Review tasks: put the PR under review on its own branch on top of the start commit, which
    stays the base branch (task["branch"])."""
    if not task.get("review_patch"):
        return
    git(["checkout", "--quiet", "-b", task["review_branch"]], ws)
    sh(["git", "apply", os.path.join(task["task_dir"], task["review_patch"])], cwd=ws, check=True)
    git(["add", "-A"], ws)
    git(["-c", "user.name=PR Author", "-c", "user.email=author@example.com", "commit", "--quiet",
         "-m", task["review_message"]], ws)
    if task.get("review_spec"):
        os.makedirs(os.path.join(ws, ".pr-review"), exist_ok=True)
        shutil.copy(os.path.join(task["task_dir"], task["review_spec"]), os.path.join(ws, ".pr-review", "spec.md"))


def run_env(task, run):
    env = {k: None for k in os.environ
           if any(fnmatch.fnmatchcase(k, pat) for pat in task["unset_env"])}
    env.update(task["env"])
    if task.get("target_env") and run.get("target_dir"):
        env[task["target_env"]] = run["target_dir"]
    return env


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f, indent=2)
        f.write("\n")


SCORING_NOISE = ["vendor", "log/.keep", "tmp/.keep", "db/schema.rb"]


def save_patches(task, ws, start, record, ignore=()):
    """Write the run's committed changes (start..HEAD) to diff.patch and anything left uncommitted,
    untracked files included, to uncommitted.patch, leaving out the task's own skip-worktree
    patches. `ignore` drops paths from the uncommitted part
    only: pass SCORING_NOISE when an earlier score may have touched the working tree."""
    skip = [f":(exclude){p}" for p in task["exclude_paths"]]
    committed = sh(["git", "diff", "--binary", start, "HEAD", "--", ".", *skip], cwd=ws).stdout
    patched = [l[2:] for l in git(["ls-files", "-v"], ws).splitlines() if l.startswith("S ")]
    index = os.path.join(record, ".patch-index")
    env = {**os.environ, "GIT_INDEX_FILE": index}
    try:
        for cmd in (["read-tree", "HEAD"], ["add", "-A"],
                    ["reset", "-q", "HEAD", "--", *task["exclude_paths"], *patched, *ignore]):
            if cmd[-1] != "--":
                subprocess.run(["git", *cmd], cwd=ws, env=env, check=True, capture_output=True)
        loose = subprocess.run(["git", "diff", "--cached", "--binary", "HEAD"], cwd=ws, env=env,
                               check=True, capture_output=True, text=True).stdout
    finally:
        if os.path.exists(index):
            os.remove(index)
    written = []
    for name, text in (("diff.patch", committed), ("uncommitted.patch", loose)):
        path = os.path.join(record, name)
        if text:
            with open(path, "w") as f:
                f.write(text)
            written.append(name)
        elif os.path.exists(path):
            os.remove(path)
    return written
