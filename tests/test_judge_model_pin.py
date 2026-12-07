"""Monitor M1 (MONITORING.md): the AgentRx judge runs only on the pinned model, and
every Copilot call records the --model it passed."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from agentrx.llm_clients import copilot_cli as cli

PINNED = cli.PINNED_JUDGE_MODEL


def env(model, log=None):
    """The environment with only the judge model (and optionally the call log) changed."""
    values = {k: v for k, v in os.environ.items()
              if k not in ("AGENT_VERIFY_COPILOT_MODEL", "COPILOT_MODEL", cli.CALL_LOG_ENV)}
    if model is not None:
        values["AGENT_VERIFY_COPILOT_MODEL"] = model
    if log is not None:
        values[cli.CALL_LOG_ENV] = str(log)
    return patch.dict(os.environ, values, clear=True)


def answered(stdout="ok", code=0, stderr=""):
    return SimpleNamespace(returncode=code, stdout=stdout, stderr=stderr)


class PinTest(unittest.TestCase):
    def setUp(self):
        # Skip the binary lookup: these tests never start the real CLI.
        patcher = patch.multiple(cli, _CLI_VERIFIED=True, _COPILOT_BIN="copilot")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_pinned_model_is_gpt_6_1_sol(self):
        self.assertEqual(PINNED, "gpt-6.1-sol")

    def test_unset_model_is_refused_with_no_fallback(self):
        # COPILOT_MODEL was the old fallback; it no longer counts.
        for extra in ({}, {"COPILOT_MODEL": PINNED}):
            with self.subTest(extra=extra), env(None), patch.dict(os.environ, extra), \
                    patch.object(cli.subprocess, "run") as run:
                with self.assertRaisesRegex(cli.JudgeModelError, "not set"):
                    cli._call_cli("prompt")
                with self.assertRaisesRegex(cli.JudgeModelError, "not set"):
                    cli.CopilotCLIClient()
                run.assert_not_called()

    def test_other_model_is_refused_before_any_call(self):
        # A stale .env default, an account-chosen model, a near miss, a blank value.
        for model in ("gpt-other-model", "fusion", "gpt-6.1-sol-preview", " "):
            with self.subTest(model=model), env(model), patch.object(cli.subprocess, "run") as run:
                with self.assertRaises(cli.JudgeModelError):
                    cli._call_cli("prompt")
                run.assert_not_called()

    def test_model_is_read_on_every_call(self):
        with env(PINNED), patch.object(cli.subprocess, "run", return_value=answered()):
            self.assertEqual(cli._call_cli("prompt"), "ok")
            with patch.dict(os.environ, {"AGENT_VERIFY_COPILOT_MODEL": "gpt-other-model"}):
                with self.assertRaises(cli.JudgeModelError):
                    cli._call_cli("prompt")

    def test_pinned_model_is_passed_and_logged_per_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "run" / "judge_calls.jsonl"
            with env(PINNED, log), patch.object(cli.subprocess, "run", side_effect=[
                    answered("verdict"), answered("", code=2, stderr="rate limited"),
                    cli.subprocess.TimeoutExpired("copilot", 5)]) as run:
                self.assertEqual(cli._call_cli("first prompt"), "verdict")
                self.assertEqual(cli._call_cli("second"), "")
                self.assertEqual(cli._call_cli("third", timeout=5), "")
            cmd = run.call_args_list[0].args[0]
            self.assertEqual(cmd[cmd.index("--model") + 1], PINNED)
            records = [json.loads(line) for line in log.read_text().splitlines()]
        self.assertEqual([r["model"] for r in records], [PINNED] * 3)
        self.assertEqual([r["ok"] for r in records], [True, False, False])
        self.assertEqual(records[0]["prompt_chars"], len("first prompt"))
        self.assertEqual(records[0]["output_chars"], len("verdict"))
        self.assertEqual(records[1]["error"], "exit 2: rate limited")
        self.assertEqual(records[2]["error"], "timeout after 5s")
        for r in records:
            self.assertIsInstance(r["latency_s"], float)

    def test_no_log_path_means_no_log(self):
        with tempfile.TemporaryDirectory() as tmp, env(PINNED), \
                patch.object(cli.subprocess, "run", return_value=answered()):
            cli._call_cli("prompt")
            self.assertEqual(list(Path(tmp).iterdir()), [])


class RunStartTest(unittest.TestCase):
    def test_run_py_refuses_to_start_with_an_unpinned_judge(self):
        import run
        for model in (None, "gpt-other-model"):
            with self.subTest(model=model), env(model), patch("builtins.print"), \
                    self.assertRaises(SystemExit) as exit_:
                run.validate_endpoint_config("copilot")
            self.assertEqual(exit_.exception.code, 1)
        with env(PINNED), patch("builtins.print"):
            run.validate_endpoint_config("copilot")  # no exit


if __name__ == "__main__":
    unittest.main()
