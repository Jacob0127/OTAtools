"""Stable error types and exit codes for the OTAtool CLI."""

from __future__ import annotations

from enum import IntEnum
from typing import Any, Iterable


class ExitCode(IntEnum):
    """Process exit codes that callers may rely on."""

    SUCCESS = 0
    USAGE_ERROR = 2
    PROFILE_ERROR = 3
    PROFILE_NOT_VERIFIED = 4
    PREFLIGHT_FAILED = 5
    PLANNING_ERROR = 6
    INTERNAL_ERROR = 70


class OtaToolError(Exception):
    """Base error carrying a stable code and process exit status."""

    exit_code = ExitCode.INTERNAL_ERROR
    code = "OTATOOL_ERROR"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class UsageError(OtaToolError):
    exit_code = ExitCode.USAGE_ERROR
    code = "USAGE_ERROR"


class ProfileValidationError(OtaToolError):
    exit_code = ExitCode.PROFILE_ERROR
    code = "PROFILE_INVALID"

    def __init__(self, message: str, issues: Iterable[dict[str, str]] = ()) -> None:
        self.issues = list(issues)
        super().__init__(message, details={"issues": self.issues})


class ProfileNotVerifiedError(OtaToolError):
    exit_code = ExitCode.PROFILE_NOT_VERIFIED
    code = "PROFILE_NOT_VERIFIED"

    def __init__(self, profile_id: str) -> None:
        super().__init__(
            f"profile {profile_id!r} is not verified; real execution is forbidden",
            details={"profile_id": profile_id},
        )


class PreflightFailedError(OtaToolError):
    exit_code = ExitCode.PREFLIGHT_FAILED
    code = "PREFLIGHT_FAILED"

    def __init__(self, failed_check_ids: Iterable[str]) -> None:
        ids = list(failed_check_ids)
        super().__init__(
            "required preflight checks failed: " + ", ".join(ids),
            details={"failed_checks": ids},
        )


class PlanningError(OtaToolError):
    exit_code = ExitCode.PLANNING_ERROR
    code = "PLANNING_ERROR"


class InternalError(OtaToolError):
    exit_code = ExitCode.INTERNAL_ERROR
    code = "INTERNAL_ERROR"
