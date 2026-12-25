from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
import zipfile
from dataclasses import replace
from pathlib import Path

from tests.m3_helpers import create_synthetic_ab_ota_zip, create_synthetic_prebuilt_toolchain
from tests.test_real_keys import FakeOpenSSLRunner

from otatool.errors import ExitCode
from otatool.external import CommandOutput, OpenSSLCertificateService
from otatool.gates import ExecutionConfirmation
from otatool.heartbeat import read_heartbeat
from otatool.job_store import force_rmtree
from otatool.models import DOWNGRADE_WIPE_CONFIRMATION_TOKEN, Operation, PackageRequest
from otatool.profile import validate_profile_data
from otatool.real_execution import RealExecutionDependencies, RealPackageExecutor
from otatool.runner import ExecutionResult, ProcessSpec, RunStatus

SYNTHETIC_VERIFIER_DIGEST = "ab" * 32


def synthetic_elf64_x86_64(payload: bytes) -> bytes:
    header = bytearray(64)
    header[0:4] = b"\x7fELF"
    header[4] = 2
    header[5] = 1
    header[6] = 1
    header[18:20] = (62).to_bytes(2, "little")
    return bytes(header) + payload


class A17SyntheticInnerRunner:
    """Local fake child used to exercise adapters without a real OTA tool."""

    def __init__(self, certificate_bytes: bytes) -> None:
        self.certificate_bytes = certificate_bytes
        self.specs: list[ProcessSpec] = []
        self.wrapper_texts: list[str] = []
        self.mode = "success"

    def run(self, spec: ProcessSpec) -> ExecutionResult:
        self.specs.append(spec)
        job_root = Path(spec.allowed_cwd_roots[0])
        self.wrapper_texts.append((job_root / "bin" / "mktemp").read_text(encoding="ascii"))
        heartbeat = read_heartbeat(job_root / "heartbeat.json")
        if heartbeat is None or heartbeat["job_id"] != spec.env["OTATOOL_JOB_ID"]:
            raise RuntimeError("adapter heartbeat is missing or invalid")
        if spec.on_process_start is not None:
            spec.on_process_start(os.getpid())
        if self.mode == "raise":
            raise RuntimeError("synthetic real runner child failure")
        operation = spec.env["OTATOOL_OPERATION"]
        overrides: dict[str, str | None] = {
            "pre-device": "T1057",
            "post-sdk-level": "37",
        }
        properties_overrides: dict[str, str | None] | None = None
        if operation == "full":
            overrides["post-build"] = (
                "ALLDOCUBE/iPlay80/T1057:17/CP2A.260605.016/20261205:user/release-keys"
            )
        elif operation == "upgrade_delta":
            overrides["pre-build"] = (
                "ALLDOCUBE/iPlay80/T1057:17/CP2A.260605.016/20261126:user/release-keys"
            )
            overrides["post-build"] = (
                "ALLDOCUBE/iPlay80/T1057:17/CP2A.260605.016/20261205:user/release-keys"
            )
        elif operation in ("downgrade_wipe", "downgrade_keep"):
            overrides["pre-build"] = (
                "ALLDOCUBE/iPlay80/T1057:17/CP2A.260605.016/20261205:user/release-keys"
            )
            overrides["pre-build-incremental"] = "20261205"
            overrides["post-build-incremental"] = "20261126"
            overrides["post-build"] = (
                "ALLDOCUBE/iPlay80/T1057:17/CP2A.260605.016/20261126:user/release-keys"
            )
            overrides["ota-downgrade"] = "yes"
            if operation == "downgrade_wipe":
                overrides["ota-wipe"] = "yes"
                properties_overrides = {"POWERWASH": "1"}
        create_synthetic_ab_ota_zip(
            Path(spec.argv[-1]),
            operation,
            certificate_bytes=self.certificate_bytes,
            metadata_overrides=overrides,
            properties_overrides=properties_overrides,
        )
        if spec.stdout_log:
            log_path = Path(spec.stdout_log)
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_path.write_text(f"LOCAL_SYNTHETIC_A17_M3_RUN {operation}\n", encoding="utf-8")
        if spec.stderr_log:
            log_path = Path(spec.stderr_log)
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_path.write_bytes(b"")
        return ExecutionResult(
            status={
                "success": RunStatus.SUCCEEDED,
                "timed_out": RunStatus.TIMED_OUT,
                "cancelled": RunStatus.CANCELLED,
            }[self.mode],
            argv=spec.argv,
            returncode={"success": 0, "timed_out": -9, "cancelled": -15}[self.mode],
            started_at="2026-12-25T12:00:00.000Z",
            ended_at="2026-12-25T12:00:01.000Z",
            duration_ms=1000,
            stdout_log=spec.stdout_log,
            stderr_log=spec.stderr_log,
        )


