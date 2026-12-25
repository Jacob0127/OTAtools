"""Strict, versioned JSON profile loading and path normalization."""

from __future__ import annotations

import json
import ntpath
import os
import posixpath
import re
from pathlib import Path, PureWindowsPath
from typing import Any

from .errors import ProfileNotVerifiedError, ProfileValidationError
from .models import (
    ExecutableProfile,
    Operation,
    ProjectProfile,
    ToolchainProfile,
)

PROFILE_SCHEMA_VERSION = 1
TOOLCHAIN_PROFILE_VERSION = 1
DEFAULT_MIN_FREE_BYTES = 1024 ** 3
MAX_PROFILE_BYTES = 1024 * 1024

PROFILE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
SOC_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}$")
KEY_PREFIX_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
PLACEHOLDER_RE = re.compile(r"\{([^{}]+)\}")

TOP_LEVEL_REQUIRED = {
    "schema_version",
    "profile_id",
    "platform",
    "android_major",
    "soc",
    "source_project",
    "sys_dir",
    "out_dir",
    "lunch",
    "tools_archive",
    "key_dir",
    "jobs",
    "supported_operations",
    "verified",
    "toolchain",
}
TOP_LEVEL_OPTIONAL = {"tools_sha256", "min_free_bytes"}
TOOLCHAIN_REQUIRED = {
    "toolchain_version",
    "tools_dir",
    "executable",
    "cwd",
    "key_prefix",
    "outputs",
}
TOOLCHAIN_OPTIONAL = {"write_dirs"}
EXECUTABLE_REQUIRED = {"path"}
EXECUTABLE_OPTIONAL = {"sha256"}


class DuplicateKeyError(ValueError):
    """Raised when a JSON object contains the same key more than once."""


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise DuplicateKeyError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_json_constant(value: str) -> Any:
    raise ValueError(f"non-finite JSON number is not allowed: {value}")


def load_profile(path: str | os.PathLike[str]) -> ProjectProfile:
    """Read a profile JSON file strictly and validate it."""

    profile_path = Path(path)
    try:
        raw = profile_path.read_bytes()
    except OSError as exc:
        raise ProfileValidationError(
            f"cannot read profile {profile_path}: {exc}",
            [{"field": "$file", "code": "PROFILE_READ_ERROR", "message": str(exc)}],
        ) from exc
    if len(raw) > MAX_PROFILE_BYTES:
        raise ProfileValidationError(
            "profile file is larger than 1 MiB",
            [{"field": "$file", "code": "PROFILE_TOO_LARGE", "message": "maximum size is 1048576 bytes"}],
        )
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ProfileValidationError(
            "profile is not valid UTF-8",
            [{"field": "$file", "code": "PROFILE_ENCODING_ERROR", "message": str(exc)}],
        ) from exc
    try:
        data = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_json_constant,
        )
    except (json.JSONDecodeError, DuplicateKeyError, ValueError) as exc:
        raise ProfileValidationError(
            "profile is not valid strict JSON",
            [{"field": "$", "code": "PROFILE_JSON_INVALID", "message": str(exc)}],
        ) from exc
    return validate_profile_data(data)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _flavor_of(raw: str) -> str | None:
    if raw.startswith("/"):
        return "posix"
    if PureWindowsPath(raw).is_absolute():
        return "windows"
    return None


def _flavor_of_normalized(path: str) -> str:
    return "posix" if path.startswith("/") else "windows"


def _has_parent_segment(raw: str) -> bool:
    return any(part == ".." for part in re.split(r"[\\/]+", raw))


def normalize_absolute_path(raw: str) -> str:
    """Normalize a native or foreign absolute path without following dir traversal."""

    if not isinstance(raw, str) or not raw or raw != raw.strip() or "\x00" in raw:
        raise ValueError("path must be a non-empty string without surrounding whitespace or NUL")
    if _has_parent_segment(raw):
        raise ValueError("path traversal component '..' is forbidden")
    flavor = _flavor_of(raw)
    if flavor is None:
        raise ValueError("path must be absolute")
    normalized = ntpath.normpath(raw) if flavor == "windows" else posixpath.normpath(raw)
    is_native = (os.name == "nt" and flavor == "windows") or (os.name != "nt" and flavor == "posix")
    if is_native:
        try:
            normalized = str(Path(normalized).resolve(strict=False))
        except (OSError, RuntimeError) as exc:
            raise ValueError(f"cannot normalize path: {exc}") from exc
        if _flavor_of(normalized) is None:
            raise ValueError("normalized path is not absolute on this host")
    return normalized


def path_flavor(path: str) -> str:
    return _flavor_of_normalized(path)


