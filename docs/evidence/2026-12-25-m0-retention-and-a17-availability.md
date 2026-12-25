# A16 证据保留与 A17 定向可用性只读复核

日期：2026-12-25（Asia/Shanghai，UTC+08:00）
本机证据窗口：约 19:01–19:12
分支：work/ota-m0-real-chain
基线：3618dd35b17f151ab6c1b127298d1c9a82353364
既有完整闭环证据：docs/evidence/2026-12-25-m0-real-environment.md 第 12 节

## 1. 结论

- **A16 隔离作业证据完整保留。** 只读清单确认作业根下只有最终保留的
  4 个目录和 20 个普通文件：整包与升级差分、17 个日志/argv/耗时文件、
  1 个脱敏结果 manifest。目录均 mode 700、文件均 mode 600；本 worker 未删除、
  移动、覆盖、清理、重建或写入任何一项。A16 作业目录写入 **0 字节**。
- 所有 20 个文件在本轮开始和所有远端只读核验之后各计算一次 SHA-256；两次逐项
  相同，目录/文件 mode、owner、size、mtime 元数据也逐项相同。两个 OTA 与 manifest
  的哈希和既有闭环证据完全一致，两个独立验证日志仍写着整包签名、payload 签名 VERIFIED。
- 脱敏交接件为 docs/profiles/a16_kubi_verified.json（22,387 bytes，SHA-256
  b6b37762d68407b3a14df079311ef77e50cd7ddb60da041622169dd0565ad5b0）；简短填法见
  docs/profiles/a16_kubi_verified.md。verified=true 只覆盖真实跑过的 A16 整包与
  V03→V04 升级差分。M1 v1 的严格 schema 不能如实承载可复用 A16 profile，具体差距已写入 JSON，
  没有用占位/虚构造假通过。
- **A17 现成工具链与输入可用性已见，但未执行真实闭环。** 已展开 A17_otatools、
  项目侧 split_build_otatools.zip、T1057 的四个 PAC 和既有 update ZIP、项目 target-files
  产物及 key 元数据均可在 226 上读取/查看；未运行任何 A17 生成、签名、解包、验证或刷机命令。
  A17 整包与差分闭环 **未执行/未测试**，profile 保持 **verified=false/unverified**。

## 2. 226 身份与只读通道

只经 Orca environment 226；未裸 SSH，未连其他主机。orca environment show 返回原 environment id
d0120b40-c1d5-4553-b444-15e9d976b855、hostPlatform=linux、ssh-tunnel、本地 6436/远端 6768；
orca status 返回 reachable=true、connected、runtime ready。只读终端：

    orca terminal create --environment 226 --worktree path:/work/work1/xiaowei
      --title m0-retain-readonly
      --command "cd /work/work1/xiaowei && export HISTFILE=/dev/null HOME=/nonexistent && printf 'M0_RETAIN_READONLY_READY\n'"

终端 handle 为 term_f82869fd-602f-49b1-b34b-00f0826ac5d2，Linux pty。远端只读实测：

| 项 | 实测 |
|---|---|
| 时间 | 2026-12-25 19:01:35 +0800 |
| cwd | /work/work1/xiaowei |
| hostname / OS | androidserver；Linux 5.4.0-150-generic x86_64 GNU/Linux |
| 用户/组 | uid=1001(csandroid226) gid=1001(csandroid226) groups=1001(csandroid226) |
| 作业根 stat | drwx------ mode 700 csandroid226:csandroid226，4096 bytes，mtime 2026-12-25 18:50:09.656617668 +0800 |

终端启动时把 HISTFILE 指向 /dev/null、HOME 指向 /nonexistent，防止 shell history/home 写入。
结束时用 orca terminal close 关闭该 handle，ptyKilled=true。该句柄是 Orca 控制面记录，不在仓库中。

## 3. A16 隔离证据保留实证

架构师要求：**保留隔离产物/日志/manifest，不清理不删除**。本 worker 将该要求落实到本轮边界：
对 /work/work1/xiaowei/ota_jobs/m0-20261225-1820-a16kubi 只做 find/list、stat、test、
sha256sum、file、unzip 测试/列目读取；没有针对该目录的 mkdir、touch、cp、mv、rm、chmod、
重定向输出或任何写入型工具调用。

