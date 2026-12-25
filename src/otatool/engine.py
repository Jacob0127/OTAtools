"""M2 job engine using injected fake/M2 adapters; no real signing implementation."""

from __future__ import annotations

import math
import os
import threading
from datetime import datetime
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Callable

from .artifacts import StagedArtifactPublisher, StagedArtifactValidator
from .errors import (
    ArtifactValidationError,
    OtaToolError,
    OutDirUnverifiedError,
    PolicyViolationError,
    RuntimeAdapterError,
)
from .gates import ExecutionConfirmation, ExecutionGate
from .job_models import (
    CleanupRecord,
    CleanupStatus,
    JobManifest,
    JobState,
    utc_now,
)
from .job_store import JobStore, cleanup_transient_entries
from .models import JobPlan, Operation, PackageRequest
from .planner import build_job_plan
from .preflight import Probe, run_preflight
from .profile import is_within, path_flavor, resolve_profile_for_output
from .runner import ExecutionResult, ProcessSpec, RunStatus
from .toolchain import ContentAddressedToolchainStore, ToolchainSnapshot


def build_runtime_argv(
    plan: JobPlan,
    *,
    materialized_executable: str,
    overlay_key_prefix: str,
    staged_output: str,
) -> tuple[str, ...]:
    """Relocate a fixed four-operation plan to job-private paths without changing its shape."""

    argv = list(plan.argv)
    expected_lengths = {
        Operation.FULL: 8,
        Operation.UPGRADE_DELTA: 10,
        Operation.DOWNGRADE_WIPE: 11,
        Operation.DOWNGRADE_KEEP: 11,
    }
    if len(argv) != expected_lengths.get(plan.operation) or argv[1] != "-p" or argv[3] != "-k":
        raise PolicyViolationError("plan argv does not match the fixed OTAtool protocol shape")
    if plan.operation is Operation.FULL:
        if argv[5] != "-t" or argv[7] != plan.output_path:
            raise PolicyViolationError("full argv does not match the fixed protocol")
    elif plan.operation is Operation.UPGRADE_DELTA:
        if argv[5] != "-b" or argv[7] != "-t" or argv[9] != plan.output_path:
            raise PolicyViolationError("upgrade_delta argv does not match the fixed protocol")
    else:
        expected_flag = "-d" if plan.operation is Operation.DOWNGRADE_WIPE else "-o"
        if (
            argv[5] != expected_flag
            or argv[6] != "-b"
            or argv[8] != "-t"
            or argv[10] != plan.output_path
        ):
            raise PolicyViolationError("downgrade argv does not match the fixed protocol")
    if not materialized_executable or not overlay_key_prefix or not staged_output:
        raise PolicyViolationError("runtime paths must be non-empty")
    argv[0] = materialized_executable
    argv[4] = overlay_key_prefix
    argv[-1] = staged_output
    return tuple(argv)


