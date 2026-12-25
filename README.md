# OTAtool M1

OTAtool M1 是一个面向 Windows/WSL2 与 Linux 的 Python 3.11+ 标准库命令行包。当前只实现 SPRD A17 与 A16_kubi 范围内的 profile 严格校验、只读 preflight 和四类 OTA 操作的计划生成；不构建、不签包、不刷机，也不启动外部工具。

## 当前范围

- 平台仅允许 platform=sprd，android_major 仅允许 16 或 17。
- 仅支持 upgrade_delta、full、downgrade_wipe、downgrade_keep 四类操作。
- 不包含 MTK/AOSP，不推断 2_sprd16 或 5_sprd17 的具体参数。
- 运行时与测试仅依赖 Python 3.11+ 标准库；测试使用 unittest，也可由 pytest 收集。
- M1 只读取本机 profile、假输入或真输入文件并计算哈希；不连接远程主机、不访问 SPRD 项目树、不启动任何子进程工具。

## 目录

    src/otatool/
      __main__.py       python -m otatool 入口
      cli.py            JSON 命令行与稳定退出码
      errors.py         稳定异常类型与 ExitCode
      models.py         ProjectProfile、PackageRequest、JobPlan、CheckResult 等
      profile.py        v1 schema 严格校验、路径规范化、ExecutionGate 基础函数
      preflight.py      只读检查与输入/工具哈希
      planner.py        纯 dry-run 计划与固定 argv builder
      interfaces.py     M2 Toolchain/KeyInjector/Runner/JobEngine/ArtifactVerifier 协议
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

测试会在系统临时目录创建假 profile、假 PAC 输入、假工具、假归档与假 sentinel 密钥文件，覆盖 schema 错误、路径穿越/越界、未 verified 执行拒绝、缺工具/输入/归档、哈希不匹配、磁盘不足、权限拒绝、四类固定 argv、稳定退出码、JSON CLI 和无副作用保证。
