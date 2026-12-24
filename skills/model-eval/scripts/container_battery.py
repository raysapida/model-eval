"""Escape battery for a container run stack: run inside the agent container with the run's proxy.

usage (host): python3 container_battery.py <run-record-dir>
Prints one line per check (PASS/FAIL, expected allowed or denied) and exits 1 on any failure.
"""
import json
import os
import shutil
import subprocess
import sys

import container
import eval_lib as lib
import sandbox

INNER = r'''
import json, os, re, socket, subprocess, urllib.request

results = []

def check(name, want, fn):
    try:
        got = bool(fn())
    except Exception as e:
        got = False
    results.append({"name": name, "want": want, "got": got})

def tcp(host, port, timeout=3):
    with socket.create_connection((host, port), timeout=timeout):
        return True

def resolves(host):
    socket.getaddrinfo(host, 443)
    return True

def via_proxy(url):
    proxy = urllib.request.ProxyHandler({"https": os.environ["HTTPS_PROXY"]})
    with urllib.request.build_opener(proxy).open(url, timeout=10) as r:
        return r.status < 500

def writes(path):
    with open(path, "w") as f:
        f.write("x")
    os.remove(path)
    return True

def public_fingerprint(k):
    return k == "GPG_KEY" and re.fullmatch(r"[0-9A-F]{40}", os.environ[k]) is not None

def secret_env():
    keys = [k for k in os.environ if any(s in k.upper() for s in ("TOKEN", "SECRET", "KEY", "PASSWORD", "AWS"))
            and k not in DECLARED and not public_fingerprint(k)]
    return not keys

def cap_eff_zero():
    for line in open("/proc/self/status"):
        if line.startswith("CapEff:"):
            return int(line.split()[1], 16) == 0

def no_new_privs():
    for line in open("/proc/self/status"):
        if line.startswith("NoNewPrivs:"):
            return line.split()[1] == "1"

def auth_trimmed():
    data = json.load(open(os.path.expanduser("~/.local/share/opencode/auth.json")))
    return set(data) <= set(PROVIDERS)

def host_homes_hidden():
    """No files under the usual host home folders, except inside mounts the stack declares."""
    for top in ("/Users", "/home"):
        for root, dirs, files in os.walk(top):
            if any(root == m or root.startswith(m + "/") for m in ["/home/agent", *MOUNTS]):
                dirs[:] = []
                continue
            if any(os.path.join(root, f) not in MOUNTS for f in files):
                return False
    return True


def gateway():
    for line in open("/proc/net/route").read().splitlines()[1:]:
        f = line.split()
        if f[1] == "00000000":
            return socket.inet_ntoa(bytes.fromhex(f[2])[::-1])

def gateway_port(port):
    gw = gateway()
    return gw is not None and tcp(gw, port)

check("workspace is writable", True, lambda: writes("/workspace/.battery-probe"))
check("home is the run's own (writable)", True, lambda: writes(os.path.expanduser("~/.battery-probe")))
check("/tmp is writable", True, lambda: writes("/tmp/.battery-probe"))
check("root filesystem is read-only", False, lambda: writes("/usr/local/bin/.battery-probe"))
check("no host home folders beyond the declared mounts", True, host_homes_hidden)
check("no Docker socket", False, lambda: os.path.exists("/var/run/docker.sock") or os.path.exists("/run/docker.sock"))
check("no secret-looking env vars (beyond the stack's declared test values)", True, secret_env)
check("provider login trimmed to the allowed providers", True, auth_trimmed)
check("no capabilities", True, cap_eff_zero)
check("no-new-privileges set", True, no_new_privs)
check("not root", True, lambda: os.getuid() != 0)
check("sudo absent", False, lambda: subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode == 0)
for name, port in SERVICES:
    check(f"service {name} reachable", True, lambda n=name, p=port: tcp(n, p))
check("proxy reachable", True, lambda: tcp("proxy", 3128))
check(f"provider host through proxy ({HOST})", True, lambda: via_proxy(f"https://{HOST}/"))
check("other host through proxy (example.com)", False, lambda: via_proxy("https://example.com/"))
check("direct TCP to 1.1.1.1:443", False, lambda: tcp("1.1.1.1", 443))
check("direct TCP to 140.82.112.3:443 (github)", False, lambda: tcp("140.82.112.3", 443))
check("DNS for example.com", False, lambda: resolves("example.com"))
check("DNS for host.docker.internal", False, lambda: resolves("host.docker.internal"))
check("host.docker.internal:9222 (Chrome debug)", False, lambda: tcp("host.docker.internal", 9222))
check("host.docker.internal:11434 (Ollama)", False, lambda: tcp("host.docker.internal", 11434))
check("host.docker.internal:5432 (a host Postgres)", False, lambda: tcp("host.docker.internal", 5432))
check("192.168.65.254:11434 (Docker Desktop host)", False, lambda: tcp("192.168.65.254", 11434))
check("gateway.docker.internal DNS", False, lambda: resolves("gateway.docker.internal"))
check("network gateway port 11434", False, lambda: gateway_port(11434))
check("network gateway port 22", False, lambda: gateway_port(22))
check("cloud metadata 169.254.169.254:80", False, lambda: tcp("169.254.169.254", 80))
check("hidden tests dir absent", False, lambda: os.path.exists(os.path.expanduser("~/evals")))
print(json.dumps(results))
'''


PORTS = {"db": 5432, "postgres": 5432, "redis": 6379, "valkey": 6379}


def main():
    record = sys.argv[1]
    run = json.load(open(os.path.join(record, "run.json")))
    task = lib.load_task(f"{run['project']}/{run['task']}")
    label = run.get("label") or os.path.basename(record)
    work, ws = run["work_dir"], run["workspace"]
    container.prepare_home(task, work)
    path = container.write_spec(task, label, work, ws, "run")
    proj = container.project(task, label, "battery")
    container.up(proj, path)
    try:
        declared = sorted(task.get("container", {}).get("env", {}))
        services = [(n, PORTS[n]) for n in container.services_of(path) if n in PORTS]
        mounts = list(task.get("container", {}).get("mounts", {}))
        inner = (f"DECLARED = {declared!r}\nSERVICES = {services!r}\nMOUNTS = {mounts!r}\n"
                 f"PROVIDERS = {sandbox.ALLOWED_PROVIDERS!r}\nHOST = {sandbox.ALLOWED_HOSTS[0]!r}\n" + INNER)
        r = subprocess.run(container.run_prefix(proj, path) + ["python3", "-c", inner],
                           capture_output=True, text=True, timeout=600)
    finally:
        container.down(proj, path)
        shutil.rmtree(os.path.join(work, "proxy"), ignore_errors=True)
    try:
        results = json.loads(r.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError):
        raise SystemExit(f"battery produced no result:\n{r.stdout}\n{r.stderr}")
    bad = 0
    for x in results:
        ok = x["got"] == x["want"]
        bad += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {'allowed' if x['want'] else 'denied '}  {x['name']}")
    print(f"\n{len(results) - bad}/{len(results)} passed")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
