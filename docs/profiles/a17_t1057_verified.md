# A17 T1057 verified profile 交接说明

交接 JSON：docs/profiles/a17_t1057_verified.json（42,400 bytes，SHA-256
e815df8710978d79ed442fdbe2772e89087a97594bd502d8a81c8b8c187b26eb）。
> **Erratum（2026-12-25）**：上方 `42,400 bytes / e815…26eb` 是 Windows 工作树按
> `core.autocrlf=true` 检出为 852 个 CRLF 后的磁盘原字节；规范化 Git blob 为
> `41,548 bytes / 5929894132e02a8fb44025e5e393bfb6af92b1b884033cce0d3bceb499e87193`，
> 且 `c884a7d` 与 `492ddf1` 指向同一 blob `1eb38cf06564c6105cb621a640c7e673da3dddef`。
> 原句保留；复核命令、证书指纹命名冲突与 verifier `Digest:` 证据见
> `docs/evidence/2026-12-25-a17-profile-hash-erratum.md`。
verified_scope / supported_operations 为 full、upgrade_delta、downgrade_wipe、downgrade_keep：
前两项保留 2026-12-25 在已确认 Orca environment 226（androidserver）上的历史真实验证事实；
后两项是本轮 fresh job 对 V02_20261205 → V01_20261126 的实测产物：ZIP/AB/签名/方向均通过，
并分别由实际 metadata 的 ota-downgrade=yes+ota-wipe=yes 与 ota-downgrade=yes+无 ota-wipe
证明 wipe/keep 语义。刷机、安装、设备端实际 wipe/keep 行为与设备验收仍为 unverified，且没有执行。

## 可直接交给 M1/M2 的事实

- profile_id=a17-t1057，platform=sprd，Android release=17，SDK=37。
- platform_soc=sharkl5pro，chip/board=ums512；target_product=T1057，model=iPlay80，
  brand=ALLDOCUBE。项目配置身份 j53_d3ef_t610_hd_800_1280_kubi_t1057，项目配置
  build_variant=userdebug。
- 本次选中非 test PAC 的实际 build.prop 与 flavor：Android 17 / SDK 37、
  ussi_arm64_full_64only-user、ro.build.type=user、ro.build.tags=release-keys。
  项目配置 userdebug 与对外 PAC user 的差异是已实测保留风险，不应当猜成同一变体。
- split lunch 元数据为 ums512_full_64only_k618-rr-userdebug-gms，来源仅为已有 jzhk
  配置/split 日志证据；sourced=false，未执行 source envsetup、lunch、make 或 clean。
- 项目根 /work/work1/xiaowei/4_sprd17；实际运行只读 PAC 与预构建 OTAtools。
- tools_dir=/work/work1/xiaowei/OTAtools/A17_otatools；真实主入口
  {tools_dir}/build/make/tools/releasetools/ota_from_pac_files，SHA-256
  cc775e37c07c57f9f33bb5dced6a43b10ff8ee7e5bdb23d8fbbc440d698f53ca。
- 真实执行过的 supporting tool 指纹见 JSON：target_files_from_pac、
  ota_from_target_files、add_img_to_target_files、avbtool 均来自原展开目录，并在 job
  只读副本上核对；独立验证器 check_ota_package_signature 的 SHA-256 为
  91a3b81abfe2702d9a938613d833fdbb7caadcaf4b3b0c039653e1d391b8d893。
- 历史 full/upgrade_delta 固定公开 argv 形状与 M1 v1 planner 一致，当时不含 -d/-o/-w 等降级或
  清数据开关。本轮两类降级另按架构师精确 argv 实测：-d 只映射 --downgrade，-o 只映射
  --override_timestamp，两类均不含额外的 -w/-r/-s/-x；原 full/upgrade 证据没有改写。

## 本次真实 job 与输出

job ID：a17-20261225-1921-t1057。绝对根目录
/work/work1/xiaowei/ota_jobs/a17-20261225-1921-t1057/。创建前确认不存在，创建后为
700；只新写这个作业根。out_dir 是本次不可变的证据输出目录，不是可再次覆盖的未来写目标。

