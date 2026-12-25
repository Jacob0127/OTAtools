"""Strict, versioned JSON profile loading and path normalization."""

from __future__ import annotations

import json
import ntpath
import os
import posixpath
import re
from dataclasses import replace
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from .errors import ProfileNotVerifiedError, ProfileValidationError
from .models import (
    ExecutableProfile,
    Operation,
    ProjectProfile,
    SupportingToolProfile,
    ToolchainProfile,
)

PROFILE_SCHEMA_VERSION = 1
PROFILE_SCHEMA_VERSION_V2 = 2
TOOLCHAIN_PROFILE_VERSION = 1
TOOLCHAIN_PROFILE_VERSION_V2 = 2
DEFAULT_MIN_FREE_BYTES = 1024 ** 3
MAX_PROFILE_BYTES = 1024 * 1024

PROFILE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
SOC_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}$")
KEY_PREFIX_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
SHA1_RE = re.compile(r"^[0-9a-fA-F]{40}$")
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
TOP_LEVEL_REQUIRED_V2 = {
    "schema_version",
    "profile_id",
    "platform",
    "android_major",
    "soc",
    "source_project",
    "sys_dir",
    "out_dir",
    "lunch",
    "key_dir",
    "jobs",
    "supported_operations",
    "verified",
    "toolchain",
    "runtime",
    "evidence",
    "blocked_operations",
    "signing_certificate_fingerprint",
}
TOP_LEVEL_OPTIONAL_V2 = {
    "min_free_bytes",
    "project_facts",
    "signing_certificate_fingerprint_algorithm",
    "signing_certificate_der_sha1",
    "signing_public_key_spki_sha256",
    "signature_verifier",
}
TOOLCHAIN_REQUIRED = {
    "toolchain_version",
    "tools_dir",
    "executable",
    "cwd",
    "key_prefix",
    "outputs",
}
TOOLCHAIN_OPTIONAL = {"write_dirs", "supporting_tools"}
TOOLCHAIN_REQUIRED_V2 = TOOLCHAIN_REQUIRED | {"source_kind"}
EXECUTABLE_REQUIRED = {"path"}
EXECUTABLE_OPTIONAL = {"sha256"}
SUPPORTING_TOOL_NAMES = {
    "target_files_from_pac",
    "ota_from_target_files",
    "add_img_to_target_files",
    "avbtool",
    "delta_generator",
    "signapk_jar",
}
SUPPORTING_TOOL_REQUIRED = {"relative_path", "sha256", "size_bytes"}
SIGNATURE_VERIFIER_REQUIRED = {
    "contract_document",
    "contract_sha256",
    "binary_basename",
    "source_archive_path",
    "source_archive_sha256",
    "source_archive_size_bytes",
    "archive_entry",
    "binary_sha256",
    "binary_size_bytes",
    "mode",
    "argv_template",
    "required_markers",
    "optional_digest_pattern",
}
RUNTIME_REQUIRED = {"host", "platform", "authorized_root", "os", "kernel", "arch"}
EVIDENCE_REQUIRED = {"branch", "commit", "document", "recorded_date", "operation_status"}
EVIDENCE_OPTIONAL = {
    "unverified_fields",
    "residual_blockers",
    "evidence_job_root",
    "evidence_output_dir",
    "immutable_evidence_job_roots",
    "supporting_documents",
    "handoff_json_sha256",
}
PROJECT_FACTS_ALLOWED = {
    "name",
    "target_project",
    "build_variant",
    "package_build_type",
    "build_number",
    "git_branch",
    "git_commit",
    "android_release",
    "sdk",
    "logical_project",
    "chip",
    "target_product",
    "product_model",
    "brand",
    "package_build_flavor",
    "package_build_tags",
}
COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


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


def _validate_sha1(value: Any, field: str, issues: list[dict[str, str]]) -> str | None:
    if not isinstance(value, str) or SHA1_RE.fullmatch(value) is None:
        issues.append({"field": field, "code": "SCHEMA_INVALID_SHA1", "message": "must be exactly 40 hexadecimal characters"})
        return None
    return value.lower()


def _validate_certificate_fingerprint(
    value: Any,
    field: str,
    issues: list[dict[str, str]],
) -> str | None:
    if not isinstance(value, str):
        issues.append({
            "field": field,
            "code": "SCHEMA_INVALID_TYPE",
            "message": "must be a 40-hex SHA-1 or 64-hex SHA-256 certificate fingerprint string",
        })
        return None
    normalized = value.replace(":", "").lower()
    if SHA1_RE.fullmatch(normalized) is None and SHA256_RE.fullmatch(normalized) is None:
        issues.append({
            "field": field,
            "code": "SCHEMA_INVALID_FINGERPRINT",
            "message": "must be 40 or 64 hexadecimal characters, optionally colon-separated",
        })
        return None
    return normalized


def _normalize_field_path(value: Any, field: str, issues: list[dict[str, str]]) -> str | None:
    if not isinstance(value, str):
        issues.append({"field": field, "code": "SCHEMA_INVALID_TYPE", "message": "must be an absolute path string"})
        return None
    try:
        return normalize_absolute_path(value)
    except ValueError as exc:
        issues.append({"field": field, "code": "SCHEMA_INVALID_PATH", "message": str(exc)})
        return None


def _validate_relative_posix_path(value: Any, field: str, issues: list[dict[str, str]]) -> str | None:
    if not isinstance(value, str) or not value or value != value.strip() or "\\" in value or "\x00" in value:
        issues.append({"field": field, "code": "SCHEMA_INVALID_PATH", "message": "must be a normalized relative POSIX path"})
        return None
    parsed = PurePosixPath(value)
    if parsed.is_absolute() or str(parsed) != value or any(part in {"", ".", ".."} for part in parsed.parts):
        issues.append({"field": field, "code": "SCHEMA_INVALID_PATH", "message": "must be a normalized relative POSIX path without traversal"})
        return None
    return value


