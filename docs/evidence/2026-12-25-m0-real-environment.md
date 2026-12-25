# OTAtool M0 真实环境只读核验证据

核验日期：2026-12-25（Asia/Shanghai，UTC+08:00）

本机证据窗口：2026-12-25T15:48:22+08:00 至约 2026-12-25T16:04+08:00；17:24–17:41 复核见第 11 节

证据分支：work/ota-m0-real-chain

基线：origin/main = 57650df48c3654f0b3744d64e55e33c786f3cc74

独立 worktree：C:\Users\admin38\orca\workspaces\OTAtool\ota-m0-real-chain

> **2026-12-25 17:24–17:41 状态更新：负责人确认 androidserver 即 226，身份门禁解除。**
> 本 worker 仅经 Orca `--environment 226` 重新连接；实时身份再次实测为 `machineName=androidserver`、
> `platform=linux`。重连后的 runtime 可达，但该 runtime 对授权路径 `/work1/xiaowei` 的只读探测
> 返回 `ENOENT: no such file or directory, stat '/work1/xiaowei'`，环境医生也报告
> `Path is not a directory: /work1/xiaowei`。因此当前阻塞已从“身份冲突”转为“226 的 Orca runtime
> 看不到 `/work1/xiaowei`”；旧的身份阻塞段落保留为当时的历史审计记录，最新结论与命令台账见第 11 节。

## 1. 当时结论（历史记录；身份门禁已由第 11 节解除）

以下为 16:04 时点的历史记录，不代表当前状态；最新身份与路径门禁结论见第 11 节。

当前不能把 M0 真实整包与差分闭环迁移到 226。负责人更新边界后，本 worker 只继续探查
226 与 Orca 的 226 配对环境，没有再访问任何其他主机，也没有在 226 上执行任何命令。

- 226 的 TCP 22 可达，但 Windows OpenSSH 9.5.4.1 的非交互鉴权返回
  Permission denied (publickey,password)、退出码 255。
- 本机保存的 Orca 226 环境是 linux / ssh-tunnel 配对元数据，但其
  orca status --environment 226 --json、orca terminal list --environment 226 --json 和
  orca project list --environment 226 --json 均返回 remote_runtime_unavailable，退出码 1。
- 配对元数据对应的本地隧道端口 127.0.0.1:6436 没有监听；226 的 6768 端口也不可达。
- 因而 226 的主机、OS、工具链、挂载、空间、动态库、OTAtools/PAC/key 权限与写入能力均为
  **未核实**。本任务在 226 上的写入为 **零**，没有创建 /work1/xiaowei/ota_jobs/ 下的目录，
  没有读取或复制密钥，没有复制任何 PAC/OTAtools 样本，没有 source、lunch、make 或签包。

“未核实”表示缺少可用的 226 登录或 Orca 执行通道，不代表目标文件或工具不存在。

## 2. 范围与安全边界

- 本任务仅允许 226 的 /work1/xiaowei/；SPRD 项目树和现有用户文件严格只读。
- 负责人边界更新后只保留了 226 的诊断；其他此前列出的候选主机均已停止访问，本证据不再
  对它们做探测、连接、命令或清理。
- 未创建作业目录、缓存、日志、staging、manifest 或 OTA 输出。
- 未读取任何 .pk8、.pem 或私钥内容；未输出或保存任何口令、token、环境变量完整值。
- 未触碰 TimePrice 的任何仓库、工作区、分支、设备或任务。

## 3. 226 当前通道诊断（实测）

所有诊断命令的本地 cwd 都是
C:\Users\admin38\orca\workspaces\OTAtool\ota-m0-real-chain。这些命令没有远端 cwd，
因为它们没有取得远端 shell；所有命令对 226 文件系统的写入均为零。

| 命令 | 退出码 | 输出摘要 | 判定 |
|---|---:|---|---|
| orca environment show --environment 226 --json | 0 | 返回本地保存的 226 环境：hostPlatform=linux、connectionDependency=ssh-tunnel、本地 endpoint ws://127.0.0.1:6436/、远端端口 6768。这是配置元数据，不是实时主机探针。 | 实测元数据 |
| orca status --environment 226 --json | 1 | remote_runtime_unavailable: Could not connect to the remote Orca runtime. | 实测阻塞 |
| orca terminal list --environment 226 --json | 1 | 同上，未创建或读取任何远端终端。 | 实测阻塞 |
| orca project list --environment 226 --json | 1 | 同上。 | 实测阻塞 |
| orca host name --environment 226 | 1 | Could not connect to the remote Orca runtime. | 实测阻塞 |
| Test-NetConnection 192.168.5.226 22 | 0（PowerShell） | TcpTestSucceeded=True、PingSucceeded=False。 | 实测 |
| ssh -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=no -o UserKnownHostsFile=NUL admin38@192.168.5.226 "printf ready" | 255 | Permission denied (publickey,password)；远端 printf ready 未执行。UserKnownHostsFile=NUL 只用于本次进程。 | 实测阻塞 |
| Test-NetConnection 192.168.5.226 6768 | 0（PowerShell） | TcpTestSucceeded=False。 | 实测阻塞 |
| Test-NetConnection 127.0.0.1 6436 与 Get-NetTCPConnection -LocalPort 6436 | 0（PowerShell） | False，没有监听连接；这是本机隧道状态，不是对 226 写操作。 | 实测阻塞 |

未尝试口令提示、暴力枚举用户名、端口扫描、远端提权或持久化配置。未保存主机密钥；SSH
仅使用本次进程的 UserKnownHostsFile=NUL。226 上不存在由本次诊断产生的文件、目录、
进程或临时会话。

## 4. 226 主机与工具链核验总表

