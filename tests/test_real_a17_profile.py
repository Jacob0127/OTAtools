from __future__ import annotations

import copy
import json
import os
import stat as stat_module
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from tests.helpers import ROOT, run_cli
from tests.m2_helpers import FAKE_TOOL_SOURCE
from tests.test_integration_real_profile_m2 import VirtualFakeRunner, VirtualPublisher

from otatool.artifacts import FakeArtifactValidator
from otatool.engine import JobEngine
from otatool.errors import ConfirmationRequiredError, ExitCode, PreflightFailedError, ProfileValidationError
from otatool.gates import ExecutionConfirmation
from otatool.keys import FakeKeyInjector
from otatool.models import DOWNGRADE_WIPE_CONFIRMATION_TOKEN, Operation, PackageRequest
from otatool.planner import build_job_plan, plan_package
from otatool.preflight import run_preflight
from otatool.profile import load_profile, resolve_profile_for_output, validate_profile_data
from otatool.toolchain import ContentAddressedToolchainStore

A17_PROFILE_PATH = ROOT / "examples" / "profile.a17-t1057-real.json"
A16_PROFILE_PATH = ROOT / "examples" / "profile.a16-kubi-t817-real.json"

SOURCE_PROJECT = "/work/work1/xiaowei/4_sprd17"
KEY_DIR = "/work/work1/xiaowei/4_sprd17/SYS/vendor/sprd/release/apk_key"
TOOLS_DIR = "/work/work1/xiaowei/OTAtools/A17_otatools"
TOOL = TOOLS_DIR + "/build/make/tools/releasetools/ota_from_pac_files"
BASE_PAC = TOOLS_DIR + "/T1057/T1057_B17_V01_20261126.pac"
TARGET_PAC = TOOLS_DIR + "/T1057/T1057_B17_V02_20261205.pac"
EVIDENCE_JOB_ROOT = "/work/work1/xiaowei/ota_jobs/a17-20261225-1921-t1057"
EVIDENCE_OUT_DIR = EVIDENCE_JOB_ROOT + "/out"
DOWNGRADE_JOB_ROOT = "/work/work1/xiaowei/ota_jobs/a17-downgrade-20261225-200326"
WIPE_OUT_DIR = DOWNGRADE_JOB_ROOT + "/downgrade_wipe/out"
KEEP_OUT_DIR = DOWNGRADE_JOB_ROOT + "/downgrade_keep/out"
OTA_JOBS_ROOT = "/work/work1/xiaowei/ota_jobs"
FRESH_OUT_DIR = OTA_JOBS_ROOT + "/integration-fake-a17-v3/out"
FRESH_FULL_OUTPUT = FRESH_OUT_DIR + "/full_T1057_V02_20261205.zip"
FRESH_DIFF_OUTPUT = FRESH_OUT_DIR + "/diff_T1057_V01toV02.zip"
FRESH_WIPE_OUTPUT = FRESH_OUT_DIR + "/downgrade_wipe_T1057_V02toV01.zip"
FRESH_KEEP_OUTPUT = FRESH_OUT_DIR + "/downgrade_keep_T1057_V02toV01.zip"

TOOL_SHA = "cc775e37c07c57f9f33bb5dced6a43b10ff8ee7e5bdb23d8fbbc440d698f53ca"
BASE_SHA = "af5125f993599871fd93441458f5a94c7584a929b1591af4e8bb86082abb1062"
TARGET_SHA = "9937ee4fdd725ccdeed473d3eec74797278daa2d96dc5e90b7965e5fee8d121f"
FULL_SHA = "adc07c3a8ee44354333934133598caa8bc285a855520b2abf98614a11c6c9965"
DIFF_SHA = "1fa7b66e1a2f5f2958a42ebf0f213cc106fb286118d48e0f5fa8f23deefca2b7"
WIPE_SHA = "a4ce8952952fa84c1da8e96ed7c7bdffaa470a92606e44edfaa982a9d010f5b0"
KEEP_SHA = "c2f7a9579b9eeb9b9fa2d9c2ac6d040ff9fa9976d18043406887b8bdefde3523"
OTACERT_SHA256 = "0ec634d05b04ac103e1b7b13513c4949408f4b2fb669a1297a8ff90b1084e614"
OTACERT_DER_SHA1 = "bb098cb8050307eabb51b0557f4ccd22f80453bc"
A16_CERT_SHA256 = "c8be8fc1c5e1503fcd28306d21f7f1ff6e4ae4f27b35af2d098fb0cbe870d025"
A16_CERT_DER_SHA1 = "6ef5a4717a684ce36b13fd46e0422b3f82ea813d"
A16_SPKI_SHA256 = "1ae8707acfa9eb277b9c20cdabd3b1937fce5dce3084e8d4c24779db5b301fab"
SPKI_SHA256 = "cdc3a3fa84e8f8b559dc2ea66bccc2c7855ef3e922cf1f29d528dae94f52b5af"