### 3.1 目录结构

find -P 不跟随符号链接；四目录均 d、mode 700、owner 1001:1001、size 4096：

| 相对路径 | mtime（epoch，stat %T@） | 状态 |
|---|---:|---|
| 作业根 | 1798195809.6566176680 | 存在，未改 |
| out/ | 1798195676.1355725730 | 存在，未改 |
| logs/ | 1798195731.3216458060 | 存在，未改 |
| manifests/ | 1798195827.3332925500 | 存在，未改 |

先前经授权清理掉的 tools/、tmp/、bin/、HOME/、staging/ 没有重建；命令行引用的已清理 cwd
仍是历史事实，不作为现成可复用目录。

### 3.2 文件路径、大小、SHA-256 与保留状态

路径下列均相对作业根 /work/work1/xiaowei/ota_jobs/m0-20261225-1820-a16kubi。
所有文件均 mode 600、owner 1001:1001。每个 SHA-256 在首轮和保护性复核末轮各实测一次，
两次一致；状态均为“存在，保留，元数据/哈希前后一致”。

| 相对路径 | bytes | SHA-256 |
|---|---:|---|
| out/full_T817_V04_20261201.zip | 3297044736 | 6f31010a9fb104a12d841600bcce5ee3e0693b79e21a0d2c9de8a29fbb208732 |
| out/diff_T817_V03toV04.zip | 94481344 | 6844570a38909f1014861a3a2a6148eb660cd1f394ea276e2dcc385b9bf00505 |
| manifests/m0-real-result.json | 2288 | 6572b70ab06b1767ae209f7a5caaf4e135d2e23d1147429ca3533de034c10218 |
| logs/diff.argv.txt | 546 | 46a8099b9fae82e3bb88b4e73676ebc44aeafd9327ae73daadafa368b9288f22 |
| logs/diff.log | 6524477 | e9db15057389d5543a38356f5f679c40f775be8f7a7453929a040ddc921cea1d |
| logs/diff.time | 35 | 0bf61ef359bf039f28c4490ccc4ca9ddc805ab7985fb847623809715e065de72 |
| logs/diff_verify.log | 494 | 1c941da34ace2a9ae5727efe55b09bcc92646e5480118f879cdc647eb5640edc |
| logs/diff_verify.time | 29 | 0850c10f38b1651b9d84d34b39fa13c3bf231eed4dc45a62eab45ed1fb6064ce |
| logs/full.argv.txt | 420 | 776720d7efd1c501983898fc127491d40f2f0ae8c9264f6721e5d13caf64086a |
| logs/full.log | 878 | 2e839843a67567ca4d48d72cc6d385f238bb7bd4730cb75db91a627b502bc22e |
| logs/full.time | 67 | 3f31bebd71d8aaa6cdd673a6b051e59c6e6acb1d86e5ed9df10eed9418f64eec |
| logs/full2.argv.txt | 475 | daf1c7a5be2c6b7291905e1a9aa2ba9a8ba3e4cff6fe799dd64aea7b00d90f6d |
| logs/full2.log | 58639 | b5e51c8a7f051045521b6f0d28508ac3f4782f4ed87263ae142629c95f894186 |
| logs/full2.time | 72 | e0288a5902724a5710a6fe187025b9a16ab94554f12826e61a01d718fe214320 |
| logs/full3.argv.txt | 469 | 53817f027d65f6b9c75554d2961cc5d6a7d1bfad237df1594e864e41f0b4d8c4 |
| logs/full3.log | 319298 | 0590ac499f7f18a337c1bbcaabd83ed355718a71444dcf94c197c76c341da4de |
| logs/full3.time | 36 | f8f689ef523b788d29d783eb9aa6aee1c8b61fefd614479144573d7ea4518dbd |
| logs/full_verify.log | 504 | 7e6f5f6d289c6ac7796790b9e4c692396957a1ccc4b095ef01257ecb065623f4 |
| logs/full_verify.time | 32 | cf1fd10ff74b5721a059c3bae9357002357ea9fd7fa975e1a6e83caa4a3f0de1 |
| logs/tool_copy.time | 29 | 113a754742430f23885ceff2a1833fa09055a8451efa639035ff2489f3117052 |