| 核验项 | 当前实测值 | 证据/命令 | 判定 |
|---|---|---|---|
| hostname、OS、发行版、内核、架构 | 无 | 无远端 shell；Orca 仅保存 hostPlatform=linux 元数据 | 未核实；Linux 为配置元数据 |
| 当前用户、uid/gid、umask、sudo/权限 | 无 | 无远端 shell | 未核实 |
| /work1/xiaowei/ 真实挂载来源、文件系统、读写边界 | 无 | 无远端 shell | 未核实 |
| CPU、内存、磁盘剩余空间、inode、资源余量 | 无 | 无远端 shell | 未核实 |
| bash、make、python3、pip、venv | 无 | 无远端 shell | 未核实（未运行 command -v/版本） |
| unzip、zip、perl、java、javac、openssl | 无 | 无远端 shell | 未核实 |
| sha256sum、ldd、file、git、bc | 无 | 无远端 shell | 未核实 |
| awk、sed、grep、xargs、timeout、flock | 无 | 无远端 shell | 未核实 |
| 工具 shebang、ELF/Bash/Python 类型、可执行位、缺失动态库 | 无 | 未能在 226 上执行 file/ldd | 未核实 |
| 现成 otatools.zip 的位置与可用性 | 无 | 未取得 226 访问；没有解压或构建 | 未核实 |
| 真实 PAC 的 226 路径、权限、SHA-256、mtime | 无 | 未取得 226 访问；没有复制或哈希大包 | 未核实 |
| 项目 release key 的 226 POSIX 权限、配对可用性、公开证书指纹 | 无 | 未读取密钥；没有调用 226 的 openssl | 未核实 |
| 新建并写入 /work1/xiaowei/ota_jobs/<run-id>/ 的能力 | 未测试、未创建 | 边界要求初始核验零写入；需恢复通道并获得架构师明确落盘授权 | 未核实 |

## 5. 边界更新前的本机只读事实（历史旁证）

下列内容是在负责人边界更新之前，由本机 Windows 对已挂载的 SMB Z: 做的定向、只读
目录/文本检查。它们有助于缩小下一步核验范围，但**不是**在 226 shell 内的实测，也不能
替代 POSIX 权限、可执行位、动态库、SHA-256 或配对检查。边界更新后没有继续访问 Z:。

### 5.1 仓库基线

- git fetch origin --prune 退出 0；origin/main 与初始 HEAD 都是
  57650df48c3654f0b3744d64e55e33c786f3cc74。
- git ls-tree -r --name-only origin/main 只有 LICENSE；仓库当前没有 CLI 代码、profile
  schema、工具链清单或动态库校验文档，因此“仓库已有事实”仅为上述基线。
- 创建独立 worktree 前主工作区 D:\ideaCode\OTAtool 为干净 main；未修改主工作区。

### 5.2 A17 与 A16_kubi 的候选 profile（仅 SMB 文本观察）

| 字段 | SPRD A17 候选：4_sprd17 | A16_kubi：1_sprd16 |
|---|---|---|
| 选择文件 | Z:\work1\xiaowei\4_sprd17\jzhk_current_env | Z:\work1\xiaowei\1_sprd16\jzhk_current_env |
| 项目配置 | .../jzhk/mk/j53_d3ef_t610_hd_800_1280_kubi_t1057.mk | .../jzhk/mk/j53_d3ef_t610_800_1340_kubi_T817.mk |
| target_project | j53_d3ef_t610_hd_800_1280_kubi_t1057 | j53_d3ef_t610_800_1340_kubi_T817 |
| build_variant | userdebug | userdebug |
| BUILD_NUMBER | 20261222 | 20261201 |
| 项目产品字段 | ALLDOCUBE / device T1057 / model iPlay80 | ALLDOCUBE / device T817 / model iPlay80Mini |
| 配置声明的 Android 版本 | jzhk_product_info 的 base OS 字符串含 T1057:17；这是配置文本 | jzhk_product_info 未直接给 Android 大版本；.mk 的指纹配置名含 android15，只能视为线索 |
| jzhk_source_project | ums512_full_64only | ums512_1h10_Natv |
| mk 对 source project 的映射 | ums512* -> SoC sharkl5pro、chip/platform ums512 | ums512* -> SoC sharkl5pro、chip/platform ums512 |
| lunch 推导 | split_build_lunch=ums512_full_64only_k618-rr-userdebug-gms；脚本再由 split_build --lunch 解析五个组件 lunch。解析命令未运行。 | 脚本可直接导出 sys=ussi_arm64_full-userdebug-gms、vendor=usvi_ums512_arm64_full-userdebug、odm=ums512_1h10_Natv-userdebug、bsp=ums512_1h10_Natv_k515-userdebug-androidt、split=ums512_1h10_Natv_k515-userdebug-gms。 |
| out_dir | mk 中可见 out_system、out_android_others、out_merge 等脚本路径；实际解析/盘上目录未复核 | 脚本可见 out_system、out_android_others、out_vendor、out_odm、VND/out_merge/；实际盘上目录未复核 |
| 工具链来源 | 候选目录 Z:\work1\xiaowei\OTAtools\A17_otatools；profile 到该工具链的绑定未核实 | 候选目录 Z:\work1\xiaowei\OTAtools\A16_otatools_kubi；profile 到该工具链的绑定未核实 |
| 当前 git branch / commit 字段 | j53_d3ef_t610_hd_800_1280_kubi_t1057 / 883ec74106d8d9ac6d2b704ac2a41601995c9987 | j53_d3ef_t610_800_1340_kubi_T817 / 64e2762bdf38d5ab51984b04421b7b75109dd15f |

判定：上表是边界更新前对配置文件文本的本机只读实测；“A17/A16 产品归属”、脚本分支
是否会由其他输入覆盖、split-build 的真实解析结果、Android 实际版本与工具链绑定均属于
**推断或未核实**。未运行 source build/envsetup.sh、lunch、make 或 split-build 查询。

