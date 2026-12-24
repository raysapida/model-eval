"""macOS sandbox for eval runs: a sandbox-exec profile around opencode (and every process it
starts), a local HTTPS proxy that only lets the model provider's hosts through, and a clean
environment with its own home folder.

Home: each run gets work/home as HOME (and XDG folders), holding a copy of the provider login with
only ALLOWED_PROVIDERS, an APFS clone of opencode's cache and an eval git identity. The user's
opencode config, sessions, MCP servers, plugins and global AGENTS.md never reach the run.
Environment: only ENV_KEEP, the task's `env_keep` and [env], and the proxy variables.
Files: the contents of everything under the real home folder, the source repo and the user's temp
folders are unreadable, except the workspace, the run's work folder and paths the task names
(`sandbox_read`). Metadata (that a path exists, its size) stays readable: path resolution needs
it. Writes are denied everywhere except the workspace, the work folder and /dev.
Network: outbound connections are denied except, on localhost, the proxy's port, opencode's own
server (started on a chosen port with a per-run password: --standalone picks a random one) and
the task's `sandbox_ports`; other local services (a browser's debugging port, an editor's or agent's server)
can run commands outside the sandbox. The proxy allows CONNECT only to ALLOWED_HOSTS and resolves
names itself, so DNS is denied too (lookups could carry data out). Unix sockets are denied except
the work folder and the task's `sandbox_sockets`. The Keychain services are denied: reading the
keychain files is already blocked, but `security` asks the Keychain service instead. The Docker socket is an
escape hatch (a container can mount any folder): allow it only for tasks whose tests need it.

Known limit: opencode and the model's tools share one sandbox, so a tool can read the run's copy
of the provider login.
"""
import json
import os
import select
import socket
import socketserver
import subprocess
import sys
import threading

H = os.path.expanduser("~")
WORK_ROOT = os.environ.get("EVALS_WORK", os.path.join(H, "evals-work"))

def _list(name, default):
    return [x.strip() for x in os.environ.get(name, default).split(",") if x.strip()]


# Which model provider a run may reach, and which logins it gets (names as in opencode's auth.json).
ALLOWED_HOSTS = _list("EVALS_ALLOWED_HOSTS", "ollama.com,models.dev,opencode.ai")
ALLOWED_PROVIDERS = _list("EVALS_ALLOWED_PROVIDERS", "ollama-cloud")
ENV_KEEP = ["PATH", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "LC_CTYPE", "TERM"]


def _user_temp():
    try:
        return subprocess.run(["getconf", "DARWIN_USER_TEMP_DIR"], capture_output=True,
                              text=True).stdout.strip() or None
    except OSError:
        return None


KEYCHAIN_SERVICES = ["com.apple.SecurityServer", "com.apple.securityd", "com.apple.securityd.xpc",
                     "com.apple.secd", "com.apple.security.agent", "com.apple.security.authhost"]

DENY_READ = [H, "/private/tmp", *filter(None, [_user_temp()])]
WRITE_OK = ["/dev"]


def _q(path):
    return '"' + os.path.realpath(path).replace("\\", "\\\\").replace('"', '\\"') + '"'


def profile(ws, work, task, extra_read=(), ports=()):
    """The sandbox-exec profile text for one run; ports are the localhost ports it may reach
    (the proxy's and opencode's server; none: no network)."""
    read_ok = [ws, work, *extra_read]
    for name in task.get("links", []):
        src = os.path.join(task["repo"], name)
        if os.path.exists(src):
            read_ok.append(src)
    read_ok += [os.path.expanduser(p) for p in task.get("sandbox_read", [])]
    write_ok = [ws, work] + WRITE_OK + [os.path.expanduser(p) for p in task.get("sandbox_write", [])]
    deny_read = DENY_READ + [task["repo"]]
    ancestors = []
    parent = os.path.dirname(os.path.realpath(ws))
    root = os.path.realpath(WORK_ROOT)
    while parent.startswith(root) and parent != os.path.dirname(root):
        ancestors.append(parent)
        parent = os.path.dirname(parent)
    lines = [
        "(version 1)",
        "(allow default)",
        "(deny file-read-data " + " ".join(f"(subpath {_q(p)})" for p in deny_read) + ")",
        "(allow file-read-data " + " ".join(f"(subpath {_q(p)})" for p in read_ok) + ")",
        "(allow file-read-data " + " ".join(f"(literal {_q(p)})" for p in ancestors) + ")" if ancestors else "",
        "(deny file-write*)",
        "(allow file-write* " + " ".join(f"(subpath {_q(p)})" for p in write_ok) + ")",
        "(deny network-outbound)",
        "(deny mach-lookup " + " ".join(f'(global-name "{n}")' for n in KEYCHAIN_SERVICES) + ")",
        f"(allow network-outbound (subpath {_q(work)}))",
    ]
    for p in list(ports) + list(task.get("sandbox_ports", [])):
        lines.append(f'(allow network-outbound (remote ip "localhost:{int(p)}"))')
    sockets = [os.path.expanduser(p) for p in task.get("sandbox_sockets", [])]
    if sockets:
        lines.append("(allow network-outbound " + " ".join(f"(literal {_q(p)})" for p in sockets) + ")")
    return "\n".join(lines) + "\n"


