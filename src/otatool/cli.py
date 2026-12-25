"""JSON-only command line interface for OTAtool M1."""

from __future__ import annotations

import argparse
import getpass
import json
import math
import os
import platform as platform_module
import re
import stat as stat_module
import sys
from pathlib import Path
from typing import Any, Callable, Sequence, TextIO

from .errors import (
    ConfirmationRequiredError,
    ExitCode,
    InternalError,
    OtaToolError,
    OutDirUnverifiedError,
    PolicyViolationError,
    UsageError,
)
from .gates import ExecutionConfirmation, ExecutionGate
from .job_models import CleanupStatus, JobState
from .job_store import JobStore
from .models import (
    CheckResult,
    CheckStatus,
    Operation,
    PackageRequest,
)
from .planner import build_job_plan
from .preflight import hash_file, normalize_request_input, run_preflight
from .profile import (
    is_within,
    load_profile,
    resolve_profile_for_output,
    runtime_authorized_root,
)
from .real_execution import RealExecutionDependencies, RealPackageExecutor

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
    runtime_platform = profile.runtime.get("platform") if profile.runtime else None
    inputs = _parse_inputs(
        args.input,
        runtime_platform=runtime_platform,
    )
    requested_output_dir = getattr(args, "output_dir", None)
    output_dir: str | None = None
    if requested_output_dir:
        if profile.out_dir is not None:
            raise UsageError("--output-dir is only valid when profile out_dir is null/unresolved")
        try:
            output_dir = normalize_request_input(
                requested_output_dir,
                runtime_platform=runtime_platform,
            )
        except (OSError, RuntimeError, ValueError) as exc:
            raise UsageError(f"cannot resolve --output-dir: {exc}") from exc
    return PackageRequest(
        profile=profile,
        operation=operation,
        inputs=inputs,
        output_dir=output_dir,
    )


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


def _positive_timeout(value: float) -> float:
    if not math.isfinite(value) or value <= 0:
        raise UsageError("--timeout-seconds must be positive and finite")
    return value


def _write_human(stream: TextIO, message: str) -> None:
    stream.write(message.rstrip("\n") + "\n")
    stream.flush()


def _real_jobs_paths(profile: Any, raw_jobs_dir: str, output_dir: str) -> tuple[Path, Path]:
    if not isinstance(raw_jobs_dir, str) or not raw_jobs_dir or "\x00" in raw_jobs_dir:
        raise UsageError("--jobs-dir must be a non-empty path")
    runtime_platform = profile.runtime.get("platform") if profile.runtime else None
    try:
        jobs_text = normalize_request_input(raw_jobs_dir, runtime_platform=runtime_platform)
    except (OSError, RuntimeError, ValueError) as exc:
        raise UsageError(f"cannot resolve --jobs-dir: {exc}") from exc
    authorized_root = runtime_authorized_root(profile)
    if authorized_root is None or not is_within(jobs_text, authorized_root):
        raise PolicyViolationError("jobs_dir must be strictly inside runtime.authorized_root")
    protected_paths: list[tuple[str, str]] = [
        ("key_dir", profile.key_dir),
        ("toolchain.tools_dir", profile.toolchain.tools_dir),
        ("source_project", profile.source_project),
        ("output_dir", output_dir),
    ]
    evidence_job_root = profile.evidence.get("evidence_job_root")
    if isinstance(evidence_job_root, str):
        protected_paths.append(("evidence_job_root", evidence_job_root))
    immutable_roots = profile.evidence.get("immutable_evidence_job_roots")
    if isinstance(immutable_roots, list):
        protected_paths.extend(
            (f"immutable_evidence_job_roots[{index}]", root)
            for index, root in enumerate(immutable_roots)
            if isinstance(root, str)
        )
    for label, protected in protected_paths:
        if is_within(jobs_text, protected, allow_equal=True) or is_within(
            protected, jobs_text, allow_equal=True
        ):
            raise PolicyViolationError(f"jobs_dir must not overlap {label}")

    jobs_path = Path(jobs_text)
    if os.path.lexists(str(jobs_path)):
        try:
            info = os.lstat(str(jobs_path))
        except OSError as exc:
            raise PolicyViolationError(f"jobs_dir cannot be inspected: {type(exc).__name__}") from exc
        if stat_module.S_ISLNK(info.st_mode) or not stat_module.S_ISDIR(info.st_mode):
            raise PolicyViolationError("jobs_dir must be a regular non-symlink directory")
        if os.name == "posix" and stat_module.S_IMODE(info.st_mode) & 0o077:
            raise PolicyViolationError("existing jobs_dir must not be group/world accessible")
    else:
        parent = jobs_path.parent
        if not parent.is_dir():
            raise PolicyViolationError("jobs_dir parent must exist before real execution")

    cache_path = jobs_path.parent / "cache"
    cache_text = str(cache_path.resolve(strict=False))
    if not is_within(cache_text, authorized_root, allow_equal=True):
        raise PolicyViolationError("toolchain cache must stay inside runtime.authorized_root")
    for label, protected in protected_paths:
        if is_within(cache_text, protected, allow_equal=True) or is_within(
            protected, cache_text, allow_equal=True
        ):
            raise PolicyViolationError(f"toolchain cache must not overlap {label}")
    if os.path.lexists(str(cache_path)):
        try:
            cache_info = os.lstat(str(cache_path))
        except OSError as exc:
            raise PolicyViolationError(f"toolchain cache cannot be inspected: {type(exc).__name__}") from exc
        if stat_module.S_ISLNK(cache_info.st_mode) or not stat_module.S_ISDIR(cache_info.st_mode):
            raise PolicyViolationError("toolchain cache must be a regular non-symlink directory")
    return jobs_path, cache_path


