"""Judge call health per run (MONITORING.md, monitor M9; also re-checks M1).

Reads the per-call log the Copilot client writes for each run
(runs/<run_name>/judge_calls.jsonl, one JSON object per call; see
agentrx/llm_clients/copilot_cli.py) and checks, per run:
  - failed calls: any call that returned no output (non-zero exit, timeout, empty) -> alarm;
  - mean latency: outside 15-45 s (observed range 21-38 s) -> alarm;
  - judge model: any call whose --model is not the pinned judge -> alarm (M1 after the fact).

Usage:  python monitoring/call_health.py runs/<run>/judge_calls.jsonl [more runs ...]
Exit code 1 if any run alarms, 2 on bad input. Standard library only.
"""
import argparse
import json
import sys
from pathlib import Path

LATENCY_RANGE_S = (15.0, 45.0)
PINNED_JUDGE_MODEL = "gpt-6.1-sol"  # must match agentrx/llm_clients/copilot_cli.py


def read_calls(path):
    calls = []
    with open(path, encoding="utf-8") as f:
        for number, line in enumerate(f, 1):
            if line.strip():
                try:
                    calls.append(json.loads(line))
                except ValueError:
                    raise ValueError(f"{path}:{number}: not a JSON line")
    return calls


def check_run(calls, latency_range=LATENCY_RANGE_S, pinned=PINNED_JUDGE_MODEL):
    """Problems found in one run's calls, and its summary numbers."""
    problems = []
    if not calls:
        return {"calls": 0, "failed": 0, "mean_latency_s": None, "problems": ["no calls logged"]}
    failed = [c for c in calls if not c.get("ok")]
    latencies = [c["latency_s"] for c in calls if isinstance(c.get("latency_s"), (int, float))]
    mean = sum(latencies) / len(latencies) if latencies else None
    models = sorted({str(c.get("model")) for c in calls})
    if failed:
        reasons = sorted({str(c.get("error")) for c in failed})
        problems.append(f"{len(failed)} failed call(s): {'; '.join(reasons)[:300]}")
    if mean is None:
        problems.append("no latencies logged")
    elif not latency_range[0] <= mean <= latency_range[1]:
        problems.append(f"mean latency {mean:.1f} s outside {latency_range[0]:.0f}-{latency_range[1]:.0f} s")
    if models != [pinned]:
        problems.append(f"judge model(s) {models}, expected only {pinned!r} (M1)")
    return {"calls": len(calls), "failed": len(failed),
            "mean_latency_s": round(mean, 2) if mean is not None else None,
            "models": models, "problems": problems}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("logs", nargs="+", type=Path, help="judge_calls.jsonl, one per run")
    ap.add_argument("--json", action="store_true", help="Print the result as JSON")
    args = ap.parse_args(argv)
    report = {}
    try:
        for path in args.logs:
            report[str(path)] = check_run(read_calls(path))
    except (OSError, ValueError) as exc:
        print(f"call_health: {exc}", file=sys.stderr)
        return 2
    alarm = any(r["problems"] for r in report.values())
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for path, r in report.items():
            latency = "n/a" if r["mean_latency_s"] is None else f"{r['mean_latency_s']:.1f} s"
            print(f"{path}: {r['calls']} calls, {r['failed']} failed, mean latency {latency}")
            for problem in r["problems"]:
                print(f"  ALARM: {problem}")
        print("RESULT: ALARM - re-run the affected trajectories; check M1 (MONITORING.md section 4)"
              if alarm else "RESULT: no alarm")
    return 1 if alarm else 0


if __name__ == "__main__":
    sys.exit(main())
