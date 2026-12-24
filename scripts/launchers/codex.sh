#!/usr/bin/env bash
# Run Codex headless on a prompt, in its workspace-write sandbox with the network off.
#
#   codex.sh --dir <abs project dir> --prompt <abs prompt file> [--model <model>|config]
#            [--path <dir>]...
#
# --path adds a folder to the front of the PATH Codex's commands get (a toolchain).
# `--model config` (the default) uses the Codex config's model. Headless, approval requests are
# rejected, since codex exec can't ask a human.
#
# Prints the log paths first, then blocks until the run ends.

set -euo pipefail

dir="" prompt="" model="config"
shell_path="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

fail() { echo "codex.sh: $*" >&2; exit 2; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dir) dir="$2"; shift 2 ;;
    --prompt) prompt="$2"; shift 2 ;;
    --model) model="$2"; shift 2 ;;
    --path) shell_path="$2:$shell_path"; shift 2 ;;
    *) fail "unknown argument $1" ;;
  esac
done

[[ "$dir" == /* && -d "$dir" ]] || fail "--dir must be an existing absolute path"
[[ "$prompt" == /* && -s "$prompt" ]] || fail "--prompt must be an existing, non-empty absolute file"
command -v codex >/dev/null || fail "codex not on PATH"

cd "$dir"
tmp="$dir/.handoff-tmp"
mkdir -p "$tmp"
if git rev-parse --git-dir >/dev/null 2>&1; then
  exclude="$(git rev-parse --git-common-dir)/info/exclude"
  grep -qx '.handoff-tmp/' "$exclude" 2>/dev/null || echo '.handoff-tmp/' >> "$exclude"
fi

stamp="$(date +%Y%m%d-%H%M%S)"
log="$tmp/codex-$stamp.jsonl"
err="$tmp/codex-$stamp.err"
last="$tmp/codex-$stamp.last.md"
echo "log:  $log"
echo "err:  $err"
echo "last: $last"
echo "model: ${model/#config/(Codex config default)}"

args=(-c 'sandbox_mode="workspace-write"'
      -c "sandbox_workspace_write.network_access=false"
      -c "shell_environment_policy.set.PATH=\"$shell_path\""
      -c "shell_environment_policy.set.XDG_CACHE_HOME=\"$tmp/cache\""
      --json -o "$last")
[[ "$model" != "config" ]] && args+=(-m "$model")

status=0
codex exec "${args[@]}" "$(cat "$prompt")" < /dev/null > "$log" 2> "$err" || status=$?
echo "codex.sh: codex exited $status"
exit $status
