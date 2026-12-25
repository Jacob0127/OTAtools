from __future__ import annotations

import os
import stat as stat_module
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from tests.helpers import ROOT  # noqa: F401 - ensures src is on sys.path
from tests.m3_helpers import create_synthetic_prebuilt_toolchain

from otatool.errors import ToolchainImportError
from otatool.job_store import force_rmtree
from otatool.real_toolchain import (
    A16_KUBI_REQUIRED_EXECUTABLES,
    PrebuiltImportPolicy,
    RealToolchainImporter,
)
from otatool.toolchain import ContentAddressedToolchainStore


class FailingMaterializeStore(ContentAddressedToolchainStore):
    def materialize(self, snapshot, destination):
        target = Path(destination)
        target.mkdir(parents=True)
        (target / "partial.bin").write_bytes(b"partial copy")
        raise OSError("simulated copy failure")


class FailingImportStore(ContentAddressedToolchainStore):
    def import_files(self, *, toolchain_id, toolchain_version, executable_path, files, executable_paths=None):
        first = sorted(files)[0]
        self.add_file(files[first])
        raise OSError("simulated import failure")


class RealToolchainImporterTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="otatool-m3-toolchain-")
        self.root = Path(temporary.name).resolve()
        self.addCleanup(temporary.cleanup)
        self.addCleanup(lambda: force_rmtree(self.root) if os.path.lexists(str(self.root)) else None)
        self.synthetic = create_synthetic_prebuilt_toolchain(self.root / "prebuilt")
        self.cache_root = self.root / "cache"
        self.store = ContentAddressedToolchainStore(self.cache_root)

    def policy(self, **overrides):
        params = {
            "required_executables": self.synthetic["required"],
            "enforce_posix_modes": os.name == "posix",
        }
        params.update(overrides)
        return PrebuiltImportPolicy(**params)

    def scan(self, policy=None):
        importer = RealToolchainImporter(self.store, policy=policy or self.policy())
        return importer.scan_prebuilt_directory(
            self.synthetic["root"],
            toolchain_id="a16-synthetic",
            toolchain_version=2,
            executable_path=self.synthetic["principal"],
        )

    def test_scan_is_stable_key_free_bounded_and_excludes_evidence_roots(self) -> None:
        first = self.scan()
        second = self.scan()
        self.assertEqual(first.fingerprint, second.fingerprint)
        self.assertEqual(len(first.fingerprint), 64)
        paths = [item.logical_path for item in first.files]
        self.assertEqual(paths, sorted(paths))
        self.assertIn("Guide.txt", paths)
        self.assertIn("build/make/tools/releasetools/ota_from_pac_files", paths)
        self.assertIn("out/host/linux-x86/bin/avbtool", paths)
        self.assertFalse(any(path.endswith((".pk8", ".pem", ".pac")) for path in paths))
        self.assertFalse(any(path.startswith(("T817/", "release_T817/")) for path in paths))
        self.assertEqual(first.excluded_key_like_count, 2)
        self.assertEqual(first.excluded_archive_count, 0)
        self.assertEqual(first.file_count, len(first.files))
        self.assertEqual(first.total_bytes, sum(item.size_bytes for item in first.files))
        principal = next(item for item in first.files if item.logical_path == self.synthetic["principal"])
        self.assertTrue(principal.executable)
        self.assertEqual(principal.sha256, self.synthetic["required"][self.synthetic["principal"]])

    def test_import_materializes_read_only_multi_executable_copy_without_keys(self) -> None:
        importer = RealToolchainImporter(self.store, policy=self.policy())
        imported = importer.import_prebuilt_directory(
            self.synthetic["root"],
            toolchain_id="a16-synthetic",
            toolchain_version=2,
            executable_path=self.synthetic["principal"],
        )
        snapshot = imported.snapshot
        self.assertEqual(self.store.load(snapshot.fingerprint), snapshot)
        imported_paths = {item.logical_path for item in snapshot.artifacts}
        self.assertNotIn("build/target/product/security/platform.pk8", imported_paths)
        self.assertNotIn("build/target/product/security/platform.x509.pem", imported_paths)
        self.assertGreaterEqual(sum(item.executable for item in snapshot.artifacts), 5)
        for cache_file in self.cache_root.rglob("*"):
            if cache_file.is_file():
                data = cache_file.read_bytes()
                self.assertNotIn(b"FAKE-DEFAULT-PK8-MUST-NOT-COPY", data)
                self.assertNotIn(b"FAKE-RELEASE-KEY-MUST-NOT-COPY", data)

        job_parent = self.root / "job"
        job_parent.mkdir()
        destination = job_parent / "toolchain"
        view = importer.materialize(snapshot, destination)
        for relative in self.synthetic["required"]:
            materialized = Path(view.root).joinpath(*relative.split("/"))
            self.assertTrue(materialized.is_file(), relative)
            if os.name == "posix":
                self.assertTrue(os.access(materialized, os.X_OK))
                self.assertEqual(stat_module.S_IMODE(materialized.stat().st_mode) & 0o222, 0)
        self.assertTrue((Path(view.root) / "Guide.txt").is_file())
        self.assertFalse((Path(view.root) / "build/target/product/security").exists())
        force_rmtree(view.root)
        self.assertFalse(destination.exists())

    def test_required_hash_permission_missing_root_and_traversal_fail_closed(self) -> None:
        wrong = dict(self.synthetic["required"])
        wrong[self.synthetic["principal"]] = "0" * 64
        with self.assertRaises(ToolchainImportError) as context:
            self.scan(self.policy(required_executables=wrong))
        self.assertEqual(context.exception.details["reason"], "REQUIRED_EXECUTABLE_HASH_MISMATCH")

        principal_path = self.synthetic["paths"][self.synthetic["principal"]]
        os.chmod(principal_path, 0o644)
        with self.assertRaises(ToolchainImportError) as context:
            self.scan(self.policy(enforce_posix_modes=True))
        self.assertEqual(context.exception.details["reason"], "EXECUTABLE_PERMISSION_MISSING")
        os.chmod(principal_path, 0o755)

        with self.assertRaises(ToolchainImportError):
            RealToolchainImporter(self.store, policy=self.policy(include_roots=("../escape",)))

        guide = self.synthetic["paths"]["Guide.txt"]
        guide.unlink()
        with self.assertRaises(ToolchainImportError) as context:
            self.scan()
        self.assertEqual(context.exception.details["reason"], "INCLUDE_ROOT_MISSING")

    def test_count_single_file_and_total_size_budgets_fail_before_copy(self) -> None:
        with self.assertRaises(ToolchainImportError) as context:
            self.scan(self.policy(max_file_count=1))
        self.assertEqual(context.exception.details["reason"], "FILE_COUNT_BUDGET_EXCEEDED")
        with self.assertRaises(ToolchainImportError) as context:
            self.scan(self.policy(max_single_file_bytes=1))
        self.assertEqual(context.exception.details["reason"], "SINGLE_FILE_BUDGET_EXCEEDED")
        with self.assertRaises(ToolchainImportError) as context:
            self.scan(self.policy(max_total_bytes=1))
        self.assertEqual(context.exception.details["reason"], "TOTAL_SIZE_BUDGET_EXCEEDED")
        self.assertFalse(self.cache_root.exists())

    def test_disk_budget_fails_closed_for_import_and_job_copy(self) -> None:
        low = lambda path: SimpleNamespace(free=0)
        importer = RealToolchainImporter(self.store, policy=self.policy(), disk_usage=low)
        with self.assertRaises(ToolchainImportError) as context:
            importer.import_prebuilt_directory(
                self.synthetic["root"],
                toolchain_id="a16-synthetic",
                toolchain_version=2,
                executable_path=self.synthetic["principal"],
            )
        self.assertEqual(context.exception.details["reason"], "DISK_BUDGET_INSUFFICIENT")
        self.assertFalse(self.cache_root.exists())

        normal = RealToolchainImporter(self.store, policy=self.policy())
        snapshot = normal.import_prebuilt_directory(
            self.synthetic["root"],
            toolchain_id="a16-synthetic",
            toolchain_version=2,
            executable_path=self.synthetic["principal"],
        ).snapshot
        job_parent = self.root / "job-disk"
        job_parent.mkdir()
        with self.assertRaises(ToolchainImportError) as context:
            importer.materialize(snapshot, job_parent / "toolchain")
        self.assertEqual(context.exception.details["reason"], "DISK_BUDGET_INSUFFICIENT")
        self.assertFalse((job_parent / "toolchain").exists())

    def test_copy_failure_and_import_failure_leave_no_partial_snapshot_or_job_copy(self) -> None:
        imported = RealToolchainImporter(self.store, policy=self.policy()).import_prebuilt_directory(
            self.synthetic["root"],
            toolchain_id="a16-synthetic",
            toolchain_version=2,
            executable_path=self.synthetic["principal"],
        )
        fail_copy = RealToolchainImporter(
            FailingMaterializeStore(self.cache_root),
            policy=self.policy(),
        )
        job_parent = self.root / "job-fail"
        job_parent.mkdir()
        destination = job_parent / "toolchain"
        with self.assertRaises(ToolchainImportError):
            fail_copy.materialize(imported.snapshot, destination)
        self.assertFalse(destination.exists())

        failure_cache = ContentAddressedToolchainStore(self.root / "failure-cache")
        fail_import = RealToolchainImporter(
            FailingImportStore(failure_cache.root),
            policy=self.policy(),
        )
        with self.assertRaises(ToolchainImportError):
            fail_import.import_prebuilt_directory(
                self.synthetic["root"],
                toolchain_id="a16-synthetic-fail",
                toolchain_version=2,
                executable_path=self.synthetic["principal"],
            )
        self.assertFalse(failure_cache.snapshots_root.exists() and any(failure_cache.snapshots_root.iterdir()))
        manifest = fail_import.scan_prebuilt_directory(
            self.synthetic["root"],
            toolchain_id="a16-synthetic-fail",
            toolchain_version=2,
            executable_path=self.synthetic["principal"],
        )
        for digest in {item.sha256 for item in manifest.files}:
            self.assertFalse(failure_cache.blob_path(digest).exists())

    def test_symlink_inside_toolchain_is_rejected_when_host_allows_symlink(self) -> None:
        link = self.synthetic["root"] / "out" / "host" / "escape-link"
        if os.name != "posix":
            self.skipTest("POSIX symlink semantics are required")
        os.symlink(self.synthetic["paths"]["Guide.txt"], link)
        with self.assertRaises(ToolchainImportError) as context:
            self.scan()
        self.assertEqual(context.exception.details["reason"], "SYMLINK_FORBIDDEN")
        self.assertEqual(context.exception.details["path"], "out/host/escape-link")

    def test_special_file_inside_toolchain_is_rejected_with_precise_code(self) -> None:
        special = self.synthetic["root"] / "out" / "host" / "special.fifo"
        if os.name != "posix":
            self.skipTest("POSIX special-file semantics are required")
        os.mkfifo(special)
        with self.assertRaises(ToolchainImportError) as context:
            self.scan()
        self.assertEqual(context.exception.details["reason"], "SPECIAL_FILE_FORBIDDEN")
        self.assertEqual(context.exception.details["path"], "out/host/special.fifo")

    def test_symlink_source_root_is_rejected_with_exact_code(self) -> None:
        if os.name != "posix":
            self.skipTest("POSIX symlink semantics are required")
        link = self.root / "prebuilt-source-link"
        os.symlink(self.synthetic["root"], link)
        importer = RealToolchainImporter(self.store, policy=self.policy())
        with self.assertRaises(ToolchainImportError) as context:
            importer.scan_prebuilt_directory(
                link,
                toolchain_id="a16-synthetic",
                toolchain_version=2,
                executable_path=self.synthetic["principal"],
            )
        self.assertEqual(context.exception.details["reason"], "SYMLINK_FORBIDDEN")
        self.assertEqual(context.exception.details["path"], "source_root")

    def test_non_directory_source_root_is_rejected_with_precise_code(self) -> None:
        not_directory = self.root / "not-a-toolchain"
        not_directory.write_bytes(b"synthetic regular file")
        importer = RealToolchainImporter(self.store, policy=self.policy())
        with self.assertRaises(ToolchainImportError) as context:
            importer.scan_prebuilt_directory(
                not_directory,
                toolchain_id="a16-synthetic",
                toolchain_version=2,
                executable_path=self.synthetic["principal"],
            )
        self.assertEqual(context.exception.details["reason"], "SPECIAL_FILE_FORBIDDEN")
        self.assertEqual(context.exception.details["path"], "source_root")

    def test_a16_default_required_hashes_match_m0_handoff(self) -> None:
        self.assertEqual(len(A16_KUBI_REQUIRED_EXECUTABLES), 5)
        self.assertEqual(
            A16_KUBI_REQUIRED_EXECUTABLES["build/make/tools/releasetools/ota_from_pac_files"],
            "93186d06feef919217263f3b2a6240ad3585899953cf5d23e8f00d385323789e",
        )


if __name__ == "__main__":
    unittest.main()
