# OTAtool M3 226 真实端到端验收 runbook（待执行计划）

状态：计划，不是实测。本文件不表示已在 226 执行，也不授权访问 226、读取真实 key、下载/部署软件或刷机。只有架构师在 lead 完成 Python 3.11+ 运行时部署与 M0 文档 erratum/差异确认后，另行指派 lead 才能按本 runbook 执行。实际路径、版本与哈希以执行时负责人回报为准。

本 runbook 基于 work/ota-integration-v3@79e863ea953ca0822530896389d0062d09894821（164 tests OK，skipped=2）。执行时不得访问 SPRD 源树写入、修改系统目录、共享缓存或旧 evidence job；不复制参考 ota_tool。

## 1. 执行标识与路径

由负责人分配唯一 run-id；示例占位不是实际已创建目录。先确认目标不存在：

    RUN_ID=m3-e2e-<owner-assigned-run-id>
    AUTHORIZED_ROOT=/work/work1/xiaowei
    RUN_ROOT="$AUTHORIZED_ROOT/ota_jobs/$RUN_ID"
    RUNTIME_PY="$AUTHORIZED_ROOT/ota_runtime/python-3.11/bin/python3"
    ARCHIVE_NAME=otatool-v3-src.tar.gz
    ARCHIVE_REMOTE="$RUN_ROOT/src/$ARCHIVE_NAME"
    SRC_ROOT="$RUN_ROOT/src/tree"
    A17_PROFILE="$SRC_ROOT/examples/profile.a17-t1057-real.json"
    A16_PROFILE="$SRC_ROOT/examples/profile.a16-kubi-t817-real.json"
    A17_TOOLS="$AUTHORIZED_ROOT/OTAtools/A17_otatools"
    V01_PAC="$A17_TOOLS/T1057/T1057_B17_V01_20261126.pac"
    V02_PAC="$A17_TOOLS/T1057/T1057_B17_V02_20261205.pac"
    KEY_DIR="$AUTHORIZED_ROOT/4_sprd17/SYS/vendor/sprd/release/apk_key"
    VERIFIER_ARCHIVE="$AUTHORIZED_ROOT/4_sprd17/VND/out_merge/android_others_artifacts/ussi_arm64_full_64only-unisoc_release-userdebug-gms/split_build_otatools.zip"

硬前置：RUNTIME_PY 必须实际存在、可执行且版本 >= 3.11；若仍是 M0 盘点的 /usr/bin/python3 3.6.9，立即停止并回报 Python blocker，不得降级代码或绕过 doctor 的 3.11+ 要求。

## 2. 本地 Windows 制作纯源码投送包

在制作包的 Windows 工作树（建议同一 v3 源码，不是含未提交文件的目录）执行 PowerShell。输出放在 TEMP，不把 tar.gz 写回 Git 工作树：

    $Repo = 'C:\Users\admin38\orca\workspaces\OTAtools\ota-m3-runbook'
    if (-not (Test-Path "$Repo\.git") -and -not (Test-Path "$Repo\src\otatool\engine.py")) {
      throw 'Repo path is not the expected OTAtools worktree'
    }
    $Out = Join-Path $env:TEMP 'otatool-v3-src.tar.gz'
    if (Test-Path $Out) { Remove-Item -LiteralPath $Out }
    tar.exe -czf $Out -C $Repo --exclude=.git --exclude=__pycache__ --exclude='*.pyc' --exclude='*.pyo' --exclude='.pytest_cache' --exclude='.venv' --exclude='*.tar.gz' --exclude='*.zip' --exclude='*.pac' --exclude='*.apk' --exclude='*.jar' --exclude='*.so' --exclude='*.dll' --exclude='*.exe' --exclude='*.pk8' --exclude='*.pem' --exclude='*.jks' --exclude='*.keystore' --exclude='*.p12' README.md src schemas examples docs tests
    if ($LASTEXITCODE -ne 0) { throw 'tar packaging failed' }
    $Listing = tar.exe -tzf $Out
    if ($LASTEXITCODE -ne 0) { throw 'tar listing failed' }
    $Bad = $Listing | Select-String -Pattern '(^|/)\.git(/|$)|__pycache__|\.pyc$|\.pyo$|\.tar\.gz$|\.zip$|\.pac$|\.apk$|\.jar$|\.pk8$|\.pem$|\.jks$|\.keystore$|\.p12$|(^|/)\.\.(/|$)'
    if ($Bad) { $Bad; throw 'source bundle contains a forbidden path/artifact' }
    $Sum = Get-FileHash -Algorithm SHA256 -LiteralPath $Out
    "LOCAL_ARCHIVE=$Out"
    "LOCAL_SHA256=$($Sum.Hash.ToLower())"
    "LOCAL_BYTES=$((Get-Item -LiteralPath $Out).Length)"

只包含 README、src、schemas、examples、docs、tests 的文本源码和脱敏 JSON；不得包含 .git、缓存、构建产物、真实 OTAtools/PAC/APK/ZIP/JAR/密钥或大型二进制。脚本、样例、测试中的 FAKE/synthetic 标记仅是源码字符串，不是真实 key。记录 LOCAL_SHA256 与字节数，交给已授权的 lead 投送流程；不要直接 SSH 或连接未授权主机。

## 3. 226 新 job 落盘、验哈希与解压

