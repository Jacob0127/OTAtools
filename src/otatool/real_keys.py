"""Job-private real key injection with OpenSSL pairing and no content logging."""

from __future__ import annotations

import os
import shutil
import stat as stat_module
from pathlib import Path

from .errors import KeyPairingError, RuntimeAdapterError
from .external import (
    OpenSSLCertificateService,
    normalize_certificate_fingerprint,
    normalize_profile_certificate_fingerprint,
)
from .job_store import force_rmtree
from .keys import KEY_PREFIX_RE, KeyInjectionResult
from .models import JobPlan
from .profile import is_within


class RealKeyInjector:
    """Copies only the configured PK8 and public certificate into a 0700 overlay."""

    def __init__(
        self,
        *,
        key_dir: str | os.PathLike[str],
        key_prefix: str,
        expected_certificate_fingerprint: str,
        certificate_service: OpenSSLCertificateService,
        expected_certificate_fingerprint_algorithm: str | None = None,
        expected_certificate_der_sha1: str | None = None,
        expected_public_key_spki_sha256: str | None = None,
    ) -> None:
        if KEY_PREFIX_RE.fullmatch(key_prefix) is None or ".." in key_prefix:
            raise ValueError("key_prefix must be a controlled file-name prefix")
        self.key_dir = str(Path(key_dir).expanduser().resolve(strict=False))
        self.key_prefix = key_prefix
        self.expected_certificate_fingerprint, self.expected_certificate_fingerprint_algorithm = (
            normalize_profile_certificate_fingerprint(
                expected_certificate_fingerprint,
                expected_certificate_fingerprint_algorithm,
            )
        )
        self._record_fingerprint_algorithm = (
            expected_certificate_fingerprint_algorithm is not None
            or expected_certificate_der_sha1 is not None
            or expected_public_key_spki_sha256 is not None
        )
        self.expected_certificate_der_sha1 = (
            normalize_profile_certificate_fingerprint(
                expected_certificate_der_sha1,
                "x509_der_sha1",
            )[0]
            if expected_certificate_der_sha1 is not None
            else None
        )
        self.expected_public_key_spki_sha256 = (
            normalize_certificate_fingerprint(expected_public_key_spki_sha256)
            if expected_public_key_spki_sha256 is not None
            else None
        )
        self.certificate_service = certificate_service

    def __repr__(self) -> str:
        return f"<RealKeyInjector key_prefix={self.key_prefix!r}>"

    @staticmethod
    def _copy_private_file(source_path: Path, destination_path: Path) -> None:
        try:
            source_info = os.lstat(str(source_path))
        except OSError as exc:
            raise RuntimeAdapterError(f"key source file is unavailable: {source_path}") from exc
        if stat_module.S_ISLNK(source_info.st_mode) or not stat_module.S_ISREG(source_info.st_mode):
            raise RuntimeAdapterError("key source must be a regular non-symlink file")
        if not os.access(str(source_path), os.R_OK):
            raise RuntimeAdapterError("key source is not readable")
        source_flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        destination_flags = (
            os.O_WRONLY
            | os.O_CREAT
            | os.O_EXCL
            | getattr(os, "O_NOFOLLOW", 0)
        )
        try:
            source_fd = os.open(str(source_path), source_flags)
        except OSError as exc:
            raise RuntimeAdapterError("key source could not be opened safely") from exc
        try:
            destination_fd = os.open(str(destination_path), destination_flags, 0o600)
        except OSError as exc:
            os.close(source_fd)
            raise RuntimeAdapterError("private overlay key file could not be created") from exc
        try:
            if os.name != "nt":
                os.fchmod(destination_fd, 0o600)
            with os.fdopen(source_fd, "rb") as reader, os.fdopen(destination_fd, "wb") as writer:
                source_fd = -1
                destination_fd = -1
                shutil.copyfileobj(reader, writer, length=1024 * 1024)
                writer.flush()
                os.fsync(writer.fileno())
            if os.name != "nt":
                os.chmod(str(destination_path), 0o600)
        except OSError as exc:
            raise RuntimeAdapterError("private overlay key copy failed") from exc
        finally:
            if source_fd >= 0:
                os.close(source_fd)
            if destination_fd >= 0:
                os.close(destination_fd)

    def inject(self, plan: JobPlan, overlay_root: str | os.PathLike[str]) -> KeyInjectionResult:
        del plan
        overlay = Path(overlay_root)
        if is_within(str(overlay.resolve(strict=False)), self.key_dir, allow_equal=True) or is_within(
            self.key_dir, str(overlay.resolve(strict=False)), allow_equal=True
        ):
            raise RuntimeAdapterError("job private key overlay must not overlap the source key directory")
        if os.path.lexists(str(overlay)):
            raise RuntimeAdapterError(f"key overlay already exists: {overlay}")
        if not overlay.parent.is_dir():
            raise RuntimeAdapterError(f"key overlay parent is missing: {overlay.parent}")
        source_private = Path(self.key_dir) / (self.key_prefix + ".pk8")
        source_certificate = Path(self.key_dir) / (self.key_prefix + ".x509.pem")
        destination_private = overlay / source_private.name
        destination_certificate = overlay / source_certificate.name
        try:
            overlay.mkdir(mode=0o700)
            if os.name != "nt":
                os.chmod(str(overlay), 0o700)
            self._copy_private_file(source_private, destination_private)
            self._copy_private_file(source_certificate, destination_certificate)
            pairing = self.certificate_service.verify_pair(
                destination_private,
                destination_certificate,
                expected_certificate_fingerprint=self.expected_certificate_fingerprint,
                expected_certificate_fingerprint_algorithm=self.expected_certificate_fingerprint_algorithm,
                expected_certificate_der_sha1=self.expected_certificate_der_sha1,
                expected_public_key_spki_sha256=self.expected_public_key_spki_sha256,
            )
            if not pairing.match:
                raise KeyPairingError("PK8 private key and public certificate do not match")
        except Exception:
            try:
                force_rmtree(overlay)
            except OSError:
                pass
            raise
        fingerprint = (
            pairing.certificate_sha1
            if self.expected_certificate_fingerprint_algorithm == "x509_der_sha1"
            else pairing.certificate_sha256
        )
        return KeyInjectionResult(
            overlay_dir=str(overlay),
            key_prefix_path=str(overlay / self.key_prefix),
            certificate_fingerprint=fingerprint,
            injected_names=(destination_private.name, destination_certificate.name),
            certificate_fingerprint_algorithm=(
                self.expected_certificate_fingerprint_algorithm
                if self._record_fingerprint_algorithm
                else None
            ),
            certificate_der_sha1=(
                pairing.certificate_sha1 if self.expected_certificate_der_sha1 is not None else None
            ),
            public_key_spki_sha256=(
                pairing.public_key_spki_sha256 if self.expected_public_key_spki_sha256 is not None else None
            ),
        )

    def cleanup(self, overlay_root: str | os.PathLike[str]) -> None:
        force_rmtree(overlay_root)