首轮与末轮清单均为 4 个 d 条目 + 20 个 f 条目，行数/排序后的 mode、owner、size、mtime epoch
逐行一致；无新增、短少、临时文件或未跟踪残留。两个大 OTA 重新读取哈希后没有改变 mtime/size。

### 3.3 结构与签名验证记录仍在

- full_verify.log 当前内容仍记录 full ZIP 的 DIGEST
  788844b6392c608fa33064698696f972a2365889b07f3a9732e44b81e41c3650、
  Whole package signature VERIFIED、Payload signatures VERIFIED、VERIFY_RC=0。
  diff_verify.log 当前内容仍记录 diff ZIP 的 DIGEST
  b5eec6c16612009625197a7023fbec7a76ec507f9fc6f5b6b4d16a062b039519，同为
  Whole package signature VERIFIED、Payload signatures VERIFIED、VERIFY_RC=0。
- manifest m0-real-result.json 仍可读且两条产物的 sha256、size、rc=0、zip_test=PASS、
  package_signature=VERIFIED、payload_signature=VERIFIED 字段与原证据一致；本轮只 cat 读它
  与两份 verify log，不写文件。
- manifest 中 public release certificate SHA-256 fingerprint 仍为
  C8:BE:8F:C1:C5:E1:50:3F:CD:28:30:6D:21:F7:F1:FF:6E:4A:E4:F2:7B:35:AF:2D:09:8F:B0:CB:E8:70:D0:25，
  与原闭环中 OTA 内公开证书、项目公开证书一致。没有读取/输出任何私钥值。
- 本轮以保留记录及未变的 ZIP/manifest/verify-log 哈希确认证据仍在，没有重跑 A16 产物、
  签名验证或解包生成；既有 ZIP 完整性/签名实测结果见原证据第 12 节，本轮没有将其改称新运行。

## 4. 脱敏 A16 verified profile 交接与 M1 契约复核

### 4.1 JSON 与内容摘要

新增 docs/profiles/a16_kubi_verified.json：22,387 bytes，
SHA-256 b6b37762d68407b3a14df079311ef77e50cd7ddb60da041622169dd0565ad5b0。
py -m json.tool 返回 0。它是自描述的 verified-fact handoff，不含大型二进制、密钥值、口令、
私钥路径内容、私钥哈希或完整环境；只保留 M1 所需的 key 目录/前缀、运行参数摘要及公开证书指纹。

| 字段组 | 交接值 |
|---|---|
| profile/provider | profile_id=a16-kubi-t817；platform=sprd；Android major=16；SDK=36；SoC=sharkl5pro；chip=ums512 |
| project/target | 1_sprd16；target j53_d3ef_t610_800_1340_kubi_T817；build_variant=userdebug；BUILD_NUMBER=20261201；git commit 64e2762bdf38d5ab51984b04421b7b75109dd15f |
| source/lunch | source 名 ums512_1h10_Natv；split lunch ums512_1h10_Natv_k515-userdebug-gms；组件 lunch 来自既有 split 日志；sourced=false、lunch_executed=false |
| out 目录 | 真实执行 out_dir=/work/work1/xiaowei/ota_jobs/m0-20261225-1820-a16kubi/out；项目 out_system/out_vendor 等仅列作既有日志/配置观察，未冒充本轮真实执行目录 |
| 类型差异 | 当前项目/现有 project build.prop 为 userdebug；选中 V03/V04 PAC 为 user；同为 T817:16 sdk36 release-keys、同证书。真机验收仍需确认 build-type 差异 |
| 工具链 | 原目录 /work/work1/xiaowei/OTAtools/A16_otatools_kubi，展开预构建目录；成功运行用其 job 内只读副本，副本已按原授权清理；无已核实 A16 tools_archive |
| key 输入 | key_dir=/work/work1/xiaowei/1_sprd16/SYS/vendor/sprd/release/apk_key；key_prefix=releasekey；原真实运行公私钥配对 MATCH；仅保留公开证书指纹 |

工具真实指纹（原闭环实测并在 JSON 保留）：

