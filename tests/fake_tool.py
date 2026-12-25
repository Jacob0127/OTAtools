"""Synthetic M2 tool used only by tests. It never touches real keys or OTA inputs."""

from __future__ import annotations

import json
import sys
import time
import zipfile
from pathlib import Path

FAKE_FORMAT = "otatool-fake-artifact-v1"


def option_value(args: list[str], flag: str) -> str:
    index = args.index(flag)
    return args[index + 1]


def main() -> int:
    args = sys.argv[1:]
    key_prefix = Path(option_value(args, "-k"))
    private_key = Path(str(key_prefix) + ".pk8")
    certificate = Path(str(key_prefix) + ".x509.pem")
    if not private_key.is_file() or not certificate.is_file():
        print("fake key overlay is missing", file=sys.stderr, flush=True)
        return 4
    if key_prefix.parent.name != "overlay":
        print("fake key was not injected into a job-private overlay", file=sys.stderr, flush=True)
        return 5

    if "-d" in args:
        operation = "downgrade_wipe"
    elif "-o" in args:
        operation = "downgrade_keep"
    elif "-b" in args:
        operation = "upgrade_delta"
    else:
        operation = "full"
    output = Path(args[-1])
    target_path = Path(option_value(args, "-t"))
    target_bytes = target_path.read_bytes()

    print(f"BEGIN {operation}", flush=True)
    print("KEY_OVERLAY_PRESENT", flush=True)
    if b"FAIL_NONZERO" in target_bytes:
        print("SYNTHETIC_NONZERO_FAILURE", file=sys.stderr, flush=True)
        return 3
    if b"SLEEP_LONG" in target_bytes:
        print("SLEEPING", flush=True)
        time.sleep(30)
        return 0
    if b"WAIT_CANCEL" in target_bytes:
        print("READY_TO_CANCEL", flush=True)
        time.sleep(30)
        return 0
    if b"BAD_ZIP" in target_bytes:
        output.write_bytes(b"not-a-zip")
        print("WROTE_BAD_ARTIFACT", flush=True)
        return 0

    marker = {
        "format": FAKE_FORMAT,
        "operation": operation,
        "key_overlay_present": True,
    }
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("otatool-fake-artifact.json", json.dumps(marker, sort_keys=True))
        archive.writestr("payload/fake-package.bin", target_bytes)
    print("WROTE_FAKE_ARTIFACT", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
