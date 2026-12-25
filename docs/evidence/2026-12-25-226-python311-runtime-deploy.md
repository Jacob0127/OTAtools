# 226 隔离 Python 3.11+ runtime 部署尝试（网络阻塞，已回滚）

日期：2026-12-25（Asia/Shanghai，UTC+08:00）
结论：**失败，未部署；226 上明确回滚到部署前状态。**

本 worker 只经已确认的 Orca `--environment 226` 执行操作，未访问其他主机，未读取、复制或
打印任何密钥，未启动 M3 真实包生成，未运行项目源码，未触碰 TimePrice、旧 A16/A17 job、
SPRD 源树、OTAtools、PAC 或共享缓存。本文只记录公开运行时事实与失败证据。

本地工作树核对：`git rev-parse --show-toplevel` 为
`C:/Users/admin38/orca/workspaces/OTAtool/ota-m0-real-chain`，分支
`work/ota-m0-real-chain`，基线 `c884a7dbbe9cc31dc9d6256672ced0870278a6fc`。

## 1. 下载前只读预检

预检发生在首次创建 staging（21:16:18 +0800）之前；精确预检时钟未单独落盘，记为约
21:14 +0800。输出如下：

| 项 | 226 实测 |
| --- | --- |
| 架构 | `uname -m` = `x86_64` |
| OS | Ubuntu 18.04.6 LTS (Bionic Beaver)，`VERSION_ID=18.04` |
| glibc | `ldd (Ubuntu GLIBC 2.27-3ubuntu1.5) 2.27` |
| 归档工具 | GNU tar 1.29、gzip 1.6、xz 5.2.2；`zstd` 不存在 |
| HTTPS 客户端 | `/usr/bin/curl` 7.58.0、`/usr/bin/wget` 1.19.4 |
| 已有解释器（仅用于解析公开 release JSON） | `/usr/bin/python3` 3.6.9 |
| 目标预检 | `/work/work1/xiaowei/ota_runtime/python-3.11` 不存在；`ota_runtime` 父目录也不存在 |

没有调用 sudo、系统包管理器、pip、PATH 修改或系统解压工具安装。

## 2. 下载前锁定的官方发行物与校验值

来源：发布方 `astral-sh/python-build-standalone`（原 `indygreg/python-build-standalone`）
在 GitHub 的官方 Releases。通过 226 上的 `curl` 读取官方 GitHub API
`https://api.github.com/repos/astral-sh/python-build-standalone/releases/tags/20261215`，
并用已有 `/usr/bin/python3` 仅解析 stdin JSON；没有落盘中间文件。

| 锁定字段 | 值 |
| --- | --- |
| Release tag | `20261215` |
| 发布时间/状态 | `2026-12-15T21:46:23Z`；`draft=false`、`prerelease=false` |
| 发布页 | `https://github.com/astral-sh/python-build-standalone/releases/tag/20261215` |
| CPython | 稳定版 `3.11.18`（`3.11.x`，非预发布） |
| 格式/用途 | Linux x86_64 glibc `install_only` 可移植发行包，`.tar.gz` |
| Asset | `cpython-3.11.18+20261215-x86_64-unknown-linux-gnu-install_only.tar.gz` |
| 官方 URL | `https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.11.18%2B20261215-x86_64-unknown-linux-gnu-install_only.tar.gz` |
| 官方 API asset 大小 | `44991897` bytes |
| 发布方固定 SHA-256（官方 asset digest） | `ef9f5f57239a37e2b2cb0d8b46224e0d42726a6cf052eb66031674138bc35388` |

上述 tag、URL、大小和 SHA-256 在首次下载（21:16:34 +0800）之前已记录。官方同 release
另有 `SHA256SUMS` asset（142,210 bytes，metadata digest
`2184efafbdad3ec0622faf787de467509246f7c03f583a72ba7ffcd8cb461d76`），但 226 直接读取
该文件在 60 秒内收到 0 字节并超时。因此本轮固定 SHA-256 的可核实来源是官方 GitHub API 的
release asset digest；未声称已逐行读取 `SHA256SUMS`。`.tar.gz` 与已存在的 gzip/tar 匹配，
无需安装 `zstd`，也未选用 `.tar.zst`。

## 3. 226 授权目录、staging 与下载/校验结果

首次创建前再次检查父目录与目标均不存在。每次新建均为 owner
`csandroid226:csandroid226`：父目录 `/work/work1/xiaowei/ota_runtime` mode `0750`，目标
`/work/work1/xiaowei/ota_runtime/python-3.11` mode `0750`，唯一 stage mode `0700`。
所有下载只写各自 stage；失败时只删除该次新建 stage，并在空目录时 `rmdir` 回滚本次新建的
target/parent。未写 `ota_runtime` 下其他内容。

