"""Domain models for M2 jobs, manifests and stale-workspace inspection."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class JobState(str, Enum):
    CREATED = "CREATED"
    PREFLIGHT = "PREFLIGHT"
    PREPARING = "PREPARING"
    RUNNING = "RUNNING"
    VERIFYING = "VERIFYING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"

    @property
    def terminal(self) -> bool:
        return self in {JobState.SUCCEEDED, JobState.FAILED, JobState.CANCELLED}


ALLOWED_TRANSITIONS: dict[JobState, frozenset[JobState]] = {
    JobState.CREATED: frozenset({JobState.PREFLIGHT, JobState.FAILED, JobState.CANCELLED}),
    JobState.PREFLIGHT: frozenset({JobState.PREPARING, JobState.FAILED, JobState.CANCELLED}),
    JobState.PREPARING: frozenset({JobState.RUNNING, JobState.FAILED, JobState.CANCELLED}),
    JobState.RUNNING: frozenset({JobState.VERIFYING, JobState.FAILED, JobState.CANCELLED}),
    JobState.VERIFYING: frozenset({JobState.SUCCEEDED, JobState.FAILED, JobState.CANCELLED}),
    JobState.SUCCEEDED: frozenset(),
    JobState.FAILED: frozenset(),
    JobState.CANCELLED: frozenset(),
}


class CleanupStatus(str, Enum):
    PENDING = "pending"
    COMPLETE = "complete"
    FAILED = "failed"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def format_timestamp(value: datetime) -> str:
    return ensure_utc(value).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_timestamp(value: str) -> datetime:
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    parsed = datetime.fromisoformat(normalized)
    return ensure_utc(parsed)


@dataclass(frozen=True)
class CleanupRecord:
    status: CleanupStatus = CleanupStatus.PENDING
    updated_at: str = ""
    paths_removed: tuple[str, ...] = ()
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "updated_at": self.updated_at,
            "paths_removed": list(self.paths_removed),
            "error": self.error,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "CleanupRecord":
        if not isinstance(data, dict):
            return cls()
        return cls(
            status=CleanupStatus(data.get("status", CleanupStatus.PENDING.value)),
            updated_at=str(data.get("updated_at", "")),
            paths_removed=tuple(str(item) for item in data.get("paths_removed", [])),
            error=data.get("error"),
        )


@dataclass(frozen=True)
class JobManifest:
    schema_version: int
    job_id: str
    state: JobState
    revision: int
    created_at: str
    updated_at: str
    started_at: str | None
    ended_at: str | None
    duration_ms: int | None
    operation: str
    profile_id: str
    profile_verified: bool
    input_hashes: dict[str, str]
    toolchain_id: str
    toolchain_version: int
    toolchain_fingerprint: str
    signing_certificate_fingerprint: str | None
    process_returncode: int | None
    exit_code: int | None
    failure_code: str | None
    failure_message: str | None
    timeout_seconds: float | None
    confirmation: dict[str, Any]
    cleanup: CleanupRecord
    output_path: str
    output_hashes: dict[str, str]
    output_size_bytes: int | None
    logs: dict[str, str]
    owner: dict[str, Any]
    runtime: dict[str, Any]
    history: tuple[dict[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "job_id": self.job_id,
            "state": self.state.value,
            "revision": self.revision,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "duration_ms": self.duration_ms,
            "operation": self.operation,
            "profile_id": self.profile_id,
            "profile_verified": self.profile_verified,
            "input_hashes": copy.deepcopy(self.input_hashes),
            "toolchain_id": self.toolchain_id,
            "toolchain_version": self.toolchain_version,
            "toolchain_fingerprint": self.toolchain_fingerprint,
            "signing_certificate_fingerprint": self.signing_certificate_fingerprint,
            "process_returncode": self.process_returncode,
            "exit_code": self.exit_code,
            "failure_code": self.failure_code,
            "failure_message": self.failure_message,
            "timeout_seconds": self.timeout_seconds,
            "confirmation": copy.deepcopy(self.confirmation),
            "cleanup": self.cleanup.to_dict(),
            "output_path": self.output_path,
            "output_hashes": copy.deepcopy(self.output_hashes),
            "output_size_bytes": self.output_size_bytes,
            "logs": copy.deepcopy(self.logs),
            "owner": copy.deepcopy(self.owner),
            "runtime": copy.deepcopy(self.runtime),
            "history": copy.deepcopy(list(self.history)),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "JobManifest":
        if not isinstance(data, dict):
            raise ValueError("manifest root must be an object")
        return cls(
            schema_version=int(data["schema_version"]),
            job_id=str(data["job_id"]),
            state=JobState(data["state"]),
            revision=int(data["revision"]),
            created_at=str(data["created_at"]),
            updated_at=str(data["updated_at"]),
            started_at=data.get("started_at"),
            ended_at=data.get("ended_at"),
            duration_ms=data.get("duration_ms"),
            operation=str(data["operation"]),
            profile_id=str(data["profile_id"]),
            profile_verified=bool(data["profile_verified"]),
            input_hashes=dict(data.get("input_hashes", {})),
            toolchain_id=str(data["toolchain_id"]),
            toolchain_version=int(data["toolchain_version"]),
            toolchain_fingerprint=str(data["toolchain_fingerprint"]),
            signing_certificate_fingerprint=data.get("signing_certificate_fingerprint"),
            process_returncode=data.get("process_returncode"),
            exit_code=data.get("exit_code"),
            failure_code=data.get("failure_code"),
            failure_message=data.get("failure_message"),
            timeout_seconds=data.get("timeout_seconds"),
            confirmation=dict(data.get("confirmation", {})),
            cleanup=CleanupRecord.from_dict(data.get("cleanup")),
            output_path=str(data.get("output_path", "")),
            output_hashes=dict(data.get("output_hashes", {})),
            output_size_bytes=data.get("output_size_bytes"),
            logs=dict(data.get("logs", {})),
            owner=dict(data.get("owner", {})),
            runtime=dict(data.get("runtime", {})),
            history=tuple(dict(item) for item in data.get("history", [])),
        )


@dataclass(frozen=True)
class JobRecord:
    job_id: str
    state: JobState | None
    revision: int | None
    operation: str | None
    created_at: str | None
    updated_at: str | None
    cleanup_status: CleanupStatus | None
    stale: bool
    stale_reason: str | None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "state": self.state.value if self.state is not None else None,
            "revision": self.revision,
            "operation": self.operation,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "cleanup_status": self.cleanup_status.value if self.cleanup_status is not None else None,
            "stale": self.stale,
            "stale_reason": self.stale_reason,
            "error": self.error,
        }


@dataclass(frozen=True)
class StaleInfo:
    stale: bool
    reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"stale": self.stale, "reason": self.reason}


@dataclass(frozen=True)
class CleanResult:
    job_id: str
    orphan_removed: bool
    state: JobState | None
    cleanup_status: CleanupStatus
    paths_removed: tuple[str, ...]
    stale_reason: str | None
    revision: int | None
    process_group_cleanup: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "orphan_removed": self.orphan_removed,
            "state": self.state.value if self.state is not None else None,
            "cleanup_status": self.cleanup_status.value,
            "paths_removed": list(self.paths_removed),
            "stale_reason": self.stale_reason,
            "revision": self.revision,
            "process_group_cleanup": self.process_group_cleanup,
        }
