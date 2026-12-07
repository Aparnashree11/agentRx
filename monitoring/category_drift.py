"""Predicted-category drift for the AgentRx judge (MONITORING.md, monitor M6).

Compares the histogram of predicted failure categories in a new judge run with a
reference histogram. It needs no labels, so it works on any run, including runs on
reworded releases and traces nobody has annotated.

Bins: categories 1-9 of the AgentRx taxonomy, plus one bin for "no category"
(0, no error predicted, or 10, inconclusive), so a run that stops committing to a
category is caught too. Test: permutation test of homogeneity on the 2 x k table
(statistic: Pearson chi-square; bins empty in both runs are dropped). Alarm if
p < 0.01. The permutation uses a fixed seed, so the same input gives the same p.

Usage:
  python monitoring/category_drift.py runs/<run>/judge_output/runs/run1.json
  python monitoring/category_drift.py results/tau_sol_r1_scores.json --reference other_run1.json
A run is a judge run1.json (detailed_results) or a baselines/score_runs.py scores file
(rows with pred_category). Exit code 1 on alarm, 2 on bad input. Standard library only.
"""
import argparse
import json
import random
import sys

CATEGORIES = list(range(1, 10))
NO_CATEGORY = "0/10"
BINS = CATEGORIES + [NO_CATEGORY]
# The reference run's predicted categories 1-9 (MONITORING.md §1, M6): 29 predictions,
# none inconclusive. Pass --reference to compare against a run file instead.
REFERENCE = {1: 19, 2: 4, 3: 0, 4: 4, 5: 2, 6: 0, 7: 0, 8: 0, 9: 0, NO_CATEGORY: 0}
ALPHA = 0.01
PERMUTATIONS = 20000
MIN_N = 29  # the full frozen tau-bench set; partial runs are not scored
NAMES = {  # category names as the judge and the labels spell them, for runs that use names
    "instruction": 1, "invention": 2, "invalid invocation": 3, "misinterpretation": 4,
    "intent-plan": 5, "intent plan": 5, "underspecified": 6, "intent not supported": 7,
    "guardrails": 8, "system failure": 9, "inconclusive": 10, "no error": 0,
}


def to_bin(value):
    """The bin of one predicted category: an int code, a digit string or a name."""
    if isinstance(value, bool):
        raise ValueError(f"not a category: {value!r}")
    if isinstance(value, int):
        code = value
    elif isinstance(value, str) and value.strip().lstrip("-").isdigit():
        code = int(value.strip())
    elif isinstance(value, str):
        text = value.strip().lower().replace("_", " ")
        matches = [c for k, c in NAMES.items() if k in text]
        if len(set(matches)) != 1:
            raise ValueError(f"unknown category {value!r}")
        code = matches[0]
    else:
        raise ValueError(f"not a category: {value!r}")
    if code in CATEGORIES:
        return code
    if code in (0, 10):
        return NO_CATEGORY
    raise ValueError(f"category code out of range: {code}")


def predictions(path):
    """Predicted categories, one per trajectory, from a run1.json or a scores file."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, dict) and "detailed_results" in data:
        out = []
        for row in data["detailed_results"]:
            failures = row.get("failures") or []
            out.append(failures[0].get("failure_case") if failures else 0)
        return out
    if isinstance(data, dict) and "rows" in data:
        return [row["pred_category"] for row in data["rows"]]
    raise ValueError(f"{path}: expected a judge run1.json (detailed_results) or a scores file (rows)")


def histogram(values):
    counts = {b: 0 for b in BINS}
    for value in values:
        counts[to_bin(value)] += 1
    return counts


def chi_square(a, b, bins):
    """Pearson chi-square of homogeneity for two count vectors over the given bins."""
    na, nb = sum(a[k] for k in bins), sum(b[k] for k in bins)
    total, stat = na + nb, 0.0
    for k in bins:
        col = a[k] + b[k]
        for n, obs in ((na, a[k]), (nb, b[k])):
            expected = n * col / total
            stat += (obs - expected) ** 2 / expected
    return stat


def permutation_p(new, ref, permutations=PERMUTATIONS, seed=0):
    """P-value of the chi-square statistic under random relabelling of the pooled predictions."""
    bins = [k for k in BINS if new[k] + ref[k] > 0]
    if len(bins) < 2:
        return 0.0, 1.0  # one bin in total: both runs predict the same single category
    observed = chi_square(new, ref, bins)
    pooled = [k for k in bins for _ in range(new[k] + ref[k])]
    n_new = sum(new[k] for k in bins)
    rng = random.Random(seed)
    extreme = 0
    for _ in range(permutations):
        rng.shuffle(pooled)
        a = {k: 0 for k in bins}
        for k in pooled[:n_new]:
            a[k] += 1
        b = {k: new[k] + ref[k] - a[k] for k in bins}
        extreme += chi_square(a, b, bins) >= observed - 1e-9
    return observed, (extreme + 1) / (permutations + 1)


def check(new_values, ref_counts, min_n=MIN_N, alpha=ALPHA, permutations=PERMUTATIONS):
    new = histogram(new_values)
    n = sum(new.values())
    if n < min_n:
        raise ValueError(f"run has {n} predictions; at least {min_n} needed (partial runs are not scored)")
    stat, p = permutation_p(new, ref_counts, permutations)
    return {"n": n, "reference_n": sum(ref_counts.values()), "new": new, "reference": ref_counts,
            "chi_square": round(stat, 4), "p_value": round(p, 5), "alpha": alpha, "alarm": p < alpha}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run", help="New judge run: run1.json or a scores file")
    ap.add_argument("--reference", help="Reference run file (default: the M6 reference histogram)")
    ap.add_argument("--min-n", type=int, default=MIN_N)
    ap.add_argument("--json", action="store_true", help="Print the result as JSON")
    args = ap.parse_args(argv)
    try:
        ref = histogram(predictions(args.reference)) if args.reference else dict(REFERENCE)
        result = check(predictions(args.run), ref, args.min_n)
    except (OSError, ValueError, KeyError) as exc:
        print(f"category_drift: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({**result, "new": {str(k): v for k, v in result["new"].items()},
                          "reference": {str(k): v for k, v in result["reference"].items()}}, indent=2))
    else:
        print(f"M6 predicted-category drift: {args.run}")
        def row(counts):
            return " ".join(f"{counts[b]:>4}" for b in BINS)
        print("  bins        " + " ".join(f"{str(b):>4}" for b in BINS))
        print(f"  new (n={result['n']:>2}) " + row(result["new"]))
        print(f"  ref (n={result['reference_n']:>2}) " + row(result["reference"]))
        print(f"  chi-square {result['chi_square']}, permutation p = {result['p_value']} (alarm if p < {ALPHA})")
        print("RESULT: ALARM - investigate; run the M4/M5 canary (MONITORING.md section 4)"
              if result["alarm"] else "RESULT: no alarm")
    return 1 if result["alarm"] else 0


if __name__ == "__main__":
    sys.exit(main())
