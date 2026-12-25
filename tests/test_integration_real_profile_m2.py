from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path

from tests.m2_helpers import FAKE_TOOL_SOURCE, create_fake_zip
from tests.test_real_a16_profile import (
    BASE_PAC,
    EVIDENCE_OUT_DIR,
    FRESH_DIFF_OUTPUT,
    FRESH_FULL_OUTPUT,
    FRESH_OUT_DIR,
    KEY_DIR,
    M0EvidenceFactProbe,
    REAL_PROFILE_PATH,
    TARGET_PAC,
    TOOL,
)

from otatool.artifacts import FakeArtifactValidator, PublishedArtifact
from otatool.engine import JobEngine
from otatool.errors import (
    ArtifactPublishError,
    ExitCode,
    OperationBlockedError,
    OutDirUnverifiedError,
)
from otatool.gates import ExecutionConfirmation
from otatool.keys import FakeKeyInjector
from otatool.models import DOWNGRADE_WIPE_CONFIRMATION_TOKEN, Operation, PackageRequest
from otatool.profile import load_profile
from otatool.runner import ExecutionResult, ProcessSpec, RunStatus
from otatool.toolchain import ContentAddressedToolchainStore


class VirtualFakeRunner:
    """Test adapter for real-profile facts: creates a fake ZIP in job staging only."""

    def __init__(self) -> None:
        self.last_spec: ProcessSpec | None = None

    def run(self, spec: ProcessSpec) -> ExecutionResult:
        self.last_spec = spec
        argv = list(spec.argv)
        if "-d" in argv:
            operation = "downgrade_wipe"
        elif "-o" in argv:
            operation = "downgrade_keep"
        elif "-b" in argv:
            operation = "upgrade_delta"
        else:
            operation = "full"
        staged_output = Path(argv[-1])
        self.assert_staging_path(staged_output)
        key_prefix = Path(argv[4])
        if key_prefix.parent.name != "overlay":
            raise RuntimeError("fake key was not injected into job-private overlay")
        if not Path(str(key_prefix) + ".pk8").is_file() or not Path(str(key_prefix) + ".x509.pem").is_file():
            raise RuntimeError("fake key overlay files are missing")
        create_fake_zip(staged_output, operation)
        if spec.stdout_log:
            Path(spec.stdout_log).parent.mkdir(parents=True, exist_ok=True)
            Path(spec.stdout_log).write_text(
                f"VIRTUAL_FAKE_RUNNER operation={operation}\n",
                encoding="utf-8",
            )
        if spec.stderr_log:
            Path(spec.stderr_log).parent.mkdir(parents=True, exist_ok=True)
            Path(spec.stderr_log).write_bytes(b"")
        return ExecutionResult(
            status=RunStatus.SUCCEEDED,
            argv=tuple(argv),
            returncode=0,
            started_at="2026-12-25T12:00:00.000Z",
            ended_at="2026-12-25T12:00:01.000Z",
            duration_ms=1000,
            stdout_log=spec.stdout_log,
            stderr_log=spec.stderr_log,
        )

    @staticmethod
    def assert_staging_path(path: Path) -> None:
        if path.name not in {
            "full_T817_V04_20261201.zip",
            "diff_T817_V03toV04.zip",
            "full_T1057_V02_20261205.zip",
            "diff_T1057_V01toV02.zip",
            "downgrade_wipe_T1057_V02toV01.zip",
            "downgrade_keep_T1057_V02toV01.zip",
        }:
            raise RuntimeError(f"unexpected staged output name: {path.name}")


class VirtualPublisher:
    def __init__(self) -> None:
        self.calls: list[tuple[Path, str, str, bool]] = []

    def publish(
        self,
        staged_path: str | os.PathLike[str],
        final_path: str | os.PathLike[str],
        *,
        expected_sha256: str | None = None,
        allow_replace: bool = False,
    ) -> PublishedArtifact:
        staged = Path(staged_path)
        size = staged.stat().st_size
        digest = hashlib.sha256(staged.read_bytes()).hexdigest()
        if expected_sha256 is not None and digest != expected_sha256:
            raise ArtifactPublishError("virtual publisher hash mismatch")
        final = str(final_path)
        self.calls.append((staged, final, digest, allow_replace))
        return PublishedArtifact(path=final, sha256=digest, size_bytes=size)


