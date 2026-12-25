"""Content-addressed read-only toolchain snapshots and job views."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat as stat_module
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Mapping, Sequence

from .errors import ToolchainIntegrityError
from .job_store import force_rmtree

TOOLCHAIN_SCHEMA_VERSION = 1
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
MAX_SNAPSHOT_BYTES = 4 * 1024 * 1024


@dataclass(frozen=True)
class ToolchainArtifact:
    logical_path: str
    sha256: str
    size_bytes: int
    executable: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.logical_path,
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
            "executable": self.executable,
        }


@dataclass(frozen=True)
class ToolchainSnapshot:
    toolchain_id: str
    toolchain_version: int
    executable_path: str
    fingerprint: str
    artifacts: tuple[ToolchainArtifact, ...]

    def artifact(self, logical_path: str) -> ToolchainArtifact:
        for item in self.artifacts:
            if item.logical_path == logical_path:
                return item
        raise KeyError(logical_path)


@dataclass(frozen=True)
class MaterializedToolchain:
    root: str
    executable_path: str
    snapshot: ToolchainSnapshot


def _hash_file(path: Path) -> tuple[str, int]:
    with open(path, "rb") as handle:
        digest = hashlib.sha256()
        size = 0
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def _validate_logical_path(raw: str) -> str:
    if not isinstance(raw, str) or not raw or len(raw) > 512:
        raise ValueError("artifact path must be a non-empty string up to 512 characters")
    if "\\" in raw or "\x00" in raw or any(ord(char) < 32 for char in raw):
        raise ValueError(f"artifact path contains a forbidden character: {raw!r}")
    path = PurePosixPath(raw)
    if path.is_absolute() or str(path) != raw:
        raise ValueError(f"artifact path must be normalized and relative: {raw!r}")
    if ":" in path.parts[0]:
        raise ValueError(f"artifact path may not contain a drive prefix: {raw!r}")
    if any(part in {"", ".", ".."} for part in path.parts):
        raise ValueError(f"artifact path contains traversal or empty components: {raw!r}")
    return raw


def _snapshot_payload(
    toolchain_id: str,
    toolchain_version: int,
    executable_path: str,
    artifacts: tuple[ToolchainArtifact, ...],
) -> dict[str, Any]:
    return {
        "schema_version": TOOLCHAIN_SCHEMA_VERSION,
        "toolchain_id": toolchain_id,
        "toolchain_version": toolchain_version,
        "executable_path": executable_path,
        "artifacts": [item.to_dict() for item in sorted(artifacts, key=lambda item: item.logical_path)],
    }


def _canonical_bytes(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def _snapshot_fingerprint(payload: dict[str, Any]) -> str:
    return hashlib.sha256(_canonical_bytes(payload)).hexdigest()


def _fsync_directory(path: Path) -> None:
    if os.name == "nt":
        return
    try:
        descriptor = os.open(str(path), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


class ContentAddressedToolchainStore:
    """Shared, key-free, content-addressed read-only toolchain cache."""

    def __init__(self, root: str | os.PathLike[str]) -> None:
        self.root = Path(root).expanduser().resolve(strict=False)
        self.objects_root = self.root / "sha256"
        self.snapshots_root = self.root / "snapshots"

    def _object_path(self, digest: str) -> Path:
        if SHA256_RE.fullmatch(digest) is None:
            raise ValueError(f"invalid sha256 digest: {digest!r}")
        return self.objects_root / digest[:2] / digest

    def blob_path(self, digest: str) -> Path:
        return self._object_path(digest)

    def add_bytes(self, data: bytes) -> str:
        if not isinstance(data, (bytes, bytearray)):
            raise TypeError("data must be bytes")
        raw = bytes(data)
        digest = hashlib.sha256(raw).hexdigest()
        destination = self._object_path(digest)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            self._verify_blob_file(destination, digest, len(raw))
            return digest
        descriptor, temporary_name = tempfile.mkstemp(prefix=".blob-", dir=str(destination.parent))
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(raw)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(str(temporary), 0o444)
            if destination.exists():
                temporary.unlink()
                self._verify_blob_file(destination, digest, len(raw))
            else:
                os.replace(str(temporary), str(destination))
                os.chmod(str(destination), 0o444)
                _fsync_directory(destination.parent)
        except Exception:
            if temporary.exists():
                try:
                    temporary.unlink()
                except OSError:
                    pass
            raise
        return digest

    def add_file(self, source: str | os.PathLike[str], *, expected_sha256: str | None = None) -> tuple[str, int]:
        source_path = Path(source)
        try:
            info = os.lstat(str(source_path))
        except OSError as exc:
            raise ToolchainIntegrityError(f"cannot stat toolchain source {source_path}: {exc}") from exc
        if stat_module.S_ISLNK(info.st_mode) or not stat_module.S_ISREG(info.st_mode):
            raise ToolchainIntegrityError(f"toolchain source must be a regular non-symlink file: {source_path}")
        digest, size = _hash_file(source_path)
        if expected_sha256 is not None and digest != expected_sha256.lower():
            raise ToolchainIntegrityError(
                "toolchain source SHA-256 does not match expected value",
                details={"path": str(source_path), "expected": expected_sha256.lower(), "actual": digest},
            )
        destination = self._object_path(digest)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            self._verify_blob_file(destination, digest, size)
            return digest, size
        descriptor, temporary_name = tempfile.mkstemp(prefix=".blob-", dir=str(destination.parent))
        temporary = Path(temporary_name)
        try:
            source_flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
            try:
                source_descriptor = os.open(str(source_path), source_flags)
            except OSError as exc:
                raise ToolchainIntegrityError(
                    f"cannot safely reopen toolchain source {source_path}: {exc}"
                ) from exc
            with os.fdopen(source_descriptor, "rb") as reader, os.fdopen(descriptor, "wb") as writer:
                copied = hashlib.sha256()
                while True:
                    chunk = reader.read(1024 * 1024)
                    if not chunk:
                        break
                    copied.update(chunk)
                    writer.write(chunk)
                writer.flush()
                os.fsync(writer.fileno())
            if copied.hexdigest() != digest:
                raise ToolchainIntegrityError(f"toolchain source changed while being imported: {source_path}")
            os.chmod(str(temporary), 0o444)
            if destination.exists():
                temporary.unlink()
                self._verify_blob_file(destination, digest, size)
            else:
                os.replace(str(temporary), str(destination))
                os.chmod(str(destination), 0o444)
                _fsync_directory(destination.parent)
        except Exception:
            if temporary.exists():
                try:
                    temporary.unlink()
                except OSError:
                    pass
            raise
        return digest, size

    def _verify_blob_file(self, path: Path, expected_sha256: str, expected_size: int) -> None:
        try:
            info = os.lstat(str(path))
        except OSError as exc:
            raise ToolchainIntegrityError(
                f"toolchain blob is missing: {path}",
                details={"path": str(path), "expected": expected_sha256},
            ) from exc
        if stat_module.S_ISLNK(info.st_mode) or not stat_module.S_ISREG(info.st_mode):
            raise ToolchainIntegrityError(
                f"toolchain blob is not a regular file: {path}",
                details={"path": str(path)},
            )
        if info.st_size != expected_size:
            raise ToolchainIntegrityError(
                "toolchain blob size mismatch",
                details={"path": str(path), "expected_size": expected_size, "actual_size": info.st_size},
            )
        actual, _ = _hash_file(path)
        if actual != expected_sha256:
            raise ToolchainIntegrityError(
                "toolchain blob SHA-256 mismatch",
                details={"path": str(path), "expected": expected_sha256, "actual": actual},
            )
        if os.name != "nt" and (info.st_mode & 0o222) != 0:
            raise ToolchainIntegrityError(
                "toolchain blob is writable; read-only integrity is required",
                details={"path": str(path), "mode": oct(info.st_mode & 0o777)},
            )

    def import_files(
        self,
        *,
        toolchain_id: str,
        toolchain_version: int,
        executable_path: str,
        files: Mapping[str, str | os.PathLike[str]],
        executable_paths: Sequence[str] | None = None,
    ) -> ToolchainSnapshot:
        if not isinstance(toolchain_id, str) or ID_RE.fullmatch(toolchain_id) is None:
            raise ValueError("invalid toolchain_id")
        if isinstance(toolchain_version, bool) or not isinstance(toolchain_version, int) or toolchain_version <= 0:
            raise ValueError("toolchain_version must be a positive integer")
        if not isinstance(files, Mapping) or not files:
            raise ValueError("files must be a non-empty mapping of logical paths to source paths")
        normalized_executable = _validate_logical_path(executable_path)
        normalized_executables = {normalized_executable}
        if executable_paths is not None:
            normalized_executables.update(_validate_logical_path(path) for path in executable_paths)
        artifacts: list[ToolchainArtifact] = []
        seen_paths: set[str] = set()
        for raw_path in sorted(files):
            logical_path = _validate_logical_path(raw_path)
            if logical_path in seen_paths:
                raise ValueError(f"duplicate toolchain artifact path: {logical_path}")
            seen_paths.add(logical_path)
            digest, size = self.add_file(files[raw_path])
            artifacts.append(
                ToolchainArtifact(
                    logical_path=logical_path,
                    sha256=digest,
                    size_bytes=size,
                    executable=logical_path in normalized_executables,
                )
            )
        if normalized_executable not in seen_paths:
            raise ValueError("executable_path must name one of the imported files")
        missing_executables = normalized_executables - seen_paths
        if missing_executables:
            raise ValueError(
                "executable_paths must all name imported files: " + ", ".join(sorted(missing_executables))
            )
        artifact_tuple = tuple(sorted(artifacts, key=lambda item: item.logical_path))
        payload = _snapshot_payload(
            toolchain_id,
            toolchain_version,
            normalized_executable,
            artifact_tuple,
        )
        fingerprint = _snapshot_fingerprint(payload)
        self.snapshots_root.mkdir(parents=True, exist_ok=True)
        snapshot_path = self.snapshots_root / (fingerprint + ".json")
        encoded = _canonical_bytes(payload)
        if snapshot_path.exists():
            if snapshot_path.is_symlink() or snapshot_path.read_bytes() != encoded:
                raise ToolchainIntegrityError(f"existing toolchain snapshot does not match fingerprint: {fingerprint}")
            if os.name != "nt":
                os.chmod(str(snapshot_path), 0o444)
        else:
            descriptor, temporary_name = tempfile.mkstemp(prefix=".snapshot-", dir=str(self.snapshots_root))
            temporary = Path(temporary_name)
            try:
                with os.fdopen(descriptor, "wb") as handle:
                    handle.write(encoded)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.chmod(str(temporary), 0o444)
                os.replace(str(temporary), str(snapshot_path))
                os.chmod(str(snapshot_path), 0o444)
                _fsync_directory(self.snapshots_root)
            except Exception:
                if temporary.exists():
                    temporary.unlink()
                raise
        snapshot = ToolchainSnapshot(
            toolchain_id=toolchain_id,
            toolchain_version=toolchain_version,
            executable_path=normalized_executable,
            fingerprint=fingerprint,
            artifacts=artifact_tuple,
        )
        self.verify(snapshot)
        return snapshot

    def load(self, fingerprint: str) -> ToolchainSnapshot:
        if SHA256_RE.fullmatch(fingerprint) is None:
            raise ToolchainIntegrityError(f"invalid toolchain fingerprint: {fingerprint!r}")
        snapshot_path = self.snapshots_root / (fingerprint + ".json")
        try:
            info = os.lstat(str(snapshot_path))
        except OSError as exc:
            raise ToolchainIntegrityError(f"toolchain snapshot not found: {fingerprint}") from exc
        if stat_module.S_ISLNK(info.st_mode) or not stat_module.S_ISREG(info.st_mode):
            raise ToolchainIntegrityError("toolchain snapshot is not a regular file")
        if info.st_size > MAX_SNAPSHOT_BYTES:
            raise ToolchainIntegrityError("toolchain snapshot is too large")
        encoded = snapshot_path.read_bytes()
        if hashlib.sha256(encoded).hexdigest() != fingerprint:
            raise ToolchainIntegrityError("toolchain snapshot content does not match its fingerprint")
        try:
            payload = json.loads(encoded.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ToolchainIntegrityError(f"toolchain snapshot JSON is invalid: {exc}") from exc
        if not isinstance(payload, dict) or payload.get("schema_version") != TOOLCHAIN_SCHEMA_VERSION:
            raise ToolchainIntegrityError("toolchain snapshot schema version is unsupported")
        try:
            toolchain_id = str(payload["toolchain_id"])
            toolchain_version = int(payload["toolchain_version"])
            executable_path = _validate_logical_path(payload["executable_path"])
            artifacts = tuple(
                ToolchainArtifact(
                    logical_path=_validate_logical_path(item["path"]),
                    sha256=str(item["sha256"]),
                    size_bytes=int(item["size_bytes"]),
                    executable=bool(item["executable"]),
                )
                for item in payload["artifacts"]
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ToolchainIntegrityError(f"toolchain snapshot content is invalid: {exc}") from exc
        if ID_RE.fullmatch(toolchain_id) is None or toolchain_version <= 0:
            raise ToolchainIntegrityError("toolchain snapshot identity is invalid")
        if _snapshot_fingerprint(payload) != fingerprint:
            raise ToolchainIntegrityError("toolchain snapshot is not canonical")
        snapshot = ToolchainSnapshot(
            toolchain_id=toolchain_id,
            toolchain_version=toolchain_version,
            executable_path=executable_path,
            fingerprint=fingerprint,
            artifacts=tuple(sorted(artifacts, key=lambda item: item.logical_path)),
        )
        self.verify(snapshot)
        return snapshot

    def verify(self, snapshot: ToolchainSnapshot) -> None:
        payload = _snapshot_payload(
            snapshot.toolchain_id,
            snapshot.toolchain_version,
            snapshot.executable_path,
            snapshot.artifacts,
        )
        if _snapshot_fingerprint(payload) != snapshot.fingerprint:
            raise ToolchainIntegrityError("toolchain fingerprint does not match snapshot content")
        paths = {item.logical_path for item in snapshot.artifacts}
        if len(paths) != len(snapshot.artifacts):
            raise ToolchainIntegrityError("toolchain snapshot contains duplicate artifact paths")
        if snapshot.executable_path not in paths:
            raise ToolchainIntegrityError("toolchain executable is absent from snapshot artifacts")
        for item in snapshot.artifacts:
            _validate_logical_path(item.logical_path)
            if item.logical_path == snapshot.executable_path and not item.executable:
                raise ToolchainIntegrityError(
                    f"primary toolchain executable is not marked executable: {item.logical_path}"
                )
            if SHA256_RE.fullmatch(item.sha256) is None or item.size_bytes < 0:
                raise ToolchainIntegrityError(f"toolchain artifact metadata is invalid: {item.logical_path}")
            self._verify_blob_file(self._object_path(item.sha256), item.sha256, item.size_bytes)

    def materialize(
        self,
        snapshot: ToolchainSnapshot,
        destination: str | os.PathLike[str],
    ) -> MaterializedToolchain:
        self.verify(snapshot)
        target_root = Path(destination)
        if os.path.lexists(str(target_root)):
            raise ToolchainIntegrityError(f"materialization destination already exists: {target_root}")
        if not target_root.parent.is_dir():
            raise ToolchainIntegrityError(f"materialization parent directory is missing: {target_root.parent}")
        created_directories: list[Path] = []
        try:
            target_root.mkdir(mode=0o700)
            created_directories.append(target_root)
            for artifact in snapshot.artifacts:
                relative = Path(*PurePosixPath(artifact.logical_path).parts)
                destination_path = target_root / relative
                parent = destination_path.parent
                missing: list[Path] = []
                probe = parent
                while probe != target_root and not probe.exists():
                    missing.append(probe)
                    probe = probe.parent
                for directory in reversed(missing):
                    directory.mkdir(mode=0o700)
                    created_directories.append(directory)
                blob_path = self._object_path(artifact.sha256)
                with open(blob_path, "rb") as reader, open(destination_path, "xb") as writer:
                    copied = hashlib.sha256()
                    while True:
                        chunk = reader.read(1024 * 1024)
                        if not chunk:
                            break
                        copied.update(chunk)
                        writer.write(chunk)
                    writer.flush()
                    os.fsync(writer.fileno())
                if copied.hexdigest() != artifact.sha256:
                    raise ToolchainIntegrityError(
                        f"materialized toolchain artifact hash mismatch: {artifact.logical_path}"
                    )
                os.chmod(str(destination_path), 0o555 if artifact.executable else 0o444)
            for directory in sorted(set(created_directories), key=lambda item: len(item.parts), reverse=True):
                os.chmod(str(directory), 0o555)
        except Exception:
            try:
                force_rmtree(target_root)
            except OSError:
                pass
            raise
        executable = target_root / Path(*PurePosixPath(snapshot.executable_path).parts)
        return MaterializedToolchain(
            root=str(target_root),
            executable_path=str(executable),
            snapshot=snapshot,
        )