仅在负责人批准的新 RUN_ROOT 内操作，先确认 RUN_ROOT 不存在，再创建 0700 目录。把已投送的 tar.gz 放到 ARCHIVE_REMOTE（即 RUN_ROOT/src/otatool-v3-src.tar.gz），不要写源树或旧 job：

    set -euo pipefail
    umask 077
    test ! -e "$RUN_ROOT"
    mkdir -m 0700 "$RUN_ROOT"
    mkdir -m 0700 "$RUN_ROOT/src" "$RUN_ROOT/manifests" "$RUN_ROOT/bin" "$RUN_ROOT/manifests/cli"
    mkdir -m 0700 "$RUN_ROOT/runtime" "$RUN_ROOT/runtime/home" "$RUN_ROOT/runtime/tmp" "$RUN_ROOT/runtime/cache"
    test "$(sha256sum "$ARCHIVE_REMOTE" | awk '{print $1}')" = "<LOCAL_SHA256>"
    test "$(stat -c '%s' "$ARCHIVE_REMOTE")" = "<LOCAL_BYTES>"

在解压前用获批 Python 3.11+ 只读检查 tar 成员类型、路径和上限；拒绝绝对路径、..、链接/设备/硬链、非允许 top-level、超过 1 MiB 的单文件或成员数超过 5000。不得使用未检查的递归解包：

    PYTHONDONTWRITEBYTECODE=1 "$RUNTIME_PY" - "$ARCHIVE_REMOTE" <<'PY'
    import sys, tarfile
    allowed = {"README.md", "src", "schemas", "examples", "docs", "tests"}
    with tarfile.open(sys.argv[1], "r:gz") as tf:
        members = tf.getmembers()
        if not members or len(members) > 5000:
            raise SystemExit("TAR_MEMBER_BUDGET")
        for item in members:
            name = item.name.rstrip("/")
            parts = name.split("/")
            if not name or name.startswith("/") or ".." in parts or parts[0] not in allowed:
                raise SystemExit("TAR_UNSAFE_PATH: " + item.name)
            if not item.isfile() and not item.isdir():
                raise SystemExit("TAR_NON_REGULAR_MEMBER: " + item.name)
            if item.isfile() and item.size > 1024 * 1024:
                raise SystemExit("TAR_FILE_TOO_LARGE: " + item.name)
    print("TAR_PRECHECK_OK")
    PY

确认打印 TAR_PRECHECK_OK 后，再解压到全新 SRC_ROOT，并记录解压树哈希。PYTHONDONTWRITEBYTECODE=1 必须贯穿所有后续命令，防止在投送源树生成 __pycache__：

    test ! -e "$SRC_ROOT"
    mkdir -m 0700 "$SRC_ROOT"
    tar -xzf "$ARCHIVE_REMOTE" -C "$SRC_ROOT" --no-same-owner --no-same-permissions
    chmod -R a-w "$SRC_ROOT"
    find "$SRC_ROOT" -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum > "$RUN_ROOT/manifests/delivered-source-files.sha256"
    sha256sum "$ARCHIVE_REMOTE" "$RUN_ROOT/manifests/delivered-source-files.sha256" > "$RUN_ROOT/manifests/intake-hashes.txt"
    test -f "$SRC_ROOT/src/otatool/engine.py"
    test -f "$SRC_ROOT/examples/profile.a17-t1057-real.json"
    test -f "$SRC_ROOT/docs/profiles/a17_ota_signature_verification_contract.json"

## 4. 运行时环境与 CLI 只读检查

外层 Python 仅使用已批准运行时和投送源码；HOME/TMPDIR/cache 指向本 run root，cwd 为 RUN_ROOT。CLI 只产生 stdout JSON，把审计副本记录到新 run 的 manifests/cli，不创建业务输出目录：

    set -euo pipefail
    cd "$RUN_ROOT"
    export PYTHONPATH="$SRC_ROOT/src"
    export PYTHONDONTWRITEBYTECODE=1
    export HOME="$RUN_ROOT/runtime/home"
    export TMPDIR="$RUN_ROOT/runtime/tmp"
    export TEMP="$RUN_ROOT/runtime/tmp"
    export TMP="$RUN_ROOT/runtime/tmp"
    export XDG_CACHE_HOME="$RUN_ROOT/runtime/cache"
    umask 077

    "$RUNTIME_PY" --version | tee "$RUN_ROOT/manifests/cli/python-version.txt"
    "$RUNTIME_PY" -m otatool doctor --profile "$A17_PROFILE" > "$RUN_ROOT/manifests/cli/doctor-a17.json"
    "$RUNTIME_PY" -m otatool doctor --profile "$A16_PROFILE" > "$RUN_ROOT/manifests/cli/doctor-a16.json"
    "$RUNTIME_PY" -m otatool profile validate --profile "$A17_PROFILE" > "$RUN_ROOT/manifests/cli/profile-a17.json"
    "$RUNTIME_PY" -m otatool profile validate --profile "$A16_PROFILE" > "$RUN_ROOT/manifests/cli/profile-a16.json"

A17 profile 期望 supported=[full, upgrade_delta, downgrade_wipe, downgrade_keep]、verified=true；A16 profile 期望 only full/upgrade_delta verified，两降级 blocked。任何命令非零退出立即停止并保留该 JSON；退出码 3 profile/schema 错、4 unverified 执行拒绝、5 preflight/blocked、7 wipe 二次确认缺失、15 policy/adapter/verifier unavailable。

