# OTAtool M3 真实 runtime 验收清单（v7，待全新 226 M3_ROOT 授权执行）

状态：本清单尚未由 v7 在 226 执行。负责人已批准并部署 standalone Python 3.11.18 到 /work/work1/xiaowei/ota_runtime/python-3.11/bin/python3（实体 python3.11 40,999,585 bytes、SHA-256 2d40b6bb...d46c；libpython SHA-256 7350535c...0b83；ldd 无缺失、GLIBC 最高 2.17；标准库 imports 通过；runtime manifest 0600、SHA-256 e04d4e...34bd；runtime 约144 MB；证据 commit 492ddf1），Python 3.11+ 不再属于未就绪环境 blocker。v5 在 m3-e2e-20261225-01 Linux 单测 fail-closed；v6 在 m3-e2e-20261225-02 Linux 全套 unittest 实测 rc0（Ran 190 tests，failures/errors/skip=0），随后第一个正式 full package run 真实生成 4,032,995,401 bytes、SHA-256 adc07c3a...c9965（与 M0 full 一致），但 v6 RealOtaValidator 错把必需 metadata.pb 认定为顶层路径而返回 rc11/ARTIFACT_VALIDATION_FAILED；结构校验唯一错误为 OTA_REQUIRED_MEMBER_MISSING，签名按门禁 skipped_structure_invalid，后续 upgrade/wipe/keep 与独立 verifier 未运行。v7 已据 M3 -02 只读证据（docs/evidence/2026-12-26-m3-v7-six-member-layout.md）修复真实 A17 六成员布局、读取路径、fixture 与回归。v4/v5/v6/v7 本地验证只使用合成工具树、公开证书、ELF verifier、ZIP 与假子进程；未提交真实 key、PAC、大型二进制或真实签包。v7 真实执行仍待架构师分配全新 M3_ROOT/job_root/output_dir（不得复用 -01/-02）并指派 lead 在 226 先重跑 Linux 全套单测、通过后再顺序进入真实运行；v7 不在本地冒充重新生成真实签包。

## 进入 226 前的硬门禁

1. Python 运行时已就绪：负责人批准的 /work/work1/xiaowei/ota_runtime/python-3.11/bin/python3 为 3.11.18，上述 hash/ldd/imports/manifest 已验证；正式 package run 必须由该批准 runtime 启动，doctor 仍需报告 >=3.11。不得改用 M0 系统 Python 3.6.9；实际路径/哈希以部署 manifest 复核为准。
2. A17 M0 c884a7d 真实支持集合为 full、upgrade_delta、downgrade_wipe、downgrade_keep；A16 仍仅 full/upgrade_delta。A17 设备刷机、安装、设备端实际 wipe/keep、回滚与刷后验收均未执行；不得由包生成成功推导真机行为。
3. 两个 A17 M0 evidence job（a17-20261225-1921-t1057 与 a17-downgrade-20261225-200326）均不可复用或覆盖；m3-e2e-20261225-01 与 -02 整个运行根同样只读保留，不复用、不清改、不覆盖。新运行必须使用负责人指定的全新授权 job/out_dir。A16 旧 job 同样不可复用。
4. 独立签名契约来自 docs/profiles/a17_ota_signature_verification_contract.json（SHA-256 85602af176b0997bd0ab02b090201e1e10489c3142177ca225a9907f6410aa4d）及脱敏盘点说明。真实 verifier 执行仍待批准运行环境；未配置/不可提取时 fail-closed。
5. Item58 erratum 已由 work/ota-m0-real-chain@7b861f7 交付并在 v5 消费：docs/evidence/2026-12-25-a17-profile-hash-erratum.md（SHA-256 36953470...5ebf1ea）、manifest（SHA-256 99dac30f...ad0f19）与 docs/profiles/a17_t1057_verified.md 文首 Erratum 固定公开证书摘要与 verifier digest 语义。a17_t1057_verified.json 的规范 Git blob 为 41,548 bytes / SHA-256 5929894132e02a8fb44025e5e393bfb6af92b1b884033cce0d3bceb499e87193；旧自报 42,400 / e815df87... 只是 Windows core.autocrlf 检出 CRLF 字节，不是内容漂移。profile 不再保留旧 fingerprint-label/handoff-hash discrepancy blocker。
6. 外部工具只读复核：契约盘点记录 /usr/bin/openssl 1.1.1、/bin/mktemp coreutils 8.28、/usr/bin/unzip 6.00、zip 3.0、Java 1.8.0_362、bash/perl/file/ldd 版本；仍须在新 job 运行时复核路径、权限与真实执行结果。

