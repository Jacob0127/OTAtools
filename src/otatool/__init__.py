"""OTAtool M1/M2: strict profiles, controlled jobs, manifests and dry-run planning."""

from .artifacts import (
    FakeArtifactValidator,
    StagedArtifactPublisher,
    StagedArtifactValidator,
)
from .engine import JobEngine
from .gates import ExecutionConfirmation, ExecutionGate
from .job_models import CleanupStatus, JobManifest, JobState
from .job_store import JobStore
from .keys import FakeKeyInjector
from .models import (
    CheckResult,
    CheckStatus,
    JobPlan,
    Operation,
    PackageRequest,
    ProjectProfile,
)
from .profile import ensure_verified_for_execution, load_profile, validate_profile_data
from .runner import ProcessSpec, RunStatus, SubprocessRunner
from .toolchain import ContentAddressedToolchainStore, ToolchainSnapshot

__all__ = [
    "CheckResult",
    "CheckStatus",
    "CleanupStatus",
    "ContentAddressedToolchainStore",
    "ExecutionConfirmation",
    "ExecutionGate",
    "FakeArtifactValidator",
    "FakeKeyInjector",
    "JobPlan",
    "JobEngine",
    "JobManifest",
    "JobState",
    "JobStore",
    "Operation",
    "PackageRequest",
    "ProcessSpec",
    "ProjectProfile",
    "RunStatus",
    "StagedArtifactPublisher",
    "StagedArtifactValidator",
    "SubprocessRunner",
    "ToolchainSnapshot",
    "ensure_verified_for_execution",
    "load_profile",
    "validate_profile_data",
]

__version__ = "0.2.0"
