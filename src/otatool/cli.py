"""JSON-only command line interface for OTAtool M1."""

from __future__ import annotations

import argparse
import json
import platform as platform_module
import re
import sys
from pathlib import Path
from typing import Any, Sequence, TextIO

from .errors import (
    ExitCode,
    InternalError,
    OtaToolError,
    UsageError,
)
from .models import (
    CheckResult,
    CheckStatus,
    Operation,
    PackageRequest,
)
from .planner import build_job_plan
from .preflight import normalize_request_input, run_preflight
from .profile import load_profile

OUTPUT_SCHEMA_VERSION = 1
INPUT_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")


class JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise UsageError(message)


def _check(
    check_id: str,
    ok: bool,
    code: str,
    message: str,
    *,
    required: bool = True,
    warning: bool = False,
    details: dict[str, Any] | None = None,
) -> CheckResult:
    if ok:
        status = CheckStatus.OK
    elif warning:
        status = CheckStatus.WARNING
    else:
        status = CheckStatus.FAILED
    return CheckResult(check_id, status, required, code, message, details or {})


def _envelope(
    command: str,
    *,
    ok: bool,
    exit_code: int,
    checks: Sequence[CheckResult] = (),
    errors: Sequence[dict[str, Any]] = (),
    data: Any = None,
) -> dict[str, Any]:
    return {
        "schema_version": OUTPUT_SCHEMA_VERSION,
        "command": command,
        "ok": ok,
        "exit_code": int(exit_code),
        "checks": [check.to_dict() for check in checks],
        "errors": list(errors),
        "data": data,
    }


def _profile_identity_checks(profile_checks: list[CheckResult], profile: Any) -> None:
    profile_checks.extend(
        [
            _check("profile.schema", True, "PROFILE_SCHEMA_OK", f"profile matches schema version {profile.schema_version} and was normalized"),
            _check("profile.scope", True, "PROFILE_SCOPE_OK", f"platform={profile.platform}, android_major={profile.android_major}, supported={','.join(op.value for op in profile.supported_operations)}"),
            _check(
                "profile.verified",
                profile.verified,
                "PROFILE_VERIFIED" if profile.verified else "PROFILE_NOT_VERIFIED",
                "profile is verified for its supported operations" if profile.verified else "profile is not verified; validation and planning remain allowed",
                required=False,
                warning=not profile.verified,
            ),
        ]
    )


def _parse_inputs(
    values: Sequence[str] | None,
    *,
    runtime_platform: str | None = None,
) -> dict[str, str]:
    result: dict[str, str] = {}
    for raw in values or ():
        if "=" not in raw:
            raise UsageError(f"invalid --input {raw!r}; expected NAME=PATH")
        name, raw_path = raw.split("=", 1)
        if INPUT_NAME_RE.fullmatch(name) is None:
            raise UsageError(f"invalid input name {name!r}")
        if not raw_path or "\x00" in raw_path:
            raise UsageError(f"invalid path for input {name!r}")
        if name in result:
            raise UsageError(f"duplicate --input name {name!r}")
        try:
            result[name] = normalize_request_input(raw_path, runtime_platform=runtime_platform)
        except (OSError, RuntimeError, ValueError) as exc:
            raise UsageError(f"cannot resolve path for input {name!r}: {exc}") from exc
    return result


def handle_doctor(args: argparse.Namespace) -> dict[str, Any]:
    checks = [
        _check(
            "runtime.python",
            sys.version_info >= (3, 11),
            "PYTHON_SUPPORTED" if sys.version_info >= (3, 11) else "PYTHON_TOO_OLD",
            f"Python {platform_module.python_version()} (requires 3.11+)",
            details={"version": platform_module.python_version(), "executable": sys.executable},
        ),
        _check(
            "runtime.platform",
            True,
            "PLATFORM_DETECTED",
            f"host={sys.platform}, architecture={platform_module.machine()}",
            details={"system": platform_module.system(), "release": platform_module.release()},
        ),
    ]
    data: dict[str, Any] = {
        "python_version": platform_module.python_version(),
        "python_executable": sys.executable,
        "system": platform_module.system(),
        "release": platform_module.release(),
        "machine": platform_module.machine(),
    }
    if args.profile:
        profile = load_profile(args.profile)
        _profile_identity_checks(checks, profile)
        data["profile"] = {
            "path": str(Path(args.profile).resolve(strict=False)),
            "profile_id": profile.profile_id,
            "verified": profile.verified,
        }
    ok = not any(check.required and check.status is CheckStatus.FAILED for check in checks)
    exit_code = ExitCode.SUCCESS if ok else ExitCode.PREFLIGHT_FAILED
    return _envelope("doctor", ok=ok, exit_code=exit_code, checks=checks, data=data)


def handle_profile_validate(args: argparse.Namespace) -> dict[str, Any]:
    profile = load_profile(args.profile)
    checks: list[CheckResult] = []
    _profile_identity_checks(checks, profile)
    return _envelope(
        "profile validate",
        ok=True,
        exit_code=ExitCode.SUCCESS,
        checks=checks,
        data=profile.to_dict(),
    )


def _build_request(args: argparse.Namespace) -> PackageRequest:
    profile = load_profile(args.profile)
    operation = Operation(args.operation)
    inputs = _parse_inputs(
        args.input,
        runtime_platform=profile.runtime.get("platform") if profile.runtime else None,
    )
    return PackageRequest(profile=profile, operation=operation, inputs=inputs)