def _validate_supporting_tools_v2(
    data: Any,
    tools_dir: str | None,
    issues: list[dict[str, str]],
) -> dict[str, SupportingToolProfile]:
    result: dict[str, SupportingToolProfile] = {}
    if data is None:
        return result
    if not isinstance(data, dict):
        issues.append({"field": "toolchain.supporting_tools", "code": "SCHEMA_INVALID_TYPE", "message": "must be an object"})
        return result
    for name, raw_item in data.items():
        field = f"toolchain.supporting_tools.{name}"
        if name not in SUPPORTING_TOOL_NAMES:
            issues.append({"field": field, "code": "SCHEMA_UNKNOWN_FIELD", "message": "unknown supporting tool name"})
            continue
        if not isinstance(raw_item, dict):
            issues.append({"field": field, "code": "SCHEMA_INVALID_TYPE", "message": "must be an object"})
            continue
        _check_object_keys(raw_item, field, SUPPORTING_TOOL_REQUIRED, set(), issues)
        relative = _validate_relative_posix_path(raw_item.get("relative_path"), f"{field}.relative_path", issues)
        if relative is not None and tools_dir is not None:
            joined = posixpath.join(tools_dir, relative) if path_flavor(tools_dir) == "posix" else ntpath.join(tools_dir, *relative.split("/"))
            if not is_within(joined, tools_dir):
                issues.append({"field": f"{field}.relative_path", "code": "SCHEMA_SUPPORTING_TOOL_OUTSIDE_TOOLS_DIR", "message": "supporting tool must stay inside toolchain.tools_dir"})
        sha256 = _validate_sha256(raw_item.get("sha256"), f"{field}.sha256", issues)
        size_bytes = raw_item.get("size_bytes")
        if not _is_int(size_bytes) or size_bytes <= 0:
            issues.append({"field": f"{field}.size_bytes", "code": "SCHEMA_INVALID_VALUE", "message": "must be a positive integer"})
            size_bytes = None
        if relative is not None and sha256 is not None and size_bytes is not None:
            result[name] = SupportingToolProfile(relative_path=relative, sha256=sha256, size_bytes=size_bytes)
    return result


def _validate_signature_verifier_v2(
    data: Any,
    authorized_root: str | None,
    issues: list[dict[str, str]],
) -> dict[str, Any] | None:
    if data is None:
        return None
    if not isinstance(data, dict):
        issues.append({"field": "signature_verifier", "code": "SCHEMA_INVALID_TYPE", "message": "must be an object"})
        return None
    _check_object_keys(data, "signature_verifier", SIGNATURE_VERIFIER_REQUIRED, set(), issues)
    normalized: dict[str, Any] = {}
    contract_document = _validate_plain_string(data.get("contract_document"), "signature_verifier.contract_document", issues)
    contract_sha256 = _validate_sha256(data.get("contract_sha256"), "signature_verifier.contract_sha256", issues)
    basename = _validate_plain_string(data.get("binary_basename"), "signature_verifier.binary_basename", issues, maximum=128)
    if basename is not None and KEY_PREFIX_RE.fullmatch(basename) is None:
        issues.append({"field": "signature_verifier.binary_basename", "code": "SCHEMA_INVALID_VALUE", "message": "must be a controlled file name"})
        basename = None
    source_archive = _normalize_field_path(data.get("source_archive_path"), "signature_verifier.source_archive_path", issues)
    if source_archive is not None and authorized_root is not None and not is_within(source_archive, authorized_root, allow_equal=True):
        issues.append({"field": "signature_verifier.source_archive_path", "code": "SCHEMA_PATH_OUTSIDE_RUNTIME_ROOT", "message": "verifier source archive must stay inside runtime.authorized_root"})
    source_archive_sha256 = _validate_sha256(data.get("source_archive_sha256"), "signature_verifier.source_archive_sha256", issues)
    binary_sha256 = _validate_sha256(data.get("binary_sha256"), "signature_verifier.binary_sha256", issues)
    archive_entry = _validate_relative_posix_path(data.get("archive_entry"), "signature_verifier.archive_entry", issues)
    if archive_entry is not None and basename is not None and PurePosixPath(archive_entry).name != basename:
        issues.append({"field": "signature_verifier.archive_entry", "code": "SCHEMA_SIGNATURE_ENTRY_UNVERIFIED", "message": "archive entry basename must match binary_basename"})
    for field_name in ("source_archive_size_bytes", "binary_size_bytes"):
        value = data.get(field_name)
        if not _is_int(value) or value <= 0:
            issues.append({"field": f"signature_verifier.{field_name}", "code": "SCHEMA_INVALID_VALUE", "message": "must be a positive integer"})
            value = None
        if value is not None:
            normalized[field_name] = value
    mode = data.get("mode")
    if mode != "0700":
        issues.append({"field": "signature_verifier.mode", "code": "SCHEMA_INVALID_VALUE", "message": "must be the verified mode 0700"})
    argv_template = _validate_string_list(data.get("argv_template"), "signature_verifier.argv_template", issues, allow_empty=False)
    if argv_template is not None and len(argv_template) != 3:
        issues.append({"field": "signature_verifier.argv_template", "code": "SCHEMA_INVALID_VALUE", "message": "must contain exactly the fixed three argv tokens"})
    markers = _validate_string_list(data.get("required_markers"), "signature_verifier.required_markers", issues, allow_empty=False)
    expected_markers = ["^Whole package signature VERIFIED$", "^Payload signatures VERIFIED$"]
    if markers is not None and markers != expected_markers:
        issues.append({"field": "signature_verifier.required_markers", "code": "SCHEMA_SIGNATURE_MARKERS_UNVERIFIED", "message": "must equal the two exact contract marker regexes"})
    digest_pattern = _validate_plain_string(data.get("optional_digest_pattern"), "signature_verifier.optional_digest_pattern", issues, maximum=256)
    expected_digest = "^Digest: ([0-9a-f]{64})$"
    if digest_pattern is not None and digest_pattern != expected_digest:
        issues.append({"field": "signature_verifier.optional_digest_pattern", "code": "SCHEMA_SIGNATURE_MARKERS_UNVERIFIED", "message": "must equal the contract optional digest regex"})
    if basename is not None and argv_template is not None:
        expected_argv = [
            "{job_root}/verifier/" + basename,
            "{public_certificate_path}",
            "{ota_archive_path}",
        ]
        if argv_template != expected_argv:
            issues.append({"field": "signature_verifier.argv_template", "code": "SCHEMA_SIGNATURE_ARGV_UNVERIFIED", "message": "must equal the fixed verifier certificate archive order"})
    for key, value in (
        ("contract_document", contract_document),
        ("contract_sha256", contract_sha256),
        ("binary_basename", basename),
        ("source_archive_path", source_archive),
        ("source_archive_sha256", source_archive_sha256),
        ("archive_entry", archive_entry),
        ("binary_sha256", binary_sha256),
        ("mode", mode if mode == "0700" else None),
        ("required_markers", markers),
        ("optional_digest_pattern", digest_pattern),
    ):
        if value is not None:
            normalized[key] = value
    if argv_template is not None:
        normalized["argv_template"] = argv_template
    return normalized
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


