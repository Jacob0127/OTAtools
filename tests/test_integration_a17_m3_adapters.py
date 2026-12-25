from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from tests.m3_helpers import create_synthetic_ab_ota_zip, create_synthetic_prebuilt_toolchain
from tests.test_real_keys import FakeOpenSSLRunner
from tests.test_real_ota_validator import FakeSignatureVerifier

from otatool.artifacts import StagedArtifactPublisher
from otatool.engine import JobEngine
from otatool.external import OpenSSLCertificateService
from otatool.heartbeat import read_heartbeat
from otatool.job_store import force_rmtree
from otatool.models import Operation, PackageRequest
from otatool.profile import validate_profile_data
from otatool.real_keys import RealKeyInjector
from otatool.real_ota import RealOtaValidator
from otatool.real_runner import RealRunnerAdapter
from otatool.real_toolchain import PrebuiltImportPolicy, RealToolchainImporter
from otatool.runner import ExecutionResult, ProcessSpec, RunStatus
from otatool.toolchain import ContentAddressedToolchainStore


class A17SyntheticInnerRunner:
    """Local fake child used to exercise adapters without a real OTA tool."""

    def __init__(self, certificate_bytes: bytes) -> None:
        self.certificate_bytes = certificate_bytes
        self.specs: list[ProcessSpec] = []
        self.wrapper_texts: list[str] = []

    def run(self, spec: ProcessSpec) -> ExecutionResult:
        self.specs.append(spec)
        job_root = Path(spec.allowed_cwd_roots[0])
        self.wrapper_texts.append((job_root / "bin" / "mktemp").read_text(encoding="ascii"))
        heartbeat = read_heartbeat(job_root / "heartbeat.json")
        if heartbeat is None or heartbeat["job_id"] != spec.env["OTATOOL_JOB_ID"]:
            raise RuntimeError("adapter heartbeat is missing or invalid")
        if spec.on_process_start is not None:
            spec.on_process_start(os.getpid())
        operation = spec.env["OTATOOL_OPERATION"]
        overrides: dict[str, str | None] = {
            "pre-device": "T1057",
            "post-sdk-level": "37",
            "post-build": "ALLDOCUBE/iPlay80/T1057:17/BP2A.250605.031.A3/20261205:user/release-keys",
        }
        if operation == "upgrade_delta":
            overrides["pre-build"] = (
                "ALLDOCUBE/iPlay80/T1057:17/BP2A.250605.031.A3/20261126:user/release-keys"
            )
        create_synthetic_ab_ota_zip(
            Path(spec.argv[-1]),
            operation,
            certificate_bytes=self.certificate_bytes,
            metadata_overrides=overrides,
        )
        if spec.stdout_log:
            log_path = Path(spec.stdout_log)
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_path.write_text("LOCAL_SYNTHETIC_A17_M3_RUN\n", encoding="utf-8")
        if spec.stderr_log:
            log_path = Path(spec.stderr_log)
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_path.write_bytes(b"")
        return ExecutionResult(
            status=RunStatus.SUCCEEDED,
            argv=spec.argv,
            returncode=0,
            started_at="2026-12-25T12:00:00.000Z",
            ended_at="2026-12-25T12:00:01.000Z",
            duration_ms=1000,
            stdout_log=spec.stdout_log,
            stderr_log=spec.stderr_log,
        )


