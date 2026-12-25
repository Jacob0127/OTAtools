"""Domain models shared by the CLI, preflight, planner and future runners."""

from __future__ import annotations

import copy
import hashlib
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Operation(str, Enum):
    UPGRADE_DELTA = "upgrade_delta"
    FULL = "full"
    DOWNGRADE_WIPE = "downgrade_wipe"
    DOWNGRADE_KEEP = "downgrade_keep"


OPERATION_INPUTS: dict[Operation, tuple[str, ...]] = {
    Operation.FULL: ("target_package",),
    Operation.UPGRADE_DELTA: ("base_package", "target_package"),
    Operation.DOWNGRADE_WIPE: ("base_package", "target_package"),
    Operation.DOWNGRADE_KEEP: ("base_package", "target_package"),
}

DOWNGRADE_WIPE_CONFIRMATION_TOKEN = "DOWNGRADE_WIPE"


class CheckStatus(str, Enum):
    OK = "ok"
    WARNING = "warning"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass(frozen=True)
class CheckResult:
    check_id: str
    status: CheckStatus
    required: bool
    code: str
    message: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "check_id": self.check_id,
            "status": self.status.value,
            "required": self.required,
            "code": self.code,
            "message": self.message,
            "details": self.details,
        }


@dataclass(frozen=True)
class ExecutableProfile:
    path: str
    sha256: str | None = None

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {"path": self.path}
        if self.sha256 is not None:
            result["sha256"] = self.sha256
        return result


@dataclass(frozen=True)
class SupportingToolProfile:
    relative_path: str
    sha256: str
    size_bytes: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "relative_path": self.relative_path,
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
        }


@dataclass(frozen=True)
class ToolchainProfile:
    toolchain_version: int
    tools_dir: str
    executable: ExecutableProfile
    cwd: str
    key_prefix: str
    outputs: dict[Operation, str]
    write_dirs: tuple[str, ...]
    source_kind: str | None = None
    supporting_tools: dict[str, SupportingToolProfile] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "toolchain_version": self.toolchain_version,
            "tools_dir": self.tools_dir,
            "executable": self.executable.to_dict(),
            "cwd": self.cwd,
            "key_prefix": self.key_prefix,
            "outputs": {op.value: self.outputs[op] for op in Operation if op in self.outputs},
            "write_dirs": list(self.write_dirs),
        }
        if self.source_kind is not None:
            result["source_kind"] = self.source_kind
        if self.supporting_tools:
            result["supporting_tools"] = {
                name: tool.to_dict() for name, tool in sorted(self.supporting_tools.items())
            }
        return result


@dataclass(frozen=True)
class ProjectProfile:
    schema_version: int
    profile_id: str
    platform: str
    android_major: int
    soc: str
    source_project: str
    sys_dir: str | None
    out_dir: str | None
    lunch: str
    tools_archive: str | None
    tools_sha256: str | None
    key_dir: str
    jobs: int | None
    supported_operations: tuple[Operation, ...]
    verified: bool
    min_free_bytes: int | None
    toolchain: ToolchainProfile
    blocked_operations: dict[Operation, tuple[str, ...]] = field(default_factory=dict)
    signing_certificate_fingerprint: str | None = None
    signing_certificate_fingerprint_algorithm: str | None = None
    signing_certificate_der_sha1: str | None = None
    signing_public_key_spki_sha256: str | None = None
    signature_verifier: dict[str, Any] | None = None
    runtime: dict[str, Any] = field(default_factory=dict)
    evidence: dict[str, Any] = field(default_factory=dict)
    project_facts: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "schema_version": self.schema_version,
            "profile_id": self.profile_id,
            "platform": self.platform,
            "android_major": self.android_major,
            "soc": self.soc,
            "source_project": self.source_project,
            "sys_dir": self.sys_dir,
            "out_dir": self.out_dir,
            "lunch": self.lunch,
            "key_dir": self.key_dir,
            "jobs": self.jobs,
            "supported_operations": [op.value for op in self.supported_operations],
            "verified": self.verified,
            "min_free_bytes": self.min_free_bytes,
            "toolchain": self.toolchain.to_dict(),
        }
        if self.tools_archive is not None:
            result["tools_archive"] = self.tools_archive
        if self.tools_sha256 is not None:
            result["tools_sha256"] = self.tools_sha256
        if self.schema_version >= 2:
            result["blocked_operations"] = {
                operation.value: list(reasons) for operation, reasons in self.blocked_operations.items()
            }
            result["signing_certificate_fingerprint"] = self.signing_certificate_fingerprint
            if self.signing_certificate_fingerprint_algorithm is not None:
                result["signing_certificate_fingerprint_algorithm"] = self.signing_certificate_fingerprint_algorithm
            if self.signing_certificate_der_sha1 is not None:
                result["signing_certificate_der_sha1"] = self.signing_certificate_der_sha1
            if self.signing_public_key_spki_sha256 is not None:
                result["signing_public_key_spki_sha256"] = self.signing_public_key_spki_sha256
            if self.signature_verifier is not None:
                result["signature_verifier"] = copy.deepcopy(self.signature_verifier)
            result["runtime"] = copy.deepcopy(self.runtime)
            result["evidence"] = copy.deepcopy(self.evidence)
            if self.project_facts:
                result["project_facts"] = copy.deepcopy(self.project_facts)
        return result


