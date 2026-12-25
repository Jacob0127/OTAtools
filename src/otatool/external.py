"""Controlled external-command helper and OpenSSL public-certificate operations."""

from __future__ import annotations

import hashlib
import hmac
import os
import stat as stat_module
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Sequence

from .errors import KeyPairingError


@dataclass(frozen=True)
class CommandOutput:
    returncode: int
    stdout: bytes = b""
    stderr: bytes = b""


class ExternalCommandRunner:
    """Runs explicit argv arrays without a shell and never logs stdout/stderr."""

    def run(
        self,
        argv: Sequence[str],
        *,
        input_bytes: bytes | None = None,
        timeout: float | None = None,
        cwd: str | os.PathLike[str] | None = None,
        env: Mapping[str, str] | None = None,
    ) -> CommandOutput:
        if isinstance(argv, (str, bytes)) or not isinstance(argv, Sequence) or not argv:
            raise ValueError("external command argv must be a non-empty sequence")
        arguments = [str(item) for item in argv]
        completed = subprocess.run(
            arguments,
            shell=False,
            input=input_bytes,
            stdin=subprocess.DEVNULL if input_bytes is None else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
            cwd=None if cwd is None else str(cwd),
            env=None if env is None else dict(env),
        )
        return CommandOutput(completed.returncode, completed.stdout, completed.stderr)


@dataclass(frozen=True)
class PairingResult:
    match: bool
    certificate_sha256: str
    certificate_sha1: str = ""
    public_key_spki_sha256: str = ""

    def to_manifest_record(self) -> dict[str, object]:
        return {
            "match": self.match,
            "certificate_sha256": self.certificate_sha256,
        }


def normalize_certificate_fingerprint(value: str) -> str:
    normalized = value.replace(":", "").strip().lower()
    if len(normalized) != 64 or any(char not in "0123456789abcdef" for char in normalized):
        raise ValueError("certificate fingerprint must be 64 hexadecimal characters, optionally colon-separated")
    return normalized


def normalize_profile_certificate_fingerprint(
    value: str,
    algorithm: str | None = None,
) -> tuple[str, str]:
    """Normalizes an evidence fingerprint and resolves its explicit digest algorithm."""

    normalized = value.replace(":", "").strip().lower()
    if any(char not in "0123456789abcdef" for char in normalized):
        raise ValueError("certificate fingerprint must contain hexadecimal characters only")
    if algorithm is None:
        if len(normalized) == 64:
            return normalized, "x509_der_sha256"
        if len(normalized) == 40:
            raise ValueError("a 40-hex certificate fingerprint requires explicit x509_der_sha1")
        raise ValueError("certificate fingerprint must be 40 or 64 hexadecimal characters")
    if algorithm not in {"x509_der_sha256", "x509_der_sha1"}:
        raise ValueError("certificate fingerprint algorithm must be x509_der_sha256 or x509_der_sha1")
    expected_length = 64 if algorithm == "x509_der_sha256" else 40
    if len(normalized) != expected_length:
        raise ValueError("certificate fingerprint length does not match its declared algorithm")
    return normalized, algorithm


