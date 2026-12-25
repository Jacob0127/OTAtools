from __future__ import annotations

import hashlib
import json
import os
import stat as stat_module
import tempfile
import unittest
import zipfile
from pathlib import Path

from tests.helpers import ROOT

from otatool.errors import ExternalVerifierUnavailableError
from otatool.external import CommandOutput
from otatool.job_store import force_rmtree
from otatool.real_verifier import (
    ContractSignatureVerifier,
    JobPrivateSignatureVerifierProvisioner,
    SignatureVerifierContract,
)
from otatool.profile import load_profile


def synthetic_elf64_x86_64(payload: bytes = b"SYNTHETIC-ELF-PAYLOAD\n") -> bytes:
    header = bytearray(64)
    header[0:4] = b"\x7fELF"
    header[4] = 2
    header[5] = 1
    header[6] = 1
    header[18:20] = (62).to_bytes(2, "little")
    return bytes(header) + payload


class FakeContractRunner:
    def __init__(self, *, output: bytes | None = None, failure: Exception | None = None) -> None:
        self.output = output or (
            b"Whole package signature VERIFIED\n"
            b"Payload signatures VERIFIED\n"
            + ("Digest: " + ("12" * 32) + "\n").encode("ascii")
        )
        self.failure = failure
        self.calls: list[dict[str, object]] = []

    def run(self, argv, *, input_bytes=None, timeout=None, cwd=None, env=None):
        self.calls.append(
            {
                "argv": tuple(str(item) for item in argv),
                "input_bytes": input_bytes,
                "timeout": timeout,
                "cwd": str(cwd) if cwd is not None else None,
                "env": dict(env) if env is not None else None,
            }
        )
        if self.failure is not None:
            raise self.failure
        return CommandOutput(0, self.output, b"")


class SignatureContractTests(unittest.TestCase):
    def test_committed_m0_contract_and_inventory_are_redacted_and_hash_pinned(self) -> None:
        contract_path = ROOT / "docs" / "profiles" / "a17_ota_signature_verification_contract.json"
        evidence_path = ROOT / "docs" / "evidence" / "2026-12-25-m3-signature-verifier-and-python-inventory.md"
        contract_bytes = contract_path.read_bytes()
        self.assertEqual(
            hashlib.sha256(contract_bytes).hexdigest(),
            "85602af176b0997bd0ab02b090201e1e10489c3142177ca225a9907f6410aa4d",
        )
        self.assertEqual(
            hashlib.sha256(evidence_path.read_bytes()).hexdigest(),
            "8173d70645f971313db76bcfdf9ef251d253c81ec72fa0d3a155a4d030d57be0",
        )
        contract = json.loads(contract_bytes.decode("utf-8"))
        self.assertEqual(contract["schema"], "otatool.ota-signature-verification-contract.v1")
        self.assertEqual(
            contract["fixed_argv"]["template"],
            [
                "{job_root}/verifier/check_ota_package_signature",
                "{public_certificate_path}",
                "{ota_archive_path}",
            ],
        )
        self.assertEqual(contract["verifier"]["sha256"], "91a3b81abfe2702d9a938613d833fdbb7caadcaf4b3b0c039653e1d391b8d893")
        self.assertEqual(contract["verifier"]["size_bytes"], 24_719_502)
        self.assertEqual(
            contract["success_contract"]["required_output_markers"],
            ["^Whole package signature VERIFIED$", "^Payload signatures VERIFIED$"],
        )
        self.assertEqual(contract["success_contract"]["optional_digest_line_regex"], "^Digest: ([0-9a-f]{64})$")
        self.assertEqual(contract["python_inventory"]["found"]["version"], "3.6.9")
        self.assertEqual(contract["python_inventory"]["status"], "No Python 3.11+ found in the targeted candidate set.")
        self.assertEqual(contract["tool_inventory"]["core_otatools"]["delta_generator"]["sha256"], "57795eada654ef666792842b123f4223a5c47a69ca969457ff56542c8df83708")
        text = contract_bytes.decode("utf-8") + evidence_path.read_text(encoding="utf-8")
        self.assertNotIn("BEGIN PRIVATE KEY", text)
        self.assertNotIn("BEGIN CERTIFICATE", text)

    def test_verified_a16_profile_uses_the_shared_contract_without_editing_its_schema(self) -> None:
        profile = load_profile(ROOT / "examples" / "profile.a16-kubi-t817-real.json")
        self.assertIsNone(profile.signature_verifier)
        self.assertTrue(profile.verified)
        contract = SignatureVerifierContract.shared_a16_a17_verified_contract()
        self.assertEqual(contract.contract_sha256, "85602af176b0997bd0ab02b090201e1e10489c3142177ca225a9907f6410aa4d")
        self.assertEqual(contract.binary_sha256, "91a3b81abfe2702d9a938613d833fdbb7caadcaf4b3b0c039653e1d391b8d893")
        verifier = ContractSignatureVerifier.from_profile(profile)
        self.assertEqual(verifier.contract, contract)


class JobPrivateVerifierProvisionerTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="otatool-real-verifier-")
        self.root = Path(temporary.name).resolve()
        self.addCleanup(temporary.cleanup)
        self.addCleanup(lambda: force_rmtree(self.root) if os.path.lexists(str(self.root)) else None)
        self.authorized = self.root / "authorized"
        self.authorized.mkdir()
        self.job_root = self.authorized / "job"
        self.job_root.mkdir(mode=0o700)
        self.binary = synthetic_elf64_x86_64()
        self.binary_sha = hashlib.sha256(self.binary).hexdigest()
        self.archive_path = self.authorized / "split_build_otatools.zip"
        with zipfile.ZipFile(self.archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("bin/check_ota_package_signature", self.binary)
            archive.writestr("bin/other", b"other")
        self.archive_bytes = self.archive_path.read_bytes()
        self.archive_sha = hashlib.sha256(self.archive_bytes).hexdigest()
        self.contract = SignatureVerifierContract(
            contract_document="docs/profiles/a17_ota_signature_verification_contract.json",
            contract_sha256="d" * 64,
            binary_basename="check_ota_package_signature",
            readonly_source_archive=str(self.archive_path),
            source_archive_sha256=self.archive_sha,
            source_archive_size_bytes=len(self.archive_bytes),
            archive_entry="bin/check_ota_package_signature",
            binary_sha256=self.binary_sha,
            binary_size_bytes=len(self.binary),
        )

    def test_extracts_hash_pinned_elf64_mode0700_and_cleans(self) -> None:
        provisioner = JobPrivateSignatureVerifierProvisioner(
            self.contract,
            authorized_root=self.authorized,
        )
        provisioned = provisioner.provision(self.job_root)
        extracted = self.job_root / "verifier" / "check_ota_package_signature"
        self.assertEqual(Path(provisioned.binary_path), extracted)
        self.assertEqual(extracted.read_bytes(), self.binary)
        self.assertEqual(provisioned.binary_sha256, self.binary_sha)
        self.assertEqual(provisioned.binary_size_bytes, len(self.binary))
        self.assertEqual(provisioned.source_kind, "readonly_archive_member")
        self.assertEqual(provisioned.source_sha256, self.archive_sha)
        if os.name == "posix":
            self.assertEqual(stat_module.S_IMODE((self.job_root / "verifier").stat().st_mode), 0o700)
            self.assertEqual(stat_module.S_IMODE(extracted.stat().st_mode), 0o700)
        self.assertEqual(self.archive_path.read_bytes(), self.archive_bytes)
        provisioner.cleanup(self.job_root)
        self.assertFalse((self.job_root / "verifier").exists())

    def test_explicit_readonly_binary_copy_is_supported(self) -> None:
        source = self.authorized / "explicit_verifier"
        source.write_bytes(self.binary)
        provisioner = JobPrivateSignatureVerifierProvisioner(
            self.contract,
            readonly_binary_path=source,
            authorized_root=self.authorized,
        )
        provisioned = provisioner.provision(self.job_root)
        self.assertEqual(provisioned.source_kind, "explicit_readonly_binary")
        self.assertEqual(Path(provisioned.binary_path).read_bytes(), self.binary)
        provisioner.cleanup(self.job_root)

    def test_missing_bad_entry_hash_size_elf_and_nonfresh_destination_fail_closed(self) -> None:
        missing = SignatureVerifierContract(
            **{
                **self.contract.__dict__,
                "readonly_source_archive": str(self.authorized / "missing.zip"),
            }
        )
        cases: list[tuple[str, SignatureVerifierContract, str]] = [
            ("missing-source", missing, "VERIFIER_SOURCE_UNAVAILABLE"),
            (
                "wrong-source-hash",
                SignatureVerifierContract(**{**self.contract.__dict__, "source_archive_sha256": "0" * 64}),
                "VERIFIER_SOURCE_HASH_MISMATCH",
            ),
            (
                "wrong-source-size",
                SignatureVerifierContract(**{**self.contract.__dict__, "source_archive_size_bytes": len(self.archive_bytes) + 1}),
                "VERIFIER_SOURCE_SIZE_MISMATCH",
            ),
            (
                "wrong-entry",
                SignatureVerifierContract(**{**self.contract.__dict__, "archive_entry": "bin/missing"}),
                "VERIFIER_ARCHIVE_ENTRY_MISSING",
            ),
            (
                "wrong-binary-hash",
                SignatureVerifierContract(**{**self.contract.__dict__, "binary_sha256": "0" * 64}),
                "VERIFIER_BINARY_HASH_MISMATCH",
            ),
            (
                "wrong-binary-size",
                SignatureVerifierContract(**{**self.contract.__dict__, "binary_size_bytes": len(self.binary) - 1}),
                "VERIFIER_BINARY_SIZE_MISMATCH",
            ),
        ]
        for name, contract, expected_reason in cases:
            with self.subTest(name=name):
                provisioner = JobPrivateSignatureVerifierProvisioner(contract, authorized_root=self.authorized)
                with self.assertRaises(ExternalVerifierUnavailableError) as context:
                    provisioner.provision(self.job_root)
                self.assertEqual(context.exception.details["reason"], expected_reason)
                self.assertFalse((self.job_root / "verifier").exists())

        non_elf = b"NOT-AN-ELF-BINARY\n"
        non_elf_path = self.authorized / "not_elf.zip"
        with zipfile.ZipFile(non_elf_path, "w") as archive:
            archive.writestr("bin/check_ota_package_signature", non_elf)
        non_elf_bytes = non_elf_path.read_bytes()
        contract = SignatureVerifierContract(
            **{
                **self.contract.__dict__,
                "readonly_source_archive": str(non_elf_path),
                "source_archive_sha256": hashlib.sha256(non_elf_bytes).hexdigest(),
                "source_archive_size_bytes": len(non_elf_bytes),
                "binary_sha256": hashlib.sha256(non_elf).hexdigest(),
                "binary_size_bytes": len(non_elf),
            }
        )
        with self.assertRaises(ExternalVerifierUnavailableError) as context:
            JobPrivateSignatureVerifierProvisioner(contract).provision(self.job_root)
        self.assertEqual(context.exception.details["reason"], "VERIFIER_NOT_ELF64_X86_64")
        self.assertFalse((self.job_root / "verifier").exists())

        existing = self.job_root / "verifier"
        existing.mkdir()
        sentinel = existing / "sentinel"
        sentinel.write_text("keep", encoding="utf-8")
        provisioner = JobPrivateSignatureVerifierProvisioner(self.contract)
        with self.assertRaises(ExternalVerifierUnavailableError) as context:
            provisioner.provision(self.job_root)
        self.assertEqual(context.exception.details["reason"], "VERIFIER_DIRECTORY_NOT_FRESH")
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep")


class ContractSignatureVerifierTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="otatool-contract-verifier-")
        self.root = Path(temporary.name).resolve()
        self.addCleanup(temporary.cleanup)
        self.addCleanup(lambda: force_rmtree(self.root) if os.path.lexists(str(self.root)) else None)
        self.authorized = self.root / "authorized"
        self.authorized.mkdir()
        self.job_root = self.authorized / "job"
        for name in ("staging", "private/overlay", "toolchain/out/host/linux-x86/bin"):
            (self.job_root / name).mkdir(parents=True)
        self.archive = self.job_root / "staging" / "full.zip"
        self.certificate = self.job_root / "private" / "overlay" / "releasekey.x509.pem"
        self.archive.write_bytes(b"SYNTHETIC-OTA-ARCHIVE\n")
        self.certificate.write_bytes(b"SYNTHETIC-PUBLIC-CERTIFICATE\n")
        self.binary = synthetic_elf64_x86_64()
        self.binary_sha = hashlib.sha256(self.binary).hexdigest()
        self.source_archive = self.authorized / "source.zip"
        with zipfile.ZipFile(self.source_archive, "w") as archive:
            archive.writestr("bin/check_ota_package_signature", self.binary)
        source_bytes = self.source_archive.read_bytes()
        self.contract = SignatureVerifierContract(
            contract_document="docs/profiles/a17_ota_signature_verification_contract.json",
            contract_sha256="e" * 64,
            binary_basename="check_ota_package_signature",
            readonly_source_archive=str(self.source_archive),
            source_archive_sha256=hashlib.sha256(source_bytes).hexdigest(),
            source_archive_size_bytes=len(source_bytes),
            archive_entry="bin/check_ota_package_signature",
            binary_sha256=self.binary_sha,
            binary_size_bytes=len(self.binary),
        )
        self.runner = FakeContractRunner()
        self.provisioner = JobPrivateSignatureVerifierProvisioner(
            self.contract,
            authorized_root=self.authorized,
        )
        self.verifier = ContractSignatureVerifier(
            self.contract,
            provisioner=self.provisioner,
            runner=self.runner,
        )

    def test_fixed_argv_environment_hashes_digest_and_cleanup(self) -> None:
        result = self.verifier.verify(self.archive, self.certificate)
        self.assertTrue(result.verified)
        self.assertEqual(result.markers, ("Whole package signature VERIFIED", "Payload signatures VERIFIED"))
        self.assertEqual(result.evidence["signed_data_sha256_digest"], "12" * 32)
        self.assertEqual(result.evidence["signature_contract_sha256"], "e" * 64)
        self.assertEqual(result.evidence["fixed_argv_order"], ["verifier_executable", "public_certificate", "ota_package"])
        self.assertEqual(result.evidence["provisioning"]["binary_sha256"], self.binary_sha)
        self.assertEqual(result.evidence["provisioning"]["source_kind"], "readonly_archive_member")
        self.assertNotIn("stdout", result.evidence)
        self.assertNotIn("stderr", result.evidence)
        call = self.runner.calls[0]
        self.assertEqual(
            call["argv"],
            (
                str(self.job_root / "verifier" / "check_ota_package_signature"),
                str(self.certificate),
                str(self.archive),
            ),
        )
        self.assertEqual(call["cwd"], str(self.job_root))
        environment = call["env"]
        self.assertEqual(environment["HOME"], str(self.job_root / "home"))
        self.assertEqual(environment["TMPDIR"], str(self.job_root / "tmp"))
        self.assertEqual(environment["XDG_CACHE_HOME"], str(self.job_root / "cache"))
        self.assertEqual(environment["PYTHONDONTWRITEBYTECODE"], "1")
        self.assertTrue(
            environment["PATH"].startswith(str(self.job_root / "toolchain" / "out" / "host" / "linux-x86" / "bin") + os.pathsep)
        )
        for name in ("verifier", "home", "tmp", "cache"):
            self.assertFalse((self.job_root / name).exists(), name)
        self.assertTrue(self.archive.is_file())
        self.assertTrue(self.certificate.is_file())
        self.assertTrue((self.job_root / "toolchain").is_dir())

    def test_substring_output_fails_and_cleanup_still_happens(self) -> None:
        self.runner.output = (
            b"prefix Whole package signature VERIFIED\n"
            b"Whole package signature VERIFIED suffix\n"
            b"Payload signatures VERIFIED\n"
        )
        result = self.verifier.verify(self.archive, self.certificate)
        self.assertFalse(result.verified)
        self.assertEqual(result.status, "failed")
        self.assertFalse((self.job_root / "verifier").exists())
        self.assertFalse((self.job_root / "home").exists())

    def test_runner_failure_is_blocked_and_cleanup_still_happens(self) -> None:
        self.runner.failure = RuntimeError("synthetic runner failure")
        result = self.verifier.verify(self.archive, self.certificate)
        self.assertFalse(result.verified)
        self.assertEqual(result.status, "blocked")
        self.assertEqual(result.evidence["reason"], "VERIFIER_EXECUTION_UNAVAILABLE")
        self.assertFalse((self.job_root / "verifier").exists())
        self.assertFalse((self.job_root / "home").exists())

    def test_missing_toolchain_path_or_unexpected_archive_location_fails_closed(self) -> None:
        force_rmtree(self.job_root / "toolchain" / "out" / "host" / "linux-x86" / "bin")
        with self.assertRaises(ExternalVerifierUnavailableError) as context:
            self.verifier.verify(self.archive, self.certificate)
        self.assertEqual(context.exception.details["reason"], "VERIFIER_TOOLCHAIN_PATH_MISSING")
        self.assertFalse((self.job_root / "verifier").exists())
        self.assertFalse((self.job_root / "home").exists())

        outside = self.authorized / "outside.zip"
        outside.write_bytes(self.archive.read_bytes())
        with self.assertRaises(ExternalVerifierUnavailableError) as context:
            self.verifier.verify(outside, self.certificate)
        self.assertEqual(context.exception.details["reason"], "VERIFIER_ARCHIVE_NOT_JOB_STAGED")


if __name__ == "__main__":
    unittest.main()
