"""OTAtool M1/M2/M3: strict profiles, controlled jobs and contract-pinned real adapters."""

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
from .real_keys import RealKeyInjector
from .real_execution import (
    EvidenceRecordingRealOtaValidator,
    RealExecutionDependencies,
    RealPackageExecutor,
)
from .real_ota import ConfiguredExternalSignatureVerifier, RealOtaValidator
from .real_runner import RealRunnerAdapter
from .real_toolchain import PrebuiltImportPolicy, RealToolchainImporter
from .real_verifier import (
    ContractSignatureVerifier,
    JobPrivateSignatureVerifierProvisioner,
    ProvisionedSignatureVerifier,
    SignatureVerifierContract,
)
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
    "PrebuiltImportPolicy",
    "RealKeyInjector",
    "RealOtaValidator",
    "RealRunnerAdapter",
    "RealToolchainImporter",
    "EvidenceRecordingRealOtaValidator",
    "RealExecutionDependencies",
    "RealPackageExecutor",
    "ContractSignatureVerifier",
    "JobPrivateSignatureVerifierProvisioner",
    "ProvisionedSignatureVerifier",
    "SignatureVerifierContract",
    "RunStatus",
    "StagedArtifactPublisher",
    "StagedArtifactValidator",
    "SubprocessRunner",
    "ToolchainSnapshot",
    "ConfiguredExternalSignatureVerifier",
    "ensure_verified_for_execution",
    "load_profile",
    "validate_profile_data",
]

__version__ = "0.5.0"
