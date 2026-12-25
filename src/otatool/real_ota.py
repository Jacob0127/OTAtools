"""AB OTA structure validation and configured external signature verification."""

from __future__ import annotations

import hashlib
import os
import re
import stat as stat_module
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Sequence

from .artifacts import ArtifactValidationReport
from .errors import (
    ArtifactValidationError,
    ExternalVerifierUnavailableError,
    OtaToolError,
    SignatureVerificationError,
)
from .external import (
    ExternalCommandRunner,
    OpenSSLCertificateService,
    normalize_certificate_fingerprint,
    normalize_profile_certificate_fingerprint,
)
from .models import CheckResult, CheckStatus, Operation

AB_METADATA_MEMBER = "META-INF/com/android/metadata"
AB_METADATA_PB_MEMBER = "META-INF/com/android/metadata.pb"
AB_OTACERT_MEMBER = "META-INF/com/android/otacert"
AB_CARE_MAP_MEMBER = "care_map.pb"
AB_PAYLOAD_MEMBER = "payload.bin"
AB_PAYLOAD_PROPERTIES_MEMBER = "payload_properties.txt"
DEFAULT_REQUIRED_AB_MEMBERS = (
    AB_METADATA_MEMBER,
    AB_METADATA_PB_MEMBER,
    AB_OTACERT_MEMBER,
    AB_CARE_MAP_MEMBER,
    AB_PAYLOAD_MEMBER,
    AB_PAYLOAD_PROPERTIES_MEMBER,
)
SIGNATURE_MARKERS = (
    "Whole package signature VERIFIED",
    "Payload signatures VERIFIED",
)
SIGNATURE_MARKER_PATTERNS = (
    r"^Whole package signature VERIFIED$",
    r"^Payload signatures VERIFIED$",
)
OPTIONAL_DIGEST_PATTERN = r"^Digest: ([0-9a-f]{64})$"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True)
class SignatureVerificationResult:
    verified: bool
    status: str
    markers: tuple[str, ...]
    evidence: dict[str, Any]


