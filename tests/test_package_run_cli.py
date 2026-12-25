from __future__ import annotations

import hashlib
import io
import json
import os
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
import contextlib

from tests.helpers import ROOT
import tests.test_integration_a17_m3_adapters as a17_fixture

from otatool.cli import main
from otatool.models import DOWNGRADE_WIPE_CONFIRMATION_TOKEN, Operation

PLACEHOLDER_PROFILE = ROOT / "examples" / "profile.placeholder.json"
A16_PROFILE = ROOT / "examples" / "profile.a16-kubi-t817-real.json"


class ForbiddenStdin:
    def __init__(self) -> None:
        self.read_calls = 0

    def readline(self, *args, **kwargs):
        self.read_calls += 1
        raise AssertionError("stdin must not be read for non-wipe operations")

    def isatty(self) -> bool:
        return False


class PackageRunCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fixture = a17_fixture.A17M3SyntheticIntegrationTests(
            methodName="test_product_executor_reports_real_adapter_provenance"
        )
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def invoke(
        self,
        argv,
        *,
        profile=None,
        stdin=None,
        factory=None,
        cancel_event=None,
        patch_profile=True,
    ):
        stdout = io.StringIO()
        stderr = io.StringIO()
        active_profile = profile or self.fixture.profile
        if patch_profile:
            context = patch("otatool.cli.load_profile", return_value=active_profile)
        else:
            context = contextlib.nullcontext()
        with context:
            code = main(
                argv,
                stdout=stdout,
                stderr=stderr,
                stdin=stdin or ForbiddenStdin(),
                execution_dependencies=self.fixture.dependencies,
                execution_factory=factory,
                cancel_event=cancel_event,
            )
        text = stdout.getvalue()
        envelope = json.loads(text) if text.strip() else None
        return code, envelope, stderr.getvalue(), text

    def profile_args(self, operation: str, output_dir: str, *, target=None, base=None):
        profile_path = str(self.fixture.root / "synthetic-profile.json")
        args = [
            "package", "run",
            "--profile", profile_path,
            "--operation", operation,
            "--output-dir", output_dir,
            "--jobs-dir", str(self.fixture.jobs_root),
        ]
        if target is not None:
            args.extend(["--input", f"target_package={target}"])
        if base is not None:
            args.extend(["--input", f"base_package={base}"])
        return args

    def test_all_four_operations_run_through_product_cli_with_evidence_and_no_token_leak(self) -> None:
        results_dir = self.fixture.authorized / "cli-results"
        expected_names = {
            Operation.FULL: "full_T1057_V02_20261205.zip",
            Operation.UPGRADE_DELTA: "diff_T1057_V01toV02.zip",
            Operation.DOWNGRADE_WIPE: "downgrade_wipe_T1057_V02toV01.zip",
            Operation.DOWNGRADE_KEEP: "downgrade_keep_T1057_V02toV01.zip",
        }
        for index, operation in enumerate(Operation, start=1):
            with self.subTest(operation=operation.value):
                output_dir = results_dir / operation.value / "out"
                target = (
                    str(self.fixture.target_pac)
                    if operation in (Operation.FULL, Operation.UPGRADE_DELTA)
                    else str(self.fixture.base_pac)
                )
                base = None
                if operation is Operation.UPGRADE_DELTA:
                    base = str(self.fixture.base_pac)
                elif operation in (Operation.DOWNGRADE_WIPE, Operation.DOWNGRADE_KEEP):
                    base = str(self.fixture.target_pac)
                args = self.profile_args(
                    operation.value,
                    str(output_dir),
                    target=target,
                    base=base,
                )
                args.extend(
                    [
                        "--job-id", f"cli-{operation.value}-{index}",
                        "--timeout-seconds", "30",
                    ]
                )
                wipe_stdin = None
                if operation is Operation.DOWNGRADE_WIPE:
                    args.append("--wipe-confirmation-stdin")
                    wipe_stdin = io.StringIO(DOWNGRADE_WIPE_CONFIRMATION_TOKEN + "\n")
                code, envelope, stderr, stdout = self.invoke(
                    args,
                    stdin=wipe_stdin,
                    factory=lambda **kwargs: self.fixture.executor,
                )
                self.assertEqual(code, 0, envelope)
                self.assertTrue(envelope["ok"])
                self.assertEqual(envelope["command"], "package run")
                manifest = envelope["data"]["manifest"]
                summary = envelope["data"]["summary"]
                self.assertEqual(manifest["state"], "SUCCEEDED")
                self.assertEqual(manifest["operation"], operation.value)
                self.assertEqual(manifest["cleanup"]["status"], "complete")
                self.assertEqual(manifest["profile_id"], "a17-m3-local-synthetic")
                self.assertEqual(manifest["confirmation"]["required"], operation is Operation.DOWNGRADE_WIPE)
                self.assertEqual(manifest["confirmation"]["provided"], operation is Operation.DOWNGRADE_WIPE)
                self.assertEqual(summary["state"], "SUCCEEDED")
                self.assertEqual(summary["exit_code"], 0)
                self.assertEqual(summary["job_id"], f"cli-{operation.value}-{index}")
                self.assertEqual(summary["cleanup"]["status"], "complete")
                self.assertIn("RealRunnerAdapter", summary["provenance"]["adapter_classes"])
                self.assertIn("ContractSignatureVerifier", summary["provenance"]["adapter_classes"])
                self.assertIn("OTAtool real run:", stderr)
                self.assertIn("preflight=OK", stderr)
                self.assertIn("result state=SUCCEEDED", stderr)
                self.assertNotIn(DOWNGRADE_WIPE_CONFIRMATION_TOKEN, stdout)
                self.assertNotIn("not-the-token", stdout)
                self.assertNotIn(DOWNGRADE_WIPE_CONFIRMATION_TOKEN, stderr)
                self.assertNotIn(DOWNGRADE_WIPE_CONFIRMATION_TOKEN, json.dumps(manifest))
                if operation is Operation.DOWNGRADE_WIPE:
                    self.assertEqual(
                        manifest["confirmation"]["token_sha256"],
                        hashlib.sha256(DOWNGRADE_WIPE_CONFIRMATION_TOKEN.encode("utf-8")).hexdigest(),
                    )
                    self.assertEqual(manifest["confirmation"]["method"], "controlled-stdin")
                else:
                    self.assertIsNone(manifest["confirmation"]["token_sha256"])

                job_dir = self.fixture.jobs_root / summary["job_id"]
                validation_path = job_dir / "evidence" / "real-ota-validation.json"
                self.assertEqual(Path(summary["validation_evidence"]["path"]), validation_path)
                self.assertTrue(validation_path.is_file())
                validation = json.loads(validation_path.read_text(encoding="utf-8"))
                self.assertTrue(validation["report"]["structure_valid"])
                self.assertTrue(validation["report"]["signature_verified"])
                self.assertEqual(
                    validation["report"]["evidence"]["signature"]["signed_data_sha256_digest"],
                    "ab" * 32,
                )
                self.assertTrue(Path(manifest["output_path"]).is_file())
                self.assertEqual(Path(manifest["output_path"]).name, expected_names[operation])
                self.assertEqual(
                    manifest["output_hashes"][manifest["output_path"]],
                    validation["report"]["sha256"],
                )
                for transient in (
                    "toolchain", "private", "work", "staging", "verifier",
                    "bin", "home", "tmp", "cache", "heartbeat.json", "cancel.requested",
                ):
                    self.assertFalse(os.path.lexists(job_dir / transient), transient)
                self.assertFalse(
                    any(
                        path.is_file()
                        and (
                            path.suffix.lower() in {".pem", ".key", ".jks", ".keystore", ".p12"}
                            or path.name.endswith(".pk8")
                            or "releasekey" in path.name
                        )
                        for path in job_dir.rglob("*")
                    )
                )
                manifest_text = job_dir.joinpath("manifest.json").read_text(encoding="utf-8")
                self.assertNotIn(DOWNGRADE_WIPE_CONFIRMATION_TOKEN, manifest_text)
                self.assertNotIn("SYNTHETIC-A17-PRIVATE", manifest_text)
                for text_file in job_dir.rglob("*"):
                    if text_file.is_file():
                        self.assertNotIn(
                            DOWNGRADE_WIPE_CONFIRMATION_TOKEN,
                            text_file.read_text(encoding="utf-8"),
                            str(text_file),
                        )
        self.assertEqual(len(self.fixture.contract_runner.calls), 4)

    def test_unverified_profile_is_rejected_before_runtime_factory(self) -> None:
        called = []
        args = [
            "package", "run",
            "--profile", str(PLACEHOLDER_PROFILE),
            "--operation", "full",
            "--input", f"target_package={self.fixture.target_pac}",
            "--jobs-dir", str(self.fixture.jobs_root),
        ]
        stdout = io.StringIO()
        stderr = io.StringIO()
        code = main(
            args,
            stdout=stdout,
            stderr=stderr,
            stdin=ForbiddenStdin(),
            execution_factory=lambda **kwargs: called.append(kwargs),
        )
        self.assertEqual(code, 4)
        envelope = json.loads(stdout.getvalue())
        self.assertEqual(envelope["errors"][0]["code"], "PROFILE_NOT_VERIFIED")
        self.assertEqual(called, [])
        self.assertFalse(self.fixture.jobs_root.exists())
        self.assertEqual(stderr.getvalue(), "")

    def test_a16_downgrade_is_operation_blocked_before_runtime_factory(self) -> None:
        called = []
        posix_tools = "/work/work1/xiaowei/OTAtools/A16_otatools_kubi"
        args = [
            "package", "run",
            "--profile", str(A16_PROFILE),
            "--operation", "downgrade_wipe",
            "--input", f"base_package={posix_tools}/T817/T817_B16_V04_20261201.pac",
            "--input", f"target_package={posix_tools}/T817/T817_B16_V03_20261117.pac",
            "--output-dir", "/work/work1/xiaowei/ota_jobs/m3-e2e-new/out",
            "--jobs-dir", "/work/work1/xiaowei/ota_jobs/m3-e2e-new/jobs",
        ]
        stdout = io.StringIO()
        code = main(
            args,
            stdout=stdout,
            stderr=io.StringIO(),
            stdin=ForbiddenStdin(),
            execution_factory=lambda **kwargs: called.append(kwargs),
        )
        self.assertEqual(code, 5)
        envelope = json.loads(stdout.getvalue())
        self.assertEqual(envelope["errors"][0]["code"], "OPERATION_BLOCKED")
        self.assertEqual(called, [])

    def test_missing_output_dir_and_existing_output_dir_fail_closed_before_runtime_factory(self) -> None:
        called = []
        target = str(self.fixture.target_pac)
        missing_args = [
            "package", "run",
            "--profile", str(self.fixture.root / "synthetic-profile.json"),
            "--operation", "full",
            "--input", f"target_package={target}",
            "--jobs-dir", str(self.fixture.jobs_root),
        ]
        code, envelope, _, _ = self.invoke(
            missing_args,
            factory=lambda **kwargs: called.append(kwargs),
        )
        self.assertEqual(code, 5)
        self.assertEqual(envelope["errors"][0]["code"], "OUT_DIR_UNVERIFIED")
        self.assertEqual(called, [])

        self.fixture.fresh_out.mkdir(parents=True)
        existing_args = self.profile_args("full", str(self.fixture.fresh_out), target=target)
        code, envelope, _, _ = self.invoke(
            existing_args,
            factory=lambda **kwargs: called.append(kwargs),
        )
        self.assertEqual(code, 5)
        self.assertEqual(envelope["errors"][0]["code"], "OUT_DIR_UNVERIFIED")
        self.assertEqual(called, [])
        self.assertFalse(self.fixture.jobs_root.exists())

    def test_jobs_dir_key_overlap_is_policy_rejected_before_runtime_factory(self) -> None:
        called = []
        output_dir = self.fixture.authorized / "policy-out" / "out"
        args = self.profile_args(
            "full",
            str(output_dir),
            target=str(self.fixture.target_pac),
        )
        args[args.index("--jobs-dir") + 1] = str(self.fixture.key_dir / "jobs")
        code, envelope, _, _ = self.invoke(
            args,
            factory=lambda **kwargs: called.append(kwargs),
        )
        self.assertEqual(code, 15)
        self.assertEqual(envelope["errors"][0]["code"], "POLICY_VIOLATION")
        self.assertEqual(called, [])
        self.assertFalse(output_dir.exists())

    def test_wipe_wrong_or_missing_token_is_rejected_before_runtime_factory(self) -> None:
        for label, token_input, flag in (
            ("wrong-token", io.StringIO("not-the-token\n"), True),
            ("missing-controlled-stdin", ForbiddenStdin(), False),
        ):
            with self.subTest(label=label):
                called = []
                output_dir = self.fixture.authorized / f"wipe-{label}" / "out"
                args = self.profile_args(
                    "downgrade_wipe",
                    str(output_dir),
                    target=str(self.fixture.base_pac),
                    base=str(self.fixture.target_pac),
                )
                if flag:
                    args.append("--wipe-confirmation-stdin")
                code, envelope, stderr, stdout = self.invoke(
                    args,
                    stdin=token_input,
                    factory=lambda **kwargs: called.append(kwargs),
                )
                self.assertIn(code, (7, 15), envelope)
                expected = "CONFIRMATION_REQUIRED" if flag else "POLICY_VIOLATION"
                self.assertEqual(envelope["errors"][0]["code"], expected)
                self.assertEqual(called, [])
                self.assertNotIn("not-the-token", stdout)
                self.assertNotIn("not-the-token", stderr)
                self.assertFalse(output_dir.exists())
                self.assertFalse(self.fixture.jobs_root.exists())

    def test_keep_does_not_read_stdin_and_rejects_wipe_stdin_flag(self) -> None:
        called = []
        output_dir = self.fixture.authorized / "keep-no-prompt" / "out"
        forbidden = ForbiddenStdin()
        args = self.profile_args(
            "downgrade_keep",
            str(output_dir),
            target=str(self.fixture.base_pac),
            base=str(self.fixture.target_pac),
        )
        args.append("--wipe-confirmation-stdin")
        code, envelope, _, _ = self.invoke(
            args,
            stdin=forbidden,
            factory=lambda **kwargs: called.append(kwargs),
        )
        self.assertEqual(code, 2)
        self.assertEqual(envelope["errors"][0]["code"], "USAGE_ERROR")
        self.assertEqual(forbidden.read_calls, 0)
        self.assertEqual(called, [])

    def test_invalid_timeout_is_usage_error_before_runtime_factory(self) -> None:
        called = []
        args = self.profile_args(
            "full",
            str(self.fixture.authorized / "bad-timeout" / "out"),
            target=str(self.fixture.target_pac),
        )
        args.extend(["--timeout-seconds", "0"])
        code, envelope, _, _ = self.invoke(
            args,
            factory=lambda **kwargs: called.append(kwargs),
        )
        self.assertEqual(code, 2)
        self.assertEqual(envelope["errors"][0]["code"], "USAGE_ERROR")
        self.assertEqual(called, [])

    def test_formal_cli_failure_timeout_pre_cancel_and_cleanup_are_recorded(self) -> None:
        for label, mode, cancel, expected_code, expected_state in (
            ("runner-failure", "raise", False, 8, "FAILED"),
            ("tool-timeout", "timed_out", False, 9, "FAILED"),
            ("pre-cancel", "success", True, 10, "CANCELLED"),
        ):
            with self.subTest(label=label):
                self.fixture.inner.mode = mode
                output_dir = self.fixture.authorized / f"failure-{label}" / "out"
                args = self.profile_args(
                    "full",
                    str(output_dir),
                    target=str(self.fixture.target_pac),
                )
                args.extend(["--job-id", f"cli-{label}", "--timeout-seconds", "30"])
                cancel_event = None
                if cancel:
                    cancel_event = threading.Event()
                    cancel_event.set()
                code, envelope, stderr, stdout = self.invoke(
                    args,
                    factory=lambda **kwargs: self.fixture.executor,
                    cancel_event=cancel_event,
                )
                self.assertEqual(code, expected_code, envelope)
                self.assertFalse(envelope["ok"])
                manifest = envelope["data"]["manifest"]
                self.assertEqual(manifest["state"], expected_state)
                self.assertEqual(manifest["exit_code"], expected_code)
                self.assertEqual(manifest["cleanup"]["status"], "complete")
                summary = envelope["data"]["summary"]
                self.assertEqual(summary["state"], expected_state)
                self.assertEqual(summary["exit_code"], expected_code)
                self.assertFalse(Path(manifest["output_path"]).exists())
                job_dir = self.fixture.jobs_root / f"cli-{label}"
                for transient in (
                    "toolchain", "private", "work", "staging", "verifier",
                    "bin", "home", "tmp", "cache", "heartbeat.json", "cancel.requested",
                ):
                    self.assertFalse(os.path.lexists(job_dir / transient), transient)
                self.assertIn("result state=", stderr)
                self.assertNotIn("SYNTHETIC-A17-PRIVATE", stdout + stderr)

    def test_hidden_tty_confirmation_is_rejected_when_stdin_is_not_tty(self) -> None:
        called = []
        args = self.profile_args(
            "downgrade_wipe",
            str(self.fixture.authorized / "wipe-no-tty" / "out"),
            target=str(self.fixture.base_pac),
            base=str(self.fixture.target_pac),
        )
        code, envelope, _, _ = self.invoke(
            args,
            stdin=ForbiddenStdin(),
            factory=lambda **kwargs: called.append(kwargs),
        )
        self.assertEqual(code, 15)
        self.assertEqual(envelope["errors"][0]["code"], "POLICY_VIOLATION")
        self.assertEqual(called, [])


if __name__ == "__main__":
    unittest.main()
