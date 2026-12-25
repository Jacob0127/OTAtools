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
    CONFIRMATION_REQUIRED = 7
    JOB_EXECUTION_FAILED = 8
    JOB_TIMED_OUT = 9
    JOB_CANCELLED = 10
    ARTIFACT_ERROR = 11
    JOB_STATE_ERROR = 12
    JOB_NOT_FOUND = 13
    CLEANUP_FAILED = 14
    POLICY_VIOLATION = 15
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


class ConfirmationRequiredError(OtaToolError):
    exit_code = ExitCode.CONFIRMATION_REQUIRED
    code = "CONFIRMATION_REQUIRED"

    def __init__(self, operation: str) -> None:
        super().__init__(
            f"operation {operation!r} requires an explicit second confirmation",
            details={"operation": operation},
        )


class PolicyViolationError(OtaToolError):
    exit_code = ExitCode.POLICY_VIOLATION
    code = "POLICY_VIOLATION"


class JobStateError(OtaToolError):
    exit_code = ExitCode.JOB_STATE_ERROR
    code = "JOB_STATE_ERROR"


class JobNotFoundError(OtaToolError):
    exit_code = ExitCode.JOB_NOT_FOUND
    code = "JOB_NOT_FOUND"


class CleanupFailedError(OtaToolError):
    exit_code = ExitCode.CLEANUP_FAILED
    code = "CLEANUP_FAILED"


class ArtifactError(OtaToolError):
    exit_code = ExitCode.ARTIFACT_ERROR
    code = "ARTIFACT_ERROR"


class ArtifactValidationError(ArtifactError):
    code = "ARTIFACT_VALIDATION_FAILED"


class ArtifactPublishError(ArtifactError):
    code = "ARTIFACT_PUBLISH_FAILED"


class ToolchainIntegrityError(OtaToolError):
    exit_code = ExitCode.PREFLIGHT_FAILED
    code = "TOOLCHAIN_INTEGRITY_FAILED"


class OperationBlockedError(OtaToolError):
    exit_code = ExitCode.PREFLIGHT_FAILED
    code = "OPERATION_BLOCKED"

    def __init__(self, operation: str, blockers: Iterable[str]) -> None:
        reasons = list(blockers)
        super().__init__(
            f"operation {operation!r} is explicitly blocked: " + "; ".join(reasons),
            details={"operation": operation, "blockers": reasons},
        )


class OutDirUnverifiedError(OtaToolError):
    exit_code = ExitCode.PREFLIGHT_FAILED
    code = "OUT_DIR_UNVERIFIED"


class ToolchainImportError(PolicyViolationError):
    code = "TOOLCHAIN_IMPORT_FAILED"


class KeyPairingError(PolicyViolationError):
    code = "KEY_PAIRING_FAILED"


class RuntimeAdapterError(PolicyViolationError):
    code = "RUNTIME_ADAPTER_ERROR"


class ExternalVerifierUnavailableError(PolicyViolationError):
    code = "EXTERNAL_VERIFIER_UNAVAILABLE"


class SignatureVerificationError(ArtifactValidationError):
    code = "SIGNATURE_VERIFICATION_FAILED"


class InternalError(OtaToolError):
    exit_code = ExitCode.INTERNAL_ERROR
    code = "INTERNAL_ERROR"