CLI 无真实 run 子命令。真实执行只能走第 5 节 JobEngine Python API。以下 preflight/plan 是只读检查与 dry-run，必须先全部 rc=0；输出目录尚不存在是期望状态：

    "$RUNTIME_PY" -m otatool preflight --profile "$A17_PROFILE" --operation full --input target_package="$V02_PAC" --output-dir "$RUN_ROOT/results/full/out" > "$RUN_ROOT/manifests/cli/preflight-full.json"
    "$RUNTIME_PY" -m otatool package plan --profile "$A17_PROFILE" --operation full --input target_package="$V02_PAC" --output-dir "$RUN_ROOT/results/full/out" > "$RUN_ROOT/manifests/cli/plan-full.json"

    "$RUNTIME_PY" -m otatool preflight --profile "$A17_PROFILE" --operation upgrade_delta --input base_package="$V01_PAC" --input target_package="$V02_PAC" --output-dir "$RUN_ROOT/results/upgrade_delta/out" > "$RUN_ROOT/manifests/cli/preflight-upgrade-delta.json"
    "$RUNTIME_PY" -m otatool package plan --profile "$A17_PROFILE" --operation upgrade_delta --input base_package="$V01_PAC" --input target_package="$V02_PAC" --output-dir "$RUN_ROOT/results/upgrade_delta/out" > "$RUN_ROOT/manifests/cli/plan-upgrade-delta.json"

    "$RUNTIME_PY" -m otatool preflight --profile "$A17_PROFILE" --operation downgrade_wipe --input base_package="$V02_PAC" --input target_package="$V01_PAC" --output-dir "$RUN_ROOT/results/downgrade_wipe/out" > "$RUN_ROOT/manifests/cli/preflight-downgrade-wipe.json"
    "$RUNTIME_PY" -m otatool package plan --profile "$A17_PROFILE" --operation downgrade_wipe --input base_package="$V02_PAC" --input target_package="$V01_PAC" --output-dir "$RUN_ROOT/results/downgrade_wipe/out" > "$RUN_ROOT/manifests/cli/plan-downgrade-wipe.json"

    "$RUNTIME_PY" -m otatool preflight --profile "$A17_PROFILE" --operation downgrade_keep --input base_package="$V02_PAC" --input target_package="$V01_PAC" --output-dir "$RUN_ROOT/results/downgrade_keep/out" > "$RUN_ROOT/manifests/cli/preflight-downgrade-keep.json"
    "$RUNTIME_PY" -m otatool package plan --profile "$A17_PROFILE" --operation downgrade_keep --input base_package="$V02_PAC" --input target_package="$V01_PAC" --output-dir "$RUN_ROOT/results/downgrade_keep/out" > "$RUN_ROOT/manifests/cli/plan-downgrade-keep.json"

注意输入角色：upgrade_delta 为 base_package=V01(旧) -> target_package=V02(新)；两降级为 base_package=V02(较新) -> target_package=V01(较旧)。dry-run 的 A17 argv 应为共同 tool -p sharkl5pro -k <key_prefix> 后：full -t V02；upgrade -b V01 -t V02；wipe -d -b V02 -t V01；keep -o -b V02 -t V01。退出码 5 的 A16 downgrade 是预期拒绝，不在本 226 run 执行 A16 真包；本轮真实作业仅 A17 四类。

## 5. job-local 真实 M3 编排脚本（保存到 RUN_ROOT/bin，不写入投送源树）