def _validate_string_list(
    value: Any,
    field: str,
    issues: list[dict[str, str]],
    *,
    allow_empty: bool,
) -> list[str] | None:
    if not isinstance(value, list):
        issues.append({"field": field, "code": "SCHEMA_INVALID_TYPE", "message": "must be an array of strings"})
        return None
    if not allow_empty and not value:
        issues.append({"field": field, "code": "SCHEMA_INVALID_VALUE", "message": "must be a non-empty array"})
        return None
    result: list[str] = []
    for index, item in enumerate(value):
        item_field = f"{field}[{index}]"
        if not isinstance(item, str) or not item or item != item.strip() or len(item) > 512:
            issues.append({
                "field": item_field,
                "code": "SCHEMA_INVALID_VALUE",
                "message": "must be a non-empty trimmed string up to 512 characters",
            })
            continue
        result.append(item)
    return result


def _validate_runtime_v2(data: Any, issues: list[dict[str, str]]) -> dict[str, Any]:
    runtime: dict[str, Any] = {}
    if not isinstance(data, dict):
        issues.append({"field": "runtime", "code": "SCHEMA_INVALID_TYPE", "message": "must be an object"})
        return runtime
    _check_object_keys(data, "runtime", RUNTIME_REQUIRED, set(), issues)
    for key in ("host", "platform", "os", "kernel", "arch"):
        value = _validate_plain_string(data.get(key), f"runtime.{key}", issues, maximum=256)
        if value is not None:
            runtime[key] = value
    if data.get("platform") != "linux":
        issues.append({"field": "runtime.platform", "code": "SCHEMA_INVALID_VALUE", "message": "must be 'linux'"})
        runtime["platform"] = "linux"
    authorized_root = _normalize_field_path(
        data.get("authorized_root"),
        "runtime.authorized_root",
        issues,
    )
    if authorized_root is not None:
        runtime["authorized_root"] = authorized_root
    return runtime