class A17M3SyntheticIntegrationTests(unittest.TestCase):
    """Verifies A17-shaped SHA-1/SPKI configuration through local fake adapters."""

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
        self.expected_sha1 = hashlib.sha1(self.cert_bytes).hexdigest()
        self.expected_spki = hashlib.sha256(self.spki_der).hexdigest()

        self.synthetic = create_synthetic_prebuilt_toolchain(self.authorized / "prebuilt")
        self.project = self.authorized / "project"
        self.project.mkdir()
        self.key_dir = self.authorized / "keys"
        self.key_dir.mkdir()
        (self.key_dir / "releasekey.pk8").write_bytes(self.private_bytes)
        (self.key_dir / "releasekey.x509.pem").write_bytes(self.cert_bytes)
        self.inputs = self.authorized / "inputs"
        self.inputs.mkdir()
        self.base_pac = self.inputs / "base.pac"
        self.target_pac = self.inputs / "target.pac"
        self.base_pac.write_bytes(b"SYNTHETIC A17 BASE PAC\n")
        self.target_pac.write_bytes(b"SYNTHETIC A17 TARGET PAC\n")
        self.evidence_job = self.authorized / "evidence-job"
        self.evidence_out = self.evidence_job / "out"
        self.evidence_out.mkdir(parents=True)
        self.fresh_out = self.authorized / "fresh-a17-m3-run" / "out"

        principal_sha = self.synthetic["required"][self.synthetic["principal"]]
        block_wipe = "local synthetic policy: downgrade_wipe blocked"
        block_keep = "local synthetic policy: downgrade_keep blocked"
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
            "supported_operations": ["full", "upgrade_delta"],
            "verified": True,
            "signing_certificate_fingerprint": self.expected_sha1,
            "signing_certificate_fingerprint_algorithm": "x509_der_sha1",
            "signing_public_key_spki_sha256": self.expected_spki,
            "blocked_operations": {
                "downgrade_wipe": [block_wipe],
                "downgrade_keep": [block_keep],
            },
            "project_facts": {
                "target_product": "T1057",
                "package_build_type": "user",
                "sdk": "37",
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
                "branch": "work/ota-integration-v2",
                "commit": "a" * 40,
                "document": "tests/test_integration_a17_m3_adapters.py",
                "recorded_date": "2026-12-25",
                "evidence_job_root": str(self.evidence_job),
                "evidence_output_dir": str(self.evidence_out),
                "operation_status": {
                    "full": {"status": "verified", "evidence": ["local synthetic A17-shaped full only"], "blockers": []},
                    "upgrade_delta": {"status": "verified", "evidence": ["local synthetic A17-shaped upgrade only"], "blockers": []},
                    "downgrade_wipe": {"status": "blocked", "evidence": [], "blockers": [block_wipe]},
                    "downgrade_keep": {"status": "blocked", "evidence": [], "blockers": [block_keep]},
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
                },
                "write_dirs": ["{out_dir}"],
            },
        }
        validated_profile = validate_profile_data(profile_data)
        self.profile = replace(
            validated_profile,
            runtime={**validated_profile.runtime, "platform": "local-native-test"},
        )
        self.store = ContentAddressedToolchainStore(self.root / "cache")
        self.importer = RealToolchainImporter(
            self.store,
            policy=PrebuiltImportPolicy(
                required_executables=self.synthetic["required"],
                enforce_posix_modes=(os.name == "posix"),
            ),
        )
        self.imported = self.importer.import_prebuilt_directory(
            self.synthetic["root"],
            toolchain_id="a17-m3-local-synthetic",
            toolchain_version=2,
            executable_path=self.synthetic["principal"],
        )
        self.openssl = OpenSSLCertificateService(
            runner=FakeOpenSSLRunner(
                private_public_der=self.spki_der,
                certificate_public_der=self.spki_der,
                certificate_der=self.cert_bytes,
            ),
            require_binary=False,
        )
        self.key_injector = RealKeyInjector(
            key_dir=self.key_dir,
            key_prefix="releasekey",
            expected_certificate_fingerprint=self.expected_sha1,
            expected_certificate_fingerprint_algorithm="x509_der_sha1",
            expected_public_key_spki_sha256=self.expected_spki,
            certificate_service=self.openssl,
        )
        self.inner = A17SyntheticInnerRunner(self.cert_bytes)
        self.runner_adapter = RealRunnerAdapter(
            authorized_root=self.authorized,
            inner=self.inner,
            heartbeat_interval=0.05,
            enforce_linux_environment=False,
        )
        self.validator = RealOtaValidator(
            expected_otacert_fingerprint=self.expected_sha1,
            expected_otacert_fingerprint_algorithm="x509_der_sha1",
            expected_device="T1057",
            expected_sdk_level=37,
            expected_android_release=17,
            expected_build_type="user",
            certificate_service=self.openssl,
            signature_verifier=FakeSignatureVerifier(verified=True),
        )
        self.jobs_root = self.root / "jobs"
        self.engine = JobEngine(
            jobs_root=self.jobs_root,
            toolchain_store=self.importer,
            key_injector=self.key_injector,
            runner=self.runner_adapter,
            validator=self.validator,
            publisher=StagedArtifactPublisher(),
        )

    def request(self, operation: Operation) -> PackageRequest:
        inputs = {"target_package": str(self.target_pac)}
        if operation is not Operation.FULL:
            inputs["base_package"] = str(self.base_pac)
        return PackageRequest(
            profile=self.profile,
            operation=operation,
            inputs=inputs,
            output_dir=str(self.fresh_out),
        )

    def test_a17_sha1_and_spki_flow_through_synthetic_real_update_adapters(self) -> None:
        expected_names = {
            Operation.FULL: "full_T1057_V02_20261205.zip",
            Operation.UPGRADE_DELTA: "diff_T1057_V01toV02.zip",
        }
        for index, operation in enumerate((Operation.FULL, Operation.UPGRADE_DELTA), start=1):
            with self.subTest(operation=operation.value):
                job_id = f"a17-m3-local-{index}"
                before_specs = len(self.inner.specs)
                manifest = self.engine.execute(
                    self.request(operation),
                    self.imported.snapshot,
                    timeout_seconds=15,
                    job_id=job_id,
                )
                self.assertEqual(manifest.state.value, "SUCCEEDED", manifest.to_dict())
                self.assertEqual(manifest.profile_id, "a17-m3-local-synthetic")
                self.assertEqual(manifest.signing_certificate_fingerprint, self.expected_sha1)
                self.assertEqual(len(self.inner.specs), before_specs + 1)
                spec = self.inner.specs[-1]
                job_dir = self.jobs_root / job_id
                self.assertEqual(spec.cwd, str(job_dir / "toolchain"))
                self.assertEqual(Path(spec.argv[4]).parent, job_dir / "private" / "overlay")
                self.assertEqual(spec.argv[2], "sharkl5pro")
                self.assertIn("OTATOOL_JOB_TMP", self.inner.wrapper_texts[-1])

                final = self.fresh_out / expected_names[operation]
                self.assertTrue(final.is_file())
                manifest_data = json.loads((job_dir / "manifest.json").read_text(encoding="utf-8"))
                self.assertEqual(manifest_data["signing_certificate_fingerprint"], self.expected_sha1)
                key_record = manifest_data["runtime"]["key_injection"]
                self.assertEqual(key_record["certificate_fingerprint_algorithm"], "x509_der_sha1")
                self.assertEqual(key_record["public_key_spki_sha256"], self.expected_spki)
                for transient in ("toolchain", "private", "work", "staging", "bin", "home", "tmp", "cache", "heartbeat.json"):
                    self.assertFalse(os.path.lexists(str(job_dir / transient)), transient)
                manifest_text = (job_dir / "manifest.json").read_text(encoding="utf-8")
                self.assertNotIn("SYNTHETIC-A17-PRIVATE", manifest_text)
                self.assertNotIn(b"SYNTHETIC-A17-PRIVATE", final.read_bytes())


if __name__ == "__main__":
    unittest.main()