## 226 待执行步骤

### 正式调用契约

- 正式入口：otatool package run --profile <verified.json> --operation <op> --input NAME=PATH... --output-dir <新不存在目录> --jobs-dir <新 run/jobs> [--job-id ID] [--timeout-seconds 1200] [--wipe-confirmation-stdin]，由 /work/work1/xiaowei/ota_runtime/python-3.11/bin/python3 执行。
- 真实 E2E 仍待架构师分配新的 m3-e2e-<run-id> job_root/output_dir 并指派 lead，不能复用 A16/A17 evidence job。
- output-dir 必须授权根内且不存在；jobs-dir parent 已存在、不重叠 key/tools/source/evidence/output；cache 为 jobs sibling。
- 顺序：profile/ExecutionGate -> output/jobs/cache 边界 -> 只读 preflight/plan -> wipe 隐藏确认仅 wipe -> RealPackageExecutor/CAS -> JobEngine -> adapter/验证/发布/清理。前置门禁失败不调用 runtime factory、不创建 jobs/cache/output。
- wipe 默认 TTY getpass 隐藏输入，自动化可由受控 stdin 一行搭配 --wipe-confirmation-stdin；无 token argv/env/日志/持久原值，manifest 仅 token_sha256。keep 不读 stdin并拒绝 wipe stdin 开关。
- stdout 是 JSON envelope，stderr 是不含密钥/确认原值的 human progress/summary，真实子进程日志写入 job/logs。

### 1. 身份、Python 与只读环境

- 仅经 Orca --environment 226 确认 androidserver/Linux/授权根 /work/work1/xiaowei；不访问其他主机。
- 复核已批准部署的 /work/work1/xiaowei/ota_runtime/python-3.11/bin/python3 版本 3.11.18、实体/libpython 哈希、ldd 与 runtime manifest e04d4e...34bd；与 manifest 不符或不可执行则停止回报，不退回系统 Python 3.6.9。
- 只读复核 source/tools/PAC/key_dir 存在性与权限；不打开或打印 key 内容。
- 新建 job 目录前 test -e 确认不存在；job 700、manifest/log 600，key 仅进入 job/private/overlay。

### 2. RealToolchainImporter

- A16 policy 包含 build/device/out/Guide.txt；A17 include build/device/out/out_system/Guide.txt；均排除旧 T817/T1057 release 与 key-like 后缀。A17 使用 profile 主入口与 supporting tools SHA；A16 使用 M0 默认核心工具 SHA。在 226 重新核对实际文件清单、权限与 include roots。
- 核对 profile.toolchain.supporting_tools：target_files_from_pac d43d09b5...5901cc、ota_from_target_files 142ec52d...888ab8、add_img_to_target_files 7c08bb01...7dbc7、avbtool e32e0259...fa6d5、delta_generator 57795ead...83708、signapk.jar 8a7b1842...d1913。
- 拒绝 symlink/特殊文件、缺失必需项、哈希或大小不符、POSIX execute bit 缺失；统一错误码为 SYMLINK_FORBIDDEN（source root、include root、目录或普通文件成员为 symlink）与 SPECIAL_FILE_FORBIDDEN（source root、include root 或文件成员非普通文件），不再返回旧的合并错误码；文件数 ≤20,000、单文件 ≤512 MiB、总字节 ≤2 GiB、写入前磁盘预算 fail-closed。
- 只写 CAS blob/snapshot；失败不留有效 snapshot；materialize 到 job/toolchain 后目录/文件只读，cache/job/manifest 无 key-like 内容。
- POSIX 清理 job-private toolchain 等 owned 路径时，force_rmtree 仅对目标及其内部目录恢复写/搜索权限：先 chmod owned 目录 0700，再 bottom-up 先恢复每层目录 u+rwx 后 unlink/rmdir；不 chmod 目标父目录、共享 CAS/cache 或源树，不吞 walk/chmod/unlink/rmdir 失败。正常、异常、取消、超时与 stale clean 都走同一清理；残留或失败保持 cleanup=failed、作业 FAILED、退出码14。

