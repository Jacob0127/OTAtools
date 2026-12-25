"""Atomic job directories, manifests, state transitions and stale cleanup."""

from __future__ import annotations

import ctypes
import json
import math
import os
import re
import socket
import stat as stat_module
import tempfile
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from .errors import (
    CleanupFailedError,
    JobNotFoundError,
    JobStateError,
)
from .job_models import (
    ALLOWED_TRANSITIONS,
    CleanResult,
    CleanupRecord,
    CleanupStatus,
    JobManifest,
    JobRecord,
    JobState,
    StaleInfo,
    ensure_utc,
    format_timestamp,
    parse_timestamp,
    utc_now,
)

if TYPE_CHECKING:
    from .models import JobPlan, PackageRequest, ProjectProfile
    from .toolchain import ToolchainSnapshot

JOB_SCHEMA_VERSION = 1
JOB_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,79}$")
TRANSIENT_ENTRIES = (
    "toolchain",
    "private",
    "work",
    "staging",
    "bin",
    "home",
    "tmp",
    "cache",
    "verifier",
    "cancel.requested",
    "heartbeat.json",
)


def _fsync_directory(path: Path) -> None:
    if os.name == "nt":
        return
    try:
        descriptor = os.open(str(path), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def atomic_write_json(path: str | os.PathLike[str], data: Any, *, mode: int = 0o600) -> None:
    """Write one JSON document atomically in the destination directory."""

    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=".tmp-" + destination.name + "-",
        dir=str(destination.parent),
    )
    temporary = Path(temporary_name)
    try:
        if os.name != "nt":
            os.fchmod(descriptor, mode)
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(str(temporary), str(destination))
        _fsync_directory(destination.parent)
    except Exception:
        try:
            if temporary.exists():
                temporary.unlink()
        except OSError:
            pass
        raise


def force_rmtree(path: str | os.PathLike[str]) -> None:
    """Remove one caller-owned file or tree without touching its parent.

    Job-private toolchain trees can contain 0444/0555 files and 0555
    directories.  Restore write and search permission on each owned directory
    before removing its children; on POSIX, unlinking a file or removing a
    child directory requires a writable parent directory.  This function must
    only be called for caller-owned cleanup targets: it deliberately never
    changes the permissions of a parent, shared cache, or source tree.
    """

    target = Path(path)
    if not os.path.lexists(str(target)):
        return
    if target.is_symlink() or not target.is_dir():
        if not target.is_symlink():
            os.chmod(str(target), stat_module.S_IWRITE | stat_module.S_IREAD)
        target.unlink()
        return
    # The top-level directory is owned by the caller.  Make it traversable for
    # removal before walking bottom-up, while leaving its parent unchanged.
    os.chmod(str(target), 0o700)

    def raise_walk_error(error: OSError) -> None:
        raise error

    for root, directories, files in os.walk(
        str(target),
        topdown=False,
        followlinks=False,
        onerror=raise_walk_error,
    ):
        root_path = Path(root)
        # In bottom-up traversal this is the directory whose files and
        # immediate subdirectories are removed next.  Restore u+rwx first so
        # POSIX unlink/rmdir succeeds even when materialize set the directory
        # to 0555.  Only directories inside the caller-owned target are
        # chmodded.
        os.chmod(str(root_path), 0o700)
        for name in files:
            entry = root_path / name
            if entry.is_symlink():
                entry.unlink()
            else:
                os.chmod(str(entry), stat_module.S_IWRITE | stat_module.S_IREAD)
                entry.unlink()
        for name in directories:
            entry = root_path / name
            if entry.is_symlink():
                entry.unlink()
            else:
                os.chmod(str(entry), 0o700)
                entry.rmdir()
    target.rmdir()


