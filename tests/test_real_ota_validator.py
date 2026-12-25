from __future__ import annotations

import hashlib
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path

from tests.m3_helpers import create_synthetic_ab_ota_zip

from otatool.errors import (
    ArtifactValidationError,
    ExternalVerifierUnavailableError,
    SignatureVerificationError,
)
from otatool.external import CommandOutput
from otatool.models import Operation
from otatool.real_ota import (
    AB_CARE_MAP_MEMBER,
    AB_METADATA_MEMBER,
    AB_METADATA_PB_MEMBER,
    AB_OTACERT_MEMBER,
    AB_PAYLOAD_MEMBER,
    AB_PAYLOAD_PROPERTIES_MEMBER,
    DEFAULT_REQUIRED_AB_MEMBERS,
    ConfiguredExternalSignatureVerifier,
    RealOtaValidator,
    SignatureVerificationResult,
)


class FakeCertificateService:
    SPKI_DER = b"SYNTHETIC-SPKI-DER"

    def certificate_fingerprint(self, certificate, *, algorithm="x509_der_sha256"):
        if algorithm == "x509_der_sha1":
            return hashlib.sha1(certificate).hexdigest()
        if algorithm != "x509_der_sha256":
            raise ValueError("unsupported certificate fingerprint algorithm")
        return hashlib.sha256(certificate).hexdigest()

    def certificate_spki_sha256(self, certificate):
        return hashlib.sha256(self.SPKI_DER).hexdigest()


class FakeSignatureVerifier:
    def __init__(self, *, verified: bool, status: str | None = None):
        self.verified = verified
        self.status = status or ("verified" if verified else "failed")
        self.calls: list[tuple[Path, Path]] = []

    def verify(self, archive_path, public_certificate_path):
        self.calls.append((Path(archive_path), Path(public_certificate_path)))
        return SignatureVerificationResult(
            verified=self.verified,
            status=self.status,
            markers=("Whole package signature VERIFIED", "Payload signatures VERIFIED") if self.verified else (),
            evidence={
                "returncode": 0 if self.verified else 1,
                "stdout_sha256": hashlib.sha256(b"synthetic verifier output").hexdigest(),
                "matched_markers": (
                    ["Whole package signature VERIFIED", "Payload signatures VERIFIED"]
                    if self.verified
                    else []
                ),
            },
        )


