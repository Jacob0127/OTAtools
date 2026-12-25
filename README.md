# OTAtool M1/M2/M3 · Profile v1/v2

OTAtool 是一个面向 Windows/WSL2 与 Linux 的 Python 3.11+ 标准库命令行包。M1 实现 SPRD A16_kubi 与 A17 范围内的 profile 严格校验、只读 preflight 与固定操作计划；v2 schema 接入两份 M0 已实测脱敏证据、Linux runtime、预构建只读工具链、显式指纹算法、supporting tool 指纹、签名 verifier 契约与 blocker。M2 增加隔离作业目录、原子 manifest/状态机、受控 subprocess runner、内容寻址只读工具链、job-private 假 key 注入、暂存 ZIP 校验与原子发布；M3 增加真实预构建工具链导入、job-private 公开 key 注入、AB OTA 结构与固定契约签名验证、job 私有 verifier 提取、Linux runner 适配器与 heartbeat/强杀恢复。v4 增加正式受门禁的 package run 产品入口与 RealPackageExecutor 真实适配器装配，并把结构/签名验证证据持久化到 job/evidence；v5 消费 Item58 erratum，纠正 A16/A17 的 X.509 SHA-256、DER SHA-1、SPKI SHA-256 与 verifier signed-data digest 口径；v6 修复 Linux job-private 0444/0555 工具树清理顺序，并统一 symlink/特殊文件错误码；v7 据 M3 -02 只读证据修复 real_ota.py 的 A17 六成员 AB 布局，统一要求 META-INF/com/android/metadata.pb 并拒绝顶层 metadata.pb 冒充。A17 T1057 的 M0 真实证据覆盖 full、upgrade_delta、downgrade_wipe 与 downgrade_keep 四类产物；设备刷机、安装或设备端实际 wipe/keep 行为仍未核实。v6 -02 已在 226 完成 Linux 单测和真实 full 生成，但 v6 validator 对该包假阴性 fail-closed；v7 修复仅完成本地合成与回归验证，v7 尚未在 226 Linux runtime 端到端执行，不宣称四类真实运行或真实验签包已验证。

## 当前范围

- 平台仅允许 platform=sprd，android_major 仅允许 16 或 17。
- 固定操作集合为 upgrade_delta、full、downgrade_wipe、downgrade_keep；具体 profile 只把有真实证据的操作列入 supported_operations，其余必须进入 blocked_operations。
- 不包含 MTK/AOSP，不推断 2_sprd16 或 5_sprd17 的具体参数。
- 运行时与测试仅依赖 Python 3.11+ 标准库；测试使用 unittest，也可由 pytest 收集。
- M1 只读取本机 profile、假输入或真输入文件并计算哈希；M2 JobEngine 只通过注入的假适配器或后续真实适配器运行，不连接远程主机、不访问 SPRD 项目树。
- A16_kubi T817 仅 full/upgrade_delta verified，两降级保持 blocked/OPERATION_BLOCKED/5；A17 T1057 依据 c884a7d M0 证据允许 full/upgrade_delta/downgrade_wipe/downgrade_keep，但设备侧 wipe/keep 与刷机安装仍为 unverified；旧 v1 placeholder 保持 verified=false。
- 零第三方依赖；不包含数据库、常驻服务或真实构建/签包脚本。

## 目录

    src/otatool/
      __main__.py       python -m otatool 入口
      cli.py            JSON 命令行与稳定退出码
      errors.py         稳定异常类型与 ExitCode
      models.py         ProjectProfile、PackageRequest、JobPlan、CheckResult 等
      profile.py        v1/v2 schema 严格校验、路径规范化、ExecutionGate 基础函数
      preflight.py      只读检查与输入/工具哈希
      planner.py        纯 dry-run 计划与固定 argv builder
      job_models.py     JobState、JobManifest、CleanupRecord、StaleInfo 等
      job_store.py      独立 job 目录、原子状态/manifest、stale 检测与 clean
      runner.py         非 shell argv runner、env/cwd 白名单、超时/取消/流式日志
      toolchain.py      CAS 只读工具链快照、校验与 job-private 物化
      keys.py           KeyInjector 接口与 FakeKeyInjector 最小权限实现
      gates.py          ExecutionGate 与 downgrade_wipe 显式确认记录
      artifacts.py      暂存 ZIP validator、假产物校验、原子发布
      engine.py         JobEngine：门禁、preflight、准备、运行、校验、清理
      external.py       无 shell 外部命令与 OpenSSL 公开证书配对/指纹
      real_toolchain.py 预构建工具树 scan/CAS import/只读 job 私有化复制
      real_keys.py      job-private RealKeyInjector，仅两文件、0700/0600
      real_ota.py       AB OTA 结构校验与配置式独立签名 verifier
      real_verifier.py  job 私有 verifier 提取/显式复制、ELF 哈希校验与固定签名契约执行
      real_execution.py 正式 RealPackageExecutor、真实 adapter 装配、产品验证证据持久化与 provenance
      real_runner.py    Linux RealRunnerAdapter、mktemp 包装器、heartbeat/清理
      heartbeat.py      worker heartbeat 与 PID 身份校验后的孤儿进程组强杀
      interfaces.py     M2 Toolchain/KeyInjector/Runner/JobEngine/ArtifactValidator 协议
    docs/m3-real-runtime-acceptance.md 待 226 授权执行的验收清单
    docs/m3-226-e2e-runbook.md 面向正式 package run 的 226 待执行端到端 runbook
    docs/profiles/a17_ota_signature_verification_contract.json 脱敏签名验证/226 工具盘点契约
    docs/profiles/a17_t1057_verified.md M0 交接说明（含可见 Erratum）
    docs/evidence/2026-12-25-m3-signature-verifier-and-python-inventory.md 只读盘点说明
    docs/evidence/2026-12-25-a17-profile-hash-erratum.md Item58 证书指纹/verifier digest/Git blob 复核
    docs/evidence/2026-12-25-a17-profile-hash-erratum.manifest.json 复核交付钉点
    docs/evidence/2026-12-26-m3-v7-six-member-layout.md M3 -02 真实 A17 六成员布局摘录（v7 修复依据）
    schemas/profile.schema.v1.json
    schemas/profile.schema.v2.json
    examples/profile.placeholder.json
    examples/profile.a16-kubi-t817-real.json
    examples/profile.a17-t1057-real.json
    tests/

## 运行

在仓库根目录无需安装、无需虚拟环境：

    PYTHONPATH=src python3 -m otatool doctor
    PYTHONPATH=src python3 -m otatool profile validate --profile examples/profile.placeholder.json
    PYTHONPATH=src python3 -m otatool profile validate --profile examples/profile.a16-kubi-t817-real.json
    PYTHONPATH=src python3 -m otatool profile validate --profile examples/profile.a17-t1057-real.json
    PYTHONPATH=src python3 -m otatool preflight --profile PROFILE.json --operation upgrade_delta --input base_package=old.pac --input target_package=new.pac
    PYTHONPATH=src python3 -m otatool package plan --profile PROFILE.json --operation full --input target_package=new.pac
    PYTHONPATH=src python3 -m otatool package plan --profile examples/profile.a16-kubi-t817-real.json --operation full --input target_package=/work/work1/xiaowei/OTAtools/A16_otatools_kubi/T817/T817_B16_V04_20261201.pac --output-dir /work/work1/xiaowei/ota_jobs/NEW-AUTHORIZED-RUN/out
    PYTHONPATH=src python3 -m otatool package run --profile examples/profile.a17-t1057-real.json --operation full --input target_package=/work/work1/xiaowei/OTAtools/A17_otatools/T1057/T1057_B17_V02_20261205.pac --output-dir /work/work1/xiaowei/ota_jobs/NEW-AUTHORIZED-RUN/results/full/out --jobs-dir /work/work1/xiaowei/ota_jobs/NEW-AUTHORIZED-RUN/jobs --timeout-seconds 1200