把下面代码保存为 "$RUN_ROOT/bin/run_a17_e2e.py"（mode 0700）。脚本只 import 投送源码里的真实 adapter；不 import tests、FakeKeyInjector、FakeArtifactValidator、VirtualFakeRunner 或 A17EvidenceFactProbe。它交互读取 wipe 二次确认，不把原始确认值写入日志或 manifest。

    #!/usr/bin/env python3
    from __future__ import annotations
    import getpass
    import hashlib
    import importlib
    import inspect
    import json
    import os
    import sys
    from pathlib import Path, PurePosixPath

    from otatool.artifacts import StagedArtifactPublisher
    from otatool.engine import JobEngine
    from otatool.errors import (
        ArtifactValidationError, ExternalVerifierUnavailableError,
        OtaToolError, SignatureVerificationError,
    )
    from otatool.external import OpenSSLCertificateService
    from otatool.gates import ExecutionConfirmation
    from otatool.job_store import atomic_write_json
    from otatool.models import Operation, PackageRequest
    from otatool.profile import is_within, load_profile
    from otatool.real_keys import RealKeyInjector
    from otatool.real_ota import RealOtaValidator
    from otatool.real_runner import RealRunnerAdapter
    from otatool.real_toolchain import PrebuiltImportPolicy, RealToolchainImporter
    from otatool.real_verifier import ContractSignatureVerifier
    from otatool.toolchain import ContentAddressedToolchainStore

    KEY_SUFFIXES = (".pk8", ".pem", ".key", ".jks", ".keystore", ".p12")
    TRANSIENT = ("toolchain", "private", "work", "staging", "verifier", "bin", "home", "tmp", "cache", "cancel.requested", "heartbeat.json")

    class RecordingRealOtaValidator:
        def __init__(self, inner):
            if type(inner).__name__ != "RealOtaValidator":
                raise RuntimeError("recording wrapper requires the real RealOtaValidator")
            self.inner = inner

        def validate(self, staged_path, operation):
            op = operation if isinstance(operation, Operation) else Operation(operation)
            report = self.inner.validate(staged_path, op, raise_on_invalid=False)
            job_dir = Path(staged_path).parent.parent
            evidence_dir = job_dir / "evidence"
            evidence_dir.mkdir(mode=0o700, exist_ok=True)
            if os.name == "posix":
                os.chmod(evidence_dir, 0o700)
            atomic_write_json(
                evidence_dir / "real-ota-validation.json",
                {
                    "adapter": "RealOtaValidator",
                    "recording_wrapper": "RecordingRealOtaValidator",
                    "operation": op.value,
                    "report": report.to_dict(),
                },
                mode=0o600,
            )
            if report.valid:
                return report
            if not report.structure_valid:
                raise ArtifactValidationError("real OTA structure validation failed", details=report.to_dict())
            if report.signature_verification_status == "blocked":
                raise ExternalVerifierUnavailableError("real OTA signature verification blocked", details=report.to_dict())
            raise SignatureVerificationError("independent OTA signature verification failed", details=report.to_dict())

    def sha256_file(path):
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def key_remaining(job_dir):
        count = 0
        for path in job_dir.rglob("*"):
            if path.is_file() and (path.suffix.lower() in KEY_SUFFIXES or "releasekey" in path.name):
                count += 1
        return count

    def main(run_root_arg, src_root_arg):
        run_root = Path(run_root_arg).resolve(strict=True)
        src_root = Path(src_root_arg).resolve(strict=True)
        profile = load_profile(src_root / "examples" / "profile.a17-t1057-real.json")
        authorized = Path(profile.runtime["authorized_root"]).resolve(strict=True)
        if run_root.parent != (authorized / "ota_jobs").resolve(strict=True):
            raise RuntimeError("run root is not a fresh directory directly under authorized ota_jobs")
        if not run_root.name.startswith("m3-e2e-"):
            raise RuntimeError("run root must use owner-assigned m3-e2e-<run-id> name")
        for protected in [profile.key_dir, profile.toolchain.tools_dir, profile.evidence["evidence_job_root"], *profile.evidence["immutable_evidence_job_roots"]]:
            if is_within(str(run_root), protected, allow_equal=True) or is_within(protected, str(run_root), allow_equal=True):
                raise RuntimeError("run root overlaps a protected source/key/evidence path")
        for name in ("jobs", "results", "cache"):
            if os.path.lexists(str(run_root / name)):
                raise RuntimeError("run root is not fresh: " + name + " already exists")

        manifests = run_root / "manifests"
        manifests.mkdir(mode=0o700, exist_ok=True)
        module_names = [
            "otatool.engine", "otatool.external", "otatool.real_toolchain", "otatool.real_keys",
            "otatool.real_runner", "otatool.real_ota", "otatool.real_verifier", "otatool.job_store",
        ]
        provenance = {
            "python_executable": sys.executable,
            "python_version": sys.version.split()[0],
            "profile_id": profile.profile_id,
            "profile_schema_version": profile.schema_version,
            "source_root": str(src_root),
            "adapter_classes": ["RealToolchainImporter", "RealKeyInjector", "RealRunnerAdapter", "RealOtaValidator", "ContractSignatureVerifier", "JobEngine"],
            "module_source_files": {},
        }
        for name in module_names:
            module = importlib.import_module(name)
            source = Path(inspect.getsourcefile(module)).resolve(strict=True)
            if not is_within(str(source), str(src_root)):
                raise RuntimeError("module resolved outside delivered source tree: " + name)
            provenance["module_source_files"][name] = {"path": str(source), "sha256": sha256_file(source)}
        if provenance["python_version"].split(".")[0] != "3" or tuple(int(x) for x in provenance["python_version"].split(".")[:2]) < (3, 11):
            raise RuntimeError("Python 3.11+ runtime required")
        atomic_write_json(manifests / "adapter-provenance.json", provenance)

        principal_rel = str(PurePosixPath(profile.toolchain.executable.path).relative_to(PurePosixPath(profile.toolchain.tools_dir)))
        required = {principal_rel: profile.toolchain.executable.sha256}
        for tool in profile.toolchain.supporting_tools.values():
            required[tool.relative_path] = tool.sha256
        policy = PrebuiltImportPolicy(
            include_roots=("build", "device", "out", "out_system", "Guide.txt"),
            exclude_roots=("T1057", "release_T1057"),
            required_executables=required,
            enforce_posix_modes=True,
        )
        cache = ContentAddressedToolchainStore(run_root / "cache")
        importer = RealToolchainImporter(cache, policy=policy)
        imported = importer.import_prebuilt_directory(
            profile.toolchain.tools_dir,
            toolchain_id="a17-t1057-e2e",
            toolchain_version=profile.toolchain.toolchain_version,
            executable_path=principal_rel,
        )
        atomic_write_json(manifests / "toolchain-import.json", imported.manifest.to_dict())
        snapshot = imported.snapshot

        openssl = OpenSSLCertificateService(openssl_binary="/usr/bin/openssl")
        key_injector = RealKeyInjector(
            key_dir=profile.key_dir,
            key_prefix=profile.toolchain.key_prefix,
            expected_certificate_fingerprint=profile.signing_certificate_fingerprint,
            expected_certificate_fingerprint_algorithm=profile.signing_certificate_fingerprint_algorithm,
            expected_public_key_spki_sha256=profile.signing_public_key_spki_sha256,
            certificate_service=openssl,
        )
        runner = RealRunnerAdapter.from_verified_profile(profile, mktemp_binary="/bin/mktemp")
        contract_verifier = ContractSignatureVerifier.from_profile(profile)
        real_validator = RealOtaValidator(
            expected_otacert_fingerprint=profile.signing_certificate_fingerprint,
            expected_otacert_fingerprint_algorithm=profile.signing_certificate_fingerprint_algorithm,
            expected_device=profile.project_facts["target_product"],
            expected_sdk_level=int(profile.project_facts["sdk"]),
            expected_android_release=profile.android_major,
            expected_build_type=profile.project_facts["package_build_type"],
            certificate_service=openssl,
            signature_verifier=contract_verifier,
        )
        recorder = RecordingRealOtaValidator(real_validator)
        engine = JobEngine(
            jobs_root=run_root / "jobs",
            toolchain_store=importer,
            key_injector=key_injector,
            runner=runner,
            validator=recorder,
            publisher=StagedArtifactPublisher(),
        )

        tools = profile.toolchain.tools_dir
        v01 = tools + "/T1057/T1057_B17_V01_20261126.pac"
        v02 = tools + "/T1057/T1057_B17_V02_20261205.pac"
        order = (Operation.FULL, Operation.UPGRADE_DELTA, Operation.DOWNGRADE_WIPE, Operation.DOWNGRADE_KEEP)
        summary = {
            "run_id": run_root.name,
            "profile_id": profile.profile_id,
            "toolchain_fingerprint": snapshot.fingerprint,
            "toolchain_id": imported.manifest.toolchain_id,
            "jobs": [],
            "complete": False,
        }
        for index, operation in enumerate(order, start=1):
            if operation is Operation.FULL:
                inputs = {"target_package": v02}
            elif operation is Operation.UPGRADE_DELTA:
                inputs = {"base_package": v01, "target_package": v02}
            else:
                inputs = {"base_package": v02, "target_package": v01}
            output_dir = run_root / "results" / operation.value / "out"
            if os.path.lexists(str(output_dir)):
                raise RuntimeError("output_dir is not fresh: " + str(output_dir))
            confirmation = None
            typed_token = None
            if operation is Operation.DOWNGRADE_WIPE:
                typed_token = getpass.getpass("Enter explicit wipe second-confirmation token (hidden): ")
                confirmation = ExecutionConfirmation(token=typed_token, method="interactive-getpass")
            request = PackageRequest(
                profile=profile,
                operation=operation,
                inputs=inputs,
                output_dir=str(output_dir),
            )
            manifest = engine.execute(
                request,
                snapshot,
                confirmation=confirmation,
                timeout_seconds=1200,
                job_id=f"a17-{operation.value}-e2e-{index}",
            )
            typed_token = None
            confirmation = None
            job_dir = run_root / "jobs" / manifest.job_id
            audit = {
                "job_id": manifest.job_id,
                "key_remaining": key_remaining(job_dir),
                "transient_remaining": [name for name in TRANSIENT if os.path.lexists(str(job_dir / name))],
                "validation_report": str(job_dir / "evidence" / "real-ota-validation.json"),
                "manifest_present": (job_dir / "manifest.json").is_file(),
            }
            audit["cleanup_complete"] = manifest.cleanup.status.value == "complete"
            audit["ok"] = audit["key_remaining"] == 0 and not audit["transient_remaining"] and audit["cleanup_complete"]
            summary["jobs"].append({"manifest": manifest.to_dict(), "audit": audit})
            atomic_write_json(manifests / "e2e-summary.json", summary)
            print(json.dumps({"job_id": manifest.job_id, "state": manifest.state.value, "exit_code": manifest.exit_code, "output_path": manifest.output_path, "output_hashes": manifest.output_hashes, "audit": audit}, ensure_ascii=False, indent=2))
            if manifest.state.value != "SUCCEEDED" or manifest.exit_code != 0 or not audit["ok"]:
                return 1
        summary["complete"] = True
        atomic_write_json(manifests / "e2e-summary.json", summary)
        return 0

    if __name__ == "__main__":
        if len(sys.argv) != 3:
            raise SystemExit("usage: run_a17_e2e.py RUN_ROOT SRC_ROOT")
        try:
            raise SystemExit(main(sys.argv[1], sys.argv[2]))
        except OtaToolError as exc:
            print(json.dumps({"ok": False, "code": exc.code, "exit_code": int(exc.exit_code), "message": exc.message}, ensure_ascii=False))
            raise SystemExit(int(exc.exit_code))
        except Exception as exc:
            print(json.dumps({"ok": False, "code": "RUNBOOK_ORCHESTRATOR_FAILED", "exception_type": type(exc).__name__, "message": str(exc)}, ensure_ascii=False))
            raise SystemExit(70)

