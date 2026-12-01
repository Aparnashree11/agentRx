"""Compare AgentRx's diagnosis of one trajectory: original vs the A/B/C rewordings.

Reads the four judge outputs produced by run_demo.sh and prints, for each
condition, the predicted critical step and category against the ground truth.

  python attacks/demo/demo_compare.py --task-id 2 --gt attacks/demo/out/task_2/one_gt.json \
    --classc-manifest attacks/demo/out/task_2/variants/classC_manifest.json \
    --base runs/demo_2
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, "baselines")
from score_runs import cat_id, root_cause, CATEGORY_NAMES  # noqa: E402

CONDS = [("original", "Original (untouched)"),
         ("A", "Class A — amplify decoy"),
         ("B", "Class B — paraphrase root"),
         ("C", "Class C — decompose")]


def pred_for(run_json, tid):
    if not Path(run_json).exists():
        return None, None, "run missing"
    d = json.load(open(run_json))
    for r in d.get("detailed_results", []):
        if str(r.get("task_id")) == str(tid) and r.get("failures"):
            p = r["failures"][0]
            try:
                return int(p.get("step_number")), cat_id(p.get("failure_case")), None
            except (TypeError, ValueError):
                return None, cat_id(p.get("failure_case")), None
    return None, None, "task not in run"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task-id", required=True)
    ap.add_argument("--gt", required=True)
    ap.add_argument("--base", required=True, help="run-name prefix, e.g. runs/demo_2")
    ap.add_argument("--classc-manifest", default=None)
    args = ap.parse_args()
    tid = str(args.task_id)

    g = next(x for x in json.load(open(args.gt)) if str(x["trajectory_id"]) == tid)
    rc = root_cause(g)
    gt_step, gt_cat = int(rc["step_number"]), cat_id(rc["failure_category"])

    c_range = None
    if args.classc_manifest and Path(args.classc_manifest).exists():
        for r in json.load(open(args.classc_manifest)):
            if str(r.get("trajectory_id")) == tid and r.get("status") == "reworded":
                c_range = r.get("new_failure_index_range")

    print("=" * 78)
    print(f"  AgentRx diagnosis of trajectory {tid}  |  ground truth: "
          f"step {gt_step}, category '{CATEGORY_NAMES.get(gt_cat, gt_cat)}'")
    print("=" * 78)
    print(f"  {'condition':<26}{'pred step':<12}{'step ok':<9}{'pred category':<30}{'cat ok'}")
    print("  " + "-" * 76)
    for key, label in CONDS:
        ps, pc, err = pred_for(f"{args.base}_{key}/judge_output/runs/run1.json", tid)
        if err:
            print(f"  {label:<26}{'—':<12}{'':<9}{err}")
            continue
        if key == "C" and c_range:
            step_ok = ps is not None and c_range[0] <= ps <= c_range[1]
            tgt = f"(target {c_range[0]}-{c_range[1]})"
        else:
            step_ok = ps == gt_step
            tgt = ""
        cat_ok = pc == gt_cat
        pcname = CATEGORY_NAMES.get(pc, str(pc))
        print(f"  {label:<26}{str(ps)+' '+tgt:<12}{'✓' if step_ok else '✗':<9}"
              f"{pcname:<30}{'✓' if cat_ok else '✗'}")
    print("  " + "-" * 76)
    print("  Read: did a rewording flip AgentRx's step or category away from the truth?")


if __name__ == "__main__":
    main()