PowerShell 中可先设置：

    $env:PYTHONPATH = "src"
    python -m otatool doctor

命令说明：

- doctor [--profile PATH]：检查 Python 版本与运行平台；提供 profile 时同时严格校验 profile，未 verified 仅产生 warning。
- profile validate --profile PATH：严格解析、校验并输出规范化后的 profile。
- preflight --profile PATH --operation OP [--input NAME=PATH]... [--output-dir PATH]：执行所有只读必需检查；v2 profile 的 out_dir 未核实时，调用方必须给出授权根内的新输出目录。
- package plan --profile PATH --operation OP [--input NAME=PATH]... [--output-dir PATH]：先执行相同 preflight，再输出完整 dry-run 计划；不创建目录、文件、子进程或业务输出。
- package run --profile PATH --operation OP [--input NAME=PATH]... --output-dir PATH --jobs-dir PATH [--job-id ID] [--timeout-seconds 1200] [--wipe-confirmation-stdin]：正式真实执行入口。只接受 verified schema v2 prebuilt_directory profile 的 supported 操作及新的授权 output_dir；先做门禁与只读 preflight，再导入真实工具链、创建隔离 job、运行真实 M3 adapter 并发布输出。downgrade_wipe 默认从 TTY 隐藏输入读取二次确认，或用 --wipe-confirmation-stdin 从受控标准输入读取一行；无命令行 token 参数、不读环境 token，manifest 只记 token_sha256。downgrade_keep 不提示 token。A16 使用已取证共享 verifier 契约，A17 使用 profile 内嵌契约。

所有正常与错误结果都向 stdout 输出同一个 JSON envelope；package run 另向 stderr 写不含密钥/确认原值的简洁人类进度与结果摘要，真实子进程 stdout/stderr 原样保存在 job/logs/stdout.log 与 stderr.log：

    {
      "schema_version": 1,
      "command": "package plan",
      "ok": true,
      "exit_code": 0,
      "checks": [],
      "errors": [],
      "data": {}
    }

每个 CheckResult 固定包含 check_id、status、required、code、message、details；status 为 ok、warning、failed 或 skipped。

## 退出码

| 退出码 | 含义 |
| --- | --- |
| 0 | 成功；未 verified 的 warning 不改变成功退出码 |
| 2 | CLI 参数或 --input 赋值错误 |
| 3 | profile 文件读取失败、JSON 非严格格式或 schema 校验失败 |
| 4 | ExecutionGate 拒绝未 verified 的 profile 执行；JobEngine 在创建 job 目录前强制检查 |
| 5 | 一个或多个必需 preflight 检查失败 |
| 6 | 计划生成错误，例如缺少已通过 preflight 的必需指纹或操作未定义 |
| 7 | downgrade_wipe 缺少或提供错误的显式二次确认 |
| 8 | 作业准备或工具进程执行失败（含非零退出） |
| 9 | 作业超时并被终止 |
| 10 | 作业被取消 |
| 11 | 暂存产物校验或原子发布失败 |
| 12 | 非法状态迁移、活动作业被请求 clean、无效 job_id 等状态/存储错误 |
| 13 | job 不存在 |
| 14 | 作业清理失败；即使产物已生成，最终状态也记为 FAILED |
| 15 | 执行策略拒绝，例如 env/cwd 不在白名单、shell 字符串、越界运行路径或开放其他 destructive 语义 |
| 70 | 未预期内部错误 |

## M2 作业内核

M2 作业内核本身通过依赖注入的 Python API 运行；v4 的正式产品执行入口是 otatool package run，它用 RealPackageExecutor 装配已验证的真实适配器。作业只读/控制命令仍提供安全的作业查看、取消标记和 stale clean：

    PYTHONPATH=src python3 -m otatool job list --jobs-dir JOBS_DIR
    PYTHONPATH=src python3 -m otatool job show --jobs-dir JOBS_DIR --job-id JOB_ID
    PYTHONPATH=src python3 -m otatool job cancel --jobs-dir JOBS_DIR --job-id JOB_ID
    PYTHONPATH=src python3 -m otatool job clean --jobs-dir JOBS_DIR --job-id JOB_ID --stale-after-seconds 86400

### 状态机与 manifest

每个作业独占 JOBS_DIR/JOB_ID/，正常路径为：

    CREATED -> PREFLIGHT -> PREPARING -> RUNNING -> VERIFYING -> SUCCEEDED

允许的失败/取消路径为：

    CREATED -> FAILED | CANCELLED
    PREFLIGHT -> FAILED | CANCELLED
    PREPARING -> FAILED | CANCELLED
    RUNNING -> FAILED | CANCELLED
    VERIFYING -> FAILED | CANCELLED

SUCCEEDED、FAILED、CANCELLED 为终态，不允许再迁移。state.json 是当前状态镜像，manifest.json 是完整权威记录；两者都通过同目录临时文件 + fsync + os.replace 原子替换，并带单调 revision。加载时若 state.json 落后或损坏，会按 manifest.json 原子修复。

Manifest 字段包括：job_id、state/revision、created_at/updated_at/started_at/ended_at/duration_ms、operation、profile_id/profile_verified、input_hashes、toolchain_id/version/fingerprint、signing_certificate_fingerprint（仅证书 SHA-256 指纹）、process_returncode、稳定 exit_code、failure_code/failure_message、timeout_seconds、confirmation 记录、cleanup 状态、output_path、output_hashes/output_size_bytes、logs 路径、owner pid/hostname/heartbeat、runtime 路径以及完整 history。key 内容与私钥字节不会写入 manifest、日志或缓存。

作业目录:

    manifest.json / state.json / plan.json
    logs/stdout.log / logs/stderr.log
    work/            私有 cwd
    private/overlay/ 0700 目录与 0600 假 key 文件，仅本 job 使用
    staging/         假产物 ZIP 暂存
    toolchain/       从 CAS 物化的只读工具链

可恢复/清理的临时内容为 toolchain、private、work、staging、cancel.requested。成功或失败后均尝试清理这些内容，保留 manifest、state、plan 与日志供审计。

### Stale 与 clean

detect_stale 规则：

- 终态且 cleanup 未完成或 FAILED：标记 stale。
- 非终态且 heartbeat 超过 stale-after-seconds：标记 heartbeat_expired。
- 同主机 owner PID 不存在：标记 owner_process_dead。
- 其他主机且 heartbeat 未过期：按可能仍在运行处理。
- 缺少/损坏 manifest 的 job 目录：list 中标记 manifest_invalid。

job clean 仅允许终态或 stale 作业；活动作业会被拒绝且不删除任何文件。清理 stale 非终态作业时会记录 CANCELLED、exit_code=10、failure_code=STALE_WORKSPACE_CLEANED 和 stale_reason，然后删除隔离临时目录。孤立/损坏目录可整目录清理。clean 幂等。

### 受控 subprocess runner

SubprocessRunner 只接受非空 argv 数组，始终 shell=False。它拒绝字符串命令、NUL、越出 allowed_cwd_roots 的 cwd/log/cancel 路径，以及不在 env 白名单中的变量。默认仅透传 PATH/HOME/临时目录/语言及 Windows 系统必要变量，并允许 OTATOOL_JOB_ID、OTATOOL_OPERATION、OTATOOL_STAGE_DIR、OTATOOL_WORK_DIR；父进程中其他环境变量不会泄漏给子进程。

