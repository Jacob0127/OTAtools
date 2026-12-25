"""Real prebuilt-directory toolchain scanning, CAS import and read-only job copy."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat as stat_module
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Mapping

from .errors import ToolchainImportError, ToolchainIntegrityError
from .job_store import force_rmtree
from .toolchain import (
    ContentAddressedToolchainStore,
    MaterializedToolchain,
    ToolchainSnapshot,
)

TOOLCHAIN_MANIFEST_SCHEMA_VERSION = 1
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")

A16_KUBI_REQUIRED_EXECUTABLES: dict[str, str] = {
    "build/make/tools/releasetools/ota_from_pac_files":
        "93186d06feef919217263f3b2a6240ad3585899953cf5d23e8f00d385323789e",
    "build/make/tools/releasetools/target_files_from_pac":
        "1f8c0e77238796392e2f4cb75e56a186c5186773d29f3148d97556fd6ae17dbf",
    "out/host/linux-x86/bin/ota_from_target_files":
        "904f59e79b90e0c5ad7dd8a513afde8f52374c6a16caf13fbed9e83608688769",
    "out/host/linux-x86/bin/add_img_to_target_files":
        "c0d6031c4d32849ed2350d39ca6db750847cedc225d9bf71ed000f2dd4d812a8",
    "out/host/linux-x86/bin/avbtool":
        "f6815ec55c258720286aed36b436eda4e78973c27bc6bd36b4d9be1caa4d6973",
}


@dataclass(frozen=True)
class PrebuiltImportPolicy:
    include_roots: tuple[str, ...] = ("build", "device", "out", "Guide.txt")
    exclude_roots: tuple[str, ...] = ("T817", "release_T817")
    exclude_key_suffixes: tuple[str, ...] = (".pk8", ".pem", ".key", ".jks", ".keystore", ".p12")
    exclude_archive_suffixes: tuple[str, ...] = (".pac",)
    required_executables: Mapping[str, str] = field(
        default_factory=lambda: dict(A16_KUBI_REQUIRED_EXECUTABLES)
    )
    max_file_count: int = 20_000
    max_single_file_bytes: int = 512 * 1024 * 1024
    max_total_bytes: int = 2 * 1024 * 1024 * 1024
    reserve_free_bytes: int = 1024 * 1024 * 1024
    enforce_posix_modes: bool | None = None


@dataclass(frozen=True)
class PrebuiltToolchainFile:
    logical_path: str
    sha256: str
    size_bytes: int
    mode: int
    executable: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.logical_path,
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
            "mode": f"{self.mode & 0o777:03o}",
            "executable": self.executable,
        }


@dataclass(frozen=True)
class PrebuiltToolchainManifest:
    schema_version: int
    toolchain_id: str
    toolchain_version: int
    source_root: str
    executable_path: str
    files: tuple[PrebuiltToolchainFile, ...]
    required_executables: dict[str, str]
    file_count: int
    total_bytes: int
    excluded_key_like_count: int
    excluded_archive_count: int
    fingerprint: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "toolchain_id": self.toolchain_id,
            "toolchain_version": self.toolchain_version,
            "source_root": self.source_root,
            "executable_path": self.executable_path,
            "files": [item.to_dict() for item in self.files],
            "required_executables": dict(sorted(self.required_executables.items())),
            "file_count": self.file_count,
            "total_bytes": self.total_bytes,
            "excluded_key_like_count": self.excluded_key_like_count,
            "excluded_archive_count": self.excluded_archive_count,
            "fingerprint": self.fingerprint,
        }


@dataclass(frozen=True)
class ImportedToolchain:
    snapshot: ToolchainSnapshot
    manifest: PrebuiltToolchainManifest


def _is_link(path: Path) -> bool:
    if path.is_symlink():
        return True
    isjunction = getattr(os.path, "isjunction", None)
    return bool(isjunction and isjunction(str(path)))


def _validate_relative_root(raw: str, field_name: str) -> str:
    if not isinstance(raw, str) or not raw or "\\" in raw or "\x00" in raw:
        raise ToolchainImportError(f"{field_name} contains an invalid relative path")
    parsed = PurePosixPath(raw)
    if parsed.is_absolute() or str(parsed) != raw or any(part in {"", ".", ".."} for part in parsed.parts):
        raise ToolchainImportError(f"{field_name} must be a normalized relative path: {raw!r}")
    return raw


def _excluded(relative: str, exclusions: tuple[str, ...]) -> bool:
    return any(relative == item or relative.startswith(item + "/") for item in exclusions)


def _hash_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def _nearest_existing_directory(path: Path) -> Path | None:
    current = path
    while True:
        try:
            info = os.stat(str(current))
        except FileNotFoundError:
            if current.parent == current:
                return None
            current = current.parent
            continue
        except OSError:
            return None
        return current if stat_module.S_ISDIR(info.st_mode) else None


class RealToolchainImporter:
    """Imports a bounded key-free prebuilt directory and materializes a private copy."""

    def __init__(
        self,
        store: ContentAddressedToolchainStore,
        *,
        policy: PrebuiltImportPolicy | None = None,
        disk_usage: Callable[[str], Any] = shutil.disk_usage,
    ) -> None:
        self.store = store
        self.policy = policy or PrebuiltImportPolicy()
        self.disk_usage = disk_usage
        include_roots = tuple(_validate_relative_root(item, "include_roots") for item in self.policy.include_roots)
        exclude_roots = tuple(_validate_relative_root(item, "exclude_roots") for item in self.policy.exclude_roots)
        required: dict[str, str] = {}
        for raw_path, raw_hash in self.policy.required_executables.items():
            path = _validate_relative_root(raw_path, "required_executables")
            if not isinstance(raw_hash, str) or SHA256_RE.fullmatch(raw_hash.lower()) is None:
                raise ToolchainImportError(f"required executable hash is invalid for {path}")
            required[path] = raw_hash.lower()
        if not include_roots:
            raise ToolchainImportError("include_roots must not be empty")
        if not required:
            raise ToolchainImportError("required_executables must not be empty")
        if self.policy.max_file_count <= 0 or self.policy.max_single_file_bytes <= 0 or self.policy.max_total_bytes <= 0:
            raise ToolchainImportError("toolchain import size/count budgets must be positive")
        if self.policy.reserve_free_bytes < 0:
            raise ToolchainImportError("reserve_free_bytes must not be negative")
        self.include_roots = include_roots
        self.exclude_roots = exclude_roots
        self.required = required

    def _disk_free(self, path: Path) -> int:
        existing = _nearest_existing_directory(path)
        if existing is None:
            raise ToolchainImportError("disk budget cannot be checked because no existing ancestor directory exists")
        try:
            usage = self.disk_usage(str(existing))
        except OSError as exc:
            raise ToolchainImportError("disk usage probe failed") from exc
        return int(usage.free)

    def _check_disk_budget(self, anchor: Path, required_bytes: int, operation: str) -> None:
        free = self._disk_free(anchor)
        if free < required_bytes + self.policy.reserve_free_bytes:
            raise ToolchainImportError(
                f"{operation} exceeds disk budget",
                details={
                    "reason": "DISK_BUDGET_INSUFFICIENT",
                    "free_bytes": free,
                    "required_bytes": required_bytes,
                    "reserve_bytes": self.policy.reserve_free_bytes,
                },
            )

    def scan_prebuilt_directory(
        self,
        source_root: str | os.PathLike[str],
        *,
        toolchain_id: str,
        toolchain_version: int,
        executable_path: str,
    ) -> PrebuiltToolchainManifest:
        if ID_RE.fullmatch(toolchain_id) is None:
            raise ToolchainImportError("invalid toolchain_id")
        if isinstance(toolchain_version, bool) or not isinstance(toolchain_version, int) or toolchain_version <= 0:
            raise ToolchainImportError("toolchain_version must be a positive integer")
        principal = _validate_relative_root(executable_path, "executable_path")
        if principal not in self.required:
            raise ToolchainImportError("principal executable must be listed in required_executables")
        source = Path(source_root)
        if not source.is_absolute():
            raise ToolchainImportError("prebuilt source_root must be absolute")
        try:
            source_info = os.lstat(str(source))
        except OSError as exc:
            raise ToolchainImportError("prebuilt source_root is unavailable") from exc
        if _is_link(source):
            raise ToolchainImportError(
                "prebuilt source_root must not be a symlink",
                details={"reason": "SYMLINK_FORBIDDEN", "path": "source_root"},
            )
        if not stat_module.S_ISDIR(source_info.st_mode):
            raise ToolchainImportError(
                "prebuilt source_root must be a directory",
                details={"reason": "SPECIAL_FILE_FORBIDDEN", "path": "source_root"},
            )

        enforce_modes = self.policy.enforce_posix_modes
        if enforce_modes is None:
            enforce_modes = os.name == "posix"

        discovered: dict[str, tuple[Path, os.stat_result]] = {}
        excluded_key_like = 0
        excluded_archives = 0
        for root_name in self.include_roots:
            root_path = source / Path(*PurePosixPath(root_name).parts)
            try:
                root_info = os.lstat(str(root_path))
            except OSError as exc:
                raise ToolchainImportError(
                    f"include root is missing: {root_name}",
                    details={"reason": "INCLUDE_ROOT_MISSING", "root": root_name},
                ) from exc
            if _is_link(root_path):
                raise ToolchainImportError(
                    f"symlink is forbidden in prebuilt toolchain: {root_name}",
                    details={"reason": "SYMLINK_FORBIDDEN", "path": root_name},
                )
            if stat_module.S_ISREG(root_info.st_mode):
                relative = root_name
                if _excluded(relative, self.exclude_roots):
                    continue
                lowered = relative.lower()
                if lowered.endswith(self.policy.exclude_key_suffixes):
                    excluded_key_like += 1
                    continue
                if lowered.endswith(self.policy.exclude_archive_suffixes):
                    excluded_archives += 1
                    continue
                discovered[relative] = (root_path, root_info)
                continue
            if not stat_module.S_ISDIR(root_info.st_mode):
                raise ToolchainImportError(
                    f"include root is neither directory nor regular file: {root_name}",
                    details={"reason": "SPECIAL_FILE_FORBIDDEN", "root": root_name},
                )
            for directory, directory_names, file_names in os.walk(str(root_path), followlinks=False):
                directory_path = Path(directory)
                directory_names.sort()
                file_names.sort()
                kept_directories: list[str] = []
                for name in directory_names:
                    candidate = directory_path / name
                    relative = candidate.relative_to(source).as_posix()
                    if _excluded(relative, self.exclude_roots):
                        continue
                    if _is_link(candidate):
                        raise ToolchainImportError(
                            f"symlink directory is forbidden: {relative}",
                            details={"reason": "SYMLINK_FORBIDDEN", "path": relative},
                        )
                    kept_directories.append(name)
                directory_names[:] = kept_directories
                for name in file_names:
                    candidate = directory_path / name
                    relative = candidate.relative_to(source).as_posix()
                    if _excluded(relative, self.exclude_roots):
                        continue
                    try:
                        info = os.lstat(str(candidate))
                    except OSError as exc:
                        raise ToolchainImportError(f"cannot stat toolchain file: {relative}") from exc
                    if _is_link(candidate):
                        raise ToolchainImportError(
                            f"symlink file is forbidden: {relative}",
                            details={"reason": "SYMLINK_FORBIDDEN", "path": relative},
                        )
                    if not stat_module.S_ISREG(info.st_mode):
                        raise ToolchainImportError(
                            f"special file is forbidden: {relative}",
                            details={"reason": "SPECIAL_FILE_FORBIDDEN", "path": relative},
                        )
                    lowered = relative.lower()
                    if lowered.endswith(self.policy.exclude_key_suffixes):
                        excluded_key_like += 1
                        continue
                    if lowered.endswith(self.policy.exclude_archive_suffixes):
                        excluded_archives += 1
                        continue
                    if relative in discovered:
                        raise ToolchainImportError(f"duplicate toolchain relative path: {relative}")
                    discovered[relative] = (candidate, info)

        if len(discovered) > self.policy.max_file_count:
            raise ToolchainImportError(
                "toolchain file count exceeds budget",
                details={"reason": "FILE_COUNT_BUDGET_EXCEEDED", "file_count": len(discovered)},
            )
        total_bytes = sum(info.st_size for _, info in discovered.values())
        for relative, (_, info) in discovered.items():
            if info.st_size > self.policy.max_single_file_bytes:
                raise ToolchainImportError(
                    "toolchain file exceeds single-file budget",
                    details={"reason": "SINGLE_FILE_BUDGET_EXCEEDED", "path": relative, "size_bytes": info.st_size},
                )
        if total_bytes > self.policy.max_total_bytes:
            raise ToolchainImportError(
                "toolchain total size exceeds budget",
                details={"reason": "TOTAL_SIZE_BUDGET_EXCEEDED", "total_bytes": total_bytes},
            )

        missing_required = sorted(set(self.required) - set(discovered))
        if missing_required:
            raise ToolchainImportError(
                "required toolchain executables are missing: " + ", ".join(missing_required),
                details={"reason": "REQUIRED_EXECUTABLE_MISSING", "missing": missing_required},
            )

        files: list[PrebuiltToolchainFile] = []
        for relative in sorted(discovered):
            path, info = discovered[relative]
            is_executable = relative in self.required or (
                enforce_modes and bool(info.st_mode & 0o111)
            )
            if enforce_modes and relative in self.required and not (info.st_mode & 0o111):
                raise ToolchainImportError(
                    f"required executable lacks a POSIX execute bit: {relative}",
                    details={"reason": "EXECUTABLE_PERMISSION_MISSING", "path": relative},
                )
            digest, hashed_size = _hash_file(path)
            if hashed_size != info.st_size:
                raise ToolchainImportError(f"toolchain file changed while scanning: {relative}")
            expected_hash = self.required.get(relative)
            if expected_hash is not None and digest != expected_hash:
                raise ToolchainImportError(
                    f"required toolchain executable hash mismatch: {relative}",
                    details={
                        "reason": "REQUIRED_EXECUTABLE_HASH_MISMATCH",
                        "path": relative,
                        "expected": expected_hash,
                        "actual": digest,
                    },
                )
            files.append(
                PrebuiltToolchainFile(
                    logical_path=relative,
                    sha256=digest,
                    size_bytes=info.st_size,
                    mode=int(info.st_mode),
                    executable=bool(is_executable),
                )
            )
        canonical = {
            "schema_version": TOOLCHAIN_MANIFEST_SCHEMA_VERSION,
            "toolchain_id": toolchain_id,
            "toolchain_version": toolchain_version,
            "executable_path": principal,
            "files": [item.to_dict() for item in files],
            "required_executables": dict(sorted(self.required.items())),
        }
        fingerprint = hashlib.sha256(
            json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        return PrebuiltToolchainManifest(
            schema_version=TOOLCHAIN_MANIFEST_SCHEMA_VERSION,
            toolchain_id=toolchain_id,
            toolchain_version=toolchain_version,
            source_root=str(source),
            executable_path=principal,
            files=tuple(files),
            required_executables=dict(sorted(self.required.items())),
            file_count=len(files),
            total_bytes=total_bytes,
            excluded_key_like_count=excluded_key_like,
            excluded_archive_count=excluded_archives,
            fingerprint=fingerprint,
        )

    def import_prebuilt_directory(
        self,
        source_root: str | os.PathLike[str],
        *,
        toolchain_id: str,
        toolchain_version: int,
        executable_path: str,
    ) -> ImportedToolchain:
        manifest = self.scan_prebuilt_directory(
            source_root,
            toolchain_id=toolchain_id,
            toolchain_version=toolchain_version,
            executable_path=executable_path,
        )
        self._check_disk_budget(self.store.root, manifest.total_bytes, "toolchain CAS import")
        source = Path(manifest.source_root)
        mapping = {
            item.logical_path: source / Path(*PurePosixPath(item.logical_path).parts)
            for item in manifest.files
        }
        preexisting_blobs = {
            item.sha256
            for item in manifest.files
            if self.store.blob_path(item.sha256).exists()
        }
        try:
            snapshot = self.store.import_files(
                toolchain_id=toolchain_id,
                toolchain_version=toolchain_version,
                executable_path=manifest.executable_path,
                files=mapping,
                executable_paths=[item.logical_path for item in manifest.files if item.executable],
            )
            self.store.verify(snapshot)
        except Exception as exc:
            for item in manifest.files:
                if item.sha256 in preexisting_blobs:
                    continue
                try:
                    force_rmtree(self.store.blob_path(item.sha256))
                except OSError:
                    pass
            if isinstance(exc, ToolchainIntegrityError):
                raise
            raise ToolchainImportError("toolchain CAS import failed; partial job copies were removed") from exc
        return ImportedToolchain(snapshot=snapshot, manifest=manifest)

    def verify(self, snapshot: ToolchainSnapshot) -> None:
        self.store.verify(snapshot)

    def materialize(
        self,
        snapshot: ToolchainSnapshot,
        destination: str | os.PathLike[str],
    ) -> MaterializedToolchain:
        self.store.verify(snapshot)
        total_bytes = sum(item.size_bytes for item in snapshot.artifacts)
        destination_path = Path(destination)
        self._check_disk_budget(destination_path.parent, total_bytes, "job-private toolchain copy")
        try:
            return self.store.materialize(snapshot, destination_path)
        except Exception as exc:
            try:
                force_rmtree(destination_path)
            except OSError:
                pass
            if isinstance(exc, ToolchainIntegrityError):
                raise
            raise ToolchainImportError("job-private toolchain materialization failed and was cleaned") from exc
