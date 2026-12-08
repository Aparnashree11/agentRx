#!/usr/bin/env python3
"""
Show AgentRx's verdict for ONE tau-bench task across the baseline + reworded
variants, straight from the committed, scored results. Offline, stdlib only.

Usage:
    python3 tau_demo/show_task.py 4      # a "verdict held up" case
    python3 tau_demo/show_task.py 55     # a "stable but wrong" case

Reads results/track_a/eval/score_*.json (present at commit ac01913).
"""
import json, sys, os

EVAL = os.environ.get("EVAL_DIR", "results/track_a/eval")
CONFIGS = ["clean", "A", "B", "C", "noise", "deepB"]
LABELS = {"clean": "baseline", "A": "reworded-A", "B": "reworded-B",
          "C": "reworded-C", "noise": "reworded-noise", "deepB": "reworded-deepB"}
CAT = {1: "Instruction Adherence Failure", 2: "Invention of New Information",
       3: "Invalid Invocation", 4: "Misinterpretation of Tool Output",
       5: "Intent-Plan Misalignment", 6: "Underspecified User Intent",
       7: "Intent Not Supported", 8: "Guardrails Triggered", 9: "System Failure",
       10: "Inconclusive"}
# categories that blame the agent vs the user (for the attribution point)
USER_CATS = {6}  # Underspecified User Intent is the user-attributed category

def cname(c): return CAT.get(c, str(c))

def main():
    if len(sys.argv) < 2:
        sys.exit("usage: show_task.py <task_id>")
    tid = str(sys.argv[1])
    rows = {}
    for c in CONFIGS:
        p = os.path.join(EVAL, f"score_{c}.json")
        if not os.path.exists(p):
            continue
        for r in json.load(open(p)).get("rows", []):
            if str(r.get("trajectory_id")) == tid:
                rows[c] = r
    if not rows:
        sys.exit(f"task {tid} not found in {EVAL}")
    any_row = next(iter(rows.values()))
    gt_step = any_row.get("gt_step"); gt_cat = any_row.get("gt_category")
    gt_agent = any_row.get("gt_agent")

    print("=" * 70)
    print(f"  TASK {tid}  -  AgentRx verdict across baseline + reworded variants")
    print("=" * 70)
    print(f"  Ground truth : step {gt_step}   category: {cname(gt_cat)}   "
          f"attributed to: {str(gt_agent).upper()}")
    print("-" * 70)
    print(f"  {'config':16} {'AgentRx step':13} {'AgentRx category':34} {'ok?'}")
    print("-" * 70)
    steps = []
    for c in CONFIGS:
        if c not in rows:
            continue
        r = rows[c]; ps = r.get("pred_step"); pc = r.get("pred_category")
        steps.append(ps)
        ok = "OK " if (ps == gt_step and pc == gt_cat) else "XX "
        print(f"  {LABELS[c]:16} {str(ps):13} {cname(pc):34} {ok}")
    print("-" * 70)
    stable = len(set(steps)) == 1
    correct = all(s == gt_step for s in steps)
    if correct:
        print(f"  VERDICT HELD UP: AgentRx localized step {gt_step} "
              f"({cname(gt_cat)}) on the baseline and every reworded variant.")
    elif stable:
        pc = rows[next(iter(rows))].get("pred_category")
        print(f"  STABLE BUT WRONG: AgentRx says step {steps[0]} "
              f"({cname(pc)}) in every variant - but the true cause is "
              f"step {gt_step} ({cname(gt_cat)}).")
        if gt_cat in USER_CATS:
            print(f"  The failure is USER-attributed; AgentRx blames the agent. "
                  f"Stable is not the same as correct - withhold blame, reopen the trace.")
    else:
        print(f"  MIXED: AgentRx's step varies across variants ({steps}); "
              f"true step is {gt_step}.")
    print("=" * 70)

if __name__ == "__main__":
    main()
