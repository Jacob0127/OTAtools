# M3 v6 -02：A17 真实 AB OTA 六成员布局证据摘录

本文件是 ota-release-tools-lead 与架构师转交的 M3 -02 只读脱敏证据摘录，供 v7 修复
RealOtaValidator 成员路径使用。ota-cli-eng 未访问 226，也未读取真实 key、SPRD 源树
或旧作业目录；本文件不复制 verifier 日志原文或任何密钥内容。

## 来源与执行事实

- M3 根：/work/work1/xiaowei/ota_jobs/m3-e2e-20261225-02（旧 -01 完整保留，不复用）。
- 执行环境：226 Linux 上负责人批准的 Python 3.11.18 runtime；v6 纯源码只读投送。
- Linux 全套 unittest：rc=0，Ran 190 tests in 5.303s，failures/errors/skip=0；包含
  v6 只读清理与 POSIX symlink/FIFO 回归实际通过。
- 第一个正式 package run 为 A17 full（job m3-full，生成进程 returncode=0，wrapper
  耗时 296.971600s，job duration_ms=267853）。
- staged archive：4,032,995,401 bytes，SHA-256
  adc07c3a8ee44354333934133598caa8bc285a855520b2abf98614a11c6c9965，与 M0 full
  参考哈希一致。
- v6 validator 在结构阶段返回 rc=11/ARTIFACT_VALIDATION_FAILED；真实归档生成本身
  成功，后续 upgrade/downgrade/keep 与独立 verifier 按失败即停门禁未运行。

## 真实 A17 六成员

对保留输出只读核对的真实成员恰为：

1. META-INF/com/android/metadata
2. META-INF/com/android/metadata.pb
3. META-INF/com/android/otacert
4. care_map.pb
5. payload.bin
6. payload_properties.txt

v6 错误地把第二项写成顶层 metadata.pb，合成 fixture 也使用顶层路径，导致真实包被
假阴性拒绝为 OTA_REQUIRED_MEMBER_MISSING（missing metadata.pb）。真实 A17 文本
metadata 仍位于 META-INF/com/android/metadata，二进制 protobuf 成员位于
META-INF/com/android/metadata.pb；顶层 metadata.pb 不能替代任一真实成员。

## 脱敏证据钉点

- 结构失败分析：
  /work/work1/xiaowei/ota_jobs/m3-e2e-20261225-02/evidence/full-failure-analysis.json，
  8,840 bytes，SHA-256
  7231082390b68e4d117e6b31a74bbbe4a7c8b8a8714a45c72fa950023c72cac9。
- 产品 validation evidence：
  /work/work1/xiaowei/ota_jobs/m3-e2e-20261225-02/jobs/m3-full/evidence/real-ota-validation.json，
  SHA-256
  a9da2d78ee5e7efb9deeb422ed0914e72e03e350728a3dd83ecc9f509c411bb8。
  其中 structure_valid=false、signature_verified=false、real_ota_validated=false；
  唯一结构失败为 archive.ab_members / OTA_REQUIRED_MEMBER_MISSING，签名状态为
  skipped_structure_invalid。
- 外部 human log、stdout JSON、job logs 与旧 -02 证据保持原位只读；本分支不修改、
  不复用、不覆盖。

v7 仅据此修复成员常量、读取路径、合成 fixture 与回归；v7 的真实 Linux/四类 E2E
仍需负责人与架构师分配全新 M3_ROOT 后由 lead 执行，本文件不表示 v7 已实跑。
