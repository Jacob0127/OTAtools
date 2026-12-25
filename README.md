# OTAtool M1/M2/M3 · Profile v1/v2

OTAtool 是一个面向 Windows/WSL2 与 Linux 的 Python 3.11+ 标准库命令行包。M1 实现 SPRD A16_kubi 与 A17 T1057 范围内的 profile 严格校验、只读 preflight 与固定操作计划；v2 schema 接入两份 M0 已实测脱敏证据、Linux runtime、预构建只读工具链、显式指纹算法与 blocker。M2 增加隔离作业目录、原子 manifest/状态机、受控 subprocess runner、内容寻址只读工具链、job-private 假 key 注入、暂存 ZIP 校验与原子发布；M3 增加真实预构建工具链导入、job-private 真实 key 注入、AB OTA 结构与独立签名校验接口、Linux runner 适配器与 heartbeat/强杀恢复。M3 适配器只在本地合成数据与假执行器上测试，尚未在 226 Linux runtime 接入真实执行，也不宣称真实验签包已由本项目重新验证。

## 当前范围

- 平台仅允许 platform=sprd，android_major 仅允许 16 或 17。
- 固定操作集合为 upgrade_delta、full、downgrade_wipe、downgrade_keep；具体 profile 只把有真实证据的操作列入 supported_operations，其余必须进入 blocked_operations。
- 不包含 MTK/AOSP，不推断 2_sprd16 或 5_sprd17 的具体参数。
- 运行时与测试仅依赖 Python 3.11+ 标准库；测试使用 unittest，也可由 pytest 收集。
- M1 只读取本机 profile、假输入或真输入文件并计算哈希；M2 JobEngine 只通过注入的假适配器或后续真实适配器运行，不连接远程主机、不访问 SPRD 项目树。
- A16_kubi T817 与 A17 T1057 真实 profile 依据各自 M0 脱敏证据与机器可读交接，仅 full/upgrade_delta verified；旧 v1 placeholder 保持 verified=false。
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
      real_runner.py    Linux RealRunnerAdapter、mktemp 包装器、heartbeat/清理
      heartbeat.py      worker heartbeat 与 PID 身份校验后的孤儿进程组强杀
      interfaces.py     M2 Toolchain/KeyInjector/Runner/JobEngine/ArtifactValidator 协议
    docs/m3-real-runtime-acceptance.md 待 226 授权执行的验收清单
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

PowerShell 中可先设置：

    $env:PYTHONPATH = "src"
    python -m otatool doctor

命令说明：

- doctor [--profile PATH]：检查 Python 版本与运行平台；提供 profile 时同时严格校验 profile，未 verified 仅产生 warning。
- profile validate --profile PATH：严格解析、校验并输出规范化后的 profile。
- preflight --profile PATH --operation OP [--input NAME=PATH]... [--output-dir PATH]：执行所有只读必需检查；v2 profile 的 out_dir 未核实时，调用方必须给出授权根内的新输出目录。
- package plan --profile PATH --operation OP [--input NAME=PATH]... [--output-dir PATH]：先执行相同 preflight，再输出完整 dry-run 计划；不创建目录、文件、子进程或业务输出。

所有正常与错误结果都向 stdout 输出同一个 JSON envelope：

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

M2 的核心入口是 Python API，而不是未经适配器接入的真实构建命令。CLI 提供安全的作业查看、取消标记和 stale clean：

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

ContentAddressedToolchainStore 将文件按 SHA-256 存入 cache/sha256/<prefix>/<digest>（0444），toolchain 快照按规范化 JSON 的 SHA-256 存入 cache/snapshots/<fingerprint>.json（0444）。快照 fingerprint 绑定 toolchain_id、toolchain_version、可执行文件逻辑路径、每个 artifact 的摘要/大小/executable 标记。verify 重新校验快照指纹、blob 大小、SHA-256 和只读位；load 拒绝 symlink、摘要不符和非规范 JSON。materialize 只把已验证 blob 复制到 job 私有 toolchain/，文件 0444（可执行文件 0555），目录 0555。