| 工具（相对 A16_otatools_kubi） | 类型/大小/mode | SHA-256 |
|---|---|---|
| build/make/tools/releasetools/ota_from_pac_files | Bash 可执行脚本；8568；755 | 93186d06feef919217263f3b2a6240ad3585899953cf5d23e8f00d385323789e |
| build/make/tools/releasetools/target_files_from_pac | Python 脚本；56458；755 | 1f8c0e77238796392e2f4cb75e56a186c5186773d29f3148d97556fd6ae17dbf |
| out/host/linux-x86/bin/ota_from_target_files | ELF x86-64；21660672；755 | 904f59e79b90e0c5ad7dd8a513afde8f52374c6a16caf13fbed9e83608688769 |
| out/host/linux-x86/bin/add_img_to_target_files | ELF x86-64；21689474；755 | c0d6031c4d32849ed2350d39ca6db750847cedc225d9bf71ed000f2dd4d812a8 |
| out/host/linux-x86/bin/avbtool | ELF x86-64；19264191；755 | f6815ec55c258720286aed36b436eda4e78973c27bc6bd36b4d9be1caa4d6973 |

原目录当前只读 stat/test 仍见上述各工具 mode 755、r=1、x=1。独立签名验证器
check_ota_package_signature（24,719,502 bytes，SHA-256
91a3b81abfe2702d9a938613d833fdbb7caadcaf4b3b0c039653e1d391b8d893）来自既有 A17
split_build_otatools.zip、只在原闭环 job 临时副本中用于验证 A16，已清理；JSON 明确标为
verification binary，不把它冒充 A16 生成工具或现成 job 工具。

输入与输出摘要：

| 项 | 真实值 |
|---|---|
| base PAC V03 | /work/work1/xiaowei/OTAtools/A16_otatools_kubi/T817/T817_B16_V03_20261117.pac；5,062,450,568 bytes；mode 744；SHA-256 1cbb322be556c7807789bcd85ec5c1b9b43cf2e7bb049df8dce0d5da29142101 |
| target PAC V04 | .../T817/T817_B16_V04_20261201.pac；5,062,663,560 bytes；mode 764；SHA-256 fe4fb6a05597f7d8f9b36081dd5b0feae907de63af90aae139584219a052d97f |
| 参数形状 | full：ota_from_pac_files -p sharkl5pro -k <key_dir>/<key_prefix> -t V04.pac full-out；差分再加 -b V03.pac -t V04.pac diff-out；均无 -d/-w/-o |
| full 结果 | rc 0，301.90 s；out/full_T817_V04_20261201.zip 3,297,044,736 bytes；SHA-256 6f31010a9fb104a12d841600bcce5ee3e0693b79e21a0d2c9de8a29fbb208732；AB/T817/sdk36/user/release-keys；ZIP PASS，整包与 payload 签名 VERIFIED |
| diff 结果 | rc 0，235.72 s；out/diff_T817_V03toV04.zip 94,481,344 bytes；SHA-256 6844570a38909f1014861a3a2a6148eb660cd1f394ea276e2dcc385b9bf00505；AB/T817/sdk36，V03→V04；ZIP PASS，整包与 payload 签名 VERIFIED；并与此前只读参考 update ZIP 哈希相同 |

JSON 保留两次失败整包尝试的 rc/耗时/原因；supported_operations 仅 full、upgrade_delta。
downgrade_wipe、downgrade_keep、刷机/真机验收以及 A17 均显式 unverified。

### 4.2 M1 schema/CLI 复核与映射风险

只读查看 origin/work/ota-m1-cli 的精确 commit
1631295ce924dfb5b27209daa5c51f2f2ba4f5a6：用 git fetch origin work/ota-m1-cli 把远端对象/引用
取到临时 FETCH_HEAD 和本地远程跟踪引用，随后只用 git show FETCH_HEAD:<path> 阅读
README.md、schemas/profile.schema.v1.json、src/otatool/models.py、profile.py、preflight.py、
planner.py、cli.py。没有切到 M1 分支、没有改 M1 工作树或代码。

M1 v1 的严格加载器拒绝额外字段，顶层/toolchain 有必填集合；profile validate 仅做严格 schema/
路径规范化；planner 只生成固定四类 argv，preflight 做本地只读检查并为输入及 archive/tool
算实际 SHA-256。对本 A16 事实的关键映射结论：

