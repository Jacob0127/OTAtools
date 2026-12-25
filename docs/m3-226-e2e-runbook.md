# OTAtool M3 226 真实端到端验收 runbook（v7 正式入口，待全新运行根执行）

状态：计划，不是实测。负责人已批准并部署 standalone Python 3.11.18；本文件仍不表示 v7 已在 226 执行真实 M3 E2E，也不授权本执行者访问 226、读取真实 key 或刷机。v5 在 m3-e2e-20261225-01 的 Linux 全套单测 fail-closed；v6 在 m3-e2e-20261225-02 的 Linux 全套 unittest 实测 rc0（Ran 190 tests，failures/errors/skip=0），但第一个正式 full package run 被 RealOtaValidator 误认顶层 metadata.pb 的假阴性以 rc11 fail-closed；生成进程 returncode=0、staged 4,032,995,401 bytes、SHA-256 adc07c3a...c9965 与 M0 一致，后续 upgrade/wipe/keep 与 verifier 停止。旧 -01/-02 运行根与证据保持只读，不复用、不覆盖。v7 修复真实 A17 六成员布局与读取路径后，真实执行由架构师分配全新的 m3-e2e-<run-id> job_root/out_dir 并另行指派 lead 在 226 执行；先跑全套单测且 Linux 无失败，再顺序执行四类真实 package run。实际 runtime 路径与哈希以部署 manifest/执行时复核为准。

正式产品入口是 otatool package run（RealPackageExecutor），本 runbook 不再使用 job-local 244 行辅助脚本。v4 基于 v3 79e863e 增加正式入口、真实 adapter 接线、产品验证报告持久化与 provenance；v5 基于 v4 8865e4e 消费 work/ota-m0-real-chain@7b861f7 Item58 erratum，纠正 A16/A17 的 X.509 SHA-256、DER SHA-1、SPKI SHA-256 与 verifier signed-data digest 口径；v6 基于 v5 f09c09e 修复 POSIX 只读 job-private 清理并统一 SYMLINK_FORBIDDEN / SPECIAL_FILE_FORBIDDEN；v7 基于 v6 f70fe04 和 M3 -02 只读证据修复 A17 真实六成员 AB 布局。旧 work/ota-m3-runbook@0aa56a9 仅保留为历史验收辅助，不是产品入口。不复制参考 ota_tool。

## 1. 已就绪 runtime 与执行标识

负责人已批准部署并验证：

    RUNTIME_PY=/work/work1/xiaowei/ota_runtime/python-3.11/bin/python3

部署事实：Python 3.11.18；实体 python3.11 40,999,585 bytes、SHA-256 2d40b6bb...d46c；libpython SHA-256 7350535c...0b83；ldd 无缺失、最高 GLIBC 依赖 2.17；标准库 imports 通过；runtime manifest mode0600、SHA-256 e04d4e...34bd；runtime 约144 MB；证据 commit 492ddf1。Python 3.11+ 不再是未就绪 blocker；lead 仍需只读复核实际版本/哈希，不能用 M0 系统 /usr/bin/python3 3.6.9 启动正式入口。真实 M3 E2E 尚待架构师分配新 job_root/output_dir 并指派 lead。

    RUN_ID=m3-e2e-<owner-assigned-run-id>
    AUTHORIZED_ROOT=/work/work1/xiaowei
    RUN_ROOT="$AUTHORIZED_ROOT/ota_jobs/$RUN_ID"
    ARCHIVE_NAME=otatool-v7-src.tar.gz
    ARCHIVE_REMOTE="$RUN_ROOT/src/$ARCHIVE_NAME"
    SRC_ROOT="$RUN_ROOT/src/tree"
    A17_PROFILE="$SRC_ROOT/examples/profile.a17-t1057-real.json"
    A16_PROFILE="$SRC_ROOT/examples/profile.a16-kubi-t817-real.json"
    A17_TOOLS="$AUTHORIZED_ROOT/OTAtools/A17_otatools"
    V01_PAC="$A17_TOOLS/T1057/T1057_B17_V01_20261126.pac"
    V02_PAC="$A17_TOOLS/T1057/T1057_B17_V02_20261205.pac"
    KEY_DIR="$AUTHORIZED_ROOT/4_sprd17/SYS/vendor/sprd/release/apk_key"
    VERIFIER_ARCHIVE="$AUTHORIZED_ROOT/4_sprd17/VND/out_merge/android_others_artifacts/ussi_arm64_full_64only-unisoc_release-userdebug-gms/split_build_otatools.zip"

