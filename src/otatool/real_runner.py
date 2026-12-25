"""Linux runner adapter for the verified A16/A17 prebuilt ota_from_pac_files mapping."""

from __future__ import annotations

import os
import stat as stat_module
from collections.abc import Iterable
from dataclasses import replace
from pathlib import Path, PurePosixPath
from typing import Any

from .errors import RuntimeAdapterError
from .heartbeat import HeartbeatWriter
from .job_store import force_rmtree
from .models import Operation
from .profile import ensure_verified_for_execution, is_within, path_flavor, runtime_authorized_root
from .runner import ExecutionResult, ProcessSpec, SubprocessRunner

ADAPTER_OWNED_ENTRIES = ("bin", "home", "tmp", "cache", "heartbeat.json")
DEFAULT_MKTEMP_BINARY = "/bin/mktemp"
DEFAULT_PRINCIPAL_EXECUTABLE = "build/make/tools/releasetools/ota_from_pac_files"

MKTEMP_WRAPPER_TEMPLATE = """#!/bin/sh
set -eu
REAL_MKTEMP={real_mktemp}
if [ "@ARG1@" = "-d" ] && [ "@ARG2@" = "/tmp/ota-from-pac-XXXXXX" ]; then
  exec "$REAL_MKTEMP" -d "@JOB_TMP@/ota-from-pac-XXXXXX"
fi
exec "$REAL_MKTEMP" "$@"
"""


def _require_regular(path: Path, label: str) -> os.stat_result:
    try:
        info = os.lstat(str(path))
    except OSError as exc:
        raise RuntimeAdapterError(f"{label} is unavailable: {path}") from exc
    if stat_module.S_ISLNK(info.st_mode) or not stat_module.S_ISREG(info.st_mode):
        raise RuntimeAdapterError(f"{label} must be a regular non-symlink file: {path}")
    return info


def _require_real_directory(path: Path, label: str) -> os.stat_result:
    try:
        info = os.lstat(str(path))
    except OSError as exc:
        raise RuntimeAdapterError(f"{label} is unavailable: {path}") from exc
    if stat_module.S_ISLNK(info.st_mode) or not stat_module.S_ISDIR(info.st_mode):
        raise RuntimeAdapterError(f"{label} must be a regular non-symlink directory: {path}")
    return info


