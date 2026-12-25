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
from tests.test_real_ota_validator import FakeCertificateService, FakeSignatureVerifier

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


class EngineInnerFakeRunner:
    """Local fake child runner used behind RealRunnerAdapter; never executes real tools."""

    def __init__(self, certificate_bytes: bytes):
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
        create_synthetic_ab_ota_zip(
            Path(spec.argv[-1]),
            operation,
            certificate_bytes=self.certificate_bytes,
        )
        if spec.stdout_log:
            Path(spec.stdout_log).parent.mkdir(parents=True, exist_ok=True)
            Path(spec.stdout_log).write_text("LOCAL_SYNTHETIC_M3_RUN\n", encoding="utf-8")
        if spec.stderr_log:
            Path(spec.stderr_log).parent.mkdir(parents=True, exist_ok=True)
            Path(spec.stderr_log).write_bytes(b"")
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


class RealAdapterIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="otatool-m3-integration-")
        self.root = Path(temporary.name).resolve()
        self.addCleanup(temporary.cleanup)
        self.addCleanup(lambda: force_rmtree(self.root) if os.path.lexists(str(self.root)) else None)
        self.authorized = self.root / "authorized"
        self.authorized.mkdir()
        self.cert_bytes = b"SYNTHETIC-PUBLIC-CERT-BYTES\n"
        self.private_bytes = b"SYNTHETIC-PRIVATE-KEY-MUST-NEVER-LEAK\n"
        self.expected_fp = hashlib.sha256(self.cert_bytes).hexdigest()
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
        self.base_pac.write_bytes(b"SYNTHETIC BASE PAC\n")
        self.target_pac.write_bytes(b"SYNTHETIC TARGET PAC\n")
        self.evidence_job = self.authorized / "evidence-job"
        self.evidence_out = self.evidence_job / "out"
        self.evidence_out.mkdir(parents=True)
        self.fresh_out = self.authorized / "fresh-m3-run" / "out"
        principal_sha = self.synthetic["required"][self.synthetic["principal"]]
        block_wipe = "local synthetic policy: downgrade_wipe blocked"
        block_keep = "local synthetic policy: downgrade_keep blocked"
        profile_data = {
            "schema_version": 2,
            "profile_id": "a16-m3-local-synthetic",
            "platform": "sprd",
            "android_major": 16,
            "soc": "sharkl5pro",
            "source_project": str(self.project),
            "sys_dir": None,
            "out_dir": None,
            "lunch": "ums512_1h10_Natv_k515-userdebug-gms",
            "key_dir": str(self.key_dir),
            "jobs": None,
            "min_free_bytes": None,
            "supported_operations": ["full", "upgrade_delta"],
            "verified": True,
            "signing_certificate_fingerprint": self.expected_fp,
            "blocked_operations": {
                "downgrade_wipe": [block_wipe],
                "downgrade_keep": [block_keep],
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
                "branch": "work/ota-m3-real-adapters",
                "commit": "a" * 40,
                "document": "tests/test_real_adapter_integration.py",
                "recorded_date": "2026-12-25",
                "evidence_job_root": str(self.evidence_job),
                "evidence_output_dir": str(self.evidence_out),
                "operation_status": {
                    "full": {"status": "verified", "evidence": ["local synthetic full only"], "blockers": []},
                    "upgrade_delta": {"status": "verified", "evidence": ["local synthetic upgrade only"], "blockers": []},
                    "downgrade_wipe": {"status": "blocked", "evidence": [], "blockers": [block_wipe]},
                    "downgrade_keep": {"status": "blocked", "evidence": [], "blockers": [block_keep]},
                },
                "unverified_fields": [
                    {"field": "sys_dir", "status": "unverified", "reason": "not used by synthetic fixture"},
                    {"field": "out_dir", "status": "unverified", "reason": "caller supplies fresh synthetic out_dir"},
                    {"field": "jobs", "status": "unverified", "reason": "not used by synthetic fixture"},
                    {"field": "min_free_bytes", "status": "unverified", "reason": "not verified by synthetic fixture"},
                ],
                "residual_blockers": ["LOCAL_SYNTHETIC_FIXTURE_ONLY: no real 226 execution or real OTA signing is claimed."],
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
                    "full": "{out_dir}/full_synthetic.zip",
                    "upgrade_delta": "{out_dir}/diff_synthetic.zip",
                },
                "write_dirs": ["{out_dir}"],
            },
        }
        validated_profile = validate_profile_data(profile_data)
        # This local synthetic fixture uses native temp paths, not 226 POSIX execution.
        # The validated v2 profile remains Linux-runtime; only this fake run switches
        # the runtime label so SystemProbe handles native Windows paths.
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
            toolchain_id="a16-m3-synthetic",
            toolchain_version=2,
            executable_path=self.synthetic["principal"],
        )
        self.service = OpenSSLCertificateService(
            runner=FakeOpenSSLRunner(certificate_der=self.cert_bytes),
            require_binary=False,
        )
        self.key_injector = RealKeyInjector(
            key_dir=self.key_dir,
            key_prefix="releasekey",
            expected_certificate_fingerprint=self.expected_fp,
            certificate_service=self.service,
        )
        self.inner = EngineInnerFakeRunner(self.cert_bytes)
        self.runner_adapter = RealRunnerAdapter(
            authorized_root=self.authorized,
            inner=self.inner,
            heartbeat_interval=0.05,
            enforce_linux_environment=False,
        )
        self.validator = RealOtaValidator(
            expected_otacert_fingerprint=self.expected_fp,
            certificate_service=FakeCertificateService(),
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

    def test_real_adapters_full_and_upgrade_complete_synthetic_job_with_cleanup(self) -> None:
        expected_names = {
            Operation.FULL: "full_synthetic.zip",
            Operation.UPGRADE_DELTA: "diff_synthetic.zip",
        }
        for index, operation in enumerate((Operation.FULL, Operation.UPGRADE_DELTA), start=1):
            with self.subTest(operation=operation.value):
                job_id = f"m3-local-job-{index}"
                before_specs = len(self.inner.specs)
                manifest = self.engine.execute(
                    self.request(operation),
                    self.imported.snapshot,
                    timeout_seconds=15,
                    job_id=job_id,
                )
                self.assertEqual(manifest.state.value, "SUCCEEDED", manifest.to_dict())
                self.assertEqual(manifest.exit_code, 0)
                self.assertEqual(manifest.cleanup.status.value, "complete")
                self.assertEqual(manifest.profile_id, "a16-m3-local-synthetic")
                self.assertEqual(manifest.signing_certificate_fingerprint, self.expected_fp)
                self.assertEqual(manifest.toolchain_fingerprint, self.imported.snapshot.fingerprint)
                self.assertEqual(len(self.inner.specs), before_specs + 1)
                spec = self.inner.specs[-1]
                job_dir = self.jobs_root / job_id
                self.assertEqual(spec.cwd, str(job_dir / "toolchain"))
                self.assertEqual(Path(spec.argv[0]), job_dir / "toolchain" / "build/make/tools/releasetools/ota_from_pac_files")
                self.assertEqual(Path(spec.argv[4]).parent, job_dir / "private" / "overlay")
                self.assertTrue(Path(spec.argv[-1]).is_relative_to(job_dir / "staging"))
                self.assertIn("OTATOOL_JOB_TMP", self.inner.wrapper_texts[-1])

                final = self.fresh_out / expected_names[operation]
                self.assertTrue(final.is_file())
                self.assertEqual(list(manifest.output_hashes), [str(final.resolve())])
                plan_data = json.loads((job_dir / "plan.json").read_text(encoding="utf-8"))
                self.assertEqual(plan_data["profile_schema_version"], 2)
                self.assertEqual(plan_data["toolchain_version"], 2)
                self.assertEqual(plan_data["toolchain_source_kind"], "prebuilt_directory")
                self.assertEqual(plan_data["cwd"], str(self.synthetic["root"]))
                runtime = json.loads((job_dir / "manifest.json").read_text(encoding="utf-8"))["runtime"]
                self.assertEqual(runtime["cwd"], str(job_dir / "toolchain"))
                self.assertEqual(runtime["profile_plan_cwd"], str(self.synthetic["root"]))
                for transient in (
                    "toolchain",
                    "private",
                    "work",
                    "staging",
                    "bin",
                    "home",
                    "tmp",
                    "cache",
                    "heartbeat.json",
                ):
                    self.assertFalse(os.path.lexists(str(job_dir / transient)), transient)

                manifest_text = (job_dir / "manifest.json").read_text(encoding="utf-8")
                self.assertNotIn("SYNTHETIC-PRIVATE-KEY-MUST-NEVER-LEAK", manifest_text)
                final_bytes = final.read_bytes()
                self.assertNotIn(b"SYNTHETIC-PRIVATE-KEY-MUST-NEVER-LEAK", final_bytes)
                with zipfile.ZipFile(final, "r") as published_zip:
                    self.assertIn(b"SYNTHETIC AB payload", published_zip.read("payload.bin"))
                    for member in published_zip.infolist():
                        self.assertNotIn(
                            b"SYNTHETIC-PRIVATE-KEY-MUST-NEVER-LEAK",
                            published_zip.read(member),
                        )
                log_text = (job_dir / "logs" / "stdout.log").read_text(encoding="utf-8")
                self.assertIn("LOCAL_SYNTHETIC_M3_RUN", log_text)
                self.assertNotIn("SYNTHETIC-PRIVATE", log_text)

        for cache_file in (self.root / "cache").rglob("*"):
            if cache_file.is_file():
                data = cache_file.read_bytes()
                self.assertNotIn(b"SYNTHETIC-PRIVATE-KEY-MUST-NEVER-LEAK", data)
                self.assertNotIn(b"FAKE-DEFAULT-PK8-MUST-NOT-COPY", data)


if __name__ == "__main__":
    unittest.main()