## 2. 本地 Windows 制作纯源码投送包

在制作包的 Windows v7 工作树执行 PowerShell。输出仅放 TEMP，不回写 Git 工作树：

    $Repo = 'C:\Users\admin38\orca\workspaces\OTAtools\ota-integration-v7'
    if (-not (Test-Path "$Repo\src\otatool\real_execution.py")) {
      throw 'Repo path is not the expected v7 worktree'
    }
    $Out = Join-Path $env:TEMP 'otatool-v7-src.tar.gz'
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

只有 README/src/schemas/examples/docs/tests 文本源码和脱敏 JSON；不含 .git、缓存、构建产物、真实 key、PAC/APK/ZIP/JAR 或大型二进制。记录 LOCAL_SHA256/字节，交给授权投送流程；不要裸 SSH 或连接未授权主机。

## 3. 226 新 job 落盘、验哈希、预检与只读解压

仅在负责人批准的新 RUN_ROOT 内操作。确认目标不存在，创建 0700 目录，投送 tar 只落 ARCHIVE_REMOTE：

    set -euo pipefail
    umask 077
    test ! -e "$RUN_ROOT"
    mkdir -m 0700 "$RUN_ROOT"
    mkdir -m 0700 "$RUN_ROOT/src" "$RUN_ROOT/manifests" "$RUN_ROOT/manifests/cli" "$RUN_ROOT/manifests/runs"
    mkdir -m 0700 "$RUN_ROOT/runtime" "$RUN_ROOT/runtime/home" "$RUN_ROOT/runtime/tmp" "$RUN_ROOT/runtime/cache"
    test "$(sha256sum "$ARCHIVE_REMOTE" | awk '{print $1}')" = "<LOCAL_SHA256>"
    test "$(stat -c '%s' "$ARCHIVE_REMOTE")" = "<LOCAL_BYTES>"

由已批准 RUNTIME_PY 在解压前只读检查成员类型/路径/预算；拒绝绝对/..、链接/设备/硬链、非允许 top-level、单文件 >1 MiB 或成员 >5000：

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

确认 TAR_PRECHECK_OK 后解压到全新 SRC_ROOT 并只读化；后续贯穿 PYTHONDONTWRITEBYTECODE=1：

    test ! -e "$SRC_ROOT"
    mkdir -m 0700 "$SRC_ROOT"
    tar -xzf "$ARCHIVE_REMOTE" -C "$SRC_ROOT" --no-same-owner --no-same-permissions
    chmod -R a-w "$SRC_ROOT"
    find "$SRC_ROOT" -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum > "$RUN_ROOT/manifests/delivered-source-files.sha256"
    sha256sum "$ARCHIVE_REMOTE" "$RUN_ROOT/manifests/delivered-source-files.sha256" > "$RUN_ROOT/manifests/intake-hashes.txt"
    test -f "$SRC_ROOT/src/otatool/real_execution.py"
    test -f "$SRC_ROOT/examples/profile.a17-t1057-real.json"

## 4. 已部署运行时的环境与只读 CLI 检查

