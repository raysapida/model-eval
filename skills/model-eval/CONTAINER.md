# Container isolation

The macOS sandbox suits projects whose tests need only the workspace. It can't safely offer Docker or a
database, and it's macOS only. With `isolation = "container"`, each run gets its own compose stack.

```
 host                      per-run compose project
 workspace ────────────►  agent (opencode and everything it runs)
 the run's home ───────►    │  internal network, no route out
                            ├──► db, redis, ...   services the task declares
                            └──► proxy ──────────► the allowed hosts only
```

- **Agent container:** sees its image, the workspace, the run's home and any read-only mounts you name. It
  runs as uid 1000 with no capabilities, `no-new-privileges`, a read-only root, and memory and process
  limits.
- **Network:** an internal Docker network. The proxy is the only container that is also on an outside
  network, and it allows only `EVALS_ALLOWED_HOSTS`.
- **Docker socket:** never mounted. Services run beside the agent and are reached by name.
- **Scoring:** a second stack with the same mounts and services and no proxy, so no internet.

## Set it up

1. **Build an image** with the project's toolchain, opencode, git, `python3` and a user with uid 1000.
   Nothing can be downloaded during a run, so dependencies must be in the image or a mount.
2. **Write `<project>/container.toml`** (or a `[container]` table in `task.toml`). `scripts/container.py`
   lists every setting.

   ```toml
   image  = "myapp-eval-agent:1"
   prefix = "myapp-eval"
   memory = "8g"

   [env]
   DATABASE_URL = "postgres://postgres:test@db/test"

   [services.db]
   image = "postgres:16-alpine"
   environment = {POSTGRES_PASSWORD = "test"}
   ```

3. **Turn it on** with `isolation = "container"` in `task.toml`, or `EVALS_ISOLATION=container` for one
   command.
4. **Replay the reference commit** and compare the result with a run on the host.
5. **Test the walls:** `python3 scripts/container_battery.py <record folder>` tries to get out of the stack
   and prints what was allowed and denied.

Use test values only in `[env]`. The run can read them.

## Lessons from building it

- **A plain `docker run` is not isolated from your machine.** On Docker Desktop an ordinary container can
  reach services on the host through `host.docker.internal`. The internal network is what closes that.
- **Patch test helpers in the working tree only.** Tests that start their own containers must be pointed at
  the stack's services. List that patch under `patches`: it is applied but never committed, so it can't
  trip a plan's own checks or show up in the model's diff.
- **Look for host paths** (`/Users/...`, `~/...`) in the plan and prompt before the first run. They don't
  exist inside. A model that looks for one can hit a denial and stop.
- **Shared services fill up.** A database that lives for the whole session collects whatever each test run
  leaves behind. Replays run the suite once, so they won't show it.
- **Watch the disk.** Build volumes can be very large. Scoring deletes a run's volumes, and a stack won't
  start with under 40 GB free (`EVALS_MIN_FREE_GB`).
- **Linking many test binaries at once can exceed the memory limit.** Lower the build's parallelism.

## Which one to use

| | macOS sandbox | Container |
| --- | --- | --- |
| Needs | Nothing | An image for each project |
| Toolchain | The one you have | Rebuilt for Linux |
| Databases and services | By opening host ports | Beside the agent |
| Boundary | A rule list | What you mount |
| Platform | macOS | Any Docker host |
