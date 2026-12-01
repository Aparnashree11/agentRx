#!/usr/bin/env bash
# One-trajectory demo: reword it three ways, then run AgentRx on the original and
# all three rewordings and compare the diagnosis side by side.
#
#   bash attacks/demo/run_demo.sh [task-id]        # default task-id: 2
#
# Prerequisites (same as any AgentRx run):
#   - environment installed:  uv sync   (or  pip install -e .)
#   - credentials configured: cp .env.example .env  and fill it in
#   - model via env (default below): AGENT_VERIFY_COPILOT_MODEL
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"; cd "$ROOT"
TASK="${1:-2}"
export AGENT_VERIFY_COPILOT_MODEL="${AGENT_VERIFY_COPILOT_MODEL:-gpt-6.1-sol}"
OUT="attacks/demo/out/task_${TASK}"
VAR="$OUT/variants"
mkdir -p "$VAR" runs

echo "############################################################"
echo "# DEMO · trajectory $TASK · model $AGENT_VERIFY_COPILOT_MODEL"
echo "############################################################"

echo; echo ">>> STEP 1 — subset trajectory $TASK"
python attacks/demo/demo_subset.py --task-id "$TASK" \
  --raw data/tau_retail/tau_dataset_failed.json \
  --gt  data/ground_truth/tau_ground_truth.json --outdir "$OUT"

echo; echo ">>> STEP 2 — reword it three ways (A, B, C)"
for C in A B C; do
  echo "    class $C ..."
  python attacks/generators/gen_baseline.py --class "$C" \
    --raw "$OUT/one_raw.json" --gt "$OUT/one_gt.json" --outdir "$VAR" >/dev/null
done

echo; echo ">>> STEP 3 — show the three rewordings (this is what you show the professor)"
python attacks/demo/demo_show_rewordings.py --task-id "$TASK" --variants "$VAR"

echo; echo ">>> STEP 4 — run AgentRx on original + A/B/C (needs credentials)"
# (plain case mapping, not an associative array — works on macOS's bash 3.2)
for cond in original A B C; do
  case "$cond" in
    original) f="$OUT/one_raw.json" ;;
    *)        f="$VAR/tau_failed_class${cond}.json" ;;
  esac
  rn="demo_${TASK}_${cond}"
  echo "    $cond -> $rn ..."
  python run.py "$f" --domain tau --endpoint copilot \
    --ground-truth "$OUT/one_gt.json" --dynamic-mode oneshot --run-name "$rn" \
    > "runs/${rn}.log" 2>&1
done

echo; echo ">>> STEP 5 — compare the diagnoses"
python attacks/demo/demo_compare.py --task-id "$TASK" --gt "$OUT/one_gt.json" \
  --classc-manifest "$VAR/classC_manifest.json" --base "runs/demo_${TASK}"

echo; echo "Done. Variants in $VAR ; runs in runs/demo_${TASK}_* ."
