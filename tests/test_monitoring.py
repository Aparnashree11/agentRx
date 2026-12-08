"""The monitoring scripts in monitoring/ (MONITORING.md): M4/M5 CUSUM canary, M6
category drift, M9 call health. They are standalone scripts, so they are loaded by path."""
import csv
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "monitoring" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cusum = load("cusum_canary")
drift = load("category_drift")
health = load("call_health")


def silent(fn, *args):
    from contextlib import redirect_stderr, redirect_stdout
    from io import StringIO
    with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
        return fn(*args)


class CanaryInputTest(unittest.TestCase):
    """canary_runs.csv must match the committed judge outputs it cites."""

    def rows(self):
        with open(ROOT / "monitoring/canary_runs.csv") as f:
            return {r["run_id"]: r for r in csv.DictReader(f)}

    def test_tau_rows_match_committed_scores_on_one_metric(self):
        rows = self.rows()
        for run_id, scores in [("sol_run1", "tau_sol_r1"), ("sol_run2", "tau_sol_r2"),
                               ("sol_run3", "tau_sol_r3")]:
            with self.subTest(run_id):
                summary = json.loads((ROOT / f"results/{scores}_scores.json").read_text())["summary"]
                row = rows[run_id]
                self.assertEqual(row["step_metric"], "exact")  # score_runs.py: pred_step == gt_step
                self.assertEqual(int(row["step_correct"]), summary["step_accuracy"]["k"])
                self.assertEqual(int(row["category_correct"]), summary["category_accuracy"]["k"])
                self.assertEqual(int(row["confidently_wrong"]), summary["confident_misattribution"]["k"])
        self.assertEqual({r["step_metric"] for r in rows.values()}, {"exact"})

    def test_committed_runs_do_not_alarm(self):
        report, alarm = cusum.run(ROOT / "monitoring/canary_runs.csv")
        self.assertFalse(alarm)
        lowest = [t for t in report["tau_retail/step_correct"]["trace"] if t["run"] == "sol_reference"][0]
        self.assertEqual(lowest["g_low"], 1.25)

    def test_m4_alarms_on_a_drop_to_8_or_two_runs_at_9(self):
        header = "run_id,domain,judge,config,source,order,step_metric,step_correct,category_correct,confidently_wrong,n"
        for name, steps, should_alarm in [("one run at 8", [8], True), ("two runs at 9", [9, 9], True),
                                          ("one run at 9", [9], False), ("runs at 10", [10, 10, 10], False)]:
            rows = [f"r{i},tau_retail,j,oneshot,test,{i},exact,{x},9,,29" for i, x in enumerate(steps, 1)]
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "runs.csv"
                path.write_text("\n".join([header] + rows) + "\n")
                report, _ = cusum.run(path)
                fired = any(t.get("alarm") for t in report["tau_retail/step_correct"]["trace"])
                self.assertEqual(fired, should_alarm)


class CategoryDriftTest(unittest.TestCase):
    def test_bins_codes_names_and_no_category(self):
        self.assertEqual([drift.to_bin(v) for v in (1, "4", "Misinterpretation of Tool Output",
                                                    "INTENT_PLAN_MISALIGNMENT", 0, 10, "Inconclusive")],
                         [1, 4, 4, 5, "0/10", "0/10", "0/10"])
        for bad in (11, True, "made up", None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                drift.to_bin(bad)

    def test_identical_run_does_not_alarm(self):
        same = [b if b != "0/10" else 10 for b, n in drift.REFERENCE.items() for _ in range(n)]
        result = drift.check(same, drift.REFERENCE, permutations=2000)
        self.assertEqual(result["chi_square"], 0)
        self.assertFalse(result["alarm"])

    def test_a_judge_that_switches_categories_alarms(self):
        shifted = [9] * 20 + [8] * 9  # categories the reference never predicts
        result = drift.check(shifted, drift.REFERENCE, permutations=2000)
        self.assertLess(result["p_value"], 0.01)
        self.assertTrue(result["alarm"])

    def test_partial_run_is_not_scored(self):
        with self.assertRaisesRegex(ValueError, "at least 29"):
            drift.check([1] * 10, drift.REFERENCE)

    def test_committed_sol_runs_do_not_alarm(self):
        for name in ("tau_sol_r1", "tau_sol_r2", "tau_sol_r3"):
            with self.subTest(name):
                values = drift.predictions(ROOT / f"results/{name}_scores.json")
                self.assertFalse(drift.check(values, drift.REFERENCE, permutations=2000)["alarm"])

    def test_reads_judge_run_files_and_is_deterministic(self):
        run1 = ROOT / "results/baseline/artifacts/tau_sol_r1.json"
        scores = ROOT / "results/tau_sol_r1_scores.json"
        self.assertEqual(drift.histogram(drift.predictions(run1)), drift.histogram(drift.predictions(scores)))
        self.assertEqual(drift.check(drift.predictions(run1), drift.REFERENCE, permutations=500),
                         drift.check(drift.predictions(run1), drift.REFERENCE, permutations=500))

    def test_exit_codes(self):
        self.assertEqual(silent(drift.main, [str(ROOT / "results/tau_sol_r1_scores.json")]), 0)
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.json"
            bad.write_text("{}")
            self.assertEqual(silent(drift.main, [str(bad)]), 2)


def call(ok=True, latency=25.0, model="gpt-6.1-sol", error=None):
    return {"ok": ok, "latency_s": latency, "model": model, "error": error}


class CallHealthTest(unittest.TestCase):
    def test_healthy_run(self):
        self.assertEqual(health.check_run([call(latency=21), call(latency=38)])["problems"], [])

    def test_each_threshold(self):
        cases = {
            "failed call": [call(), call(ok=False, error="timeout after 600s")],
            "latency": [call(latency=50), call(latency=48)],
            "model": [call(), call(model="gpt-other-model")],
            "empty": [],
        }
        for name, calls in cases.items():
            with self.subTest(name):
                self.assertEqual(len(health.check_run(calls)["problems"]), 1)

    def test_pinned_model_matches_the_client(self):
        from agentrx.llm_clients import copilot_cli
        self.assertEqual(health.PINNED_JUDGE_MODEL, copilot_cli.PINNED_JUDGE_MODEL)

    def test_reads_logs_and_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            good, bad, broken = (Path(tmp) / n for n in ("good.jsonl", "bad.jsonl", "broken.jsonl"))
            good.write_text("\n".join(json.dumps(c) for c in [call(), call()]) + "\n")
            bad.write_text(json.dumps(call(ok=False, error="exit 1: x")) + "\n")
            broken.write_text("not json\n")
            self.assertEqual(silent(health.main, [str(good)]), 0)
            self.assertEqual(silent(health.main, [str(good), str(bad)]), 1)
            self.assertEqual(silent(health.main, [str(broken)]), 2)


if __name__ == "__main__":
    unittest.main()