CAS 共享 cache 从不接收 key。FakeKeyInjector 只在 job/private/overlay/ 创建合成假 key：overlay 目录 0700、文件 0600（POSIX）、O_CREAT|O_EXCL、可用时 O_NOFOLLOW。它只向 manifest 返回证书 SHA-256 指纹和文件名，不返回或打印 key 内容。JobEngine 在 PREPARING 把固定 argv 中的 -k 路径替换为该 overlay 前缀；执行结束、非零、超时、取消、注入异常或 runner 异常都会在 finally 路径清除 overlay、toolchain、work 与 staging。清理步骤抛错或残留会令 cleanup=failed、作业 FAILED、退出码 14。

### 门禁与确认

ExecutionGate 在创建 job 目录前强制：

- 未 verified 的 profile：ProfileNotVerifiedError，退出码 4，不创建作业目录。
- 仅 downgrade_wipe 允许 destructive=true；其他操作标记 destructive 会以 POLICY_VIOLATION/15 拒绝。没有开放 -w/-r/-s/-x 或任意 extra flags。
- downgrade_wipe 必须传入 ExecutionConfirmation(token="DOWNGRADE_WIPE", method=..., confirmed_at=...)；缺失或错误为 CONFIRMATION_REQUIRED/7。Manifest 记录 required/provided/method/confirmed_at/token_sha256，不记录原始确认词。
- M1 JobPlan 仍显式输出 destructive、confirmation_required 与 confirmation_token；M2 runtime builder 再次逐项验证固定 argv 形状，任何额外或错位 flag 均拒绝。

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
        confirmation=ExecutionConfirmation(token="DOWNGRADE_WIPE"),  # 仅 wipe 需要
        timeout_seconds=600,
    )

### 暂存、validator 与原子发布

StagedArtifactValidator 只做结构 ZIP 校验：普通非 symlink 文件、CRC、安全成员路径、拒绝 .. / 绝对路径 / 反斜杠 / 点段 / 重复成员 / symlink 或特殊文件、限制总解压大小、至少一个文件成员。它明确返回 signature_verified=false、real_ota_validated=false。FakeArtifactValidator 额外要求 otatool-fake-artifact.json 的 format=otatool-fake-artifact-v1 且 operation 匹配，仍不代表真实验签包。真实 validator 在 M0/后续里程碑注入。

StagedArtifactPublisher 将已校验的暂存文件复制到目标目录中的临时文件，fsync 后原子发布。默认不覆盖已有输出；目标已存在会以 ARTIFACT_PUBLISH_FAILED/11 失败，既有文件保持不变。allow_replace=True 可供后续授权策略显式覆盖；测试验证失败时不留临时文件、不破坏旧产物。

### 待接入真实数据

M2 尚未接入真实工具链、真实签名 key 或真实验签包校验。后续需要：