正式入口必须由批准 runtime 启动；外层 HOME/TMP/cache 指向本 run root，cwd 为 RUN_ROOT：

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
    sha256sum "$(readlink -f "$RUNTIME_PY")" > "$RUN_ROOT/manifests/cli/python-executable-sha256.txt"
    "$RUNTIME_PY" -m otatool doctor --profile "$A17_PROFILE" > "$RUN_ROOT/manifests/cli/doctor-a17.json"
    "$RUNTIME_PY" -m otatool doctor --profile "$A16_PROFILE" > "$RUN_ROOT/manifests/cli/doctor-a16.json"
    "$RUNTIME_PY" -m otatool profile validate --profile "$A17_PROFILE" > "$RUN_ROOT/manifests/cli/profile-a17.json"
    "$RUNTIME_PY" -m otatool profile validate --profile "$A16_PROFILE" > "$RUN_ROOT/manifests/cli/profile-a16.json"

期望 Python 版本3.11.18且 doctor 的 runtime.python 为 PYTHON_SUPPORTED；实体 SHA 与部署 manifest 2d40b6bb...d46c 对照。A17 supported=full,upgrade_delta,downgrade_wipe,downgrade_keep、verified=true；A16 仅 full/upgrade_delta verified、降级 blocked。任何非零退出立即停止并保留 JSON；3 profile/schema、4 unverified、5 preflight/blocked、7 wipe confirmation、15 policy。

以下只读 preflight/package plan 全部 rc=0 后才进入正式 run；输出目录此时应尚不存在。它们不创建业务输出或作业：

    "$RUNTIME_PY" -m otatool preflight --profile "$A17_PROFILE" --operation full --input target_package="$V02_PAC" --output-dir "$RUN_ROOT/results/full/out" > "$RUN_ROOT/manifests/cli/preflight-full.json"
    "$RUNTIME_PY" -m otatool package plan --profile "$A17_PROFILE" --operation full --input target_package="$V02_PAC" --output-dir "$RUN_ROOT/results/full/out" > "$RUN_ROOT/manifests/cli/plan-full.json"
    "$RUNTIME_PY" -m otatool preflight --profile "$A17_PROFILE" --operation upgrade_delta --input base_package="$V01_PAC" --input target_package="$V02_PAC" --output-dir "$RUN_ROOT/results/upgrade_delta/out" > "$RUN_ROOT/manifests/cli/preflight-upgrade-delta.json"
    "$RUNTIME_PY" -m otatool package plan --profile "$A17_PROFILE" --operation upgrade_delta --input base_package="$V01_PAC" --input target_package="$V02_PAC" --output-dir "$RUN_ROOT/results/upgrade_delta/out" > "$RUN_ROOT/manifests/cli/plan-upgrade-delta.json"
    "$RUNTIME_PY" -m otatool preflight --profile "$A17_PROFILE" --operation downgrade_wipe --input base_package="$V02_PAC" --input target_package="$V01_PAC" --output-dir "$RUN_ROOT/results/downgrade_wipe/out" > "$RUN_ROOT/manifests/cli/preflight-downgrade-wipe.json"
    "$RUNTIME_PY" -m otatool package plan --profile "$A17_PROFILE" --operation downgrade_wipe --input base_package="$V02_PAC" --input target_package="$V01_PAC" --output-dir "$RUN_ROOT/results/downgrade_wipe/out" > "$RUN_ROOT/manifests/cli/plan-downgrade-wipe.json"
    "$RUNTIME_PY" -m otatool preflight --profile "$A17_PROFILE" --operation downgrade_keep --input base_package="$V02_PAC" --input target_package="$V01_PAC" --output-dir "$RUN_ROOT/results/downgrade_keep/out" > "$RUN_ROOT/manifests/cli/preflight-downgrade-keep.json"
    "$RUNTIME_PY" -m otatool package plan --profile "$A17_PROFILE" --operation downgrade_keep --input base_package="$V02_PAC" --input target_package="$V01_PAC" --output-dir "$RUN_ROOT/results/downgrade_keep/out" > "$RUN_ROOT/manifests/cli/plan-downgrade-keep.json"

输入角色：upgrade base=V01旧 -> target=V02新；两降级 base=V02较新 -> target=V01较旧。dry-run argv 共同前缀 tool -p sharkl5pro -k <key_prefix>，full -t V02；upgrade -b V01 -t V02；wipe -d -b V02 -t V01；keep -o -b V02 -t V01。A16 降级不在本 run 执行。

