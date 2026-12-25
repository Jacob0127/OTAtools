from __future__ import annotations

import copy
import json
import os
import tempfile
import unittest
from pathlib import Path

from tests.helpers import ROOT, make_fake_workspace

from otatool.errors import ExitCode, ProfileNotVerifiedError, ProfileValidationError
from otatool.profile import (
    TOP_LEVEL_REQUIRED,
    ensure_verified_for_execution,
    load_profile,
    validate_profile_data,
)


class ProfileValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="otatool-profile-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.workspace = make_fake_workspace(self.root)

    def validate_mutation(self, mutate) -> ProfileValidationError:
        data = copy.deepcopy(self.workspace["data"])
        mutate(data)
        path = self.root / "mutated-profile.json"
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        with self.assertRaises(ProfileValidationError) as context:
            load_profile(path)
        return context.exception

    def assert_issue(self, error: ProfileValidationError, code: str) -> None:
        self.assertIn(code, {issue["code"] for issue in error.issues}, error.issues)

    def test_valid_profile_is_normalized(self) -> None:
        profile = self.workspace["profile"]
        self.assertEqual(profile.profile_id, "sprd-a17-test")
        self.assertEqual(profile.android_major, 17)
        self.assertFalse(profile.verified)
        self.assertEqual(profile.out_dir, str(self.workspace["out_dir"].resolve()))
        self.assertEqual(profile.toolchain.executable.path, str(self.workspace["tool_path"].resolve()))
        self.assertEqual(profile.toolchain.cwd, str(self.workspace["out_dir"].resolve()))
        self.assertEqual(len(profile.toolchain.outputs), 4)

    def test_placeholder_example_is_valid_and_unverified(self) -> None:
        profile = load_profile(ROOT / "examples" / "profile.placeholder.json")
        self.assertEqual(profile.platform, "sprd")
        self.assertEqual(profile.android_major, 17)
        self.assertFalse(profile.verified)

    def test_schema_document_is_strict_and_matches_v1_required_fields(self) -> None:
        schema = json.loads((ROOT / "schemas" / "profile.schema.v1.json").read_text(encoding="utf-8"))
        self.assertEqual(schema["properties"]["schema_version"]["const"], 1)
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(set(schema["required"]), TOP_LEVEL_REQUIRED)
        self.assertFalse(schema["$defs"]["toolchain"]["additionalProperties"])

    def test_missing_required_field(self) -> None:
        error = self.validate_mutation(lambda data: data.pop("lunch"))
        self.assert_issue(error, "SCHEMA_MISSING_FIELD")

    def test_unknown_field_is_rejected_everywhere(self) -> None:
        error = self.validate_mutation(lambda data: data.__setitem__("extra", True))
        self.assert_issue(error, "SCHEMA_UNKNOWN_FIELD")
        error = self.validate_mutation(lambda data: data["toolchain"].__setitem__("argv", ["-x"]))
        self.assert_issue(error, "SCHEMA_UNKNOWN_FIELD")

    def test_platform_and_android_scope_are_enforced(self) -> None:
        error = self.validate_mutation(lambda data: data.__setitem__("platform", "mtk"))
        self.assert_issue(error, "SCHEMA_INVALID_VALUE")
        error = self.validate_mutation(lambda data: data.__setitem__("android_major", 18))
        self.assert_issue(error, "SCHEMA_UNSUPPORTED_ANDROID_MAJOR")
        error = self.validate_mutation(lambda data: data.__setitem__("schema_version", 2))
        self.assert_issue(error, "SCHEMA_UNSUPPORTED_VERSION")

    def test_invalid_types_and_duplicate_operations(self) -> None:
        error = self.validate_mutation(lambda data: data.__setitem__("jobs", True))
        self.assert_issue(error, "SCHEMA_INVALID_VALUE")
        error = self.validate_mutation(lambda data: data.__setitem__("verified", 0))
        self.assert_issue(error, "SCHEMA_INVALID_TYPE")
        error = self.validate_mutation(
            lambda data: data.__setitem__("supported_operations", ["full", "full"])
        )
        self.assert_issue(error, "SCHEMA_DUPLICATE_ITEM")
        error = self.validate_mutation(
            lambda data: data.__setitem__("supported_operations", ["unknown_operation"])
        )
        self.assert_issue(error, "SCHEMA_UNKNOWN_OPERATION")

    def test_outputs_must_match_supported_operations(self) -> None:
        def mutate(data):
            data["supported_operations"] = ["full"]
        error = self.validate_mutation(mutate)
        self.assert_issue(error, "SCHEMA_UNKNOWN_OUTPUT_OPERATION")

    def test_executable_traversal_and_escape_are_rejected(self) -> None:
        error = self.validate_mutation(
            lambda data: data["toolchain"]["executable"].__setitem__("path", "{tools_dir}/../escape")
        )
        self.assert_issue(error, "SCHEMA_INVALID_PATH")

        outside = str(self.root / "outside-tool")
        error = self.validate_mutation(
            lambda data: data["toolchain"]["executable"].__setitem__("path", outside)
        )
        self.assert_issue(error, "SCHEMA_EXECUTABLE_OUTSIDE_TOOLS_DIR")

    def test_cwd_traversal_and_escape_are_rejected(self) -> None:
        error = self.validate_mutation(
            lambda data: data["toolchain"].__setitem__("cwd", "{out_dir}/../outside")
        )
        self.assert_issue(error, "SCHEMA_INVALID_PATH")
        error = self.validate_mutation(
            lambda data: data["toolchain"].__setitem__("cwd", data["source_project"])
        )
        self.assert_issue(error, "SCHEMA_CWD_OUTSIDE_OUT_DIR")

    def test_write_dirs_and_outputs_cannot_escape_out_dir(self) -> None:
        error = self.validate_mutation(
            lambda data: data["toolchain"].__setitem__("write_dirs", ["{out_dir}/../escape"])
        )
        self.assert_issue(error, "SCHEMA_INVALID_PATH")
        error = self.validate_mutation(
            lambda data: data["toolchain"].__setitem__("write_dirs", [data["source_project"]])
        )
        self.assert_issue(error, "SCHEMA_WRITE_DIR_OUTSIDE_OUT_DIR")
        error = self.validate_mutation(
            lambda data: data["toolchain"]["outputs"].__setitem__("full", data["source_project"] + "/full.zip")
        )
        self.assert_issue(error, "SCHEMA_OUTPUT_OUTSIDE_OUT_DIR")

    def test_existing_symlink_escape_is_rejected_after_native_resolution(self) -> None:
        outside = self.root / "outside"
        outside.mkdir()
        link = self.workspace["out_dir"] / "escape-link"
        try:
            os.symlink(outside, link, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"symlink creation unavailable on this host: {exc}")

        error = self.validate_mutation(
            lambda data: data["toolchain"].__setitem__("cwd", "{out_dir}/escape-link")
        )
        self.assert_issue(error, "SCHEMA_CWD_OUTSIDE_OUT_DIR")

    def test_output_must_be_inside_configured_write_dirs(self) -> None:
        def mutate(data):
            data["toolchain"]["write_dirs"] = ["{out_dir}/only-here"]
        error = self.validate_mutation(mutate)
        self.assert_issue(error, "SCHEMA_OUTPUT_OUTSIDE_WRITE_DIRS")

    def test_key_prefix_is_controlled_and_out_dir_cannot_overlap_keys(self) -> None:
        error = self.validate_mutation(
            lambda data: data["toolchain"].__setitem__("key_prefix", "../releasekey")
        )
        self.assert_issue(error, "SCHEMA_INVALID_KEY_PREFIX")
        error = self.validate_mutation(
            lambda data: data["toolchain"].__setitem__("key_prefix", "sub/releasekey")
        )
        self.assert_issue(error, "SCHEMA_INVALID_KEY_PREFIX")
        error = self.validate_mutation(lambda data: data.__setitem__("out_dir", data["key_dir"] + "/out"))
        self.assert_issue(error, "SCHEMA_KEY_DIR_OVERLAP")

    def test_tools_must_not_overlap_key_dir(self) -> None:
        error = self.validate_mutation(
            lambda data: data["toolchain"].__setitem__("tools_dir", data["key_dir"] + "/tools")
        )
        self.assert_issue(error, "SCHEMA_TOOLS_KEY_OVERLAP")
        error = self.validate_mutation(
            lambda data: data.__setitem__("tools_archive", data["key_dir"] + "/tools.zip")
        )
        self.assert_issue(error, "SCHEMA_TOOLS_ARCHIVE_IN_KEY_DIR")

    def test_duplicate_json_keys_and_non_finite_numbers_are_rejected(self) -> None:
        path = self.root / "duplicate.json"
        path.write_text('{"schema_version": 1, "schema_version": 1}', encoding="utf-8")
        with self.assertRaises(ProfileValidationError) as context:
            load_profile(path)
        self.assertEqual(context.exception.issues[0]["code"], "PROFILE_JSON_INVALID")

        path = self.root / "nan.json"
        path.write_text('{"jobs": NaN}', encoding="utf-8")
        with self.assertRaises(ProfileValidationError) as context:
            load_profile(path)
        self.assertEqual(context.exception.issues[0]["code"], "PROFILE_JSON_INVALID")

    def test_missing_profile_file_has_stable_error_type(self) -> None:
        with self.assertRaises(ProfileValidationError) as context:
            load_profile(self.root / "missing.json")
        self.assertEqual(context.exception.exit_code, ExitCode.PROFILE_ERROR)
        self.assertEqual(context.exception.issues[0]["code"], "PROFILE_READ_ERROR")

    def test_unverified_profile_is_rejected_by_execution_gate(self) -> None:
        profile = self.workspace["profile"]
        with self.assertRaises(ProfileNotVerifiedError) as context:
            ensure_verified_for_execution(profile)
        self.assertEqual(context.exception.exit_code, ExitCode.PROFILE_NOT_VERIFIED)
        self.assertEqual(context.exception.exit_code, 4)

    def test_verified_profile_passes_execution_gate(self) -> None:
        data = copy.deepcopy(self.workspace["data"])
        data["verified"] = True
        profile = validate_profile_data(data)
        ensure_verified_for_execution(profile)


if __name__ == "__main__":
    unittest.main()
