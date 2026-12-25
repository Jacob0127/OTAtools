from __future__ import annotations

import copy
import json
import os
import stat as stat_module
import unittest
from argparse import Namespace
from types import SimpleNamespace
from typing import Any

from tests.helpers import ROOT, run_cli

from otatool.cli import _build_request
from otatool.errors import PreflightFailedError, ProfileValidationError, UsageError
from otatool.models import Operation, PackageRequest
from otatool.planner import build_job_plan, plan_package
from otatool.preflight import run_preflight
from otatool.profile import (
    TOP_LEVEL_REQUIRED_V2,
    load_profile,
    resolve_profile_for_output,
    validate_profile_data,
)

REAL_PROFILE_PATH = ROOT / "examples" / "profile.a16-kubi-t817-real.json"

SOURCE_PROJECT = "/work/work1/xiaowei/1_sprd16"
KEY_DIR = "/work/work1/xiaowei/1_sprd16/SYS/vendor/sprd/release/apk_key"
TOOLS_DIR = "/work/work1/xiaowei/OTAtools/A16_otatools_kubi"
TOOL = TOOLS_DIR + "/build/make/tools/releasetools/ota_from_pac_files"
BASE_PAC = TOOLS_DIR + "/T817/T817_B16_V03_20261117.pac"
TARGET_PAC = TOOLS_DIR + "/T817/T817_B16_V04_20261201.pac"
EVIDENCE_JOB_ROOT = "/work/work1/xiaowei/ota_jobs/m0-20261225-1820-a16kubi"
EVIDENCE_OUT_DIR = EVIDENCE_JOB_ROOT + "/out"
OTA_JOBS_ROOT = "/work/work1/xiaowei/ota_jobs"
FRESH_OUT_DIR = OTA_JOBS_ROOT + "/integration-fake-plan/out"
FRESH_FULL_OUTPUT = FRESH_OUT_DIR + "/full_T817_V04_20261201.zip"
FRESH_DIFF_OUTPUT = FRESH_OUT_DIR + "/diff_T817_V03toV04.zip"

TOOL_SHA = "93186d06feef919217263f3b2a6240ad3585899953cf5d23e8f00d385323789e"
BASE_SHA = "1cbb322be556c7807789bcd85ec5c1b9b43cf2e7bb049df8dce0d5da29142101"
TARGET_SHA = "fe4fb6a05597f7d8f9b36081dd5b0feae907de63af90aae139584219a052d97f"
FULL_SHA = "6f31010a9fb104a12d841600bcce5ee3e0693b79e21a0d2c9de8a29fbb208732"
DIFF_SHA = "6844570a38909f1014861a3a2a6148eb660cd1f394ea276e2dcc385b9bf00505"