## 5. 正式 package run 四类执行

不再保存或调用 runbook 编排脚本；每类都由同一正式产品 CLI 执行。jobs_dir 使用新 RUN_ROOT/jobs（第一个 run 由 JobStore 创建为0700，后续顺序复用），每类独立 job-id 与独立新 results/<operation>/out。stdout JSON 与安全 stderr human 摘要分别保存到 manifests/runs，真实子进程 stdout/stderr 原文仍保存在 jobs/<job-id>/logs。

### 5.1 full（先执行）

    "$RUNTIME_PY" -m otatool package run --profile "$A17_PROFILE" --operation full --input target_package="$V02_PAC" --output-dir "$RUN_ROOT/results/full/out" --jobs-dir "$RUN_ROOT/jobs" --job-id a17-full-e2e --timeout-seconds 1200 > "$RUN_ROOT/manifests/runs/full.json" 2> "$RUN_ROOT/manifests/runs/full.human.log"

### 5.2 upgrade_delta（full 成功后）

    "$RUNTIME_PY" -m otatool package run --profile "$A17_PROFILE" --operation upgrade_delta --input base_package="$V01_PAC" --input target_package="$V02_PAC" --output-dir "$RUN_ROOT/results/upgrade_delta/out" --jobs-dir "$RUN_ROOT/jobs" --job-id a17-upgrade-delta-e2e --timeout-seconds 1200 > "$RUN_ROOT/manifests/runs/upgrade-delta.json" 2> "$RUN_ROOT/manifests/runs/upgrade-delta.human.log"

### 5.3 downgrade_wipe（优先隐藏 TTY 交互确认）

    "$RUNTIME_PY" -m otatool package run --profile "$A17_PROFILE" --operation downgrade_wipe --input base_package="$V02_PAC" --input target_package="$V01_PAC" --output-dir "$RUN_ROOT/results/downgrade_wipe/out" --jobs-dir "$RUN_ROOT/jobs" --job-id a17-downgrade-wipe-e2e --timeout-seconds 1200 > "$RUN_ROOT/manifests/runs/downgrade-wipe.json" 2> "$RUN_ROOT/manifests/runs/downgrade-wipe.human.log"

该命令仅在 preflight 通过后由真实 TTY 隐藏 getpass 读取所需二次确认；输入不回显、不出现在 argv/env/JSON/human log/manifest 原文，manifest 只记 token_sha256。无真实 TTY 时 CLI fail-closed 退出15，不应伪称交互成功。自动化需由授权受控标准输入只提供一行并加 --wipe-confirmation-stdin；令牌由操作者从批准渠道临时隐藏读取，不能写在本 runbook、脚本、命令行值、环境明文或 shell history。错误/空 token 退出7，正确前不创建 cache/jobs/output。若未确认/失败立即停止后续操作。

### 5.4 downgrade_keep（仅前一步成功后；不读任何确认输入）

    "$RUNTIME_PY" -m otatool package run --profile "$A17_PROFILE" --operation downgrade_keep --input base_package="$V02_PAC" --input target_package="$V01_PAC" --output-dir "$RUN_ROOT/results/downgrade_keep/out" --jobs-dir "$RUN_ROOT/jobs" --job-id a17-downgrade-keep-e2e --timeout-seconds 1200 > "$RUN_ROOT/manifests/runs/downgrade-keep.json" 2> "$RUN_ROOT/manifests/runs/downgrade-keep.human.log"

keep 不请求 wipe token，不接受 --wipe-confirmation-stdin（误加退出2），不把 -o 冒充直接 wipe/keep 布尔量；RealOtaValidator 必须看到 ota-downgrade=yes、无 ota-wipe、无 POWERWASH 才通过。四条命令由 set -euo pipefail 的同一 shell 顺序执行，任一非零停止，不自动重试/不重用本 run root。作业查看/取消/stale 清理继续使用正式命令：

    "$RUNTIME_PY" -m otatool job list --jobs-dir "$RUN_ROOT/jobs"
    "$RUNTIME_PY" -m otatool job show --jobs-dir "$RUN_ROOT/jobs" --job-id a17-full-e2e
    "$RUNTIME_PY" -m otatool job cancel --jobs-dir "$RUN_ROOT/jobs" --job-id ACTIVE_JOB_ID
    "$RUNTIME_PY" -m otatool job clean --jobs-dir "$RUN_ROOT/jobs" --job-id TERMINAL_OR_STALE_JOB_ID --stale-after-seconds 86400