### 3. RealKeyInjector

- 仅复制受控 key_prefix 的 .pk8 与 .x509.pem 到 fresh job/private/overlay；overlay 0700、文件 0600、O_EXCL，拒绝源重叠/symlink。
- 固定无 shell OpenSSL argv：pkey -inform DER -in <pk8> -pubout -outform DER；x509 -in <cert> -pubkey -noout；pkey -pubin -inform PEM -outform DER；x509 -in <cert> -outform DER。
- 只比较公开公钥 DER。A16/A17 主指纹均为完整 64-hex X.509 DER SHA-256，显式 algorithm=x509_der_sha256：A16 c8be8fc1c5e1503fcd28306d21f7f1ff6e4ae4f27b35af2d098fb0cbe870d025，A17 0ec634d05b04ac103e1b7b13513c4949408f4b2fb669a1297a8ff90b1084e614。另独立核验真实 40-hex X.509 DER SHA-1：A16 6ef5a4717a684ce36b13fd46e0422b3f82ea813d，A17 bb098cb8050307eabb51b0557f4ccd22f80453bc；并独立核验公开 SPKI DER SHA-256：A16 1ae8707acfa9eb277b9c20cdabd3b1937fce5dce3084e8d4c24779db5b301fab，A17 cdc3a3fa84e8f8b559dc2ea66bccc2c7855ef3e922cf1f29d528dae94f52b5af。不得 hash/保存/打印私钥内容。
- pairing MATCH 且公开指纹（及声明 SPKI）匹配才返回；失败立即清理 overlay；成功、超时、异常、validator 失败均由 finally 清理并复核 KEY_REMAINING=0、源 key 不变。

### 4. RealRunnerAdapter（仅 Linux）

- 固定 common prefix：<materialized tool> -p sharkl5pro -k <job overlay prefix>。
- A16 只允许 full（-t <target> <out>）与 upgrade_delta（-b <old> -t <new> <out>）；A17 from_verified_profile 绑定四类：full 同上；upgrade_delta 同上；downgrade_wipe 为 -d -b <newer V02> -t <older V01> <out>；downgrade_keep 为 -o -b <newer V02> -t <older V01> <out>。
- -d 仅映射工具 --downgrade；-o 仅映射 --override_timestamp，不是直接 keep 标志。拒绝 -w/-r/-s/-x、错位/冲突/重复 -d/-o、未允许或未 verified 操作。
- ExecutionGate 在创建 job 前执行 wipe 规定的隐藏二次确认并在 manifest 记录 required/provided/method/confirmed_at/token_sha256，不存原始 token；keep 不要求 wipe token，也不伪称清数据。
- 校验 job-private toolchain cwd、只读工具/可执行文件、overlay 前缀、授权根输入与 staging 直接子文件；创建 bin/home/tmp/cache 0700 与 mktemp wrapper 0700，PATH/HOME/TMPDIR/cache/PYTHONDONTWRITEBYTECODE 受控；记录 heartbeat，finally 清理 owned entries。
- 运行后检查无残留进程与 bin/home/tmp/cache/heartbeat/toolchain/private/staging/verifier，源工具/PAC/key/SPRD 树未变；Linux 实跑必须验证 0555 materialized 目录和 0444/0555 文件（含 signapk.jar、data.bin）可被同一 owned cleanup 删除且共享 cache 权限/内容未变。

