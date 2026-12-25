# 2026-12-25 签名验证契约与 226 Python/工具只读盘点

机器可读配置建议：docs/profiles/a17_ota_signature_verification_contract.json。
本文和该 JSON 只含公开路径、公开证书指纹、文件哈希与版本事实，不含私钥内容、口令或完整环境。

## 1. 结论与证据分级

- **历史 M0 实测成功证据**：A16/A17 的四份历史验证日志都由 check_ota_package_signature 对真实生成包完成整包与 payload 签名验证，rc 0，日志含 Whole package signature VERIFIED 与 Payload signatures VERIFIED。这属于此前已经完成、本次只读复核的 M0 成功事实。
- **本轮实际只读复测事实**：本轮在上述已确认的 Orca environment 226（androidserver / Linux）只读重读了 A16/A17 日志，并从仍只读的 A17 split_build_otatools.zip 仅解出 bin/check_ota_package_signature 到本次授权 job 的 verifier/。实际字节数 24,719,502、SHA-256 91a3b81abfe2702d9a938613d833fdbb7caadcaf4b3b0c039653e1d391b8d893；实测为 ELF 64-bit x86-64 dynamically linked stripped，ldd rc 0、缺失库 0，--help rc 0。同时完成定向 Python 与工具/二进制盘点。本轮没有安装、下载、修改系统或共享缓存。
- **需负责人另行批准的新增动作**：当前定向候选集中没有 Python 3.11+。如下载并部署已验证的 standalone Python 3.11+，必须另批网络/下载、新隔离目录与部署执行；本轮只列选项，没有做这些动作。
- **仍未核实**：A16 raw verifier logs/manifest 未保存 cwd/env；A17 旧证据叙述记录了 cwd 为 job 根、HOME/TMP/path 在 job 内，但 raw logs 未保存逐变量值。也没有对 226 整个文件系统证明不存在 Python 3.11+，本次只检查了定向候选。

## 2. 固定签名验证命令契约

实际历史验证器是从 A17 项目现成 artifact
{readonly_a17_project_root}/VND/out_merge/android_others_artifacts/ussi_arm64_full_64only-unisoc_release-userdebug-gms/split_build_otatools.zip
中的 bin/check_ota_package_signature 解出的独立可执行文件；它不是生成器，不替代 ota_from_pac_files、ota_from_target_files 或 delta_generator。本轮只读重算该 artifact：mode 664、744,032,684 bytes、SHA-256 fcab5332714fa8aa51d8b731d55a04469ee738bb268594bc03152066d5540c1d；只向本次授权 job 解出了这一项；该 job 最终清理后验证器副本已删除，仅保留脱敏日志与哈希事实。

固定 argv 顺序（没有选项前置；--help 只用于只读探测）：

    {job_root}/verifier/check_ota_package_signature  {public_certificate_path}  {ota_archive_path}

历史实际使用的路径形状如下；证书模板化是为了不把完整历史环境机械复用，也不输出任何私钥值：

| 历史 run | 固定 argv（archive/public certificate 按真实记录模板化） | 证书路径类别 |
| --- | --- | --- |
| A17 full | {a17_job}/verifier/check_ota_package_signature {a17_job}/key_overlay/releasekey.x509.pem {a17_job}/out/full_T1057_V02_20261205.zip | job 私有 overlay 的公开 x509.pem |
| A17 V01→V02 delta | {a17_job}/verifier/check_ota_package_signature {a17_job}/key_overlay/releasekey.x509.pem {a17_job}/out/diff_T1057_V01toV02.zip | 同上 |
| A16 full | {a16_job}/verifier/check_ota_package_signature {readonly_a16_project}/SYS/vendor/sprd/release/apk_key/releasekey.x509.pem {a16_job}/out/full_T817_V04_20261201.zip | 只读项目公开 x509.pem；日志 Certificate: 行可证 |
| A16 V03→V04 delta | {a16_job}/verifier/check_ota_package_signature {readonly_a16_project}/SYS/vendor/sprd/release/apk_key/releasekey.x509.pem {a16_job}/out/diff_T817_V03toV04.zip | 同上 |

