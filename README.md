# OTAtool M1 · Profile v1/v2

OTAtool M1 是一个面向 Windows/WSL2 与 Linux 的 Python 3.11+ 标准库命令行包。当前实现 SPRD A16_kubi 范围内的 profile 严格校验、只读 preflight 和固定四类 OTA 操作的计划生成；v2 schema 用于接入 M0 已实测的 A16_kubi T817 证据、Linux runtime 事实、预构建只读工具链和显式 blocker；不构建、不签包、不刷机，也不在 profile 中携带自由 argv。

## 当前范围

- 平台仅允许 platform=sprd，android_major 仅允许 16 或 17。
- 固定操作集合为 upgrade_delta、full、downgrade_wipe、downgrade_keep；具体 profile 只把有真实证据的操作列入 supported_operations，其余必须进入 blocked_operations。
- 不包含 MTK/AOSP，不推断 2_sprd16 或 5_sprd17 的具体参数。
- 运行时与测试仅依赖 Python 3.11+ 标准库；测试使用 unittest，也可由 pytest 收集。
- M1 只读取本机 profile、假输入或真输入文件并计算哈希；不连接远程主机、不访问 SPRD 项目树、不启动任何子进程工具。
- A16_kubi 真实 profile 依据 work/ota-m0-real-chain@3618dd35b17f151ab6c1b127298d1c9a82353364 的脱敏证据；A17 占位 profile 保持 verified=false。

## 目录

    src/otatool/
      __main__.py       python -m otatool 入口
      cli.py            JSON 命令行与稳定退出码
      errors.py         稳定异常类型与 ExitCode
      models.py         ProjectProfile、PackageRequest、JobPlan、CheckResult 等
      profile.py        v1/v2 schema 严格校验、路径规范化、ExecutionGate 基础函数
      preflight.py      只读检查与输入/工具哈希
      planner.py        纯 dry-run 计划与固定 argv builder
      interfaces.py     M2 Toolchain/KeyInjector/Runner/JobEngine/ArtifactVerifier 协议
    schemas/profile.schema.v1.json
    schemas/profile.schema.v2.json
    examples/profile.placeholder.json
    examples/profile.a16-kubi-t817-real.json
    tests/

## 运行

在仓库根目录无需安装、无需虚拟环境：

    PYTHONPATH=src python3 -m otatool doctor
    PYTHONPATH=src python3 -m otatool profile validate --profile examples/profile.placeholder.json
    PYTHONPATH=src python3 -m otatool profile validate --profile examples/profile.a16-kubi-t817-real.json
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
| 4 | ExecutionGate 拒绝未 verified 的 profile 真实执行；M1 无真实执行命令，供 M2 runner 强制调用 |
| 5 | 一个或多个必需 preflight 检查失败 |
| 6 | 计划生成错误，例如缺少已通过 preflight 的必需指纹或操作未定义 |
| 70 | 未预期内部错误 |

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

M0 证据 work/ota-m0-real-chain 的 commit 3618dd35b17f151ab6c1b127298d1c9a82353364 证明 A16_kubi T817 的 full 与 V03→V04 upgrade_delta 真实生成、签名、结构验证和清理均成功。该事实无法无损装入 v1：A16 使用预构建只读目录而没有 otatools.zip，成功命令的 cwd 是该工具链根，两个降级操作没有成功证据，jobs 和 lunch 的使用程度不同。因此：

- v1 文件与校验规则保持原样，不增加 v2 字段、不把 tools_archive 变可选。
- 新 schemas/profile.schema.v2.json 仍是 additionalProperties=false 的严格 schema；version 2 使用 toolchain_version=2、source_kind=prebuilt_directory，并以 executable.sha256 为必填。
- v2 顶层增加 runtime、evidence、blocked_operations、signing_certificate_fingerprint，可选 project_facts；不再接受 tools_archive/tools_sha256，避免把不存在的归档伪装成证据。
- runtime 声明 host=androidserver、platform=linux、authorized_root=/work/work1/xiaowei、OS/kernel/arch。v2 中 source_project、sys_dir、out_dir、key_dir、tools_dir、executable、cwd、outputs、write_dirs 必须全部规范化并留在 authorized_root 内；POSIX 路径在 Windows 校验时保持 POSIX 语义，不转换为 C:\work。
- toolchain.cwd 在 v2 可位于 out_dir 或 toolchain.tools_dir。A16 的真实要求是 cwd 位于 OTAtools 根；M2 真正运行时将在 job-private overlay 物化同一只读工具树，M1 dry-run plan 的 cwd 显示该 profile 根。
- evidence.operation_status 必须覆盖四类操作并逐项给出 verified/blocked 与证据引用；supported_operations 只能包含 status=verified 的操作；其余进入 blocked_operations，且 blockers 必须与 evidence.operation_status 完全一致。verified=true 只有在所有 supported_operations 都有非空真实证据且无 blocker 时才合法。
- evidence.unverified_fields 可显式列出未实测字段，例如 jobs=null；residual_blockers 可记录不影响已验证包生成、但会影响设备验收或未来执行的残余条件。
- key_dir 只存脱敏目录路径，signing_certificate_fingerprint 只存公开证书 SHA-256；不写入 PK8/PEM 内容、私钥哈希或 key 文件名正文。

