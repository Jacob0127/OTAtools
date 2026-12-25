from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.helpers import (
    ROOT,
    check_by_id,
    input_args,
    make_fake_workspace,
    run_cli,
    tree_snapshot,
)

from otatool.errors import ExitCode


class CliTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="otatool-cli-")
        self.addCleanup(temporary.cleanup)
        self.workspace = make_fake_workspace(Path(temporary.name))

    def test_doctor_without_profile(self) -> None:
        code, envelope, _ = run_cli(["doctor"])
        self.assertEqual(code, 0)
        self.assertEqual(envelope["exit_code"], 0)
        self.assertEqual(envelope["command"], "doctor")
        self.assertTrue(envelope["ok"])
        self.assertEqual(check_by_id(envelope, "runtime.python")["status"], "ok")

    def test_doctor_with_profile(self) -> None:
        code, envelope, _ = run_cli(["doctor", "--profile", str(self.workspace["profile_path"])])
        self.assertEqual(code, 0)
        self.assertEqual(envelope["data"]["profile"]["profile_id"], "sprd-a17-test")
        self.assertEqual(check_by_id(envelope, "profile.verified")["status"], "warning")

    def test_doctor_with_invalid_profile_returns_profile_error(self) -> None:
        data = copy.deepcopy(self.workspace["data"])
        data.pop("soc")
        self.workspace["profile_path"].write_text(json.dumps(data), encoding="utf-8")
        code, envelope, _ = run_cli(["doctor", "--profile", str(self.workspace["profile_path"])])
        self.assertEqual(code, ExitCode.PROFILE_ERROR)
        self.assertEqual(envelope["exit_code"], 3)
        self.assertFalse(envelope["ok"])

    def test_profile_validate_success_and_unverified_warning(self) -> None:
        code, envelope, _ = run_cli([
            "profile",
            "validate",
            "--profile",
            str(self.workspace["profile_path"]),
        ])
        self.assertEqual(code, 0)
        self.assertEqual(envelope["command"], "profile validate")
        self.assertEqual(envelope["data"]["profile_id"], "sprd-a17-test")
        self.assertFalse(envelope["data"]["verified"])
        verified = check_by_id(envelope, "profile.verified")
        self.assertEqual(verified["status"], "warning")
        self.assertFalse(verified["required"])

    def test_profile_validate_invalid_schema_returns_3(self) -> None:
        data = copy.deepcopy(self.workspace["data"])
        data["platform"] = "aosp"
        data["toolchain"]["executable"]["path"] = "{tools_dir}/../escape"
        self.workspace["profile_path"].write_text(json.dumps(data), encoding="utf-8")
        code, envelope, text = run_cli([
            "profile",
            "validate",
            "--profile",
            str(self.workspace["profile_path"]),
        ])
        self.assertEqual(code, 3)
        self.assertFalse(envelope["ok"])
        self.assertEqual(envelope["exit_code"], 3)
        self.assertIn("SCHEMA_INVALID_VALUE", text)
        self.assertIn("SCHEMA_INVALID_PATH", text)

    def test_usage_errors_are_structured_with_exit_2(self) -> None:
        code, envelope, _ = run_cli(["package", "plan", "--profile", str(self.workspace["profile_path"])])
        self.assertEqual(code, 2)
        self.assertEqual(envelope["exit_code"], 2)
        self.assertEqual(envelope["errors"][0]["code"], "USAGE_ERROR")

        code, envelope, _ = run_cli(["unknown-command"])
        self.assertEqual(code, 2)
        self.assertFalse(envelope["ok"])

    def test_invalid_input_assignment_is_usage_error(self) -> None:
        code, envelope, _ = run_cli([
            "preflight",
            "--profile",
            str(self.workspace["profile_path"]),
            "--operation",
            "upgrade_delta",
            "--input",
            "missing_equals",
        ])
        self.assertEqual(code, 2)
        self.assertEqual(envelope["errors"][0]["code"], "USAGE_ERROR")

    def test_four_operations_plan_successfully(self) -> None:
        for operation in ("upgrade_delta", "full", "downgrade_wipe", "downgrade_keep"):
            with self.subTest(operation=operation):
                code, envelope, _ = run_cli(
                    ["package", "plan"] + input_args(self.workspace, operation)
                )
                self.assertEqual(code, 0, envelope)
                self.assertTrue(envelope["ok"])
                data = envelope["data"]
                self.assertEqual(data["operation"], operation)
                self.assertFalse(data["shell"])
                self.assertEqual(data["argv"][1:3], ["-p", "sharkl-test"])
                self.assertEqual(data["argv"][3], "-k")
                self.assertEqual(data["argv"][-1], data["output_path"])
                self.assertTrue(data["output_path"].endswith(operation + ".zip"))
                self.assertTrue(data["write_dirs"])
                self.assertEqual(check_by_id(envelope, "profile.verified")["status"], "warning")

    def test_downgrade_wipe_plan_explicitly_marks_destructive_and_confirmation(self) -> None:
        code, envelope, _ = run_cli(
            ["package", "plan"] + input_args(self.workspace, "downgrade_wipe")
        )
        self.assertEqual(code, 0)
        data = envelope["data"]
        self.assertTrue(data["destructive"])
        self.assertTrue(data["confirmation_required"])
        self.assertTrue(any("erases user data" in warning for warning in data["warnings"]))
        self.assertIn("-d", data["argv"])

    def test_downgrade_keep_plan_marks_o_not_destructive(self) -> None:
        code, envelope, _ = run_cli(
            ["package", "plan"] + input_args(self.workspace, "downgrade_keep")
        )
        self.assertEqual(code, 0)
        data = envelope["data"]
        self.assertFalse(data["destructive"])
        self.assertIn("-o", data["argv"])
        self.assertNotIn("-d", data["argv"])

    def test_plan_missing_input_returns_5(self) -> None:
        args = [
            "package",
            "plan",
            "--profile",
            str(self.workspace["profile_path"]),
            "--operation",
            "upgrade_delta",
            "--input",
            "target_package=" + str(self.workspace["target_package"]),
        ]
        code, envelope, _ = run_cli(args)
        self.assertEqual(code, 5)
        self.assertFalse(envelope["ok"])
        self.assertEqual(check_by_id(envelope, "operation.inputs")["status"], "failed")
        self.assertFalse(self.workspace["out_dir"].joinpath("upgrade_delta.zip").exists())

    def test_preflight_missing_tool_returns_5(self) -> None:
        self.workspace["tool_path"].unlink()
        code, envelope, _ = run_cli(["preflight"] + input_args(self.workspace, "full"))
        self.assertEqual(code, 5)
        self.assertEqual(check_by_id(envelope, "toolchain.executable")["code"], "EXECUTABLE_MISSING")

    def test_plan_does_not_modify_or_create_business_paths(self) -> None:
        before = tree_snapshot(self.workspace["root"])
        for operation in ("upgrade_delta", "full", "downgrade_wipe", "downgrade_keep"):
            code, _, _ = run_cli(["package", "plan"] + input_args(self.workspace, operation))
            self.assertEqual(code, 0)
        after = tree_snapshot(self.workspace["root"])
        self.assertEqual(before, after)
        self.assertEqual(list(self.workspace["out_dir"].iterdir()), [])
        self.assertEqual(sorted(self.workspace["key_dir"].iterdir()), sorted([
            self.workspace["key_sentinel"],
            self.workspace["key_dir"] / "releasekey.x509.pem",
        ]))

    def test_preflight_does_not_modify_files(self) -> None:
        before = tree_snapshot(self.workspace["root"])
        code, _, _ = run_cli(["preflight"] + input_args(self.workspace, "upgrade_delta"))
        self.assertEqual(code, 0)
        self.assertEqual(before, tree_snapshot(self.workspace["root"]))

    def test_module_entrypoint_emits_json(self) -> None:
        env = os.environ.copy()
        env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
        completed = subprocess.run(
            [sys.executable, "-m", "otatool", "doctor"],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        payload = json.loads(completed.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["command"], "doctor")

    def test_exit_codes_are_stable_values(self) -> None:
        self.assertEqual(int(ExitCode.SUCCESS), 0)
        self.assertEqual(int(ExitCode.USAGE_ERROR), 2)
        self.assertEqual(int(ExitCode.PROFILE_ERROR), 3)
        self.assertEqual(int(ExitCode.PROFILE_NOT_VERIFIED), 4)
        self.assertEqual(int(ExitCode.PREFLIGHT_FAILED), 5)
        self.assertEqual(int(ExitCode.PLANNING_ERROR), 6)
        self.assertEqual(int(ExitCode.CONFIRMATION_REQUIRED), 7)
        self.assertEqual(int(ExitCode.JOB_EXECUTION_FAILED), 8)
        self.assertEqual(int(ExitCode.JOB_TIMED_OUT), 9)
        self.assertEqual(int(ExitCode.JOB_CANCELLED), 10)
        self.assertEqual(int(ExitCode.ARTIFACT_ERROR), 11)
        self.assertEqual(int(ExitCode.JOB_STATE_ERROR), 12)
        self.assertEqual(int(ExitCode.JOB_NOT_FOUND), 13)
        self.assertEqual(int(ExitCode.CLEANUP_FAILED), 14)
        self.assertEqual(int(ExitCode.POLICY_VIOLATION), 15)
        self.assertEqual(int(ExitCode.INTERNAL_ERROR), 70)


if __name__ == "__main__":
    unittest.main()
