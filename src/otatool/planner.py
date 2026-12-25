"""Pure dry-run planner. It never creates directories, files or processes."""

from __future__ import annotations

import ntpath
import posixpath

from .errors import PlanningError, PreflightFailedError
from .models import (
    OPERATION_INPUTS,
    InputFingerprint,
    JobPlan,
    Operation,
    PackageRequest,
    PreflightReport,
    ProjectProfile,
)
from .preflight import Probe, run_preflight
from .profile import is_within, path_flavor, resolve_profile_for_output

PLAN_SCHEMA_VERSION = 1


def _join_key_prefix(key_dir: str, key_prefix: str) -> str:
    if path_flavor(key_dir) == "windows":
        return ntpath.join(key_dir, key_prefix)
    return posixpath.join(key_dir, key_prefix)


def build_fixed_argv(
    profile: ProjectProfile,
    operation: Operation,
    fingerprints: dict[str, InputFingerprint],
) -> tuple[str, ...]:
    """Build only the four reviewed argv shapes; no free-form flags are accepted."""

    if operation not in profile.supported_operations or operation not in profile.toolchain.outputs:
        raise PlanningError(f"operation {operation.value} is not supported by profile {profile.profile_id}")
    try:
        output_path = profile.toolchain.outputs[operation]
        key_prefix_path = _join_key_prefix(profile.key_dir, profile.toolchain.key_prefix)
        common = [
            profile.toolchain.executable.path,
            "-p",
            profile.soc,
            "-k",
            key_prefix_path,
        ]
        if operation is Operation.FULL:
            target = fingerprints["target_package"].path
            return tuple([*common, "-t", target, output_path])
        if operation is Operation.UPGRADE_DELTA:
            base = fingerprints["base_package"].path
            target = fingerprints["target_package"].path
            return tuple([*common, "-b", base, "-t", target, output_path])
        if operation is Operation.DOWNGRADE_WIPE:
            newer = fingerprints["base_package"].path
            older = fingerprints["target_package"].path
            return tuple([*common, "-d", "-b", newer, "-t", older, output_path])
        if operation is Operation.DOWNGRADE_KEEP:
            newer = fingerprints["base_package"].path
            older = fingerprints["target_package"].path
            return tuple([*common, "-o", "-b", newer, "-t", older, output_path])
    except KeyError as exc:
        raise PlanningError(f"missing preflight fingerprint for {exc.args[0]}") from exc
    raise PlanningError(f"unsupported operation: {operation}")


def _path_marker(path: str) -> str:
    return path.casefold() if path_flavor(path) == "windows" else path


def _directory_chain(directory: str, root: str) -> list[str]:
    """Return directory and parents strictly below root, nearest to root first."""

    result: list[str] = []
    flavor = path_flavor(directory)
    module = ntpath if flavor == "windows" else posixpath
    current = directory.rstrip("/\\")
    root_marker = _path_marker(root)
    while True:
        if _path_marker(current) == root_marker:
            break
        if not is_within(current, root, allow_equal=True):
            break
        result.append(current)
        parent = module.dirname(current.rstrip("/\\"))
        if parent == current:
            break
        current = parent
    result.reverse()
    return result


def _planned_write_dirs(
    profile: ProjectProfile,
    operation: Operation,
) -> tuple[str, ...]:
    candidates: list[str] = [profile.out_dir]
    candidates.extend(profile.toolchain.write_dirs)
    candidates.extend(_directory_chain(profile.toolchain.cwd, profile.out_dir))
    output_path = profile.toolchain.outputs[operation]
    flavor = path_flavor(output_path)
    module = ntpath if flavor == "windows" else posixpath
    candidates.extend(_directory_chain(module.dirname(output_path.rstrip("/\\")), profile.out_dir))

    result: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        marker = _path_marker(candidate)
        if marker in seen:
            continue
        seen.add(marker)
        result.append(candidate)
    return tuple(result)


def build_job_plan(request: PackageRequest, report: PreflightReport) -> JobPlan:
    if not report.ok:
        raise PreflightFailedError(report.failed_required_ids)
    try:
        profile = resolve_profile_for_output(request.profile, request.output_dir)
    except ValueError as exc:
        raise PlanningError(str(exc)) from exc
    operation = request.operation
    argv = build_fixed_argv(profile, operation, report.input_fingerprints)
    ordered_fingerprints = tuple(
        report.input_fingerprints[name]
        for name in OPERATION_INPUTS[operation]
        if name in report.input_fingerprints
    )
    return JobPlan(
        plan_version=PLAN_SCHEMA_VERSION,
        profile_schema_version=profile.schema_version,
        profile_id=profile.profile_id,
        operation=operation,
        toolchain_version=profile.toolchain.toolchain_version,
        toolchain_source_kind=profile.toolchain.source_kind,
        argv=argv,
        cwd=profile.toolchain.cwd,
        inputs=ordered_fingerprints,
        output_path=profile.toolchain.outputs[operation],
        write_dirs=_planned_write_dirs(profile, operation),
        tools_archive=profile.tools_archive,
        tools_archive_sha256=report.tools_archive_sha256,
        tool_path=profile.toolchain.executable.path,
        tool_sha256=report.tool_sha256,
        jobs=profile.jobs,
        destructive=operation is Operation.DOWNGRADE_WIPE,
        warnings=tuple(report.warnings),
    )


def plan_package(
    request: PackageRequest,
    *,
    probe: Probe | None = None,
) -> tuple[JobPlan, PreflightReport]:
    report = run_preflight(request, probe=probe)
    if not report.ok:
        raise PreflightFailedError(report.failed_required_ids)
    return build_job_plan(request, report), report
