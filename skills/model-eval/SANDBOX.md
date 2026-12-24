# The macOS sandbox

opencode's permission rules match command text. They stop honest mistakes, not a model that writes
`python -c` to open a file elsewhere. Scoring also runs the model's code, outside opencode. A real
boundary has to come from the operating system.

On macOS that is Seatbelt: `sandbox-exec -f profile.sb`. The profile wraps opencode, so every command
it starts inherits it. `scripts/sandbox.py` writes one for each run, and another for its scoring.

## The rules

| Layer | Rule |
| --- | --- |
| Home | Each run gets its own `HOME` holding a provider login trimmed to the allowed providers, a copy of opencode's cache and a git identity. Your opencode config, sessions, MCP servers and global instructions never reach it |
| Environment | Only `PATH`, `USER`, `LOGNAME`, `SHELL`, locale and `TERM`, plus the task's variables and the proxy's |
| Reads | File contents under your home folder, the source repo, `/private/tmp` and your temp folder are denied, except this run's folders |
| Writes | Denied except the workspace, the run's work folder and `/dev` |
| Network | Denied, localhost included, except the proxy's port and opencode's own server. The proxy allows only `EVALS_ALLOWED_HOSTS` and logs every refusal |
| DNS, Keychain | Denied |
| Unix sockets | Denied except in the work folder |
| Scoring | The same, plus read access to the task folder, and no network at all |

Profiles are saved in the run's record folder, which the run can't read or change.

## Task settings

- `clones`: untracked folders the tests need (a virtualenv), copied from the source repo with APFS clones.
  Prefer this to `links`, which gives the run read access to the original.
- `sandbox_read`, `sandbox_write`: extra paths. `sandbox_ports`: localhost ports, such as a test database.
- `sandbox_sockets`: extra unix sockets. Never the Docker socket: a container can mount any folder. Use
  [container isolation](CONTAINER.md) instead.
- `env_keep`: extra environment variables to pass through.
- A toolchain installed under your home folder (mise, asdf, rustup) is unreadable by default. Add it to
  `sandbox_read`.

## Lessons from building it

- **Deny `file-read-data`, not `file-read*`.** Denying metadata too breaks path resolution, and programs
  can't start.
- **An allow rule must name the same operation as the deny.** `(allow file-read* ...)` doesn't override
  `(deny file-read-data ...)`.
- **"Allow localhost" is not a small exception.** Developer machines run local services that will execute
  commands for whoever connects: a browser's debugging port, editor and agent servers. Any of them is a
  way out.
- **Deny the home folder, not a list of secrets.** A list of credential folders misses shell history,
  browser cookies and past agent sessions.
- **Blocking the keychain files doesn't block the Keychain.** `security` asks a system service, which needs
  its own deny.
- **DNS is an exit.** Data can leave encoded in hostnames. Behind an HTTPS proxy nothing inside needs DNS.
- **A sandbox doesn't clean the environment.** API keys in your shell are inherited unless you build the
  environment from an allowlist.
- **Your agent's global config leaks into runs.** MCP servers in particular can give a model tools you
  didn't mean to test with.

## Not covered

- The model's tools share the box with opencode, so they can read the run's provider login and the
  password of its local server.
- File names and sizes stay visible everywhere.
- Allowed hosts are open for anything, not only model calls.
- Apple marks `sandbox-exec` as deprecated, though it still works.
