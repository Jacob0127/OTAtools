"""OTAtool M1: strict SPRD profile validation, preflight and dry-run planning."""

from .models import (
    CheckResult,
    CheckStatus,
    JobPlan,
    Operation,
    PackageRequest,
    ProjectProfile,
)
from .profile import ensure_verified_for_execution, load_profile, validate_profile_data

__all__ = [
    "CheckResult",
    "CheckStatus",
    "JobPlan",
    "Operation",
    "PackageRequest",
    "ProjectProfile",
    "ensure_verified_for_execution",
    "load_profile",
    "validate_profile_data",
]

__version__ = "0.1.0"
