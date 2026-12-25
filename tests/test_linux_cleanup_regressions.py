from __future__ import annotations

import os
import stat as stat_module
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import ROOT  # noqa: F401 - ensures src is on sys.path
from tests.m2_helpers import build_fake_engine, make_request

from otatool.job_models import CleanupStatus, JobState
from otatool.job_store import force_rmtree
from otatool.models import Operation


class LinuxReadonlyCleanupRegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="otatool-v6-cleanup-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.addCleanup(lambda: force_rmtree(self.root) if os.path.lexists(str(self.root)) else None)

    def _assert_posix_readonly_materialization(self, view) -> None:
        if os.name != "posix":
            return
        toolchain_root = Path(view.root)
        self.assertEqual(stat_module.S_IMODE(toolchain_root.stat().st_mode), 0o555)
        executable = Path(view.executable_path)
        self.assertEqual(stat_module.S_IMODE(executable.stat().st_mode), 0o555)
        for directory in toolchain_root.rglob("*"):
            if directory.is_dir():
                self.assertEqual(stat_module.S_IMODE(directory.stat().st_mode), 0o555)
            elif directory.is_file():
                mode = stat_module.S_IMODE(directory.stat().st_mode)
                self.assertEqual(mode & 0o222, 0)
                self.assertIn(mode, {0o444, 0o555})
        self.assertEqual(stat_module.S_IMODE(executable.parent.stat().st_mode), 0o555)

    def _assert_job_transients_removed(self, env, job_id: str) -> None:
        job_dir = env["job_store"].job_directory(job_id)
        for name in ("toolchain", "private", "work", "staging", "verifier"):
            self.assertFalse(os.path.lexists(str(job_dir / name)), f"transient remains: {name}")

    def test_force_rmtree_chmods_owned_directories_before_unlink_and_rmdir(self) -> None:
        target = self.root / "owned-toolchain"
        deepest = target / "out" / "host" / "linux-x86" / "bin"
        deepest.mkdir(parents=True)
        removed_files = {
            deepest / "signapk.jar",
            target / "data.bin",
        }
        for file_path in removed_files:
            file_path.write_bytes(b"synthetic-owned-artifact")

        events: list[tuple[str, str, int | None]] = []
        real_chmod = os.chmod

        def tracked_chmod(path, mode, *args, **kwargs):
            events.append(("chmod", os.path.abspath(os.fspath(path)), int(mode)))
            return real_chmod(path, mode, *args, **kwargs)

        real_unlink = Path.unlink

        def tracked_unlink(path, *args, **kwargs):
            events.append(("unlink", os.path.abspath(os.fspath(path)), None))
            return real_unlink(path, *args, **kwargs)

        real_rmdir = Path.rmdir

        def tracked_rmdir(path, *args, **kwargs):
            events.append(("rmdir", os.path.abspath(os.fspath(path)), None))
            return real_rmdir(path, *args, **kwargs)

        with (
            mock.patch("otatool.job_store.os.chmod", side_effect=tracked_chmod),
            mock.patch.object(Path, "unlink", tracked_unlink),
            mock.patch.object(Path, "rmdir", tracked_rmdir),
        ):
            force_rmtree(target)

        self.assertFalse(target.exists())
        seen_files = {path for kind, path, _ in events if kind == "unlink"}
        self.assertEqual(seen_files, {os.path.abspath(os.fspath(path)) for path in removed_files})
        for index, (kind, path, _mode) in enumerate(events):
            if kind not in {"unlink", "rmdir"}:
                continue
            parent = os.path.dirname(path)
            if parent == os.path.abspath(os.fspath(target.parent)):
                continue
            prior_parent_chmods = [
                event_mode
                for event_kind, event_path, event_mode in events[:index]
                if event_kind == "chmod" and event_path == parent
            ]
            self.assertTrue(prior_parent_chmods, f"{kind} happened before parent chmod: {path}")
            self.assertEqual(prior_parent_chmods[-1], 0o700, path)

    def test_force_rmtree_propagates_owned_cleanup_failure_without_swallowing(self) -> None:
        target = self.root / "owned-denied"
        target.mkdir()
        (target / "data.bin").write_bytes(b"synthetic-owned-artifact")
        with mock.patch(
            "otatool.job_store.os.chmod",
            side_effect=PermissionError("simulated owned cleanup denial"),
        ):
            with self.assertRaises(PermissionError) as context:
                force_rmtree(target)
        self.assertIn("simulated owned cleanup denial", str(context.exception))
        self.assertTrue(target.is_dir())
        self.assertTrue((target / "data.bin").is_file())

    def test_timeout_cleanup_removes_readonly_materialized_tree(self) -> None:
        env = build_fake_engine(self.root / "timeout-readonly")
        observed: list[object] = []
        original_materialize = env["toolchain_store"].materialize

        def checked_materialize(snapshot, destination):
            view = original_materialize(snapshot, destination)
            self._assert_posix_readonly_materialization(view)
            observed.append(view)
            return view

        with mock.patch.object(
            env["engine"].toolchain_store,
            "materialize",
            side_effect=checked_materialize,
        ):
            manifest = env["engine"].execute(
                make_request(env["workspace"], Operation.UPGRADE_DELTA, target_content=b"SLEEP_LONG\n"),
                env["snapshot"],
                timeout_seconds=0.4,
                job_id="timeout-readonly-job",
            )
        self.assertEqual(len(observed), 1)
        self.assertEqual(manifest.state, JobState.FAILED)
        self.assertEqual(manifest.exit_code, 9)
        self.assertEqual(manifest.failure_code, "JOB_TIMED_OUT")
        self.assertEqual(manifest.cleanup.status, CleanupStatus.COMPLETE)
        self._assert_job_transients_removed(env, manifest.job_id)

    def test_cancel_cleanup_removes_readonly_materialized_tree(self) -> None:
        env = build_fake_engine(self.root / "cancel-readonly")
        observed: list[object] = []
        original_materialize = env["toolchain_store"].materialize

        def checked_materialize(snapshot, destination):
            view = original_materialize(snapshot, destination)
            self._assert_posix_readonly_materialization(view)
            observed.append(view)
            return view

        holder: list[object] = []
        job_id = "cancel-readonly-job"

        def run_job() -> None:
            with mock.patch.object(
                env["engine"].toolchain_store,
                "materialize",
                side_effect=checked_materialize,
            ):
                holder.append(
                    env["engine"].execute(
                        make_request(env["workspace"], Operation.UPGRADE_DELTA, target_content=b"WAIT_CANCEL\n"),
                        env["snapshot"],
                        timeout_seconds=20,
                        job_id=job_id,
                    )
                )

        thread = threading.Thread(target=run_job)
        thread.start()
        log_path = env["jobs_root"] / job_id / "logs" / "stdout.log"
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            if log_path.exists() and "READY_TO_CANCEL" in log_path.read_text(
                encoding="utf-8",
                errors="replace",
            ):
                break
            time.sleep(0.05)
        else:
            self.fail("fake tool never reached READY_TO_CANCEL")
        env["job_store"].request_cancel(job_id)
        thread.join(timeout=12.0)
        self.assertFalse(thread.is_alive())
        manifest = holder[0]
        self.assertEqual(len(observed), 1)
        self.assertEqual(manifest.state, JobState.CANCELLED)
        self.assertEqual(manifest.exit_code, 10)
        self.assertEqual(manifest.failure_code, "JOB_CANCELLED")
        self.assertEqual(manifest.cleanup.status, CleanupStatus.COMPLETE)
        self._assert_job_transients_removed(env, job_id)

    def test_stale_clean_removes_readonly_job_tree_without_touching_shared_cache(self) -> None:
        env = build_fake_engine(self.root / "stale-readonly")
        request = make_request(env["workspace"], Operation.UPGRADE_DELTA)
        confirmation = {
            "required": False,
            "provided": False,
            "method": None,
            "confirmed_at": None,
            "token_sha256": None,
        }
        job_id = "stale-readonly-job"
        env["job_store"].create_job(
            request,
            request.profile,
            env["snapshot"],
            confirmation,
            output_path=str(env["workspace"]["out_dir"] / "upgrade_delta.zip"),
            job_id=job_id,
        )
        job_dir = env["job_store"].job_directory(job_id)
        view = env["toolchain_store"].materialize(env["snapshot"], job_dir / "toolchain")
        self._assert_posix_readonly_materialization(view)

        cache_modes_before = {
            str(path.relative_to(env["cache_root"])): stat_module.S_IMODE(path.stat().st_mode)
            for path in env["cache_root"].rglob("*")
        }
        shared_root_mode_before = stat_module.S_IMODE(env["cache_root"].stat().st_mode)

        manifest = env["job_store"].load(job_id)
        owner = dict(manifest.owner)
        owner["pid"] = 2147483647
        owner["heartbeat_at"] = env["job_store"].now_iso()
        env["job_store"].update(job_id, {"owner": owner})
        result = env["job_store"].clean(job_id)

        self.assertEqual(result.state, JobState.CANCELLED)
        self.assertEqual(result.cleanup_status, CleanupStatus.COMPLETE)
        self.assertEqual(result.stale_reason, "owner_process_dead")
        self.assertFalse((job_dir / "toolchain").exists())
        self.assertTrue((job_dir / "manifest.json").is_file())
        self.assertEqual(
            stat_module.S_IMODE(env["cache_root"].stat().st_mode),
            shared_root_mode_before,
        )
        cache_modes_after = {
            str(path.relative_to(env["cache_root"])): stat_module.S_IMODE(path.stat().st_mode)
            for path in env["cache_root"].rglob("*")
        }
        self.assertEqual(cache_modes_after, cache_modes_before)
        if os.name == "posix":
            self.assertIn(0o444, cache_modes_after.values())

    def test_owned_tree_cleanup_failure_changes_successful_job_to_failed_exit_14(self) -> None:
        env = build_fake_engine(self.root / "cleanup-denied")
        job_id = "cleanup-denied-job"
        denied_toolchain = env["jobs_root"] / job_id / "toolchain"
        original_force_rmtree = force_rmtree

        def deny_owned_toolchain(path):
            if os.path.abspath(os.fspath(path)) == os.path.abspath(os.fspath(denied_toolchain)):
                raise PermissionError("simulated owned toolchain cleanup denial")
            return original_force_rmtree(path)

        with mock.patch("otatool.job_store.force_rmtree", side_effect=deny_owned_toolchain):
            manifest = env["engine"].execute(
                make_request(env["workspace"], Operation.UPGRADE_DELTA),
                env["snapshot"],
                timeout_seconds=15,
                job_id=job_id,
            )

        self.assertEqual(manifest.state, JobState.FAILED)
        self.assertEqual(manifest.exit_code, 14)
        self.assertEqual(manifest.failure_code, "CLEANUP_FAILED")
        self.assertEqual(manifest.cleanup.status, CleanupStatus.FAILED)
        self.assertIn("simulated owned toolchain cleanup denial", manifest.cleanup.error)
        self.assertTrue(denied_toolchain.exists())
        force_rmtree(denied_toolchain)


if __name__ == "__main__":
    unittest.main()
