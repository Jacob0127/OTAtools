# OTAtool M3 真实 runtime 验收清单（v3，待 226 授权执行）

状态：本清单尚未在 226 执行。v3 本地验证只使用合成小型工具树、合成公开证书、合成 ELF verifier 与 ZIP、假 OpenSSL/签名 command runner、假子进程与合成 AB OTA 包；未提交真实 key、PAC、大型二进制或真实签包。A17 四类产物依据 M0 c884a7d 真实证据，不在本地冒充重新生成。

## 进入 226 前的硬门禁

1. Python 3.11+ 尚待负责人批准（当前 blocker）：M0 定向盘点仅找到 /usr/bin/python3 -> python3.6 3.6.9，无 3.11/3.12/3.13、conda、uv、/usr/local/bin/python3* 或 A17 out-bin python3*。代码与 doctor 仍要求 3.11+；部署 hash-verified standalone Python 到新授权隔离目录、下载/网络或由环境方提供 managed interpreter 均需另批，不得降级或伪称通过。
2. A17 M0 c884a7d 真实支持集合为 full、upgrade_delta、downgrade_wipe、downgrade_keep；A16 仍仅 full/upgrade_delta。A17 设备刷机、安装、设备端实际 wipe/keep、回滚与刷后验收均未执行；不得由包生成成功推导真机行为。
3. 两个 A17 evidence job（a17-20261225-1921-t1057 与 a17-downgrade-20261225-200326）均不可复用或覆盖；新运行必须使用负责人指定的新授权 job/out_dir。A16 旧 job 同样不可复用。
4. 独立签名契约来自 docs/profiles/a17_ota_signature_verification_contract.json（SHA-256 85602af176b0997bd0ab02b090201e1e10489c3142177ca225a9907f6410aa4d）及脱敏盘点说明。真实 verifier 执行仍待批准运行环境；未配置/不可提取时 fail-closed。
5. M0 a17_t1057_verified.md 自报 JSON 为 42,400 bytes/SHA e815df87...，但 c884a7d Git blob 实际为 41,548 bytes/SHA 5929894132e02a8fb44025e5e393bfb6af92b1b884033cce0d3bceb499e87193；profile 固定实际 Git blob 哈希并保留该差异 blocker，M0 文档需 lead 后续更正。
6. 外部工具只读复核：契约盘点记录 /usr/bin/openssl 1.1.1、/bin/mktemp coreutils 8.28、/usr/bin/unzip 6.00、zip 3.0、Java 1.8.0_362、bash/perl/file/ldd 版本；仍须在新 job 运行时复核路径、权限与真实执行结果。

## 226 待执行步骤

### 1. 身份、Python 与只读环境

- 仅经 Orca --environment 226 确认 androidserver/Linux/授权根 /work/work1/xiaowei；不访问其他主机。
- 记录获批 Python 3.11+ 路径/版本与 SHA；不可用则停止并回报 blocker。
- 只读复核 source/tools/PAC/key_dir 存在性与权限；不打开或打印 key 内容。
- 新建 job 目录前 test -e 确认不存在；job 700、manifest/log 600，key 仅进入 job/private/overlay。

### 2. RealToolchainImporter

- A16 默认 policy 包含 build/device/out/Guide.txt、排除 T817/release_T817 与 key-like；A17 使用 profile 的主入口及 supporting tools 哈希/大小配置 required policy，并在 226 重新核对实际文件清单、权限与 include roots。
- 核对 profile.toolchain.supporting_tools：target_files_from_pac d43d09b5...5901cc、ota_from_target_files 142ec52d...888ab8、add_img_to_target_files 7c08bb01...7dbc7、avbtool e32e0259...fa6d5、delta_generator 57795ead...83708、signapk.jar 8a7b1842...d1913。
- 拒绝 symlink/特殊文件、缺失必需项、哈希或大小不符、POSIX execute bit 缺失；文件数 ≤20,000、单文件 ≤512 MiB、总字节 ≤2 GiB、写入前磁盘预算 fail-closed。
- 只写 CAS blob/snapshot；失败不留有效 snapshot；materialize 到 job/toolchain 后目录/文件只读，cache/job/manifest 无 key-like 内容。