class M0EvidenceFactProbe:
    """Test double returning only facts recorded in the sanitized M0 handoff.

    It performs no host or remote filesystem access. Passing preflight with this
    probe demonstrates planner/preflight behavior from evidence facts for a
    caller-supplied fresh virtual output_dir. It does not claim that 226 or its
    real key directory was accessed or validated locally.
    """

    def __init__(self) -> None:
        self.directories = {
            SOURCE_PROJECT,
            KEY_DIR,
            TOOLS_DIR,
            OTA_JOBS_ROOT,
            EVIDENCE_JOB_ROOT,
            EVIDENCE_OUT_DIR,
        }
        self.files = {
            TOOL: (TOOL_SHA, 8568, 0o755),
            BASE_PAC: (BASE_SHA, 5_062_450_568, 0o744),
            TARGET_PAC: (TARGET_SHA, 5_062_663_560, 0o764),
            EVIDENCE_OUT_DIR + "/full_T817_V04_20261201.zip": (FULL_SHA, 3_297_044_736, 0o600),
            EVIDENCE_OUT_DIR + "/diff_T817_V03toV04.zip": (DIFF_SHA, 94_481_344, 0o600),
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
        if path == EVIDENCE_JOB_ROOT and mode & os.W_OK:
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

    def request(self, operation: Operation, *, output_dir: str | None = FRESH_OUT_DIR) -> PackageRequest:
        inputs = {"target_package": TARGET_PAC}
        if operation is not Operation.FULL:
            inputs["base_package"] = BASE_PAC
        return PackageRequest(
            profile=self.profile,
            operation=operation,
            inputs=inputs,
            output_dir=output_dir,
        )

    def test_real_profile_matches_m0_handoff_and_marks_unverified_fields(self) -> None:
        profile = self.profile
        self.assertEqual(profile.schema_version, 2)
        self.assertEqual(profile.profile_id, "a16-kubi-t817")
        self.assertEqual(profile.platform, "sprd")
        self.assertEqual(profile.android_major, 16)
        self.assertEqual(profile.soc, "sharkl5pro")
        self.assertEqual(profile.source_project, SOURCE_PROJECT)
        self.assertIsNone(profile.sys_dir)
        self.assertIsNone(profile.out_dir)
        self.assertEqual(profile.lunch, "ums512_1h10_Natv_k515-userdebug-gms")
        self.assertEqual(profile.key_dir, KEY_DIR)
        self.assertIsNone(profile.jobs)
        self.assertIsNone(profile.min_free_bytes)
        self.assertIsNone(profile.tools_archive)
        self.assertTrue(profile.verified)
        self.assertEqual(profile.supported_operations, (Operation.FULL, Operation.UPGRADE_DELTA))
        self.assertEqual(set(profile.blocked_operations), {Operation.DOWNGRADE_WIPE, Operation.DOWNGRADE_KEEP})
        self.assertEqual(
            profile.signing_certificate_fingerprint,
            "c8be8fc1c5e1503fcd28306d21f7f1ff6e4ae4f27b35af2d098fb0cbe870d025",
        )
        self.assertEqual(profile.signing_certificate_fingerprint_algorithm, "x509_der_sha256")
        self.assertEqual(profile.signing_certificate_der_sha1, "6ef5a4717a684ce36b13fd46e0422b3f82ea813d")
        self.assertEqual(profile.signing_public_key_spki_sha256, "1ae8707acfa9eb277b9c20cdabd3b1937fce5dce3084e8d4c24779db5b301fab")
        self.assertIn("docs/evidence/2026-12-25-a17-profile-hash-erratum.md", profile.evidence["supporting_documents"])
        self.assertEqual(profile.toolchain.toolchain_version, 2)
        self.assertEqual(profile.toolchain.source_kind, "prebuilt_directory")
        self.assertEqual(profile.toolchain.tools_dir, TOOLS_DIR)
        self.assertEqual(profile.toolchain.executable.path, TOOL)
        self.assertEqual(profile.toolchain.executable.sha256, TOOL_SHA)
        self.assertEqual(profile.toolchain.cwd, TOOLS_DIR)
        self.assertEqual(profile.toolchain.key_prefix, "releasekey")
        self.assertEqual(profile.toolchain.outputs[Operation.FULL], "{out_dir}/full_T817_V04_20261201.zip")
        self.assertEqual(profile.toolchain.outputs[Operation.UPGRADE_DELTA], "{out_dir}/diff_T817_V03toV04.zip")
        self.assertEqual(profile.toolchain.write_dirs, ("{out_dir}",))
        self.assertEqual(profile.runtime["host"], "androidserver")
        self.assertEqual(profile.runtime["platform"], "linux")
        self.assertEqual(profile.runtime["authorized_root"], "/work/work1/xiaowei")
        self.assertEqual(profile.evidence["commit"], "8dac10384511c17c79593f3a4eda33fcc9ce9c1c")
        self.assertEqual(profile.evidence["document"], "docs/profiles/a16_kubi_verified.json")
        self.assertEqual(
            profile.evidence["handoff_json_sha256"],
            "b6b37762d68407b3a14df079311ef77e50cd7ddb60da041622169dd0565ad5b0",
        )
        self.assertEqual(profile.evidence["evidence_job_root"], EVIDENCE_JOB_ROOT)
        self.assertEqual(profile.evidence["evidence_output_dir"], EVIDENCE_OUT_DIR)
        self.assertEqual(profile.evidence["operation_status"]["full"]["status"], "verified")
        self.assertEqual(profile.evidence["operation_status"]["upgrade_delta"]["status"], "verified")
        self.assertEqual(profile.evidence["operation_status"]["downgrade_wipe"]["status"], "blocked")
        self.assertEqual(profile.evidence["operation_status"]["downgrade_keep"]["status"], "blocked")
        unverified = {item["field"]: item["status"] for item in profile.evidence["unverified_fields"]}
        self.assertEqual(unverified["sys_dir"], "unverified")
        self.assertEqual(unverified["out_dir"], "unverified")
        self.assertEqual(unverified["jobs"], "unverified")
        self.assertEqual(unverified["min_free_bytes"], "unverified")
        self.assertEqual(unverified["lunch"], "observed_only")
        self.assertEqual(unverified["source_project"], "observed_only")
        self.assertEqual(profile.project_facts["build_variant"], "userdebug")
        self.assertEqual(profile.project_facts["package_build_type"], "user")
        self.assertTrue(any("PAC_BUILD_VARIANT_DIFF" in item for item in profile.evidence["residual_blockers"]))
        self.assertTrue(any("EVIDENCE_OUTPUT_IMMUTABLE" in item for item in profile.evidence["residual_blockers"]))

    def test_real_profile_contains_no_key_material(self) -> None:
        text = REAL_PROFILE_PATH.read_text(encoding="utf-8")
        self.assertNotIn("BEGIN PRIVATE KEY", text)
        self.assertNotIn("BEGIN CERTIFICATE", text)
        self.assertNotIn("releasekey.pk8", text)
        self.assertNotIn("releasekey.x509.pem", text)
        self.assertEqual(len(self.raw["signing_certificate_fingerprint"]), 64)

    def test_cli_profile_validate_accepts_real_verified_profile(self) -> None:
        code, envelope, _ = run_cli(["profile", "validate", "--profile", str(REAL_PROFILE_PATH)])
        self.assertEqual(code, 0, envelope)
        self.assertTrue(envelope["ok"])
        self.assertTrue(envelope["data"]["verified"])
        self.assertEqual(envelope["data"]["schema_version"], 2)
        self.assertEqual(envelope["data"]["profile_id"], "a16-kubi-t817")
        self.assertIsNone(envelope["data"]["sys_dir"])
        self.assertIsNone(envelope["data"]["out_dir"])
        self.assertEqual(
            envelope["data"]["supported_operations"],
            ["full", "upgrade_delta"],
        )

    def test_cli_build_request_preserves_posix_runtime_paths_and_output_override(self) -> None:
        args = Namespace(
            profile=str(REAL_PROFILE_PATH),
            operation="full",
            input=[f"target_package={TARGET_PAC}"],
            output_dir=FRESH_OUT_DIR,
        )
        request = _build_request(args)
        self.assertEqual(request.inputs["target_package"], TARGET_PAC)
        self.assertEqual(request.output_dir, FRESH_OUT_DIR)

        placeholder = ROOT / "examples" / "profile.placeholder.json"
        v1_args = Namespace(
            profile=str(placeholder),
            operation="full",
            input=["target_package=relative.pac"],
            output_dir=FRESH_OUT_DIR,
        )
        with self.assertRaises(UsageError):
            _build_request(v1_args)

    def test_fresh_authorized_output_dir_resolves_templates_without_reusing_evidence(self) -> None:
        resolved = resolve_profile_for_output(self.profile, FRESH_OUT_DIR)
        self.assertEqual(resolved.out_dir, FRESH_OUT_DIR)
        self.assertEqual(resolved.toolchain.outputs[Operation.FULL], FRESH_FULL_OUTPUT)
        self.assertEqual(resolved.toolchain.outputs[Operation.UPGRADE_DELTA], FRESH_DIFF_OUTPUT)
        self.assertEqual(resolved.toolchain.write_dirs, (FRESH_OUT_DIR,))
        self.assertNotEqual(resolved.toolchain.outputs[Operation.FULL], EVIDENCE_OUT_DIR + "/full_T817_V04_20261201.zip")

        rejected = (
            None,
            EVIDENCE_JOB_ROOT,
            EVIDENCE_OUT_DIR,
            EVIDENCE_OUT_DIR + "/new",
            OTA_JOBS_ROOT,
            "/work/work1/xiaowei",
            "/tmp/outside-authorized-root",
            KEY_DIR,
            KEY_DIR + "/new",
            TOOLS_DIR,
            TOOLS_DIR + "/new",
        )
        for candidate in rejected:
            with self.subTest(candidate=candidate):
                with self.assertRaises(ValueError):
                    resolve_profile_for_output(self.profile, candidate)

    def test_evidence_fact_preflight_and_plan_use_v2_fields_and_fresh_output_dir(self) -> None:
        for operation in (Operation.FULL, Operation.UPGRADE_DELTA):
            with self.subTest(operation=operation.value):
                request = self.request(operation)
                probe = M0EvidenceFactProbe()
                report = run_preflight(request, probe=probe)
                self.assertTrue(report.ok, report.failed_required_ids)
                codes = {check.check_id: check.code for check in report.checks}
                self.assertEqual(codes["toolchain.source_kind"], "PREBUILT_DIRECTORY_SOURCE")
                self.assertEqual(codes["sys_dir.directory"], "FIELD_UNVERIFIED")
                self.assertEqual(codes["disk.minimum"], "MIN_FREE_UNVERIFIED")
                self.assertEqual(codes["output.path"], "OUTPUT_NEW")
                self.assertNotIn("tools_archive.file", codes)

                plan = build_job_plan(request, report)
                common = [TOOL, "-p", "sharkl5pro", "-k", KEY_DIR + "/releasekey"]
                if operation is Operation.FULL:
                    expected_argv = common + ["-t", TARGET_PAC, FRESH_FULL_OUTPUT]
                else:
                    expected_argv = common + [
                        "-b",
                        BASE_PAC,
                        "-t",
                        TARGET_PAC,
                        FRESH_DIFF_OUTPUT,
                    ]
                self.assertEqual(plan.argv, tuple(expected_argv))
                self.assertEqual(plan.cwd, TOOLS_DIR)
                self.assertEqual(plan.output_path, FRESH_FULL_OUTPUT if operation is Operation.FULL else FRESH_DIFF_OUTPUT)
                self.assertIsNone(plan.tools_archive)
                self.assertIsNone(plan.jobs)
                self.assertEqual(plan.tool_sha256, TOOL_SHA)
                self.assertEqual(plan.to_dict()["input_hashes"]["target_package"], TARGET_SHA)
                if operation is Operation.UPGRADE_DELTA:
                    self.assertEqual(plan.to_dict()["input_hashes"]["base_package"], BASE_SHA)
                self.assertEqual(plan.write_dirs, (FRESH_OUT_DIR,))
                self.assertNotIn(EVIDENCE_OUT_DIR, plan.output_path)
                joined_warnings = " ".join(plan.warnings)
                self.assertIn("sys_dir is explicitly unverified", joined_warnings)
                self.assertIn("min_free_bytes is explicitly unverified", joined_warnings)

                self.assertIn(KEY_DIR, probe.stat_calls)
                self.assertTrue(any(path == KEY_DIR for path, _ in probe.access_calls))
                child_key_calls = [
                    path
                    for path in probe.stat_calls + probe.hash_calls
                    if path.startswith(KEY_DIR + "/")
                ]
                self.assertEqual(child_key_calls, [])

    def test_missing_or_immutable_evidence_output_dir_fails_closed(self) -> None:
        request = self.request(Operation.FULL, output_dir=None)
        report = run_preflight(request, probe=M0EvidenceFactProbe())
        self.assertFalse(report.ok)
        out_check = next(check for check in report.checks if check.check_id == "out_dir.authorized")
        self.assertEqual(out_check.code, "OUT_DIR_UNVERIFIED")
        with self.assertRaises(PreflightFailedError) as context:
            plan_package(request, probe=M0EvidenceFactProbe())
        self.assertEqual(context.exception.exit_code, 5)

        evidence_request = self.request(Operation.FULL, output_dir=EVIDENCE_OUT_DIR)
        evidence_report = run_preflight(evidence_request, probe=M0EvidenceFactProbe())
        self.assertFalse(evidence_report.ok)
        evidence_check = next(
            check for check in evidence_report.checks if check.check_id == "out_dir.authorized"
        )
        self.assertEqual(evidence_check.code, "OUT_DIR_UNVERIFIED")
        self.assertIn("immutable M0 evidence job", evidence_check.message)

    def test_blocked_downgrade_plans_fail_with_explicit_blockers_and_no_guessed_argv(self) -> None:
        for operation in (Operation.DOWNGRADE_WIPE, Operation.DOWNGRADE_KEEP):
            with self.subTest(operation=operation.value):
                request = self.request(operation)
                report = run_preflight(request, probe=M0EvidenceFactProbe())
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
                    plan_package(request, probe=M0EvidenceFactProbe())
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
        self.assertEqual(len(schema["properties"]["out_dir"]["oneOf"]), 2)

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

    def test_v2_requires_explicit_unverified_declarations_for_null_fields(self) -> None:
        for field in ("sys_dir", "out_dir", "jobs", "min_free_bytes"):
            def remove_declaration(data, field=field):
                data["evidence"]["unverified_fields"] = [
                    item for item in data["evidence"]["unverified_fields"] if item["field"] != field
                ]
            self.assert_issue(remove_declaration, "SCHEMA_UNVERIFIED_FIELD_NOT_DECLARED")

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
            lambda data: data["evidence"].__setitem__("commit", "8dac103"),
            "SCHEMA_INVALID_VALUE",
        )
        self.assert_issue(
            lambda data: data["evidence"].__setitem__(
                "evidence_output_dir", "/work/work1/xiaowei/ota_jobs/outside-job/out"
            ),
            "SCHEMA_EVIDENCE_OUTPUT_OUTSIDE_JOB",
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
