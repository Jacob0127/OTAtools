"""Protocols for M2 adapters and the future real toolchain/key integration."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable

from .artifacts import (
    ArtifactValidationReport,
    PublishedArtifact,
    StagedArtifactPublisher,
    StagedArtifactValidator,
)
from .gates import ExecutionConfirmation, ExecutionGate
from .job_models import JobManifest
from .keys import FakeKeyInjector, KeyInjectionResult
from .models import JobPlan, Operation, PackageRequest
from .runner import ExecutionResult, ProcessSpec, SubprocessRunner
from .toolchain import (
    ContentAddressedToolchainStore,
    MaterializedToolchain,
    ToolchainSnapshot,
)


@runtime_checkable
class Toolchain(Protocol):
    """Verifies and materializes a read-only content-addressed toolchain."""

    def verify(self, snapshot: ToolchainSnapshot) -> None:
        ...

    def materialize(self, snapshot: ToolchainSnapshot, destination: str | Path) -> MaterializedToolchain:
        ...


@runtime_checkable
class KeyInjector(Protocol):
    """Injects job-private key references without logging or manifesting contents."""

    def inject(self, plan: JobPlan, overlay_root: str | Path) -> KeyInjectionResult:
        ...

    def cleanup(self, overlay_root: str | Path) -> None:
        ...


@runtime_checkable
class Runner(Protocol):
    """Executes one validated ProcessSpec."""

    def run(self, spec: ProcessSpec) -> ExecutionResult:
        ...


@runtime_checkable
class ArtifactValidator(Protocol):
    """Validates one staged artifact before publication."""

    def validate(
        self,
        staged_path: str | Path,
        operation: Operation,
        *,
        raise_on_invalid: bool = True,
    ) -> ArtifactValidationReport:
        ...


@runtime_checkable
class ArtifactPublisher(Protocol):
    """Atomically publishes a verified staged artifact."""

    def publish(
        self,
        staged_path: str | Path,
        final_path: str | Path,
        *,
        expected_sha256: str | None = None,
        allow_replace: bool = False,
    ) -> PublishedArtifact:
        ...


@runtime_checkable
class JobEngine(Protocol):
    """Coordinates gate, preflight, preparation, runner and verification."""

    def execute(
        self,
        request: PackageRequest,
        snapshot: ToolchainSnapshot,
        *,
        confirmation: ExecutionConfirmation | None = None,
        timeout_seconds: float | None = None,
        cancel_event: object | None = None,
        job_id: str | None = None,
        probe: object | None = None,
    ) -> JobManifest:
        ...


__all__ = [
    "ArtifactPublisher",
    "ArtifactValidationReport",
    "ArtifactValidator",
    "ContentAddressedToolchainStore",
    "ExecutionConfirmation",
    "ExecutionGate",
    "ExecutionResult",
    "FakeKeyInjector",
    "JobEngine",
    "KeyInjectionResult",
    "KeyInjector",
    "ProcessSpec",
    "PublishedArtifact",
    "Runner",
    "StagedArtifactPublisher",
    "StagedArtifactValidator",
    "SubprocessRunner",
    "Toolchain",
    "ToolchainSnapshot",
]