class A17EvidenceFactProbe:
    """Only returns facts recorded in the sanitized M0 A17 handoffs; no host/remote access."""

    def __init__(self) -> None:
        self.directories = {
            SOURCE_PROJECT,
            KEY_DIR,
            TOOLS_DIR,
            OTA_JOBS_ROOT,
            EVIDENCE_JOB_ROOT,
            EVIDENCE_OUT_DIR,
            DOWNGRADE_JOB_ROOT,
            WIPE_OUT_DIR,
            KEEP_OUT_DIR,
        }
        self.files = {
            TOOL: (TOOL_SHA, 8730, 0o755),
            BASE_PAC: (BASE_SHA, 5_919_933_527, 0o744),
            TARGET_PAC: (TARGET_SHA, 5_926_245_463, 0o764),
            EVIDENCE_OUT_DIR + "/full_T1057_V02_20261205.zip": (FULL_SHA, 4_032_995_401, 0o600),
            EVIDENCE_OUT_DIR + "/diff_T1057_V01toV02.zip": (DIFF_SHA, 102_348_959, 0o600),
            WIPE_OUT_DIR + "/downgrade_wipe_T1057_V02toV01.zip": (WIPE_SHA, 96_316_004, 0o600),
            KEEP_OUT_DIR + "/downgrade_keep_T1057_V02toV01.zip": (KEEP_SHA, 96_315_977, 0o600),
        }
        self.stat_calls: list[str] = []
        self.access_calls: list[tuple[str, int]] = []
        self.hash_calls: list[str] = []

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
        if path in {EVIDENCE_JOB_ROOT, DOWNGRADE_JOB_ROOT} and mode & os.W_OK:
            return False
        return path in self.directories or path in self.files

    def disk_usage(self, path: str) -> Any:
        return SimpleNamespace(total=3_601_624_899_584, used=2_924_882_001_920, free=676_726_120_448)

    def sha256(self, path: str) -> str:
        self.hash_calls.append(path)
        if path not in self.files:
            raise OSError(f"no evidence hash for {path}")
        return self.files[path][0]