A17 历史证据明确记录了第一行命令形状，raw 日志中的 Package:/Certificate: 行与 verifier --help 的 usage: check_ota_package_signature [-h] certificate package 一致。A16 历史只保留日志与 manifest、没有单独 argv 文件；其两行 Certificate: 与输出 Package: 路径及相同验证器 SHA-256 支持上述位置参数形状，但应标为“由历史证据重建的 argv”，不是新解出的 A16 未保留 argv 文件。

建议未来 run 固定：

- cwd：{fresh_job_root}。
- env：HOME={fresh_job_root}/home、TMPDIR={fresh_job_root}/tmp、TEMP={fresh_job_root}/tmp、TMP={fresh_job_root}/tmp、XDG_CACHE_HOME={fresh_job_root}/cache、PYTHONDONTWRITEBYTECODE=1，并把 {fresh_tools_copy}/out/host/linux-x86/bin 前置于 PATH。最后一项是历史上 A17 full 首次验证在整包验证后找 delta_generator 失败、补 job-local bin 前缀后 rc 0 的原因。
- 不运行 env/printenv、不 set -x，只把 argv（key 值不出现）、开始/结束、rc、耗时和 stdout/stderr 日志写到 job。

成功必须同时满足：进程 rc 0；日志逐行匹配 ^Whole package signature VERIFIED$ 与 ^Payload signatures VERIFIED$。可选提取 ^Digest: ([0-9a-f]{64})$ 作为 signed-data SHA-256 digest。A16 日志尾部还记录 VERIFY_RC=0，A17 则把 rc 另存 .rc 文件；契约不能只靠这一行判断成功。

## 3. 历史成功日志复核

本轮只读 sha256sum 了 A16/A17 四份 raw 成功日志；下表全部为历史 M0 实测成功事实，不是本轮重新生成或重新签名的包：

| 历史输出 | rc / 耗时 | 日志 SHA-256 | signed-data digest | 精确成功行 |
| --- | --- | --- | --- | --- |
| A16 full full_T817_V04_20261201.zip | 0 / 27.81 s | 7e6f5f6d289c6ac7796790b9e4c692396957a1ccc4b095ef01257ecb065623f4 | 788844b6392c608fa33064698696f972a2365889b07f3a9732e44b81e41c3650 | Whole package signature VERIFIED；Payload signatures VERIFIED；VERIFY_RC=0 |
| A16 delta diff_T817_V03toV04.zip | 0 / 1.03 s | 1c941da34ace2a9ae5727efe55b09bcc92646e5480118f879cdc647eb5640edc | b5eec6c16612009625197a7023fbec7a76ec507f9fc6f5b6b4d16a062b039519 | 同上 |
| A17 full full_T1057_V02_20261205.zip | 0 / 33.14 s | 46571a5a831c313c427b293025f64db03680a6c0769d0d7814b8ad1129f4cfab | 44f8d1ea97ef0680f1faf5d5d0cfe497922028e40e61ff446812c37ffec0307d | Whole package signature VERIFIED；Payload signatures VERIFIED（rc 在 .rc） |
| A17 delta diff_T1057_V01toV02.zip | 0 / 1.33 s | f680025da7cb524de82a32210db63ab0dfdd1a2b98486e994cf4f535cfb3e6ac | ac82cc8bb776795ab1c0eeec0452d917032f3d0c78ac2f354cfa8ad3098c5e1b | 同上 |

同一只读复核还重读 A17 verifier_help.txt 和 full_verify_attempt1_path_missing.log：后者证明没有 job-local out bin 前缀时整包已验证但后续找 delta_generator 失败，故不能把该尝试当成功。两条 raw 文件的 SHA-256 分别为 14fce3319b9658ba5f7fe979149bce207aafcb513b6f3f43b77ead671f95c70a 和 70cad8f170ac3ece554ad4a37a466fa7620f3afe2f665204eb987bdf733e269a。

