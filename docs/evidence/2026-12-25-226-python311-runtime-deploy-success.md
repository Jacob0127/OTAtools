# 226 隔离 Python 3.11.18 runtime 部署成功证据

日期：2026-12-25（Asia/Shanghai，UTC+08:00）
结论：**官方归档已在本机 Windows 按固定大小与 SHA-256 校验，经 sentinel 确认的 Z 映射传入已确认的 Orca environment 226，隔离部署并最终验证成功。**

本 worker 仅经 Orca `--environment 226` 操作远端；主机名实测 `androidserver`，用户 `csandroid226`。未访问其他远端主机，未读取、打印或复制任何密钥，未启动 M3、未运行项目源码或 OTA 验签/签包，未触碰 TimePrice、旧 A16/A17 job、SPRD 源树、OTAtools、PAC 或共享缓存。没有使用 sudo、apt/yum/dnf、pip、系统包、PATH 或系统网络配置修改。临时签名重定向查询串未写入本文、manifest 或 Git。

本地 worktree 核对：`git rev-parse --show-toplevel` 为 `C:/Users/admin38/orca/workspaces/OTAtool/ota-m0-real-chain`，分支 `work/ota-m0-real-chain`，基线 `5a0e1b5c7cfd6b5a27675fe44b4ea9266461301d`；编辑前工作树干净。

## 1. 固定资产与本地 Windows 下载

发布方为 Astral `python-build-standalone` 官方 GitHub Releases；锁定 release `20261215`、CPython `3.11.18`、Linux x86_64 `install_only.tar.gz`。唯一源 URL：

```text
https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.11.18%2B20261215-x86_64-unknown-linux-gnu-install_only.tar.gz
```

锁定大小 `44991897` bytes；锁定 SHA-256 `ef9f5f57239a37e2b2cb0d8b46224e0d42726a6cf052eb66031674138bc35388`。原失败证据 `docs/evidence/2026-12-25-226-python311-runtime-deploy.md` 与 commit `5a0e1b5` 保留不改写，历史来源仍见该记录。

官方 URL 的只读 HEAD 实测为 `github.com` HTTP 302 → 官方重定向主机 `release-assets.githubusercontent.com` HTTP 200，`Content-Length: 44991897`。没有采用任何第三方镜像或重打包。

本地 Windows 首轮整包 GET / 客户端尝试均在约 5 MB 后超时或断开；所有部分文件均在各自的唯一 `%TEMP%` 子目录删除，没有把部分哈希当最终哈希：

| 本地尝试 | 时间 UTC（开始 → 结束） | 客户端/退出码 | 落盘字节/耗时 | 结果与清理 |
| --- | --- | --- | --- | --- |
| curl 整包直连官方 URL | 13:37:41.044 → 13:40:27.001 | curl.exe 被强制停止；包装 rc -1 | 5,533,696 / 165.950 s | 仅部分文件，SHA-256 `f0e4d868c4e3b097f96da04c7b0744469c765d1d39b24c3fedd224acf1382d54`（不接受）；部分文件及临时目录已删 |
| curl HTTP/1.1 有限重试 | 13:41:11.060 → 13:41:31.127 | curl.exe rc 28 | 0 / 20.058 s | 连接超时，未生成归档；空临时目录已删 |
| curl 默认协议有限重试 | 13:41:42.269 → 13:41:47.669 | curl.exe rc 52 | 0 / 5.392 s | server empty reply；空临时目录已删 |
| PowerShell `Invoke-WebRequest` | 13:42:10.199 → 13:44:18.821 | rc 1 | 4,879,497 / 128.615 s | transport unexpected EOF，仅部分文件，实算 SHA-256 `ec5785d959196a9ee78a4067121492ddae54dbfd2bf57fbed29fb2a55c5962e5`（不作为最终结论，不接受）；部分文件及目录已删 |
| 官方 gateway 低层并发 Range，有限重试 | 13:45:00.889 → 13:47:16.639 | 控制脚本 rc 0 | 0 / 135.743 s | 23 块每块至多 3 次均因 gateway 连接超时/空响应失败；0 完整块，残留全部清理 |

一次中间 Range 编排试验因本机 PowerShell 错误日志类型处理出错而退出，整个临时目录已删除且未复用任何块。随后成功会话仍直接对锁定官方 URL 返回的未过期 GitHub 官方重定向目标使用 `curl.exe` HTTP Range；没有换源，签名查询串已脱敏：