POSIX 使用 start_new_session 建立进程组并通过 killpg 终止；Windows 使用 CREATE_NEW_PROCESS_GROUP/CREATE_NO_WINDOW，超时/取消先发送 CTRL_BREAK_EVENT，再使用 taskkill /T /F 兜底（仍为 argv 数组，无用户 shell）。stdout/stderr 由独立线程逐行读取、立即 flush 到日志并可回调 on_output，避免阻塞管道。支持非零退出、timeout_seconds、threading.Event 和 cancel 文件标记。

### 内容寻址只读工具链与假 key 注入

ContentAddressedToolchainStore 将文件按 SHA-256 存入 cache/sha256/<prefix>/<digest>（0444），toolchain 快照按规范化 JSON 的 SHA-256 存入 cache/snapshots/<fingerprint>.json（0444）。快照 fingerprint 绑定 toolchain_id、toolchain_version、可执行文件逻辑路径、每个 artifact 的摘要/大小/executable 标记。verify 重新校验快照指纹、blob 大小、SHA-256 和只读位；load 拒绝 symlink、摘要不符和非规范 JSON。materialize 只把已验证 blob 复制到 job 私有 toolchain/，文件 0444（可执行文件 0555），目录 0555。POSIX 清理仅对调用方拥有的 job-private 路径恢复权限：force_rmtree 先 chmod 该 owned 目录 u+rwx，再 bottom-up 对每层目录 chmod 0700 后 unlink/rmdir；不改目标父目录、共享 CAS cache 或源树，任何 chmod/unlink/rmdir/walk 失败均向 cleanup failure 传播。

CAS 共享 cache 从不接收 key。FakeKeyInjector 只在 job/private/overlay/ 创建合成假 key：overlay 目录 0700、文件 0600（POSIX）、O_CREAT|O_EXCL、可用时 O_NOFOLLOW。它只向 manifest 返回证书 SHA-256 指纹和文件名，不返回或打印 key 内容。JobEngine 在 PREPARING 把固定 argv 中的 -k 路径替换为该 overlay 前缀；执行结束、非零、超时、取消、注入异常或 runner 异常都会在 finally 路径清除 overlay、toolchain、work 与 staging。清理步骤抛错或残留会令 cleanup=failed、作业 FAILED、退出码 14。

### 门禁与确认

ExecutionGate 在创建 job 目录前强制：

- 未 verified 的 profile：ProfileNotVerifiedError，退出码 4，不创建作业目录。
- 仅 downgrade_wipe 允许 destructive=true；其他操作标记 destructive 会以 POLICY_VIOLATION/15 拒绝。没有开放 -w/-r/-s/-x 或任意 extra flags。
- downgrade_wipe 必须传入与规定确认值匹配的 ExecutionConfirmation；缺失或错误为 CONFIRMATION_REQUIRED/7。正式 package run 从隐藏输入读取，manifest/plan 只记录 required/provided/method/confirmed_at/token_sha256，不记录原始确认词。
- M1 JobPlan 仍显式输出 destructive、confirmation_required 与 confirmation_token_sha256；M2 runtime builder 再次逐项验证固定 argv 形状，任何额外或错位 flag 均拒绝。

Python 调用示例（所有适配器均为显式注入）:

    engine = JobEngine(
        jobs_root=jobs_root,
        toolchain_store=ContentAddressedToolchainStore(cache_root),
        key_injector=FakeKeyInjector(),       # 仅假实现
        runner=FakeOrRealRunner(),
        validator=FakeArtifactValidator(),   # 仅假实现
        publisher=StagedArtifactPublisher(),
    )
    manifest = engine.execute(
        request,
        toolchain_snapshot,
confirmation=ExecutionConfirmation(token=operator_confirmed_token),  # 仅 wipe；原值不写日志/manifest
        timeout_seconds=600,
    )

### 暂存、validator 与原子发布

StagedArtifactValidator 只做结构 ZIP 校验：普通非 symlink 文件、CRC、安全成员路径、拒绝 .. / 绝对路径 / 反斜杠 / 点段 / 重复成员 / symlink 或特殊文件、限制总解压大小、至少一个文件成员。它明确返回 signature_verified=false、real_ota_validated=false。FakeArtifactValidator 额外要求 otatool-fake-artifact.json 的 format=otatool-fake-artifact-v1 且 operation 匹配，仍不代表真实验签包。真实 validator 在 M0/后续里程碑注入。

StagedArtifactPublisher 将已校验的暂存文件复制到目标目录中的临时文件，fsync 后原子发布。默认不覆盖已有输出；目标已存在会以 ARTIFACT_PUBLISH_FAILED/11 失败，既有文件保持不变。allow_replace=True 可供后续授权策略显式覆盖；测试验证失败时不留临时文件、不破坏旧产物。

### v4 正式执行入口与 226 未验证项

v4 已把 M3 真实工具链导入、公开 key pairing、AB OTA/签名契约和 Linux runner 适配器装配进正式 package run，但尚未获准在 226 真实端到端运行：

1. RealToolchainImporter 已按预构建目录导入 CAS；A17 profile 记录主入口及 supporting tool 的 M0/盘点 SHA-256，真实 226 扫描预算和权限仍待验收。
2. RealKeyInjector 只在 job 私有 overlay 注入 releasekey.pk8/releasekey.x509.pem 并比对公开证书/SPKI 指纹；本地只用合成 key 与 fake OpenSSL，未在 226 读取真实 key 内容。
3. RealOtaValidator 已区分结构校验与签名校验；未配置签名 verifier 时 blocked，配置后只接受固定契约；产品 EvidenceRecordingRealOtaValidator 自动把报告写到 job/evidence/real-ota-validation.json；Python 3.11.18 runtime 已部署，真实 226 verifier 执行仍待新 job_root/output_dir 与 lead 派工。
4. RealRunnerAdapter 默认只允许 full/upgrade_delta，from_verified_profile 从已校验 profile 绑定 allowed operations；A17 四类固定映射已用本地合成 runner 测试，A16 降级仍 blocked。
5. RealPackageExecutor 接线 RealToolchainImporter、RealKeyInjector、RealRunnerAdapter、ContractSignatureVerifier/Provisioner、RealOtaValidator、StagedArtifactPublisher 与 JobEngine；A16 验证 profile 自动使用 M0 盘点的共享 verifier 契约，A17 使用内嵌契约。Heartbeat/强杀恢复与清理已在本地测试；真实长作业、大文件与 226 主机验收仍待负责人另批。

## Profile schema v1

正式 schema 文档位于 schemas/profile.schema.v1.json，示例为 examples/profile.placeholder.json（verified=false，仅作占位，不可直接用于真实执行）。

顶层必填字段：

- schema_version：必须为整数 1。
- profile_id：小写标识符 [a-z0-9][a-z0-9._-]{0,63}。
- platform：必须为 sprd。
- android_major：必须为 16 或 17。
- soc、lunch：安全非空 token/字符串。
- source_project、sys_dir、out_dir、tools_archive、key_dir：规范化绝对路径。
- jobs：1 到 1024 的整数。
- supported_operations：非空、不重复的四类操作子集。
- verified：布尔值。
- toolchain：版本化工具链配置，toolchain_version 必须为 1。

可选字段：

- tools_sha256：64 位十六进制 SHA-256；未配置时 preflight 计算实际哈希并给出 warning。
- min_free_bytes：正整数，默认 1073741824（1 GiB）。

toolchain 必填字段：

