"""Staging validator interfaces, fake ZIP validation and atomic publication."""

from __future__ import annotations

import hashlib
import json
import os
import stat as stat_module
import tempfile
import zipfile
import copy
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from .errors import ArtifactPublishError, ArtifactValidationError
from .models import CheckResult, CheckStatus, Operation

FAKE_MARKER_NAME = "otatool-fake-artifact.json"
FAKE_ARTIFACT_FORMAT = "otatool-fake-artifact-v1"
DEFAULT_MAX_UNCOMPRESSED_BYTES = 2 * 1024 * 1024 * 1024


@dataclass(frozen=True)
class ArtifactValidationReport:
    valid: bool
    sha256: str
    size_bytes: int
    checks: tuple[CheckResult, ...]
    signature_verified: bool = False
    real_ota_validated: bool = False
    structure_valid: bool | None = None
    signature_verification_status: str = "not_performed"
    evidence: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
            "checks": [check.to_dict() for check in self.checks],
            "signature_verified": self.signature_verified,
            "real_ota_validated": self.real_ota_validated,
            "structure_valid": self.structure_valid,
            "signature_verification_status": self.signature_verification_status,
            "evidence": copy.deepcopy(self.evidence),
        }


@dataclass(frozen=True)
class PublishedArtifact:
    path: str
    sha256: str
    size_bytes: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
        }


def _check(check_id: str, ok: bool, code: str, message: str) -> CheckResult:
    return CheckResult(
        check_id=check_id,
        status=CheckStatus.OK if ok else CheckStatus.FAILED,
        required=True,
        code=code,
        message=message,
    )


def _safe_zip_name(name: str) -> bool:
    if not name or "\\" in name or "\x00" in name or any(ord(char) < 32 for char in name):
        return False
    trimmed = name.rstrip("/")
    if not trimmed or trimmed.startswith("/") or trimmed.endswith("/"):
        return False
    path = PurePosixPath(trimmed)
    if str(path) != trimmed:
        return False
    if ":" in path.parts[0]:
        return False
    return all(part not in {"", ".", ".."} for part in path.parts)


