"""Mine a 'bait catalog' from AgentRx's own tau-bench invariants (clean run).

For each trajectory we collect the invariants AgentRx generated — assertion name,
taxonomy target, and the natural-language check hint describing what signal it looks
for. This is the detector's surface cues, mined from the tuning domain (tau) only.
Card 3's structured prompt shows the generator these cues so it can paraphrase the
root-cause step to preserve meaning AND the mistake while reducing incidental surface
overlap with them. Facts/numbers/the error are never changed (enforced in the prompt).

Usage:
  python mine_bait_catalog.py --clean-run ../../runs/tau_sol_r1 --out ../out/deep_structured/bait_catalog.json
"""
import argparse
import glob
import json
import os


def shorten(s, n=320):
    s = " ".join(str(s or "").split())
    return s[:n] + ("..." if len(s) > n else "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--clean-run", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    static = json.load(open(os.path.join(args.clean_run, "static_invariants.json")))
    global_cues = [{"assertion_name": inv.get("assertion_name"),
                    "taxonomy_targets": inv.get("taxonomy_targets"),
                    "check_hint": shorten(inv.get("check_hint"))}
                   for inv in static.get("invariants", [])]

    catalog = {"_global_static_cues": global_cues, "by_trajectory": {}}
    for f in sorted(glob.glob(os.path.join(args.clean_run, "dynamic_invariants", "out_*_oneshot.json"))):
        d = json.load(open(f))
        tid = str(d.get("trajectory_id"))
        dyn = d.get("dynamic_invariants") or []
        catalog["by_trajectory"][tid] = [
            {"assertion_name": inv.get("assertion_name"),
             "taxonomy_targets": inv.get("taxonomy_targets"),
             "event_trigger": inv.get("event_trigger"),
             "check_hint": shorten(inv.get("check_hint"))}
            for inv in dyn]

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    json.dump(catalog, open(args.out, "w"), indent=2)
    nt = len(catalog["by_trajectory"])
    ndyn = sum(len(v) for v in catalog["by_trajectory"].values())
    print(f"global static cues: {len(global_cues)}  trajectories: {nt}  dynamic cues: {ndyn}")
    print("-> " + args.out)


if __name__ == "__main__":
    main()
