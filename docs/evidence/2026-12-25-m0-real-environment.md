# OTAtool M0 真实环境只读核验证据

核验日期：2026-12-25（Asia/Shanghai，UTC+08:00）

本机证据窗口：2026-12-25T15:48:22+08:00 至约 2026-12-25T16:04+08:00

证据分支：work/ota-m0-real-chain

基线：origin/main = 57650df48c3654f0b3744d64e55e33c786f3cc74

独立 worktree：C:\Users\admin38\orca\workspaces\OTAtool\ota-m0-real-chain

## 1. 结论先行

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