class StagedArtifactValidator:
    """Structural ZIP validator only. It never claims OTA signature verification."""

    def __init__(self, *, max_uncompressed_bytes: int = DEFAULT_MAX_UNCOMPRESSED_BYTES) -> None:
        if max_uncompressed_bytes <= 0:
            raise ValueError("max_uncompressed_bytes must be positive")
        self.max_uncompressed_bytes = max_uncompressed_bytes

    def _validate_fake_marker(self, archive: zipfile.ZipFile, operation: Operation) -> tuple[bool, str]:
        del archive, operation
        return True, "structural ZIP validation only"

    def validate(
        self,
        staged_path: str | os.PathLike[str],
        operation: Operation | str,
        *,
        raise_on_invalid: bool = True,
    ) -> ArtifactValidationReport:
        expected_operation = operation if isinstance(operation, Operation) else Operation(operation)
        path = Path(staged_path)
        try:
            info = os.lstat(str(path))
        except OSError as exc:
            raise ArtifactValidationError(f"staged artifact is missing: {path}: {exc}") from exc
        if stat_module.S_ISLNK(info.st_mode) or not stat_module.S_ISREG(info.st_mode):
            raise ArtifactValidationError(f"staged artifact must be a regular non-symlink file: {path}")
        if info.st_size <= 0:
            raise ArtifactValidationError("staged artifact is empty")
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        sha256 = digest.hexdigest()

        checks: list[CheckResult] = [
            _check("artifact.file", True, "ARTIFACT_FILE_OK", "staged artifact is a non-empty regular file")
        ]
        reason_code: str | None = None
        reason_message: str | None = None
        try:
            with zipfile.ZipFile(path, "r") as archive:
                infos = archive.infolist()
                seen: set[str] = set()
                total_size = 0
                member_count = 0
                path_failure: tuple[str, str] | None = None
                for member in infos:
                    name = member.filename
                    if not _safe_zip_name(name):
                        path_failure = ("ARCHIVE_UNSAFE_PATH", f"unsafe ZIP member path: {name!r}")
                        break
                    canonical = name.rstrip("/")
                    if canonical in seen:
                        path_failure = ("ARCHIVE_DUPLICATE_MEMBER", f"duplicate ZIP member: {canonical!r}")
                        break
                    seen.add(canonical)
                    mode = (member.external_attr >> 16) & 0xFFFF
                    file_type = stat_module.S_IFMT(mode)
                    if file_type not in (0, stat_module.S_IFREG, stat_module.S_IFDIR):
                        path_failure = ("ARCHIVE_SPECIAL_OR_SYMLINK_MEMBER", f"forbidden ZIP member type: {name!r}")
                        break
                    if member.is_dir():
                        if file_type not in (0, stat_module.S_IFDIR):
                            path_failure = ("ARCHIVE_MEMBER_TYPE_MISMATCH", f"directory member has invalid type: {name!r}")
                            break
                    else:
                        if file_type not in (0, stat_module.S_IFREG):
                            path_failure = ("ARCHIVE_MEMBER_TYPE_MISMATCH", f"file member has invalid type: {name!r}")
                            break
                        member_count += 1
                        total_size += max(0, int(member.file_size))
                    if total_size > self.max_uncompressed_bytes:
                        path_failure = ("ARCHIVE_TOO_LARGE", "total uncompressed ZIP size exceeds configured limit")
                        break
                if member_count == 0 and path_failure is None:
                    path_failure = ("ARCHIVE_EMPTY", "ZIP contains no file members")
                if path_failure is not None:
                    reason_code, reason_message = path_failure
                    checks.append(_check("archive.members", False, reason_code, reason_message))
                else:
                    checks.append(
                        _check(
                            "archive.members",
                            True,
                            "ARCHIVE_MEMBERS_OK",
                            f"ZIP contains {member_count} safe file member(s)",
                        )
                    )

                if reason_code is None:
                    bad_member = archive.testzip()
                    if bad_member is not None:
                        reason_code = "ARCHIVE_CRC_FAILED"
                        reason_message = f"ZIP CRC check failed for member: {bad_member}"
                        checks.append(_check("archive.crc", False, reason_code, reason_message))
                    else:
                        checks.append(_check("archive.crc", True, "ARCHIVE_CRC_OK", "ZIP CRC check passed"))

                if reason_code is None:
                    marker_ok, marker_message = self._validate_fake_marker(archive, expected_operation)
                    checks.append(
                        _check(
                            "artifact.validator",
                            marker_ok,
                            "ARTIFACT_VALIDATOR_OK" if marker_ok else "FAKE_ARTIFACT_MARKER_INVALID",
                            marker_message,
                        )
                    )
                    if not marker_ok:
                        reason_code = "FAKE_ARTIFACT_MARKER_INVALID"
                        reason_message = marker_message
        except (zipfile.BadZipFile, zipfile.LargeZipFile, RuntimeError, OSError, ValueError) as exc:
            reason_code = "ARCHIVE_INVALID"
            reason_message = f"staged artifact is not a readable valid ZIP: {exc}"
            checks.append(_check("archive.zip", False, reason_code, reason_message))

        valid = reason_code is None
        report = ArtifactValidationReport(
            valid=valid,
            sha256=sha256,
            size_bytes=info.st_size,
            checks=tuple(checks),
            signature_verified=False,
            real_ota_validated=False,
        )
        if not valid and raise_on_invalid:
            raise ArtifactValidationError(
                f"{reason_code}: {reason_message}",
                details={
                    "reason": reason_code,
                    "path": str(path),
                    "signature_verified": False,
                    "real_ota_validated": False,
                },
            )
        return report


class FakeArtifactValidator(StagedArtifactValidator):
    """Test-only validator requiring the fake artifact marker; still not real OTA verification."""

    def _validate_fake_marker(self, archive: zipfile.ZipFile, operation: Operation) -> tuple[bool, str]:
        try:
            info = archive.getinfo(FAKE_MARKER_NAME)
        except KeyError:
            return False, f"fake ZIP is missing {FAKE_MARKER_NAME}"
        if info.file_size > 65536:
            return False, "fake artifact marker is too large"
        try:
            payload = json.loads(archive.read(info).decode("utf-8"))
        except (KeyError, UnicodeDecodeError, json.JSONDecodeError, RuntimeError) as exc:
            return False, f"fake artifact marker is invalid JSON: {exc}"
        if not isinstance(payload, dict) or payload.get("format") != FAKE_ARTIFACT_FORMAT:
            return False, "fake artifact marker has an unsupported format"
        if payload.get("operation") != operation.value:
            return False, "fake artifact marker operation does not match the requested operation"
        return True, "fake artifact marker matches; this is not real OTA validation"


