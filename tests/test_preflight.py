from __future__ import annotations

import builtins
import copy
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import (
    DenyAccessProbe,
    FreeSpaceProbe,
    KeySpyProbe,
    make_fake_workspace,
    rewrite_profile,
)

from otatool.models import CheckStatus, Operation, PackageRequest
from otatool.planner import plan_package
from otatool.preflight import run_preflight


class PreflightTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="otatool-preflight-")
        self.addCleanup(temporary.cleanup)
        self.workspace = make_fake_workspace(Path(temporary.name))

    def request(self, operation: Operation = Operation.UPGRADE_DELTA, **input_overrides) -> PackageRequest:
        profile = self.workspace["profile"]
        inputs = {
            "base_package": str(self.workspace["base_package"]),
            "target_package": str(self.workspace["target_package"]),
        }
        if operation is Operation.FULL:
            inputs.pop("base_package")
        inputs.update(input_overrides)
        inputs = {key: value for key, value in inputs.items() if value is not None}
        return PackageRequest(profile=profile, operation=operation, inputs=inputs)

    def test_successful_preflight_is_read_only_and_hashes_inputs(self) -> None:
        report = run_preflight(self.request())
        self.assertTrue(report.ok, report.failed_required_ids)
        self.assertEqual(set(report.input_fingerprints), {"base_package", "target_package"})
        self.assertEqual(report.input_fingerprints["base_package"].size_bytes, len(b"fake-base-package\n"))
        self.assertTrue(report.disk_free_bytes is not None)
        self.assertFalse(self.workspace["out_dir"].joinpath("upgrade_delta.zip").exists())

    def test_missing_required_and_unknown_inputs_fail(self) -> None:
        request = PackageRequest(
            profile=self.workspace["profile"],
            operation=Operation.FULL,
            inputs={"base_package": str(self.workspace["base_package"])},
        )
        report = run_preflight(request)
        self.assertFalse(report.ok)
        check = next(item for item in report.checks if item.check_id == "operation.inputs")
        self.assertEqual(check.status, CheckStatus.FAILED)
        self.assertIn("target_package", check.details["missing"])
        self.assertIn("base_package", check.details["unexpected"])

    def test_missing_input_file_fails(self) -> None:
        self.workspace["target_package"].unlink()
        report = run_preflight(self.request())
        self.assertFalse(report.ok)
        check = next(item for item in report.checks if item.check_id == "input.target_package.file")
        self.assertEqual(check.code, "INPUT_MISSING")

    def test_missing_tool_executable_fails(self) -> None:
        self.workspace["tool_path"].unlink()
        report = run_preflight(self.request())
        self.assertFalse(report.ok)
        check = next(item for item in report.checks if item.check_id == "toolchain.executable")
        self.assertEqual(check.code, "EXECUTABLE_MISSING")
        with self.assertRaises(Exception) as context:
            plan_package(self.request())
        self.assertEqual(context.exception.exit_code, 5)

    def test_missing_tools_archive_and_hash_mismatch_fail(self) -> None:
        data = copy.deepcopy(self.workspace["data"])
        data["tools_sha256"] = "0" * 64
        rewrite_profile(self.workspace, data)
        request = PackageRequest(self.workspace["profile"], Operation.UPGRADE_DELTA, self.request().inputs)
        report = run_preflight(request)
        check = next(item for item in report.checks if item.check_id == "tools_archive.sha256")
        self.assertFalse(report.ok)
        self.assertEqual(check.code, "TOOLS_ARCHIVE_HASH_MISMATCH")

        self.workspace["tools_archive"].unlink()
        report = run_preflight(request)
        check = next(item for item in report.checks if item.check_id == "tools_archive.file")
        self.assertEqual(check.code, "TOOLS_ARCHIVE_MISSING")

    def test_tool_executable_hash_mismatch_fails(self) -> None:
        data = copy.deepcopy(self.workspace["data"])
        data["toolchain"]["executable"]["sha256"] = "f" * 64
        rewrite_profile(self.workspace, data)
        request = PackageRequest(self.workspace["profile"], Operation.UPGRADE_DELTA, self.request().inputs)
        report = run_preflight(request)
        check = next(item for item in report.checks if item.check_id == "toolchain.executable.sha256")
        self.assertFalse(report.ok)
        self.assertEqual(check.code, "TOOL_HASH_MISMATCH")

    def test_insufficient_disk_space_fails(self) -> None:
        report = run_preflight(self.request(), probe=FreeSpaceProbe(free_bytes=0))
        self.assertFalse(report.ok)
        check = next(item for item in report.checks if item.check_id == "disk.free")
        self.assertEqual(check.code, "DISK_SPACE_INSUFFICIENT")

    def test_permission_denials_are_distinct_required_failures(self) -> None:
        out_dir = str(self.workspace["out_dir"])
        key_dir = str(self.workspace["key_dir"])
        tool_path = str(self.workspace["tool_path"])
        probe = DenyAccessProbe({
            out_dir: os.W_OK,
            key_dir: os.R_OK,
            tool_path: os.X_OK,
        })
        report = run_preflight(self.request(), probe=probe)
        self.assertFalse(report.ok)
        codes = {item.check_id: item.code for item in report.checks}
        self.assertEqual(codes["out_dir.permissions"], "WRITE_PERMISSION_DENIED")
        self.assertEqual(codes["key_dir.directory"], "KEY_DIR_PERMISSION_DENIED")
        self.assertEqual(codes["toolchain.executable"], "EXECUTABLE_PERMISSION_DENIED")

    def test_configured_nested_write_dir_permission_denial_fails(self) -> None:
        data = copy.deepcopy(self.workspace["data"])
        build_dir = self.workspace["out_dir"] / "build"
        build_dir.mkdir()
        data["supported_operations"] = ["upgrade_delta"]
        data["toolchain"]["write_dirs"] = ["{out_dir}/build"]
        data["toolchain"]["outputs"] = {
            "upgrade_delta": "{out_dir}/build/upgrade_delta.zip",
        }
        rewrite_profile(self.workspace, data)
        request = PackageRequest(self.workspace["profile"], Operation.UPGRADE_DELTA, self.request().inputs)
        probe = DenyAccessProbe({str(build_dir): os.W_OK})
        report = run_preflight(request, probe=probe)
        self.assertFalse(report.ok)
        codes = {item.check_id: item.code for item in report.checks}
        self.assertEqual(codes["write_dir.0.permissions"], "WRITE_PERMISSION_DENIED")

    def test_key_dir_is_only_statted_and_access_checked(self) -> None:
        key_dir = self.workspace["key_dir"]
        spy = KeySpyProbe(key_dir)
        report = run_preflight(self.request(), probe=spy)
        self.assertTrue(report.ok, report.failed_required_ids)
        self.assertIn(str(key_dir), spy.stat_calls)
        self.assertTrue(any(path == str(key_dir) for path, _ in spy.access_calls))
        key_prefix = str(key_dir).lower()
        child_calls = [
            path
            for path in spy.hash_calls + spy.stat_calls
            if path.lower().startswith(key_prefix) and path.lower() != key_prefix
        ]
        self.assertEqual(child_calls, [])
        self.assertNotIn(str(self.workspace["key_sentinel"]), spy.hash_calls)

    def test_key_files_are_not_opened_or_enumerated(self) -> None:
        key_dir = self.workspace["key_dir"].resolve()
        real_open = builtins.open
        real_listdir = os.listdir
        real_scandir = os.scandir

        def within_key_dir(value) -> bool:
            try:
                candidate = Path(value).resolve()
                candidate.relative_to(key_dir)
                return True
            except (TypeError, ValueError, OSError):
                return False

        def guarded_open(file, *args, **kwargs):
            if within_key_dir(file):
                raise AssertionError("key material must not be opened")
            return real_open(file, *args, **kwargs)

        def guarded_listdir(path="."):
            if within_key_dir(path):
                raise AssertionError("key_dir must not be enumerated")
            return real_listdir(path)

        def guarded_scandir(path="."):
            if within_key_dir(path):
                raise AssertionError("key_dir must not be scanned")
            return real_scandir(path)

        with mock.patch("builtins.open", side_effect=guarded_open), mock.patch(
            "os.listdir", side_effect=guarded_listdir
        ), mock.patch("os.scandir", side_effect=guarded_scandir):
            report = run_preflight(self.request())
        self.assertTrue(report.ok, report.failed_required_ids)

    def test_input_inside_key_dir_is_rejected_without_hashing(self) -> None:
        key_dir = self.workspace["key_dir"]
        sentinel = self.workspace["key_sentinel"]
        request = self.request(target_package=str(sentinel))
        spy = KeySpyProbe(key_dir)
        report = run_preflight(request, probe=spy)
        self.assertFalse(report.ok)
        check = next(item for item in report.checks if item.check_id == "input.target_package.file")
        self.assertEqual(check.code, "INPUT_INSIDE_KEY_DIR")
        self.assertNotIn(str(sentinel), spy.hash_calls)

    def test_unverified_profile_is_warning_not_preflight_failure(self) -> None:
        report = run_preflight(self.request())
        self.assertTrue(report.ok)
        verified_check = next(item for item in report.checks if item.check_id == "profile.verified")
        self.assertFalse(verified_check.required)
        self.assertEqual(verified_check.status, CheckStatus.WARNING)

    def test_destructive_operation_is_marked(self) -> None:
        report = run_preflight(self.request(Operation.DOWNGRADE_WIPE))
        self.assertTrue(report.ok)
        check = next(item for item in report.checks if item.check_id == "operation.destructive")
        self.assertFalse(check.required)
        self.assertEqual(check.status, CheckStatus.WARNING)
        self.assertTrue(check.details["destructive"])
        self.assertTrue(check.details["confirmation_required"])


if __name__ == "__main__":
    unittest.main()