### 5.3 现成 OTAtools/PAC/key 的 SMB 元数据线索

- OTAtools\A17_otatools 与 OTAtools\A16_otatools_kubi 都是已展开目录，二者均有
  build、device、out\host\linux-x86\bin、Guide.txt。例如 A17 的
  out\host\linux-x86\bin 可见 avbtool（22,921,531 bytes）、
  add_img_to_target_files（25,197,009 bytes）等文件；A16 对应可见
  avbtool（19,264,191 bytes）等。仅看到目录项，未把扩展名或大小当成 ELF 证据。
- 对这两个已展开目录做了限定范围的名称查找，没有发现名为 otatools.zip 的文件；该结论
  只覆盖这两个目录，不能推断 226 项目树其他位置不存在 otatools.zip。
- 代表性 A17 PAC：Z:\work1\xiaowei\OTAtools\A17_otatools\T1057\T1057_B17_V02_20261205.pac，
  SMB 目录项大小 5,926,245,463 bytes，mtime 2026-12-05 18:49:51 +08:00。
- 代表性 A16_kubi PAC：
  Z:\work1\xiaowei\OTAtools\A16_otatools_kubi\T817\T817_B16_V04_20261201.pac，
  SMB 目录项大小 5,062,663,560 bytes，mtime 2026-12-01 16:10:21 +08:00。
- A17 release_T1057 目录项：releasekey.pk8 1,218 bytes，mtime 2026-11-19 19:34:25；
  releasekey.x509.pem 1,359 bytes，同一 mtime。
- A17 另有 P03D_release 目录项：releasekey.pk8 2,374 bytes、releasekey.x509.pem 2,155 bytes；
  未判定它是否是本阶段所选 A17 样本。
- A16_kubi release_T817 目录项：releasekey.pk8 1,218 bytes（mtime 2026-08-13 16:31:24）、
  releasekey.x509.pem 1,419 bytes（同一 mtime）、releasekey.pem 1,679 bytes
  （mtime 2026-07-09 14:30:08）。

以上 PAC 未计算 SHA-256；key 未计算哈希/公开指数/模数/证书指纹，未做配对。SMB 的
Windows ACL 不能换算成目标 Linux uid/gid/mode，所以权限位与可执行位均未核实。

## 6. 本机 WSL2（原任务环境，实测为阻塞）

此项发生在本机 Windows，不是 226；边界更新后不再探测。

- wsl --version：退出 1，只输出旧/有限的 wsl.exe 帮助，没有 WSL 版本。
- wsl --status：退出 50；wsl -l -v、wsl -l -q、wsl sh ...、wsl uname ...、
  wsl id 均退出 1 并落回帮助。没有可运行发行版，HKCU:\Software\Microsoft\Windows\
  CurrentVersion\Lxss 不存在。
- C:\Windows\System32\wsl.exe：FileVersion 10.0.19041.4522，长度 171,520 bytes，
  SHA-256 4E589E3883229B7A74A4ACDB878689DCEC94E2539FCAD1C194F415B149C337A9。
- Windows 10 Pro、Build 19045。Win32_OptionalFeature 中
  Microsoft-Windows-Subsystem-Linux、VirtualMachinePlatform、Microsoft-Hyper-V-All
  的 InstallState=2；Get-Service LxssManager,WslService,vmcompute 未列出服务。
- Get-WindowsOptionalFeature -Online ... 退出 1（请求提升），所以这里依据非提升的
  Win32_OptionalFeature 结果，并标明 InstallState=2 的 disabled 语义是标准枚举推断。
- Win32_Processor：VirtualizationFirmwareEnabled=False，HypervisorPresent=False；
  systeminfo 显示 Virtualization Enabled In Firmware: No。

判定：本机 WSL2 目前不可用，不能进行 WSL 内发行版、内核、工具链、文件权限、file、
ldd 或 key 配对实测；以上 WSL 内项目均为未核实。

## 7. 阻塞与最小下一步

最小阻塞是 226 无可用认证/执行通道，而不是软件测试结果。建议按以下顺序处理：

1. 由负责人恢复 Orca 226 的 SSH 隧道/远端 runtime，或提供一个只读、可审计的 SSH
   免交互身份；不要通过共享明文口令或把私钥放入仓库。
2. 通道恢复后先只执行只读采集：从 cwd /work1/xiaowei 查询 id、umask、uname -a、
   /etc/os-release、CPU/内存/df/df -i、各工具版本、file/ldd，以及列出现成
   OTAtools/PAC/key 的 stat 元数据。仍不创建文件。
3. 对 PEM 公开证书可计算 SHA-256 指纹；对 key/cert 配对只做程序内部取公钥并比较，
   只输出 match/mismatch/encrypted-or-unverified，绝不打印密钥内容。
4. 在上述只读结果确认有现成 otatools.zip/可用已展开工具链与 PAC 后，再由架构师指定
   一个 /work1/xiaowei/ota_jobs/<run-id>/ 私有目录并授权落盘。若缺少现成 otatools.zip
   且必须运行会写项目树的 make otatools，按边界立即停止并回报，不能构建。

在这些条件满足前，真实整包、差分、签包和清理验证均不能迁移或执行。

## 8. 写入目录、清理与只读证明

### 8.1 本任务允许的本地仓库写入

- C:\Users\admin38\orca\workspaces\OTAtool\ota-m0-real-chain：新增本证据文档；本次
  Git commit 及推送 origin/work/ota-m0-real-chain 只会写这个独立分支和本地 Git 元数据。
- D:\ideaCode\OTAtool 主工作区：未写入、未清理、未切换分支。
- git worktree add 在早前环境准备阶段创建了上述独立 worktree 和分支；它是本地仓库
  操作，不是 226 写入。

### 8.2 226 与共享源目录

