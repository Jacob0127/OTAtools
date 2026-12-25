from __future__ import annotations

import copy
import hashlib
import json
import os
import stat as stat_module
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from tests.helpers import ROOT, run_cli

from otatool.errors import PreflightFailedError, ProfileValidationError
from otatool.models import Operation, PackageRequest
from otatool.planner import build_job_plan, plan_package
from otatool.preflight import run_preflight
from otatool.profile import (
    TOP_LEVEL_REQUIRED_V2,
    load_profile,
    validate_profile_data,
)

REAL_PROFILE_PATH = ROOT / "examples" / "profile.a16-kubi-t817-real.json"

SOURCE_PROJECT = "/work/work1/xiaowei/1_sprd16"
SYS_DIR = "/work/work1/xiaowei/1_sprd16/SYS"
OUT_DIR = "/work/work1/xiaowei/ota_jobs/m0-20261225-1820-a16kubi/out"
KEY_DIR = "/work/work1/xiaowei/1_sprd16/SYS/vendor/sprd/release/apk_key"
TOOLS_DIR = "/work/work1/xiaowei/OTAtools/A16_otatools_kubi"
TOOL = TOOLS_DIR + "/releasetools/ota_from_pac_files"
BASE_PAC = TOOLS_DIR + "/T817/T817_B16_V03_20261117.pac"
TARGET_PAC = TOOLS_DIR + "/T817/T817_B16_V04_20261201.pac"
FULL_OUTPUT = OUT_DIR + "/full_T817_V04_20261201.zip"
DIFF_OUTPUT = OUT_DIR + "/diff_T817_V03toV04.zip"

TOOL_SHA = "93186d06feef919217263f3b2a6240ad3585899953cf5d23e8f00d385323789e"
BASE_SHA = "1cbb322be556c7807789bcd85ec5c1b9b43cf2e7bb049df8dce0d5da29142101"
TARGET_SHA = "fe4fb6a05597f7d8f9b36081dd5b0feae907de63af90aae139584219a052d97f"
FULL_SHA = "6f31010a9fb104a12d841600bcce5ee3e0693b79e21a0d2c9de8a29fbb208732"
DIFF_SHA = "6844570a38909f1014861a3a2a6148eb660cd1f394ea276e2dcc385b9bf00505"


class M0EvidenceFactProbe:
    """Test double returning only facts recorded in the sanitized M0 evidence.

    It performs no host or remote filesystem access. Passing preflight with this
    probe demonstrates planner/preflight behavior from evidence facts; it does
    not claim that the real 226 key directory was accessed or validated locally.
    """

    def __init__(self) -> None:
        self.directories = {SOURCE_PROJECT, SYS_DIR, OUT_DIR, KEY_DIR, TOOLS_DIR}
        self.files = {
            TOOL: (TOOL_SHA, 8568, 0o755),
            BASE_PAC: (BASE_SHA, 5_062_450_568, 0o744),
            TARGET_PAC: (TARGET_SHA, 5_062_663_560, 0o764),
            FULL_OUTPUT: (FULL_SHA, 3_297_044_736, 0o600),
            DIFF_OUTPUT: (DIFF_SHA, 94_481_344, 0o600),
        }
        self.stat_calls: list[str] = []
        self.access_calls: list[tuple[str, int]] = []
        self.hash_calls: list[str] = []
        self.disk_calls: list[str] = []

    def stat(self, path: str) -> Any:
        self.stat_calls.append(path)
        if path in self.directories:
            return SimpleNamespace(st_mode=stat_module.S_IFDIR | 0o755, st_size=0)
        if path in self.files:
            _, size, mode = self.files[path]
            return SimpleNamespace(st_mode=stat_module.S_IFREG | mode, st_size=size)
        raise FileNotFoundError(path)

    def access(self, path: str, mode: int) -> bool:
        self.access_calls.append((path, mode))
        if path == TOOLS_DIR and mode & os.W_OK:
            return False
        return path in self.directories or path in self.files

    def disk_usage(self, path: str) -> Any:
        self.disk_calls.append(path)
        return SimpleNamespace(
            total=3_601_624_899_584,
            used=2_924_882_001_920,
            free=676_726_120_448,
        )

    def sha256(self, path: str) -> str:
        self.hash_calls.append(path)
        if path not in self.files:
            raise OSError(f"no evidence hash for {path}")
        return self.files[path][0]