def _read_wipe_confirmation(
    args: argparse.Namespace,
    profile: Any,
    operation: Operation,
) -> ExecutionConfirmation | None:
    if operation is not Operation.DOWNGRADE_WIPE:
        if getattr(args, "wipe_confirmation_stdin", False):
            raise UsageError("--wipe-confirmation-stdin is only valid for downgrade_wipe")
        return None
    input_stream = getattr(args, "_stdin", None) or sys.stdin
    error_stream = getattr(args, "_stderr", None) or sys.stderr
    if getattr(args, "wipe_confirmation_stdin", False):
        line = input_stream.readline(4097)
        if len(line) > 4096 or "\x00" in line:
            raise ConfirmationRequiredError("downgrade_wipe")
        token = line.rstrip("\r\n")
        method = "controlled-stdin"
    else:
        is_tty = getattr(input_stream, "isatty", lambda: False)
        if not is_tty():
            raise PolicyViolationError(
                "downgrade_wipe requires a hidden interactive TTY or --wipe-confirmation-stdin"
            )
        try:
            token = getpass.getpass(
                "Enter explicit wipe second-confirmation token (hidden): ",
                stream=error_stream,
            )
        except (EOFError, KeyboardInterrupt) as exc:
            raise ConfirmationRequiredError("downgrade_wipe") from exc
        method = "hidden-interactive"
    confirmation = ExecutionConfirmation(token=token, method=method)
    # Validate before importing a toolchain or creating cache/job/output paths.
    ExecutionGate.confirmation_record(profile, operation, confirmation)
    return confirmation


def _run_checks(manifest: Any) -> list[CheckResult]:
    succeeded = manifest.state is JobState.SUCCEEDED
    cleanup_ok = manifest.cleanup.status is CleanupStatus.COMPLETE
    output_ok = succeeded and bool(manifest.output_hashes) and Path(manifest.output_path).is_file()
    return [
        _check(
            "job.final_state",
            succeeded,
            "JOB_SUCCEEDED" if succeeded else "JOB_NOT_SUCCEEDED",
            f"job final state is {manifest.state.value}",
            details={"state": manifest.state.value, "exit_code": manifest.exit_code},
        ),
        _check(
            "job.cleanup",
            cleanup_ok,
            "JOB_CLEANUP_COMPLETE" if cleanup_ok else "JOB_CLEANUP_INCOMPLETE",
            f"cleanup status is {manifest.cleanup.status.value}",
            details=manifest.cleanup.to_dict(),
        ),
        _check(
            "job.output",
            output_ok,
            "JOB_OUTPUT_PUBLISHED" if output_ok else "JOB_OUTPUT_MISSING",
            "published output exists and is registered in the manifest"
            if output_ok
            else "no verified output was published",
            details={"output_path": manifest.output_path, "output_hashes": manifest.output_hashes},
        ),
    ]


