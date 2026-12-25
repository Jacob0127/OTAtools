from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import ROOT  # noqa: F401 - ensures src is on sys.path

from otatool.errors import ExitCode, PolicyViolationError
from otatool.runner import ProcessSpec, RunStatus, SubprocessRunner


class SubprocessRunnerTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="otatool-runner-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.work = self.root / "work"
        self.logs = self.root / "logs"
        self.work.mkdir()
        self.logs.mkdir()
        self.runner = SubprocessRunner(poll_interval=0.02, terminate_grace=0.2)
        self.counter = 0

    def spec(self, argv, **kwargs) -> ProcessSpec:
        self.counter += 1
        params = {
            "argv": argv if isinstance(argv, (str, bytes)) else tuple(argv),
            "cwd": str(self.work),
            "allowed_cwd_roots": (str(self.root),),
            "stdout_log": str(self.logs / f"stdout-{self.counter}.log"),
            "stderr_log": str(self.logs / f"stderr-{self.counter}.log"),
        }
        params.update(kwargs)
        return ProcessSpec(**params)

    def test_success_streams_stdout_and_stderr_to_logs(self) -> None:
        code = "import sys; print('hello-out', flush=True); print('hello-err', file=sys.stderr, flush=True)"
        result = self.runner.run(self.spec([sys.executable, "-c", code]))
        self.assertEqual(result.status, RunStatus.SUCCEEDED)
        self.assertEqual(result.returncode, 0)
        self.assertGreaterEqual(result.duration_ms, 0)
        self.assertIn("hello-out", Path(result.stdout_log).read_text(encoding="utf-8"))
        self.assertIn("hello-err", Path(result.stderr_log).read_text(encoding="utf-8"))

    def test_nonzero_exit_is_failed_with_returncode(self) -> None:
        result = self.runner.run(
            self.spec([sys.executable, "-c", "import sys; print('bad', file=sys.stderr); sys.exit(7)"])
        )
        self.assertEqual(result.status, RunStatus.FAILED)
        self.assertEqual(result.returncode, 7)
        self.assertIn("bad", Path(result.stderr_log).read_text(encoding="utf-8"))

    def test_timeout_terminates_process(self) -> None:
        started = time.monotonic()
        result = self.runner.run(
            self.spec(
                [sys.executable, "-c", "import time; print('started', flush=True); time.sleep(30)"],
                timeout_seconds=0.25,
            )
        )
        elapsed = time.monotonic() - started
        self.assertEqual(result.status, RunStatus.TIMED_OUT)
        self.assertLess(elapsed, 10.0)
        self.assertNotEqual(result.returncode, 0)

    def test_cancel_event_interrupts_running_process(self) -> None:
        cancel_event = threading.Event()
        seen = threading.Event()

        def on_output(stream: str, line: str) -> None:
            if stream == "stdout" and "READY" in line:
                seen.set()
                cancel_event.set()

        result = self.runner.run(
            self.spec(
                [
                    sys.executable,
                    "-c",
                    "import time; print('READY', flush=True); time.sleep(30)",
                ],
                cancel_event=cancel_event,
                on_output=on_output,
            )
        )
        self.assertTrue(seen.is_set())
        self.assertEqual(result.status, RunStatus.CANCELLED)
        self.assertNotEqual(result.returncode, 0)

    def test_output_is_streamed_before_process_exit(self) -> None:
        first_seen = threading.Event()
        seen_lines: list[str] = []

        def on_output(stream: str, line: str) -> None:
            if stream == "stdout":
                seen_lines.append(line.strip())
                if "FIRST" in line:
                    first_seen.set()

        spec = self.spec(
            [
                sys.executable,
                "-c",
                "import time; print('FIRST', flush=True); time.sleep(0.8); print('SECOND', flush=True)",
            ],
            on_output=on_output,
        )
        holder: list[object] = []
        thread = threading.Thread(target=lambda: holder.append(self.runner.run(spec)))
        thread.start()
        self.assertTrue(first_seen.wait(timeout=5.0), "first streamed line was not observed")
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            if Path(spec.stdout_log).exists() and "FIRST" in Path(spec.stdout_log).read_text(encoding="utf-8"):
                break
            time.sleep(0.02)
        self.assertIn("FIRST", Path(spec.stdout_log).read_text(encoding="utf-8"))
        thread.join(timeout=8.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(holder[0].status, RunStatus.SUCCEEDED)
        self.assertEqual(seen_lines, ["FIRST", "SECOND"])

    def test_environment_whitelist_excludes_parent_secret_and_prompts_are_literal(self) -> None:
        code = (
            "import os, sys; "
            "print(os.environ.get('OTATOOL_TEST_SECRET', 'missing')); "
            "print(os.environ.get('OTATOOL_JOB_ID')); "
            "print(sys.argv[1])"
        )
        metacharacters = "alpha & $(echo HACKED); |"
        with mock.patch.dict(
            os.environ,
            {"OTATOOL_TEST_SECRET": "SHOULD_NOT_LEAK", "OTATOOL_JOB_ID": "parent-value"},
            clear=False,
        ):
            result = self.runner.run(
                self.spec(
                    [sys.executable, "-c", code, metacharacters],
                    env={"OTATOOL_JOB_ID": "job-value"},
                )
            )
        output = Path(result.stdout_log).read_text(encoding="utf-8").splitlines()
        self.assertEqual(output, ["missing", "job-value", metacharacters])
        self.assertNotIn("SHOULD_NOT_LEAK", "\n".join(output))

    def test_unlisted_environment_variable_is_rejected_before_spawn(self) -> None:
        with self.assertRaises(PolicyViolationError) as context:
            self.runner.run(
                self.spec(
                    [sys.executable, "-c", "print('must not run')"],
                    env={"UNLISTED_SECRET": "value"},
                )
            )
        self.assertEqual(context.exception.exit_code, ExitCode.POLICY_VIOLATION)

    def test_shell_string_and_cwd_escape_are_rejected(self) -> None:
        with self.assertRaises(PolicyViolationError):
            self.runner.run(self.spec(sys.executable + " -c pass"))

        outside_root = self.root.parent / (self.root.name + "-outside")
        outside_root.mkdir()
        self.addCleanup(lambda: outside_root.rmdir())
        with self.assertRaises(PolicyViolationError):
            self.runner.run(
                self.spec(
                    [sys.executable, "-c", "pass"],
                    cwd=str(outside_root),
                )
            )

    def test_pre_cancelled_spec_does_not_start(self) -> None:
        event = threading.Event()
        event.set()
        marker = self.work / "must-not-exist.txt"
        code = f"from pathlib import Path; Path({str(marker)!r}).write_text('ran')"
        result = self.runner.run(
            self.spec([sys.executable, "-c", code], cancel_event=event)
        )
        self.assertEqual(result.status, RunStatus.CANCELLED)
        self.assertIsNone(result.returncode)
        self.assertFalse(marker.exists())


if __name__ == "__main__":
    unittest.main()
