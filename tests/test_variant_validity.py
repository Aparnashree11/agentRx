"""Monitor M10 (MONITORING.md): variant validity per release. The committed releases
must reproduce the known numbers recorded in MONITORING.md, MODEL_CARD.md and RELEASE_PLAN.md."""
import importlib.util
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("variant_validity", ROOT / "monitoring/variant_validity.py")
m10 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m10)
TAU = "data/benchmark_versions/tau_retail"
MAG = "data/benchmark_versions/magentic_one"


class KnownNumbersTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = {r["release"]: r for r in map(m10.check_release, m10.releases([]))}

    def get(self, rel):
        return self.results[rel]

    def test_all_twelve_releases_are_checked(self):
        self.assertEqual(len(self.results), 12)

    def test_a_100_of_122_decoy_red_herrings_use_unseen_errors(self):
        rels = [self.get(f"{TAU}/step_decoy/{m}/v0.1.0") for m in ("haiku", "sonnet", "opus")]
        self.assertEqual(sum(r["a_red_herrings"] for r in rels), 122)
        self.assertEqual(sum(r["a_unseen_errors"] for r in rels), 100)
        self.assertEqual(self.get(f"{MAG}/step_decoy/v1.0.0")["a_red_herrings"], 0)  # noise only

    def test_b_converter_erases_16_to_27_percent_and_opus_39_of_131(self):
        rates = {m: self.get(f"{TAU}/presentation_change/{m}/v0.1.0")["b_rate"] for m in ("haiku", "sonnet", "opus")}
        self.assertEqual((round(min(rates.values()), 2), round(max(rates.values()), 2)), (0.16, 0.27))
        opus = self.get(f"{TAU}/presentation_change/opus/v0.1.0")
        self.assertEqual((opus["b_formatting_erased"], opus["b_formatting"]), (39, 131))
        self.assertEqual(self.get(f"{MAG}/presentation_change/v1.0.0")["b_erased"], 0)  # verbatim converter

    def test_c_task_32_in_two_decomposition_releases_only(self):
        flagged = {rel: r["c_cases"] for rel, r in self.results.items() if r.get("c_cases")}
        self.assertEqual(flagged, {f"{TAU}/step_decomposition/opus/v0.1.0": {"32": ["W7449508"]},
                                   f"{TAU}/step_decomposition/sonnet/v0.1.0": {"32": ["W7449508"]}})

    def test_d_only_magentic_decoy_is_exploratory(self):
        exploratory = [rel for rel, r in self.results.items() if r["d_exploratory"]]
        self.assertEqual(exploratory, [f"{MAG}/step_decoy/v1.0.0"])
        self.assertEqual(self.get(exploratory[0])["accepted"], 10)


class HelperTest(unittest.TestCase):
    def test_id_tokens(self):
        self.assertEqual(m10.id_tokens("order #W7449508, item 1340995114 on 2026-12-07 for $49.99 [link](https://x.y/a?v=L1v)"),
                         {"W7449508", "1340995114", "2026-12-07", "49", "99", "L1v"})
        self.assertEqual(m10.id_tokens("no digits here"), set())

    def test_case_order(self):
        self.assertEqual(sorted(["104", "12", "2", "abc"], key=m10.case_order), ["2", "12", "104", "abc"])

    def test_exit_codes(self):
        with redirect_stdout(StringIO()):
            self.assertEqual(m10.main([str(ROOT / MAG / "presentation_change/v1.0.0")]), 0)
            self.assertEqual(m10.main([str(ROOT / TAU / "step_decomposition/opus/v0.1.0")]), 1)
            self.assertEqual(m10.main([str(ROOT / "data/benchmark_versions/tau_retail/baseline/v1.0.0")]), 2)


if __name__ == "__main__":
    unittest.main()