1. 由 M0 确认真实工具链文件清单、版本、可执行文件、哈希与归档解压结果，再构建真实 ContentAddressedToolchainStore 快照导入器。
2. 由授权实现真实 KeyInjector，仅把最小必要 key 写入 job 私有过覆盖层并返回证书指纹；在此之前只使用 FakeKeyInjector。
3. 由真实 OTA validator/签名校验适配器替换 FakeArtifactValidator，明确报告签名与整包校验证据，不把结构 ZIP 检查当作真实验签包验证。
4. 接入真实 runner 适配器和固定 argv 的最终 A17/A16_kubi 实测映射；若参数超出固定语义，使用新 toolchain_version 与测试，禁止自由 argv。
5. 为长作业增加持久 heartbeat/恢复策略、真实大文件流式哈希/磁盘预算与清理失败告警。当前 M2 已实现单实例原子状态、stale 识别与 clean，但不自动恢复正在中断的真实作业。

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
- v2 顶层增加 runtime、evidence、blocked_operations、signing_certificate_fingerprint、project_facts；不再接受 tools_archive/tools_sha256，避免把不存在的归档伪装成证据。
- runtime 声明 host=androidserver、platform=linux、authorized_root=/work/work1/xiaowei、OS/kernel/arch。v2 中已提供的路径必须规范化并留在 authorized_root 内；POSIX 路径在 Windows 校验时保持 POSIX 语义，不转换为 C:\work。
- v2 允许 sys_dir、out_dir、jobs、min_free_bytes 为 null，但每个 null 必须在 evidence.unverified_fields 中显式声明；out_dir=null 时 outputs/write_dirs 保留 {out_dir} 模板，调用方在 preflight/plan/fake-run 时必须提供 authorized_root 内一个新的、非证据作业的 output_dir。解析后输出为 <fresh-out>/full_T817_V04_20261201.zip 或 diff_T817_V03toV04.zip。
- evidence.evidence_job_root 与 evidence_output_dir 标记 M0 保留证据目录；任何与 evidence_job_root 重叠的 output_dir 都被拒绝，M2 默认不覆盖旧产物。profile validate 不需要 out_dir；preflight/plan 在没有新授权输出目录时以 OUT_DIR_UNVERIFIED/5 fail-closed。
- toolchain.cwd 在 v2 可位于 out_dir 或 toolchain.tools_dir。A16 的真实要求是 cwd 位于 OTAtools 根；M2 真正运行时将在 job-private overlay 物化同一只读工具树，M1 dry-run plan 的 cwd 显示该 profile 根。
- evidence.operation_status 必须覆盖四类操作并逐项给出 verified/blocked 与证据引用；supported_operations 只能包含 status=verified 的操作；其余进入 blocked_operations，且 blockers 必须与 evidence.operation_status 完全一致。verified=true 只有在所有 supported_operations 都有非空真实证据且无 blocker 时才合法。
- evidence.unverified_fields 显式列出 sys_dir、out_dir、jobs、min_free_bytes 为 unverified，lunch/source_project 为 observed_only；residual_blockers 记录 build type 差异、未真机安装、证据输出不可变和预构建目录模型。
- key_dir 只存脱敏目录路径，signing_certificate_fingerprint 只存公开证书指纹及显式算法（必要时附公开 SPKI SHA-256）；不写入 PK8/PEM 内容、私钥哈希或 key 文件名正文。
- 公开证书指纹可用 64-hex X.509 DER SHA-256（x509_der_sha256，可省略 algorithm）或 40-hex X.509 DER SHA-1（必须显式 x509_der_sha1）；可选 signing_public_key_spki_sha256 单独保存 SPKI SHA-256，避免把 SHA-1 误标为 SHA-256。

examples/profile.a16-kubi-t817-real.json 是脱敏 A16_kubi 真实 profile：

- profile_id=a16-kubi-t817，android_major=16，soc=sharkl5pro，lunch=ums512_1h10_Natv_k515-userdebug-gms（observed_only）。
- source_project=/work/work1/xiaowei/1_sprd16（observed_only），sys_dir=null，out_dir=null，jobs=null，min_free_bytes=null，key_dir=.../1_sprd16/SYS/vendor/sprd/release/apk_key，key_prefix=releasekey。
- 实际工具模板为 {tools_dir}/build/make/tools/releasetools/ota_from_pac_files，SHA-256=93186d06...323789e，cwd={tools_dir}；实际 rc=0 argv 精确符合 common=[tool,-p sharkl5pro,-k <key_dir>/releasekey] + full -t <V04.pac> <output.zip> 与 upgrade_delta -b <V03.pac> -t <V04.pac> <output.zip>。
- outputs 只保存已核实的文件名模板；M0 的实际输出在 evidence_output_dir，属于不可变证据，不作为可写 out_dir。新 plan/fake-run 必须传入 fresh authorized output_dir。
- supported_operations 仅有 full、upgrade_delta 且 verified=true；downgrade_wipe（未执行 -d/-w）与 downgrade_keep（未执行 -o）均为 blocked，不生成猜测 argv；M2 JobEngine 在创建 job 前以 OPERATION_BLOCKED/5 拒绝二者，即使提供 wipe token 也不会执行。
- evidence 记录公开证书指纹 c8be8fc1...870d025、M0 结果哈希与耗时、清理 PASS、handoff JSON SHA-256；显式 residual blockers 记录 userdebug/user build type 差异、未做真机安装、证据输出不可变、无 otatools.zip 而采用预构建目录。

A17 T1057 真实 profile 为 examples/profile.a17-t1057-real.json：

