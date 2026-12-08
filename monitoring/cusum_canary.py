"""Canary drift detector for the AgentRx judge (MONITORING.md, monitors M4 and M5).

Reads one row per clean-baseline judge run and runs two-sided CUSUM
(Gama et al., 2014, Sec. 3.2.1) per domain:
g_t = max(0, g_{t-1} + (x_t - delta)); alarm if g_t > lambda; g resets to 0 after an alarm.
Each domain is scored on its own metric against its own reference.

Usage:  python monitoring/cusum_canary.py [path/to/canary_runs.csv]
Exit code 1 if any alarm fires, so the check can gate a pipeline step.
Standard library only.
"""
import csv, json, sys
from pathlib import Path

DETECTORS = {
    "tau_retail": {   # n = 29; step = within +/-2 of the label
        # M4: exact step in the 4 sol runs is 12, 12, 12, 9 -> ref = their mean, 11.25.
        # delta 1, lambda 2: the worst sol run gives g = 1.25 (no alarm); one run at
        # 8 or below (a drop of 4 from the stable runs) alarms on that run.
        "step_correct":     {"ref": 11.25, "delta": 1.0, "lam": 2.0},
        # M5: 10, 8, 9, 7 of 29 -> mean 8.5, sd ~1.3. delta = 1 sd.
        "category_correct": {"ref": 8.5,  "delta": 1.3, "lam": 3.0},
    },
    "magentic_one": {  # n = 44; step = exact match. PROVISIONAL: one sol clean run, spread unknown.
        "step_correct":     {"ref": 15.0, "delta": 1.0, "lam": 2.0},
    },
}
MIN_N = {"tau_retail": 29, "magentic_one": 44}  # the full frozen set; partial runs are not scored


def cusum(rows, metric, p, min_n):
    g_low = g_high = 0.0
    trace, fired = [], False
    for r in rows:
        n = int(r["n"])
        if n < min_n:
            trace.append({"run": r["run_id"], "skipped": f"n={n} < {min_n}"})
            continue
        obs = float(r[metric])
        g_low = max(0.0, g_low + (p["ref"] - obs) - p["delta"])    # drop
        g_high = max(0.0, g_high + (obs - p["ref"]) - p["delta"])  # rise
        alarm, shown_low, shown_high = None, g_low, g_high
        if g_low > p["lam"]:
            alarm, g_low = "DROP", 0.0
        elif g_high > p["lam"]:
            alarm, g_high = "RISE", 0.0
        fired |= alarm is not None
        trace.append({"run": r["run_id"], "judge": r["judge"], "source": r["source"], "observed": obs,
                      "g_low": round(shown_low, 3), "g_high": round(shown_high, 3), "alarm": alarm})
    return trace, fired


def run(path):
    all_rows = list(csv.DictReader(open(path)))
    report, any_alarm = {}, False
    for domain, metrics in DETECTORS.items():
        rows = sorted([r for r in all_rows if r["domain"] == domain], key=lambda r: int(r["order"]))
        for metric, p in metrics.items():
            trace, fired = cusum(rows, metric, p, MIN_N[domain])
            any_alarm |= fired
            report[f"{domain}/{metric}"] = {"params": p, "min_n": MIN_N[domain], "trace": trace}
    return report, any_alarm


if __name__ == "__main__":
    here = Path(__file__).parent
    path = sys.argv[1] if len(sys.argv) > 1 else here / "canary_runs.csv"
    report, any_alarm = run(path)
    out = here / "output"
    out.mkdir(exist_ok=True)
    (out / "cusum_canary_output.json").write_text(json.dumps(report, indent=2))
    lines = []
    for key, rep in report.items():
        p = rep["params"]
        lines.append(f"== {key}  (ref {p['ref']}, delta {p['delta']}, lambda {p['lam']}, n >= {rep['min_n']})")
        for t in rep["trace"]:
            if "skipped" in t:
                lines.append(f"  {t['run']:<15} skipped: {t['skipped']}")
                continue
            flag = f"  <-- ALARM ({t['alarm']})" if t["alarm"] else ""
            lines.append(f"  {t['run']:<15} {t['judge']:<12} observed {t['observed']:>4.0f}  "
                         f"g_low {t['g_low']:>5.2f}  g_high {t['g_high']:>5.2f}{flag}")
    lines.append("RESULT: ALARM - pause reworded-release judging, see MONITORING.md section 4"
                 if any_alarm else "RESULT: no alarm")
    text = "\n".join(lines)
    (out / "cusum_canary_output.txt").write_text(text + "\n")
    print(text)
    sys.exit(1 if any_alarm else 0)