class JobEngine:
    """Executes a verified plan with injected M2 adapters and always attempts cleanup."""

    def __init__(
        self,
        *,
        jobs_root: str | os.PathLike[str],
        toolchain_store: ContentAddressedToolchainStore,
        key_injector: Any,
        runner: Any,
        validator: StagedArtifactValidator,
        publisher: StagedArtifactPublisher,
        clock: Callable[[], datetime] = utc_now,
        hostname: str | None = None,
    ) -> None:
        self.store = JobStore(jobs_root, clock=clock, hostname=hostname)
        self.toolchain_store = toolchain_store
        self.key_injector = key_injector
        self.runner = runner
        self.validator = validator
        self.publisher = publisher

    def _cancelled(self, job_id: str, cancel_event: threading.Event | None) -> bool:
        if cancel_event is not None and cancel_event.is_set():
            return True
        return os.path.exists(str(self.store.cancel_marker_path(job_id)))

    def _cleanup_workspace(
        self,
        job_id: str,
        *,
        overlay_root: Path,
        injection_attempted: bool,
    ) -> CleanupRecord:
        errors: list[str] = []
        if injection_attempted:
            try:
                self.key_injector.cleanup(overlay_root)
            except Exception as exc:
                errors.append(f"key injector cleanup: {type(exc).__name__}: {exc}")
        removed, cleanup_errors = cleanup_transient_entries(self.store.job_directory(job_id))
        errors.extend(cleanup_errors)
        for name in ("toolchain", "private", "work", "staging", "verifier", "cancel.requested"):
            if os.path.lexists(str(self.store.job_directory(job_id) / name)):
                errors.append(f"transient entry remains: {name}")
        return CleanupRecord(
            status=CleanupStatus.FAILED if errors else CleanupStatus.COMPLETE,
            updated_at=self.store.now_iso(),
            paths_removed=removed,
            error="; ".join(errors) if errors else None,
        )

    def execute(
        self,
        request: PackageRequest,
        snapshot: ToolchainSnapshot,
        *,
        confirmation: ExecutionConfirmation | None = None,
        timeout_seconds: float | None = None,
        cancel_event: threading.Event | None = None,
        job_id: str | None = None,
        probe: Probe | None = None,
    ) -> JobManifest:
        profile = request.profile
        if timeout_seconds is not None:
            if (
                isinstance(timeout_seconds, bool)
                or not isinstance(timeout_seconds, (int, float))
                or not math.isfinite(timeout_seconds)
                or timeout_seconds <= 0
            ):
                raise PolicyViolationError("timeout_seconds must be a positive finite number or None")

        ExecutionGate.require_verified(profile)
        ExecutionGate.require_operation_allowed(profile, request.operation)
        try:
            effective_profile = resolve_profile_for_output(profile, request.output_dir)
        except ValueError as exc:
            raise OutDirUnverifiedError(
                str(exc),
                details={
                    "requested_output_dir": request.output_dir,
                    "profile_out_dir": profile.out_dir,
                    "authorized_root": profile.runtime.get("authorized_root"),
                },
            ) from exc

        record = ExecutionGate.confirmation_record(
            profile,
            request.operation,
            confirmation,
            now=self.store.now(),
        )
        manifest = self.store.create_job(
            request,
            effective_profile,
            snapshot,
            record,
            output_path=effective_profile.toolchain.outputs.get(request.operation, ""),
            timeout_seconds=timeout_seconds,
            job_id=job_id,
        )
        job = manifest.job_id
        job_dir = self.store.job_directory(job)
        overlay_root = job_dir / "private" / "overlay"
        injection_attempted = False
        current_state = JobState.CREATED

        def error_text(exc: BaseException) -> str:
            return (type(exc).__name__ + ": " + str(exc))[:1200]

        def reraise_if_interrupt(exc: BaseException) -> None:
            if not isinstance(exc, Exception):
                raise exc

        def finalize(
            requested_state: JobState,
            exit_code: int,
            *,
            failure_code: str | None = None,
            failure_message: str | None = None,
            updates: dict[str, Any] | None = None,
        ) -> JobManifest:
            cleanup = self._cleanup_workspace(
                job,
                overlay_root=overlay_root,
                injection_attempted=injection_attempted,
            )
            final_updates = dict(updates or {})
            final_updates["cleanup"] = cleanup
            if cleanup.status is not CleanupStatus.COMPLETE:
                original = failure_message or f"requested={requested_state.value}"
                requested_state = JobState.FAILED
                exit_code = 14
                failure_code = "CLEANUP_FAILED"
                failure_message = f"cleanup failed: {cleanup.error}; original: {original}"
            final_updates["exit_code"] = exit_code
            final_updates["failure_code"] = failure_code
            final_updates["failure_message"] = failure_message
            return self.store.transition(
                job,
                requested_state,
                expected_from=current_state,
                updates=final_updates,
            )

        manifest = self.store.transition(
            job,
            JobState.PREFLIGHT,
            expected_from=JobState.CREATED,
            updates={"started_at": self.store.now_iso()},
        )
        current_state = JobState.PREFLIGHT

        if self._cancelled(job, cancel_event):
            return finalize(
                JobState.CANCELLED,
                int(10),
                failure_code="JOB_CANCELLED",
                failure_message="cancelled before preflight",
            )

        try:
            report = run_preflight(request, probe=probe)
        except BaseException as exc:
            failed = finalize(
                JobState.FAILED,
                int(70),
                failure_code="PREFLIGHT_ERROR",
                failure_message=error_text(exc),
            )
            reraise_if_interrupt(exc)
            return failed
        if not report.ok:
            return finalize(
                JobState.FAILED,
                int(5),
                failure_code="PREFLIGHT_FAILED",
                failure_message="failed checks: " + ", ".join(report.failed_required_ids),
            )
        try:
            plan = build_job_plan(request, report)
            ExecutionGate.validate_plan(plan)
            self.store.save_plan(job, plan)
            self.toolchain_store.verify(snapshot)
        except OtaToolError as exc:
            return finalize(
                JobState.FAILED,
                int(exc.exit_code),
                failure_code=exc.code,
                failure_message=exc.message,
            )
        except BaseException as exc:
            failed = finalize(
                JobState.FAILED,
                int(70),
                failure_code="PREPARATION_ERROR",
                failure_message=error_text(exc),
            )
            reraise_if_interrupt(exc)
            return failed
        manifest = self.store.update(
            job,
            {
                "input_hashes": plan.to_dict()["input_hashes"],
                "output_path": plan.output_path,
            },
        )

        if self._cancelled(job, cancel_event):
            return finalize(
                JobState.CANCELLED,
                int(10),
                failure_code="JOB_CANCELLED",
                failure_message="cancelled before preparation",
            )

        manifest = self.store.transition(
            job,
            JobState.PREPARING,
            expected_from=JobState.PREFLIGHT,
        )
        current_state = JobState.PREPARING

        try:
            for directory in (
                job_dir / "logs",
                job_dir / "work",
                job_dir / "private",
                job_dir / "staging",
            ):
                directory.mkdir(mode=0o700, parents=False, exist_ok=True)
                if os.name != "nt":
                    os.chmod(str(directory), 0o700)
            materialized = self.toolchain_store.materialize(
                snapshot,
                job_dir / "toolchain",
            )
            injection_attempted = True
            injection = self.key_injector.inject(plan, overlay_root)
            staged_output = job_dir / "staging" / Path(plan.output_path).name
            runtime_argv = build_runtime_argv(
                plan,
                materialized_executable=materialized.executable_path,
                overlay_key_prefix=injection.key_prefix_path,
                staged_output=str(staged_output),
            )
            work_dir = job_dir / "work"
            runtime_cwd = work_dir
            if (
                effective_profile.toolchain.source_kind == "prebuilt_directory"
                and is_within(
                    plan.cwd,
                    effective_profile.toolchain.tools_dir,
                    allow_equal=True,
                )
            ):
                if path_flavor(plan.cwd) == "windows":
                    relative_cwd = PureWindowsPath(plan.cwd).relative_to(
                        PureWindowsPath(effective_profile.toolchain.tools_dir)
                    )
                else:
                    relative_cwd = PurePosixPath(plan.cwd).relative_to(
                        PurePosixPath(effective_profile.toolchain.tools_dir)
                    )
                runtime_cwd = Path(materialized.root).joinpath(*relative_cwd.parts)
                if not runtime_cwd.is_dir():
                    raise RuntimeAdapterError(
                        "materialized prebuilt toolchain does not contain the required cwd"
                    )
            process_spec = ProcessSpec(
                argv=runtime_argv,
                cwd=str(runtime_cwd),
                allowed_cwd_roots=(str(job_dir),),
                env={
                    "OTATOOL_JOB_ID": job,
                    "OTATOOL_OPERATION": plan.operation.value,
                    "OTATOOL_STAGE_DIR": str(job_dir / "staging"),
                    "OTATOOL_WORK_DIR": str(work_dir),
                },
                timeout_seconds=timeout_seconds,
                cancel_event=cancel_event,
                cancel_file=str(self.store.cancel_marker_path(job)),
                stdout_log=str(job_dir / "logs" / "stdout.log"),
                stderr_log=str(job_dir / "logs" / "stderr.log"),
            )
            manifest = self.store.update(
                job,
                {
                    "signing_certificate_fingerprint": injection.certificate_fingerprint,
                    "runtime": {
                        "cwd": str(runtime_cwd),
                        "profile_plan_cwd": plan.cwd,
                        "work_dir": str(work_dir),
                        "staged_output_path": str(staged_output),
                        "tool_executable_path": materialized.executable_path,
                        "toolchain_root": materialized.root,
                        "key_injection": injection.to_manifest_dict(),
                    },
                },
            )
        except OtaToolError as exc:
            return finalize(
                JobState.FAILED,
                int(exc.exit_code),
                failure_code=exc.code,
                failure_message=exc.message,
            )
        except BaseException as exc:
            failed = finalize(
                JobState.FAILED,
                int(8),
                failure_code="PREPARATION_FAILED",
                failure_message=error_text(exc),
            )
            reraise_if_interrupt(exc)
            return failed

        if self._cancelled(job, cancel_event):
            return finalize(
                JobState.CANCELLED,
                int(10),
                failure_code="JOB_CANCELLED",
                failure_message="cancelled after preparation",
            )

        manifest = self.store.transition(
            job,
            JobState.RUNNING,
            expected_from=JobState.PREPARING,
        )
        current_state = JobState.RUNNING
        try:
            result = self.runner.run(process_spec)
        except BaseException as exc:
            failed = finalize(
                JobState.FAILED,
                int(8),
                failure_code="JOB_EXECUTION_FAILED",
                failure_message=error_text(exc),
            )
            reraise_if_interrupt(exc)
            return failed
        if result.status is RunStatus.FAILED:
            return finalize(
                JobState.FAILED,
                int(8),
                failure_code="JOB_EXECUTION_FAILED",
                failure_message=f"tool process exited with code {result.returncode}",
                updates={"process_returncode": result.returncode},
            )
        if result.status is RunStatus.TIMED_OUT:
            return finalize(
                JobState.FAILED,
                int(9),
                failure_code="JOB_TIMED_OUT",
                failure_message=f"tool process timed out after {timeout_seconds} seconds",
                updates={"process_returncode": result.returncode},
            )
        if result.status is RunStatus.CANCELLED:
            return finalize(
                JobState.CANCELLED,
                int(10),
                failure_code="JOB_CANCELLED",
                failure_message="tool process was cancelled",
                updates={"process_returncode": result.returncode},
            )
        if result.status is not RunStatus.SUCCEEDED:
            return finalize(
                JobState.FAILED,
                int(8),
                failure_code="JOB_EXECUTION_FAILED",
                failure_message=f"unexpected runner status: {result.status}",
                updates={"process_returncode": result.returncode},
            )

        manifest = self.store.transition(
            job,
            JobState.VERIFYING,
            expected_from=JobState.RUNNING,
            updates={"process_returncode": result.returncode},
        )
        current_state = JobState.VERIFYING
        try:
            validation = self.validator.validate(staged_output, plan.operation)
            if not validation.valid:
                raise ArtifactValidationError("artifact validator returned invalid result")
            published = self.publisher.publish(
                staged_output,
                plan.output_path,
                expected_sha256=validation.sha256,
                allow_replace=False,
            )
        except OtaToolError as exc:
            return finalize(
                JobState.FAILED,
                int(exc.exit_code),
                failure_code=exc.code,
                failure_message=exc.message,
            )
        except BaseException as exc:
            failed = finalize(
                JobState.FAILED,
                int(11),
                failure_code="ARTIFACT_VALIDATION_FAILED",
                failure_message=error_text(exc),
            )
            reraise_if_interrupt(exc)
            return failed
        return finalize(
            JobState.SUCCEEDED,
            int(0),
            updates={
                "output_hashes": {published.path: published.sha256},
                "output_size_bytes": published.size_bytes,
            },
        )