- 新建本机临时目录：`C:/Users/admin38/AppData/Local/Temp/ota-python311-runtime-2425bf6d9e0449dda2be003ba904f664`。
- 开始：`2026-12-25T13:53:26.049Z` / `21:53:26.052+08:00`；结束：`2026-12-25T13:59:50.692Z` / `21:59:50.694+08:00`。
- `curl.exe` 范围块 2,000,000 bytes，共 23 块，并发上限 6；全部返回 HTTP `206`，每块精确期望大小；共 25 次块尝试，仅块 13（26,000,000–27,999,999）与块 18（36,000,000–37,999,999）各重试一次后成功。
- 聚合退出码 `0`，下载/拼接耗时 `384.638 s`，下载并落盘 `44,991,897` bytes。
- 落盘即刻 SHA-256 `ef9f5f57239a37e2b2cb0d8b46224e0d42726a6cf052eb66031674138bc35388`；大小与固定 SHA-256 均匹配。仅在所有块大小精确匹配后才拼接，失败/部分块不参与。

## 2. environment 226 staging、sentinel 映射与传输

仅通过 `orca terminal create/send/read --environment 226` 操作已确认远端（terminal handle `term_308fa8df-0c68-4448-a969-a8ea2027a7ba`）。只读预检：`uid=1001`、`csandroid226:csandroid226`、`x86_64`、`ldd (Ubuntu GLIBC 2.27-3ubuntu1.5) 2.27`、GNU tar 1.29、gzip 1.6；所需 `sha256sum/stat/file/ldd/readlink/realpath/base64/mktemp/mv/mkdir/rmdir` 均存在。预检时 `/work/work1/xiaowei/ota_runtime`、`python-3.11` 均不存在。

2026-12-25T22:00:18+08:00 用 `umask 0077` 与 `mkdir -p` 在唯一允许根内创建（rc 0）：`/work/work1/xiaowei/ota_runtime`、`/work/work1/xiaowei/ota_runtime/python-3.11`、`/work/work1/xiaowei/ota_runtime/python-3.11/staging`，三者均 `0700`、owner `csandroid226:csandroid226`。未动该父容器其他内容。

Orca CLI 可用命令没有二进制文件上传接口，terminal 为文本 PTY；故按批准路线使用 SMB `Z:`，但先做随机 sentinel 双向核验：

- 随机公开标识 `79edb5f03dc34b03`，本地写 `Z:/work1/xiaowei/ota_runtime/python-3.11/staging/sentinel-79edb5f03dc34b03.txt`，内容 `ota-python311-runtime-deploy sentinel 79edb5f03dc34b03` 加 Windows CRLF；56 bytes，SHA-256 `e474771cf81300d0c55ffca0d8218f671d17db433d8cad07c0a00191b00d3e72`。
- 14:00:55Z 立即由 environment 226 只读核对对应 `/work/work1/xiaowei/ota_runtime/python-3.11/staging/sentinel-79edb5f03dc34b03.txt`：`stat` bytes 56、`sha256sum` 同值完全一致，原始 hex 一致（`...0d0a` 结尾即 CRLF）。映射确认成功。
- 14:01:10Z 仅经 environment 226 执行 `/bin/rm -- <sentinel>`，rc 0，确认 `SENTINEL_EXISTS_AFTER_DELETE=0`、staging 空。

确认映射后才经 `Z` 复制已校验归档：

- 源：`C:/Users/admin38/AppData/Local/Temp/ota-python311-runtime-2425bf6d9e0449dda2be003ba904f664/cpython-3.11.18+20261215-x86_64-unknown-linux-gnu-install_only.tar.gz`；Z 目标：`Z:/work1/xiaowei/ota_runtime/python-3.11/staging/` 同文件名；远端对应 `/work/work1/xiaowei/ota_runtime/python-3.11/staging/` 同文件名。
- 复制开始 `14:01:29.810Z` / `22:01:29.816+08:00`，结束 `14:01:30.317Z` / `22:01:30.317+08:00`；Windows SMB 复制退出码 `0`，耗时 `0.498 s`；Z 可见实测 44,991,897 bytes 且 SHA-256 固定值一致。
- 14:01:36Z（22:01:36 +0800）再由 environment 226 只读 `stat` + `wc -c` + `sha256sum`：`44991897` bytes，SHA-256 `ef9f5f57239a37e2b2cb0d8b46224e0d42726a6cf052eb66031674138bc35388`，校验 rc 0；staging 归档为普通文件 `0744`、owner `csandroid226`。大小与固定哈希完全匹配，进入解压审计。

## 3. 只读归档审计、解压、候选验证与原子移动

在解压前只读审计，rc 均 `0`：`tar -tvzf` 列出 5012 项（3963 普通文件、1049 symlink）；独立只读 Python tarfile 审计逐项检查路径、类型、link target：

- 唯一顶层 `python`；5012 项核对一致；block/char 设备 0、hardlink 0、其他意外类型 0。
- 绝对成员路径 0、包含 `..` 路径分量或 `../` 越界成员 0。
- 绝对或解析后越界 symlink 目标 0；非法 hardlink 目标 0；审计违规总数 0；候选 `python/bin/python3` 与 `python/bin/python3.11` 存在。