### 3. RealKeyInjector

- 仅复制受控 key_prefix 的 .pk8 与 .x509.pem 到 fresh job/private/overlay；overlay 0700、文件 0600、O_EXCL，拒绝源重叠/symlink。
- 固定无 shell OpenSSL argv：pkey -inform DER -in <pk8> -pubout -outform DER；x509 -in <cert> -pubkey -noout；pkey -pubin -inform PEM -outform DER；x509 -in <cert> -outform DER。
- 只比较公开公钥 DER，按 profile 算法计算公开证书指纹：A16 x509_der_sha256；A17 显式 x509_der_sha1（40-hex）；A17 另比对公开 SPKI DER SHA-256 cdc3a3fa...4f52b5af。不得 hash/保存/打印私钥内容。
- pairing MATCH 且公开指纹（及声明 SPKI）匹配才返回；失败立即清理 overlay；成功、超时、异常、validator 失败均由 finally 清理并复核 KEY_REMAINING=0、源 key 不变。

### 4. RealRunnerAdapter（仅 Linux）

- 固定 common prefix：<materialized tool> -p sharkl5pro -k <job overlay prefix>。
- A16 只允许 full（-t <target> <out>）与 upgrade_delta（-b <old> -t <new> <out>）；A17 from_verified_profile 绑定四类：full 同上；upgrade_delta 同上；downgrade_wipe 为 -d -b <newer V02> -t <older V01> <out>；downgrade_keep 为 -o -b <newer V02> -t <older V01> <out>。
- -d 仅映射工具 --downgrade；-o 仅映射 --override_timestamp，不是直接 keep 标志。拒绝 -w/-r/-s/-x、错位/冲突/重复 -d/-o、未允许或未 verified 操作。
- ExecutionGate 在创建 job 前执行 wipe DOWNGRADE_WIPE token 二次确认并在 manifest 记录 required/provided/method/confirmed_at/token_sha256，不存原始 token；keep 不要求 wipe token，也不伪称清数据。
- 校验 job-private toolchain cwd、只读工具/可执行文件、overlay 前缀、授权根输入与 staging 直接子文件；创建 bin/home/tmp/cache 0700 与 mktemp wrapper 0700，PATH/HOME/TMPDIR/cache/PYTHONDONTWRITEBYTECODE 受控；记录 heartbeat，finally 清理 owned entries。
- 运行后检查无残留进程与 bin/home/tmp/cache/heartbeat/toolchain/private/staging/verifier，源工具/PAC/key/SPRD 树未变。

### 5. RealOtaValidator 与签名契约

