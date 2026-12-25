from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from tests.helpers import make_fake_workspace, run_cli
from tests.m2_helpers import make_request

from otatool.errors import ExitCode, JobNotFoundError, JobStateError
from otatool.job_models import CleanupStatus, JobState
from otatool.job_store import JobStore
from otatool.models import Operation
from otatool.planner import plan_package
from otatool.toolchain import ToolchainSnapshot


class JobStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="otatool-jobs-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.workspace = make_fake_workspace(self.root / "workspace", verified=True)
        self.store = JobStore(self.root / "jobs")
        self.snapshot = ToolchainSnapshot(
            toolchain_id="fake-toolchain",
            toolchain_version=1,
            executable_path="bin/fake",
            fingerprint="a" * 64,
            artifacts=(),
        )

    def create(self, job_id: str = "job-one"):
        request = make_request(self.workspace, Operation.UPGRADE_DELTA)
        return self.store.create_job(
            request,
            request.profile,
            self.snapshot,
            {
                "required": False,
                "provided": False,
                "method": None,
                "confirmed_at": None,
                "token_sha256": None,
            },
            output_path=str(self.workspace["out_dir"] / "upgrade_delta.zip"),
            job_id=job_id,
        )

    def test_state_machine_reaches_all_states_and_mirrors_state_json(self) -> None:
        manifest = self.create()
        self.assertEqual(manifest.state, JobState.CREATED)
        started = self.store.now_iso()
        manifest = self.store.transition(
            "job-one",
            JobState.PREFLIGHT,
            expected_from=JobState.CREATED,
            updates={"started_at": started},
        )
        for expected, new_state in (
            (JobState.PREFLIGHT, JobState.PREPARING),
            (JobState.PREPARING, JobState.RUNNING),
            (JobState.RUNNING, JobState.VERIFYING),
            (JobState.VERIFYING, JobState.SUCCEEDED),
        ):
            manifest = self.store.transition(
                "job-one",
                new_state,
                expected_from=expected,
                updates={"exit_code": 0} if new_state is JobState.SUCCEEDED else None,
            )
        self.assertEqual(manifest.state, JobState.SUCCEEDED)
        self.assertEqual(
            [event["state"] for event in manifest.history],
            ["CREATED", "PREFLIGHT", "PREPARING", "RUNNING", "VERIFYING", "SUCCEEDED"],
        )
        self.assertIsNotNone(manifest.ended_at)
        self.assertIsNotNone(manifest.duration_ms)
        job_dir = self.store.job_directory("job-one")
        state = json.loads((job_dir / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["state"], "SUCCEEDED")
        self.assertEqual(state["revision"], manifest.revision)
        self.assertTrue(state["terminal"])
        self.assertEqual(list(job_dir.glob(".tmp-*")), [])

    def test_invalid_transition_and_duplicate_job_are_rejected(self) -> None:
        self.create()
        with self.assertRaises(JobStateError) as context:
            self.store.transition("job-one", JobState.RUNNING, expected_from=JobState.CREATED)
        self.assertEqual(context.exception.exit_code, ExitCode.JOB_STATE_ERROR)
        self.assertEqual(self.store.load("job-one").state, JobState.CREATED)
        with self.assertRaises(JobStateError):
            self.create()
        with self.assertRaises(JobStateError):
            self.store.load("../escape")

    def test_atomic_write_failure_leaves_previous_manifest_and_state_intact(self) -> None:
        self.create()
        self.store.transition("job-one", JobState.PREFLIGHT, expected_from=JobState.CREATED)
        with mock.patch("otatool.job_store.os.replace", side_effect=OSError("simulated atomic failure")):
            with self.assertRaises(OSError):
                self.store.transition("job-one", JobState.PREPARING, expected_from=JobState.PREFLIGHT)
        manifest = self.store.load("job-one")
        self.assertEqual(manifest.state, JobState.PREFLIGHT)
        job_dir = self.store.job_directory("job-one")
        state = json.loads((job_dir / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["state"], "PREFLIGHT")
        self.assertEqual(list(job_dir.glob(".tmp-*")), [])

    def test_stale_detection_for_dead_owner_and_expired_heartbeat(self) -> None:
        self.create()
        self.assertFalse(self.store.detect_stale("job-one", stale_after_seconds=60).stale)

        manifest = self.store.load("job-one")
        owner = dict(manifest.owner)
        owner["pid"] = 2147483647
        owner["heartbeat_at"] = self.store.now_iso()
        self.store.update("job-one", {"owner": owner})
        dead = self.store.detect_stale("job-one", stale_after_seconds=60)
        self.assertTrue(dead.stale)
        self.assertEqual(dead.reason, "owner_process_dead")

        owner["pid"] = os.getpid()
        owner["heartbeat_at"] = self.store.now_iso()
        self.store.update("job-one", {"owner": owner})
        future = self.store.now() + timedelta(hours=2)
        expired = self.store.detect_stale("job-one", stale_after_seconds=60, now=future)
        self.assertTrue(expired.stale)
        self.assertEqual(expired.reason, "heartbeat_expired")

        owner["heartbeat_at"] = self.store.now_iso()
        owner["hostname"] = "different-host"
        self.store.update("job-one", {"owner": owner})
        remote_fresh = self.store.detect_stale("job-one", stale_after_seconds=60)
        self.assertFalse(remote_fresh.stale)

    def test_clean_refuses_active_job_and_cleans_stale_workspace(self) -> None:
        self.create()
        job_dir = self.store.job_directory("job-one")
        overlay = job_dir / "private" / "overlay"
        overlay.mkdir(parents=True)
        key_file = overlay / "releasekey.pk8"
        key_file.write_bytes(b"FAKE-STALE-KEY")
        work_file = job_dir / "work" / "leftover.tmp"
        work_file.parent.mkdir()
        work_file.write_bytes(b"leftover")
        plan, _ = plan_package(make_request(self.workspace, Operation.UPGRADE_DELTA))
        self.store.save_plan("job-one", plan)
        self.store.request_cancel("job-one")
        self.assertTrue((job_dir / "cancel.requested").exists())

        with self.assertRaises(JobStateError) as context:
            self.store.clean("job-one")
        self.assertEqual(context.exception.exit_code, ExitCode.JOB_STATE_ERROR)
        self.assertTrue(key_file.exists())

        manifest = self.store.load("job-one")
        owner = dict(manifest.owner)
        owner["pid"] = 2147483647
        owner["heartbeat_at"] = self.store.now_iso()
        self.store.update("job-one", {"owner": owner})
        result = self.store.clean("job-one")
        self.assertEqual(result.state, JobState.CANCELLED)
        self.assertEqual(result.cleanup_status, CleanupStatus.COMPLETE)
        self.assertEqual(result.stale_reason, "owner_process_dead")
        self.assertIn("private", result.paths_removed)
        cleaned = self.store.load("job-one")
        self.assertEqual(cleaned.state, JobState.CANCELLED)
        self.assertEqual(cleaned.exit_code, 10)
        self.assertEqual(cleaned.cleanup.status, CleanupStatus.COMPLETE)
        self.assertFalse(overlay.exists())
        self.assertFalse(work_file.exists())
        self.assertFalse((job_dir / "cancel.requested").exists())
        self.assertTrue((job_dir / "manifest.json").exists())
        self.assertTrue((job_dir / "plan.json").exists())

        idempotent = self.store.clean("job-one")
        self.assertEqual(idempotent.state, JobState.CANCELLED)
        self.assertEqual(idempotent.cleanup_status, CleanupStatus.COMPLETE)

    def test_orphan_directory_is_listed_stale_and_cleanable(self) -> None:
        orphan = self.store.root / "orphan-job"
        orphan.mkdir(parents=True)
        (orphan / "partial.tmp").write_text("partial", encoding="utf-8")
        records = self.store.list_jobs()
        self.assertEqual(len(records), 1)
        self.assertTrue(records[0].stale)
        self.assertEqual(records[0].stale_reason, "manifest_invalid")
        result = self.store.clean("orphan-job")
        self.assertTrue(result.orphan_removed)
        self.assertFalse(orphan.exists())
        with self.assertRaises(JobNotFoundError):
            self.store.clean("orphan-job")

    def test_cli_job_commands_list_show_cancel_and_report_missing(self) -> None:
        self.create("cli-job")
        store_root = str(self.store.root)
        code, envelope, _ = run_cli(["job", "list", "--jobs-dir", store_root])
        self.assertEqual(code, 0)
        self.assertEqual(envelope["data"]["jobs"][0]["job_id"], "cli-job")

        code, envelope, _ = run_cli(
            ["job", "show", "--jobs-dir", store_root, "--job-id", "cli-job"]
        )
        self.assertEqual(code, 0)
        self.assertEqual(envelope["data"]["manifest"]["state"], "CREATED")
        self.assertFalse(envelope["data"]["stale"]["stale"])

        code, envelope, _ = run_cli(
            ["job", "cancel", "--jobs-dir", store_root, "--job-id", "cli-job"]
        )
        self.assertEqual(code, 0)
        self.assertTrue(envelope["data"]["cancel_requested"])
        self.assertTrue((self.store.root / "cli-job" / "cancel.requested").exists())

        manifest = self.store.load("cli-job")
        owner = dict(manifest.owner)
        owner["pid"] = 2147483647
        owner["heartbeat_at"] = self.store.now_iso()
        self.store.update("cli-job", {"owner": owner})
        code, envelope, _ = run_cli(
            ["job", "clean", "--jobs-dir", store_root, "--job-id", "cli-job"]
        )
        self.assertEqual(code, 0)
        self.assertEqual(envelope["data"]["state"], "CANCELLED")
        self.assertEqual(envelope["data"]["cleanup_status"], "complete")

        code, envelope, _ = run_cli(
            ["job", "show", "--jobs-dir", store_root, "--job-id", "missing-job"]
        )
        self.assertEqual(code, ExitCode.JOB_NOT_FOUND)
        self.assertEqual(envelope["errors"][0]["code"], "JOB_NOT_FOUND")


if __name__ == "__main__":
    unittest.main()
