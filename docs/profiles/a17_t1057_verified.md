# A17 T1057 verified profile 交接说明

交接 JSON：docs/profiles/a17_t1057_verified.json（21,307 bytes，SHA-256
794f4f863fa773e98edcc5800c54726591d0a8b73e669f7b542870dd13169a21）。
其中 verified=true 的实测范围只包括 2026-12-25 在已确认 Orca environment 226
（androidserver）上，对非 test 样本 V02 真实生成并验证的 full，以及对
V01_20261126 → V02_20261205 真实生成并验证的 upgrade_delta。降级（wipe/keep）、
刷机、清数据、真机安装验收均为 unverified/false，且没有执行。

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
- full/upgrade_delta 固定公开 argv 形状与 M1 v1 planner 一致，且本次实测不含 -d/-o/-w
  等降级或清数据开关。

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

A17 真正已验证可变的部分只有 full 和 upgrade_delta。downgrade_wipe、
downgrade_keep、device_flash_or_install 均明确标 verified=false、executed=false；不要用
本次成功推导降级或真机可用性。