def handle_preflight(args: argparse.Namespace) -> dict[str, Any]:
    request = _build_request(args)
    report = run_preflight(request)
    if report.ok:
        return _envelope(
            "preflight",
            ok=True,
            exit_code=ExitCode.SUCCESS,
            checks=report.checks,
            data={
                "profile_id": request.profile.profile_id,
                "operation": request.operation.value,
                "disk_free_bytes": report.disk_free_bytes,
                "tools_archive_sha256": report.tools_archive_sha256,
                "tool_sha256": report.tool_sha256,
            },
        )
    return _envelope(
        "preflight",
        ok=False,
        exit_code=ExitCode.PREFLIGHT_FAILED,
        checks=report.checks,
        errors=[{
            "code": "PREFLIGHT_FAILED",
            "message": "one or more required preflight checks failed",
            "details": {"failed_checks": report.failed_required_ids},
        }],
        data={"profile_id": request.profile.profile_id, "operation": request.operation.value},
    )


def handle_package_plan(args: argparse.Namespace) -> dict[str, Any]:
    request = _build_request(args)
    report = run_preflight(request)
    if not report.ok:
        return _envelope(
            "package plan",
            ok=False,
            exit_code=ExitCode.PREFLIGHT_FAILED,
            checks=report.checks,
            errors=[{
                "code": "PREFLIGHT_FAILED",
                "message": "planning stopped because required preflight checks failed",
                "details": {"failed_checks": report.failed_required_ids},
            }],
            data={"profile_id": request.profile.profile_id, "operation": request.operation.value},
        )
    plan = build_job_plan(request, report)
    return _envelope(
        "package plan",
        ok=True,
        exit_code=ExitCode.SUCCESS,
        checks=report.checks,
        data=plan.to_dict(),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = JsonArgumentParser(prog="otatool", description="OTAtool M1 validation and dry-run planner")
    subparsers = parser.add_subparsers(dest="command", required=True, parser_class=JsonArgumentParser)

    doctor = subparsers.add_parser("doctor", help="check runtime and optionally validate a profile")
    doctor.add_argument("--profile", metavar="PATH")
    doctor.set_defaults(handler=handle_doctor)

    profile = subparsers.add_parser("profile", help="profile operations")
    profile_sub = profile.add_subparsers(dest="profile_command", required=True, parser_class=JsonArgumentParser)
    validate = profile_sub.add_parser("validate", help="strictly validate and normalize a profile")
    validate.add_argument("--profile", metavar="PATH", required=True)
    validate.set_defaults(handler=handle_profile_validate)

    def add_package_arguments(command: argparse.ArgumentParser) -> None:
        command.add_argument("--profile", metavar="PATH", required=True)
        command.add_argument(
            "--operation",
            required=True,
            choices=[operation.value for operation in Operation],
        )
        command.add_argument(
            "--input",
            action="append",
            default=[],
            metavar="NAME=PATH",
            help="package input; repeat for base_package and target_package",
        )

    preflight = subparsers.add_parser("preflight", help="run read-only readiness checks")
    add_package_arguments(preflight)
    preflight.set_defaults(handler=handle_preflight)

    package = subparsers.add_parser("package", help="package operations")
    package_sub = package.add_subparsers(dest="package_command", required=True, parser_class=JsonArgumentParser)
    plan = package_sub.add_parser("plan", help="show a complete dry-run job plan without side effects")
    add_package_arguments(plan)
    plan.set_defaults(handler=handle_package_plan)
    return parser


def _command_name(args: argparse.Namespace) -> str:
    if args.command == "profile" and getattr(args, "profile_command", None):
        return f"profile {args.profile_command}"
    if args.command == "package" and getattr(args, "package_command", None):
        return f"package {args.package_command}"
    return str(getattr(args, "command", "otatool"))


def _write_json(envelope: dict[str, Any], stream: TextIO) -> None:
    stream.write(json.dumps(envelope, ensure_ascii=False, indent=2) + "\n")


def main(
    argv: Sequence[str] | None = None,
    *,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    del stderr  # Errors are structured on stdout; stderr remains available to callers.
    out = stdout or sys.stdout
    parser = build_parser()
    command = "otatool"
    try:
        args = parser.parse_args(argv)
        command = _command_name(args)
        envelope = args.handler(args)
    except OtaToolError as exc:
        issues = getattr(exc, "issues", None)
        if issues:
            errors = [
                {
                    "code": issue.get("code", exc.code),
                    "message": issue.get("message", exc.message),
                    "field": issue.get("field", "$"),
                }
                for issue in issues
            ]
        else:
            error: dict[str, Any] = {"code": exc.code, "message": exc.message}
            if exc.details:
                error["details"] = exc.details
            errors = [error]
        envelope = _envelope(command, ok=False, exit_code=int(exc.exit_code), errors=errors)
    except Exception as exc:  # pragma: no cover - defensive top-level boundary
        internal = InternalError(f"unexpected internal error: {type(exc).__name__}: {exc}")
        envelope = _envelope(
            command,
            ok=False,
            exit_code=int(internal.exit_code),
            errors=[{"code": internal.code, "message": internal.message}],
        )
    _write_json(envelope, out)
    return int(envelope["exit_code"])


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