def handle_package_run(args: argparse.Namespace) -> dict[str, Any]:
    stderr = getattr(args, "_stderr", None) or sys.stderr
    dependencies = getattr(args, "_execution_dependencies", None) or RealExecutionDependencies()
    request = _build_request(args)
    profile = request.profile
    operation = request.operation
    timeout_seconds = _positive_timeout(args.timeout_seconds)
    ExecutionGate.require_verified(profile)
    ExecutionGate.require_operation_allowed(profile, operation)
    if (
        profile.schema_version != 2
        or profile.toolchain.source_kind != "prebuilt_directory"
        or (profile.signature_verifier is None and profile.profile_id != "a16-kubi-t817")
    ):
        raise PolicyViolationError(
            "package run requires verified schema v2 prebuilt_directory profile with signature verifier contract"
        )
    if request.output_dir is None:
        raise OutDirUnverifiedError("package run requires a fresh authorized --output-dir")
    try:
        effective_profile = resolve_profile_for_output(profile, request.output_dir)
    except ValueError as exc:
        raise OutDirUnverifiedError(
            str(exc),
            details={
                "requested_output_dir": request.output_dir,
                "profile_out_dir": profile.out_dir,
                "authorized_root": runtime_authorized_root(profile),
            },
        ) from exc
    effective_output_dir = str(effective_profile.out_dir)
    if os.path.lexists(effective_output_dir):
        raise OutDirUnverifiedError(
            "package run output_dir must be new and must not already exist",
            details={"output_dir": effective_output_dir},
        )
    jobs_dir, cache_dir = _real_jobs_paths(profile, args.jobs_dir, effective_output_dir)

    report = run_preflight(request, probe=dependencies.probe)
    if not report.ok:
        return _envelope(
            "package run",
            ok=False,
            exit_code=ExitCode.PREFLIGHT_FAILED,
            checks=report.checks,
            errors=[
                {
                    "code": "PREFLIGHT_FAILED",
                    "message": "real execution stopped before side effects because required preflight checks failed",
                    "details": {"failed_checks": report.failed_required_ids},
                }
            ],
            data={
                "profile_id": profile.profile_id,
                "operation": operation.value,
                "jobs_dir": str(jobs_dir),
                "output_dir": effective_output_dir,
            },
        )
    plan = build_job_plan(request, report)
    confirmation = _read_wipe_confirmation(args, profile, operation)
    _write_human(
        stderr,
        f"OTAtool real run: profile={profile.profile_id} operation={operation.value} "
        f"jobs_dir={jobs_dir} output_dir={effective_output_dir}",
    )
    _write_human(
        stderr,
        f"preflight=OK checks={len(report.checks)} destructive={plan.destructive} "
        f"timeout_seconds={timeout_seconds}",
    )

    factory = getattr(args, "_execution_factory", None) or RealPackageExecutor.from_profile
    executor = factory(
        profile=profile,
        jobs_root=jobs_dir,
        dependencies=dependencies,
        cache_root=cache_dir,
    )
    manifest = executor.execute(
        request,
        confirmation=confirmation,
        timeout_seconds=timeout_seconds,
        job_id=args.job_id,
        cancel_event=getattr(args, "_cancel_event", None),
    )
    confirmation = None

    run_checks = _run_checks(manifest)
    ok = manifest.state is JobState.SUCCEEDED
    exit_code = int(manifest.exit_code) if manifest.exit_code is not None else int(ExitCode.INTERNAL_ERROR)
    job_dir = Path(getattr(executor, "jobs_root", jobs_dir)) / manifest.job_id
    validation_path = job_dir / "evidence" / "real-ota-validation.json"
    validation_sha256 = hash_file(validation_path) if validation_path.is_file() else None
    logs = {
        "stdout": str(job_dir / "logs" / "stdout.log"),
        "stderr": str(job_dir / "logs" / "stderr.log"),
    }
    provenance_getter = getattr(executor, "provenance_summary", None)
    provenance = provenance_getter() if callable(provenance_getter) else {}
    summary = {
        "state": manifest.state.value,
        "exit_code": exit_code,
        "job_id": manifest.job_id,
        "operation": manifest.operation,
        "profile_id": manifest.profile_id,
        "output_path": manifest.output_path,
        "output_hashes": dict(manifest.output_hashes),
        "output_size_bytes": manifest.output_size_bytes,
        "duration_ms": manifest.duration_ms,
        "process_returncode": manifest.process_returncode,
        "cleanup": manifest.cleanup.to_dict(),
        "logs": logs,
        "validation_evidence": {
            "path": str(validation_path),
            "sha256": validation_sha256,
        },
        "provenance": provenance,
    }
    _write_human(
        stderr,
        f"result state={manifest.state.value} exit_code={exit_code} "
        f"cleanup={manifest.cleanup.status.value} job_id={manifest.job_id}",
    )
    if ok:
        published_hash = next(iter(manifest.output_hashes.values()), None)
        _write_human(
            stderr,
            f"output={manifest.output_path} bytes={manifest.output_size_bytes} sha256={published_hash}",
        )
        return _envelope(
            "package run",
            ok=True,
            exit_code=ExitCode.SUCCESS,
            checks=[*report.checks, *run_checks],
            data={"manifest": manifest.to_dict(), "summary": summary},
        )
    failure_code = manifest.failure_code or "JOB_NOT_SUCCEEDED"
    failure_message = manifest.failure_message or f"job finished in {manifest.state.value}"
    _write_human(stderr, f"failure_code={failure_code} failure_message={failure_message}")
    return _envelope(
        "package run",
        ok=False,
        exit_code=exit_code,
        checks=[*report.checks, *run_checks],
        errors=[
            {
                "code": failure_code,
                "message": failure_message,
                "details": {"job_id": manifest.job_id, "state": manifest.state.value},
            }
        ],
        data={"manifest": manifest.to_dict(), "summary": summary},
    )


