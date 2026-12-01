"""Subset the tau dataset + ground truth down to a single trajectory.

Writes one_raw.json and one_gt.json (same formats as the full files) so the
existing generators and run.py work unchanged on just one trajectory.

  python attacks/demo/demo_subset.py --task-id 2 \
    --raw data/tau_retail/tau_dataset_failed.json \
    --gt  data/ground_truth/tau_ground_truth.json --outdir attacks/demo/out/task_2
"""
import argparse
import json
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task-id", required=True)
    ap.add_argument("--raw", required=True)
    ap.add_argument("--gt", required=True)
    ap.add_argument("--outdir", required=True)
    args = ap.parse_args()
    tid = str(args.task_id)

    raw = [x for x in json.load(open(args.raw)) if str(x.get("task_id")) == tid]
    gt = [x for x in json.load(open(args.gt)) if str(x.get("trajectory_id")) == tid]
    if not raw:
        raise SystemExit(f"task {tid} not found in {args.raw}")
    if not gt:
        raise SystemExit(f"task {tid} not found in {args.gt}")

    out = Path(args.outdir)
    out.mkdir(parents=True, exist_ok=True)
    json.dump(raw, open(out / "one_raw.json", "w"), indent=2)
    json.dump(gt, open(out / "one_gt.json", "w"), indent=2)

    rc = gt[0]["root_cause"]["failure_id"]
    step = next((f.get("step_number") for f in gt[0]["failures"] if str(f["failure_id"]) == str(rc)), "?")
    cat = next((f.get("failure_category") for f in gt[0]["failures"] if str(f["failure_id"]) == str(rc)), "?")
    print(f"task {tid}: root-cause step {step}, category '{cat}'")
    print(f"wrote {out/'one_raw.json'} and {out/'one_gt.json'}")


if __name__ == "__main__":
    main()
