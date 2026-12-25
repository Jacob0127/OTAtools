"""Interfaces reserved for M2 execution components.

No implementation in this module launches processes, reads key material or
writes artifacts. Implementations belong to later milestones.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, Sequence, runtime_checkable

from .models import CheckResult, JobPlan, ProjectProfile
from .profile import ensure_verified_for_execution


class ExecutionGate:
    """Mandatory verification guard for every real execution entry point."""

    @staticmethod
    def require_verified(profile: ProjectProfile) -> None:
        ensure_verified_for_execution(profile)


@dataclass(frozen=True)
class ExecutionResult:
    argv: tuple[str, ...]
    returncode: int
    stdout_path: str | None = None
    stderr_path: str | None = None
    artifact_paths: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class Toolchain(Protocol):
    """Prepares and exposes a verified toolchain for a profile."""

    def prepare(self, profile: ProjectProfile) -> Path:
        ...


@runtime_checkable
class KeyInjector(Protocol):
    """Injects controlled key references without logging or exposing contents."""

    def inject(self, plan: JobPlan) -> dict[str, str]:
        ...


@runtime_checkable
class Runner(Protocol):
    """Executes one JobPlan with argv and shell=False."""

    def run(self, plan: JobPlan) -> ExecutionResult:
        ...


@runtime_checkable
class JobEngine(Protocol):
    """Coordinates runner, key injection and artifact checks after the gate passes."""

    def execute(
        self,
        plan: JobPlan,
        runner: Runner,
        key_injector: KeyInjector | None = None,
    ) -> ExecutionResult:
        ...


@runtime_checkable
class ArtifactVerifier(Protocol):
    """Verifies produced artifacts and returns structured check results."""

    def verify(self, plan: JobPlan, result: ExecutionResult) -> Sequence[CheckResult]:
        ...