- 对 226 的远端写入目录：**无**。未创建 /work1/xiaowei/ota_jobs/<run-id>/。
- key：未注入、未复制、未读取内容、未写缓存/日志/manifest；本任务清理结果为
  “无临时写入”。
- PAC/OTAtools：未复制、未解压、未构建、未写共享缓存。
- SPRD 项目树：没有发出会修改文件的远端命令，也没有获得远端 shell。此次 worker 在
  边界更新后没有对 1_sprd16、3_sprd17、4_sprd17、2_sprd16、5_sprd17 发出任何远程
  读写命令。边界更新前仅做过定向目录列表和文本/配置读取，未重命名、删除或生成文件。
  由于今天没有取得远端审计基线，独立的全树 mtime/hash 前后比对为未核实；能证明的是
  本 worker 未执行任何远程写入操作。

## 9. 命令与 cwd 台账

统一说明：除非另列，本地 cwd 为独立 worktree；单次 PowerShell 调用中并行发出的独立
探针具有同一 cwd。原生程序退出码用 $LASTEXITCODE；PowerShell cmdlet 成功用 0、抛错
用 1 或 QUERY_ERROR 表示。

### 9.1 负责人边界更新后（仅 226）

| 本地 cwd | 实际命令/核心参数 | 结果 | 写入 |
|---|---|---|---:|
| 独立 worktree | orca terminal create --help; orca environment show --help; orca environment list --json; orca host list --json | 本地帮助/清单；未连远端 | 0 |
| 独立 worktree | orca environment show --environment 226 --json; orca status --environment 226 --json; orca terminal list --environment 226 --json; orca project list --environment 226 --json | 仅 show 成功，其余 rc1 unavailable | 0 |
| 独立 worktree | orca host name --help; orca host name --host ssh:ssh-1798165043390-8f70hy --json（仅验证不支持该 flag，rc1 invalid_argument）; orca --help; Test-NetConnection 127.0.0.1 6436; Get-NetTCPConnection -LocalPort 6436 | CLI 无通用 --host；回环未监听 | 0 |
| 独立 worktree | Test-NetConnection 192.168.5.226 6768; git status --short --branch; git rev-parse HEAD | 6768 false；工作区初始干净；HEAD 为基线 | 0 |

较早的 226 通道诊断也全部在独立 worktree 本地 cwd 执行：Test-NetConnection 22、
ssh -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=no -o UserKnownHostsFile=NUL admin38@192.168.5.226 "printf ready"、
orca host name --environment 226；均无远端 cwd、无远端写入。

### 9.2 边界更新前的本机只读检查（历史记录）

- cwd D:\ideaCode\OTAtool：git status --short --branch、git remote -v、
  git fetch origin --prune、git rev-parse HEAD origin/main、git worktree list --porcelain、
  git ls-tree -r --name-only origin/main、git branch -a -vv、git ls-remote --heads origin work/ota-m0-real-chain。
- cwd D:\ideaCode\OTAtool，随后由 Git 创建：git worktree add -b work/ota-m0-real-chain
  C:\Users\admin38\orca\workspaces\OTAtool\ota-m0-real-chain origin/main。
- cwd 独立 worktree：wsl --version、wsl --status、wsl -l -v/-l -q、wsl sh ...、
  wsl uname -srmo、wsl id、wsl pwd；Get-Command wsl.exe、Get-FileHash、
  Get-ComputerInfo；Get-CimInstance Win32_OptionalFeature、Win32_Processor、
  Win32_ComputerSystem；Get-Service ...；systeminfo.exe；提升版 Get-WindowsOptionalFeature。
- cwd 独立 worktree：定向 Get-Item/Get-ChildItem 读取 Z:\work1\xiaowei 下的
  OTAtools\A17_otatools、OTAtools\A16_otatools_kubi、1_sprd16、4_sprd17 的
  jzhk_current_env、jzhk_product_info、jzhk/mk 目标配置、mk 中相关字段与
  release/OTAtools 目录项。仅只读文本和目录元数据；未读 key 内容，未哈希 5–6 GB PAC。
- 上述历史只读检查均没有在 Z: 或 SPRD 源树创建、修改、重命名或删除文件。

## 10. 16:07–16:27 历史复核：当时因 androidserver 名称冲突而停止（身份已由负责人确认）

本节保留 16:07–16:27 的当时实测与停止依据。负责人现已确认 androidserver 就是 226，因此
当时把该名称视为身份冲突的结论已被第 11 节的身份通过与路径阻塞结论取代。

### 10.1 当时的结论与立即停止（身份阻塞现已解除，见第 11 节）

负责人在本时段恢复了名为 `226` 的 Orca environment。`orca status --environment 226 --json`
实测返回 `runtime.reachable=true`、`connectionState=connected`、`runtimeId=8605f03a-33c7-43d7-9334-04daf03be44d`、
`appVersion=1.4.322`。但随后只读身份查询
`orca host name --environment 226 --json` 返回：

```json
"machineName": "androidserver",
"platform": "linux"
```

`androidserver` 是任务绝对边界永久禁止检查、连接、登录、探测的主机。发现该身份后，worker
立即停止所有 `--environment 226` 调用；此后没有再向任何远端环境发命令、创建终端、读取目录或
写入文件。此前命令并不知道该名称错配，均试图按负责人说明操作名为 226 的环境；下表完整保留
这些调用，不能将其改写成“已验证 226”。

后续负责人已明确确认 `androidserver` 就是 226；因此上述身份门禁已经解除，下面第 10 节仅保留
为了记录 16:07–16:27 的当时停止依据，不再代表当前阻塞状态。

本地 `orca host list --json` 同时列出两个不同对象：一个名为 `androidserver` 的 SSH 目标
（`connected=false`）、一个名为 `226` 的 SSH 目标
（`selector=--host ssh:ssh-1798165043390-8f70hy`、`connected=true`），以及一个名为 `226` 的
已配对 environment（`platform=linux`）。`orca host name` 证明后者由名为 `androidserver` 的
runtime 作答；仅凭保存名称不能把它等同于真实主机 226。本文不推断这个错配是怎样形成的，
也不探测任何候选主机来消除歧义。

