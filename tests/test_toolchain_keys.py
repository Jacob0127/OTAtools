from __future__ import annotations

import hashlib
import os
import stat as stat_module
import tempfile
import unittest
from pathlib import Path

from tests.helpers import make_fake_workspace
from tests.m2_helpers import make_request

from otatool.errors import PolicyViolationError, ToolchainIntegrityError
from otatool.job_store import force_rmtree
from otatool.keys import FakeKeyInjector
from otatool.models import Operation
from otatool.planner import plan_package
from otatool.toolchain import ContentAddressedToolchainStore


class ToolchainAndKeyTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="otatool-toolchain-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.source_dir = self.root / "source"
        self.source_dir.mkdir()
        self.tool_source = self.source_dir / "tool.py"
        self.resource_source = self.source_dir / "data.bin"
        self.tool_source.write_bytes(b"print('fake tool')\n")
        self.resource_source.write_bytes(b"fake resource data\n")
        self.store = ContentAddressedToolchainStore(self.root / "cache")

    def import_snapshot(self):
        return self.store.import_files(
            toolchain_id="fake-ota",
            toolchain_version=1,
            executable_path="bin/tool.py",
            files={
                "bin/tool.py": self.tool_source,
                "share/data.bin": self.resource_source,
            },
        )

    def test_cas_import_verify_load_and_readonly_materialization(self) -> None:
        snapshot = self.import_snapshot()
        self.assertEqual(len(snapshot.fingerprint), 64)
        self.assertEqual(len(snapshot.artifacts), 2)
        loaded = self.store.load(snapshot.fingerprint)
        self.assertEqual(loaded, snapshot)
        self.store.verify(snapshot)
        self.assertEqual(self.import_snapshot().fingerprint, snapshot.fingerprint)

        executable = snapshot.artifact("bin/tool.py")
        blob = self.store.blob_path(executable.sha256)
        self.assertTrue(blob.is_file())
        self.assertEqual(blob.read_bytes(), self.tool_source.read_bytes())
        if os.name != "nt":
            self.assertEqual(stat_module.S_IMODE(os.stat(blob).st_mode) & 0o222, 0)
            snapshot_file = self.store.snapshots_root / (snapshot.fingerprint + ".json")
            self.assertEqual(stat_module.S_IMODE(os.stat(snapshot_file).st_mode) & 0o222, 0)

        (self.root / "job").mkdir()
        view = self.store.materialize(snapshot, self.root / "job" / "toolchain")
        materialized_tool = Path(view.executable_path)
        self.assertEqual(materialized_tool.read_bytes(), self.tool_source.read_bytes())
        self.assertEqual((Path(view.root) / "share" / "data.bin").read_bytes(), self.resource_source.read_bytes())
        if os.name != "nt":
            self.assertTrue(os.access(materialized_tool, os.X_OK))
            for file_path in (materialized_tool, Path(view.root) / "share" / "data.bin"):
                self.assertEqual(stat_module.S_IMODE(os.stat(file_path).st_mode) & 0o222, 0)
        force_rmtree(view.root)
        self.assertFalse(Path(view.root).exists())

    def test_tampered_blob_or_snapshot_is_rejected(self) -> None:
        snapshot = self.import_snapshot()
        artifact = snapshot.artifact("share/data.bin")
        blob = self.store.blob_path(artifact.sha256)
        os.chmod(str(blob), 0o600)
        blob.write_bytes(b"tampered resource\n")
        os.chmod(str(blob), 0o444)
        with self.assertRaises(ToolchainIntegrityError) as context:
            self.store.verify(snapshot)
        self.assertEqual(context.exception.exit_code, 5)

        with self.assertRaises(ToolchainIntegrityError):
            self.store.load("0" * 64)

    def test_traversal_backslash_and_duplicate_logical_paths_are_rejected(self) -> None:
        for bad_path in ("../escape", "bin/../escape", "bin\\tool.py", "/absolute", "C:/drive.py"):
            with self.subTest(path=bad_path):
                with self.assertRaises(ValueError):
                    self.store.import_files(
                        toolchain_id="fake-ota",
                        toolchain_version=1,
                        executable_path=bad_path,
                        files={bad_path: self.tool_source},
                    )

    def test_fake_key_injector_is_job_private_restricted_and_cleaned(self) -> None:
        private_key = b"SYNTHETIC-PRIVATE-MATERIAL-for-test-only\n"
        certificate = b"SYNTHETIC-CERTIFICATE-for-test-only\n"
        injector = FakeKeyInjector(
            private_key_bytes=private_key,
            certificate_bytes=certificate,
        )
        self.assertNotIn("SYNTHETIC", repr(injector))
        workspace = make_fake_workspace(self.root / "workspace", verified=True)
        plan, _ = plan_package(make_request(workspace, Operation.UPGRADE_DELTA))
        private_dir = self.root / "job" / "private"
        private_dir.mkdir(parents=True)
        overlay = private_dir / "overlay"
        result = injector.inject(plan, overlay)

        self.assertEqual(Path(result.key_prefix_path), overlay / "releasekey")
        self.assertEqual((overlay / "releasekey.pk8").read_bytes(), private_key)
        self.assertEqual((overlay / "releasekey.x509.pem").read_bytes(), certificate)
        self.assertEqual(result.certificate_fingerprint, hashlib.sha256(certificate).hexdigest())
        self.assertEqual(result.injected_names, ("releasekey.pk8", "releasekey.x509.pem"))
        if os.name != "nt":
            self.assertEqual(stat_module.S_IMODE(os.stat(overlay).st_mode), 0o700)
            for path in overlay.iterdir():
                self.assertEqual(stat_module.S_IMODE(os.stat(path).st_mode), 0o600)

        with self.assertRaises(PolicyViolationError) as context:
            injector.inject(plan, overlay)
        self.assertEqual(context.exception.exit_code, 15)
        injector.cleanup(overlay)
        self.assertFalse(overlay.exists())


if __name__ == "__main__":
    unittest.main()
