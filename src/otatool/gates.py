"""Execution authorization and explicit destructive-operation confirmation."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .errors import ConfirmationRequiredError, OperationBlockedError, PolicyViolationError
from .job_models import format_timestamp, utc_now
from .models import DOWNGRADE_WIPE_CONFIRMATION_TOKEN, JobPlan, Operation, ProjectProfile
from .profile import ensure_verified_for_execution


@dataclass(frozen=True)
class ExecutionConfirmation:
    token: str
    method: str = "explicit-argument"
    confirmed_at: str | None = None


class ExecutionGate:
    """The mandatory authorization boundary for every real job execution."""

    @staticmethod
    def require_verified(profile: ProjectProfile) -> None:
        ensure_verified_for_execution(profile)

    @staticmethod
    def require_operation_allowed(profile: ProjectProfile, operation: Operation | str) -> None:
        normalized = operation if isinstance(operation, Operation) else Operation(operation)
        blockers = profile.blocked_operations.get(normalized, ())
        if blockers:
            raise OperationBlockedError(normalized.value, blockers)

    @staticmethod
    def validate_plan(plan: JobPlan) -> None:
        if plan.operation is Operation.DOWNGRADE_WIPE:
            if not plan.destructive:
                raise PolicyViolationError("downgrade_wipe plan must be marked destructive")
        elif plan.destructive:
            raise PolicyViolationError(
                "destructive execution is only supported for downgrade_wipe with explicit confirmation"
            )

    @staticmethod
    def confirmation_record(
        profile: ProjectProfile,
        operation: Operation,
        confirmation: ExecutionConfirmation | None,
        *,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        ExecutionGate.require_verified(profile)
        try:
            normalized_operation = operation if isinstance(operation, Operation) else Operation(operation)
        except ValueError as exc:
            raise PolicyViolationError(f"unsupported destructive operation: {operation!r}") from exc
        if normalized_operation is not Operation.DOWNGRADE_WIPE:
            return {
                "required": False,
                "provided": False,
                "method": None,
                "confirmed_at": None,
                "token_sha256": None,
            }
        if confirmation is None or not isinstance(confirmation, ExecutionConfirmation):
            raise ConfirmationRequiredError(normalized_operation.value)
        if confirmation.token != DOWNGRADE_WIPE_CONFIRMATION_TOKEN:
            raise ConfirmationRequiredError(normalized_operation.value)
        confirmed_at = confirmation.confirmed_at or format_timestamp(now or utc_now())
        return {
            "required": True,
            "provided": True,
            "method": str(confirmation.method),
            "confirmed_at": confirmed_at,
            "token_sha256": hashlib.sha256(confirmation.token.encode("utf-8")).hexdigest(),
        }

    @staticmethod
    def authorize(
        profile: ProjectProfile,
        plan: JobPlan,
        confirmation: ExecutionConfirmation | None = None,
        *,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        record = ExecutionGate.confirmation_record(
            profile,
            plan.operation,
            confirmation,
            now=now,
        )
        ExecutionGate.validate_plan(plan)
        return record
