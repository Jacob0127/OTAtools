from __future__ import annotations

import copy
import hashlib
import io
import json
import os
import sys
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from otatool.cli import main
from otatool.models import Operation
from otatool.preflight import SystemProbe
from otatool.profile import load_profile


def sha256_bytes(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_fake_workspace(
    root: Path,
    *,
    verified: bool = False,
    operations: Sequence[Operation] = tuple(Operation),
    min_free_bytes: int = 1,
) -> dict[str, Any]:
    root = Path(root).resolve()
    source_project = root / "aosp"
    sys_dir = source_project / "out" / "system"
    out_dir = root / "out"
    key_dir = root / "keys"
    tools_dir = root / "toolchain"
    tool_bin_dir = tools_dir / "bin"
    tool_path = tool_bin_dir / "ota_from_target_files"
    inputs_dir = root / "inputs"
    for directory in (sys_dir, out_dir, key_dir, tool_bin_dir, inputs_dir):
        directory.mkdir(parents=True, exist_ok=True)

    base_package = inputs_dir / "base.pac"
    target_package = inputs_dir / "target.pac"
    base_package.write_bytes(b"fake-base-package\n")
    target_package.write_bytes(b"fake-target-package\n")
    tools_archive = root / "otatools.zip"
    tools_archive.write_bytes(b"fake-otatools-archive\n")
    tool_path.write_bytes(b"#!/bin/sh\nexit 0\n")
    if os.name != "nt":
        tool_path.chmod(0o755)
    sentinel = key_dir / "releasekey.pk8"
    sentinel.write_bytes(b"FAKE-KEY-SENTINEL-DO-NOT-READ\n")
    (key_dir / "releasekey.x509.pem").write_bytes(b"FAKE-PUBLIC-SENTINEL\n")

    outputs = {
        operation.value: "{out_dir}/" + operation.value + ".zip"
        for operation in operations
    }
    data: dict[str, Any] = {
        "schema_version": 1,
        "profile_id": "sprd-a17-test",
        "platform": "sprd",
        "android_major": 17,
        "soc": "sharkl-test",
        "source_project": str(source_project),
        "sys_dir": str(sys_dir),
        "out_dir": str(out_dir),
        "lunch": "a17_test-userdebug",
        "tools_archive": str(tools_archive),
        "tools_sha256": sha256_bytes(tools_archive),
        "key_dir": str(key_dir),
        "jobs": 4,
        "supported_operations": [operation.value for operation in operations],
        "verified": verified,
        "min_free_bytes": min_free_bytes,
        "toolchain": {
            "toolchain_version": 1,
            "tools_dir": str(tools_dir),
            "executable": {
                "path": "{tools_dir}/bin/ota_from_target_files",
                "sha256": sha256_bytes(tool_path),
            },
            "cwd": "{out_dir}",
            "key_prefix": "releasekey",
            "outputs": outputs,
            "write_dirs": ["{out_dir}"],
        },
    }
    profile_path = root / "profile.json"
    profile_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "root": root,
        "data": data,
        "profile_path": profile_path,
        "profile": load_profile(profile_path),
        "source_project": source_project,
        "sys_dir": sys_dir,
        "out_dir": out_dir,
        "key_dir": key_dir,
        "tools_dir": tools_dir,
        "tool_path": tool_path,
        "tools_archive": tools_archive,
        "base_package": base_package,
        "target_package": target_package,
        "key_sentinel": sentinel,
    }


def rewrite_profile(workspace: dict[str, Any], data: dict[str, Any] | None = None) -> Path:
    if data is not None:
        workspace["data"] = copy.deepcopy(data)
    workspace["profile_path"].write_text(
        json.dumps(workspace["data"], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    workspace["profile"] = load_profile(workspace["profile_path"])
    return workspace["profile_path"]


def run_cli(argv: Sequence[str]) -> tuple[int, dict[str, Any], str]:
    output = io.StringIO()
    exit_code = main(list(argv), stdout=output)
    text = output.getvalue()
    return exit_code, json.loads(text), text


def input_args(workspace: dict[str, Any], operation: str) -> list[str]:
    args = [
        "--profile",
        str(workspace["profile_path"]),
        "--operation",
        operation,
        "--input",
        "target_package=" + str(workspace["target_package"]),
    ]
    if operation != "full":
        args.extend(["--input", "base_package=" + str(workspace["base_package"])])
    return args


def check_by_id(envelope: dict[str, Any], check_id: str) -> dict[str, Any]:
    for check in envelope["checks"]:
        if check["check_id"] == check_id:
            return check
    raise AssertionError(f"check {check_id!r} not found")


def tree_snapshot(root: Path) -> dict[str, Any]:
    snapshot: dict[str, Any] = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_dir():
            snapshot[relative] = ("dir", None)
        else:
            snapshot[relative] = ("file", sha256_bytes(path))
    return snapshot


class FreeSpaceProbe(SystemProbe):
    def __init__(self, free_bytes: int) -> None:
        self.free_bytes = free_bytes

    def disk_usage(self, path: str) -> Any:
        real = super().disk_usage(path)
        return type(real)(real.total, max(0, real.total - self.free_bytes), self.free_bytes)


class DenyAccessProbe(SystemProbe):
    def __init__(self, denied: dict[str, int]) -> None:
        self.denied = {str(Path(path).resolve()): mode for path, mode in denied.items()}

    def access(self, path: str, mode: int) -> bool:
        resolved = str(Path(path).resolve())
        denied_mode = self.denied.get(resolved)
        if denied_mode is not None and (mode & denied_mode):
            return False
        return super().access(path, mode)


class KeySpyProbe(SystemProbe):
    def __init__(self, key_dir: Path) -> None:
        self.key_dir = str(Path(key_dir).resolve())
        self.stat_calls: list[str] = []
        self.access_calls: list[tuple[str, int]] = []
        self.hash_calls: list[str] = []

    def stat(self, path: str) -> os.stat_result:
        self.stat_calls.append(str(path))
        return super().stat(path)

    def access(self, path: str, mode: int) -> bool:
        self.access_calls.append((str(path), mode))
        return super().access(path, mode)

    def sha256(self, path: str) -> str:
        self.hash_calls.append(str(path))
        return super().sha256(path)