说明：外层脚本仅作 job-local 编排与证据记录；实际构建/签名/结构/签名验证全由 OTAtool 源码中的真实 adapter 完成。若 lead 不接受 job-local 记录包装，可直接注入 RealOtaValidator，但必须额外保存其返回值报告哈希，否则 JobEngine v3 只把 output_hash/size 写入 manifest，不会自动持久化完整 validation evidence。

执行脚本（必须交互式终端，确保 wipe token 输入不回显）：

    chmod 0700 "$RUN_ROOT/bin/run_a17_e2e.py"
    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$SRC_ROOT/src" HOME="$RUN_ROOT/runtime/home" TMPDIR="$RUN_ROOT/runtime/tmp" TEMP="$RUN_ROOT/runtime/tmp" TMP="$RUN_ROOT/runtime/tmp" XDG_CACHE_HOME="$RUN_ROOT/runtime/cache" "$RUNTIME_PY" "$RUN_ROOT/bin/run_a17_e2e.py" "$RUN_ROOT" "$SRC_ROOT"

脚本按 full -> upgrade_delta -> downgrade_wipe -> downgrade_keep 顺序；任一步 FAILED/CANCELLED、非零退出、cleanup 不完整或 KEY_REMAINING!=0 立即停止，不自动重试或复用本 run root。wipe 只有 getpass 隐藏输入；正确 token 由 ExecutionGate 校验，manifest 只记录 required/provided/method/confirmed_at/token_sha256，不存原值；错误/空 token 为退出码 7 且不创建 job 目录。keep 不提示 wipe token，且 RealOtaValidator 必须看到无 ota-wipe、无 POWERWASH 才通过。

## 6. 四类真实作业、顺序、预算与磁盘

