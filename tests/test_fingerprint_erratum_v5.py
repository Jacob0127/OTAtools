from __future__ import annotations

import copy
import hashlib
import json
import unittest

from tests.helpers import ROOT

from otatool.errors import ProfileValidationError
from otatool.profile import load_profile, validate_profile_data

A17_PROFILE = ROOT / "examples" / "profile.a17-t1057-real.json"
A16_PROFILE = ROOT / "examples" / "profile.a16-kubi-t817-real.json"
ERRATUM_MD = ROOT / "docs" / "evidence" / "2026-12-25-a17-profile-hash-erratum.md"
ERRATUM_MANIFEST = ROOT / "docs" / "evidence" / "2026-12-25-a17-profile-hash-erratum.manifest.json"
CONTRACT_JSON = ROOT / "docs" / "profiles" / "a17_ota_signature_verification_contract.json"

A17_CERT_SHA256 = "0ec634d05b04ac103e1b7b13513c4949408f4b2fb669a1297a8ff90b1084e614"
A17_CERT_DER_SHA1 = "bb098cb8050307eabb51b0557f4ccd22f80453bc"
A17_SPKI_SHA256 = "cdc3a3fa84e8f8b559dc2ea66bccc2c7855ef3e922cf1f29d528dae94f52b5af"
A16_CERT_SHA256 = "c8be8fc1c5e1503fcd28306d21f7f1ff6e4ae4f27b35af2d098fb0cbe870d025"
A16_CERT_DER_SHA1 = "6ef5a4717a684ce36b13fd46e0422b3f82ea813d"
A16_SPKI_SHA256 = "1ae8707acfa9eb277b9c20cdabd3b1937fce5dce3084e8d4c24779db5b301fab"
VERIFIER_DIGESTS = {
    "full": "44f8d1ea97ef0680f1faf5d5d0cfe497922028e40e61ff446812c37ffec0307d",
    "upgrade_delta": "ac82cc8bb776795ab1c0eeec0452d917032f3d0c78ac2f354cfa8ad3098c5e1b",
    "downgrade_wipe": "3b885c1e87781ceec4f908557cacb8b9039fbb8039f072ed33c1c4f47ac05eeb",
    "downgrade_keep": "e9010eb30c83915ee8d6cbd2c7a52d700f08745dc2ccae95cbff72fe53b8922b",
}