因此本时段对**真实 226** 得到的是带身份冲突的阻塞，而不是可用执行通道：真实 226 的 hostname、
OS、内核、CPU、内存、磁盘、权限、工具链、profile、OTAtools、PAC 与 release key 仍全部
**未核实**。没有创建远端终端，也没有运行任何远端 shell 命令。

### 10.2 远端控制面调用台账（均未形成文件系统写入）

下表所有命令的本地 cwd 都是独立 worktree
`C:\Users\admin38\orca\workspaces\OTAtool\ota-m0-real-chain`。命令实际发往的是报告
`machineName=androidserver` 的 Orca runtime；在身份未曝光前误按 environment 名称 226
发起。它们只有控制面元数据/路径存在性查询和失败的注册请求，没有远程 shell cwd。

| 命令（省略重复包装后的核心 argv） | 退出码 | 实测结果 | 远端写入 |
|---|---:|---|---:|
| `orca status --environment 226 --json` | 0 | reachable=true；connectionState=connected；runtimeId=8605f03a-33c7-43d7-9334-04daf03be44d；appVersion=1.4.322；出现大量 capability 名称，仅证明 runtime API 可达。 | 0 |
| `orca project list --environment 226 --json` | 0 | `projects=[]`。 | 0 |
| `orca worktree list --environment 226 --json`、`orca worktree ps --environment 226 --json` | 0 | 均为空；后者 totalCount=0。 | 0 |
| `orca terminal list --environment 226 --json` | 0 | `terminals=[]`，totalCount=0。 | 0 |
| `orca terminal create --environment 226 --worktree path:/work1/xiaowei --title m0-readonly --command "cd /work1/xiaowei && printf 'M0_READY\\n'" --json` | 1 | selector_not_found；未分配终端，--command 没有执行。 | 0 |
| `orca terminal create --environment 226 --title m0-readonly --command "cd /work1/xiaowei && printf 'M0_READY\\n'" --json` | 1 | invalid_argument；客户端要求远端 `--worktree`，未分配终端，--command 没有执行。 | 0 |
| `orca repo add --environment 226 --path /work1/xiaowei --kind folder --json` | 1 | runtime_error: Folder does not exist: /work1/xiaowei。 | 0（失败前未注册） |
| 同上，`--path /work1/xiaowei/OTAtools`、`/work1/xiaowei/4_sprd17`、`/work1/xiaowei/1_sprd16`、`/work1/xiaowei/ota_jobs`、`/work1/xiaowei/OTAtools/A17_otatools`、`/work1/xiaowei/4_sprd17/jzhk`、`/work1/xiaowei/4_sprd17/` | 1（各次） | 均报 Folder does not exist；错误发生在注册前，没有为这些路径创建项目。该结果只能说明该 runtime 的命名空间/权限下不可见，不能证明真实 226 无此目录。 | 0（失败前未注册） |
| `orca project setup-existing-folder --environment 226 --project ota-m0-readonly-226 --host ssh:ssh-1798165043390-8f70hy --path /work1/xiaowei --kind folder --display-name 'xiaowei (226 readonly)' --json` | 1 | runtime_error: This Orca server can't add projects on its SSH hosts。 | 0（失败前未注册） |
| `orca project setup-create --environment 226 --project folder:work1-xiaowei-readonly --host runtime:d0120b40-c1d5-4553-b444-15e9d976b855 --path /work1/xiaowei --kind folder --display-name 'xiaowei readonly' --state ready --method imported-existing-folder --json` | 1 | runtime_error: Project not found: folder:work1-xiaowei-readonly。 | 0（失败前未注册） |
| `orca host name --environment 226 --json` | 0 | `machineName=androidserver`、`platform=linux`、同一 runtimeId；这是停止继续使用该 environment 的判定证据。 | 0 |

列表查询与所有失败注册请求共同表明：本时段没有在名为 `226` 的 environment 上成功登记项目、
工作区或终端。没有执行 `repo add` 成功分支、没有创建目录或文件、没有发送到远端 shell。
`/work1/xiaowei/` 不是用于证明“真实 226 缺少目录”的证据，因为回答该查询的 runtime 身份
不是已确认的 226。

### 10.3 仅在本地 Orca 控制面执行的辅助查询

以下命令没有 `--environment 226`，未联系远端：

- `orca host list --json`：只读本地已保存目标，显示上述 SSH 目标和 environment 列表。
- `orca status --json`：本地 runtime `06ff5579-1826-4aae-a933-06a1631dd785` 为 ready；与远端
  runtimeId 不同。
- `orca environment show --environment 226 --json`、`orca environment list --json`：只读本地
  保存的配对元数据（id、name、SSH tunnel 端口、runtimeId、平台），不代表在目标主机执行。
- `orca project list --json`、`orca project setups --json`、`orca repo list --json`：只读本地
  已登记项目；未编辑或切换任何项目。
- `orca project setup-existing-folder --project ota-m0-readonly-226 --host ssh:ssh-1798165043390-8f70hy --path /work1/xiaowei --kind folder --display-name 'xiaowei (226 readonly)' --json`：退出 1；本地 Orca
  明确拒绝 “This Orca server can't add projects on its SSH hosts”，没有创建项目或终端。
- `orca project setup-create --project ota-m0-readonly-226 --host ssh:ssh-1798165043390-8f70hy --path /work1/xiaowei --kind folder --display-name 'xiaowei (226 readonly)' --state ready --method imported-existing-folder --json`：退出 1；Project not found，未创建元数据。
- `orca terminal create --help`、`orca orchestration worker-start --help`、`orca agent-context --json`、
  `orca --help`、`orca environment --help` 等：只读本地 CLI 帮助/schema。