A16/A17 复用契约：两者使用同一个只读 artifact 内的同一 SHA-256 验证器，且它只做验证。复用时应为每次新授权 job 重新解出到该 job 私有目录、选择当前 job 的真实输出、保留脱敏 stdout/stderr、rc 与耗时，随后清理私有验证器副本和 key overlay；不得复用或覆写旧 job 证据目录，不得把 24 MB ELF、744 MB artifact、PAC、OTAtools 或包二进制提交 Git。

## 4. embedded otacert 与公开指纹检查

历史 A16/A17 输出均使用标准 A/B OTA 的 ZIP entry META-INF/com/android/otacert 保存公开证书。只读提取/指纹命令模板：

    unzip -p {ota_archive} META-INF/com/android/otacert | openssl x509 -noout -fingerprint -sha256

只记录公开 SHA-256 fingerprint 并与输入/项目公开 release certificate 比较，不输出私钥、口令或密钥文件字节。历史 A17 指纹为 0E:C6:34:D0:5B:04:AC:10:3E:1B:7B:13:51:3C:49:49:40:8F:4B:2F:B6:69:A1:29:7A:8F:F9:0B:10:84:E6:14，A16 为 C8:BE:8F:C1:C5:E1:50:3F:CD:28:30:6D:21:F7:F1:FF:6E:4A:E4:F2:7B:35:AF:2D:09:8F:B0:CB:E8:70:D0:25。本轮根据历史证据只读复核了这些公开指纹；实际新降级包上的指纹检查见本轮降级证据文档。

## 5. 226 Python 只读盘点与获批选项

精确只读命令（输出只重定向到本次授权 job 的 preflight/m3_readonly_inventory.txt；未写其他目录）：

    command -v python3 python3.11 python3.12 python3.13 conda uv
    ls -l /usr/bin/python3* /usr/local/bin/python3*
    test -e <explicit conda/venv/portable candidate path>; stat ...; <candidate> --version
    ls -l /work/work1/xiaowei/OTAtools/A17_otatools/out/host/linux-x86/bin/python3*
    python3 --version
    python3 -c 'import sys; print(sys.executable); print(sys.version); print(sys.version_info...)'

实测：command -v python3 rc 0，指向 /usr/bin/python3 -> python3.6，版本 3.6.9，解析目标 /usr/bin/python3.6，SHA-256 5e0c61520f859fea220cbe491c687b7a41f380050a5bcfd78b5917bcec921814。python3.11/3.12/3.13、conda、uv 的 command -v 均 rc 1；/usr/bin/python3* 只有 3.6/3.6m，/usr/local/bin/python3* glob rc 2（无匹配）；下列显式候选均不存在：/opt/{conda,miniconda3,anaconda3}/bin/python3、/usr/local/conda/bin/python3、/home/csandroid226/{miniconda3,anaconda3}/bin/python3、/work/work1/xiaowei/{conda,miniconda3,.conda,venv,.venv,env,portable_python,python,tools/python3.11}/bin/python3 以及 A17 out bin 的 python3*。这是定向事实，不是全盘不存在证明。

可行选项（均需负责人另行批准，本轮未执行）：

1. 在 /work/work1/xiaowei 下另批新的隔离目录或未来 fresh job，部署经过来源/哈希核验的 standalone Python 3.11+；下载/网络访问、新目录和部署本身均另需批准，并由获批准者在 226 上执行。不得写系统或共享缓存。
2. 由环境负责人提供已托管的 Python 3.11+；当前 worker 不安装、不下载、不改 OS。
3. 若最终消费者的代码实际不依赖 3.11+ 语法/API，可在批准前保持 Python 3.6.9 兼容；这不满足严格的“必须 3.11+”要求。

