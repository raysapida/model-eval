#!/bin/bash
# Hand a prompt to opencode headlessly, with the flags that proved reliable.
#
# usage: opencode.sh --dir PROJECT_DIR --prompt ABS_PROMPT_FILE
#                  (--session SESSION_ID | --new "Session title")
#                  [--model provider/model] [--log LOG_FILE] [--no-permission-check]
#                  [--agent NAME] [--archived] [--sandbox PROFILE.sb]
#                  [--server-port PORT] [--wrap "COMMAND PREFIX"]
#   --sandbox: run opencode (and everything it starts) under `sandbox-exec -f PROFILE.sb`
#   --server-port: start opencode's server on 127.0.0.1:PORT and connect to it, instead of
#     --standalone's random port; a sandbox that blocks other local ports must allow PORT.
#     Needs OPENCODE_PASSWORD in the environment.
#   --wrap: run opencode through this command prefix, e.g. `docker compose ... run --rm -T agent`
#     to run it inside a container (split on spaces).
#
# --agent picks an opencode agent; --archived keeps the session out of session lists.
#
# Needs opencode v2, and a project opencode.json that denies work outside the
# project (checked before launch; templates/opencode.json has the rules).
#
# Run it in the background (it returns when the opencode turn ends). The
# first line printed is the log path; pass it to status.py.
set -u

DIR="" PROMPT="" SESSION="" TITLE="" MODEL="" LOG="" NO_PERM_CHECK=0 SANDBOX="" SERVER_PORT="" WRAP=""
EXTRA=()
while [ $# -gt 0 ]; do
  case "$1" in
    --agent) EXTRA+=(--agent "$2"); shift 2 ;;
    --archived) EXTRA+=(--archived); shift ;;
    --dir) DIR="$2"; shift 2 ;;
    --prompt) PROMPT="$2"; shift 2 ;;
    --session) SESSION="$2"; shift 2 ;;
    --new) TITLE="$2"; shift 2 ;;
    --model) MODEL="$2"; shift 2 ;;
    --log) LOG="$2"; shift 2 ;;
    --no-permission-check) NO_PERM_CHECK=1; shift ;;
    --sandbox) SANDBOX="$2"; shift 2 ;;
    --server-port) SERVER_PORT="$2"; shift 2 ;;
    --wrap) WRAP="$2"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

fail() { echo "opencode.sh: $*" >&2; exit 2; }
[ -n "$DIR" ] && [ -d "$DIR" ] || fail "--dir must be an existing directory"
DIR=$(cd "$DIR" && pwd -P)
case "$PROMPT" in /*) ;; *) fail "--prompt must be an absolute path" ;; esac
[ -s "$PROMPT" ] || fail "prompt file $PROMPT is missing or empty"
if [ -n "$SESSION" ] && [ -n "$TITLE" ]; then fail "use --session OR --new, not both"; fi
[ -n "$SESSION$TITLE" ] || fail "choose --session SESSION_ID or --new \"title\""

# Default model: opencode's configured one, pinned explicitly so the run can't drift
if [ -z "$MODEL" ]; then
  MODEL=$(python3 - <<'EOF'
import os, re
for p in ("~/.config/opencode/opencode.json", "~/.config/opencode/opencode.jsonc"):
    p = os.path.expanduser(p)
    if os.path.exists(p):
        m = re.search(r'^\s*"model"\s*:\s*"([^"]+)"', open(p).read(), re.M)
        if m:
            print(m.group(1)); break
EOF
)
fi
[ -n "$MODEL" ] || fail "no --model given and none found in ~/.config/opencode/opencode.json"

# The flags below are opencode v2's; v1 rejects them (and v2 rejects v1's).
case "$(opencode --version 2>/dev/null)" in
  *v2.*|2.*) ;;
  *) fail "needs opencode v2 (found: $(opencode --version 2>&1 | head -1))" ;;
esac

# v2 headless does NOT refuse work outside the project (v1 auto-rejected it).
# Require the project's opencode.json to deny it: external_directory "deny"
# (or {"*": "deny", ...allow-list}) and a shell rule denying "*../*".
[ "$NO_PERM_CHECK" = 1 ] || python3 - "$DIR" <<'EOF' || fail "fix $DIR/opencode.json permissions (see templates/opencode.json) or pass --no-permission-check"
import json, os, re, sys
d = sys.argv[1]
for name in ("opencode.json", "opencode.jsonc"):
    p = os.path.join(d, name)
    if os.path.exists(p):
        break
else:
    sys.exit(print(f"opencode.sh: no opencode.json in {d}", file=sys.stderr) or 1)
txt = re.sub(r"^\s*//.*$", "", open(p).read(), flags=re.M)
perm = json.loads(txt).get("permission", {})
ext = perm.get("external_directory")
ext_ok = ext == "deny" or (isinstance(ext, dict) and ext.get("*") == "deny")
sh = perm.get("shell") or perm.get("bash") or {}
sh_ok = isinstance(sh, dict) and sh.get("*../*") == "deny"
if not (ext_ok and sh_ok):
    print(f"opencode.sh: {p}: permission.external_directory must deny '*' and "
          "permission.shell must deny '*../*'", file=sys.stderr)
    sys.exit(1)
EOF

# Inkling 2 Small: opencode 2.4.3 asks Ollama for max_tokens 256000, but the
# model allows 131072, so the first request fails (provider.invalid-request) and the run
# ends with 0 tool calls. Require an output cap in the project's or the global config.
if [ "${MODEL##*/}" = "inkling-2-small" ]; then
  python3 - "$DIR" <<'EOF' || fail "add the Inkling output cap (see templates/opencode.json) to $DIR/opencode.json"