本机 Orca 窗口只做过本地界面观察，曾尝试关闭当前群组管理对话框；没有通过 GUI 创建项目、
终端或发送远端命令。窗口随后观测到用户输入占用，worker 未继续界面操作。

### 10.4 真实 226 仍未取得的门禁数据

| 类别 | 项目 | 本时段结果 |
|---|---|---|
| 主机身份 | hostname、真实 machineName 与 Orca 名称一致性 | 身份冲突；真实 226 未确认 |
| 主机资源 | OS/发行版/内核/架构、当前用户/uid/gid/groups/umask、CPU、内存、`/work1/xiaowei` 挂载、容量、inode、选项、`test -w` / `test -wx` | 未核实；无远端 shell |
| 工具链 | bash/make/python3/venv/pip/unzip/zip/perl/java/javac/openssl/sha256sum/ldd/file/git/bc/awk/sed/grep/xargs/timeout/flock/realpath 实际路径与版本 | 未核实 |
| 工具二进制 | 真实 Linux ELF/Bash/Python 类型、执行位、动态库缺失 | 未核实 |
| A17 / A16_kubi profile | Android 大版本、SoC、target/project、variant、lunch、out_dir、工具链来源/指纹 | 未核实；没有 `source envsetup/lunch` 或构建 |
| 现成输入 | `otatools.zip` 路径/权限/size/mtime/SHA-256；PAC 与两个版本 OTA 源；release key 权限/类型/size/配对/公开指纹 | 未核实；未读取任何 key 内容 |
| 门禁 | 是否可在 `/work1/xiaowei/ota_jobs/<run-id>/` 零污染完成一个真实整包和一个真实差分 | 未核实；未创建作业目录 |

### 10.5 可交给 M1 的字段结论（身份项已按第 11 节更新）

16:27 当时没有取得可作为真实 226 profile 实测值的字段；负责人确认 androidserver 即 226 后，
第 11 节补入了环境与身份实测值，但授权路径仍不可见。M1 不得把下面的空值用历史 SMB 线索或
其他 host 的 runtime 信息代填。可以直接消费的是身份通过与当前阻塞状态及原因。

| M1 profile 待补字段 | 本次结果/建议取值 |
|---|---|
| `environment.hostname` / `environment.machine_name` | 负责人确认 androidserver 即 226，身份门禁解除；第 11 节再次实测该 environment 自报 `androidserver` |
| `environment.runtime_reachable` | true（第 11 节：已确认的 226 runtime 可达；授权路径仍不可见） |
| `environment.platform` | `linux`（负责人确认 androidserver 即 226，第 11 节再次实测） |
| `host.os`、`host.os_version`、`host.kernel`、`host.arch` | 未核实 |
| `host.user`、`host.uid`、`host.gid`、`host.groups`、`host.umask` | 未核实 |
| `host.cpu_model`、`host.cpu_count`、`host.memory_bytes` | 未核实 |
| `filesystem.mount_point`、`filesystem.source`、`filesystem.type`、`filesystem.options` | 未核实 |
| `filesystem.size_bytes`、`filesystem.available_bytes`、`filesystem.inodes_total`、`filesystem.inodes_available` | 未核实 |
| `filesystem.readable`、`filesystem.executable`、`filesystem.writable`、`filesystem.test_method` | 未核实；没有创建测试文件 |
| `tools.<name>.path`、`tools.<name>.version`、`tools.<name>.available` | 未核实；没有 `command -v` 或版本命令 |
| `otatools.root`、`otatools.zip.path`、`format`、`mode`、`elf_or_script`、`missing_libraries` | 未核实 |
| `project.android_major`、`project.soc`、`project.target`、`project.project`、`project.build_variant`、`project.lunch`、`project.out_dir` | 未核实；历史 SMB 文本不能升级为本次实测 |
| `toolchain.source`、`toolchain.path`、`toolchain.version`、`toolchain.sha256` | 未核实 |
| `inputs.pac.*`、`inputs.source_a.*`、`inputs.source_b.*`、`inputs.diff_base.*`、`inputs.diff_target.*` | 未核实 |
| `keys.release.pk8.*`、`keys.release.cert.*`、`keys.release.match`、`keys.release.subject_sha256` | 未核实；未读取、未复制、未注入 |
| `readiness.identity_verified` | true（负责人已确认 androidserver 即 226；实时身份探测与该确认一致） |
| `readiness.inputs_complete` | false（未核实） |
| `readiness.blockers` | `["environment_226_runtime_work1_xiaowei_enoent", "no_authorized_remote_worktree_or_shell"]`；身份冲突已解除 |

### 10.6 当时的最小解除阻塞步骤（历史；当前步骤见第 11.6 节）

1. 协调者必须在 Orca 中重新核对环境绑定：名为 `226` 的 environment 当前由
   `machineName=androidserver`、runtimeId `8605f03a-33c7-43d7-9334-04daf03be44d` 回答。
   应由 Orca 管理方把该名称重新绑定/重新配对到真实 226，并先以不执行项目写入的身份查询
   确认目标；不要要求 worker 探测其他主机。
2. 或者由本机 Orca 桌面端在已连接的 `ssh:ssh-1798165043390-8f70hy`（host list 显示名称
   226、connected=true）上导入 `/work1/xiaowei` 工作区，并给 worker 一个可验证的终端/工作区
   handle。CLI 的 `project setup-existing-folder --host ssh:...` 已实测拒绝本地 SSH host，
   不能由当前 CLI 绕过。
3. 只有在 runtime 自报身份与真实 226 一致、且远端 runtime 能读取
   `/work1/xiaowei` 后才重做第 1 阶段零写入采集；随后按第 4 条门禁检查现成
   `otatools.zip`、PAC、两个版本 OTA 源和 release key。当前 gate 未满足，不启动第二阶段。