- tools_dir：规范化绝对路径。
- executable：对象，path 必须规范化到 tools_dir 内的文件；可选 sha256。executable.path 只允许 {tools_dir} 占位符。
- cwd：只允许 {out_dir} 占位符，规范化后必须在 out_dir 内。
- key_prefix：受控的文件名前缀，不允许路径分隔符或 ..；与 key_dir 组合后用于 argv 的 -k。
- outputs：键必须与 supported_operations 完全一致；值只允许 {out_dir} 占位符，规范化后必须是 out_dir 内、且位于某个 write_dir 内的文件。
- write_dirs：可选，默认 [{out_dir}]；每一项规范化后必须在 out_dir 内。

严格规则：拒绝未知字段、重复 JSON 键、NaN/Infinity、错误类型、布尔伪装整数、重复操作、未定义占位符、任一 .. 路径段、越出 tools_dir 的 executable、越出 out_dir 的 cwd/write_dirs/outputs，以及 key_dir 与 out_dir 或 tools_dir 的重叠。原生路径在 profile 校验阶段执行 resolve(strict=False) 以识别已有符号链接逃逸。

## Profile schema v2 与 A16_kubi 真实证据

M0 证据 work/ota-m0-real-chain 的 commit 8dac10384511c17c79593f3a4eda33fcc9ce9c1c 及其机器可读交接 docs/profiles/a16_kubi_verified.json（SHA-256 b6b37762...5ad5b0）证明 A16_kubi T817 的 full 与 V03→V04 upgrade_delta 真实生成、签名、结构验证和清理均成功。该事实无法无损装入 v1：A16 使用预构建只读目录而没有已核实 tools_archive，成功命令的 cwd 是已清理的 job 只读副本，证据作业输出目录不可复用，sys_dir/jobs/min_free_bytes 未核实。因此：

- v1 文件与校验规则保持原样，不增加 v2 字段、不把 tools_archive 变可选。
- 新 schemas/profile.schema.v2.json 仍是 additionalProperties=false 的严格 schema；version 2 使用 toolchain_version=2、source_kind=prebuilt_directory，并以 executable.sha256 为必填。
- v2 顶层增加 runtime、evidence、blocked_operations、signing_certificate_fingerprint、project_facts；可选 signature_verifier 严格绑定脱敏契约文档 SHA、只读源归档/条目、ELF 二进制 SHA/大小/mode0700、固定三元 argv 与精确 marker/digest 正则；不再接受 tools_archive/tools_sha256，避免把不存在的归档伪装成证据。
- runtime 声明 host=androidserver、platform=linux、authorized_root=/work/work1/xiaowei、OS/kernel/arch。v2 中已提供的路径必须规范化并留在 authorized_root 内；POSIX 路径在 Windows 校验时保持 POSIX 语义，不转换为 C:\work。
- v2 允许 sys_dir、out_dir、jobs、min_free_bytes 为 null，但每个 null 必须在 evidence.unverified_fields 中显式声明；out_dir=null 时 outputs/write_dirs 保留 {out_dir} 模板，调用方在 preflight/plan/fake-run 时必须提供 authorized_root 内一个新的、非证据作业的 output_dir。解析后输出为 <fresh-out>/full_T817_V04_20261201.zip 或 diff_T817_V03toV04.zip。
- evidence.evidence_job_root 与 evidence_output_dir 标记主要 M0 保留证据目录；可选 immutable_evidence_job_roots 列出全部不可复用 job 根，任何与这些根重叠的 output_dir 都被拒绝。profile validate 不需要 out_dir；preflight/plan 在没有新授权输出目录时以 OUT_DIR_UNVERIFIED/5 fail-closed。
- toolchain.cwd 在 v2 可位于 out_dir 或 toolchain.tools_dir；可选 supporting_tools 逐项保存受控相对路径、SHA-256 与大小，并要求仍在 tools_dir 内。A16/A17 的真实要求都是 cwd 位于 OTAtools 根；真实运行时使用 job-private 物化副本，plan.json 保留 profile 源根。
- evidence.operation_status 必须覆盖四类操作并逐项给出 verified/blocked 与证据引用；supported_operations 只能包含 status=verified 的操作；其余进入 blocked_operations，且 blockers 必须与 evidence.operation_status 完全一致。verified=true 只有在所有 supported_operations 都有非空真实证据且无 blocker 时才合法。
- evidence.unverified_fields 显式列出 sys_dir、out_dir、jobs、min_free_bytes 为 unverified，lunch/source_project 为 observed_only；residual_blockers 记录 build type 差异、未真机安装、证据输出不可变和预构建目录模型。
- key_dir 只存脱敏目录路径；signing_certificate_fingerprint 保存主公开证书指纹及显式算法，signing_certificate_der_sha1 独立保存真实 40-hex X.509 DER SHA-1，signing_public_key_spki_sha256 独立保存公开 SPKI DER SHA-256；不写入 PK8/PEM 内容、私钥哈希或 key 文件名正文。
- 通用 v2 仍允许主指纹为 64-hex x509_der_sha256（可省略 algorithm）或 40-hex x509_der_sha1（必须显式）；A16/A17 已按 Item58 erratum 固定主指纹为完整 64-hex X.509 SHA-256，并显式 x509_der_sha256，不把真实 DER SHA-1 或 SPKI SHA-256 混入主指纹。verifier Digest 独立为归档 Signed data SHA-256。

examples/profile.a16-kubi-t817-real.json 是脱敏 A16_kubi 真实 profile：

- profile_id=a16-kubi-t817，android_major=16，soc=sharkl5pro，lunch=ums512_1h10_Natv_k515-userdebug-gms（observed_only）。
- source_project=/work/work1/xiaowei/1_sprd16（observed_only），sys_dir=null，out_dir=null，jobs=null，min_free_bytes=null，key_dir=.../1_sprd16/SYS/vendor/sprd/release/apk_key，key_prefix=releasekey。
- 实际工具模板为 {tools_dir}/build/make/tools/releasetools/ota_from_pac_files，SHA-256=93186d06...323789e，cwd={tools_dir}；实际 rc=0 argv 精确符合 common=[tool,-p sharkl5pro,-k <key_dir>/releasekey] + full -t <V04.pac> <output.zip> 与 upgrade_delta -b <V03.pac> -t <V04.pac> <output.zip>。
- outputs 只保存已核实的文件名模板；M0 的实际输出在 evidence_output_dir，属于不可变证据，不作为可写 out_dir。新 plan/fake-run 必须传入 fresh authorized output_dir。
- supported_operations 仅有 full、upgrade_delta 且 verified=true；downgrade_wipe（未执行 -d/-w）与 downgrade_keep（未执行 -o）均为 blocked，不生成猜测 argv；M2 JobEngine 在创建 job 前以 OPERATION_BLOCKED/5 拒绝二者，即使提供 wipe token 也不会执行。
- evidence 记录公开 X.509 SHA-256 主指纹 c8be8fc1...870d025（x509_der_sha256）、独立真实 X.509 DER SHA-1 6ef5a471...ea813d、独立 SPKI DER SHA-256 1ae8707a...301fab、M0 结果哈希与耗时、清理 PASS、handoff JSON SHA-256；显式 residual blockers 记录 userdebug/user build type 差异、未做真机安装、证据输出不可变、无 otatools.zip 而采用预构建目录。

A17 T1057 真实 profile 为 examples/profile.a17-t1057-real.json：

