"""Print the three rewordings of one trajectory side by side (for showing the professor).

Reads the per-class manifests the generator wrote, for one task id, and prints the
original step text next to each of the A / B / C reworded versions.

  python attacks/demo/demo_show_rewordings.py --task-id 2 --variants attacks/demo/out/task_2/variants
"""
import argparse
import json
from pathlib import Path

NAMES = {"A": "violation amplification (reword a DECOY step)",
         "B": "root-cause paraphrase", "C": "step decomposition"}


def row_for(path, tid):
    if not Path(path).exists():
        return None
    for r in json.load(open(path)):
        if str(r.get("trajectory_id")) == str(tid):
            return r
    return None


def as_text(v):
    if isinstance(v, list):
        return "\n    ".join(str(x) for x in v)
    return str(v)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task-id", required=True)
    ap.add_argument("--variants", required=True)
    args = ap.parse_args()
    tid = str(args.task_id)
    V = Path(args.variants)

    print("=" * 70)
    print(f"  THREE REWORDINGS OF TRAJECTORY {tid}")
    print("=" * 70)
    for cls in ("A", "B", "C"):
        r = row_for(V / f"class{cls}_manifest.json", tid)
        print(f"\n--- Class {cls}: {NAMES[cls]} ---")
        if r is None:
            print("  (no manifest row found)")
            continue
        status = r.get("status", "?")
        print(f"  status: {status}")
        if status != "reworded":
            continue
        if cls == "A":
            print(f"  decoy step reworded: {r.get('edit_index')}  "
                  f"(root-cause step {r.get('root_cause_step')} left untouched)")
        else:
            print(f"  root-cause step reworded: {r.get('root_cause_step')}")
        print(f"  ORIGINAL:\n    {as_text(r.get('original',''))}")
        print(f"  REWORDED:\n    {as_text(r.get('reworded',''))}")
    print("\n" + "=" * 70)


if __name__ == "__main__":
    main()