## 6. 范围、预算与磁盘

四类各自独立 jobs/a17-<operation>-e2e 与 results/<operation>/out；不覆盖、不复用 /work/work1/xiaowei/ota_jobs/a17-20261225-1921-t1057、a17-downgrade-20261225-200326、m0-20261225-1820-a16kubi 或任何旧 out。正式 CLI 的 immutable evidence roots、jobs/cache/output 路径和非覆盖发布共同 fail-closed。

输入只读 V01=5,919,933,527 bytes（SHA af5125f9...061062），V02=5,926,245,463 bytes（SHA 9937ee4f...d121f）。M0 c884a7d 参考输出/耗时如下；新 run 记录实际值，不硬编码期望哈希：

| 顺序 | 操作 | 固定语义 | M0 参考输出 / bytes / SHA-256 | M0 build+verify | 新 run 估算 |
| --- | --- | --- | --- | --- | --- |
| 1 | full | -t V02 | full_T1057_V02_20261205.zip / 4,032,995,401 / adc07c3a...c9965 | 233.86+33.14 s | 5-8 min |
| 2 | upgrade_delta | -b V01 -t V02 | diff_T1057_V01toV02.zip / 102,348,959 / 1fa7b66e...deefca2b7 | 251.53+1.33 s | 5-8 min |
| 3 | downgrade_wipe | -d -b V02 -t V01 | downgrade_wipe_T1057_V02toV01.zip / 96,316,004 / a4ce8952...a9d010f5b0 | 275.37+1.12 s | 5-8 min |
| 4 | downgrade_keep | -o -b V02 -t V01 | downgrade_keep_T1057_V02toV01.zip / 96,315,977 / c2f7a957...8b8bdefde3523 | 278.07+1.12 s | 5-8 min |

M0 build+verify 合计约1,076.4s（17.94min）；加 preflight 对 5.9/11.8GB PAC 哈希、CAS 导入/复制、cleanup/证据，估算25-45min，竞争时按实际。创建 RUN_ROOT 前 df -B1 记录 free，建议 >=12 GiB（12,884,901,888 bytes）：四输出合计4,327,976,341 bytes（4.031GiB）+ CAS 上限2GiB + 顺序 materialized 上限2GiB + verifier 24,719,502 bytes/源码/logs 余量 + OS/new reserve >=1GiB + 安全余量。CAS 上限2GiB、单文件512MiB、20,000文件、写前 reserve>=1GiB 均为 fail-closed，不满足不放宽。

## 7. 真实 A17 六成员结构、签名 verifier 与依赖

据 m3-e2e-20261225-02 的只读 full-failure-analysis.json（SHA-256 72310823...2cac9）与
real-ota-validation.json（SHA-256 a9da2d78...411bb8），真实 A17 AB OTA 六成员恰为：
META-INF/com/android/metadata、META-INF/com/android/metadata.pb、
META-INF/com/android/otacert、care_map.pb、payload.bin、payload_properties.txt。
v7 文本 metadata（ota-type、pre/post build/incremental、device/SDK、downgrade、wipe）
只从 META-INF/com/android/metadata 读取；metadata.pb 只从
META-INF/com/android/metadata.pb 定位并校验 file_size 非空。缺任一真实成员统一
OTA_REQUIRED_MEMBER_MISSING，只给顶层 metadata.pb 不能替代，签名保持
skipped_structure_invalid；ZIP 危险路径/重复成员/解压预算/CRC 门禁保持 fail-closed。