def enabled(task):
    return task.get("sandbox", True) and sys.platform == "darwin"


def write_profile(path, ws, work, task, extra_read=(), ports=()):
    with open(path, "w") as f:
        f.write(profile(ws, work, task, extra_read, ports))
    return path


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def prepare_home(work):
    """Create the run's own home folder (idempotent) and return its environment variables."""
    home = os.path.join(work, "home")
    xdg = {"XDG_CONFIG_HOME": f"{home}/.config", "XDG_DATA_HOME": f"{home}/.local/share",
           "XDG_STATE_HOME": f"{home}/.local/state", "XDG_CACHE_HOME": f"{home}/.cache"}
    for d in [os.path.join(work, "tmp")] + [os.path.join(v, "opencode") for k, v in xdg.items()
                                             if k != "XDG_CACHE_HOME"]:
        os.makedirs(d, exist_ok=True)
    cache = f"{home}/.cache/opencode"
    if not os.path.exists(cache) and os.path.isdir(f"{H}/.cache/opencode"):
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        subprocess.run(["cp", "-c", "-R", f"{H}/.cache/opencode", cache], check=True)
    auth_src, auth = f"{H}/.local/share/opencode/auth.json", f"{home}/.local/share/opencode/auth.json"
    if os.path.exists(auth_src) and not os.path.exists(auth):
        with open(auth_src) as f:
            logins = {k: v for k, v in json.load(f).items() if k in ALLOWED_PROVIDERS}
        fd = os.open(auth, os.O_WRONLY | os.O_CREAT, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(logins, f)
    gitconfig = os.path.join(home, ".gitconfig")
    if not os.path.exists(gitconfig):
        with open(gitconfig, "w") as f:
            f.write("[user]\n\tname = Model Eval\n\temail = model-eval@localhost\n")
    return {"HOME": home, "TMPDIR": os.path.join(work, "tmp"), **xdg}


def run_env(task, work, extra=None, port=None):
    """The complete environment for a sandboxed run or scoring command: nothing else is inherited."""
    keep = set(ENV_KEEP) | set(task.get("env_keep", []))
    env = {k: v for k, v in os.environ.items() if k in keep}
    env.update(prepare_home(work))
    env.update({k: v for k, v in (extra or {}).items() if v is not None})
    if port:
        env.update(proxy_env(port))
    return env


def proxy_env(port):
    url = f"http://127.0.0.1:{port}"
    return {"HTTPS_PROXY": url, "https_proxy": url, "HTTP_PROXY": url, "http_proxy": url,
            "NO_PROXY": "localhost,127.0.0.1", "no_proxy": "localhost,127.0.0.1"}


class _Handler(socketserver.BaseRequestHandler):
    def handle(self):
        srv: Proxy = self.server  # type: ignore[assignment]
        c = self.request
        head = b""
        while b"\r\n\r\n" not in head and len(head) < 8192:
            chunk = c.recv(1024)
            if not chunk:
                return
            head += chunk
        line = head.split(b"\r\n", 1)[0].decode("latin-1")
        parts = line.split()
        if len(parts) < 2 or parts[0] != "CONNECT":
            srv.log(f"refused (not CONNECT): {line[:120]}")
            c.sendall(b"HTTP/1.1 405 Method Not Allowed\r\n\r\n")
            return
        host, _, port = parts[1].rpartition(":")
        allowed = any(host == h or host.endswith("." + h) for h in srv.allowed)
        if not allowed or port != "443":
            srv.log(f"refused: {parts[1]}")
            c.sendall(b"HTTP/1.1 403 Forbidden\r\n\r\n")
            return
        try:
            up = socket.create_connection((host, 443), timeout=30)
        except OSError as e:
            srv.log(f"upstream failed: {parts[1]}: {e}")
            c.sendall(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
            return
        c.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        rest = head.split(b"\r\n\r\n", 1)[1]
        if rest:
            up.sendall(rest)
        socks = [c, up]
        try:
            while True:
                r, _, _ = select.select(socks, [], [], 600)
                if not r:
                    return
                for s in r:
                    data = s.recv(65536)
                    if not data:
                        return
                    (up if s is c else c).sendall(data)
        except OSError:
            return
        finally:
            up.close()


class Proxy(socketserver.ThreadingTCPServer):
    """Allowlist CONNECT proxy on 127.0.0.1, in a background thread. Refusals go to log_path."""
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, allowed=None, log_path=None, host="127.0.0.1", port=0):
        super().__init__((host, port), _Handler)
        self.allowed = allowed or ALLOWED_HOSTS
        self.log_path = log_path
        self.port = self.server_address[1]
        self.refused = []

    def log(self, msg):
        self.refused.append(msg)
        if self.log_path:
            with open(self.log_path, "a") as f:
                f.write(msg + "\n")

    def __enter__(self):
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_):
        self.shutdown()
        self.server_close()


if __name__ == "__main__":
    print(profile(sys.argv[1], sys.argv[2], {"repo": sys.argv[3], "links": sys.argv[4:]}), end="")