class FakeCommandRunner:
    def __init__(self, *, returncode: int, stdout: bytes, stderr: bytes = b""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        self.calls: list[tuple[list[str], bytes | None, float | None]] = []

    def run(self, argv, *, input_bytes=None, timeout=None):
        self.calls.append((list(argv), input_bytes, timeout))
        return CommandOutput(self.returncode, self.stdout, self.stderr)


class RealOtaValidatorTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="otatool-m3-ota-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.job_root = self.root / "job"
        self.staging = self.job_root / "staging"
        self.overlay = self.job_root / "private" / "overlay"
        self.staging.mkdir(parents=True)
        self.overlay.mkdir(parents=True)
        self.cert_bytes = b"SYNTHETIC-PUBLIC-CERTIFICATE\n"
        self.certificate_path = self.overlay / "releasekey.x509.pem"
        self.certificate_path.write_bytes(self.cert_bytes)
        self.expected_fp = hashlib.sha256(self.cert_bytes).hexdigest()

    def validator(self, *, signature_verifier=None, expected_fp=None):
        return RealOtaValidator(
            expected_otacert_fingerprint=expected_fp or self.expected_fp,
            certificate_service=FakeCertificateService(),
            signature_verifier=signature_verifier,
        )

    def test_valid_full_and_upgrade_are_validated_with_separate_structure_and_signature(self) -> None:
        for operation in (Operation.FULL, Operation.UPGRADE_DELTA):
            with self.subTest(operation=operation.value):
                staged = self.staging / (operation.value + ".zip")
                create_synthetic_ab_ota_zip(staged, operation.value, certificate_bytes=self.cert_bytes)
                verifier = FakeSignatureVerifier(verified=True)
                report = self.validator(signature_verifier=verifier).validate(staged, operation)
                self.assertTrue(report.valid)
                self.assertTrue(report.structure_valid)
                self.assertTrue(report.signature_verified)
                self.assertTrue(report.real_ota_validated)
                self.assertEqual(report.signature_verification_status, "verified")
                codes = {check.check_id: check.code for check in report.checks}
                self.assertEqual(codes["archive.crc"], "OTA_CRC_OK")
                self.assertEqual(codes["otacert.fingerprint"], "OTA_OTACERT_FINGERPRINT_OK")
                self.assertEqual(codes["signature.verification"], "OTA_SIGNATURE_VERIFIED")
                self.assertEqual(report.evidence["archive_sha256"], hashlib.sha256(staged.read_bytes()).hexdigest())
                self.assertEqual(report.evidence["embedded_otacert_sha256"], self.expected_fp)
                self.assertEqual(verifier.calls[-1][1], self.certificate_path)
                self.assertEqual(report.evidence["metadata"]["pre-device"], "T817")
                if operation is Operation.UPGRADE_DELTA:
                    self.assertIn("pre-build", report.evidence["metadata"])

    def test_real_a17_exact_six_member_ab_layout_is_accepted_and_evidence_uses_real_paths(self) -> None:
        expected_members = {
            "META-INF/com/android/metadata",
            "META-INF/com/android/metadata.pb",
            "META-INF/com/android/otacert",
            "care_map.pb",
            "payload.bin",
            "payload_properties.txt",
        }
        self.assertEqual(set(DEFAULT_REQUIRED_AB_MEMBERS), expected_members)
        self.assertEqual(AB_OTACERT_MEMBER, "META-INF/com/android/otacert")
        self.assertEqual(AB_PAYLOAD_PROPERTIES_MEMBER, "payload_properties.txt")
        staged = self.staging / "a17-real-layout-full.zip"
        create_synthetic_ab_ota_zip(
            staged,
            "full",
            certificate_bytes=self.cert_bytes,
            metadata_overrides={
                "pre-device": "T1057",
                "post-sdk-level": "37",
                "post-build": "ALLDOCUBE/iPlay80/T1057:17/CP2A.260605.016/20261205:user/release-keys",
                "post-build-incremental": "20261205",
            },
        )
        validator = RealOtaValidator(
            expected_otacert_fingerprint=self.expected_fp,
            expected_device="T1057",
            expected_sdk_level=37,
            expected_android_release=17,
            expected_build_type="user",
            certificate_service=FakeCertificateService(),
            signature_verifier=FakeSignatureVerifier(verified=True),
        )
        report = validator.validate(staged, Operation.FULL)
        self.assertTrue(report.structure_valid)
        self.assertTrue(report.real_ota_validated)
        with zipfile.ZipFile(staged, "r") as archive:
            names = archive.namelist()
            self.assertEqual(len(names), 6)
            self.assertEqual(set(names), expected_members)
            self.assertNotIn("metadata.pb", names)
            metadata_bytes = archive.read(AB_METADATA_MEMBER)
            metadata_pb_bytes = archive.read(AB_METADATA_PB_MEMBER)
            care_map_bytes = archive.read(AB_CARE_MAP_MEMBER)
            payload_bytes = archive.read(AB_PAYLOAD_MEMBER)
        self.assertEqual(report.evidence["member_names"], names)
        self.assertEqual(
            report.evidence["metadata_sha256"],
            hashlib.sha256(metadata_bytes).hexdigest(),
        )
        self.assertEqual(report.evidence["metadata_pb_size_bytes"], len(metadata_pb_bytes))
        self.assertEqual(report.evidence["care_map_pb_size_bytes"], len(care_map_bytes))
        self.assertEqual(report.evidence["payload_bin_size_bytes"], len(payload_bytes))
        self.assertEqual(report.evidence["metadata"]["pre-device"], "T1057")
        self.assertEqual(report.evidence["metadata"]["post-sdk-level"], "37")
        self.assertEqual(report.evidence["metadata"]["post-build-incremental"], "20261205")

    def test_each_real_ab_member_is_required_and_top_level_metadata_pb_cannot_substitute(self) -> None:
        for missing_member in DEFAULT_REQUIRED_AB_MEMBERS:
            with self.subTest(missing_member=missing_member):
                staged = self.staging / ("missing-" + missing_member.replace("/", "_") + ".zip")
                create_synthetic_ab_ota_zip(
                    staged,
                    "full",
                    certificate_bytes=self.cert_bytes,
                    omit_members={missing_member},
                )
                verifier = FakeSignatureVerifier(verified=True)
                report = self.validator(signature_verifier=verifier).validate(
                    staged,
                    Operation.FULL,
                    raise_on_invalid=False,
                )
                self.assertFalse(report.valid)
                self.assertFalse(report.structure_valid)
                self.assertEqual(report.signature_verification_status, "skipped_structure_invalid")
                self.assertFalse(report.signature_verified)
                self.assertEqual(verifier.calls, [])
                member_check = next(check for check in report.checks if check.check_id == "archive.ab_members")
                self.assertEqual(member_check.code, "OTA_REQUIRED_MEMBER_MISSING")
                self.assertIn(missing_member, member_check.message)

        legacy = self.staging / "legacy-top-level-metadata-pb.zip"
        create_synthetic_ab_ota_zip(
            legacy,
            "full",
            certificate_bytes=self.cert_bytes,
            omit_members={AB_METADATA_PB_MEMBER},
            extra_members={"metadata.pb": b"LEGACY-TOP-LEVEL-METADATA-PB"},
        )
        verifier = FakeSignatureVerifier(verified=True)
        report = self.validator(signature_verifier=verifier).validate(
            legacy,
            Operation.FULL,
            raise_on_invalid=False,
        )
        self.assertFalse(report.structure_valid)
        self.assertFalse(report.signature_verified)
        self.assertEqual(report.signature_verification_status, "skipped_structure_invalid")
        self.assertEqual(verifier.calls, [])
        with zipfile.ZipFile(legacy, "r") as archive:
            legacy_names = archive.namelist()
        self.assertIn("metadata.pb", legacy_names)
        self.assertNotIn(AB_METADATA_PB_MEMBER, legacy_names)
        member_check = next(check for check in report.checks if check.check_id == "archive.ab_members")
        self.assertEqual(member_check.code, "OTA_REQUIRED_MEMBER_MISSING")
        self.assertIn(AB_METADATA_PB_MEMBER, member_check.message)

    def test_real_ab_member_path_size_crc_and_duplicate_gates_remain_fail_closed(self) -> None:
        verifier = FakeSignatureVerifier(verified=True)

        unsafe = self.staging / "unsafe-member.zip"
        create_synthetic_ab_ota_zip(unsafe, "full", certificate_bytes=self.cert_bytes)
        with zipfile.ZipFile(unsafe, "a") as archive:
            archive.writestr("../escape.bin", b"unsafe")
        report = self.validator(signature_verifier=verifier).validate(
            unsafe,
            Operation.FULL,
            raise_on_invalid=False,
        )
        self.assertFalse(report.structure_valid)
        self.assertEqual(
            next(check for check in report.checks if check.check_id == "archive.members").code,
            "OTA_UNSAFE_MEMBER",
        )

        duplicate = self.staging / "duplicate-member.zip"
        create_synthetic_ab_ota_zip(duplicate, "full", certificate_bytes=self.cert_bytes)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            with zipfile.ZipFile(duplicate, "a") as archive:
                archive.writestr(AB_PAYLOAD_MEMBER, b"duplicate payload")
        report = self.validator(signature_verifier=verifier).validate(
            duplicate,
            Operation.FULL,
            raise_on_invalid=False,
        )
        self.assertFalse(report.structure_valid)
        self.assertEqual(
            next(check for check in report.checks if check.check_id == "archive.members").code,
            "OTA_DUPLICATE_MEMBER",
        )

        oversized = self.staging / "oversized-member.zip"
        create_synthetic_ab_ota_zip(oversized, "full", certificate_bytes=self.cert_bytes)
        tight_validator = RealOtaValidator(
            expected_otacert_fingerprint=self.expected_fp,
            certificate_service=FakeCertificateService(),
            signature_verifier=verifier,
            max_uncompressed_bytes=32,
        )
        report = tight_validator.validate(oversized, Operation.FULL, raise_on_invalid=False)
        self.assertFalse(report.structure_valid)
        self.assertEqual(
            next(check for check in report.checks if check.check_id == "archive.members").code,
            "OTA_TOO_LARGE",
        )

        corrupted = self.staging / "bad-crc.zip"
        create_synthetic_ab_ota_zip(
            corrupted,
            "full",
            certificate_bytes=self.cert_bytes,
            compression=zipfile.ZIP_STORED,
        )
        raw = bytearray(corrupted.read_bytes())
        marker = b"SYNTHETIC AB payload\n"
        offset = raw.find(marker)
        self.assertGreaterEqual(offset, 0)
        raw[offset] = ord("X")
        corrupted.write_bytes(bytes(raw))
        report = self.validator(signature_verifier=verifier).validate(
            corrupted,
            Operation.FULL,
            raise_on_invalid=False,
        )
        self.assertFalse(report.structure_valid)
        self.assertEqual(
            next(check for check in report.checks if check.check_id == "archive.crc").code,
            "OTA_CRC_FAILED",
        )
        self.assertEqual(verifier.calls, [])

    def test_signature_verifier_not_configured_is_blocked_while_structure_is_independently_valid(self) -> None:
        staged = self.staging / "full.zip"
        create_synthetic_ab_ota_zip(staged, "full", certificate_bytes=self.cert_bytes)
        validator = self.validator(signature_verifier=None)
        report = validator.validate(staged, Operation.FULL, raise_on_invalid=False)
        self.assertFalse(report.valid)
        self.assertTrue(report.structure_valid)
        self.assertFalse(report.signature_verified)
        self.assertFalse(report.real_ota_validated)
        self.assertEqual(report.signature_verification_status, "blocked")
        self.assertEqual(report.evidence["signature"]["reason"], "SIGNATURE_VERIFIER_COMMAND_UNVERIFIED")
        signature_check = next(check for check in report.checks if check.check_id == "signature.verification")
        self.assertEqual(signature_check.code, "SIGNATURE_VERIFICATION_BLOCKED")
        with self.assertRaises(ExternalVerifierUnavailableError) as context:
            validator.validate(staged, Operation.FULL)
        self.assertEqual(context.exception.code, "EXTERNAL_VERIFIER_UNAVAILABLE")
        self.assertTrue(context.exception.details["evidence"]["structure_valid"])

    def test_a17_sha256_der_sha1_spki_and_metadata_are_checked_without_claiming_signature(self) -> None:
        expected_sha256 = hashlib.sha256(self.cert_bytes).hexdigest()
        expected_sha1 = hashlib.sha1(self.cert_bytes).hexdigest()
        expected_spki = hashlib.sha256(FakeCertificateService.SPKI_DER).hexdigest()
        validator = RealOtaValidator(
            expected_otacert_fingerprint=expected_sha256,
            expected_otacert_fingerprint_algorithm="x509_der_sha256",
            expected_otacert_der_sha1=expected_sha1,
            expected_public_key_spki_sha256=expected_spki,
            expected_device="T1057",
            expected_sdk_level=37,
            expected_android_release=17,
            expected_build_type="user",
            certificate_service=FakeCertificateService(),
            signature_verifier=None,
        )
        for operation in Operation:
            with self.subTest(operation=operation.value):
                staged = self.staging / ("a17-" + operation.value + ".zip")
                post_stamp = "20261126" if operation in (Operation.DOWNGRADE_WIPE, Operation.DOWNGRADE_KEEP) else "20261205"
                overrides = {
                    "pre-device": "T1057",
                    "post-sdk-level": "37",
                    "post-build-incremental": post_stamp,
                    "post-build": (
                        f"ALLDOCUBE/iPlay80/T1057:17/CP2A.260605.016/{post_stamp}:user/release-keys"
                    ),
                }
                if operation is Operation.UPGRADE_DELTA:
                    overrides["pre-build"] = (
                        "ALLDOCUBE/iPlay80/T1057:17/BP2A.250605.031.A3/20261126:user/release-keys"
                    )
                elif operation in (Operation.DOWNGRADE_WIPE, Operation.DOWNGRADE_KEEP):
                    overrides["pre-build"] = (
                        "ALLDOCUBE/iPlay80/T1057:17/CP2A.260605.016/20261205:user/release-keys"
                    )
                    overrides["pre-build-incremental"] = "20261205"
                    overrides["ota-downgrade"] = "yes"
                    if operation is Operation.DOWNGRADE_WIPE:
                        overrides["ota-wipe"] = "yes"
                properties_overrides = (
                    {"POWERWASH": "1"} if operation is Operation.DOWNGRADE_WIPE else None
                )
                create_synthetic_ab_ota_zip(
                    staged,
                    operation.value,
                    certificate_bytes=self.cert_bytes,
                    metadata_overrides=overrides,
                    properties_overrides=properties_overrides,
                )
                report = validator.validate(staged, operation, raise_on_invalid=False)
                self.assertTrue(report.structure_valid)
                self.assertFalse(report.signature_verified)
                self.assertFalse(report.real_ota_validated)
                self.assertEqual(report.signature_verification_status, "blocked")
                self.assertEqual(report.evidence["otacert_fingerprint_algorithm"], "x509_der_sha256")
                self.assertEqual(report.evidence["embedded_otacert_sha256"], expected_sha256)
                self.assertEqual(report.evidence["expected_otacert_sha256"], expected_sha256)
                self.assertEqual(report.evidence["embedded_otacert_der_sha1"], expected_sha1)
                self.assertEqual(report.evidence["embedded_otacert_spki_sha256"], expected_spki)
                self.assertEqual(report.evidence["embedded_otacert_sha1"], expected_sha1)
                self.assertEqual(report.evidence["expected_otacert_sha1"], expected_sha1)
                self.assertEqual(report.evidence["metadata"]["pre-device"], "T1057")
                self.assertEqual(report.evidence["metadata"]["post-sdk-level"], "37")
                if operation in (Operation.DOWNGRADE_WIPE, Operation.DOWNGRADE_KEEP):
                    self.assertEqual(report.evidence["metadata"]["ota-downgrade"], "yes")
                    if operation is Operation.DOWNGRADE_WIPE:
                        self.assertEqual(report.evidence["metadata"]["ota-wipe"], "yes")
                        self.assertEqual(report.evidence["payload_properties"]["POWERWASH"], "1")
                    else:
                        self.assertNotIn("ota-wipe", report.evidence["metadata"])
                        self.assertNotIn("POWERWASH", report.evidence["payload_properties"])

    def test_der_sha1_and_spki_mismatches_fail_closed_distinctly(self) -> None:
        staged = self.staging / "a17-mismatch.zip"
        create_synthetic_ab_ota_zip(
            staged,
            "full",
            certificate_bytes=self.cert_bytes,
            metadata_overrides={
                "pre-device": "T1057",
                "post-sdk-level": "37",
                "post-build": "ALLDOCUBE/iPlay80/T1057:17/CP2A.260605.016/20261205:user/release-keys",
            },
        )
        expected_sha256 = hashlib.sha256(self.cert_bytes).hexdigest()
        expected_sha1 = hashlib.sha1(self.cert_bytes).hexdigest()
        common = {
            "expected_otacert_fingerprint": expected_sha256,
            "expected_otacert_fingerprint_algorithm": "x509_der_sha256",
            "expected_device": "T1057",
            "expected_sdk_level": 37,
            "expected_android_release": 17,
            "expected_build_type": "user",
            "certificate_service": FakeCertificateService(),
        }
        with self.assertRaises(ArtifactValidationError) as context:
            RealOtaValidator(**common, expected_otacert_der_sha1="0" * 40).validate(staged, Operation.FULL)
        self.assertEqual(context.exception.details["reason"], "OTA_OTACERT_DER_SHA1_MISMATCH")
        with self.assertRaises(ArtifactValidationError) as context:
            RealOtaValidator(
                **common,
                expected_otacert_der_sha1=expected_sha1,
                expected_public_key_spki_sha256="0" * 64,
            ).validate(staged, Operation.FULL)
        self.assertEqual(context.exception.details["reason"], "OTA_OTACERT_SPKI_MISMATCH")

    def test_downgrade_wipe_and_keep_semantics_fail_closed_on_wrong_metadata(self) -> None:
        expected_sha256 = hashlib.sha256(self.cert_bytes).hexdigest()
        expected_sha1 = hashlib.sha1(self.cert_bytes).hexdigest()
        validator = RealOtaValidator(
            expected_otacert_fingerprint=expected_sha256,
            expected_otacert_fingerprint_algorithm="x509_der_sha256",
            expected_otacert_der_sha1=expected_sha1,
            expected_device="T1057",
            expected_sdk_level=37,
            expected_android_release=17,
            expected_build_type="user",
            certificate_service=FakeCertificateService(),
        )
        base_metadata = {
            "pre-device": "T1057",
            "post-sdk-level": "37",
            "pre-build": "ALLDOCUBE/iPlay80/T1057:17/CP2A.260605.016/20261205:user/release-keys",
            "pre-build-incremental": "20261205",
            "post-build": "ALLDOCUBE/iPlay80/T1057:17/CP2A.260605.016/20261126:user/release-keys",
            "post-build-incremental": "20261126",
            "ota-downgrade": "yes",
        }
        cases = [
            (
                "wipe-wrong-direction",
                Operation.DOWNGRADE_WIPE,
                {
                    **base_metadata,
                    "pre-build-incremental": "20261126",
                    "post-build-incremental": "20261205",
                    "ota-wipe": "yes",
                },
                {"POWERWASH": "1"},
                "OTA_DOWNGRADE_METADATA_SEMANTIC_MISMATCH",
            ),
            (
                "wipe-missing-wipe-metadata",
                Operation.DOWNGRADE_WIPE,
                base_metadata,
                {"POWERWASH": "1"},
                "OTA_DOWNGRADE_METADATA_SEMANTIC_MISMATCH",
            ),
            (
                "wipe-missing-powerwash",
                Operation.DOWNGRADE_WIPE,
                {**base_metadata, "ota-wipe": "yes"},
                None,
                "OTA_DOWNGRADE_POWERWASH_SEMANTIC_MISMATCH",
            ),
            (
                "keep-has-wipe-metadata",
                Operation.DOWNGRADE_KEEP,
                {**base_metadata, "ota-wipe": "yes"},
                None,
                "OTA_DOWNGRADE_METADATA_SEMANTIC_MISMATCH",
            ),
            (
                "keep-has-powerwash",
                Operation.DOWNGRADE_KEEP,
                base_metadata,
                {"POWERWASH": "1"},
                "OTA_DOWNGRADE_POWERWASH_SEMANTIC_MISMATCH",
            ),
        ]
        for name, operation, metadata, properties, reason in cases:
            with self.subTest(name=name):
                staged = self.staging / f"{name}.zip"
                create_synthetic_ab_ota_zip(
                    staged,
                    operation.value,
                    certificate_bytes=self.cert_bytes,
                    metadata_overrides=metadata,
                    properties_overrides=properties,
                )
                with self.assertRaises(ArtifactValidationError) as context:
                    validator.validate(staged, operation)
                self.assertEqual(context.exception.details["reason"], reason)

    def test_failed_external_signature_does_not_invalidate_structure_but_fails_artifact(self) -> None:
        staged = self.staging / "full.zip"
        create_synthetic_ab_ota_zip(staged, "full", certificate_bytes=self.cert_bytes)
        validator = self.validator(signature_verifier=FakeSignatureVerifier(verified=False))
        report = validator.validate(staged, Operation.FULL, raise_on_invalid=False)
        self.assertFalse(report.valid)
        self.assertTrue(report.structure_valid)
        self.assertFalse(report.signature_verified)
        self.assertEqual(report.signature_verification_status, "failed")
        self.assertFalse(report.real_ota_validated)
        with self.assertRaises(SignatureVerificationError) as context:
            validator.validate(staged, Operation.FULL)
        self.assertEqual(context.exception.exit_code, 11)
        self.assertEqual(context.exception.code, "SIGNATURE_VERIFICATION_FAILED")

    def test_structure_metadata_payload_and_certificate_failures_are_distinct(self) -> None:
        cases = [
            ("wrong-device", {"metadata_overrides": {"pre-device": "T999"}}, "OTA_DEVICE_OR_SDK_MISMATCH"),
            ("wrong-ota-type", {"metadata_overrides": {"ota-type": "BLOCK"}}, "OTA_METADATA_FIELDS_INVALID"),
            ("wrong-build", {"metadata_overrides": {"post-build": "ALLDOCUBE/iPlay80Mini/T999:16/BP/x:user/release-keys"}}, "OTA_BUILD_METADATA_MISMATCH"),
            ("missing-hash", {"properties_overrides": {"FILE_HASH": None}}, "OTA_PAYLOAD_PROPERTIES_INVALID"),
            ("missing-payload", {"omit_members": {"payload.bin"}}, "OTA_REQUIRED_MEMBER_MISSING"),
            (
                "empty-metadata-pb",
                {"empty_payload_member": AB_METADATA_PB_MEMBER},
                "OTA_PAYLOAD_MEMBER_EMPTY",
            ),
            (
                "empty-care-map",
                {"empty_payload_member": AB_CARE_MAP_MEMBER},
                "OTA_PAYLOAD_MEMBER_EMPTY",
            ),
            (
                "empty-payload",
                {"empty_payload_member": AB_PAYLOAD_MEMBER},
                "OTA_PAYLOAD_MEMBER_EMPTY",
            ),
        ]
        for name, kwargs, reason in cases:
            with self.subTest(name=name):
                staged = self.staging / f"{name}.zip"
                create_synthetic_ab_ota_zip(staged, "full", certificate_bytes=self.cert_bytes, **kwargs)
                report = self.validator(signature_verifier=FakeSignatureVerifier(verified=True)).validate(
                    staged, Operation.FULL, raise_on_invalid=False
                )
                self.assertFalse(report.valid)
                self.assertFalse(report.structure_valid)
                self.assertEqual(report.signature_verification_status, "skipped_structure_invalid")
                self.assertFalse(report.signature_verified)
                with self.assertRaises(ArtifactValidationError) as context:
                    self.validator(signature_verifier=FakeSignatureVerifier(verified=True)).validate(
                        staged, Operation.FULL
                    )
                self.assertEqual(context.exception.details["reason"], reason)

        staged = self.staging / "upgrade.zip"
        create_synthetic_ab_ota_zip(
            staged,
            "upgrade_delta",
            certificate_bytes=self.cert_bytes,
            metadata_overrides={"pre-build": None},
        )
        with self.assertRaises(ArtifactValidationError) as context:
            self.validator(signature_verifier=FakeSignatureVerifier(verified=True)).validate(
                staged, Operation.UPGRADE_DELTA
            )
        self.assertEqual(context.exception.details["reason"], "OTA_METADATA_FIELDS_INVALID")

        wrong_cert = self.staging / "wrong-cert.zip"
        create_synthetic_ab_ota_zip(
            wrong_cert,
            "full",
            certificate_bytes=b"DIFFERENT-SYNTHETIC-CERTIFICATE\n",
        )
        with self.assertRaises(ArtifactValidationError) as context:
            self.validator(signature_verifier=FakeSignatureVerifier(verified=True)).validate(
                wrong_cert, Operation.FULL
            )
        self.assertEqual(context.exception.details["reason"], "OTA_OTACERT_FINGERPRINT_MISMATCH")

    def test_configured_external_signature_verifier_uses_exact_template_and_hash_evidence(self) -> None:
        staged = self.staging / "full.zip"
        create_synthetic_ab_ota_zip(staged, "full", certificate_bytes=self.cert_bytes)
        binary = self.root / "check_ota_package_signature"
        binary.write_bytes(b"SYNTHETIC-VERIFIER-BINARY\n")
        try:
            binary.chmod(0o755)
        except OSError:
            pass
        binary_sha = hashlib.sha256(binary.read_bytes()).hexdigest()
        output = b"Whole package signature VERIFIED\nPayload signatures VERIFIED\nDIGEST synthetic\n"
        runner = FakeCommandRunner(returncode=0, stdout=output)
        verifier = ConfiguredExternalSignatureVerifier(
            binary_path=binary,
            binary_sha256=binary_sha,
            argv_template=[str(binary), "--package", "{archive}", "--public-cert", "{public_certificate}"],
            runner=runner,
        )
        result = verifier.verify(staged, self.certificate_path)
        self.assertTrue(result.verified)
        self.assertEqual(result.status, "verified")
        self.assertEqual(result.markers, ("Whole package signature VERIFIED", "Payload signatures VERIFIED"))
        self.assertEqual(
            runner.calls[0][0],
            [str(binary), "--package", str(staged), "--public-cert", str(self.certificate_path)],
        )
        self.assertEqual(result.evidence["verifier_binary_sha256"], binary_sha)
        self.assertEqual(result.evidence["archive_sha256"], hashlib.sha256(staged.read_bytes()).hexdigest())
        self.assertEqual(result.evidence["stdout_sha256"], hashlib.sha256(output).hexdigest())
        self.assertNotIn("stdout", result.evidence)

        digest = "ab" * 32
        exact_runner = FakeCommandRunner(
            returncode=0,
            stdout=(
                "Whole package signature VERIFIED\n"
                "Payload signatures VERIFIED\n"
                f"Digest: {digest}\n"
            ).encode("ascii"),
        )
        exact = ConfiguredExternalSignatureVerifier(
            binary_path=binary,
            binary_sha256=binary_sha,
            argv_template=[str(binary), "{public_certificate_path}", "{ota_archive_path}"],
            runner=exact_runner,
        ).verify(staged, self.certificate_path)
        self.assertTrue(exact.verified)
        self.assertEqual(exact.evidence["signed_data_sha256_digest"], digest)
        self.assertEqual(
            exact_runner.calls[0][0],
            [str(binary), str(self.certificate_path), str(staged)],
        )
        self.assertNotIn("Payload signatures VERIFIED", exact.evidence)

        substring_runner = FakeCommandRunner(
            returncode=0,
            stdout=(
                "prefix Whole package signature VERIFIED\n"
                "Whole package signature VERIFIED suffix\n"
                "Payload signatures VERIFIED\n"
            ).encode("ascii"),
        )
        substring = ConfiguredExternalSignatureVerifier(
            binary_path=binary,
            binary_sha256=binary_sha,
            argv_template=[str(binary), "{public_certificate_path}", "{ota_archive_path}"],
            runner=substring_runner,
        ).verify(staged, self.certificate_path)
        self.assertFalse(substring.verified)
        self.assertEqual(substring.status, "failed")

        failed_runner = FakeCommandRunner(returncode=1, stdout=b"Whole package signature VERIFIED\n", stderr=b"private-looking-error")
        failed = ConfiguredExternalSignatureVerifier(
            binary_path=binary,
            binary_sha256=binary_sha,
            argv_template=[str(binary), "{archive}", "{public_certificate}"],
            runner=failed_runner,
        ).verify(staged, self.certificate_path)
        self.assertFalse(failed.verified)
        self.assertEqual(failed.status, "failed")
        self.assertNotIn("stderr", failed.evidence)

        with self.assertRaises(ExternalVerifierUnavailableError):
            ConfiguredExternalSignatureVerifier(
                binary_path=binary,
                binary_sha256="0" * 64,
                argv_template=[str(binary), "{archive}", "{public_certificate}"],
            )
        with self.assertRaises(ValueError):
            ConfiguredExternalSignatureVerifier(
                binary_path=binary,
                binary_sha256=binary_sha,
                argv_template=[str(binary), "--free", "{unknown}"],
            )


if __name__ == "__main__":
    unittest.main()