- 来源 work/ota-m0-real-chain@a2802f3e442bdc22d06a9dbbd1fc002730fc7cb5 的 docs/profiles/a17_t1057_verified.json（SHA-256 794f4f86...69a21）及 a17_t1057_verified.md / 2026-12-25-a17-t1057-real-chain.md。
- profile_id=a17-t1057，Android 17 / SDK 37，soc=sharkl5pro，source_project=/work/work1/xiaowei/4_sprd17（observed_only，sourced=false），lunch=ums512_full_64only_k618-rr-userdebug-gms（observed_only），sys_dir=null，out_dir=null，jobs=null，min_free_bytes=null。
- toolchain.tools_dir=/work/work1/xiaowei/OTAtools/A17_otatools；真实主入口 {tools_dir}/build/make/tools/releasetools/ota_from_pac_files，SHA-256 cc775e37...d698f53ca；cwd={tools_dir}，key_prefix=releasekey。
- 公开 otacert 指纹为 X.509 SHA-1 0ec634d0...408f4b2f，显式 algorithm=x509_der_sha1；公开 SPKI SHA-256 为 cdc3a3fa...4f52b5af。无私钥内容或 key 文件名正文。
- supported=[full,upgrade_delta]，verified=true；真实 full V02（4,032,995,401 bytes，SHA adc07c3a...c9965）与 V01→V02 delta（102,348,959 bytes，SHA 1fa7b66e...fca2b7）均完成 ZIP/AB/签名验证。downgrade_wipe/keep 从未执行，保持 blocked/OPERATION_BLOCKED/5；不生成猜测 argv。
- evidence_job_root=a17-20261225-1921-t1057/out 为不可变证据，不作为可写 out_dir；新 plan 需 fresh authorized output_dir，输出文件名模板仍为 full_T1057_V02_20261205.zip / diff_T1057_V01toV02.zip。
- 显式 residual blockers：项目配置 userdebug vs 非 test PAC user/release-keys；source/lunch/make 未执行 sourced=false；未刷机/真机验收；无普通 tools_archive；生成 diff 与既有只读 reference diff 字节哈希不同；delta_generator 独立哈希未在清理前记录。

旧 examples/profile.placeholder.json 仍为 schema v1、verified=false，仅作为未验证占位；A17 T1057 的范围由已取证且严格 blocked 的 v2 真实 profile 表达。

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

其中 downgrade_wipe 的 -d 是清除数据的降级布尔开关；downgrade_keep 的 -o 是保留数据的降级布尔开关，不是输出路径选项。输出始终是最后一个位置参数。full、upgrade_delta 不附加 -d 或 -o；四类操作均不接受 -w/-r/-s/-x 或任意额外参数。

A16_kubi 的 M0 真实成功命令已核实 full 与 upgrade_delta 两个形状，并确认实际 executable 模板是预构建目录中的 build/make/tools/releasetools/ota_from_pac_files。downgrade_wipe 与 downgrade_keep 的通用固定形状仍保留在 planner 中供未来其他已验证 profile 使用，但 A16_kubi 真实 profile 将二者列为 blocked，preflight 返回 OPERATION_BLOCKED 并列出证据缺口；M2 JobEngine 同样在作业创建前拒绝，不会声称其 argv 已在真实主机验证。

输入名固定：full 只需要 target_package；upgrade_delta、downgrade_wipe、downgrade_keep 需要 base_package 与 target_package。对两类降级操作，base_package 是较新版本，target_package 是较旧版本。

downgrade_wipe 的 preflight 与 plan 都显式带有 destructive=true、confirmation_required=true 和 warning；M2 真实执行入口必须在通过 ExecutionGate 后再次要求用户明确确认。

JobPlan 的 data 包含 profile_schema_version、toolchain_version/source_kind、完整 argv、cwd、每个输入的绝对路径、大小和 SHA-256、input_hashes 映射、output_path、将写入的 write_dirs、工具归档/可执行文件路径与哈希、jobs、shell=false、destructive/confirmation_required、confirmation_token（仅 wipe）和 warnings。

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

未 verified 的 profile 在 validate/preflight/plan 中只产生 warning。M1 不暴露 execute 命令；interfaces.py 中 ExecutionGate.require_verified 与 profile.ensure_verified_for_execution 为 M2 强制入口，未 verified 时抛出稳定退出码 4 的 ProfileNotVerifiedError。