### 10.7 写入与清理结果

- 真实 226：未取得 shell，未创建 `/work1/xiaowei/ota_jobs/`，远端写入 **零**。
- 当时因身份名称冲突而停止查询的 runtime（现确认就是 226）：收到的均是可失败的控制面命令；`terminal create`
  两次拒绝、`repo add` 均报路径不存在、`setup-create` 报项目不存在、SSH host 注册被拒绝，
  没有成功分支。没有运行 shell、解压、读 key、复制 PAC、签名或构建。
- 作业目录、staging、缓存、HOME/TMPDIR 重定向、key 临时注入：均未开始，因此没有临时注入
  或需要删除的作业产物。
- 本地仅向独立 worktree 的证据文档追加本审计记录，并创建本地 Git commit；不修改主工作区或
  M1 分支。

## 11. 17:24–17:41 复核：身份门禁解除，但 environment 226 看不到 /work1/xiaowei

### 11.1 结论先行

- **身份门禁已解除。** 负责人明确确认 `androidserver` 就是 226；本 worker 仅经 Orca
  `--environment 226` 重新连接后，两次实测均为 `machineName=androidserver`、`platform=linux`。
- 本机 Orca 远程主机菜单里只对名为 `226` 的远程服务器执行了“连接”。连接后本地端口
  `127.0.0.1:6436` 开始监听，`orca status --environment 226 --json` 返回
  `reachable=true`、`connectionState=connected`、`runtimeId=eedcbbca-941b-49d9-bd72-cec46e9d9b88`、
  `appVersion=1.4.322`。没有连接或探测任何其他主机。
- **当前阻塞是授权路径在 environment 226 的 runtime 中不可见。** 对唯一允许路径
  `/work1/xiaowei`，Orca `repo add` 返回 `Folder does not exist`，只读 RPC
  `files.browseServerDir` 返回 `ENOENT: no such file or directory, stat '/work1/xiaowei'`，
  `environment.doctor` 返回 `Path is not a directory: /work1/xiaowei`。
- 因为没有远端 shell、worktree 或可读 cwd，OS/发行版/内核、用户/uid/gid/groups/umask、CPU/内存、
  磁盘/inode/挂载/权限、bash/make/python 等依赖、ELF/ldd、A17/A16_kubi profile、现成 OTAtools/
  `otatools.zip`、PAC/OTA 源和 release key 输入均未取得 226 实测值。没有尝试 file、ldd、source、
  lunch、make、clean、解压、签包或密钥读取。
- 第二阶段门禁未满足，真实整包与升级差分均**未执行**。按任务边界停止并回报；最小修复是让
  environment 226 的 runtime 用户实际看到并进入 `/work1/xiaowei`（挂载/命名空间/权限修复），
  或在保持同一已确认 226 身份与当前范围约束的前提下重配该 environment 的执行路径。不得把其他
  主机改名为 226 绕过。

### 11.2 实时身份与连接证据

所有 `orca ... --environment 226` 命令的本地 cwd 均为
`C:\Users\admin38\orca\workspaces\OTAtool\ota-m0-real-chain`；它们只访问已确认的 environment 226。

| 实测 | 结果 |
|---|---|
| 首次复核 `orca status --environment 226 --json` | rc 1，`remote_runtime_unavailable`；此时本机 6436 未监听，Orca 远程主机菜单把 226 显示为“已断开”。这只是连接生命周期状态，不是身份变化。 |
| 通过 Orca 远程主机菜单只连接 `226 远程服务器` | 随后 6436 监听、status 为 connected；未点击其他主机的连接按钮。 |
| `orca environment show --environment 226 --json` | environment id 仍为 `d0120b40-c1d5-4553-b444-15e9d976b855`，名称 `226`，`connectionDependency=ssh-tunnel`，SSH target `ssh-1798165043390-8f70hy`，local port 6436、remote port 6768。 |
| `orca host name --environment 226 --json`（第一次） | rc 0，`machineName=androidserver`、`platform=linux`、`runtimeId=eedcbbca-941b-49d9-bd72-cec46e9d9b88`。 |
| `orca status --environment 226 --json` | rc 0，`reachable=true`、`connectionState=connected`、`appVersion=1.4.322`、graph ready；runtimeId 同上。重连后的 runtimeId 与 16:27 记录的旧进程 `8605f03a-33c7-43d7-9334-04daf03be44d` 不同，但 environment id/名称、SSH target 和实测主机名一致，属于同一已确认环境的 runtime 重连。 |
| 打包 CLI 的只读 RPC `status.get` | rc 0；`hostPlatform=linux`、`machineName=androidserver`、`headlessServer=true`、`hostMachine.model=AliServer Thor02-12S`、`appVersion=1.4.322`、runtimeId 同上。 |
| `orca host name --environment 226 --json`（收尾复核） | rc 0；仍为 `machineName=androidserver`、`platform=linux`、runtimeId 同上。 |

身份门禁判定：**通过**（负责人确认 androidserver 即 226，实时身份与确认一致）。

### 11.3 授权路径与零写入采集结果