### 5. RealOtaValidator 与签名契约

- 结构：ZIP 普通文件、无 symlink/重复/危险路径、解压上限、CRC、六个真实 A17 AB 成员。六成员必须为 META-INF/com/android/metadata、META-INF/com/android/metadata.pb、META-INF/com/android/otacert、care_map.pb、payload.bin、payload_properties.txt；缺任一真实成员返回 OTA_REQUIRED_MEMBER_MISSING，只提供顶层 metadata.pb 不能替代 META-INF/com/android/metadata.pb，结构 fail-closed 且签名 skipped_structure_invalid。文本 metadata 从 META-INF/com/android/metadata 读取并检查 AB、T1057/SDK37/Android17/user/release-keys/build 字段；upgrade 需 pre build/incremental；protobuf metadata 从 META-INF/com/android/metadata.pb 定位并校验 file_size 非空。
- A17 downgrade_wipe 结构门禁：pre-build V02→post-build V01 的对应包，metadata ota-downgrade=yes、ota-wipe=yes，payload_properties POWERWASH=1。downgrade_keep：ota-downgrade=yes、ota-wipe 不存在、POWERWASH 不存在；不把 -o 硬解释成显式 keep 标志。
- payload_properties 需正整数 FILE_SIZE/METADATA_SIZE 与 FILE_HASH/METADATA_HASH；payload/metadata/care_map 非空。
- embedded otacert 经 OpenSSL 转 DER 后分别计算三类公开摘要：主 X.509 SHA-256（A16/A17 均完整 64-hex、algorithm=x509_der_sha256）、独立 X.509 DER SHA-1（A16 6ef5a471...42b3f82ea813d、A17 bb098cb8...b0557f4ccd22f80453bc）与公开 SPKI DER SHA-256（A16 1ae8707a...b5b301fab、A17 cdc3a3fa...4f52b5af）。M0/M3 字段名 embedded_otacert_sha256 与 A16/A17 完整 64-hex 主值相符；不存在把 40-hex 误称 SHA-256 的标签差异，Item58 erratum 已澄清。
- verifier provisioning：从只读 split_build_otatools.zip（观察 SHA-256 fcab5332...40c1d、744,032,684 bytes）的 bin/check_ota_package_signature，或显式授权只读路径，复制到 fresh job/verifier；先校验源归档哈希/大小、精确单一条目/普通非加密成员、二进制大小 24,719,502、SHA-256 91a3b81abfe2702d9a938613d833fdbb7caadcaf4b3b0c039653e1d391b8d893 及 ELF64 little-endian x86-64；失败原子清理并 fail-closed。
- 固定 argv 仅三个位置参数：{job_root}/verifier/check_ota_package_signature <public_certificate_path> <ota_archive_path>。cwd=fresh job_root；HOME/TMPDIR/TEMP/TMP/XDG_CACHE_HOME 指向 job 内目录，PYTHONDONTWRITEBYTECODE=1，PATH 首位 {job_root}/toolchain/out/host/linux-x86/bin；禁止 flags。
- 成功必须 rc=0，且 stdout 行逐行 fullmatch ^Whole package signature VERIFIED$ 与 ^Payload signatures VERIFIED$；可选 ^Digest: ([0-9a-f]{64})$ 提取为 signed_data_sha256_digest。该 Digest 是归档 Signed data 字节区的 SHA-256，不是证书或 SPKI 指纹：full 44f8d1ea...fec0307d、diff ac82cc8b...3098c5e1b、wipe 3b885c1e...47ac05eeb、keep e9010eb3...fe53b8922b。存储 rc、markers、digest 与 stdout/stderr/archive/cert/binary 哈希，不存 stdout/stderr 原文。结构和签名独立建模，未配置 verifier 为 blocked。
- finally 清理 verifier 与 verifier 创建的 home/tmp/cache；JobStore transient 也包含 verifier。
- 正式 RealPackageExecutor 使用 EvidenceRecordingRealOtaValidator：结构/签名报告自动写入 jobs/<job-id>/evidence/real-ota-validation.json；A16 verified profile 自动使用 M0 盘点的共享 verifier 契约，A17 使用 profile 内嵌契约。

