from __future__ import annotations

import hashlib
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from tests.helpers import make_fake_workspace
from tests.m2_helpers import make_request

from otatool.errors import (
    ConfirmationRequiredError,
    ExitCode,
    PolicyViolationError,
    ProfileNotVerifiedError,
)
from otatool.gates import ExecutionConfirmation, ExecutionGate
from otatool.models import DOWNGRADE_WIPE_CONFIRMATION_TOKEN, Operation
from otatool.planner import plan_package


class ExecutionGateTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="otatool-gates-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.counter = 0

    def plan(self, operation: Operation, verified: bool = True):
        self.counter += 1
        workspace = make_fake_workspace(
            self.root / f"ws-{self.counter}",
            verified=verified,
        )
        plan, _ = plan_package(make_request(workspace, operation))
        return plan, workspace["profile"]

    def test_unverified_profile_is_rejected_by_execution_gate(self) -> None:
        plan, profile = self.plan(Operation.UPGRADE_DELTA, verified=False)
        with self.assertRaises(ProfileNotVerifiedError) as context:
            ExecutionGate.authorize(profile, plan)
        self.assertEqual(context.exception.exit_code, ExitCode.PROFILE_NOT_VERIFIED)
        self.assertEqual(context.exception.exit_code, 4)

    def test_non_destructive_operations_do_not_require_confirmation(self) -> None:
        for operation in (Operation.FULL, Operation.UPGRADE_DELTA, Operation.DOWNGRADE_KEEP):
            with self.subTest(operation=operation):
                plan, profile = self.plan(operation)
                record = ExecutionGate.authorize(profile, plan)
                self.assertFalse(record["required"])
                self.assertFalse(record["provided"])
                self.assertIsNone(record["confirmed_at"])
                self.assertIsNone(record["token_sha256"])

    def test_downgrade_wipe_requires_exact_explicit_confirmation(self) -> None:
        plan, profile = self.plan(Operation.DOWNGRADE_WIPE)
        self.assertTrue(plan.destructive)
        self.assertTrue(plan.to_dict()["confirmation_required"])
        self.assertEqual(
            plan.to_dict()["confirmation_token_sha256"],
            hashlib.sha256(DOWNGRADE_WIPE_CONFIRMATION_TOKEN.encode("utf-8")).hexdigest(),
        )
        self.assertNotIn(DOWNGRADE_WIPE_CONFIRMATION_TOKEN, plan.to_dict().values())

        with self.assertRaises(ConfirmationRequiredError) as context:
            ExecutionGate.authorize(profile, plan)
        self.assertEqual(context.exception.exit_code, ExitCode.CONFIRMATION_REQUIRED)
        self.assertEqual(context.exception.exit_code, 7)
        with self.assertRaises(ConfirmationRequiredError):
            ExecutionGate.authorize(profile, plan, ExecutionConfirmation(token="wipe"))

        record = ExecutionGate.authorize(
            profile,
            plan,
            ExecutionConfirmation(
                token=DOWNGRADE_WIPE_CONFIRMATION_TOKEN,
                method="unit-test-explicit-argument",
                confirmed_at="2026-12-25T08:00:00.000Z",
            ),
        )
        self.assertTrue(record["required"])
        self.assertTrue(record["provided"])
        self.assertEqual(record["method"], "unit-test-explicit-argument")
        self.assertEqual(record["confirmed_at"], "2026-12-25T08:00:00.000Z")
        self.assertEqual(
            record["token_sha256"],
            hashlib.sha256(DOWNGRADE_WIPE_CONFIRMATION_TOKEN.encode("utf-8")).hexdigest(),
        )
        self.assertNotIn(DOWNGRADE_WIPE_CONFIRMATION_TOKEN, record)

    def test_only_downgrade_wipe_may_be_marked_destructive(self) -> None:
        full, _ = self.plan(Operation.FULL)
        with self.assertRaises(PolicyViolationError) as context:
            ExecutionGate.validate_plan(replace(full, destructive=True))
        self.assertEqual(context.exception.exit_code, ExitCode.POLICY_VIOLATION)

        wipe, _ = self.plan(Operation.DOWNGRADE_WIPE)
        with self.assertRaises(PolicyViolationError):
            ExecutionGate.validate_plan(replace(wipe, destructive=False))


if __name__ == "__main__":
    unittest.main()