class FingerprintErratumV5Tests(unittest.TestCase):
    def test_erratum_documents_and_contract_are_consumed_with_pinned_hashes(self) -> None:
        self.assertEqual(
            hashlib.sha256(ERRATUM_MD.read_bytes()).hexdigest(),
            "36953470234c4c9824f7f3fb27126c37eac5edd2e5a8b195455f77add5ebf1ea",
        )
        self.assertEqual(
            hashlib.sha256(ERRATUM_MANIFEST.read_bytes()).hexdigest(),
            "99dac30fce0e9b844a499694c356eef82c00f4bff8f11de9ca9d878e06ad0f19",
        )
        manifest = json.loads(ERRATUM_MANIFEST.read_text(encoding="utf-8"))
        review = manifest["fingerprint_review"]
        self.assertEqual(review["a17_x509_der_sha1"], A17_CERT_DER_SHA1)
        normalized = review["a17_x509_sha256_fingerprint"].replace(":", "").lower()
        self.assertEqual(len(normalized), 64)
        self.assertEqual(normalized, A17_CERT_SHA256)
        self.assertEqual(review["a17_spki_sha256"], A17_SPKI_SHA256)
        self.assertIn("Signed data", review["verifier_digest_semantics_confirmed"])
        self.assertIn("not a certificate or SPKI digest", review["verifier_digest_semantics_confirmed"])

        contract_bytes = CONTRACT_JSON.read_bytes()
        self.assertEqual(
            hashlib.sha256(contract_bytes).hexdigest(),
            "85602af176b0997bd0ab02b090201e1e10489c3142177ca225a9907f6410aa4d",
        )
        contract = json.loads(contract_bytes)
        self.assertEqual(
            contract["embedded_otacert_check"]["historical_a17_fingerprint"].replace(":", "").lower(),
            A17_CERT_SHA256,
        )
        self.assertEqual(
            contract["embedded_otacert_check"]["historical_a16_fingerprint"].replace(":", "").lower(),
            A16_CERT_SHA256,
        )

    def test_a16_and_a17_profiles_carry_exact_sha256_der_sha1_spki_and_provenance(self) -> None:
        a17 = load_profile(A17_PROFILE)
        self.assertEqual(a17.signing_certificate_fingerprint, A17_CERT_SHA256)
        self.assertEqual(len(a17.signing_certificate_fingerprint), 64)
        self.assertEqual(a17.signing_certificate_fingerprint_algorithm, "x509_der_sha256")
        self.assertEqual(a17.signing_certificate_der_sha1, A17_CERT_DER_SHA1)
        self.assertEqual(a17.signing_public_key_spki_sha256, A17_SPKI_SHA256)
        self.assertEqual(a17.evidence["commit"], "7b861f7a526e3c4d338906ec9be5632c5b1705b7")
        self.assertIn("docs/evidence/2026-12-25-a17-profile-hash-erratum.md", a17.evidence["supporting_documents"])
        self.assertIn("docs/evidence/2026-12-25-a17-profile-hash-erratum.manifest.json", a17.evidence["supporting_documents"])

        a16 = load_profile(A16_PROFILE)
        self.assertEqual(a16.signing_certificate_fingerprint, A16_CERT_SHA256)
        self.assertEqual(len(a16.signing_certificate_fingerprint), 64)
        self.assertEqual(a16.signing_certificate_fingerprint_algorithm, "x509_der_sha256")
        self.assertEqual(a16.signing_certificate_der_sha1, A16_CERT_DER_SHA1)
        self.assertEqual(a16.signing_public_key_spki_sha256, A16_SPKI_SHA256)
        self.assertIn("docs/evidence/2026-12-25-a17-profile-hash-erratum.md", a16.evidence["supporting_documents"])

    def test_four_verifier_digests_are_archive_signed_data_hashes_not_cert_fingerprints(self) -> None:
        profile = load_profile(A17_PROFILE)
        evidence_text = " ".join(
            item
            for operation in ("full", "upgrade_delta", "downgrade_wipe", "downgrade_keep")
            for item in profile.evidence["operation_status"][operation]["evidence"]
        )
        for operation, digest in VERIFIER_DIGESTS.items():
            with self.subTest(operation=operation):
                self.assertIn(digest, evidence_text)
                self.assertNotEqual(digest, A17_CERT_SHA256)
                self.assertNotEqual(digest, A17_CERT_DER_SHA1)
                self.assertNotEqual(digest, A17_SPKI_SHA256)

    def test_schema_keeps_sha1_independent_and_rejects_wrong_length_or_primary_algorithm(self) -> None:
        raw = json.loads(A17_PROFILE.read_text(encoding="utf-8"))
        data = copy.deepcopy(raw)
        data["signing_certificate_der_sha1"] = A17_CERT_SHA256
        with self.assertRaises(ProfileValidationError) as context:
            validate_profile_data(data)
        self.assertIn("SCHEMA_INVALID_SHA1", {issue["code"] for issue in context.exception.issues})

        data = copy.deepcopy(raw)
        data["signing_certificate_fingerprint_algorithm"] = "x509_der_sha1"
        with self.assertRaises(ProfileValidationError) as context:
            validate_profile_data(data)
        self.assertIn("SCHEMA_FINGERPRINT_ALGORITHM_MISMATCH", {issue["code"] for issue in context.exception.issues})


if __name__ == "__main__":
    unittest.main()