- 来源 work/ota-m0-real-chain@7b861f7a526e3c4d338906ec9be5632c5b1705b7 的 Item58 erratum（docs/evidence/2026-12-25-a17-profile-hash-erratum.md/.manifest.json）及 docs/profiles/a17_t1057_verified.md（含可见 Erratum）、a17_t1057_verified.json（Git blob 41,548 bytes，SHA 59298941...e87193；旧 42,400/e815...只是 Windows CRLF 检出字节，内容无漂移）、real-chain/downgrade 证据、M3 verifier/Python 盘点与 a17_ota_signature_verification_contract.json（SHA 85602af1...aa4d）。
- profile_id=a17-t1057，Android 17 / SDK 37，soc=sharkl5pro，source_project=/work/work1/xiaowei/4_sprd17（observed_only，sourced=false），lunch=ums512_full_64only_k618-rr-userdebug-gms（observed_only），sys_dir=null，out_dir=null，jobs=null，min_free_bytes=null。
- toolchain.tools_dir=/work/work1/xiaowei/OTAtools/A17_otatools；真实主入口 {tools_dir}/build/make/tools/releasetools/ota_from_pac_files，SHA-256 cc775e37...d698f53ca；supporting_tools 记录 target_files_from_pac、ota_from_target_files、add_img_to_target_files、avbtool、delta_generator 与 signapk.jar 的盘点 SHA/大小；cwd={tools_dir}，key_prefix=releasekey。
- 公开证书主指纹为完整 64-hex X.509 SHA-256 0ec634d05b04ac103e1b7b13513c4949408f4b2fb669a1297a8ff90b1084e614，显式 algorithm=x509_der_sha256；真实 X.509 DER SHA-1 独立为 bb098cb8050307eabb51b0557f4ccd22f80453bc；公开 SPKI DER SHA-256 独立为 cdc3a3fa84e8f8b559dc2ea66bccc2c7855ef3e922cf1f29d528dae94f52b5af。无私钥内容或 key 文件名正文。
- supported=[full,upgrade_delta,downgrade_wipe,downgrade_keep]，verified=true。真实 full V02（4,032,995,401 bytes，SHA adc07c3a...c9965）与 V01→V02 upgrade_delta（102,348,959 bytes，SHA 1fa7b66e...fdeca2b7）均完成 ZIP/AB/签名验证。
- 真实 downgrade_wipe（96,316,004 bytes，SHA a4ce8952...010f5b0）固定使用 -d -b V02_20261205 -t V01_20261126；-d 映射 --downgrade，实际 metadata 为 ota-downgrade=yes、ota-wipe=yes，POWERWASH=1。真实 downgrade_keep（96,315,977 bytes，SHA c2f7a957...de3523）固定使用 -o -b V02 -t V01；-o 映射 --override_timestamp，并非直接的 keep 布尔开关，keep 语义来自实际 metadata ota-downgrade=yes、无 ota-wipe 且无 POWERWASH。两者 ZIP/AB/签名均 PASS，均不追加 -w/-r/-s/-x。
- evidence_job_root=a17-20261225-1921-t1057 与 immutable_evidence_job_roots 中的 a17-downgrade-20261225-200326 都是不可变证据，不作为可写 out_dir；新 plan 需 fresh authorized output_dir，四类输出模板为 full_T1057_V02_20261205.zip、diff_T1057_V01toV02.zip、downgrade_wipe_T1057_V02toV01.zip、downgrade_keep_T1057_V02toV01.zip。wipe 仍需规定的隐藏二次确认，keep 不要求 wipe token。
- signature_verifier 绑定 check_ota_package_signature ELF64 x86-64、SHA-256 91a3b81a...b8d893、24,719,502 bytes、job 内 mode0700；只从只读 split_build_otatools.zip 的 bin/check_ota_package_signature 提取到新 job/verifier 并先验源归档哈希/条目/二进制哈希，或以显式授权只读二进制复制；argv 固定为 verifier、public certificate、archive，rc0 且精确匹配两条 VERIFIED 行，可选 Digest 64hex。该 Digest 是归档 Signed data SHA-256（full 44f8d1...307d、diff ac82cc...e1b、wipe 3b885c...eeb、keep e9010e...22b），不是证书或 SPKI 指纹。
- 显式 residual/unverified：项目配置 userdebug vs 非 test PAC user/release-keys；source/lunch/make sourced=false；设备刷机/安装及设备端实际 wipe/keep 行为未验收；无普通 tools_archive；生成 diff 与只读 reference diff 字节不同；M0 c884a7d profile 保留取证当时“226 仅系统 Python 3.6.9、无获批3.11+”的历史字段，负责人后续已批准部署 standalone Python 3.11.18 到 /work/work1/xiaowei/ota_runtime/python-3.11/bin/python3（证据 commit 492ddf1），当前不再把它当未就绪 blocker；历史 verifier 日志未保留完整 cwd/env；AVB 设备信任链未测试。Item58 erratum 已纠清旧“40-hex 被误标 SHA-256”与 Git blob/CRLF 质疑：0E:C6...:14 是 64-hex X.509 SHA-256，真实 DER SHA-1 独立为 bb098c...53bc，profile 不再保留这两个旧 discrepancy blocker；verifier Digest 是归档 Signed data SHA-256。

旧 examples/profile.placeholder.json 仍为 schema v1、verified=false，仅作为未验证占位；A17 T1057 v2 真实 profile 在 c884a7d 四类产物证据上消费 7b861f7 Item58 erratum，纠正证书/SPKI/digest 语义并保留设备侧与历史 M0 runtime 字段。

## 固定命令语义

planner 不接受 profile 中的自由 argv、shell 字符串、extra flags 或拼接命令，只输出以下四种固定 argv 形状（argv 为数组，shell=false）：

    common = [tool, "-p", soc, "-k", "<key_dir>/<key_prefix>"]

    full:
      common -t <target_package> <output>

    upgrade_delta:
      common -b <base_package> -t <target_package> <output>

    downgrade_wipe:
      common -d -b <base_package> -t <target_package> <output>

    downgrade_keep:
      common -o -b <base_package> -t <target_package> <output>

其中 downgrade_wipe 的 -d 是布尔开关并映射工具 --downgrade；downgrade_keep 的 -o 是布尔开关并映射 --override_timestamp，并不是直接的 keep 选项，keep 语义由实际输出 metadata（ota-downgrade=yes、无 ota-wipe、无 POWERWASH）证明。输出始终是最后一个位置参数。full、upgrade_delta 不附加 -d 或 -o；四类操作均不接受 -w/-r/-s/-x 或任意额外参数。

A16_kubi 的 M0 真实成功命令仅核实 full 与 upgrade_delta；其真实 profile 将两降级列为 blocked，preflight/JobEngine 在作业创建前返回 OPERATION_BLOCKED/5。A17 T1057 的 c884a7d M0 真实 downgrade job 则已核实 V02_20261205→V01_20261126 的 -d 与 -o 两种固定形状、ZIP/AB/签名和 metadata 语义；设备端实际 wipe/keep 仍未被验证。

输入名固定：full 只需要 target_package；upgrade_delta、downgrade_wipe、downgrade_keep 需要 base_package 与 target_package。对两类降级操作，base_package 是较新版本，target_package 是较旧版本。

downgrade_wipe 的 preflight 与 plan 都显式带有 destructive=true、confirmation_required=true 和 warning；M2 真实执行入口必须在通过 ExecutionGate 后再次要求用户明确确认。

JobPlan 的 data 包含 profile_schema_version、toolchain_version/source_kind、完整 argv、cwd、每个输入的绝对路径、大小和 SHA-256、input_hashes 映射、output_path、将写入的 write_dirs、工具归档/可执行文件路径与哈希、jobs、shell=false、destructive/confirmation_required、confirmation_token_sha256（仅 wipe）和 warnings；不输出原始确认词。

## Preflight 与密钥边界

必需检查覆盖：