真实只读源归档：

    /work/work1/xiaowei/4_sprd17/VND/out_merge/android_others_artifacts/ussi_arm64_full_64only-unisoc_release-userdebug-gms/split_build_otatools.zip

观察 mode664、744,032,684 bytes、SHA fcab5332714fa8aa51d8b731d55a04469ee738bb268594bc03152066d5540c1d；仅取精确单一 bin/check_ota_package_signature；ELF64 little-endian x86-64、24,719,502 bytes、SHA 91a3b81abfe2702d9a938613d833fdbb7caadcaf4b3b0c039653e1d391b8d893、job/verifier mode0700。源缺失/symlink/大小/哈希不符、条目缺失/重复/加密/目录/链接、二进制大小/SHA/ELF 不符、verifier 目录非 fresh 均 fail-closed并清理。显式授权只读二进制复制也需相同校验。

固定 argv 无 flags：<job_root>/verifier/check_ota_package_signature <public_certificate_path> <ota_archive_path>。cwd=job root；HOME/TMP/cache 在 job；PYTHONDONTWRITEBYTECODE=1；PATH 首位 job/toolchain/out/host/linux-x86/bin。成功 rc0 且 stdout 逐行 fullmatch ^Whole package signature VERIFIED$ 与 ^Payload signatures VERIFIED$；可选 ^Digest: ([0-9a-f]{64})$ 存入 signed_data_sha256_digest。只存哈希/rc/markers/digest，不存 stdout/stderr 原文或 key 内容；finally 清理。A17 使用内嵌契约；A16 verified profile 自动使用 M0 盘点的同一共享 verifier 契约。

复核 /usr/bin/openssl 1.1.1、/bin/mktemp coreutils 8.28、/usr/bin/unzip 6.00 等盘点工具可用性；RealKeyInjector/Validator 默认 /usr/bin/openssl，RealRunnerAdapter 默认 /bin/mktemp。正式 Provisioner 用 Python 标准库 zipfile，不依赖 unzip；unzip 仅输出包复核。A17 required tools 见 profile supporting_tools；A16 用默认核心工具 SHA。缺失/不可执行即停止。

## 8. 验收证据与真实 adapter 证明

每条正式 package run 的 stdout JSON 保存于 manifests/runs/<op>.json：ok/exit_code/checks、data.manifest、data.summary（output path/hash/size/duration/process rc/cleanup/log paths/validation_evidence path+sha/provenance）。data.summary.provenance 记录实际 sys.executable/version、adapter_classes 与投送源码模块 SHA-256、toolchain snapshot fingerprint/import fingerprint/file count/bytes/cache/jobs root。stderr human log 不得含 key/token 原值。

每 job 保留并校验：

