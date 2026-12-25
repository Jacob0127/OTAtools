"""Job-private OTA signature verifier provisioning and fixed contract execution."""

from __future__ import annotations

import hashlib
import os
import stat as stat_module
import zipfile
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath
from typing import Any, Mapping

from .errors import ExternalVerifierUnavailableError
from .external import ExternalCommandRunner
from .job_store import force_rmtree
from .profile import is_within
from .real_ota import (
    OPTIONAL_DIGEST_PATTERN,
    SIGNATURE_MARKER_PATTERNS,
    ConfiguredExternalSignatureVerifier,
    SignatureVerificationResult,
)

DEFAULT_VERIFIER_BASENAME = "check_ota_package_signature"
DEFAULT_VERIFIER_SHA256 = "91a3b81abfe2702d9a938613d833fdbb7caadcaf4b3b0c039653e1d391b8d893"
DEFAULT_VERIFIER_SIZE_BYTES = 24_719_502
DEFAULT_VERIFIER_MODE = 0o700
VERIFIER_DIRECTORY_NAME = "verifier"
SHARED_CONTRACT_DOCUMENT = "docs/profiles/a17_ota_signature_verification_contract.json"
SHARED_CONTRACT_SHA256 = "85602af176b0997bd0ab02b090201e1e10489c3142177ca225a9907f6410aa4d"
SHARED_SOURCE_ARCHIVE = (
    "/work/work1/xiaowei/4_sprd17/VND/out_merge/android_others_artifacts/"
    "ussi_arm64_full_64only-unisoc_release-userdebug-gms/split_build_otatools.zip"
)
SHARED_SOURCE_ARCHIVE_SHA256 = "fcab5332714fa8aa51d8b731d55a04469ee738bb268594bc03152066d5540c1d"
SHARED_SOURCE_ARCHIVE_SIZE_BYTES = 744_032_684
SHARED_ARCHIVE_ENTRY = "bin/check_ota_package_signature"


@dataclass(frozen=True)
class SignatureVerifierContract:
    contract_document: str
    contract_sha256: str
    binary_basename: str
    readonly_source_archive: str
    source_archive_sha256: str
    source_archive_size_bytes: int
    archive_entry: str
    binary_sha256: str
    binary_size_bytes: int
    mode: int = DEFAULT_VERIFIER_MODE
    argv_template: tuple[str, ...] = (
        "{job_root}/verifier/check_ota_package_signature",
        "{public_certificate_path}",
        "{ota_archive_path}",
    )
    required_markers: tuple[str, ...] = SIGNATURE_MARKER_PATTERNS
    optional_digest_pattern: str = OPTIONAL_DIGEST_PATTERN

    @classmethod
    def shared_a16_a17_verified_contract(cls) -> "SignatureVerifierContract":
        return cls(
            contract_document=SHARED_CONTRACT_DOCUMENT,
            contract_sha256=SHARED_CONTRACT_SHA256,
            binary_basename=DEFAULT_VERIFIER_BASENAME,
            readonly_source_archive=SHARED_SOURCE_ARCHIVE,
            source_archive_sha256=SHARED_SOURCE_ARCHIVE_SHA256,
            source_archive_size_bytes=SHARED_SOURCE_ARCHIVE_SIZE_BYTES,
            archive_entry=SHARED_ARCHIVE_ENTRY,
            binary_sha256=DEFAULT_VERIFIER_SHA256,
            binary_size_bytes=DEFAULT_VERIFIER_SIZE_BYTES,
        )

    @classmethod
    def from_profile(cls, profile: Any) -> "SignatureVerifierContract":
        data = getattr(profile, "signature_verifier", None)
        if not isinstance(data, Mapping):
            raise ExternalVerifierUnavailableError(
                "profile does not contain a verified signature_verifier contract",
                details={"reason": "SIGNATURE_VERIFIER_CONTRACT_MISSING"},
            )
        return cls(
            contract_document=str(data["contract_document"]),
            contract_sha256=str(data["contract_sha256"]),
            binary_basename=str(data["binary_basename"]),
            readonly_source_archive=str(data["source_archive_path"]),
            source_archive_sha256=str(data["source_archive_sha256"]),
            source_archive_size_bytes=int(data["source_archive_size_bytes"]),
            archive_entry=str(data["archive_entry"]),
            binary_sha256=str(data["binary_sha256"]),
            binary_size_bytes=int(data["binary_size_bytes"]),
            mode=int(str(data["mode"]), 8),
            argv_template=tuple(str(item) for item in data["argv_template"]),
            required_markers=tuple(str(item) for item in data["required_markers"]),
            optional_digest_pattern=str(data["optional_digest_pattern"]),
        )