对 key_dir，preflight 只调用 os.stat 与 os.access，不 open、不列出、不 scandir、不递归、不记录任何密钥内容；-k 使用受控的 key_dir/key_prefix 路径字符串。tools_archive、可执行文件或输入若与 key_dir 重叠也会在校验/预检阶段被拒绝。测试用 sentinel 密钥文件和 open/listdir/scandir 守卫验证该边界。

### Linux runtime 与 226 验证边界

A16_kubi 真实 profile 的路径是 androidserver（226）Linux 路径，本机 Windows 无法访问，也不能用本机路径替身冒充远端真实 key 或工具已验证。实现和验证分三层：

1. profile validate 在 Windows 上纯 schema 校验，保留 POSIX 语义并输出 runtime/evidence/blockers；真实 example 已通过。
2. 单元测试用 M0EvidenceFactProbe 只返回脱敏证据里记录的目录/文件存在性、权限、大小、磁盘和 SHA-256 事实；它不访问本机或远端文件系统。调用方另外传入虚拟 fresh output_dir（位于授权根内、与不可变证据作业不重叠）；该事实探针下 full 与 upgrade_delta 的 preflight 通过、固定 argv 的 -p/-k/-b/-t/输出文件名与 M0 rc=0 映射一致；wipe/keep 明确 blocked。测试还断言 key_dir 仅被 stat/access，未查询任何子路径；sys_dir/min_free_bytes 只作为 FIELD_UNVERIFIED/MIN_FREE_UNVERIFIED warning。
3. 需要真实主机事实的 preflight 项只能在 226 runtime 复核：source_project/key_dir/tools_dir 的真实当前存在性与 POSIX 权限、executable 与输入 PAC 的实时哈希、新授权 output_dir 的创建/写权限与 disk.free、output.path 当前状态，以及真实 key_dir 可访问性。sys_dir 与数值 min_free_bytes 尚未核实。本任务未访问 226、未读取任何 key 内容，不声称这些本地事实已经对真实主机重验。

profile.runtime.platform=linux 时，在非 POSIX 主机上的输入路径保持 POSIX 规范化；若使用真实 SystemProbe，本机 Windows 对 /work/... 不可访问会 fail-closed，而不是把路径误映射到 C:\work 后伪装成功。

M2 集成测试 test_integration_real_profile_m2.py 用真实 v2 profile、证据事实探针、合成 CAS 假工具快照、VirtualFakeRunner 与 VirtualPublisher 执行 full/upgrade fake-run：plan.json 保留 v2 cwd/toolchain/输入/新输出路径，job 使用本地隔离目录、假 overlay、假 ZIP 校验及 cleanup，但不把虚拟 /work 输出写成真实文件，也不把 fake-run 当作 226 Linux 实跑或真实签名验证。M2 JobEngine 在创建 job 前拒绝 A16 降级操作，并要求 full/upgrade 提供 fresh authorized output_dir。

## M0 真实数据填充状态

历史上 v1 为 A17/A16 候选保留占位字段；现在 A16_kubi T817 与 A17 T1057 均已由 M0 真实隔离闭环接入 v2，旧 placeholder 仅保留为未验证示例。A16 已完成与仍待确认项：

1. profile_id=a16-kubi-t817、soc=sharkl5pro、android_major=16、lunch=ums512_1h10_Natv_k515-userdebug-gms（observed_only）。
2. source_project=/work/work1/xiaowei/1_sprd16（observed_only，AOSP 语义未用于预构建闭环）；sys_dir=null/unverified；out_dir=null/unverified，M0 证据输出目录不可复用；key_dir 已填；A16 无 tools_archive，由 v2 prebuilt_directory 表达。
3. toolchain.tools_dir、实际 executable 模板 {tools_dir}/build/make/tools/releasetools/ota_from_pac_files 与 sha256、cwd=工具链根、key_prefix=releasekey；full/upgrade outputs 保存已核实文件名模板，plan/run 时从 fresh authorized output_dir 展开；降级 outputs 不猜测并列为 blocked。
4. key_dir 真实目录路径与 M0 公开证书指纹已填；M0 做过真实签名并验证 MATCH，但本机 M1 未访问 key，真实目录权限仍需在 226 runtime 复核。
5. jobs=null/unverified，min_free_bytes=null/unverified（不再用默认值冒充已核实阈值）；preflight 只报告可用磁盘并以 warning 标明未核实。
6. residual blockers：project build_variant=userdebug 与选中 PAC build type=user 的差异、尚未真机安装、证据作业输出不可变、A16 是预构建目录而非 zip、以及 M0 未执行降级操作；均需后续授权和证据解除。