1. **M1 v1 不能直接严格加载该 handoff。** 它是带 verification scope、attempts、M1 review 的
   自描述事实件；直接 load_profile 会因额外字段失败。ota-cli-eng 应消费字段而不是将其原样当 profile。
2. **tools_archive 缺失映射。** M1 顶层必填绝对 tools_archive，preflight 要求普通可读文件并哈希。
   真实 A16 使用展开预构建目录，原证据未找到 A16 的 otatools.zip，副本也已清理；JSON 保持 null。
   A17 的 split_build_otatools.zip 是 A17/项目产物，不能用它补 A16 字段。
3. **cwd 缺失映射。** 成功命令 cwd 是 job/tools/A16_otatools_kubi，是 out/ 的兄弟目录且已清理。
   M1 toolchain.cwd 只允许 {out_dir} 模板并要求位于 out_dir 内；不能用已清理路径虚填，也不能把
   保留证据作业设为 out_dir 后日后再写。
4. **source/sys/jobs 未核实。** 逻辑 source 名、项目根、组件 lunch 有既有证据，但 M1 所需具体
   sys_dir、整数 jobs、min_free_bytes 未实测，JSON 标 null/unverified，不能以占位字符串设 verified=true。
5. **可对齐部分。** profile_id/platform/android_major/soc/lunch、tools_dir、principal executable
   相对模板与哈希、key_dir/key_prefix、固定 full/upgrade_delta 公开参数形状都可对齐；key_dir 不
   与 out/tools 重叠，输出模板在真实证据 out_dir 内。但 schema 全量 required/verified 语义仍不满足。
6. **执行上下文风险。** M1 本地 Python 预检/哈希按自身主机文件系统解析路径；实测路径是确认 226
   上的 POSIX 路径。若 M1 在 Windows 本地跑，不能直接看到这些路径；需在匹配的 Linux 执行上下文。

填法建议已写入 docs/profiles/a16_kubi_verified.md 与 JSON fill_guidance：保留已验证标量/工具指纹，
只把 full、upgrade_delta 标为 verified；让 M1/M2 增加版本化 toolchain/执行契约，显式表达展开工具目录、
新授权 job 内只读副本、仅重定向工具硬编码临时路径的 job mktemp 包装器及清理，而不是构造虚假 v1
占位 profile。A17 必须另建 verified=false/unverified profile。

## 5. A17 现成工具链可用性（只读、未执行）

以下路径全部在确认的 226、授权根 /work/work1/xiaowei 下，与 A16 工具路径分开。只对证据明确路径做
maxdepth=1/限定文件名 find、stat、test、file、unzip 列目/测试；没有递归扫描 SYS 或大工具树。

### 5.1 已展开 A17_otatools

目录 /work/work1/xiaowei/OTAtools/A17_otatools：d mode 755、owner 1001:1001、4096、mtime
2026-12-01 11:21:51.607033328 +0800；r=1、x=1。

| 工具 | 当前 stat/test | 类型/权限判定 | SHA-256 |
|---|---|---|---|
| build/make/tools/releasetools/ota_from_pac_files | 8730 bytes，755，f/r/x=1 | 当前 file 确认 Bourne-Again shell 可执行脚本；未运行 | 既有证据 cc775e37c07c57f9f33bb5dced6a43b10ff8ee7e5bdb23d8fbbc440d698f53ca |
| build/make/tools/releasetools/target_files_from_pac | 37778 bytes，755，f/r/x=1 | 当前 file 确认 Python UTF-8 executable；未运行 | 未实测/unknown |
| out/host/linux-x86/bin/ota_from_target_files | 25155452 bytes，755，f/r/x=1 | 既有证据 ELF x86-64；本轮未运行 | 既有证据 142ec52db431f9f13f1eabd4277acf6c5d0156553ea92b5e1d67b6edfa888ab8 |
| out/host/linux-x86/bin/avbtool | 22921531 bytes，755，f/r/x=1 | 既有证据 ELF、ldd 无缺失；本轮未运行 | 既有证据 e32e02591c36e4c2871578c3f57f377766b1366f84e6197b4cfb7f34c63fa6d5 |
| out/host/linux-x86/bin/add_img_to_target_files | 25197009 bytes，755，f/r/x=1 | 既有证据列为预构建工具；本轮只 stat/access | 未实测/unknown |