def _positive_stale_after(value: float) -> float:
    if not math.isfinite(value) or value <= 0:
        raise UsageError("--stale-after-seconds must be positive and finite")
    return value


def handle_job_list(args: argparse.Namespace) -> dict[str, Any]:
    stale_after = _positive_stale_after(args.stale_after_seconds)
    store = JobStore(args.jobs_dir)
    records = store.list_jobs(stale_after_seconds=stale_after)
    return _envelope(
        "job list",
        ok=True,
        exit_code=ExitCode.SUCCESS,
        data={"jobs_dir": str(store.root), "jobs": [record.to_dict() for record in records]},
    )


def handle_job_show(args: argparse.Namespace) -> dict[str, Any]:
    stale_after = _positive_stale_after(args.stale_after_seconds)
    store = JobStore(args.jobs_dir)
    manifest = store.load(args.job_id)
    stale = store.detect_stale(manifest=manifest, stale_after_seconds=stale_after)
    return _envelope(
        "job show",
        ok=True,
        exit_code=ExitCode.SUCCESS,
        checks=(),
        data={"manifest": manifest.to_dict(), "stale": stale.to_dict()},
    )


def handle_job_cancel(args: argparse.Namespace) -> dict[str, Any]:
    store = JobStore(args.jobs_dir)
    data = store.request_cancel(args.job_id)
    return _envelope("job cancel", ok=True, exit_code=ExitCode.SUCCESS, checks=(), data=data)


def handle_job_clean(args: argparse.Namespace) -> dict[str, Any]:
    stale_after = _positive_stale_after(args.stale_after_seconds)
    store = JobStore(args.jobs_dir)
    result = store.clean(args.job_id, stale_after_seconds=stale_after)
    return _envelope("job clean", ok=True, exit_code=ExitCode.SUCCESS, checks=(), data=result.to_dict())