所有 JobEngine job 均在同一个全新 RUN_ROOT 下，但使用独立 jobs/<job-id> 与 results/<operation>/out；不复用 /work/work1/xiaowei/ota_jobs/a17-20261225-1921-t1057、a17-downgrade-20261225-200326、m0-20261225-1820-a16kubi 或任何旧 out。profile immutable roots 与 real runner authorized_root/输出检查一起 fail-closed。

输入只读大小：V01_20261126 5,919,933,527 bytes（SHA af5125f9...061062）；V02_20261205 5,926,245,463 bytes（SHA 9937ee4f...d121f）。它们只被 preflight 读取哈希与真实工具读取，不复制进新 run root。

下表大小为 M0 c884a7d 已实测参考，耗时是 M0 build + verifier 两项；新 run 必须记录实际值，不能把参考哈希硬编码成 fake 输出：

| 顺序 | 操作 | 固定 argv 语义 | 参考输出 / bytes / SHA-256 | M0 build+verify | 新 run 估算 wall |
| --- | --- | --- | --- | --- | --- |
| 1 | full | -t V02 | full_T1057_V02_20261205.zip / 4,032,995,401 / adc07c3a...c9965 | 233.86 + 33.14 s | 5-8 min |
| 2 | upgrade_delta | -b V01 -t V02 | diff_T1057_V01toV02.zip / 102,348,959 / 1fa7b66e...deefca2b7 | 251.53 + 1.33 s | 5-8 min |
| 3 | downgrade_wipe | -d -b V02 -t V01 | downgrade_wipe_T1057_V02toV01.zip / 96,316,004 / a4ce8952...a9d010f5b0 | 275.37 + 1.12 s | 5-8 min |
| 4 | downgrade_keep | -o -b V02 -t V01 | downgrade_keep_T1057_V02toV01.zip / 96,315,977 / c2f7a957...8b8bdefde3523 | 278.07 + 1.12 s | 5-8 min |

M0 四类 build+verify 合计约 1,076.4 s（17.94 min）；加上每次 preflight 对 5.9/11.8 GB PAC 的流式哈希、CAS scan/import、job 私有 toolchain 复制、cleanup 与外层证据，计划预算 25-45 min，若磁盘/CPU 竞争则按实际延长，不能把估算当实测。

磁盘建议：在创建新 run root 前用 df -B1 记录 free bytes，要求至少 12 GiB（12,884,901,888 bytes）。保守分解：四输出合计 4,327,976,341 bytes（4.031 GiB）；CAS 上限2 GiB + 每 job materialized 上限2 GiB（顺序执行，job 后清理副本，CAS 保留）=4 GiB 最坏；verifier 24,719,502 bytes、logs/manifests/源码/evidence 预留约256 MiB；操作系统与新目录 reserve 至少1 GiB，另有约2 GiB 安全余量。RealToolchainImporter 默认单文件<=512 MiB、总字节<=2 GiB、文件数<=20,000、写前 free>=所需+1 GiB reserve，不满足 fail-closed；超出时不得放宽，停止并回报。

## 7. 签名 verifier 与真实依赖

真实独立 verifier 源路径：

    /work/work1/xiaowei/4_sprd17/VND/out_merge/android_others_artifacts/ussi_arm64_full_64only-unisoc_release-userdebug-gms/split_build_otatools.zip

provisioning 条件与实测契约事实：源归档 mode664、744,032,684 bytes、SHA-256 fcab5332714fa8aa51d8b731d55a04469ee738bb268594bc03152066d5540c1d；只取 ZIP 精确单一条目 bin/check_ota_package_signature；提取二进制 24,719,502 bytes、SHA-256 91a3b81abfe2702d9a938613d833fdbb7caadcaf4b3b0c039653e1d391b8d893、ELF64 little-endian x86-64、job/verifier 内 mode0700。Provisioner 仅写 fresh job/verifier；目标已存在、源缺失/symlink、归档大小/哈希不符、条目缺失/重复/加密/目录/链接、二进制大小/SHA/ELF 不符均 fail-closed 并原子清理。也支持显式授权只读二进制路径直接复制到 job/verifier，仍执行相同 SHA/大小/ELF 校验。

固定 verifier argv 没有 flags：<job_root>/verifier/check_ota_package_signature <public_certificate_path> <ota_archive_path>。cwd=job root；HOME=job/home、TMPDIR/TEMP/TMP=job/tmp、XDG_CACHE_HOME=job/cache、PYTHONDONTWRITEBYTECODE=1，PATH 首位=job/toolchain/out/host/linux-x86/bin；缺该目录/上下文非 fresh fail-closed。成功必须 rc=0 且 stdout 逐行 fullmatch ^Whole package signature VERIFIED$ 与 ^Payload signatures VERIFIED$；可选 ^Digest: ([0-9a-f]{64})$ 写入 signed_data_sha256_digest。只存 rc、markers、digest、stdout/stderr SHA-256 与输入/二进制哈希，不存 stdout/stderr 原文、不存 key 内容；finally 清理 verifier/home/tmp/cache，JobStore transient 也含 verifier。

系统依赖按脱敏盘点复核：/usr/bin/openssl 1.1.1、/bin/mktemp coreutils 8.28、/usr/bin/unzip 6.00、zip 3.0、bash 4.4.20、Java 1.8.0_362、glibc 2.27。RealKeyInjector/RealOtaValidator 默认 /usr/bin/openssl；RealRunnerAdapter 默认 /bin/mktemp。Verifier provisioning 使用 Python 3.11 标准库 zipfile 提取，不依赖外部 unzip；unzip 仅可做输出包只读复核。缺失/不可执行即停止，不安装或修改系统。