限定名 find 显示 PAC wrapper 精确位于 build/make/tools/releasetools/，不在可见 zip 或
此前试查的 out/bin/releasetools 相对路径。核心文件未见缺失；不能把“权限/文件类型存在”说成
实际工具命令已成功执行，本轮未启动任何 A17 工具。

### 5.2 项目侧 split_build_otatools.zip

真实归档：/work/work1/xiaowei/4_sprd17/VND/out_merge/android_others_artifacts/
ussi_arm64_full_64only-unisoc_release-userdebug-gms/split_build_otatools.zip。
当前 stat：普通文件 mode 664、owner 1001:1001、744,032,684 bytes、mtime
2026-12-25 12:38:23.764854578 +0800，r=1、x=0（归档无需执行位）。本轮 unzip -tq
再次返回 rc 0；既有证据 SHA-256 fcab5332714fa8aa51d8b731d55a04469ee738bb268594bc03152066d5540c1d。
限定列出其顶层相关 bin 项：bin/add_img_to_target_files、bin/avbtool、
bin/check_ota_package_signature、bin/ota_from_target_files；没有在所选限定 PAC wrapper
名字中列出 ota_from_pac_files/target_files_from_pac。该 zip 是可用/完整可读的项目 A17 归档，
但单靠它未观察到两个 PAC wrapper；展开 A17_otatools 有对应 wrapper。既有证据的受限查找也未
在展开 OTAtools 目录发现名为 otatools.zip 的文件；不是全 SYS 不存在推断。

### 5.3 A17 实际项目变体与项目侧 target-files

与实际项目 4_sprd17 区分的证据（原证据第 12.4 节）：

| 项 | 实际 A17 项目事实 |
|---|---|
| 项目/选择文件 | 4_sprd17；/work/work1/xiaowei/4_sprd17/jzhk_current_env |
| target_project | j53_d3ef_t610_hd_800_1280_kubi_t1057 |
| build_variant / BUILD_NUMBER | userdebug / 20261222 |
| source / chip / SoC | ums512_full_64only / ums512 / sharkl5pro |
| split lunch | ums512_full_64only_k618-rr-userdebug-gms；组件 lunch 来自既有日志；本轮未 source/lunch |
| 已有目标产物 build.prop | release=17、sdk=37、display.id=T1057_B17_V02_20261225、type=userdebug、tags=release-keys |

项目产物父目录 /work/work1/xiaowei/4_sprd17/VND/out_merge/android_others_artifacts/
ussi_arm64_full_64only-unisoc_release-userdebug-gms 的 maxdepth=1 只读列出：

- split_build_otatools.zip 744,032,684 mode 664（见 5.2）；
- split_build_tools.zip 331,769,616 mode 664；sign_tools.zip 44,566,355 mode 664；
  super_image_tools.zip 34,253,200 mode 664；这些是可读普通文件，本轮未解包/测试/哈希；
- split_ota_target_files/ mode 775、owner 1001:1001、mtime 2026-12-25 12:38:22.768813676 +0800，
  r=1、x=1；顶层为 uni_custom_target_files.zip 123,756、product_target_files.zip 1,929,532,589、
  sys_others_target_files.zip 2,860,900、sys_others_target_files-ext.zip 33,144,152，均 mode 664；
- build_props/ mode 775，r=1、x=1。

这些是实际 A17 项目的 existing tool/target-files 产物；不是本轮真实整包/差分闭环，也没有在本轮做
ZIP 内容/签名验证或 SHA-256 实测。目录观察只作定向可用性，不是全 SYS 清单。

## 6. A17 PAC 与既有 update ZIP 输入观察

仅对明确目录 /work/work1/xiaowei/OTAtools/A17_otatools/T1057 做 maxdepth=1 元数据清单。
目录本身 d mode 755、owner 1001:1001、mtime 2026-12-07 13:54:27.119405563 +0800。
下列所有文件的当前 access 实测均 r=1（既有数据存在可读；w=1 是既有 owner 权限，
本 worker 没有写入）；本轮没有对任何 PAC/ZIP 读取内容哈希、解包、签名或构建。

