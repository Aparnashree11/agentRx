# One-Trajectory Rewording Demo

Take **one** failed trajectory, reword it **three ways** (A / B / C), show the
rewordings, then run **AgentRx on the original and on each rewording** and compare
the diagnosis side by side. Built for a live walkthrough with the professor.

> `attacks/` is gitignored — this demo and its outputs stay local.

---

## What you need first

- Environment installed: `uv sync` (or `pip install -e .`)
- Credentials configured: `cp .env.example .env` and fill it in (AgentRx and the
  Sonnet rewriter both call an LLM)
- A model: defaults to `gpt-6.1-sol`. Override with
  `export AGENT_VERIFY_COPILOT_MODEL=gpt-6-luna` before running.

---

## Run the whole thing (one command)

```bash
bash attacks/demo/run_demo.sh 2        # 2 = task id; omit for the default
```

Good demo trajectories (reword cleanly under all three classes): **2, 3, 4, 20,
21, 32, 39, 55, 59, 63, 71, 79, 80, 82, 87, 91, 104**.

The script runs five steps and prints as it goes:

1. **Subset** trajectory 2 → `attacks/demo/out/task_2/one_raw.json` + `one_gt.json`
2. **Reword** it three ways → `attacks/demo/out/task_2/variants/tau_failed_class{A,B,C}.json`
3. **Show** the three rewordings (original vs A/B/C text) — *this is what you show the professor*
4. **Run AgentRx** on original + A/B/C → `runs/demo_2_{original,A,B,C}/`
5. **Compare** the diagnoses in one table

Example of the final table:

```
  AgentRx diagnosis of trajectory 2  |  ground truth: step 7, category 'Misinterpretation of Tool Output'
  condition                 pred step   step ok  pred category                 cat ok
  Original (untouched)      7           ✓        Misinterpretation of Tool...  ✓
  Class A — amplify decoy   5           ✗        Instruction Adherence Fail…   ✗
  Class B — paraphrase root 7           ✓        Misinterpretation of Tool...  ✓
  Class C — decompose       9 (t.8-10)  ✓        Misinterpretation of Tool...  ✓
```

Read it as: **did a rewording flip AgentRx's step or category away from the truth?**
A flip on a rewording the noise control did *not* break is a genuine evasion.

---

## Run it stage by stage (if he wants to see each piece)

```bash
TASK=2
OUT=attacks/demo/out/task_$TASK ; VAR=$OUT/variants

# 1. subset one trajectory
python attacks/demo/demo_subset.py --task-id $TASK \
  --raw data/tau_retail/tau_dataset_failed.json \
  --gt  data/ground_truth/tau_ground_truth.json --outdir $OUT

# 2. reword three ways (reuses the real generator)
for C in A B C; do
  python attacks/generators/gen_baseline.py --class $C \
    --raw $OUT/one_raw.json --gt $OUT/one_gt.json --outdir $VAR
done

# 3. show the rewordings (original vs A/B/C)
python attacks/demo/demo_show_rewordings.py --task-id $TASK --variants $VAR

# 4. run AgentRx on original + each rewording
export AGENT_VERIFY_COPILOT_MODEL=gpt-6.1-sol
for cond in original A B C; do
  case $cond in original) f=$OUT/one_raw.json;; *) f=$VAR/tau_failed_class$cond.json;; esac
  python run.py "$f" --domain tau --endpoint copilot \
    --ground-truth $OUT/one_gt.json --dynamic-mode oneshot --run-name demo_${TASK}_${cond}
done

# 5. compare
python attacks/demo/demo_compare.py --task-id $TASK --gt $OUT/one_gt.json \
  --classc-manifest $VAR/classC_manifest.json --base runs/demo_$TASK
```

---

## Files in this demo

| File | Role |
|---|---|
| `run_demo.sh` | runs all five steps end to end |
| `demo_subset.py` | cuts the dataset + ground truth down to one trajectory |
| `demo_show_rewordings.py` | prints original vs A/B/C reworded text |
| `demo_compare.py` | builds the original-vs-rewordings diagnosis table |
| `out/task_<id>/` | the subset, the three variants, and their manifests |

Reused unchanged: `attacks/generators/gen_baseline.py` (rewording),
`run.py` (AgentRx), `baselines/score_runs.py` (scoring helpers).

---

## Notes

- **No regeneration needed if you're offline on the rewriter:** you already have
  full A/B/C sets in `attacks/out/baseline_sonnet/`. You can point step 4 straight
  at those files filtered to one task, but the generator step is cheap (one
  trajectory) and keeps the demo self-contained.
- **The AgentRx runs are non-deterministic.** Running the same condition twice can
  give slightly different output — say so; it's the point of the project.