| 本地 cwd | 精确核心 argv / RPC 参数 | rc | 实测结果 | 远端写入 |
|---|---|---:|---|---:|
| 独立 worktree | `orca project list --environment 226 --json` | 0 | `projects=[]`。 | 0 |
| 独立 worktree | `orca repo list --environment 226 --json` | 0 | `repos=[]`。 | 0 |
| 独立 worktree | `orca worktree list --environment 226 --json` | 0 | `worktrees=[]`、`totalCount=0`。 | 0 |
| 独立 worktree | `orca terminal list --environment 226 --json` | 0 | `terminals=[]`、`totalCount=0`。 | 0 |
| 独立 worktree | `orca terminal create --environment 226 --worktree path:/work1/xiaowei --title m0-readonly --command "cd /work1/xiaowei && pwd && hostname && printf M0_TERMINAL_OK\\n" --json` | 1 | `selector_not_found`；没有分配终端，命令未执行。 | 0 |
| 独立 worktree | `orca repo add --environment 226 --path /work1/xiaowei --kind folder --json` | 1 | `runtime_error: Folder does not exist: /work1/xiaowei`；失败发生在注册前。 | 0 |
| 独立 worktree | `orca repo add --environment 226 --path /work1/xiaowei/ --kind folder --json` 与 `--path /work1/xiaowei/4_sprd17` | 1（两次） | 均报 Folder does not exist；没有登记任何 repo/project。 | 0 |
| 本地独立 worktree；RPC 只连 environment 226 | 使用 Orca 随附 `RuntimeClient` 调用 `files.browseServerDir {path:"/work1/xiaowei",markGitRepos:false}` | RPC error | `ENOENT: no such file or directory, stat '/work1/xiaowei'`。 | 0 |
| 同上 | `environment.doctor {path:"/work1/xiaowei"}` | RPC ok, result.ok=false | `workspace.path`：`fail`，`Path is not a directory: /work1/xiaowei`。 | 0 |
| 独立 worktree | 收尾再次执行 `orca host name --environment 226 --json`、四类 list | 0 | 身份仍为 androidserver；projects/repos/worktrees/terminals 仍全部为空。 | 0 |

`files.browseServerDir` 与 `environment.doctor` 的 CLI 没有直接子命令，因此本次用一个只存在于本机
`%TEMP%` 的短脚本加载 Orca 自带 `RuntimeClient`，明确以 environment selector `226` 调用上述两个只读
RPC。该脚本没有打印 pairing token、私钥、口令或其他环境变量值；没有直接连接任何地址，也没有
改用 `--host ssh:*`。核对完成后本地临时脚本已删除。

判定：environment 226 的 Orca runtime 无法看到 `/work1/xiaowei`。由于不能进入该目录，获准的
`1_sprd16`、`3_sprd17`、`4_sprd17`、`2_sprd16`、`5_sprd17`、OTAtools、PAC 或 release key 路径也都
没有继续探查；没有用其他路径推断这些文件“不存在”，只记录其在当前 226 runtime 命名空间中
不可达。

### 11.4 226 门禁总表（本节为当前状态）

| 项目 | 当前实测/判定 |
|---|---|
| 身份 | 通过：负责人确认 androidserver 即 226；实时返回 machineName=androidserver、platform=linux。 |
| Orca runtime 可达 | 通过：status connected、runtime ready。 |
| `/work1/xiaowei` 可见/可进入 | **失败**：`browseServerDir` ENOENT；doctor `Path is not a directory`；`repo add` Folder does not exist。 |
| 主机 OS/内核/用户/权限/CPU/内存/挂载/空间/inode | 未核实：没有可进入 cwd 的远端 shell。 |
| bash/make/python3/venv/pip/unzip/zip/perl/java/javac/openssl/sha256sum/ldd/file/git/bc/awk/sed/grep/xargs/timeout/flock/realpath | 未核实：没有执行 `command -v` 或版本命令。 |
| OTAtools ELF/Bash/Python 类型、执行位、动态库 | 未核实：没有进入授权路径。 |
| A17 与 A16_kubi profile、Android 版本、SoC、target、variant、lunch、out_dir、工具链绑定 | 未核实：没有读取 226 配置文件，未 source/lunch/make。 |
| 现成 otatools.zip、代表性 PAC、两个版本 OTA 源 | 未核实：未列目录、未解压、未复制、未计算 SHA-256。 |
| release key 输入 | 未核实：未 stat 226 路径、未读取内容、未复制、未注入、未做配对或公开指纹。 |
| 作业目录 `/work1/xiaowei/ota_jobs/<run-id>/` | 未创建：授权根目录尚不可见，且零写入采集未进行任何写入。 |
| 真实整包 | 未执行：门禁失败。 |
| 真实升级差分 | 未执行：门禁失败。 |
| 签名/结构验证/清数据降级/刷机 | 均未执行。 |

### 11.5 写入、密钥与清理

- 远端 226 文件系统写入：**零**。没有创建 `/work1/xiaowei/ota_jobs/`，没有写 SPRD 树、SYS/VND/
  jzhk/out、OTAtools、PAC、key 缓存、HOME/TMPDIR 或日志。
- 所有失败的项目/终端请求都没有成功分支；收尾 list 证明 226 runtime 仍无 project、repo、worktree、
  terminal。
- 密钥：没有读取、复制、注入或打印任何 key 内容；没有输出环境变量完整值。
- 没有执行 source envsetup/lunch、make、clean、构建、解压、签包、刷机或网络探测其他主机。
- 本地只写独立 worktree 的证据文档；本地 `%TEMP%` 的诊断脚本已删除。

### 11.6 最小解除阻塞条件

需要 Orca 管理方在**仍为已确认 226（androidserver）的同一个 environment** 上完成任一修复：

1. 修正 environment 226 远端 runtime 的挂载命名空间/服务用户权限，使其能 stat、列目录并进入
   `/work1/xiaowei`；修复前先以只读 `files.browseServerDir {path:"/work1/xiaowei"}` 验证。
2. 或把 environment 226 重配到实际拥有该目录的执行用户/主机环境，并保持 `orca host name
   --environment 226` 实测仍为 `androidserver`；不得通过改名其他主机或开放新主机绕过。

验证通过后再重建只读终端，先完成主机/依赖/空间/权限、profile、OTAtools/PAC/key 元数据采集；
只有确认存在现成 `otatools.zip`/可用只读预构建工具链且输入完整，才可新建隔离作业目录并进入 M0
第二阶段的整包与升级差分执行。