1. jobs/a17-<op>-e2e/manifest.json：状态迁移到 SUCCEEDED（或失败时的 FAILED/CANCELLED）、profile_verified=true、input_hashes、toolchain fingerprint、公开 signing_certificate_fingerprint、output hashes/size、cleanup complete、owner/heartbeat、confirmation（wipe required/provided=true/method/confirmed_at/token_sha256；keep required=false）；原文 token/私钥不在 manifest。
2. manifest.toolchain_fingerprint 与 summary.provenance.toolchain_fingerprint 一致；cache/snapshots/<fingerprint>.json 0444 存在且由 CAS 验哈希；runtime.tool_executable_path 位于 job/toolchain；toolchain_id=profile_id；不再有独立 toolchain-import.json 临时脚本产物。
3. jobs/<id>/logs/stdout.log 与 stderr.log 是真实子进程日志；包私有 bin/home/tmp/cache/heartbeat/verifier/toolchain/private/work/staging 全部清理。
4. jobs/<id>/evidence/real-ota-validation.json 由产品 EvidenceRecordingRealOtaValidator 自动落盘：adapter=RealOtaValidator、report.structure_valid/signature_verified/real_ota_validated、member_names 为真实六成员（含 META-INF/com/android/metadata.pb，不能只出现顶层 metadata.pb）、metadata/wipe/keep/POWERWASH、主完整 X.509 SHA-256、独立 X.509 DER SHA-1、SPKI DER SHA-256、signature.provisioning binary SHA/source kind、fixed argv、exact matched markers、signed_data_sha256_digest、stdout/stderr SHA；无原文。signed_data_sha256_digest 是归档 Signed data SHA-256，不是证书或 SPKI 指纹。
5. provenance.module_source_files 路径全部位于只读 SRC_ROOT，hash 与投送源码一致；正式运行只 import 真实 adapter，不含 FakeKeyInjector/FakeArtifactValidator/VirtualFakeRunner/tests probe。
6. manifest.runtime.key_injection 只含主公开 X.509 SHA-256（完整 64-hex、algorithm=x509_der_sha256）、独立 X.509 DER SHA-1（40-hex）与 SPKI DER SHA-256；A16/A17 精确值见 docs/evidence/2026-12-25-a17-profile-hash-erratum.md 与各 verified profile。key overlay 清理后 job 无 *.pk8/*.pem/*.key/*.jks/*.keystore/*.p12/*releasekey* 文件。

外部只读复核（不写源树/旧 job，不打印 key 内容）：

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

源/工具/旧 evidence job 只读元数据 inventory，按路径/类型/mode/size/uid/gid/mtime 排序哈希；排除 KEY_DIR/release_T1057/key-like 名，不读 key 内容；KEY_DIR 仅 stat 记录。执行前保存 before、全部结束后保存 after 并 cmp：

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

结束后同函数生成 -after 并逐项 cmp。随后最终 evidence 清单（排除自身避免自引用）：

    find "$RUN_ROOT/jobs" "$RUN_ROOT/manifests" -type f ! -path "$RUN_ROOT/manifests/evidence-sha256.txt" -print0 | LC_ALL=C sort -z | xargs -0 sha256sum > "$RUN_ROOT/manifests/evidence-sha256.txt"

真实 adapter 辨识：summary.provenance 来自实际产品模块；manifest 状态/工具链/公开 key 指纹/真实日志与产品 validation evidence 同时存在；任何模块路径不在 SRC_ROOT、summary.provenance 缺真实 adapter class、verifier report 缺 provisioning 固定 SHA、或出现 fake/tests 路径，直接判失败。

## 9. 失败处理与最终回报

稳定退出码：2 usage/无效 timeout/keep 误带 wipe stdin，3 profile/schema，4 未 verified，5 preflight/blocked，7 wipe confirmation，8 runner/执行失败，9 timeout，10 cancelled，11 验证/发布，12 状态/job-id，14 cleanup，15 policy/路径/verifier unavailable。任一非零或 manifest!=SUCCEEDED 立即停止，保留 JSON/human log/manifest/evidence，不删失败证据、不改 input/key/source、不自动重试；重试由负责人分配全新 RUN_ROOT。取消可并发执行 job cancel 写 marker；超时由 --timeout-seconds 产生9；强杀恢复用 job clean stale 语义。

lead 只回传脱敏摘要：run-id、源码 tar SHA/bytes、runtime path/version/entity+manifest SHA、四份 package-run JSON 与 summary hash、manifest 关键字段、输出实际大小/SHA、validation report SHA/markers/signed-data digest、cleanup/KEY_REMAINING=0、before/after inventory cmp、耗时/磁盘；不得回传私钥、口令、确认原 token 或 verifier stdout/stderr 原文。设备刷机/安装与设备端 wipe/keep、A16 降级、source/lunch/make、reference diff 字节等同、AVB 设备信任链不自动开放。

本 runbook 是待执行计划；本轮 v7 开发/测试未访问 226、未运行真实签包，正式 E2E 等待架构师新 job_root/output_dir 与 lead 派工。首轮新 Linux 全套单测必须为 rc0、无失败错误且 POSIX symlink/FIFO/只读清理回归与真实六成员布局回归实际通过；任何结构、verifier、cleanup 或 policy 失败仍保留 manifest/evidence 并 fail-closed。旧 -01/-02 证据保持只读，不复用、不覆盖。