def is_within(child: str, parent: str, *, allow_equal: bool = False) -> bool:
    """Return whether normalized child is lexically inside normalized parent."""

    child_flavor = path_flavor(child)
    parent_flavor = path_flavor(parent)
    if child_flavor != parent_flavor:
        return False
    if child_flavor == "windows":
        try:
            common = ntpath.commonpath([parent, child])
        except ValueError:
            return False
        inside = common.casefold() == parent.casefold()
        equal = child.casefold() == parent.casefold()
    else:
        common = posixpath.commonpath([parent, child])
        inside = common == parent
        equal = child == parent
    return inside and (allow_equal or not equal)


def _expand_template(raw: str, tokens: dict[str, str]) -> str:
    if not isinstance(raw, str) or not raw or raw != raw.strip() or "\x00" in raw:
        raise ValueError("path template must be a non-empty string without surrounding whitespace or NUL")
    if _has_parent_segment(raw):
        raise ValueError("directory traversal in path template is forbidden")
    names = PLACEHOLDER_RE.findall(raw)
    unknown = sorted(set(name for name in names if name not in tokens))
    if unknown:
        raise ValueError("unsupported path placeholder(s): " + ", ".join(unknown))
    expanded = PLACEHOLDER_RE.sub(lambda match: tokens[match.group(1)], raw)
    if "{" in expanded or "}" in expanded:
        raise ValueError("malformed or unsupported placeholder in path template")
    if _has_parent_segment(expanded):
        raise ValueError("directory traversal after placeholder expansion is forbidden")
    return normalize_absolute_path(expanded)


def _validate_plain_string(
    value: Any,
    field: str,
    issues: list[dict[str, str]],
    *,
    maximum: int = 256,
) -> str | None:
    if not isinstance(value, str) or not value or value != value.strip():
        issues.append({"field": field, "code": "SCHEMA_INVALID_VALUE", "message": "must be a non-empty trimmed string"})
        return None
    if len(value) > maximum or any(ord(char) < 32 or ord(char) == 127 for char in value):
        issues.append({"field": field, "code": "SCHEMA_INVALID_VALUE", "message": "contains control characters or is too long"})
        return None
    return value


def _validate_sha256(value: Any, field: str, issues: list[dict[str, str]]) -> str | None:
    if not isinstance(value, str) or SHA256_RE.fullmatch(value) is None:
        issues.append({"field": field, "code": "SCHEMA_INVALID_SHA256", "message": "must be exactly 64 hexadecimal characters"})
        return None
    return value.lower()


def _normalize_field_path(value: Any, field: str, issues: list[dict[str, str]]) -> str | None:
    if not isinstance(value, str):
        issues.append({"field": field, "code": "SCHEMA_INVALID_TYPE", "message": "must be an absolute path string"})
        return None
    try:
        return normalize_absolute_path(value)
    except ValueError as exc:
        issues.append({"field": field, "code": "SCHEMA_INVALID_PATH", "message": str(exc)})
        return None


def _check_object_keys(
    value: dict[str, Any],
    field: str,
    required: set[str],
    optional: set[str],
    issues: list[dict[str, str]],
) -> None:
    allowed = required | optional
    for key in value:
        if key not in allowed:
            issues.append({
                "field": f"{field}.{key}" if field else key,
                "code": "SCHEMA_UNKNOWN_FIELD",
                "message": "unknown field is forbidden by the strict schema",
            })
    for key in sorted(required):
        if key not in value:
            issues.append({
                "field": f"{field}.{key}" if field else key,
                "code": "SCHEMA_MISSING_FIELD",
                "message": "required field is missing",
            })


