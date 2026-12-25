# 2026-12-25 A17 profile Git blob 与 otacert 指纹命名复核 erratum

本文件是对 M0 `c884a7d` 两项文档一致性质疑的独立复核记录。复核只在专用 worktree
`C:\Users\admin38\orca\workspaces\OTAtool\ota-m0-real-chain`（`work/ota-m0-real-chain`，
复核前 tip `492ddf1cb68367883fb13fc671fbbfd479fee547`）和已确认的 Orca
`--environment 226` 中只读进行。

## 1. profile JSON 的 Git blob 字节与 SHA-256

本地只读命令从上述 worktree 执行：对 `c884a7dbbe9cc31dc9d6256672ced0870278a6fc` 与
`492ddf1cb68367883fb13fc671fbbfd479fee547` 分别运行
`git show <rev>:docs/profiles/a17_t1057_verified.json`，再把所得原始字节交给 Python
`hashlib.sha256`；同时用 `git rev-parse <rev>:<path>`、`git cat-file -s` 核对 blob id
和 Git 对象大小。没有导出或改写历史对象。

| 对象 | Git blob id | Git blob bytes | Git blob 字节的 SHA-256 | 合法 JSON |
| --- | --- | ---: | --- | --- |
| `c884a7d:docs/profiles/a17_t1057_verified.json` | `1eb38cf06564c6105cb621a640c7e673da3dddef` | 41,548 | `5929894132e02a8fb44025e5e393bfb6af92b1b884033cce0d3bceb499e87193` | 是 |
| `492ddf1:docs/profiles/a17_t1057_verified.json` | `1eb38cf06564c6105cb621a640c7e673da3dddef` | 41,548 | `5929894132e02a8fb44025e5e393bfb6af92b1b884033cce0d3bceb499e87193` | 是 |
| 复核前 Windows 工作树检出文件（`core.autocrlf=true`） | 规范化后同上 | 42,400（磁盘原字节） | `e815df8710978d79ed442fdbe2772e89087a97594bd502d8a81c8b8c187b26eb` | 是 |

`docs/profiles/a17_t1057_verified.md` 原文自报的 42,400 bytes / `e815…26eb` 与复核前
Windows 工作树文件的磁盘原字节完全一致；该文件有 852 个 LF，Git blob 则有 852 个
LF、0 个 CR。Windows 检出把每个 LF 写成 CRLF，故磁盘字节多 852 bytes。把磁盘字节的
852 个 CRLF 归一化为 LF 后，长度 41,548、SHA-256 `5929…7193`，并与 `c884a7d` blob
逐字节相等。`git config --show-origin` 显示 `core.autocrlf=true`（来源
`C:/Program Files/Git/etc/gitconfig`）；`git hash-object` 对工作树文件也得到同一 blob
`1eb38cf…3dddef`。

因此 ota-cli-eng 报告的差异属实，但原因是自报值测的是 Windows CRLF 检出字节，Git
对象的规范化内容并非如此；不是 JSON 损坏、非法内容或 c884 后的内容漂移。JSON 内容和
Git blob 从 `c884a7d` 到当前 `492ddf1` 未变化。旧版 profile 说明保留原句，只在文首
追加可见 Erratum 段指向本文件；本轮不改该 JSON 的任何字段、自报数值或历史 commit。

对当前 M1 的引用也做了本地只读核对：`origin/work/ota-m1-cli` 仍指向
`1631295ce924dfb5b27209daa5c51f2f2ba4f5a6`（与 profile 的
`m1_contract_review.reviewed_commit` 一致）；`git ls-tree` / `git grep` 显示它只有
通用 schema、planner、preflight 和 placeholder，引用
`supported_operations` / `outputs` 等通用字段，没有 `a17_t1057`、`otacert`、
`sha256_fingerprint`、`spki` 或 `x509_der` 的字面值/硬编码引用。profile JSON 自身也明确
`strict_profile_loadable=false` 并保留 M1 字段映射；本轮未改变这些 M1 引用值或 M1 分支。

## 2. 226 公开 X.509 证书摘要复核

全部 226 操作只经 Orca `--environment 226`；本轮新开只读终端
`term_dc4c4d8c-1a70-4d36-bfff-9842b62a03c5`，首条命令 `pwd` 返回
`/work/work1/xiaowei`。环境为 Linux x86_64，`openssl version` 为
`OpenSSL 1.1.1 11 Sep 2018`。只读取明确命名的公开 `*.x509.pem` 和已保留公开脱敏日志、
manifest、归档内 `META-INF/com/android/otacert`；`stat` 与 `file -b` 确认三份输入为
regular file、`PEM certificate`，没有打开 `.pk8`、私钥、口令或证书正文。

公开证书只读计算结果：