| 操作 | 输出 | bytes | SHA-256 | 耗时 | 签名验证 |
| --- | --- | ---: | --- | ---: | --- |
| full | full_T1057_V02_20261205.zip | 4,032,995,401 | adc07c3a8ee44354333934133598caa8bc285a855520b2abf98614a11c6c9965 | 233.86 s | whole package VERIFIED；payload VERIFIED |
| upgrade_delta | diff_T1057_V01toV02.zip | 102,348,959 | 1fa7b66e1a2f5f2958a42ebf0f213cc106fb286118d48e0f5fa8f23deefca2b7 | 251.53 s | whole package VERIFIED；payload VERIFIED |

两个输出均 mode 600、ZIP CRC/unzip -tq rc 0、6 个标准 AB OTA entries。full 的 post-build
为 ALLDOCUBE/iPlay80/T1057:17/CP2A.260605.016/20261205:user/release-keys；
diff 的 pre-build 为 .../20261126:user/release-keys，post-build 为 .../20261205:user/release-keys。
payload_properties.txt 均含 FILE_HASH、FILE_SIZE、METADATA_HASH、METADATA_SIZE。独立
签名验证的 signed-data SHA-256 digest：full 为
44f8d1ea97ef0680f1faf5d5d0cfe497922028e40e61ff446812c37ffec0307d；diff 为
ac82cc8bb776795ab1c0eeec0452d917032f3d0c78ac2f354cfa8ad3098c5e1b。两者输出内
otacert 的公开证书 SHA-256 指纹均为
0E:C6:34:D0:5B:04:AC:10:3E:1B:7B:13:51:3C:49:49:40:8F:4B:2F:B6:69:A1:29:7A:8F:F9:0B:10:84:E6:14。

输入 V01/V02 的公开证书也均为上述指纹。项目 releasekey.pk8 派生公钥与证书公钥程序化
比较 PASS；OTAtools/release_T1057 与项目 apk_key 两组候选具有同一公钥。公开 SPKI
SHA-256 为 cdc3a3fa84e8f8b559dc2ea66bccc2c7855ef3e922cf1f29d528dae94f52b5af。
正式构建使用 job 私有 key_overlay（目录 700、key 文件 600），运行后 overlay 已删除；
最终整个 job 中 *.pk8、*.pem、*.key、*.jks 及 *releasekey* 命名文件计数为 0，原始只读
key 输入仍在。

## 2026-12-25 20:41–20:52 追加 downgrade_wipe/keep 真实验证

fresh job：a17-downgrade-20261225-200326，绝对根
/work/work1/xiaowei/ota_jobs/a17-downgrade-20261225-200326/；两个独立子目录为
downgrade_wipe/ 与 downgrade_keep/，各有独立 logs、out、manifests。job 创建为 700，所有本轮
写入只在新 job 内；旧 A17 1921 job 与 A16 1820 job 只读，清理前后完整 inventory SHA-256 完全一致。

门禁重新从实际解码 target ZIP 核对非 test V02/V01：SYSTEM build.prop SHA 与上一证据相同，
均为 T1057 / Android 17 / SDK 37 / user / release-keys / ussi_arm64_full_64only-user /
ro.board.platform=ums512；V02 incremental=20261205/date=1796465228 晚于 V01
20261126/1795598396。两 PAC 内嵌公开证书与项目/OTAtools release key 的 programmatic pair
和公开 fingerprint 均 PASS，无猜测 key 归属。源码/help 与历史成功工具 help 说明 -d → --downgrade、
-o → --override_timestamp；实测产物验证了该语义。

| 操作 | 固定标志 | 独立输出 | bytes | SHA-256 | 构建/签名验证 | 实际语义字段 |
| --- | --- | --- | ---: | --- | --- | --- |
| downgrade_wipe | -d | downgrade_wipe/out/downgrade_wipe_T1057_V02toV01.zip | 96,316,004 | a4ce8952952fa84c1da8e96ed7c7bdffaa470a92606e44edfaa982a9d010f5b0 | rc0 / 275.37 s；VERIFIED+VERIFIED / 1.12 s | ota-downgrade=yes、ota-wipe=yes；properties POWERWASH=1 |
| downgrade_keep | -o | downgrade_keep/out/downgrade_keep_T1057_V02toV01.zip | 96,315,977 | c2f7a9579b9eeb9b9fa2d9c2ac6d040ff9fa9976d18043406887b8bdefde3523 | rc0 / 278.07 s；VERIFIED+VERIFIED / 1.12 s | ota-downgrade=yes、ota-wipe 字段不存在；无 POWERWASH |