@dataclass(frozen=True)
class PackageRequest:
    profile: ProjectProfile
    operation: Operation
    inputs: dict[str, str]
    output_dir: str | None = None


@dataclass(frozen=True)
class InputFingerprint:
    name: str
    path: str
    sha256: str
    size_bytes: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "path": self.path,
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
        }


@dataclass(frozen=True)
class PreflightReport:
    checks: tuple[CheckResult, ...]
    input_fingerprints: dict[str, InputFingerprint] = field(default_factory=dict)
    tools_archive_sha256: str | None = None
    tool_sha256: str | None = None
    disk_free_bytes: int | None = None

    @property
    def ok(self) -> bool:
        return not any(check.required and check.status is CheckStatus.FAILED for check in self.checks)

    @property
    def failed_required_ids(self) -> list[str]:
        return [
            check.check_id
            for check in self.checks
            if check.required and check.status is CheckStatus.FAILED
        ]

    @property
    def warnings(self) -> list[str]:
        return [check.message for check in self.checks if check.status is CheckStatus.WARNING]

    def to_checks(self) -> list[dict[str, Any]]:
        return [check.to_dict() for check in self.checks]


@dataclass(frozen=True)
class JobPlan:
    plan_version: int
    profile_schema_version: int
    profile_id: str
    operation: Operation
    toolchain_version: int
    toolchain_source_kind: str | None
    argv: tuple[str, ...]
    cwd: str
    inputs: tuple[InputFingerprint, ...]
    output_path: str
    write_dirs: tuple[str, ...]
    tools_archive: str | None
    tools_archive_sha256: str | None
    tool_path: str
    tool_sha256: str | None
    jobs: int | None
    destructive: bool
    warnings: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "plan_version": self.plan_version,
            "profile_schema_version": self.profile_schema_version,
            "profile_id": self.profile_id,
            "operation": self.operation.value,
            "toolchain_version": self.toolchain_version,
            "toolchain_source_kind": self.toolchain_source_kind,
            "argv": list(self.argv),
            "cwd": self.cwd,
            "shell": False,
            "inputs": [item.to_dict() for item in self.inputs],
            "input_hashes": {item.name: item.sha256 for item in self.inputs},
            "output_path": self.output_path,
            "write_dirs": list(self.write_dirs),
            "tools_archive": self.tools_archive,
            "tools_archive_sha256": self.tools_archive_sha256,
            "tool_path": self.tool_path,
            "tool_sha256": self.tool_sha256,
            "jobs": self.jobs,
            "destructive": self.destructive,
            "confirmation_required": self.destructive,
            "confirmation_token_sha256": (
                hashlib.sha256(DOWNGRADE_WIPE_CONFIRMATION_TOKEN.encode("utf-8")).hexdigest()
                if self.destructive
                else None
            ),
            "warnings": list(self.warnings),
        }
