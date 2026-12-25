from __future__ import annotations

import json
import sys
import zipfile
from dataclasses import replace
from pathlib import Path
from typing import Any

from tests.helpers import make_fake_workspace

from otatool.artifacts import (
    FAKE_ARTIFACT_FORMAT,
    FAKE_MARKER_NAME,
    FakeArtifactValidator,
    StagedArtifactPublisher,
)
from otatool.engine import JobEngine
from otatool.job_store import JobStore
from otatool.keys import FakeKeyInjector
from otatool.models import Operation, PackageRequest
from otatool.runner import ProcessSpec, SubprocessRunner
from otatool.toolchain import ContentAddressedToolchainStore, ToolchainSnapshot

FAKE_TOOL_SOURCE = Path(__file__).resolve().with_name("fake_tool.py")


def create_fake_zip(path: Path, operation: str, *, marker: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        if marker:
            archive.writestr(
                FAKE_MARKER_NAME,
                json.dumps({"format": FAKE_ARTIFACT_FORMAT, "operation": operation}),
            )
        archive.writestr("payload/fake.bin", b"fake artifact payload\n")


def make_request(
    workspace: dict[str, Any],
    operation: Operation,
    *,
    target_content: bytes | None = None,
) -> PackageRequest:
    if target_content is not None:
        workspace["target_package"].write_bytes(target_content)
    inputs = {"target_package": str(workspace["target_package"])}
    if operation is not Operation.FULL:
        inputs["base_package"] = str(workspace["base_package"])
    return PackageRequest(profile=workspace["profile"], operation=operation, inputs=inputs)


class FakePythonToolRunner:
    """Test harness that launches the read-only fake Python tool via SubprocessRunner."""

    def __init__(self) -> None:
        self.inner = SubprocessRunner()
        self.last_spec: ProcessSpec | None = None

    def run(self, spec: ProcessSpec):
        self.last_spec = spec
        wrapped = replace(spec, argv=(sys.executable, *spec.argv))
        return self.inner.run(wrapped)


def build_fake_engine(
    root: Path,
    *,
    verified: bool = True,
    key_injector: Any | None = None,
    runner: Any | None = None,
) -> dict[str, Any]:
    workspace = make_fake_workspace(root / "workspace", verified=verified)
    cache_root = root / "cache"
    toolchain_store = ContentAddressedToolchainStore(cache_root)
    snapshot = toolchain_store.import_files(
        toolchain_id="fake-ota",
        toolchain_version=1,
        executable_path="bin/fake_tool.py",
        files={"bin/fake_tool.py": FAKE_TOOL_SOURCE},
    )
    jobs_root = root / "jobs"
    injector = key_injector or FakeKeyInjector()
    harness = runner or FakePythonToolRunner()
    job_store = JobStore(jobs_root)
    engine = JobEngine(
        jobs_root=jobs_root,
        toolchain_store=toolchain_store,
        key_injector=injector,
        runner=harness,
        validator=FakeArtifactValidator(),
        publisher=StagedArtifactPublisher(),
    )
    return {
        "root": root,
        "workspace": workspace,
        "cache_root": cache_root,
        "toolchain_store": toolchain_store,
        "snapshot": snapshot,
        "jobs_root": jobs_root,
        "job_store": job_store,
        "injector": injector,
        "runner": harness,
        "engine": engine,
    }