- profile 支持该 operation，输入集合完全匹配固定契约；blocked_operations 中的操作返回 OPERATION_BLOCKED 与具体 blocker，不生成 argv。
- source_project、tools_dir 是存在且可读/可搜索的目录；v2 sys_dir=null 时给出 FIELD_UNVERIFIED warning，不伪称已验证。
- v1：tools_archive 存在、为普通可读文件；配置 tools_sha256 时哈希必须一致。v2：source_kind=prebuilt_directory，不要求 tools_archive，但必须验证预构建 tools_dir。
- executable 位于 tools_dir，存在、可读/可执行；配置 sha256（v2 必填）时哈希必须一致。
- 每个必需输入存在、为普通可读文件、不能位于 key_dir，并计算 SHA-256；缺失、多余或路径越界均失败。
- key_dir 存在、为目录且 stat/access 可读可搜索。
- v1/已解析 v2 out_dir、configured write_dirs 以及输出父目录的最近已存在祖先可写；v2 out_dir=null 必须提供授权根内且不重叠证据作业的新 output_dir，否则 OUT_DIR_UNVERIFIED。min_free_bytes 为整数时比较余量；为 null 时只报告 disk.free 的实测值并给出 MIN_FREE_UNVERIFIED warning。v1 cwd 必须可写；v2 cwd 若指向只读 prebuilt tools_dir，仅要求存在且可读/可搜索。
- 输出不得已经是目录；若输出文件已存在则给出覆盖 warning。

未 verified 的 profile 在 validate/preflight/plan 中只产生 warning。M1 不暴露 execute；v4 package run 在 preflight、工具链导入、cache 或 job 创建前调用 ExecutionGate.require_verified 与 profile.ensure_verified_for_execution，未 verified 时抛出稳定退出码 4 的 ProfileNotVerifiedError。

对 key_dir，preflight 只调用 os.stat 与 os.access，不 open、不列出、不 scandir、不递归、不记录任何密钥内容；-k 使用受控的 key_dir/key_prefix 路径字符串。tools_archive、可执行文件或输入若与 key_dir 重叠也会在校验/预检阶段被拒绝。测试用 sentinel 密钥文件和 open/listdir/scandir 守卫验证该边界。

### Linux runtime 与 226 验证边界

A16_kubi 真实 profile 的路径是 androidserver（226）Linux 路径，本机 Windows 无法访问，也不能用本机路径替身冒充远端真实 key 或工具已验证。实现和验证分三层：

1. profile validate 在 Windows 上纯 schema 校验，保留 POSIX 语义并输出 runtime/evidence/blockers；真实 example 已通过。
2. 单元测试用 A16 M0EvidenceFactProbe 只返回脱敏证据里记录的目录/文件存在性、权限、大小、磁盘和 SHA-256 事实；它不访问本机或远端文件系统。调用方另外传入虚拟 fresh output_dir（位于授权根内、与不可变证据作业不重叠）；该 A16 事实探针下 full 与 upgrade_delta 的 preflight 通过、固定 argv 与 M0 rc=0 映射一致，A16 wipe/keep 明确 blocked；A17 的 M0 c884a7d 事实探针则覆盖四类 verified 计划，见下文。测试还断言 key_dir 仅被 stat/access，未查询任何子路径；sys_dir/min_free_bytes 只作为 FIELD_UNVERIFIED/MIN_FREE_UNVERIFIED warning。
3. 需要真实主机事实的 preflight 项只能在 226 runtime 复核：source_project/key_dir/tools_dir 的真实当前存在性与 POSIX 权限、executable 与输入 PAC 的实时哈希、新授权 output_dir 的创建/写权限与 disk.free、output.path 当前状态，以及真实 key_dir 可访问性。sys_dir 与数值 min_free_bytes 尚未核实。本任务未访问 226、未读取任何 key 内容，不声称这些本地事实已经对真实主机重验。

profile.runtime.platform=linux 时，在非 POSIX 主机上的输入路径保持 POSIX 规范化；若使用真实 SystemProbe，本机 Windows 对 /work/... 不可访问会 fail-closed，而不是把路径误映射到 C:\work 后伪装成功。

M2 集成测试 test_integration_real_profile_m2.py 用真实 v2 profile、证据事实探针、合成 CAS 假工具快照、VirtualFakeRunner 与 VirtualPublisher 执行 full/upgrade fake-run：plan.json 保留 v2 cwd/toolchain/输入/新输出路径，job 使用本地隔离目录、假 overlay、假 ZIP 校验及 cleanup，但不把虚拟 /work 输出写成真实文件，也不把 fake-run 当作 226 Linux 实跑或真实签名验证。M2 JobEngine 在创建 job 前拒绝 A16 降级操作，并要求 full/upgrade 提供 fresh authorized output_dir。

## M0 真实数据填充状态

历史上 v1 为 A17/A16 候选保留占位字段；现在 A16_kubi T817 与 A17 T1057 均已由 M0 真实隔离闭环接入 v2，旧 placeholder 仅保留为未验证示例。A16 已完成与仍待确认项：

1. profile_id=a16-kubi-t817、soc=sharkl5pro、android_major=16、lunch=ums512_1h10_Natv_k515-userdebug-gms（observed_only）。
2. source_project=/work/work1/xiaowei/1_sprd16（observed_only，AOSP 语义未用于预构建闭环）；sys_dir=null/unverified；out_dir=null/unverified，M0 证据输出目录不可复用；key_dir 已填；A16 无 tools_archive，由 v2 prebuilt_directory 表达。
3. toolchain.tools_dir、实际 executable 模板 {tools_dir}/build/make/tools/releasetools/ota_from_pac_files 与 sha256、cwd=工具链根、key_prefix=releasekey；full/upgrade outputs 保存已核实文件名模板，plan/run 时从 fresh authorized output_dir 展开；降级 outputs 不猜测并列为 blocked。
4. key_dir 真实目录路径、完整 64-hex X.509 SHA-256 c8be8fc1...870d025（x509_der_sha256）、独立真实 DER SHA-1 6ef5a471...ea813d 与 SPKI SHA-256 1ae8707a...301fab 已按 Item58 校正；M0 做过真实签名并验证 MATCH，本机未访问 key，真实目录权限仍需在 226 runtime 复核。
5. jobs=null/unverified，min_free_bytes=null/unverified（不再用默认值冒充已核实阈值）；preflight 只报告可用磁盘并以 warning 标明未核实。
6. residual blockers：project build_variant=userdebug 与选中 PAC build type=user 的差异、尚未真机安装、证据作业输出不可变、A16 是预构建目录而非 zip、以及 M0 未执行降级操作；均需后续授权和证据解除。

A17 已完成与仍待确认项：

1. profile_id=a17-t1057、android_major=17、soc=sharkl5pro、source_project=/work/work1/xiaowei/4_sprd17（observed_only，sourced=false）、lunch=ums512_full_64only_k618-rr-userdebug-gms（observed_only）、key_dir=/work/work1/xiaowei/4_sprd17/SYS/vendor/sprd/release/apk_key。
2. toolchain.tools_dir=/work/work1/xiaowei/OTAtools/A17_otatools；主入口与六个 supporting tool（含 delta_generator/signapk.jar）有盘点 SHA/大小；cwd={tools_dir}；四类输出模板均已核实；无普通 tools_archive。
3. 公开证书主指纹为完整 64-hex X.509 SHA-256 0ec634d05b04ac103e1b7b13513c4949408f4b2fb669a1297a8ff90b1084e614（x509_der_sha256）；真实 DER SHA-1 独立为 bb098cb8050307eabb51b0557f4ccd22f80453bc；SPKI DER SHA-256 独立为 cdc3a3fa84e8f8b559dc2ea66bccc2c7855ef3e922cf1f29d528dae94f52b5af；verifier Digest 是归档 Signed data SHA-256。未写入私钥内容或 key 文件名正文。
4. sys_dir/out_dir/jobs/min_free_bytes=null/unverified；两个保留证据 job 均列入 immutable_evidence_job_roots 且不复用；delta_generator 哈希已由 M3 盘点补齐；四类操作均由 c884a7d M0 产物证据 verified，profile 消费 7b861f7 Item58 erratum；未刷机/真机安装、设备端 wipe/keep 未核实；source/lunch/make 未执行；reference diff 字节不同；profile 保留历史 runtime blocker，负责人现已批准部署 Python 3.11.18（commit 492ddf1），真实 E2E 尚待新 job_root/output_dir 与 lead 执行。