@dataclass(frozen=True)
class ProvisionedSignatureVerifier:
    binary_path: str
    binary_sha256: str
    binary_size_bytes: int
    mode: int
    source_kind: str
    source_path: str
    source_sha256: str

    def to_evidence(self) -> dict[str, Any]:
        return {
            "binary_path": self.binary_path,
            "binary_sha256": self.binary_sha256,
            "binary_size_bytes": self.binary_size_bytes,
            "mode": f"{self.mode:04o}",
            "source_kind": self.source_kind,
            "source_path": self.source_path,
            "source_sha256": self.source_sha256,
        }


def _fail(reason: str, message: str, *, details: dict[str, Any] | None = None) -> None:
    payload = {"reason": reason}
    if details:
        payload.update(details)
    raise ExternalVerifierUnavailableError(message, details=payload)


def _require_regular_source(path: Path, label: str, authorized_root: str | None) -> os.stat_result:
    try:
        info = os.lstat(str(path))
    except OSError:
        _fail("VERIFIER_SOURCE_UNAVAILABLE", f"{label} is unavailable")
    if stat_module.S_ISLNK(info.st_mode) or not stat_module.S_ISREG(info.st_mode):
        _fail("VERIFIER_SOURCE_UNSAFE", f"{label} must be a regular non-symlink file")
    if not os.access(str(path), os.R_OK):
        _fail("VERIFIER_SOURCE_UNREADABLE", f"{label} is not readable")
    if authorized_root is not None:
        resolved = str(Path(path).expanduser().resolve(strict=False))
        if not is_within(resolved, authorized_root, allow_equal=True):
            _fail("VERIFIER_SOURCE_OUTSIDE_AUTHORIZED_ROOT", f"{label} is outside the authorized root")
    return info


def _require_verifier_root(job_root: str | os.PathLike[str]) -> Path:
    root = Path(job_root)
    try:
        info = os.lstat(str(root))
    except OSError:
        _fail("VERIFIER_JOB_ROOT_UNAVAILABLE", "job root is unavailable")
    if stat_module.S_ISLNK(info.st_mode) or not stat_module.S_ISDIR(info.st_mode):
        _fail("VERIFIER_JOB_ROOT_UNSAFE", "job root must be a regular non-symlink directory")
    return root.resolve(strict=True)


def _validate_elf64_x86_64(header: bytes) -> bool:
    if len(header) < 20 or header[:4] != b"\x7fELF":
        return False
    if header[4] != 2 or header[5] != 1:
        return False
    return int.from_bytes(header[18:20], "little") == 62


def _secure_output_flags() -> int:
    return os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)


