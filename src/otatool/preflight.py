"""Read-only preflight checks for a concrete package request."""

from __future__ import annotations

import hashlib
import ntpath
import os
import posixpath
import shutil
import stat as stat_module
from pathlib import Path
from typing import Any, Protocol

from .errors import PreflightFailedError
from .models import (
    OPERATION_INPUTS,
    CheckResult,
    CheckStatus,
    InputFingerprint,
    Operation,
    PackageRequest,
    PreflightReport,
)
from .profile import is_within, path_flavor, resolve_profile_for_output


class Probe(Protocol):
    def stat(self, path: str) -> os.stat_result:
        ...

    def access(self, path: str, mode: int) -> bool:
        ...

    def disk_usage(self, path: str) -> Any:
        ...

    def sha256(self, path: str) -> str:
        ...


def hash_file(path: str | os.PathLike[str]) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class SystemProbe:
    """Real filesystem probe. Key directories are only passed to stat/access."""

    def stat(self, path: str) -> os.stat_result:
        return os.stat(path)

    def access(self, path: str, mode: int) -> bool:
        return os.access(path, mode)

    def disk_usage(self, path: str) -> Any:
        return shutil.disk_usage(path)

    def sha256(self, path: str) -> str:
        return hash_file(path)


def normalize_request_input(path: str, *, runtime_platform: str | None = None) -> str:
    """Resolve an input path for the native host or a declared foreign Linux runtime."""

    if runtime_platform == "linux" and os.name != "posix":
        if not isinstance(path, str) or not path.startswith("/"):
            raise ValueError("a Linux-runtime profile requires an absolute POSIX input path on this host")
        return posixpath.normpath(path)
    return str(Path(path).expanduser().resolve(strict=False))


def _nearest_existing_dir(path: str, probe: Probe) -> tuple[str | None, str | None, str | None]:
    module = ntpath if path_flavor(path) == "windows" else posixpath
    current = module.normpath(path)
    while True:
        try:
            info = probe.stat(current)
        except FileNotFoundError:
            parent = module.dirname(current)
            if parent == current:
                return None, None, "no existing ancestor directory"
            current = parent
            continue
        except OSError as exc:
            return None, None, f"cannot stat path: {exc}"
        if stat_module.S_ISDIR(info.st_mode):
            return current, current, None
        return None, current, "an existing path component is not a directory"