examples/profile.a16-kubi-t817-real.json 是脱敏 A16_kubi 真实 profile：

- profile_id=sprd-a16-kubi-t817-real，android_major=16，soc=sharkl5pro，lunch=ums512_1h10_Natv_k515-userdebug-gms（observed_only，来源为既有 split_build 日志）。
- source_project=/work/work1/xiaowei/1_sprd16，sys_dir=.../1_sprd16/SYS，key_dir=.../1_sprd16/SYS/vendor/sprd/release/apk_key，key_prefix=releasekey。
- 实际工具是 OTAtools/A16_otatools_kubi/releasetools/ota_from_pac_files，SHA-256=93186d06...323789e；实际成功全量/差分 argv 精确符合 common=[tool,-p sharkl5pro,-k <key_dir>/releasekey] + full -t <V04.pac> <full.zip> 与 upgrade_delta -b <V03.pac> -t <V04.pac> <diff.zip>。
- outputs 指向 M0 真实输出 full_T817_V04_20261201.zip 与 diff_T817_V03toV04.zip；它们已存在，因此 M1 plan 会给出覆盖 warning，M2 默认不覆盖执行产物。
- supported_operations 仅有 full、upgrade_delta 且 verified=true；downgrade_wipe（未执行 -d/-w）与 downgrade_keep（-o 仅在整包失败尝试中出现，未成功生成降级包）均为 blocked，不生成猜测 argv。
- evidence 记录公开证书指纹 c8be8fc1...870d025、M0 结果哈希与耗时、清理 PASS；显式 residual blockers 记录 userdebug profile 与 user PAC 的 build type 差异、未做真机安装、无 otatools.zip 而采用预构建目录。

A17 的 examples/profile.placeholder.json 仍为 schema v1、verified=false；在真实 A17 整包、差分、签名与清理证据补齐前不放宽或猜测字段。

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

A16_kubi 的 M0 真实成功命令已核实 full 与 upgrade_delta 两个形状，并确认实际 executable 是预构建目录中的 releasetools/ota_from_pac_files。downgrade_wipe 与 downgrade_keep 的通用固定形状仍保留在 planner 中供未来其他已验证 profile 使用，但 A16_kubi 真实 profile 将二者列为 blocked，preflight 返回 OPERATION_BLOCKED 并列出证据缺口，不会声称其 argv 已在真实主机验证。

输入名固定：full 只需要 target_package；upgrade_delta、downgrade_wipe、downgrade_keep 需要 base_package 与 target_package。对两类降级操作，base_package 是较新版本，target_package 是较旧版本。

downgrade_wipe 的 preflight 与 plan 都显式带有 destructive=true、confirmation_required=true 和 warning；M2 真实执行入口必须在通过 ExecutionGate 后再次要求用户明确确认。

JobPlan 的 data 包含完整 argv、cwd、每个输入的绝对路径、大小和 SHA-256、input_hashes 映射、output_path、将写入的 write_dirs、工具归档/可执行文件路径与哈希、jobs、shell=false、destructive/confirmation_required 和 warnings。

## Preflight 与密钥边界

必需检查覆盖：

- profile 支持该 operation，输入集合完全匹配固定契约；blocked_operations 中的操作返回 OPERATION_BLOCKED 与具体 blocker，不生成 argv。
- source_project、sys_dir、tools_dir 是存在且可读/可搜索的目录。
- v1：tools_archive 存在、为普通可读文件；配置 tools_sha256 时哈希必须一致。v2：source_kind=prebuilt_directory，不要求 tools_archive，但必须验证预构建 tools_dir。
- executable 位于 tools_dir，存在、可读/可执行；配置 sha256（v2 必填）时哈希必须一致。
- 每个必需输入存在、为普通可读文件、不能位于 key_dir，并计算 SHA-256；缺失、多余或路径越界均失败。
- key_dir 存在、为目录且 stat/access 可读可搜索。
- out_dir、configured write_dirs 以及输出父目录的最近已存在祖先可写；磁盘剩余空间不低于 min_free_bytes。v1 cwd 必须可写；v2 cwd 若指向只读 prebuilt tools_dir，仅要求存在且可读/可搜索。
- 输出不得已经是目录；若输出文件已存在则给出覆盖 warning。