## 6. 系统工具与核心 OTATools 只读盘点

定向 command -v、stat、--version/-v、file -b 与 sha256sum 的逐项 rc 已写入本次 job 的 preflight/m3_readonly_inventory.txt。核心实测：

| 工具/二进制 | 路径类别 | mode / bytes / 类型 | 版本或 SHA-256 |
| --- | --- | --- | --- |
| OpenSSL | /usr/bin/openssl | 755 / 723,944 / regular | OpenSSL 1.1.1 11 Sep 2018 |
| mktemp | /bin/mktemp | 755 / 43,192 / regular | GNU coreutils 8.28 |
| unzip | /usr/bin/unzip | 755 / 178,312 / regular | UnZip 6.00 |
| zip | /usr/bin/zip | 755 / 216,256 / regular | Zip 3.0 |
| java / javac | /usr/bin/java, /usr/bin/javac | symlink | OpenJDK / javac 1.8.0_362 |
| bash / perl | /bin/bash, /usr/bin/perl | 755 / regular | bash 4.4.20(1)-release；perl 5.26.1 |
| file / ldd | /usr/bin/file, /usr/bin/ldd | regular | file-5.32；Ubuntu GLIBC 2.27-3ubuntu1.5 |
| ota_from_pac_files | A17 tool root build/make/tools/releasetools/ | 755 / 8,730 / Bash script | cc775e37c07c57f9f33bb5dced6a43b10ff8ee7e5bdb23d8fbbc440d698f53ca |
| target_files_from_pac | 同 releasetools/ | 755 / 37,778 / Python script | d43d09b5e92f83d8e7a367df2144d2b4447b9d0122c2d59a698d0c49ed5901cc |
| ota_from_target_files | A17 tool root out/host/linux-x86/bin/ | 755 / 25,155,452 / ELF64 stripped | 142ec52db431f9f13f1eabd4277acf6c5d0156553ea92b5e1d67b6edfa888ab8 |
| add_img_to_target_files | 同上 | 755 / 25,197,009 / ELF64 stripped | 7c08bb01289c3bfc385d816ea669db3f3ae9f17ed2d0b9b63be7989d6587dbc7 |
| avbtool | 同上 | 755 / 22,921,531 / ELF64 stripped | e32e02591c36e4c2871578c3f57f377766b1366f84e6197b4cfb7f34c63fa6d5 |
| delta_generator | 同上 | 755 / 14,403,456 / ELF64 with debug_info | 57795eada654ef666792842b123f4223a5c47a69ca969457ff56542c8df83708 |
| signapk.jar | out/host/linux-x86/framework/ | 755 / 3,406,406 / JAR | 8a7b18420178ca25fa50ddda72a7866999ca1d26f8b3191667f33f1bf8ad1913 |
| check_ota_package_signature | 当前 job verifier/ 中的只读 artifact 解出副本 | 700 / 24,719,502 / ELF64 stripped | 91a3b81abfe2702d9a938613d833fdbb7caadcaf4b3b0c039653e1d391b8d893 |

当前 job 内临时工具副本与只读源对 ota_from_pac_files、target_files_from_pac、ota_from_target_files、add_img_to_target_files、avbtool 的哈希均 MATCH；另查 delta_generator 源与 job 副本同为上述 SHA-256。job 副本最终删除，不成为共享缓存或新复用根。

## 7. 边界与未核实项

本轮只经 Orca --environment 226，未访问其他主机、未裸 SSH、未网络探测；未安装/下载/修改系统或共享缓存。只读盘点写入仅落在当前新 job；原 A16/A17 job、源项目、OTAtools、PAC、key 输入均未写。未核实项包括：历史 A16/A17 verifier 调用的完整 raw cwd/env 未保留；Python 3.11+ 只做了定向候选检查；未做任何刷机、安装、设备验收或 AVB 设备信任链验证；任何 3.11+ 下载/部署或新目录都仍需负责人另批。
