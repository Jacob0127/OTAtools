# A16_kubi verified profile 交接说明

交接 JSON：docs/profiles/a16_kubi_verified.json（22,387 bytes，SHA-256
b6b37762d68407b3a14df079311ef77e50cd7ddb60da041622169dd0565ad5b0）。
其中 verified=true 只指 2026-12-25 在已确认 226 上真实跑过的 A16_kubi
整包、V03→V04 升级差分、ZIP/元数据检查和独立签名验证；不包含 A17、降级、刷机或真机验收。

## 给 ota-cli-eng 的 M1 填法

已只读检查 origin/work/ota-m1-cli commit
1631295ce924dfb5b27209daa5c51f2f2ba4f5a6 的
schemas/profile.schema.v1.json、profile.py、preflight.py、planner.py、
models.py、cli.py 与 README。JSON 是脱敏的 verified-fact handoff；
它不是可直接传给 M1 v1 load_profile 的严格 profile。M1 v1 拒绝未知字段，而
本交接为保留真实范围与未核实项采用自描述结构。请消费 profile_facts、
source_and_lunch、toolchain、inputs、operations、outputs 与
m1_contract_review.field_mapping，不要伪造一个 verified=true 的占位 M1 profile。

可直接对齐的值：profile_id=a16-kubi-t817、platform=sprd、
android_major=16、soc=sharkl5pro、split lunch=ums512_1h10_Natv_k515-userdebug-gms、
tools_dir=/work/work1/xiaowei/OTAtools/A16_otatools_kubi、可执行文件模板
{tools_dir}/build/make/tools/releasetools/ota_from_pac_files 及其 SHA-256、
key_prefix=releasekey、supported_operations=[full, upgrade_delta]。
M1 的 full/upgrade_delta 固定 -p/-k/-t 与 -b/-t 参数形状和真实公开 CLI 调用一致。

M1 v1 尚不能如实表达的阻塞点：

1. 实际使用的是展开目录，没有已核实的 A16 普通 tools_archive 文件；不能拿 A17
   的 split_build_otatools.zip 冒充。
2. 成功命令的 cwd 是作业内只读工具副本，位于 out/ 之外，并已按原授权清理。
   M1 v1 只允许 {out_dir} 且要求 cwd 位于 out_dir 内。
3. 未核实 M1 sys_dir、整数 jobs、min_free_bytes；JSON 保持 null/unverified。
4. 保留的 A16 作业目录是证据，不得成为后续可覆盖的 out_dir。
5. 若在 226 上执行，M1 本地 Python 进程需要看到同一 POSIX 文件系统；Windows 侧
   预检不能直接把 /work/... 当成本机可访问路径。

建议 M1/M2 为 A16 增加版本化的工具链/执行契约，或在新授权作业内实现“创建新 job →
只读工具副本 → 仅重定向工具内部临时目录的 mktemp 包装器 → 调用包装脚本”。A17 应单列
verified=false/unverified profile，直到真实授权闭环完成。