class StagedArtifactPublisher:
    """Publishes a verified staged artifact atomically via same-directory replacement."""

    def publish(
        self,
        staged_path: str | os.PathLike[str],
        final_path: str | os.PathLike[str],
        *,
        expected_sha256: str | None = None,
        allow_replace: bool = False,
    ) -> PublishedArtifact:
        staged = Path(staged_path)
        final = Path(final_path)
        try:
            staged_info = os.lstat(str(staged))
        except OSError as exc:
            raise ArtifactPublishError(f"staged artifact is missing: {staged}: {exc}") from exc
        if stat_module.S_ISLNK(staged_info.st_mode) or not stat_module.S_ISREG(staged_info.st_mode):
            raise ArtifactPublishError("staged artifact must be a regular non-symlink file")
        if not final.is_absolute():
            raise ArtifactPublishError(f"final artifact path must be absolute: {final}")
        if os.path.lexists(str(final)):
            if final.is_dir() and not final.is_symlink():
                raise ArtifactPublishError(f"final artifact path is a directory: {final}")
            if not allow_replace:
                raise ArtifactPublishError(f"final artifact already exists: {final}")

        digest = hashlib.sha256()
        size = 0
        with open(staged, "rb") as reader:
            for chunk in iter(lambda: reader.read(1024 * 1024), b""):
                digest.update(chunk)
                size += len(chunk)
        staged_sha256 = digest.hexdigest()
        if expected_sha256 is not None and staged_sha256 != expected_sha256:
            raise ArtifactPublishError(
                "staged artifact hash changed before publication",
                details={"expected": expected_sha256, "actual": staged_sha256},
            )

        try:
            final.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ArtifactPublishError(f"cannot create artifact parent directory: {exc}") from exc
        descriptor, temporary_name = tempfile.mkstemp(
            prefix="." + final.name + ".otatool-",
            suffix=".tmp",
            dir=str(final.parent),
        )
        temporary = Path(temporary_name)
        try:
            with open(staged, "rb") as reader, os.fdopen(descriptor, "wb") as writer:
                copied = hashlib.sha256()
                while True:
                    chunk = reader.read(1024 * 1024)
                    if not chunk:
                        break
                    copied.update(chunk)
                    writer.write(chunk)
                writer.flush()
                os.fsync(writer.fileno())
            if copied.hexdigest() != staged_sha256:
                raise ArtifactPublishError("staged artifact changed during publication")
            if os.name != "nt":
                os.chmod(str(temporary), 0o644)
            elif allow_replace and os.path.lexists(str(final)) and not final.is_symlink():
                os.chmod(str(final), stat_module.S_IWRITE | stat_module.S_IREAD)
            if allow_replace:
                os.replace(str(temporary), str(final))
            else:
                try:
                    os.link(str(temporary), str(final))
                except FileExistsError as exc:
                    raise ArtifactPublishError(f"final artifact already exists: {final}") from exc
                except OSError:
                    if os.path.lexists(str(final)):
                        raise ArtifactPublishError(f"final artifact already exists: {final}")
                    os.replace(str(temporary), str(final))
                else:
                    temporary.unlink()
            if os.name != "nt":
                try:
                    directory_fd = os.open(str(final.parent), os.O_RDONLY)
                    try:
                        os.fsync(directory_fd)
                    finally:
                        os.close(directory_fd)
                except OSError:
                    pass
            return PublishedArtifact(
                path=str(final.resolve(strict=False)),
                sha256=staged_sha256,
                size_bytes=size,
            )
        except ArtifactPublishError:
            raise
        except OSError as exc:
            raise ArtifactPublishError(f"atomic artifact publication failed: {exc}") from exc
        finally:
            if temporary.exists():
                try:
                    temporary.unlink()
                except OSError:
                    pass
