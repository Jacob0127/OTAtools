# OTAtool M3 真实 runtime 验收清单（待 226 授权执行）

状态：本清单尚未在 226 执行。M3 本地验证只使用合成小型工具树、假 OpenSSL/签名 verifier、假子进程与合成 AB OTA ZIP；未提交真实 key、PAC、大型二进制或真实签包。

## 进入 226 前的硬门禁

1. Python 3.11+ 尚待确认（当前 blocker）：M0 在 226 实测系统 /usr/bin/python3 为 3.6.9，pip/venv 不可用，而 OTAtool 要求 Python 3.11+ 标准库。必须找到或经授权提供 Python 3.11+ 隔离环境；不得降级到 3.6 或伪称已验证。
2. 独立签名 verifier 配置尚待确认（当前 blocker）：M0 证据确认 check_ota_package_signature 对 A16 输出返回 Whole package signature VERIFIED 与 Payload signatures VERIFIED，但未固化完整 argv 模板。ConfiguredExternalSignatureVerifier 必须显式提供 binary 路径、证据 SHA-256、只含 {archive}/{public_certificate} 的 argv 模板和两个 required markers。未配置时 RealOtaValidator 保留 structure_valid，但签名状态为 SIGNATURE_VERIFIER_COMMAND_UNVERIFIED/blocked，不能称真实签包通过。
3. 外部工具复核：只读确认 226 的 /usr/bin/openssl、/usr/bin/mktemp、/usr/bin/unzip 与 Python 3.11+ 路径；RealKeyInjector/RealOtaValidator 默认 OpenSSL /usr/bin/openssl，RealRunnerAdapter 默认 mktemp /usr/bin/mktemp。
4. 证据 job 不可复用：A16 m0-20261225-1820-a16kubi 与 A17 a17-20261225-1921-t1057 都是只读证据；新运行必须由负责人指定 /work/work1/xiaowei/ota_jobs/NEW-AUTHORIZED-RUN/out，并通过 request.output_dir 或 --output-dir 传入。
5. 只运行 profile 已 verified 范围：A16 与接入后的 A17 T1057 只允许 full/upgrade_delta；downgrade_wipe、downgrade_keep 与未取证版本保持 blocked/unverified。wipe token 不能绕过 operation blocker。

## 226 待执行步骤

### 1. 身份与只读环境

- 仅经 Orca --environment 226 确认 androidserver/Linux/授权根 /work/work1/xiaowei；不访问其他主机。
- 记录 Python 3.11+ 路径/版本；不可用则停止并回报 blocker。
- 只读复核 source/tools/PAC/key 目录存在性与权限；不打印或记录私钥、口令或密钥内容。
- 新 job 目录创建前 test -e 确认不存在；job 700，manifest/log 600，key 只在 job/private/overlay。

### 2. RealToolchainImporter

- 对预构建目录执行 scan_prebuilt_directory；A16 默认 include roots 为 build/device/out/Guide.txt，排除 T817/release_T817 与 key-like 文件；A17 按新 profile/证据配置 required executable 哈希与 include policy。
- 核对关键 executable/脚本 SHA-256；拒绝 symlink、特殊文件、越界 root、缺失必需工具、哈希不符。
- 文件数 ≤ 20,000、单文件 ≤ 512 MiB、总字节 ≤ 2 GiB、写入前 free ≥ 所需字节 + 1 GiB reserve；失败 fail-closed。
- 导入只写 CAS blob/快照，失败不留有效 snapshot；materialize 复制到 job/toolchain，生成后 0444/0555；复制失败移除部分副本；cache/job/manifest 无 key-like 内容。

### 3. RealKeyInjector

- 仅复制 key_dir/key_prefix 的 releasekey.pk8 与 releasekey.x509.pem 到 job-private overlay；overlay 0700、文件 0600、O_EXCL，拒绝与源 key_dir 重叠。
- 固定无 shell OpenSSL argv：pkey -inform DER -pubout -outform DER；x509 -pubkey -noout；pkey -pubin -inform PEM -outform DER；x509 -outform DER。
- 只在内存比较派生公钥 DER 与证书公钥 DER，并按 profile 显式算法计算公开证书 DER 的 SHA-256（A16 兼容默认）或 SHA-1（A17 x509_der_sha1）；A17 evidence 的 SPKI SHA-256 也单独比对。不 hash/保存/打印私钥内容。pairing MATCH 且公开指纹（和已配置 SPKI 指纹）等于 profile evidence 才返回；任何失败清理整个 overlay。
- 成功、失败、超时、取消、validator 失败均 finally 清理；清理后 KEY_REMAINING=0，并复核源 key 未变。

### 4. RealRunnerAdapter（仅 Linux）

