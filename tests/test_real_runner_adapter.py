from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from tests.helpers import ROOT  # noqa: F401 - ensures src is on sys.path
from tests.m3_helpers import create_synthetic_prebuilt_toolchain

from otatool.errors import ProfileNotVerifiedError, RuntimeAdapterError
from otatool.heartbeat import read_heartbeat
from otatool.job_store import force_rmtree
from otatool.models import Operation
from otatool.profile import load_profile
from otatool.real_runner import RealRunnerAdapter
from otatool.real_toolchain import PrebuiltImportPolicy, RealToolchainImporter
from otatool.runner import ExecutionResult, ProcessSpec, RunStatus
from otatool.toolchain import ContentAddressedToolchainStore


class InspectingFakeRunner:
    """Inspects adapter isolation state, creates staged output, and never executes a real tool."""

    def __init__(self) -> None:
        self.specs: list[ProcessSpec] = []
        self.wrapper_texts: list[str] = []
        self.heartbeats: list[dict] = []
        self.failure: Exception | None = None

    def run(self, spec: ProcessSpec) -> ExecutionResult:
        self.specs.append(spec)
        job_root = Path(spec.allowed_cwd_roots[0])
        self.wrapper_texts.append((job_root / "bin" / "mktemp").read_text(encoding="ascii"))
        heartbeat = read_heartbeat(job_root / "heartbeat.json")
        self.heartbeats.append(heartbeat)
        if spec.on_process_start is not None:
            spec.on_process_start(os.getpid())
        for name in ("home", "tmp", "cache"):
            if not (job_root / name).is_dir():
                raise RuntimeError(f"missing adapter dir: {name}")
        if spec.env.get("HOME") != str(job_root / "home"):
            raise RuntimeError("wrong HOME")
        if spec.env.get("TMPDIR") != str(job_root / "tmp"):
            raise RuntimeError("wrong TMPDIR")
        if spec.env.get("OTATOOL_JOB_TMP") != str(job_root / "tmp"):
            raise RuntimeError("wrong OTATOOL_JOB_TMP")
        if spec.env.get("XDG_CACHE_HOME") != str(job_root / "cache"):
            raise RuntimeError("wrong XDG_CACHE_HOME")
        if not spec.env.get("PATH", "").startswith(str(job_root / "bin") + os.pathsep):
            raise RuntimeError("job bin is not first on PATH")
        if spec.env.get("PYTHONDONTWRITEBYTECODE") != "1":
            raise RuntimeError("missing PYTHONDONTWRITEBYTECODE")
        if self.failure is not None:
            raise self.failure
        output = Path(spec.argv[-1])
        output.write_bytes(b"FAKE-STAGED-OUTPUT\n")
        if spec.stdout_log:
            Path(spec.stdout_log).parent.mkdir(parents=True, exist_ok=True)
            Path(spec.stdout_log).write_text("ADAPTER_FAKE_RUN_OK\n", encoding="utf-8")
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


class RealRunnerAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="otatool-m3-runner-")
        self.root = Path(temporary.name).resolve()
        self.addCleanup(temporary.cleanup)
        self.addCleanup(lambda: force_rmtree(self.root) if os.path.lexists(str(self.root)) else None)
        self.synthetic = create_synthetic_prebuilt_toolchain(self.root / "prebuilt")
        self.cache = ContentAddressedToolchainStore(self.root / "cache")
        enforce_modes = os.name == "posix"
        self.importer = RealToolchainImporter(
            self.cache,
            policy=PrebuiltImportPolicy(
                required_executables=self.synthetic["required"],
                enforce_posix_modes=enforce_modes,
            ),
        )
        self.snapshot = self.importer.import_prebuilt_directory(
            self.synthetic["root"],
            toolchain_id="a16-synthetic",
            toolchain_version=2,
            executable_path=self.synthetic["principal"],
        ).snapshot
        self.job_root = self.root / "job"
        self.job_root.mkdir(mode=0o700)
        self.importer.materialize(self.snapshot, self.job_root / "toolchain")
        self.overlay = self.job_root / "private" / "overlay"
        self.overlay.parent.mkdir(parents=True, mode=0o700)
        self.overlay.mkdir(mode=0o700)
        self.private_key = self.overlay / "releasekey.pk8"
        self.public_cert = self.overlay / "releasekey.x509.pem"
        self.private_key.write_bytes(b"FAKE-PRIVATE-OVERLAY\n")
        self.public_cert.write_bytes(b"FAKE-PUBLIC-OVERLAY\n")
        if enforce_modes:
            os.chmod(self.overlay.parent, 0o700)
            os.chmod(self.overlay, 0o700)
            os.chmod(self.private_key, 0o600)
            os.chmod(self.public_cert, 0o600)
        self.staging = self.job_root / "staging"
        self.staging.mkdir(mode=0o700)
        self.authorized_root = self.root / "authorized"
        self.authorized_root.mkdir()
        self.base_pac = self.authorized_root / "base.pac"
        self.target_pac = self.authorized_root / "target.pac"
        self.base_pac.write_bytes(b"SYNTHETIC BASE PAC\n")
        self.target_pac.write_bytes(b"SYNTHETIC TARGET PAC\n")
        self.tool_path = self.job_root / "toolchain" / "build" / "make" / "tools" / "releasetools" / "ota_from_pac_files"
        self.heartbeat_interval = 0.05
        self.adapter = self.make_adapter(InspectingFakeRunner())

    def make_adapter(self, inner, *, enforce=None, allowed_operations=None):
        if enforce is None:
            enforce = os.name == "posix"
        mktemp = shutil.which("mktemp") or "/bin/mktemp"
        return RealRunnerAdapter(
            authorized_root=self.authorized_root,
            inner=inner,
            mktemp_binary=mktemp,
            heartbeat_interval=self.heartbeat_interval,
            enforce_linux_environment=enforce,
            allowed_operations=allowed_operations,
        )

    def full_spec(self) -> ProcessSpec:
        return ProcessSpec(
            argv=(
                str(self.tool_path),
                "-p",
                "sharkl5pro",
                "-k",
                str(self.overlay / "releasekey"),
                "-t",
                str(self.target_pac),
                str(self.staging / "full.zip"),
            ),
            cwd=str(self.job_root / "toolchain"),
            allowed_cwd_roots=(str(self.job_root),),
            env={
                "OTATOOL_JOB_ID": "synthetic-job",
                "OTATOOL_OPERATION": "full",
                "OTATOOL_STAGE_DIR": str(self.staging),
            },
            stdout_log=str(self.job_root / "logs" / "stdout.log"),
            stderr_log=str(self.job_root / "logs" / "stderr.log"),
        )

    def test_full_adapter_sets_private_wrapper_env_heartbeat_and_cleans_owned_entries(self) -> None:
        inner = InspectingFakeRunner()
        adapter = self.make_adapter(inner)
        result = adapter.run(self.full_spec())
        self.assertEqual(result.status, RunStatus.SUCCEEDED)
        self.assertEqual(len(inner.specs), 1)
        spec = inner.specs[0]
        self.assertEqual(spec.cwd, str(self.job_root / "toolchain"))
        self.assertEqual(Path(spec.argv[0]), self.tool_path)
        self.assertEqual(spec.argv[1:6], ("-p", "sharkl5pro", "-k", str(self.overlay / "releasekey"), "-t"))
        self.assertEqual(Path(spec.argv[-1]).read_bytes(), b"FAKE-STAGED-OUTPUT\n")
        self.assertIsNotNone(spec.on_process_start)
        self.assertIn("OTATOOL_JOB_TMP", inner.wrapper_texts[0])
        self.assertIn("/tmp/ota-from-pac-XXXXXX", inner.wrapper_texts[0])
        self.assertIn("exec", inner.wrapper_texts[0])
        self.assertEqual(inner.heartbeats[0]["job_id"], "synthetic-job")
        self.assertEqual(inner.heartbeats[0]["worker_pid"], os.getpid())
        for name in ("bin", "home", "tmp", "cache", "heartbeat.json"):
            self.assertFalse(os.path.lexists(str(self.job_root / name)), name)
        self.assertTrue((self.job_root / "toolchain").is_dir())
        self.assertTrue(self.overlay.is_dir())
        self.assertTrue(self.staging.is_dir())

    def test_upgrade_delta_fixed_shape_is_accepted(self) -> None:
        inner = InspectingFakeRunner()
        adapter = self.make_adapter(inner)
        base_spec = self.full_spec()
        upgrade = replace(
            base_spec,
            argv=(
                str(self.tool_path),
                "-p",
                "sharkl5pro",
                "-k",
                str(self.overlay / "releasekey"),
                "-b",
                str(self.base_pac),
                "-t",
                str(self.target_pac),
                str(self.staging / "diff.zip"),
            ),
            env={**base_spec.env, "OTATOOL_OPERATION": "upgrade_delta"},
        )
        result = adapter.run(upgrade)
        self.assertEqual(result.status, RunStatus.SUCCEEDED)
        self.assertEqual(inner.specs[0].argv[5], "-b")

    def downgrade_spec(self, flag: str) -> ProcessSpec:
        operation = Operation.DOWNGRADE_WIPE if flag == "-d" else Operation.DOWNGRADE_KEEP
        base = self.full_spec()
        return replace(
            base,
            argv=(
                str(self.tool_path),
                "-p",
                "sharkl5pro",
                "-k",
                str(self.overlay / "releasekey"),
                flag,
                "-b",
                str(self.target_pac),
                "-t",
                str(self.base_pac),
                str(self.staging / (operation.value + ".zip")),
            ),
            env={**base.env, "OTATOOL_OPERATION": operation.value},
        )

    def test_a17_wipe_and_keep_fixed_shapes_require_explicit_operation_allowlist(self) -> None:
        for flag, operation in (
            ("-d", Operation.DOWNGRADE_WIPE),
            ("-o", Operation.DOWNGRADE_KEEP),
        ):
            with self.subTest(operation=operation.value):
                inner = InspectingFakeRunner()
                adapter = self.make_adapter(
                    inner,
                    allowed_operations=tuple(Operation),
                )
                result = adapter.run(self.downgrade_spec(flag))
                self.assertEqual(result.status, RunStatus.SUCCEEDED)
                self.assertEqual(result.argv[5], flag)
                self.assertEqual(result.argv[6:9], ("-b", str(self.target_pac), "-t"))
                self.assertNotIn("-w", result.argv)
                self.assertNotIn("-r", result.argv)
                self.assertNotIn("-s", result.argv)
                self.assertNotIn("-x", result.argv)

        strict_default = self.make_adapter(InspectingFakeRunner())
        with self.assertRaises(RuntimeAdapterError):
            strict_default.run(self.downgrade_spec("-d"))
        self.assertFalse((self.job_root / "bin").exists())

    def test_from_verified_profile_refuses_unverified_profile_before_adapter_creation(self) -> None:
        unverified = load_profile(ROOT / "examples" / "profile.placeholder.json")
        with self.assertRaises(ProfileNotVerifiedError):
            RealRunnerAdapter.from_verified_profile(
                unverified,
                inner=InspectingFakeRunner(),
                enforce_linux_environment=False,
            )

    def test_destructive_or_extra_flags_cwd_input_key_output_and_tool_escape_are_rejected(self) -> None:
        spec = self.full_spec()
        bad_cases = {
            "misplaced-destructive-flag": replace(
                spec,
                argv=(
                    str(self.tool_path),
                    "-p",
                    "sharkl5pro",
                    "-k",
                    str(self.overlay / "releasekey"),
                    "-d",
                    str(self.target_pac),
                    str(self.staging / "full.zip"),
                ),
            ),
            "wipe-not-enabled-by-default": self.downgrade_spec("-d"),
            "conflicting-downgrade-flags": replace(
                self.downgrade_spec("-d"),
                argv=(
                    str(self.tool_path),
                    "-p",
                    "sharkl5pro",
                    "-k",
                    str(self.overlay / "releasekey"),
                    "-d",
                    "-b",
                    "-o",
                    "-t",
                    str(self.base_pac),
                    str(self.staging / "downgrade_wipe.zip"),
                ),
            ),
            "extra-w-flag": replace(
                self.downgrade_spec("-d"),
                argv=(
                    str(self.tool_path),
                    "-p",
                    "sharkl5pro",
                    "-k",
                    str(self.overlay / "releasekey"),
                    "-d",
                    "-w",
                    "-b",
                    str(self.target_pac),
                    "-t",
                    str(self.base_pac),
                    str(self.staging / "downgrade_wipe.zip"),
                ),
            ),
            "wrong-tool": replace(spec, argv=(str(self.job_root / "toolchain" / "Guide.txt"), *spec.argv[1:])),
            "wrong-cwd": replace(spec, cwd=str(self.job_root / "work")),
            "input-outside-authorized-root": replace(
                spec,
                argv=(*spec.argv[:-2], str(self.root / "outside.pac"), spec.argv[-1]),
            ),
            "output-outside-staging": replace(spec, argv=(*spec.argv[:-1], str(self.job_root / "outside.zip"))),
            "key-outside-overlay": replace(
                spec,
                argv=(*spec.argv[:4], str(self.job_root / "private" / "releasekey"), *spec.argv[5:]),
            ),
            "short-argv": replace(spec, argv=spec.argv[:7]),
        }
        for name, bad in bad_cases.items():
            with self.subTest(name=name):
                with self.assertRaises(RuntimeAdapterError):
                    self.adapter.run(bad)
                self.assertFalse((self.job_root / "bin").exists())

    def test_runner_failure_still_stops_heartbeat_and_removes_private_runtime_entries(self) -> None:
        inner = InspectingFakeRunner()
        inner.failure = RuntimeError("simulated tool runner failure")
        adapter = self.make_adapter(inner)
        with self.assertRaises(RuntimeError):
            adapter.run(self.full_spec())
        for name in ("bin", "home", "tmp", "cache", "heartbeat.json"):
            self.assertFalse(os.path.lexists(str(self.job_root / name)), name)
        self.assertTrue((self.job_root / "toolchain").is_dir())
        self.assertTrue(self.overlay.is_dir())


if __name__ == "__main__":
    unittest.main()