def cleanup_transient_entries(job_dir: str | os.PathLike[str]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Remove key/tool/work/staging state while preserving manifest, plan and logs."""

    directory = Path(job_dir)
    removed: list[str] = []
    errors: list[str] = []
    for name in TRANSIENT_ENTRIES:
        entry = directory / name
        if not os.path.lexists(str(entry)):
            continue
        try:
            force_rmtree(entry)
        except OSError as exc:
            errors.append(f"{name}: {exc}")
        else:
            removed.append(name)
    return tuple(removed), tuple(errors)


def _is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        process_query_limited_information = 0x1000
        still_active = 259
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.OpenProcess(process_query_limited_information, False, int(pid))
        if not handle:
            return ctypes.get_last_error() == 5
        try:
            exit_code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return True
            return exit_code.value == still_active
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


class JobStore:
    """Owns isolated job directories below one configured root."""

    def __init__(
        self,
        root: str | os.PathLike[str],
        *,
        clock: Callable[[], datetime] = utc_now,
        hostname: str | None = None,
        pid_provider: Callable[[], int] = os.getpid,
    ) -> None:
        self.root = Path(root).expanduser().resolve(strict=False)
        self.clock = clock
        self.hostname = hostname or socket.gethostname()
        self.pid_provider = pid_provider
        self._lock = threading.RLock()

    def now(self) -> datetime:
        return ensure_utc(self.clock())

    def now_iso(self, value: datetime | None = None) -> str:
        return format_timestamp(value or self.now())

    def _job_dir(self, job_id: str) -> Path:
        if not isinstance(job_id, str) or JOB_ID_RE.fullmatch(job_id) is None:
            raise JobStateError(f"invalid job_id: {job_id!r}")
        candidate = self.root / job_id
        if candidate.is_symlink():
            raise JobStateError(f"job directory may not be a symlink: {candidate}")
        try:
            candidate.resolve(strict=False).relative_to(self.root)
        except (OSError, ValueError) as exc:
            raise JobStateError(f"job directory escapes jobs root: {candidate}") from exc
        return candidate

    def cancel_marker_path(self, job_id: str) -> Path:
        return self._job_dir(job_id) / "cancel.requested"

    def job_directory(self, job_id: str) -> Path:
        directory = self._job_dir(job_id)
        if directory.is_symlink() or not directory.is_dir():
            raise JobNotFoundError(f"job not found: {job_id}")
        return directory

    def create_job(
        self,
        request: "PackageRequest",
        profile: "ProjectProfile",
        snapshot: "ToolchainSnapshot",
        confirmation_record: dict[str, Any],
        *,
        output_path: str,
        timeout_seconds: float | None = None,
        job_id: str | None = None,
    ) -> JobManifest:
        with self._lock:
            now = self.now()
            now_iso = format_timestamp(now)
            if job_id is None:
                job_id = "job-" + now.strftime("%Y%m%dT%H%M%S").lower() + "-" + uuid.uuid4().hex[:8]
            if JOB_ID_RE.fullmatch(job_id) is None:
                raise JobStateError(f"invalid job_id: {job_id!r}")
            job_dir = self._job_dir(job_id)
            root_existed = self.root.exists()
            try:
                self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
            except OSError as exc:
                raise JobStateError(f"cannot create jobs root {self.root}: {exc}") from exc
            if not self.root.is_dir():
                raise JobStateError(f"jobs root is not a directory: {self.root}")
            if os.name != "nt" and not root_existed:
                try:
                    os.chmod(str(self.root), 0o700)
                except OSError as exc:
                    raise JobStateError(f"cannot secure jobs root {self.root}: {exc}") from exc
            try:
                job_dir.mkdir(mode=0o700, exist_ok=False)
            except FileExistsError as exc:
                raise JobStateError(f"job already exists: {job_id}") from exc
            if os.name != "nt":
                os.chmod(str(job_dir), 0o700)

            pid = int(self.pid_provider())
            manifest = JobManifest(
                schema_version=JOB_SCHEMA_VERSION,
                job_id=job_id,
                state=JobState.CREATED,
                revision=1,
                created_at=now_iso,
                updated_at=now_iso,
                started_at=None,
                ended_at=None,
                duration_ms=None,
                operation=request.operation.value,
                profile_id=profile.profile_id,
                profile_verified=profile.verified,
                input_hashes={},
                toolchain_id=snapshot.toolchain_id,
                toolchain_version=snapshot.toolchain_version,
                toolchain_fingerprint=snapshot.fingerprint,
                signing_certificate_fingerprint=None,
                process_returncode=None,
                exit_code=None,
                failure_code=None,
                failure_message=None,
                timeout_seconds=timeout_seconds,
                confirmation=dict(confirmation_record),
                cleanup=CleanupRecord(status=CleanupStatus.PENDING),
                output_path=output_path,
                output_hashes={},
                output_size_bytes=None,
                logs={"stdout": "logs/stdout.log", "stderr": "logs/stderr.log"},
                owner={
                    "pid": pid,
                    "hostname": self.hostname,
                    "heartbeat_at": now_iso,
                },
                runtime={},
                history=({"state": JobState.CREATED.value, "at": now_iso, "revision": 1},),
            )
            self._write_manifest_state(manifest)
            return manifest

    def _write_manifest_state(self, manifest: JobManifest) -> None:
        job_dir = self._job_dir(manifest.job_id)
        if not job_dir.is_dir():
            raise JobNotFoundError(f"job not found: {manifest.job_id}")
        payload = manifest.to_dict()
        atomic_write_json(job_dir / "manifest.json", payload)
        state_payload = {
            "job_id": manifest.job_id,
            "state": manifest.state.value,
            "revision": manifest.revision,
            "updated_at": manifest.updated_at,
            "terminal": manifest.state.terminal,
            "exit_code": manifest.exit_code,
        }
        atomic_write_json(job_dir / "state.json", state_payload)

    def load(self, job_id: str) -> JobManifest:
        with self._lock:
            job_dir = self._job_dir(job_id)
            if not job_dir.is_dir():
                raise JobNotFoundError(f"job not found: {job_id}")
            manifest_path = job_dir / "manifest.json"
            state_path = job_dir / "state.json"
            if manifest_path.is_symlink() or state_path.is_symlink():
                raise JobStateError(f"job metadata files may not be symlinks: {job_id}")
            try:
                raw = json.loads(manifest_path.read_text(encoding="utf-8"))
                manifest = JobManifest.from_dict(raw)
            except FileNotFoundError as exc:
                raise JobStateError(f"job manifest is missing: {job_id}") from exc
            except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
                raise JobStateError(f"job manifest is invalid for {job_id}: {exc}") from exc
            if manifest.schema_version != JOB_SCHEMA_VERSION or manifest.job_id != job_id:
                raise JobStateError(f"job manifest identity/version is invalid for {job_id}")
            expected_state = {
                "job_id": manifest.job_id,
                "state": manifest.state.value,
                "revision": manifest.revision,
                "updated_at": manifest.updated_at,
                "terminal": manifest.state.terminal,
                "exit_code": manifest.exit_code,
            }
            try:
                current_state = json.loads(state_path.read_text(encoding="utf-8"))
            except (OSError, ValueError, json.JSONDecodeError):
                current_state = None
            if current_state != expected_state:
                atomic_write_json(state_path, expected_state)
            return manifest

    def save_plan(self, job_id: str, plan: "JobPlan") -> None:
        with self._lock:
            job_dir = self._job_dir(job_id)
            if not job_dir.is_dir():
                raise JobNotFoundError(f"job not found: {job_id}")
            atomic_write_json(job_dir / "plan.json", plan.to_dict())

    def transition(
        self,
        job_id: str,
        new_state: JobState,
        *,
        expected_from: JobState | None = None,
        updates: dict[str, Any] | None = None,
    ) -> JobManifest:
        with self._lock:
            manifest = self.load(job_id)
            current = manifest.state
            if expected_from is not None and current is not expected_from:
                raise JobStateError(
                    f"job {job_id} is in {current.value}, expected {expected_from.value}"
                )
            if new_state not in ALLOWED_TRANSITIONS[current]:
                raise JobStateError(
                    f"invalid job transition for {job_id}: {current.value} -> {new_state.value}"
                )
            raw = manifest.to_dict()
            if updates:
                protected = {"job_id", "state", "revision", "created_at", "updated_at", "history"}
                if protected.intersection(updates):
                    raise JobStateError("transition updates may not replace protected manifest fields")
                raw.update(self._normalize_updates(updates))
            now = self.now()
            now_iso = format_timestamp(now)
            raw["state"] = new_state.value
            raw["revision"] = manifest.revision + 1
            raw["updated_at"] = now_iso
            raw["owner"]["heartbeat_at"] = now_iso
            if new_state.terminal:
                raw["ended_at"] = raw.get("ended_at") or now_iso
                start_text = raw.get("started_at") or raw.get("created_at")
                if start_text:
                    started = parse_timestamp(start_text)
                    raw["duration_ms"] = max(0, int((now - started).total_seconds() * 1000))
            raw.setdefault("history", []).append(
                {"state": new_state.value, "at": now_iso, "revision": raw["revision"]}
            )
            updated = JobManifest.from_dict(raw)
            self._write_manifest_state(updated)
            return updated

    def update(self, job_id: str, updates: dict[str, Any]) -> JobManifest:
        with self._lock:
            manifest = self.load(job_id)
            protected = {"job_id", "state", "revision", "created_at", "updated_at", "history"}
            if protected.intersection(updates):
                raise JobStateError("updates may not replace protected manifest fields")
            raw = manifest.to_dict()
            raw.update(self._normalize_updates(updates))
            now_iso = self.now_iso()
            raw["revision"] = manifest.revision + 1
            raw["updated_at"] = now_iso
            raw["owner"]["heartbeat_at"] = now_iso
            updated = JobManifest.from_dict(raw)
            self._write_manifest_state(updated)
            return updated

    @staticmethod
    def _normalize_updates(updates: dict[str, Any]) -> dict[str, Any]:
        normalized: dict[str, Any] = {}
        for key, value in updates.items():
            if isinstance(value, CleanupRecord):
                normalized[key] = value.to_dict()
            else:
                normalized[key] = value
        return normalized

    def request_cancel(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            manifest = self.load(job_id)
            if manifest.state.terminal:
                raise JobStateError(f"job {job_id} is already terminal: {manifest.state.value}")
            marker = self.cancel_marker_path(job_id)
            now_iso = self.now_iso()
            if not marker.exists():
                atomic_write_json(
                    marker,
                    {"job_id": job_id, "requested_at": now_iso, "requester_pid": os.getpid()},
                )
            return {"job_id": job_id, "cancel_requested": True, "marker": str(marker), "requested_at": now_iso}

    def detect_stale(
        self,
        job_id: str | None = None,
        *,
        manifest: JobManifest | None = None,
        stale_after_seconds: float = 86400.0,
        now: datetime | None = None,
    ) -> StaleInfo:
        if not math.isfinite(stale_after_seconds) or stale_after_seconds <= 0:
            raise ValueError("stale_after_seconds must be positive and finite")
        if manifest is None:
            if job_id is None:
                raise ValueError("job_id or manifest is required")
            manifest = self.load(job_id)
        if manifest.state.terminal:
            if manifest.cleanup.status is CleanupStatus.FAILED:
                return StaleInfo(True, "cleanup_failed")
            if manifest.cleanup.status is CleanupStatus.PENDING:
                return StaleInfo(True, "terminal_cleanup_pending")
            return StaleInfo(False, None)
        current_time = ensure_utc(now or self.now())
        heartbeat_text = manifest.owner.get("heartbeat_at")
        owner_hostname = manifest.owner.get("hostname")
        owner_pid = manifest.owner.get("pid", -1)
        heartbeat_path = self._job_dir(manifest.job_id) / "heartbeat.json"
        from .heartbeat import read_heartbeat
        try:
            heartbeat_record = read_heartbeat(heartbeat_path)
        except ValueError:
            return StaleInfo(True, "heartbeat_file_invalid")
        if heartbeat_record is not None:
            if heartbeat_record.get("job_id") != manifest.job_id:
                return StaleInfo(True, "heartbeat_job_mismatch")
            heartbeat_text = heartbeat_record.get("updated_at")
            owner_hostname = heartbeat_record.get("hostname")
            owner_pid = heartbeat_record.get("worker_pid", -1)
        if not isinstance(heartbeat_text, str):
            return StaleInfo(True, "heartbeat_missing")
        try:
            heartbeat = parse_timestamp(heartbeat_text)
        except (TypeError, ValueError):
            return StaleInfo(True, "heartbeat_invalid")
        age = (current_time - heartbeat).total_seconds()
        if age > stale_after_seconds:
            return StaleInfo(True, "heartbeat_expired")
        if owner_hostname != self.hostname:
            return StaleInfo(False, None)
        try:
            pid = int(owner_pid)
        except (TypeError, ValueError):
            return StaleInfo(True, "owner_pid_invalid")
        if not _is_pid_alive(pid):
            return StaleInfo(True, "owner_process_dead")
        return StaleInfo(False, None)

    def list_jobs(
        self,
        *,
        stale_after_seconds: float = 86400.0,
        now: datetime | None = None,
    ) -> list[JobRecord]:
        if not self.root.exists():
            return []
        if not self.root.is_dir():
            raise JobStateError(f"jobs root is not a directory: {self.root}")
        records: list[JobRecord] = []
        for child in sorted(self.root.iterdir(), key=lambda item: item.name):
            if JOB_ID_RE.fullmatch(child.name) is None:
                continue
            if child.is_symlink() or not child.is_dir():
                records.append(
                    JobRecord(
                        job_id=child.name,
                        state=None,
                        revision=None,
                        operation=None,
                        created_at=None,
                        updated_at=None,
                        cleanup_status=None,
                        stale=True,
                        stale_reason="invalid_job_entry",
                        error="job entry is not a real directory",
                    )
                )
                continue
            try:
                manifest = self.load(child.name)
            except JobStateError as exc:
                records.append(
                    JobRecord(
                        job_id=child.name,
                        state=None,
                        revision=None,
                        operation=None,
                        created_at=None,
                        updated_at=None,
                        cleanup_status=None,
                        stale=True,
                        stale_reason="manifest_invalid",
                        error=exc.message,
                    )
                )
                continue
            stale = self.detect_stale(
                manifest=manifest,
                stale_after_seconds=stale_after_seconds,
                now=now,
            )
            records.append(
                JobRecord(
                    job_id=manifest.job_id,
                    state=manifest.state,
                    revision=manifest.revision,
                    operation=manifest.operation,
                    created_at=manifest.created_at,
                    updated_at=manifest.updated_at,
                    cleanup_status=manifest.cleanup.status,
                    stale=stale.stale,
                    stale_reason=stale.reason,
                )
            )
        return records

    def clean(
        self,
        job_id: str,
        *,
        stale_after_seconds: float = 86400.0,
        now: datetime | None = None,
    ) -> CleanResult:
        with self._lock:
            job_dir = self._job_dir(job_id)
            if not os.path.lexists(str(job_dir)):
                raise JobNotFoundError(f"job not found: {job_id}")
            if job_dir.is_symlink():
                job_dir.unlink()
                return CleanResult(
                    job_id=job_id,
                    orphan_removed=True,
                    state=None,
                    cleanup_status=CleanupStatus.COMPLETE,
                    paths_removed=(job_id,),
                    stale_reason="job_directory_symlink",
                    revision=None,
                )
            try:
                manifest = self.load(job_id)
            except JobStateError as exc:
                force_rmtree(job_dir)
                return CleanResult(
                    job_id=job_id,
                    orphan_removed=True,
                    state=None,
                    cleanup_status=CleanupStatus.COMPLETE,
                    paths_removed=(job_id + "/",),
                    stale_reason="manifest_invalid",
                    revision=None,
                )
            stale = self.detect_stale(
                manifest=manifest,
                stale_after_seconds=stale_after_seconds,
                now=now,
            )
            if not manifest.state.terminal and not stale.stale:
                raise JobStateError(f"job {job_id} is active; refusing to clean its workspace")
            process_group_cleanup: str | None = None
            if not manifest.state.terminal:
                from .heartbeat import read_heartbeat, terminate_orphan_process_group
                try:
                    heartbeat_record = read_heartbeat(job_dir / "heartbeat.json")
                except ValueError:
                    heartbeat_record = None
                if heartbeat_record is not None:
                    process_group_cleanup = terminate_orphan_process_group(
                        heartbeat_record,
                        job_id=job_id,
                    )
                manifest = self.transition(
                    job_id,
                    JobState.CANCELLED,
                    expected_from=manifest.state,
                    updates={
                        "exit_code": int(10),
                        "failure_code": "STALE_WORKSPACE_CLEANED",
                        "failure_message": f"stale workspace cleaned: {stale.reason}",
                    },
                )
            removed, errors = cleanup_transient_entries(job_dir)
            cleanup_time = self.now_iso(now)
            cleanup_record = CleanupRecord(
                status=CleanupStatus.FAILED if errors else CleanupStatus.COMPLETE,
                updated_at=cleanup_time,
                paths_removed=tuple(dict.fromkeys((*manifest.cleanup.paths_removed, *removed))),
                error="; ".join(errors) if errors else None,
            )
            manifest = self.update(job_id, {"cleanup": cleanup_record})
            if errors:
                raise CleanupFailedError(
                    f"cleanup incomplete for {job_id}: " + "; ".join(errors),
                    details={"job_id": job_id, "paths_removed": removed},
                )
            return CleanResult(
                job_id=job_id,
                orphan_removed=False,
                state=manifest.state,
                cleanup_status=manifest.cleanup.status,
                paths_removed=manifest.cleanup.paths_removed,
                stale_reason=stale.reason,
                revision=manifest.revision,
                process_group_cleanup=process_group_cleanup,
            )
