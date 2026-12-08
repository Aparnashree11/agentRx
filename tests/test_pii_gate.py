"""Monitor M11 (MONITORING.md): traces with emails or phone-like strings are never sent
to a generator or the judge; tau-bench (simulated users) is exempt."""
import importlib.util
import tempfile
import unittest
from argparse import Namespace
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from agentrx import pii_gate as gate

ROOT = Path(__file__).resolve().parents[1]
MAGENTIC = ROOT / "data/benchmark_versions/magentic_one"
RAW = MAGENTIC / "baseline/v1.0.0"
REDACTED = MAGENTIC / "baseline/v1.0.1"
FAKE_EMAIL = "jane.doe" + "@" + "example.org"  # assembled so the test file itself has no literal email
FAKE_PHONE = "617-555-" + "0199"


def write(folder, name, text):
    path = Path(folder) / name
    path.write_text(text, encoding="utf-8")
    return path


class PatternTest(unittest.TestCase):
    def test_patterns_match_the_redaction_script(self):
        spec = importlib.util.spec_from_file_location("redact", ROOT / "scripts/redact_magentic.py")
        redact = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(redact)
        self.assertEqual([p.pattern for p in (gate.EMAIL, gate.PHONE, gate.PHONE_INTL, gate.PHONE_CONTEXT)],
                         [p.pattern for p in (redact.EMAIL, redact.PHONE, redact.PHONE_INTL, redact.V_CTX_BARE)])

    def test_scan_finds_each_kind_and_ignores_redaction_tokens(self):
        self.assertEqual(gate.scan_text(f"mail {FAKE_EMAIL}"), {"email": 1})
        self.assertEqual(gate.scan_text(f"call {FAKE_PHONE}")["phone"], 1)
        self.assertEqual(gate.scan_text('"telephone": "6175550199"'), {"phone_in_field": 1})
        self.assertEqual(gate.scan_text("[REDACTED_EMAIL_01] [REDACTED_PHONE_002] order #W1234567 2026-12-07"), {})


class CheckSendTest(unittest.TestCase):
    def test_tau_is_exempt_and_other_domains_are_gated(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write(tmp, "t.json", f'{{"content": "{FAKE_EMAIL}"}}')
            self.assertEqual(gate.check_send([path], "tau"), {})
            for domain in ("magentic", "flash", "some_new_domain"):
                with self.subTest(domain), self.assertRaises(gate.PIIError):
                    gate.check_send([path], domain)

    def test_refusal_names_files_and_kinds_but_never_the_value(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "a.json", f'"{FAKE_EMAIL}" "{FAKE_PHONE}"')
            write(tmp, "clean.json", '"nothing here"')
            with self.assertRaises(gate.PIIError) as err:
                gate.check_send([tmp], "magentic")
        message = str(err.exception)
        self.assertIn("a.json", message)
        self.assertIn("email x1", message)
        self.assertNotIn("clean.json", message)
        self.assertNotIn(FAKE_EMAIL, message)
        self.assertNotIn("0199", message)

    def test_missing_path_is_an_error(self):
        with self.assertRaises(FileNotFoundError):
            gate.check_send(["/no/such/path"], "magentic")


class RealDataTest(unittest.TestCase):
    """The committed Magentic-One data: the raw baseline is refused, everything sent is clean."""

    def test_raw_baseline_is_refused(self):
        with self.assertRaises(gate.PIIError):
            gate.check_send([RAW / "trajectories"], "magentic")

    def test_redacted_baseline_and_every_release_pass(self):
        sent = [REDACTED / "trajectories"] + sorted(
            p for p in MAGENTIC.glob("*/v*/trajectories") if p.parent.parent.name != "baseline")
        self.assertGreaterEqual(len(sent), 4)
        for path in sent:
            with self.subTest(str(path.relative_to(MAGENTIC))):
                self.assertEqual(gate.check_send([path], "magentic"), {})

    def test_cli_exit_codes(self):
        with redirect_stdout(StringIO()):
            self.assertEqual(gate.main(["--domain", "magentic", str(REDACTED / "trajectories")]), 0)
            self.assertEqual(gate.main(["--domain", "magentic", str(RAW / "trajectories")]), 1)
            self.assertEqual(gate.main(["--domain", "tau", str(RAW / "trajectories")]), 0)


class WiringTest(unittest.TestCase):
    """The gate runs before anything is sent: in run.py and in each generator."""

    def test_run_py_refuses_raw_traces(self):
        import run
        with redirect_stdout(StringIO()), self.assertRaises(SystemExit) as exit_:
            run.run_pipeline(str(RAW / "trajectories"), Namespace(domain="magentic"))
        self.assertEqual(exit_.exception.code, 1)

    def test_each_generator_refuses_raw_traces(self):
        from agentrx.rewordings import presentation_change, step_decomposition, step_decoy
        args = Namespace(trajectories=RAW / "trajectories", ground_truth=RAW / "magentic_one_ground_truth.json",
                         domain="magentic")
        for name, command in [("presentation_change", presentation_change.generate),
                              ("step_decoy", step_decoy.propose),
                              ("step_decomposition", step_decomposition.propose)]:
            with self.subTest(name), patch_model_calls(), self.assertRaises(gate.PIIError):
                command(args)


def patch_model_calls():
    """Fail loudly if a generator ever reaches a model call in these tests."""
    from unittest.mock import patch
    return patch("subprocess.run", side_effect=AssertionError("a model call was attempted"))


if __name__ == "__main__":
    unittest.main()