| 文件（相对 T1057） | 类别 | mode | bytes | mtime | SHA-256 |
|---|---|---:|---:|---|---|
| T1057_B17_V01_20261126.pac | 真实 PAC 源候选（V01；内部 build 属性本轮未重开） | 744 | 5,919,933,527 | 2026-11-26 10:41:42 +0800 | unknown/unverified |
| T1057_B17_V01_20261127_test.pac | 真实 test PAC 候选 | 744 | 5,919,933,527 | 2026-11-25 21:49:31 +0800 | unknown/unverified |
| T1057_B17_V02_20261205.pac | 真实 PAC 源候选（V02；既有证据代表样本） | 764 | 5,926,245,463 | 2026-12-05 18:49:51 +0800 | unknown/unverified |
| T1057_B17_V02_20261207_test.pac | 真实 test PAC 候选 | 764 | 5,926,245,463 | 2026-12-07 10:49:43 +0800 | unknown/unverified |
| update_T1057_V01toV02.zip | 既有 update/diff 参考产物，非 PAC；未验证 | 664 | 102,348,959 | 2026-12-07 09:09:03 +0800 | unknown/unverified |
| update_T1057_V01toV01test.zip | 既有 update/test 参考产物；未验证 | 764 | 46,024,746 | 2026-11-26 10:47:45 +0800 | unknown/unverified |
| update_T1057_V02toV02test.zip | 既有 update/test 参考产物；未验证 | 664 | 45,238,820 | 2026-12-07 13:53:20 +0800 | unknown/unverified |

同目录还有 build_T1057_B17_V01_20261126.prop（6,969 bytes，744）、
build_T1057_B17_V01_20261127_test.prop（6,994，744）、
build_T1057_B17_V02_20261205.prop（7,033，764）、
build_T1057_B17_V02_20261207_test.prop（7,062，764），均可读，是 PAC 元数据 sidecar；
本轮没有打开其内容。1.txt 206 bytes mode764 是非输入普通文本，忽略。

判定：有四个真实 PAC 文件与三个既有 update ZIP 可读；它们属于 A17 工具目录/样本，不是实际
4_sprd17 项目源树输入或本轮产物。四个 PAC 的 SHA-256 在既有证据中未记录，本轮遵守 stat/test
范围未计算，均保留 unknown；不得把文件名推断的内容属性当成本轮验证结果。

## 7. A17 release key 输入：只存在性/权限/可读性

只做目录/文件 stat 和 test -r；没有 open/cat/hash/openssl/配对、没有打印密钥内容、没有复制。
以下仅元数据：

| 目录 | 目录 mode / r,x | releasekey.pk8 | releasekey.x509.pem | 判定 |
|---|---|---|---|---|
| /work/work1/xiaowei/OTAtools/A17_otatools/release_T1057 | 755 / r=1,x=1；mtime 2026-11-17 | 1218 bytes，mode 744，r=1，mtime 2026-11-19 19:34:25.384449 +0800 | 1359 bytes，mode 744，r=1，同 mtime | 目录与 known pair 存在可读；适合作为 A17 T1057 候选证据，但未做配对/指纹 |
| /work/work1/xiaowei/OTAtools/A17_otatools/P03D_release | 755 / r=1,x=1；mtime 2026-09-21 | 2374 bytes，mode 755，r=1，mtime 2026-11-27 17:30:59.904989 +0800 | 2155 bytes，mode 755，r=1，同 mtime | 存在可读；体积与 T1057 release_T1057 不同，不能认定为本轮 T1057 选定样本 |
| /work/work1/xiaowei/4_sprd17/SYS/vendor/sprd/release/apk_key | 775 / r=1,x=1；mtime 2026-12-07 | 1218 bytes，mode 775，r=1，mtime 2026-12-07 16:27:43.794519 +0800 | 1359 bytes，mode 775，r=1，同 mtime | 实际 A17 项目 key 目录的 releasekey 前缀存在可读；未做配对/公开指纹 |