class ContractFakeCommandRunner:
    """Validates the provisioned verifier invocation and emits only contract lines."""

    def __init__(self, digest: str = SYNTHETIC_VERIFIER_DIGEST) -> None:
        self.digest = digest
        self.calls: list[dict[str, object]] = []

    def run(self, argv, *, input_bytes=None, timeout=None, cwd=None, env=None):
        if input_bytes is not None or cwd is None or env is None:
            raise RuntimeError("contract fake runner requires cwd/env and no stdin")
        job_root = Path(str(cwd))
        verifier = job_root / "verifier" / "check_ota_package_signature"
        archive = Path(str(argv[2]))
        certificate = Path(str(argv[1]))
        if tuple(str(item) for item in argv) != (str(verifier), str(certificate), str(archive)):
            raise RuntimeError("verifier argv does not match the fixed contract")
        if not verifier.is_file() or not archive.is_file() or not certificate.is_file():
            raise RuntimeError("verifier, archive or public certificate is not available at execution time")
        tool_bin = str(job_root / "toolchain" / "out" / "host" / "linux-x86" / "bin")
        if not str(env.get("PATH", "")).startswith(tool_bin + os.pathsep):
            raise RuntimeError("contract PATH does not begin with the job-private toolchain bin")
        for name, suffix in (("HOME", "home"), ("TMPDIR", "tmp"), ("TEMP", "tmp"), ("TMP", "tmp"), ("XDG_CACHE_HOME", "cache")):
            wanted = str(job_root / suffix)
            if env.get(name) != wanted:
                raise RuntimeError(f"contract {name} does not point inside the job")
        if env.get("PYTHONDONTWRITEBYTECODE") != "1":
            raise RuntimeError("missing contract bytecode guard")
        self.calls.append(
            {
                "argv": tuple(str(item) for item in argv),
                "cwd": str(cwd),
                "env": dict(env),
                "timeout": timeout,
            }
        )
        output = (
            "Whole package signature VERIFIED\n"
            "Payload signatures VERIFIED\n"
            f"Digest: {self.digest}\n"
        ).encode("ascii")
        return CommandOutput(0, output, b"")