class RealA16ProfileTests(unittest.TestCase):
    def setUp(self) -> None:
        self.profile = load_profile(REAL_PROFILE_PATH)
        self.raw = json.loads(REAL_PROFILE_PATH.read_text(encoding="utf-8"))

    def test_real_profile_matches_m0_evidence_and_only_supported_ops_are_verified(self) -> None:
        profile = self.profile
        self.assertEqual(profile.schema_version, 2)
        self.assertEqual(profile.profile_id, "sprd-a16-kubi-t817-real")
        self.assertEqual(profile.platform, "sprd")
        self.assertEqual(profile.android_major, 16)
        self.assertEqual(profile.soc, "sharkl5pro")
        self.assertEqual(profile.source_project, SOURCE_PROJECT)
        self.assertEqual(profile.sys_dir, SYS_DIR)
        self.assertEqual(profile.out_dir, OUT_DIR)
        self.assertEqual(profile.lunch, "ums512_1h10_Natv_k515-userdebug-gms")
        self.assertEqual(profile.key_dir, KEY_DIR)
        self.assertIsNone(profile.jobs)
        self.assertIsNone(profile.tools_archive)
        self.assertTrue(profile.verified)
        self.assertEqual(profile.supported_operations, (Operation.FULL, Operation.UPGRADE_DELTA))
        self.assertEqual(set(profile.blocked_operations), {Operation.DOWNGRADE_WIPE, Operation.DOWNGRADE_KEEP})
        self.assertEqual(
            profile.signing_certificate_fingerprint,
            "c8be8fc1c5e1503fcd28306d21f7f1ff6e4ae4f27b35af2d098fb0cbe870d025",
        )
        self.assertEqual(profile.toolchain.toolchain_version, 2)
        self.assertEqual(profile.toolchain.source_kind, "prebuilt_directory")
        self.assertEqual(profile.toolchain.tools_dir, TOOLS_DIR)
        self.assertEqual(profile.toolchain.executable.path, TOOL)
        self.assertEqual(profile.toolchain.executable.sha256, TOOL_SHA)
        self.assertEqual(profile.toolchain.cwd, TOOLS_DIR)
        self.assertEqual(profile.toolchain.key_prefix, "releasekey")
        self.assertEqual(profile.toolchain.outputs[Operation.FULL], FULL_OUTPUT)
        self.assertEqual(profile.toolchain.outputs[Operation.UPGRADE_DELTA], DIFF_OUTPUT)
        self.assertEqual(profile.runtime["host"], "androidserver")
        self.assertEqual(profile.runtime["platform"], "linux")
        self.assertEqual(profile.runtime["authorized_root"], "/work/work1/xiaowei")
        self.assertEqual(
            profile.evidence["commit"],
            "3618dd35b17f151ab6c1b127298d1c9a82353364",
        )
        self.assertEqual(profile.evidence["operation_status"]["full"]["status"], "verified")
        self.assertEqual(profile.evidence["operation_status"]["upgrade_delta"]["status"], "verified")
        self.assertEqual(profile.evidence["operation_status"]["downgrade_wipe"]["status"], "blocked")
        self.assertEqual(profile.evidence["operation_status"]["downgrade_keep"]["status"], "blocked")
        self.assertEqual(profile.project_facts["build_variant"], "userdebug")
        self.assertEqual(profile.project_facts["package_build_type"], "user")
        self.assertTrue(any("PAC_BUILD_VARIANT_DIFF" in item for item in profile.evidence["residual_blockers"]))

    def test_real_profile_contains_no_key_material(self) -> None:
        text = REAL_PROFILE_PATH.read_text(encoding="utf-8")
        self.assertNotIn("BEGIN PRIVATE KEY", text)
        self.assertNotIn("BEGIN CERTIFICATE", text)
        self.assertNotIn("releasekey.pk8", text)
        self.assertNotIn("releasekey.x509.pem", text)
        self.assertEqual(len(self.raw["signing_certificate_fingerprint"]), 64)

    def test_cli_profile_validate_accepts_real_verified_profile(self) -> None:
        code, envelope, _ = run_cli(
            ["profile", "validate", "--profile", str(REAL_PROFILE_PATH)]
        )
        self.assertEqual(code, 0, envelope)
        self.assertTrue(envelope["ok"])
        self.assertTrue(envelope["data"]["verified"])
        self.assertEqual(envelope["data"]["schema_version"], 2)
        self.assertEqual(
            envelope["data"]["supported_operations"],
            ["full", "upgrade_delta"],
        )

    def test_evidence_fact_preflight_for_full_and_upgrade_matches_real_mapping(self) -> None:
        requests = {
            Operation.FULL: PackageRequest(
                profile=self.profile,
                operation=Operation.FULL,
                inputs={"target_package": TARGET_PAC},
            ),
            Operation.UPGRADE_DELTA: PackageRequest(
                profile=self.profile,
                operation=Operation.UPGRADE_DELTA,
                inputs={"base_package": BASE_PAC, "target_package": TARGET_PAC},
            ),
        }
        for operation, request in requests.items():
            with self.subTest(operation=operation.value):
                probe = M0EvidenceFactProbe()
                report = run_preflight(request, probe=probe)
                self.assertTrue(report.ok, report.failed_required_ids)
                source_check = next(
                    check for check in report.checks if check.check_id == "toolchain.source_kind"
                )
                self.assertEqual(source_check.code, "PREBUILT_DIRECTORY_SOURCE")
                self.assertEqual(source_check.details["source_kind"], "prebuilt_directory")
                plan = build_job_plan(request, report)
                common = [
                    TOOL,
                    "-p",
                    "sharkl5pro",
                    "-k",
                    KEY_DIR + "/releasekey",
                ]
                if operation is Operation.FULL:
                    expected_argv = common + ["-t", TARGET_PAC, FULL_OUTPUT]
                else:
                    expected_argv = common + [
                        "-b",
                        BASE_PAC,
                        "-t",
                        TARGET_PAC,
                        DIFF_OUTPUT,
                    ]
                self.assertEqual(plan.argv, tuple(expected_argv))
                self.assertEqual(plan.cwd, TOOLS_DIR)
                self.assertIsNone(plan.tools_archive)
                self.assertIsNone(plan.jobs)
                self.assertEqual(plan.tool_sha256, TOOL_SHA)
                self.assertEqual(
                    plan.to_dict()["input_hashes"]["target_package"],
                    TARGET_SHA,
                )
                if operation is Operation.UPGRADE_DELTA:
                    self.assertEqual(plan.to_dict()["input_hashes"]["base_package"], BASE_SHA)
                self.assertEqual(plan.to_dict()["tools_archive"], None)
                self.assertEqual(plan.to_dict()["jobs"], None)
                self.assertTrue(any("already exists" in warning for warning in plan.warnings))
                # The fact probe proves key_dir is only asked for directory stat/access.
                self.assertIn(KEY_DIR, probe.stat_calls)
                self.assertTrue(any(path == KEY_DIR for path, _ in probe.access_calls))
                child_key_calls = [
                    path
                    for path in probe.stat_calls + probe.hash_calls
                    if path.startswith(KEY_DIR + "/")
                ]
                self.assertEqual(child_key_calls, [])

    def test_blocked_downgrade_plans_fail_with_explicit_blockers_and_no_guessed_argv(self) -> None:
        for operation in (Operation.DOWNGRADE_WIPE, Operation.DOWNGRADE_KEEP):
            with self.subTest(operation=operation.value):
                request = PackageRequest(
                    profile=self.profile,
                    operation=operation,
                    inputs={"base_package": TARGET_PAC, "target_package": BASE_PAC},
                )
                probe = M0EvidenceFactProbe()
                report = run_preflight(request, probe=probe)
                self.assertFalse(report.ok)
                blocked_check = next(
                    check for check in report.checks if check.check_id == "operation.supported"
                )
                self.assertEqual(blocked_check.code, "OPERATION_BLOCKED")
                self.assertEqual(
                    blocked_check.details["blockers"],
                    list(self.profile.blocked_operations[operation]),
                )
                self.assertIn("explicitly blocked", blocked_check.message)
                with self.assertRaises(PreflightFailedError) as context:
                    plan_package(request, probe=probe)
                self.assertEqual(context.exception.exit_code, 5)
                self.assertNotIn("argv", self.raw["toolchain"])

    def test_v2_schema_document_is_strict_and_matches_required_fields(self) -> None:
        schema = json.loads((ROOT / "schemas" / "profile.schema.v2.json").read_text(encoding="utf-8"))
        self.assertEqual(schema["properties"]["schema_version"]["const"], 2)
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(set(schema["required"]), TOP_LEVEL_REQUIRED_V2)
        self.assertNotIn("tools_archive", schema["properties"])
        self.assertFalse(schema["$defs"]["evidence"]["additionalProperties"])
        self.assertEqual(schema["$defs"]["toolchain"]["properties"]["source_kind"]["const"], "prebuilt_directory")

    def assert_issue(self, mutate, code: str) -> None:
        data = copy.deepcopy(self.raw)
        mutate(data)
        with self.assertRaises(ProfileValidationError) as context:
            validate_profile_data(data)
        self.assertIn(code, {issue["code"] for issue in context.exception.issues}, context.exception.issues)

    def test_v2_rejects_unverified_or_mismatched_operation_evidence(self) -> None:
        def block_full(data):
            data["evidence"]["operation_status"]["full"]["status"] = "blocked"
            data["evidence"]["operation_status"]["full"]["blockers"] = ["missing evidence"]
        self.assert_issue(block_full, "SCHEMA_OPERATION_EVIDENCE_MISMATCH")
        self.assert_issue(block_full, "SCHEMA_VERIFICATION_CONFLICT")

        def change_blocker(data):
            data["evidence"]["operation_status"]["downgrade_wipe"]["blockers"] = ["different reason"]
        self.assert_issue(change_blocker, "SCHEMA_BLOCKED_OPERATION_MISMATCH")

        def remove_operation(data):
            data["evidence"]["operation_status"].pop("full")
        self.assert_issue(remove_operation, "SCHEMA_MISSING_FIELD")

        def wrong_complement(data):
            data["blocked_operations"].pop("downgrade_wipe")
        self.assert_issue(wrong_complement, "SCHEMA_BLOCKED_OPERATIONS_MISMATCH")

    def test_v2_rejects_loosened_or_guessed_toolchain_and_runtime_fields(self) -> None:
        self.assert_issue(
            lambda data: data.__setitem__("tools_archive", "/work/work1/xiaowei/a16.zip"),
            "SCHEMA_UNKNOWN_FIELD",
        )
        self.assert_issue(
            lambda data: data["toolchain"]["executable"].pop("sha256"),
            "SCHEMA_MISSING_FIELD",
        )
        self.assert_issue(
            lambda data: data["toolchain"].__setitem__("cwd", "/work/work1/xiaowei/elsewhere"),
            "SCHEMA_CWD_OUTSIDE_ALLOWED_ROOTS",
        )
        self.assert_issue(
            lambda data: data["runtime"].__setitem__("platform", "windows"),
            "SCHEMA_INVALID_VALUE",
        )
        self.assert_issue(
            lambda data: data["runtime"].__setitem__("authorized_root", "/work/work1/other"),
            "SCHEMA_PATH_OUTSIDE_RUNTIME_ROOT",
        )
        self.assert_issue(
            lambda data: data.__setitem__("jobs", "4"),
            "SCHEMA_INVALID_VALUE",
        )
        self.assert_issue(
            lambda data: data["toolchain"]["outputs"].__setitem__("downgrade_wipe", "{out_dir}/guessed.zip"),
            "SCHEMA_UNKNOWN_OUTPUT_OPERATION",
        )
        self.assert_issue(
            lambda data: data["toolchain"].__setitem__("argv", ["-p", "sharkl5pro"]),
            "SCHEMA_UNKNOWN_FIELD",
        )
        self.assert_issue(
            lambda data: data["evidence"].__setitem__("commit", "3618dd3"),
            "SCHEMA_INVALID_VALUE",
        )

    def test_v1_schema_is_not_relaxed_and_a17_placeholder_remains_unverified(self) -> None:
        placeholder_path = ROOT / "examples" / "profile.placeholder.json"
        placeholder = load_profile(placeholder_path)
        self.assertEqual(placeholder.schema_version, 1)
        self.assertEqual(placeholder.android_major, 17)
        self.assertFalse(placeholder.verified)
        data = json.loads(placeholder_path.read_text(encoding="utf-8"))
        data["runtime"] = {"platform": "linux"}
        with self.assertRaises(ProfileValidationError) as context:
            validate_profile_data(data)
        self.assertIn("SCHEMA_UNKNOWN_FIELD", {issue["code"] for issue in context.exception.issues})
        data = json.loads(placeholder_path.read_text(encoding="utf-8"))
        data.pop("tools_archive")
        with self.assertRaises(ProfileValidationError) as context:
            validate_profile_data(data)
        self.assertIn("SCHEMA_MISSING_FIELD", {issue["code"] for issue in context.exception.issues})


if __name__ == "__main__":
    unittest.main()