owner 均 csandroid226 uid/gid 1001。project key 目录另有标准 key 文件，本轮只用 find/stat 元数据，
没有打开；不在证据中铺列无关 key 路径。A17 的 pair MATCH、公私钥派生、公开证书指纹均未核实；
没有沿用 A16 的指纹冒充 A17。没有密钥文件/内容进入 Git。

## 8. A17 闭环状态、阻塞与最小下一步

- 本轮/A17 现成证据范围：**没有 A17 真实整包生成、升级差分生成、签名或独立签名验证的闭环记录**。
  ota_jobs maxdepth=1 只有 m0-20261225-1820-a16kubi；既有 T1057 update ZIP 与本轮所列 target-files
  只是预存产物，未验证其签名/结构/生成过程，不能据此宣称 A17 closed loop。
- **未执行/未测试**：A17 工具启动、PAC 解包、生成/签包、ZIP/签名验证、降级、刷机、真机验收；
  A17 profile verified=false/unverified。
- 当前不是“缺工具/缺输入”的阻塞：A17 展开 OTAtools 的核心和 PAC wrapper 权限/存在性已见，
  split_build_otatools.zip 可读且 unzip -tq rc 0，T1057 PAC/update ZIP 与 key pair 元数据已见。
  状态为 **可用性已见，但未执行真实闭环**。未执行的未核实项包括实际工具运行依赖/行为、PAC 内部
  build 属性/哈希、所选 release key 配对与指纹、实际 sample 组合及运行隔离。
- 最小下一步需协调者另行授权：指定新的隔离作业 id（不得复用 A16 目录）、选定 V01/V02（含 test 与否）
  baseline/target、确认实际 4_sprd17 userdebug 项目与 PAC user/userdebug 类型差异及所选 key
  （project apk_key/release_T1057），批准只在 job 内只读复制 A17 工具与必要验证器、设置仅重定向 temp
  的包装器，再授权只在该新 job 内跑真实整包/升级差分/验证。任何会写 SYS/OTAtools/共享缓存的路径
  仍应拒绝，不能用 A16 工具/PAC/证书填充 A17 profile。

## 9. 写入、密钥与本地交付审计

- 远端文件系统写入：**0 bytes**。所有 226 命令为 date/pwd/identity、find -P maxdepth/限定名、
  stat、test/access、file 读取头、unzip -tq/-Z1 读取归档、sha256sum、cat 脱敏 manifest/verify logs、
  sort/printf/pipe 只读处理。没有 cp/mv/rm/chmod/mkdir/touch/tee/> 文件/cache/source/lunch/make。
  unzip 测试 stdout 重定向到 /dev/null，仅丢弃输出，不创建普通文件。Orca 控制面终端会话已关闭，
  不计入作业/授权目录数据文件写入。
- 密钥：A16 沿用既有实测公开信息；本轮没有打印/复制/哈希任何 key 文件。A17 仅 metadata/access，
  没有打开、没有配对、没有输出内容或指纹。
- 本地 worktree 只在 work/ota-m0-real-chain 追加：
  docs/evidence/2026-12-25-m0-retention-and-a17-availability.md、
  docs/profiles/a16_kubi_verified.json、docs/profiles/a16_kubi_verified.md。
  没有改 M1 分支/文件、SPRD 源树、参考材料或原证据正文；没有提交二进制/密钥/PAC/ZIP。
  JSON 大小 22,387 bytes、严格 JSON 解析 rc 0；脱敏模式扫描、git diff 检查后提交推送。
- 本地主工作区的一处短暂误写及恢复：首次相对路径 apply_patch 因工具默认落点意外新建了未跟踪的
  D:\ideaCode\OTAtool\docs\profiles\a16_kubi_verified.json（内容哈希与交付 JSON 相同）。最终
  git status 检查立即发现；确认哈希和仅为本轮未跟踪新文件后，用 apply_patch 删除该文件，再确认
  docs/profiles 与 docs 均为空后用 .NET Directory.Delete 仅删这两个本轮新建的空目录。主工作区
  最终 git status --short --branch 只有干净的 main，顶层只余原 .git 与 LICENSE；没有修改/删除
  任何既有跟踪或用户文件，也没有提交或推送主工作区。该事件未触及 226、A16 job、M1 或交付分支文件。
