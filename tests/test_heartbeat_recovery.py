from __future__ import annotations

import os
import signal
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from tests.helpers import make_fake_workspace
from tests.m2_helpers import make_request

from otatool.heartbeat import (
    HeartbeatWriter,
    read_heartbeat,
    terminate_orphan_process_group,
)
from otatool.job_models import JobState
from otatool.job_store import JobStore, atomic_write_json
from otatool.models import Operation
from otatool.toolchain import ToolchainSnapshot


class HeartbeatRecoveryTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="otatool-m3-heartbeat-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()

    def test_heartbeat_writer_updates_identity_without_key_fields_and_stops(self) -> None:
        path = self.root / "heartbeat.json"
        writer = HeartbeatWriter(path, job_id="job-heartbeat", interval=0.03)
        writer.start()
        try:
            first = read_heartbeat(path)
            self.assertEqual(first["job_id"], "job-heartbeat")
            self.assertEqual(first["worker_pid"], os.getpid())
            self.assertIsNone(first["child_pid"])
            writer.record_child(os.getpid())
            second = read_heartbeat(path)
            self.assertEqual(second["child_pid"], os.getpid())
            self.assertIsNone(writer.error)
            self.assertNotIn("key", str(second).lower())
            time.sleep(0.08)
            third = read_heartbeat(path)
            self.assertIsNotNone(third["updated_at"])
        finally:
            writer.stop()
        self.assertIsNone(writer.error)
        self.assertFalse(writer._thread.is_alive())

    def test_orphan_process_group_kill_is_identity_and_job_checked(self) -> None:
        record = {
            "job_id": "job-recovery",
            "child_pid": 12345,
            "child_start_ticks": 999,
        }
        killed: list[tuple[int, int]] = []
        result = terminate_orphan_process_group(
            record,
            job_id="job-recovery",
            proc_reader=lambda pid: (999, 12345),
            kill_group=lambda pid, sig: killed.append((pid, sig)),
        )
        self.assertEqual(result, "killed")
        self.assertEqual(killed, [(12345, getattr(signal, "SIGKILL", signal.SIGTERM))])

        killed.clear()
        reused = terminate_orphan_process_group(
            record,
            job_id="job-recovery",
            proc_reader=lambda pid: (1000, 12345),
            kill_group=lambda pid, sig: killed.append((pid, sig)),
        )
        self.assertEqual(reused, "pid_reused")
        self.assertEqual(killed, [])

        wrong_group = terminate_orphan_process_group(
            record,
            job_id="job-recovery",
            proc_reader=lambda pid: (999, 54321),
            kill_group=lambda pid, sig: killed.append((pid, sig)),
        )
        self.assertEqual(wrong_group, "process_group_mismatch")
        self.assertEqual(killed, [])

        gone = terminate_orphan_process_group(
            record,
            job_id="job-recovery",
            proc_reader=lambda pid: None,
            kill_group=lambda pid, sig: killed.append((pid, sig)),
        )
        self.assertEqual(gone, "process_gone")
        wrong_job = terminate_orphan_process_group(
            record,
            job_id="different-job",
            proc_reader=lambda pid: (999, 12345),
            kill_group=lambda pid, sig: killed.append((pid, sig)),
        )
        self.assertEqual(wrong_job, "job_mismatch")
        self.assertEqual(killed, [])

    def create_job(self, store: JobStore) -> None:
        workspace = make_fake_workspace(self.root / "workspace", verified=True)
        request = make_request(workspace, Operation.UPGRADE_DELTA)
        store.create_job(
            request,
            request.profile,
            ToolchainSnapshot("fake", 1, "bin/tool", "a" * 64, ()),
            {"required": False, "provided": False, "method": None, "confirmed_at": None, "token_sha256": None},
            output_path=str(workspace["out_dir"] / "upgrade_delta.zip"),
            job_id="job-heartbeat-store",
        )

    def test_job_store_uses_fresh_heartbeat_for_staleness_and_recovers_orphan_group(self) -> None:
        base_time = datetime(2026, 12, 25, 12, 0, 0, tzinfo=timezone.utc)
        current = [base_time]
        store = JobStore(self.root / "jobs", clock=lambda: current[0], hostname="local-test-host")
        self.create_job(store)
        job_dir = store.job_directory("job-heartbeat-store")
        heartbeat_path = job_dir / "heartbeat.json"

        current[0] = base_time + timedelta(seconds=30)
        atomic_write_json(
            heartbeat_path,
            {
                "schema_version": 1,
                "job_id": "job-heartbeat-store",
                "hostname": "local-test-host",
                "worker_pid": os.getpid(),
                "started_at": "2026-12-25T12:00:20.000Z",
                "updated_at": "2026-12-25T12:00:30.000Z",
                "child_pid": None,
                "child_start_ticks": None,
            },
        )
        fresh = store.detect_stale("job-heartbeat-store", stale_after_seconds=20)
        self.assertFalse(fresh.stale)

        atomic_write_json(
            heartbeat_path,
            {
                "schema_version": 1,
                "job_id": "job-heartbeat-store",
                "hostname": "local-test-host",
                "worker_pid": 2147483647,
                "started_at": "2026-12-25T12:00:20.000Z",
                "updated_at": "2026-12-25T12:00:30.000Z",
                "child_pid": 12345,
                "child_start_ticks": 999,
            },
        )
        dead = store.detect_stale("job-heartbeat-store", stale_after_seconds=20)
        self.assertTrue(dead.stale)
        self.assertEqual(dead.reason, "owner_process_dead")

        with mock.patch("otatool.heartbeat.terminate_orphan_process_group", return_value="killed") as killer:
            result = store.clean("job-heartbeat-store", stale_after_seconds=20)
        self.assertEqual(result.state, JobState.CANCELLED)
        self.assertEqual(result.process_group_cleanup, "killed")
        killer.assert_called_once()
        self.assertFalse(heartbeat_path.exists())
        self.assertEqual(store.load("job-heartbeat-store").cleanup.status.value, "complete")

    def test_corrupt_or_symlink_heartbeat_file_fails_closed(self) -> None:
        store = JobStore(self.root / "jobs-bad", hostname="local-test-host")
        self.create_job(store)
        heartbeat_path = store.job_directory("job-heartbeat-store") / "heartbeat.json"
        heartbeat_path.write_text("{not-json", encoding="utf-8")
        invalid = store.detect_stale("job-heartbeat-store")
        self.assertTrue(invalid.stale)
        self.assertEqual(invalid.reason, "heartbeat_file_invalid")
        with self.assertRaises(ValueError):
            read_heartbeat(heartbeat_path)


if __name__ == "__main__":
    unittest.main()