def validate_profile_data(data: Any) -> ProjectProfile:
    """Validate profile data against schema version 1 and return normalized models."""

    issues: list[dict[str, str]] = []
    if not isinstance(data, dict):
        raise ProfileValidationError(
            "profile root must be a JSON object",
            [{"field": "$", "code": "SCHEMA_INVALID_TYPE", "message": "must be an object"}],
        )

    _check_object_keys(data, "", TOP_LEVEL_REQUIRED, TOP_LEVEL_OPTIONAL, issues)

    schema_version = data.get("schema_version")
    if not _is_int(schema_version) or schema_version != PROFILE_SCHEMA_VERSION:
        issues.append({
            "field": "schema_version",
            "code": "SCHEMA_UNSUPPORTED_VERSION",
            "message": f"must be the integer {PROFILE_SCHEMA_VERSION}",
        })

    profile_id = data.get("profile_id")
    if isinstance(profile_id, str) and PROFILE_ID_RE.fullmatch(profile_id):
        pass
    else:
        issues.append({
            "field": "profile_id",
            "code": "SCHEMA_INVALID_VALUE",
            "message": "must match [a-z0-9][a-z0-9._-]{0,63}",
        })
        profile_id = None

    if data.get("platform") != "sprd":
        issues.append({"field": "platform", "code": "SCHEMA_INVALID_VALUE", "message": "must be 'sprd'"})
    platform = "sprd"

    android_major = data.get("android_major")
    if not _is_int(android_major) or android_major not in (16, 17):
        issues.append({
            "field": "android_major",
            "code": "SCHEMA_UNSUPPORTED_ANDROID_MAJOR",
            "message": "must be integer 16 or 17; other versions are outside V1 scope",
        })
        android_major = None

    soc = data.get("soc")
    if not isinstance(soc, str) or SOC_RE.fullmatch(soc) is None:
        issues.append({"field": "soc", "code": "SCHEMA_INVALID_VALUE", "message": "must be a safe SoC token"})
        soc = None
    lunch = _validate_plain_string(data.get("lunch"), "lunch", issues)

    normalized_paths: dict[str, str | None] = {}
    for field in ("source_project", "sys_dir", "out_dir", "tools_archive", "key_dir"):
        normalized_paths[field] = _normalize_field_path(data.get(field), field, issues)

    tools_sha256: str | None = None
    if "tools_sha256" in data:
        tools_sha256 = _validate_sha256(data.get("tools_sha256"), "tools_sha256", issues)

    min_free_bytes = data.get("min_free_bytes", DEFAULT_MIN_FREE_BYTES)
    if not _is_int(min_free_bytes) or min_free_bytes <= 0:
        issues.append({"field": "min_free_bytes", "code": "SCHEMA_INVALID_VALUE", "message": "must be a positive integer"})

    jobs = data.get("jobs")
    if not _is_int(jobs) or not 1 <= jobs <= 1024:
        issues.append({"field": "jobs", "code": "SCHEMA_INVALID_VALUE", "message": "must be an integer from 1 through 1024"})

    verified = data.get("verified")
    if not isinstance(verified, bool):
        issues.append({"field": "verified", "code": "SCHEMA_INVALID_TYPE", "message": "must be a boolean"})

    supported_raw = data.get("supported_operations")
    supported_operations: list[Operation] = []
    if not isinstance(supported_raw, list) or not supported_raw:
        issues.append({
            "field": "supported_operations",
            "code": "SCHEMA_INVALID_VALUE",
            "message": "must be a non-empty array of supported operations",
        })
    else:
        seen_ops: set[str] = set()
        for index, item in enumerate(supported_raw):
            field = f"supported_operations[{index}]"
            if not isinstance(item, str):
                issues.append({"field": field, "code": "SCHEMA_INVALID_TYPE", "message": "must be a string"})
                continue
            try:
                operation = Operation(item)
            except ValueError:
                issues.append({"field": field, "code": "SCHEMA_UNKNOWN_OPERATION", "message": f"unsupported operation: {item}"})
                continue
            if item in seen_ops:
                issues.append({"field": field, "code": "SCHEMA_DUPLICATE_ITEM", "message": f"duplicate operation: {item}"})
                continue
            seen_ops.add(item)
            supported_operations.append(operation)

    out_dir = normalized_paths.get("out_dir")
    key_dir = normalized_paths.get("key_dir")
    if out_dir and key_dir and (is_within(out_dir, key_dir, allow_equal=True) or is_within(key_dir, out_dir, allow_equal=True)):
        issues.append({
            "field": "out_dir",
            "code": "SCHEMA_KEY_DIR_OVERLAP",
            "message": "out_dir and key_dir must not overlap",
        })

    toolchain_raw = data.get("toolchain")
    toolchain: ToolchainProfile | None = None
    if not isinstance(toolchain_raw, dict):
        issues.append({"field": "toolchain", "code": "SCHEMA_INVALID_TYPE", "message": "must be an object"})
    else:
        _check_object_keys(toolchain_raw, "toolchain", TOOLCHAIN_REQUIRED, TOOLCHAIN_OPTIONAL, issues)

        toolchain_version = toolchain_raw.get("toolchain_version")
        if not _is_int(toolchain_version) or toolchain_version != TOOLCHAIN_PROFILE_VERSION:
            issues.append({
                "field": "toolchain.toolchain_version",
                "code": "SCHEMA_UNSUPPORTED_VERSION",
                "message": f"must be the integer {TOOLCHAIN_PROFILE_VERSION}",
            })

        tools_dir = _normalize_field_path(toolchain_raw.get("tools_dir"), "toolchain.tools_dir", issues)
        if tools_dir and key_dir and (
            is_within(tools_dir, key_dir, allow_equal=True)
            or is_within(key_dir, tools_dir, allow_equal=True)
        ):
            issues.append({
                "field": "toolchain.tools_dir",
                "code": "SCHEMA_TOOLS_KEY_OVERLAP",
                "message": "toolchain.tools_dir and key_dir must not overlap",
            })
        if normalized_paths.get("tools_archive") and key_dir and is_within(
            normalized_paths["tools_archive"], key_dir, allow_equal=True
        ):
            issues.append({
                "field": "tools_archive",
                "code": "SCHEMA_TOOLS_ARCHIVE_IN_KEY_DIR",
                "message": "tools_archive must not be inside key_dir",
            })

        executable: ExecutableProfile | None = None
        executable_raw = toolchain_raw.get("executable")
        if not isinstance(executable_raw, dict):
            issues.append({"field": "toolchain.executable", "code": "SCHEMA_INVALID_TYPE", "message": "must be an object"})
        else:
            _check_object_keys(executable_raw, "toolchain.executable", EXECUTABLE_REQUIRED, EXECUTABLE_OPTIONAL, issues)
            executable_sha: str | None = None
            if "sha256" in executable_raw:
                executable_sha = _validate_sha256(executable_raw.get("sha256"), "toolchain.executable.sha256", issues)
            executable_path: str | None = None
            raw_executable = executable_raw.get("path")
            if tools_dir is not None and isinstance(raw_executable, str):
                try:
                    expanded_executable = _expand_template(raw_executable, {"tools_dir": tools_dir})
                    if not is_within(expanded_executable, tools_dir):
                        issues.append({
                            "field": "toolchain.executable.path",
                            "code": "SCHEMA_EXECUTABLE_OUTSIDE_TOOLS_DIR",
                            "message": "executable must resolve to a file inside toolchain.tools_dir",
                        })
                    else:
                        executable_path = expanded_executable
                except ValueError as exc:
                    issues.append({
                        "field": "toolchain.executable.path",
                        "code": "SCHEMA_INVALID_PATH",
                        "message": str(exc),
                    })
            elif not isinstance(raw_executable, str):
                issues.append({"field": "toolchain.executable.path", "code": "SCHEMA_INVALID_TYPE", "message": "must be a string"})
            if executable_path is not None:
                executable = ExecutableProfile(path=executable_path, sha256=executable_sha)

        cwd: str | None = None
        raw_cwd = toolchain_raw.get("cwd")
        if out_dir is not None and isinstance(raw_cwd, str):
            try:
                expanded_cwd = _expand_template(raw_cwd, {"out_dir": out_dir})
                if not is_within(expanded_cwd, out_dir, allow_equal=True):
                    issues.append({
                        "field": "toolchain.cwd",
                        "code": "SCHEMA_CWD_OUTSIDE_OUT_DIR",
                        "message": "cwd must resolve inside out_dir",
                    })
                else:
                    cwd = expanded_cwd
            except ValueError as exc:
                issues.append({"field": "toolchain.cwd", "code": "SCHEMA_INVALID_PATH", "message": str(exc)})
        elif not isinstance(raw_cwd, str):
            issues.append({"field": "toolchain.cwd", "code": "SCHEMA_INVALID_TYPE", "message": "must be a path string"})

        key_prefix = toolchain_raw.get("key_prefix")
        if not isinstance(key_prefix, str) or KEY_PREFIX_RE.fullmatch(key_prefix) is None or ".." in key_prefix:
            issues.append({
                "field": "toolchain.key_prefix",
                "code": "SCHEMA_INVALID_KEY_PREFIX",
                "message": "must be a controlled file-name prefix without path separators or traversal",
            })
            key_prefix = None

        write_dirs: list[str] = []
        write_dirs_raw = toolchain_raw.get("write_dirs", ["{out_dir}"])
        if not isinstance(write_dirs_raw, list) or not write_dirs_raw:
            issues.append({
                "field": "toolchain.write_dirs",
                "code": "SCHEMA_INVALID_VALUE",
                "message": "must be a non-empty array of output directory paths",
            })
        elif out_dir is not None:
            seen_write_dirs: set[str] = set()
            for index, raw_write_dir in enumerate(write_dirs_raw):
                field = f"toolchain.write_dirs[{index}]"
                if not isinstance(raw_write_dir, str):
                    issues.append({"field": field, "code": "SCHEMA_INVALID_TYPE", "message": "must be a path string"})
                    continue
                try:
                    normalized_write_dir = _expand_template(raw_write_dir, {"out_dir": out_dir})
                except ValueError as exc:
                    issues.append({"field": field, "code": "SCHEMA_INVALID_PATH", "message": str(exc)})
                    continue
                if not is_within(normalized_write_dir, out_dir, allow_equal=True):
                    issues.append({
                        "field": field,
                        "code": "SCHEMA_WRITE_DIR_OUTSIDE_OUT_DIR",
                        "message": "write directory must resolve inside out_dir",
                    })
                    continue
                marker = normalized_write_dir.casefold() if path_flavor(normalized_write_dir) == "windows" else normalized_write_dir
                if marker in seen_write_dirs:
                    issues.append({"field": field, "code": "SCHEMA_DUPLICATE_ITEM", "message": "duplicate write directory"})
                    continue
                seen_write_dirs.add(marker)
                write_dirs.append(normalized_write_dir)

        outputs: dict[Operation, str] = {}
        outputs_raw = toolchain_raw.get("outputs")
        supported_set = {op.value for op in supported_operations}
        if not isinstance(outputs_raw, dict):
            issues.append({"field": "toolchain.outputs", "code": "SCHEMA_INVALID_TYPE", "message": "must be an object"})
        else:
            for key in outputs_raw:
                if key not in supported_set:
                    issues.append({
                        "field": f"toolchain.outputs.{key}",
                        "code": "SCHEMA_UNKNOWN_OUTPUT_OPERATION",
                        "message": "output key must be listed in supported_operations",
                    })
            for operation in supported_operations:
                field = f"toolchain.outputs.{operation.value}"
                if operation.value not in outputs_raw:
                    issues.append({"field": field, "code": "SCHEMA_MISSING_FIELD", "message": "output path is required for each supported operation"})
                    continue
                raw_output = outputs_raw[operation.value]
                if not isinstance(raw_output, str) or out_dir is None:
                    if not isinstance(raw_output, str):
                        issues.append({"field": field, "code": "SCHEMA_INVALID_TYPE", "message": "must be a path string"})
                    continue
                try:
                    normalized_output = _expand_template(raw_output, {"out_dir": out_dir})
                except ValueError as exc:
                    issues.append({"field": field, "code": "SCHEMA_INVALID_PATH", "message": str(exc)})
                    continue
                if not is_within(normalized_output, out_dir):
                    issues.append({
                        "field": field,
                        "code": "SCHEMA_OUTPUT_OUTSIDE_OUT_DIR",
                        "message": "output path must resolve to a file inside out_dir",
                    })
                    continue
                if write_dirs and not any(is_within(normalized_output, directory) for directory in write_dirs):
                    issues.append({
                        "field": field,
                        "code": "SCHEMA_OUTPUT_OUTSIDE_WRITE_DIRS",
                        "message": "output path must be inside a configured write directory",
                    })
                    continue
                outputs[operation] = normalized_output

        if (
            executable is not None
            and cwd is not None
            and key_prefix is not None
            and tools_dir is not None
            and write_dirs
            and len(outputs) == len(supported_operations)
        ):
            toolchain = ToolchainProfile(
                toolchain_version=TOOLCHAIN_PROFILE_VERSION,
                tools_dir=tools_dir,
                executable=executable,
                cwd=cwd,
                key_prefix=key_prefix,
                outputs=outputs,
                write_dirs=tuple(write_dirs),
            )

    if issues:
        raise ProfileValidationError("profile schema validation failed", issues)

    return ProjectProfile(
        schema_version=PROFILE_SCHEMA_VERSION,
        profile_id=profile_id,  # type: ignore[arg-type]
        platform=platform,
        android_major=android_major,  # type: ignore[arg-type]
        soc=soc,  # type: ignore[arg-type]
        source_project=normalized_paths["source_project"],  # type: ignore[arg-type]
        sys_dir=normalized_paths["sys_dir"],  # type: ignore[arg-type]
        out_dir=out_dir,  # type: ignore[arg-type]
        lunch=lunch,  # type: ignore[arg-type]
        tools_archive=normalized_paths["tools_archive"],  # type: ignore[arg-type]
        tools_sha256=tools_sha256,
        key_dir=key_dir,  # type: ignore[arg-type]
        jobs=jobs,  # type: ignore[arg-type]
        supported_operations=tuple(supported_operations),
        verified=verified,  # type: ignore[arg-type]
        min_free_bytes=min_free_bytes,  # type: ignore[arg-type]
        toolchain=toolchain,  # type: ignore[arg-type]
    )


def ensure_verified_for_execution(profile: ProjectProfile) -> None:
    """Gate every future real execution entry point."""

    if not profile.verified:
        raise ProfileNotVerifiedError(profile.profile_id)