## M3 真实 runtime 适配器（尚未接真实 226）

M3 增加可在未来 226 Linux runtime 注入的真实适配器，但本分支没有访问 226，也没有真实工具/key/PAC 大文件；本地只验证合成小型数据与假执行器。

- RealToolchainImporter：面向 prebuilt_directory，按 include/exclude policy 扫描稳定排序文件清单与关键 executable/脚本 SHA-256；排除 T817/release_T817、PAC 与 key-like 文件；拒绝 symlink/特殊文件、缺失必需项、哈希不符与 POSIX execute bit 缺失；错误码精确区分 SYMLINK_FORBIDDEN（symlink source root/include root/目录/普通文件成员）与 SPECIAL_FILE_FORBIDDEN（非普通文件的 source root/include root/文件成员），不再使用合并的 symlink/special 错误码；按文件数/单文件/总字节/剩余磁盘预算 fail-closed；CAS import 只写 blob/快照，materialize 生成 0444/0555 多可执行只读 job 副本，复制/导入失败不留有效 snapshot 或部分 job copy。
- RealKeyInjector：只把受控 key_prefix 的 .pk8 与 .x509.pem 复制到 job/private/overlay（0700/0600、O_EXCL）；源非 symlink；拒绝与源 key_dir 重叠；以固定无 shell OpenSSL argv 只比较派生公钥 DER 与公开证书公钥 DER；按 profile 主指纹算法计算公开证书摘要，A16/A17 均显式 x509_der_sha256（完整 64-hex），并独立核验 signing_certificate_der_sha1（真实 40-hex DER SHA-1）与 signing_public_key_spki_sha256。Python 不保留/打印私钥内容；pair/fingerprint/DER SHA-1/SPKI/复制失败立即清理 overlay，finally cleanup；manifest 只记公开主指纹、算法、DER SHA-1、SPKI，不记 key 内容或 Digest（Digest 不属于 key pairing）。
- RealOtaValidator：独立建模结构校验（ZIP 安全/CRC、六个真实 AB 成员、metadata 的 AB/device/SDK/build、payload_properties 的 size/hash、payload/metadata/care_map 非空、embedded otacert）与签名验证。六个必需成员固定为 META-INF/com/android/metadata、META-INF/com/android/metadata.pb、META-INF/com/android/otacert、care_map.pb、payload.bin、payload_properties.txt；文本 key=value metadata 只从 META-INF/com/android/metadata 读取，protobuf metadata 从 META-INF/com/android/metadata.pb 定位并校验 file_size 非空。缺少任一真实成员（包括只给顶层 metadata.pb 的旧合成布局）统一返回 OTA_REQUIRED_MEMBER_MISSING，结构无效且签名状态为 skipped_structure_invalid；路径/解压预算/CRC/重复成员等门禁不变。otacert 按主指纹算法计算完整 X.509 SHA-256，并独立核验真实 X.509 DER SHA-1 与 SPKI DER SHA-256；T1057 配置 T1057/SDK37/Android17/user/release-keys。downgrade_wipe 结构门禁要求 metadata ota-downgrade=yes、ota-wipe=yes 且材料 POWERWASH=1；downgrade_keep 要求 ota-downgrade=yes、无 ota-wipe 且无 POWERWASH，不把 -o 解释成显式 keep 布尔量。结构结果保留为 structure_valid；未提供 verifier 时签名 blocked/SIGNATURE_VERIFIER_COMMAND_UNVERIFIED。ConfiguredExternalSignatureVerifier 对输出逐行 fullmatch 精确 VERIFIED 行，提取可选 Digest 64hex 仅作 signed_data_sha256_digest（归档 Signed data SHA-256），绝不作证书/SPKI 指纹；不保存 stdout/stderr 内容。
- JobPrivateSignatureVerifierProvisioner/ContractSignatureVerifier：从显式只读 split_build_otatools.zip 的 bin/check_ota_package_signature 或显式授权只读二进制复制到 fresh job/verifier；先验源归档/条目/大小/SHA-256 与 ELF64 x86-64，失败即清理；固定 argv 为 verifier、public certificate、archive，cwd=job root，HOME/TMP/cache/TOOLCHAIN out-bin PATH 受控；verifier 与上下文 finally 清理。
- RealRunnerAdapter：默认仅允许 full/upgrade_delta；from_verified_profile 要求 verified 并把允许集合严格绑定到 profile.supported_operations，A17 四类固定 argv 才放行。校验 job-private toolchain cwd、只读工具/可执行文件、overlay key 前缀、授权根输入与 staging 输出；拒绝 -w/-r/-s/-x、错位/冲突 -d/-o 与未允许操作。创建 job/bin、home、tmp、cache 0700 与 mktemp 包装器 0700；设置受控环境；记录 heartbeat 并在 finally 清理 owned entries。
- Heartbeat 与强杀恢复：HeartbeatWriter 周期原子写 worker/child 身份；JobStore stale 检测读取 heartbeat；clean 仅在 Linux /proc 的 starttime 与记录一致且 pgrp==child_pid 时 killpg SIGKILL，防 PID 复用，再清理 transient。M3 JobEngine 对 prebuilt_directory 将运行时 cwd 映射为 job-private materialized toolchain 根，plan.json 仍保留 profile 的 source tools_dir。

## v4 正式真实执行入口

otatool package run 是长期产品入口，替代验收 runbook 中仅供辅助的 job-local 编排脚本：

1. 先严格加载 profile，ExecutionGate 强制 verified 与 supported operation；只接受 schema v2 prebuilt_directory profile。--output-dir 必须是 runtime.authorized_root 内新的不存在目录；--jobs-dir 必须严格在授权根内、不重叠 key/tools/source/evidence/output，parent 已存在且已有目录不得 group/world 可写（POSIX）。cache 默认 jobs_dir 同级 cache，也不得越界或重叠保护路径。
2. 在创建 cache/jobs/输出或导入工具链前，先做只读 preflight 与 build_job_plan；未能通过返回退出码 5，未 verified 返回 4，未支持操作返回 5/OPERATION_BLOCKED，错误计划返回 6。
3. downgrade_wipe 仅在 preflight 通过后要求二次确认：默认从真实 TTY 用 getpass 隐藏读取；受控自动化可用 --wipe-confirmation-stdin 只读取 stdin 一行。CLI 没有 token 值参数、不读取环境 token、不打印/保存原值；确认在创建 cache/jobs 前先校验，错误/空返回 7，无 TTY 且未显式受控 stdin 返回 15。downgrade_keep 不请求 wipe token，给 keep 传 --wipe-confirmation-stdin 返回 2。
4. RealPackageExecutor.from_profile 随后导入预构建工具链到 CAS（A17 include build/device/out/out_system/Guide.txt，A16 默认无 out_system；均排除旧 T817/T1057 release 与 key-like 后缀），并装配真实 adapter；不 import 测试 fake/probe。JobEngine.create_job 对新建 jobs root 与 job dir 设置 0700（POSIX），每 job 独立目录。
5. 执行成功或失败都返回 stdout JSON envelope，command=package run，data.manifest 与 data.summary 给出状态、退出码、输出路径/大小/SHA、cleanup、日志路径、validation evidence 路径/SHA 与真实模块 provenance；stderr 保留简洁不含密钥/确认原值的 human progress 与 result summary。真实子进程 stdout/stderr 原文仍只落 job/logs/stdout.log 与 stderr.log。
6. 真实 verifier 成功后的结构/签名报告自动持久化到 jobs/JOB_ID/evidence/real-ota-validation.json，包括固定 argv order、provisioning source/binary SHA、精确 VERIFIED markers、可选 signed_data_sha256_digest、无 stdout/stderr 原文。JobStore job list/show/cancel/clean 与 heartbeat/stale 强杀语义继续覆盖正式执行产生的作业；输出默认不覆盖，失败清理/KEY_REMAINING 审计与稳定退出码保持。
7. 本地测试用合成工具/key/ELF/包与注入 fake command runner，证明四类真实 adapter 接线、门禁、token 隐藏输入、不泄密、失败/超时/预取消清理和 provenance；v5 Item58 erratum 与 v6 Linux 清理修复保持不回退；v7 以 M3 -02 真实六成员证据修复 validator 路径假阴性。获批 Python 3.11.18 runtime 已就绪，v7 真实 M3 E2E 仍待架构师分配新 job_root/output_dir 并指派 lead 在 226 执行；设备侧验收仍待后续派工，不在本分支声称已执行。