22:02:55 +0800 以 `umask 0077` 在 staging 内 `mktemp -d` 新建唯一 `extract-xtgCp540`（rc 0，目录 `0700`），执行现有 GNU tar：

```text
tar -xzf /work/work1/xiaowei/ota_runtime/python-3.11/staging/cpython-3.11.18+20261215-x86_64-unknown-linux-gnu-install_only.tar.gz -C /work/work1/xiaowei/ota_runtime/python-3.11/staging/extract-xtgCp540 --no-same-owner
```

解压开始/结束均记录 `2026-12-25T14:02:55Z`，退出码 `0`；布局为 `python/{bin,include,lib,share}`，候选 `extract-xtgCp540/python/bin/python3` 为 symlink → `python3.11`；解压目录 `du -sb` 为 `138309462` bytes。未在 staging 候选上执行项目源码或任何外部输入。

移动前候选验证：`--version` rc 0 → `Python 3.11.18`；`sys.version_info[:3]=(3, 11, 18)`、`platform.machine()=x86_64`；`file -L` rc 0 → ELF 64-bit LSB shared object, x86-64, dynamically linked；`ldd` rc 0 且无 missing；`json/hashlib/pathlib/dataclasses/subprocess/unittest` 全部导入成功、Python 验证 rc 0。

22:03:51 +0800（14:03:51Z）在同一文件系统 device `60` 上逐顶层原子 rename（`mv`）到已存在的最终 runtime 根：`bin` rc 0、`include` rc 0、`lib` rc 0、`share` rc 0；移动数 4、失败 0、未触发回滚，源 `extract.../python` 移至空。目标最终候选 `/work/work1/xiaowei/ota_runtime/python-3.11/bin/python3` 存在。

22:06:00 +0800 经 environment 226 执行 `/bin/rm -rf -- /work/work1/xiaowei/ota_runtime/python-3.11/staging`，rc 0；确认 `STAGING_EXISTS_AFTER_CLEANUP=0`，verified archive、extract 目录、sentinel 和所有 staging 临时物均已清除。随后根顶层仅 `bin/include/lib/share`，最终加入 manifest 后仅多 `runtime-manifest.json`。

## 4. 最终验证、权限、磁盘与 manifest

最终绝对路径 `/work/work1/xiaowei/ota_runtime/python-3.11/bin/python3` 实测：

- `--version`：rc 0，公开 stdout `Python 3.11.18`（满足 3.11+）。
- `-c`：rc 0；`sys.version_info[:3]=(3, 11, 18)`；`sys.executable=/work/work1/xiaowei/ota_runtime/python-3.11/bin/python3`；`os.path.realpath(sys.executable)=/work/work1/xiaowei/ota_runtime/python-3.11/bin/python3.11`；`platform.machine()=x86_64`；`json/hashlib/pathlib/dataclasses/subprocess/unittest` imports 输出 `...;ok`。`_hashlib` 与 `_ssl` 均列于 builtin 模块；未安装任何第三方 pip 包。
- `readlink -f`：rc 0 → `/work/work1/xiaowei/ota_runtime/python-3.11/bin/python3.11`；`readlink` 目标 `python3.11`。
- `file -L`：rc 0 → `ELF 64-bit LSB shared object, x86-64, version 1 (SYSV), dynamically linked, interpreter /lib64/ld-linux-x86-64.so.2, for GNU/Linux 2.6.32, BuildID[sha1]=2bb95e52f5b017057ea3d6a2fca42a0580e12aea, with debug_info, not stripped`。
- `ldd`：rc 0、missing 0；解析项为 `linux-vdso.so.1`（内核虚拟 vDSO）、`libpthread.so.0`、`libdl.so.2`、`libutil.so.1`、`libm.so.6`、`libc.so.6`（均在 `/lib/x86_64-linux-gnu/` 解析）、`/lib64/ld-linux-x86-64.so.2`。
- glibc：226 实跑 `ldd (Ubuntu GLIBC 2.27-3ubuntu1.5) 2.27`。对 runtime 全部 73 个普通 ELF 文件执行 `/usr/bin/readelf --version-info -W`，readelf 非零退出 0、检查错误 0；最大动态符号需求 `GLIBC_2.17.0`（含 `lib/libncursesw.so.6`；主程序 `bin/python3.11` 与实体 `lib/libpython3.11.so.1.0` 最大均为 `GLIBC_2.17`）；要求高于 `2.27` 的数量 0，全部兼容。此前含 symlink 别名路径的 76 路径审计同样最大 `2.17`。

实体与关键库实测摘要（均 owner `csandroid226:csandroid226`）：