def _validate_evidence_v2(
    data: Any,
    issues: list[dict[str, str]],
) -> tuple[dict[str, Any], dict[Operation, tuple[str, ...]], dict[Operation, tuple[str, ...]]]:
    evidence: dict[str, Any] = {}
    statuses: dict[Operation, tuple[str, ...]] = {}
    status_blockers: dict[Operation, tuple[str, ...]] = {}
    if not isinstance(data, dict):
        issues.append({"field": "evidence", "code": "SCHEMA_INVALID_TYPE", "message": "must be an object"})
        return evidence, statuses, status_blockers
    _check_object_keys(data, "evidence", EVIDENCE_REQUIRED, EVIDENCE_OPTIONAL, issues)

    branch = _validate_plain_string(data.get("branch"), "evidence.branch", issues, maximum=128)
    document = _validate_plain_string(data.get("document"), "evidence.document", issues, maximum=256)
    commit = data.get("commit")
    if not isinstance(commit, str) or COMMIT_RE.fullmatch(commit) is None:
        issues.append({
            "field": "evidence.commit",
            "code": "SCHEMA_INVALID_VALUE",
            "message": "must be a 40-character lowercase Git commit hash",
        })
        commit_value = None
    else:
        commit_value = commit
    recorded_date = data.get("recorded_date")
    if not isinstance(recorded_date, str) or DATE_RE.fullmatch(recorded_date) is None:
        issues.append({
            "field": "evidence.recorded_date",
            "code": "SCHEMA_INVALID_VALUE",
            "message": "must use YYYY-MM-DD",
        })
        recorded_date_value = None
    else:
        recorded_date_value = recorded_date
    if branch is not None:
        evidence["branch"] = branch
    if commit_value is not None:
        evidence["commit"] = commit_value
    if document is not None:
        evidence["document"] = document
    if recorded_date_value is not None:
        evidence["recorded_date"] = recorded_date_value

    operation_raw = data.get("operation_status")
    operation_status_serialized: dict[str, Any] = {}
    if not isinstance(operation_raw, dict):
        issues.append({
            "field": "evidence.operation_status",
            "code": "SCHEMA_INVALID_TYPE",
            "message": "must be an object keyed by all four operations",
        })
    else:
        allowed = {operation.value for operation in Operation}
        for key in operation_raw:
            if key not in allowed:
                issues.append({
                    "field": f"evidence.operation_status.{key}",
                    "code": "SCHEMA_UNKNOWN_OPERATION",
                    "message": f"unknown operation evidence key: {key}",
                })
        for operation in Operation:
            field = f"evidence.operation_status.{operation.value}"
            item = operation_raw.get(operation.value)
            if item is None:
                issues.append({
                    "field": field,
                    "code": "SCHEMA_MISSING_FIELD",
                    "message": "operation evidence is required for every operation",
                })
                continue
            if not isinstance(item, dict):
                issues.append({"field": field, "code": "SCHEMA_INVALID_TYPE", "message": "must be an object"})
                continue
            _check_object_keys(item, field, {"status", "evidence", "blockers"}, set(), issues)
            status = item.get("status")
            if status not in {"verified", "blocked"}:
                issues.append({
                    "field": f"{field}.status",
                    "code": "SCHEMA_INVALID_VALUE",
                    "message": "must be 'verified' or 'blocked'",
                })
                status = None
            refs = _validate_string_list(item.get("evidence"), f"{field}.evidence", issues, allow_empty=True)
            blockers = _validate_string_list(item.get("blockers"), f"{field}.blockers", issues, allow_empty=True)
            if refs is not None and blockers is not None and status is not None:
                if status == "verified" and (not refs or blockers):
                    issues.append({
                        "field": field,
                        "code": "SCHEMA_OPERATION_EVIDENCE_INVALID",
                        "message": "verified operation requires non-empty evidence and no blockers",
                    })
                elif status == "blocked" and not blockers:
                    issues.append({
                        "field": field,
                        "code": "SCHEMA_OPERATION_EVIDENCE_INVALID",
                        "message": "blocked operation requires at least one explicit blocker",
                    })
                statuses[operation] = tuple(refs)
                status_blockers[operation] = tuple(blockers)
                operation_status_serialized[operation.value] = {
                    "status": status,
                    "evidence": list(refs),
                    "blockers": list(blockers),
                }
        evidence["operation_status"] = operation_status_serialized

    unverified_raw = data.get("unverified_fields", [])
    unverified_serialized: list[dict[str, str]] = []
    if not isinstance(unverified_raw, list):
        issues.append({
            "field": "evidence.unverified_fields",
            "code": "SCHEMA_INVALID_TYPE",
            "message": "must be an array of objects",
        })
    else:
        for index, item in enumerate(unverified_raw):
            field = f"evidence.unverified_fields[{index}]"
            if not isinstance(item, dict):
                issues.append({"field": field, "code": "SCHEMA_INVALID_TYPE", "message": "must be an object"})
                continue
            _check_object_keys(item, field, {"field", "status", "reason"}, set(), issues)
            item_field = _validate_plain_string(item.get("field"), f"{field}.field", issues, maximum=128)
            item_status = item.get("status")
            if item_status not in {"unverified", "observed_only"}:
                issues.append({
                    "field": f"{field}.status",
                    "code": "SCHEMA_INVALID_VALUE",
                    "message": "must be 'unverified' or 'observed_only'",
                })
                item_status = None
            reason = _validate_plain_string(item.get("reason"), f"{field}.reason", issues, maximum=512)
            if item_field is not None and item_status is not None and reason is not None:
                unverified_serialized.append({
                    "field": item_field,
                    "status": item_status,
                    "reason": reason,
                })
    evidence["unverified_fields"] = unverified_serialized

    residual = _validate_string_list(
        data.get("residual_blockers", []),
        "evidence.residual_blockers",
        issues,
        allow_empty=True,
    )
    evidence["residual_blockers"] = residual or []
    if "evidence_job_root" in data or "evidence_output_dir" in data:
        job_root = _normalize_field_path(
            data.get("evidence_job_root"),
            "evidence.evidence_job_root",
            issues,
        )
        output_dir = _normalize_field_path(
            data.get("evidence_output_dir"),
            "evidence.evidence_output_dir",
            issues,
        )
        if job_root is not None:
            evidence["evidence_job_root"] = job_root
        if output_dir is not None:
            evidence["evidence_output_dir"] = output_dir
        if job_root is not None and output_dir is not None and not is_within(output_dir, job_root):
            issues.append({
                "field": "evidence.evidence_output_dir",
                "code": "SCHEMA_EVIDENCE_OUTPUT_OUTSIDE_JOB",
                "message": "evidence_output_dir must remain inside the immutable evidence_job_root",
            })
    if "immutable_evidence_job_roots" in data:
        raw_roots = _validate_string_list(
            data.get("immutable_evidence_job_roots"),
            "evidence.immutable_evidence_job_roots",
            issues,
            allow_empty=False,
        )
        immutable_roots: list[str] = []
        seen_roots: set[str] = set()
        if raw_roots is not None:
            for index, raw_root in enumerate(raw_roots):
                normalized_root = _normalize_field_path(
                    raw_root,
                    f"evidence.immutable_evidence_job_roots[{index}]",
                    issues,
                )
                if normalized_root is None or normalized_root in seen_roots:
                    continue
                seen_roots.add(normalized_root)
                immutable_roots.append(normalized_root)
            evidence["immutable_evidence_job_roots"] = immutable_roots
            evidence_job_root = evidence.get("evidence_job_root")
            if isinstance(evidence_job_root, str) and evidence_job_root not in seen_roots:
                issues.append({
                    "field": "evidence.immutable_evidence_job_roots",
                    "code": "SCHEMA_IMMUTABLE_EVIDENCE_ROOTS_INVALID",
                    "message": "must include evidence.evidence_job_root",
                })
            evidence_output_dir = evidence.get("evidence_output_dir")
            if isinstance(evidence_output_dir, str) and not any(
                is_within(evidence_output_dir, immutable_root) for immutable_root in immutable_roots
            ):
                issues.append({
                    "field": "evidence.immutable_evidence_job_roots",
                    "code": "SCHEMA_IMMUTABLE_EVIDENCE_ROOTS_INVALID",
                    "message": "evidence_output_dir must be inside one immutable evidence job root",
                })
    if "supporting_documents" in data:
        supporting = _validate_string_list(
            data.get("supporting_documents"),
            "evidence.supporting_documents",
            issues,
            allow_empty=True,
        )
        evidence["supporting_documents"] = supporting or []
    if "handoff_json_sha256" in data:
        evidence["handoff_json_sha256"] = _validate_sha256(
            data.get("handoff_json_sha256"),
            "evidence.handoff_json_sha256",
            issues,
        )
    return evidence, statuses, status_blockers