两输出均 mode 600、清理前后 SHA 一致、unzip -tq rc0、恰好 6 个标准 AB OTA entries、payload.bin
magic CrAU/version2/stored、metadata signature 267 bytes；metadata pre-build V02 → post-build V01，
SDK37，security patch 2026-11-05。共同 payload manifest SHA-256
cb98c4ed3ab13d524399247c19f20e0590ff0b8513776eda6e4f7defac7074a9，而 META-INF/com/android/metadata.pb
分别为 2208/2206 bytes，cert fingerprint 均为
0E:C6:34:D0:5B:04:AC:10:3E:1B:7B:13:51:3C:49:49:40:8F:4B:2F:B6:69:A1:29:7A:8F:F9:0B:10:84:E6:14。
独立 verifier signed-data digest：wipe 3b885c1e87781ceec4f908557cacb8b9039fbb8039f072ed33c1c4f47ac05eeb；
keep e9010eb30c83915ee8d6cbd2c7a52d700f08745dc2ccae95cbff72fe53b8922b。

最终清理：key_overlay、job 内工具副本、verifier、bin/tmp/home/cache、staging targets 已删除；
*.pk8/*.pem/*.key/*.jks 与 *releasekey* 命名文件计数 0，私有 key marker 日志命中 0；原始只读
key/PAC 输入与源工具仍在且 hash/mode/size 未变。保留两输出、独立脱敏日志/argv/cwd/耗时/manifest；
汇总 manifest 为 job/manifests/a17-downgrade-result.json（42,238 bytes、SHA-256
8826fc075da44c842bd80a22022b0a26d6a0457ddc9cc6d8d4a7901b47b60be5）。完整证据见
docs/evidence/2026-12-25-a17-t1057-downgrade.md。

## M1 映射与不可伪造的 null/unverified

JSON 不是可直接交给 strict M1 v1 load_profile 的窄 schema，而是与 A16 同样自描述的
verified-fact handoff。M1 无法如实表达或本次未核实的字段保持 null/unverified：

1. tools_archive=null/unverified。实际使用已展开的预构建 A17 OTAtools，没有普通
   tools_archive 可用于生成链路。
2. toolchain.cwd 指向本次 job 内工具副本，位于 out_dir 兄弟目录，按边界在成功后删除；
   不符合 M1 v1 只允许 {out_dir} 占位的约束。
3. sys_dir=null/unverified，jobs=null/unverified，min_free_bytes=null/unverified；
   delta_generator 的独立二进制哈希也保持 null（虽由真实 runs 执行，但未在清理前单列哈希）。
4. 保留的 job/out 是证据，不是未来写目标。后续执行必须新建获授权的 a17 job，重新建立
   isolated tool copy、mktemp wrapper、job-private HOME/TMPDIR/cache 与短期 key overlay。
5. 路径位于已确认 226 的 POSIX 文件系统；M1 本地 preflight 需要匹配的 POSIX 执行上下文。

A17 当前已验证支持的操作是 full、upgrade_delta、downgrade_wipe、downgrade_keep。
downgrade 两项在生成、结构、签名、方向与实际 metadata wipe/keep 语义上 verified/supported=true；
device_flash_or_install 与设备端实际行为仍 verified=false/unverified，不要由产物成功推导真机可用性。

M3 只读补充见 docs/evidence/2026-12-25-m3-signature-verifier-and-python-inventory.md 与
docs/profiles/a17_ota_signature_verification_contract.json：其中记录固定 verifier argv、精确成功
markers、历史 A16/A17 日志哈希、Python 3.6.9（定向未发现 3.11+）与核心工具版本/哈希。
