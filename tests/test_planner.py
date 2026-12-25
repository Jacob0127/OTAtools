from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.helpers import make_fake_workspace

from otatool.errors import PlanningError
from otatool.models import InputFingerprint, Operation, PackageRequest
from otatool.planner import build_fixed_argv, plan_package


class PlannerTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="otatool-planner-")
        self.addCleanup(temporary.cleanup)
        self.workspace = make_fake_workspace(Path(temporary.name))
        self.profile = self.workspace["profile"]
        self.common = [
            self.profile.toolchain.executable.path,
            "-p",
            self.profile.soc,
            "-k",
            str(Path(self.profile.key_dir) / self.profile.toolchain.key_prefix),
        ]
        self.base = str(self.workspace["base_package"])
        self.target = str(self.workspace["target_package"])

    def plan(self, operation: Operation):
        inputs = {"target_package": self.target}
        if operation is not Operation.FULL:
            inputs["base_package"] = self.base
        request = PackageRequest(self.profile, operation, inputs)
        return plan_package(request)

    def test_full_fixed_argv(self) -> None:
        plan, _ = self.plan(Operation.FULL)
        self.assertEqual(
            plan.argv,
            tuple(self.common + ["-t", self.target, plan.output_path]),
        )
        self.assertNotIn("-b", plan.argv)
        self.assertNotIn("-d", plan.argv)
        self.assertFalse(plan.destructive)
        self.assertEqual([item.name for item in plan.inputs], ["target_package"])

    def test_upgrade_delta_fixed_argv(self) -> None:
        plan, _ = self.plan(Operation.UPGRADE_DELTA)
        self.assertEqual(
            plan.argv,
            tuple(self.common + ["-b", self.base, "-t", self.target, plan.output_path]),
        )
        self.assertNotIn("-d", plan.argv)
        self.assertFalse(plan.destructive)

    def test_downgrade_wipe_fixed_argv_and_destructive_marker(self) -> None:
        plan, _ = self.plan(Operation.DOWNGRADE_WIPE)
        self.assertEqual(
            plan.argv,
            tuple(self.common + ["-d", "-b", self.base, "-t", self.target, plan.output_path]),
        )
        self.assertTrue(plan.destructive)
        self.assertTrue(any("erases user data" in warning for warning in plan.warnings))
        self.assertNotIn("-o", plan.argv)

    def test_downgrade_keep_fixed_argv_uses_o_boolean_not_output_flag(self) -> None:
        plan, _ = self.plan(Operation.DOWNGRADE_KEEP)
        self.assertEqual(
            plan.argv,
            tuple(self.common + ["-o", "-b", self.base, "-t", self.target, plan.output_path]),
        )
        self.assertFalse(plan.destructive)
        self.assertEqual(plan.argv.count("-o"), 1)
        self.assertEqual(plan.argv[-1], plan.output_path)
        self.assertNotIn("-d", plan.argv)

    def test_plan_contains_complete_paths_hashes_and_no_shell(self) -> None:
        plan, report = self.plan(Operation.UPGRADE_DELTA)
        data = plan.to_dict()
        self.assertFalse(data["shell"])
        self.assertEqual(data["argv"], list(plan.argv))
        self.assertEqual(data["output_path"], str(self.workspace["out_dir"] / "upgrade_delta.zip"))
        self.assertEqual(data["input_hashes"], {item.name: item.sha256 for item in plan.inputs})
        self.assertEqual(data["jobs"], 4)
        self.assertIn(str(self.workspace["out_dir"].resolve()), data["write_dirs"])
        self.assertEqual(plan.tools_archive_sha256, self.workspace["data"]["tools_sha256"])
        self.assertEqual(plan.tool_sha256, self.workspace["data"]["toolchain"]["executable"]["sha256"])
        self.assertEqual(len(report.input_fingerprints), 2)

    def test_builder_rejects_missing_required_fingerprint(self) -> None:
        fingerprints = {
            "target_package": InputFingerprint("target_package", self.target, "0" * 64, 1),
        }
        with self.assertRaises(PlanningError):
            build_fixed_argv(self.profile, Operation.UPGRADE_DELTA, fingerprints)


if __name__ == "__main__":
    unittest.main()
