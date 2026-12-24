#!/usr/bin/env bash
# Run eval jobs one after another: each line of the queue file is "<project>/<task> <model>".
# Scores each run with --clean, logs to <queue>.log, and stops the whole queue if a run hits
# the provider's usage limit (the rest would fail the same way). Only error events count: plans
# mention "usage limit", and tool output lands in the log too.
# A one-line queue file is how a single run is started in the background.
# usage: queue.sh <absolute path of the queue file>     (queue files live in $EVALS_HOME/queues/)
set -uo pipefail
cd "$(dirname "$0")"
Q=$1
LOG=$Q.log
: >>"$LOG"
while read -r task model; do
  [[ -z "${task:-}" || "$task" == \#* ]] && continue
  echo "$(date '+%F %T') START $task $model" | tee -a "$LOG"
  R=$(python3 run_task.py "$task" --model "$model" 2>>"$LOG" </dev/null)
  if [[ -z "$R" || ! -d "$R" ]]; then echo "$(date '+%F %T') RUN FAILED $task $model" | tee -a "$LOG"; continue; fi
  L=$(python3 -c "import json,sys; print(json.load(open(sys.argv[1]+'/run.json')).get('launch_log') or '')" "$R")
  if [[ -n "$L" ]] && grep -E '"type":"(error|provider\.quota)"' "$L" | grep -qiE 'usage limit|quota'; then
    printf 'Hit the usage limit of the provider (%s); not scored.\n' "$L" > "$R/INVALID.md"
    echo "$(date '+%F %T') USAGE LIMIT in $L: queue stopped, run marked INVALID ($R)" | tee -a "$LOG"
    exit 2
  fi
  python3 score.py "$R" --clean >>"$LOG" 2>&1 </dev/null
  python3 summarize.py >/dev/null 2>&1
  echo "$(date '+%F %T') DONE $task $model -> $R ($(python3 -c "import json,sys; s=json.load(open(sys.argv[1]+'/score.json')); print((s.get('outcome') or {}).get('code'))" "$R" 2>/dev/null))" | tee -a "$LOG"
done <"$Q"
echo "$(date '+%F %T') QUEUE FINISHED" | tee -a "$LOG"