class A17M3SyntheticIntegrationTests(unittest.TestCase):
    """Exercises A17 four-operation SHA-1/SPKI and verifier-contract flows with local fakes."""

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="otatool-a17-m3-integration-")
        self.root = Path(temporary.name).resolve()
        self.addCleanup(temporary.cleanup)
        self.addCleanup(lambda: force_rmtree(self.root) if os.path.lexists(str(self.root)) else None)
        self.authorized = self.root / "authorized"
        self.authorized.mkdir()
        self.cert_bytes = b"SYNTHETIC-A17-X509-DER-BYTES\n"
        self.private_bytes = b"SYNTHETIC-A17-PRIVATE-KEY-MUST-NEVER-LEAK\n"
        self.spki_der = b"SYNTHETIC-A17-SPKI-DER-BYTES"
        self.expected_sha256 = hashlib.sha256(self.cert_bytes).hexdigest()
        self.expected_sha1 = hashlib.sha1(self.cert_bytes).hexdigest()
        self.expected_spki = hashlib.sha256(self.spki_der).hexdigest()

        self.synthetic = create_synthetic_prebuilt_toolchain(self.authorized / "prebuilt")
        self.project = self.authorized / "project"
        self.project.mkdir()
        self.key_dir = self.authorized / "keys"
        self.key_dir.mkdir()
        (self.key_dir / "releasekey.pk8").write_bytes(self.private_bytes)
        (self.key_dir / "releasekey.x509.cert").write_bytes(self.cert_bytes)
        (self.key_dir / "releasekey.x509.pem").write_bytes(self.cert_bytes)
        self.inputs = self.authorized / "inputs"
        self.inputs.mkdir()
        self.base_pac = self.inputs / "V01_old.pac"
        self.target_pac = self.inputs / "V02_new.pac"
        self.base_pac.write_bytes(b"SYNTHETIC A17 V01 OLD PAC\n")
        self.target_pac.write_bytes(b"SYNTHETIC A17 V02 NEW PAC\n")
        self.evidence_job = self.authorized / "evidence-job"
        self.evidence_out = self.evidence_job / "out"
        self.evidence_out.mkdir(parents=True)
        self.fresh_out = self.authorized / "fresh-a17-m3-run" / "out"

        self.verifier_bytes = synthetic_elf64_x86_64(b"SYNTHETIC-ELF-X86_64-VERIFIER\n")
        self.verifier_sha256 = hashlib.sha256(self.verifier_bytes).hexdigest()
        self.verifier_archive = self.authorized / "readonly-source" / "split_build_otatools.zip"
        self.verifier_archive.parent.mkdir()
        with zipfile.ZipFile(self.verifier_archive, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("bin/check_ota_package_signature", self.verifier_bytes)
        self.archive_bytes = self.verifier_archive.read_bytes()
        self.archive_sha256 = hashlib.sha256(self.archive_bytes).hexdigest()

        principal_sha = self.synthetic["required"][self.synthetic["principal"]]
        evidence_full = "local synthetic A17-shaped full only"
        evidence_upgrade = "local synthetic A17-shaped upgrade only"
        evidence_wipe = "local synthetic A17-shaped downgrade_wipe only"
        evidence_keep = "local synthetic A17-shaped downgrade_keep only"
        profile_data = {
            "schema_version": 2,
            "profile_id": "a17-m3-local-synthetic",
            "platform": "sprd",
            "android_major": 17,
            "soc": "sharkl5pro",
            "source_project": str(self.project),
            "sys_dir": None,
            "out_dir": None,
            "lunch": "ums512_full_64only_k618-rr-userdebug-gms",
            "key_dir": str(self.key_dir),
            "jobs": None,
            "min_free_bytes": None,
            "supported_operations": ["full", "upgrade_delta", "downgrade_wipe", "downgrade_keep"],
            "verified": True,
            "signing_certificate_fingerprint": self.expected_sha256,
            "signing_certificate_fingerprint_algorithm": "x509_der_sha256",
            "signing_certificate_der_sha1": self.expected_sha1,
            "signing_public_key_spki_sha256": self.expected_spki,
            "blocked_operations": {},
            "project_facts": {
                "target_product": "T1057",
                "package_build_type": "user",
                "sdk": "37",
            },
            "signature_verifier": {
                "contract_document": "tests/test_integration_a17_m3_adapters.py",
                "contract_sha256": "c" * 64,
                "binary_basename": "check_ota_package_signature",
                "source_archive_path": str(self.verifier_archive),
                "source_archive_sha256": self.archive_sha256,
                "source_archive_size_bytes": len(self.archive_bytes),
                "archive_entry": "bin/check_ota_package_signature",
                "binary_sha256": self.verifier_sha256,
                "binary_size_bytes": len(self.verifier_bytes),
                "mode": "0700",
                "argv_template": [
                    "{job_root}/verifier/check_ota_package_signature",
                    "{public_certificate_path}",
                    "{ota_archive_path}",
                ],
                "required_markers": [
                    "^Whole package signature VERIFIED$",
                    "^Payload signatures VERIFIED$",
                ],
                "optional_digest_pattern": "^Digest: ([0-9a-f]{64})$",
            },
            "runtime": {
                "host": "local-synthetic-host",
                "platform": "linux",
                "authorized_root": str(self.authorized),
                "os": "local synthetic fixture",
                "kernel": "not a real host",
                "arch": "x86_64",
            },
            "evidence": {
                "branch": "work/ota-integration-v3",
                "commit": "a" * 40,
                "document": "tests/test_integration_a17_m3_adapters.py",
                "recorded_date": "2026-12-25",
                "evidence_job_root": str(self.evidence_job),
                "evidence_output_dir": str(self.evidence_out),
                "operation_status": {
                    "full": {"status": "verified", "evidence": [evidence_full], "blockers": []},
                    "upgrade_delta": {"status": "verified", "evidence": [evidence_upgrade], "blockers": []},
                    "downgrade_wipe": {"status": "verified", "evidence": [evidence_wipe], "blockers": []},
                    "downgrade_keep": {"status": "verified", "evidence": [evidence_keep], "blockers": []},
                },
                "unverified_fields": [
                    {"field": "sys_dir", "status": "unverified", "reason": "not used by synthetic fixture"},
                    {"field": "out_dir", "status": "unverified", "reason": "caller supplies fresh synthetic out_dir"},
                    {"field": "jobs", "status": "unverified", "reason": "not used by synthetic fixture"},
                    {"field": "min_free_bytes", "status": "unverified", "reason": "not verified by synthetic fixture"},
                ],
                "residual_blockers": ["LOCAL_SYNTHETIC_FIXTURE_ONLY: no real 226 execution or real A17 signing is claimed."],
            },
            "toolchain": {
                "toolchain_version": 2,
                "source_kind": "prebuilt_directory",
                "tools_dir": str(self.synthetic["root"]),
                "executable": {
                    "path": "{tools_dir}/build/make/tools/releasetools/ota_from_pac_files",
                    "sha256": principal_sha,
                },
                "cwd": "{tools_dir}",
                "key_prefix": "releasekey",
                "outputs": {
                    "full": "{out_dir}/full_T1057_V02_20261205.zip",
                    "upgrade_delta": "{out_dir}/diff_T1057_V01toV02.zip",
                    "downgrade_wipe": "{out_dir}/downgrade_wipe_T1057_V02toV01.zip",
                    "downgrade_keep": "{out_dir}/downgrade_keep_T1057_V02toV01.zip",
                },
                "write_dirs": ["{out_dir}"],
            },
        }
        validated_profile = validate_profile_data(profile_data)
        self.profile = replace(
            validated_profile,
            runtime={**validated_profile.runtime, "platform": "local-native-test"},
        )
        self.openssl = OpenSSLCertificateService(
            runner=FakeOpenSSLRunner(
                private_public_der=self.spki_der,
                certificate_public_der=self.spki_der,
                certificate_der=self.cert_bytes,
            ),
            require_binary=False,
        )
        self.inner = A17SyntheticInnerRunner(self.cert_bytes)
        self.contract_runner = ContractFakeCommandRunner()
        self.jobs_root = self.authorized / "jobs"
        dependencies = RealExecutionDependencies(
            certificate_service=self.openssl,
            signature_runner=self.contract_runner,
            runner_inner=self.inner,
        )
        self.dependencies = dependencies
        self.executor = RealPackageExecutor.from_profile(
            self.profile,
            jobs_root=self.jobs_root,
            cache_root=self.authorized / "cache",
            dependencies=dependencies,
        )
        self.imported = self.executor.imported

    def request(self, operation: Operation) -> PackageRequest:
        if operation is Operation.FULL:
            inputs = {"target_package": str(self.target_pac)}
        elif operation is Operation.UPGRADE_DELTA:
            inputs = {"base_package": str(self.base_pac), "target_package": str(self.target_pac)}
        else:
            inputs = {"base_package": str(self.target_pac), "target_package": str(self.base_pac)}
        return PackageRequest(
            profile=self.profile,
            operation=operation,
            inputs=inputs,
            output_dir=str(self.fresh_out),
        )

    def test_a17_contract_flow_through_synthetic_real_update_adapters_all_four_operations(self) -> None:
        expected_names = {
            Operation.FULL: "full_T1057_V02_20261205.zip",
            Operation.UPGRADE_DELTA: "diff_T1057_V01toV02.zip",
            Operation.DOWNGRADE_WIPE: "downgrade_wipe_T1057_V02toV01.zip",
            Operation.DOWNGRADE_KEEP: "downgrade_keep_T1057_V02toV01.zip",
        }
        for index, operation in enumerate(Operation, start=1):
            with self.subTest(operation=operation.value):
                job_id = f"a17-m3-local-{index}"
                before_specs = len(self.inner.specs)
                confirmation = (
                    ExecutionConfirmation(
                        token=DOWNGRADE_WIPE_CONFIRMATION_TOKEN,
                        method="a17-m3-synthetic-test",
                    )
                    if operation is Operation.DOWNGRADE_WIPE
                    else None
                )
                manifest = self.executor.execute(
                    self.request(operation),
                    confirmation=confirmation,
                    timeout_seconds=15,
                    job_id=job_id,
                )
                self.assertEqual(manifest.state.value, "SUCCEEDED", manifest.to_dict())
                self.assertEqual(manifest.exit_code, ExitCode.SUCCESS)
                self.assertEqual(manifest.operation, operation)
                self.assertEqual(manifest.profile_id, "a17-m3-local-synthetic")
                self.assertEqual(manifest.signing_certificate_fingerprint, self.expected_sha256)
                self.assertEqual(manifest.confirmation["required"], operation is Operation.DOWNGRADE_WIPE)
                self.assertEqual(len(self.inner.specs), before_specs + 1)
                spec = self.inner.specs[-1]
                job_dir = self.jobs_root / job_id
                self.assertEqual(spec.cwd, str(job_dir / "toolchain"))
                self.assertEqual(Path(spec.argv[4]).parent, job_dir / "private" / "overlay")
                self.assertEqual(spec.argv[2], "sharkl5pro")
                expected_positional = {
                    Operation.FULL: (spec.argv[5], "-t"),
                    Operation.UPGRADE_DELTA: (spec.argv[5], "-b"),
                    Operation.DOWNGRADE_WIPE: (spec.argv[5], "-d"),
                    Operation.DOWNGRADE_KEEP: (spec.argv[5], "-o"),
                }
                self.assertEqual(expected_positional[operation][0], expected_positional[operation][1])
                self.assertIn("OTATOOL_JOB_TMP", self.inner.wrapper_texts[-1])

                final = self.fresh_out / expected_names[operation]
                self.assertTrue(final.is_file())
                manifest_data = json.loads((job_dir / "manifest.json").read_text(encoding="utf-8"))
                self.assertEqual(manifest_data["signing_certificate_fingerprint"], self.expected_sha256)
                key_record = manifest_data["runtime"]["key_injection"]
                self.assertEqual(key_record["certificate_fingerprint_algorithm"], "x509_der_sha256")
                self.assertEqual(key_record["certificate_der_sha1"], self.expected_sha1)
                self.assertEqual(key_record["public_key_spki_sha256"], self.expected_spki)
                for transient in (
                    "toolchain", "private", "work", "staging", "verifier", "bin", "home", "tmp", "cache", "heartbeat.json",
                ):
                    self.assertFalse(os.path.lexists(str(job_dir / transient)), transient)
                manifest_text = (job_dir / "manifest.json").read_text(encoding="utf-8")
                self.assertNotIn("SYNTHETIC-A17-PRIVATE", manifest_text)
                self.assertNotIn(b"SYNTHETIC-A17-PRIVATE", final.read_bytes())
                contract_call = self.contract_runner.calls[-1]
                self.assertEqual(contract_call["cwd"], str(job_dir))
                self.assertEqual(contract_call["argv"][0], str(job_dir / "verifier" / "check_ota_package_signature"))
                self.assertEqual(contract_call["argv"][1], str(job_dir / "private" / "overlay" / "releasekey.x509.pem"))
                self.assertEqual(contract_call["argv"][2], spec.argv[-1])
                self.assertNotIn("Whole package signature VERIFIED", manifest_text)
                validation_path = job_dir / "evidence" / "real-ota-validation.json"
                self.assertTrue(validation_path.is_file())
                validation = json.loads(validation_path.read_text(encoding="utf-8"))
                self.assertEqual(validation["adapter"], "RealOtaValidator")
                self.assertEqual(
                    validation["recording_wrapper"],
                    "EvidenceRecordingRealOtaValidator",
                )
                self.assertTrue(validation["report"]["valid"])
                self.assertTrue(validation["report"]["signature_verified"])
                self.assertEqual(
                    validation["report"]["evidence"]["signature"]["provisioning"]["binary_sha256"],
                    self.verifier_sha256,
                )
                self.assertEqual(
                    validation["report"]["evidence"]["signature"]["signed_data_sha256_digest"],
                    SYNTHETIC_VERIFIER_DIGEST,
                )
                report_evidence = validation["report"]["evidence"]
                self.assertEqual(report_evidence["embedded_otacert_sha256"], self.expected_sha256)
                self.assertEqual(report_evidence["embedded_otacert_der_sha1"], self.expected_sha1)
                self.assertEqual(report_evidence["embedded_otacert_spki_sha256"], self.expected_spki)

    def test_product_executor_reports_real_adapter_provenance(self) -> None:
        provenance = self.executor.provenance_summary()
        self.assertEqual(provenance["profile_id"], "a17-m3-local-synthetic")
        self.assertEqual(provenance["toolchain_id"], "a17-m3-local-synthetic")
        self.assertEqual(provenance["toolchain_fingerprint"], self.imported.snapshot.fingerprint)
        self.assertEqual(
            provenance["approved_226_runtime_path"],
            "/work/work1/xiaowei/ota_runtime/python-3.11/bin/python3",
        )
        self.assertEqual(provenance["approved_226_runtime_evidence_commit"], "492ddf1")
        self.assertIn("RealRunnerAdapter", provenance["adapter_classes"])
        self.assertIn("ContractSignatureVerifier", provenance["adapter_classes"])
        self.assertIn("otatool.real_execution", provenance["module_source_files"])
        self.assertTrue(provenance["module_source_files"]["otatool.real_ota"]["sha256"])


if __name__ == "__main__":
    unittest.main()