| 路径（相对 runtime 根） | 类型/权限 | 字节 | SHA-256 / 目标 |
| --- | --- | ---: | --- |
| `bin/python3` | symlink lstat 0777 → `python3.11` | 10 | symlink 权限位不是写权限目标；实体如下 |
| `bin/python3.11` | 普通文件 0700 | 40,999,585 | `2d40b6bb3e355f8158215731fd0be39d7fbbc7378e7f51adb83cf301a5dfd46c` |
| `lib/libpython3.11.so.1.0` | 普通文件 0700 | 41,067,064 | `7350535cde4200e91b5ad98a5294b980b612bf47718fabd38bf4575f9ee90b83` |
| `lib/libpython3.11.so` | symlink lstat 0777 → `libpython3.11.so.1.0` | 20 | 解析到上一行同一普通文件/摘要 |
| `lib/libpython3.so` | 普通文件 0700 | 10,465 | `7a7b0cae89a74ea1c79398170d026eea5b6f4c55abe25189b61bd57775499013` |

实际存在且列入 manifest 的关键 native stdlib extension：`_sqlite3` 2,440,120 bytes / `baffd8f3d9d9b208f15cb9f8a9fca53fa67d8049d0a769fcb530e5e3711dab66`；`_ctypes` 603,696 / `cfd2e5c80837c9a97aa5be135a0e50c9a2acd474fb1a039fa7c780d257b46098`；`_lzma` 280,944 / `1c0a4fd5bb96e7a98f5b305bf4988508587478a314956222950f37123c5e3c8a`；`_bz2` 156,392 / `10c5a69a2f2610f3c837bea043f86c44bfa4a90f2f7a6a21837352663a8fa9b8`（均单文件0700，完整相对路径/角色见 manifest）。

权限：未发现 world-writable 或 setuid/setgid 普通文件/目录，故未额外规范化。部署 payload（manifest 写入前）普通文件 4023 个（3907 个 `0600`、116 个 `0700`）、目录 262 个含根（全 `0700`）、symlink 1049 个（POSIX lstat `0777`、按设计无权限目标含义）、其他 0；违规路径 0。Python为完成 imports 验证生成了 64 个 `.pyc` bytecode cache，仍全部位于已校验 runtime 内且无 world-writable/setid。加入 manifest 后普通文件 4024、symlink 1049，最终 world-writable/setid 普通文件或目录仍均 0；空文件等其他意外类型 0。

磁盘：manifest 写入前 `du -sb` `140344342` bytes，`du -sh` `144M`；写入 24,137-byte manifest 后最终 `du -sb` `140368479` bytes、`du -sh` `144M`。stage 已清除。

公开 manifest `/work/work1/xiaowei/ota_runtime/python-3.11/runtime-manifest.json` 已于 `2026-12-25T22:10:59+08:00` 生成并由同一 runtime Python 回读，schema `ota-runtime-manifest/v1`、status `verified`；合法 JSON、普通文件 `0600`、24,137 bytes、SHA-256 `e04d4e537e79fcb27bb7ad33643d53f0fb7db339a5a21e4efcfbf582455f34bd`。其小型脱敏副本为 `docs/profiles/226-python311-runtime-manifest.json`，SMB 读回复本 SHA-256 与原文件完全一致，并于 `2026-12-25T22:13:48+08:00` 经 environment 226 复验 `0600`、合法 JSON、rc 0；manifest 含本次下载/传输、大小哈希、tar 审计、解压/原子移动、runtime 路径与实体/库摘要、ldd/glibc、命令 rc/imports、权限/磁盘/stage 清理、未核实项；临时 manifest 生成 helper 已从 runtime 根删除，最终仅部署 payload 与 manifest。

## 5. 清理、未核实项与交付

成功证据与 manifest 副本保存后，本机 Windows 唯一临时下载/构建目录 `C:/Users/admin38/AppData/Local/Temp/ota-python311-runtime-2425bf6d9e0449dda2be003ba904f664` 已整目录删除（只删本任务新建目录）；226 runtime 与 manifest 保留供 M3 后续使用。此前各失败/部分临时目录均已删除。未在 Git 提交归档、runtime 二进制、字节码或任何密钥。

未核实/未执行：M3 实际签包及项目源码、OTAtools/PAC/SPRD/TimePrice 流程未启动；除要求的 stdlib imports 外，也未对外部可选 native extension 运行完整功能测试套件（但所有 ELF 的 glibc 版本需求已只读扫描）。未改动系统包、PATH、共享缓存、网络、固件或任何旧 job 输入输出。

本证据与 `docs/profiles/226-python311-runtime-manifest.json` 是本地 M0 分支新增的小型文本/JSON，不含 archive/runtime 二进制；推送目标为 `git@github.com:Jacob0127/OTAtools.git` 的 `work/ota-m0-real-chain`。