A17 已完成与仍待确认项：

1. profile_id=a17-t1057、android_major=17、soc=sharkl5pro、source_project=/work/work1/xiaowei/4_sprd17（observed_only，sourced=false）、lunch=ums512_full_64only_k618-rr-userdebug-gms（observed_only）、key_dir=/work/work1/xiaowei/4_sprd17/SYS/vendor/sprd/release/apk_key。
2. toolchain.tools_dir=/work/work1/xiaowei/OTAtools/A17_otatools；主入口 {tools_dir}/build/make/tools/releasetools/ota_from_pac_files，SHA-256 cc775e37...d698f53ca；cwd={tools_dir}；full T1057 V02 / diff T1057 V01→V02 文件名模板；无普通 tools_archive。
3. 公开 otacert 指纹保留为 40-hex X.509 SHA-1 并显式 x509_der_sha1；公开 SPKI SHA-256 单独记录。未写入私钥内容或 key 文件名正文。
4. sys_dir/out_dir/jobs/min_free_bytes=null/unverified；证据 out 不复用；delta_generator 独立哈希未记录；未刷机/真机安装；source/lunch/make 未执行；生成 diff 与既有 reference diff 字节哈希不同；两降级操作 blocked。

## M3 真实 runtime 适配器（尚未接真实 226）

M3 增加可在未来 226 Linux runtime 注入的真实适配器，但本分支没有访问 226，也没有真实工具/key/PAC 大文件；本地只验证合成小型数据与假执行器。

- RealToolchainImporter：面向 prebuilt_directory，按 include/exclude policy 扫描稳定排序文件清单与关键 executable/脚本 SHA-256；排除 T817/release_T817、PAC 与 key-like 文件；拒绝 symlink/特殊文件、缺失必需项、哈希不符与 POSIX execute bit 缺失；按文件数/单文件/总字节/剩余磁盘预算 fail-closed；CAS import 只写 blob/快照，materialize 生成 0444/0555 多可执行只读 job 副本，复制/导入失败不留有效 snapshot 或部分 job copy。
- RealKeyInjector：只把受控 key_prefix 的 .pk8 与 .x509.pem 复制到 job/private/overlay（0700/0600、O_EXCL）；源非 symlink；拒绝与源 key_dir 重叠；以固定无 shell OpenSSL argv 只比较派生公钥 DER 与公开证书公钥 DER，并按 profile 声明的 x509_der_sha256 / x509_der_sha1 计算公开证书 DER 指纹；若 evidence 提供 signing_public_key_spki_sha256，则另行比对公开 SPKI DER SHA-256。A16 省略算法的 64-hex 保持 SHA-256 兼容；A17 的 40-hex 必须显式 x509_der_sha1。Python 不保留/打印私钥内容；pair/fingerprint/SPKI/复制失败立即清理 overlay，job 结束或异常时仍 finally cleanup；manifest 只记公开指纹、算法标识与 SPKI 指纹，不记 key 内容。
- RealOtaValidator：独立建模结构校验（ZIP 安全/CRC、六个 AB 成员、metadata 的 AB/device/SDK/build、payload_properties 的 size/hash、payload/metadata/care_map 非空、embedded otacert 指纹）与签名验证。otacert 指纹按 profile 声明的 x509_der_sha256 / x509_der_sha1 计算，保留实际算法标记；T1057 可用 expected_device=T1057、SDK 37、Android 17 配置。结构结果保留为 structure_valid；未提供 verifier 配置时签名状态为 blocked/SIGNATURE_VERIFIER_COMMAND_UNVERIFIED，不把结构 PASS 当签包 PASS。ConfiguredExternalSignatureVerifier 只接受显式 binary SHA-256 与含 {archive}/{public_certificate} 的 argv 模板，要求两个 VERIFIED markers 并保留 archive/证书/二进制/输出哈希与返回码，不保存密钥内容。
- RealRunnerAdapter：在 Linux 仅接受 full/upgrade_delta 固定 argv；校验 job-private toolchain cwd、只读工具/可执行文件、overlay key 前缀、授权根输入与 staging 输出；拒绝 -d/-o/-w/-r/-s/-x。创建 job/bin、home、tmp、cache 0700 与 mktemp 包装器 0700，仅重写证据中的 /tmp/ota-from-pac-XXXXXX 模板；设置受控 HOME/TMPDIR/TEMP/TMP/XDG_CACHE_HOME/OTATOOL_JOB_TMP/PATH/PYTHONDONTWRITEBYTECODE；记录 heartbeat 并在 finally 清理 owned entries。
- Heartbeat 与强杀恢复：HeartbeatWriter 周期原子写 worker/child 身份；JobStore stale 检测读取 heartbeat；clean 仅在 Linux /proc 的 starttime 与记录一致且 pgrp==child_pid 时 killpg SIGKILL，防 PID 复用，再清理 transient。M3 JobEngine 对 prebuilt_directory 将运行时 cwd 映射为 job-private materialized toolchain 根，plan.json 仍保留 profile 的 source tools_dir。