def _validate_blocked_operations_v2(
    data: Any,
    issues: list[dict[str, str]],
) -> dict[Operation, tuple[str, ...]]:
    result: dict[Operation, tuple[str, ...]] = {}
    if not isinstance(data, dict):
        issues.append({
            "field": "blocked_operations",
            "code": "SCHEMA_INVALID_TYPE",
            "message": "must be an object keyed by blocked operations",
        })
        return result
    allowed = {operation.value for operation in Operation}
    for key, raw_reasons in data.items():
        field = f"blocked_operations.{key}"
        if key not in allowed:
            issues.append({"field": field, "code": "SCHEMA_UNKNOWN_OPERATION", "message": f"unknown operation: {key}"})
            continue
        reasons = _validate_string_list(raw_reasons, field, issues, allow_empty=False)
        if reasons is not None:
            result[Operation(key)] = tuple(reasons)
    return result


def _validate_project_facts_v2(data: Any, issues: list[dict[str, str]]) -> dict[str, str]:
    result: dict[str, str] = {}
    if data is None:
        return result
    if not isinstance(data, dict):
        issues.append({"field": "project_facts", "code": "SCHEMA_INVALID_TYPE", "message": "must be an object"})
        return result
    _check_object_keys(data, "project_facts", set(), PROJECT_FACTS_ALLOWED, issues)
    for key, value in data.items():
        if key not in PROJECT_FACTS_ALLOWED:
            continue
        validated = _validate_plain_string(value, f"project_facts.{key}", issues, maximum=256)
        if validated is not None:
            result[key] = validated
    return result