def run_preflight(
    request: PackageRequest,
    *,
    probe: Probe | None = None,
    raise_on_failure: bool = False,
) -> PreflightReport:
    """Run every required preflight check without creating or modifying files."""

    active_probe: Probe = probe or SystemProbe()
    out_dir_error: str | None = None
    try:
        profile = resolve_profile_for_output(request.profile, request.output_dir)
    except ValueError as exc:
        out_dir_error = str(exc)
        profile = request.profile
    toolchain = profile.toolchain
    checks: list[CheckResult] = []
    fingerprints: dict[str, InputFingerprint] = {}
    tools_archive_sha256: str | None = None
    tool_sha256: str | None = None
    disk_free_bytes: int | None = None

    def add(
        check_id: str,
        ok: bool,
        code: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
        required: bool = True,
        warning: bool = False,
    ) -> None:
        status = CheckStatus.OK if ok else (CheckStatus.WARNING if warning else CheckStatus.FAILED)
        checks.append(
            CheckResult(
                check_id=check_id,
                status=status,
                required=required,
                code=code,
                message=message,
                details=details or {},
            )
        )

    add(
        "profile.verified",
        profile.verified,
        "PROFILE_VERIFIED" if profile.verified else "PROFILE_NOT_VERIFIED",
        "profile is verified" if profile.verified else "profile is not verified; planning is allowed and real execution remains forbidden",
        required=False,
        warning=not profile.verified,
    )

    operation_supported = request.operation in profile.supported_operations and request.operation in toolchain.outputs
    blocked_reasons = profile.blocked_operations.get(request.operation, ())
    if operation_supported:
        operation_code = "OPERATION_SUPPORTED"
        operation_message = f"operation {request.operation.value} is supported by this profile"
    elif blocked_reasons:
        operation_code = "OPERATION_BLOCKED"
        operation_message = (
            f"operation {request.operation.value} is explicitly blocked: "
            + "; ".join(blocked_reasons)
        )
    else:
        operation_code = "OPERATION_UNSUPPORTED"
        operation_message = f"operation {request.operation.value} is not supported by this profile"
    add(
        "operation.supported",
        operation_supported,
        operation_code,
        operation_message,
        details={"operation": request.operation.value, "blockers": list(blocked_reasons)},
    )

    if request.operation is Operation.DOWNGRADE_WIPE:
        add(
            "operation.destructive",
            False,
            "DOWNGRADE_WIPE_DESTRUCTIVE",
            "downgrade_wipe erases user data; M2 execution must require a second explicit confirmation",
            details={"destructive": True, "confirmation_required": True},
            required=False,
            warning=True,
        )

    expected_inputs = OPERATION_INPUTS.get(request.operation, ()) if operation_supported else ()
    supplied_names = set(request.inputs)
    expected_names = set(expected_inputs)
    missing_inputs = sorted(expected_names - supplied_names)
    unknown_inputs = sorted(supplied_names - expected_names)
    inputs_complete = operation_supported and not missing_inputs and not unknown_inputs
    add(
        "operation.inputs",
        inputs_complete,
        "OPERATION_INPUTS_VALID" if inputs_complete else "OPERATION_INPUTS_INVALID",
        "all required package inputs were supplied"
        if inputs_complete
        else "package inputs do not match the fixed operation contract",
        details={
            "required": sorted(expected_names),
            "missing": missing_inputs,
            "unexpected": unknown_inputs,
        },
    )

    if out_dir_error is not None:
        add(
            "out_dir.authorized",
            False,
            "OUT_DIR_UNVERIFIED",
            out_dir_error,
            details={
                "profile_out_dir": request.profile.out_dir,
                "requested_output_dir": request.output_dir,
                "authorized_root": request.profile.runtime.get("authorized_root"),
            },
        )
        return PreflightReport(checks=tuple(checks))

    def check_directory(check_id: str, path: str, label: str) -> None:
        try:
            info = active_probe.stat(path)
        except OSError as exc:
            add(check_id, False, "DIRECTORY_MISSING", f"{label} is missing or cannot be statted: {exc}", details={"path": path})
            return
        if not stat_module.S_ISDIR(info.st_mode):
            add(check_id, False, "NOT_A_DIRECTORY", f"{label} is not a directory", details={"path": path})
            return
        if not active_probe.access(path, os.R_OK | os.X_OK):
            add(check_id, False, "DIRECTORY_PERMISSION_DENIED", f"{label} is not readable/searchable", details={"path": path})
            return
        add(check_id, True, "DIRECTORY_OK", f"{label} exists and is accessible", details={"path": path})

    check_directory("source_project.directory", profile.source_project, "source_project")
    if profile.sys_dir is not None:
        check_directory("sys_dir.directory", profile.sys_dir, "sys_dir")
    else:
        add(
            "sys_dir.directory",
            False,
            "FIELD_UNVERIFIED",
            "sys_dir is explicitly unverified for this v2 profile and is not used by the prebuilt verified workflow",
            details={"field": "sys_dir"},
            required=False,
            warning=True,
        )
    check_directory("tools_dir.directory", toolchain.tools_dir, "toolchain.tools_dir")

    archive_path = profile.tools_archive
    if archive_path is None:
        add(
            "toolchain.source_kind",
            toolchain.source_kind == "prebuilt_directory",
            "PREBUILT_DIRECTORY_SOURCE" if toolchain.source_kind == "prebuilt_directory" else "TOOLS_SOURCE_MISSING",
            "profile uses an evidenced prebuilt toolchain directory; no tools archive is required"
            if toolchain.source_kind == "prebuilt_directory"
            else "profile has neither a tools archive nor a modeled prebuilt toolchain directory",
            details={"source_kind": toolchain.source_kind, "tools_dir": toolchain.tools_dir},
        )
    else:
        archive_inside_key_dir = is_within(archive_path, profile.key_dir, allow_equal=True)
        if archive_inside_key_dir:
            add(
                "tools_archive.file",
                False,
                "TOOLS_ARCHIVE_INSIDE_KEY_DIR",
                "tools archive must not be inside key_dir",
                details={"path": archive_path},
            )
        else:
            try:
                archive_stat = active_probe.stat(archive_path)
            except OSError as exc:
                add("tools_archive.file", False, "TOOLS_ARCHIVE_MISSING", f"tools archive is missing or cannot be statted: {exc}", details={"path": archive_path})
            else:
                if not stat_module.S_ISREG(archive_stat.st_mode):
                    add("tools_archive.file", False, "TOOLS_ARCHIVE_NOT_FILE", "tools archive is not a regular file", details={"path": archive_path})
                elif not active_probe.access(archive_path, os.R_OK):
                    add("tools_archive.file", False, "TOOLS_ARCHIVE_PERMISSION_DENIED", "tools archive is not readable", details={"path": archive_path})
                else:
                    add("tools_archive.file", True, "TOOLS_ARCHIVE_OK", "tools archive exists and is readable", details={"path": archive_path, "size_bytes": archive_stat.st_size})
                    try:
                        tools_archive_sha256 = active_probe.sha256(archive_path)
                    except OSError as exc:
                        add("tools_archive.sha256", False, "TOOLS_ARCHIVE_HASH_READ_FAILED", f"cannot hash tools archive: {exc}", details={"path": archive_path})
                    else:
                        if profile.tools_sha256 is None:
                            add(
                                "tools_archive.sha256",
                                False,
                                "TOOLS_HASH_NOT_CONFIGURED",
                                "tools_sha256 is not configured; archive hash was computed but not verified",
                                details={"path": archive_path, "sha256": tools_archive_sha256},
                                required=False,
                                warning=True,
                            )
                        elif tools_archive_sha256 == profile.tools_sha256:
                            add("tools_archive.sha256", True, "TOOLS_ARCHIVE_HASH_OK", "tools archive SHA-256 matches the profile", details={"path": archive_path, "sha256": tools_archive_sha256})
                        else:
                            add(
                                "tools_archive.sha256",
                                False,
                                "TOOLS_ARCHIVE_HASH_MISMATCH",
                                "tools archive SHA-256 does not match the profile",
                                details={"path": archive_path, "expected": profile.tools_sha256, "actual": tools_archive_sha256},
                            )

    executable_path = toolchain.executable.path
    executable_inside_key_dir = is_within(executable_path, profile.key_dir, allow_equal=True)
    if executable_inside_key_dir:
        add(
            "toolchain.executable",
            False,
            "EXECUTABLE_INSIDE_KEY_DIR",
            "tool executable must not be inside key_dir",
            details={"path": executable_path},
        )
    else:
        try:
            executable_stat = active_probe.stat(executable_path)
        except OSError as exc:
            add("toolchain.executable", False, "EXECUTABLE_MISSING", f"tool executable is missing or cannot be statted: {exc}", details={"path": executable_path})
        else:
            if not stat_module.S_ISREG(executable_stat.st_mode):
                add("toolchain.executable", False, "EXECUTABLE_NOT_FILE", "tool executable is not a regular file", details={"path": executable_path})
            elif not active_probe.access(executable_path, os.X_OK | os.R_OK):
                add("toolchain.executable", False, "EXECUTABLE_PERMISSION_DENIED", "tool executable is not readable/executable", details={"path": executable_path})
            else:
                add("toolchain.executable", True, "EXECUTABLE_OK", "tool executable exists and is executable", details={"path": executable_path, "size_bytes": executable_stat.st_size})
                try:
                    tool_sha256 = active_probe.sha256(executable_path)
                except OSError as exc:
                    add("toolchain.executable.sha256", False, "TOOL_HASH_READ_FAILED", f"cannot hash tool executable: {exc}", details={"path": executable_path})
                else:
                    expected_tool_hash = toolchain.executable.sha256
                    if expected_tool_hash is None:
                        add(
                            "toolchain.executable.sha256",
                            False,
                            "TOOL_HASH_NOT_CONFIGURED",
                            "toolchain executable sha256 is not configured; hash was computed but not verified",
                            details={"path": executable_path, "sha256": tool_sha256},
                            required=False,
                            warning=True,
                        )
                    elif tool_sha256 == expected_tool_hash:
                        add("toolchain.executable.sha256", True, "TOOL_HASH_OK", "tool executable SHA-256 matches the profile", details={"path": executable_path, "sha256": tool_sha256})
                    else:
                        add(
                            "toolchain.executable.sha256",
                            False,
                            "TOOL_HASH_MISMATCH",
                            "tool executable SHA-256 does not match the profile",
                            details={"path": executable_path, "expected": expected_tool_hash, "actual": tool_sha256},
                        )

    for name in expected_inputs:
        if name not in request.inputs:
            continue
        try:
            input_path = normalize_request_input(
                request.inputs[name],
                runtime_platform=profile.runtime.get("platform"),
            )
        except (OSError, RuntimeError, ValueError) as exc:
            add(
                f"input.{name}.file",
                False,
                "INPUT_PATH_INVALID",
                f"input {name} path cannot be resolved: {exc}",
                details={"name": name},
            )
            continue
        check_prefix = f"input.{name}"
        if is_within(input_path, profile.key_dir, allow_equal=True):
            add(
                f"{check_prefix}.file",
                False,
                "INPUT_INSIDE_KEY_DIR",
                f"input {name} must not be inside key_dir",
                details={"name": name, "path": input_path},
            )
            continue
        try:
            input_stat = active_probe.stat(input_path)
        except OSError as exc:
            add(f"{check_prefix}.file", False, "INPUT_MISSING", f"input {name} is missing or cannot be statted: {exc}", details={"name": name, "path": input_path})
            continue
        if not stat_module.S_ISREG(input_stat.st_mode):
            add(f"{check_prefix}.file", False, "INPUT_NOT_FILE", f"input {name} is not a regular file", details={"name": name, "path": input_path})
            continue
        if not active_probe.access(input_path, os.R_OK):
            add(f"{check_prefix}.file", False, "INPUT_PERMISSION_DENIED", f"input {name} is not readable", details={"name": name, "path": input_path})
            continue
        add(f"{check_prefix}.file", True, "INPUT_OK", f"input {name} exists and is readable", details={"name": name, "path": input_path, "size_bytes": input_stat.st_size})
        try:
            digest = active_probe.sha256(input_path)
        except OSError as exc:
            add(f"{check_prefix}.sha256", False, "INPUT_HASH_FAILED", f"cannot hash input {name}: {exc}", details={"name": name, "path": input_path})
            continue
        fingerprint = InputFingerprint(name=name, path=input_path, sha256=digest, size_bytes=input_stat.st_size)
        fingerprints[name] = fingerprint
        add(
            f"{check_prefix}.sha256",
            True,
            "INPUT_HASH_OK",
            f"input {name} SHA-256 computed",
            details={"name": name, "path": input_path, "sha256": digest, "size_bytes": input_stat.st_size},
        )

    # Only stat and access are ever performed on key_dir. It is never opened,
    # listed, scanned or resolved through child key material.
    try:
        key_stat = active_probe.stat(profile.key_dir)
    except OSError as exc:
        add("key_dir.directory", False, "KEY_DIR_MISSING", f"key_dir is missing or cannot be statted: {exc}", details={"path": profile.key_dir})
    else:
        if not stat_module.S_ISDIR(key_stat.st_mode):
            add("key_dir.directory", False, "KEY_DIR_NOT_DIRECTORY", "key_dir is not a directory", details={"path": profile.key_dir})
        elif not active_probe.access(profile.key_dir, os.R_OK | os.X_OK):
            add("key_dir.directory", False, "KEY_DIR_PERMISSION_DENIED", "key_dir is not accessible", details={"path": profile.key_dir})
        else:
            add("key_dir.directory", True, "KEY_DIR_OK", "key_dir exists and is accessible", details={"path": profile.key_dir})

    def check_writable(check_id: str, path: str, label: str) -> str | None:
        existing, leaf, error = _nearest_existing_dir(path, active_probe)
        if error is not None or existing is None:
            add(check_id, False, "DIRECTORY_UNUSABLE", f"{label} is not a usable directory: {error}", details={"path": path, "leaf": leaf})
            return None
        if not active_probe.access(existing, os.W_OK | os.X_OK):
            add(check_id, False, "WRITE_PERMISSION_DENIED", f"{label} is not writable", details={"path": path, "existing_ancestor": existing})
            return None
        add(check_id, True, "WRITABLE", f"{label} is writable", details={"path": path, "existing_ancestor": existing})
        return existing

    writable_anchor = check_writable("out_dir.permissions", profile.out_dir, "out_dir")
    checked_write_markers = {profile.out_dir.casefold() if ":" in profile.out_dir[:3] else profile.out_dir}
    for index, write_dir in enumerate(toolchain.write_dirs):
        if path_flavor_equals(write_dir, profile.out_dir):
            continue
        check_writable(f"write_dir.{index}.permissions", write_dir, f"write_dir[{index}]")
        checked_write_markers.add(write_dir.casefold() if ":" in write_dir[:3] else write_dir)

    if toolchain.source_kind == "prebuilt_directory" and is_within(
        toolchain.cwd, toolchain.tools_dir, allow_equal=True
    ):
        check_directory("cwd.readonly_access", toolchain.cwd, "toolchain.cwd")
    else:
        check_writable("cwd.permissions", toolchain.cwd, "toolchain.cwd")

    output_path = toolchain.outputs.get(request.operation) if operation_supported else None
    if output_path is not None:
        path_module = ntpath if path_flavor(output_path) == "windows" else posixpath
        output_parent = path_module.dirname(output_path)
        pending_parents: list[str] = []
        current = output_parent
        while current and not path_flavor_equals(current, profile.out_dir):
            if not is_within(current, profile.out_dir, allow_equal=True):
                break
            marker = current.casefold() if ":" in current[:3] else current
            if marker not in checked_write_markers:
                pending_parents.append(current)
                checked_write_markers.add(marker)
            parent = path_module.dirname(current)
            if parent == current:
                break
            current = parent
        for index, parent in enumerate(reversed(pending_parents)):
            check_writable(f"output_parent.{index}.permissions", parent, f"output_parent[{index}]")

    disk_anchor = writable_anchor
    if disk_anchor is None:
        existing, _, _ = _nearest_existing_dir(profile.out_dir, active_probe)
        disk_anchor = existing
    if disk_anchor is None:
        add("disk.free", False, "DISK_USAGE_UNAVAILABLE", "cannot determine free disk space for out_dir", details={"path": profile.out_dir})
    else:
        try:
            usage = active_probe.disk_usage(disk_anchor)
        except OSError as exc:
            add("disk.free", False, "DISK_USAGE_UNAVAILABLE", f"cannot determine free disk space: {exc}", details={"path": disk_anchor})
        else:
            disk_free_bytes = int(usage.free)
            if profile.min_free_bytes is None:
                add(
                    "disk.free",
                    True,
                    "DISK_USAGE_OBSERVED",
                    "free disk space was measured; no minimum threshold is claimed as verified",
                    details={"path": disk_anchor, "available_bytes": disk_free_bytes, "minimum_bytes": None},
                )
                add(
                    "disk.minimum",
                    False,
                    "MIN_FREE_UNVERIFIED",
                    "min_free_bytes is explicitly unverified for this v2 profile",
                    details={"field": "min_free_bytes"},
                    required=False,
                    warning=True,
                )
            elif disk_free_bytes >= profile.min_free_bytes:
                add(
                    "disk.free",
                    True,
                    "DISK_SPACE_OK",
                    "free disk space meets the profile minimum",
                    details={"path": disk_anchor, "available_bytes": disk_free_bytes, "minimum_bytes": profile.min_free_bytes},
                )
            else:
                add(
                    "disk.free",
                    False,
                    "DISK_SPACE_INSUFFICIENT",
                    "free disk space is below the profile minimum",
                    details={"path": disk_anchor, "available_bytes": disk_free_bytes, "minimum_bytes": profile.min_free_bytes},
                )

    if output_path is not None:
        try:
            output_stat = active_probe.stat(output_path)
        except FileNotFoundError:
            add("output.path", True, "OUTPUT_NEW", "operation output does not exist yet", details={"path": output_path})
        except OSError as exc:
            add("output.path", False, "OUTPUT_STAT_FAILED", f"cannot stat output path: {exc}", details={"path": output_path})
        else:
            if stat_module.S_ISDIR(output_stat.st_mode):
                add("output.path", False, "OUTPUT_PATH_IS_DIRECTORY", "operation output path is an existing directory", details={"path": output_path})
            else:
                add(
                    "output.path",
                    False,
                    "OUTPUT_ALREADY_EXISTS",
                    "operation output already exists and would be overwritten",
                    details={"path": output_path},
                    required=False,
                    warning=True,
                )

    report = PreflightReport(
        checks=tuple(checks),
        input_fingerprints=fingerprints,
        tools_archive_sha256=tools_archive_sha256,
        tool_sha256=tool_sha256,
        disk_free_bytes=disk_free_bytes,
    )
    if raise_on_failure and not report.ok:
        raise PreflightFailedError(report.failed_required_ids)
    return report


def path_flavor_equals(left: str, right: str) -> bool:
    """Case-insensitive equality for Windows-style normalized paths."""

    if ":" in left[:3] or left.startswith("\\"):
        return left.casefold() == right.casefold()
    return left == right
