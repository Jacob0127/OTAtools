from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path
from typing import Any

from otatool.real_ota import (
    AB_CARE_MAP_MEMBER,
    AB_METADATA_MEMBER,
    AB_METADATA_PB_MEMBER,
    AB_OTACERT_MEMBER,
    AB_PAYLOAD_MEMBER,
    AB_PAYLOAD_PROPERTIES_MEMBER,
)


SYNTHETIC_TOOL_FILES: dict[str, bytes] = {
    "build/make/tools/releasetools/ota_from_pac_files": b"#!/bin/sh\nexit 0\n",
    "build/make/tools/releasetools/target_files_from_pac": b"#!/usr/bin/env python3\nprint('synthetic')\n",
    "out/host/linux-x86/bin/ota_from_target_files": b"SYNTHETIC-ELF-OTA\n",
    "out/host/linux-x86/bin/add_img_to_target_files": b"SYNTHETIC-ELF-ADD-IMG\n",
    "out/host/linux-x86/bin/avbtool": b"SYNTHETIC-ELF-AVB\n",
}

SYNTHETIC_SUPPORT_FILES: dict[str, bytes] = {
    "Guide.txt": b"synthetic Guide.txt for local adapter tests\n",
    "out_system/Guide.txt": b"synthetic out_system Guide.txt for A17 policy tests\n",
    "build/device/Guide.txt": b"synthetic build/device data\n",
    "device/generic/board.txt": b"synthetic device data\n",
    "out/host/linux-x86/framework/signapk.jar": b"SYNTHETIC SIGNED JAR PLACEHOLDER\n",
}


def create_synthetic_prebuilt_toolchain(root: Path) -> dict[str, Any]:
    root.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}
    required: dict[str, str] = {}
    for relative, content in {**SYNTHETIC_TOOL_FILES, **SYNTHETIC_SUPPORT_FILES}.items():
        path = root.joinpath(*relative.split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        paths[relative] = path
        if relative in SYNTHETIC_TOOL_FILES:
            required[relative] = hashlib.sha256(content).hexdigest()
            try:
                path.chmod(0o755)
            except OSError:
                pass
    key_like = {
        "build/target/product/security/platform.pk8": b"FAKE-DEFAULT-PK8-MUST-NOT-COPY",
        "build/target/product/security/platform.x509.pem": b"FAKE-DEFAULT-PEM-MUST-NOT-COPY",
        "T817/T817_B16_V04_20261201.pac": b"FAKE-PAC-EXCLUDED-ROOT",
        "release_T817/releasekey.pk8": b"FAKE-RELEASE-KEY-MUST-NOT-COPY",
    }
    for relative, content in key_like.items():
        path = root.joinpath(*relative.split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return {
        "root": root,
        "paths": paths,
        "required": required,
        "principal": "build/make/tools/releasetools/ota_from_pac_files",
        "key_like": key_like,
    }


def create_synthetic_ab_ota_zip(
    path: Path,
    operation: str = "full",
    *,
    certificate_bytes: bytes = b"SYNTHETIC-PUBLIC-CERTIFICATE\n",
    metadata_overrides: dict[str, str | None] | None = None,
    properties_overrides: dict[str, str | None] | None = None,
    omit_members: set[str] | None = None,
    empty_payload_member: str | None = None,
    extra_members: dict[str, bytes] | None = None,
    compression: int = zipfile.ZIP_DEFLATED,
) -> dict[str, Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    metadata = {
        "ota-type": "AB",
        "pre-device": "T817",
        "post-sdk-level": "36",
        "post-build": "ALLDOCUBE/iPlay80Mini/T817:16/BP2A.250605.031.A3/20261201:user/release-keys",
        "post-build-incremental": "20261201",
        "post-security-patch-level": "2026-11-05",
    }
    if operation == "upgrade_delta":
        metadata.update({
            "pre-build": "ALLDOCUBE/iPlay80Mini/T817:16/BP2A.250605.031.A3/20261117:user/release-keys",
            "pre-build-incremental": "20261117",
        })
    for key, value in (metadata_overrides or {}).items():
        if value is None:
            metadata.pop(key, None)
        else:
            metadata[key] = value
    properties = {
        "FILE_SIZE": "4096",
        "METADATA_SIZE": "512",
        "FILE_HASH": "a" * 64,
        "METADATA_HASH": "b" * 64,
    }
    for key, value in (properties_overrides or {}).items():
        if value is None:
            properties.pop(key, None)
        else:
            properties[key] = value
    metadata_bytes = ("\n".join(f"{key}={value}" for key, value in metadata.items()) + "\n").encode("utf-8")
    properties_bytes = ("\n".join(f"{key}={value}" for key, value in properties.items()) + "\n").encode("utf-8")
    members: dict[str, bytes] = {
        AB_METADATA_MEMBER: metadata_bytes,
        AB_METADATA_PB_MEMBER: b"" if empty_payload_member == AB_METADATA_PB_MEMBER else b"SYNTHETIC metadata.pb\n",
        AB_OTACERT_MEMBER: certificate_bytes,
        AB_CARE_MAP_MEMBER: b"" if empty_payload_member == AB_CARE_MAP_MEMBER else b"SYNTHETIC care_map.pb\n",
        AB_PAYLOAD_MEMBER: b"" if empty_payload_member == AB_PAYLOAD_MEMBER else b"SYNTHETIC AB payload\n",
        AB_PAYLOAD_PROPERTIES_MEMBER: properties_bytes,
    }
    if extra_members:
        members.update(extra_members)
    for omitted in omit_members or set():
        members.pop(omitted, None)
    with zipfile.ZipFile(path, "w", compression=compression) as archive:
        for name, content in members.items():
            archive.writestr(name, content)
    return {
        "path": path,
        "metadata": metadata,
        "properties": properties,
        "certificate_bytes": certificate_bytes,
        "certificate_sha256": hashlib.sha256(certificate_bytes).hexdigest(),
    }


def write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
