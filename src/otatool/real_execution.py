"""Product wiring for gated real M3 execution and job evidence recording."""

from __future__ import annotations

import hashlib
import importlib
import inspect
import os
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Callable

from .artifacts import ArtifactValidationReport, StagedArtifactPublisher
from .engine import JobEngine
from .errors import (
    ArtifactValidationError,
    ExternalVerifierUnavailableError,
    OtaToolError,
    PolicyViolationError,
    SignatureVerificationError,
)
from .external import ExternalCommandRunner, OpenSSLCertificateService
from .gates import ExecutionConfirmation
from .job_models import JobManifest, utc_now
from .job_store import atomic_write_json
from .models import JobPlan, Operation, PackageRequest, ProjectProfile
from .preflight import Probe
from .profile import ensure_verified_for_execution, is_within, path_flavor
from .real_keys import RealKeyInjector
from .real_ota import RealOtaValidator
from .real_runner import RealRunnerAdapter
from .real_toolchain import (
    A16_KUBI_REQUIRED_EXECUTABLES,
    ImportedToolchain,
    PrebuiltImportPolicy,
    RealToolchainImporter,
)
from .real_verifier import (
    ContractSignatureVerifier,
    JobPrivateSignatureVerifierProvisioner,
)
from .toolchain import ContentAddressedToolchainStore

APPROVED_226_RUNTIME_PATH = "/work/work1/xiaowei/ota_runtime/python-3.11/bin/python3"
APPROVED_226_RUNTIME_EVIDENCE_COMMIT = "492ddf1"


@dataclass(frozen=True)
class RealExecutionDependencies:
    """Optional injection points used by local tests; defaults are the real adapters."""

    openssl_binary: str = "/usr/bin/openssl"
    mktemp_binary: str = "/bin/mktemp"
    certificate_service: OpenSSLCertificateService | None = None
    signature_runner: ExternalCommandRunner | None = None
    verifier_provisioner: JobPrivateSignatureVerifierProvisioner | None = None
    runner_inner: Any | None = None
    publisher: StagedArtifactPublisher | None = None
    probe: Probe | None = None
    clock: Callable[[], datetime] = utc_now
    hostname: str | None = None


class EvidenceRecordingRealOtaValidator:
    """Persists the real validator report inside the job before cleanup."""

    def __init__(self, inner: RealOtaValidator) -> None:
        if not isinstance(inner, RealOtaValidator):
            raise TypeError("evidence recorder requires RealOtaValidator")
        self.inner = inner

    def validate(
        self,
        staged_path: str | os.PathLike[str],
        operation: Operation | str,
        *,
        raise_on_invalid: bool = True,
    ) -> ArtifactValidationReport:
        normalized_operation = operation if isinstance(operation, Operation) else Operation(operation)
        report = self.inner.validate(
            staged_path,
            normalized_operation,
            raise_on_invalid=False,
        )
        job_dir = Path(staged_path).parent.parent
        evidence_dir = job_dir / "evidence"
        evidence_dir.mkdir(mode=0o700, exist_ok=True)
        if os.name == "posix":
            os.chmod(str(evidence_dir), 0o700)
        atomic_write_json(
            evidence_dir / "real-ota-validation.json",
            {
                "adapter": "RealOtaValidator",
                "recording_wrapper": "EvidenceRecordingRealOtaValidator",
                "operation": normalized_operation.value,
                "report": report.to_dict(),
            },
            mode=0o600,
        )
        if report.valid or not raise_on_invalid:
            return report
        if not report.structure_valid:
            raise ArtifactValidationError(
                "real OTA structure validation failed",
                details=report.to_dict(),
            )
        if report.signature_verification_status == "blocked":
            raise ExternalVerifierUnavailableError(
                "real OTA signature verification blocked",
                details=report.to_dict(),
            )
        raise SignatureVerificationError(
            "independent OTA signature verification failed",
            details=report.to_dict(),
        )