class OpenSSLCertificateService:
    """Computes public certificate fingerprints and checks PK8/certificate pairing.

    Private-key material stays inside the external OpenSSL process or source
    file. Python retains only public-key DER bytes long enough to compare them
    and never logs or persists those bytes.
    """

    def __init__(
        self,
        *,
        openssl_binary: str = "/usr/bin/openssl",
        runner: ExternalCommandRunner | None = None,
        timeout: float = 30.0,
        require_binary: bool = True,
    ) -> None:
        self.openssl_binary = openssl_binary
        self.runner = runner or ExternalCommandRunner()
        self.timeout = timeout
        if require_binary:
            self._require_executable(openssl_binary, "OpenSSL")

    @staticmethod
    def _require_executable(path: str | os.PathLike[str], label: str) -> None:
        target = Path(path)
        try:
            info = os.lstat(str(target))
        except OSError as exc:
            raise KeyPairingError(f"{label} executable is unavailable: {target}") from exc
        if stat_module.S_ISLNK(info.st_mode) or not stat_module.S_ISREG(info.st_mode):
            raise KeyPairingError(f"{label} must be a regular non-symlink file: {target}")
        if not os.access(str(target), os.X_OK):
            raise KeyPairingError(f"{label} is not executable: {target}")

    @staticmethod
    def _require_source_file(path: str | os.PathLike[str], label: str) -> Path:
        target = Path(path)
        try:
            info = os.lstat(str(target))
        except OSError as exc:
            raise KeyPairingError(f"{label} is unavailable: {target}") from exc
        if stat_module.S_ISLNK(info.st_mode) or not stat_module.S_ISREG(info.st_mode):
            raise KeyPairingError(f"{label} must be a regular non-symlink file: {target}")
        if not os.access(str(target), os.R_OK):
            raise KeyPairingError(f"{label} is not readable: {target}")
        return target

    def _run(self, argv: Sequence[str], *, input_bytes: bytes | None = None) -> CommandOutput:
        try:
            return self.runner.run(argv, input_bytes=input_bytes, timeout=self.timeout)
        except (OSError, subprocess.SubprocessError) as exc:
            raise KeyPairingError(f"external command could not run: {type(exc).__name__}") from exc

    def certificate_fingerprint(
        self,
        certificate: str | os.PathLike[str] | bytes,
        *,
        algorithm: str = "x509_der_sha256",
    ) -> str:
        if algorithm not in {"x509_der_sha256", "x509_der_sha1"}:
            raise ValueError("certificate fingerprint algorithm must be x509_der_sha256 or x509_der_sha1")
        if isinstance(certificate, bytes):
            argv = [self.openssl_binary, "x509", "-inform", "PEM", "-outform", "DER"]
            output = self._run(argv, input_bytes=certificate)
        else:
            cert_path = self._require_source_file(certificate, "public certificate")
            argv = [self.openssl_binary, "x509", "-in", str(cert_path), "-outform", "DER"]
            output = self._run(argv)
        if output.returncode != 0 or not output.stdout:
            raise KeyPairingError(f"OpenSSL certificate parsing failed with return code {output.returncode}")
        digest = hashlib.sha1(output.stdout) if algorithm == "x509_der_sha1" else hashlib.sha256(output.stdout)
        return digest.hexdigest()

    def certificate_spki_sha256(self, certificate: str | os.PathLike[str] | bytes) -> str:
        if isinstance(certificate, bytes):
            public_pem = self._run(
                [self.openssl_binary, "x509", "-inform", "PEM", "-pubkey", "-noout"],
                input_bytes=certificate,
            )
        else:
            cert_path = self._require_source_file(certificate, "public certificate")
            public_pem = self._run(
                [self.openssl_binary, "x509", "-in", str(cert_path), "-pubkey", "-noout"]
            )
        if public_pem.returncode != 0 or not public_pem.stdout:
            raise KeyPairingError(
                f"OpenSSL could not extract certificate public key (rc={public_pem.returncode})"
            )
        public_spki = self._run(
            [self.openssl_binary, "pkey", "-pubin", "-inform", "PEM", "-outform", "DER"],
            input_bytes=public_pem.stdout,
        )
        if public_spki.returncode != 0 or not public_spki.stdout:
            raise KeyPairingError(
                f"OpenSSL could not serialize certificate SPKI (rc={public_spki.returncode})"
            )
        return hashlib.sha256(public_spki.stdout).hexdigest()

    def verify_pair(
        self,
        pk8_path: str | os.PathLike[str],
        certificate_path: str | os.PathLike[str],
        *,
        expected_certificate_fingerprint: str | None = None,
        expected_certificate_fingerprint_algorithm: str | None = None,
        expected_certificate_der_sha1: str | None = None,
        expected_public_key_spki_sha256: str | None = None,
    ) -> PairingResult:
        private_path = self._require_source_file(pk8_path, "PK8 key file")
        cert_path = self._require_source_file(certificate_path, "public certificate")
        private_public_der = self._run([
            self.openssl_binary,
            "pkey",
            "-inform",
            "DER",
            "-in",
            str(private_path),
            "-pubout",
            "-outform",
            "DER",
        ])
        if private_public_der.returncode != 0 or not private_public_der.stdout:
            raise KeyPairingError(
                f"OpenSSL could not derive a public key from PK8 (rc={private_public_der.returncode})"
            )
        certificate_public_pem = self._run([
            self.openssl_binary,
            "x509",
            "-in",
            str(cert_path),
            "-pubkey",
            "-noout",
        ])
        if certificate_public_pem.returncode != 0 or not certificate_public_pem.stdout:
            raise KeyPairingError(
                f"OpenSSL could not extract certificate public key (rc={certificate_public_pem.returncode})"
            )
        certificate_public_der = self._run(
            [self.openssl_binary, "pkey", "-pubin", "-inform", "PEM", "-outform", "DER"],
            input_bytes=certificate_public_pem.stdout,
        )
        if certificate_public_der.returncode != 0 or not certificate_public_der.stdout:
            raise KeyPairingError(
                f"OpenSSL could not normalize certificate public key (rc={certificate_public_der.returncode})"
            )
        certificate_der = self._run([
            self.openssl_binary,
            "x509",
            "-in",
            str(cert_path),
            "-outform",
            "DER",
        ])
        if certificate_der.returncode != 0 or not certificate_der.stdout:
            raise KeyPairingError(
                f"OpenSSL could not serialize certificate (rc={certificate_der.returncode})"
            )
        certificate_sha256 = hashlib.sha256(certificate_der.stdout).hexdigest()
        certificate_sha1 = hashlib.sha1(certificate_der.stdout).hexdigest()
        public_key_spki_sha256 = hashlib.sha256(certificate_public_der.stdout).hexdigest()
        if expected_certificate_fingerprint is not None:
            expected, resolved_algorithm = normalize_profile_certificate_fingerprint(
                expected_certificate_fingerprint,
                expected_certificate_fingerprint_algorithm,
            )
            actual = certificate_sha1 if resolved_algorithm == "x509_der_sha1" else certificate_sha256
            if not hmac.compare_digest(actual, expected):
                raise KeyPairingError("public certificate fingerprint does not match the profile/evidence")
        elif expected_certificate_fingerprint_algorithm is not None:
            if expected_certificate_fingerprint_algorithm not in {"x509_der_sha256", "x509_der_sha1"}:
                raise ValueError("certificate fingerprint algorithm must be x509_der_sha256 or x509_der_sha1")
        if expected_certificate_der_sha1 is not None:
            expected_sha1, _ = normalize_profile_certificate_fingerprint(
                expected_certificate_der_sha1,
                "x509_der_sha1",
            )
            if not hmac.compare_digest(certificate_sha1, expected_sha1):
                raise KeyPairingError("X.509 DER SHA-1 does not match the profile/evidence")
        if expected_public_key_spki_sha256 is not None:
            expected_spki = normalize_certificate_fingerprint(expected_public_key_spki_sha256)
            if not hmac.compare_digest(public_key_spki_sha256, expected_spki):
                raise KeyPairingError("public key SPKI SHA-256 does not match the profile/evidence")
        match = hmac.compare_digest(
            hashlib.sha256(private_public_der.stdout).digest(),
            hashlib.sha256(certificate_public_der.stdout).digest(),
        ) and hmac.compare_digest(private_public_der.stdout, certificate_public_der.stdout)
        return PairingResult(
            match=match,
            certificate_sha256=certificate_sha256,
            certificate_sha1=certificate_sha1,
            public_key_spki_sha256=public_key_spki_sha256,
        )