class RealA17ProfileTests(unittest.TestCase):
    def setUp(self) -> None:
        self.profile = load_profile(A17_PROFILE_PATH)
        self.raw = json.loads(A17_PROFILE_PATH.read_text(encoding="utf-8"))

    def request(self, operation: Operation, *, output_dir: str | None = FRESH_OUT_DIR) -> PackageRequest:
        if operation is Operation.FULL:
            inputs = {"target_package": TARGET_PAC}
        elif operation is Operation.UPGRADE_DELTA:
            inputs = {"base_package": BASE_PAC, "target_package": TARGET_PAC}
        else:
            # Downgrade is V02 (newer/base) -> V01 (older/target).
            inputs = {"base_package": TARGET_PAC, "target_package": BASE_PAC}
        return PackageRequest(profile=self.profile, operation=operation, inputs=inputs, output_dir=output_dir)

    def test_a17_profile_matches_c884_handoff_with_four_verified_operations(self) -> None:
        profile = self.profile
        self.assertEqual(profile.schema_version, 2)
        self.assertEqual(profile.profile_id, "a17-t1057")
        self.assertEqual(profile.platform, "sprd")
        self.assertEqual(profile.android_major, 17)
        self.assertEqual(profile.soc, "sharkl5pro")
        self.assertEqual(profile.source_project, SOURCE_PROJECT)
        self.assertIsNone(profile.sys_dir)
        self.assertIsNone(profile.out_dir)
        self.assertEqual(profile.lunch, "ums512_full_64only_k618-rr-userdebug-gms")
        self.assertEqual(profile.key_dir, KEY_DIR)
        self.assertIsNone(profile.jobs)
        self.assertIsNone(profile.min_free_bytes)
        self.assertIsNone(profile.tools_archive)
        self.assertTrue(profile.verified)
        self.assertEqual(
            profile.supported_operations,
            (
                Operation.FULL,
                Operation.UPGRADE_DELTA,
                Operation.DOWNGRADE_WIPE,
                Operation.DOWNGRADE_KEEP,
            ),
        )
        self.assertEqual(profile.blocked_operations, {})
        self.assertEqual(profile.signing_certificate_fingerprint, OTACERT_SHA256)
        self.assertEqual(len(profile.signing_certificate_fingerprint), 64)
        self.assertEqual(profile.signing_certificate_fingerprint_algorithm, "x509_der_sha256")
        self.assertEqual(profile.signing_certificate_der_sha1, OTACERT_DER_SHA1)
        self.assertEqual(profile.signing_public_key_spki_sha256, SPKI_SHA256)
        self.assertEqual(profile.toolchain.source_kind, "prebuilt_directory")
        self.assertEqual(profile.toolchain.executable.sha256, TOOL_SHA)
        self.assertEqual(
            profile.toolchain.outputs,
            {
                Operation.FULL: "{out_dir}/full_T1057_V02_20261205.zip",
                Operation.UPGRADE_DELTA: "{out_dir}/diff_T1057_V01toV02.zip",
                Operation.DOWNGRADE_WIPE: "{out_dir}/downgrade_wipe_T1057_V02toV01.zip",
                Operation.DOWNGRADE_KEEP: "{out_dir}/downgrade_keep_T1057_V02toV01.zip",
            },
        )
        self.assertEqual(
            profile.toolchain.supporting_tools["delta_generator"].sha256,
            "57795eada654ef666792842b123f4223a5c47a69ca969457ff56542c8df83708",
        )
        self.assertEqual(
            profile.toolchain.supporting_tools["target_files_from_pac"].sha256,
            "d43d09b5e92f83d8e7a367df2144d2b4447b9d0122c2d59a698d0c49ed5901cc",
        )
        self.assertEqual(len(profile.toolchain.supporting_tools), 6)
        self.assertEqual(profile.evidence["commit"], "7b861f7a526e3c4d338906ec9be5632c5b1705b7")
        self.assertEqual(profile.evidence["handoff_json_sha256"], "5929894132e02a8fb44025e5e393bfb6af92b1b884033cce0d3bceb499e87193")
        self.assertIn("docs/evidence/2026-12-25-a17-profile-hash-erratum.md", profile.evidence["supporting_documents"])
        self.assertEqual(profile.evidence["immutable_evidence_job_roots"], [EVIDENCE_JOB_ROOT, DOWNGRADE_JOB_ROOT])
        for operation in Operation:
            status = profile.evidence["operation_status"][operation.value]
            self.assertEqual(status["status"], "verified")
            self.assertTrue(status["evidence"])
            self.assertEqual(status["blockers"], [])
        unverified = {item["field"]: item["status"] for item in profile.evidence["unverified_fields"]}
        for field in (
            "sys_dir",
            "out_dir",
            "jobs",
            "min_free_bytes",
            "device_flash_or_install",
            "device_wipe_keep_behavior",
            "runtime.python311",
            "signature_verifier.historical_cwd_env",
        ):
            self.assertEqual(unverified[field], "unverified")
        self.assertNotIn("toolchain.supporting_tools.delta_generator.sha256", unverified)
        self.assertEqual(unverified["lunch"], "observed_only")
        self.assertEqual(unverified["source_project"], "observed_only")
        self.assertEqual(profile.project_facts["target_product"], "T1057")
        self.assertEqual(profile.project_facts["package_build_type"], "user")
        self.assertEqual(profile.project_facts["build_variant"], "userdebug")
        risks = " ".join(profile.evidence["residual_blockers"])
        for marker in (
            "PAC_BUILD_VARIANT_DIFF",
            "SOURCE_LUNCH_MAKE_NOT_EXECUTED",
            "DEVICE_FLASH_INSTALL_UNVERIFIED",
            "DEVICE_WIPE_KEEP_BEHAVIOR_UNVERIFIED",
            "EVIDENCE_OUTPUT_IMMUTABLE",
            "REFERENCE_DIFF_BYTES_DIFFER",
            "PYTHON_311_RUNTIME_UNAVAILABLE",
            "SIGNATURE_VERIFIER_CONTEXT_RETROACTIVE",
        ):
            self.assertIn(marker, risks)
        self.assertNotIn("CERT_FINGERPRINT_LABEL_DISCREPANCY", risks)
        self.assertNotIn("M0_PROFILE_HANDOFF_HASH_DISCREPANCY", risks)
        self.assertNotIn("DELTA_GENERATOR_HASH_UNVERIFIED", risks)

    def test_a17_signature_verifier_contract_is_embedded_without_key_material(self) -> None:
        profile = self.profile
        verifier = profile.signature_verifier
        self.assertIsNotNone(verifier)
        assert verifier is not None
        self.assertEqual(verifier["contract_sha256"], "85602af176b0997bd0ab02b090201e1e10489c3142177ca225a9907f6410aa4d")
        self.assertEqual(verifier["binary_basename"], "check_ota_package_signature")
        self.assertEqual(verifier["archive_entry"], "bin/check_ota_package_signature")
        self.assertEqual(verifier["binary_sha256"], "91a3b81abfe2702d9a938613d833fdbb7caadcaf4b3b0c039653e1d391b8d893")
        self.assertEqual(verifier["binary_size_bytes"], 24_719_502)
        self.assertEqual(verifier["source_archive_size_bytes"], 744_032_684)
        self.assertEqual(verifier["mode"], "0700")
        self.assertEqual(
            verifier["argv_template"],
            [
                "{job_root}/verifier/check_ota_package_signature",
                "{public_certificate_path}",
                "{ota_archive_path}",
            ],
        )
        self.assertEqual(
            verifier["required_markers"],
            ["^Whole package signature VERIFIED$", "^Payload signatures VERIFIED$"],
        )
        self.assertEqual(verifier["optional_digest_pattern"], "^Digest: ([0-9a-f]{64})$")
        text = A17_PROFILE_PATH.read_text(encoding="utf-8")
        self.assertNotIn("BEGIN PRIVATE KEY", text)
        self.assertNotIn("BEGIN CERTIFICATE", text)
        self.assertNotIn("releasekey.pk8", text)
        self.assertNotIn("releasekey.x509.pem", text)
        code, envelope, _ = run_cli(["profile", "validate", "--profile", str(A17_PROFILE_PATH)])
        self.assertEqual(code, 0, envelope)
        self.assertEqual(
            envelope["data"]["supported_operations"],
            ["full", "upgrade_delta", "downgrade_wipe", "downgrade_keep"],
        )

    def test_fresh_output_dir_and_evidence_fact_probe_plan_all_four_a17_operations(self) -> None:
        resolved = resolve_profile_for_output(self.profile, FRESH_OUT_DIR)
        self.assertEqual(resolved.out_dir, FRESH_OUT_DIR)
        self.assertEqual(resolved.toolchain.outputs[Operation.DOWNGRADE_WIPE], FRESH_WIPE_OUTPUT)
        self.assertEqual(resolved.toolchain.outputs[Operation.DOWNGRADE_KEEP], FRESH_KEEP_OUTPUT)
        for candidate in (
            None,
            EVIDENCE_JOB_ROOT,
            EVIDENCE_OUT_DIR,
            DOWNGRADE_JOB_ROOT,
            WIPE_OUT_DIR,
            KEEP_OUT_DIR,
            OTA_JOBS_ROOT,
            "/tmp/outside",
            KEY_DIR,
            TOOLS_DIR,
        ):
            with self.subTest(rejected=candidate):
                with self.assertRaises(ValueError):
                    resolve_profile_for_output(self.profile, candidate)

        common = [TOOL, "-p", "sharkl5pro", "-k", KEY_DIR + "/releasekey"]
        expected_argvs = {
            Operation.FULL: common + ["-t", TARGET_PAC, FRESH_FULL_OUTPUT],
            Operation.UPGRADE_DELTA: common + ["-b", BASE_PAC, "-t", TARGET_PAC, FRESH_DIFF_OUTPUT],
            Operation.DOWNGRADE_WIPE: common + ["-d", "-b", TARGET_PAC, "-t", BASE_PAC, FRESH_WIPE_OUTPUT],
            Operation.DOWNGRADE_KEEP: common + ["-o", "-b", TARGET_PAC, "-t", BASE_PAC, FRESH_KEEP_OUTPUT],
        }
        expected_outputs = {
            Operation.FULL: FRESH_FULL_OUTPUT,
            Operation.UPGRADE_DELTA: FRESH_DIFF_OUTPUT,
            Operation.DOWNGRADE_WIPE: FRESH_WIPE_OUTPUT,
            Operation.DOWNGRADE_KEEP: FRESH_KEEP_OUTPUT,
        }
        for operation in Operation:
            with self.subTest(operation=operation.value):
                request = self.request(operation)
                probe = A17EvidenceFactProbe()
                report = run_preflight(request, probe=probe)
                self.assertTrue(report.ok, report.failed_required_ids)
                codes = {check.check_id: check.code for check in report.checks}
                self.assertEqual(codes["toolchain.source_kind"], "PREBUILT_DIRECTORY_SOURCE")
                self.assertEqual(codes["sys_dir.directory"], "FIELD_UNVERIFIED")
                self.assertEqual(codes["disk.minimum"], "MIN_FREE_UNVERIFIED")
                self.assertEqual(codes["output.path"], "OUTPUT_NEW")
                plan = build_job_plan(request, report)
                self.assertEqual(plan.argv, tuple(expected_argvs[operation]))
                self.assertEqual(plan.cwd, TOOLS_DIR)
                self.assertEqual(plan.output_path, expected_outputs[operation])
                self.assertEqual(plan.destructive, operation is Operation.DOWNGRADE_WIPE)
                self.assertEqual(plan.to_dict()["confirmation_required"], operation is Operation.DOWNGRADE_WIPE)
                self.assertEqual(plan.tool_sha256, TOOL_SHA)
                self.assertEqual(plan.write_dirs, (FRESH_OUT_DIR,))
                self.assertEqual(plan.to_dict()["profile_schema_version"], 2)
                self.assertEqual(plan.to_dict()["toolchain_version"], 2)
                self.assertEqual(plan.to_dict()["toolchain_source_kind"], "prebuilt_directory")
                if operation is Operation.DOWNGRADE_WIPE:
                    self.assertEqual(plan.to_dict()["input_hashes"]["base_package"], TARGET_SHA)
                    self.assertEqual(plan.to_dict()["input_hashes"]["target_package"], BASE_SHA)
                elif operation is Operation.DOWNGRADE_KEEP:
                    self.assertEqual(plan.to_dict()["input_hashes"]["base_package"], TARGET_SHA)
                    self.assertEqual(plan.to_dict()["input_hashes"]["target_package"], BASE_SHA)
                self.assertNotIn(EVIDENCE_OUT_DIR, plan.output_path)
                self.assertNotIn(DOWNGRADE_JOB_ROOT, plan.output_path)
                self.assertIn(KEY_DIR, probe.stat_calls)
                child_key_calls = [path for path in probe.stat_calls + probe.hash_calls if path.startswith(KEY_DIR + "/")]
                self.assertEqual(child_key_calls, [])

    def test_no_fresh_out_dir_fails_closed_for_a17_operations(self) -> None:
        for operation in Operation:
            with self.subTest(operation=operation.value):
                report = run_preflight(self.request(operation, output_dir=None), probe=A17EvidenceFactProbe())
                self.assertFalse(report.ok)
                check = next(item for item in report.checks if item.check_id == "out_dir.authorized")
                self.assertEqual(check.code, "OUT_DIR_UNVERIFIED")
                with self.assertRaises(PreflightFailedError):
                    plan_package(self.request(operation, output_dir=None), probe=A17EvidenceFactProbe())

    def test_fingerprint_algorithm_and_a16_scope_are_not_relaxed(self) -> None:
        a16 = load_profile(A16_PROFILE_PATH)
        self.assertEqual(a16.supported_operations, (Operation.FULL, Operation.UPGRADE_DELTA))
        self.assertEqual(set(a16.blocked_operations), {Operation.DOWNGRADE_WIPE, Operation.DOWNGRADE_KEEP})
        self.assertEqual(len(a16.signing_certificate_fingerprint), 64)
        self.assertEqual(a16.signing_certificate_fingerprint, A16_CERT_SHA256)
        self.assertEqual(a16.signing_certificate_fingerprint_algorithm, "x509_der_sha256")
        self.assertEqual(a16.signing_certificate_der_sha1, A16_CERT_DER_SHA1)
        self.assertEqual(a16.signing_public_key_spki_sha256, A16_SPKI_SHA256)

        data = copy.deepcopy(self.raw)
        data["signing_certificate_fingerprint_algorithm"] = "x509_der_sha1"
        with self.assertRaises(ProfileValidationError) as context:
            validate_profile_data(data)
        self.assertIn("SCHEMA_FINGERPRINT_ALGORITHM_MISMATCH", {i["code"] for i in context.exception.issues})

        data = copy.deepcopy(self.raw)
        data.pop("signing_certificate_fingerprint_algorithm")
        omitted = validate_profile_data(data)
        self.assertEqual(len(omitted.signing_certificate_fingerprint), 64)
        self.assertIsNone(omitted.signing_certificate_fingerprint_algorithm)
        self.assertEqual(omitted.signing_certificate_der_sha1, OTACERT_DER_SHA1)

    def test_strict_schema_rejects_missing_outputs_tampered_verifier_and_bad_supporting_paths(self) -> None:
        data = copy.deepcopy(self.raw)
        data["evidence"]["unverified_fields"] = [
            item for item in data["evidence"]["unverified_fields"] if item["field"] != "out_dir"
        ]
        with self.assertRaises(ProfileValidationError) as context:
            validate_profile_data(data)
        self.assertIn("SCHEMA_UNVERIFIED_FIELD_NOT_DECLARED", {i["code"] for i in context.exception.issues})

        data = copy.deepcopy(self.raw)
        del data["toolchain"]["outputs"]["downgrade_keep"]
        with self.assertRaises(ProfileValidationError) as context:
            validate_profile_data(data)
        self.assertIn("SCHEMA_MISSING_FIELD", {i["code"] for i in context.exception.issues})

        data = copy.deepcopy(self.raw)
        data["signature_verifier"]["required_markers"] = ["VERIFIED"]
        with self.assertRaises(ProfileValidationError) as context:
            validate_profile_data(data)
        self.assertIn("SCHEMA_SIGNATURE_MARKERS_UNVERIFIED", {i["code"] for i in context.exception.issues})

        data = copy.deepcopy(self.raw)
        data["signature_verifier"]["argv_template"] = [
            "{job_root}/verifier/check_ota_package_signature",
            "{ota_archive_path}",
            "{public_certificate_path}",
        ]
        with self.assertRaises(ProfileValidationError) as context:
            validate_profile_data(data)
        self.assertIn("SCHEMA_SIGNATURE_ARGV_UNVERIFIED", {i["code"] for i in context.exception.issues})

        data = copy.deepcopy(self.raw)
        data["toolchain"]["supporting_tools"]["delta_generator"]["relative_path"] = "../escape"
        with self.assertRaises(ProfileValidationError) as context:
            validate_profile_data(data)
        self.assertIn("SCHEMA_INVALID_PATH", {i["code"] for i in context.exception.issues})

    def test_a17_real_profile_local_fake_run_all_four_operations_and_wipe_confirmation(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="otatool-a17-v3-fake-run-")
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        cache = ContentAddressedToolchainStore(root / "cache")
        snapshot = cache.import_files(
            toolchain_id="fake-a17-v3-integration",
            toolchain_version=1,
            executable_path="bin/fake_tool.py",
            files={"bin/fake_tool.py": FAKE_TOOL_SOURCE},
        )
        runner = VirtualFakeRunner()
        publisher = VirtualPublisher()
        jobs_root = root / "jobs"
        engine = JobEngine(
            jobs_root=jobs_root,
            toolchain_store=cache,
            key_injector=FakeKeyInjector(),
            runner=runner,
            validator=FakeArtifactValidator(),
            publisher=publisher,
        )
        expected = {
            Operation.FULL: FRESH_FULL_OUTPUT,
            Operation.UPGRADE_DELTA: FRESH_DIFF_OUTPUT,
            Operation.DOWNGRADE_WIPE: FRESH_WIPE_OUTPUT,
            Operation.DOWNGRADE_KEEP: FRESH_KEEP_OUTPUT,
        }
        with self.assertRaises(ConfirmationRequiredError) as denied:
            engine.execute(
                self.request(Operation.DOWNGRADE_WIPE),
                snapshot,
                timeout_seconds=15,
                job_id="a17-wipe-without-token",
                probe=A17EvidenceFactProbe(),
            )
        self.assertEqual(denied.exception.exit_code, ExitCode.CONFIRMATION_REQUIRED)
        self.assertFalse((jobs_root / "a17-wipe-without-token").exists())

        for index, operation in enumerate(Operation, start=1):
            with self.subTest(operation=operation.value):
                job_id = f"a17-fake-{index}"
                confirmation = (
                    ExecutionConfirmation(
                        token=DOWNGRADE_WIPE_CONFIRMATION_TOKEN,
                        method="a17-integration-test",
                    )
                    if operation is Operation.DOWNGRADE_WIPE
                    else None
                )
                manifest = engine.execute(
                    self.request(operation),
                    snapshot,
                    confirmation=confirmation,
                    timeout_seconds=15,
                    job_id=job_id,
                    probe=A17EvidenceFactProbe(),
                )
                self.assertEqual(manifest.state.value, "SUCCEEDED", manifest.to_dict())
                self.assertEqual(manifest.operation, operation)
                self.assertEqual(manifest.output_path, expected[operation])
                self.assertEqual(manifest.cleanup.status.value, "complete")
                self.assertEqual(manifest.exit_code, ExitCode.SUCCESS)
                self.assertEqual(manifest.confirmation["required"], operation is Operation.DOWNGRADE_WIPE)
                if operation is Operation.DOWNGRADE_WIPE:
                    self.assertTrue(manifest.confirmation["provided"])
                    self.assertNotIn(DOWNGRADE_WIPE_CONFIRMATION_TOKEN, manifest.confirmation)
                self.assertEqual(runner.last_spec.env["OTATOOL_JOB_ID"], job_id)
                self.assertEqual(runner.last_spec.env["OTATOOL_OPERATION"], operation.value)
                self.assertEqual(runner.last_spec.cwd, str(jobs_root / job_id / "toolchain"))
                self.assertEqual(publisher.calls[-1][1], expected[operation])
                self.assertNotIn(EVIDENCE_OUT_DIR, publisher.calls[-1][1])
                self.assertNotIn(DOWNGRADE_JOB_ROOT, publisher.calls[-1][1])
                plan_data = json.loads((jobs_root / job_id / "plan.json").read_text(encoding="utf-8"))
                self.assertEqual(plan_data["profile_schema_version"], 2)
                self.assertEqual(plan_data["profile_id"], "a17-t1057")
                self.assertEqual(plan_data["operation"], operation.value)
                self.assertEqual(plan_data["destructive"], operation is Operation.DOWNGRADE_WIPE)
                self.assertEqual(plan_data["argv"][0], TOOL)
                self.assertEqual(plan_data["cwd"], TOOLS_DIR)
                self.assertEqual(plan_data["output_path"], expected[operation])
                manifest_text = (jobs_root / job_id / "manifest.json").read_text(encoding="utf-8")
                self.assertNotIn("FAKE-PRIVATE-KEY-MATERIAL", manifest_text)
                runtime = json.loads(manifest_text)["runtime"]
                self.assertEqual(runtime["cwd"], str(jobs_root / job_id / "toolchain"))
                self.assertEqual(runtime["profile_plan_cwd"], TOOLS_DIR)
                self.assertEqual(runtime["work_dir"], str(jobs_root / job_id / "work"))
                for transient in ("toolchain", "private", "work", "staging", "verifier", "cancel.requested"):
                    self.assertFalse(os.path.lexists(str(jobs_root / job_id / transient)))
        for cache_file in cache.root.rglob("*"):
            if cache_file.is_file():
                self.assertNotIn(b"FAKE-PRIVATE-KEY-MATERIAL", cache_file.read_bytes())


if __name__ == "__main__":
    unittest.main()