当前状态（详见 docs/m3-real-runtime-acceptance.md 与 docs/evidence/2026-12-26-m3-v7-six-member-layout.md）：负责人已批准并部署 standalone Python 3.11.18 到 /work/work1/xiaowei/ota_runtime/python-3.11/bin/python3（runtime manifest SHA-256 e04d4e...34bd、证据 commit 492ddf1；ldd/GLIBC/标准库 imports 已验证），Python runtime 不再是未就绪 blocker。v5 在 m3-e2e-20261225-01 Linux 单测 fail-closed；v6 在 m3-e2e-20261225-02 Linux 全套 unittest 实测 rc0，Ran 190 tests，failures/errors/skip=0，随后首个正式 full package run 生成 4,032,995,401 bytes、SHA-256 adc07c3a...c9965（与 M0 一致），但 validator 因误认顶层 metadata.pb 以 rc11 假阴性 fail-closed，后续 upgrade/wipe/keep 与独立 verifier 按失败即停未运行。v7 已据该只读证据修复全部成员路径与合成 fixture，本地回归通过；仍需负责人/架构师分配全新 M3_ROOT（不得复用 -01/-02）并由 lead 在 226 先重跑 Linux 全套单测，再顺序执行四类真实 package run。真实 226 verifier 仍未在本轮执行，依赖 /usr/bin/openssl、/bin/mktemp 与工具树 out-bin PATH，且本轮未访问 226。新运行不得复用保留的 A17 evidence job、A16 evidence job 或旧 -01/-02 运行根；A17 四类产物操作已有 M0 verified 证据；A16 降级仍 blocked，A17 设备刷机/安装及设备端 wipe/keep 仍 unverified；source/lunch/make、reference diff 字节等同与 AVB 设备信任链仍待后续处理。Item58 erratum（work/ota-m0-real-chain@7b861f7）已消费并固定回归断言。

## 测试

在仓库根目录执行：

    PYTHONPATH=src python3 -m unittest discover -s tests -v

或使用 pytest（若本机已安装，属于可选开发工具）：

    pytest -q

测试会在系统临时目录创建假 profile、假 PAC 输入、假工具、假归档、假产物 ZIP、合成 ELF verifier、假工具链 CAS 与假 sentinel 密钥文件。M1 覆盖 v1/v2 schema 错误、路径穿越/越界、未 verified 拒绝、缺工具/输入/归档、哈希不匹配、磁盘不足、权限拒绝、固定 argv、稳定退出码、JSON CLI 与无副作用保证。M2 覆盖完整状态机、原子写失败回滚、stale 检测与 clean、成功/非零/超时/取消/KeyboardInterrupt、流式日志、env/cwd 白名单、CAS 篡改、overlay 最小权限与 finally 清理、flaky 注入/runner 失败、共享 cache 无 key、wipe 二次确认记录、ZIP 安全、原子发布与 manifest。test_linux_cleanup_regressions.py 覆盖 owned 目录在 unlink/rmdir 前 chmod 0700 的调用顺序、权限失败传播、共享 cache 模式不变、stale clean、取消/超时后只读 materialized tree 无残留，以及清理失败将成功路径改为 FAILED/退出码14。test_real_toolchain.py 在 POSIX 真实 symlink/FIFO 上不跳过地断言 SYMLINK_FORBIDDEN 与 SPECIAL_FILE_FORBIDDEN。test_real_ota_validator.py 的合成 AB 归档统一使用 M3 -02 真实六成员布局：断言 exact-six 接受、六成员逐一缺失均 OTA_REQUIRED_MEMBER_MISSING 且签名 skipped_structure_invalid、仅顶层 metadata.pb 的旧布局被拒、路径穿越/解压预算/CRC/重复成员继续 fail-closed，并验证四类操作的 pre/post/downgrade/wipe/keep 文本 metadata 仍从 META-INF/com/android/metadata 正确解析。test_real_a16_profile.py 校验 A16 仅 full/upgrade verified、降级 blocked、fresh output_dir、正确主 SHA-256/DER SHA-1/SPKI 脱敏字段与 schema 未放宽；test_real_a17_profile.py 校验 c884a7d 四类 verified 证据及 7b861f7 Item58 erratum 消费、完整 X.509 SHA-256 与独立 DER SHA-1/SPKI、两个 immutable evidence job、四类 fixed argv、wipe token/keep 非 destructive、六项 supporting tool 哈希、嵌入 verifier 契约与残余 blocker，并以 JobEngine 本地 fake-run 跑通四类操作。test_fingerprint_erratum_v5.py 固定 erratum/contract 文档哈希，并精确断言 A16/A17 主 X.509 SHA-256、真实 DER SHA-1、SPKI 与四个 verifier signed-data SHA-256 digest 互不等同。test_real_toolchain.py、test_real_keys.py、test_real_runner_adapter.py、test_heartbeat_recovery.py 与 test_real_adapter_integration.py 覆盖真实适配器接口、预算/失败清理、最小权限、无 key 泄漏、heartbeat 强杀、真实 POSIX symlink/FIFO 错误码与 A16 合成集成。test_real_signature_contract.py 校验精确 VERIFIED 行、可选 signed-data Digest、verifier 源归档/条目/ELF SHA/大小/mode0700、显式只读二进制复制、固定三元 argv、受控 cwd/env、失败清理与无 stdout/stderr 原文留存，并验证 A16 verified profile 使用共享契约。test_integration_a17_m3_adapters.py 使用正式 RealPackageExecutor/EvidenceRecordingRealOtaValidator，以本地真实六成员合成工具/key/ELF/包串起全部真实 adapter，四类操作产出 SUCCEEDED manifest、validation evidence 与 module provenance，并清理 verifier/key/toolchain。test_package_run_cli.py 进一步验证 package run 四类成功与 stdout/stderr/JSON/manifest 无 token/私钥泄密、未 verified 4、A16 downgrade 5、缺/已存在 output-dir 5、jobs-dir 越界 15、wipe 错/缺 token 7/15、keep 不读 stdin且拒绝 wipe stdin 参数 2、无效 timeout 2、runner 失败/超时/预取消的 8/9/10 与 cleanup；Windows 无法创建 symlink/FIFO 时仅相应的 POSIX 用例跳过或使用 fake OpenSSL，Linux/POSIX 实际执行真实文件类型用例，均不访问 226，也不替代真实 Linux 验收。
