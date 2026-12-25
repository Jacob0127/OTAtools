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
from otatool.errors import PreflightFailedError, ProfileValidationError
from otatool.models import Operation, PackageRequest
from otatool.keys import FakeKeyInjector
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
OTA_JOBS_ROOT = "/work/work1/xiaowei/ota_jobs"
FRESH_OUT_DIR = OTA_JOBS_ROOT + "/integration-fake-a17-plan/out"
FRESH_FULL_OUTPUT = FRESH_OUT_DIR + "/full_T1057_V02_20261205.zip"
FRESH_DIFF_OUTPUT = FRESH_OUT_DIR + "/diff_T1057_V01toV02.zip"

TOOL_SHA = "cc775e37c07c57f9f33bb5dced6a43b10ff8ee7e5bdb23d8fbbc440d698f53ca"
BASE_SHA = "af5125f993599871fd93441458f5a94c7584a929b1591af4e8bb86082abb1062"
TARGET_SHA = "9937ee4fdd725ccdeed473d3eec74797278daa2d96dc5e90b7965e5fee8d121f"
FULL_SHA = "adc07c3a8ee44354333934133598caa8bc285a855520b2abf98614a11c6c9965"
DIFF_SHA = "1fa7b66e1a2f5f2958a42ebf0f213cc106fb286118d48e0f5fa8f23deefca2b7"
OTACERT_SHA1 = "0ec634d05b04ac103e1b7b13513c4949408f4b2f"
SPKI_SHA256 = "cdc3a3fa84e8f8b559dc2ea66bccc2c7855ef3e922cf1f29d528dae94f52b5af"


