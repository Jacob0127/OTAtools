from __future__ import annotations

import contextlib
import hashlib
import io
import os
import stat as stat_module
import tempfile
import unittest
from pathlib import Path

from tests.helpers import ROOT  # noqa: F401 - ensures src is on sys.path

from otatool.errors import KeyPairingError, RuntimeAdapterError
from otatool.external import CommandOutput, OpenSSLCertificateService
from otatool.real_keys import RealKeyInjector


class FakeOpenSSLRunner:
    def __init__(
        self,
        *,
        private_public_der: bytes = b"PUBLIC-SPI-DER",
        certificate_public_der: bytes = b"PUBLIC-SPI-DER",
        certificate_der: bytes = b"CERTIFICATE-DER",
    ) -> None:
        self.private_public_der = private_public_der
        self.certificate_public_der = certificate_public_der
        self.certificate_der = certificate_der
        self.calls: list[tuple[list[str], bytes | None]] = []

    def run(self, argv, *, input_bytes=None, timeout=None):
        arguments = list(argv)
        self.calls.append((arguments, input_bytes))
        if arguments[1] == "pkey" and "-pubin" not in arguments:
            return CommandOutput(0, self.private_public_der)
        if arguments[1] == "x509" and "-pubkey" in arguments:
            return CommandOutput(0, b"PUBLIC-PEM")
        if arguments[1] == "pkey" and "-pubin" in arguments:
            if input_bytes != b"PUBLIC-PEM":
                return CommandOutput(1, b"", b"bad input")
            return CommandOutput(0, self.certificate_public_der)
        if arguments[1] == "x509" and "-outform" in arguments:
            return CommandOutput(0, self.certificate_der)
        return CommandOutput(2, b"", b"unexpected command")


class RealKeyAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="otatool-m3-keys-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.key_dir = self.root / "project-keys"
        self.key_dir.mkdir()
        self.private_bytes = b"FAKE-PRIVATE-KEY-MATERIAL-NEVER-LOG\n"
        self.cert_bytes = b"FAKE-PUBLIC-CERTIFICATE-MATERIAL\n"
        self.private_path = self.key_dir / "releasekey.pk8"
        self.cert_path = self.key_dir / "releasekey.x509.pem"
        self.private_path.write_bytes(self.private_bytes)
        self.cert_path.write_bytes(self.cert_bytes)
        self.runner = FakeOpenSSLRunner()
        self.service = OpenSSLCertificateService(runner=self.runner, require_binary=False)
        self.expected_fp = hashlib.sha256(b"CERTIFICATE-DER").hexdigest()

    def test_openssl_service_uses_fixed_public_only_commands_and_sanitized_result(self) -> None:
        result = self.service.verify_pair(
            self.private_path,
            self.cert_path,
            expected_certificate_fingerprint=self.expected_fp,
        )
        self.assertTrue(result.match)
        self.assertEqual(result.certificate_sha256, self.expected_fp)
        self.assertEqual(
            result.to_manifest_record(),
            {"match": True, "certificate_sha256": self.expected_fp},
        )
        self.assertNotIn("FAKE-PRIVATE", str(result))
        calls = self.runner.calls
        self.assertEqual(len(calls), 4)
        self.assertEqual(
            calls[0][0],
            [self.service.openssl_binary, "pkey", "-inform", "DER", "-in", str(self.private_path), "-pubout", "-outform", "DER"],
        )
        self.assertEqual(calls[0][1], None)
        self.assertEqual(
            calls[1][0],
            [self.service.openssl_binary, "x509", "-in", str(self.cert_path), "-pubkey", "-noout"],
        )
        self.assertEqual(calls[2][1], b"PUBLIC-PEM")
        self.assertEqual(calls[2][0][1:], ["pkey", "-pubin", "-inform", "PEM", "-outform", "DER"])
        self.assertEqual(calls[3][0][1:], ["x509", "-in", str(self.cert_path), "-outform", "DER"])
        self.assertEqual(self.service.certificate_fingerprint(self.cert_bytes), self.expected_fp)

    def test_pair_mismatch_and_expected_fingerprint_mismatch_fail_closed(self) -> None:
        mismatch_service = OpenSSLCertificateService(
            runner=FakeOpenSSLRunner(
                private_public_der=b"PRIVATE-PUBLIC-DER",
                certificate_public_der=b"DIFFERENT-CERT-PUBLIC-DER",
            ),
            require_binary=False,
        )
        result = mismatch_service.verify_pair(self.private_path, self.cert_path)
        self.assertFalse(result.match)
        with self.assertRaises(KeyPairingError) as context:
            self.service.verify_pair(
                self.private_path,
                self.cert_path,
                expected_certificate_fingerprint="0" * 64,
            )
        self.assertEqual(context.exception.code, "KEY_PAIRING_FAILED")

    def test_a16_a17_sha256_der_sha1_and_spki_pairing_are_recorded_without_private_material(self) -> None:
        spki_der = b"SYNTHETIC-SPKI-DER"
        certificate_der = b"SYNTHETIC-X509-DER"
        runner = FakeOpenSSLRunner(
            private_public_der=spki_der,
            certificate_public_der=spki_der,
            certificate_der=certificate_der,
        )
        service = OpenSSLCertificateService(runner=runner, require_binary=False)
        expected_sha256 = hashlib.sha256(certificate_der).hexdigest()
        expected_sha1 = hashlib.sha1(certificate_der).hexdigest()
        expected_spki = hashlib.sha256(spki_der).hexdigest()
        pairing = service.verify_pair(
            self.private_path,
            self.cert_path,
            expected_certificate_fingerprint=expected_sha256,
            expected_certificate_fingerprint_algorithm="x509_der_sha256",
            expected_certificate_der_sha1=expected_sha1,
            expected_public_key_spki_sha256=expected_spki,
        )
        self.assertTrue(pairing.match)
        self.assertEqual(pairing.certificate_sha256, expected_sha256)
        self.assertEqual(pairing.certificate_sha1, expected_sha1)
        self.assertEqual(pairing.public_key_spki_sha256, expected_spki)
        self.assertEqual(
            service.certificate_fingerprint(self.cert_bytes, algorithm="x509_der_sha1"),
            expected_sha1,
        )
        self.assertEqual(service.certificate_spki_sha256(self.cert_bytes), expected_spki)

        private_parent = self.root / "job-a17" / "private"
        private_parent.mkdir(parents=True)
        overlay = private_parent / "overlay"
        injector = RealKeyInjector(
            key_dir=self.key_dir,
            key_prefix="releasekey",
            expected_certificate_fingerprint=expected_sha256,
            expected_certificate_fingerprint_algorithm="x509_der_sha256",
            expected_certificate_der_sha1=expected_sha1,
            expected_public_key_spki_sha256=expected_spki,
            certificate_service=service,
        )
        result = injector.inject(None, overlay)
        self.assertEqual(result.certificate_fingerprint, expected_sha256)
        self.assertEqual(result.certificate_fingerprint_algorithm, "x509_der_sha256")
        self.assertEqual(result.certificate_der_sha1, expected_sha1)
        self.assertEqual(result.public_key_spki_sha256, expected_spki)
        self.assertEqual(
            result.to_manifest_dict(),
            {
                "certificate_fingerprint": expected_sha256,
                "certificate_fingerprint_algorithm": "x509_der_sha256",
                "certificate_der_sha1": expected_sha1,
                "public_key_spki_sha256": expected_spki,
            },
        )
        self.assertNotIn("FAKE-PRIVATE", repr(result))
        injector.cleanup(overlay)
        self.assertFalse(overlay.exists())

        with self.assertRaises(KeyPairingError):
            service.verify_pair(
                self.private_path,
                self.cert_path,
                expected_certificate_fingerprint=expected_sha256,
                expected_certificate_fingerprint_algorithm="x509_der_sha256",
                expected_certificate_der_sha1=expected_sha1,
                expected_public_key_spki_sha256="0" * 64,
            )
        with self.assertRaises(KeyPairingError):
            service.verify_pair(
                self.private_path,
                self.cert_path,
                expected_certificate_fingerprint=expected_sha256,
                expected_certificate_fingerprint_algorithm="x509_der_sha256",
                expected_certificate_der_sha1="0" * 40,
            )
        with self.assertRaises(ValueError):
            RealKeyInjector(
                key_dir=self.key_dir,
                key_prefix="releasekey",
                expected_certificate_fingerprint=expected_sha1,
                certificate_service=service,
            )

    def test_real_key_injector_copies_minimal_private_overlay_and_cleans(self) -> None:
        private_parent = self.root / "job" / "private"
        private_parent.mkdir(parents=True)
        overlay = private_parent / "overlay"
        injector = RealKeyInjector(
            key_dir=self.key_dir,
            key_prefix="releasekey",
            expected_certificate_fingerprint=self.expected_fp,
            certificate_service=self.service,
        )
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            result = injector.inject(None, overlay)  # plan metadata is not consumed by this adapter
        self.assertEqual(stdout.getvalue(), "")
        self.assertEqual(stderr.getvalue(), "")
        self.assertEqual(result.key_prefix_path, str(overlay / "releasekey"))
        self.assertEqual((overlay / "releasekey.pk8").read_bytes(), self.private_bytes)
        self.assertEqual((overlay / "releasekey.x509.pem").read_bytes(), self.cert_bytes)
        self.assertEqual(result.certificate_fingerprint, self.expected_fp)
        self.assertEqual(result.injected_names, ("releasekey.pk8", "releasekey.x509.pem"))
        self.assertEqual(result.to_manifest_dict(), {"certificate_fingerprint": self.expected_fp})
        self.assertEqual(sorted(path.name for path in overlay.iterdir()), ["releasekey.pk8", "releasekey.x509.pem"])
        self.assertNotIn("FAKE-PRIVATE", repr(injector))
        self.assertNotIn("FAKE-PRIVATE", str(result))
        if os.name == "posix":
            self.assertEqual(stat_module.S_IMODE(overlay.stat().st_mode), 0o700)
            for path in overlay.iterdir():
                self.assertEqual(stat_module.S_IMODE(path.stat().st_mode), 0o600)
        injector.cleanup(overlay)
        self.assertFalse(overlay.exists())
        self.assertTrue(self.private_path.exists())

    def test_injection_failures_remove_partial_overlay_and_never_touch_source(self) -> None:
        private_parent = self.root / "job-mismatch" / "private"
        private_parent.mkdir(parents=True)
        overlay = private_parent / "overlay"
        mismatch_service = OpenSSLCertificateService(
            runner=FakeOpenSSLRunner(
                private_public_der=b"PRIVATE-PUBLIC-DER",
                certificate_public_der=b"CERT-PUBLIC-DER",
            ),
            require_binary=False,
        )
        injector = RealKeyInjector(
            key_dir=self.key_dir,
            key_prefix="releasekey",
            expected_certificate_fingerprint=self.expected_fp,
            certificate_service=mismatch_service,
        )
        with self.assertRaises(KeyPairingError):
            injector.inject(None, overlay)
        self.assertFalse(overlay.exists())
        self.assertTrue(self.private_path.exists())

        missing_dir = self.root / "missing-keys"
        missing_dir.mkdir()
        missing_injector = RealKeyInjector(
            key_dir=missing_dir,
            key_prefix="releasekey",
            expected_certificate_fingerprint=self.expected_fp,
            certificate_service=self.service,
        )
        other_overlay = self.root / "job-missing" / "private" / "overlay"
        other_overlay.parent.mkdir(parents=True)
        with self.assertRaises(RuntimeAdapterError):
            missing_injector.inject(None, other_overlay)
        self.assertFalse(other_overlay.exists())

        overlap = self.key_dir / "nested-overlay"
        with self.assertRaises(RuntimeAdapterError):
            injector.inject(None, overlap)
        self.assertFalse(overlap.exists())


if __name__ == "__main__":
    unittest.main()