未 verified 的 profile 在 validate/preflight/plan 中只产生 warning。M1 不暴露 execute 命令；interfaces.py 中 ExecutionGate.require_verified 与 profile.ensure_verified_for_execution 为 M2 强制入口，未 verified 时抛出稳定退出码 4 的 ProfileNotVerifiedError。

对 key_dir，preflight 只调用 os.stat 与 os.access，不 open、不列出、不 scandir、不递归、不记录任何密钥内容；-k 使用受控的 key_dir/key_prefix 路径字符串。tools_archive、可执行文件或输入若与 key_dir 重叠也会在校验/预检阶段被拒绝。测试用 sentinel 密钥文件和 open/listdir/scandir 守卫验证该边界。

### Linux runtime 与 226 验证边界

A16_kubi 真实 profile 的路径是 androidserver（226）Linux 路径，本机 Windows 无法访问，也不能用本机路径替身冒充远端真实 key 或工具已验证。实现和验证分三层：

1. profile validate 在 Windows 上纯 schema 校验，保留 POSIX 语义并输出 runtime/evidence/blockers；真实 example 已通过。
2. 单元测试用 M0EvidenceFactProbe 只返回脱敏证据里记录的目录/文件存在性、权限、大小、磁盘和 SHA-256 事实；它不访问本机或远端文件系统。该事实探针下 full 与 upgrade_delta 的 preflight 通过、固定 argv 精确匹配 M0 rc=0 命令；wipe/keep 明确 blocked。测试还断言 key_dir 仅被 stat/access，未查询任何子路径。
3. 需要真实主机事实的 preflight 项只能在 226 runtime 复核：source_project/sys_dir/out_dir/key_dir/tools_dir 的真实当前存在性与 POSIX 权限、executable 与输入 PAC 的实时哈希、disk.free、output.path 当前状态，以及真实 key_dir 可访问性。本任务未访问 226、未读取任何 key 内容，不声称这些本地事实已经对真实主机重验。

profile.runtime.platform=linux 时，在非 POSIX 主机上的输入路径保持 POSIX 规范化；若使用真实 SystemProbe，本机 Windows 对 /work/... 不可访问会 fail-closed，而不是把路径误映射到 C:\work 后伪装成功。

## M0 真实数据填充状态

历史上 v1 为 A17/A16 候选保留占位字段；现在 A16_kubi 已由 M0 实测闭环接入 v2。后续 A17 仍保持 verified=false，直到有真实整包/差分/签名/清理证据，不能仅凭候选配置或 T1057 build.prop 推断。A16 已完成与仍待确认项：

1. profile_id、soc=sharkl5pro、android_major=16、lunch=ums512_1h10_Natv_k515-userdebug-gms（observed_only）。
2. source_project、sys_dir、out_dir、key_dir 的 226 脱敏 Linux 路径；A16 无 tools_archive，改由 v2 prebuilt_directory 表达。
3. toolchain.tools_dir、实际 executable=releasetools/ota_from_pac_files 与 sha256、cwd=工具链根、key_prefix=releasekey；full/upgrade outputs 与 write_dirs 已填，降级 outputs 不猜测并列为 blocked。
4. key_dir 真实目录路径与 M0 公开证书指纹已填；M0 做过真实签名并验证 MATCH，但本机 M1 未访问 key，真实目录权限仍需在 226 runtime 复核。
5. jobs=null（M0 成功命令未暴露/消费独立 jobs 值，标记 unverified）；min_free_bytes 使用默认 1 GiB 政策阈值。
6. residual blockers：project build_variant=userdebug 与选中 PAC build type=user 的差异、尚未真机安装、A16 是预构建目录而非 zip、以及 M0 未成功验证降级操作；均需后续授权和证据解除。

## 测试

在仓库根目录执行：

    PYTHONPATH=src python3 -m unittest discover -s tests -v

或使用 pytest（若本机已安装，属于可选开发工具）：

    pytest -q

测试会在系统临时目录创建假 profile、假 PAC 输入、假工具、假归档与假 sentinel 密钥文件，覆盖 v1 schema 错误、路径穿越/越界、未 verified 执行拒绝、缺工具/输入/归档、哈希不匹配、磁盘不足、权限拒绝、四类固定 argv、稳定退出码、JSON CLI 和无副作用保证。test_real_a16_profile.py 额外校验真实 A16 example 的 v2 固定字段、证据/blocked complement、公开证书指纹脱敏、A17 仍 unverified、v1 未放宽、Windows POSIX 路径语义与 M0EvidenceFactProbe 下的 full/upgrade preflight+plan 和 wipe/keep 显式 blocker；该探针不访问真实主机或 key，不把事实重放当成 226 实时验证。