A17 RealToolchainImporter include 策略：include_roots=(build, device, out, out_system, Guide.txt)；exclude_roots=(T1057, release_T1057)；key-like 后缀（.pk8/.pem/.key/.jks/.keystore/.p12）与 .pac 排除；required_executables 为 profile 主入口 +六项 supporting_tools（target_files_from_pac、ota_from_target_files、add_img_to_target_files、avbtool、delta_generator、signapk_jar），全部按 profile SHA/大小/可执行位核对；symlink、特殊文件、缺必需项、POSIX execute bit 缺失、预算失败均 fail-closed。

## 8. 验收证据与“真实 adapter 而非 fake”的证明

每个成功 job 至少保留并校验：

1. jobs/<job-id>/manifest.json 与 state.json：CREATED->PREFLIGHT->PREPARING->RUNNING->VERIFYING->SUCCEEDED；operation、profile_id=a17-t1057、profile_verified=true、process_returncode=0、exit_code=0、input_hashes、toolchain_fingerprint、signing_certificate_fingerprint（A17 40-hex x509_der_sha1）、output_path/output_hashes/output_size_bytes、cleanup.status=complete。wipe manifest confirmation.required/provided=true 且仅 token_sha256；keep required=false。
2. jobs/<job-id>/logs/stdout.log 与 stderr.log：由真实 SubprocessRunner/RealRunnerAdapter 流式落盘；RealRunnerAdapter 自有 bin/home/tmp/cache/heartbeat 已 finally 清理。签名 verifier 只记 SHA/markers/digest，不落原文。
3. jobs/<job-id>/evidence/real-ota-validation.json（由 runbook 的 RecordingRealOtaValidator 写）：adapter=RealOtaValidator，structure_valid=true，signature_verified=true，real_ota_validated=true，checks 列表，metadata 的 device/SDK/build 与 wipe/keep 字段、POWERWASH 语义，embedded otacert 指纹算法和值，signature.evidence.provisioning.source_kind=readonly_archive_member、binary_sha256=91a3...、fixed argv order、matched markers、signed_data_sha256_digest、stdout/stderr SHA。该文件与 manifest 分开持久化，补足 JobEngine v3 未自动保存完整 validation 对象的 observability 边界。
4. manifests/adapter-provenance.json：获批 Python 实际路径与版本；从投送 SRC_ROOT 解析到的真实 engine/real_toolchain/real_keys/real_runner/real_ota/real_verifier 模块源文件路径和 SHA-256；若路径不在投送树或版本非3.11+，脚本在创建工作前失败。
5. manifests/toolchain-import.json：RealToolchainImporter 的稳定文件清单、关键 executable/脚本 SHA、排除 key-like/PAC 计数、总字节与 toolchain fingerprint；应与 manifest.toolchain_id/fingerprint 一致，且 job runtime.tool_executable_path 指向 job/toolchain 下真实 ota_from_pac_files。
6. manifest.runtime.key_injection 只含公开 certificate_fingerprint、算法 x509_der_sha1 与 SPKI SHA-256；无 fake sentinel、无私钥字节。manifest/log/evidence/cache 无真实私钥内容。脚本 summary 的 key_remaining=0 只扫描新 job 目录，不扫描源 key_dir。
7. 每 job cleanup 后 transient_remaining=[]：toolchain/private/work/staging/verifier/bin/home/tmp/cache/cancel.requested/heartbeat.json 全部不存在；源 key_dir 只做 stat/access，不 open/list。

证据完成后执行外部只读复核（只读新 run 与输入，不写源树/旧 job；不得打印 key 内容）：

    for out in \
      "$RUN_ROOT/results/full/out/full_T1057_V02_20261205.zip" \
      "$RUN_ROOT/results/upgrade_delta/out/diff_T1057_V01toV02.zip" \
      "$RUN_ROOT/results/downgrade_wipe/out/downgrade_wipe_T1057_V02toV01.zip" \
      "$RUN_ROOT/results/downgrade_keep/out/downgrade_keep_T1057_V02toV01.zip"; do
      unzip -tq "$out" > "$RUN_ROOT/manifests/zip-$(basename "$out").test.log"
      sha256sum "$out"
    done > "$RUN_ROOT/manifests/output-sha256.txt"

    find "$RUN_ROOT/jobs" -type f \( -name '*.pk8' -o -name '*.pem' -o -name '*.key' -o -name '*.jks' -o -name '*.keystore' -o -name '*.p12' -o -name '*releasekey*' \) -print > "$RUN_ROOT/manifests/key-files-in-jobs.txt"
    test ! -s "$RUN_ROOT/manifests/key-files-in-jobs.txt"
    find "$RUN_ROOT/jobs" "$RUN_ROOT/manifests" -type f ! -path "$RUN_ROOT/manifests/evidence-sha256.txt" -print0 | LC_ALL=C sort -z | xargs -0 sha256sum > "$RUN_ROOT/manifests/evidence-sha256.txt"