class IntegrationRealProfileM2Tests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="otatool-m2-v2-integration-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.profile = load_profile(REAL_PROFILE_PATH)
        self.cache = ContentAddressedToolchainStore(self.root / "cache")
        # Synthetic test tool snapshot; it is not the real A16 executable or toolchain.
        self.snapshot = self.cache.import_files(
            toolchain_id="fake-ota-integration",
            toolchain_version=1,
            executable_path="bin/fake_tool.py",
            files={"bin/fake_tool.py": FAKE_TOOL_SOURCE},
        )
        self.jobs_root = self.root / "jobs"
        self.runner = VirtualFakeRunner()
        self.publisher = VirtualPublisher()
        self.injector = FakeKeyInjector()
        self.engine = JobEngine(
            jobs_root=self.jobs_root,
            toolchain_store=self.cache,
            key_injector=self.injector,
            runner=self.runner,
            validator=FakeArtifactValidator(),
            publisher=self.publisher,
        )

    def request(
        self,
        operation: Operation,
        *,
        output_dir: str | None = FRESH_OUT_DIR,
    ) -> PackageRequest:
        inputs = {"target_package": TARGET_PAC}
        if operation is not Operation.FULL:
            inputs["base_package"] = BASE_PAC
        return PackageRequest(
            profile=self.profile,
            operation=operation,
            inputs=inputs,
            output_dir=output_dir,
        )

    def test_real_v2_profile_fake_run_full_and_upgrade_use_v2_toolchain_fields(self) -> None:
        expected = {
            Operation.FULL: FRESH_FULL_OUTPUT,
            Operation.UPGRADE_DELTA: FRESH_DIFF_OUTPUT,
        }
        for index, operation in enumerate((Operation.FULL, Operation.UPGRADE_DELTA), start=1):
            with self.subTest(operation=operation.value):
                job_id = f"v2-fake-run-{index}"
                manifest = self.engine.execute(
                    self.request(operation),
                    self.snapshot,
                    timeout_seconds=15,
                    job_id=job_id,
                    probe=M0EvidenceFactProbe(),
                )
                self.assertEqual(manifest.state.value, "SUCCEEDED")
                self.assertEqual(manifest.exit_code, 0)
                self.assertEqual(manifest.cleanup.status.value, "complete")
                self.assertEqual(manifest.output_path, expected[operation])
                self.assertEqual(list(manifest.output_hashes), [expected[operation]])
                self.assertEqual(
                    manifest.signing_certificate_fingerprint,
                    self.injector.certificate_fingerprint,
                )
                self.assertEqual(manifest.profile_id, "a16-kubi-t817")

                job_dir = self.jobs_root / job_id
                plan_data = json.loads((job_dir / "plan.json").read_text(encoding="utf-8"))
                self.assertEqual(plan_data["profile_id"], "a16-kubi-t817")
                self.assertEqual(plan_data["profile_schema_version"], 2)
                self.assertEqual(plan_data["toolchain_version"], 2)
                self.assertEqual(plan_data["toolchain_source_kind"], "prebuilt_directory")
                self.assertEqual(plan_data["cwd"], "/work/work1/xiaowei/OTAtools/A16_otatools_kubi")
                self.assertEqual(plan_data["argv"][0], TOOL)
                self.assertEqual(plan_data["argv"][2], "sharkl5pro")
                self.assertEqual(plan_data["argv"][4], KEY_DIR + "/releasekey")
                self.assertEqual(plan_data["output_path"], expected[operation])
                self.assertIsNone(plan_data["tools_archive"])
                self.assertIsNone(plan_data["jobs"])
                self.assertEqual(plan_data["tool_sha256"], self.profile.toolchain.executable.sha256)
                self.assertEqual(manifest.input_hashes, plan_data["input_hashes"])
                self.assertEqual(manifest.toolchain_id, "fake-ota-integration")
                for transient in ("toolchain", "private", "work", "staging", "cancel.requested"):
                    self.assertFalse(os.path.lexists(str(job_dir / transient)))

                spec = self.runner.last_spec
                self.assertIsNotNone(spec)
                self.assertEqual(spec.cwd, str(job_dir / "toolchain"))
                self.assertEqual(Path(spec.argv[4]).parent, job_dir / "private" / "overlay")
                self.assertEqual(Path(spec.argv[-1]).parent, job_dir / "staging")

                publish_call = self.publisher.calls[-1]
                self.assertEqual(publish_call[1], expected[operation])
                self.assertFalse(publish_call[3])
                self.assertNotIn(EVIDENCE_OUT_DIR, publish_call[1])

                manifest_text = (job_dir / "manifest.json").read_text(encoding="utf-8")
                self.assertNotIn("FAKE-PRIVATE-KEY-MATERIAL", manifest_text)
                self.assertNotIn("FAKE-CERTIFICATE-MATERIAL", manifest_text)
                for cache_file in self.cache.root.rglob("*"):
                    if cache_file.is_file():
                        data = cache_file.read_bytes()
                        self.assertNotIn(b"FAKE-PRIVATE-KEY-MATERIAL", data)
                        self.assertNotIn(b"FAKE-CERTIFICATE-MATERIAL", data)

    def test_v2_downgrades_remain_blocked_even_with_wipe_confirmation(self) -> None:
        for operation in (Operation.DOWNGRADE_WIPE, Operation.DOWNGRADE_KEEP):
            confirmation = (
                ExecutionConfirmation(
                    token=DOWNGRADE_WIPE_CONFIRMATION_TOKEN,
                    method="integration-test",
                )
                if operation is Operation.DOWNGRADE_WIPE
                else None
            )
            with self.subTest(operation=operation.value):
                with self.assertRaises(OperationBlockedError) as context:
                    self.engine.execute(
                        self.request(operation),
                        self.snapshot,
                        confirmation=confirmation,
                        probe=M0EvidenceFactProbe(),
                    )
                self.assertEqual(context.exception.exit_code, ExitCode.PREFLIGHT_FAILED)
                self.assertEqual(context.exception.code, "OPERATION_BLOCKED")
                self.assertFalse(self.jobs_root.exists() and any(self.jobs_root.iterdir()))

    def test_v2_real_profile_requires_fresh_output_dir_and_rejects_evidence_dir(self) -> None:
        for output_dir in (None, EVIDENCE_OUT_DIR, "/work/work1/xiaowei/ota_jobs/m0-20261225-1820-a16kubi/new-out"):
            with self.subTest(output_dir=output_dir):
                with self.assertRaises(OutDirUnverifiedError) as context:
                    self.engine.execute(
                        self.request(Operation.FULL, output_dir=output_dir),
                        self.snapshot,
                        probe=M0EvidenceFactProbe(),
                    )
                self.assertEqual(context.exception.exit_code, 5)
                self.assertEqual(context.exception.code, "OUT_DIR_UNVERIFIED")
                self.assertFalse(self.jobs_root.exists() and any(self.jobs_root.iterdir()))

    def test_v1_fake_engine_remains_compatible_in_combined_branch(self) -> None:
        # Existing M2 suite covers v1 full behavior; this smoke test confirms the
        # integrated CLI and job modules can still be imported and used together.
        from tests.m2_helpers import build_fake_engine, make_request

        combined = build_fake_engine(self.root / "combined-v1", verified=True)
        manifest = combined["engine"].execute(
            make_request(combined["workspace"], Operation.FULL),
            combined["snapshot"],
            timeout_seconds=15,
        )
        self.assertEqual(manifest.state.value, "SUCCEEDED")
        self.assertEqual(manifest.exit_code, 0)
        self.assertTrue(Path(manifest.output_path).is_file())


if __name__ == "__main__":
    unittest.main()