### 6. 输出与证据

- 新授权 output_dir 与唯一 job-id；不写两个保留 A17 evidence job 或 A16 evidence job，默认不覆盖已有输出。
- 记录新输出路径/大小/SHA、ZIP/AB/签名结果、耗时、输入 PAC 哈希、工具树/supporting tool 指纹、公开证书指纹、wipe/keep metadata、cleanup 与残余风险。
- 只有结构、固定 verifier 签名、cleanup 与 KEY_REMAINING=0 均 PASS 才将当前操作记为成功；不自动开放 A16 降级、设备 wipe/keep、刷机/source/lunch/make/reference 字节等同或 AVB 设备信任链声明。

## 本地已覆盖（不替代 226）

- profile strict v2：A17 c884a7d 四类 verified evidence、immutable evidence roots、supporting tool 指纹、signature verifier 契约；A16 降级 blocked；未 verified 拒绝。
- fixed planner/JobEngine：A17 四类 argv、wipe destructive+token、keep -o 非 destructive；A16 降级 OPERATION_BLOCKED/5；假/真实适配器合成的成功、失败、超时/取消与清理。
- RealToolchainImporter、RealKeyInjector（主完整 X.509 SHA-256、独立 DER SHA-1、SPKI DER SHA-256）、RealRunnerAdapter（from_verified_profile、四类 allowlist）、HeartbeatWriter/强杀恢复与 CAS 清理。
- RealOtaValidator：合成 A17 归档使用 M3 -02 真实六成员布局；exact-six 接受，逐一缺六成员与顶层 metadata.pb-only 旧布局均 fail-closed，路径穿越/解压预算/CRC/重复成员门禁保持；四类 pre/post/downgrade/wipe/keep 文本 metadata 从 META-INF/com/android/metadata 解析；wipe/keep 错配 metadata 或 POWERWASH fail-closed；未配置 verifier blocked。
- v7 路径回归：test_real_ota_validator.py 断言真实六成员常量和 evidence 路径/大小/哈希，逐一缺每一成员均 OTA_REQUIRED_MEMBER_MISSING 且 verifier 未调用；仅顶层 metadata.pb 的旧布局被拒；不安全路径、解压超限、CRC 错误、重复成员保持拒绝；四类 A17 文本 metadata 仍正确读取。
- JobPrivateSignatureVerifierProvisioner/ContractSignatureVerifier：合成 ELF/源 ZIP 的哈希/大小/条目/类型校验、显式只读 binary 复制、非 fresh 目录拒绝、固定 argv/cwd/env、精确 marker、signed-data Digest、失败清理、无输出原文。
- v6 清理回归：test_linux_cleanup_regressions.py 验证 chmod-before-unlink/rmdir 顺序、owned 目录失败传播、共享 cache 不被放宽、取消/超时/stale 后 0444/0555 工具树无残留、清理失败转 FAILED/退出码14；POSIX 真实 symlink/FIFO 用例断言 SYMLINK_FORBIDDEN / SPECIAL_FILE_FORBIDDEN，在 Linux 上不跳过。
- 合成 A17 M3 集成：合成 helper 改为真实六成员布局，RealToolchainImporter + RealKeyInjector + RealRunnerAdapter + ContractSignatureVerifier(fake command runner) + RealOtaValidator + JobEngine 四类本地 full/upgrade/wipe/keep SUCCEEDED 并清理；这不代表 v7 已在 226 真实执行。
- 正式 package run CLI：四类真实 adapter 合成执行、validation evidence/provenance、stdout JSON/stderr human summary、token/key 不泄密；未 verified 4、A16 downgrade 5、缺/旧 output_dir 5、jobs 路径越界 15、wipe 错/缺 token 7/15、keep 不接受 wipe stdin 2、bad timeout 2、runner failure 8、timeout 9、pre-cancel 10 与 finally cleanup。