class JobPrivateSignatureVerifierProvisioner:
    """Extracts or copies a hash-pinned verifier into a fresh job-private directory."""

    def __init__(
        self,
        contract: SignatureVerifierContract,
        *,
        readonly_archive_path: str | os.PathLike[str] | None = None,
        readonly_binary_path: str | os.PathLike[str] | None = None,
        authorized_root: str | os.PathLike[str] | None = None,
    ) -> None:
        if readonly_archive_path is not None and readonly_binary_path is not None:
            raise ValueError("specify either readonly_archive_path or readonly_binary_path, not both")
        if contract.mode != DEFAULT_VERIFIER_MODE:
            raise ValueError("verifier contract mode must be 0700")
        if contract.binary_size_bytes <= 0 or contract.source_archive_size_bytes <= 0:
            raise ValueError("verifier contract sizes must be positive")
        self.contract = contract
        self.readonly_archive_path = (
            str(readonly_archive_path) if readonly_archive_path is not None else contract.readonly_source_archive
        )
        self.readonly_binary_path = (
            str(readonly_binary_path) if readonly_binary_path is not None else None
        )
        self.authorized_root = (
            str(Path(authorized_root).expanduser().resolve(strict=False))
            if authorized_root is not None
            else None
        )

    @classmethod
    def from_profile(cls, profile: Any, **kwargs: Any) -> "JobPrivateSignatureVerifierProvisioner":
        root = profile.runtime.get("authorized_root") if isinstance(profile.runtime, dict) else None
        return cls(
            SignatureVerifierContract.from_profile(profile),
            authorized_root=root,
            **kwargs,
        )

    def _hash_open_source(self, handle: Any, expected_size: int) -> str:
        digest = hashlib.sha256()
        size = 0
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > expected_size:
                _fail("VERIFIER_SOURCE_SIZE_MISMATCH", "verifier source is larger than its contract size")
            digest.update(chunk)
        if size != expected_size:
            _fail("VERIFIER_SOURCE_SIZE_MISMATCH", "verifier source size does not match its contract")
        return digest.hexdigest()

    def _write_verified_member(self, stream: Any, destination: Path, expected_size: int) -> tuple[str, bytes]:
        descriptor = os.open(str(destination), _secure_output_flags(), self.contract.mode)
        digest = hashlib.sha256()
        header = b""
        size = 0
        try:
            if os.name != "nt":
                os.fchmod(descriptor, self.contract.mode)
            with os.fdopen(descriptor, "wb") as writer:
                descriptor = -1
                while True:
                    chunk = stream.read(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > expected_size:
                        _fail("VERIFIER_BINARY_SIZE_MISMATCH", "extracted verifier is larger than its contract size")
                    if len(header) < 20:
                        header += chunk[: 20 - len(header)]
                    digest.update(chunk)
                    writer.write(chunk)
                writer.flush()
                os.fsync(writer.fileno())
            if os.name == "posix":
                os.chmod(str(destination), self.contract.mode)
        finally:
            if descriptor >= 0:
                os.close(descriptor)
        if size != expected_size:
            _fail("VERIFIER_BINARY_SIZE_MISMATCH", "verifier binary size does not match its contract")
        actual_hash = digest.hexdigest()
        if actual_hash != self.contract.binary_sha256:
            _fail("VERIFIER_BINARY_HASH_MISMATCH", "verifier binary SHA-256 does not match its contract")
        if not _validate_elf64_x86_64(header):
            _fail("VERIFIER_NOT_ELF64_X86_64", "verifier binary is not ELF64 little-endian x86-64")
        return actual_hash, header

    def _copy_explicit_binary(self, destination: Path) -> ProvisionedSignatureVerifier:
        source = Path(self.readonly_binary_path or "")
        info = _require_regular_source(source, "explicit read-only verifier binary", self.authorized_root)
        if info.st_size != self.contract.binary_size_bytes:
            _fail("VERIFIER_BINARY_SIZE_MISMATCH", "explicit verifier binary size does not match its contract")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        try:
            source_fd = os.open(str(source), flags)
        except OSError:
            _fail("VERIFIER_SOURCE_UNAVAILABLE", "explicit verifier binary could not be opened safely")
        with os.fdopen(source_fd, "rb") as reader:
            self._write_verified_member(reader, destination, self.contract.binary_size_bytes)
        return ProvisionedSignatureVerifier(
            binary_path=str(destination.resolve(strict=False)),
            binary_sha256=self.contract.binary_sha256,
            binary_size_bytes=self.contract.binary_size_bytes,
            mode=self.contract.mode,
            source_kind="explicit_readonly_binary",
            source_path=str(source),
            source_sha256=self.contract.binary_sha256,
        )

    def _extract_archive_member(self, destination: Path) -> ProvisionedSignatureVerifier:
        source = Path(self.readonly_archive_path)
        info = _require_regular_source(source, "read-only verifier source archive", self.authorized_root)
        if info.st_size != self.contract.source_archive_size_bytes:
            _fail("VERIFIER_SOURCE_SIZE_MISMATCH", "verifier source archive size does not match its contract")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        try:
            source_fd = os.open(str(source), flags)
        except OSError:
            _fail("VERIFIER_SOURCE_UNAVAILABLE", "verifier source archive could not be opened safely")
        with os.fdopen(source_fd, "rb") as reader:
            source_hash = self._hash_open_source(reader, self.contract.source_archive_size_bytes)
            if source_hash != self.contract.source_archive_sha256:
                _fail("VERIFIER_SOURCE_HASH_MISMATCH", "verifier source archive SHA-256 does not match its contract")
            reader.seek(0)
            try:
                with zipfile.ZipFile(reader, "r") as archive:
                    infos = [
                        member for member in archive.infolist()
                        if member.filename == self.contract.archive_entry
                    ]
                    if not infos:
                        _fail("VERIFIER_ARCHIVE_ENTRY_MISSING", "verifier archive entry is missing")
                    if len(infos) != 1:
                        _fail("VERIFIER_ARCHIVE_ENTRY_DUPLICATE", "verifier archive entry is duplicated")
                    member = infos[0]
                    if member.is_dir() or (member.flag_bits & 0x1):
                        _fail("VERIFIER_ARCHIVE_ENTRY_UNSAFE", "verifier archive entry is a directory or encrypted")
                    if PurePosixPath(member.filename).is_absolute() or ".." in PurePosixPath(member.filename).parts:
                        _fail("VERIFIER_ARCHIVE_ENTRY_UNSAFE", "verifier archive entry path is unsafe")
                    unix_type = stat_module.S_IFMT(member.external_attr >> 16)
                    if unix_type not in (0, stat_module.S_IFREG):
                        _fail("VERIFIER_ARCHIVE_ENTRY_UNSAFE", "verifier archive entry is not a regular file")
                    if member.file_size != self.contract.binary_size_bytes:
                        _fail("VERIFIER_BINARY_SIZE_MISMATCH", "archive member size does not match its contract")
                    with archive.open(member, "r") as member_stream:
                        self._write_verified_member(member_stream, destination, self.contract.binary_size_bytes)
            except zipfile.BadZipFile:
                _fail("VERIFIER_SOURCE_ARCHIVE_INVALID", "verifier source archive is not a valid ZIP")
        return ProvisionedSignatureVerifier(
            binary_path=str(destination.resolve(strict=False)),
            binary_sha256=self.contract.binary_sha256,
            binary_size_bytes=self.contract.binary_size_bytes,
            mode=self.contract.mode,
            source_kind="readonly_archive_member",
            source_path=str(source),
            source_sha256=source_hash,
        )

    def provision(self, job_root: str | os.PathLike[str]) -> ProvisionedSignatureVerifier:
        root = _require_verifier_root(job_root)
        verifier_dir = root / VERIFIER_DIRECTORY_NAME
        if os.path.lexists(str(verifier_dir)):
            _fail("VERIFIER_DIRECTORY_NOT_FRESH", "job verifier directory already exists")
        destination = verifier_dir / self.contract.binary_basename
        created = False
        try:
            verifier_dir.mkdir(mode=self.contract.mode)
            created = True
            if os.name == "posix":
                os.chmod(str(verifier_dir), self.contract.mode)
            if self.readonly_binary_path is not None:
                return self._copy_explicit_binary(destination)
            return self._extract_archive_member(destination)
        except ExternalVerifierUnavailableError:
            if created:
                force_rmtree(verifier_dir)
            raise
        except (OSError, RuntimeError, zipfile.LargeZipFile) as exc:
            if created:
                force_rmtree(verifier_dir)
            _fail(
                "VERIFIER_PROVISIONING_FAILED",
                f"job-private verifier provisioning failed: {type(exc).__name__}",
            )

    @staticmethod
    def cleanup(job_root: str | os.PathLike[str]) -> None:
        verifier_dir = Path(job_root) / VERIFIER_DIRECTORY_NAME
        force_rmtree(verifier_dir)


class ContractSignatureVerifier:
    """Provisions and runs the fixed positional verifier against one staged archive."""

    def __init__(
        self,
        contract: SignatureVerifierContract,
        *,
        provisioner: JobPrivateSignatureVerifierProvisioner | None = None,
        runner: ExternalCommandRunner | None = None,
        timeout: float = 180.0,
    ) -> None:
        self.contract = contract
        self.provisioner = provisioner or JobPrivateSignatureVerifierProvisioner(contract)
        self.runner = runner or ExternalCommandRunner()
        self.timeout = timeout

    @classmethod
    def from_profile(
        cls,
        profile: Any,
        *,
        provisioner: JobPrivateSignatureVerifierProvisioner | None = None,
        runner: ExternalCommandRunner | None = None,
        timeout: float = 180.0,
    ) -> "ContractSignatureVerifier":
        if getattr(profile, "signature_verifier", None) is not None:
            contract = SignatureVerifierContract.from_profile(profile)
        elif (
            getattr(profile, "profile_id", None) == "a16-kubi-t817"
            and getattr(profile, "verified", False) is True
        ):
            contract = SignatureVerifierContract.shared_a16_a17_verified_contract()
        else:
            raise ExternalVerifierUnavailableError(
                "profile does not contain a verified signature_verifier contract",
                details={"reason": "SIGNATURE_VERIFIER_CONTRACT_MISSING"},
            )
        if provisioner is None:
            authorized_root = (
                profile.runtime.get("authorized_root")
                if isinstance(getattr(profile, "runtime", None), dict)
                else None
            )
            provisioner = JobPrivateSignatureVerifierProvisioner(
                contract,
                authorized_root=authorized_root,
            )
        return cls(contract, provisioner=provisioner, runner=runner, timeout=timeout)

    @staticmethod
    def _job_root_for_staged_archive(archive: Path) -> Path:
        if archive.parent.name != "staging":
            _fail("VERIFIER_ARCHIVE_NOT_JOB_STAGED", "signature contract verifier only accepts job staging archives")
        try:
            return archive.parent.parent.resolve(strict=True)
        except OSError:
            _fail("VERIFIER_JOB_ROOT_UNAVAILABLE", "job root for staged archive is unavailable")

    def _prepare_environment(self, job_root: Path) -> tuple[dict[str, str], list[Path]]:
        toolchain_root = job_root / "toolchain"
        path_prefix = toolchain_root / "out" / "host" / "linux-x86" / "bin"
        try:
            prefix_info = os.lstat(str(path_prefix))
        except OSError:
            prefix_info = None
        if prefix_info is None or stat_module.S_ISLNK(prefix_info.st_mode) or not stat_module.S_ISDIR(prefix_info.st_mode):
            _fail("VERIFIER_TOOLCHAIN_PATH_MISSING", "job-private toolchain out bin directory is unavailable")
        owned: list[Path] = []
        for name in ("home", "tmp", "cache"):
            directory = job_root / name
            if os.path.lexists(str(directory)):
                _fail("VERIFIER_CONTEXT_NOT_FRESH", f"job {name} directory already exists before verifier setup")
            try:
                directory.mkdir(mode=0o700)
                if os.name == "posix":
                    os.chmod(str(directory), 0o700)
            except OSError:
                for created in owned:
                    force_rmtree(created)
                _fail("VERIFIER_CONTEXT_SETUP_FAILED", f"job verifier {name} directory could not be created")
            owned.append(directory)
        path = str(path_prefix) + os.pathsep + "/usr/bin:/bin"
        environment = {
            "HOME": str(job_root / "home"),
            "TMPDIR": str(job_root / "tmp"),
            "TEMP": str(job_root / "tmp"),
            "TMP": str(job_root / "tmp"),
            "XDG_CACHE_HOME": str(job_root / "cache"),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PATH": path,
        }
        return environment, owned

    def verify(
        self,
        archive_path: str | os.PathLike[str],
        public_certificate_path: str | os.PathLike[str],
    ) -> SignatureVerificationResult:
        try:
            archive = Path(archive_path).resolve(strict=True)
            certificate = Path(public_certificate_path).resolve(strict=True)
        except OSError:
            _fail("VERIFIER_INPUT_UNAVAILABLE", "staged OTA or public certificate is unavailable")
        job_root = self._job_root_for_staged_archive(archive)
        if not is_within(str(archive), str(job_root / "staging")):
            _fail("VERIFIER_ARCHIVE_OUTSIDE_JOB", "OTA archive is outside job staging")
        if not is_within(str(certificate), str(job_root / "private" / "overlay")):
            _fail("VERIFIER_CERTIFICATE_OUTSIDE_JOB_OVERLAY", "public certificate is outside job-private overlay")
        environment, owned_context = self._prepare_environment(job_root)
        verifier_attempted = False
        try:
            provisioned = self.provisioner.provision(job_root)
            verifier_attempted = True
            expected_binary = job_root / "verifier" / self.contract.binary_basename
            if Path(provisioned.binary_path) != expected_binary.resolve(strict=False):
                _fail("VERIFIER_PATH_UNEXPECTED", "provisioned verifier path does not match the contract")
            configured = ConfiguredExternalSignatureVerifier(
                binary_path=provisioned.binary_path,
                binary_sha256=self.contract.binary_sha256,
                argv_template=(
                    provisioned.binary_path,
                    "{public_certificate_path}",
                    "{ota_archive_path}",
                ),
                required_markers=self.contract.required_markers,
                optional_digest_pattern=self.contract.optional_digest_pattern,
                runner=self.runner,
                timeout=self.timeout,
                cwd=str(job_root),
                env=environment,
            )
            result = configured.verify(archive, certificate)
            evidence = dict(result.evidence)
            evidence["provisioning"] = provisioned.to_evidence()
            evidence["signature_contract_sha256"] = self.contract.contract_sha256
            evidence["signature_contract_document"] = self.contract.contract_document
            evidence["fixed_argv_order"] = ["verifier_executable", "public_certificate", "ota_package"]
            return replace(result, evidence=evidence)
        finally:
            if verifier_attempted:
                self.provisioner.cleanup(job_root)
            for directory in reversed(owned_context):
                force_rmtree(directory)
