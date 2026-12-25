from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
import time
import unittest
import zipfile
from dataclasses import replace
from pathlib import Path

from tests.helpers import make_fake_workspace
from tests.m2_helpers import build_fake_engine, make_request

from otatool.artifacts import FakeArtifactValidator
from otatool.engine import build_runtime_argv
from otatool.errors import (
    ConfirmationRequiredError,
    ExitCode,
    PolicyViolationError,
    ProfileNotVerifiedError,
)
from otatool.gates import ExecutionConfirmation
from otatool.keys import FakeKeyInjector
from otatool.models import DOWNGRADE_WIPE_CONFIRMATION_TOKEN, Operation
from otatool.planner import plan_package


class FlakyInjector(FakeKeyInjector):
    def inject(self, plan, overlay_root):
        overlay = Path(overlay_root)
        overlay.mkdir(mode=0o700)
        (overlay / "releasekey.pk8").write_bytes(b"PARTIAL-FAKE-KEY-AFTER-FLAKY-WRITE")
        raise RuntimeError("simulated flaky key injection")


class CleanupRaisesInjector(FakeKeyInjector):
    def cleanup(self, overlay_root):
        raise RuntimeError("simulated key cleanup failure")


class RaisingRunner:
    def run(self, spec):
        raise RuntimeError("simulated interrupted runner")


class KeyboardInterruptRunner:
    def run(self, spec):
        raise KeyboardInterrupt("simulated operator interrupt")


class JobEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="otatool-engine-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.counter = 0

    def env(self, **kwargs):
        self.counter += 1
        return build_fake_engine(self.root / f"case-{self.counter}", **kwargs)

    def execute(self, env, operation, *, target_content=None, **kwargs):
        request = make_request(env["workspace"], operation, target_content=target_content)
        return env["engine"].execute(request, env["snapshot"], **kwargs)

    def assert_transients_removed(self, env, job_id: str) -> None:
        job_dir = env["job_store"].job_directory(job_id)
        for name in ("toolchain", "private", "work", "staging", "cancel.requested"):
            self.assertFalse(os.path.lexists(str(job_dir / name)), f"transient remains: {name}")

    def assert_cache_has_no_keys(self, env) -> None:
        cache = env["cache_root"]
        for path in cache.rglob("*"):
            self.assertNotIn("releasekey", path.name.lower())
            if path.is_file():
                data = path.read_bytes()
                self.assertNotIn(b"FAKE-PRIVATE-KEY-MATERIAL", data)
                self.assertNotIn(b"FAKE-CERTIFICATE-MATERIAL", data)
                self.assertNotIn(b"PARTIAL-FAKE-KEY", data)

    def test_successful_end_to_end_fake_tool_manifest_and_cleanup(self) -> None:
        env = self.env()
        manifest = self.execute(env, Operation.UPGRADE_DELTA, timeout_seconds=15)
        self.assertEqual(manifest.state.value, "SUCCEEDED")
        self.assertEqual(manifest.exit_code, 0)
        self.assertEqual(manifest.process_returncode, 0)
        self.assertEqual(manifest.cleanup.status.value, "complete")
        self.assertEqual(
            [event["state"] for event in manifest.history],
            ["CREATED", "PREFLIGHT", "PREPARING", "RUNNING", "VERIFYING", "SUCCEEDED"],
        )
        self.assertIsNotNone(manifest.started_at)
        self.assertIsNotNone(manifest.ended_at)
        self.assertIsNotNone(manifest.duration_ms)
        self.assertFalse(manifest.confirmation["required"])
        self.assertEqual(manifest.toolchain_fingerprint, env["snapshot"].fingerprint)
        self.assertEqual(
            manifest.signing_certificate_fingerprint,
            env["injector"].certificate_fingerprint,
        )
        self.assertEqual(
            set(manifest.input_hashes),
            {"base_package", "target_package"},
        )
        self.assertEqual(
            manifest.input_hashes["target_package"],
            hashlib.sha256(env["workspace"]["target_package"].read_bytes()).hexdigest(),
        )

        final = Path(manifest.output_path)
        self.assertTrue(final.is_file())
        self.assertEqual(
            manifest.output_hashes[str(final.resolve())],
            hashlib.sha256(final.read_bytes()).hexdigest(),
        )
        validation = FakeArtifactValidator().validate(final, Operation.UPGRADE_DELTA)
        self.assertTrue(validation.valid)
        self.assertFalse(validation.signature_verified)
        self.assertFalse(validation.real_ota_validated)

        job_dir = env["job_store"].job_directory(manifest.job_id)
        stdout = (job_dir / "logs" / "stdout.log").read_text(encoding="utf-8")
        self.assertIn("KEY_OVERLAY_PRESENT", stdout)
        self.assertIn("WROTE_FAKE_ARTIFACT", stdout)
        self.assert_transients_removed(env, manifest.job_id)
        self.assertEqual(list(job_dir.glob(".tmp-*")), [])
        state = json.loads((job_dir / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["state"], "SUCCEEDED")
        saved = env["job_store"].load(manifest.job_id)
        self.assertEqual(saved.state.value, "SUCCEEDED")

        spec = env["runner"].last_spec
        self.assertIsNotNone(spec)
        self.assertEqual(spec.cwd, str(job_dir / "work"))
        self.assertIn(str(job_dir / "toolchain"), spec.argv[0])
        self.assertEqual(spec.argv[3], "-k")
        self.assertEqual(Path(spec.argv[4]).parent, job_dir / "private" / "overlay")
        self.assertEqual(Path(spec.argv[-1]).parent, job_dir / "staging")
        self.assertEqual(spec.env["OTATOOL_JOB_ID"], manifest.job_id)

        manifest_text = (job_dir / "manifest.json").read_text(encoding="utf-8")
        stderr_text = (job_dir / "logs" / "stderr.log").read_text(encoding="utf-8")
        self.assertNotIn("FAKE-PRIVATE-KEY-MATERIAL", manifest_text)
        self.assertNotIn("FAKE-CERTIFICATE-MATERIAL", manifest_text)
        self.assertNotIn("FAKE-PRIVATE-KEY-MATERIAL", stdout)
        self.assertNotIn("FAKE-PRIVATE-KEY-MATERIAL", stderr_text)
        self.assertNotIn("FAKE-CERTIFICATE-MATERIAL", stdout)
        self.assertNotIn("FAKE-CERTIFICATE-MATERIAL", stderr_text)
        self.assertNotIn(b"FAKE-PRIVATE-KEY-MATERIAL", final.read_bytes())
        self.assert_cache_has_no_keys(env)

    def test_wipe_requires_confirmation_and_records_it_without_raw_token(self) -> None:
        env = self.env()
        with self.assertRaises(ConfirmationRequiredError) as context:
            self.execute(env, Operation.DOWNGRADE_WIPE)
        self.assertEqual(context.exception.exit_code, ExitCode.CONFIRMATION_REQUIRED)
        self.assertFalse(env["jobs_root"].exists() and any(env["jobs_root"].iterdir()))

        with self.assertRaises(ConfirmationRequiredError):
            self.execute(env, Operation.DOWNGRADE_WIPE, confirmation=ExecutionConfirmation("wrong"))
        self.assertFalse(env["jobs_root"].exists() and any(env["jobs_root"].iterdir()))

        confirmation = ExecutionConfirmation(
            token=DOWNGRADE_WIPE_CONFIRMATION_TOKEN,
            method="test-explicit-argument",
            confirmed_at="2026-12-25T09:00:00.000Z",
        )
        manifest = self.execute(
            env,
            Operation.DOWNGRADE_WIPE,
            confirmation=confirmation,
            timeout_seconds=15,
        )
        self.assertEqual(manifest.state.value, "SUCCEEDED")
        self.assertTrue(manifest.confirmation["required"])
        self.assertTrue(manifest.confirmation["provided"])
        self.assertEqual(manifest.confirmation["method"], "test-explicit-argument")
        self.assertEqual(manifest.confirmation["confirmed_at"], "2026-12-25T09:00:00.000Z")
        self.assertNotIn(DOWNGRADE_WIPE_CONFIRMATION_TOKEN, manifest.confirmation)
        self.assertIn("-d", env["runner"].last_spec.argv)
        with zipfile.ZipFile(manifest.output_path) as archive:
            marker = json.loads(archive.read("otatool-fake-artifact.json"))
        self.assertEqual(marker["operation"], "downgrade_wipe")

    def test_downgrade_keep_runs_with_o_boolean_and_no_confirmation(self) -> None:
        env = self.env()
        manifest = self.execute(env, Operation.DOWNGRADE_KEEP, timeout_seconds=15)
        self.assertEqual(manifest.state.value, "SUCCEEDED")
        self.assertFalse(manifest.confirmation["required"])
        self.assertIn("-o", env["runner"].last_spec.argv)
        self.assertNotIn("-d", env["runner"].last_spec.argv)
        self.assert_transients_removed(env, manifest.job_id)

    def test_unverified_profile_is_rejected_before_any_job_directory(self) -> None:
        env = self.env(verified=False)
        with self.assertRaises(ProfileNotVerifiedError) as context:
            self.execute(env, Operation.UPGRADE_DELTA)
        self.assertEqual(context.exception.exit_code, ExitCode.PROFILE_NOT_VERIFIED)
        self.assertFalse(env["jobs_root"].exists())
        self.assertFalse((env["workspace"]["out_dir"] / "upgrade_delta.zip").exists())

    def test_preflight_failure_is_recorded_as_failed_job(self) -> None:
        env = self.env()
        env["workspace"]["target_package"].unlink()
        manifest = self.execute(env, Operation.UPGRADE_DELTA)
        self.assertEqual(manifest.state.value, "FAILED")
        self.assertEqual(manifest.exit_code, 5)
        self.assertEqual(manifest.failure_code, "PREFLIGHT_FAILED")
        self.assertEqual(manifest.cleanup.status.value, "complete")
        self.assertIsNone(manifest.process_returncode)
        self.assertFalse((env["workspace"]["out_dir"] / "upgrade_delta.zip").exists())

    def test_nonzero_tool_exit_marks_failed_and_cleans_keys(self) -> None:
        env = self.env()
        manifest = self.execute(
            env,
            Operation.UPGRADE_DELTA,
            target_content=b"FAIL_NONZERO\n",
            timeout_seconds=15,
        )
        self.assertEqual(manifest.state.value, "FAILED")
        self.assertEqual(manifest.exit_code, 8)
        self.assertEqual(manifest.process_returncode, 3)
        self.assertEqual(manifest.failure_code, "JOB_EXECUTION_FAILED")
        self.assertEqual(manifest.cleanup.status.value, "complete")
        self.assert_transients_removed(env, manifest.job_id)
        self.assertFalse((env["workspace"]["out_dir"] / "upgrade_delta.zip").exists())
        stderr = (
            env["job_store"].job_directory(manifest.job_id) / "logs" / "stderr.log"
        ).read_text(encoding="utf-8")
        self.assertIn("SYNTHETIC_NONZERO_FAILURE", stderr)
        self.assert_cache_has_no_keys(env)

    def test_timeout_marks_failed_and_cleans_keys(self) -> None:
        env = self.env()
        started = time.monotonic()
        manifest = self.execute(
            env,
            Operation.UPGRADE_DELTA,
            target_content=b"SLEEP_LONG\n",
            timeout_seconds=0.4,
        )
        self.assertLess(time.monotonic() - started, 15.0)
        self.assertEqual(manifest.state.value, "FAILED")
        self.assertEqual(manifest.exit_code, 9)
        self.assertEqual(manifest.failure_code, "JOB_TIMED_OUT")
        self.assertEqual(manifest.cleanup.status.value, "complete")
        self.assert_transients_removed(env, manifest.job_id)
        stdout = (
            env["job_store"].job_directory(manifest.job_id) / "logs" / "stdout.log"
        ).read_text(encoding="utf-8")
        self.assertIn("SLEEPING", stdout)
        self.assert_cache_has_no_keys(env)

    def test_cancel_file_interrupts_running_job_and_cleans_overlay(self) -> None:
        env = self.env()
        holder: list[object] = []
        job_id = "cancel-running-job"
        thread = threading.Thread(
            target=lambda: holder.append(
                self.execute(
                    env,
                    Operation.UPGRADE_DELTA,
                    target_content=b"WAIT_CANCEL\n",
                    timeout_seconds=20,
                    job_id=job_id,
                )
            )
        )
        thread.start()
        log_path = env["jobs_root"] / job_id / "logs" / "stdout.log"
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            if log_path.exists() and "READY_TO_CANCEL" in log_path.read_text(encoding="utf-8", errors="replace"):
                break
            time.sleep(0.05)
        else:
            self.fail("fake tool never reached READY_TO_CANCEL")
        env["job_store"].request_cancel(job_id)
        thread.join(timeout=12.0)
        self.assertFalse(thread.is_alive())
        manifest = holder[0]
        self.assertEqual(manifest.state.value, "CANCELLED")
        self.assertEqual(manifest.exit_code, 10)
        self.assertEqual(manifest.failure_code, "JOB_CANCELLED")
        self.assertEqual(manifest.cleanup.status.value, "complete")
        self.assert_transients_removed(env, job_id)
        self.assert_cache_has_no_keys(env)

    def test_flaky_key_injection_still_runs_finally_cleanup(self) -> None:
        env = self.env(key_injector=FlakyInjector())
        manifest = self.execute(env, Operation.UPGRADE_DELTA)
        self.assertEqual(manifest.state.value, "FAILED")
        self.assertEqual(manifest.exit_code, 8)
        self.assertEqual(manifest.failure_code, "PREPARATION_FAILED")
        self.assertEqual(manifest.cleanup.status.value, "complete")
        self.assert_transients_removed(env, manifest.job_id)
        self.assertFalse((env["workspace"]["out_dir"] / "upgrade_delta.zip").exists())
        self.assert_cache_has_no_keys(env)

    def test_runner_exception_still_cleans_private_overlay(self) -> None:
        env = self.env(runner=RaisingRunner())
        manifest = self.execute(env, Operation.UPGRADE_DELTA)
        self.assertEqual(manifest.state.value, "FAILED")
        self.assertEqual(manifest.exit_code, 8)
        self.assertEqual(manifest.failure_code, "JOB_EXECUTION_FAILED")
        self.assertEqual(manifest.cleanup.status.value, "complete")
        self.assert_transients_removed(env, manifest.job_id)
        self.assert_cache_has_no_keys(env)

    def test_keyboard_interrupt_still_cleans_and_records_failed_before_reraising(self) -> None:
        env = self.env(runner=KeyboardInterruptRunner())
        with self.assertRaises(KeyboardInterrupt):
            self.execute(env, Operation.UPGRADE_DELTA, job_id="interrupted-job")
        manifest = env["job_store"].load("interrupted-job")
        self.assertEqual(manifest.state.value, "FAILED")
        self.assertEqual(manifest.exit_code, 8)
        self.assertEqual(manifest.failure_code, "JOB_EXECUTION_FAILED")
        self.assertIn("KeyboardInterrupt", manifest.failure_message)
        self.assertEqual(manifest.cleanup.status.value, "complete")
        self.assert_transients_removed(env, "interrupted-job")
        self.assert_cache_has_no_keys(env)

    def test_cleanup_failure_marks_job_failed_with_exit_14(self) -> None:
        env = self.env(key_injector=CleanupRaisesInjector())
        manifest = self.execute(env, Operation.UPGRADE_DELTA, timeout_seconds=15)
        self.assertEqual(manifest.state.value, "FAILED")
        self.assertEqual(manifest.exit_code, 14)
        self.assertEqual(manifest.failure_code, "CLEANUP_FAILED")
        self.assertEqual(manifest.cleanup.status.value, "failed")
        self.assertIn("simulated key cleanup failure", manifest.cleanup.error)
        self.assert_transients_removed(env, manifest.job_id)
        self.assert_cache_has_no_keys(env)

    def test_bad_artifact_is_not_published_and_existing_output_is_untouched(self) -> None:
        env = self.env()
        final = env["workspace"]["out_dir"] / "upgrade_delta.zip"
        final.write_bytes(b"EXISTING-FINAL-MUST-SURVIVE")
        manifest = self.execute(
            env,
            Operation.UPGRADE_DELTA,
            target_content=b"BAD_ZIP\n",
            timeout_seconds=15,
        )
        self.assertEqual(manifest.state.value, "FAILED")
        self.assertEqual(manifest.exit_code, 11)
        self.assertEqual(manifest.failure_code, "ARTIFACT_VALIDATION_FAILED")
        self.assertEqual(manifest.cleanup.status.value, "complete")
        self.assertEqual(final.read_bytes(), b"EXISTING-FINAL-MUST-SURVIVE")
        self.assertEqual(manifest.output_hashes, {})
        self.assert_transients_removed(env, manifest.job_id)

    def test_atomic_publish_refuses_to_overwrite_existing_output(self) -> None:
        env = self.env()
        final = env["workspace"]["out_dir"] / "upgrade_delta.zip"
        final.write_bytes(b"EXISTING-FINAL-MUST-SURVIVE")
        manifest = self.execute(env, Operation.UPGRADE_DELTA, timeout_seconds=15)
        self.assertEqual(manifest.state.value, "FAILED")
        self.assertEqual(manifest.exit_code, 11)
        self.assertEqual(manifest.failure_code, "ARTIFACT_PUBLISH_FAILED")
        self.assertEqual(final.read_bytes(), b"EXISTING-FINAL-MUST-SURVIVE")
        self.assertEqual(manifest.cleanup.status.value, "complete")
        self.assert_transients_removed(env, manifest.job_id)

    def test_pre_cancel_event_records_cancelled_without_spawning_tool(self) -> None:
        env = self.env()
        event = threading.Event()
        event.set()
        manifest = self.execute(env, Operation.UPGRADE_DELTA, cancel_event=event)
        self.assertEqual(manifest.state.value, "CANCELLED")
        self.assertEqual(manifest.exit_code, 10)
        self.assertEqual(manifest.cleanup.status.value, "complete")
        self.assertEqual(
            [event["state"] for event in manifest.history],
            ["CREATED", "PREFLIGHT", "CANCELLED"],
        )
        self.assertIsNone(env["runner"].last_spec)
        self.assert_transients_removed(env, manifest.job_id)

    def test_runtime_builder_refuses_any_extra_or_mismatched_flag(self) -> None:
        workspace = make_fake_workspace(self.root / "shape", verified=True)
        plan, _ = plan_package(make_request(workspace, Operation.DOWNGRADE_WIPE))
        with self.assertRaises(PolicyViolationError) as context:
            build_runtime_argv(
                replace(plan, argv=(*plan.argv, "--extra")),
                materialized_executable="tool",
                overlay_key_prefix="prefix",
                staged_output="stage.zip",
            )
        self.assertEqual(context.exception.exit_code, ExitCode.POLICY_VIOLATION)
        bad_argv = list(plan.argv)
        bad_argv[5] = "-o"
        with self.assertRaises(PolicyViolationError):
            build_runtime_argv(
                replace(plan, argv=tuple(bad_argv)),
                materialized_executable="tool",
                overlay_key_prefix="prefix",
                staged_output="stage.zip",
            )


if __name__ == "__main__":
    unittest.main()