import json, os, re, sys
for p in (os.path.join(sys.argv[1], "opencode.json"), os.path.join(sys.argv[1], "opencode.jsonc"),
          os.path.expanduser("~/.config/opencode/opencode.json"),
          os.path.expanduser("~/.config/opencode/opencode.jsonc")):
    if not os.path.exists(p):
        continue
    try:
        cfg = json.loads(re.sub(r"^\s*//.*$", "", open(p).read(), flags=re.M))
    except ValueError:
        continue
    out = (((cfg.get("provider") or {}).get("ollama-cloud") or {}).get("models") or {}) \
        .get("inkling-2-small", {}).get("limit", {}).get("output")
    if isinstance(out, int) and out <= 131072:
        sys.exit(0)
print('opencode.sh: inkling-2-small needs "provider": {"ollama-cloud": {"models": {"inkling-2-small": '
      '{"limit": {"context": 1048576, "output": 131072}}}}} in the project or global opencode.json',
      file=sys.stderr)
sys.exit(1)
EOF
fi

if [ -z "$LOG" ]; then
  mkdir -p "$HOME/.cache/model-eval"
  LOG="$HOME/.cache/model-eval/$(date +%Y%m%d-%H%M%S).log"
fi
echo "$LOG"
echo "launch: dir=$DIR model=$MODEL ${SESSION:+session=$SESSION}${TITLE:+new=\"$TITLE\"} at $(date '+%H:%M:%S')" > "$LOG"

cd "$DIR" || fail "cannot cd to $DIR"

# opencode v2 (2.x). v1's `--dir` flag is gone: the working directory is the
# project. --standalone: a private server per run (instead of the shared
# background service), so --print-logs includes server logs and killing the run
# stops everything. --format json: one JSON event per line (step_start,
# tool_use, text, step_finish) with the session id; status.py parses it.
# --log-level must be lower case in v2.
OPENCODE=(opencode)
if [ -n "$SANDBOX" ]; then
  [ -f "$SANDBOX" ] || fail "--sandbox profile not found: $SANDBOX"
  OPENCODE=(sandbox-exec -f "$SANDBOX" opencode)
  echo "launch: sandbox=$SANDBOX" >> "$LOG"
fi
if [ -n "$WRAP" ]; then
  read -r -a WRAP_CMD <<< "$WRAP"
  OPENCODE=("${WRAP_CMD[@]}" opencode)
  echo "launch: wrap=$WRAP" >> "$LOG"
fi

CONNECT=(--standalone)
if [ -n "$SERVER_PORT" ]; then
  [ -n "${OPENCODE_PASSWORD:-}" ] || fail "--server-port needs OPENCODE_PASSWORD"
  "${OPENCODE[@]}" serve --hostname 127.0.0.1 --port "$SERVER_PORT" >> "$LOG" 2>&1 &
  SERVER_PID=$!
  trap 'pkill -P "$SERVER_PID" 2>/dev/null; kill "$SERVER_PID" 2>/dev/null' EXIT
  for _ in $(seq 1 30); do
    grep -q "server listening on http://127.0.0.1:$SERVER_PORT" "$LOG" && break
    kill -0 "$SERVER_PID" 2>/dev/null || fail "opencode server exited at startup (see $LOG)"
    sleep 1
  done
  grep -q "server listening on http://127.0.0.1:$SERVER_PORT" "$LOG" || fail "opencode server not listening after 30 s (see $LOG)"
  CONNECT=(--server "http://127.0.0.1:$SERVER_PORT")
  echo "launch: server=127.0.0.1:$SERVER_PORT" >> "$LOG"
fi

run_once() {
  if [ -n "$SESSION" ]; then
    "${OPENCODE[@]}" run "${CONNECT[@]}" --print-logs --log-level info --format json --session "$SESSION" -m "$MODEL" ${EXTRA[@]+"${EXTRA[@]}"} "$(cat "$PROMPT")" >> "$LOG" 2>&1 &
  else
    "${OPENCODE[@]}" run "${CONNECT[@]}" --print-logs --log-level info --format json --title "$TITLE" -m "$MODEL" ${EXTRA[@]+"${EXTRA[@]}"} "$(cat "$PROMPT")" >> "$LOG" 2>&1 &
  fi
  PID=$!
}

kill_run() {
  # the standalone server is a child (`opencode serve --stdio`); it outlives a
  # killed parent unless it is killed too
  pkill -P "$1" 2>/dev/null; kill "$1" 2>/dev/null; sleep 2
  pkill -9 -P "$1" 2>/dev/null; kill -9 "$1" 2>/dev/null
}

# Some launches hang at startup without reaching the model (v1: after "init";
# v2: about 1 in 5 launches print nothing at all) (the session is untouched). Retry those automatically.
HANG_SECONDS=45
MAX_RETRIES=2
attempt=0
while :; do
  start_bytes=$(wc -c < "$LOG")
  run_once
  waited=0
  while kill -0 "$PID" 2>/dev/null && [ $waited -lt $HANG_SECONDS ]; do
    if tail -c +"$((start_bytes + 1))" "$LOG" | grep -q '"type":"step_start"'; then
      break
    fi
    sleep 3; waited=$((waited + 3))
  done
  if kill -0 "$PID" 2>/dev/null && ! tail -c +"$((start_bytes + 1))" "$LOG" | grep -q '"type":"step_start"' \
     && [ $attempt -lt $MAX_RETRIES ]; then
    attempt=$((attempt + 1))
    kill_run "$PID"
    echo "opencode.sh: no model call ${HANG_SECONDS}s after start; retry $attempt of $MAX_RETRIES at $(date '+%H:%M:%S')" >> "$LOG"
    continue
  fi
  wait "$PID"
  echo "EXIT $?" >> "$LOG"
  break
done