- 固定 full/upgrade_delta argv：argv[0] 必须是 job/toolchain 下 build/make/tools/releasetools/ota_from_pac_files（A17 按证据相对路径），-p sharkl5pro，-k overlay 前缀，-t（full）或 -b/-t（upgrade），最后参数在 job/staging/；拒绝 -d/-o/-w/-r/-s/-x 及越界。
- cwd 必须是 job-private 只读 toolchain 根/授权子目录；wrapper 只把硬编码 /tmp/ota-from-pac-XXXXXX 重定向到 OTATOOL_JOB_TMP。
- 新建 job/bin、home、tmp、cache 0700；bin/mktemp 包装器 0700；HOME/TMPDIR/TEMP/TMP/XDG_CACHE_HOME/OTATOOL_JOB_TMP 指向 job，PATH 首位 job/bin，PYTHONDONTWRITEBYTECODE=1。
- 启动前写 heartbeat；child Popen 记录 child_pid/start_ticks；周期更新原子 JSON；日志流式落盘。
- 超时/取消/异常/KeyboardInterrupt 由 SubprocessRunner 终止进程组；adapter finally 停止 heartbeat 并清理自己拥有的 bin/home/tmp/cache/heartbeat。
- worker 被强杀后，detect_stale 读取 heartbeat；clean 仅在 /proc/<pid>/stat starttime 与记录一致且 pgrp==child_pid 时 killpg SIGKILL，再清理 transient。
- 运行后检查无残留进程或 bin/home/tmp/cache/toolchain/private/staging/heartbeat，源工具/PAC/key/SPRD 树未变。

### 5. RealOtaValidator 与独立签名

- 结构：ZIP 普通文件、无 symlink/重复/危险路径、总解压上限、CRC、六个标准 AB 成员 metadata/metadata.pb/care_map.pb/payload.bin/payload_properties.txt/otacert。
- 元数据：ota-type=AB；pre-device/post-sdk-level 匹配（A16 T817/36，A17 T1057/37）；full 需要 post build/incremental/patch，upgrade_delta 还需 pre build/incremental；build 匹配设备、Android release 与 user/release-keys。
- payload_properties 需要正整数 FILE_SIZE/METADATA_SIZE 与 FILE_HASH/METADATA_HASH；payload/metadata/care_map 非空。
- embedded otacert 经 OpenSSL 转 DER 后按 profile 声明的算法计算公开指纹：A16 使用 64-hex SHA-256，A17 显式使用 40-hex x509_der_sha1；结果与证据分别保留算法标签。A17 key pairing 另按公开 SPKI SHA-256 比对，不能把 SHA-1 证书指纹误标为 SHA-256。
- 签名 verifier 显式配置 binary SHA 与 argv；rc=0 且两个 marker 均出现；报告保留 archive 路径/SHA、metadata/properties/otacert 哈希、verifier binary SHA、stdout/stderr SHA/rc/markers。结构和签名独立建模，任一失败都不得发布。

### 6. 输出与证据

- 新授权 output_dir 与唯一 job-id；不写 evidence 输出/ZIP，默认不覆盖已有输出。
- 记录新输出路径/大小/SHA、ZIP/AB/签名结果、耗时、输入 PAC 哈希、工具树 fingerprint、公开证书指纹、cleanup 与残余风险。
- 只有 full/upgrade_delta 成功、结构/签名独立通过、cleanup 完成且 KEY_REMAINING=0，才标记该操作 verified；不自动开放 downgrade/刷机/source/lunch/make/reference 字节等同声明。

## 本地已覆盖（不替代 226）

- 合成预构建树 scan/import/materialize：关键 SHA、key-like 排除、symlink/权限/预算/磁盘 fail-closed、复制/导入失败清理、只读多可执行位。
- OpenSSL 固定 argv 与公钥比较：fake runner；RealKeyInjector overlay 0700/0600、仅两文件、pair/fingerprint/SPKI 失败清理、无输出泄漏，覆盖 A16 SHA-256 与 A17 SHA-1/SPKI 记录。
- RealOtaValidator 合成 AB ZIP：A16 与 A17 T1057/SDK37/Android17/机型的 full/upgrade 结构、metadata/payload/cert 指纹算法、结构/签名独立状态、无 verifier blocked、签名/结构失败分离、ConfiguredExternalSignatureVerifier 哈希证据。
- RealRunnerAdapter：固定 argv、cwd/toolchain、授权输入、staging 输出、key overlay、wrapper/env、heartbeat、owned 清理、越界与破坏性 flag 拒绝。
- heartbeat stale 优先级、corrupt/symlink fail-closed、PID starttime/pgrp 防复用强杀；RealToolchainImporter+RealKeyInjector+RealRunnerAdapter+RealOtaValidator(fake verifier)+JobEngine 的 A16 与 A17 形 SHA-1/SPKI 本地合成 full/upgrade 集成。
