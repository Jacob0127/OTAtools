# OTAtool M1 / M2

OTAtool 是一个面向 Windows/WSL2 与 Linux 的 Python 3.11+ 标准库命令行包。M1 实现 SPRD A17 与 A16_kubi 范围内的 profile 严格校验、只读 preflight 和四类 OTA 操作计划；M2 增加隔离作业目录、原子 manifest/状态机、受控 subprocess runner、内容寻址只读工具链、job-private 假 key 注入、暂存 ZIP 校验与原子发布。M2 的真实工具链和真实签名 key 尚未接入，测试只运行假工具与假 key，不宣称真实验签包已验证。

## 当前范围

- 平台仅允许 platform=sprd，android_major 仅允许 16 或 17。
- 仅支持 upgrade_delta、full、downgrade_wipe、downgrade_keep 四类操作。
- 不包含 MTK/AOSP，不推断 2_sprd16 或 5_sprd17 的具体参数。
- 运行时与测试仅依赖 Python 3.11+ 标准库；测试使用 unittest，也可由 pytest 收集。
- M1 命令只读取本机 profile、输入文件并计算哈希；M2 JobEngine 只通过注入的假适配器或后续真实适配器运行，不连接远程主机、不访问 SPRD 项目树。
- 零第三方依赖；不包含数据库、常驻服务或真实构建/签包脚本。

## 目录

    src/otatool/
      __main__.py       python -m otatool 入口
      cli.py            JSON 命令行与稳定退出码
      errors.py         稳定异常类型与 ExitCode
      models.py         ProjectProfile、PackageRequest、JobPlan、CheckResult 等
      profile.py        v1 schema 严格校验、路径规范化、ExecutionGate 基础函数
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
      interfaces.py     M2 Toolchain/KeyInjector/Runner/JobEngine/ArtifactValidator 协议
    schemas/profile.schema.v1.json
    examples/profile.placeholder.json
    tests/

## 运行

在仓库根目录无需安装、无需虚拟环境：

    PYTHONPATH=src python3 -m otatool doctor
    PYTHONPATH=src python3 -m otatool profile validate --profile examples/profile.placeholder.json
    PYTHONPATH=src python3 -m otatool preflight --profile PROFILE.json --operation upgrade_delta --input base_package=old.pac --input target_package=new.pac
    PYTHONPATH=src python3 -m otatool package plan --profile PROFILE.json --operation full --input target_package=new.pac

PowerShell 中可先设置：

    $env:PYTHONPATH = "src"
    python -m otatool doctor

命令说明：

- doctor [--profile PATH]：检查 Python 版本与运行平台；提供 profile 时同时严格校验 profile，未 verified 仅产生 warning。
- profile validate --profile PATH：严格解析、校验并输出规范化后的 profile。
- preflight --profile PATH --operation OP [--input NAME=PATH]...：执行所有只读必需检查。
- package plan --profile PATH --operation OP [--input NAME=PATH]...：先执行相同 preflight，再输出完整 dry-run 计划；不创建目录、文件、子进程或业务输出。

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

输入名固定：full 只需要 target_package；upgrade_delta、downgrade_wipe、downgrade_keep 需要 base_package 与 target_package。对两类降级操作，base_package 是较新版本，target_package 是较旧版本。

downgrade_wipe 的 preflight 与 plan 都显式带有 destructive=true、confirmation_required=true 和 warning；M2 真实执行入口必须在通过 ExecutionGate 后再次要求用户明确确认。

JobPlan 的 data 包含完整 argv、cwd、每个输入的绝对路径、大小和 SHA-256、input_hashes 映射、output_path、将写入的 write_dirs、工具归档/可执行文件路径与哈希、jobs、shell=false、destructive/confirmation_required 和 warnings。

## Preflight 与密钥边界

必需检查覆盖：

- profile 支持该 operation，输入集合完全匹配固定契约。
- source_project、sys_dir、tools_dir 是存在且可读/可搜索的目录。
- tools_archive 存在、为普通可读文件；配置 tools_sha256 时哈希必须一致。
- executable 位于 tools_dir，存在、可读/可执行；配置 sha256 时哈希必须一致。
- 每个必需输入存在、为普通可读文件、不能位于 key_dir，并计算 SHA-256；缺失、多余或路径越界均失败。
- key_dir 存在、为目录且 stat/access 可读可搜索。
- out_dir、configured write_dirs、cwd 以及输出父目录的最近已存在祖先可写；磁盘剩余空间不低于 min_free_bytes。
- 输出不得已经是目录；若输出文件已存在则给出覆盖 warning。

未 verified 的 profile 在 validate/preflight/plan 中只产生 warning。M1 不暴露 execute 命令；interfaces.py 中 ExecutionGate.require_verified 与 profile.ensure_verified_for_execution 为 M2 强制入口，未 verified 时抛出稳定退出码 4 的 ProfileNotVerifiedError。

对 key_dir，preflight 只调用 os.stat 与 os.access，不 open、不列出、不 scandir、不递归、不记录任何密钥内容；-k 使用受控的 key_dir/key_prefix 路径字符串。tools_archive、可执行文件或输入若与 key_dir 重叠也会在校验/预检阶段被拒绝。测试用 sentinel 密钥文件和 open/listdir/scandir 守卫验证该边界。

## M0 真实数据填充项

后续为 A17 与 A16_kubi 各创建独立 profile，并把 verified 保持为 false，直到 M0 实测映射确认后再由授权流程改为 true。需要填充或确认：

1. profile_id、soc、android_major、lunch。
2. source_project、sys_dir、out_dir、tools_archive 与可选 tools_sha256。
3. toolchain.tools_dir、executable.path 与可选 sha256、cwd、key_prefix、四类 operation 的 outputs 与 write_dirs。
4. key_dir 的真实目录位置与可访问权限（只检查目录，不在 M1 检查或打印密钥内容）。
5. jobs、min_free_bytes 与实测工具归档/可执行文件路径。
6. 若 A17/A16_kubi 的实测工具参数超出本版固定语义，应新增版本化 toolchain profile（例如 toolchain_version=2）及对应测试，不能通过自由 argv 注入。

## 测试

在仓库根目录执行：

    PYTHONPATH=src python3 -m unittest discover -s tests -v

或使用 pytest（若本机已安装，属于可选开发工具）：

    pytest -q

测试会在系统临时目录创建假 profile、假 PAC 输入、假工具、假归档、假工具链 CAS、假产物 ZIP 与假 sentinel 密钥文件。M1 覆盖 schema 错误、路径穿越/越界、未 verified 执行拒绝、缺工具/输入/归档、哈希不匹配、磁盘不足、权限拒绝、四类固定 argv、稳定退出码、JSON CLI 和无副作用保证。M2 额外覆盖完整状态机、原子写失败回滚、stale 检测与 clean、成功/非零/超时/取消/KeyboardInterrupt、流式日志、env/cwd 白名单、CAS 篡改检测与只读物化、overlay 最小权限与 finally 清理、flaky 注入/runner 失败、共享 cache 无 key、显式二次确认记录、ZIP 安全校验、原子发布不覆盖旧产物及 manifest 字段完整性。
