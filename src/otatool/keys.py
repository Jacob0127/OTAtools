"""Isolated job-private key injection interface and fake implementation."""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .errors import PolicyViolationError
from .job_store import force_rmtree
from .models import JobPlan

KEY_PREFIX_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


@dataclass(frozen=True)
class KeyInjectionResult:
    overlay_dir: str
    key_prefix_path: str
    certificate_fingerprint: str
    injected_names: tuple[str, ...]
    certificate_fingerprint_algorithm: str | None = None
    certificate_der_sha1: str | None = None
    public_key_spki_sha256: str | None = None

    def to_manifest_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "certificate_fingerprint": self.certificate_fingerprint,
        }
        if self.certificate_fingerprint_algorithm is not None:
            result["certificate_fingerprint_algorithm"] = self.certificate_fingerprint_algorithm
        if self.certificate_der_sha1 is not None:
            result["certificate_der_sha1"] = self.certificate_der_sha1
        if self.public_key_spki_sha256 is not None:
            result["public_key_spki_sha256"] = self.public_key_spki_sha256
        return result


def _write_private_file(path: Path, data: bytes) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(str(path), flags, 0o600)
    try:
        if os.name != "nt":
            os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            descriptor = -1
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
    finally:
        if descriptor >= 0:
            os.close(descriptor)


class FakeKeyInjector:
    """Writes synthetic key material only into a job-private overlay; never logs contents."""

    def __init__(
        self,
        *,
        key_prefix: str = "releasekey",
        private_key_bytes: bytes = b"FAKE-PRIVATE-KEY-MATERIAL-DO-NOT-LEAK\n",
        certificate_bytes: bytes = b"FAKE-CERTIFICATE-MATERIAL-DO-NOT-LEAK\n",
    ) -> None:
        if KEY_PREFIX_RE.fullmatch(key_prefix) is None or ".." in key_prefix:
            raise ValueError("key_prefix must be a controlled file-name prefix")
        self.key_prefix = key_prefix
        self._private_key_bytes = bytes(private_key_bytes)
        self._certificate_bytes = bytes(certificate_bytes)
        self._certificate_fingerprint = hashlib.sha256(self._certificate_bytes).hexdigest()

    def __repr__(self) -> str:
        return f"<FakeKeyInjector key_prefix={self.key_prefix!r}>"

    @property
    def certificate_fingerprint(self) -> str:
        return self._certificate_fingerprint

    def inject(self, plan: JobPlan, overlay_root: str | os.PathLike[str]) -> KeyInjectionResult:
        del plan
        overlay = Path(overlay_root)
        if os.path.lexists(str(overlay)):
            raise PolicyViolationError(f"key overlay already exists: {overlay}")
        if not overlay.parent.is_dir():
            raise PolicyViolationError(f"key overlay parent is missing: {overlay.parent}")
        overlay.mkdir(mode=0o700)
        if os.name != "nt":
            os.chmod(str(overlay), 0o700)
        private_path = overlay / (self.key_prefix + ".pk8")
        certificate_path = overlay / (self.key_prefix + ".x509.pem")
        _write_private_file(private_path, self._private_key_bytes)
        _write_private_file(certificate_path, self._certificate_bytes)
        return KeyInjectionResult(
            overlay_dir=str(overlay),
            key_prefix_path=str(overlay / self.key_prefix),
            certificate_fingerprint=self._certificate_fingerprint,
            injected_names=(private_path.name, certificate_path.name),
        )

    def cleanup(self, overlay_root: str | os.PathLike[str]) -> None:
        force_rmtree(overlay_root)
