from __future__ import annotations

import hashlib
import stat as stat_module
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path

from tests.helpers import ROOT  # noqa: F401 - ensures src is on sys.path
from tests.m2_helpers import create_fake_zip

from otatool.artifacts import (
    FakeArtifactValidator,
    StagedArtifactPublisher,
    StagedArtifactValidator,
)
from otatool.errors import ArtifactPublishError, ArtifactValidationError, ExitCode
from otatool.models import CheckStatus, Operation


class ArtifactTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="otatool-artifacts-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()

    def test_fake_zip_validates_without_claiming_real_signature(self) -> None:
        staged = self.root / "stage.zip"
        create_fake_zip(staged, Operation.UPGRADE_DELTA.value)
        report = FakeArtifactValidator().validate(staged, Operation.UPGRADE_DELTA)
        self.assertTrue(report.valid)
        self.assertFalse(report.signature_verified)
        self.assertFalse(report.real_ota_validated)
        self.assertEqual(report.sha256, hashlib.sha256(staged.read_bytes()).hexdigest())
        self.assertTrue(all(check.status is CheckStatus.OK for check in report.checks))

        structural = StagedArtifactValidator().validate(staged, Operation.UPGRADE_DELTA)
        self.assertTrue(structural.valid)
        self.assertFalse(structural.signature_verified)

    def test_fake_validator_rejects_missing_or_wrong_operation_marker(self) -> None:
        missing = self.root / "missing-marker.zip"
        create_fake_zip(missing, "upgrade_delta", marker=False)
        with self.assertRaises(ArtifactValidationError) as context:
            FakeArtifactValidator().validate(missing, Operation.UPGRADE_DELTA)
        self.assertEqual(context.exception.exit_code, ExitCode.ARTIFACT_ERROR)
        self.assertEqual(context.exception.details["reason"], "FAKE_ARTIFACT_MARKER_INVALID")

        wrong = self.root / "wrong-operation.zip"
        create_fake_zip(wrong, Operation.FULL.value)
        with self.assertRaises(ArtifactValidationError):
            FakeArtifactValidator().validate(wrong, Operation.UPGRADE_DELTA)

    def test_unsafe_zip_path_and_duplicate_member_are_rejected(self) -> None:
        traversal = self.root / "traversal.zip"
        with zipfile.ZipFile(traversal, "w") as archive:
            archive.writestr("../escape.txt", b"escape")
        with self.assertRaises(ArtifactValidationError) as context:
            StagedArtifactValidator().validate(traversal, Operation.FULL)
        self.assertEqual(context.exception.details["reason"], "ARCHIVE_UNSAFE_PATH")

        dot_segment = self.root / "dot-segment.zip"
        with zipfile.ZipFile(dot_segment, "w") as archive:
            archive.writestr("dir/./file.txt", b"content")
        with self.assertRaises(ArtifactValidationError) as context:
            StagedArtifactValidator().validate(dot_segment, Operation.FULL)
        self.assertEqual(context.exception.details["reason"], "ARCHIVE_UNSAFE_PATH")

        duplicate = self.root / "duplicate.zip"
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            with zipfile.ZipFile(duplicate, "w") as archive:
                archive.writestr("same.txt", b"one")
                archive.writestr("same.txt", b"two")
        with self.assertRaises(ArtifactValidationError) as context:
            StagedArtifactValidator().validate(duplicate, Operation.FULL)
        self.assertEqual(context.exception.details["reason"], "ARCHIVE_DUPLICATE_MEMBER")

    def test_symlink_zip_member_is_rejected(self) -> None:
        symlink_zip = self.root / "symlink.zip"
        info = zipfile.ZipInfo("link")
        info.create_system = 3
        info.external_attr = (stat_module.S_IFLNK | 0o777) << 16
        with zipfile.ZipFile(symlink_zip, "w") as archive:
            archive.writestr(info, b"target")
        with self.assertRaises(ArtifactValidationError) as context:
            StagedArtifactValidator().validate(symlink_zip, Operation.FULL)
        self.assertEqual(context.exception.details["reason"], "ARCHIVE_SPECIAL_OR_SYMLINK_MEMBER")

    def test_atomic_publish_no_clobber_replace_and_hash_failure(self) -> None:
        publisher = StagedArtifactPublisher()
        staged_one = self.root / "staged-one.bin"
        staged_two = self.root / "staged-two.bin"
        staged_one.write_bytes(b"first artifact bytes")
        staged_two.write_bytes(b"second artifact bytes")
        final = self.root / "published" / "artifact.zip"

        published = publisher.publish(staged_one, final)
        self.assertEqual(final.read_bytes(), staged_one.read_bytes())
        self.assertEqual(published.sha256, hashlib.sha256(staged_one.read_bytes()).hexdigest())
        self.assertEqual(list(final.parent.glob(".*.tmp")), [])

        with self.assertRaises(ArtifactPublishError):
            publisher.publish(staged_two, final)
        self.assertEqual(final.read_bytes(), staged_one.read_bytes())

        with self.assertRaises(ArtifactPublishError):
            publisher.publish(staged_two, final, expected_sha256="0" * 64, allow_replace=True)
        self.assertEqual(final.read_bytes(), staged_one.read_bytes())

        replaced = publisher.publish(staged_two, final, allow_replace=True)
        self.assertEqual(final.read_bytes(), staged_two.read_bytes())
        self.assertEqual(replaced.sha256, hashlib.sha256(staged_two.read_bytes()).hexdigest())
        self.assertEqual(list(final.parent.glob(".*.tmp")), [])

        relative = Path("relative-output.zip")
        with self.assertRaises(ArtifactPublishError):
            publisher.publish(staged_one, relative)


if __name__ == "__main__":
    unittest.main()