class RealRunnerAdapter:
    """Validates a job-private v2 mapping, prepares isolation dirs and runs a Runner."""

    def __init__(
        self,
        *,
        authorized_root: str | os.PathLike[str],
        expected_soc: str = "sharkl5pro",
        principal_executable_relative: str = DEFAULT_PRINCIPAL_EXECUTABLE,
        mktemp_binary: str = DEFAULT_MKTEMP_BINARY,
        inner: SubprocessRunner | None = None,
        heartbeat_interval: float = 2.0,
        enforce_linux_environment: bool | None = None,
        allowed_operations: Iterable[Operation | str] | None = None,
    ) -> None:
        self.authorized_root = str(Path(authorized_root).expanduser().resolve(strict=False))
        self.expected_soc = expected_soc
        parsed = PurePosixPath(principal_executable_relative)
        if parsed.is_absolute() or not parsed.parts or any(part in {"", ".", ".."} for part in parsed.parts):
            raise ValueError("principal_executable_relative must be a normalized relative path")
        self.principal_executable_relative = str(parsed)
        self.mktemp_binary = mktemp_binary
        self.inner = inner or SubprocessRunner()
        self.heartbeat_interval = heartbeat_interval
        if allowed_operations is None:
            self.allowed_operations = frozenset({Operation.FULL, Operation.UPGRADE_DELTA})
        else:
            normalized_operations: set[Operation] = set()
            for item in allowed_operations:
                try:
                    normalized_operations.add(item if isinstance(item, Operation) else Operation(item))
                except ValueError as exc:
                    raise ValueError(f"unsupported runner operation: {item!r}") from exc
            if not normalized_operations:
                raise ValueError("allowed_operations must not be empty")
            self.allowed_operations = frozenset(normalized_operations)
        self.enforce_linux_environment = (
            os.name == "posix" if enforce_linux_environment is None else enforce_linux_environment
        )
        if self.enforce_linux_environment:
            info = _require_regular(Path(mktemp_binary), "real mktemp binary")
            if not os.access(mktemp_binary, os.X_OK):
                raise RuntimeAdapterError("real mktemp binary is not executable")

    def _validate_arguments(
        self,
        spec: ProcessSpec,
        *,
        job_root: Path,
        toolchain_root: Path,
    ) -> tuple[Path, Path, Path]:
        argv = spec.argv
        if isinstance(argv, (str, bytes)) or len(argv) not in (8, 10, 11):
            raise RuntimeAdapterError("real runner only accepts fixed four-operation argv shapes")
        if argv[1] != "-p" or argv[2] != self.expected_soc or argv[3] != "-k":
            raise RuntimeAdapterError("real runner argv does not match the verified common prefix")
        if any(flag in argv for flag in ("-w", "-r", "-s", "-x")):
            raise RuntimeAdapterError("extra flags -w/-r/-s/-x are not enabled by the real runner adapter")
        if len(argv) == 8:
            if argv[5] != "-t" or any(flag in argv for flag in ("-d", "-o")):
                raise RuntimeAdapterError("full argv must use fixed -t without downgrade flags")
            operation = Operation.FULL
        elif len(argv) == 10:
            if argv[5] != "-b" or argv[7] != "-t" or any(flag in argv for flag in ("-d", "-o")):
                raise RuntimeAdapterError("upgrade_delta argv must use fixed -b/-t without downgrade flags")
            operation = Operation.UPGRADE_DELTA
        else:
            if argv[5] == "-d":
                operation = Operation.DOWNGRADE_WIPE
            elif argv[5] == "-o":
                operation = Operation.DOWNGRADE_KEEP
            else:
                raise RuntimeAdapterError("downgrade argv must use boolean -d or -o at the fixed position")
            if argv[6] != "-b" or argv[8] != "-t":
                raise RuntimeAdapterError("downgrade argv must use fixed -b newer -t older")
            downgrade_positions = [index for index, token in enumerate(argv) if token in {"-d", "-o"}]
            if downgrade_positions != [5]:
                raise RuntimeAdapterError("downgrade argv contains misplaced or conflicting -d/-o flags")

        env_operation = spec.env.get("OTATOOL_OPERATION")
        if env_operation != operation.value:
            raise RuntimeAdapterError("OTATOOL_OPERATION does not match the fixed argv operation")
        if operation not in self.allowed_operations:
            raise RuntimeAdapterError(
                f"operation {operation.value} is not enabled by this runner adapter profile"
            )

        expected_tool = toolchain_root.joinpath(*PurePosixPath(self.principal_executable_relative).parts)
        try:
            actual_tool = Path(argv[0]).resolve(strict=True)
            expected_resolved = expected_tool.resolve(strict=True)
        except OSError as exc:
            raise RuntimeAdapterError("materialized principal executable is unavailable") from exc
        if actual_tool != expected_resolved:
            raise RuntimeAdapterError("argv[0] is not the materialized canonical ota_from_pac_files")

        key_prefix = Path(argv[4])
        overlay_root = job_root / "private" / "overlay"
        if key_prefix.parent.resolve(strict=False) != overlay_root.resolve(strict=False):
            raise RuntimeAdapterError("-k key prefix must be inside the job-private overlay")
        if not key_prefix.name or "/" in key_prefix.name or "\\" in key_prefix.name:
            raise RuntimeAdapterError("-k key prefix is invalid")
        private_key = Path(str(key_prefix) + ".pk8")
        public_cert = Path(str(key_prefix) + ".x509.pem")
        private_info = _require_regular(private_key, "job-private PK8 file")
        cert_info = _require_regular(public_cert, "job-private public certificate")
        if self.enforce_linux_environment:
            if stat_module.S_IMODE(_require_real_directory(overlay_root, "key overlay").st_mode) != 0o700:
                raise RuntimeAdapterError("key overlay directory must have mode 0700")
            if stat_module.S_IMODE(private_info.st_mode) != 0o600 or stat_module.S_IMODE(cert_info.st_mode) != 0o600:
                raise RuntimeAdapterError("job-private key files must have mode 0600")

        input_values: list[Path] = []
        if operation is Operation.FULL:
            input_values.append(Path(argv[6]))
        elif operation is Operation.UPGRADE_DELTA:
            input_values.extend((Path(argv[6]), Path(argv[8])))
        else:
            input_values.extend((Path(argv[7]), Path(argv[9])))
        for input_path in input_values:
            if not input_path.is_absolute():
                raise RuntimeAdapterError("package inputs must be absolute")
            resolved = input_path.resolve(strict=False)
            if not is_within(str(resolved), self.authorized_root):
                raise RuntimeAdapterError("package input is outside runtime.authorized_root")
            _require_regular(resolved, "package input")
            if not os.access(str(resolved), os.R_OK):
                raise RuntimeAdapterError("package input is not readable")

        staged_output = Path(argv[-1])
        if not staged_output.is_absolute():
            raise RuntimeAdapterError("staged output must be absolute")
        staging_root = job_root / "staging"
        if staged_output.parent.resolve(strict=False) != staging_root.resolve(strict=False):
            raise RuntimeAdapterError("staged output must be a direct child of job staging")
        if os.path.lexists(str(staged_output)):
            raise RuntimeAdapterError("staged output path already exists")
        return expected_resolved, overlay_root, staged_output

    @classmethod
    def from_verified_profile(
        cls,
        profile: Any,
        *,
        authorized_root: str | os.PathLike[str] | None = None,
        **kwargs: Any,
    ) -> "RealRunnerAdapter":
        """Binds the runner allowlist to a verified profile's exact supported operations."""

        ensure_verified_for_execution(profile)
        profile_root = runtime_authorized_root(profile)
        if authorized_root is None:
            if profile_root is None:
                raise RuntimeAdapterError("verified profile has no runtime.authorized_root")
            authorized_root = profile_root
        return cls(
            authorized_root=authorized_root,
            expected_soc=profile.soc,
            allowed_operations=profile.supported_operations,
            **kwargs,
        )

    @staticmethod
    def _cleanup_owned(job_root: Path) -> None:
        for name in ADAPTER_OWNED_ENTRIES:
            try:
                force_rmtree(job_root / name)
            except OSError:
                pass

    def run(self, spec: ProcessSpec) -> ExecutionResult:
        if len(spec.allowed_cwd_roots) != 1:
            raise RuntimeAdapterError("real runner requires exactly one job-private allowed root")
        try:
            job_root = Path(spec.allowed_cwd_roots[0]).resolve(strict=True)
            spec_cwd = Path(spec.cwd).resolve(strict=True)
        except OSError as exc:
            raise RuntimeAdapterError("job root or cwd is unavailable") from exc
        if not job_root.is_dir():
            raise RuntimeAdapterError("job root is unavailable")
        toolchain_root = job_root / "toolchain"
        if not spec_cwd.is_dir() or not is_within(str(spec_cwd), str(toolchain_root), allow_equal=True):
            raise RuntimeAdapterError("real runner cwd must be inside the job-private materialized toolchain")
        if self.enforce_linux_environment:
            toolchain_mode = _require_real_directory(toolchain_root, "job-private toolchain").st_mode
            cwd_mode = _require_real_directory(spec_cwd, "job-private cwd").st_mode
            if toolchain_mode & 0o222 or cwd_mode & 0o222:
                raise RuntimeAdapterError("job-private toolchain/cwd must be read-only")

        principal_path, _, staged_output = self._validate_arguments(
            spec,
            job_root=job_root,
            toolchain_root=toolchain_root,
        )
        if self.enforce_linux_environment and _require_regular(principal_path, "principal executable").st_mode & 0o222:
            raise RuntimeAdapterError("materialized principal executable must be read-only")

        job_id = spec.env.get("OTATOOL_JOB_ID")
        if not isinstance(job_id, str) or not job_id or job_id in {".", ".."} or "/" in job_id or "\\" in job_id:
            raise RuntimeAdapterError("real runner requires a valid OTATOOL_JOB_ID")

        created_dirs = {"bin": job_root / "bin", "home": job_root / "home", "tmp": job_root / "tmp", "cache": job_root / "cache"}
        heartbeat_path = job_root / "heartbeat.json"
        try:
            for label, path in created_dirs.items():
                if os.path.lexists(str(path)):
                    raise RuntimeAdapterError(f"adapter-owned directory already exists: {label}")
                path.mkdir(mode=0o700)
                if os.name != "nt":
                    os.chmod(str(path), 0o700)
            wrapper_path = created_dirs["bin"] / "mktemp"
            wrapper_text = MKTEMP_WRAPPER_TEMPLATE.format(real_mktemp=self.mktemp_binary)
            dollar = chr(36)
            wrapper_text = (
                wrapper_text
                .replace("@ARG1@", dollar + "{1-}")
                .replace("@ARG2@", dollar + "{2-}")
                .replace("@JOB_TMP@", dollar + "{OTATOOL_JOB_TMP}")
            )
            descriptor = os.open(str(wrapper_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o700)
            try:
                with os.fdopen(descriptor, "wb") as handle:
                    descriptor = -1
                    handle.write(wrapper_text.encode("ascii"))
                    handle.flush()
                    os.fsync(handle.fileno())
            finally:
                if descriptor >= 0:
                    os.close(descriptor)
            if os.name != "nt":
                os.chmod(str(wrapper_path), 0o700)

            environment = dict(spec.env)
            base_path = environment.get("PATH") or os.environ.get("PATH") or "/usr/bin:/bin"
            environment.update({
                "HOME": str(created_dirs["home"]),
                "TMPDIR": str(created_dirs["tmp"]),
                "TEMP": str(created_dirs["tmp"]),
                "TMP": str(created_dirs["tmp"]),
                "XDG_CACHE_HOME": str(created_dirs["cache"]),
                "OTATOOL_JOB_TMP": str(created_dirs["tmp"]),
                "PYTHONDONTWRITEBYTECODE": "1",
                "PATH": str(created_dirs["bin"]) + os.pathsep + base_path,
            })
            writer = HeartbeatWriter(
                heartbeat_path,
                job_id=job_id,
                interval=self.heartbeat_interval,
            )
            writer.start()
            try:
                enriched = replace(
                    spec,
                    env=environment,
                    on_process_start=writer.record_child,
                )
                result = self.inner.run(enriched)
            finally:
                writer.stop()
            if writer.error is not None:
                raise RuntimeAdapterError(f"worker heartbeat failed: {writer.error}")
            if not staged_output.exists():
                raise RuntimeAdapterError("runner completed without creating the staged output")
            return result
        except RuntimeAdapterError:
            raise
        except OSError as exc:
            raise RuntimeAdapterError(f"real runner isolation setup failed: {type(exc).__name__}") from exc
        finally:
            self._cleanup_owned(job_root)