class A17EvidenceFactProbe:
    """Only returns facts recorded in the sanitized A17 handoff; no host/remote access."""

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
            TOOL: (TOOL_SHA, 8730, 0o755),
            BASE_PAC: (BASE_SHA, 5_919_933_527, 0o744),
            TARGET_PAC: (TARGET_SHA, 5_926_245_463, 0o764),
            EVIDENCE_OUT_DIR + "/full_T1057_V02_20261205.zip": (FULL_SHA, 4_032_995_401, 0o600),
            EVIDENCE_OUT_DIR + "/diff_T1057_V01toV02.zip": (DIFF_SHA, 102_348_959, 0o600),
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
        if path == EVIDENCE_JOB_ROOT and mode & os.W_OK:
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
        inputs = {"target_package": TARGET_PAC}
        if operation is not Operation.FULL:
            inputs["base_package"] = BASE_PAC
        return PackageRequest(profile=self.profile, operation=operation, inputs=inputs, output_dir=output_dir)

    def test_a17_profile_matches_m0_handoff_with_explicit_fingerprint_algorithms(self) -> None:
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
        self.assertEqual(profile.supported_operations, (Operation.FULL, Operation.UPGRADE_DELTA))
        self.assertEqual(set(profile.blocked_operations), {Operation.DOWNGRADE_WIPE, Operation.DOWNGRADE_KEEP})
        self.assertEqual(profile.signing_certificate_fingerprint, OTACERT_SHA1)
        self.assertEqual(len(profile.signing_certificate_fingerprint), 40)
        self.assertEqual(profile.signing_certificate_fingerprint_algorithm, "x509_der_sha1")
        self.assertEqual(profile.signing_public_key_spki_sha256, SPKI_SHA256)
        self.assertEqual(profile.toolchain.toolchain_version, 2)
        self.assertEqual(profile.toolchain.source_kind, "prebuilt_directory")
        self.assertEqual(profile.toolchain.tools_dir, TOOLS_DIR)
        self.assertEqual(profile.toolchain.executable.path, TOOL)
        self.assertEqual(profile.toolchain.executable.sha256, TOOL_SHA)
        self.assertEqual(profile.toolchain.cwd, TOOLS_DIR)
        self.assertEqual(profile.toolchain.outputs[Operation.FULL], "{out_dir}/full_T1057_V02_20261205.zip")
        self.assertEqual(profile.toolchain.outputs[Operation.UPGRADE_DELTA], "{out_dir}/diff_T1057_V01toV02.zip")
        self.assertEqual(profile.evidence["commit"], "a2802f3e442bdc22d06a9dbbd1fc002730fc7cb5")
        self.assertEqual(profile.evidence["document"], "docs/profiles/a17_t1057_verified.json")
        self.assertEqual(profile.evidence["handoff_json_sha256"], "794f4f863fa773e98edcc5800c54726591d0a8b73e669f7b542870dd13169a21")
        self.assertEqual(profile.evidence["evidence_job_root"], EVIDENCE_JOB_ROOT)
        self.assertEqual(profile.evidence["evidence_output_dir"], EVIDENCE_OUT_DIR)
        self.assertEqual(profile.evidence["operation_status"]["full"]["status"], "verified")
        self.assertEqual(profile.evidence["operation_status"]["upgrade_delta"]["status"], "verified")
        self.assertEqual(profile.evidence["operation_status"]["downgrade_wipe"]["status"], "blocked")
        self.assertEqual(profile.evidence["operation_status"]["downgrade_keep"]["status"], "blocked")
        unverified = {item["field"]: item["status"] for item in profile.evidence["unverified_fields"]}
        for field in ("sys_dir", "out_dir", "jobs", "min_free_bytes", "toolchain.supporting_tools.delta_generator.sha256", "device_flash_or_install"):
            self.assertEqual(unverified[field], "unverified")
        self.assertEqual(unverified["lunch"], "observed_only")
        self.assertEqual(unverified["source_project"], "observed_only")
        self.assertEqual(profile.project_facts["target_product"], "T1057")
        self.assertEqual(profile.project_facts["product_model"], "iPlay80")
        self.assertEqual(profile.project_facts["brand"], "ALLDOCUBE")
        self.assertEqual(profile.project_facts["build_variant"], "userdebug")
        self.assertEqual(profile.project_facts["package_build_type"], "user")
        self.assertEqual(profile.project_facts["package_build_flavor"], "ussi_arm64_full_64only-user")
        risks = " ".join(profile.evidence["residual_blockers"])
        for marker in ("PAC_BUILD_VARIANT_DIFF", "SOURCE_LUNCH_MAKE_NOT_EXECUTED", "DEVICE_INSTALL_UNVERIFIED", "REFERENCE_DIFF_BYTES_DIFFER", "DELTA_GENERATOR_HASH_UNVERIFIED"):
            self.assertIn(marker, risks)

    def test_a17_profile_contains_no_key_material_and_cli_validate_succeeds(self) -> None:
        text = A17_PROFILE_PATH.read_text(encoding="utf-8")
        self.assertNotIn("BEGIN PRIVATE KEY", text)
        self.assertNotIn("BEGIN CERTIFICATE", text)
        self.assertNotIn("releasekey.pk8", text)
        self.assertNotIn("releasekey.x509.pem", text)
        code, envelope, _ = run_cli(["profile", "validate", "--profile", str(A17_PROFILE_PATH)])
        self.assertEqual(code, 0, envelope)
        self.assertTrue(envelope["data"]["verified"])
        self.assertEqual(envelope["data"]["signing_certificate_fingerprint_algorithm"], "x509_der_sha1")

    def test_fresh_output_dir_and_evidence_fact_probe_plan_a17_full_and_upgrade(self) -> None:
        resolved = resolve_profile_for_output(self.profile, FRESH_OUT_DIR)
        self.assertEqual(resolved.out_dir, FRESH_OUT_DIR)
        self.assertEqual(resolved.toolchain.outputs[Operation.FULL], FRESH_FULL_OUTPUT)
        self.assertEqual(resolved.toolchain.outputs[Operation.UPGRADE_DELTA], FRESH_DIFF_OUTPUT)
        for candidate in (None, EVIDENCE_JOB_ROOT, EVIDENCE_OUT_DIR, OTA_JOBS_ROOT, "/tmp/outside", KEY_DIR, TOOLS_DIR):
            with self.subTest(rejected=candidate):
                with self.assertRaises(ValueError):
                    resolve_profile_for_output(self.profile, candidate)

        for operation in (Operation.FULL, Operation.UPGRADE_DELTA):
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
                common = [TOOL, "-p", "sharkl5pro", "-k", KEY_DIR + "/releasekey"]
                expected_argv = (
                    common + ["-t", TARGET_PAC, FRESH_FULL_OUTPUT]
                    if operation is Operation.FULL
                    else common + ["-b", BASE_PAC, "-t", TARGET_PAC, FRESH_DIFF_OUTPUT]
                )
                self.assertEqual(plan.argv, tuple(expected_argv))
                self.assertEqual(plan.cwd, TOOLS_DIR)
                self.assertEqual(plan.output_path, FRESH_FULL_OUTPUT if operation is Operation.FULL else FRESH_DIFF_OUTPUT)
                self.assertEqual(plan.tool_sha256, TOOL_SHA)
                self.assertEqual(plan.write_dirs, (FRESH_OUT_DIR,))
                self.assertEqual(plan.to_dict()["profile_schema_version"], 2)
                self.assertEqual(plan.to_dict()["toolchain_version"], 2)
                self.assertEqual(plan.to_dict()["toolchain_source_kind"], "prebuilt_directory")
                self.assertEqual(plan.to_dict()["input_hashes"]["target_package"], TARGET_SHA)
                if operation is Operation.UPGRADE_DELTA:
                    self.assertEqual(plan.to_dict()["input_hashes"]["base_package"], BASE_SHA)
                self.assertNotIn(EVIDENCE_OUT_DIR, plan.output_path)
                self.assertIn(KEY_DIR, probe.stat_calls)
                child_key_calls = [path for path in probe.stat_calls + probe.hash_calls if path.startswith(KEY_DIR + "/")]
                self.assertEqual(child_key_calls, [])

    def test_a17_downgrades_are_blocked_and_no_fresh_out_dir_fails_closed(self) -> None:
        for operation in (Operation.DOWNGRADE_WIPE, Operation.DOWNGRADE_KEEP):
            request = self.request(operation)
            report = run_preflight(request, probe=A17EvidenceFactProbe())
            self.assertFalse(report.ok)
            blocked = next(check for check in report.checks if check.check_id == "operation.supported")
            self.assertEqual(blocked.code, "OPERATION_BLOCKED")
            self.assertEqual(blocked.details["blockers"], list(self.profile.blocked_operations[operation]))
            with self.assertRaises(PreflightFailedError):
                plan_package(request, probe=A17EvidenceFactProbe())

        missing_out = run_preflight(self.request(Operation.FULL, output_dir=None), probe=A17EvidenceFactProbe())
        self.assertFalse(missing_out.ok)
        check = next(item for item in missing_out.checks if item.check_id == "out_dir.authorized")
        self.assertEqual(check.code, "OUT_DIR_UNVERIFIED")

    def test_fingerprint_algorithm_must_match_length_and_a16_profile_stays_valid(self) -> None:
        a16 = load_profile(A16_PROFILE_PATH)
        self.assertEqual(len(a16.signing_certificate_fingerprint), 64)
        self.assertEqual(a16.signing_certificate_fingerprint_algorithm, None)

        def wrong_algorithm(data):
            data["signing_certificate_fingerprint_algorithm"] = "x509_der_sha256"
        data = copy.deepcopy(self.raw)
        wrong_algorithm(data)
        with self.assertRaises(ProfileValidationError) as context:
            validate_profile_data(data)
        self.assertIn("SCHEMA_FINGERPRINT_ALGORITHM_MISMATCH", {i["code"] for i in context.exception.issues})

        data = copy.deepcopy(self.raw)
        data.pop("signing_certificate_fingerprint_algorithm")
        with self.assertRaises(ProfileValidationError) as context:
            validate_profile_data(data)
        self.assertIn("SCHEMA_FINGERPRINT_ALGORITHM_MISMATCH", {i["code"] for i in context.exception.issues})

        data = copy.deepcopy(self.raw)
        data["signing_certificate_fingerprint"] = "0" * 64
        data["signing_certificate_fingerprint_algorithm"] = "x509_der_sha256"
        validate_profile_data(data)

    def test_a17_schema_still_rejects_null_fields_without_declarations_and_guessed_downgrades(self) -> None:
        data = copy.deepcopy(self.raw)
        data["evidence"]["unverified_fields"] = [
            item for item in data["evidence"]["unverified_fields"] if item["field"] != "out_dir"
        ]
        with self.assertRaises(ProfileValidationError) as context:
            validate_profile_data(data)
        self.assertIn("SCHEMA_UNVERIFIED_FIELD_NOT_DECLARED", {i["code"] for i in context.exception.issues})

        data = copy.deepcopy(self.raw)
        data["toolchain"]["outputs"]["downgrade_wipe"] = "{out_dir}/guessed.zip"
        with self.assertRaises(ProfileValidationError) as context:
            validate_profile_data(data)
        self.assertIn("SCHEMA_UNKNOWN_OUTPUT_OPERATION", {i["code"] for i in context.exception.issues})

    def test_a17_real_profile_local_fake_run_uses_v2_fields_without_writing_evidence_paths(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="otatool-a17-fake-run-")
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        cache = ContentAddressedToolchainStore(root / "cache")
        snapshot = cache.import_files(
            toolchain_id="fake-a17-integration",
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
        expected = {Operation.FULL: FRESH_FULL_OUTPUT, Operation.UPGRADE_DELTA: FRESH_DIFF_OUTPUT}
        for index, operation in enumerate((Operation.FULL, Operation.UPGRADE_DELTA), start=1):
            with self.subTest(operation=operation.value):
                job_id = f"a17-fake-{index}"
                manifest = engine.execute(
                    self.request(operation),
                    snapshot,
                    timeout_seconds=15,
                    job_id=job_id,
                    probe=A17EvidenceFactProbe(),
                )
                self.assertEqual(manifest.state.value, "SUCCEEDED", manifest.to_dict())
                self.assertEqual(manifest.output_path, expected[operation])
                self.assertEqual(manifest.cleanup.status.value, "complete")
                self.assertEqual(runner.last_spec.env["OTATOOL_JOB_ID"], job_id)
                self.assertEqual(runner.last_spec.cwd, str(jobs_root / job_id / "toolchain"))
                self.assertEqual(publisher.calls[-1][1], expected[operation])
                self.assertNotIn(EVIDENCE_OUT_DIR, publisher.calls[-1][1])
                plan_data = json.loads((jobs_root / job_id / "plan.json").read_text(encoding="utf-8"))
                self.assertEqual(plan_data["profile_schema_version"], 2)
                self.assertEqual(plan_data["profile_id"], "a17-t1057")
                self.assertEqual(plan_data["toolchain_version"], 2)
                self.assertEqual(plan_data["toolchain_source_kind"], "prebuilt_directory")
                self.assertEqual(plan_data["argv"][0], TOOL)
                self.assertEqual(plan_data["cwd"], TOOLS_DIR)
                self.assertEqual(plan_data["output_path"], expected[operation])
                manifest_text = (jobs_root / job_id / "manifest.json").read_text(encoding="utf-8")
                self.assertNotIn("FAKE-PRIVATE-KEY-MATERIAL", manifest_text)
                runtime = json.loads(manifest_text)["runtime"]
                self.assertEqual(runtime["cwd"], str(jobs_root / job_id / "toolchain"))
                self.assertEqual(runtime["profile_plan_cwd"], TOOLS_DIR)
                self.assertEqual(runtime["work_dir"], str(jobs_root / job_id / "work"))
                for transient in ("toolchain", "private", "work", "staging", "cancel.requested"):
                    self.assertFalse(os.path.lexists(str(jobs_root / job_id / transient)))
        for cache_file in cache.root.rglob("*"):
            if cache_file.is_file():
                self.assertNotIn(b"FAKE-PRIVATE-KEY-MATERIAL", cache_file.read_bytes())


if __name__ == "__main__":
    unittest.main()
