"""Controlled argv-only subprocess runner with logs, timeout and cancellation."""

from __future__ import annotations

import math
import os
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Callable, Mapping, Sequence

from .errors import PolicyViolationError
from .job_models import format_timestamp, utc_now


DEFAULT_ENV_ALLOWLIST = frozenset(
    {
        "PATH",
        "HOME",
        "TMPDIR",
        "TMP",
        "TEMP",
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        "SYSTEMROOT",
        "WINDIR",
        "PATHEXT",
        "COMSPEC",
        "USERPROFILE",
        "SYSTEMDRIVE",
        "OTATOOL_JOB_ID",
        "OTATOOL_OPERATION",
        "OTATOOL_STAGE_DIR",
        "OTATOOL_WORK_DIR",
        "OTATOOL_JOB_TMP",
        "XDG_CACHE_HOME",
        "PYTHONDONTWRITEBYTECODE",
    }
)


class RunStatus(str, Enum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"


OutputCallback = Callable[[str, str], None]


@dataclass(frozen=True)
class ProcessSpec:
    argv: tuple[str, ...]
    cwd: str
    allowed_cwd_roots: tuple[str, ...]
    env: Mapping[str, str] = field(default_factory=dict)
    timeout_seconds: float | None = None
    cancel_event: threading.Event | None = None
    cancel_file: str | None = None
    stdout_log: str | None = None
    stderr_log: str | None = None
    on_output: OutputCallback | None = None
    on_process_start: Callable[[int], None] | None = None


@dataclass(frozen=True)
class ExecutionResult:
    status: RunStatus
    argv: tuple[str, ...]
    returncode: int | None
    started_at: str
    ended_at: str
    duration_ms: int
    stdout_log: str | None
    stderr_log: str | None


def _within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


class SubprocessRunner:
    """Runs only explicit argv arrays with shell=False and a whitelisted environment."""

    def __init__(
        self,
        *,
        env_allowlist: Sequence[str] | None = None,
        poll_interval: float = 0.05,
        terminate_grace: float = 2.0,
    ) -> None:
        allowlist = DEFAULT_ENV_ALLOWLIST if env_allowlist is None else env_allowlist
        self._allowed_env = {str(name).upper() for name in allowlist}
        if poll_interval <= 0:
            raise ValueError("poll_interval must be positive")
        if terminate_grace < 0:
            raise ValueError("terminate_grace must not be negative")
        self.poll_interval = poll_interval
        self.terminate_grace = terminate_grace

    def _validate_spec(self, spec: ProcessSpec) -> tuple[tuple[str, ...], Path, list[Path | None]]:
        raw_argv = spec.argv
        if isinstance(raw_argv, (str, bytes)) or not isinstance(raw_argv, Sequence) or not raw_argv:
            raise PolicyViolationError("argv must be a non-empty sequence, not a shell string")
        argv = tuple(raw_argv)
        if any(not isinstance(item, str) or not item or "\x00" in item for item in argv):
            raise PolicyViolationError("every argv item must be a non-empty string without NUL")
        if not spec.allowed_cwd_roots:
            raise PolicyViolationError("at least one allowed cwd root is required")
        roots: list[Path] = []
        for root in spec.allowed_cwd_roots:
            try:
                resolved = Path(root).resolve(strict=True)
            except OSError as exc:
                raise PolicyViolationError(f"allowed cwd root is unavailable: {root}: {exc}") from exc
            if not resolved.is_dir():
                raise PolicyViolationError(f"allowed cwd root is not a directory: {root}")
            roots.append(resolved)
        try:
            cwd = Path(spec.cwd).resolve(strict=True)
        except OSError as exc:
            raise PolicyViolationError(f"cwd is unavailable: {spec.cwd}: {exc}") from exc
        if not cwd.is_dir() or not any(_within(cwd, root) for root in roots):
            raise PolicyViolationError(f"cwd is outside the allowed roots: {spec.cwd}")
        if spec.timeout_seconds is not None:
            if isinstance(spec.timeout_seconds, bool) or not isinstance(spec.timeout_seconds, (int, float)):
                raise PolicyViolationError("timeout_seconds must be a positive number or None")
            if not math.isfinite(spec.timeout_seconds) or spec.timeout_seconds <= 0:
                raise PolicyViolationError("timeout_seconds must be positive and finite")
        for key, value in spec.env.items():
            if not isinstance(key, str) or not key or "=" in key or "\x00" in key:
                raise PolicyViolationError(f"invalid environment variable name: {key!r}")
            if key.upper() not in self._allowed_env:
                raise PolicyViolationError(f"environment variable is not allowlisted: {key}")
            if not isinstance(value, str) or "\x00" in value:
                raise PolicyViolationError(f"invalid value for environment variable: {key}")
        log_paths: list[Path | None] = []
        for raw_log in (spec.stdout_log, spec.stderr_log):
            if raw_log is None:
                log_paths.append(None)
                continue
            candidate = Path(raw_log).resolve(strict=False)
            if not any(_within(candidate, root) for root in roots):
                raise PolicyViolationError(f"log path is outside allowed roots: {raw_log}")
            log_paths.append(candidate)
        if log_paths[0] is not None and log_paths[0] == log_paths[1]:
            raise PolicyViolationError("stdout and stderr logs must use different paths")
        if spec.cancel_file is not None:
            cancel_path = Path(spec.cancel_file).resolve(strict=False)
            if not any(_within(cancel_path, root) for root in roots):
                raise PolicyViolationError(f"cancel file is outside allowed roots: {spec.cancel_file}")
        if spec.on_output is not None and not callable(spec.on_output):
            raise PolicyViolationError("on_output must be callable")
        if spec.on_process_start is not None and not callable(spec.on_process_start):
            raise PolicyViolationError("on_process_start must be callable")
        return argv, cwd, log_paths

    def _build_env(self, overrides: Mapping[str, str]) -> dict[str, str]:
        environment: dict[str, str] = {}
        for key, value in os.environ.items():
            if key.upper() in self._allowed_env:
                environment[key] = value
        for key, value in overrides.items():
            if os.name == "nt":
                for existing in list(environment):
                    if existing.upper() == key.upper():
                        environment.pop(existing, None)
            environment[key] = value
        return environment

    @staticmethod
    def _cancel_requested(spec: ProcessSpec) -> bool:
        if spec.cancel_event is not None and spec.cancel_event.is_set():
            return True
        if spec.cancel_file is not None and os.path.exists(spec.cancel_file):
            return True
        return False

    @staticmethod
    def _wait_briefly(process: subprocess.Popen[bytes], seconds: float) -> bool:
        deadline = time.monotonic() + max(0.0, seconds)
        while time.monotonic() <= deadline:
            if process.poll() is not None:
                return True
            time.sleep(0.02)
        return process.poll() is not None

    def _terminate_tree(self, process: subprocess.Popen[bytes]) -> None:
        if process.poll() is not None:
            return
        if os.name == "nt":
            try:
                process.send_signal(signal.CTRL_BREAK_EVENT)
            except (OSError, ValueError):
                pass
            if self._wait_briefly(process, self.terminate_grace):
                return
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                    timeout=5,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except (OSError, subprocess.SubprocessError):
                pass
            if process.poll() is None:
                process.kill()
            return
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        if self._wait_briefly(process, self.terminate_grace):
            return
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def run(self, spec: ProcessSpec) -> ExecutionResult:
        argv, cwd, log_paths = self._validate_spec(spec)
        stdout_path, stderr_path = log_paths
        environment = self._build_env(spec.env)
        stdout_handle = None
        stderr_handle = None
        if stdout_path is not None:
            stdout_path.parent.mkdir(parents=True, exist_ok=True)
            stdout_handle = open(stdout_path, "wb")
            if os.name != "nt":
                os.chmod(str(stdout_path), 0o600)
        if stderr_path is not None:
            stderr_path.parent.mkdir(parents=True, exist_ok=True)
            stderr_handle = open(stderr_path, "wb")
            if os.name != "nt":
                os.chmod(str(stderr_path), 0o600)

        started_wall = format_timestamp(utc_now())
        started_monotonic = time.monotonic()
        process: subprocess.Popen[bytes] | None = None
        threads: list[threading.Thread] = []
        forced_status: RunStatus | None = None
        try:
            if self._cancel_requested(spec):
                forced_status = RunStatus.CANCELLED
                return ExecutionResult(
                    status=forced_status,
                    argv=argv,
                    returncode=None,
                    started_at=started_wall,
                    ended_at=format_timestamp(utc_now()),
                    duration_ms=0,
                    stdout_log=str(stdout_path) if stdout_path is not None else None,
                    stderr_log=str(stderr_path) if stderr_path is not None else None,
                )
            popen_kwargs: dict[str, object] = {
                "stdin": subprocess.DEVNULL,
                "stdout": subprocess.PIPE,
                "stderr": subprocess.PIPE,
                "cwd": str(cwd),
                "env": environment,
                "bufsize": 0,
                "close_fds": True,
            }
            if os.name == "nt":
                popen_kwargs["creationflags"] = (
                    getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                    | getattr(subprocess, "CREATE_NO_WINDOW", 0)
                )
            else:
                popen_kwargs["start_new_session"] = True
            process = subprocess.Popen(list(argv), shell=False, **popen_kwargs)  # type: ignore[arg-type]

            if spec.on_process_start is not None:
                try:
                    spec.on_process_start(process.pid)
                except Exception:
                    self._terminate_tree(process)
                    try:
                        process.wait(timeout=2)
                    except (OSError, subprocess.SubprocessError):
                        pass
                    for pipe in (process.stdout, process.stderr):
                        if pipe is not None:
                            try:
                                pipe.close()
                            except OSError:
                                pass
                    raise

            def reader(stream_name: str, pipe, log_handle) -> None:
                try:
                    while True:
                        chunk = pipe.readline()
                        if not chunk:
                            break
                        if log_handle is not None:
                            log_handle.write(chunk)
                            log_handle.flush()
                        line = chunk.decode("utf-8", errors="replace")
                        if spec.on_output is not None:
                            try:
                                spec.on_output(stream_name, line)
                            except Exception:
                                pass
                except (OSError, ValueError):
                    pass
                finally:
                    try:
                        pipe.close()
                    except OSError:
                        pass

            stdout_thread = threading.Thread(
                target=reader,
                args=("stdout", process.stdout, stdout_handle),
                name="otatool-stdout-reader",
                daemon=True,
            )
            stderr_thread = threading.Thread(
                target=reader,
                args=("stderr", process.stderr, stderr_handle),
                name="otatool-stderr-reader",
                daemon=True,
            )
            threads = [stdout_thread, stderr_thread]
            for thread in threads:
                thread.start()

            deadline = (
                started_monotonic + float(spec.timeout_seconds)
                if spec.timeout_seconds is not None
                else None
            )
            while True:
                if process.poll() is not None:
                    break
                if self._cancel_requested(spec):
                    forced_status = RunStatus.CANCELLED
                    break
                if deadline is not None and time.monotonic() >= deadline:
                    forced_status = RunStatus.TIMED_OUT
                    break
                sleep_for = self.poll_interval
                if deadline is not None:
                    sleep_for = min(sleep_for, max(0.0, deadline - time.monotonic()))
                time.sleep(max(0.001, sleep_for))

            if forced_status is not None:
                self._terminate_tree(process)
            returncode = process.wait()
            for thread in threads:
                thread.join(timeout=max(2.0, self.terminate_grace + 1.0))
            if forced_status is not None:
                status = forced_status
            else:
                status = RunStatus.SUCCEEDED if returncode == 0 else RunStatus.FAILED
            ended_wall = format_timestamp(utc_now())
            duration_ms = max(0, int((time.monotonic() - started_monotonic) * 1000))
            return ExecutionResult(
                status=status,
                argv=argv,
                returncode=returncode,
                started_at=started_wall,
                ended_at=ended_wall,
                duration_ms=duration_ms,
                stdout_log=str(stdout_path) if stdout_path is not None else None,
                stderr_log=str(stderr_path) if stderr_path is not None else None,
            )
        finally:
            if process is not None and process.poll() is None:
                self._terminate_tree(process)
                try:
                    process.wait(timeout=2)
                except (OSError, subprocess.TimeoutExpired):
                    pass
            for handle in (stdout_handle, stderr_handle):
                if handle is not None:
                    try:
                        handle.close()
                    except OSError:
                        pass