当前真实运行 blocker（详见 docs/m3-real-runtime-acceptance.md）：226 的 M0 系统 Python 为 3.6.9，尚需授权提供 Python 3.11+；独立 check_ota_package_signature 的确切 argv 模板未在证据中固化，配置前 RealOtaValidator 对签名阶段 fail-closed；RealRunnerAdapter 真实执行依赖 Linux /usr/bin/mktemp，RealKeyInjector/RealOtaValidator 依赖 Linux /usr/bin/openssl。新运行必须由负责人指定不复用证据 job 的新授权 output_dir；downgrade 与刷机仍 blocked/unverified。

## 测试

在仓库根目录执行：

    PYTHONPATH=src python3 -m unittest discover -s tests -v

或使用 pytest（若本机已安装，属于可选开发工具）：

    pytest -q

测试会在系统临时目录创建假 profile、假 PAC 输入、假工具、假归档、假工具链 CAS、假产物 ZIP 与假 sentinel 密钥文件。M1 覆盖 v1/v2 schema 错误、路径穿越/越界、未 verified 拒绝、缺工具/输入/归档、哈希不匹配、磁盘不足、权限拒绝、固定 argv、稳定退出码、JSON CLI 与无副作用保证。M2 额外覆盖完整状态机、原子写失败回滚、stale 检测与 clean、成功/非零/超时/取消/KeyboardInterrupt、流式日志、env/cwd 白名单、CAS 篡改检测与只读物化、overlay 最小权限与 finally 清理、flaky 注入/runner 失败、共享 cache 无 key、显式二次确认记录、ZIP 安全校验、原子发布不覆盖旧产物及 manifest 字段完整性。test_real_a16_profile.py 校验 A16 证据映射、null 字段显式声明、证据输出不可复用、fresh output_dir、公开证书指纹脱敏、v1 未放宽、Windows POSIX 语义与事实探针下的 full/upgrade 计划；test_real_a17_profile.py 以同一模式验证 A17 T1057 的 17/SDK37、SHA-1 指纹算法、SPKI SHA-256、full/upgrade plan、blocked downgrade、不可复用证据输出与残余缺口，并确认 A16 指纹语义未受影响；其中 A17 JobEngine 本地 fake-run 验证 v2 plan、prebuilt_directory 的 job-private toolchain cwd、假 overlay 清理、blocked downgrade 与不写证据路径。test_integration_real_profile_m2.py 再验证真实 A16 v2 profile 的 JobEngine 本地 fake-run、合成 CAS、假 runner/publisher、缺 fresh out_dir 拒绝及 v1 兼容；这些测试不访问 226，不写成真实 /work 输出，也不声称真实验签包验证。M3 增加 test_real_toolchain.py、test_real_keys.py、test_real_ota_validator.py、test_real_runner_adapter.py、test_heartbeat_recovery.py、test_real_adapter_integration.py 与 test_integration_a17_m3_adapters.py，覆盖真实适配器接口、预算/失败清理、最小权限、无输出泄漏、heartbeat 强杀、A16/A17 SHA-1/SPKI 公开指纹映射与 JobEngine 合成集成；Windows 权限/symlink 平台差异保持 skip 或 fake OpenSSL，Linux 实机行为仍需按验收清单验证。