| 尝试 | +0800 开始时间（stage 后缀） | 实测结果 | 清理 |
| --- | --- | --- | --- |
| 1 | 21:16:34 (`staging-20261225T211618-20261225T131618Z-28203`) | 官方 URL，curl rc 28；HTTP 000、下载 0 bytes、elapsed 30.017 s；未生成归档 | 删除 stage，回滚 target/parent；只读确认两目录不存在 |
| 2 | 21:18:52 (`...211836-...131836Z-30568`) | curl 7.58 不支持 `--retry-all-errors`，rc 2，elapsed 0.013 s，未发起下载、未生成归档 | 删除 stage，回滚 target/parent |
| 3 | 21:19:47 (`...211928-...131928Z-31381`) | 已开始接收，但约 45 KB/s；为避免 900 s 总时限中途截断，在 elapsed 247.029 s 人工 SIGINT，rc 130。stage 内仅 7,749,632 / 44,991,897 bytes 的部分文件，非完整归档；部分文件 SHA-256 `35508d6bfc6d924df4f99289fb276f68161dfae4d51a7fe53fceeaf6dad10e83` 不作为最终哈希或校验结论 | 未解压；删除部分文件和 stage，回滚 target/parent |
| 4 | 21:24:21 (`...212407-...132407Z-35630`) | 157.203 s 内未收到任何响应或生成输出文件，人工 SIGINT，rc 130 | 删除 stage，回滚 target/parent |

下载期间及尝试 4 后的官方 URL 只读连通性复测（仍只用同一 URL，未改系统网络/代理/防火墙）：

| UTC 时间/命令 | 实测 |
| --- | --- |
| 13:18:13Z `curl --head --location --silent --show-error` | 302 → 最终 HTTP 200，`content-length: 44991897`，`time_total=0.831073`，rc 0；只做 HEAD |
| 13:27:22Z `wget --spider --https-only --timeout=30 --tries=1 --no-verbose` | `Read error (Connection timed out) in headers.`，rc 4 |
| 13:28:30Z `curl -4 --http1.1 --head --location --connect-timeout 15 --max-time 35 ...` | `curl: (28) Connection timed out after 15001 milliseconds`；HTTP 000、`remote_ip` 为空、`size_header=0`，rc 28 |

下载/校验最终结果：**没有完整下载成功，无法做“完整归档落盘 SHA-256 = 固定值”的最终比较。**
没有任何未校验归档被解压或执行，没有运行 `tar -tf`、解压、`mv` 或 runtime Python。
尝试 3 的部分哈希不等于固定值是文件截断的预期结果，且该部分文件已删除。

最终回滚只读复核：`checked_utc=2026-12-25T13:29:43Z`，
`/work/work1/xiaowei/ota_runtime` 与 `/work/work1/xiaowei/ota_runtime/python-3.11` 均 `ABSENT`。
没有留下 archive、stage、manifest、不完整 runtime 或不明二进制。

## 4. 部署验证与未核实项

因 runtime 未部署，以下项目均为 **未核实/未执行**，不以主机 glibc 预检冒充候选 ELF 兼容结论：

- 完整归档字节数实测与 SHA-256 最终匹配；归档绝对路径/`../` 清单检查、解压与原子移动。
- runtime Python `--version`、`sys.version_info[:3]`、`sys.executable`、`platform.machine()`、
  `json/hashlib/pathlib/dataclasses/subprocess/unittest` imports、unittest stdlib smoke。
- `bin/python3` realpath/实体/符号链接、`file` ELF64 x86_64、`ldd` 缺库检查、glibc 兼容结论。
- `libpython3.11.so`、`libssl`、`libsqlite3` 等实际存在关键文件的大小、类型、SHA-256。
- 最终 runtime 权限扫描、world-writable/setuid/setgid 检查、stage 清理后布局与磁盘占用。
- `/work/work1/xiaowei/ota_runtime/python-3.11/runtime-manifest.json`（未创建，因目标已回滚）。

阻塞性质：226 可读取 GitHub Release metadata 和一次 HEAD，但官方 release-assets HTTPS GET
多次无响应/超时，wget 与强制 IPv4/HTTP1.1 HEAD 也失败；属于不稳定的外网连接阻塞。按授权立即
停止，未切换到第三方镜像、未知二进制或要求凭据的来源。解除阻塞需要 226 到官方 GitHub
release-assets 的稳定 HTTPS 出站连接；恢复后仍应锁定并使用本文同一官方 tag/URL/固定 SHA-256，
不得放宽校验。

## 5. 边界与交付

- 226 上短暂写入仅限上述四次 stage 及本次允许创建的空 parent/target；最终均已回滚。
- 未运行 sudo、包管理器、pip、项目源码、M3 签包、刷机；未读写密钥；未触碰 TimePrice。
- 本地只新增此小型脱敏失败证据并提交推送 `work/ota-m0-real-chain`；没有 runtime 二进制、归档、
  密钥或大型文件进入 Git。