class RealPackageExecutor:
    """Builds and runs the real adapter chain after caller-side authorization gates."""

    MODULE_NAMES = (
        "otatool.engine",
        "otatool.external",
        "otatool.real_toolchain",
        "otatool.real_keys",
        "otatool.real_runner",
        "otatool.real_ota",
        "otatool.real_verifier",
        "otatool.real_execution",
        "otatool.job_store",
    )

    def __init__(
        self,
        *,
        profile: ProjectProfile,
        jobs_root: Path,
        cache_root: Path,
        toolchain_store: ContentAddressedToolchainStore,
        importer: RealToolchainImporter,
        imported: ImportedToolchain,
        key_injector: RealKeyInjector,
        runner: RealRunnerAdapter,
        contract_verifier: ContractSignatureVerifier,
        validator: EvidenceRecordingRealOtaValidator,
        engine: JobEngine,
        dependencies: RealExecutionDependencies,
    ) -> None:
        self.profile = profile
        self.jobs_root = jobs_root
        self.cache_root = cache_root
        self.toolchain_store = toolchain_store
        self.importer = importer
        self.imported = imported
        self.key_injector = key_injector
        self.runner = runner
        self.contract_verifier = contract_verifier
        self.validator = validator
        self.engine = engine
        self.dependencies = dependencies

    @property
    def snapshot(self) -> Any:
        return self.imported.snapshot

    @classmethod
    def from_profile(
        cls,
        profile: ProjectProfile,
        *,
        jobs_root: str | os.PathLike[str],
        dependencies: RealExecutionDependencies | None = None,
        cache_root: str | os.PathLike[str] | None = None,
    ) -> "RealPackageExecutor":
        ensure_verified_for_execution(profile)
        if profile.schema_version != 2 or profile.toolchain.source_kind != "prebuilt_directory":
            raise PolicyViolationError(
                "real package run requires schema v2 prebuilt_directory toolchain"
            )
        if profile.signing_certificate_fingerprint is None:
            raise PolicyViolationError("real package run requires a verified public certificate fingerprint")
        if profile.signature_verifier is None and profile.profile_id != "a16-kubi-t817":
            raise PolicyViolationError("real package run requires an embedded signature_verifier contract")

        active = dependencies or RealExecutionDependencies()
        authorized_root = profile.runtime.get("authorized_root")
        if not isinstance(authorized_root, str):
            raise PolicyViolationError("real package run requires runtime.authorized_root")
        jobs_path = Path(jobs_root).expanduser().resolve(strict=False)
        if not is_within(str(jobs_path), authorized_root):
            raise PolicyViolationError("jobs_dir must be strictly inside runtime.authorized_root")
        cache_path = (
            Path(cache_root).expanduser().resolve(strict=False)
            if cache_root is not None
            else jobs_path.parent / "cache"
        )
        if not is_within(str(cache_path), authorized_root, allow_equal=True):
            raise PolicyViolationError("toolchain cache must stay inside runtime.authorized_root")
        for label, protected in (
            ("key_dir", profile.key_dir),
            ("toolchain.tools_dir", profile.toolchain.tools_dir),
            ("source_project", profile.source_project),
        ):
            if is_within(str(jobs_path), protected, allow_equal=True) or is_within(
                protected, str(jobs_path), allow_equal=True
            ):
                raise PolicyViolationError(f"jobs_dir must not overlap {label}")
            if is_within(str(cache_path), protected, allow_equal=True) or is_within(
                protected, str(cache_path), allow_equal=True
            ):
                raise PolicyViolationError(f"toolchain cache must not overlap {label}")
        evidence_job_root = profile.evidence.get("evidence_job_root")
        protected_evidence = [evidence_job_root] if isinstance(evidence_job_root, str) else []
        immutable_roots = profile.evidence.get("immutable_evidence_job_roots")
        if isinstance(immutable_roots, list):
            protected_evidence.extend(root for root in immutable_roots if isinstance(root, str))
        for protected_root in protected_evidence:
            if is_within(str(jobs_path), protected_root, allow_equal=True) or is_within(
                protected_root, str(jobs_path), allow_equal=True
            ):
                raise PolicyViolationError("jobs_dir must not overlap immutable evidence job")
            if is_within(str(cache_path), protected_root, allow_equal=True) or is_within(
                protected_root, str(cache_path), allow_equal=True
            ):
                raise PolicyViolationError("toolchain cache must not overlap immutable evidence job")

        if path_flavor(profile.toolchain.executable.path) == "windows":
            relative_principal = PureWindowsPath(profile.toolchain.executable.path).relative_to(
                PureWindowsPath(profile.toolchain.tools_dir)
            )
            principal_rel = relative_principal.as_posix()
        else:
            principal_rel = str(
                PurePosixPath(profile.toolchain.executable.path).relative_to(
                    PurePosixPath(profile.toolchain.tools_dir)
                )
            )
        if profile.toolchain.supporting_tools:
            required = {principal_rel: str(profile.toolchain.executable.sha256)}
            for tool in profile.toolchain.supporting_tools.values():
                required[tool.relative_path] = tool.sha256
        elif profile.android_major == 16:
            required = dict(A16_KUBI_REQUIRED_EXECUTABLES)
            required[principal_rel] = str(profile.toolchain.executable.sha256)
        else:
            required = {principal_rel: str(profile.toolchain.executable.sha256)}

        include_roots = (
            ("build", "device", "out", "out_system", "Guide.txt")
            if profile.android_major == 17
            else ("build", "device", "out", "Guide.txt")
        )
        policy = PrebuiltImportPolicy(
            include_roots=include_roots,
            exclude_roots=("T817", "release_T817", "T1057", "release_T1057"),
            required_executables=required,
            enforce_posix_modes=(os.name == "posix"),
        )
        store = ContentAddressedToolchainStore(cache_path)
        importer = RealToolchainImporter(store, policy=policy)
        imported = importer.import_prebuilt_directory(
            profile.toolchain.tools_dir,
            toolchain_id=profile.profile_id,
            toolchain_version=profile.toolchain.toolchain_version,
            executable_path=principal_rel,
        )

        openssl = active.certificate_service or OpenSSLCertificateService(
            openssl_binary=active.openssl_binary,
            require_binary=True,
        )
        key_injector = RealKeyInjector(
            key_dir=profile.key_dir,
            key_prefix=profile.toolchain.key_prefix,
            expected_certificate_fingerprint=str(profile.signing_certificate_fingerprint),
            expected_certificate_fingerprint_algorithm=profile.signing_certificate_fingerprint_algorithm,
            expected_certificate_der_sha1=profile.signing_certificate_der_sha1,
            expected_public_key_spki_sha256=profile.signing_public_key_spki_sha256,
            certificate_service=openssl,
        )
        runner = RealRunnerAdapter.from_verified_profile(
            profile,
            mktemp_binary=active.mktemp_binary,
            inner=active.runner_inner,
        )
        contract_verifier = ContractSignatureVerifier.from_profile(
            profile,
            provisioner=active.verifier_provisioner,
            runner=active.signature_runner,
        )
        facts = profile.project_facts
        real_validator = RealOtaValidator(
            expected_otacert_fingerprint=str(profile.signing_certificate_fingerprint),
            expected_otacert_fingerprint_algorithm=profile.signing_certificate_fingerprint_algorithm,
            expected_otacert_der_sha1=profile.signing_certificate_der_sha1,
            expected_public_key_spki_sha256=profile.signing_public_key_spki_sha256,
            expected_device=facts.get("target_product", "T817"),
            expected_sdk_level=int(facts.get("sdk", "36")),
            expected_android_release=profile.android_major,
            expected_build_type=facts.get("package_build_type", "user"),
            certificate_service=openssl,
            signature_verifier=contract_verifier,
        )
        validator = EvidenceRecordingRealOtaValidator(real_validator)
        publisher = active.publisher or StagedArtifactPublisher()
        engine = JobEngine(
            jobs_root=jobs_path,
            toolchain_store=importer,
            key_injector=key_injector,
            runner=runner,
            validator=validator,
            publisher=publisher,
            clock=active.clock,
            hostname=active.hostname,
        )
        return cls(
            profile=profile,
            jobs_root=jobs_path,
            cache_root=cache_path,
            toolchain_store=store,
            importer=importer,
            imported=imported,
            key_injector=key_injector,
            runner=runner,
            contract_verifier=contract_verifier,
            validator=validator,
            engine=engine,
            dependencies=active,
        )

    def execute(
        self,
        request: PackageRequest,
        *,
        confirmation: ExecutionConfirmation | None = None,
        timeout_seconds: float | None = 1200.0,
        job_id: str | None = None,
        cancel_event: Any | None = None,
    ) -> JobManifest:
        if request.profile is not self.profile:
            raise PolicyViolationError("package request must reference the executor verified profile")
        return self.engine.execute(
            request,
            self.snapshot,
            confirmation=confirmation,
            timeout_seconds=timeout_seconds,
            cancel_event=cancel_event,
            job_id=job_id,
            probe=self.dependencies.probe,
        )

    def provenance_summary(self) -> dict[str, Any]:
        modules: dict[str, dict[str, str]] = {}
        for name in self.MODULE_NAMES:
            module = importlib.import_module(name)
            source = Path(inspect.getsourcefile(module) or "").resolve(strict=True)
            digest = hashlib.sha256()
            with open(source, "rb") as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(chunk)
            modules[name] = {"path": str(source), "sha256": digest.hexdigest()}
        return {
            "python_executable": sys.executable,
            "python_version": sys.version.split()[0],
            "approved_226_runtime_path": APPROVED_226_RUNTIME_PATH,
            "approved_226_runtime_evidence_commit": APPROVED_226_RUNTIME_EVIDENCE_COMMIT,
            "profile_id": self.profile.profile_id,
            "profile_schema_version": self.profile.schema_version,
            "adapter_classes": [
                "RealToolchainImporter",
                "RealKeyInjector",
                "RealRunnerAdapter",
                "ContractSignatureVerifier",
                "RealOtaValidator",
                "EvidenceRecordingRealOtaValidator",
                "StagedArtifactPublisher",
                "JobEngine",
            ],
            "module_source_files": modules,
            "toolchain_id": self.imported.manifest.toolchain_id,
            "toolchain_version": self.imported.manifest.toolchain_version,
            "toolchain_fingerprint": self.imported.snapshot.fingerprint,
            "toolchain_import_fingerprint": self.imported.manifest.fingerprint,
            "toolchain_file_count": self.imported.manifest.file_count,
            "toolchain_total_bytes": self.imported.manifest.total_bytes,
            "cache_root": str(self.cache_root),
            "jobs_root": str(self.jobs_root),
        }


def validation_evidence_path(jobs_root: str | os.PathLike[str], job_id: str) -> Path:
    return Path(jobs_root) / job_id / "evidence" / "real-ota-validation.json"