| 证书输入（226） | mode / bytes | X.509 DER 的 SHA-1（40 hex） | X.509 DER 的 SHA-256 fingerprint（64 hex） | SPKI DER 的 SHA-256（64 hex） |
| --- | ---: | --- | --- | --- |
| A17 OTAtools `/work/work1/xiaowei/OTAtools/A17_otatools/release_T1057/releasekey.x509.pem` | 744 / 1,359 | `bb098cb8050307eabb51b0557f4ccd22f80453bc` | `0E:C6:34:D0:5B:04:AC:10:3E:1B:7B:13:51:3C:49:49:40:8F:4B:2F:B6:69:A1:29:7A:8F:F9:0B:10:84:E6:14` | `cdc3a3fa84e8f8b559dc2ea66bccc2c7855ef3e922cf1f29d528dae94f52b5af` |
| A17 项目 `/work/work1/xiaowei/4_sprd17/SYS/vendor/sprd/release/apk_key/releasekey.x509.pem` | 775 / 1,359 | `bb098cb8050307eabb51b0557f4ccd22f80453bc` | `0E:C6:34:D0:5B:04:AC:10:3E:1B:7B:13:51:3C:49:49:40:8F:4B:2F:B6:69:A1:29:7A:8F:F9:0B:10:84:E6:14` | `cdc3a3fa84e8f8b559dc2ea66bccc2c7855ef3e922cf1f29d528dae94f52b5af` |
| A16 项目 `/work/work1/xiaowei/1_sprd16/SYS/vendor/sprd/release/apk_key/releasekey.x509.pem` | 775 / 1,419 | `6ef5a4717a684ce36b13fd46e0422b3f82ea813d` | `C8:BE:8F:C1:C5:E1:50:3F:CD:28:30:6D:21:F7:F1:FF:6E:4A:E4:F2:7B:35:AF:2D:09:8F:B0:CB:E8:70:D0:25` | `1ae8707acfa9eb277b9c20cdabd3b1937fce5dce3084e8d4c24779db5b301fab` |

计算命令（cwd `/work/work1/xiaowei`，各摘要管道用 `set -o pipefail` 并单独记录 rc；
下表全部管道 rc 0）：

```text
openssl x509 -in <public-cert> -noout -fingerprint -sha1
openssl x509 -in <public-cert> -noout -fingerprint -sha256
openssl x509 -in <public-cert> -outform DER | openssl dgst -sha1
openssl x509 -in <public-cert> -pubkey -noout | openssl pkey -pubin -outform DER | openssl dgst -sha256
```

对保留的真实 A17 输出归档，还以纯 stdout 管道从归档中央目录直接读取公开
`META-INF/com/android/otacert`，未把证书解到文件：

```text
unzip -p <retained-a17-archive> META-INF/com/android/otacert | openssl x509 -noout -fingerprint -sha256
unzip -p <retained-a17-archive> META-INF/com/android/otacert | openssl x509 -outform DER | openssl dgst -sha1
unzip -p <retained-a17-archive> META-INF/com/android/otacert | openssl x509 -pubkey -noout | openssl pkey -pubin -outform DER | openssl dgst -sha256
```

只读归档为 mode 600 regular file：A17 full 4,032,995,401 bytes、A17 diff
102,348,959 bytes、降级 wipe 96,316,004 bytes、降级 keep 96,315,977 bytes。对 full 实算
内嵌证书 X.509 SHA-256 = `0E:C6:…:E6:14`、DER SHA-1 = `bb098c…53bc`、SPKI SHA-256 =
`cdc3a3fa…b5af`；wipe、keep 内嵌证书实算 X.509 SHA-256 同为 `0E:C6:…:E6:14`、DER
SHA-1 同为 `bb098c…53bc`，各管道 rc 0。

历史保留输出也与上述复算逐项一致：A17 full/diff 的
`logs/full.otacert_public.txt`、`logs/diff.otacert_public.txt` 原记录均为
`SHA256 Fingerprint=0E:C6:…:E6:14`；`logs/existing_update_otacert.txt` 三份既有包的
`otacert_sha256` 同值；`logs/key_pair_preflight.txt` 记录两组 A17 候选
`certificate_sha256_fingerprint=0E:C6:…:E6:14` 与
`public_key_spki_sha256=cdc3a3fa…b5af`；降级 manifest
`a17-downgrade-result.json` 同时含 `der_sha256_by_digest` 与
`openssl_sha256_fingerprint`，两者均 `0E:C6:…:E6:14`。

### 2.1 命名冲突结论

任务前提把旧 A17 `otacert` 值称为 40-hex / SHA-1；实际记录 `0E:C6:34:D0:5B:04:AC:10:3E:1B:7B:13:51:3C:49:49:40:8F:4B:2F:B6:69:A1:29:7A:8F:F9:0B:10:84:E6:14`
有 32 个冒号分隔字节，即 64 个 hex 字符（A16 旧值同理），并且与上述真实公开证书及
归档内嵌证书的 `openssl x509 -fingerprint -sha256` 输出完全一致。它**不是** X.509 DER
SHA-1；独立实算的 DER SHA-1 是 `bb098cb8050307eabb51b0557f4ccd22f80453bc`（A16 为
`6ef5a4717a684ce36b13fd46e0422b3f82ea813d`）。SPKI SHA-256 是另一个独立值
`cdc3a3fa…b5af`（A16 实算 `1ae8707a…1fab`），不能替代旧证书指纹。

