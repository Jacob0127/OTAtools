"""Worker heartbeat persistence and orphan process-group recovery helpers."""

from __future__ import annotations

import json
import os
import signal
import socket
import stat as stat_module
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .job_models import format_timestamp, utc_now
from .job_store import atomic_write_json, force_rmtree

HEARTBEAT_SCHEMA_VERSION = 1
MAX_HEARTBEAT_BYTES = 64 * 1024


def read_proc_stat_info(pid: int) -> tuple[int, int] | None:
    """Return (starttime_ticks, pgrp) from Linux /proc for PID-reuse-safe recovery."""

    if os.name != "posix" or pid <= 1:
        return None
    try:
        raw = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except OSError:
        return None
    try:
        remainder = raw.rsplit(")", 1)[1].strip().split()
        pgrp = int(remainder[2])
        start_ticks = int(remainder[19])
    except (IndexError, ValueError):
        return None
    return start_ticks, pgrp


class HeartbeatWriter:
    """Periodically records worker and child identity without key material."""

    def __init__(
        self,
        path: str | os.PathLike[str],
        *,
        job_id: str,
        hostname: str | None = None,
        interval: float = 2.0,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        if interval <= 0:
            raise ValueError("heartbeat interval must be positive")
        self.path = Path(path)
        self.job_id = job_id
        self.hostname = hostname or socket.gethostname()
        self.interval = interval
        self.clock = clock
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._started_at: str | None = None
        self._child_pid: int | None = None
        self._child_start_ticks: int | None = None
        self.error: str | None = None

    def _now(self) -> str:
        return format_timestamp(self.clock())

    def _write(self) -> None:
        now = self._now()
        payload = {
            "schema_version": HEARTBEAT_SCHEMA_VERSION,
            "job_id": self.job_id,
            "hostname": self.hostname,
            "worker_pid": os.getpid(),
            "started_at": self._started_at or now,
            "updated_at": now,
            "child_pid": self._child_pid,
            "child_start_ticks": self._child_start_ticks,
        }
        with self._lock:
            atomic_write_json(self.path, payload)

    def start(self) -> None:
        self._started_at = self._now()
        self._write()
        self._thread = threading.Thread(
            target=self._loop,
            name="otatool-heartbeat",
            daemon=True,
        )
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                self._write()
            except OSError as exc:
                self.error = f"heartbeat write failed: {type(exc).__name__}"
                return

    def record_child(self, pid: int) -> None:
        info = read_proc_stat_info(pid)
        with self._lock:
            self._child_pid = int(pid)
            self._child_start_ticks = info[0] if info is not None else None
        self._write()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=max(1.0, self.interval + 1.0))
        try:
            self._write()
        except OSError as exc:
            self.error = self.error or f"final heartbeat write failed: {type(exc).__name__}"


def read_heartbeat(path: str | os.PathLike[str]) -> dict[str, Any] | None:
    heartbeat_path = Path(path)
    try:
        info = os.lstat(str(heartbeat_path))
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise ValueError(f"heartbeat cannot be statted: {exc}") from exc
    if stat_module.S_ISLNK(info.st_mode) or not stat_module.S_ISREG(info.st_mode):
        raise ValueError("heartbeat path must be a regular non-symlink file")
    if info.st_size > MAX_HEARTBEAT_BYTES:
        raise ValueError("heartbeat file is too large")
    try:
        payload = json.loads(heartbeat_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"heartbeat JSON is unreadable: {type(exc).__name__}") from exc
    if not isinstance(payload, dict) or payload.get("schema_version") != HEARTBEAT_SCHEMA_VERSION:
        raise ValueError("heartbeat schema version is unsupported")
    for key in ("job_id", "hostname", "worker_pid", "started_at", "updated_at"):
        if key not in payload:
            raise ValueError(f"heartbeat is missing {key}")
    if not isinstance(payload["job_id"], str) or not isinstance(payload["hostname"], str):
        raise ValueError("heartbeat identity fields must be strings")
    if not isinstance(payload["worker_pid"], int) or payload["worker_pid"] <= 0:
        raise ValueError("heartbeat worker_pid is invalid")
    return payload


def terminate_orphan_process_group(
    record: dict[str, Any],
    *,
    job_id: str,
    proc_reader: Callable[[int], tuple[int, int] | None] = read_proc_stat_info,
    kill_group: Callable[[int, int], None] | None = None,
) -> str:
    """Kill a recorded child process group only when job/PID identity still matches."""

    if record.get("job_id") != job_id:
        return "job_mismatch"
    child_pid = record.get("child_pid")
    recorded_ticks = record.get("child_start_ticks")
    if not isinstance(child_pid, int) or child_pid <= 1 or not isinstance(recorded_ticks, int):
        return "missing_process_identity"
    if kill_group is None:
        if os.name != "posix":
            return "unsupported_platform"
        kill_group = os.killpg
    current = proc_reader(child_pid)
    if current is None:
        return "process_gone"
    current_ticks, pgrp = current
    if current_ticks != recorded_ticks:
        return "pid_reused"
    if pgrp != child_pid:
        return "process_group_mismatch"
    try:
        kill_signal = getattr(signal, "SIGKILL", signal.SIGTERM)
        kill_group(child_pid, kill_signal)
    except ProcessLookupError:
        return "process_gone"
    except OSError as exc:
        return f"kill_failed:{type(exc).__name__}"
    return "killed"


def remove_heartbeat(path: str | os.PathLike[str]) -> None:
    force_rmtree(path)