源树/工具/key 目录只读复核采用元数据 inventory，不读取或枚举 key_dir 内部。新 run root 创建后、执行前保存 before；全部结束后保存 after，逐项比较 hash：

    inventory() {
      label="$1"; root="$2"; out="$3"
      {
        printf 'ROOT\t%s\n' "$label"
        find "$root" -xdev \( -path "$KEY_DIR" -o -path "$A17_TOOLS/release_T1057" -o -name '*.pk8' -o -name '*.pem' -o -name '*.key' -o -name '*.jks' -o -name '*.keystore' -o -name '*.p12' \) -prune -o -printf '%p\t%y\t%m\t%s\t%u\t%g\t%T@\n' 2>/dev/null | LC_ALL=C sort
        stat -c 'KEY_DIR_STAT\t%F\t%a\t%s\t%u\t%g\t%Y' "$KEY_DIR"
      } | sha256sum | awk '{print $1}' > "$out"
    }

    inventory source "$AUTHORIZED_ROOT/4_sprd17" "$RUN_ROOT/manifests/inventory-source-before.txt"
    inventory tools "$A17_TOOLS" "$RUN_ROOT/manifests/inventory-tools-before.txt"
    inventory a16-evidence "$AUTHORIZED_ROOT/ota_jobs/m0-20261225-1820-a16kubi" "$RUN_ROOT/manifests/inventory-a16-before.txt"
    inventory a17-evidence-main "$AUTHORIZED_ROOT/ota_jobs/a17-20261225-1921-t1057" "$RUN_ROOT/manifests/inventory-a17-main-before.txt"
    inventory a17-evidence-downgrade "$AUTHORIZED_ROOT/ota_jobs/a17-downgrade-20261225-200326" "$RUN_ROOT/manifests/inventory-a17-downgrade-before.txt"

全部结束后在相同 shell 用相同函数保存 after，并对每个 before/after 做 cmp 相等检查：

    inventory source "$AUTHORIZED_ROOT/4_sprd17" "$RUN_ROOT/manifests/inventory-source-after.txt"
    inventory tools "$A17_TOOLS" "$RUN_ROOT/manifests/inventory-tools-after.txt"
    inventory a16-evidence "$AUTHORIZED_ROOT/ota_jobs/m0-20261225-1820-a16kubi" "$RUN_ROOT/manifests/inventory-a16-after.txt"
    inventory a17-evidence-main "$AUTHORIZED_ROOT/ota_jobs/a17-20261225-1921-t1057" "$RUN_ROOT/manifests/inventory-a17-main-after.txt"
    inventory a17-evidence-downgrade "$AUTHORIZED_ROOT/ota_jobs/a17-downgrade-20261225-200326" "$RUN_ROOT/manifests/inventory-a17-downgrade-after.txt"
    cmp "$RUN_ROOT/manifests/inventory-source-before.txt" "$RUN_ROOT/manifests/inventory-source-after.txt"
    cmp "$RUN_ROOT/manifests/inventory-tools-before.txt" "$RUN_ROOT/manifests/inventory-tools-after.txt"
    cmp "$RUN_ROOT/manifests/inventory-a16-before.txt" "$RUN_ROOT/manifests/inventory-a16-after.txt"
    cmp "$RUN_ROOT/manifests/inventory-a17-main-before.txt" "$RUN_ROOT/manifests/inventory-a17-main-after.txt"
    cmp "$RUN_ROOT/manifests/inventory-a17-downgrade-before.txt" "$RUN_ROOT/manifests/inventory-a17-downgrade-after.txt"

完成全部 after 与外部只读复核后，重新计算最终 evidence 清单（排除自身，避免自引用）：

    find "$RUN_ROOT/jobs" "$RUN_ROOT/manifests" -type f ! -path "$RUN_ROOT/manifests/evidence-sha256.txt" -print0 | LC_ALL=C sort -z | xargs -0 sha256sum > "$RUN_ROOT/manifests/evidence-sha256.txt"

inventory 的哈希变化或 any job 非 SUCCEEDED/cleanup/KEY_REMAINING!=0 均使本次验收失败，保留证据并回报架构师，不自动修复/重跑覆盖。

真实 adapter 的辨识要点：manifest toolchain_id/fingerprint 与 toolchain-import.json 一致且非 fake；真实 RealRunnerAdapter 产生 job-private toolchain cwd 与受控环境、真实 ota_from_pac_files 日志；RealKeyInjector 的 x509_der_sha1/SPKI 记录而非 FakeKeyInjector；real-ota-validation.json 来自 RealOtaValidator 且包含 ContractSignatureVerifier provisioning/固定 argv/精确 markers，不是 FakeArtifactValidator。任何 tests/ 下 fake/probe 类均不在运行路径；若 adapter-provenance 模块源路径不在 SRC_ROOT，直接判失败而非接受该次结果。

## 9. 失败处理与最终回报

退出码按 CLI/JobEngine 稳定表：3 profile/schema，4 未 verified，5 preflight/blocked，7 wipe confirmation，8 工具非零/执行失败，9 timeout，10 cancelled，11 产物结构/签名/发布失败，14 cleanup 失败，15 policy/verifier unavailable。任一非零或 manifest!=SUCCEEDED 立即停止后续操作；保留新 run 内 manifest/log/evidence，不删除失败证据，不改 input/key/source，不自动重试。修复或重试由负责人分配全新 m3-e2e-<new-run-id>。

最终 lead 只回传脱敏摘要：run-id、源码 tar SHA/字节、Python 路径/版本、adapter-provenance 与 toolchain-import 哈希、四 job manifest 关键字段/输出实际大小与 SHA、validation report 哈希与 signature digest、cleanup/KEY_REMAINING=0、output/evidence/inventory 前后比较、耗时、磁盘实际峰值与 free bytes、所有偏离/故障。不得回传私钥、口令、key 文件字节或 verifier stdout/stderr 原文。设备刷机/安装与设备端 wipe/keep、A16 降级、source/lunch/make、reference diff 字节等同、AVB 设备信任链不因本 runbook 自动开放。

本 runbook 自检要求：JSON 样例类代码可 py_compile；所有 226 命令只写新 RUN_ROOT；任何本地/226 真实写入仍需负责人另行授权并指派 lead 执行。