因此当前 JSON/契约中 `embedded_otacert_sha256_fingerprint`、
`certificate_sha256_fingerprint`、`otacert_sha256_fingerprint`、
`public_certificate_sha256_fingerprint` 等 `sha256` fingerprint 命名与旧值、历史
`openssl -fingerprint -sha256` 命令和本轮实算相符，现有 `public_key_spki_sha256` /
`embedded_otacert_spki_sha256` 也相符。按任务“实际值不一致时停止修改相关指纹值并记录
冲突”的要求，本轮不把任何旧值重命名/改写成 `x509_der_sha1`，也不以新值替换旧指纹，
不改任何指纹相关 JSON 字段或数值；现有 SHA-256 fingerprint 与 SPKI SHA-256 命名保留。
契约的通用键 `historical_a17_fingerprint` / `historical_a16_fingerprint` 与 profile 的
通用键 `embedded_public_cert_fp` 也经相邻命令模板或 manifest 明确为 SHA-256
fingerprint，并非被误标成 SHA-1；没有发现需要按原前提改名为 `x509_der_sha1` 的字段。
独立 DER SHA-1 与 A16 SPKI SHA-256 只作为本次复核事实记录在本 erratum，不冒充旧记录。

## 3. verifier `Digest:` 原文、对象与算法

直接读取保留的四份 A17 verifier 日志（均未重放、未改旧作业）：

| A17 历史运行日志（cwd `/work/work1/xiaowei` 下只读） | Package length | Signed data length | `Digest:` 原文 | 本条独立字节复算 |
| --- | ---: | ---: | --- | --- |
| `a17-20261225-1921-t1057/logs/full_verify.log` | 4,032,995,401 | 4,032,993,924 | `44f8d1ea97ef0680f1faf5d5d0cfe497922028e40e61ff446812c37ffec0307d` | 相同 |
| `a17-20261225-1921-t1057/logs/diff_verify.log` | 102,348,959 | 102,347,482 | `ac82cc8bb776795ab1c0eeec0452d917032f3d0c78ac2f354cfa8ad3098c5e1b` | 相同 |
| `a17-downgrade-20261225-200326/downgrade_wipe/logs/verify.stdout` | 96,316,004 | 96,314,527 | `3b885c1e87781ceec4f908557cacb8b9039fbb8039f072ed33c1c4f47ac05eeb` | 相同 |
| `a17-downgrade-20261225-200326/downgrade_keep/logs/verify.stdout` | 96,315,977 | 96,314,500 | `e9010eb30c83915ee8d6cbd2c7a52d700f08745dc2ccae95cbff72fe53b8922b` | 相同 |

四份日志逐行显示 `Use SHA-256: True`，随后给出上面的 `Digest:` 行，并有原始成功
markers `Whole package signature VERIFIED`、`Payload signatures VERIFIED` 与记录 rc 0。
为确认对象，本轮对每个归档只读执行 `head -c <Signed data length> <archive> | sha256sum`
（cwd `/work/work1/xiaowei`，`set -o pipefail`），四个首段字节区的 SHA-256 均精确等于
对应 `Digest:`，全部 rc 0。故该 64-hex `Digest:` 已确认是归档开头 `Signed data length`
字节区的 SHA-256 / signed-data digest，并非 X.509 或 SPKI 摘要；现有
`signed_data_sha256_digest` / `signed_data_sha256` 字段命名准确，不得用其值替代证书
指纹或 SPKI。

## 4. 写入范围、遗留与交付钉点

- 本地只改当前 worktree 的文本：新增本 erratum，并在
  `docs/profiles/a17_t1057_verified.md` 保留原文、追加可见 Erratum 段。
  `docs/profiles/a17_t1057_verified.json`、`docs/profiles/a17_ota_signature_verification_contract.json`
  及其他证据/契约未改；同提交的小型交付钉点见
  `docs/evidence/2026-12-25-a17-profile-hash-erratum.manifest.json`，它记录上述文件的
  最终字节/SHA-256/Git blob。无密钥、私钥、口令、证书正文或二进制提交。
- 226 仅经 Orca environment 226 新建并关闭只读终端；命令只向终端 stdout 输出，没有创建
  审计临时目录或其他远端文件，也没有需清理的远端写入。未触碰旧 A16/A17 job、SPRD 源树、
  OTAtools、共享缓存、已部署 Python runtime、系统目录或网络。
- 未重放 `check_ota_package_signature`：保留日志已给出真实历史 `Digest:`，且本轮只读字节
  复算和公开证书 OpenSSL 复算已独立确认算法、对象与指纹。
- 本轮结论不存在未解决的指纹数值冲突；解决的是“旧值为 40-hex SHA-1”的审计前提冲突。
  旧 profile JSON Git blob 仍为 `1eb38cf…3dddef` / 41,548 bytes / SHA-256 `5929…7193`，
  可用于 M1/ota-cli-eng 钉住；原自报 `42,400 / e815…26eb` 只对应 Windows CRLF 检出字节。