- 结构：ZIP 普通文件、无 symlink/重复/危险路径、解压上限、CRC、六个标准 AB 成员。metadata 检查 AB、T1057/SDK37/Android17/user/release-keys/build 字段；upgrade 需 pre build/incremental。
- A17 downgrade_wipe 结构门禁：pre-build V02→post-build V01 的对应包，metadata ota-downgrade=yes、ota-wipe=yes，payload_properties POWERWASH=1。downgrade_keep：ota-downgrade=yes、ota-wipe 不存在、POWERWASH 不存在；不把 -o 硬解释成显式 keep 标志。
- payload_properties 需正整数 FILE_SIZE/METADATA_SIZE 与 FILE_HASH/METADATA_HASH；payload/metadata/care_map 非空。
- embedded otacert 经 OpenSSL 转 DER 后按 profile 算法计算：A16 64-hex SHA-256；A17 40-hex x509_der_sha1；保留算法标签与公开 SPKI 记录。注意 M0/M3 字段名仍写 embedded_otacert_sha256，但 A17 值为 40-hex；profile 依此前已审 SHA-1/SPKI 建模为 x509_der_sha1，226 需用真实公开证书复核实际 SHA-256/SHA-1 命令输出并记录该标签差异。
- verifier provisioning：从只读 split_build_otatools.zip（观察 SHA-256 fcab5332...40c1d、744,032,684 bytes）的 bin/check_ota_package_signature，或显式授权只读路径，复制到 fresh job/verifier；先校验源归档哈希/大小、精确单一条目/普通非加密成员、二进制大小 24,719,502、SHA-256 91a3b81abfe2702d9a938613d833fdbb7caadcaf4b3b0c039653e1d391b8d893 及 ELF64 little-endian x86-64；失败原子清理并 fail-closed。
- 固定 argv 仅三个位置参数：{job_root}/verifier/check_ota_package_signature <public_certificate_path> <ota_archive_path>。cwd=fresh job_root；HOME/TMPDIR/TEMP/TMP/XDG_CACHE_HOME 指向 job 内目录，PYTHONDONTWRITEBYTECODE=1，PATH 首位 {job_root}/toolchain/out/host/linux-x86/bin；禁止 flags。
- 成功必须 rc=0，且 stdout 行逐行 fullmatch ^Whole package signature VERIFIED$ 与 ^Payload signatures VERIFIED$；可选 ^Digest: ([0-9a-f]{64})$ 提取为 signed_data_sha256_digest。存储 rc、markers、digest 与 stdout/stderr/archive/cert/binary 哈希，不存 stdout/stderr 原文。结构和签名独立建模，未配置 verifier 为 blocked。
- finally 清理 verifier 与 verifier 创建的 home/tmp/cache；JobStore transient 也包含 verifier。

### 6. 输出与证据

- 新授权 output_dir 与唯一 job-id；不写两个保留 A17 evidence job 或 A16 evidence job，默认不覆盖已有输出。
- 记录新输出路径/大小/SHA、ZIP/AB/签名结果、耗时、输入 PAC 哈希、工具树/supporting tool 指纹、公开证书指纹、wipe/keep metadata、cleanup 与残余风险。
- 只有结构、固定 verifier 签名、cleanup 与 KEY_REMAINING=0 均 PASS 才将当前操作记为成功；不自动开放 A16 降级、设备 wipe/keep、刷机/source/lunch/make/reference 字节等同或 AVB 设备信任链声明。

## 本地已覆盖（不替代 226）

- profile strict v2：A17 c884a7d 四类 verified evidence、immutable evidence roots、supporting tool 指纹、signature verifier 契约；A16 降级 blocked；未 verified 拒绝。
- fixed planner/JobEngine：A17 四类 argv、wipe destructive+token、keep -o 非 destructive；A16 降级 OPERATION_BLOCKED/5；假/真实适配器合成的成功、失败、超时/取消与清理。
- RealToolchainImporter、RealKeyInjector（SHA-256/SHA-1/SPKI）、RealRunnerAdapter（from_verified_profile、四类 allowlist）、HeartbeatWriter/强杀恢复与 CAS 清理。
- RealOtaValidator：四类合成 A17 结构/元数据/指纹；wipe/keep 错配 metadata 或 POWERWASH fail-closed；未配置 verifier blocked。
- JobPrivateSignatureVerifierProvisioner/ContractSignatureVerifier：合成 ELF/源 ZIP 的哈希/大小/条目/类型校验、显式只读 binary 复制、非 fresh 目录拒绝、固定 argv/cwd/env、精确 marker、Digest、失败清理、无输出原文。
- 合成 A17 M3 集成：RealToolchainImporter + RealKeyInjector + RealRunnerAdapter + ContractSignatureVerifier(fake command runner) + RealOtaValidator + JobEngine 四类本地 full/upgrade/wipe/keep SUCCEEDED 并清理；未执行真实工具或 226。