def validate_profile_data(data: Any) -> ProjectProfile:
    """Validate profile data against strict schema version 1 or version 2."""

    issues: list[dict[str, str]] = []
    if not isinstance(data, dict):
        raise ProfileValidationError(
            "profile root must be a JSON object",
            [{"field": "$", "code": "SCHEMA_INVALID_TYPE", "message": "must be an object"}],
        )

    schema_version = data.get("schema_version")
    is_v2 = _is_int(schema_version) and schema_version == PROFILE_SCHEMA_VERSION_V2
    if not _is_int(schema_version) or schema_version not in (PROFILE_SCHEMA_VERSION, PROFILE_SCHEMA_VERSION_V2):
        issues.append({
            "field": "schema_version",
            "code": "SCHEMA_UNSUPPORTED_VERSION",
            "message": f"must be integer {PROFILE_SCHEMA_VERSION} or {PROFILE_SCHEMA_VERSION_V2}",
        })
    _check_object_keys(
        data,
        "",
        TOP_LEVEL_REQUIRED_V2 if is_v2 else TOP_LEVEL_REQUIRED,
        TOP_LEVEL_OPTIONAL_V2 if is_v2 else TOP_LEVEL_OPTIONAL,
        issues,
    )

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
    common_path_fields = ("source_project", "sys_dir", "out_dir", "key_dir")
    path_fields = common_path_fields if is_v2 else common_path_fields + ("tools_archive",)
    for field in path_fields:
        if is_v2 and field in {"sys_dir", "out_dir"} and data.get(field) is None:
            normalized_paths[field] = None
        else:
            normalized_paths[field] = _normalize_field_path(data.get(field), field, issues)
    normalized_paths.setdefault("tools_archive", None)

    tools_sha256: str | None = None
    if not is_v2 and "tools_sha256" in data:
        tools_sha256 = _validate_sha256(data.get("tools_sha256"), "tools_sha256", issues)

    min_free_bytes = data.get("min_free_bytes", DEFAULT_MIN_FREE_BYTES)
    if is_v2 and min_free_bytes is None:
        pass
    elif not _is_int(min_free_bytes) or min_free_bytes <= 0:
        issues.append({"field": "min_free_bytes", "code": "SCHEMA_INVALID_VALUE", "message": "must be a positive integer"})

    jobs = data.get("jobs")
    if is_v2 and jobs is None:
        pass
    elif not _is_int(jobs) or not 1 <= jobs <= 1024:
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

    blocked_operations: dict[Operation, tuple[str, ...]] = {}
    signing_certificate_fingerprint: str | None = None
    signing_certificate_fingerprint_algorithm: str | None = None
    signing_certificate_der_sha1: str | None = None
    signing_public_key_spki_sha256: str | None = None
    signature_verifier: dict[str, Any] | None = None
    runtime: dict[str, Any] = {}
    evidence: dict[str, Any] = {}
    evidence_statuses: dict[Operation, tuple[str, ...]] = {}
    evidence_blockers: dict[Operation, tuple[str, ...]] = {}
    project_facts: dict[str, str] = {}
    if is_v2:
        runtime = _validate_runtime_v2(data.get("runtime"), issues)
        blocked_operations = _validate_blocked_operations_v2(data.get("blocked_operations"), issues)
        evidence, evidence_statuses, evidence_blockers = _validate_evidence_v2(data.get("evidence"), issues)
        signing_certificate_fingerprint = _validate_certificate_fingerprint(
            data.get("signing_certificate_fingerprint"),
            "signing_certificate_fingerprint",
            issues,
        )
        algorithm_raw = data.get("signing_certificate_fingerprint_algorithm")
        if algorithm_raw is not None:
            if algorithm_raw not in {"x509_der_sha256", "x509_der_sha1"}:
                issues.append({
                    "field": "signing_certificate_fingerprint_algorithm",
                    "code": "SCHEMA_INVALID_VALUE",
                    "message": "must be 'x509_der_sha256' or 'x509_der_sha1'",
                })
            else:
                signing_certificate_fingerprint_algorithm = algorithm_raw
        if signing_certificate_fingerprint is not None:
            if len(signing_certificate_fingerprint) == 64:
                if signing_certificate_fingerprint_algorithm not in (None, "x509_der_sha256"):
                    issues.append({
                        "field": "signing_certificate_fingerprint_algorithm",
                        "code": "SCHEMA_FINGERPRINT_ALGORITHM_MISMATCH",
                        "message": "a 64-hex fingerprint requires x509_der_sha256 (or omitted algorithm)",
                    })
            elif signing_certificate_fingerprint_algorithm != "x509_der_sha1":
                issues.append({
                    "field": "signing_certificate_fingerprint_algorithm",
                    "code": "SCHEMA_FINGERPRINT_ALGORITHM_MISMATCH",
                    "message": "a 40-hex fingerprint requires x509_der_sha1",
                })
        if "signing_public_key_spki_sha256" in data:
            signing_public_key_spki_sha256 = _validate_sha256(
                data.get("signing_public_key_spki_sha256"),
                "signing_public_key_spki_sha256",
                issues,
            )
        if "signing_certificate_der_sha1" in data:
            signing_certificate_der_sha1 = _validate_sha1(
                data.get("signing_certificate_der_sha1"),
                "signing_certificate_der_sha1",
                issues,
            )
        project_facts = _validate_project_facts_v2(data.get("project_facts"), issues)
        signature_verifier = _validate_signature_verifier_v2(
            data.get("signature_verifier"),
            runtime.get("authorized_root") if isinstance(runtime.get("authorized_root"), str) else None,
            issues,
        )

        unverified_fields = {
            item["field"]: item["status"]
            for item in evidence.get("unverified_fields", [])
            if isinstance(item, dict) and "field" in item
        }
        for nullable_field in ("sys_dir", "out_dir", "jobs", "min_free_bytes"):
            if data.get(nullable_field) is None and nullable_field not in unverified_fields:
                issues.append({
                    "field": nullable_field,
                    "code": "SCHEMA_UNVERIFIED_FIELD_NOT_DECLARED",
                    "message": "null/unresolved v2 field must be declared in evidence.unverified_fields",
                })

        supported_set = {operation for operation in supported_operations}
        expected_blocked = set(Operation) - supported_set
        if set(blocked_operations) != expected_blocked:
            issues.append({
                "field": "blocked_operations",
                "code": "SCHEMA_BLOCKED_OPERATIONS_MISMATCH",
                "message": "blocked_operations keys must be exactly all operations not listed in supported_operations",
            })
        for operation in Operation:
            if operation in supported_set:
                if (
                    evidence_statuses.get(operation) is None
                    or not evidence_statuses.get(operation)
                    or evidence_blockers.get(operation)
                ):
                    issues.append({
                        "field": f"evidence.operation_status.{operation.value}",
                        "code": "SCHEMA_OPERATION_EVIDENCE_MISMATCH",
                        "message": "supported operation must have status=verified, non-empty evidence, and no blockers",
                    })
            else:
                if not evidence_blockers.get(operation):
                    issues.append({
                        "field": f"evidence.operation_status.{operation.value}",
                        "code": "SCHEMA_OPERATION_EVIDENCE_MISMATCH",
                        "message": "unsupported operation must have status=blocked and explicit blockers",
                    })
                elif operation in blocked_operations and evidence_blockers.get(operation) != blocked_operations.get(operation):
                    issues.append({
                        "field": f"blocked_operations.{operation.value}",
                        "code": "SCHEMA_BLOCKED_OPERATION_MISMATCH",
                        "message": "blocked_operations reasons must match evidence.operation_status blockers",
                    })
        if verified is True and any(
            not evidence_statuses.get(operation) or evidence_blockers.get(operation)
            for operation in supported_operations
        ):
            issues.append({
                "field": "verified",
                "code": "SCHEMA_VERIFICATION_CONFLICT",
                "message": "verified=true requires every supported operation to have verified real evidence",
            })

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
    supporting_tools: dict[str, SupportingToolProfile] = {}
    if not isinstance(toolchain_raw, dict):
        issues.append({"field": "toolchain", "code": "SCHEMA_INVALID_TYPE", "message": "must be an object"})
    else:
        _check_object_keys(
            toolchain_raw,
            "toolchain",
            TOOLCHAIN_REQUIRED_V2 if is_v2 else TOOLCHAIN_REQUIRED,
            TOOLCHAIN_OPTIONAL,
            issues,
        )

        toolchain_version = toolchain_raw.get("toolchain_version")
        expected_toolchain_version = TOOLCHAIN_PROFILE_VERSION_V2 if is_v2 else TOOLCHAIN_PROFILE_VERSION
        if not _is_int(toolchain_version) or toolchain_version != expected_toolchain_version:
            issues.append({
                "field": "toolchain.toolchain_version",
                "code": "SCHEMA_UNSUPPORTED_VERSION",
                "message": f"must be the integer {expected_toolchain_version} for schema version {schema_version}",
            })

        tools_dir = _normalize_field_path(toolchain_raw.get("tools_dir"), "toolchain.tools_dir", issues)
        source_kind: str | None = None
        if is_v2:
            raw_source_kind = toolchain_raw.get("source_kind")
            if raw_source_kind != "prebuilt_directory":
                issues.append({
                    "field": "toolchain.source_kind",
                    "code": "SCHEMA_INVALID_VALUE",
                    "message": "schema version 2 currently requires source_kind='prebuilt_directory'",
                })
            else:
                source_kind = raw_source_kind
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
            elif is_v2:
                issues.append({
                    "field": "toolchain.executable.sha256",
                    "code": "SCHEMA_MISSING_FIELD",
                    "message": "schema version 2 prebuilt toolchains require the executable SHA-256",
                })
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

        if is_v2:
            supporting_tools = _validate_supporting_tools_v2(
                toolchain_raw.get("supporting_tools"),
                tools_dir,
                issues,
            )

        cwd: str | None = None
        raw_cwd = toolchain_raw.get("cwd")
        if isinstance(raw_cwd, str) and (out_dir is not None or (is_v2 and tools_dir is not None)):
            try:
                cwd_tokens: dict[str, str] = {}
                if out_dir is not None:
                    cwd_tokens["out_dir"] = out_dir
                if is_v2 and tools_dir is not None:
                    cwd_tokens["tools_dir"] = tools_dir
                expanded_cwd = _expand_template(raw_cwd, cwd_tokens)
                cwd_allowed = is_within(expanded_cwd, out_dir, allow_equal=True) if out_dir is not None else False
                if is_v2 and tools_dir is not None:
                    cwd_allowed = cwd_allowed or is_within(expanded_cwd, tools_dir, allow_equal=True)
                if not cwd_allowed:
                    issues.append({
                        "field": "toolchain.cwd",
                        "code": "SCHEMA_CWD_OUTSIDE_ALLOWED_ROOTS" if is_v2 else "SCHEMA_CWD_OUTSIDE_OUT_DIR",
                        "message": "cwd must resolve inside out_dir or, for v2 prebuilt toolchains, toolchain.tools_dir",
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
        deferred_write_dirs: list[str] = []
        sentinel_out_dir = "/__otatool_deferred_out_dir__"
        write_dirs_raw = toolchain_raw.get("write_dirs", ["{out_dir}"])
        if not isinstance(write_dirs_raw, list) or not write_dirs_raw:
            issues.append({
                "field": "toolchain.write_dirs",
                "code": "SCHEMA_INVALID_VALUE",
                "message": "must be a non-empty array of output directory paths",
            })
        elif out_dir is None and is_v2:
            seen_write_dirs: set[str] = set()
            for index, raw_write_dir in enumerate(write_dirs_raw):
                field = f"toolchain.write_dirs[{index}]"
                if not isinstance(raw_write_dir, str):
                    issues.append({"field": field, "code": "SCHEMA_INVALID_TYPE", "message": "must be a path string"})
                    continue
                try:
                    deferred_expanded = _expand_template(raw_write_dir, {"out_dir": sentinel_out_dir})
                except ValueError as exc:
                    issues.append({"field": field, "code": "SCHEMA_INVALID_PATH", "message": str(exc)})
                    continue
                if not is_within(deferred_expanded, sentinel_out_dir, allow_equal=True):
                    issues.append({
                        "field": field,
                        "code": "SCHEMA_WRITE_DIR_OUTSIDE_OUT_DIR",
                        "message": "write directory template must resolve inside the future authorized out_dir",
                    })
                    continue
                if deferred_expanded in seen_write_dirs:
                    issues.append({"field": field, "code": "SCHEMA_DUPLICATE_ITEM", "message": "duplicate write directory"})
                    continue
                seen_write_dirs.add(deferred_expanded)
                deferred_write_dirs.append(deferred_expanded)
                write_dirs.append(raw_write_dir)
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
                if not isinstance(raw_output, str):
                    issues.append({"field": field, "code": "SCHEMA_INVALID_TYPE", "message": "must be a path string"})
                    continue
                if out_dir is None:
                    if not is_v2:
                        continue
                    try:
                        deferred_output = _expand_template(raw_output, {"out_dir": sentinel_out_dir})
                    except ValueError as exc:
                        issues.append({"field": field, "code": "SCHEMA_INVALID_PATH", "message": str(exc)})
                        continue
                    if not is_within(deferred_output, sentinel_out_dir):
                        issues.append({
                            "field": field,
                            "code": "SCHEMA_OUTPUT_OUTSIDE_OUT_DIR",
                            "message": "output template must resolve to a file inside the future authorized out_dir",
                        })
                        continue
                    if deferred_write_dirs and not any(is_within(deferred_output, directory) for directory in deferred_write_dirs):
                        issues.append({
                            "field": field,
                            "code": "SCHEMA_OUTPUT_OUTSIDE_WRITE_DIRS",
                            "message": "output template must be inside a configured write directory template",
                        })
                        continue
                    outputs[operation] = raw_output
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
                toolchain_version=expected_toolchain_version,
                tools_dir=tools_dir,
                executable=executable,
                cwd=cwd,
                key_prefix=key_prefix,
                outputs=outputs,
                write_dirs=tuple(write_dirs),
                source_kind=source_kind,
                supporting_tools=supporting_tools,
            )

    if is_v2 and isinstance(runtime.get("authorized_root"), str):
        authorized_root = runtime["authorized_root"]
        v2_paths: list[tuple[str, str]] = []
        for field in ("source_project", "sys_dir", "out_dir", "key_dir"):
            value = normalized_paths.get(field)
            if value is not None:
                v2_paths.append((field, value))
        if toolchain is not None:
            v2_paths.extend([
                ("toolchain.tools_dir", toolchain.tools_dir),
                ("toolchain.executable.path", toolchain.executable.path),
                ("toolchain.cwd", toolchain.cwd),
            ])
            if out_dir is not None:
                v2_paths.extend((f"toolchain.write_dirs[{index}]", path) for index, path in enumerate(toolchain.write_dirs))
                v2_paths.extend(
                    (f"toolchain.outputs.{operation.value}", path)
                    for operation, path in toolchain.outputs.items()
                )
        for evidence_field in ("evidence_job_root", "evidence_output_dir"):
            evidence_path = evidence.get(evidence_field)
            if isinstance(evidence_path, str):
                v2_paths.append((f"evidence.{evidence_field}", evidence_path))
        immutable_roots = evidence.get("immutable_evidence_job_roots")
        if isinstance(immutable_roots, list):
            v2_paths.extend(
                (f"evidence.immutable_evidence_job_roots[{index}]", root)
                for index, root in enumerate(immutable_roots)
                if isinstance(root, str)
            )
        for field, path in v2_paths:
            if not is_within(path, authorized_root, allow_equal=True):
                issues.append({
                    "field": field,
                    "code": "SCHEMA_PATH_OUTSIDE_RUNTIME_ROOT",
                    "message": "schema version 2 paths must stay inside runtime.authorized_root",
                })

    if issues:
        raise ProfileValidationError("profile schema validation failed", issues)

    return ProjectProfile(
        schema_version=schema_version,  # type: ignore[arg-type]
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
        blocked_operations=blocked_operations,
        signing_certificate_fingerprint=signing_certificate_fingerprint,
        signing_certificate_fingerprint_algorithm=signing_certificate_fingerprint_algorithm,
        signing_certificate_der_sha1=signing_certificate_der_sha1,
        signing_public_key_spki_sha256=signing_public_key_spki_sha256,
        signature_verifier=signature_verifier,
        runtime=runtime,
        evidence=evidence,
        project_facts=project_facts,
    )


def resolve_profile_for_output(
    profile: ProjectProfile,
    requested_out_dir: str | None,
) -> ProjectProfile:
    """Resolve an unresolved v2 out_dir to a fresh authorized directory without guessing."""

    if profile.out_dir is not None:
        if requested_out_dir is None:
            return profile
        normalized = normalize_absolute_path(requested_out_dir)
        if normalized != profile.out_dir:
            raise ValueError(
                "profile already defines out_dir; a different runtime output_dir override is not allowed"
            )
        return profile
    if profile.schema_version < PROFILE_SCHEMA_VERSION_V2:
        raise ValueError("v1 profiles must define out_dir")
    if not isinstance(requested_out_dir, str) or not requested_out_dir:
        raise ValueError(
            "profile out_dir is explicitly unverified; provide a fresh authorized output_dir at plan/run time"
        )
    normalized_out = normalize_absolute_path(requested_out_dir)
    authorized_root = runtime_authorized_root(profile)
    if authorized_root is None:
        raise ValueError("profile runtime.authorized_root is required to authorize a fresh out_dir")
    if not is_within(normalized_out, authorized_root):
        raise ValueError(
            "fresh output_dir must be strictly inside runtime.authorized_root"
        )
    for protected_name, protected_path in (
        ("key_dir", profile.key_dir),
        ("toolchain.tools_dir", profile.toolchain.tools_dir),
    ):
        if is_within(normalized_out, protected_path, allow_equal=True) or is_within(
            protected_path, normalized_out, allow_equal=True
        ):
            raise ValueError(f"fresh output_dir must not overlap {protected_name}")
    protected_evidence_roots: list[str] = []
    evidence_job_root = profile.evidence.get("evidence_job_root")
    if isinstance(evidence_job_root, str):
        protected_evidence_roots.append(evidence_job_root)
    immutable_roots = profile.evidence.get("immutable_evidence_job_roots")
    if isinstance(immutable_roots, list):
        protected_evidence_roots.extend(root for root in immutable_roots if isinstance(root, str))
    for protected_root in protected_evidence_roots:
        if is_within(normalized_out, protected_root, allow_equal=True) or is_within(
            protected_root, normalized_out, allow_equal=True
        ):
            raise ValueError("fresh output_dir must not overlap the immutable M0 evidence job directory")

    outputs: dict[Operation, str] = {}
    for operation, raw_output in profile.toolchain.outputs.items():
        expanded_output = _expand_template(raw_output, {"out_dir": normalized_out})
        if not is_within(expanded_output, normalized_out):
            raise ValueError(
                f"output template for {operation.value} escapes the fresh output_dir"
            )
        outputs[operation] = expanded_output

    write_dirs: list[str] = []
    seen_write_dirs: set[str] = set()
    for raw_write_dir in profile.toolchain.write_dirs:
        expanded_write_dir = _expand_template(raw_write_dir, {"out_dir": normalized_out})
        if not is_within(expanded_write_dir, normalized_out, allow_equal=True):
            raise ValueError("write directory template escapes the fresh output_dir")
        marker = (
            expanded_write_dir.casefold()
            if path_flavor(expanded_write_dir) == "windows"
            else expanded_write_dir
        )
        if marker not in seen_write_dirs:
            seen_write_dirs.add(marker)
            write_dirs.append(expanded_write_dir)
    for operation, output_path in outputs.items():
        if not any(is_within(output_path, directory) for directory in write_dirs):
            raise ValueError(
                f"output for {operation.value} is outside the resolved write directories"
            )
    resolved_toolchain = replace(
        profile.toolchain,
        outputs=outputs,
        write_dirs=tuple(write_dirs),
    )
    return replace(profile, out_dir=normalized_out, toolchain=resolved_toolchain)


def runtime_authorized_root(profile: ProjectProfile) -> str | None:
    value = profile.runtime.get("authorized_root") if profile.runtime else None
    return value if isinstance(value, str) else None


def ensure_verified_for_execution(profile: ProjectProfile) -> None:
    """Gate every future real execution entry point."""

    if not profile.verified:
        raise ProfileNotVerifiedError(profile.profile_id)