def build_parser() -> argparse.ArgumentParser:
    parser = JsonArgumentParser(prog="otatool", description="OTAtool profiles, planning and controlled M2 jobs")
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
        command.add_argument(
            "--output-dir",
            metavar="PATH",
            help="fresh authorized output directory for a v2 profile whose reusable out_dir is unverified/null",
        )

    preflight = subparsers.add_parser("preflight", help="run read-only readiness checks")
    add_package_arguments(preflight)
    preflight.set_defaults(handler=handle_preflight)

    package = subparsers.add_parser("package", help="package operations")
    package_sub = package.add_subparsers(dest="package_command", required=True, parser_class=JsonArgumentParser)
    plan = package_sub.add_parser("plan", help="show a complete dry-run job plan without side effects")
    add_package_arguments(plan)
    plan.set_defaults(handler=handle_package_plan)

    run = package_sub.add_parser(
        "run",
        help="execute one verified operation through gated real M3 adapters",
    )
    add_package_arguments(run)
    run.add_argument("--jobs-dir", metavar="PATH", required=True)
    run.add_argument("--job-id", metavar="ID")
    run.add_argument("--timeout-seconds", type=float, default=1200.0)
    run.add_argument(
        "--wipe-confirmation-stdin",
        action="store_true",
        help="read exactly one hidden confirmation line from stdin; valid only for downgrade_wipe",
    )
    run.set_defaults(handler=handle_package_run)

    job = subparsers.add_parser("job", help="inspect, cancel or clean isolated job directories")
    job_sub = job.add_subparsers(dest="job_command", required=True, parser_class=JsonArgumentParser)

    job_list = job_sub.add_parser("list", help="list job manifests and stale markers")
    job_list.add_argument("--jobs-dir", metavar="PATH", required=True)
    job_list.add_argument("--stale-after-seconds", type=float, default=86400.0)
    job_list.set_defaults(handler=handle_job_list)

    job_show = job_sub.add_parser("show", help="show one manifest and stale status")
    job_show.add_argument("--jobs-dir", metavar="PATH", required=True)
    job_show.add_argument("--job-id", required=True)
    job_show.add_argument("--stale-after-seconds", type=float, default=86400.0)
    job_show.set_defaults(handler=handle_job_show)

    job_cancel = job_sub.add_parser("cancel", help="write a cancel-request marker for an active job")
    job_cancel.add_argument("--jobs-dir", metavar="PATH", required=True)
    job_cancel.add_argument("--job-id", required=True)
    job_cancel.set_defaults(handler=handle_job_cancel)

    job_clean = job_sub.add_parser("clean", help="clean transient workspace of a terminal or stale job")
    job_clean.add_argument("--jobs-dir", metavar="PATH", required=True)
    job_clean.add_argument("--job-id", required=True)
    job_clean.add_argument("--stale-after-seconds", type=float, default=86400.0)
    job_clean.set_defaults(handler=handle_job_clean)
    return parser


def _command_name(args: argparse.Namespace) -> str:
    if args.command == "profile" and getattr(args, "profile_command", None):
        return f"profile {args.profile_command}"
    if args.command == "package" and getattr(args, "package_command", None):
        return f"package {args.package_command}"
    if args.command == "job" and getattr(args, "job_command", None):
        return f"job {args.job_command}"
    return str(getattr(args, "command", "otatool"))


def _write_json(envelope: dict[str, Any], stream: TextIO) -> None:
    stream.write(json.dumps(envelope, ensure_ascii=False, indent=2) + "\n")


def main(
    argv: Sequence[str] | None = None,
    *,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    stdin: TextIO | None = None,
    execution_dependencies: RealExecutionDependencies | None = None,
    execution_factory: Callable[..., Any] | None = None,
    cancel_event: Any | None = None,
) -> int:
    out = stdout or sys.stdout
    err = stderr or sys.stderr
    input_stream = stdin or sys.stdin
    parser = build_parser()
    command = "otatool"
    try:
        args = parser.parse_args(argv)
        args._stderr = err
        args._stdin = input_stream
        args._execution_dependencies = execution_dependencies
        args._execution_factory = execution_factory
        args._cancel_event = cancel_event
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