class ConfiguredExternalSignatureVerifier:
    """Runs an explicitly configured argv template for check_ota_package_signature."""

    def __init__(
        self,
        *,
        binary_path: str | os.PathLike[str],
        binary_sha256: str,
        argv_template: Sequence[str],
        required_markers: Sequence[str] = SIGNATURE_MARKER_PATTERNS,
        optional_digest_pattern: str | None = OPTIONAL_DIGEST_PATTERN,
        runner: ExternalCommandRunner | None = None,
        timeout: float = 180.0,
        require_binary: bool = True,
        cwd: str | os.PathLike[str] | None = None,
        env: dict[str, str] | None = None,
    ) -> None:
        if isinstance(argv_template, (str, bytes)) or not argv_template:
            raise ValueError("signature verifier argv_template must be a non-empty sequence")
        self.binary_path = str(binary_path)
        self.binary_sha256 = normalize_certificate_fingerprint(binary_sha256)
        self.argv_template = tuple(argv_template)
        self.required_markers = tuple(required_markers)
        self._marker_patterns = tuple(re.compile(pattern) for pattern in self.required_markers)
        self._digest_pattern = (
            re.compile(optional_digest_pattern) if optional_digest_pattern is not None else None
        )
        if self._digest_pattern is not None and self._digest_pattern.groups != 1:
            raise ValueError("optional_digest_pattern must contain exactly one capture group")
        self.runner = runner or ExternalCommandRunner()
        self.timeout = timeout
        self.cwd = None if cwd is None else str(cwd)
        self.env = None if env is None else dict(env)
        if require_binary:
            self._check_binary()
        for token in self.argv_template:
            stripped = (
                token.replace("{archive}", "")
                .replace("{public_certificate}", "")
                .replace("{ota_archive_path}", "")
                .replace("{public_certificate_path}", "")
            )
            if "{" in stripped or "}" in stripped:
                raise ValueError("signature verifier argv template contains an unsupported placeholder")

    def _check_binary(self) -> tuple[str, str]:
        target = Path(self.binary_path)
        try:
            info = os.lstat(str(target))
        except OSError as exc:
            raise ExternalVerifierUnavailableError("configured signature verifier binary is unavailable") from exc
        if stat_module.S_ISLNK(info.st_mode) or not stat_module.S_ISREG(info.st_mode):
            raise ExternalVerifierUnavailableError("configured signature verifier must be a regular non-symlink file")
        if not os.access(str(target), os.X_OK):
            raise ExternalVerifierUnavailableError("configured signature verifier binary is not executable")
        digest = hashlib.sha256()
        with open(target, "rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        actual = digest.hexdigest()
        if actual != self.binary_sha256:
            raise ExternalVerifierUnavailableError("configured signature verifier binary hash does not match evidence")
        return str(target), actual

    def verify(
        self,
        archive_path: str | os.PathLike[str],
        public_certificate_path: str | os.PathLike[str],
    ) -> SignatureVerificationResult:
        binary, actual_binary_hash = self._check_binary()
        archive = Path(archive_path)
        certificate = Path(public_certificate_path)
        archive_hash = _sha256_file(archive)
        cert_hash = _sha256_file(certificate)
        replacements = {
            "{archive}": str(archive),
            "{public_certificate}": str(certificate),
            "{ota_archive_path}": str(archive),
            "{public_certificate_path}": str(certificate),
        }
        argv: list[str] = []
        for token in self.argv_template:
            expanded = token
            for marker, value in replacements.items():
                expanded = expanded.replace(marker, value)
            argv.append(expanded)
        if not argv or argv[0] != binary:
            raise ExternalVerifierUnavailableError("signature verifier argv_template must begin with binary_path")
        try:
            run_kwargs: dict[str, Any] = {"timeout": self.timeout}
            if self.cwd is not None:
                run_kwargs["cwd"] = self.cwd
            if self.env is not None:
                run_kwargs["env"] = self.env
            output = self.runner.run(argv, **run_kwargs)
        except Exception as exc:
            return SignatureVerificationResult(
                verified=False,
                status="blocked",
                markers=(),
                evidence={
                    "reason": "VERIFIER_EXECUTION_UNAVAILABLE",
                    "exception": type(exc).__name__,
                    "verifier_binary": binary,
                    "verifier_binary_sha256": actual_binary_hash,
                    "archive_path": str(archive),
                    "archive_sha256": archive_hash,
                    "public_certificate_path": str(certificate),
                    "public_certificate_file_sha256": cert_hash,
                    "working_directory": self.cwd,
                    "environment_names": sorted(self.env) if self.env is not None else [],
                },
            )
        text = output.stdout.decode("utf-8", errors="replace")
        lines = text.splitlines()
        matched_lines: list[str] = []
        for pattern in self._marker_patterns:
            for line in lines:
                if pattern.fullmatch(line) is not None:
                    matched_lines.append(line)
                    break
        matched = tuple(matched_lines)
        digests: list[str] = []
        if self._digest_pattern is not None:
            for line in lines:
                digest_match = self._digest_pattern.fullmatch(line)
                if digest_match is not None:
                    digests.append(digest_match.group(1))
        digest_consistent = len(set(digests)) <= 1
        signed_data_digest = digests[0] if digests and digest_consistent else None
        verified = (
            output.returncode == 0
            and len(matched) == len(self.required_markers)
            and digest_consistent
        )
        evidence = {
            "verifier_binary": binary,
            "verifier_binary_sha256": actual_binary_hash,
            "archive_path": str(archive),
            "archive_sha256": archive_hash,
            "public_certificate_path": str(certificate),
            "public_certificate_file_sha256": cert_hash,
            "returncode": output.returncode,
            "required_markers": list(self.required_markers),
            "matched_markers": list(matched),
            "stdout_sha256": hashlib.sha256(output.stdout).hexdigest(),
            "stderr_sha256": hashlib.sha256(output.stderr).hexdigest(),
            "working_directory": self.cwd,
            "environment_names": sorted(self.env) if self.env is not None else [],
        }
        if signed_data_digest is not None:
            evidence["signed_data_sha256_digest"] = signed_data_digest
        return SignatureVerificationResult(
            verified=verified,
            status="verified" if verified else "failed",
            markers=matched,
            evidence=evidence,
        )


def _check(check_id: str, ok: bool, code: str, message: str) -> CheckResult:
    return CheckResult(
        check_id=check_id,
        status=CheckStatus.OK if ok else CheckStatus.FAILED,
        required=True,
        code=code,
        message=message,
    )


def _parse_properties(raw: bytes, label: str) -> dict[str, str]:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{label} is not UTF-8") from exc
    result: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if "=" not in stripped:
            raise ValueError(f"{label} contains a malformed line")
        key, value = stripped.split("=", 1)
        if not key or key in result:
            raise ValueError(f"{label} contains an empty or duplicate key")
        result[key] = value
    return result


class RealOtaValidator:
    """Validates real AB OTA structure and independently gates signature verification."""

    def __init__(
        self,
        *,
        expected_otacert_fingerprint: str,
        expected_otacert_fingerprint_algorithm: str | None = None,
        expected_otacert_der_sha1: str | None = None,
        expected_public_key_spki_sha256: str | None = None,
        expected_device: str = "T817",
        expected_sdk_level: int = 36,
        expected_android_release: int = 16,
        expected_build_type: str = "user",
        required_members: Sequence[str] = DEFAULT_REQUIRED_AB_MEMBERS,
        certificate_service: OpenSSLCertificateService | None = None,
        signature_verifier: Any | None = None,
        public_certificate_path: str | os.PathLike[str] | None = None,
        key_prefix: str = "releasekey",
        max_uncompressed_bytes: int = 8 * 1024 * 1024 * 1024,
        max_small_member_bytes: int = 2 * 1024 * 1024,
    ) -> None:
        self.expected_otacert_fingerprint, self.expected_otacert_fingerprint_algorithm = (
            normalize_profile_certificate_fingerprint(
                expected_otacert_fingerprint,
                expected_otacert_fingerprint_algorithm,
            )
        )
        self.expected_otacert_der_sha1 = (
            normalize_profile_certificate_fingerprint(
                expected_otacert_der_sha1,
                "x509_der_sha1",
            )[0]
            if expected_otacert_der_sha1 is not None
            else None
        )
        self.expected_public_key_spki_sha256 = (
            normalize_certificate_fingerprint(expected_public_key_spki_sha256)
            if expected_public_key_spki_sha256 is not None
            else None
        )
        self.expected_device = expected_device
        self.expected_sdk_level = expected_sdk_level
        self.expected_android_release = expected_android_release
        self.expected_build_type = expected_build_type
        self.required_members = tuple(required_members)
        self.certificate_service = certificate_service or OpenSSLCertificateService(require_binary=False)
        self.signature_verifier = signature_verifier
        self.public_certificate_path = str(public_certificate_path) if public_certificate_path is not None else None
        self.key_prefix = key_prefix
        self.max_uncompressed_bytes = max_uncompressed_bytes
        self.max_small_member_bytes = max_small_member_bytes

    def _resolve_public_certificate(self, archive_path: Path) -> Path | None:
        if self.public_certificate_path is not None:
            candidate = Path(self.public_certificate_path)
        else:
            job_root = archive_path.parent.parent
            candidate = job_root / "private" / "overlay" / (self.key_prefix + ".x509.pem")
        try:
            info = os.lstat(str(candidate))
        except OSError:
            return None
        if stat_module.S_ISLNK(info.st_mode) or not stat_module.S_ISREG(info.st_mode):
            return None
        return candidate

    @staticmethod
    def _safe_member(name: str) -> bool:
        if not name or "\\" in name or "\x00" in name or any(ord(char) < 32 for char in name):
            return False
        parsed = PurePosixPath(name)
        if parsed.is_absolute() or str(parsed) != name:
            return False
        if ":" in parsed.parts[0]:
            return False
        return all(part not in {"", ".", ".."} for part in parsed.parts)

    def validate(
        self,
        staged_path: str | os.PathLike[str],
        operation: Operation | str,
        *,
        raise_on_invalid: bool = True,
    ) -> ArtifactValidationReport:
        expected_operation = operation if isinstance(operation, Operation) else Operation(operation)
        path = Path(staged_path)
        try:
            info = os.lstat(str(path))
        except OSError as exc:
            raise ArtifactValidationError(f"staged OTA is missing: {path}") from exc
        if stat_module.S_ISLNK(info.st_mode) or not stat_module.S_ISREG(info.st_mode):
            raise ArtifactValidationError("staged OTA must be a regular non-symlink file")
        if info.st_size <= 0:
            raise ArtifactValidationError("staged OTA is empty")
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        archive_sha256 = digest.hexdigest()

        checks: list[CheckResult] = [
            _check("archive.file", True, "OTA_FILE_OK", "staged OTA is a non-empty regular file")
        ]
        structure_reason: str | None = None
        evidence: dict[str, Any] = {
            "archive_path": str(path),
            "archive_sha256": archive_sha256,
            "archive_size_bytes": info.st_size,
        }
        structure_valid = False
        metadata: dict[str, str] = {}
        payload_properties: dict[str, str] = {}
        actual_otacert_fp: str | None = None
        actual_otacert_der_sha1: str | None = None
        actual_otacert_spki_sha256: str | None = None
        try:
            with zipfile.ZipFile(path, "r") as archive:
                members = archive.infolist()
                names: list[str] = []
                seen: set[str] = set()
                total_uncompressed = 0
                member_error: tuple[str, str] | None = None
                for member in members:
                    if not self._safe_member(member.filename):
                        member_error = ("OTA_UNSAFE_MEMBER", f"unsafe ZIP member: {member.filename!r}")
                        break
                    if member.filename in seen:
                        member_error = ("OTA_DUPLICATE_MEMBER", f"duplicate ZIP member: {member.filename!r}")
                        break
                    seen.add(member.filename)
                    names.append(member.filename)
                    mode = (member.external_attr >> 16) & 0xFFFF
                    file_type = stat_module.S_IFMT(mode)
                    if file_type not in (0, stat_module.S_IFREG, stat_module.S_IFDIR):
                        member_error = ("OTA_SPECIAL_OR_SYMLINK_MEMBER", f"forbidden member type: {member.filename!r}")
                        break
                    total_uncompressed += max(0, int(member.file_size))
                    if total_uncompressed > self.max_uncompressed_bytes:
                        member_error = ("OTA_TOO_LARGE", "OTA uncompressed size exceeds configured limit")
                        break
                if member_error is not None:
                    structure_reason = member_error[0]
                    checks.append(_check("archive.members", False, member_error[0], member_error[1]))
                else:
                    checks.append(_check("archive.members", True, "OTA_MEMBERS_SAFE", "ZIP members are safe and unique"))
                    missing_members = [name for name in self.required_members if name not in seen]
                    if missing_members:
                        structure_reason = "OTA_REQUIRED_MEMBER_MISSING"
                        checks.append(_check("archive.ab_members", False, structure_reason, "missing required AB members: " + ", ".join(missing_members)))
                    else:
                        checks.append(_check("archive.ab_members", True, "OTA_AB_MEMBERS_OK", "all required AB OTA members are present"))
                        bad_member = archive.testzip()
                        if bad_member is not None:
                            structure_reason = "OTA_CRC_FAILED"
                            checks.append(_check("archive.crc", False, structure_reason, f"ZIP CRC check failed for member: {bad_member}"))
                        else:
                            checks.append(_check("archive.crc", True, "OTA_CRC_OK", "ZIP CRC check passed"))
                            for small_name in (AB_METADATA_MEMBER, AB_PAYLOAD_PROPERTIES_MEMBER, AB_OTACERT_MEMBER):
                                if archive.getinfo(small_name).file_size > self.max_small_member_bytes:
                                    raise ValueError(f"small OTA member exceeds parsing limit: {small_name}")
                            metadata_bytes = archive.read(AB_METADATA_MEMBER)
                            properties_bytes = archive.read(AB_PAYLOAD_PROPERTIES_MEMBER)
                            otacert_bytes = archive.read(AB_OTACERT_MEMBER)
                            metadata = _parse_properties(metadata_bytes, "OTA metadata")
                            payload_properties = _parse_properties(properties_bytes, "payload_properties.txt")
                            payload_bin_info = archive.getinfo(AB_PAYLOAD_MEMBER)
                            metadata_pb_info = archive.getinfo(AB_METADATA_PB_MEMBER)
                            care_map_info = archive.getinfo(AB_CARE_MAP_MEMBER)
                            evidence.update({
                                "metadata_sha256": hashlib.sha256(metadata_bytes).hexdigest(),
                                "payload_properties_sha256": hashlib.sha256(properties_bytes).hexdigest(),
                                "otacert_member_sha256": hashlib.sha256(otacert_bytes).hexdigest(),
                                "payload_bin_size_bytes": payload_bin_info.file_size,
                                "metadata_pb_size_bytes": metadata_pb_info.file_size,
                                "care_map_pb_size_bytes": care_map_info.file_size,
                                "member_names": names,
                            })
                            if payload_bin_info.file_size <= 0 or metadata_pb_info.file_size <= 0 or care_map_info.file_size <= 0:
                                structure_reason = "OTA_PAYLOAD_MEMBER_EMPTY"
                                checks.append(_check("payload.members", False, structure_reason, f"{AB_PAYLOAD_MEMBER}/{AB_METADATA_PB_MEMBER}/{AB_CARE_MAP_MEMBER} must be non-empty"))
                            else:
                                checks.append(_check("payload.members", True, "OTA_PAYLOAD_MEMBERS_OK", "AB payload members are non-empty"))
                                metadata_fields_ok = (
                                    metadata.get("ota-type") == "AB"
                                    and bool(metadata.get("pre-device"))
                                    and bool(metadata.get("post-build"))
                                    and bool(metadata.get("post-build-incremental"))
                                    and bool(metadata.get("post-security-patch-level"))
                                )
                                if expected_operation in (
                                    Operation.UPGRADE_DELTA,
                                    Operation.DOWNGRADE_WIPE,
                                    Operation.DOWNGRADE_KEEP,
                                ):
                                    metadata_fields_ok = metadata_fields_ok and bool(metadata.get("pre-build")) and bool(metadata.get("pre-build-incremental"))
                                if not metadata_fields_ok:
                                    structure_reason = "OTA_METADATA_FIELDS_INVALID"
                                    checks.append(_check("metadata.fields", False, structure_reason, "OTA metadata is missing required AB/build fields"))
                                else:
                                    checks.append(_check("metadata.fields", True, "OTA_METADATA_FIELDS_OK", "OTA metadata required fields are present"))
                                    device_ok = (
                                        metadata.get("pre-device") == self.expected_device
                                        and metadata.get("post-sdk-level") == str(self.expected_sdk_level)
                                    )
                                    if not device_ok:
                                        structure_reason = "OTA_DEVICE_OR_SDK_MISMATCH"
                                        checks.append(_check("metadata.device", False, structure_reason, "pre-device or post-sdk-level does not match expected device"))
                                    else:
                                        checks.append(_check("metadata.device", True, "OTA_DEVICE_SDK_OK", "pre-device and post-sdk-level match"))
                                        release_fragment = f"/{self.expected_device}:{self.expected_android_release}/"
                                        type_fragment = f":{self.expected_build_type}/release-keys"
                                        build_values = [metadata.get("post-build", "")]
                                        if metadata.get("pre-build"):
                                            build_values.append(metadata["pre-build"])
                                        builds_ok = all(release_fragment in value and type_fragment in value for value in build_values)
                                        if not builds_ok:
                                            structure_reason = "OTA_BUILD_METADATA_MISMATCH"
                                            checks.append(_check("metadata.build", False, structure_reason, "build metadata does not match expected device/release/build-type"))
                                        else:
                                            checks.append(_check("metadata.build", True, "OTA_BUILD_METADATA_OK", "build metadata matches expected device/release/build-type"))
                                            downgrade_metadata_ok = True
                                            if expected_operation is Operation.DOWNGRADE_WIPE:
                                                pre_incremental = metadata.get("pre-build-incremental", "")
                                                post_incremental = metadata.get("post-build-incremental", "")
                                                direction_ok = (
                                                    len(pre_incremental) == 8
                                                    and len(post_incremental) == 8
                                                    and pre_incremental.isdigit()
                                                    and post_incremental.isdigit()
                                                    and int(post_incremental) < int(pre_incremental)
                                                )
                                                downgrade_metadata_ok = (
                                                    direction_ok
                                                    and metadata.get("ota-downgrade") == "yes"
                                                    and metadata.get("ota-wipe") == "yes"
                                                )
                                            elif expected_operation is Operation.DOWNGRADE_KEEP:
                                                pre_incremental = metadata.get("pre-build-incremental", "")
                                                post_incremental = metadata.get("post-build-incremental", "")
                                                direction_ok = (
                                                    len(pre_incremental) == 8
                                                    and len(post_incremental) == 8
                                                    and pre_incremental.isdigit()
                                                    and post_incremental.isdigit()
                                                    and int(post_incremental) < int(pre_incremental)
                                                )
                                                downgrade_metadata_ok = (
                                                    direction_ok
                                                    and metadata.get("ota-downgrade") == "yes"
                                                    and "ota-wipe" not in metadata
                                                )
                                            if not downgrade_metadata_ok:
                                                structure_reason = "OTA_DOWNGRADE_METADATA_SEMANTIC_MISMATCH"
                                                checks.append(_check("metadata.downgrade", False, structure_reason, "downgrade metadata does not match the requested wipe/keep semantics"))
                                            else:
                                                if expected_operation in (Operation.DOWNGRADE_WIPE, Operation.DOWNGRADE_KEEP):
                                                    checks.append(_check("metadata.downgrade", True, "OTA_DOWNGRADE_METADATA_OK", "downgrade metadata matches the requested product semantics"))
                                                required_payload_keys = ("FILE_SIZE", "METADATA_SIZE", "FILE_HASH", "METADATA_HASH")
                                                props_ok = all(payload_properties.get(key) for key in required_payload_keys)
                                                if props_ok:
                                                    try:
                                                        props_ok = int(payload_properties["FILE_SIZE"]) > 0 and int(payload_properties["METADATA_SIZE"]) > 0
                                                    except ValueError:
                                                        props_ok = False
                                                if not props_ok:
                                                    structure_reason = "OTA_PAYLOAD_PROPERTIES_INVALID"
                                                    checks.append(_check("payload_properties.fields", False, structure_reason, "payload_properties.txt is missing valid size/hash fields"))
                                                else:
                                                    checks.append(_check("payload_properties.fields", True, "OTA_PAYLOAD_PROPERTIES_OK", "payload properties size/hash fields are present"))
                                                    powerwash_ok = True
                                                    if expected_operation is Operation.DOWNGRADE_WIPE:
                                                        powerwash_ok = payload_properties.get("POWERWASH") == "1"
                                                    elif expected_operation is Operation.DOWNGRADE_KEEP:
                                                        powerwash_ok = "POWERWASH" not in payload_properties
                                                    if not powerwash_ok:
                                                        structure_reason = "OTA_DOWNGRADE_POWERWASH_SEMANTIC_MISMATCH"
                                                        checks.append(_check("payload_properties.powerwash", False, structure_reason, "POWERWASH presence does not match the requested wipe/keep semantics"))
                                                    else:
                                                        if expected_operation in (Operation.DOWNGRADE_WIPE, Operation.DOWNGRADE_KEEP):
                                                            checks.append(_check("payload_properties.powerwash", True, "OTA_DOWNGRADE_POWERWASH_OK", "POWERWASH presence matches the requested product semantics"))
                                                        try:
                                                            if self.expected_otacert_fingerprint_algorithm == "x509_der_sha1":
                                                                actual_otacert_fp = self.certificate_service.certificate_fingerprint(
                                                                    otacert_bytes,
                                                                    algorithm="x509_der_sha1",
                                                                )
                                                                actual_otacert_der_sha1 = actual_otacert_fp
                                                            else:
                                                                actual_otacert_fp = self.certificate_service.certificate_fingerprint(otacert_bytes)
                                                                if self.expected_otacert_der_sha1 is not None:
                                                                    actual_otacert_der_sha1 = self.certificate_service.certificate_fingerprint(
                                                                        otacert_bytes,
                                                                        algorithm="x509_der_sha1",
                                                                    )
                                                            if self.expected_public_key_spki_sha256 is not None:
                                                                actual_otacert_spki_sha256 = (
                                                                    self.certificate_service.certificate_spki_sha256(otacert_bytes)
                                                                )
                                                        except OtaToolError as exc:
                                                            structure_reason = exc.code
                                                            checks.append(_check("otacert.fingerprint", False, structure_reason, "embedded public certificate could not be fingerprinted"))
                                                        else:
                                                            primary_ok = actual_otacert_fp == self.expected_otacert_fingerprint
                                                            sha1_ok = (
                                                                self.expected_otacert_der_sha1 is None
                                                                or actual_otacert_der_sha1 == self.expected_otacert_der_sha1
                                                            )
                                                            spki_ok = (
                                                                self.expected_public_key_spki_sha256 is None
                                                                or actual_otacert_spki_sha256 == self.expected_public_key_spki_sha256
                                                            )
                                                            if primary_ok and sha1_ok and spki_ok:
                                                                algorithm_label = (
                                                                    "SHA-1"
                                                                    if self.expected_otacert_fingerprint_algorithm == "x509_der_sha1"
                                                                    else "SHA-256"
                                                                )
                                                                checks.append(_check("otacert.fingerprint", True, "OTA_OTACERT_FINGERPRINT_OK", f"embedded otacert {algorithm_label} matches expected public certificate fingerprint"))
                                                                if self.expected_otacert_der_sha1 is not None:
                                                                    checks.append(_check("otacert.der_sha1", True, "OTA_OTACERT_DER_SHA1_OK", "embedded otacert X.509 DER SHA-1 matches expected public certificate"))
                                                                if self.expected_public_key_spki_sha256 is not None:
                                                                    checks.append(_check("otacert.spki_sha256", True, "OTA_OTACERT_SPKI_SHA256_OK", "embedded otacert SPKI DER SHA-256 matches expected public key"))
                                                                structure_valid = True
                                                            elif not primary_ok:
                                                                structure_reason = "OTA_OTACERT_FINGERPRINT_MISMATCH"
                                                                checks.append(_check("otacert.fingerprint", False, structure_reason, "embedded otacert fingerprint does not match expected public certificate"))
                                                            elif not sha1_ok:
                                                                structure_reason = "OTA_OTACERT_DER_SHA1_MISMATCH"
                                                                checks.append(_check("otacert.der_sha1", False, structure_reason, "embedded otacert X.509 DER SHA-1 does not match expected public certificate"))
                                                            else:
                                                                structure_reason = "OTA_OTACERT_SPKI_MISMATCH"
                                                                checks.append(_check("otacert.spki_sha256", False, structure_reason, "embedded otacert SPKI DER SHA-256 does not match expected public key"))
        except (zipfile.BadZipFile, zipfile.LargeZipFile, RuntimeError, OSError, ValueError, KeyError) as exc:
            structure_reason = structure_reason or "OTA_ARCHIVE_INVALID"
            checks.append(_check("archive.zip", False, structure_reason, f"cannot read valid AB OTA ZIP: {type(exc).__name__}"))
            structure_valid = False

        evidence["structure_valid"] = structure_valid
        if metadata:
            evidence["metadata"] = {key: metadata[key] for key in ("ota-type", "pre-device", "post-sdk-level", "pre-build", "post-build", "post-build-incremental", "pre-build-incremental", "post-security-patch-level", "ota-downgrade", "ota-wipe") if key in metadata}
        if payload_properties:
            evidence["payload_properties"] = {key: payload_properties[key] for key in ("FILE_SIZE", "METADATA_SIZE", "FILE_HASH", "METADATA_HASH", "POWERWASH") if key in payload_properties}
        evidence["embedded_otacert_fingerprint"] = actual_otacert_fp
        evidence["expected_otacert_fingerprint"] = self.expected_otacert_fingerprint
        evidence["otacert_fingerprint_algorithm"] = self.expected_otacert_fingerprint_algorithm
        if self.expected_otacert_fingerprint_algorithm == "x509_der_sha1":
            evidence["embedded_otacert_sha1"] = actual_otacert_fp
            evidence["expected_otacert_sha1"] = self.expected_otacert_fingerprint
        else:
            evidence["embedded_otacert_sha256"] = actual_otacert_fp
            evidence["expected_otacert_sha256"] = self.expected_otacert_fingerprint
        if actual_otacert_der_sha1 is not None:
            evidence["embedded_otacert_der_sha1"] = actual_otacert_der_sha1
            evidence["embedded_otacert_sha1"] = actual_otacert_der_sha1
        if self.expected_otacert_der_sha1 is not None:
            evidence["expected_otacert_der_sha1"] = self.expected_otacert_der_sha1
            evidence["expected_otacert_sha1"] = self.expected_otacert_der_sha1
        if actual_otacert_spki_sha256 is not None:
            evidence["embedded_otacert_spki_sha256"] = actual_otacert_spki_sha256
        if self.expected_public_key_spki_sha256 is not None:
            evidence["expected_otacert_spki_sha256"] = self.expected_public_key_spki_sha256

        signature_verified = False
        signature_status = "skipped_structure_invalid"
        signature_evidence: dict[str, Any] = {}
        if structure_valid:
            public_certificate = self._resolve_public_certificate(path)
            if public_certificate is None:
                signature_status = "blocked"
                signature_evidence = {"reason": "PUBLIC_CERTIFICATE_UNAVAILABLE"}
                checks.append(_check("signature.verification", False, "SIGNATURE_VERIFICATION_BLOCKED", "public certificate is unavailable for independent signature verification"))
            elif self.signature_verifier is None:
                signature_status = "blocked"
                signature_evidence = {
                    "reason": "SIGNATURE_VERIFIER_COMMAND_UNVERIFIED",
                    "blocker": "Exact 226 check_ota_package_signature argv and required output markers must be confirmed before real signature validation.",
                }
                checks.append(_check("signature.verification", False, "SIGNATURE_VERIFICATION_BLOCKED", "independent signature verifier configuration is not verified"))
            else:
                try:
                    sig_result = self.signature_verifier.verify(path, public_certificate)
                except ExternalVerifierUnavailableError as exc:
                    signature_status = "blocked"
                    signature_evidence = {"reason": exc.code, "message": exc.message}
                    checks.append(_check("signature.verification", False, "SIGNATURE_VERIFICATION_BLOCKED", exc.message))
                else:
                    signature_status = sig_result.status
                    signature_verified = bool(sig_result.verified)
                    signature_evidence = dict(sig_result.evidence)
                    checks.append(
                        _check(
                            "signature.verification",
                            signature_verified,
                            "OTA_SIGNATURE_VERIFIED" if signature_verified else "OTA_SIGNATURE_VERIFICATION_FAILED",
                            "whole-package and payload signatures independently verified"
                            if signature_verified
                            else "independent signature verification failed or did not emit required markers",
                        )
                    )
        evidence["signature_verification_status"] = signature_status
        evidence["signature"] = signature_evidence

        overall_valid = structure_valid and signature_verified
        report = ArtifactValidationReport(
            valid=overall_valid,
            sha256=archive_sha256,
            size_bytes=info.st_size,
            checks=tuple(checks),
            signature_verified=signature_verified,
            real_ota_validated=overall_valid,
            structure_valid=structure_valid,
            signature_verification_status=signature_status,
            evidence=evidence,
        )
        if not overall_valid and raise_on_invalid:
            if not structure_valid:
                raise ArtifactValidationError(
                    f"{structure_reason}: OTA structure validation failed",
                    details={"reason": structure_reason, "structure_valid": False, "evidence": evidence},
                )
            if signature_status == "blocked":
                raise ExternalVerifierUnavailableError(
                    "OTA signature verification is blocked: "
                    + str(signature_evidence.get("message") or signature_evidence.get("blocker") or signature_evidence.get("reason")),
                    details={"evidence": evidence},
                )
            raise SignatureVerificationError(
                "independent OTA signature verification failed",
                details={"evidence": evidence},
            )
        return report
