# tools-runtime 执行机制尖刺

独立、零外部依赖的 Python 标准库实现，全部文件位于 `spikes/tools-runtime/`。只负责执行机制：工具注册、权限声明、严格参数校验、同步/异步调用回执、超时/取消、幂等去重、插件生命周期、声明式 Manifest 受控加载、宿主可选的异步任务授权与资源治理、显式启用的本地 SQLite 持久占用与只读回执查询（schema v2 在原子认领时记录最小受管归属标记）、可选的按需分级留存/槽位墓碑/持久化缓存淘汰与紧凑采集记账、显式启用的终态历史持久化冷层与 SQLite 页/字节容量治理（阶段十）、可靠历史路径原子容量预留/跨进程认领与崩溃恢复（阶段十一默认 v1 兼容、`reliable_history=True` 启用 schema v2）、阶段十二可靠路径性能优化与宿主侧显式双库对账恢复（默认只读预览/显式安全修复、无 Core/IPC 修复面）、阶段十三持久域绑定与写锁内核验、阶段十四双库活动绑定缓存只读校验优化与独立性能/内存诊断 CLI（每次操作仍真实读取 schema/绑定行，失败单次闭合不重试、完整文件签名+SQLite data_version 缓存校验、流式样本与采集器归因）、可选的受信本地 Python 插件独立子进程执行后端（进程级故障隔离与强制终止），以及 T 系列实验性的进程内 JSON v1 适配器、只读工具目录、本地跨进程合成 Core 工具调用契约/Unix socket IPC 适配器与可重复的稳定性/故障验收 CLI（P4，不在快速 unittest 中运行）。不决定何时或是否使用工具，也不接入现有产品。默认 `ToolRuntime()` 仍是纯内存实现，不触碰磁盘；子进程后端仅在宿主显式创建 `ProcessExecutor` 并绑定 handler 时启用；本地 IPC 仅在宿主显式创建 `LocalCoreService` 并启动时监听隔离目录下的私有 Unix socket。

## 运行与测试

在仓库根目录执行：

```bash
PYTHONDONTWRITEBYTECODE=1 python3 spikes/tools-runtime/example.py
PYTHONDONTWRITEBYTECODE=1 python3 spikes/tools-runtime/durable_example.py
PYTHONDONTWRITEBYTECODE=1 python3 spikes/tools-runtime/interface_example.py
PYTHONDONTWRITEBYTECODE=1 python3 spikes/tools-runtime/p0_example.py
PYTHONDONTWRITEBYTECODE=1 python3 spikes/tools-runtime/p1_example.py
PYTHONDONTWRITEBYTECODE=1 python3 spikes/tools-runtime/p2_example.py
PYTHONDONTWRITEBYTECODE=1 python3 spikes/tools-runtime/core_example.py
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s spikes/tools-runtime/tests -v

# 短时稳定性/故障冒烟（独立验收工具，不进入 unittest；含约 2s 显式空闲验证；证据写到仓库外）
PYTHONDONTWRITEBYTECODE=1 python3 -W error::ResourceWarning \
  spikes/tools-runtime/stability_acceptance.py --duration 12 --sample-interval 1 \
  --output /tmp/tools-runtime-soak-smoke.json

# 完整 30 分钟真实时长验收（默认 duration=1800；本轮未运行，待本地 Codex 独立验收执行）
PYTHONDONTWRITEBYTECODE=1 python3 -W error::ResourceWarning \
  spikes/tools-runtime/stability_acceptance.py --duration 1800 \
  --output /tmp/tools-runtime-soak-1800.json

# 阶段十一可靠历史路径专项：真实本机多进程同身份竞态、小配额抢占与合成崩溃恢复（输出仓库外）
PYTHONDONTWRITEBYTECODE=1 python3 -W error::ResourceWarning \
  spikes/tools-runtime/reliable_history_acceptance.py \
  --output /tmp/tools-runtime-reliable-history.json

# 旧 18 页等额度提高竞争人数验收（64 个真实子进程竞争同一 18 页配额；验证接受/拒绝/探针/回放/扩容）
PYTHONDONTWRITEBYTECODE=1 python3 -W error::ResourceWarning \
  spikes/tools-runtime/reliable_history_acceptance.py \
  --output /tmp/tools-runtime-reliable-history-q18.json \
  --quota-max-pages 18 --quota-contenders 64

# 阶段十二双库对账恢复专项：真实子进程崩溃窗口/预览/修复/重启/并发/忙/旧库/配额回归（输出仓库外）
PYTHONDONTWRITEBYTECODE=1 python3 -W error::ResourceWarning \
  spikes/tools-runtime/reconcile_acceptance.py \
  --output /tmp/tools-runtime-reconcile.json

# 阶段十二同负载性能专项：可靠 v2 与旧 v1 的单位成本/空间/峰值 RSS（输出仓库外）
PYTHONDONTWRITEBYTECODE=1 python3 -W error::ResourceWarning \
  spikes/tools-runtime/reliable_history_perf.py \
  --output /tmp/tools-runtime-perf.json

# 阶段十三持久域绑定专项：两阶段中断恢复/真实重启/多进程竞争/旧 v1/v2 迁移/同内容异域/库替换丢失/锁内复核/容量与拒绝零副作用
PYTHONDONTWRITEBYTECODE=1 python3 -W error::ResourceWarning \
  spikes/tools-runtime/domain_binding_acceptance.py \
  --output /tmp/tools-runtime-domain-binding.json

# 阶段十四独立双库性能/内存诊断专项（自建 0700 临时目录，退出清理；不提交证据）
# --output 与 --code-root 可使用工作树外或工作树内的本机 0700 证据目录（如下例可改用 $TMPDIR）；
# 每次运行同时输出内置 stability 采集器归因段（默认 360 samples/2400 process records，可调小做冒烟）。
DIAG_DIR="$(mktemp -d spikes/tools-runtime/.dual-diag.XXXXXX)" && chmod 700 "$DIAG_DIR"
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error::ResourceWarning \
  spikes/tools-runtime/dual_store_perf_diagnostics.py \
  --output "$DIAG_DIR/dual-store-diag.json" \
  --invokes 300 --queries 300 --manager-tasks 20 --repeat 3 \
  --counter-ops 50 --attribution-ops 150 --object-audit \
  --collector-samples 360 --collector-process-records 2400
rm -rf "$DIAG_DIR"
# 同接口对上一版（阶段十三基线 33309ee4）公平对照：只读导出基线 tools_runtime 到独立 0700 目录
# （可在工作树外本机证据目录；用同一脚本/参数仅通过 --code-root 切换），不修改 git/worktree
BASE_ROOT="$(mktemp -d spikes/tools-runtime/.base-diag.XXXXXX)" && chmod 700 "$BASE_ROOT"
git archive 33309ee4a83cc6e7c15d1791d4297b656c601cca spikes/tools-runtime/tools_runtime | tar -x -C "$BASE_ROOT"
chmod -R go-rwx "$BASE_ROOT"
DIAG_DIR="$(mktemp -d spikes/tools-runtime/.dual-diag.XXXXXX)" && chmod 700 "$DIAG_DIR"
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error::ResourceWarning \
  spikes/tools-runtime/dual_store_perf_diagnostics.py \
  --code-root "$BASE_ROOT/spikes/tools-runtime" \
  --output "$DIAG_DIR/base.json" --invokes 300 --queries 300 --manager-tasks 20 \
  --repeat 3 --counter-ops 50 --attribution-ops 150 --object-audit
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error::ResourceWarning \
  spikes/tools-runtime/dual_store_perf_diagnostics.py \
  --output "$DIAG_DIR/current.json" --invokes 300 --queries 300 --manager-tasks 20 \
  --repeat 3 --counter-ops 50 --attribution-ops 150 --object-audit
rm -rf "$DIAG_DIR" "$BASE_ROOT"
# 长期配对诊断可选：真实单调时长采样 RSS/CPU/SQLite 页/对象类型增量（示例 60 秒；短测不替代 stability 长测）
DIAG_DIR="$(mktemp -d spikes/tools-runtime/.dual-diag.XXXXXX)" && chmod 700 "$DIAG_DIR"
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error::ResourceWarning \
  spikes/tools-runtime/dual_store_perf_diagnostics.py \
  --output "$DIAG_DIR/long-paired.json" --invokes 1 --queries 1 \
  --manager-tasks 0 --counter-ops 1 --attribution-ops 0 \
  --duration 60 --sample-interval 5 --long-scenario paired --object-audit
rm -rf "$DIAG_DIR"
```

双 Python 与 `ResourceWarning` 严格复验（本机 Python 3.12/3.15，临时目录隔离）：

```bash
for PY in python3.12 python3.15; do
  for EXAMPLE in example durable_example interface_example p0_example p1_example p2_example core_example; do
    PYTHONDONTWRITEBYTECODE=1 "$PY" -W error::ResourceWarning \
      "spikes/tools-runtime/${EXAMPLE}.py" || exit 1
  done
  PYTHONDONTWRITEBYTECODE=1 "$PY" -W error::ResourceWarning \
    -m unittest discover -s spikes/tools-runtime/tests || exit 1
done

# 阶段十五公平/慢提交/取消关闭/collector-only 恢复提交压力/RSS 归因专项 CLI
# --code-root 可指向只读导出的旧 tools_runtime（例如 c1350d5d）做同接口公平基线
PYTHONDONTWRITEBYTECODE=1 python3.12 -W error::ResourceWarning \
  spikes/tools-runtime/domain_io_concurrency_diagnostics.py \
  --output /tmp/tools-runtime-domain-io-diagnostics.json

# 双 Python 短时负载/故障冒烟（输出路径不要放进仓库）
for PY in python3.12 python3.15; do
  PYTHONDONTWRITEBYTECODE=1 "$PY" -W error::ResourceWarning \
    spikes/tools-runtime/stability_acceptance.py --duration 8 \
    --sample-interval 1 --output "/tmp/tools-runtime-soak-${PY}.json" || exit 1
done

# 同负载短时四组对照：governed=运行时+紧凑采集；legacy=都关闭；
# collector-only=仅紧凑采集；runtime-only=仅运行时治理
# 四次输出使用同一可写外部目录下的独立 JSON，便于独立观察采集/运行时成本
for PROFILE in governed legacy collector-only runtime-only; do
  PYTHONDONTWRITEBYTECODE=1 python3 -W error::ResourceWarning \
    spikes/tools-runtime/stability_acceptance.py --duration 30 \
    --sample-interval 3 --retention-profile "$PROFILE" \
    --output "/tmp/tools-runtime-retention-${PROFILE}.json" || exit 1
done
```

- `example.py`：纯内存完整生命周期与调用示例。
- `durable_example.py`：在隔离临时目录中用 SQLite 展示同实例重试、重开后摘要查询/重试、权限拒绝、冲突，以及真实子进程发生合成计数后崩溃时保持 `unknown` 且不重复执行；退出时自动清理临时目录。
- `interface_example.py`：纯内存 JSON 接口演示，串起目录发现、调用、重复、查询、撤权、伪造授权拒绝与停用；不涉及磁盘、网络或真实副作用。
- `p0_example.py`：纯内存串联 Manifest 声明加载/拒绝/启动、异步提交/排队/队满/取消/查询/重复/撤权/关闭、插件停用与卸载；不涉及磁盘、网络或真实副作用。
- `p1_example.py`：纯内存串联可撤销/过期任务授权、同名不同授权隔离、自动终态正文回收、撤权后拒绝访问、容量上限拒绝与主动回收；不涉及磁盘、网络或真实副作用。
- `p2_example.py`：使用本机受信示例插件 `process_example_plugin.py`，在独立子进程中串联正常调用/重复不重放、超时后 SIGTERM→SIGKILL 强杀忽略信号子进程与槽位恢复、异步取消、崩溃后 `unknown` 不重放、失败脱敏、最终统计与可重复关闭；超时/取消示例用受控运行时时钟并等待子进程写完 PID trace 就绪标志后再触发。调用方参数/工具目录只暴露 `text`/`mode`；宿主在独占临时目录选定固定 trace 文件并由宿主绑定处理器注入 `_host_trace_path`，不把写入路径交给调用方；示例同时验证伪造 `trace_path` 参数被拒且零执行。trace 仅在隔离临时目录写入并在退出清理，不访问网络、不产生真实外部副作用。
- `core_example.py`：实际启动两个本机进程——主进程作为 T 服务宿主，在 `spikes/tools-runtime/` 下创建独占 0700 的短路径私有临时目录并经其中的 Unix socket 启动 `LocalCoreService` 绑定进程后端工具（不依赖 `TMPDIR` 长度、不修改全局 cwd，退出仅清理本进程创建的目录）；子进程作为合成 Core，通过 `SyntheticCore` 完成按授权列目录、异步派发/查询/取消（取消忽略 SIGTERM 的合成子进程）、断开重连后按原 `(operation, tool_call_id)` 重查同一回执、模拟丢失回包后只读重查，以及进程 PID 回收、服务/管理器/执行器清理。Core 消息、工具目录与工具可选参数不包含 `trace_path`；宿主绑定处理器在独占临时目录选定并注入固定写入 trace/就绪文件路径，子进程仅收到宿主选定的只读就绪标记路径用于同步等待，不决定任意写入路径；示例验证伪造 `trace_path` 被拒、零执行且不改变进程计数/回收，重连/取消/强杀/丢回包流程保持原行为；不访问网络或真实 A/Core。
- `stability_acceptance.py` / `stability_fixture_plugin.py`：P4 稳定性/故障验收 CLI 与无害本地合成进程插件。CLI 使用真实本地合成 Core IPC、AsyncTaskManager、SqliteStore 与 ProcessExecutor，在私有短路径 0700 临时目录运行，按真实单调时间持续执行多连接同键争用、丢回包只读重查、授权撤销/到期与绑定切换、队列积压/容量拒绝、SQLite 临时锁故障与恢复、周期进程启停/取消/崩溃/失败及异常协议帧；采样自身 RSS/CPU/线程/FD/子进程/连接/队列/调用/故障，记录首末/峰值/预期故障/实际副作用/回收/退出清理，并新增 `--retention-profile {governed,legacy,collector-only,runtime-only}` 四组对照与 `retention` 观测段；证据 JSON 写到外部 `--output`，退出删除自建目录，异常/提前结束非零退出并留证。该 CLI 默认不进入快速 unittest；完整 1800 秒运行不在本轮短测范围、本文不写未实测结论；按本地 Codex 独立验收流程另行执行，本轮仅跑双 Python 短时冒烟与阶段九短时四组对照。
- `reconcile_acceptance.py`：阶段十二独立双库对账专项验收与宿主运维 CLI（合成模式真实子进程崩溃窗口/活跃拒绝/忙/并发/修复中断/旧 v1/v2/配额/冲突/隐私/Core 重启语义，输出外部 JSON；运维模式 `--store --history [--apply] [--request-id ...] [--limit ...] [--offset ...]` 默认严格只读预览：只打开已有库、不初始化/不迁移/不切日志模式，WAL 干净库用不改文件的只读视图且不创建 sidecar；缺失/零字节/同文件/不支持格式保守 blocked 且原件字节/目录不变；`--output` 在 apply 前拒绝与输入库及 `-wal/-journal/-shm/.reliable.lock` 的路径/符号链接/硬链接别名冲突，安全随机独占临时文件 0600 原子替换；报告脱敏且不泄露路径）。
- `reliable_history_perf.py`：阶段十二同负载性能基准 CLI（可靠 v2 claim/finish/lookup/stats/runtime invoke 与旧 v1 存储对照，输出单位成本、CPU、空间、峰值 RSS、清理 JSON；不写仓库证据）。
- `dual_store_perf_diagnostics.py`：阶段十四独立双库性能/内存诊断 CLI（`--output` 与 `--code-root` 允许工作树外或工作树内本机 0700 证据目录；自建独占 0700 临时目录并在退出删除；输出脱敏 JSON，不含路径/请求/工具标识/域与实例 ID/摘要/凭据）。固定合成负载下分别测 paired 同步 invoke、query 回执、有限并发 manager submit/wait 的墙钟/CPU 分块方差；单独仪器阶段统计每次操作的 `validate_runtime_domain`/fast-active 调用次数、write-lock expected-domain 复核次数、`sqlite3.connect` 代理计数与 SQL 执行/PRAGMA/sqlite_master/绑定表查询数；报告宿主/冷层页数/字节/行数、运行时/管理器留存计数、对象类型浅增量（`--object-audit`，不强制 `gc.collect`）、线程/FD/临时目录清理；提供 `host_only`/`cold_only`/`paired_domain`/`paired_no_domain_checks` 归因阶段（后者明确 `diagnostic_only=true`，仅用于诊断隔离域校验成本，不是生产模式）；`--duration/--sample-interval/--long-scenario` 做真实单调时长 RSS/CPU/SQLite 文件页/留存对象采样与斜率、句柄/线程清理。集中审查返修新增默认启用的 `collector_attribution` 段（`--collector-samples` 默认 360、`--collector-process-records` 默认 2400）：以实际 stability `_SampleSpool`/`_Recorder`/`_ProcessChild`/`_SelfMetrics.sample()` 与真实 `AsyncTaskManager.stats().to_dict()` 形状构成完整 82 字段样本，对比旧内存样本列表与 spool 留存/序列化/构建 CPU/RSS 增量、紧凑/legacy collector 账本（bytearray vs dict/set）、进程记录槽位 vs legacy dict 留存与 JSON 字节、trace 文件/临时列表字节，独立列出 runtime 工作量成本与采集器留存；显式报告 `forced_gc_collect_used=false`，无隐藏指标。严格修正：`lingering_thread_names` 不再过滤任何 `Thread-` 名称线程；workload/manager/counter/attribution/long 的 handler 执行次数全部精确相等校验；manager 还校验 shutdown `ok/SHUTDOWN_COMPLETE/unfinished=0/lingering=0`；新增双版本 CLI 冒烟测试覆盖 --output 脱敏/临时清理/线程/精确计数/collector 分离/非法参数。`--code-root` 可指向只读导出的上一版 `tools_runtime`，同一脚本与同一参数公平对照（例如阶段十三基线 `33309ee4`）。该 CLI 不进入快速 unittest（新增专项冒烟除外）。
- `domain_io_concurrency_diagnostics.py`：阶段十五独立合成并发/慢提交/取消关闭/资源归因专项 CLI（`--output` 必填，`--code-root` 可加载同接口导出旧 runtime 做公平基线；自建独占 0700 临时目录并清理、证据脱敏无路径/请求/工具 ID/摘要/凭据，退出码 0/1/2）。默认/可调参数覆盖：`--readers/--writers/--writes-per-writer/--slow-commit-ms/--slow-commit-every`（真实 SQLite host finish 临界区内持独立 `BEGIN EXCLUSIVE` 可控慢提交并测吞吐、读写 p50/p95/p99/max、进度/无进展间隙、门排队/FIFO/等待/取消/abort 统计与饥饿比值，精确校验 handler 每个值恰一次）；`--invariants-invokes/--invariants-queries`（独立代理计数精确验证 7 次域校验/op invoke、3 次/op query、2 host+2 cold 写锁内 expected-domain 复核及 query 零写锁复核）；跨实例/外部进程锁阶段（同库第二 `SqliteStore` 与真实本机子进程持 `BEGIN EXCLUSIVE`，单次 busy_timeout 失败闭合/清缓存/零执行/恢复与子进程回收）；Manager/Core IPC 阶段（Core `stop`/SqliteStore `close()`/Manager `shutdown` 在慢提交阻塞 query 时的唤醒/清理、运行中受管 grant 撤销与排队/运行中任务取消持久 CANCELLED/防重放、旧服务关闭后同库新服务恢复与权限拒绝）；`collector-only` 外锁释放后首次恢复 submit 压力与诊断阶段（无冷层/域校验，`--collector-rounds/--collector-workers/--collector-interval-ms`，失败留脱敏锁释放耗时/恢复耗时/host probe/runtime/manager 诊断且不重试，失败非零退出）；RSS 归因阶段（独立子进程分别跑 baseline、runtime 内存负载、host SQLite 200 ops、原始 SQLite 8MiB cache 只读页扫描、paired governed 100 ops，记录 RSS/tracemalloc/allocatedblocks/gc 对象/SQLite 页字节与解释边界，不使用强制 GC/trim）。不访问网络/真实数据/桌面；JSON 证据不写本机路径，临时文件与 FD/线程/子进程清理均纳入检查。
- `domain_binding_acceptance.py`：阶段十三独立合成持久域绑定验收 CLI（`--output` 必填；自建 0700 临时目录清理、JSON 脱敏无路径/身份/域 ID/指纹；当前 82 项检查/18 个真实子进程/8 个阶段，覆盖新库初始化、同内容异域、旧 v1/v2 显式迁移与 v1 绑定证据校验、目标身份承诺与真实子进程配对中断恢复/错对端/同路径替换拒绝、同 host 两 cold 并发、在途守卫、库替换/丢失/零行元数据/篡改、hook 窗口换库零异域写与等待者释放、只读预览零文件变化、写锁内与 cold 锁内复核、对账原语必填参数、两种双库写入崩溃窗口、满额原位修复/配对容量拒绝与默认单库能力）。
- 测试共 260 项：原 177 项（阶段十结束）保持通过（含阶段八受管任务 SQLite 跨重启隔离 7 项、Core IPC 空闲总超时/只读重查 1 项及更早的原 121 项，未降低断言强度）；阶段九新增 21 项留存/采集治理与集中审查返修回归（`tests/test_retention_governance.py`：Runtime 全量回执上限压缩/槽位墓碑/等待者与运行中 worker 不提前封存/超时不合作线程退出后才封存/候选集合与活跃完整回执同步且有界（含前端长期完整回执 + manager 逐个压缩 + SQLite 驱逐场景与等待者）/持久化精确投影核对后驱逐、托管属性/工具/完整指纹/阶段/结果不匹配、缺行、异常、Unknown、终态写入失败均保守留紧凑证据（含未显式开启 seal 标志的回退）/managed 记录永不驱逐且原投影与授权隔离不变/槽位墓碑 32 字节紧凑指纹且 `.fingerprint` 还原完整 64 hex、管理器复用运行时紧凑指纹；Manager 终态槽位封存后历史/重复/冲突/容量上限/清理等待者/Unknown 保留、排队取消封存与关闭兼容、受管任务身份隔离与失效授权压缩/撤销与到期幂等态/`max_retired_grants` 淘汰后拒绝与 `GRANT_NOT_FOUND` 边界、容量 0 边界；Core 路由 LRU 上限淘汰后经 manager 回退查询与冲突、0 缓存模式；紧凑采集账本/子进程槽位与 legacy 对账一致、0 值、重复/缺失/意外值检测、四 profile 开关矩阵与容量余量核对；以及 120 个同步运行时请求 + 60 个异步管理任务在留存活/封存/容量上限下的批量压力回归）。阶段十新增 27 项 `tests/test_cold_history_tiering.py` 回归（初版 16 项 + 集中审查返修 11 项），覆盖冷层 schema/损坏篡改/投影、页/字节配额与多实例并发、VACUUM/低磁盘/忙安全维护与未提交写事务/不删除未知文件/限值调整、固定回执文案白名单与篡改读取失败闭合、管理器多轮热换出与等待者/清理中保护、冷层查询/重复/冲突/取消/Unknown/持久 claimed Unknown/TERMINAL_WRITE_FAILED/冲突保守留存、managed 授权撤销跨重启隔离与无凭据落库、运行时直调换出/回退、直调与排队执行前冷层容量预检及取消优先、容量拒绝维护恢复、冷层与 SqliteStore 双满时旧持久身份回放与零执行/跨库一致性与冲突保守失败/溢出保护、冷层操作严格鉴权与错误工具/跨管理器工具映射隐藏、运行时读取管理器冷行时的历史权限快照校验、SqliteStore 容量拒绝/重启/并发多连接 claim、Core IPC 冷层语义/容量全满旧身份回放/跨库不一致/存储错误映射以及专项 CLI 冒烟。阶段十一新增 16 项 `tests/test_reliable_history.py` 回归（另阶段十二新增 16 项 `tests/test_dual_reconcile.py`：默认只读预览/显式修复/二次幂等与 Runtime/Manager/Core 重启语义、13 类保守分类不覆写/脱敏、managed 隐私与权限快照/Manager 隔离、旧 v1 库与旧 v2 覆盖矩阵/48 字节紧凑占位契约、旧 v2 256 字节 claim 行同 payload 修复、满额小配额原位修复、忙/并发单次修复/有界扫描/非法配对、活跃守卫拒绝与损坏库失败闭合、新专项/性能/运维 CLI 冒烟；集中审查返修新增 6 项：确定性 FD 关闭且不释放活跃 claim guard/真正只读打开与 WAL 预览不改目录、缓存 schema 外部 user_version/DDL 篡改/恢复/路径替换、全部终态码×摘要×completed_seq 边界与旧 256/新 48 行满额原位精确 payload、私有修复原语移除与锁内重读绑定、managed/单边/混合分页脱敏与 `apply_requested`/`applied` 区分及有界 iterable 消费、CLI 输出别名/固定 `.tmp` 哨兵与缺失/零字节/同文件/不支持格式保守 blocked），覆盖 v1 迁移到 v2 与无损兼容、claim/finish/unknown 投影与固定文案、v2 claim 篡改失败闭合、容量预留/满额固定占用终态（512/1024/2048/4096 页大小、长身份/权限、正/逆/随机完成顺序）/维护 VACUUM/扩容与双实例并发、安全显式封存与活跃守卫/跨句柄/释放恢复、迁移前旧句柄与未标记句柄强制可靠及历史权限快照变更、观察 hook 普通异常与等待者/双库清理、原 `SqliteStore` 双库终态失败保 Unknown/不一致保守、运行时 hook 顺序/重复/冲突/Unknown/失败、处理函数 Unknown 与终态失败、管理器排队取消/换出/权限快照、managed 隔离/Core IPC 终结摘要、`reliable_history_acceptance.py` 多进程专项 CLI 冒烟（含迁移竞态、在途维护/封存、双库中间崩溃窗口）以及无 `fcntl` 独立子进程回归（默认纯内存包/v1 可用、v2 创建/迁移/打开/认领/封存/查询明确失败闭合且 `ReliableClaimResult` 在 `__all__`）。测试和示例使用 `spikes/tools-runtime/` 下独占 0700 短路径临时目录（不依赖长 `TMPDIR`，无全局 cwd 变更；仅清理自建目录/文件）、隔离 Unix socket、合成计数与无害内存数据，不访问网络、私有数据或真实桌面。阶段十三新增 16 项 `tests/test_domain_binding.py` 回归（新空库显式/运行时自动绑定与幂等、同内容异域 reconcile/runtime/manager/Core 拒绝零副作用、旧 v1/v2 显式迁移与 schema 升级保留绑定、两阶段中断状态恢复与单侧残留拒绝、运行期双库替换/单库丢失/元数据篡改/旧句柄同路径重开/cold 锁内复核、在途守卫与容量拒绝、专项 CLI 冒烟及输出脱敏；集中审查返修增加钉住期望拒绝空库/零行/丢表重绑、v1 绑定证据与属性异常、目标承诺恢复/错对端/同路径替换/同 host 并发 cold、锁内自动初始化重验与拒绝升级恢复、expected_domain 写原语与只读零修改、hook 窗口零异域写/Unknown/等待者释放、Manager 查询排队换出拒绝、排队任务切库零执行）。阶段十四新增 `tests/test_domain_validation_cache.py` 7 项、`tests/test_stability_retention.py` 4 项与 `tests/test_dual_store_perf_diagnostics.py` 2 项；独立验收阻断返修新增 6 项（缓存/诊断 3 项、稳定性 spool 完整性/诊断 3 项，现缓存 10、稳定性 7、CLI 2，共 19 项）：缓存快速活动校验每次重验同 inode 外部提交的元数据行/状态/零行、额外对象/`user_version`/DDL 篡改与恢复后继续生效；宿主/冷层正常 SQLite 提交复用缓存连接，而文件替换/删除/零字节/非零截断/同 inode 同尺寸原位换库（保留变更计数与 mtime）失效缓存、不读旧页缓存、不重建缺失库且旧连接关闭；确定性 `close()`/`maintenance(vacuum=True)` 后失效/重开；宿主与冷层跨线程并发（`check_same_thread=False` + 锁）、外部独占锁、只读预览不缓存/不建锁/不改文件；故障注入证明 host/cold 单次 BUSY 只等待一次 busy_timeout、零新连接、不调用 `_inspect_internal`/快照、零行/handler 副作用且下一独立请求恢复；注入 host/cold ROLLBACK 失败释放脏缓存连接并无重试恢复；钉住缺失宿主单次分类无回退；稳定性样本 spool 保留全部字段/时点/顺序/证据且与 `_summarize_samples` 精确一致、无强制 GC；process_children 流式证据完整；`sqlite.lock_release_ok` 失败判定；CLI 冒烟覆盖精确 handler 次数、无线程泄漏、临时清理、脱敏与采集器/运行时分离及参数拒绝；返修新增确定性同进程宿主写事务/查询域校验串行化与外部锁仍单次失败闭合、宿主故障诊断路径脱敏与 SQLite 错误分类、Manager 查询域预检返回 storage_error/null receipt 的状态与诊断、验收遇到 receipt=null 严格失败并保留 state/code/阶段/锁/执行/域检查/SQLite probe 脱敏信息且无 AttributeError、`_SampleSpool` 源缺失/截断/额外字节/行数/摘要/首末不符/未关闭全部明确失败并中止证据发布。阶段十五新增 16 项 `tests/test_domain_io_concurrency.py` 回归：公平 FIFO 读写门（排队顺序、连续读者批次上限、writer 独占/不插队/不越过排队读者、真实 ticket 顺序证据与有界样本、stats/最大并发读者）、真实越序负向测试（monkeypatch 右端弹出触发 `fairness_violations`/样本/order_ok=false 并被 CLI helper 拒绝）、取消令牌与提前取消唤醒不授予且不执行、取消队首 writer 后立即重新 dispatch 后续 reader（主 reader 未释放时即获得空闲读槽）、25 轮取消与授予并发竞态清理、可控 KeyboardInterrupt 打断排队等待/已授予但未交付 lease 两种异常退出后的计数回滚与继续调度、`SqliteStore.close()` 有界池 4 个复用连接与活跃槽延迟关闭/重新打开及慢提交阻塞 query 时唤醒后恢复/无重复执行、显式模拟 `_domain_read_lock` 建槽/探测持有时 `close()` 阻塞边界但门等待者先被唤醒（恢复后正常）、Core 服务 `stop` 清理阻塞 query（CLOSED/0 lingering）、Manager `shutdown` 唤醒阻塞 query 且关闭后查询恢复正常、Manager `shutdown` 超时仅退役等待 scope 不宣称完成且超时后查询/再次 shutdown 正常、运行中受管 grant 撤销持久 CANCELLED/无重放、CLI helper 负向测试（聚合总数非零但单 reader 零进展、丢 latency/time 样本、accounting 不等、错误详情/计数遗漏、writer 不足均拒绝）、专项 CLI 冒烟（全阶段 passed、真实公平证据/逐 worker 进展/样本完整/清场门状态/精确 7/3/2+2 校验计数、跨实例/外部进程锁/子进程回收、IPC 四子阶段、collector p2 轮/无失败、RSS 5 模式/边界、FD/线程/临时清理、证据无本机路径/请求 ID）。已在本机 Python 3.12 与 3.15 运行；其他版本/平台未验证。

## 文件

- `tools_runtime/schema.py`：`ParamSpec`、严格参数校验、规范化指纹与 JSON 结果快照。
- `tools_runtime/models.py`：请求、授权、取消令牌、插件/工具声明、回执与 `ReceiptQuery`。
- `tools_runtime/runtime.py`：注册、生命周期、调用、超时取消、幂等记录、持久调用与只读查询；内部提供执行前授权守卫、内存 `_requests` 结果正文压缩/计数、阶段九 `max_full_receipts` 自动压缩与同步候选集合、`_SealedRequest` 槽位墓碑（32 字节紧凑指纹 + 完整 64 hex 属性）、严格持久投影核对后的未受管内存驱逐/保守回退与 `retention_stats()/maintain_retention()`。
- `tools_runtime/json_strict.py`：JSON 接口与 Manifest 共用的严格 UTF-8/JSON 解析上限（大小、深度、重复键、非有限数）。
- `tools_runtime/async_tasks.py`：宿主侧异步任务管理器（有界 FIFO、固定并发槽、状态/取消/关闭、不合作线程占槽、可撤销/过期任务授权、终态历史/正文回收与容量治理、阶段九 `_SealedTask` 终态槽位墓碑与 32 字节紧凑指纹（可共享运行时指纹字节）、`_RetiredGrant` 失效授权压缩/可选上限淘汰）。
- `tools_runtime/manifest.py`：版本化 Manifest 严格校验、宿主白名单绑定与受控注册。
- `tools_runtime/store.py`：显式 SQLite 存储后端、schema v2（最小 `ownership` 归属标记）、v1 只读兼容/写入无损迁移、行校验与错误分类；阶段十二增加宿主专用有界身份列举与事务内原始行读取辅助（不改变公开只读投影与受管隐藏）；阶段十四为可写句柄增加域校验用短生命周期缓存只读连接（锁保护、每次 yield 校验完整文件签名 dev/ino/size/mtime_ns/ctime_ns；仅同 inode 且 `PRAGMA data_version` 前进的正常 SQLite 提交允许复用连接由 SQLite 刷新页缓存；同 inode 同尺寸原位换库保留变更计数导致 data_version 不前进时丢弃重开；任何缺失/零字节/非零截断/替换/data_version 检查异常或 SQL/ROLLBACK 异常立即关闭缓存失败闭合；`close()`/`maintenance()` 确定性清理、`check_same_thread=False` 仅在锁内跨线程复用），只读预览句柄仍走一次性 `mode=ro&immutable=1` 不缓存且不建 sidecar。独立验收阻断返修增加实例内 `_domain_io_lock`（RLock）：`claim`/`finish_terminal` 宿主写事务与缓存域校验只读上下文、`lookup`/`lookup_invocation`/`_lookup_consistency_for_host` 读取在同进程内互斥，锁序 `domain_io -> domain_read`（避免与 maintenance/capacity 形成环）；仅消除同进程不同 SQLite 连接间 `SQLITE_BUSY` 竞争，不改变 `busy_timeout`、`synchronous=FULL`、外部进程仍按单次 busy_timeout 失败闭合，不重试/不追加等待循环/不削减负载/不跳过域检查。
- `tools_runtime/history_store.py`：显式 SQLite 冷层历史存储（schema v1/v2、容量/页/字节配额、VACUUM/低磁盘/忙安全维护、单表精确 DDL 校验、终态投影、只读查询、可靠认领/固定占用终态/守卫锁与显式安全封存；阶段十二增加每句柄缓存连接/schema 版本快检/`data_version` 观测计数缓存、48 字节紧凑占位消息（兼容旧 256 字节）与宿主侧只读检查/受守卫的终态对账修复辅助方法）。
- `tools_runtime/domain_binding.py`：阶段十三可信持久域绑定（双库可选精确 `runtime_domain_binding` 元数据表、随机 32 字节 domain/instance id 与角色/peer 摘要、两阶段 prepare/activate 显式配对与中断恢复、只读脱敏 inspection、容量只读预检、runtime 期望域比对与 Core/Manager 前置拒绝；不保存任何请求/身份/权限/结果/路径信息，不向 Core/IPC 暴露配对写接口）；阶段十四增加活动绑定快速校验路径：每次仍对两库分别开启读事务真实读取 `PRAGMA user_version`、完整 `sqlite_master` 对象/DDL 与单行绑定表，校验 active 角色/域/互相 peer 承诺与钉住期望（`hmac.compare_digest`），正常回滚；不采用 TTL 或仅版本号跳过校验，不减少每次操作校验次数（每 invoke 仍 7 次）。失败语义集中审查返修：只对未钉住的明确兼容/未初始化状态（host 缺失、空/无元数据/unbound 合法库）回退原完整 `_inspect_internal`/自动绑定/legacy 路径；已钉住缺失/不可用/畸形/不匹配/非 active/expected 不符以及任何 BUSY/LOCKED/IO/连接/ROLLBACK 异常一律单次失败闭合、保留原错误分类、释放两端缓存连接且不再读取或回退重试；`ROLLBACK` 错误不再被忽略；冷层快速路径同样用完整文件签名与 data_version（同 inode 才允许 data_version 复用）失效缓存。独立验收阻断返修增加脱敏失败诊断：`validate_runtime_domain(diagnostic=...)` 及快速 host/history 路径记录 `validation_source/role/path`、`stage`/`store_stage`/`reason`、`exception_type`、`sqlite_errorname/sqlite_errorcode` 与路径脱敏 `error_text`（仅类型/错误名/固定安全文本/数值，无路径/域/实例/请求/工具）；SQLite ROLLBACK 成功保留原始失败 stage、失败则记 rollback 错误；runtime 保存最近一次失败诊断 `domain_failure_diagnostic()`。
- `tools_runtime/reconcile.py`：宿主侧显式双库对账恢复（默认只读预览、显式 `apply=True` 才修复；阶段十三起先只读校验持久域绑定，active 匹配才扫描/修复，apply 在 host `BEGIN IMMEDIATE` 与 cold 独占守卫/写事务内分别复核绑定与完整冷行快照；其余仍保持严格身份/工具/完整指纹/归属匹配、主机终态权威、固定长度原位 UPDATE、有界扫描与脱敏报告；不向 Core/IPC 开放）。
- `tools_runtime/interface.py`：只读目录、严格 JSON 解析与版本化进程内接口适配器。
- `tools_runtime/process_backend.py`：可选进程执行后端（宿主白名单绑定、并发槽、大小限制、非阻塞管道读取、SIGTERM→SIGKILL 升级、同步 `wait` 回收、统计、可重复关闭与取消控制）。
- `tools_runtime/process_worker.py`：固定子进程引导脚本（`-I -B`、严格单行 JSON 协议、受信插件模块加载、固定通用错误回包、无原始堆栈/日志输出）。
- `tools_runtime/local_ipc.py`：有界本地 Unix socket JSON 帧编解码、带总超时与停止唤醒的发送/接收、严格帧错误、私有 socket 路径校验/绑定/连接（总路径字节上限 100、拒绝共享/他人父目录、永不改 cwd）、socket dev/inode 类型身份核对清理与 `JsonFrameClient`（不自动重试）。
- `tools_runtime/core_contract.py`：版本化合成 Core 契约（`CoreHostBinding`、`derive_core_request_id`、`CoreToolContract`、`LocalCoreService`、`SyntheticCore`）与字段/状态/证据/脱敏映射；阶段九增加 `route_cache_limit` 路由缓存上限、LRU 淘汰与 `route_cache_stats()`。
- `example.py` / `durable_example.py` / `interface_example.py` / `p0_example.py` / `p1_example.py` / `p2_example.py` / `core_example.py`：内存示例 / 本地恢复示例 / JSON 接口示例 / Manifest+异步综合示例 / 任务授权与资源治理示例 / 进程后端示例 / 跨进程合成 Core 联调示例；`process_example_plugin.py` 为 `p2_example.py` 与 `core_example.py` 的无害受信本地插件，仅使用宿主绑定处理器在参数校验后注入的固定 trace/就绪文件路径，不接受调用方选择路径。
- `stability_acceptance.py` / `stability_fixture_plugin.py`：P4 稳定性/故障验收 CLI 与仅本地合成测试用的进程插件（模式 normal/hold_ignore_term/crash/fail；宿主在参数校验后注入固定私有 trace 路径，调用方 schema 不暴露路径）；阶段十四清理阶段在删除临时目录前确定性关闭 `sqlite_host_store`（新增 `cleanup.sqlite_host_store_closed` 观测），并仅在 SQLite 故障恢复提交失败时保留/增强只读脱敏诊断（`cycle_seq`、独占锁 rollback/close 状态与错误类型、失败后 50ms 的二次只读 probe）；集中审查返修后独占锁 rollback/close 任一步失败均通过 `sqlite.lock_release_ok` 明确验收失败并保留 `lock_release` 证据，不重试/不延长超时/不降载；完整样本改为私有 `_SampleSpool` JSONL 流式落盘（全部字段/时点/顺序/最终证据保留，内存仅留首末 2 个样本供原 summary，fsync 流式写证据，`metrics.sampling_storage` 明示 spool 字节/保留数/未强制 GC），`process_children` 最终证据从录制器逐条流式写出（避免整表 dict 副本），最终 `trace` 单次读取/解析（原工作负载 trace 读取与负载节奏不变），`cleanup.process_trace` 增加 `file_bytes`；不丢弃任何字段/样本/证据。独立验收阻断返修：SQLite 恢复 wait_terminal 返回后严格校验 `(state,status,code,receipt.result)==("terminal","ok","OK",{"value":value})`，使用 `_view_receipt_result`/`_project_query_view` 安全投影但仍严格失败（不 `.get` 掩盖）；遇 receipt=null 或其他非终态时记录脱敏诊断：实际 query view state/status/code/evidence/receipt_null/receipt_result、阶段 `workload:sqlite_fault` + `sqlite_phase`、独占锁 rollback/close/错误类型/释放与恢复耗时、执行期望/实际/本值/faults/workload 计数、runtime 域失败来源/SQLite 错误、manager 最近查询来源（`domain_precheck/in_memory_record/cold_manager_access/...`）与 task 快照、host/cold SQLite 只读 probe，全部无路径/ID；恢复提交与持久摘要检查同样严格并 null-safe，保留 `probe`/`probe_after_50ms` 既有诊断。Manager 每次 query 记录脱敏 outcome（Core 查询开始清旧诊断），runtime 域诊断与 SQLite 错误可追溯。`_SampleSpool.iter_lines` 调用即校验源存在/常规/精确字节，逐行校验换行/UTF-8/JSON 对象/数量上界并累计 SHA-256，结束时校验字节数、行数、摘要与首末缓存样本一致，任何缺失/截断/额外字节/行数或摘要不符抛 `_SampleSpoolIntegrityError`；`verify_integrity()` 与证据 writer 预检/流式校验失败时原子临时文件不发布、进程非零退出，绝不写不完整却 passed 的证据。
- `tests/test_tools_runtime.py`：原 25 项内存与并发回归。
- `tests/test_durable_*.py`、`tests/durable_child.py`、`tests/durable_test_support.py`：持久化、查询、故障、路径/编码回归与真实子进程测试。
- `tests/test_interface_*.py`：目录快照、权限/生命周期过滤、严格解析拒绝与适配器语义测试。
- `tests/test_async_tasks.py`：异步队列、并发、快照、权限、取消/超时/关闭、生命周期与持久化回归。
- `tests/test_async_grants.py`：任务授权校验与隔离、撤销/到期、等待/取消/重复拒绝、SQLite 认领阻断、阻塞回调、自动监控与错工具回归。
- `tests/test_async_resources.py`：自动/主动回收、活动/清理/等待者保护、容量拒绝、运行时缓存压缩、SQLite 历史与 Unknown 保留、失败/超时不重放回归。
- `tests/test_manifest.py`：Manifest 严格解析、绑定不匹配、注入拒绝、原子注册冲突与生命周期测试。
- `tests/test_process_backend.py`、`tests/process_synthetic_plugin.py`：真实合成子进程后端正常/并发/限制/故障注入（selector 创建/注册/select、管道暂时/永久 I/O、唤醒管道部分初始化、异常子类）/取消超时/撤权到期/启停/关闭/SQLite 不重放/资源回收回归与受信合成插件。
- `tests/test_core_contract.py`、`tests/core_ipc_worker.py`：合成 Core 契约与真实跨进程 IPC、异常帧、多连接同键争用、丢回包、SQLite 重启预检/不遮蔽/不重放、受管授权隔离、绑定代际失效/半帧、路径与 socket 身份/启动回滚、严格响应校验回归及 Core 子进程工作脚本。
- `tests/test_managed_sqlite_isolation.py`：阶段八 P1 跨重启受管 SQLite 归属隔离、v1 旧库兼容/无损迁移、并发原子认领、直接 runtime/manager/store 与 Core IPC/异步回退绕过、真实进程后端不重放与存储篡改拒绝回归。
- `tests/test_retention_governance.py`：阶段九 P1 运行时/管理器分级留存、等待/清理/运行中保护、候选同步、槽位墓碑与紧凑指纹、严格持久投影驱逐/保守回退、managed 隔离、失效授权压缩与容量淘汰、路由 LRU 回退、Unknown/重复/冲突/权限隔离/容量拒绝、四 profile 开关与容量余量、紧凑采集账本边界回归。

## 接入接口

默认纯内存：

```python
from tools_runtime import (
    Authorization, CancellationToken, ParamSpec, PluginSpec, ToolContext,
    ToolRequest, ToolRuntime, ToolSpec,
)

def handler(arguments, context: ToolContext):
    if context.cancellation.wait(0.1):  # True 表示已取消
        return None
    return {"echo": arguments["text"]}

runtime = ToolRuntime(cleanup_grace_s=0.5)
runtime.register_plugin(PluginSpec(
    plugin_id="demo",
    tools=(ToolSpec(
        tool_id="demo.echo",
        description="Echo text in memory.",
        parameters={"text": ParamSpec("string", min_length=1, max_length=40)},
        permissions=frozenset({"demo.write"}),
        handler=handler,
        default_timeout_s=1.0,
    ),),
    on_start=None, on_disable=None, on_uninstall=None,
))
runtime.start_plugin("demo")
receipt = runtime.invoke(
    ToolRequest("req-1", "demo.echo", {"text": "hello"}),
    Authorization.of("demo.write"),        # 必须显式传入授权
    timeout_s=0.5,                         # 可覆盖工具默认超时
    cancel_token=CancellationToken(),      # 上游可主动 cancel()
)
query = runtime.query_receipt("req-1", "demo.echo", Authorization.of("demo.write"))
runtime.disable_plugin("demo")
runtime.uninstall_plugin("demo")
```

显式启用本地 SQLite 持久化（只接受独立本地文件路径；构造时将相对路径绑定为确定的绝对路径，后续工作目录变化不影响读写；拒绝 `file:` URI、`:memory:`、NUL 及其他非字符串路径；带空格的正常文件名可正常使用）：

```python
from tools_runtime import SqliteStore, ToolRuntime

runtime = ToolRuntime(store=SqliteStore("/path/to/dedicated-tools.sqlite3"))
```

`PluginSpec` 的 `tools` 至少一个；`on_start`/`on_disable`/`on_uninstall` 为无参可调用对象或 `None`。处理函数签名为 `handler(arguments, context)`；`ToolContext` 提供 `tool_id`、`request_id` 和 `cancellation`。每个独立实例/进程仍需自行注册并启动相同声明后，才能调用或查询对应工具。

声明标识使用 `[A-Za-z][A-Za-z0-9_.:-]{0,127}`，请求标识使用 `[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}`，参数名使用 `[A-Za-z_][A-Za-z0-9_]{0,63}`。`ToolSpec.permissions` 只接受非映射的内置有限集合（`set`/`frozenset`/`list`/`tuple`），元素必须全部是合法权限标识，注册时快照；空集合合法，映射、生成器、字符串或混合非法元素整条声明返回 `INVALID_DECLARATION`。`Authorization` 同样只接受这些有限集合且要求全部元素合法；任何畸形结构都会使整份授权无效，不会部分放行。`ParamSpec` 支持 `string`/`integer`/`number`/`boolean`/`array`/`object`，约束包括 `required`、`choices`、`min_value`/`max_value`、`min_length`/`max_length`、`items`、`fields`。未知字段一律拒绝；布尔值不等同整数；数值必须有限；字符串必须是可 UTF-8 编码的合法 Unicode（含嵌套值中的孤立代理码位在创建占位/落库前返回 `INVALID_ARGUMENTS`）；数组必须是 Python `list`；不注入默认值。正常参数的规范化 JSON 与 SHA-256 指纹算法保持不变，合法非 ASCII 字符继续按 UTF-8 编码参与指纹。

### 生命周期

状态：`registered`、`starting`、`running`、`disabling`、`disabled`、`uninstalling`、`uninstalled`。工具仅在 `running` 时可调用或查询；过渡态的新调用返回 `TOOL_UNAVAILABLE`，并发生命周期操作返回 `PLUGIN_BUSY`。

- 注册：校验整个声明后原子注册；无效声明返回 `INVALID_DECLARATION` 且不留下部分状态；重复插件标识返回 `PLUGIN_ALREADY_REGISTERED`；工具标识冲突返回 `TOOL_ALREADY_REGISTERED`。
- 启动：`registered`/`disabled` 进入 `running`，调用一次 `on_start`；钩子异常回退到原状态并返回 `PLUGIN_START_FAILED`。已运行时重复启动返回 `ALREADY_RUNNING`，不重复调用钩子。
- 停用：`running` 先取消并等待在途调用收尾，再调用 `on_disable`，进入 `disabled`；钩子异常仍进入 `disabled`，返回 `PLUGIN_DISABLE_FAILED`。从 `registered` 停用不调用 `on_disable`；已停用重复停用返回 `ALREADY_DISABLED`。
- 卸载：`running` 时按顺序调用 `on_disable`、`on_uninstall`，否则只调用 `on_uninstall`；取消并等待在途调用后移除工具，进入 `uninstalled`。钩子异常仍完成卸载并返回 `PLUGIN_UNINSTALL_FAILED`；重复卸载返回 `ALREADY_UNINSTALLED` 且不再调用钩子。
- 插件标识和工具标识在单个运行时实例内永久保留，卸载后不可复用。卸载后调用返回 `TOOL_NOT_FOUND`，对已卸载插件启动/停用返回 `PLUGIN_UNINSTALLED`。

### 回执

`ToolReceipt` 固定字段：`request_id`、`tool_id`、`status`、`code`、`message`、`result`。失败/未知/摘要回执的 `result` 为 `None`。错误 `message` 为固定通用文案，不包含原始异常文本、参数值或取消原因。

成功 `result` 限定为 JSON 数据：`None`、`bool`、`int`、有限 `float`、`str`、`list`，以及键全为字符串的 `dict`。处理函数返回时立即校验并生成独立快照；每次回执（包括首次调用、并发重复和缓存重放）都重新深拷贝该快照，处理函数继续持有原对象或任一调用方修改自己的 `result` 都不会影响缓存与其他回执。不支持的结果（元组、集合、非字符串键、NaN/Infinity、自定义对象、循环引用等）按 `TOOL_FAILED` 稳定失败并缓存，重试同一 `request_id` 不会再次执行处理函数。

受信 handler/后端可抛出 `ToolExecutionError("TOOL_FAILED")` 或 `ToolExecutionError("OUTCOME_UNKNOWN")`（仅允许这两个内置固定字符串码，不携带原始详情）选择固定失败或不确定回执；`code` 是只读属性，构造时拒绝其他值/类型。运行时边界不信任可变/子类覆盖属性：仅接纳 `type(code) is str` 且属于上述固定码的值，其余（`"OK"`、非法码、属性读取抛异常、绕过构造的实例等）统一安全归为 `TOOL_FAILED`，不会伪造成功、触发回执查表异常或阻止请求 finalize；重试与停用均可退出。其他异常仍统一为 `TOOL_FAILED`。P2 进程后端内部使用该固定信号区分明确业务失败与结果不明。

`status/code`（内存及持久执行）：`ok/OK`、`denied/PERMISSION_DENIED`、`invalid/INVALID_REQUEST` 或 `INVALID_ARGUMENTS`、`not_found/TOOL_NOT_FOUND`、`unavailable/TOOL_UNAVAILABLE`、`conflict/REQUEST_CONFLICT`、`failed/TOOL_FAILED`、`timeout/TIMEOUT`、`cancelled/CANCELLED` 或 `PLUGIN_STOPPED`。结果正文被回收后的内存记录重复命中返回 `terminal_summary/<原终态码>`（`result=None`、固定回收摘要文案，保留原终态 `code`，不伪装成普通 `ok/null`、绝不重放）；持久模式另有：`terminal_summary/<已存终态码>`、`unknown/OUTCOME_UNKNOWN`（已有持久占用但无可信终态）、`unknown/TERMINAL_WRITE_FAILED`（本实例已执行但终态写入失败）、`storage_error/STORAGE_UNAVAILABLE` 或 `STORE_UNTRUSTED`（认领/读取失败，未执行）。

`LifecycleReceipt` 固定字段：`plugin_id`、`status`、`code`、`message`、`state`、`tools`；`status` 为 `ok` 或 `error`，`to_dict()` 将 `tools` 转为列表。

只读查询返回 `ReceiptQuery`，固定字段：`request_id`、`tool_id`、`state`、`status`、`code`、`message`、`result_available`（始终为 `False`，不携带结果正文）。`state` 可为：`terminal`（`status/code` 为原终态摘要）、`unknown`（无可信终态）、`not_found`（该工具下无记录，含同 ID 属于其他工具的情况）、`denied`、`tool_not_found`、`tool_unavailable`、`invalid_request`、`storage_error`（`code` 为 `STORAGE_UNAVAILABLE` 或 `STORE_UNTRUSTED`）。跨实例重试终态请求返回 `status="terminal_summary"` 与已存终态 `code`，`result=None`，明确区别于原实例首次返回的成功结果。

## 权限、校验与内存幂等

调用顺序固定为：请求信封与超时校验 → 工具存在且插件 `running` → 授权检查 → 参数严格校验 → 本地幂等查表 →（显式持久化时）持久占用。授权必须为合法结构的 `Authorization`；缺失、非该类型、结构畸形或无所需权限一律 `PERMISSION_DENIED`，默认拒绝，畸形授权即使面对零权限工具也拒绝。权限、参数、工具可用性失败不会创建幂等记录、不会持久占用，也不会执行处理函数。

默认内存模式的幂等范围仅限当前 `ToolRuntime` 实例的内存生命周期。键为全局 `request_id`；请求指纹为 `(tool_id, 规范化参数 JSON)`，授权、超时和取消令牌不参与指纹，但每次调用仍先做当前权限与可用性检查：

- 相同键、相同指纹且已完成（含失败、超时、取消）：返回等价的终态回执（成功结果使用新的隔离副本），不再次执行。
- 相同键、相同指纹且仍在途：同实例并发调用等待首个执行结束并复用其回执，不再次执行；并发重复调用自身的 `timeout_s`/`cancel_token` 不改变首个执行的控制。
- 相同键、不同工具或不同参数：立即返回 `REQUEST_CONFLICT`，不执行，也不会干扰在途的首个调用。
- 无权限、工具未运行或已卸载时不返回缓存结果，分别得到权限/可用性/未找到回执；缓存不能绕过权限或生命周期检查。

内存幂等记录不长期保存 `canonical_arguments` 明文 JSON：`_RequestRecord.fingerprint` 与异步管理器任务记录只保存规范化参数的 SHA-256 定长十六进制摘要，与 SQLite `tool_requests.fingerprint` 使用同一算法且不二次散列（指纹算法与既有 ID 不重算；schema v2 仅在写路径为旧 v1 库无损添加 `ownership` 列，旧行保持 NULL，不伪造归属）；参数比较、跨管理器/直调冲突判定均基于该摘要。阶段九槽位墓碑把同一完整 SHA-256 摘要以 32 字节紧凑字节保存，`.fingerprint` 属性按需还原为完整 64 位小写十六进制字符串（不截断、不改 SQLite 格式/接口，管理器槽位可复用运行时槽位同一字节对象）；默认未回收/未封存记录仍保留原字符串字段。结果正文被管理器主动回收后，同实例内存重复命中返回上述 `terminal_summary/<原终态码>` 摘要（`result=None`），`query_receipt` 仍返回 `terminal` 且 `result_available=False`、保留原终态状态与 `code`；绝不重放处理函数。默认未回收时旧内存/同步/JSON 行为保持不变。

## 显式 SQLite 持久化与恢复

启用方式仅为构造 `ToolRuntime(store=SqliteStore(path))`。`SqliteStore` 使用 Python 标准库 SQLite，默认 `busy_timeout_s=5.0`，只接受本地文件路径。数据库必须是本运行时专用文件；默认不创建任何数据库，不静默退回内存。

### 占用与终态写入

1. 通过前述权限、参数、工具可用性校验后，实例先在本地登记占位记录；随后在短 `BEGIN IMMEDIATE` 事务中检查并插入 `phase='claimed'` 行（或读取已有行），提交后**才**启动处理函数。插入时同时写入最小归属标记：原始 `Authorization`/未受管任务为 `ownership='unmanaged'`，受管 `TaskAuthorization` 任务为 `ownership='managed'`，在原子认领时即持久生效；不落库授权、grant、权限、原始参数或结果正文。处理函数运行期间不持有数据库连接或锁。
2. 同一 `request_id` 在共享同一数据库的多个实例/进程间原子竞争：仅认领成功者执行。已有 `ownership='managed'` 行对任何认领（原始授权、同名/其他受管授权、另一管理器、重启实例）均返回受保护冲突（运行时 `REQUEST_CONFLICT`），不读取旧摘要/旧 Unknown/旧结果、不泄露工具或参数匹配、不执行 handler。已有 legacy v1 或 `ownership=NULL` 行失败闭合为 `STORE_UNTRUSTED`，不接管、不重放。已有 `unmanaged` 行保持普通未受管语义：相同请求 `claimed` 返回 `unknown/OUTCOME_UNKNOWN`、`terminal` 返回无正文终态摘要；不同工具或参数返回 `REQUEST_CONFLICT`；新受管任务碰撞任何已有行不接管旧行、不重放。等待/接管/执行规则见下条。
3. 处理函数结束（成功、失败、超时、取消、插件停止）后，先在短事务中写入 `phase='terminal'` 与稳定终态码（`OK`、`TOOL_FAILED`、`TIMEOUT`、`CANCELLED`、`PLUGIN_STOPPED`），且必须与已认领行的 `ownership` 完全匹配，再完成本实例回执与等待者唤醒。`finish_terminal(..., ownership=...)` 的默认值与显式 `None` 只兼容旧的 `unmanaged` 调用，绝不通配 `managed`；受管行必须显式传入 `ownership='managed'`。漏传、传 `None`、传错归属或行被篡改均返回 `STORE_UNTRUSTED`，原 `claimed` 行保持不变且不误判成功。这是存储一致性保护，不是持有数据库文件写权限时的身份认证：能直接改写 SQLite 文件者可绕过 API 或篡改行，仍需依赖本地文件权限与可信存储边界。写入失败不能返回成功/失败终态：本实例返回并缓存 `unknown/TERMINAL_WRITE_FAILED`，持久行仍为 `claimed`。进程后端遇到异常退出/协议错误等结果不明时，运行时不写入终态（不伪造 `TOOL_FAILED`），直接返回 `unknown/OUTCOME_UNKNOWN` 并保留 `claimed` 行，见后文 P2 章节；重试只得到受保护冲突或 Unknown，不会自动重放。
4. 不设租约、过期或自动接管：实例崩溃、重启、超时或终态写入失败导致缺少可信终态时，该行保持 `claimed`；查询返回 `state="unknown"`，重试返回 `unknown/OUTCOME_UNKNOWN`，绝不会自动再次运行处理函数。需要再次尝试副作用时必须由上游明确决定并使用新 `request_id`；本机制不能解决那个新请求可能带来的重复副作用。
5. 同实例的既有行为尽量保留：同实例在途重复调用仍等待并拿到本实例完整结果（含 `result`）；同实例已完成重试仍返回本地完整成功回执。跨实例/重启后普通未受管任务只返回状态摘要，原结果正文从不落库；受管任务在 SQLite 只有最小归属标记与终态码/指纹，跨重启/跨实例不向原始授权或新授权返回摘要/Unknown/工具映射，只返回 `not_found`/冲突/拒绝，不恢复任务、不重放。持久模式同实例已持久化的本地终态缓存仍保持该语义（受管任务仍需在管理器内存内由同一有效 grant 访问）；新请求、新实例调用及只读查询均以存储为准，存储故障不会启动处理函数或退回内存执行。

受管归属隔离覆盖直接 `runtime.query_receipt`/`invoke`、Core IPC `query_task`/`cancel_task`/`submit_task` 预检、异步管理器 `query_task`/`wait_task`/`cancel_task`/提交回退、共享同一 SQLite 的另一个管理器以及重启后同名新 grant：`ownership='managed'` 行的只读查询/解析投影（`lookup`/`lookup_invocation`/`lookup_tool_id`）不返回工具 ID、指纹、阶段、终态码或结果；原始授权查询返回 `not_found`，提交预检在验证前直接 `PERMISSION_DENIED`/`REQUEST_CONFLICT` 且零执行；新管理器同名 grant 查询/取消返回 `not_found`，提交碰撞最终由原子 claim 返回冲突且零执行。`TaskAuthorization` 路径仍永不回退 SQLite。旧 v1 库与 `ownership=NULL` 行不伪造归属：只读查询不改库并拒绝（`STORE_UNTRUSTED`），首次写路径迁移添加 `ownership` 列并保留旧行 NULL，旧行继续失败闭合且不重放；新受管任务必须走新原子 claim 写入 `managed`。

不宣称跨进程或跨系统 exactly-once：同一数据库内的占用机制用于避免同一 `request_id` 被自动重复执行，但数据库被删除/替换/回滚到旧备份、调用方换新 ID 重试、插件自身重试副作用或不可信存储篡改都不在保证范围内。

### 超时与取消的副作用含义

持久模式仍保留 `TIMEOUT`、`CANCELLED`、`PLUGIN_STOPPED` 作为可信终态码（前提是终态写入成功）。这些码只表示运行时的等待/调度状态：请求在截止或取消时被停止等待并持久化为该终态，**不表示处理函数没有产生副作用**；处理函数可能已提交部分效果，或在忽略取消时继续产生迟到副作用。重试同一 `request_id` 只会得到该持久终态摘要，不会再次执行；需要确认实际副作用时必须由上游对账。

### 只读查询与权限隔离

`query_receipt(request_id, tool_id, authorization)` 只读、不占用、不执行：

- 先校验标识 → 当前实例中工具已注册且插件 `running` → 显式 `Authorization` 通过工具所需权限；失败时返回对应拒绝/不可用状态，且在权限拒绝、工具缺失/不可用、无效请求时不会访问存储。
- 持久模式查询以只读 SQLite 连接（`mode=ro` 与 `query_only`）读取；先检查 `request_id` 的归属：`managed` 行返回 `not_found`（不泄露工具/状态/摘要/Unknown，即使同进程缓存也仅允许原管理器 grant 路径访问），legacy v1 或 `ownership=NULL` 行返回 `storage_error/STORE_UNTRUSTED`（失败闭合），`unmanaged` 行再按 `request_id + tool_id` 过滤；对无权限工具、未注册/停用工具或同 ID 属于其他工具的情况不返回任何终态信息（同工具查询其他工具占用过的 ID 得到 `not_found`）。直接运行时查询不使用内存缓存绕过存储归属检查，也不读取本实例缓存作为存储故障的降级。
- 查询不创建数据库、不初始化 schema、不写入行；数据库文件不存在且父目录存在时返回 `not_found`，父目录缺失返回 `storage_error`，已有文件无法读取/损坏/不匹配时返回 `storage_error`。删除数据库文件等价于清空该存储的全部回执记录。
- 查询结果始终 `result_available=False`；`terminal` 只含原 `status` 与稳定 `code`，不含参数或结果正文。

### 存储数据、隐私与删除边界

`tool_requests` 表仅存六列：`request_id`、`tool_id`、`fingerprint`（校验后规范化参数的 SHA-256 十六进制摘要）、`phase`（`claimed`/`terminal`）、`outcome_code`（终态码）、`ownership`（`unmanaged`/`managed`，旧库遗留行可为 `NULL`）。**不落库**原始参数、结果正文、授权对象、grant_id、权限列表、异常文本、密钥或处理函数对象；`ownership` 是最小归属隔离标记，不恢复授权、不是持久授权凭据。`PRAGMA user_version=2` 标记新 schema，且要求库中仅存在这一张精确预期 DDL 的表及该表由 SQLite 自动生成的主键索引（精确对象名匹配；任何额外表/索引/视图/触发器，包括 `sqliteX...` 这类名称，都会拒绝）。**v1 旧库迁移/兼容边界**：只读查询只识别 v1 schema 并返回失败闭合 `STORE_UNTRUSTED`，绝不修改旧库；写路径（`claim`/新请求调用）在短 `BEGIN IMMEDIATE` 事务中校验原 v1 DDL 后执行 `ALTER TABLE tool_requests ADD COLUMN ownership TEXT CHECK (...)` 并设 `user_version=2`，旧行保持 `ownership=NULL`（不伪造归属、不重算指纹/不改 phase/outcome），校验 v2 DDL 后提交；迁移后旧行仍失败闭合，新任务按所属调用写入 `unmanaged`/`managed`。旧版程序打开 v2 库会因版本/DDL 不匹配拒绝，不会降级重写。损坏文件、非 SQLite 文件、schema 不匹配、额外对象、所访问行字段/ownership 非法或终态写入归属不匹配均返回 `STORE_UNTRUSTED`，拒绝执行/查询且不误判成功；无法打开、只读、锁超时或磁盘写入错误返回 `STORAGE_UNAVAILABLE`。`finish_terminal` 漏传/`None` 归属不能把 `managed` claimed 行写成终态；这属于存储一致性保护，不是持有数据库文件写权限时的身份认证，也无法发现保持合法外观的数据替换、整库替换或使用另一个合法 schema 数据库冒充，需要依赖本地文件权限与可信存储边界。

可信范围是能调用本运行时并使用同一数据库文件的本地上层调用方；权限判断仍由调用方显式传入的 `Authorization` 表达，数据库本身不是多租户或加密存储。`request_id` 与 `tool_id` 明文存储，摘要不可逆但可能被枚举比对，请把数据库放在合适的本地私有目录并控制文件权限。备份、复制或恢复旧数据库可能回滚回执状态并允许同一 ID 再次执行；删除数据库会丢失全部占用与终态记录。本实现不提供自动保留期、清理、压缩、加密或跨数据库对账；备份/删除应在运行时停止后一致执行，不将旧备份恢复到已删除/已撤权的范围。

## 进程内 JSON 接口适配器（T 实验接口）

本节接口属于 T 系列实验接口，**不声称是正式 Core/DSH 协议**：只在当前 Python 进程内调用，不开端口或服务，不做自动决策、调度策略、任务分发或动态装载，也不接入现有产品。调用身份与权限由上游负责；宿主必须在消息外显式传入当前 `Authorization`、可选 `CancellationToken` 与 `timeout_s`。执行/查询沿用运行时 `request_id` 和原有幂等、Unknown、SQLite 持久化逻辑，不建立第二套执行器或幂等表。

### 公共只读工具目录

`ToolRuntime.list_tools(authorization) -> list[dict]` 与 JSON 操作 `list_tools` 使用同一实现：每次调用按当前插件 `running` 状态与显式授权过滤，按 `tool_id` 稳定升序返回，不返回未启动、停用、卸载或无权工具；撤权、停用、卸载立即影响后续目录、调用与查询。非 `Authorization` 对象返回空目录；`Authorization` 结构畸形时按既有规则整份拒绝（目录为空）。目录条目字段：

- `tool_id`、`description`、`plugin_id`。
- `permissions`：已声明权限 ID 的有序列表（不是宿主授权，也不回显宿主 grants）。
- `default_timeout_s`：工具声明的默认超时。
- `parameters`：顶层 `{type: "object", unknown_fields: "reject", fields: {...}}`；每个字段描述符固定包含 `type`、`required`、`choices`（列表或 `null`）、`min_value`、`max_value`、`min_length`、`max_length`、`items`（数组元素递归描述符或 `null`）、`fields`（对象字段递归映射或 `null`）、`unknown_fields`（对象为 `"reject"`，其他类型为 `null`）。字段映射按名称排序，未知字段规则在顶层及每个嵌套对象显式声明。

目录完全由注册时校验并保存的 `_Tool`/`ParamSpec` 快照重新构造纯 JSON 值；不包含 handler、内部引用、宿主授权或上下文。修改注册时传入的原参数/嵌套字段/权限列表，或修改返回的目录对象，都不会改变运行时快照、后续目录或实际参数校验；每次返回都是新的独立副本。注册时会直接用实际将公开的目录描述符做严格 JSON/UTF-8 编码检查：描述含孤立代理码位、嵌套字符串 `choices` 不可 UTF-8 编码、整数约束/枚举超出 Python JSON 整数编码上限等情况会使整条插件声明原子返回 `INVALID_DECLARATION`，不注册、不占用插件/工具 ID，也不会影响其他正常工具继续出现在目录中；合法 Unicode 描述与选项正常接受。该注册校验不改变处理函数执行后结果无法编码时专用的 `RESPONSE_SERIALIZATION_FAILED` 语义。

### 适配器与消息字段

```python
import json
from tools_runtime import Authorization, CancellationToken, ToolInterfaceAdapter

adapter = ToolInterfaceAdapter(runtime, max_message_bytes=65536, max_depth=32)
response_text = adapter.handle(
    json_message,                              # str 或严格 UTF-8 bytes
    Authorization.of("demo.run"),              # 仅宿主在消息外提供
    cancel_token=CancellationToken(),          # 可选；仅 invoke 使用
    timeout_s=0.5,                             # 可选；仅 invoke 使用
)
response = json.loads(response_text)
```

`handle` 始终返回可 UTF-8 编码的 JSON 字符串；输入上限默认 65,536 UTF-8 字节、嵌套深度 32，均可在构造时以正整数调整。请求必须是单层 JSON object，协议版本固定为 `version: 1`，公共字段：

- `version`：整数 `1`；缺失/错误类型返回 `INVALID_MESSAGE`，其他整数返回 `UNSUPPORTED_VERSION`。
- `operation`：`"list_tools"`、`"invoke"` 或 `"query_receipt"`；未知字符串返回 `UNSUPPORTED_OPERATION`，不开放管理操作。
- `message_id`：与响应关联的标识，格式同运行时请求 ID（`[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}`）。

操作字段严格限定（多余字段包括请求内伪造的 `authorization` 一律 `UNKNOWN_FIELD`，零调用）：

- `list_tools`：仅公共字段。
- `invoke`：公共字段 + `request_id`（字符串）、`tool_id`（字符串）、`arguments`（JSON object）。运行时仍按既有规则校验标识与参数并写入原有幂等记录。
- `query_receipt`：公共字段 + `request_id`、`tool_id`（字符串）；不接受 `arguments`。

请求字段 JSON 类型错误返回 `INVALID_MESSAGE`；字符串标识的格式/内容校验继续由运行时执行并保留其原有 `invalid_request` 回执/查询语义。`authorization`、`cancel_token`、`timeout_s` 只接受宿主参数：缺失或非 `Authorization` 返回 `INVALID_HOST_AUTHORIZATION`；非法取消令牌或非法超时（非正、非有限、超过 `threading.TIMEOUT_MAX`）返回 `INVALID_HOST_CONTROL`；这些拒绝均发生在运行时调用前。`timeout_s` 仅对 `invoke` 生效，其他操作忽略但同样校验合法性。

响应 envelope 固定包含 7 个字段：

```json
{
  "version": 1,
  "operation": "invoke",
  "message_id": "m-1",
  "ok": true,
  "request_id": "req-1",
  "result": {},
  "error": null
}
```

- `ok=true` 表示适配层成功处理了消息；`result` 为目录列表、`ToolReceipt.to_dict()` 或 `ReceiptQuery.to_dict()`，保留运行时的终态摘要、`unknown`、冲突、拒绝、失败、超时/取消等全部语义（语义失败仍是 `ok=true` 的运行时回执，不是协议错误）。
- `ok=false` 表示协议/宿主上下文/响应序列化失败；`result` 为 `null`，`error` 固定为 `{code, message}`。`operation` 仅在参数为已知操作时回显，`message_id`/`request_id` 仅在格式有效时回显；其余为 `null`，不回显未知操作、无效标识、字段值、参数、异常或堆栈。
- 稳定错误码：`INVALID_MESSAGE_TYPE`、`INVALID_ENCODING`、`MESSAGE_TOO_LARGE`、`MESSAGE_TOO_DEEP`、`MALFORMED_JSON`、`DUPLICATE_KEY`、`NON_FINITE_NUMBER`、`INVALID_MESSAGE`、`UNSUPPORTED_VERSION`、`UNSUPPORTED_OPERATION`、`UNKNOWN_FIELD`、`INVALID_HOST_AUTHORIZATION`、`INVALID_HOST_CONTROL`、`RESPONSE_SERIALIZATION_FAILED`、`INTERNAL_ERROR`。所有错误消息为固定通用文案。

严格解析在调用运行时前完成：拒绝非 str/bytes 输入、非法 UTF-8 或含孤立代理码位的 Python 字符串、超字节/超嵌套上限、语法错误或顶层非 object、任意层级重复键、`NaN`/`Infinity`/溢出浮点、未知字段/操作/版本与错误类型；拒绝路径均不创建占位、不落库、不调用处理函数，同 ID 后续合法请求不受影响。对 `str` 输入先用字符数作廉价上限判断（UTF-8 每字符至少占 1 字节，明显超限时不先做全量编码分配），通过后再严格编码并精确按 UTF-8 字节数限制；`bytes` 直接按字节数限制。

若处理函数已执行而运行时回执中的成功结果无法序列化为合法 UTF-8 JSON（例如超大整数或孤立代理码位结果），适配器返回 `ok=false`、`error.code="RESPONSE_SERIALIZATION_FAILED"`，与 `ok=true` 的 `failed/TOOL_FAILED` 工具执行失败明确区分；适配器不会重放处理函数。相同 `request_id` 重试仍受运行时幂等记录约束（通常再次得到该响应序列化错误，处理函数调用次数不增加）；可另用 `query_receipt` 查看运行时终态摘要。

### 信任边界与接口限制

上游是受信的同进程调用方：它负责认证调用身份、选择当前授权并实施本地访问控制。该进程内 JSON v1 适配器本身不提供传输层认证、签名、加密、多租户隔离、服务端口、跨进程/跨主机传输或正式 JSON-RPC 规范（本地跨进程合成 Core 契约见 P3 章节，其本身仍非正式 A–T/Core 协议）；消息正文按不可信输入严格解析。适配器不改变运行时边界：取消为协作式，超时/取消不能证明无副作用，持久化 `unknown` 不自动重放，SQLite 查询/调用语义与前述章节一致。

## 异步任务执行管理（宿主 API）

`AsyncTaskManager` 是宿主进程内公共 API；JSON v1 适配器不暴露异步管理或 Manifest 管理操作。管理器复用 `ToolRuntime` 的参数/权限校验、执行、幂等、SQLite 与生命周期逻辑，不建立第二套幂等或持久化存储。

```python
from tools_runtime import AsyncTaskManager, Authorization, ToolRequest

auth = Authorization.of("demo.write")
manager = AsyncTaskManager(
    runtime,
    max_concurrency=2,       # 1..256，固定工作线程数
    max_queue_size=16,       # 正整数，等待队列上限
    shutdown_timeout_s=1.0,  # 关闭等待上限
    max_terminal_history=None,  # 可选：保留完整数据的最近终态任务数，None 保持旧行为
    max_tracked_tasks=None,     # 可选：任务记录总容量，None 不限制
    clock=None,                 # 可选：授权到期时钟，默认 time.monotonic
)
submitted = manager.submit_task(
    ToolRequest("req-1", "demo.echo", {"text": "hi"}),
    auth,                             # 仅宿主显式传入；旧 Authorization 调用保持兼容
    timeout_s=None,                   # 可选执行超时覆盖
)
status = manager.query_task("req-1", "demo.echo", auth)
status = manager.wait_task("req-1", "demo.echo", auth, timeout_s=2.0)
cancelled = manager.cancel_task("req-1", "demo.echo", auth)
shutdown = manager.shutdown(timeout_s=1.0)

# 可选任务授权：仅宿主可颁发/撤销；名称只是标签，不构成身份
grant = manager.issue_task_authorization(
    auth, name="ops", expires_in_s=30.0
)
granted = manager.submit_task(
    ToolRequest("req-grant", "demo.echo", {"text": "hi"}), grant
)
revocation = manager.revoke_task_authorization(grant)
stats = manager.stats()
reclaimed = manager.reclaim(keep_terminal=0)
```

- **提交与快照**：`submit_task` 非阻塞。`authorization` 可为旧的 `Authorization`（保持原有权限快照语义）或宿主签发的 `TaskAuthorization`；校验请求标识、授权、超时、工具/插件当前 `running`、权限与参数；提交时复制规范化参数、选定超时、授权/所需权限快照及插件代际（generation）。参数比较指纹只保留规范化参数的定长 SHA-256 摘要，不永久保留 canonical 明文 JSON。执行时由运行时重新校验工具可用性、权限、参数与插件代际。拒绝不占用 `request_id`/队列/线程：`TaskStatus.state="rejected"`，`accepted=False`，保留稳定 `code`（`INVALID_REQUEST`、`INVALID_ARGUMENTS`、`PERMISSION_DENIED`、`TOOL_NOT_FOUND`、`TOOL_UNAVAILABLE`、`REQUEST_CONFLICT`、`QUEUE_FULL`、`CAPACITY_EXCEEDED`、`SHUTTING_DOWN`）。
- **FIFO、队列与并发**：固定 `max_concurrency` 个守护工作线程从有界 FIFO 队列取任务，不为每次提交新建管理线程；未完成任务总数上限为 `max_concurrency + max_queue_size`，并发槽全忙时等待队列最多 `max_queue_size`。队满明确返回 `QUEUE_FULL`，不调用处理函数。管理锁只在入队、状态转换和队列操作时短持，绝不在处理函数运行期间持有。
- **重复与冲突**：管理器已知的相同 `request_id`、相同工具、相同规范化参数指纹且**授权匹配**时返回当前状态且 `accepted=True, duplicate=True`，不新增队列项、不重复执行；相同 `request_id` 不同工具/参数立即拒绝为 `REQUEST_CONFLICT`。若旧记录属于 `TaskAuthorization` 任务而调用方使用原始 `Authorization`、其他授权或已撤销/过期授权，则在读取旧详情前统一拒绝为 `PERMISSION_DENIED`（不泄露冲突/摘要/回执），同名新授权不能恢复旧任务；旧 `Authorization` 任务的重复/冲突仍按旧行为。与同步调用或 SQLite 已有占用的同键语义继续由运行时幂等/冲突/摘要机制决定。处理函数异常返回脱敏的 `failed/TOOL_FAILED` 终态回执，不重复执行。
- **状态与权限**：`TaskStatus` 含 `request_id`、`tool_id`、`state`（`queued`/`running`/`terminal`/`rejected`/`denied`/`not_found`/`tool_not_found`/`tool_unavailable` 或运行时查询状态）、`status`、`code`、`message`、`accepted`、`duplicate`、`cancel_requested`、`result_available`、`receipt`（终态回执副本或 `null`）、`reclaimed`（终态重数据是否已回收，默认 `False`）。回收后的终态任务记录返回 `state="terminal"`、`status="terminal_summary"`、保留原终态 `code`、`result_available=False`、`reclaimed=True`、`receipt.result=None`；未回收记录保持原 `status/code/message` 与完整结果。对旧的 `Authorization` 任务，`query_task`/`wait_task`/`cancel_task` 继续按显式 `Authorization` 是否覆盖任务权限快照鉴权；无权返回 `denied/PERMISSION_DENIED` 且不带任务详情或回执，`tool_id` 不匹配或本管理器没有该 `request_id` 记录时安全回退只读 `runtime.query_receipt`（按请求工具当前可用性/权限得到摘要，不带正文、不等待、不修改或取消任何任务）。对由 `TaskAuthorization` 提交的任务，见下节隔离规则：不接受原始 `Authorization`、其他授权、已撤销或过期授权读取/操作。`wait_task` 等待到终态或 `timeout_s` 到期，到期返回当前非终态快照且不取消任务；等待期间若授权失效，会在唤醒后重新校验并返回 `denied/PERMISSION_DENIED`，不返回结果。默认配置（`max_terminal_history=None`）下管理器保留终态任务记录与完整回执副本（`ok` 全量回执 `result_available=True`，返回时深拷贝）直到管理器对象销毁；可选资源治理会保留最小指纹/终态摘要并回收重数据，见后文。
- **取消与生命周期**：排队任务取消立即移出队列并进入 `terminal/cancelled/CANCELLED`，释放队列容量；运行中取消设置 `cancel_requested=True`，`cancel_task` 非阻塞返回当前状态，并把取消回调派发到管理器启动时固定的取消工作线程（最多 `max_concurrency` 个，随管理器关闭回收，不按调用/关闭次数无限建线程）。停用或卸载插件时，管理器立即将对应排队任务原子取消为 `terminal/cancelled/PLUGIN_STOPPED`，运行中任务由运行时 `_stop_in_flight` 取消；插件代际守卫保证已取出但尚未进入运行时的旧任务在停用/重启后返回 `PLUGIN_STOPPED` 而绝不执行，卸载后工具不存在也不会执行旧任务。任务记录在插件停用/卸载后仍可按权限快照查询既有终态。
- **不合作/阻塞回调与并发上限**：运行时的超时/取消回执可能先于不合作处理线程退出返回；插件的 `context.cancellation.add_callback(...)` 也可能阻塞同步取消回调链。管理器的并发槽会一直占用到真实运行时处理线程退出（`worker_exited`）且已排队的取消回调派发返回（`cancel_done`），因此阻塞回调或未退出线程都不会让槽位提前释放、实际执行线程数突破 `max_concurrency`。此时任务可先显示 `TIMEOUT`/`CANCELLED` 终态，但对应槽位被隔离，后续任务保持在队列中；处理线程退出且回调放行后槽位自动恢复。不会强制杀死 Python 线程。
- **有界关闭**：`shutdown(timeout_s=None)` 幂等；先建立 deadline，再关闭提交、取消全部排队任务，并在管理锁内为运行中任务设置 `cancel_requested=True`、排入固定取消工作线程异步执行取消回调，绝不在关闭调用线程同步执行可能阻塞的插件回调。`ShutdownReceipt` 字段：`status`（`ok`/`timeout`）、`code`（`SHUTDOWN_COMPLETE`/`SHUTDOWN_TIMEOUT`）、`message`、`canceled_queued`、`canceled_running`、`unfinished_tasks`、`lingering_workers`。`unfinished_tasks` 是尚未收尾的活动执行槽；`lingering_workers` 统计处理线程未退出、取消回调派发未返回或任务仍 `running` 的滞留项。取消回调阻塞时在期限内返回 `SHUTDOWN_TIMEOUT`（`cancel_requested` 仍准确为真）；回调放行后可再次调用 `shutdown` 有界等待任务/线程收尾并返回 `SHUTDOWN_COMPLETE`。关闭移除生命周期监听、通知到期监控线程退出，并在剩余期限内 join 固定执行/取消线程与监控线程；重复调用不再派生线程。关闭不会解除未退出线程/阻塞回调对并发槽的占用。
- **SQLite 重启与 Unknown**：异步任务复用运行时持久占用/终态写入。普通未受管 `Authorization` 任务的 SQLite 行为保持兼容：新运行时/管理器原始 `Authorization` 提交相同 `request_id` 时由 SQLite 返回 `terminal_summary` 不重放，不同参数返回 `REQUEST_CONFLICT`，已有 `claimed` 占用返回 `OUTCOME_UNKNOWN`；`query_task`/`wait_task`/`cancel_task` 无内存记录时回退只读查询得到摘要/Unknown。受管 `TaskAuthorization` 任务在原子认领时写入 `ownership='managed'`，重启后新运行时/管理器即使使用原始 `Authorization` 或同名新 grant，`query_task`/`wait_task`/`cancel_task` 也不会读取该 SQLite 摘要/Unknown/工具映射（新管理器无记录返回 `not_found`、原管理器已拥有受管记录时原始/其他 grant 返回 `denied/PERMISSION_DENIED`）；直接 `runtime.query_receipt`/`invoke` 对 managed 行分别返回 `not_found`/`REQUEST_CONFLICT`；原始授权提交相同或错误工具/参数由 Core 预检或原子 claim 拒绝且零执行、不带旧摘要；新 grant 提交碰撞 managed 行返回 `REQUEST_CONFLICT` 且零执行。SQLite 指纹算法保持既有规范化参数 SHA-256 十六进制摘要，不因内存层改用定长摘要而二次散列或破坏已有库；旧 v1/ownership=NULL 行只读失败闭合 `STORE_UNTRUSTED`，首次写路径无损迁移保留旧行 NULL，不伪造归属。排队任务、任务记录与 `TaskAuthorization` 不落库，重启后不会恢复或执行旧队列，也不会恢复旧授权。`TaskAuthorization` 任务在 SQLite 认领事务阻塞期间被撤销/到期时，守卫阻止 handler 启动，并把已认领行完成写为终态 `CANCELLED`（若终态写入失败仍按 Unknown/TERMINAL_WRITE_FAILED 处理）；`TaskAuthorization` 调用绝不回退读取 SQLite 摘要。

### 宿主可选任务授权（P1）

`TaskAuthorization` 是宿主通过管理器创建的可撤销、可限定有效期的任务授权能力；默认仍是普通 `Authorization` 调用，不启用也不影响原有 67 项行为。管理权只在宿主：`issue_task_authorization(authorization, *, name=None, expires_in_s=None)` 仅接受合法的 `Authorization`（沿用其最小权限，空权限合法但仍受工具所需权限检查），`name` 只是非空标签，不参与身份判断，`expires_in_s` 必须是合法正有限超时（不超过 `threading.TIMEOUT_MAX`）；管理器关闭后拒绝颁发。`TaskAuthorization` 公开字段为 `grant_id`（含随机命名空间的唯一不透明标识，避免跨管理器裸字符串碰撞）、`name`、`authorization`、`expires_at`（管理器时钟上的绝对到期点或 `None`）与只读 `permissions`；内部携带不可由消息/清单伪造的宿主令牌。JSON v1 消息、Manifest 和 `ToolRequest` 参数都不能颁发、撤销或扩展授权；伪造/其他管理器签发/已撤销/已过期/名称相同的新授权对象均不能访问旧任务。

- **绑定、隔离与可见性**：用 `TaskAuthorization` 提交的任务绑定到该授权的唯一 `grant_id` 与权限快照。查询、等待、取消与重复提交必须同时满足：调用方传入同一管理器签发的同一个有效 `TaskAuthorization`（身份为对象/令牌及 `grant_id`，不是 `name`）、该授权未撤销且未过期、其内含 `Authorization` 覆盖任务所需权限。原始 `Authorization`、其他授权、已撤销/过期授权、伪造/外部授权、错工具请求都不会读取任务详情/回执或取消任务：授权不匹配统一返回 `denied/PERMISSION_DENIED`；有效授权但本管理器无对应任务（或请求 `tool_id` 不匹配）返回 `not_found/REQUEST_NOT_FOUND`，不借助其他工具权限或运行时/SQLite 回退探测存在性；`TaskAuthorization` 查询/等待/取消从不回退到 `runtime.query_receipt` 读取旧持久摘要。旧 `Authorization` 任务与旧调用保持原权限快照/只读回退语义，但 `TaskAuthorization` 不能读写旧的 `Authorization` 任务，原始 `Authorization` 也不能读写 `TaskAuthorization` 任务。重名新授权因获得新 `grant_id` 永远不能恢复旧任务；回收后的最小墓碑仍保留原 `grant_id` 绑定。受管任务在运行时带有独立不透明所有权 token 与受保护标志，并在 SQLite 原子认领时持久写入 `ownership='managed'`：它不接管任何已存在的内存 `_requests` 或 SQLite 记录（无论来自旧授权、其他管理器、旧 v1 行还是重启前），碰撞时在运行时阶段返回 `conflict/REQUEST_CONFLICT`（不带旧摘要、旧结果或旧 Unknown，也不调用 handler；本管理器内旧请求 ID 的重复/冲突仍先由管理器墓碑按上述授权规则拒绝）；遇到 legacy v1/ownership=NULL 行返回 `STORE_UNTRUSTED` 失败闭合。同一运行时上的原始 `Authorization` 直接 `query_receipt`/`invoke` 也不能通过内存缓存或 SQLite 行读取受管任务的结果/状态（受管查询返回 `not_found`、调用返回 `REQUEST_CONFLICT`；fresh runtime 对 SQLite managed 行相同），旧 `Authorization` 未受管任务自身缓存/SQLite 摘要行为不变。
- **撤销与到期生效范围**：`revoke_task_authorization(grant_or_id) -> GrantRevocationReceipt`（字段 `grant_id`、`status`、`code`、`message`、`revoked`、`canceled_queued`、`canceled_running`；新撤销 `REVOKED`，重复撤销 `ALREADY_REVOKED` 且幂等，未知/外部引用 `GRANT_NOT_FOUND`）。撤销/到期为单向不可恢复；在同一管理锁内标记授权失效并：拒绝新提交；将排队任务立即移出 FIFO 队列、置为 `terminal/cancelled/CANCELLED`（`cleaned=True`）释放队列容量且绝不执行；对运行中/已取出任务设置 `cancel_requested=True` 并把取消回调派发到固定取消工作线程（不在撤销/关闭调用线程同步执行插件回调），运行中任务协作取消并写为 `CANCELLED`/`CANCELLED`（或已有终态）；已唤醒/等待中的 `wait_task` 会重新校验授权并返回拒绝，不返回结果。撤销/到期调用本身不等待回调或处理线程，阻塞回调或不合作处理线程不会拖住撤权/关闭；未退出的处理线程与未返回的取消回调仍占住真实并发槽，直到退出后槽位才恢复。`maintain()` 与默认时钟的单一固定监控线程会自动处理到期；使用自定义可控 `clock` 测试时，推进时钟后调用 `maintain()` 或任一管理器 API（如查询/提交/统计/回收）即可在同一锁内处理到期并唤醒等待者。
- **时间源与线性化边界**：授权到期只使用管理器 `clock`（默认 `time.monotonic`；`expires_at = clock() + expires_in_s`），不使用墙钟；`wait_task` 的等待超时仍使用真实 `time.monotonic`，运行时报文的处理超时使用运行时自己的单调时钟。撤销、到期、提交、查询、等待校验/返回、取消、重复判定和终态转换都以管理器 `_cond` 锁内的状态为线性化点；授权一旦观测为到期/撤销即永久失效。已取出但尚未启动的任务（包括 SQLite 认领事务阻塞期间）在执行路径上带有授权守卫：守卫是独立的不透明弱引用 token（只保存管理器弱引用、`grant_id` 与所需权限，不是闭包，不持有管理器/任务记录强引用；运行时完成后清空 `execution_guard` 引用）。运行时在进入处理函数前（SQLite 认领完成后、启动 worker 前及 worker 真正调用 handler 前）在管理器锁外调用该 token，token 在管理器锁内检查授权；若撤销/到期先于守卫的“有效”观测线性化，处理函数绝不会被调用（SQLite 已认领行会被写为终态 `CANCELLED`，而不是遗留未决或自动重放；若终态写入失败仍按既有 `TERMINAL_WRITE_FAILED`/Unknown 语义处理）。若守卫先观测到有效，则该任务已在撤销前线性化为“已授权启动”，随后到达的撤销/到期只触发协作取消，handler 可能已经进入并产生部分或全部副作用。
- **可见性与副作用限制**：授权失效后，该授权及任何其他授权/原始 `Authorization` 都不能再通过 `query_task`/`wait_task`/`cancel_task`/重复提交读取其终态回执或结果；宿主只能通过管理 API 的计数/统计、撤销回执和回收回执观察清理概况，没有“失效后仍查回执”的后门。协作取消只保证向 handler 发出取消信号并按其配合程度退出，不保证回滚已发生的副作用、不强制终止阻塞/忽略取消的 Python 线程；超时/取消回执不能当作未执行证明。`TaskAuthorization`、任务记录与撤销状态仅保存在管理器内存；SQLite schema v2 仅在原子认领时保存最小 `ownership` 标记，不存储授权对象、grant_id、权限绑定、原始参数或结果正文。重启后旧授权对象、任务记录、撤销/到期状态与内存任务所有权消失，不会恢复/重授 grant，也不会自动执行旧队列；但 `ownership='managed'` 行使新管理器/重启后的原始 `Authorization` 或同名新 grant 不能读取该行的摘要/Unknown/工具映射、不能取消或猜参、碰撞提交被拒绝/冲突且零执行；`ownership='unmanaged'` 行保持普通原始授权摘要/Unknown 恢复，`ownership=NULL`/v1 行失败闭合 `STORE_UNTRUSTED` 且不伪造归属。存储损坏/篡改/不可用返回 `storage_error`，拒绝成功/重放；`TaskAuthorization` 不继承原始授权的 SQLite 回退。

### 异步资源治理与保留边界（P1）

资源治理全部为宿主可选构造参数与主动方法，默认值保持旧行为不变：

- `max_terminal_history: int | None = None`：保留完整重数据（规范化参数快照与结果正文）的最近终态任务数量上限（`0` 合法，表示尽快回收所有可回收的终态任务正文）。达到上限时仅回收**符合安全条件**的较旧终态任务：管理器保留 `request_id/tool_id/plugin_id/fingerprint/grant_id`（`fingerprint` 为规范化参数 SHA-256 定长摘要）、终态 `status/code/message`、完成顺序与绑定关系，把 `normalized_arguments` 清空，并把管理器回执替换为 `status="terminal_summary"`、保留原终态 `code`、固定回收摘要 `message`、`result=None` 的终态摘要。运行时阶段仅当该异步任务确实是运行时执行记录的创建者（独立不透明 owner token 完全匹配）、记录已终态且无并发直调等待者（`record.waiters == 0`）时立即压缩对应 `_requests` 记录：清空 `handler_result` 与 `receipt.result`，并将回执同样替换为 `terminal_summary/<原终态码>`、`result=None`、回收摘要文案；若确属该所有者且仅因存在并发直调等待者（`record.waiters > 0`）而无法立即压缩，运行时在该记录上登记 `compaction_pending`，等最后一个实际等待者取得完整结果深拷贝并在运行时锁内释放等待计数时自动完成延期压缩（不反向调用管理器；非所有者或未请求回收不会登记该状态）。运行时内存指纹存定长摘要，不保留 canonical 参数明文，结果正文与参数快照回收后不再保留。运行时在记录终结时同时清理 `handler_result`、`execution_guard` 与取消回调列表，空闲工作线程清除 `receipt/record/token` 局部引用；授权守卫与任务所有权都是独立 token（前者只弱引用管理器），关闭后的管理器不会因长寿运行时或已回收任务被强引用保活。查询/重复命中返回 `TaskStatus.reclaimed=True`、`result_available=False`、`status="terminal_summary"`、保留原 `code`、`receipt.result=None`，不重放 handler。当前排队/运行中任务、`state="terminal"` 但尚未完成清理（处理线程未退出、取消回调未返回、`cleaned=False`）的任务、正被 `wait_task` 等待的任务（`waiters>0`）一律不回收，可能使完整终态记录暂时超过该数值；这些任务在清理完成/等待者返回后重新评估。
- `max_tracked_tasks: int | None = None`：任务记录总容量（含排队、运行、清理中与终态最小墓碑）。新 `request_id` 在容量已满时明确拒绝为 `rejected/CAPACITY_EXCEEDED`（`accepted=False`），不预留 ID、不调用运行时/处理函数、不进入队列；已有 `request_id` 的合规重复/冲突查询仍先按规则处理，不会被容量拒绝误判。回收只清重数据、不删除墓碑，因此不会释放 `max_tracked_tasks` 容量、也不会静默淘汰幂等保护；没有隐式 LRU/TTL 清理。默认 `None` 无此上限。
- `reclaim(keep_terminal: int = 0) -> ReclaimReceipt`：宿主主动回收接口。`keep_terminal` 必须是非负整数（布尔/负数/其他类型抛 `ValueError`），保留最新 `keep_terminal` 个未回收终态记录完整数据（若配置了 `max_terminal_history`，有效保留数为两者较小值），其余符合安全条件的终态记录执行上述压缩；跳过排队/运行中、清理中、有等待者的任务并计数。每个异步任务（**包括普通 `Authorization` 任务**）拥有独立不透明 owner token，只有真正创建运行时 `_requests` 执行记录的任务才持有匹配 token：纯缓存命中、同 ID 不同参数冲突、受管任务所有权冲突、排队时被取消（未进入运行时）、跨管理器同 ID、以及同步直调/JSON 创建的记录都不属于该任务；对这些记录调用 `reclaim` 时不会清空他人结果、独立直调原有缓存或其他请求，`compacted_runtime_requests` 不增加，也不会登记延期压缩（`compacted_tasks` 仍统计管理器自身任务记录的压缩数，二者可不同）。回执字段：`status`/`code`（`RECLAIMED`）/`message`、`compacted_tasks`、`compacted_runtime_requests`（本次调用**立即**压缩成功的运行时条目数；非所有者、SQLite 摘要/占位已不在内存缓存或存在并发直调等待者时为 `0`）、`deferred_runtime_requests`（确属该所有者、本次已请求且仅因存在直调等待者而登记延期压缩的运行时条目数；延期完成发生在运行时内部，不增加原回执的即时计数）、`skipped_active_tasks`、`skipped_cleaning_tasks`、`skipped_waiter_tasks`。回收不会取消、唤醒或修改活动/在清理/等待回执任务，不会删除 SQLite 历史行，也不会伪造终态证据。
- `stats() -> GovernanceStats` 与 `maintain() -> GovernanceStats`：`stats` 返回当前可观察计数与容量：`tracked_tasks`（管理器全部任务记录数，含排队/运行/清理/终态墓碑）、`queued_tasks`、`running_tasks`、`cleaning_tasks`（`state="terminal"` 且 `cleaned=False`，即回执已定但真实线程/取消回调仍在清理）、`terminal_tasks`（全部终态记录，含清理中与已回收）、`waiting_tasks`（当前至少有一个 `wait_task` 等待者登记的记录数，`waiters>0`；等待者未返回前相关任务不回收）、`reclaimed_tasks`（管理器已压缩的终态墓碑数）、`full_terminal_tasks`（终态但未压缩的管理器记录数，含清理中/等待者，可能暂时超过 `max_terminal_history`）、`active_dispatches`（占用的执行槽数，含仍在清理的槽）、`max_concurrency`、`max_queue_size`、`max_terminal_history`、`max_tracked_tasks`、`runtime_cached_requests`（当前运行时实例内存 `_requests` 条目数，含直接 sync/JSON 调用、异步调用和已压缩摘要记录；SQLite 占位失败已移除的请求不计；在管理器锁内读取，但直接运行时调用仍可并发变化，因此不是跨对象事务快照）、`runtime_pending_compactions`（运行时中已由所有者请求、等待最后一个直调等待者释放后自动压缩的待压缩记录数）、`active_grants`（未撤销未到期授权数）、`revoked_grants`（已撤销授权数）、`expired_grants`（已到期且未撤销授权数）。`maintain` 处理到期授权、执行自动终态历史上限并通知等待者。`GovernanceStats.to_dict()`、`ReclaimReceipt.to_dict()`、`GrantRevocationReceipt.to_dict()` 均为 UTF-8 JSON 兼容字典。
- **内存与 SQLite 保留边界（如实区分）**：以上限制只约束管理器任务记录与对应运行时 `_requests` 内存缓存中的**重数据**，不是进程硬内存上限：默认配置下最小墓碑（每任务一条定长指纹/摘要）与 `_requests` 缓存条目不会自动删除；保留完整数据的任务其参数/结果体积不设字节上限；授权表、历史墓碑与 SQLite 行均不随 `reclaim` 减少；不合作线程/最终死锁等待仍可能长期占槽。回收后不再保留原始参数明文或结果正文；管理器/运行时内存指纹都是规范化参数 SHA-256 定长摘要（与 SQLite 同一算法、不二次散列），但最小墓碑、固定错误/摘要文案与运行时常量仍占用内存。SQLite 存储只保存 `request_id/tool_id/fingerprint/phase/outcome_code/ownership`，从不保存授权/grant/结果正文；管理器回收和撤权/到期**不会删除、改写或伪造 SQLite 行**，也不会改动 `ownership`，SQLite 的 `terminal`/`claimed`（Unknown）历史保持原样。纯内存运行时没有跨重启保留，管理器任务/授权/回收后的墓碑在重启后消失；SQLite 运行时的清理只影响当前实例 `_requests` 内存缓存，不影响数据库行。治理不会改变运行时幂等保护：回收、撤权、到期、重启、取消、超时、失败或 Unknown 都不会自动重放处理函数；回收后的运行时内存同步/JSON 重复命中明确返回 `terminal_summary/<原终态码>`、`result=None`（不伪装普通 `ok/null`）；同一管理器内回收后的墓碑仍拒绝重复执行与参数冲突，SQLite 已持久化的终态/Unknown 继续阻止重放；受管任务碰撞已有行返回 `REQUEST_CONFLICT`（不读取旧摘要/Unknown）且跨重启 managed 行仍拒绝原始/新授权读取摘要/Unknown，旧 `Authorization` 未受管任务仍保留原有 `terminal_summary`/Unknown 摘要语义，legacy v1/NULL 行失败闭合 `STORE_UNTRUSTED`。显式启用阶段九分级留存后（见上一节），回收后的墓碑可降为槽位 `_SealedRequest/_SealedTask`，失效授权可降为 `_RetiredGrant`（可选上限淘汰），SQLite 行经只读核验后允许驱逐对应 `_requests` 内存条目；防重放证据与 SQLite 历史行仍不删除、不伪造，等待中/清理中/运行中与活动授权不受清理影响。
- **锁顺序与线程边界**：管理器持有锁的顺序固定为管理器 `_cond` → 运行时 `_cond`（提交校验、回收压缩、统计计数）；运行时从不在持有自身 `_cond` 时调用授权守卫或回调管理器（守卫在无运行时锁时调用，token 弱引用管理器），不形成反向锁链；延期压缩完全在运行时锁内由最后一个等待者释放路径完成，不回调管理器。每个管理器固定创建 `max_concurrency` 个执行工作线程、`max_concurrency` 个取消派发线程与 1 个到期监控线程（均为守护线程，随 `shutdown` 通知回收并纳入有界 join）；授权、到期、回收、容量治理和统计不会按任务或调用次数新建线程。关闭后生命周期监听移除、固定线程退出、不再持有管理器强引用（独立不透明 token 不再强引用任务对象或管理器），关闭后的管理器可被 GC 回收；等待者先在运行时锁外取得完整结果深拷贝，再在运行时锁内释放等待计数并执行已登记的延期压缩，清理中线程/任务在 `cleaned` 前不会被回收。

### 分级留存、容量保护与采集内存治理（阶段九 P1）

阶段九区分两类长期增长并分别治理，默认构造参数全部保持旧行为不变，显式启用后仍保留原有 API、历史可查询性、防重放与权限隔离：

- **验收采集（CLI 内部）**：
  - `_ExecutionLedger`：以每个工具键的稠密 `bytearray` 按值索引记录“期望存在位”和“实际执行次数”（单字节饱和计数；`expected_count/actual_count` 精确计数，`verify()` 逐键对账 presence 与 count==1，支持 0 值；发现意外/缺失/重复时才构造差异字典和截断样本，不再为每个唯一值长期保留 `(tool,value)` 元组、`set` 与 `Counter` 条目）。`execution_count(key,value)` 供工作负载断言精确查询。
  - `_ProcessChild`：紧凑 `__slots__` 记录每个自建子进程的 `trace_index/pid/mode/reaped/reaped_at_rel_s/reaped_at_utc`，支持与旧字典相同的 `entry["pid"]` 只读索引；运行期不复制大字典列表，`snapshot_process_children()` 仅返回引用视图，只有最终 `process_children_evidence()` 才物化证据所需的 `dict` 列表。清理/回收/残留 PID 校验字段与严格程度不变。
  - 采样保留原顶层指标与嵌套 `managers` 字典，新增 `sealed_tasks/sealed_tasks_total/retired_grants/runtime_full_receipts/runtime_sealed_requests/runtime_evicted_requests_total/runtime_retention_candidates/runtime_retention_candidates_peak/runtime_retention_candidates_pruned/route_cache_entries/route_cache_evictions`；最终证据新增 `retention` 段（profile、`runtime_governance_enabled`、`collector_compact_enabled`、collector 结构统计、三个管理器 `stats().to_dict()`、三个服务 `route_cache_stats()`），`parameters.retention_limits` 记录当轮生效上限与两个独立开关。`--retention-profile` 提供四组独立开关矩阵：`governed`（默认，运行时治理+紧凑采集）、`legacy`（两者均关闭）、`collector-only`（仅紧凑采集）、`runtime-only`（仅运行时/管理器/路由治理），四组复用完全相同的负载、采样、断言与证据结构以便独立对照采集与运行时成本。
- **运行时 `ToolRuntime` 参数**（均可选关键字参数，默认关闭；`retention_stats()` 返回快照，`maintain_retention()` 幂等触发容量检查）：
  - `max_full_receipts: int | None = None`：限制运行时 `_requests` 中仍保存完整正常终态回执（`ok/failed/timeout/cancelled`，未压缩）的数量上限；`0` 合法。每次正常终态落定、运行中 worker 退出（`_worker_main` finally）、等待者释放（`_release_waiter_locked`）以及显式 `maintain_retention()` 时触发增量候选清理：按终态完成顺序把最旧符合安全条件的记录压缩为 `terminal_summary/<原终态码>`、`result=None`（保留 `fingerprint/tool_id/终态码/摘要`，不重放）。候选集合为 `OrderedDict[request_id, _RequestRecord]`，与活跃完整回执同步：正常终态时登记，任何压缩/占位移除/封存/驱逐路径按 `request_id` O(1) 删除，不再使用只从头清理的 `deque`；因此即使队首是长期保留的完整直调回执、随后共用该 runtime 的 manager 以 `max_terminal_history=0` 逐个完成并压缩/驱逐大量任务，队尾也不会累积失效 id，候选数始终等于仍受跟踪的活跃完整回执数（受 `max_full_receipts` 与安全阻塞项约束）。运行中 worker 未退出、`waiters>0`、`compaction_pending` 的非终态/未清理记录跳过并可暂时超过上限，待安全事件触发后再压缩；等待者释放路径会移除对应候选并立即复评，不会因守护者长期持锁/阻塞而滞留。不会因为清容量而取消、丢结果、清权限或改变 Unknown/冲突语义。管理器 `reclaim` 的立即/延期压缩与运行时自动压缩共用同一 `_compact_record_locked`，CLI 中若运行时已自动压缩，管理器回执的即时压缩计数可能为 0，另有 `runtime_compacted_requests_total` 累计。
  - `seal_compacted_requests: bool = False`：压缩完成后若记录已终结、worker 已退出且 `waiters==0`，把完整的 `_RequestRecord` 替换为 `__slots__` 的 `_SealedRequest` 槽位墓碑，仅保留 `request_id/tool_id/plugin_id/_fingerprint(32 字节紧凑 SHA-256)/task_owner_protected/compacted/finalized/receipt(摘要)` 等查询/幂等/受管保护必需字段；阶段十为支持管理器安全下沉/交接保留 `task_owner` 这个仅带布尔标记的独立不透明 token 引用（不再保留 token 内其他重数据）；`.fingerprint` 属性按需以 `.hex()` 还原完整 64 位小写十六进制摘要，不截断、不改冲突判定语义；释放 `CancellationToken`（含回调列表与锁/事件）、`execution_guard`、`deadline`、`store_fingerprint`、worker 事件、handler 失败/结果字段与等待计数。重复命中返回相同摘要（不重放），参数冲突仍 `REQUEST_CONFLICT`，受管保护标志仍在（原始授权查询 `not_found`、直调 `REQUEST_CONFLICT`），同一有效 grant 经管理器仍可查历史；活动/超时后不合作线程仍在运行的记录在 worker 退出前保持完整记录。
  - `evict_durable_requests: bool = False`：仅允许在构造 `ToolRuntime(store=SqliteStore(...))` 时启用。压缩完成后只有**严格证明缓存与 SQLite 防重放投影等价**才驱逐：缓存记录必须 `task_owner_protected=False` 且持久指纹非空；仅缓存 `terminal_summary`/正常终态且终态码属于 `TERMINAL_OUTCOME_STATUS`（结果正文已清空、`result=None`）时，构造期望投影 `(tool_id, 完整 64 hex store_fingerprint, phase="terminal", outcome_code=receipt.code)`；随后只读 `store.lookup_invocation(request_id)` 必须返回 `ownership="unmanaged"` 且 `tool_id`、**完整 64 hex** `fingerprint`、`phase`、`outcome_code` 四项逐项精确相等才删除 `_requests` 条目并累计 `evicted_requests_total`。`ownership="managed"` 行因投影故意屏蔽身份/指纹/阶段/结果且不能放宽投影，**一律保守不驱逐**；`record.task_owner_protected=True` 的受管缓存同样绝不驱逐，继续保留槽位/紧凑证据并维持全部授权隔离。异常（含只读查询抛 `StoreError`）、缺行、legacy/ownership=NULL/ownership 差异、工具/指纹/阶段/结果任一不匹配、Unknown（`OUTCOME_UNKNOWN` claimed 行）、终态写入失败（`TERMINAL_WRITE_FAILED`）等非终态/不确定结果均保守不驱逐；启用 `evict_durable_requests` 时若驱逐失败，无论 `seal_compacted_requests` 是否另开，都把压缩记录转为 `_SealedRequest` 槽位紧凑证据（保留原指纹/摘要/受管标志与防重放）。后续重复调用/查询走 SQLite 原子 claim/只读查询，`terminal_summary`/`REQUEST_CONFLICT`/`OUTCOME_UNKNOWN` 与跨重启防重放保持一致；SQLite 行与既有投影格式从不删除或改写。
  - 统计：`retention_stats()` 含 `cached_requests/full_receipt_requests/sealed_requests/compacted_requests_total/sealed_requests_total/evicted_requests_total/retention_candidates/retention_candidates_peak/retention_candidates_pruned/max_full_receipts/seal_compacted_requests/evict_durable_requests`；`GovernanceStats` 同步汇总 `runtime_full_receipts/runtime_sealed_requests/runtime_compacted_requests_total/runtime_sealed_requests_total/runtime_evicted_requests_total/runtime_retention_candidates/runtime_retention_candidates_peak/runtime_retention_candidates_pruned`。CLI 采样与峰值同步记录新增字段。
- **管理器 `AsyncTaskManager` 参数**（默认关闭；新增统计不删除原有键）：
  - `seal_terminal_tasks: bool = False`：在 `_reclaim_terminal_locked` 确认任务终态、`cleaned=True`、`waiters==0`、`reclaimed=True` 并完成运行时压缩/延期登记后，把 `_TaskRecord` 替换为 `__slots__` 的 `_SealedTask` 墓碑；保留 `request_id/tool_id/plugin_id/_fingerprint(32 字节紧凑 SHA-256)/grant_id/required_permissions/receipt(终态摘要或 Unknown/冲突摘要)/completed_seq/cancel_requested/shutdown_canceled`，阶段十为支持冷层安全交接保留共享的 tiny `owner_token` 引用（仅含一个布尔标记，不含正文/授权/管理器强引用；`_SealedRequest` 与本槽位共享同一 token）；`.fingerprint` 属性按需还原完整 64 hex；管理器封存时可复用运行时 `_SealedRequest` 已保存的同一 32 字节指纹对象（不可复用时自行从完整 hex 解码，绝不截断/改写摘要），若运行时记录已因 SQLite 驱逐删除则管理器槽位仍保留该紧凑指纹。`normalized_arguments` 只读返回 `{}`，`worker_exited/cancel_done` 为 `None`；释放规范化参数快照、`Authorization` 引用、`CancellationToken`、worker/cancel 事件与大量 Python 对象字典。墓碑仍留在 `_tasks`、继续计入 `tracked_tasks` 与 `max_tracked_tasks` 容量，历史 `query_task/wait_task/cancel_task`、重复 `duplicate=True`、冲突拒绝、受管 grant 绑定、有效 grant 查询、原始授权/其他授权拒绝、Unknown 不重放、排队取消摘要与 `shutdown` 清理检查均保持原行为；最近 `max_terminal_history` 内任务仍保留完整回执正文，等待者释放/清理完成前不会封存。
  - `compact_retired_grants: bool = False`：当授权已撤销或已到期且 `active_tasks` 清空（包括撤销/到期时队列任务立即取消、运行任务在收到取消终态后从 `active_tasks` 移除）时，把 `_GrantState`（含 `TaskAuthorization`/`Authorization`/权限快照与任务集合）替换为 `__slots__` 的 `_RetiredGrant(revoked, expired)`，释放授权对象与活动集合。旧 `TaskAuthorization` 对象、撤销/到期与错配隔离保持：`task_authorization_valid` 为 `False`，查询/等待/取消返回 `denied/PERMISSION_DENIED`；重复撤销仍返回 `ALREADY_REVOKED`，对已到期且未撤销的墓碑调用撤销仍按旧语义返回 `REVOKED` 并调整 revoked/expired 计数；活动授权（含仍有运行/排队任务）绝不会被退休或误判。
  - `max_retired_grants: int | None = None`（必须同时 `compact_retired_grants=True`）：退休墓碑数量硬上限，超出时按退休顺序淘汰最旧 `_RetiredGrant` 并累计 `purged_grants`。只淘汰已失效且无活动任务的墓碑，不影响活动授权/任务；被淘汰的极旧授权仍不能访问/撤销任何任务（查询/等待/取消仍 `denied`，`task_authorization_valid` 为 `False`），但其重复撤销由 `ALREADY_REVOKED` 降级为 `GRANT_NOT_FOUND`（容量保护明确边界，仅发生在显式配置上限并超出后；默认不启用上限）。
  - 统计：新增 `sealed_tasks`（当前槽位墓碑数）、`sealed_tasks_total`（累计封存数）、`retired_grants`（当前退休授权墓碑数）、`purged_grants`（累计淘汰数）以及上述运行时汇总字段（含候选集合当前数/峰值/修剪计数）；`GovernanceStats.to_dict()` 输出这些键，旧字段值在默认关闭治理时保持原样。
- **重复路由缓存 `CoreToolContract._tool_ids`**：构造函数与 `LocalCoreService` 新增 `route_cache_limit: int | None = None`（`None` 保持旧的无界缓存；非负整数启用 `OrderedDict` LRU，`0` 完全禁用缓存）；`_remember_tool_id` 超限淘汰最旧项并计数，`_in_process_tool_id` 未命中时先回退 `manager.task_tool_id(request_id)`（槽位墓碑仍保留 `tool_id`），SQLite 服务再由契约既有持久只读查询路径解析。`route_cache_stats()` 返回 `route_cache_entries/route_cache_limit/route_cache_evictions`；被淘汰的路由仍可正确查询/重复/冲突/鉴权，不改变受管隔离与证据映射。
- **容量保护与清理时机汇总**：
  - 运行时：`max_full_receipts` 限制完整正常回执条数且候选集合与活跃完整回执同步/有界；`seal_compacted_requests` 把压缩记录降为常量级槽位并压缩指纹存储；`evict_durable_requests` 仅在未受管缓存与 SQLite 行的工具/完整指纹/阶段/结果精确一致时移除内存条目，managed/Unknown/写失败/异常/差异保守留槽位证据；`_SealedRequest` 不保存 token/回调/事件/结果正文。
  - 管理器：`max_terminal_history` 控制完整正文窗口（清理完成/等待者释放时异步触发）；`max_tracked_tasks` 是硬容量保护，计数包含槽位墓碑并拒绝新任务 `CAPACITY_EXCEEDED`。阶段九曾以增长容差（main 32768、auth 4096、sqlite 4096）覆盖 1800 秒累计任务；阶段十默认 governed/runtime-only 改为真实热层上限（main 512、auth 128、sqlite 128）并用冷层下沉较旧终态任务以持续受理远超该上限的请求，`legacy`/`collector-only` 保留无上限热层旧形态；`max_retired_grants=2048` 仍高于 1800 秒 auth 失效授权峰值规模 1795（1800 秒内不淘汰任何墓碑），超限时明确淘汰最旧失效授权；`runtime_max_full_receipts=64` 高于最大并发/等待阻塞规模，路由缓存上限 128。槽位墓碑的 `worker_exited/cancel_done=None` 与 `_Shutdown`/残留检查兼容，四 profile 短测与全测均验证清理完成（服务 CLOSED、管理器 SHUTDOWN_COMPLETE、FD 回到基线、临时目录删除）；`reclaim(keep_terminal)` 保持即时接口语义。
  - 路由缓存：LRU 上限（CLI governed 128），记录淘汰统计；采集账本/子进程：运行期使用紧凑字节数组与槽位对象，最终一次性物化兼容证据，不删除任何正作用到断言的身份记录。
- **采集与运行时归因及剩余边界**：CLI 四 profile 通过两个独立开关（runtime governance / compact collector）组成：`governed`=开/开（默认）、`legacy`=关/关、`collector-only`=关/开、`runtime-only`=开/关；证据在 `parameters.retention_limits` 与 `retention` 中同时记录 profile 名、`runtime_governance_enabled`、`collector_compact_enabled`、`collector.profile` 与管理器/路由统计，四组执行完全相同的真实时长负载、采样间隔、断言、子进程 trace/回收检查与退出清理检查。同参数 30 秒四组短测（Python 3.15，`--sample-interval 3`）在本机均 `passed`（全部断言/清理通过）：governed、collector-only、runtime-only 各 60 cycles（legacy 因宿主负载实时调度略少为 56 cycles）；四组均 40 个直接子进程逐一回收、实际/期望执行精确匹配且每个身份恰一次（governed/collector-only/runtime-only 203 个身份，legacy 195 个）。证据开关与结构独立：governed/collector-only 的 `collector.profile=compact`、账本为 `compact_bytearray`；runtime-only/legacy 为 `legacy`、账本为 `dict_and_set`；runtime-only 与 governed 同样出现 `sealed_tasks=282`（auth 31+main 221+sqlite 30）、`retired_grants=31`、`runtime_sealed_requests=212`（auth 31+main 181）、sqlite 持久行精确核验后驱逐 30 条、main 路由缓存 128 条且淘汰 93 次、候选当前数清零（运行时峰值 main 51/auth 31/sqlite 30）；collector-only 与 legacy 运行时治理统计全为 0/无墓碑且路由缓存无界（main 221/213 条），从而可独立观察采集成本与运行时成本。该次采样峰值/退出后 RSS（MiB）分别为 governed 44.8/44.3、legacy 44.6/26.8、collector-only 44.5/36.9、runtime-only 44.9/27.5（单次实时短测受宿主调度、Python 分配器/GC 高水位、OS 页回收、SQLite 页缓存与采样时刻影响，RSS 不用于精确拆分采集与运行时成本，结构计数与独立开关证据才是主对照；也不当作 1800 秒长测结论）。剩余风险：`_SealedTask/_SealedRequest/_RetiredGrant` 仍是按唯一任务/请求/授权数量线性增长的槽位墓碑（`max_tracked_tasks/max_retired_grants` 提供硬上限，但达到上限会拒绝新任务或使极旧授权重复撤销返回 `GRANT_NOT_FOUND`）；槽位指纹已缩为 32 字节共享/紧凑表示，但每任务仍保留 64 hex 字符串按需还原与请求 ID/工具/摘要等最小身份；紧凑执行账本 `bytearray` 按每个工具键的最大数值线性占用（稀疏值仍按最大索引分配，字节数远小于对象账本）；`process_children` 最终证据与 `samples` 证据仍随运行时长/子进程数线性增长（运行期内部不再复制大字典）；SQLite 持久行与数据库文件仍按唯一 `request_id` 增长且不删除（防重放证据硬约束）；不合作线程/等待者/清理中任务仍可令完整记录暂时超过上限；managed SQLite 记录保守不驱逐（保留槽位紧凑证据）是其授权隔离的固有内存成本。

### 历史分级持久化冷层与磁盘容量治理（阶段十 P1）

阶段十在**显式可选**的前提下把已清理终态历史安全下沉到独立 SQLite 冷层文件，释放管理器/运行时热层容量，使服务可持续受理远超热层上限的请求，同时为 `SqliteHistoryStore` 与既有 `SqliteStore` 增加实际页/字节级磁盘增长保护、可观测统计和安全维护/恢复接口。默认内存模式与既有 SQLite schema v2/跨重启/阶段九行为保持兼容；不传新参数时默认关闭冷层，不创建冷层数据库，不改变原内存/SQLite 断言。

#### 1. 冷层存储 `SqliteHistoryStore`（独立文件、独立 schema v1）

- 构造：`SqliteHistoryStore(path, *, busy_timeout_s=5.0, page_size=None, max_bytes=None, max_pages=None, journal_reserve_pages=8, insert_headroom_pages=2)`。路径必须为专用 SQLite 文件系统路径（拒绝 `:memory:`/`file:`/相对/空/含 NUL），父目录必须已存在；构造时在自身文件创建/校验 schema，不触碰真实私有数据。`page_size` 仅支持 SQLite 合法页大小（512..65536）；`max_bytes`/`max_pages` 为正整数或 `None`；`journal_reserve_pages` 与 `insert_headroom_pages` 为正整数。配置页大小与既有库不一致抛 `ValueError`；不匹配/额外对象/版本错误/损坏 schema 拒绝并抛 `StoreUntrustedError`；文件/父目录不可用抛 `StoreUnavailableError`。
- Schema：单表 `cold_history`（`WITHOUT ROWID`，`PRAGMA user_version=1`），DDL 精确白名单校验，仅允许该表对象（拒绝额外表/索引/视图/触发器/篡改 DDL/用户版本）；列固定为 `request_id, tool_id, fingerprint(BLOB 长度 32), ownership, manager_binding(BLOB 32/可空), grant_binding(BLOB 32/可空), required_permissions(JSON 字符串/可空), receipt_status, receipt_code, receipt_message, reclaimed, cancel_requested, completed_seq, source`。字段约束：managed 必须同时有 32 字节 manager/grant 绑定哈希且 unmanaged 两者为 NULL；source 为 `manager` 时必须有权限快照、`runtime` 时无权限快照；`receipt_status` 仅允许压缩后的 `terminal_summary`、`unknown`（`OUTCOME_UNKNOWN`/`TERMINAL_WRITE_FAILED`）、`conflict`（`REQUEST_CONFLICT`）或 `storage_error`（`STORAGE_UNAVAILABLE`/`STORE_UNTRUSTED`/`STORAGE_CAPACITY`）且文案/码严格校验。**从不保存参数正文、结果正文、异常、原始授权对象、grant_id 或任何密钥/凭据**；只保存最小身份、32 字节完整规范化参数 SHA-256 指纹、固定摘要/终态码、取消标记、完成序号与授权隔离哈希/权限快照。
- 数据类与投影：`ColdHistoryRecord`（冻结；`fingerprint` 为完整 64 hex，写入转 32 字节 BLOB，读取还原完整 64 hex，绝不截断/二次散列；`required_permissions` 为 `frozenset[str] | None`）；`ColdInvocation`（只读投影，managed 行的 `tool_id/fingerprint/receipt_status/receipt_code/source` 全部为 `None`，仅暴露 `ownership="managed"`；unmanaged 行返回工具/完整指纹/摘要码/source）；`lookup_record(request_id)` 返回完整冻结记录（宿主内部/审计用，校验每行字段与回执合法性，损坏/篡改抛 `StoreUntrustedError`）；`lookup_invocation(request_id)` 返回安全投影；`lookup_tool_id(request_id)` 仅 unmanaged 返回工具 ID；`count()` 实际行数；`cached_row_count()`/`cached_status()` 为实例内快速缓存行数/最近健康错误（用于高频管理统计，不打开数据库；`stats()` 为实际数据库读取）。
- 写入/重放：`insert(record) -> "inserted" | "existing" | "conflict"`；先按 `request_id` 只读校验既有行，完全一致返回 `"existing"`（容量已满时仍可重放/核验旧证据），不一致返回 `"conflict"` 且不覆盖原证据，绝不静默淘汰/改写旧行。新行写入在 `BEGIN IMMEDIATE` 内先做容量准入检查后插入，遇页/字节配额或 SQLite FULL 抛 `StoreCapacityError`（`code="STORAGE_CAPACITY"`），并累计 `capacity_rejections`；不改变旧行。所有读写使用短连接，无持久连接/锁；只读查询不建库/不迁移。
- 容量统计/控制：`stats()` 返回 `page_size/page_count/freelist_count/db_bytes/file_bytes/journal_bytes/wal_bytes/shm_bytes/row_count/max_bytes/max_pages/journal_reserve_pages/journal_reserve_bytes/effective_page_limit/insert_headroom_pages/capacity_configured/capacity_rejections/capacity_recoveries/max_page_count_pragma/journal_mode/auto_vacuum/temp_store_boundary/can_accept_new/inserts/existing/conflicts/maintenance_runs`；`can_accept_new()` 按实际 `PRAGMA page_count/freelist_count/file_bytes` 做只读准入；`record_capacity_rejection()` 让管理/运行时在预检拒绝新身份时也能把拒绝计入存储统计；`set_limits(max_bytes=..., max_pages=..., insert_headroom_pages=...)` 可调整配额（新值低于当前实际页数时抛 `ValueError` 不生效；成功提高后立即恢复可写并累计 `capacity_recoveries`）。`cached_status()` 会保留最近 `STORE_UNTRUSTED`/`STORAGE_UNAVAILABLE` 错误供管理统计观察，成功读写会清除。
- 维护：`maintenance(vacuum=False, clean_sidecars=True)` 在本地互斥锁内运行：`integrity_check` 必须为 `ok`，计算排序规范化行摘要（包含全部列，`rows_before/rows_after` 与 `row_digest_before/after` 必须严格一致，否则抛 `StoreUntrustedError` 拒绝声称成功）；`vacuum=True` 重建 SQLite 文件回收 B-tree 碎片/空闲页（`reclaimed_pages/reclaimed_bytes` 为维护前后实际页数/文件字节差），VACUUM 前预检可用临时空间（估算需约 `2 * db_bytes + journal_reserve_bytes`，不足抛 `StoreUnavailableError` 且不触碰数据库/不删证据）；不传 `vacuum` 时如 `auto_vacuum=INCREMENTAL` 且有 freelist 会执行增量回收；`clean_sidecars=True` 在完整性通过且 `journal_mode=delete` 时清理残留 `-journal/-wal/-shm` 普通文件并报告 `sidecars_removed`（如文件已被 SQLite 恢复/移除也记录原字节数），非 delete 模式跳过并给出 `sidecar_cleanup_skipped`。维护**从不删除任何行或伪造终态**；旧证据行数与摘要保持不变，回收空间后可重新受理新身份或通过 `set_limits` 提高配额恢复。
- 边界说明：稳态字节预算覆盖主库 + 一次单行写事务的回滚日志预留（`journal_reserve_bytes=(journal_reserve_pages+1)*page_size`），`journal_mode=DELETE`、`temp_store=MEMORY`、新库 `auto_vacuum=INCREMENTAL`；`effective_page_limit = min(max_pages, floor((max_bytes - journal_reserve_bytes) / page_size))`，写连接设置 `PRAGMA max_page_count` 硬上限且应用在写事务内做 `page_count+freelist` 与字节准入，`insert_headroom_pages` 默认 2 用于覆盖 WITHOUT ROWID/B-tree 分裂可能一次分配多页的边界；配额过小无法容纳 schema 会在初始创建/首次插入以容量错误失败闭合。`VACUUM` 的临时重建空间不计入稳态 `max_bytes`，因此维护前做可用磁盘检查；维护/残留 sidecar 清理应作为宿主的单写者维护窗口执行（跨进程并发写时 SQLite 可能返回忙/不完整，本实现不提供跨主机锁）。

#### 2. 运行时 `ToolRuntime` 冷层回退与显式换出

- 新可选关键字参数：`history_store: SqliteHistoryStore | None = None`（默认关闭）、`history_keep_terminal: int | None = 0`（非负整数或 `None`；`None` 关闭直接调用终态自动换出；默认 `0` 表示直接调用（非管理器任务）的已清理终态可自动下沉）；属性 `history_store` 只读暴露绑定实例；`_bind_history_store(store)` 供管理器在构造时绑定同一实例，若已绑定不同实例抛 `ValueError`。管理器创建的异步任务记录带独立不透明 `task_owner` token，运行时不会自动换出这类记录，由管理器协调下沉；`history_keep_terminal` 只作用于直调记录（`task_owner is None` 且非 protected）。
- 直调显式接口：`spill_terminal_history(keep_terminal: int = 0) -> dict`。校验 `keep_terminal` 非负整数（布尔/负数抛 `ValueError`）；无冷层时返回 `enabled=False` 与零计数；有冷层时对安全直调终态（已 finalize/有回执/无等待者/worker 已退出或事件已置位/无 pending compaction）按完成序号保留最新 `keep_terminal` 条，其余先经既有压缩语义变为 `terminal_summary/<原终态码>` 或保留 Unknown/失败摘要，再写入冷层；成功后原子移除运行时 `_requests` 槽位并累计 `cold_spilled_requests_total`。写入失败/冲突/容量拒绝时保留原内存记录（若容量预检失败则不压缩正文）；容量不足时不会丢历史。返回合并后的 `retention_stats()` 与 `enabled/spilled/failed/skipped/kept`。
- 自动换出触发点：直调记录在 `_finish_locked`、worker 退出（`_worker_main` finally）、等待者释放（`_release_waiter_locked`）以及 `maintain_retention()` 时执行安全换出；运行中 worker/等待者/清理中/延期压缩未完成均跳过，待安全事件再处理。自动换出与 `max_full_receipts`/`seal_compacted_requests`/`evict_durable_requests` 共用同一安全压缩路径，先压缩后写冷层；不删除 SQLite 持久行。
- 冷层查询/重复/冲突回退：当内存无记录（或持久 SQLite 查询返回 `not_found`）且绑定冷层时，`query_receipt(request_id, tool_id, authorization)` 仍先校验当前工具存在/插件 running/当前权限，再只读冷层：managed 冷记录返回 `not_found`；unmanaged 冷记录先检查历史权限快照 `required_permissions`（仅 source=manager 有快照；缺失/当前权限不覆盖快照时返回 `denied/PERMISSION_DENIED`，且不因请求工具 ID 不同而泄露），再按工具匹配返回摘要：`terminal_summary` 映射终态状态/码/固定摘要文案且 `result_available=False`（不返回正文），`unknown` 返回 `unknown`/原码/固定 Unknown 查询文案，`storage_error` 返回对应 storage_error；`ok/failed/timeout/cancelled` 等旧值按固定摘要映射但新 schema 读写只接受压缩后的固定状态与文案。冷层不可用/损坏/容量错误分别返回 `STORAGE_UNAVAILABLE`/`STORE_UNTRUSTED`/`STORAGE_CAPACITY` 的 `storage_error`，不执行 handler。**跨库一致性**：若运行时 `SqliteStore` 与冷层同时存在同一 `request_id` 记录，必须严格核对 ownership/tool_id/完整指纹/阶段与终态码（`terminal_summary` 必须等于 SQLite terminal outcome；`OUTCOME_UNKNOWN`/`TERMINAL_WRITE_FAILED` 必须对应 SQLite claimed 且 outcome 为空）；不一致时保守失败返回 `storage_error/STORE_UNTRUSTED`，不得用任何一侧覆盖/遮蔽另一侧；SQLite managed 行对原始运行时始终按受管语义 `query_receipt -> not_found`、`invoke -> REQUEST_CONFLICT`，不泄露、不执行。`invoke`/直调重复路径在**执行 handler 前**检查内存/冷层/SQLite 旧证据：既有身份即使冷层/存储已满也按重放/冲突/Unknown/受管语义处理（旧 SQLite 行先以宿主一致性行核对并跳过冷层容量预检，交由原原子 claim 返回摘要/Unknown/冲突，零执行）；冷层与 SQLite 不一致返回 `storage_error/STORE_UNTRUSTED` 零执行；匹配 unmanaged 冷记录返回冷层摘要回执（`status` 为冷记录回执状态，`result=None`，不重放、不调用 handler）；冷层错误返回 `storage_error` 且不执行。**直调与排队后实际执行路径容量预检**：对无内存/冷层/SQLite 旧身份的新身份，在创建运行时记录与调用 handler **之前**检查冷层 `can_accept_new()`（接近配额为回滚 INSERT 探针）；冷层满返回 `storage_error/STORAGE_CAPACITY`、不创建运行时记录、不写 SQLite claim、不执行 handler；管理器 worker 在排队取出后实际执行调用的也是同一 `_invoke_impl` 路径，因此排队期间冷层被填满时同样在执行前失败闭合、零执行。若任务在排队期间被撤销/取消，worker 的授权 guard 与取消 token 预检查先于容量拒绝生效（取消/撤销优先，不执行）；容量预检**不是配额预留**：并发写者或管理器/运行时共用同一冷实例时，预检通过后到写入完成之间仍可能被其他线程填满，此竞态下本次执行无法撤回，终态可能仅保留热层而换出失败（有 `SqliteStore` 时持久行仍保存终态；仅冷层且无 `SqliteStore` 时如进程在热层换出前崩溃则丢失终态证据/可能重放，这是“仅冷层无 SQLite 崩溃边界”，生产崩溃敏感场景应配合 `SqliteStore` 或宿主序列化）。`task_owner` 新记录创建时会通知管理器 token 标记已创建运行时记录，供管理器安全核对并在必要时清理；运行时直调换出前也核对 SQLite 宿主行一致（不一致保留热层并计失败），不覆盖旧证据。
- **回执与统计**：`retention_stats()` 新增 `history_store_enabled/history_keep_terminal/cold_spilled_requests_total/cold_spill_failures_total/cold_spill_skipped_total`；SQLite 持久运行时在 `claim`/`finish_terminal` 遇容量/FULL 映射 `StoreCapacityError`（`STORAGE_CAPACITY`），`claim` 拒绝新身份时不调用 handler，旧查询/重复/冲突/防重放仍有效；`finish_terminal` 容量/写失败仍按 `TERMINAL_WRITE_FAILED`（Unknown）处理。`_storage_error_code` 与 `_TOOL_CODES`/查询 helper 同步接受 `STORAGE_CAPACITY`。运行时冷层回退失败闭合、不泄露 managed 历史。

#### 3. 管理器 `AsyncTaskManager` 热层换出、冷层访问与隔离

- 新可选关键字参数：`history_store: SqliteHistoryStore | None = None`（未传时继承运行时已绑定实例；传入时若运行时未绑定则绑定同一实例，若绑定不同实例抛 `ValueError`）、`history_keep_terminal: int | None = None`（默认 `None` 解析为 `max_terminal_history`，若 `max_terminal_history` 也为 `None` 则为 `0`；显式非负整数可覆盖）。冷层存在时，`_enforce_terminal_history_locked` 先执行原 `max_terminal_history` 历史压缩，再按保留窗口把更旧的安全终态任务下沉到冷层并释放管理器 `_tasks` 槽位（计入 `tracked_tasks` 的任务被真正移除，因此可持续受理远超 `max_tracked_tasks` 的累计请求）；`max_tracked_tasks` 压力路径会先尝试按窗口换出，如仍满再强制 `keep_terminal=0` 换出可迁移终态，仍无空间才拒绝新任务 `CAPACITY_EXCEEDED`（不靠提高阈值、不丢历史）。`wait_task` 等待中的任务不会被换出，等待者仍先取得完整结果深拷贝，释放后由安全路径再换出；清理中/运行中/排队中/有等待者/延期压缩未完成一律保守留存。
- 换出条件与保守边界：管理器只迁移 `state="terminal"`、`cleaned=True`、`waiters==0`、回执已存在且运行时记录安全（已 finalize、无等待者、worker 已退出/事件已置位、无 pending compaction）的终态任务。候选冷记录使用管理器压缩摘要：正常终态 `ok/failed/timeout/cancelled` 存为 `terminal_summary/<原码>` 与固定“结果已回收”文案、`result=None`；`terminal_summary`/`unknown`（含 `OUTCOME_UNKNOWN`、`TERMINAL_WRITE_FAILED`）原样保留；管理器终态为 `conflict` 或 `storage_error` 的任务**保守留存热层不迁移**（避免与运行时/其他所有者冲突证据或异地记录混叠；在冲突/故障场景下仍受 `max_tracked_tasks` 保护，超限时明确 `CAPACITY_EXCEEDED`，不静默丢弃）。迁移前先做冷层容量准入；写入使用运行时 `_archive_task_request_to_cold` 在运行时锁内原子完成“安全校验 + 冷层插入 + 移除运行时对应记录/或确认已由 SQLite 驱逐的 unmanaged 证据 + 移除管理器任务槽位”，写失败/容量/冲突/运行时所有权或指纹不匹配时保持原热记录不动；管理器 `_SealedTask` 为支持此安全交接保留与运行时共享的 tiny `owner_token` 引用（阶段九只舍弃大对象，该 token 仅含一个布尔标记、无正文/授权引用），其余压缩字段不变。
- 冷层访问语义（manager 方法）：`query_task`/`wait_task`/`cancel_task` 在无热记录或工具不匹配时只读冷层（先对 `TaskAuthorization` 做本管理器有效性检查，失效/撤销/过期统一 `denied/PERMISSION_DENIED`；**严格类型鉴权**：原始/冷层访问统一先验证 `isinstance(authorization, Authorization|TaskAuthorization)`，`None`/任意伪 `allows` 对象一律 `denied/PERMISSION_DENIED`（提交路径 `rejected/PERMISSION_DENIED`），不抛异常、不读取 summary）。**错误工具与拒绝差异不泄露映射**：未授权 managed 记录同一管理器原始授权/其他 grant 无论工具 ID 匹配与否均 `denied`；跨管理器 managed 记录原始授权或有效新 grant 无论工具 ID 均 `not_found`；unmanaged 冷记录权限快照不足或 `TaskAuthorization` 访问无论工具 ID 均 `denied`；只有已通过鉴权的调用才做工具匹配。冷记录为 **manager 来源** 且工具匹配时：原始 `Authorization` 访问 unmanaged 记录必须满足其保存的权限快照 `required_permissions`，满足则返回 `terminal` 冷摘要（`accepted=True`、`duplicate` 按提交、`cold_history=True`、`reclaimed=True`、`result_available=False`、回执为无正文摘要，Unknown 保留原码/状态、取消标记保留），不满足返回 `denied/PERMISSION_DENIED`；`TaskAuthorization` 访问 unmanaged 冷记录统一 `denied`（与热记录一致）。managed 冷记录只允许**同一管理器实例**、同一有效 `TaskAuthorization`、且 `grant_binding` 匹配该 `grant_id` 与权限快照覆盖的授权访问；原始授权/其他 grant/撤销/过期/退休或淘汰 grant 均返回 `denied`（不泄露摘要）；**新管理器/重启后**（`manager_binding` 不同）对同一 managed 冷记录，原始授权或有效新 grant 查询/等待/取消返回 `not_found/REQUEST_NOT_FOUND`（不读取旧摘要/Unknown/工具映射），旧 grant 对象因管理器令牌不匹配返回 `denied`。**跨库校验**：冷记录存在且运行时 `SqliteStore` 同时存在同一 `request_id` 宿主行时，必须在返回冷摘要/处理提交前核对 ownership/tool/完整指纹/阶段/outcome 一致（`terminal_summary` 对应 terminal outcome、Unknown 对应 claimed+空 outcome）；不一致保守返回 `storage_error/STORE_UNTRUSTED`；SQLite managed 宿主行不能被不匹配 unmanaged 冷行遮蔽（原始/跨管理器返回 `not_found`，不一致提交返回 `STORE_UNTRUSTED` 保守失败）；合法双库 managed 证据通过仅宿主内部私有完整行读取核对一致后按原 manager grant 授权访问，公开 `lookup_invocation` 的 managed 隐藏投影不变。冷层不可用/损坏/容量错误返回 `state="storage_error"`、对应 `code`、`accepted=False`，不执行 handler；`task_tool_id` 对冷记录仅对同管理器/可路由 unmanaged 返回宿主路由工具 ID，**跨管理器 managed 冷行返回 `None`**（重启/跨管理器不能经 Core/IPC 路由探测工具身份），SQLite managed 宿主行与冷行不匹配时也隐藏返回 `None`，读写错误映射 `StoreUnavailableError`/`StoreUntrustedError`。
- 冷层提交重复/冲突/隔离：`submit_task` 在准备前/后只读冷层；对冷记录同样执行鉴权（unmanaged 原始授权必须满足旧权限快照；managed 必须同管理器有效匹配 grant；跨管理器 managed 原始授权拒绝 `PERMISSION_DENIED`，有效新 grant 直接拒绝 `REQUEST_CONFLICT` 且不创建任务/不调用 handler；`TaskAuthorization` 访问 unmanaged 冷记录拒绝 `PERMISSION_DENIED`）。相同工具/参数返回 `accepted=True, duplicate=True, cold_history=True` 的冷摘要且零执行；不同工具/参数返回 `rejected/REQUEST_CONFLICT` 零执行；旧热记录规则保持优先。运行时直调重复/错参/错工具/受管冲突由运行时冷层回退另行保护（不重放）。`history_store` 绑定冷层时，新身份提交前检查运行时 `SqliteStore`（若配置容量）和冷层 `can_accept_new()`：超限在执行副作用前返回 `rejected/CAPACITY_EXCEEDED`（消息区分 `STORE_CAPACITY`/`HISTORY_CAPACITY`），并累计管理器 `cold_capacity_rejections_total`/`store_capacity_rejections_total` 与存储 `capacity_rejections`；旧热/冷记录的查询、等待、取消、重复命中与冲突判定仍先按原语义处理，不被容量拒绝误伤；冷层/持久存储不可用/损坏在提交前失败闭合 `state="storage_error"`，不执行 handler。
- 统计与维护：`TaskStatus` 新增 `cold_history: bool=False`（`to_dict()` 附 `"cold_history"` 键；热/旧路径默认 `False`，保持旧字段结构兼容）；`GovernanceStats` 新增 `cold_history_enabled/cold_history_keep_terminal/cold_history_rows/cold_history_error/cold_spilled_tasks_total/cold_spill_failures_total/cold_spill_skipped_total/cold_spill_blocked_capacity_total/cold_capacity_rejections_total/cold_mismatch_rejections_total/cold_queries_total/cold_denied_total/cold_duplicates_total/cold_conflicts_total/store_capacity_rejections_total` 并在 `to_dict()` 输出；`cold_history_stats()` 返回管理器计数与冷层实际 `stats()`（`rows/error/store`）；`spill_history(keep_terminal=None)` 显式触发一次安全下沉（`keep_terminal` 非负整数或 `None` 用默认窗口）；`maintain()` 保持原语义并触发自动压缩/换出。正常路径统计使用冷层缓存行数避免高频锁竞争，详细 `cold_history_stats()`/CLI 采样读取实际数据库统计。
- 兼容性：不传冷层参数时管理器行为/回收/墓碑/统计字段默认值与原阶段九兼容；`_SealedTask` 阶段九布局仅新增共享 tiny owner token 用于阶段十安全交接；阶段九 `seal_terminal_tasks` 仍保留 `_SealedTask` 于 `_tasks` 并计 `tracked_tasks`，阶段十启用冷层时才会在安全条件下移除槽位并在冷层保留完整 tombstone/隔离绑定。

#### 4. Core/IPC 与全新错误码语义

- `CoreToolContract`/`LocalCoreService` 复用管理器冷层路由与授权规则；`_in_process_tool_id` 与原始授权提交预检会捕获 `manager.task_tool_id` 的冷层 `StoreError` 并映射 `_StorageFailure`；`STORAGE_CAPACITY` 加入 `CORE_ERROR_MESSAGES` 与 `_StorageFailure` 白名单，`STORAGE_UNAVAILABLE`/`STORE_UNTRUSTED` 保持原映射。Core 任务视图字段未增加（保持 `_TASK_VIEW_FIELDS` 严格校验），冷层历史在 Core 契约内统一归一化：`evidence="persistent"` 只配 `state="terminal"`、`accepted=False`、`receipt=None`、`result_available=False`（保留 `duplicate`/`reclaimed`/状态码/固定文案）；`evidence="persistent_unknown"` 对应冷层 `unknown`（包括 `OUTCOME_UNKNOWN`/`TERMINAL_WRITE_FAILED`）归一化为 `state="unknown"`、`code="OUTCOME_UNKNOWN"`、`accepted=False`、`receipt=None`（失败细节保留在文案，直接管理器 API 仍保留原码）；冷层重复提交返回 `duplicate=True`、`accepted=False`、`evidence="persistent"`（不新增进程内接受语义），冷层冲突返回 `rejected/REQUEST_CONFLICT`/`none`；冷层存储错误返回 `state="storage_error"`、对应码、`evidence="none"`、`tool_id=None` 且零执行；受管冷记录跨管理器/原始授权按上述 `not_found`/`denied`/`PERMISSION_DENIED`/`REQUEST_CONFLICT` 语义输出，不泄露摘要/结果/工具身份。原始未受管冷历史在重启后的新 Core 服务按当前原始权限读取摘要；managed 冷历史在新管理器仅同管理器有效匹配 grant 可读（重启后新管理器不可读，符合“仅按既有权限读取”）。

#### 5. `SqliteStore` 页/字节容量保护与安全维护（兼容 v1/v2）

- 构造扩展（全部可选关键字，默认行为/schema v2 完全不变）：`SqliteStore(path, *, busy_timeout_s=5.0, page_size=None, max_bytes=None, max_pages=None, journal_reserve_pages=8, insert_headroom_pages=2)`；`capacity_configured` 属性、`record_capacity_rejection()`、`can_accept_new()`、`capacity_stats()`（页大小/页数/freelist/主库与文件字节/日志/sidecar/行数/上限/有效页上限/拒绝与恢复计数/日志模式/auto_vacuum/can_accept）、`set_limits(max_bytes=..., max_pages=..., insert_headroom_pages=...)`（不能低于当前实际页数）、`maintenance(vacuum=False, clean_sidecars=True)`（与冷层相同的 SQLite 原生维护语义：行数与全字段摘要前后校验、完整性检查、VACUUM 临时空间预检、回收页/字节；**不删除任何 sidecar，统一交给 SQLite 处理**，只观测 `sidecars_before/after`、`sidecars_removed={}`、`sidecar_handling="sqlite"`；忙碌/并发变化返回 `status="busy"`/`"concurrent_change"` 与真实 `rows_preserved`；接近配额用回滚 INSERT 探针校验 `can_accept_new`/`capacity_stats()["can_accept_new"]`；统计附 `max_bytes_scope/sidecar_bytes_scope/sidecar_bytes_hard_limited/vacuum_temp_hard_limited`）。容量配置开启时新库在创建前设置页大小/`auto_vacuum=INCREMENTAL`，写连接设置 `journal_mode=DELETE`、`temp_store=MEMORY` 与 `PRAGMA max_page_count` 硬上限，`claim` 新行前做 `BEGIN IMMEDIATE` 内页/字节准入；已有 v1 库仍可只读返回 legacy（不因容量参数改语义），v1 写迁移仍无损保留旧行 NULL/拒绝闭合，v2 精确 DDL/表对象校验保持原样（默认不配置容量时不写 auto_vacuum、不改变既有 schema 行为）。
- 容量拒绝：`claim` 新身份超限或 SQLite FULL 抛 `StoreCapacityError(code="STORAGE_CAPACITY")`（运行时映射 `storage_error/STORAGE_CAPACITY` 零执行，管理器预检返回 `rejected/CAPACITY_EXCEEDED` 零执行）；已有记录命中/重复/冲突/旧查询不触碰新写入配额，仍可读/重放/拒绝冲突；`finish_terminal` 写失败仍走 `TERMINAL_WRITE_FAILED`/Unknown，不伪造成功。SQLite 临时故障/锁仍映射 `StoreUnavailableError`/`STORAGE_UNAVAILABLE`，损坏/篡改/legacy/不匹配映射 `StoreUntrustedError`/`STORE_UNTRUSTED`，服务在提交前/查询中失败闭合且不调用 handler。
- 容量/维护边界与恢复：与冷层相同，稳态预算为主库 + 回滚日志预留，`PRAGMA max_page_count` 硬限制 + 应用准入页/字节约束；`VACUUM` 需临时空间约 `2*db + reserve`，可用空间不足时预检抛 `StoreUnavailableError` 不改库；维护不删除任何行、不重写终态码/所有权/指纹；可通过维护回收碎片空间或 `set_limits` 提高配额恢复受理；**绝不使用 TTL、静默淘汰、删库重建或过期重执行**。

#### 6. 兼容、容量/清理与验证命令

- **默认模式与旧库**：`ToolRuntime()`/`AsyncTaskManager()`/`SqliteStore(path)` 不传新参数时零行为变化；默认内存模式无冷层持久化；`SqliteStore` v1 只读/写迁移、v2 schema/ownership/managed 隔离、阶段九四个 profile 与全部既有断言保持；新增 `StoreCapacityError`、冷层类/数据类从 `tools_runtime` 导出；`TaskStatus` 新增 `cold_history` 字段并包含在 `to_dict`，Core 严格视图未增字段。冷层使用独立文件/schema v1，不触碰 `SqliteStore` v2 表单对象白名单。
- **容量与边界语义汇总**：`journal_reserve_bytes=(journal_reserve_pages+1)*page_size`；`effective_page_limit=min(max_pages, floor((max_bytes-journal_reserve_bytes)/page_size))`；主库实际页数不得超过有效页上限，主库文件字节 + 预留日志头页不得超过 `max_bytes`；`journal_mode=DELETE`（无 WAL 常驻；残留 `-wal/-shm` 仅在维护完整性通过后清理并报告）、`temp_store=MEMORY`、新容量库 `auto_vacuum=INCREMENTAL`；默认 `insert_headroom_pages=2` 覆盖 B-tree/WITHOUT ROWID 分裂多页分配边界（设过小可能由 SQLite 硬上限拒绝并记容量错误，仍不越限/不丢旧行）；`VACUUM` 临时空间需宿主磁盘可用，不计入稳态 `max_bytes`；维护/清理侧车需避免同库并发写者（本地 `RLock` 只串行同实例，跨进程由 SQLite 锁/忙超时约束；跨主机/网络文件系统未验证）；冷层/持久存储均不保存参数/结果/凭据，仅保留身份、32 字节完整指纹、摘要/终态码/固定文案、权限快照（管理器冷记录）与授权绑定哈希（无原始 grant_id/授权对象/密钥）；受管跨管理器冷历史不可读且碰撞零执行；管理器 `conflict`/`storage_error` 任务保守留热不迁移；纯内存运行时+共享冷层不是跨进程原子认领协议（跨重启并发竞争需配合 `SqliteStore` 或宿主序列化）；冷层冷行与 SQLite 持久行按唯一身份线性保留、不删除/TTL，达到配额后拒绝新身份并依赖维护/显式扩容恢复，旧查询/重放仍有效；被拒绝/损坏/篡改/不可用均失败闭合不调用 handler。
- **`stability_acceptance.py` 阶段十默认路径**：`governed`（默认）与 `runtime-only` 启用共享 `SqliteHistoryStore` 冷层（`page_size=4096, max_bytes=32MiB, max_pages=8192, journal_reserve_pages=8, insert_headroom_pages=2`）并把管理器热层上限从阶段九的 growth tolerance 收紧为实际可换出阈值（main 512、auth 128、sqlite 128，保留窗口 64/32/32），同时为 SQLite 服务存储配置容量（`page_size=4096, max_bytes=8MiB, max_pages=2048, journal_reserve_pages=8, insert_headroom_pages=2`）；`legacy`/`collector-only` 关闭冷层与容量配置保持阶段九旧形态。同一真实时长/节奏/断言/子进程/清理负载继续运行，结束时 `reclaim(0)` 后再 `spill_history(0)` 把剩余热终态全部安全归档到冷层并校验 `cold_spill_ok`、冷层容量页/字节在配额内、无容量拒绝/换出失败；长测新增检查 `cold_history.tiering_exercised`（`--duration>=60` 要求确有冷层行/换出）与 `no_unexpected_rejections`。采样/峰值/证据在保留阶段九指标基础上新增 `cold_history_enabled/cold_history_rows/cold_store_error/cold_spilled_tasks_total/cold_spill_failures_total/cold_spill_blocked_capacity_total/cold_capacity_rejections_total/cold_queries_total/cold_duplicates_total/cold_conflicts_total/history_store_page_count/freelist_count/db_bytes/file_bytes/journal_bytes/wal_bytes/shm_bytes/max_bytes/max_pages/effective_page_limit/can_accept_new/sqlite_store_page_count/row_count/capacity_rejections/can_accept_new` 等，`parameters.retention_limits` 记录冷层/容量配额与热层阈值，最终 `retention`/顶层 `cold_history` 在删除临时目录前抓取实际冷层 `stats()`、各管理器 `cold_history_stats()` 与 SQLite 存储 `capacity_stats()`（`manager_stats_final` 同样在退出前抓取），避免清理后误读缺失文件。
- **专项验收 CLI `retention_tier_acceptance.py`**：独立可运行、无网络/无真实桌面/无私有数据，仅自建短路径临时目录（退出自动删除）与合成 handler/Core IPC，默认约 1 秒级。命令示例（输出外部路径，勿提交）：
  ```bash
  # 默认覆盖多轮热层换出、冷层查询/重复/冲突/取消/Unknown/权限与 managed 隔离、
  # 独立重启、冷层容量耗尽+维护回收/扩容恢复、以及 SqliteStore 容量保护与恢复
  PYTHONDONTWRITEBYTECODE=1 python3.12 -W error::ResourceWarning \
    spikes/tools-runtime/retention_tier_acceptance.py \
    --output /tmp/tools-runtime-retention-tier.json
  ```
  可用参数：`--rounds`（默认8，热换出轮数）、`--tasks-per-round`（默认4）、`--hot-limit`（默认8，管理器热上限）、`--hot-keep`（默认2，热保留窗口）、`--cold-page-size`（默认1024）、`--cold-max-pages`（默认512，分级阶段冷库配额）、`--capacity-cold-pages`（默认30，小配额冷库）、`--capacity-store-pages`（默认16，小配额 SqliteStore）；要求 `rounds*tasks_per_round > hot_limit`。JSON 证据包含 `phases.tiering`（每轮 `tracked_tasks/cold_history_rows/cold_spilled/full/sealed`、`hot_peak_tracked`、冷层实际行/页/文件字节/freelist/初始与最终配额统计、查询/重复/冲突/错工具/取消/取消重放/Unknown/权限拒绝、managed 同管理器隔离/撤权、重启后原始 vs 受管隔离与零执行、正文/凭据不落库检查）、`phases.cold_capacity_recovery`（拒绝前接受数/拒绝码/执行计数、冷层满时旧查询/重复/冲突、维护前后页/字节/freelist/行/摘要/回收页/回收字节/`status/busy/concurrent_change/sidecars_removed={}/sidecar_handling="sqlite"/limits_scope`、未知文件不被触碰、维护后自动恢复新身份、`set_limits` 扩容后继续受理、最终统计）、`phases.sqlite_store_capacity_recovery`（SqliteStore 容量拒绝/零执行/旧重放/维护行保持、`status/busy/concurrent_change/sidecar_handling` 与未知文件保护/扩容恢复）与 `cleanup`（临时目录删除、服务/管理器关闭、无残留线程/错误）及 `judgment`；脚本以退出码 0/1/2 表示通过/验收失败/参数输出错误。
- **针对性回归**：`tests/test_cold_history_tiering.py` 覆盖冷层 schema/严格校验/损坏与篡改、managed 投影隐藏、写入重复/冲突/并发与页/字节容量、VACUUM/低磁盘预检/残留 sidecar/限值调整、管理器多轮热换出/热峰值/冷查询/重复/冲突/取消/Unknown/失败/写失败证据/冲突保守留存、在途/等待者/清理中保护、managed 授权隔离/撤销/跨重启/无凭据落库、运行时直调换出/重启回退/不可用失败闭合、冷层与 SqliteStore 容量耗尽后维护/扩容恢复、多连接并发 claim 零超限零副作用、Core/IPC 冷层查询/重复/冲突/取消/Unknown/重启/managed 隔离与存储错误映射；另含专项 CLI 可重复成功冒烟。
- **精确复验命令**（在工作树根目录执行，双版本；`TMPDIR` 指向 `spikes/tools-runtime/.tmp-*` 并在命令结束清理，`-B`/`PYTHONDONTWRITEBYTECODE=1` 防 pycache，最后清理 `.tmp*` 与 `__pycache__`、`git diff --check`）：
  ```bash
  # 在仓库工作树根目录（spikes/tools-runtime 所属工作树）执行
  # 1) 双版本全测（Python 3.12 / 3.15，-W error::ResourceWarning）
  for PY in python3.12 python3.15; do
    TMP="$(mktemp -d spikes/tools-runtime/.tmp-tmpdir.XXXXXX)"
    TMPDIR="$PWD/$TMP" PYTHONDONTWRITEBYTECODE=1 "$PY" -B -W error::ResourceWarning \
      -m unittest discover -s spikes/tools-runtime/tests -v || { rm -rf "$TMP"; exit 1; }
    rm -rf "$TMP"
  done
  # 2) 双版本原 7 个示例（示例位于 spikes/tools-runtime，逐个运行并清理临时输出）
  for PY in python3.12 python3.15; do
    for EXAMPLE in example durable_example interface_example p0_example p1_example p2_example core_example; do
      TMP="$(mktemp -d spikes/tools-runtime/.tmp-tmpdir.XXXXXX)"
      TMPDIR="$PWD/$TMP" PYTHONDONTWRITEBYTECODE=1 "$PY" -B -W error::ResourceWarning "spikes/tools-runtime/${EXAMPLE}.py" || { rm -rf "$TMP"; exit 1; }
      rm -rf "$TMP"
    done
  done
  # 3) 双版本专项压力验收（JSON 输出到独立外部/临时目录，勿提交）
  for PY in python3.12 python3.15; do
    TMP="$(mktemp -d spikes/tools-runtime/.tmp-tmpdir.XXXXXX)"
    TMPDIR="$PWD/$TMP" PYTHONDONTWRITEBYTECODE=1 "$PY" -B -W error::ResourceWarning \
      spikes/tools-runtime/retention_tier_acceptance.py --output "$PWD/$TMP/retention-tier.json" || { rm -rf "$TMP"; exit 1; }
    rm -rf "$TMP"
  done
  # 4) 双版本短时稳定性回归 + 四组对照 + 空闲间隔冒烟（本次最终复验为 12s；可按需加长至 30s；1800 秒长测本轮未运行，待本地 Codex 独立验收执行）
  for PY in python3.12 python3.15; do
    for PROFILE in governed legacy collector-only runtime-only; do
      TMP="$(mktemp -d spikes/tools-runtime/.tmp-tmpdir.XXXXXX)"
      TMPDIR="$PWD/$TMP" PYTHONDONTWRITEBYTECODE=1 "$PY" -B -W error::ResourceWarning \
        spikes/tools-runtime/stability_acceptance.py --duration 12 \
        --sample-interval 3 --retention-profile "$PROFILE" \
        --output "$PWD/$TMP/stability-${PROFILE}.json" || { rm -rf "$TMP"; exit 1; }
      rm -rf "$TMP"
    done
    # 空闲间隔冒烟（各批次间隔 >2s 验证 socket 空闲超时复用）
    TMP="$(mktemp -d spikes/tools-runtime/.tmp-tmpdir.XXXXXX)"
    TMPDIR="$PWD/$TMP" PYTHONDONTWRITEBYTECODE=1 "$PY" -B -W error::ResourceWarning \
      spikes/tools-runtime/stability_acceptance.py --duration 12 \
      --cycle-interval 2.5 --auth-interval 2.5 --queue-interval 3.0 \
      --sqlite-interval 2.5 --process-interval 3.0 --sample-interval 3 \
      --output "$PWD/$TMP/stability-idle.json" || { rm -rf "$TMP"; exit 1; }
    rm -rf "$TMP"
  done
  # 完整 1800 秒真实时长（本轮未运行，待本地 Codex 独立验收执行）：
  # PYTHONDONTWRITEBYTECODE=1 python3.12 -W error::ResourceWarning \
  #   spikes/tools-runtime/stability_acceptance.py --duration 1800 \
  #   --output /tmp/tools-runtime-stability-1800.json
  ```
- **阶段十本机最终验证记录与未验证项**：Python 3.12 与 3.15 全测各 177 项 `OK`（`-W error::ResourceWarning`；3.12 18.163s、3.15 17.903s，含 27 项冷层/容量与集中审查返修回归及专项 CLI 冒烟）；原 7 个示例双版本全部 exit 0；专项 `retention_tier_acceptance.py` 双版本均 `passed` 311 项（3.12 1.026s、3.15 1.043s；多次复验 0.959–1.104s 结果一致）：分级阶段 37 个任务/热峰值 2/换出 37/冷层 37 行 46 页 47104 字节、实际 handler 执行 36（排队取消未执行）、无正文/凭据落库、重启后原始未受管可读/managed 隔离且新 handler 零执行；冷层容量阶段接受 106 后以 `CAPACITY_EXCEEDED` 拒绝新身份且 handler 计数保持 106，旧查询/重复/冲突有效，维护 `status="ok"/busy=False/concurrent_change=False` 保留 106 行/摘要一致并回收 4 页 4096 字节（维护后主库 106 行 25 页 25600 字节、`can_accept_new=True`、`sidecars_removed={}`、`sidecar_handling="sqlite"`，未知文件不被触碰），维护后与扩容 `set_limits(max_pages=48)` 后各恢复执行 1（共 108）、最终 108 行 27 页 27648 字节；SqliteStore 阶段接受 73 后以 `CAPACITY_EXCEEDED` 拒绝且 handler 保持 73，旧查询/重复/冲突有效，维护 `status="ok"/busy=False/concurrent_change=False/sidecars_removed={}/sidecar_handling="sqlite"` 保留 73 行/摘要一致（回收 0 页 0 字节，未知文件不被触碰），扩容 `max_pages=48` 后恢复执行 1（共 74）、最终 74 行 16 页 16384 字节；两阶段清理均临时目录删除、服务/管理器关闭成功、无残留线程/错误。短时 `stability_acceptance.py` 12s 四组（`--sample-interval 3`，`governed/legacy/collector-only/runtime-only`）Python 3.12/3.15 均 `passed` 且失败检查 0：四组均 24 cycles（实际执行 auth_hold 13 / echo 49 / hold 8 / sqlite 13）；governed/runtime-only 冷层最终 114 行 11 页 45056 字节、采样热层峰值 `tracked_tasks=89`、最终累计换出 114（main 89、auth 13、sqlite 12），`legacy`/`collector-only` 无冷层/无换出、热峰值 114；governed SQLite 服务存储最终 13 行 4 页；所有组清理临时目录删除、服务 CLOSED、管理器 SHUTDOWN_COMPLETE、无错误；3.12/3.15 空闲间隔冒烟（cycle/auth/sqlite 2.5s、queue/process 3.0s、duration 12）均 `passed` 5 cycles、受控空闲 2.05s（实测 2.0516s/2.0519s）后 `FRAME_TIMEOUT`/`CONNECTION_CLOSED`、只读重查执行恰 1 且回执匹配、冷层 62 行 8 页 32768 字节，清理无错误。未运行完整 1800 秒长测（本轮不写未实测结论，待本地 Codex 独立验收执行），不声称验证 1800 秒长期内存/磁盘曲线；冷层与容量仅验证本机 macOS/POSIX 本地文件系统与受控小配额/故障注入，未验证其他平台、网络文件系统、真实磁盘满/掉电/断电恢复、跨主机 SQLite 锁或高并发长期性能；预检非预留/无 SQLite 仅冷层崩溃边界、受限维护并发窗口与容量满时旧身份回放限制见上文边界说明。
- **阶段十一本机最终验证记录与未验证项（集中审查返修后）**：Python 3.12 与 3.15 全测各 193 项 `OK`（`-W error::ResourceWarning`；含 16 项可靠历史回归（含无 fcntl 独立子进程回归），3.12 25.489s、3.15 24.929s）；原 7 个示例双版本全部 exit 0；原 `retention_tier_acceptance.py` 双版本均 `passed` 311 项（3.12 1.145s、3.15 1.165s，旧 v1 冷层路径不变）；无 `fcntl` 独立子进程回归通过（默认纯内存包/v1 可用、v2 创建/迁移/打开/认领/封存/查询明确 `StoreUnavailableError` 失败闭合且 `ReliableClaimResult` 在 `__all__`）；新 `reliable_history_acceptance.py` 双版本均 `passed` 67 项检查、实际拉起 56 个子进程、临时目录删除/无残留子进程/无清理错误（3.12 4.867s、3.15 6.012s）：同身份竞争单副作用与重启回放、小配额抢占/拒绝零副作用/旧重放冲突/释放终态/扩容恢复、迁移前旧 v1 句柄与可靠句柄真实跨进程并发执行恰一次且旧句柄强制可靠、在途 handler 子进程持 claim 时无参/显式封存均返回 0 且 `VACUUM` 保留 claimed 行摘要并在释放后正常终态、cold_only/dual_store 三崩溃点与运行时应答、以及四项双库中间窗口（runtime/manager × 冷层 claim 后 SQLite claim 前、SQLite finish 后冷层 finish 前）真实子进程中断/重启/双库维护/再次重启均保持 Unknown 或 `STORE_UNTRUSTED`、独立副作用仍 0/1 且无二次执行（崩溃后显式安全封存可用、无参封存返回 0）；短时 `stability_acceptance.py --duration 5 --sample-interval 1` 四组 profile 双版本均 `passed`、失败检查 0、临时目录删除且无清理错误（约 7.06–7.09s）：governed/runtime-only 冷层 v2 固定占用路径最终 62 行（59 终态 + 3 持久 `claimed` 崩溃 Unknown）10 页、`reliable_claims_total=50`、`reliable_finishes_total=47`、`finish_failures_total=0`，legacy/collector-only 保持无冷层，所有组负载/清理断言保持；满额固定占用终态额外用 512/1024/2048/4096 页大小、长身份/大量权限快照、正向/逆序/随机顺序与整批封存压力实测（含 `freelist=0` 与极小配额）全部无新页失败。完整 1800 秒稳定性验收本轮未运行，不声称已跑满 1800 秒或验证长期内存/磁盘曲线；按本地 Codex 独立验收流程另行执行；已知边界：固定 `terminal_padding` 保留预留占用（`VACUUM` 不缩行回收）、双 SQLite 文件无法跨库原子提交、原 `SqliteStore` 双库终态仍可能失败（失败保 Unknown）、迁移须在无并发 v1 写入/在途执行的维护窗口进行且旧二进制不得用于 v2 库，安全恢复仅显式列 ID 且无活跃守卫时可用，详见阶段十一说明与限制段。
### 可靠历史路径：原子容量预留、跨进程认领与崩溃恢复（阶段十一 P1，集中审查返修）

阶段十一解决阶段十仅冷层时容量预检非原子、跨进程同身份竞态、崩溃后可能重放，以及审查发现的未标记句柄绕过、危险批量封存、双库中间窗口与 WITHOUT ROWID 变长记录写满问题。新能力通过 `SqliteHistoryStore(..., reliable_history=True)` 启用 schema v2；默认 `False` 仍创建/读写真正 v1 数据库，保持旧 `retention_tier_acceptance.py` 311 项与既有 v1 流程不变。任何本版本句柄（不论构造参数）一旦观察到数据库已是 v2，其运行时/管理器路径都强制可靠语义，详见下文迁移边界。

#### 1. 接口、schema v2 与固定占用终态更新

- **Schema v2**：`cold_history` 增加 `claim_token_hash` 与 `terminal_padding`。`claimed` 行固定 `receipt_code="TERMINAL_WRITE_FAILED"`、固定占位文案（阶段十二起新行为 48 字节固定文案以降低固定占用；旧 v2 的 256 字节占位文案仍可解码、对账修复与同长度结算）、`reclaimed=1`、`cancel_requested=0`、`completed_seq=0`、32 字节 `claim_token_hash`、`terminal_padding IS NULL`；终态行 `claim_token_hash IS NULL`，可靠结算的终态行 `terminal_padding` 为全零字节填充（非可靠 `insert` 的终态行可为 NULL）。精确 DDL/schema/user_version=2 校验；旧 v1 库在 `reliable_history=True` 首次打开时于 `BEGIN IMMEDIATE` 事务内重命名/复制/替换为 v2 并保留旧行；旧 v1 句柄仍按 v1 创建/读写，v2 库可被默认句柄读取。损坏/非零填充/错误 token hash/schema 篡改一律 `StoreUntrustedError` 失败闭合（含 `stats()`/`maintenance()`）。
- **有效可靠语义不依赖构造参数**：`SqliteHistoryStore.reliable_history` 与 `schema_version` 按数据库实际 schema 动态刷新；默认句柄打开已升级 v2 库、或迁移前打开的 v1 句柄在迁移后任意操作/运行时判断时都会看到 v2 并强制走可靠路径。迁移事务外的旧 v1 路径只在真正 v1 库运行；v1 迁移事务兼容与旧行保留由回归覆盖。
- **`claim_reliable(*, request_id, tool_id, fingerprint, ownership, manager_binding, grant_binding, required_permissions, source) -> ReliableClaimResult`**：`BEGIN IMMEDIATE` 原子查旧行并严格比较身份键（工具、完整 64 hex 指纹、ownership、manager/grant 绑定、权限快照、source）；新行插入填充 `claimed` 行并提交，只返回本次 32 字节随机 `claim_token`（`repr` 隐藏，不落库/不进 stats；库内仅 `SHA-256(prefix+token)`），同时持有共享进程守卫（`<db>.reliable.lock`，0600，POSIX `flock`）直到结算/释放或进程退出。旧行按相同身份返回 `terminal`/`unknown`/`conflict`/`storage_error`，跨身份/权限/source 返回 `conflict`，不重写、不重领、不执行 handler；容量不足/满返回 `StoreCapacityError` 计数 `capacity_rejections`。
- **固定占用可靠终态（审查问题 4）**：`finish_claim()` 与显式封存使用 `terminal_padding` 将新行的**精确 SQLite record payload 字节长度**补齐到与原 `claimed` 行完全一致（按 SQLite 头/varint/序列类型公式计算并校验），以单条 `UPDATE` 原位替换，不再依赖删除/重插或缩短布局；因此不会因 WITHOUT ROWID 本地/溢出页布局变化或 B-tree 再平衡在同一事务内申请新页。v2 可靠容量准入另保留至少 2 个 admission headroom 槽（即硬配额下至少留 1 个空闲页作安全余量；`insert_headroom_pages` 更大时按更大者）。已用 512/1024/2048/4096 页大小、最长身份/大量权限快照/多种长记录、正向/逆序/随机完成顺序、满额（含 `freelist=0`）逐步结算和整批显式封存实测全部成功，页/字节始终不超硬限。**保证与边界**：正常无 IO/磁盘/损坏故障时满额终态更新不需要额外新页；但 `terminal_padding` 保留原预留占用（不再回收行长），维护 `VACUUM` 只保证保留行与摘要、不会进行缩行回收，容量恢复依赖 `set_limits` 扩容；真实磁盘满、日志/IO 失败、锁超时或库损坏仍可能使终态写入失败，此时事务回滚、原 `claimed` 行保留并投影 Unknown（绝不误报成功或二次执行）。原独立 `SqliteStore` 没有固定占用预留，双库模式下其终态仍可能因容量/磁盘失败，运行时捕获后返回 `TERMINAL_WRITE_FAILED` 并保留两库 `claimed` Unknown（见下）。
- **`finish_claim(request_id, claim_token, *, outcome_code, cancel_requested=False, completed_seq=None, receipt_message=_RECLAIMED_SUMMARY_MESSAGE) -> "updated"|"conflict"|"missing"`**：`BEGIN IMMEDIATE` 内常量时间校验 token/claimed 状态，成功以固定长度 `UPDATE` 写 `terminal_summary`、清 token hash；错 token/重复结算 `conflict`，无行 `missing`，非法 outcome/文案/参数 `ValueError`；成功/失败均在本进程结束时释放匹配的本地 claim 守卫（错 token 不释放）。失败回滚保留 `claimed` 行。
- **平台与共享锁路径依赖**：可靠守卫锁依赖 POSIX `fcntl.flock`，模块顶层将 `fcntl` 作为可选依赖导入。缺少 `fcntl` 的环境仍可导入默认 `tools_runtime` 包、运行纯内存后端和旧 v1 冷层；但 schema v2 可靠能力（`reliable_history=True` 创建、v1→v2 迁移、打开已有 v2、认领、显式封存、v2 读取等）均明确抛出 `StoreUnavailableError` 失败闭合，不会无锁降级或绕过 v2。共享锁文件位于数据库路径旁（同为 0600）；仅保证同一本机/本地文件系统上访问**同一真实（规范化绝对）路径**的协作进程共享守卫锁，不同符号链接/别名/挂载路径访问同一 SQLite 文件不视为受支持的锁共享配置，Windows/非 POSIX 平台未验证。
- **安全显式恢复（审查问题 2）**：无参数 `seal_unknown_claims()` 的危险批量入口已禁用，恒返回 0 且不修改任何行；未决 `claimed` 行本身已投影为 `OUTCOME_UNKNOWN` Unknown，可原样永久保留。仅提供 `seal_unknown_claims(request_ids=[...])` 显式列表入口，且必须先非阻塞取得独占守卫锁——只有证明没有任何本版本协作进程/句柄仍持有活跃 claim 守卫时才执行（存在在途 handler/本进程活跃守卫时返回 0、不改任何行）；成功只把列出的 `claimed` 行以固定保留长度转为 `unknown/OUTCOME_UNKNOWN` 固定文案，保留身份/归属/绑定/权限/source，不删除行、不重领、不写伪成功；重复/已终态返回 0。`release_claim_guard(request_id, claim_token)` 可在直接 API 调用方确认执行结束后释放本地守卫（不改变持久行，claim 仍为 Unknown）；超时/时长从不用于猜测释放或封存。并发在途进程维护 `VACUUM` 可正常保留 `claimed` 行与摘要，释放后原 handler 仍能正常写回终态（专项 CLI 与回归覆盖）。
- **`lookup_reliable_status(request_id)`** 返回原始状态；`lookup_record` 对 `claimed` 投影 Unknown 且不暴露 token/填充/占位文案；`stats()` 新增 schema 状态/版本、有效与请求 reliable 标志、`claim_rows/terminal_rows/unknown_rows/conflict_rows/storage_error_rows`、`reliable_claims_total/claim_reliable_existing_total/reliable_claim_conflicts_total/reliable_finishes_total/reliable_finish_failures_total/reliable_unknowns_sealed_total` 等；`ReliableClaimResult` 由 `tools_runtime` 导出。`maintenance(vacuum=False/True)` 的全字段摘要覆盖 token hash 与 `terminal_padding`，VACUUM 前后行/摘要一致；`can_accept_new()`/near-limit 回滚探针对 v2 使用完整填充 claim 代表行。

#### 2. 迁移维护窗口、运行时/管理器/Core 与双库边界

- **迁移维护窗口与旧二进制限制（审查问题 1）**：本版本对“同一已升级库”的所有句柄强制可靠语义，包括迁移前打开但迁移后首次使用的旧 v1 句柄，以及不带 `reliable_history=True` 打开 v2 的句柄；默认运行时/管理器因此不会再按 v1 预检绕过认领。**迁移自身仍应在维护窗口执行**：不要在本版本旧 v1 写入者/在途执行尚未结束时同时打开可靠句柄迁移，或让 v1 预检与迁移事务并发；本实现不提供跨版本迁移互斥锁，迁移维护窗口内应先停止 v1 写入/在途执行，待迁移提交后再启动 v2 可靠读写。阶段十一之前的旧二进制不识别 v2 schema/固定填充/守卫锁，不得在升级后的 v2 库或迁移窗口继续运行（应全部升级到本版本或仅备份读取）。真正 v1 库未迁移时保持旧行为与旧测试/CLI 兼容。管理器 worker 在可靠 v2 下必须带 manager source/权限快照上下文；若迁移竞态导致上下文缺失则保守返回 `STORE_UNTRUSTED` 而非降级为无历史快照的 runtime source claim。
- **handler 前认领与直接 invoke 历史权限（审查问题 1）**：运行时在可靠历史层（仅冷层或双库）新身份执行前先 `claim_reliable`，只有新建 `claimed` 才启动 handler；预存终态/Unknown/冲突/容量拒绝均零执行。双库模式先做 `SqliteStore` 容量预检，再冷层 claim，handler 前完成 SQLite claim。直接 `invoke` 对旧冷行同时校验**当前工具权限**（`_validate_call_locked`）与冷行**历史权限快照**（`required_permissions`）：权限变更后只持新权限或只持旧权限均 `PERMISSION_DENIED` 且零执行/无正文泄露，仅两者都满足才返回无正文终态摘要；错误工具/参数不泄露旧状态；管理器/受管/Core/IPC 的历史隔离、权限快照、跨管理器隐藏与 `task_tool_id` 隐藏保持不变。`claim_token`/授权凭据/参数/结果正文/填充外的原始证据不进入冷层记录或 Core 回显。
- **终态顺序与双库失败（审查问题 3、4）**：`_complete_owned` 对 `OUTCOME_UNKNOWN` 保留 `claimed` 行；配置 SQLite 时先 `SqliteStore.finish_terminal`，成功后再 `finish_claim` 冷层。SQLite 终态失败：不调用冷层 finish，两库均保持 `claimed`，回执 `TERMINAL_WRITE_FAILED`，后续查询/重试投影 Unknown，绝不误报成功/二次执行；显式安全封存后 SQLite claimed 与冷层 unknown 投影仍一致 Unknown。SQLite 终态成功但冷层 finish 失败/崩溃：形成跨库不一致，后续新运行时/重启查询与重试明确 `STORE_UNTRUSTED`（同进程热缓存只返回保守 `TERMINAL_WRITE_FAILED`/Unknown，不返回成功），显式封存冷层后仍保持保守不一致；不自动补偿删除或重放。跨 SQLite 文件无法原子提交，未实现跨库事务/自动对账/跨主机 exactly-once；但两库写入中间窗口（冷层 claim 后 SQLite claim 前、SQLite finish 后冷层 finish 前）均有真实子进程 `os._exit` 崩溃、重启 Runtime/Manager/Core 三查询路径、重试/冲突、再次重启、独立副作用计数、双库维护与失败闭合回归。
- **观察钩子与清理（审查问题 2）**：`ToolRuntime(..., reliable_step_hook: Callable[[str, str], None] | None = None)` 回调仅 `(step, request_id)`；步骤新增 `claim_committed`、`after_cold_claim_before_sqlite_claim`、`before_handler`、`before_terminal_write`、`after_sqlite_terminal_before_cold_finish`、`after_terminal_write`、`left_unknown`、`terminal_write_failed`。普通异常（`Exception`）被吞掉并累计 `reliable_hook_errors_total`，不破坏认领、清理、等待者、终态或守卫释放；子进程 `os._exit`/强杀仍作为真实崩溃同步点（不被吞掉，依赖 OS 释放守卫与持久行）。等待者/运行中 worker/compaction pending 继续阻止提前归档/删除；同步/异步取消、超时、停权、撤销均走同一终态/Unknown 路径且不保证回滚已发生副作用。
- **管理器换出**：执行成功任务换出时核对可靠持久行（身份/归属/绑定/权限/状态/码/工具/指纹与双库宿主行一致性）后归档热记录，不再二次插入冷层；缺失/不一致保守保留热证据并计失败/冲突。从未进入运行时的排队取消/撤销任务仍仅在容量可用时持久化无副作用的终态摘要，已有同身份行则冲突保守。未被本阶段覆盖的旧二进制并发、网络/非本地文件系统锁语义、真实掉电/磁盘满恢复、进程后端孤儿副作用等见“限制与未验证项”。

#### 3. 专项 CLI、命令与测试

- **独立专项 CLI `reliable_history_acceptance.py`**（不进入快速 unittest；当前默认共 67 项检查、约 6 秒、实际拉起约 56 个本机子进程；输出仓库外 JSON，自建 0700 临时目录退出删除，仅合成子进程/文件/计数）：
```bash
PYTHONDONTWRITEBYTECODE=1 python3 -W error::ResourceWarning \
  spikes/tools-runtime/reliable_history_acceptance.py \
  --output /tmp/tools-runtime-reliable-history.json
# 可调：--contenders（默认 4）、--quota-contenders（默认 16）、
# --quota-max-pages（默认 7、最小 6；--child-timeout 默认 12 秒）
```
  阶段与断言：`same_identity_race`（多进程同身份竞争，一执行其余安全 Unknown/拒绝，重启只读重查终态与副作用仍 1）；`small_quota_contention`（小配额多身份抢占、在途占满时新身份 `STORAGE_CAPACITY` 零副作用、旧 claimed 查/重放/冲突零重放、释放终态后旧重放/冲突、扩容恢复一次）；`migration_and_unflagged_handles`（真实两进程：先打开 v1 旧句柄、再由可靠句柄迁移，barrier 后并发同身份，旧句柄强制有效可靠且总副作用恰 1、单终态行、旧库保留）；`inflight_maintenance_and_seal`（真实在途 handler 子进程持 claim 时，父进程无参/显式封存均返回 0、`VACUUM` 保留 claimed 行摘要、释放后 handler 正常终态且副作用仍 1）；`synthetic_crash_recovery`（cold_only 与 dual_store × `before_handler`/`before_terminal_write`/`after_terminal_write` 三崩溃点，重启、显式安全封存、重试、维护保留/页字节回收与再次重启零二次执行；无参封存返回 0）；`dual_intermediate_windows`（runtime/manager 两条路径 × `after_cold_claim_before_sqlite_claim` 与 `after_sqlite_terminal_before_cold_finish` 两真实崩溃窗口：记录崩溃后冷层 claimed/SQLite 缺失或 terminal 状态，重启后 Runtime/Manager/Core 查询与 Runtime 重试/冲突路径分别返回 Unknown 或 `STORE_UNTRUSTED` 且无成功回执/无结果正文，双库维护保留行摘要，再次重启仍保守且副作用仍 0/1）；`cleanup` 检查临时目录删除、无残留子进程、无清理错误。JSON 记录子进程 PID/退出码、提交/执行/拒绝/重查/副作用计数、数据库行/claim/终态/页/字节/回收/维护、`post_vacuum_db` 与清理结果；任何断言/异常/清理失败非零退出并留证。
- **专项回归测试**：`tests/test_reliable_history.py` 现 16 项（原 10 项 + 集中审查返修 5 项：全页大小/长身份/任意完成顺序满额固定占用终态；安全显式封存/活跃守卫/跨句柄/释放恢复；迁移前旧句柄与未标记句柄强制可靠、管理器迁移上下文与直接 invoke 历史权限变更；普通 hook 异常下等待者/终态/双库清理；原 `SqliteStore` 双库终态写入失败保 Unknown 与冷层失败不一致保守；以及 1 项无 `fcntl` 独立合成回归），含专项 CLI 冒烟。双版本全测命令不变：
```bash
PYTHONDONTWRITEBYTECODE=1 python3.12 -W error::ResourceWarning \
  -m unittest discover -s spikes/tools-runtime/tests -v
PYTHONDONTWRITEBYTECODE=1 python3.15 -W error::ResourceWarning \
  -m unittest discover -s spikes/tools-runtime/tests -v
```
- **稳定性默认命令不变**：`stability_acceptance.py --duration 1800 --output ...` 默认 governed 共享冷层仍启用可靠 v2；证据 `retention.cold_history_final.store`、`retention.reliable_history` 与采样 metrics/peaks 记录 claim/终态/Unknown/完成/失败计数，并断言 `reliable_claims_total == reliable_finishes_total + claim_rows`、`finish_failures_total == 0`、行数 = 终态行 + 开放 claim 行；固定占用终态行保留预留足迹，容量余量/长测由 32MiB/8192 页配额约束，完整长测本轮未运行、不写未实测结论，按本地 Codex 独立验收流程另行执行，短时回归保持原负载/清理/断言不减且通过；关闭冷层的 profile 保持无冷层。

### 双库对账恢复与可靠持久化性能优化（阶段十二 P1）

阶段十二针对阶段十一 1800 秒基线中暴露的 CPU/空间/内存开销做真实默认可靠路径优化，并新增宿主侧显式、保守、可审计、可重复的双库对账与恢复。默认 `reliable_history=True`/`stability_acceptance.py --duration 1800` 仍走可靠 v2 路径，负载节奏、同步/耐久级别（`synchronous=FULL`、`BEGIN IMMEDIATE`/提交、独占/共享守卫锁）、完整指纹/权限快照/managed 隔离/崩溃防重放/满额固定占用/旧 v1/v2 兼容/清理与可观测语义均保持；未降低负载、未跳过安全校验、未丢弃历史、未放宽断言。

#### 1. 成本定位与优化机制

- **定位（阶段十一基线）**：profile 与专项基准显示，旧实现每个 claim/finish/lookup/stats 均重新打开/关闭 SQLite 连接，执行多次 `PRAGMA` 与完整 `BEGIN/ROLLBACK + PRAGMA user_version + sqlite_master` schema 快照；`stats()` 每次 `fetchall()` 全表并在 Python 逐行解码（长测中 16k 行 × 每次采样）；观测采样频繁触发整表复制/解码与连接分配；`claimed` 固定 256 字节占位消息令每行约 470 字节；guard/stat 系统调用与 Python payload 长度计算也有重复开销。
- **连接、真正只读与 schema 一致快照**：`SqliteHistoryStore` 每句柄按读写模式分别缓存连接（按 PID 与文件 `dev/inode` 识别，删除/替换/跨 fork 自动关闭重建；`atexit` 与析构关闭）；新增幂等 `close()` 只关闭缓存 SQLite 连接并保留活跃 claim guard，CLI 在采集结束/统计保存后、删除临时目录前显式调用。写连接仍设置 `busy_timeout`、`temp_store=MEMORY`、`synchronous=FULL` 与硬 `max_page_count`，写事务仍为 `BEGIN IMMEDIATE` + `COMMIT`。只读连接使用严格 `mode=ro` + `PRAGMA query_only=ON`，绝不创建/初始化/迁移/切 journal_mode/写容量 PRAGMA；新增 `SqliteHistoryStore.open_existing(path, writable=False/True)` 与 `SqliteStore.open_existing_readonly(path)` 只打开已有非零常规文件并做只读 schema 校验（缺失/零字节/同文件/不支持格式保守 blocked），writable=False 句柄拒绝全部变更且不创建 guard/lock 文件；对干净 WAL 库的只读预览使用 `mode=ro&immutable=1` 读取已检查点主库不创建 `-wal/-shm`，若存在非空 `-wal` 则保守 `StoreUnavailableError`（需维护窗口静默/检查点）；可写句柄的内部只读连接仍用普通 `mode=ro` 以看见后续 WAL 提交。schema 缓存键在**同一 SQLite 读事务快照**内绑定 `schema_version + user_version + data_version`，键一致才复用已校验 DDL 状态；缓存缺失/任一变化时在同一快照执行完整精确 DDL/user_version 白名单校验并失效旧缓存。所有写操作（`insert`/`claim_reliable`/`finish_claim`/`seal_unknown_claims`/探针/维护/对账修复）在 `BEGIN IMMEDIATE` 事务内强制完整 schema 重验后再修改；外部 `user_version`/DDL/文件替换/回滚失败均 `StoreUntrustedError` 失败闭合且零写入，恢复合法 schema 后可继续。`maintenance()` 的 VACUUM/完整性/前后快照在边界处关闭缓存连接，保持 SQLite sidecar/截断与忙行为不变。
- **观测 `stats()` 增量计数缓存（写连接只读事务）**：普通可写句柄的 `stats()` 使用缓存的 **RW 写连接** 执行一次 `BEGIN` 只读事务（只读点查/PRAGMA/可选逐行解码，结束 `ROLLBACK`；不修改数据），因此同句柄自身写入提交不改变该连接的 `PRAGMA data_version`，缓存计数仅在自身已校验写入（`insert`/`claim_reliable`/`finish_claim`/`seal_unknown_claims`/对账修复）后由 `_adjust_stats_count_locked` 增量维护，交错写入/采样热路径不再反复全表逐行解码。来自其他连接/句柄/进程的外部提交会改变 `data_version`，触发完整扫描并逐行严格解码校验；外部篡改仍 `StoreUntrustedError` 失败闭合并清缓存，恢复合法数据后重新完整校验。`open_existing(writable=False)` 等真正只读句柄仍只使用 `mode=ro`/`query_only` 连接（绝不打开 RW），其 `stats()` 同样完整校验/拒绝损坏且不写文件。容量探针在只读事务结束后才执行，接近硬配额阈值时按原回滚探针语义处理；`reliable_reconciled_total` 加入 stats。交替写入/采样自测（初始120行+150次 insert 后 stats，共151次统计）：修复后仅首轮1次完整扫描、150次采样0次全表解码（wall 0.1761s、CPU 0.0551s），同等负载强制每采样全表扫描的旧行为模拟为151次完整扫描（29445次解码，wall 0.2743s、CPU 0.1533s）。
- **固定占用压缩与严格等长**：新 `claim_reliable` 使用固定 48 字节占位消息（DDL 不变），终态仍用 `terminal_padding` 把精确 SQLite record payload 长度补齐到原 claimed 行后单条原位 `UPDATE`；等长搜索改为精确查找，找不到精确 payload 长度即 `StoreCapacityError` 回滚保留 claimed，绝不写较短行；允许空字节 padding（所有终态码、固定最长摘要及最大 completed_seq 下最小余量 0 仍可精确等长）。满额/多页大小/长身份权限/任意完成顺序/整批封存不申请新页的保证保持不变。旧 v2 库中的 256 字节 `claimed` 行仍可解码、读取、统计与对账修复（修复同样保持旧行原 payload 长度）；旧终态大 padding 仍接受。回归覆盖全部终态码 × 两种摘要 × completed_seq（None/0/1/127/128/32767/32768/2^23±1/2^31±1/2^47±1/2^63-1）及旧 256/新 48 在满额 18 页原位完成 payload 逐行精确相等。实测 1,500 行冷层文件从 704,512 字节降到 356,352 字节（约 469.7→237.6 字节/行，-49.4%）；与纯 v1 终态行（215.7 字节/行）相比仅增加约 10% 可靠预留。
- **其他**：`_require_file` 合并为单次 `stat` 并返回 `stat_result`；SQLite payload 长度计算精简为单遍 header/value 统计；`set_limits`/探针等复用缓存连接；`reliable_history_acceptance.py` 小配额夹具因紧凑行容量增大改为更严格小配额（`--quota-max-pages` 默认 7、最小 6；测试仍要求容量拒绝/零副作用/旧身份回放/扩容恢复且未放宽断言）；同时保留旧 18 页等额度验收方式：`--quota-max-pages 18 --quota-contenders 64` 用 64 个真实子进程竞争同一 18 页配额（实测接受 45、拒绝 19，探针新身份 `STORAGE_CAPACITY`、旧身份回放/冲突/扩容恢复全过）；不降低负载或同步级别。
- **内存/观测边界如实说明**：缓存连接与 `stats` 缓存消除反复全表列表/解码分配与连接 churn，性能专项进程峰值 RSS 约 40.5 MiB（阶段十一同机基线约 41.1 MiB）；短时 30 秒稳定性 RSS 约 46 MiB 且受宿主页回收/GC 时刻影响，不能据此断言 1800 秒长测内存曲线；完整 1800 秒（尤其长期 RSS/磁盘）本轮未运行验证，短测不冒充长测结论；按本地 Codex 独立验收流程另行执行。

#### 2. 同负载量化对照与复验命令

固定工作负载（Python 3.15，`page_size=4096/max_pages=8192`，1,500 claim+finish、5,000 lookup、30 stats、400 次 Runtime 顺序 invoke，旧 v1 1,500 行对照；与阶段十二编辑前同机同负载实测对照）：

| 指标（单位成本） | 阶段十一基线/优化前 | 阶段十二优化后 | 变化 |
| --- | --- | --- | --- |
| `claim_reliable` | 837.7 µs/次（1,193.8/s） | 约 732–746 µs/次（CPU 318–345 µs） | 约 -11–13%，含写事务内完整 schema 重验 |
| `finish_claim` | 813.9 µs/次（1,228.7/s） | 约 661–914 µs/次（CPU 303–334 µs；3.12 单次 fsync 抖动） | 3.15 -18.8%，受 fsync/调度抖动 |
| `lookup_record` | 93.0 µs/次（10,757.1/s） | 约 20.6–21.6 µs/次 | 约 -77% |
| `stats()` 30 次总计 | 5.74 ms/次 | 总计 5.69–5.92 ms（3.12 5.69 ms，首轮 5.10 ms/热 0.021 ms；3.15 5.92 ms，首轮 5.22 ms/热 0.024 ms） | 热路径仍近 O(1)，总耗时较上轮下降 |
| Runtime 顺序 invoke | 1.83 ms/次（546.5/s） | 约 1.40–1.42 ms/次（CPU 0.71–0.74 ms） | 约 -22–23%，I/O 抖动可见 |
| 冷层空间 | 704,512 B / 1,500 行（469.7 B/行） | 356,352 B / 1,500 行（237.6 B/行） | -49.4% |
| Runtime 样本空间 | 400 行 196,608 B（约 491.5 B/行） | 400 行 98,304 B（245.8 B/行） | -50.0% |
| 同负载稳定性 30s（Python 3.12，默认节奏） | 60 cycles/7 samples，CPU +2.895962 s，冷层 282 行/43 页/176,128 B | 最终集中审查后 60 cycles/11 samples，CPU +1.345973 s，冷层 282 行/28 页/114,688 B | CPU -53.5%，空间 -34.9% |

注：上表“优化前”为阶段十二编辑前（基线 a66229 同机同脚本一次实测），“优化后”为最终集中审查返修后（完整 schema 一致快照、写事务内重验、RW 连接只读事务 stats 已生效）双 Python 同机同脚本实测范围；claim/finish/invoke 墙钟主要由持久化 `synchronous=FULL` 提交/fsync 与磁盘调度决定，重复运行会有 I/O 抖动，解释单次差异时以同负载 CPU/热路径/空间为主。优化的是连接/校验/分配/计算开销，未降低同步或耐用级别；`stats()` 首轮仍需全表校验，热路径在 `data_version` 未变且本句柄已校验写入时近 O(1)。空间降低来自固定 48 字节占位与更小同长度填充；terminal_padding 仍保留预留足迹、VACUUM 不缩行回收、容量恢复仍靠 `set_limits` 扩容。性能 CLI 命令（输出仓库外 JSON，自建 0700 目录清理，不写本机路径/私有数据/证据进仓库）：

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -W error::ResourceWarning \
  spikes/tools-runtime/reliable_history_perf.py \
  --output /tmp/tools-runtime-perf.json
# 可调：--claims 1500 --lookups 5000 --stats-calls 30 --invoke-count 400 --v1-rows 1500 --page-size 4096 --max-pages 8192
```

JSON 的 `results.reliable_v2_store/reliable_v2_runtime/legacy_v1_store` 给出每操作墙钟/CPU 微秒或毫秒、ops/s、页/字节/每行字节、每千行页数、首轮/热 stats 与清理；同参数可独立重复对照优化前后或不同机器。稳定性保持原命令 `stability_acceptance.py --duration 1800 --output ...` 默认 governed 可靠路径，节奏与指标名不变。

#### 3. 宿主侧双库对账 API 与保守策略

- **接口（仅宿主维护，不向 Core/IPC/管理器任务 API 开放）**：`tools_runtime.reconcile_dual_stores(host_store: SqliteStore, history_store: SqliteHistoryStore, *, apply: bool = False, request_ids: Iterable[str] | None = None, limit: int = 256, offset: int = 0, after: str | None = None) -> dict`；由 `tools_runtime.__all__` 导出。默认 `apply=False` 为只读预览（不修改两库行、不创建 guard 锁文件、不执行 handler）；`apply=True` 才允许唯一修复动作。原公开 `SqliteHistoryStore.reconcile_host_terminal_claim(...)` 已移除；修复实现收为 `reconcile.py` 模块私有 `_apply_host_terminal_claim_locked(...)` 并需私有 host-lock authority 令牌，只有 `reconcile_dual_stores` 在 host `BEGIN IMMEDIATE` 锁内重读/重验权威终态行后调用，不对外暴露。单次 `limit` 必须在 1..1024；显式 `request_ids` 必须在 1..limit 且**实际消费**被限制（最多读到 `limit+1` 项即报错，不耗尽长/无限 iterable）。**无上限有界分页**：双库各用 `ORDER BY request_id LIMIT/OFFSET` 按自身已消费偏移读取（SQL OFFSET 参数为 64 位非负整数），在有界预读缓冲内归并排序、双侧相同 ID 只消费两侧各一次并输出一次、单侧记录保留；游标 `scan.next_cursor="rc1:<host_consumed>:<history_consumed>:<merged_consumed>"` 只含三组脱敏数字（无 request_id/tool/fingerprint/绑定/权限/路径），任意非末页都返回可继续游标，下一页从两库各自偏移直接开始，内存 O(limit) 不随页码/总前缀增长。`offset` 仍接受任意非负 64 位整数作为起始归并偏移，通过同一流式归并跳过前缀（不物化 prefix 集合，无 4096 上限），并返回一致的 `next_offset`/`next_cursor`；旧未发布 `offset:<n>` token 兼容解析为起始偏移；旧的非 token `after` 仍作为宿主自选原始 ID 游标兼容（不暴露 managed ID）。所有模式均保持稳定维护窗口前提（跨页若有并发增删行，偏移分页可能移动/跳过；需静默维护窗口）。回归覆盖 10,000 个混合 ID（双侧重复、全 managed、单边缺失、跨 4096/8192 的分页）无丢无重且不泄露 managed 身份。
- **唯一允许的修复**：仅当同一身份在两库严格匹配——host SQLite 行 phase=`terminal`、ownership∈{`unmanaged`,`managed`}、合法 tool_id、完整 64 hex 指纹、合法终态 outcome；cold_history 为 schema v2 且为 `claimed`（不是显式 Unknown/终态/冲突/存储错误）；tool_id、完整指纹、ownership 完全相等；并且能取得独占守卫锁证明没有活跃/在途 claim 执行时，才把 cold 行从 claimed 原位转为 `terminal_summary`（outcome 取 host 权威终态、固定回收摘要文案、`cancel_requested` 由 `CANCELLED`/`PLUGIN_STOPPED` 推导、`completed_seq=None`、清 token hash、保持原 SQLite payload 长度）。修复保留 tool/fingerprint/ownership/manager_binding/grant_binding/required_permissions/source，不删除行、不新建身份、不重领、不调用 handler、不写 host SQLite 行（host 连接只做 `BEGIN IMMEDIATE` 重验证后 ROLLBACK）。成功累加 `reliable_reconciled_total`；重复运行为 `consistent` 零修改。
- **避免竞态/过期检查（完整冷行快照）**：预览分类不锁定/不改写；`apply=True` 对候选先在 host `BEGIN IMMEDIATE` 写事务内**重新验证 host schema/version 并重新读取** host 行（阻止并发合法 host 写者并在事务期间保持该终态证据），再读取 `revalidated_raw` 完整冷行快照并只把该锁内 host 身份/终态值与 `_raw_snapshot(revalidated_raw)`（request_id/tool/fingerprint/ownership/manager_binding/grant_binding/required_permissions/receipt_status/receipt_code/receipt_message/reclaimed/cancel_requested/completed_seq/source/claim_token_hash/terminal_padding/claimed 全部字段）传给内部修复原语；修复内部在独占 guard 与 cold `BEGIN IMMEDIATE` 内强制完整重验 cold schema、重新读取 cold 行，先按完整快照逐字段复核（claim_token_hash、manager/grant binding、source、权限快照、回执与 padding 等任一变化均 ROLLBACK 返回 `changed` → 跳过 `changed_during_repair`/`repair_conflict` 类不覆写；schema/权限损坏 blocked），再校验 host 身份/归属并用带 `WHERE receipt_status='claimed' AND claim_token_hash=?` 的单条同长度 UPDATE 提交，提交后在同一 host 事务内复核 host 行未变，再释放独占 guard 与回滚 host 事务。同一 apply 内竞态跳过，而两次独立维护调用各取新鲜完整快照：独立 apply 在先前绑定/权限变更完成后可修复并保留新值，随后第二次独立 apply 幂等为 consistent。预览后 host 绑定/归属变更、cold 变化、活跃 guard 出现、行被真实 finish、身份变化或锁忙均不覆写；崩溃后重启再查会重新验证，重复 apply 幂等。
- **一律不猜测/不覆写（仅报告分类并保留）**：单边缺失（`host_missing`/`history_missing`/`missing_both`）、身份/工具/完整指纹/归属不匹配（`tool_mismatch`/`fingerprint_mismatch`/`ownership_mismatch`）、双未决（`both_unresolved`）、host 仍 claimed 而 cold 已有终态证据（`host_claimed_history_determined`）、cold 显式 Unknown（`explicit_unknown_preserved`）、cold conflict/storage_error（`history_conflict_preserved`/`history_storage_error_preserved`）、终态结果冲突（`terminal_outcome_conflict`）、旧 v1 host/ownership=NULL 或旧 v1 history schema（`legacy_host_entry`/`legacy_history_schema`）、活跃守卫（`active_execution`）、忙（`busy`），以及损坏/篡改（`STORE_UNTRUSTED`/`blocked`）一律不猜测、不重领、不调用 handler、不删除或覆写已确定证据，保留 Unknown/不可信语义；Core/Runtime/Manager 既有查询继续失败闭合或显示原有证据。篡改的 managed 权限快照/非零 padding/错误文案等由既有严格行解码失败闭合，不被当作可修复。
- **报告脱敏、有界与请求/实际修复区分**：报告含 `tool/schema_version/status/mode/apply_requested/read_only/applied/authority/pairing/domain_binding/scan/counts/entries/errors` 等（阶段十三起 `pairing` 为 `persistent_domain_binding_v1`，`domain_binding` 仅含脱敏状态/角色/版本/匹配布尔，不含域/实例 ID 或路径）；`apply_requested` 表示是否请求 apply，`applied` 仅表示实际写入（`counts.repaired > 0`），因此 apply 无候选/跳过/二次幂等为 `apply_requested=true, applied=false`。`entries` 仅含 `request_id`（**仅当 host 与 v2 cold 两侧共同确定 unmanaged 时回显**；managed、旧 v1、单边缺失或未共同确定一律 `null`，`ownership` 相应为 `managed`/`unknown`）、`ownership`、`category`、`action`；从不包含 tool_id、fingerprint、manager_binding/grant_binding、required_permissions、grant_id、token、参数或结果正文，也不回显本机路径。`scan` 只含 `limit/offset/scanned/truncated/next_offset/next_cursor/scope` 等数值或脱敏信息（游标不含任何身份/路径）。诊断比较只在内存中进行。`status` 为 `ok`/`busy`/`blocked`；忙或不可信/损坏不修复。进入扫描前对已有文件做只读格式校验：零字节/损坏/不支持格式 blocked；缺失的 host 文件保持 cold-only 扫描（报 `host_missing`、不创建），缺失 cold 文件 blocked（CLI 运维模式对任一文件缺失均先 blocked）。
- **信任边界与真实风险（阶段十三更新）**：阶段十二此处的“仅靠宿主配对、无持久域标识”风险已由阶段十三持久域绑定解决（见下节）：当前可靠 v2 双库必须先显式或新空库自动建立 active 域绑定，对账预览/apply 与 Runtime/Manager/Core 均拒绝未绑定/不匹配/单侧/篡改/替换绑定；相同 request_id/tool/指纹/归属的跨域 cold 行不会再被误修。仍须保护两库文件、父目录与宿主维护窗口，不把对账修复暴露给 Core/IPC/远端/不可信调用者；该功能不是身份认证、不是跨库事务、不能验证/重建丢失的权限或授权绑定，也不自动修复反向不一致（cold 终态/host claimed）、双未决或显式 Unknown。

#### 4. 专项 CLI、回归与验证命令

- **独立可运行对账验收 CLI**（默认合成验收，自建 0700 目录并清理，JSON 输出仓库外）：当前 34 项检查、8 个真实子进程、约 1.3 秒：
```bash
PYTHONDONTWRITEBYTECODE=1 python3 -W error::ResourceWarning \
  spikes/tools-runtime/reconcile_acceptance.py \
  --output /tmp/tools-runtime-reconcile.json
```
  阶段覆盖：`crash_window_preview_apply_restart`（真实子进程在 `after_sqlite_terminal_before_cold_finish` 崩溃，host terminal/cold claimed、独立副作用 1；只读预览前后两库文件哈希/行不变且不创建锁文件；显式 apply 修复 1、二次 apply 幂等 0；新进程重启 Runtime/Manager/Core 查询均 terminal/OK/无正文、重复 `terminal_summary`、冲突 `REQUEST_CONFLICT`、副作用仍 1）；`cold_only_no_guess`（`after_cold_claim_before_sqlite_claim` 单边冷层崩溃，host 缺失，预览/apply 零修复、保留 claimed、副作用 0）；`active_busy_concurrent`（真实子进程持活跃 claim 守卫时预览/apply 拒绝；释放后修复；host 忙与 cold 忙分别 `busy` 零修复、释放后重试修复；两个并发 apply 真实子进程恰一个修复、另一个 consistent/跳过）；`repair_crash_recovery`（真实子进程在修复 UPDATE 前 `os._exit`→仍 repairable 后重试成功；冷层提交后、host 事务回滚前 `os._exit`→重启即 consistent、二次 apply 零修复）；`legacy_v1_v2_and_quota`（旧 v2 256 字节 claim 行同 payload 修复；旧 v1 host/history 跳过不迁移；小配额满额原位修复同页数、可接受 cancelled 映射、其他 claimed 保留）；`conflicts_managed_and_bounded`（tool/fingerprint/ownership/显式 Unknown/结果冲突全跳过且冷层原始行不变、报告脱敏；篡改权限快照 blocked `STORE_UNTRUSTED` 零修改；managed 修复保留绑定/权限/source、报告不泄露受管 request_id/tool/fingerprint/bindings/permissions/grant_id、原始授权拒绝/有效 grant 查询 terminal、零 handler；Core/Manager/Runtime 无修复接口；无上限有界逐库 offset 归并分页（limit/next_cursor）、apply_requested/applied 区分与计数；子进程/父进程在统计保存后均确定性关闭历史 store 连接，再删临时目录）。清理检查临时目录删除、无残留子进程、无清理错误。
- **宿主运维模式**（同一 CLI；默认严格只读预览，`--apply` 才修复；报告不含 tool/fingerprint/受管身份/凭据/路径）：
```bash
# 只读预览（只打开已有库：不创建/初始化/迁移/切 journal_mode，WAL 干净库不改目录）
PYTHONDONTWRITEBYTECODE=1 python3 spikes/tools-runtime/reconcile_acceptance.py \
  --store /path/to/host.sqlite3 --history /path/to/cold-history.sqlite3
# 显式修复指定身份（可重复 --request-id；或省略以有界扫描本页）
PYTHONDONTWRITEBYTECODE=1 python3 spikes/tools-runtime/reconcile_acceptance.py \
  --store /path/to/host.sqlite3 --history /path/to/cold-history.sqlite3 \
  --apply --request-id request_id_1 --limit 256
# 无上限有界分页：初始 --offset N（流式跳过）或逐页 --after rc1:<h>:<c>:<m>（来自 next_cursor）；--output 写 JSON
# 正常完成退出 0，blocked/busy 退出 1，参数/不安全输出别名/错误格式退出 2 或 1（blocked 报告）
```
  **安全与只读约束**：预览用 `SqliteStore.open_existing_readonly` 与 `SqliteHistoryStore.open_existing(writable=False)`，不构造空库/不迁移 schema/不切日志模式；host 与 cold 任一缺失、非普通文件、零字节、同文件/符号链接/硬链接同一 inode 或损坏/不支持格式均保守 blocked，原件字节与目录项不变；非空 `-wal` 的 WAL 库在只读预览阶段保守 blocked（先检查点/静默维护窗口）。只读连接均为 `mode=ro`/`query_only`，干净 WAL 预览使用不落 sidecar 的 immutable 只读视图；写句柄内部只读连接保持普通 `mode=ro` 以看见 WAL 提交。`--output` 在 apply/任何写前校验：拒绝与 `--store/--history` 及 `-wal/-journal/-shm/.reliable.lock` 的绝对路径、realpath/符号链接/硬链接 inode 别名冲突，拒绝输出为目录/符号链接/非普通文件/父路径非目录；失败返回 2 且不写任何文件（含错误报告，只输出 stdout），不执行 apply。合法输出使用同目录独占不可猜测临时文件（`mkstemp` 0600 + fsync + 再校验目标后 `os.replace`），异常清理临时文件，不覆盖已有固定 `.tmp` 文件；历史 store 在报告/统计生成后、退出前 `close()`，再写安全输出/清理。对现网/真实部署的提示：先在可信宿主副本或维护窗口只读预览，确认 pair 与 skip 分类后小心显式 apply；该运维模式仅保留在宿主本地，不通过 Core/IPC 暴露。
- **回归与最终验证**：`tests/test_dual_reconcile.py` 共 16 项：原 7 项（预览/apply/幂等/重启 Runtime/Manager/Core；13 类保守分类与原始行不变/脱敏；managed 隐私/绑定权限保留/旧 v1 v2 兼容；旧 v2 claim 消息同长度修复/满额配额；host/cold 忙/并发/有界扫描/非法配对；活跃守卫拒绝与损坏库 blocked/零执行；新专项+性能+运维 CLI 冒烟）加集中审查返修 6 项（确定性 `close()` FD 回到 baseline 且活跃 guard 保留/不提前释放、`open_existing` 只读 WAL 不改目录不创建 sidecar/缺失零字节不支持 blocked；缓存 schema 外部 `user_version`/DDL 篡改零执行、恢复、host 篡改与路径替换；全部终态码×摘要×`completed_seq` 边界与旧 256/新 48 满额 18 页 payload 精确等长；公开修复原语缺失与预览后绑定/归属变化 apply 锁内重读拒绝；managed/单边/混合页 offset 与 `offset:` 游标分页脱敏、`apply_requested`/`applied` 区分、有界 iterable 消费；CLI `--output` 所有输入/日志/锁/符号链接/硬链接别名拒绝且零 apply、固定 `.tmp` 哨兵不被覆盖、缺失/零字节/同文件/不支持格式 blocked 原件字节与目录不变；最终集中审查再新增 3 项：10,000 混合 ID 跨 4096/8192 逐库 offset 归并游标无丢无重且不泄露 managed、事务间同归属但 claim/binding/source/权限变更的完整冷行快照复核跳过与独立 apply 保留新值、stats 交错写入/采样 0 次重复全表扫描与外部提交/损坏重验及只读句柄语义）。阶段十二全量双版本复验结果写入下节记录；`tests/test_reliable_history.py` 16 项、原 177 项全部继续通过。所有临时文件为自建 0700 合成目录并清理，不访问网络、真实桌面/私有数据、不安装/不读密钥。

#### 5. 阶段十二验证记录与边界

- **验证记录（阶段十二最终集中审查返修后，全部带 `PYTHONDONTWRITEBYTECODE=1 ... -B -W error::ResourceWarning`）**：Python 3.12/3.15 全测各 **209 项 `OK`**（3.15 31.457s、3.12 30.765s；含 `tests/test_dual_reconcile.py` 16 项：原 7 + 上轮返修 6 + 最终 3 项大游标归并/完整冷行快照竞态/stats 交错写采样回归，`tests/test_reliable_history.py` 16 项、原 177 项全部保持通过，零 ResourceWarning）；原 7 个示例双版本全部 exit 0；原 `retention_tier_acceptance.py` 双版本均 `passed` 311 项（3.15 0.933s、3.12 0.889s，旧 v1 冷层/容量/手工 sidecar 恢复路径不变）；`reliable_history_acceptance.py` 双版本均 `passed` 67/67 项检查、无残留/清理错误（3.15 5.559s、3.12 5.081s；小配额夹具默认 7/最小 6，仍验证容量拒绝/零副作用/旧重放/扩容恢复）；**旧 18 页等额度提高竞争人数验收**双版本均 `passed` 67/67、64 个真实子进程竞争 18 页（3.15 7.253s：接受 43/拒绝 21；3.12 6.951s：接受 47/拒绝 17；探针 `STORAGE_CAPACITY`、旧身份回放/释放终态/扩容恢复全部通过；接受数随并发争用页布局小幅波动，断言仍要求双方均 >0 且 claim 行数一致）；`reconcile_acceptance.py` 双版本均 `passed` 34/34 项检查、8 个真实子进程、临时目录删除/无残留子进程/无清理错误（3.15 1.190s、3.12 1.089s；含 `crash_window.crash_exit_code_matches_child` 校验摘要 `crash_exit_code=77` 与 children 中 `crash-window` 真实 exit_code 一致，inspect-after-repair 为 0）：真实崩溃窗口预览只读/显式修复/二次幂等+重启 Runtime/Manager/Core 语义、cold-only 单边不猜测、活跃拒绝/host 与 cold 忙/两进程并发恰一修复、修复 UPDATE 前与冷层提交后进程中断重启恢复、旧 v2 256 字节 claim 同 payload 修复/旧 v1 不迁移/满额小配额同页修复、冲突/损坏/篡改权限 blocked/脱敏与 managed 绑定权限保留/Manager 授权隔离/无 Core 修复面/有界分页扫描；修复 crash_window 摘要误用 inspect rc 的问题并新增摘要/children 对应检查；子进程/父进程历史 store 均在统计保存后确定性 close；`reliable_history_perf.py` 双版本均 `passed`、临时目录删除且无错误（3.15 3.962s、3.12 4.260s）：3.15 claim 746.4 µs（CPU 345.1 µs）、finish 660.5 µs（CPU 303.3 µs）、lookup 21.62 µs、stats 30 次 5.92 ms（首轮 5.22 ms、热路径 0.024 ms）、Runtime invoke 1.417 ms（CPU 0.714 ms）；3.12 claim 732.5 µs（CPU 318.5 µs）、finish 913.6 µs（CPU 334.3 µs，单次 fsync 抖动）、lookup 20.61 µs、stats 30 次 5.69 ms（首轮 5.10 ms、热路径 0.021 ms）、Runtime invoke 1.401 ms（CPU 0.737 ms）；双版本可靠行 237.6 B/行（旧 v1 215.7 B/行）、冷层 1,500 行 356,352 B/1500 行，空间不变；stats 交错写入/采样同负载自测（初始 120 行 + 150 次 insert 后各采样）：修复后 151 次统计仅首轮 1 次完整扫描、150 次采样 0 次全表解码（150 次自身写入增量更新，wall 0.1761s、CPU 0.0551s），强制每采样全表扫描的旧行为模拟 151 次完整扫描/29,445 次解码（wall 0.2743s、CPU 0.1533s）；回归同时验证外部另一句柄提交触发完整解码重验、外部损坏仍 `StoreUntrustedError` 且恢复后重验、只读句柄仅 RO 连接；短时 `stability_acceptance.py --duration 5 --sample-interval 1 --cycle-interval 0.5 --auth-interval 1 --queue-interval 2 --sqlite-interval 1 --process-interval 2` 四 profile（governed/legacy/collector-only/runtime-only）双版本均 `passed`、失败检查 0、临时目录删除/清理错误 []（约 7–8s）：**四 profile 全部 `post_exit.baseline_fds=3` 且 `final_fds=3`**（`cleanup.fd_count_returns_to_baseline` 严格相等通过，零 ResourceWarning）、`cold_history_closed=true`（governed/runtime-only）且在 `shutil.rmtree` 前完成，legacy/collector-only 保持无冷层，负载/清理断言均保持；30 秒 governed 同负载复测（Python 3.12 默认节奏）60 cycles/11 samples、冷层 282 行（272 终态+10 持久 claimed Unknown）/28 页/114,688 B、claims 242/finishes 232/finish_failures 0、baseline_fds=final_fds=3、`cold_history_closed=true`、临时目录删除且无清理错误，CPU 总量（首末采样差）1.345973 s（对比阶段十二优化前基线 2.895962 s，-53.5%；单次短测受宿主调度影响仅作本机样本）。大游标回归使用 10,000 混合 ID（5 managed、10 host-only、10 history-only、9975 双侧 unmanaged）每页 257 条逐 `rc1:` 游标扫描完整跨过 4096/8192：总条目 10,000、可见 9975 条按排序恰一次无丢无重、25 条脱敏且 JSON 不含任何 managed/单边 ID 或 tool，并验证初始 `offset=9000` 及续页；快照竞态回归覆盖 claim_token_hash、manager_binding、grant_binding、source、权限快照 5 类事务间变更均 `changed_during_repair` 跳过且冷行原样保留，而两次独立 apply 首次修复保留新绑定/权限、二次 consistent。已清缓存/临时目录，未运行 1800 秒（本轮不写未实测结论，待本地 Codex 独立验收执行），未做 git 写操作。
- **边界/未验证**：完整 1800 秒本轮未运行，不声称跑满或验证长期内存/磁盘曲线；按本地 Codex 独立验收流程另行执行；对账仅本机 POSIX/macOS 本地 SQLite + `flock`、合成故障/崩溃/并发与配额场景，未验证跨主机/网络文件系统/真实掉电/真实磁盘满/恶意同用户篡改；无跨库原子提交，反向不一致/双未决/显式 Unknown/单边缺失/冲突/旧条目/损坏不修复；trust boundary 要求正确配对同一持久域两库；固定 `terminal_padding` 保留预留占用、VACUUM 不缩行回收、同步 FULL 与守卫锁不变、兼容旧 v1 与旧 v2（含旧 256 字节 claim 行）。

### 持久域绑定与异常恢复可靠性强化（阶段十三 P1，集中审查返修后）

阶段十三在可靠 SQLite 双库（host `SqliteStore` + `SqliteHistoryStore`）上建立持久域绑定，拒绝误配、同内容异域、错误角色/跨库复制、单侧残留、运行期替换/缺失重建、元数据篡改/零行与旧身份重放；默认单库、纯内存、旧 v1 双库真正无绑定元数据时的 legacy 路径保持不变。

#### 1. 接口、持久元数据与可信边界

- **公开宿主接口（`tools_runtime.__all__` 导出；配对写入口仅宿主维护，不向 Core/IPC 暴露）**：
  - `pair_runtime_domains(host_store, history_store, *, allow_legacy=False) -> dict`：显式创建/恢复/复核持久域绑定。脱敏报告包含 `tool="runtime_domain_pairing"`、`schema_version=1`、`binding_version=1`、`status∈{ok,blocked,busy}`、`action∈{created,resumed,already_bound,blocked}`、`applied`、`allow_legacy`、`legacy_rows_present`、`error_code`、`busy`、`domain_binding`、`errors`；不包含路径、domain/instance ID、peer 摘要、请求/工具/指纹/权限/令牌或结果。同文件/同 inode 抛 `ValueError`，类型错误抛 `TypeError`；`already_bound` 与所有预检拒绝零写入、不创建锁文件。写入尝试以 host `.reliable.lock` 配对锁与 cold `.reliable.lock` 独占守卫非阻塞串行化；锁文件属于 sidecar 信任前提。
  - `inspect_runtime_domain(host_store, history_store) -> dict`：纯只读脱敏检查，使用 `mode=ro` 连接，不建锁、不改库。返回 `binding_version/status/active/can_resume/roles_ok/domain_match/peer_match/host_state/history_state/host_schema/history_schema/host_empty/history_empty/host_exists/history_exists/host_binding_evidence/history_binding_evidence/error_code`；`status` 取 `active/unbound/prepared/partial/mismatch/invalid/unavailable/busy`。
  - `SqliteHistoryStore.stats()["domain_binding"]` 提供 `{bound, role:"history", state, binding_version}`；`ToolRuntime.domain_binding_status()`/`AsyncTaskManager.domain_binding_status()` 返回同一脱敏检查；`reconcile_dual_stores` 报告含 `domain_binding` 与 `pairing="persistent_domain_binding_v1"`。Core/Manager/Runtime 无配对写接口。
- **持久元数据表**：每个库可选精确 DDL 的 `runtime_domain_binding`（`WITHOUT ROWID`，单行 `singleton=1`）：`role∈{'host','history'}`、`state∈{'unbound','prepared','active'}`、`binding_version=1`、随机 32 字节 `instance_id`；`unbound` 时 `domain_id` 与 `peer_instance_digest` 均为 `NULL`；`prepared/active` 时 `domain_id` 为 32 字节、`peer_instance_digest = SHA-256("tools-runtime/domain-peer/v1\0" + peer_role + "\0" + peer_instance_id)` 为 32 字节非空。**表缺失**才表示旧库未绑定；**表存在但 0 行**、多行、错误角色/长度/版本/状态/摘要/DDL 或额外对象一律 `StoreUntrustedError` 失败闭合，绝不当成未绑定。元数据不保存 request_id、tool_id、fingerprint、权限快照、授权/grant 绑定、参数、结果、令牌或路径；任意报告/证据不回显原值或本机路径。host schema v1/v2 与 cold schema v1/v2 校验均允许并严格验证该可选表；旧库无表兼容。
- **目标身份承诺与两阶段恢复**：新空对/旧库显式绑定按可持久化步骤执行：① 在两个库各以真正写事务建立/验证随机 `instance_id` 的 `unbound` 身份行（不提交零行表）；② host 写事务提交 `prepared`（`domain_id` + 对**目标 history instance** 的 `peer_instance_digest` 承诺）；③ history 写事务提交 `prepared`（同 `domain_id` + 对 host instance 的承诺）；④ host 写事务激活 `active`；⑤ history 写事务激活 `active`。`prepared` 并非无约束占位：首阶段 host prepared 已钉住目标 cold 身份；重启后仅当同一 host/cold 身份互相匹配承诺且 domain 一致的 `host prepared + history unbound`、`host prepared + history prepared`、`host active + history prepared` 可由显式 `pair_runtime_domains` 续做并返回 `resumed`。同路径替换为新 cold、不同路径空/有行 cold、不同身份 cold 即使 `allow_legacy=True` 也一律 `blocked STORE_UNTRUSTED` 零写入；单侧 active+unbound、单侧 history prepared+host unbound、host prepared+history active、域不同/摘要不匹配、零行元数据同样失败闭合；双方 active 一致返回 `already_bound` 零写入。字节级完整克隆两库属于同用户文件信任边界外攻击，不在防护范围。
- **旧库/迁移/容量与自动绑定边界**：`pair_runtime_domains` 在 host 缺失/空 schema 时仅创建 canonical host schema v2 + 元数据；cold 必须存在且 schema v1/v2 有效。显式绑定旧 v1/v2 只添加元数据表，不改 user_version、既有表 DDL 或请求行；之后显式 reliable schema 升级（cold v1→v2、host 首次 claim v1→v2）保留元数据与绑定。显式新配对/恢复在写入前做只读页预算预检，容量不足 `blocked STORAGE_CAPACITY` 零写入；绑定后固定容量原位终态修复不新增页的保证不变。**仅当** Runtime/Manager 尚未钉住旧期望（expected 为 `None`）、双方均未建立域绑定（表缺失或仅有 `unbound` 身份行，无 `prepared/active`）、cold 为 v2、host 为缺失/空/v2 schema 且双方均无请求行时，新空对才允许首次调用自动绑定；任一旧库有行必须显式 `allow_legacy=True`，否则 `blocked STORE_UNTRUSTED`（`legacy_migration_required`）零写入。**自动绑定绝不升级为恢复**：锁内重判若状态变为 prepared/partial/active 冲突则拒绝；锁内确认候选身份/文件未变，并在建立身份、两个 prepare 与两个 active 的**真实 `BEGIN IMMEDIATE` 写事务内**再次确认仍空且身份不变（目标身份只取元数据实例/承诺，不依赖行内容；行仅用于空库/legacy 门控），否则失败闭合。同 host 两不同 cold 并发时经 host 配对锁与 cold 守卫串行化，恰一个目标绑定，失败侧 cold 库文件、元数据与行均不被污染。
- **信任边界**：绑定防误配、同内容异域、角色/跨库替换、单侧残留、双库替换为新空未绑定、元数据行删除（零行表）或表整体丢弃后的旧身份自动重绑、运行期缺失重建与静默重绑；假设宿主保护两库文件、sidecar、lock 与父目录，在静默维护窗口执行绑定/迁移。不提供密钥/签名/远程证明、不保存路径、不验证跨主机/网络 FS/Windows `flock`、不防真实掉电/磁盘满/跨库非原子失败，也不防拥有同用户权限的恶意进程在检查与使用间并发替换文件系统（本地只读检查不改变文件，写入锁内复核覆盖协作进程与窗口注入，但无法阻止不受限的恶意并发文件操作）。

#### 2. 运行时/管理器/Core、写锁内校验与对账

- **双侧证据与只读检查**：Runtime/Manager 的提交/排队、执行、查询、等待、冷层路由与换出/对账入口统一通过持久域检查；**只要任一侧存在绑定元数据（包括冷层 v1 带元数据）或任一 expected 已钉住，就同时校验两侧**，不因 `reliable_history=False` 或读取该属性抛异常而跳过；真正两侧均无绑定元数据的旧 v1 双库保留 legacy 行为，默认单库/纯内存不变。Runtime 首次进入 active 域后保存期望的 host/history 原始 active 记录：任何后续切换（包括双方同时换成另一有效域、双方换成新空未绑定、元数据行删成零行、两侧表均删除、单侧缺失/篡改）一律拒绝且不自动新建/重建/重绑，只有恢复原期望匹配域才继续。元数据表零行在 schema 校验、inspection、Runtime/Manager 与对账均失败闭合。
- **写锁内域校验与副作用前复核**：`SqliteStore.claim`/`finish_terminal` 与 `SqliteHistoryStore.claim_reliable`/`finish_claim` 均接受可选 `expected_domain`，在各自锁内校验当前元数据记录仍为 active 且逐字段匹配后再读写数据；带 expected 时以 `mode=rw` 只读打开已存在文件（host claim 的 v1→v2 迁移也在同一写事务内、元数据验证之后执行），**缺失或被替换的库不会被创建/重建**；cold 域校验失败仍释放本次本地 guard，不写行。Runtime 把期望记录下沉到认领/完成写锁，并在 `before_handler` 观察 hook 之后（实际 handler 副作用前）再次复核双库；`before_terminal_write` 与 `after_sqlite_terminal_before_cold_finish` hook 之后以及 host/cold 终态写锁内均复核。任一侧在两阶段间被换成异域/缺失时：对异域/缺失目标零写入、不执行 handler；认领后/完成前异常保持持久 Unknown（handler 前 `OUTCOME_UNKNOWN`，handler 后终态写失败 `TERMINAL_WRITE_FAILED` 保守 Unknown），正确释放 cold/local guard 并唤醒等待者；恢复原对端后不重放 handler。全部 hook 窗口（claim 后、handler 前、handler 后终态前）由专项回归覆盖。对账内部写原语 `_apply_host_terminal_claim_locked` 的 `expected_domain_host`/`expected_domain_history` 为**必填 keyword-only 参数**（无默认值），入口强制校验 active role/domain/peer 互证，锁内再次验证 host/cold 元数据与完整冷行快照；None/非法/变化返回 `domain_changed` → `blocked STORE_UNTRUSTED` 零修复。只读 inspection/preview 不创建锁、不改变文件，但不能防恶意并发文件系统操作（明确边界见上）。

#### 3. 独立专项、回归与实测记录

- **独立专项 `domain_binding_acceptance.py`**（`--output` 必填；自建 0700 临时目录清理；输出脱敏）：当前 **82 项检查、18 个真实子进程、8 个阶段**：`new_initialization`、`same_content_diff_domain`、`legacy_migration`（含旧 v1 冷层带绑定证据且 `reliable_history=False` 时仍双侧拒绝篡改、零副作用、不迁移）、`pairing_interruption`（含 host prepared 后错误 cold/同路径替换拒绝零写入与显式 resumed）、`concurrency_inflight`（含同 host 两不同 cold 真实子进程并发恰一目标、失败 cold 无污染）、`replacement_tamper_lock`（含零行元数据/替换/缺失/只读/锁内复核/容量/双崩溃窗口/单库默认）、`revision_lock_boundaries`（钉住期望拒绝空库重绑、hook 切换零异域写/Unknown/guard 释放/重启不重放、Manager 查询排队换出拒绝、只读文件不变、对账原语必填参数）、`single_store` 与清理。命令：`PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error::ResourceWarning domain_binding_acceptance.py --output <temp>/domain-binding.json`（同样适用 `python3.15`）。
- **回归与既有条件**：`tests/test_domain_binding.py` 共 16 项（原 8 项 + 本轮回修 8 项：钉住期望拒绝空库/零行/丢表重绑、v1 绑定证据与属性异常、目标承诺恢复/错对端/同路径替换/同 host 并发 cold、锁内自动初始化重验与拒绝升级恢复、expected_domain 写原语与只读零修改、hook 窗口零异域写/Unknown/等待者释放、Manager 查询排队换出拒绝、专项 CLI 冒烟脱敏）；`tests/test_dual_reconcile.py` 16 项、`tests/test_reliable_history.py` 16 项等既有断言全部保持（仅夹具显式建立同域绑定，未放宽成功条件）；`reconcile_acceptance.py` 保持 34 项/8 子进程、`reliable_history_acceptance.py` 保持 67 项/116 子进程（16 竞争者 + 64 额度竞争者）、`retention_tier_acceptance.py` 保持 311 项、`stability_acceptance.py` 原负载/全部成功条件与 `setup.domain_binding_ok` 不变；阶段十二末 collector-only 90 秒偶发 `STORAGE_UNAVAILABLE` 的失败时只读脱敏诊断保留，未做猜测修复/重试/放宽。
- **本机实测（全部 `PYTHONDONTWRITEBYTECODE=1 ... -B -W error::ResourceWarning`，双 Python 3.12/3.15）**：全测 `unittest discover -s tests` 各 **225 项 `OK`**（3.12 34.626s、3.15 37.156s，零 ResourceWarning）；7 个示例双版本全部 exit 0；`retention_tier_acceptance.py` 双版本均 `passed` 311 项（3.12 1.047s、3.15 0.971s）；`reliable_history_acceptance.py --contenders 16 --quota-contenders 64 --quota-max-pages 18` 双版本均 `passed` 67/67、116 个子进程（3.12 7.488s、3.15 7.948s）；`reconcile_acceptance.py` 双版本均 `passed` 34/34、8 个子进程（3.12 1.187s、3.15 1.284s）；`reliable_history_perf.py` 双版本均 `passed`（3.12 3.469s、3.15 3.543s）；`domain_binding_acceptance.py` 双版本均 `passed` 82/82、18 个真实子进程、8 阶段、临时目录删除且零清理错误（3.12 2.486s、3.15 2.626s），证据脱敏检查不含路径/请求/工具/权限/指纹/域/实例；短时 `stability_acceptance.py --duration 5 --sample-interval 1 --cycle-interval 0.5 --auth-interval 1 --queue-interval 2 --sqlite-interval 1 --process-interval 2` 四 profile（governed/legacy/collector-only/runtime-only）双版本均 `passed`、失败检查 0、临时目录删除/零清理错误，governed/runtime-only 冷层 `domain_binding.state="active"`、`cold_history_closed=true`。所有临时目录/证据均在工作树内自建 0700 目录并清理，未做 git 写操作。
- **未验证/长测限制**：完整 1800 秒与四组 90 秒长测本轮未运行，本文不写未实测结论；长测按本地 Codex 独立验收流程记录，实际执行由用户安排/执行。collector-only 90 秒第 32 次恢复偶发问题无确证原因、仍待长测复现定位。域绑定仅验证本机 POSIX/macOS 本地 SQLite + `flock` 合成场景，未验证跨主机/网络文件系统/Windows/真实掉电/真实磁盘满/恶意同用户克隆或并发文件系统替换；两文件两阶段非跨库事务，崩溃/IO 失败可能留 `prepared` 残片需显式恢复；固定容量绑定元数据占页计入配额，绑定后原位修复不新增页的保证保持。

### 双库域校验热点优化与独立性能/内存诊断（阶段十四 P1，集中审查返修后）

阶段十四在不删除任何按操作域校验、不采用 TTL/仅版本号跳过、不改变负载/成功条件/安全约束的前提下，定位并降低阶段十三活动持久域校验的 CPU 与连接/分配开销；集中审查返修后进一步强化失败闭合、缓存文件失效安全性、锁释放验收、诊断 CLI 严格断言与稳定性程序自身长期留存观测/流式证据，并继续保留对历史 collector-only 偶发恢复 `STORAGE_UNAVAILABLE` 的诊断（未复现、未猜测修复）。

#### 1. 热点定位、公平基线与留存实测

- **同接口公平基线（阶段十三 `33309ee4`，`--code-root` 只读导出，同一脚本/参数/工作负载）**：返修后 3 次交错运行中位数：paired 同步 invoke CPU `3.7928 ms/op`、墙钟 `5.1044 ms/op`；query CPU `0.8732 ms/op`；manager CPU `6.1549 ms/task`；归因阶段 `paired_domain` CPU `3.8250 ms/op` 对比 `paired_no_domain_checks` `2.1833 ms/op`，域校验相关差 `1.6678 ms/op`。基线每次 invoke 调用 7 次 `validate_runtime_domain`/完整 `_read_host_snapshot`/`_read_history_snapshot`，实测 15 次 SQLite 连接、352 次 SQL、161 次 PRAGMA（33 次 `user_version`）、76 次 `sqlite_master`、40 次绑定表查询，以及写锁内 2 host+2 cold expected-domain 复核；query 3 次校验/5 连接/128 SQL，manager task 16 次校验/25 连接/680 SQL。机制是每次完整检查在 host 新建/关闭 `mode=ro` 连接并执行完整 schema/DDL/PRAGMA/snapshot，history 缓存读连接仍强制全量 schema/DDL 重建；Python 全量 snapshot/字典分配与连接/schema 状态机是主要成本。
- **稳定性自身长期留存实测与优化前量化**：稳定程序原本把每次完整 `take_sample` 嵌套 dict 保留在 `samples` 列表至结束；实测单样本 82 字段（含 3 份 45 字段 manager stats、workload/execution/fault 计数与嵌套 service 字典）约 6.3 KB compact JSON、约 17.6 KB Python 对象深度占用，1800 秒默认 5 秒采样约 360 样本仅样本列表即约 6.05 MiB 对象留存；15 秒/0.2 秒密集实测旧版 57 样本证据 645,564 B，30 秒/0.1 秒 191 样本旧版证据 1,937,352 B（且运行期持有全部嵌套 dict）。进程记录 2400 条（1800 秒默认 3 秒节奏×4 子进程）在 compact 槽位下保留深度约 `567,811 B`、legacy dict 约 `1,028,909 B`、对应 JSON 约 `316,993 B`；trace 2400 行文件约 `33,600 B`、临时解析列表约 `150,136 B`，不常驻保留。据此优化（不改原负载/采样字段/时点）：
  - `_SampleSpool` 在私有 0700 临时目录逐样本以 compact JSONL 流式落盘，内存仅保留首末 2 个样本 dict 供既有 `summary`，最终证据用流式 JSON 写回完整 `metrics.samples`（字段/时间/顺序/全部值不丢），`metrics.sampling_storage` 明示 `mode="private_jsonl_spool"`、`spool_file_bytes`、`sample_count`、`retained_sample_dicts=2`、`fields_preserved_per_sample=82`、`in_memory_sample_list=false`、`forced_gc_collect_used=false`；spool 在 post-exit FD 检查前关闭并在证据写完后清理目录。实测新版 15 秒/0.2 秒 50 样本证据 385,813 B（spool 315,505 B），30 秒/0.1 秒 200 样本证据 1,343,119 B（spool 1,268,734 B、样本均值 6,343 B），完整字段/摘要与旧 `_summarize_samples` 精确一致。
  - `Recorder.iter_process_children_evidence()` 在最终证据写出时逐条流式生成完整子进程记录（不再构造整表 dict 列表副本，避免退出峰值）；`trace` 在清理/最终校验改为 `_trace_bundle` 单次读取解析（原工作负载中的 trace 读取节奏不变），`cleanup.process_trace` 增加 `file_bytes`；未改变 legacy profile 的 `dict_per_child` 保留语义，未删除任何字段。
- **诊断 CLI 采集器/运行时分离（外部可复验）**：`dual_store_perf_diagnostics.py` 每次运行默认执行 `collector_attribution`（`--collector-samples 360`、`--collector-process-records 2400`），使用实际 stability `_SampleSpool`/`_Recorder`/`_ProcessChild`/`_SelfMetrics.sample()` 及真实 `AsyncTaskManager.stats().to_dict()` 构造 82 字段完整样本：实测 360 样本旧列表留存深度 `3,032,049 B`、RSS 增量 `+2,441,216 B`、序列化 `2,281,117 B`；实际 `_SampleSpool` 留存仅 `27,560 B`、spool 文件 `2,281,493 B`、构建 CPU `0.055929 s`（旧列表 `0.014796 s`，约 0.155 ms/样本摊到 5 秒采样可忽略），约 110× 留存下降且完整往返校验通过；2400 进程记录 compact 槽位 `567,811 B` 对 legacy dict `1,028,909 B`；trace 2400 行文件 `33,600 B`、临时列表 `150,136 B`、证据常驻0；同时对紧凑账本 bytearray（360 值 720 B）与 legacy dict/set 条目数、runtime paired/manager 成本分列输出；全程不调用 `gc.collect`，无隐藏归一化。外部复验可直接对 `--output` 指定工作树外或工作树内的本机 0700 证据目录（`--code-root` 同理），并另行运行 `stability_acceptance.py` 查看 `metrics.sampling_storage`/`cleanup.process_trace`。

#### 2. 优化实现、失败闭合与安全不变量

- **宿主持久缓存只读连接（`store.py`）**：可写 `SqliteStore` 为活动校验保留单个 `mode=ro` 连接，受独立重入锁保护；每次 yield 前重读完整文件签名 `(dev,ino,size,mtime_ns,ctime_ns)`。只有**同 inode** 且 `PRAGMA data_version` 前进的正常 SQLite 提交（含本句柄自身提交）才复用连接并交由 SQLite 刷新页缓存；同 inode 同尺寸原位换库若保留文件变更计数使 `data_version` 不前进（即使恢复 mtime）则丢弃并重建连接；非零截断/零字节/缺失/非普通文件/替换/`data_version` 检查异常/SQL 或 ROLLBACK 异常全部立即释放缓存失败闭合；`close()`/`maintenance()` 确定性清理，`check_same_thread=False` 仅在锁内使用。专用只读预览不缓存，保持一次性 `mode=ro&immutable=1`、不建 sidecar/不改文件。
- **活动绑定快速校验失败语义（`domain_binding.py`）**：`_fast_read_host_active`/`_fast_read_history_active` 返回明确的 `active`/`missing`/`uninitialized` 分类或抛出带最终错误码的 `_FastValidationFailure`，不再以裸 `None` 吞掉任意异常。每次仍对两库分别开启读事务真实读取 `PRAGMA user_version`、完整 `sqlite_master` 对象/DDL 与单行 `runtime_domain_binding` 元数据，校验 active 角色/版本/32 字节域/实例/互相 peer 承诺与钉住期望（`hmac.compare_digest`）；`ROLLBACK` 错误不忽略且立即关闭脏缓存。任何 BUSY/LOCKED/IO/连接/畸形/额外对象/schema 或绑定不匹配/非 active/expected 不符在已钉住或异常场景下一次失败闭合，保留原错误分类（`STORAGE_UNAVAILABLE`/`STORE_UNTRUSTED`），释放 host 与 history 缓存，不再调用 `_inspect_internal`、`_read_host_snapshot` 或 `_read_history_snapshot` 第二次探测；仅**未钉住**的明确兼容/未初始化状态（host 缺失、空库/无元数据/unbound 合法库）回退原完整检查/自动绑定/legacy 路径；已钉住 missing/unavailable 仅做一次 history 快速分类（除非 history 本身错误）并直接返回原分类，不二次读取 host/不完整检查。冷层缓存同样以完整文件签名+同 inode `data_version` 规则失效。仍保留每 invoke 7 次 `validate_runtime_domain`（7 次 fast-active）及写锁内 2 host+2 cold expected-domain 复核；只读预览语义不变。
- **稳定性验收与诊断 CLI 严格性**：`_sqlite_lock_release_ok` 要求独占锁 rollback 与 close 均为 True；任一失败触发 `sqlite.lock_release_ok` 显式 `_AcceptanceFailure` 并保留 `cycle_seq`/`lock_release` 错误类型证据，不再仅记录后继续。`dual_store_perf_diagnostics.py` 去掉 `lingering_thread_names` 对 `Thread-*` 一律过滤，任何基线外残留线程均报失败；workload/manager/counter/attribution/long 的 handler 执行次数均精确相等，manager 额外校验 shutdown 完整/无线程残留；故障恢复历史诊断保留（失败分支 `cycle_seq`/锁释放状态/50ms 二次只读 probe），不重试/不加超时/不降载。

#### 3. 公平对照结果与最终验证

- **优化后同接口中位数（3 次交错，含本轮 `_domain_io_lock` 串行化）**：paired invoke CPU `2.7943 ms/op`（对比 `3.7928`，-26.3%）、墙钟 `4.0801 ms/op`（-20.1%）；query CPU `0.4221 ms/op`（-51.7%）；manager CPU `3.6990 ms/task`（-39.9%）；归因 `paired_domain` CPU `2.7697 ms/op`（-27.6%）、域校验相关差 `0.5931 ms/op`（对比 `1.6678`，-64.4%）。实际校验次数保持：7 次/op、query 3、manager 16、写锁 expected-domain 2 host+2 cold/op。
- **SQLite 连接/SQL 计数（每操作）**：invoke 连接 `15→8`（-46.7%）、SQL 执行 `352→211`（-40.1%）、PRAGMA `161→87`（-46.0%）、`user_version` `33→27`、`sqlite_master` `76→36`（-52.6%）、绑定表 `40→27`、host 表 `14→7`、cold 表 `13→6`；两版均 `status="passed"`、临时目录删除、FD `baseline=final=3`、无线程残留、清理错误空；新增正常提交 `data_version` 复用路径使 `sqlite_connect` 保持 8/op（未因严格签名失效退化到每写重连）。
- **失败注入与安全边界回归（`tests/test_domain_validation_cache.py` 7 项）**：host/cold 单次外部独占锁分别实测单次 busy_timeout（配置 0.2s，实测 0.12–0.36s 内）、零新 SQLite 连接、`_inspect_internal`/快照零调用、handler 与双库行零副作用、下一独立请求成功；注入 host/cold ROLLBACK `OperationalError` 各触发单次 `STORAGE_UNAVAILABLE`、旧缓存连接立即关闭（`ProgrammingError`）、零重试/零回退、下一请求恢复；钉住缺失 host 单次分类（`STORAGE_UNAVAILABLE`）不重建文件不完整检查；同 inode 同尺寸原位换库（保留 SQLite 文件变更计数/version-valid-for 并恢复 mtime）与同 inode 非零截断在 host 与 cold 均被拒绝且不读旧页缓存，恢复备份后下一请求成功；正常 SQLite 提交复用缓存连接、替换/删除/零字节/`close()`/`maintenance(vacuum=True)` 失效与只读预览不缓存均通过。
- **回归/性能/稳定性本机实测（全部 `PYTHONDONTWRITEBYTECODE=1 ... -B -W error::ResourceWarning`，双 Python 3.12/3.15）**：全测 `unittest discover -s tests` 各 **238 项 `OK`**（3.12 37.070s、3.15 38.740s，零 ResourceWarning）；7 个示例双版本全部 exit 0；`retention_tier_acceptance.py` 双版本 311/311（0.873s/0.886s）；`reliable_history_acceptance.py --contenders 16 --quota-contenders 64 --quota-max-pages 18` 双版本 67/67（7.710s/8.353s）；`reconcile_acceptance.py` 34/34（1.209s/1.276s）；`domain_binding_acceptance.py` 82/82（2.407s/2.640s）；`reliable_history_perf.py` 双版本 `passed`（5.265s/3.570s）；`dual_store_perf_diagnostics.py` 双版本 `passed`、失败检查空（2.418s/1.970s，含 `--duration 0.6`、collector 归因、对象审计、精确计数、线程与临时清理）；短时 `stability_acceptance.py --duration 5 --sample-interval 1 --cycle-interval 0.5 --auth-interval 1 --queue-interval 2 --sqlite-interval 1 --process-interval 2` 四 profile（governed/legacy/collector-only/runtime-only）双版本均 `passed`、失败检查空、检查数 494–510、`metrics.sampling_storage.mode="private_jsonl_spool"`、`retained_sample_dicts=2`、`cleanup.process_trace.file_bytes=177`、`sqlite_host_store_closed=true`、临时目录删除/清理错误空，governed/runtime-only 冷层绑定 active；测试/CLI 临时目录均建为独占 0700 并清理，未做 git 写操作。
- **未验证项/边界**：完整 1800 秒与四组 90 秒长测仍由本地 Codex 独立最终验收执行，本轮不写未实测结论；短测 RSS 受 OS/分配器/SQLite 页缓存影响非单调，新样本 spool 已从证据中移除线性完整样本 dict 留存但 1800 秒真实长期曲线与其他进程/文件系统缓存仍需长测确认；collector-only 90 秒历史偶发恢复 `STORAGE_UNAVAILABLE` 此前 208 轮压力与阶段十三独立长跑未复现，本轮保留诊断但根因仍未验证；快速缓存失效依赖完整文件 stat 签名、同 inode 的 `PRAGMA data_version` 前进以及 SQLite 正常页缓存刷新，仍假设宿主保护库文件/目录与 sidecar，不防不受限同用户恶意并发文件操作；只读预览仍一次性 `immutable=1` 不缓存；仅验证本机 macOS/POSIX 本地 SQLite，未验证其他平台/Python/真实掉电/磁盘满。

### 阶段十四独立验收阻断返修：governed SQLite 恢复后 query 返回 null receipt

- **现场与根因定位证据**：独立验收 `3.12 governed --duration 90` 在 `75.185s` 第 74 轮报 `AttributeError: 'NoneType' object has no attribute 'get'`（`_workload_sqlite_round` 旧 `view.get("receipt", {}).get("result")`），当时 `sqlite.fault_*`/`sqlite.lock_release_ok`/`sqlite.recovery_submit_accepted` 均 74 次成功，随后三项各 73 次，说明故障注入/锁释放/恢复提交成功，**查询阶段**返回了 `receipt=None` 的视图，且旧代码在严格断言前崩溃掩盖了实际 `state/code`。按 governed 同配置做合成压力复现（真实 `SqliteStore`/`SqliteHistoryStore`/`ToolRuntime`/`AsyncTaskManager`：host `page_size=4096,max_bytes=8MiB,max_pages=2048,reserve=8,headroom=2,busy_timeout=0.05s`，cold reliable 同配额，manager `max_concurrency=1,max_queue=2,max_terminal=32,max_tracked=128,history_keep=32`；每轮外部 host `BEGIN EXCLUSIVE`→故障查询清缓存→释放锁→恢复 submit→紧循环 query 至终态→等待 manager idle），修复前 4 个并行实例 30 秒内全部复现（各 1 次，总 1565 轮），失败查询耗时 `0.0559–0.0617s`，实际返回 `state="storage_error", code="STORAGE_UNAVAILABLE", receipt=null`；manager 诊断 `source="manager.query_task.domain_precheck"`，runtime 诊断 `validation_source="fast_host", role="host", stage="user_version", store_stage="signature_check", exception_type="OperationalError", sqlite_errorname="SQLITE_BUSY", sqlite_errorcode=5, error_text="database is locked"`。并行负载下测得同进程 host `finish_terminal` 提交最长 `86.55ms`、`claim` 提交最长 `42.3ms`。根因：**同进程 host 写事务与 query 域校验读使用不同 SQLite 连接**——`claim`/`finish_terminal` 用独立写连接（`busy_timeout=0.05s`、`synchronous=FULL`）提交时持锁，`manager.query_task` 每次先做活动域校验，其缓存 `mode=ro` 连接 `PRAGMA user_version` 以同一 50ms busy_timeout 等锁；偶发提交/文件系统延迟超过 50ms 时读失败被按失败闭合关闭缓存并返回 `storage_error/STORAGE_UNAVAILABLE`（`_domain_storage_status`），`wait_terminal` 的默认接受集合含 `storage_error` 因而返回该视图，旧代码在 `receipt=None` 上崩溃。冷层写路径由 `SqliteHistoryStore._lock` 串行（默认 busy_timeout 5s），因此不是 cold 竞争；同 inode `data_version` 缓存命中路径在复现中为 `store_stage=signature_check`（非 data_version 判定错误），但原有完整文件签名/原位换库/非零截断失效逻辑与测试全部保留。**与旧 collector-only 第 32 轮首次提交 `STORAGE_UNAVAILABLE` 的区分**：collector-only 关闭 runtime governance（无冷层/域绑定），runtime `_dual_domain_failure` 直接返回 None、不会进入快速域校验；旧现象发生在恢复 **submit** 的 `sqlite.recovery_submit_accepted`（无终态 query receipt 问题、无域校验结果），与本轮 query 域预检 `SQLITE_BUSY` 路径不同。本轮未猜测修复或掩盖 collector-only 旧问题，其严格失败检查与只读 probe 诊断保留；`_domain_io_lock` 修复不改变 collector-only 无域校验时的提交路径语义。
- **根因修复（不重试/不加等待循环/不扩超时/不减负载/不跳检查）**：在 `SqliteStore` 增加实例内 `_domain_io_lock`（RLock），`claim`/`finish_terminal` 的宿主写事务临界区与缓存域校验只读上下文（`_domain_readonly_connection` 可写句柄路径）、`lookup`/`lookup_invocation`/`_lookup_consistency_for_host` 读路径在同进程内互斥；读路径锁序为 `domain_io -> domain_read`（避免 `maintenance` 的 `capacity -> domain_read` 与 `claim` 的 `domain_io -> capacity` 形成环）。这样 query 域校验遇到同进程在途 host 写提交时在进程互斥锁上等待提交/回滚完成后执行唯一一次真实 SQLite 读取，而不是让两个连接在 50ms `busy_timeout` 上竞争；SQLite `busy_timeout`、`synchronous=FULL`、事务/schema/DDL/绑定行/expected-domain 锁内校验、每次 invoke 7 次与 query 3 次/写锁 4 次校验次数均不变，负载/采样/断言不变，无重试、无 sleep/轮询、无超时扩大、无授权/域/写锁检查跳过。**外部进程**锁不持有该进程锁，外部独占锁仍按原有单次 `busy_timeout` 失败闭合、释放缓存并保留错误分类（确定性测试验证）。确定性故障注入测试 `test_inprocess_host_write_serializes_with_query_domain_check` 在 `finish_terminal` 临界区内用独立 SQLite 连接持 `BEGIN EXCLUSIVE` 0.12s（长于 0.05s busy_timeout）模拟慢提交：query 必须等待临界区后返回 `terminal/ok/OK` 与正确 result，实测等待 `>=0.10s` 无 `storage_error`；外部独占锁路径仍单次 `STORAGE_UNAVAILABLE`。
- **严格验收诊断与 `_SampleSpool` 完整性**：`_workload_sqlite_round` 对恢复终态/持久摘要/恢复提交/执行一次检查改为 null-safe 但严格条件，失败仍触发 `sqlite.recovery_terminal_result`/`sqlite.recovery_unmanaged_persistent_summary`/`sqlite.recovery_submit_accepted` 等 `_AcceptanceFailure`，不会因 `.get` 崩溃丢失状态，也不会放宽成功条件；失败 detail 含脱敏的 query 实际 `state/status/code/message/evidence/receipt_null/receipt_result`、`stage`/`sqlite_phase`、lock release/rollback/close/错误类型与耗时、执行期望/实际/本值/faults、runtime `domain_failure_diagnostic`、manager 最近查询来源与 task 快照、host/cold SQLite probe（无路径/ID/凭据）。注入一次 query `storage_error receipt=null` 的确定性验收测试确认退出码 1、证据 `status=failed`/`AcceptanceFailure`、失败检查 detail 含上述字段、无 `AttributeError` 且不含本机路径。`_SampleSpool.iter_lines` 改为调用即检查源存在/常规/精确字节，逐行校验换行/UTF-8/JSON 对象/数量上界并更新 SHA-256，结束时校验总字节、行数、摘要与首末样本；缺失/截断/额外字节/行数或摘要不符/未关闭均抛 `_SampleSpoolIntegrityError`，`verify_integrity()` 与 `_write_evidence` 预检/流式校验失败不发布不完整证据并以非零退出，杜绝不完整证据仍 passed。
- **返修验证实测（全部 `PYTHONDONTWRITEBYTECODE=1 ... -B -W error::ResourceWarning`）**：双 Python 3.12/3.15 全测各 **244 项 `OK`**（38.719s/39.200s，含新增确定性串行化/诊断/空 receipt 严格失败/spool 完整性共 6 项）；7 示例双版本 exit 0；`retention_tier_acceptance` 双版本 311/311（0.816s/0.915s）、`reliable_history_acceptance --contenders 16 --quota-contenders 64 --quota-max-pages 18` 67/67（7.598s/8.310s）、`reconcile_acceptance` 34/34（1.177s/1.226s）、`domain_binding_acceptance` 82/82（2.395s/2.442s）、`reliable_history_perf` 双版本 passed（3.987s/3.394s）、`dual_store_perf_diagnostics` CLI 双版本 passed 失败检查空（1.942s/1.940s）；短时 `stability_acceptance` 四 profile 双版本 passed（5s 负载，检查数 486–505、`sqlite.recovery_terminal_result`/`recovery_unmanaged_persistent_summary` 各 5/5 通过计数恢复、失败检查空、清理错误空、临时目录删除）。修复后合成压力：4 并行实例 30 秒共 1472 轮/27639 次 query 零失败（观察到宿主写提交仍偶发 `~55ms > 50ms`，但 query 通过进程互斥顺序完成，不再报 `SQLITE_BUSY`）；同负载 governed 30 秒 3×Python 3.12 + 1×Python 3.15 并行复跑全部 passed（各 60 cycles/30 次 sqlite 故障恢复、terminal/summary/fault submit 各 30 次通过、失败检查空、清理错误空）；此前的 4 并行压力（1757 轮/39667 query）亦零失败。未运行完整 1800 秒/四组 90 秒长测（按约定由本地独立验收执行）；未验证真实磁盘满/掉电/跨主机/网络文件系统；`_domain_io_lock` 仅串行同进程 host claim/finish 与域校验/查询读，外部进程仍以 SQLite `busy_timeout` 失败闭合；维护/容量探针写路径保持原锁/Busy 语义；collector-only 历史偶发恢复仍保留诊断且未猜测修复。

### 阶段十五：`_domain_io_lock` 之后的慢提交长尾、公平性、取消/关闭与 collector-only 恢复提交压力

- **原版本（c1350d5d）实测与据实改进**：用真实合成 SQLite/受控慢提交与并发脚本实测阶段十四 RLock 版本：stage14 RLock 是同进程独占锁、无 FIFO 等待队列/无排队/真实授予顺序统计/无存储等待取消/关闭唤醒；受控 80ms 慢提交、4 读者+2 写者下基线（`domain_io_concurrency_diagnostics.py --code-root <c1350d5d导出> --readers 4 --writers 2 --writes-per-writer 30 --slow-commit-ms 80 --slow-commit-every 5 --collector-rounds 60`）实测读取 p50 `6.86ms`、p95 `101.49ms`、p99 `114.42ms`、max `114.69ms`，写入 p50 `14.98ms`、p95 `115.51ms`、p99 `117.24ms`，读吞吐 `166.8/s`、写 `40.2/s`；Core 在慢提交阻塞 query 时 `stop(timeout_s=0.25)` 返回 `timeout/CLOSE_TIMEOUT, active_connections=1, lingering_threads=1`（约 `256ms`），`host.close()` 不唤醒等待读者（读者直到慢提交释放后才返回 `terminal/OK`，约 `331ms`），`manager.shutdown()` 也不唤醒阻塞 query（约 `317ms` 后返回 `terminal/OK`）。原 RLock 在这种场景中造成关闭线程滞留、等待无显式取消/关闭出口和读者/写者无公平契约，但慢提交对 SQLite 独占锁的固有时延本身无法靠门消除；本次按证据改进为**公平可取消/关闭感知门 + 有界只读连接池**，不宣称消除 SQLite 写提交锁等待。
- **公平读写门、真实授予顺序证据与有界池（`tools_runtime/store.py`）**：以 `_FairRWGate` 取代 `_domain_io_lock` RLock：内部 `Condition(RLock)` 保护 FIFO 队列，连续到达的队首读者按上限 `max_readers` 成批共享，写者独占且不越过排队读者、新读者不插队到排队写者之前；每等待者独立 `threading.Event` 唤醒（无广播惊群），支持可重入同线程写/读。**移除常量 `fifo=True`/空有 `fairness_violations`**：每个入队等待者分配单调递增 ticket；每次 dispatch 在 pop 前取当前队列非取消快照，要求被授予者 ticket 等于当前最小非取消 pending ticket，真实递增 `fairness_checked_grants`/`queued_grants` 并在不匹配时递增 `fairness_violations`、记录有界 `fairness_violation_samples`（ticket/expected/kind/pending 数）；正常授予记录有界 last-16 `grant_order_samples`（ticket/kind/wait_ms/pending 数/order_ok），工具输出 `fairness_mode="fifo_min_ticket_checked"` 与 `fairness_scope` 明示判定范围（仅排队授予、fast path 仅队列为空、无等待超时、样本为有界最近16条）。负向测试通过把 pop 改为右端弹出确保真实检测到越序（授予 ticket 2 先于 ticket 1，violations=1、样本 order_ok=false、后续恢复正常）；CLI 独立 `_fairness_evidence_ok` 校验 queued=checked>0、violations=0、无违例样本、样本 ticket 严格递增且 order_ok=true，并拒绝越序/篡改样本，不再用常量当成功条件。统计仍含 `queued/queued_readers/queued_writers/max_queued/readers_acquired/writers_acquired/read_batches/write_batches/max_concurrent_readers/max_read_wait_ms/max_write_wait_ms/mean_*_wait_ms/canceled_waiters/aborted_waiters/wait_timeout_s=null`，无存储等待超时或重试。默认 `max_domain_read_connections=4`（可配置 `1..16`）的 host 只读缓存槽池：每槽独立保存连接/PID/完整文件签名（dev/ino/size/mtime_ns/ctime_ns）/同 inode `PRAGMA data_version` 与 generation；正常提交且 data_version 前进复用，槽内原位换库/data_version 未变/签名变化关闭并递增 generation 使所有空闲槽立即关闭、活跃槽 close-on-release；只读预览 `immutable=1` 路径保持一次性不缓存；`domain_io_gate_stats()` 仅返回标量统计、有界样本与池状态。锁序：门（读/写）→ `_domain_read_lock` 短临界区（槽元数据/stat/建槽复用，不跨 SQLite 读事务持有），写门→`_capacity_lock`，`maintenance` 的 `capacity_lock→domain_read_lock` 不与门形成环。仍保留所有 7 次/op 完整域校验（每 invoke）与 3 次/op query、2 host+2 cold 写锁内 expected-domain 复核、schema/文件替换失效、防重放/Unknown/容量/权限/外锁单次失败闭合，不重试、不扩 busy_timeout、不加减负载。默认只读池由阶段十四单连接改为 4 连接是依据并发只读/慢提交尾部实验作出的有界扩展；所有槽在关闭/失效时递归关闭且不跨连接复用旧页缓存。
- **取消/关闭唤醒、队首取消与异常退出安全（审查返修）**：`store.py` 提供 `_wait_cancellation_scope(token)` ContextVar 与 `StoreWaitCancelled(StoreUnavailableError, wait_cancelled=True, reason)`；门等待注册 `CancellationToken` 回调，令牌取消或 `store.close()` 的 `abort_waiters("store_close")` 立即唤醒队列中的等待者（已授予/在途 SQLite 操作不被强杀），未执行任何 SQLite 读写，按 `STORAGE_UNAVAILABLE` 失败闭合且不自动重试。`_cancel_waiter` 移除排队等待者后若确实移出队列立即调用 `_dispatch_locked()`：例如主 reader R1 持有、writer W2 排队、reader R3 在其后且仍有空闲读槽时，取消 W2 后 R3 立即被授予而无需等 R1 释放；25 轮取消与授予并发竞态测试验证 R3 最终进展且 active/queued/writer 计数归零。`_acquire` 以 `delivered`/`lease` 标志包裹等待与快速路径；任意 `BaseException`（含 `KeyboardInterrupt` 打断 `event.wait()`）在未交付 lease 前经 `_abandon_waiter` 安全移除队列/回滚已授予 active/writer 计数、记录取消、解除令牌回调并重新 dispatch；可控异常测试覆盖排队时被打断（后续 reader 立即获得调度）与已授予但未交付时被打断（计数回滚并授予后续 reader），随后读写正常。`domain_binding.py` 的 `_FastWaitCancelled` 分支在等待取消时保留其他健康读者缓存与 `reason="wait_cancelled"` 诊断。`LocalCoreService` 服务级 `_wait_cancel` 在连接处理 scope 中生效，`stop()` 取消令牌使阻塞 query/invoke 服务线程立即返回退出；`AsyncTaskManager` 的 `_shutdown_cancel` 包裹 `submit_task/query_task/wait_task/cancel_task` 等待 scope，`shutdown()` 取消令牌并唤醒阻塞等待。**`_shutdown_scope_retired` 定义修正**：任何一次 `shutdown()` 返回（`SHUTDOWN_COMPLETE` 或 `SHUTDOWN_TIMEOUT`）时置位，仅表示已取消令牌不再影响返回后新发起的操作（超时后 governed 查询仍正常返回记录、submit 仍返回 `SHUTTING_DOWN`），**不表示 worker/清理完成**——超时未完成数与 lingering workers 仍由 receipt 报告；该状态为 manager 生命周期一次性退役，不宣称第二次 shutdown 具备新唤醒 scope。任务级 `cancel_token` 在预声明/claim 阶段不接入门等待取消，以保留既有“撤销/取消期间等待 claim 后持久 CANCELLED 且零重放/受管隔离”语义（原有测试全部保持通过）。
- **`store.close()` 边界修正**：文档/注释/CLI 不再宣称“无阻塞/有界时间”。`close()` 先 `abort_waiters()` 立即唤醒门队列等待者，再获取 `_domain_read_lock` 失效所有池槽；该锁不跨活跃 SQLite 读事务持有，也不等待 writer/门持有者，但**可能等待另一个正在该临界区内做 stat/槽位元数据/建槽探测（`sqlite3.connect`/`PRAGMA page_size`/`data_version`）的线程**；文件系统停滞或建槽慢时 close 可相应等待，不新增业务超时/重试。确定性测试显式持 `_domain_read_lock` 模拟建槽/探测：验证 `close()` 线程此时阻塞、而门等待 reader 已在 close 阻塞前被唤醒并按 `STORAGE_UNAVAILABLE` 返回；释放读锁后 close 完成、慢 writer 正常完成、后续查询恢复、门状态 active/queued/writer/slots 清场。代码中仍称“单连接/一个缓存连接”的陈旧注释已改为默认4槽有界池说明；只读事务跨槽并发，close 的缓存失效边界与重试语义保持不变。CLI `store_close_prompt_without_metadata_lock_contention` 明确仅在未持 `_domain_read_lock` 的探针下测 prompt 返回，并输出 `close_probe_scope` 说明该界限。
- **阶段十五专项 CLI、逐 worker 进展与样本完整性**：`domain_io_concurrency_diagnostics.py` 慢提交阶段除聚合延迟外，输出逐 reader/逐 writer 行（`started/attempted/completed/exceptions/outcome_errors/latency_samples/done_time_samples/first/last_completion_s/max_gap_ms/min/max/progressed`）与总数；一个 reader 零进展或一个 writer 未达 `writes-per-writer` 即失败，不能由其他 worker 聚合数掩盖。防饿死观察在 writers 结束后有界等待（0.5s 诊断观察节奏，非业务存储超时/重试）确认每个已启动 reader 至少完成 1 个样本；随后停止并校验。每个返回操作在同一 metrics 锁下恰追加 1 个 latency 与 1 个完成时间样本并更新逐 worker 统计/流式 SHA-256（按完成顺序含 outcome）；硬异常单独计数，`errors.total == sum(by_kind)` 且详情前32条、`details_truncated` 明示，任何异常使检查失败；独立 `_sample_integrity_ok` 校验 expected_rows、逐行 accounting/sample 数/progress、totals、零错误与 64-hex 摘要，负向测试证明聚合非零但单 reader 零进展、丢样本、accounting 不一致、错误遗漏、writer 不足都会被拒绝。检查器在阶段末检查 `active_readers=0/queued=0/queued_readers=0/queued_writers=0/writer_active=false/read_slots_in_use=0/read_pool_size∈[1,16]/cached≤pool/created≥cached`，并在 `_close_governed` 后再检查 `gate_cleanup`（active/queued/writer=false、slots=0、cached=0）；旧 c1350d5d 无 gate stats 时明确 `available=false` 并保持可运行（仅原有3项关闭/取消对比失败）。CLI 还支持 `--output/--code-root` 公平基线、跨实例/外部进程锁、Core stop/Manager shutdown/Store close、在途撤权/取消/重启恢复、collector-only 外锁释放恢复 submit 压力诊断、独立子进程 RSS 归因；证据脱敏无路径/请求/工具 ID/凭据，临时目录/子进程/线程/FD 清理纳入检查。
- **阶段十五专项 CLI 与公平对照用法**：
  ```bash
  # 当前版本完整专项（约13s）
  PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error::ResourceWarning \
    domain_io_concurrency_diagnostics.py --output /tmp/stage15-cli.json \
    --readers 4 --writers 2 --writes-per-writer 30 \
    --slow-commit-ms 80 --slow-commit-every 5 \
    --collector-rounds 60 --collector-workers 1 \
    --invariants-invokes 3 --invariants-queries 3
  # 同接口旧 runtime 公平基线：先把 c1350d5d 的 spikes/tools-runtime/tools_runtime 只读导出到独占0700临时目录，再传 --code-root
  PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error::ResourceWarning \
    domain_io_concurrency_diagnostics.py \
    --code-root /path/to/exported-c1350d5d/spikes/tools-runtime \
    --output /tmp/stage15-cli-base.json --readers 4 --writers 2 \
    --writes-per-writer 30 --slow-commit-ms 80 --slow-commit-every 5 \
    --collector-rounds 60 --collector-workers 1
  # 更高强度 collector-only 外部锁释放恢复 submit 压力（当前/基线同参数；本次自测已跑 4×150=600轮/版本）
  PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error::ResourceWarning \
    domain_io_concurrency_diagnostics.py --output /tmp/stage15-pressure.json \
    --collector-rounds 150 --collector-workers 4 --collector-interval-ms 0
  ```
  旧 c1350d5d 仅 `manager_core_ipc` 的 3 项关闭/取消对比检查失败、退出码 1 但 JSON 完整写出；当前版本 6 阶段全 passed、退出码 0。证据脱敏。
- **本机实测（全部 `PYTHONDONTWRITEBYTECODE=1 ... -B -W error::ResourceWarning`）**：
  - 新版专项最终（3.12/3.15）：passed、6 阶段 passed、失败检查空，`12.711s`/`12.423s`。4 读者+2 写者+30 次/写者、80ms 慢提交每 5 次、60 轮 collector-only：3.12 读 p50 `6.35ms`、p95 `93.55ms`、p99 `95.18ms`、max `96.18ms`，读吞吐 `183.8/s`；写 p50 `12.42ms`、p95 `98.13ms`、p99 `100.52ms`，写吞吐 `43.2/s`；3.15 读 p50 `5.86ms`、p95 `93.80ms`、p99 `96.11ms`、max `96.88ms`，读吞吐 `193.8/s`；写 p50 `12.59ms`、p95 `98.29ms`、p99 `98.77ms`，写吞吐 `42.9/s`。基线 3.12：读 p50 `6.86ms`、p95 `101.49ms`、p99 `114.42ms`、max `114.69ms`、读吞吐 `166.8/s`；写 p50 `14.98ms`、p95 `115.51ms`、p99 `117.24ms`、写吞吐 `40.2/s`。结论按证据：慢提交固有等待仍约 80ms+排队，p50/吞吐与尾部长尾在本轮对照中有改善（p95 `101.5→93.6–93.8ms`、p99 `114.4→95.2–96.1ms`、max `114.7→96.2–96.9ms`，读吞吐 `166.8→183.8–193.8/s`），但受调度噪声影响，不宣称消除 SQLite 写提交固有长尾。真实公平证据：3.12 `queued_grants=315, fairness_checked_grants=315, fairness_violations=0`，最后16样本 ticket `300..315` 严格递增且 `order_ok=true`；3.15 `348/348/0`、tickets `333..348`；无违例样本；慢提交阶段末门状态 `active_readers=0/queued=0/writer_active=false/read_slots_in_use=0/read_pool_size=4/cached=4`，关闭后 `gate_cleanup cached=0/slots=0/active=queued=0/writer=false`。样本完整性：3.12 reader 逐 worker `(63,63,64,65)` 完成、writer `(30,30)` 各两次 `attempted=completed=30`，latency/time 样本各 `315`（255 reads+60 writes）、errors=0、每 worker progressed=true、digest 64hex；3.15 readers `(69,63,69,70)`、writers `(30,30)`、样本 `331`（271+60）、errors=0。基线同口径样本完整性同样通过（其无 gate stats）。所有 handler 写值恰执行一次、60/60 慢提交注入成功、无错误/线程残留。
  - 校验次数：当前与基线 3 次 invoke 精确 `validate_runtime_domain=21`、`expected_host_lock_checks=6`、`expected_history_lock_checks=6`；3 次 query `validate=9`、写锁内复核 0，计数完全一致。
  - 取消/关闭/IPC 对照（同 CLI）：新版 Core stop `ok/CLOSED`、active/lingering `0/0`、约 `35.7ms`；基线 `timeout/CLOSE_TIMEOUT`、`1/1`、约 `255.6ms`。新版 `host.close()` 约 `0.07ms` 返回（该探测未持有建槽/探测读锁，字段 `close_probe_scope` 明示边界），等待读者在慢提交释放前即以 `storage_error/STORAGE_UNAVAILABLE` 返回（约 `44ms`）并随后恢复；基线读者约 `331ms` 后才返回 `terminal/OK`。新版 Manager shutdown 约 `0.1ms` 完成并唤醒阻塞 query（`storage_error/STORAGE_UNAVAILABLE`，约 `42ms`）；基线未唤醒（约 `317ms` 后 `terminal/OK`）。运行中受管 grant 撤销持久 `terminal/CANCELLED/managed`、旧 grant `denied/PERMISSION_DENIED`、原始查询不可见、重放被拒且 handler 仍1次；Core 排队取消/运行中协作取消均 `terminal/cancelled/CANCELLED`、排队值零执行；重启同库新服务查持久取消摘要、旧受管行不可见、新请求恰一次、权限拒绝仍生效。基线仅3项阶段十五关闭/取消检查失败，其余阶段通过。
  - 外部锁：同库第二 `SqliteStore` 实例与真实外部子进程持 `BEGIN EXCLUSIVE` 时 query 均单次 `storage_error/STORAGE_UNAVAILABLE`（约 `62–63ms`，busy_timeout 0.05s、无重试、零 handler 执行、失败后缓存关闭），释放后恢复 `terminal/OK` 与可写新请求，外部子进程 `returncode=0/RELEASED/reaped`。
  - collector-only 外部锁释放恢复 submit：60 轮与 600 轮（4×150）当前和基线恢复 submit 失败均 `0`，**仍未复现阶段十二第 32 次外锁释放首次恢复 submit `STORAGE_UNAVAILABLE`，根因未证实、未猜测修复**。600 轮当前 `faulty_submit` p50 `61.05ms`/max `87.04ms`、`recovery_submit` p50 `2.08ms`/p99 `6.10ms`/max `20.68ms`、terminal query max `31.62ms`；基线对应 `61.31ms`、`recovery p50 2.08ms/p99 6.02ms/max 16.74ms`、terminal query max `19.66ms`（仅本机观测）。
  - RSS 归因（独立子进程 5 模式）：3.12 相对 baseline 实时 RSS 增量 runtime+`0.08MiB`（tracemalloc+`0.49MiB`、allocatedblocks+`4262`）、SQLite workload+`1.29MiB`（tracemalloc+`0.51MiB`、allocatedblocks+`4393`）、原始 SQLite 8MiB cache 页扫描+`3.31MiB`（tracemalloc仅+`0.04MiB`，SQLite C 页缓存主要在 RSS 而非 Python 追踪）、combined+`1.36MiB`；3.15 对应 `+0.21/+2.67/-0.72/-2.67MiB`（RSS 为负由独立子进程启动/OS 页缓存/采样方差导致，tracemalloc `+0.47/+2.64/+2.17/+2.22MiB`、allocatedblocks `+3441/+20097/+16423/+16856`）。各子进程 after_release 不强制 GC/trim RSS 不回落；RSS 无法精确加法拆分，仅作隔离证据与边界说明，不是 1800 秒泄漏结论。
  - 全套自测（双 Python 3.12/3.15，严格 `-B -W error::ResourceWarning`）：`unittest discover -s tests` 各 **260 项 `OK`**（42.743s/38.144s）；7 个示例全部 exit 0；`retention_tier_acceptance` 311/311（0.969s/0.884s）；`reliable_history_acceptance --contenders 16 --quota-contenders 64 --quota-max-pages 18` 67/67（8.193s/7.061s）；`reconcile_acceptance` 34/34（1.191s/1.123s）；`domain_binding_acceptance` 82/82（2.467s/2.321s）；`reliable_history_perf` passed（4.573s/6.026s）；`dual_store_perf_diagnostics --invokes 300 --queries 300 --manager-tasks 20 --repeat 3 --counter-ops 50 --attribution-ops 150 --duration 0 --object-audit` passed、失败检查空（4.422s/4.189s）；短时 `stability_acceptance` 四 profile 双版本全部 passed（检查数 484–507，terminal/summary 各5/5、失败检查空、清理错误空、临时目录删除）；所有临时目录/日志/证据已清理。
- **局限与未验证边界**：公平门验证范围仅排队授予的 min-ticket dispatch 顺序（有界最近16条样本，非独立全局时间线审计）；fast path 只在队列空时使用，未宣称对所有未排队操作跨线程全序。慢提交本身仍持 SQLite `EXCLUSIVE`，门不缩短 commit/fsync；p95/p99/max 仍受80ms慢提交与调度影响，无 p999/极端持续饥饿结论。门等待无存储超时，仅响应显式 token/Core stop/Manager shutdown/`store.close()`；任务级 cancel_token 在 claim/域校验等待不接管门等待以保留原语义，在途 SQLite commit 不可中断。`store.close()` 不等待 writer/门持有者/活跃读事务，但可能等待 `_domain_read_lock` 内的 stat/建槽/PRAGMA 探测，非无阻塞/有界时间；外部进程/同库不同实例仍单次 busy_timeout 失败闭合；`maintenance`/容量探针保持原锁语义；默认4连接池每槽独立验证，仍假设宿主保护库/目录/sidecar。collector-only 第32轮历史恢复 submit 问题未复现、根因未证实、仅补压力/诊断未猜修。RSS 子进程归因受 Python版本/allocator/OS页缓存/启动方差影响（本次3.15部分值为负），不精确拆分或当作长期曲线；未运行1800秒/四组90秒长测，未验证其他平台/网络文件系统/真实磁盘满/掉电/跨主机/不可信插件。

## 声明式版本化 Manifest 与受控加载（宿主 API）

```python
from tools_runtime import (
    ManifestHookBinding, ManifestLoader, ManifestPluginBinding,
    ManifestToolBinding,
)

binding = ManifestPluginBinding(
    plugin_id="synthetic.manifest",
    plugin_version="1.0.0",
    tools={
        "echo": ManifestToolBinding(
            tool_id="synthetic.echo",
            permissions=frozenset({"synthetic.run"}),
            handler=echo_handler,
        ),
    },
    hooks={
        "start": ManifestHookBinding("on_start", on_start),
    },
)
loader = ManifestLoader(runtime, max_manifest_bytes=65536, max_depth=32)
receipt = loader.load_manifest(manifest_json_text_or_bytes, binding)
runtime.start_plugin("synthetic.manifest")  # 加载与启动分离
```

- **Manifest 结构（版本 1）**：顶层严格字段 `manifest_version`（整数 `1`）、`plugin`（`id`、`version`）、`compatibility`（`runtime_api_min`、`runtime_api_max`，必须覆盖 `RUNTIME_API_VERSION=1`）、`tools` 非空数组、可选 `hooks`（`on_start`/`on_disable`/`on_uninstall`）；任何未知字段、缺失字段、重复键（含嵌套）、非有限数、非法 UTF-8/代理码位、超字节/深度上限均拒绝。插件与绑定版本采用 `MAJOR.MINOR.PATCH` 无前导零格式；工具声明字段为 `id`、`description`、`binding`、`permissions`（唯一合法权限标识数组）、`parameters`（与目录相同的完整描述符：顶层 `type: "object"`、`unknown_fields: "reject"`、`fields` 映射；嵌套支持 `required`、`choices`、边界、长度、`items`、`fields` 及对象 `unknown_fields: "reject"`）、可选 `default_timeout_s`（默认 5.0）。工具 ID 重复、非法参数约束或越界超时返回 `INVALID_MANIFEST`；`manifest_version` 非 1 整数返回 `UNSUPPORTED_MANIFEST_VERSION`；运行时不兼容返回 `INCOMPATIBLE_RUNTIME`。
- **宿主白名单与不可篡改性**：`ManifestPluginBinding` 是宿主显式提供的可信白名单，固定插件 `plugin_id`/`plugin_version`、每个工具绑定键对应的 `ManifestToolBinding(tool_id, permissions, handler)` 以及 `ManifestHookBinding(stage, hook)`（`stage` 必须是 `on_start`/`on_disable`/`on_uninstall`）。清单只能以标识字符串引用这些键；插件身份/版本、工具 ID、权限集合必须与宿主绑定完全一致，否则返回 `BINDING_MISMATCH`。清单工具不能重复引用同一工具绑定键，宿主白名单不能以两个绑定键指向同一 `tool_id`；钩子绑定在宿主白名单中同一生命周期阶段只能出现一次。清单 `hooks` 必须与宿主提供的钩子阶段一一对应：每个宿主声明的钩子阶段都必须在清单中出现且绑定到同阶段键，不能调换阶段、复用同一键或省略（换阶段/复用/漏配返回 `BINDING_MISMATCH`）；宿主绑定自身非法、阶段重复或同一工具 ID 歧义绑定返回 `INVALID_BINDING`。宿主 `hooks` 为空且清单省略/使用空 `hooks` 时支持无钩子插件，不执行任何钩子。实际注册的身份、权限、处理函数、阶段与钩子取自宿主绑定，清单不能扩大/缩小/替换权限、身份、工具绑定或钩子阶段；未知字段如 `module`/`path`/`command`/`handler`/`authorization` 一律拒绝。加载器不读取文件路径、不导入模块、不执行命令、不做动态加载；只处理传入的 JSON 文本/字节和宿主提供的 Python 可调用对象。
- **清单声明字段与来源可信要求**：工具的描述（`description`）、参数约束（`parameters`）与默认超时（`default_timeout_s`）由清单声明并直接生效（例如进入工具目录、参数校验和默认超时），宿主绑定只固定插件/工具身份、权限、handler 与钩子阶段/函数，并不固定这些字段。宿主必须保证清单来源的完整性与可信性（例如仅从受信任的只读包/受控本地来源读取、发布前审查，或在本地尖刺之外校验签名/摘要）；被篡改的清单即使不能替换 handler、权限或身份，也可能放宽参数约束、修改默认超时或描述。`ManifestLoader` 只做严格语法、结构和绑定一致性校验，不做来源认证或签名校验。Manifest 与 JSON v1 均不提供任务授权颁发/撤销或异步任务管理：清单中的 `authorization` 等未知字段仍被拒绝，消息不能创建、扩展或代替 `TaskAuthorization`；所有任务授权只能由宿主 Python API 调用管理器颁发与管理。
- **加载与启动、原子性**：`load_manifest` 只校验并注册插件，返回 `ManifestReceipt(status, code, message, plugin_id, plugin_version, state, tools)`，成功为 `MANIFEST_LOADED` 且状态 `registered`，不会自动启动；宿主随后复用 `runtime.start_plugin`、`disable_plugin`、`uninstall_plugin`、目录与回执。任何解析/校验/绑定错误及运行时插件或工具 ID 冲突都在注册前或运行时原子检查中拒绝，不留下半注册；已占用冲突返回 `PLUGIN_ALREADY_REGISTERED`/`TOOL_ALREADY_REGISTERED`。校验失败不占用插件/工具 ID，之后可用相同 ID 重新加载合法清单。管理入口仅宿主 Python API；JSON v1 不提供 Manifest 加载或异步任务管理操作，也不会从不可信消息读取授权。

## 可选本地子进程执行后端（P2）

`ProcessExecutor` 为宿主提供**可选的进程级执行后端**：受信本地 Python 插件的 handler 在独立子进程中运行，异常退出不拖垮宿主，可由宿主强制终止并回收。它不建立第二套运行时、幂等表或存储：`ProcessToolHandler` 只是普通的 `ToolHandler` 可调用对象，绑定到既有 `ToolSpec` 或 `ManifestToolBinding` 后，同步 `invoke`、JSON v1 `invoke`、`AsyncTaskManager`、权限/任务授权（撤销/到期）、插件启停/卸载、超时/取消、SQLite 与查询全部复用原有运行时路径。默认不创建任何进程；只有宿主显式构造执行器并绑定 handler 才启用。

> 这是**进程级故障隔离**，不是安全沙箱。子进程运行宿主机上同一用户的受信 Python 代码，仍可访问同一文件系统、网络、其他进程和系统资源；没有容器、namespace、seccomp、rlimit、CPU/内存/磁盘配额或恶意代码防护。宿主必须把 `ProcessPluginSpec` 指向自己审计并信任的本地 Python 模块；JSON、Manifest、工具参数与请求不能选择插件模块、脚本、命令或可执行路径。

### 宿主白名单绑定与接口

```python
from tools_runtime import (
    Authorization, ParamSpec, PluginSpec, ProcessExecutor,
    ProcessPluginSpec, ToolRequest, ToolRuntime, ToolSpec,
)

executor = ProcessExecutor(
    max_processes=2,          # 1..256，真实并发进程槽上限
    max_input_bytes=65536,    # 请求 JSON 行 UTF-8 字节上限（含换行）
    max_output_bytes=65536,   # 子进程标准输出总字节上限
    max_stderr_bytes=16384,   # 子进程标准错误排空/计数上限（不保留内容）
    max_json_depth=32,        # 本地协议严格 JSON 嵌套深度上限（1..128）
    terminate_grace_s=0.2,    # SIGTERM 后等待期限，超时升级 SIGKILL
    close_timeout_s=2.0,      # close() 默认等待回收期限
)

# 仅宿主代码构造白名单：name 是绑定键；module 是受信本地点分模块名，
# handler 是模块内的可调用属性；search_paths 是宿主明确提供的已有目录。
handler = executor.bind_plugin(ProcessPluginSpec(
    name="synthetic",
    module="my_trusted_local_plugin",
    handler="handler",
    search_paths=("/abs/path/to/trusted/plugin/dir",),
))

runtime = ToolRuntime(cleanup_grace_s=0.5)
runtime.register_plugin(PluginSpec(
    plugin_id="demo",
    tools=(ToolSpec(
        tool_id="demo.echo",
        description="Process-backed synthetic echo.",
        parameters={"text": ParamSpec("string", min_length=1)},
        permissions=frozenset({"demo.run"}),
        handler=handler,                 # 也可用于 ManifestToolBinding(handler=handler)
        default_timeout_s=1.0,
    ),),
))
runtime.start_plugin("demo")
receipt = runtime.invoke(
    ToolRequest("req-1", "demo.echo", {"text": "hello"}),
    Authorization.of("demo.run"),
    timeout_s=0.5,
)
stats = executor.stats()
closed = executor.close(timeout_s=2.0)   # shutdown() 同义；可重复调用
```

- `ProcessPluginSpec(name, module, handler, search_paths=())`：`name` 是执行器内唯一的合法标识绑定键（重复绑定抛 `ValueError`）；`module` 只接受点分 Python 模块名（拒绝 `/`、`..`、绝对/相对路径、`__...` 段等）；`handler` 只接受 ASCII Python 标识符（非 `__...`）；`search_paths` 必须是宿主显式传入的已有目录序列（字符串不是序列；不是从请求/Manifest 解析），构造时绑定为绝对路径快照。`bind_plugin` 返回 `ProcessToolHandler(binding_name=...)`；同一 handler 可绑定多个 `ToolSpec`/Manifest 工具，实际 `tool_id`/`request_id` 来自运行时上下文。执行器关闭后不能再绑定。
- `ProcessExecutor` 构造参数均严格校验：`max_processes` 为 `1..256` 整数；三个字节上限为正整数；`max_json_depth` 为 `1..128`；超时为正、有限、不超过 `threading.TIMEOUT_MAX`。可执行文件**固定**为当前解释器 `sys.executable`，引导脚本固定为包内 `tools_runtime/process_worker.py`，不提供请求/Manifest/选项可配置的可执行路径。
- Manifest 仍只通过宿主 `ManifestToolBinding(tool_id, permissions, handler=process_handler)` 绑定；清单未知字段（包括 `module`/`path`/`command`/`handler`/`authorization`）仍一律 `INVALID_MANIFEST`。JSON v1 的 `arguments` 只作为该工具的普通 JSON 参数传入子进程，无法指定模块/命令/环境/路径/插件。

### 子进程启动、环境与本地 JSON 协议

- **启动方式**：`subprocess.Popen([sys.executable, "-I", "-B", worker_script, "--module", ..., "--handler", ..., "--search-path", ...], shell=False, stdin=PIPE, stdout=PIPE, stderr=PIPE, close_fds=True, env=minimal_env, start_new_session=POSIX)`。不使用 shell、不执行字符串命令、不通过 pickle/marshal/cloudpickle 反序列化对象、不继承宿主 `os.environ`：POSIX 传入空环境（解释器自身可能注入最小 locale/编码变量，如 `LC_CTYPE`），Windows 仅保留最小 `SYSTEMROOT`（Windows 未验证）；不传授权对象、权限集合、Token、会话或数据库凭据；只开放 0/1/2 三个标准管道，其他父进程 FD（即使被标记可继承）由 `close_fds=True` 关闭。`-I` 隔离模式阻止宿主 `PYTHON*` 环境与用户 site 生效；`-B` 阻止写 `.pyc`。
- 子进程入口由固定 worker 脚本显式加入包根与宿主白名单 `search_paths` 后导入受信模块并解析可调用 `handler`。`handler(arguments, context)` 的子进程上下文提供 `tool_id`/`request_id`/`cancellation`（子进程令牌本身不接收父进程事件；取消由父进程信号/强杀执行，插件可自行处理 SIGTERM）。插件模块顶层代码在子进程启动时执行一次；模块导入或 handler 解析失败返回 `startup_error`，不会调用 handler。
- **协议**：父→子 `stdin` 仅写入一行严格 UTF-8 JSON：`{"version":1,"request_id":...,"tool_id":...,"arguments":{...}}`，写入完成即关闭 stdin；子→父 `stdout` 只允许一行严格 UTF-8 JSON：成功 `{"version":1,"status":"ok","result":...}`；固定错误状态 `error`（handler 抛异常/结果不可 JSON 化）、`startup_error`（导入/解析失败）、`output_limit`（结果行超过输出上限）、`protocol_error`（请求非法）。父进程用项目共用 `decode_strict_json` 对整段 stdout 校验大小、深度、重复键、非有限数、非法 UTF-8 与多余尾随输出，并验证字段集合、版本整数与状态白名单；结果再次 `snapshot_json_result` 校验。没有 `eval`/`exec`/动态代码选择。
- **stdout/stderr 边界与传输故障**：stdout 是协议通道；受信插件不应向 stdout 打印日志，否则额外输出会按协议错误处理为 `OUTCOME_UNKNOWN`。stderr 被持续非阻塞排空、只计数并在超过 `max_stderr_bytes` 时终止子进程，**不保留、不回执、不写统计、不写日志**；插件异常堆栈由 worker 捕获且不输出，父进程异常只抛固定错误码。管道使用 `selectors` 非阻塞读写并同时排空 stdout/stderr，不调用会无限缓冲的 `communicate()`，因此不会因单侧管道写满而死锁。非阻塞 stdin 的暂时不可用（`BlockingIOError`/`EINTR`，含 `OSError` 的 `EAGAIN`/`EWOULDBLOCK`/`EINTR`）只重试、不当作断管；`BrokenPipeError` 关闭 stdin 但继续读取响应（保留子进程提前返回 `startup_error` 等正常约定）；其他 stdin 写错误、stdout/stderr 非暂时性读错误不会当作 EOF，统一作为不确定传输故障 `OUTCOME_UNKNOWN` 终止并回收、增加 `protocol_errors`，不会把已读到的残缺/看似完整响应当作成功。只有 `read` 返回 `b""` 才是 EOF。Popen 成功后所有可恢复异常（唤醒管道准备、selector 创建/注册/select、管道读写、响应解析准备等）都进入统一且仅一次的收尾：关闭 selector/管道、终止/强杀并同步 `wait` 回收、更新 `started/exited/live_children/active`；原始资源/selector 异常不会上浮误记 `TOOL_FAILED`，也不会提前释放槽位。`_ActiveRun` 唤醒管道创建或设置非阻塞部分失败时关闭已分配的全部 FD 并按启动失败返回 `TOOL_FAILED`（`spawn_failures`）。输入大于管道容量的正常请求通过非阻塞分块写入完成完整传输，stderr/stdout 持续排空。

### 并发、大小限制与取消/强制终止

- **有界并发与零执行拒绝**：每个被接受的调用在启动前占用一个执行器槽（`max_processes` 上限），一个槽对应一个专用直接子进程；槽一直保留到 `Popen.wait()` 真正回收子进程后。`max_processes` 是单个 `ProcessExecutor` 实例的上限；多个执行器互不共享总配额，宿主应复用一个执行器绑定所有进程工具。槽满时新调用立即得到 `failed/TOOL_FAILED`（固定文案），不创建子进程、不执行插件，统计增加 `rejected_capacity`；执行器关闭后新调用同样零启动并增加 `rejected_closed`；序列化后的请求行超过 `max_input_bytes` 时在占槽/启动前拒绝并增加 `rejected_input_limit`。这三种宿主拒绝不排队、不阻塞；由于运行时幂等，相同 `request_id` 的该失败会按 `TOOL_FAILED` 缓存，槽恢复后要重试应使用新的 `request_id`。
- **输入/输出上限**：输入先按严格 JSON 编码逐块累计检查（含末尾换行）不超过 `max_input_bytes`，超限零启动。子进程 stdout 总字节超过 `max_output_bytes`、stderr 超过 `max_stderr_bytes` 或 worker 返回 `output_limit` 时，父进程终止子进程并返回不确定结果，不返回截断数据；父进程缓冲区上限为配置值（读取块可短暂超出单块后立即丢弃，不追加超限数据），stderr 从不缓存内容。参数/结果在宿主中的原始对象、插件子进程内存与插件自身磁盘写入不设额外配额；子进程构造超大结果时可能先在子进程内分配内存，再由 worker 判定超限并回固定小错误包。
- **取消、超时、撤权/到期、停用/卸载与关闭**：运行时超时、上游 `CancellationToken`、异步取消、任务授权撤销/到期、插件 `disable_plugin`/`uninstall_plugin`、管理器 `shutdown`、执行器 `close` 都会触发对应取消控制；父进程的取消回调只做非阻塞事件标记并写唤醒管道，不阻塞运行时取消线程/撤权/关闭调用。处理线程被唤醒后向本次创建的子进程组发送 `SIGTERM`（POSIX `start_new_session` 隔离出的自有进程组；非 POSIX 使用 `terminate()`），最多等待 `terminate_grace_s`，仍未退出则升级 `SIGKILL`，并在释放执行器槽前同步 `wait()` 回收直接子进程。忽略 SIGTERM 甚至无限静默的子进程都会被强杀；普通退出/超时/取消/失败收尾都不留下本执行器创建的直接子进程。`terminate_requests` 统计发送 SIGTERM 的次数，`force_kills` 统计升级 SIGKILL 的次数，`exited` 统计实际完成 wait 回收的次数。
- **槽位与实际回收**：执行器 `active` 是已占用的执行槽数（从启动前到子进程回收/失败收尾），`live_children` 是已启动但尚未回收的直接子进程数。处理线程只在 `wait()` 回收后才移除活动槽并唤醒关闭等待者；异步管理器的真实并发槽又额外等待运行时 worker 线程退出（`worker_exited`），因此不会因为回执先返回而提前放行实际子进程槽。注意 `ToolRuntime.cleanup_grace_s` 只控制运行时等待处理线程的宽限：若它短于执行器的 `terminate_grace_s`+强杀回收时间，同步/异步回执可能先返回 `TIMEOUT`/`CANCELLED`，但执行器槽与异步管理器槽仍保持占用，`stats()/close()` 可观察并等待回收；重启/新调用不会绕过该占用。插件停用/卸载同理等待运行时终态落定，进程执行器槽仍按真实回收释放。
- **执行器关闭**：`close(timeout_s=None)`（`shutdown()` 别名）可重复调用。首次调用置关闭标志、拒绝后续绑定与新调用、对全部活动调用触发非阻塞取消，并在 `timeout_s`（默认构造参数 `close_timeout_s`）内等待所有活动槽收尾；若期限内全部回收返回 `ProcessExecutorShutdownReceipt(status="ok", code="CLOSED", ...)`，否则返回 `status="timeout", code="CLOSE_TIMEOUT"`，此活动槽不会提前释放，处理线程继续按 SIGTERM→SIGKILL→wait 清理，再次调用 `close` 可继续等待并返回 `CLOSED`。关闭无活动槽时幂等立即返回；关闭后调用绑定 handler 得到零启动 `failed/TOOL_FAILED`（`rejected_closed` 增加）。`ProcessExecutor` 也可作为上下文管理器，退出时调用 `close()`。
- **只处理本次创建且归属明确的直接子进程**：只向本执行器持有 `Popen` 句柄且尚未回收的直接子进程/其隔离进程组发信号；当直接子进程已经被 `poll()` 回收后不再按可能复用的 PID/PGID 发信号，避免误伤其他服务。**不支持子进程再派生后代的追踪、限制、回收或保证**：没有 pid namespace/cgroup/进程树遍历，也不强制禁止插件调用 `subprocess`/`fork`/double-fork；插件必须在返回或被杀前自行清理所有后代，不得 daemonize/脱离进程组。直接子进程尚未回收时终止会尝试向其自有进程组发送信号，可覆盖仍留在同组的简单后代，但这不是保证；逃逸或由已退出父进程遗留的后代可能存活并占用管道，导致协议等待到超时/取消（最终只保证直接子进程被回收）。这是明确边界，不是安全隔离承诺。

### 统计与回执语义

`executor.stats() -> ProcessExecutorStats`（`to_dict()` 为纯整数 JSON 字典）字段：

| 字段 | 含义 |
| --- | --- |
| `max_processes` | 配置的并发槽上限 |
| `active` | 当前占用的执行槽数（含启动前预留与回收收尾） |
| `live_children` | 已启动但尚未 `wait` 回收的直接子进程数 |
| `started` | 成功 `Popen` 的子进程累计数 |
| `exited` | 成功 `wait` 回收的直接子进程累计数（正常/失败/被强杀都计入） |
| `rejected_total` | 所有显式零启动拒绝（容量/关闭/输入）的合计 |
| `rejected_capacity` / `rejected_closed` / `rejected_input_limit` | 槽满 / 执行器已关闭 / 输入超限或输入非法拒绝数 |
| `spawn_failures` | `Popen` 自身抛异常或 `_ActiveRun` 唤醒管道准备失败的启动前失败数 |
| `startup_failures` | 子进程报告插件导入/handler 解析失败数 |
| `handler_failures` | 子进程报告 handler 抛异常、结果不可 JSON 化等业务失败数 |
| `protocol_errors` | 输出缺行/畸形/多余输出/非法字段/子进程报告请求协议错误，以及 selector 创建/注册/select 失败、非暂时性管道 I/O 故障等传输错误数 |
| `output_limit_errors` | stdout 超限或子进程报告结果超限导致的不确定失败数 |
| `stderr_limit_errors` | stderr 超限导致的不确定失败数 |
| `abnormal_exits` | 子进程非零退出或被信号终止的直接子进程数 |
| `terminate_requests` | 向自有子进程（组）发送 SIGTERM 的次数 |
| `force_kills` | 升级发送 SIGKILL 的次数 |

统计只含整数计数，不含参数、命令、模块路径、子进程 stdout/stderr、异常文本、堆栈或 PID。`ProcessExecutorShutdownReceipt` 字段为 `status`、`code`、`message`、`active`、`live_children`、`started`、`exited`、`force_kills`。

进程后端复用运行时既有回执与幂等语义，不新增 SQLite schema 版本或终态码：

| 场景 | 运行时回执语义 | 幂等 / SQLite 边界 |
| --- | --- | --- |
| 子进程正常返回合法 JSON 且 exit code 0 | `ok/OK` + 结果（运行时按常规快照/深拷贝） | 常规成功终态；重试返回缓存/摘要，不重放 |
| 宿主零启动拒绝（槽满、已关闭、输入超限）、`Popen` 失败、子进程 `startup_error` | `failed/TOOL_FAILED`，固定通用文案、`result=None` | 普通失败终态；同 `request_id` 不再执行；槽满/关闭等重试需换新 ID；`startup_error` 表示 handler 未调用（模块顶层导入可能已执行） |
| 子进程 handler 抛异常或返回不可 JSON 化结果（worker 明确回报 `error`） | `failed/TOOL_FAILED`，固定通用文案、`result=None` | 普通失败终态；缓存/持久 `TOOL_FAILED`，不重放；不泄露堆栈/参数 |
| 子进程异常退出、非零退出/信号终止、崩溃、无回包、stdout 畸形/缺失/多余、协议字段非法、结果/输出超限、stderr 超限、selector 创建/注册/select 或非暂时性管道 I/O 故障 | `unknown/OUTCOME_UNKNOWN`，固定文案、`result=None` | 不写 SQLite 终态行（保持 `claimed`），内存/重启查询均 `unknown/OUTCOME_UNKNOWN`；同 `request_id` 重试只返回 Unknown，绝不自动重放；不保证无副作用，可能已执行部分或全部副作用 |
| 超时（运行时 deadline） | `timeout/TIMEOUT`，`result=None` | 超时终态由运行时写入/缓存，不重放；强杀忽略信号的子进程需要时间，回执不是“零副作用”证明 |
| 上游取消/任务撤销或到期/管理器关闭 | `cancelled/CANCELLED` 或插件停止相关 `cancelled/PLUGIN_STOPPED` | 运行时 abort 回执优先于进程错误码；不重放；不保证副作用回滚 |
| 插件停用/卸载 | 运行中请求 `cancelled/PLUGIN_STOPPED`；排队异步任务 `PLUGIN_STOPPED` | 子进程被杀并回收后才释放执行器槽；不重放 |

说明：`TOOL_FAILED` 与 `OUTCOME_UNKNOWN` 都不代表“绝无副作用”，`TOOL_FAILED` 是明确业务/宿主失败回执，`OUTCOME_UNKNOWN` 专门保留“已启动但无可信结果”的不确定性；回执/统计不包含子进程原始日志、堆栈、参数或内部 stderr，只有插件正常返回的成功结果按工具语义交付给调用方。进程后端在 SQLite 模式下不自行改变 schema v2 六列/校验规则；运行时按调用类型写入/校验 `ownership`（受管 `managed` / 未受管 `unmanaged`），不确定性通过“保持 claimed 行 + 查询/重试 Unknown 或受管受保护冲突”表达，旧未受管行为保持兼容。

## 合成 Core 工具调用契约与本地跨进程 IPC（P3 实验契约）

> 本节是 T 系列的**实验契约**，不声称是正式 Core/DSH 协议，也没有接入真实 A、Core 或 DSH。T 只提供宿主可调用的本地接口与执行机制；是否发起调用、授权依据、调用身份记录、业务对账与最终副作用判定仍由 A/上游负责。示例与测试中的「Core」是本地合成的轻量客户端。

`CoreToolContract` 在既有 `ToolRuntime`、`AsyncTaskManager`、`SqliteStore`、Manifest 与进程后端之上，提供版本化工具调用契约：按授权列目录、异步提交、查询状态与回执、取消、重连查询。`LocalCoreService` 将其暴露到隔离目录下的私有 Unix domain socket；`SyntheticCore` 是可运行在另一本机进程中的合成 Core 客户端。消息中的 `message_id` 只是请求关联 ID，与幂等调用身份严格分开。

### 身份、授权与信任边界

- 幂等调用身份为 `(trusted_host_scope, operation, tool_call_id)`：
  - `scope_id` 由宿主在 `CoreHostBinding` 中提供，**不在来信中传递**；`operation` 与 `tool_call_id` 按 M01 `(operation, tool_call_id)` 语义在请求中携带。
  - `derive_core_request_id(scope_id, operation, tool_call_id)` 使用域分离 SHA-256 映射为稳定的运行时 `request_id`：`tc1.` + 64 位十六进制摘要（`valid_request_id`，长度 68）。相同身份跨消息、连接、进程与重启得到同一内部 ID；不同受信作用域、不同 `operation` 或不同 `tool_call_id` 得到不同内部 ID（SHA-256 碰撞假设）。内部 `request_id` 是运行时/SQLite 现有幂等键，**不是第二套幂等机制**。
  - 请求中的 `message_id` 只回显关联，不参与身份、不参与去重；换 `message_id` 或换连接不改变同一调用身份；同一 `message_id` 用在其他调用上不会串任务。
  - 相同身份换 `tool_id` 或换 `arguments` 必须冲突：当前进程内管理器在提交时返回 `rejected/REQUEST_CONFLICT`；重启后由 SQLite 原认领/指纹冲突拒绝，不执行 handler；结果不明或冲突都不会自动重派。同一身份查询/取消没有可伪造的 `tool_id`/参数入口。
- 授权只能由宿主绑定：`CoreHostBinding(scope_id, authorization)` 的 `authorization` 是合法 `Authorization` 或管理器签发的 `TaskAuthorization`；`scope_id` 是合法受信作用域标识。`LocalCoreService` 一个监听端点固定绑定一个受信作用域与一个当前绑定，宿主可通过 `set_host_binding(...)` 在进程内切换/拒绝后续请求；每次切换递增连接绑定代际并令已有连接/未完成半帧收到 `STALE_CONNECTION` 后失效，新连接使用新绑定，旧客户端不能借切换获得新作用域/权限；已捕获旧绑定快照并已派发的已受理调用按旧绑定完成。来信不能声明 `authorization`、`permissions`、`scope`、`request_id`、`grant_id`、`plugin_id`、`module`、`path`、`command`、`timeout_s` 等字段，出现即为 `UNKNOWN_FIELD` 且零调用/不改变状态。
- **端点信任而非消息自证**：Unix socket 是宿主私有本地入口；任何能访问该 socket 文件的本机进程都会继承该端点宿主绑定的受信作用域与授权。宿主必须把 socket 放在访问受控的隔离临时目录（建议目录 0700，服务还会将 socket chmod 0600），不得暴露给不受信本机用户/进程。本契约不做 TLS、远端认证、SO_PEERCRED、租户隔离或正式 A–T 身份认证；它不是跨机器/多租户安全边界。
- `list_tools` 只返回当前宿主绑定授权在运行时中可见（工具存在、插件 `running`、满足权限）的目录；`TaskAuthorization` 已撤销/过期或无效时目录为空，不读取/回传其他授权信息。任务执行、权限、队列、取消、插件生命周期与 Manifest 工具均复用既有运行时/管理器；进程后端工具、SQLite 和 Manifest 宿主绑定无需特殊分支（只要 handler 绑定到 `ToolSpec`/Manifest 即可）。

### 公共接口

```python
from tools_runtime import (
    AsyncTaskManager, Authorization, CoreHostBinding, CoreToolContract,
    LocalCoreService, SyntheticCore, ToolRuntime,
)

core_tool = CoreToolContract(runtime, manager)  # 可选：进程内直接调用/测试
service = LocalCoreService(
    "/abs/isolated/dir/core.sock",   # 仅 AF_UNIX；0700 私有目录；总路径 <=100 字节
    runtime,
    manager,
    CoreHostBinding("scope-a", Authorization.of("core.run")),
    max_frame_bytes=65536,          # >= 256
    max_depth=32,
    max_connections=8,              # 1..256
    frame_timeout_s=2.0,            # 每次等待下一帧头/收齐该帧的总期限（含空闲）
    io_timeout_s=2.0,               # 单次响应发送/关闭等待期限
)
service.start()                     # 也可 with LocalCoreService(...) as service:
service.set_host_binding(CoreHostBinding("scope-a", new_grant))  # 宿主侧；旧连接失效，需新连接

# 另一个本机进程 / 连接
core = SyntheticCore(".../core.sock", request_timeout_s=2.0)
listed = core.list_tools()
submitted = core.submit_task(
    "op-1", "call-1", "core.echo", {"value": 7}
)
queried = core.query_task("op-1", "call-1")
core.reconnect()                    # 断开后重连；不重发旧请求
queried_again = core.query_task("op-1", "call-1")
cancelled = core.cancel_task("op-1", "call-1")
core.close()
receipt = service.stop(timeout_s=1.0)  # 可重复；也支持 close()/上下文管理器
```

- `CoreHostBinding(scope_id, authorization)`：冻结数据类；校验范围/类型；授权与作用域只存在于宿主机内存，不写入 socket 消息、SQLite 或结果。
- `derive_core_request_id(scope_id, operation, tool_call_id) -> str`：公开的稳定身份映射函数；参数非法抛 `ValueError`。查询/响应不会暴露此内部 ID。
- `CoreToolContract(runtime, manager, *, max_message_bytes=65536, max_depth=32)`：`handle(parsed_dict, binding)` 与 `handle_json(message, binding)` 返回固定响应 dict；要求 manager 绑定同一 runtime。服务内部使用同一契约。`max_message_bytes` 为直接 `handle_json` 的严格 JSON 字节上限。
- `LocalCoreService(socket_path, runtime, manager, host_binding, *, max_frame_bytes=65536, max_depth=32, max_connections=8, frame_timeout_s=2.0, io_timeout_s=2.0)`：
  - `start()`（幂等；关闭后不可重启；失败时回滚 listener/socket/连接登记）、`stop(timeout_s=None)`/`close(timeout_s=None)`（可重复，返回 `LocalServiceShutdownReceipt`）、`set_host_binding(binding)`（仅宿主；递增绑定代际并令既有连接失效）、`host_binding`、`socket_path`、上下文管理器。
  - `LocalServiceShutdownReceipt` 字段：`status`（`ok`/`timeout`）、`code`（`CLOSED`/`CLOSE_TIMEOUT`）、`message`、`active_connections`、`lingering_threads`；`to_dict()` 可 JSON 序列化。
  - `socket_path` 必须是已有父目录下、总绝对路径 UTF-8 编码不超过 100 字节的路径；父目录必须属当前用户且不得 group/other 可写（拒绝 `/tmp` 等共享父目录），超长路径/不安全父目录在构造时明确抛出 `ValueError`，**永不修改进程 cwd**；路径已存在时拒绝启动并抛出 `FileExistsError`（不覆盖已有文件）；绑定时 `chmod 0600`，并记录 socket 的 `(st_dev, st_ino)` 与 `S_IFSOCK` 类型身份。`stop()`/失败回滚只核对并删除仍与记录身份完全一致的 socket；若同名路径已被替换为普通文件、符号链接或其他 socket，则保留该无关路径。
  - `frame_timeout_s` 是**每次等待下一帧头并收齐该帧**的总期限，不是可无限续期的 keep-alive 空闲上限：连接在两个请求之间空闲超过 `frame_timeout_s` 时，服务端发送无关联的 `FRAME_TIMEOUT` 错误信封并关闭连接；客户端随后使用旧连接发送通常得到 `CONNECTION_CLOSED`（也可能读到排队的 `FRAME_TIMEOUT`），`SyntheticCore`/`JsonFrameClient` 不会自动重发或盲目重试，调用方应显式 `reconnect()` 后按原 `(operation, tool_call_id)` 只读 `query_task` 对账。同一连接在期限内可连续多请求复用；每个独立工作批次应使用当轮连接生命周期，避免长批次/长空闲后复用已超时的 socket。
  - 关闭会停止接收、标记停止事件并关闭活动连接；连接线程在 50ms 轮询分片内响应停止/绑定切换事件，即使客户端阻塞在 `recv` 或服务端阻塞在向不读取的客户端 `send` 也能在 `frame_timeout_s`/`io_timeout_s` 与 `stop` 期限内退出；`start()` 或连接线程 `thread.start()` 失败会关闭 listener/连接、撤销 socket（按身份核对）与线程/连接登记，`stop()` 不会 join 从未启动的线程；超期返回 `CLOSE_TIMEOUT`（槽/线程不谎报已清理），再次 `stop()` 可继续等待；正常清理后 `active_connections=lingering_threads=0` 且本服务 socket 被删除。
  - `LocalCoreService` 不拥有 `runtime`/`manager`/进程执行器：`stop()` 只停止监听与连接，不会自动 `shutdown()` 管理器、停用插件或关闭进程执行器；宿主应按序清理服务、管理器与执行器（示例展示该顺序）。
- `SyntheticCore`（别名 `SyntheticCoreClient`）：`list_tools(*, timeout_s=None)`、`submit_task(operation, tool_call_id, tool_id, arguments, *, timeout_s=None)`、`query_task(operation, tool_call_id, *, timeout_s=None)`、`cancel_task(operation, tool_call_id, *, timeout_s=None)`、`connect()`、`reconnect()`、`close()`、`connected`、上下文管理器。每次显式方法调用生成新的 `message_id`；响应必须通过严格结构与类型校验（固定 8 字段信封、`version=1`、`ok` 为布尔、`message_id`/`method`/`operation`/`tool_call_id` 类型安全且与请求 method/身份逐项一致、错误码/固定文案合法、成功任务视图字段/布尔/证据/回执结构合法且结果内 `operation`/`tool_call_id` 与请求一致、目录列表项结构合法，任何 `method` 或任务视图字段（如 `state`/`evidence`/`receipt.status`）为数组/对象等畸形值均不会抛未包装 `TypeError`），错配或畸形统一关闭连接并抛 `IpcError("INVALID_MESSAGE")`。明确的**无关联错误回包**（`ok=false`、`message_id`/`method`/`operation`/`tool_call_id` 均为 `null` 且错误合法，如 `SERVER_BUSY` 或 `STALE_CONNECTION`）仍被支持：关闭连接并抛对应稳定 `IpcError(code)`；带合法关联的错误信封（如 `RESPONSE_TOO_LARGE`）校验后原样返回，不抛异常。传输失败抛 `IpcError`，**绝不自动重试任何请求**；调用方必须显式 `reconnect()` 后对原身份执行只读 `query_task`。
- 低层导出：`JsonFrameClient(socket_path, *, max_frame_bytes=65536, max_depth=32, connect_timeout_s=2.0, request_timeout_s=2.0)` 提供一次一请求的 `request(payload, timeout_s=None)`/`connect`/`reconnect`/`close`；`IpcError.code` 为稳定错误码。直接使用 `JsonFrameClient` 时不校验业务响应信封，`SyntheticCore` 才做契约关联校验。

### 请求消息字段

请求是严格 JSON object（`decode_strict_json` 校验大小/深度/重复键/非有限数/UTF-8），固定公共字段：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `version` | 整数 `1` | 协议版本；非 1 返回 `UNSUPPORTED_VERSION` |
| `message_id` | 合法请求标识字符串 | 仅请求关联与响应回显；不参与幂等/身份 |
| `method` | 字符串 | `list_tools` / `submit_task` / `query_task` / `cancel_task`，其他为 `UNSUPPORTED_METHOD` |

按 method 的严格字段集合（多字段一律 `UNKNOWN_FIELD`，字段类型/格式错误 `INVALID_MESSAGE`）：

- `list_tools`：仅公共三字段。
- `submit_task`：公共三字段 + `operation`、`tool_call_id`（合法请求标识）、`tool_id`（合法工具标识）、`arguments`（JSON object；内部仍由运行时按 `ParamSpec` 严格校验，非法参数成为 `rejected/INVALID_ARGUMENTS` 结果）。
- `query_task` / `cancel_task`：公共三字段 + `operation`、`tool_call_id`（只按身份定位，不接受 `tool_id`、`arguments`、内部 `request_id` 或授权声明）。

协议/宿主边界错误使用固定响应信封：

`{"version":1,"ok":false,"message_id":...,"method":...,"operation":...,"tool_call_id":...,"result":null,"error":{"code":...,"message":...}}`

`message_id`/`method`/`operation`/`tool_call_id` 仅在值合法时回显（保证可关联），否则 `null`；绝不回显未知字段值、参数、授权、内部异常文本或堆栈。稳定错误码：`INVALID_MESSAGE`、`UNSUPPORTED_VERSION`、`UNSUPPORTED_METHOD`、`UNKNOWN_FIELD`、`MALFORMED_JSON`、`DUPLICATE_KEY`、`NON_FINITE_NUMBER`、`MESSAGE_TOO_DEEP`、`MESSAGE_TOO_LARGE`、`INVALID_ENCODING`、`FRAME_TOO_LARGE`、`FRAME_INVALID`、`FRAME_TIMEOUT`、`RESPONSE_TOO_LARGE`、`SERVER_BUSY`、`STALE_CONNECTION`、`CONNECTION_CLOSED`、`REQUEST_TIMEOUT`、`INTERNAL_ERROR`。运行时级结果（拒绝、失败、取消、未知、未找到、权限不足、存储故障）仍以 `ok=true` 的固定结果视图返回，与协议错误明确区分。

### 响应字段、状态与证据

成功响应信封固定 8 字段：`version`、`ok`、`message_id`、`method`、`operation`、`tool_call_id`、`result`、`error`（成功时 `error=null`，失败时 `ok=false, result=null, error={code,message}`）。`list_tools` 的 `result` 为运行时目录列表（按 `tool_id` 排序、仅当前宿主授权可见的工具）；任务方法（`submit_task`/`query_task`/`cancel_task`）的 `result` 为任务视图：

| 字段 | 说明 |
| --- | --- |
| `operation` / `tool_call_id` | 本次身份字段回显 |
| `tool_id` | 已知/已授权时的工具标识；`denied`/`not_found`/`tool_not_found`/`tool_unavailable`/`storage_error` 时为 `null`，避免未授权探测 |
| `state` | `queued` / `running` / `terminal` / `rejected` / `denied` / `not_found` / `tool_not_found` / `tool_unavailable` / `unknown` / `storage_error` |
| `status` / `code` / `message` | 复用既有异步/运行时/工具稳定状态与固定文案 |
| `accepted` | 管理器是否接受了该任务；当前进程内记录为 `true`，拒绝/拒绝访问/未找到/持久摘要回退为 `false` |
| `duplicate` | 同进程重复提交命中 |
| `cancel_requested` | 是否已请求取消（取消是非阻塞派发；运行中任务需继续查询到终态） |
| `result_available` | 当前视图是否携带可用结果正文 |
| `receipt` | 当前进程任务的脱敏回执视图 `{status, code, message, result}` 或 `null`；不含内部 `request_id`；持久摘要/Unknown/拒绝/未找到时为 `null` |
| `reclaimed` | 管理器终态重数据是否已回收 |
| `evidence` | 证据来源：`process` / `persistent` / `persistent_unknown` / `none` |

- `evidence="process"`：结果来自**当前进程** `AsyncTaskManager` 的任务记录（`accepted=true`，含 queued/running/terminal/unknown/reclaimed）；`receipt` 可含本次进程完整结果（成功且未回收时可含 `result`），`result_available` 与之对应。重启后同进程显式重复提交产生的任务记录也算进程证据，其 `receipt.status="terminal_summary"` 表示底层证据来自持久摘要。
- `evidence="persistent"`：当前进程没有该任务记录，但共享原 SQLite 中存在**可信终态**行（仅原始 `Authorization` 回退模式）；只返回 `state="terminal"`、原 `status`/`code`/固定文案、`result_available=false`、`receipt=null`，绝不返回结果正文。
- `evidence="persistent_unknown"`：当前进程没有任务记录，共享 SQLite 中存在 `claimed` 未结算行；返回 `state="unknown"`、`code="OUTCOME_UNKNOWN"`、`receipt=null`、`result_available=false`。不会自动接管、重放或补写终态。
- `evidence="none"`：无当前可访问证据（`not_found`、`denied`、提交拒绝、`storage_error` 等）；不泄露其他作用域/授权/进程是否存在记录。
- 常见结果：成功 `terminal/ok/OK`；业务失败 `terminal/failed/TOOL_FAILED`；取消 `terminal/cancelled/CANCELLED` 或插件停止 `PLUGIN_STOPPED`；超时 `terminal/timeout/TIMEOUT`；结果不明 `terminal/unknown/OUTCOME_UNKNOWN` 或持久 `unknown/OUTCOME_UNKNOWN`；参数错误/工具不可用/权限拒绝/队列满/冲突等 `rejected/<原 code>`（`INVALID_ARGUMENTS`、`TOOL_NOT_FOUND`、`TOOL_UNAVAILABLE`、`PERMISSION_DENIED`、`REQUEST_CONFLICT`、`QUEUE_FULL`、`CAPACITY_EXCEEDED`、`SHUTTING_DOWN`）；查询/取消的授权拒绝 `denied/PERMISSION_DENIED`；未找到 `not_found/REQUEST_NOT_FOUND`；存储故障 `storage_error/STORAGE_UNAVAILABLE` 或 `STORE_UNTRUSTED`。`cancel_task` 对排队任务可立即 `terminal/cancelled/CANCELLED`，对运行中任务返回 `running` + `cancel_requested=true`（或竞态下已终态），随后 `query_task` 得到最终取消/失败/未知结果；取消/超时/失败/Unknown 回执均不保证无副作用。

### 本地 IPC 帧协议与资源边界

- 仅使用 `AF_UNIX/SOCK_STREAM` 私有本地 Unix domain socket；不使用 TCP、UDP、公网或任何网络地址；每个连接一次只处理一个请求-响应对（当前不支持单连接流水线并发；并发通过多连接与固定数量连接线程，受 `max_connections` 限制）。
- 帧格式：4 字节无符号大端长度前缀 + 严格 UTF-8 JSON body。空 body/长度 0/截断/EOF 为 `FRAME_INVALID` 或 `CONNECTION_CLOSED`；长度超过 `max_frame_bytes` 为 `FRAME_TOO_LARGE`（不读取剩余 body，回错误后关闭连接）；请求/响应 JSON 都受 `max_frame_bytes` 与 `max_depth` 约束，重复键、`NaN`/`Infinity`、非法 UTF-8、超深嵌套分别返回稳定错误码，不回显 raw body。
- 所有发送/读取在独立总期限内用非阻塞式分片超时控制：慢客户端/半帧/半头，或连接在等待下一帧头期间空闲超过 `frame_timeout_s`，到总期限返回 `FRAME_TIMEOUT` 并关闭连接（连接线程停止事件每 50ms 检查，`stop()` 期间可在期限内退出）；客户端不读取响应时服务端发送循环按 `io_timeout_s` 与停止事件分片，不会无限阻塞或无限缓冲；服务端响应编码先按 `max_frame_bytes` 截断检查，超限只发送有界 `RESPONSE_TOO_LARGE`（保留可关联 `message_id` 等安全字段），不会输出超大帧。JSON 请求解码错误（畸形/重复键/非有限数/超深/非法编码）在帧边界完整吃入后回错误并允许同连接继续下一帧；帧长度/超时/截断错误关闭连接。空闲超时是刻意保留的有界保护，不通过延长默认超时或静默重试规避。
- 服务端监听线程与连接线程有界且可停止；`max_connections` 达到上限的新连接收到 `SERVER_BUSY` 错误后关闭（不创建新连接线程）；`stop()` 关闭 listener/活动连接并等待接受线程与连接线程，不产生孤儿线程或 socket 文件；重复 `stop` 返回清理结果。
- socket 路径规则与私有端点：总路径字节数上限 100，超长路径在任何 `LocalCoreService`/`JsonFrameClient`/绑定/连接操作前明确拒绝（`ValueError`），**不存在 chdir、相对路径回退或任何全局 cwd 变更**。父目录必须已存在、属当前用户且不得 group/other 可写；服务端 socket 文件 chmod 0600。宿主/测试/示例应在受控短路径位置创建独占 0700 目录；本仓测试与示例统一在 `spikes/tools-runtime/` 下创建独占 0700 短路径临时目录并仅清理自建目录，因此在很长的 `TMPDIR` 下也能运行。绑定记录 socket 的 `(dev, ino, S_IFSOCK)` 身份；清理只核对并删除仍为该身份的自建 socket，不删除被替换的普通文件、符号链接或其他 socket。`start()` 或连接线程 `thread.start()` 失败会回滚 listener/连接/登记/自建 socket，`stop()` 不 join 未启动线程。
- 连接绑定代际：每个已接受连接在 accept 时捕获当前绑定代际与连接事件；`set_host_binding` 在同一宿主锁内递增代际并设置所有既有连接事件。旧连接立即失效：其阻塞中的半帧/空闲读在 50ms 轮询分片内唤醒并收到 `STALE_CONNECTION` 错误后关闭；已完整到达但尚未派发的帧同样被拒绝为 `STALE_CONNECTION`，绝不按新绑定解析/执行。已经捕获旧绑定快照并开始派发的已受理调用继续按旧快照完成（若旧授权已撤销/过期由管理器鉴权拒绝），其响应后旧连接仍失效；随后新建的连接使用新绑定/新作用域/新授权。旧客户端无法借切换获得新权限。
- 禁止 TCP loopback 端口、文件系统之外的入口或未授权 socket；服务不读取文件内容、不导入请求指定模块、不执行命令；它只把受信工具调用转交给既有运行时/管理器。

### 授权撤销/过期、重连、丢回包与跨重启边界

- **连接/消息 ID 与身份分离**：客户端每次显式请求生成新的 `message_id`；`SyntheticCore`/`JsonFrameClient` 在连接断开、超时或收到错关联/畸形响应时关闭当前连接并抛错，**绝不自动重发**。`reconnect()`/`connect()` 只建立新连接；调用方必须用原 `(operation, tool_call_id)` 显式执行 `query_task`，服务端 `query_task` 只读、不提交/不重派任务。测试包含真实 Unix socket 原始帧发送后立即关闭模拟丢失回包，并通过新连接按原身份查询：合成计数保持恰一次。
- **受管 `TaskAuthorization`**：任务绑定到管理器签发的特定 `grant_id` 与权限快照；撤销/过期由既有管理器在同一锁内取消排队/运行任务、拒绝后续提交与访问，立即取消运行中进程后端任务；`list_tools` 返回空目录；同一作用域换另一个 grant、换原始 `Authorization`、换连接或换 `message_id` 都不能读取/取消/执行原任务（查询/取消返回 `denied/PERMISSION_DENIED`、`receipt=null`、`evidence=none`）。`TaskAuthorization` 查询永不回退到 SQLite，不使用旧回执缓存绕过授权；服务端不缓存响应，换连接使用当前宿主绑定重新鉴权。**跨重启**：任务记录、grant 撤销/到期状态只在管理器内存；新进程/新管理器无法验证旧 grant，新 grant 查询旧身份返回 `not_found/REQUEST_NOT_FOUND`、`receipt=null`、`evidence=none`（即使 SQLite 存在同内部 ID 行也绝不读取摘要），旧授权对象/旧任务不会恢复，也不会自动重派。阶段八起受管任务在原子认领时持久写入 `ownership='managed'`：即使重启后绑定原始 `Authorization` 或同名新 grant，旧受管行的查询/取消也返回 `not_found`/`none`，原始授权提交同身份（相同或错误工具/参数）被预检统一拒绝为 `rejected/PERMISSION_DENIED` 且零执行，新 grant 提交碰撞由原子 claim 返回 `REQUEST_CONFLICT` 且不带旧摘要/Unknown；旧 v1/ownership=NULL 行失败闭合 `STORE_UNTRUSTED`。
- **原始 `Authorization` 模式与 SQLite 持久证据（阶段八更新）**：`CoreHostBinding` 也可绑定非受管的 `Authorization`（兼容既有运行时的权限快照语义，无独立撤销/到期对象；宿主切换绑定即令旧连接失效并按新权限建立后续连接）。`Authorization` 只有权限集合、没有授权对象身份：任意具备任务所需权限的原始 `Authorization` 按既有权限语义可访问未受管的原始任务；需要按授权对象隔离与撤销/到期时应使用 `TaskAuthorization`。当前进程任务查询返回完整进程回执/结果与 `evidence="process"`；重启后新进程/新管理器对同一作用域与身份执行只读 `query_task` 时仅对 `ownership='unmanaged'` 的 SQLite 行保持旧语义：`terminal` 行返回无正文摘要（`evidence="persistent"`、`receipt=null`、`result_available=false`），`claimed` 未结算行返回 Unknown（`evidence="persistent_unknown"`），无行返回 `not_found`/`none`，损坏/不可用存储返回 `storage_error`/`none`；绝不调用 handler、绝不写入伪终态、绝不把摘要变成完整结果。**受管行跨重启保护**：`ownership='managed'` 行在原子认领时持久受保护，新进程/新管理器即使作用域相同、使用原始 `Authorization` 或同名新 grant，`query_task`/`cancel_task` 也只返回 `not_found/REQUEST_NOT_FOUND`、`evidence="none"`、`receipt=null`、`tool_id=null`、`result_available=false`；原始授权提交相同/错误工具或参数在只读预检阶段统一 `rejected/PERMISSION_DENIED`（`accepted=false`、`evidence="none"`、`receipt=null`），不泄露旧工具/指纹/终态/是否匹配参数且零执行；新 grant 查询/取消本管理器无记录返回 `not_found`，提交碰撞 managed 行进入运行时原子 claim 后返回冲突 `REQUEST_CONFLICT`（不带旧摘要/Unknown/结果、零执行）；直接 `runtime.query_receipt`/`invoke` 对 managed 行分别返回 `not_found`/`REQUEST_CONFLICT`。**提交前只读预检（仅原始 `Authorization`）**：在交给管理器发起任务前，先由 `SqliteStore.lookup_invocation` 只读检查该身份已有行的 `ownership`：`managed` 直接拒绝 `PERMISSION_DENIED`、legacy/`ownership=NULL` 返回 `storage_error/STORE_UNTRUSTED`（均在验证/比较参数前，失败闭合且零执行），仅对无行或 `unmanaged` 行继续由运行时只读校验当前权限、工具可用性、参数并计算规范化参数指纹，再比较 `tool_id/fingerprint`；若已有 unmanaged 行但工具或指纹不匹配，立即返回 `rejected/REQUEST_CONFLICT`，不占用管理器任务记录、不更新 `_tool_ids`、不调用 handler，因此原调用的 `evidence="persistent"`/`"persistent_unknown"`、正确 `tool_id` 与旧可信摘要/Unknown 始终可查询，先错参/错工具再正确重试不会被毒化；权限/参数/插件/存储错误按各自稳定拒绝/`storage_error` 返回且零执行。预检严格匹配后才调用管理器，运行时 SQLite 原子 `claim` 仍是最终并发保底。**本管理器已有记录优先**：若当前管理器已拥有该 `request_id` 的任务记录（尤其受管任务），不得先做 SQLite 指纹预检，直接按管理器原有授权/幂等/冲突检查处理，避免预检越权；因此同作用域受管任务完成后切换为原始 `Authorization`，相同参数、不同参数、相同工具、不同工具的所有提交仍统一返回 `rejected/PERMISSION_DENIED`（不泄露参数匹配），查询/取消返回 `denied/PERMISSION_DENIED` 且无回执；即使 SQLite 随后损坏/不可用，也不会用存储错误掩盖管理器已确认的进程任务，切回原有效受管授权仍可查询/重复命中该任务且不重放 handler。显式同身份同参数再次 `submit_task` 仅对未受管任务复用 SQLite 幂等/终态摘要（`terminal_summary`，无正文、不执行 handler）；同身份同参数不同 `message_id` 仍返回同一任务/摘要。`TaskAuthorization` 路径跳过该 SQLite 预检，查询/等待/取消永不回退 SQLite；提交受管任务碰撞已有 managed/legacy/unmanaged 行只由 SQLite 原子 claim 返回受保护/legacy/冲突结果，不接管旧摘要/Unknown、不重放。**跨重启边界与宿主作用域**：SQLite schema v2 保存 `request_id/tool_id/fingerprint/phase/outcome_code/ownership`，**不保存授权对象、grant_id、权限绑定、原始参数或结果正文**；`ownership` 只是最小归属隔离标记，不是持久授权凭据，重启后旧授权对象、撤销/到期状态、任务记录与队列仍全部消失且不恢复/重授 grant。旧 v1 库只读查询返回 `STORE_UNTRUSTED` 不改库；写入时无损添加 `ownership` 列并保留旧行 NULL（不伪造归属），legacy 行继续失败闭合且不重放。`scope_id` 仍是宿主选择的信任/路由命名空间；新受管行已由持久 ownership 标记在相同/不同作用域和重启后保护，宿主仍应为不同信任域分配独立且不重用的 `scope_id` 作为纵深隔离，并避免将 legacy v1/NULL 行或旧备份跨域恢复。任务结果正文从不落 SQLite；T 不建立第二套幂等表或第二套结果存储。
- **取消竞态与超时/失败/Unknown**：`cancel_task` 复用管理器非阻塞取消；取消与任务完成竞态时以管理器最终终态为准，可能已成功/已失败/已取消；超时、取消、进程强杀、崩溃、缺失/畸形回包都保留明确错误/Unknown，不自动重放、不保证无副作用；业务对账与是否使用新身份重试由 A/上游决定。
- 兼容性：运行时与 JSON v1、Manifest、异步管理、SQLite、进程后端均保持原接口/行为（阶段八 SQLite schema 升级到 v2 并新增 `ownership` 最小归属列，v1 旧库写路径无损迁移、旧行保持 NULL 且失败闭合；`SqliteStore.lookup_invocation` 只读投影新增 `ownership`，managed/legacy 行不再返回 `tool_id/fingerprint/phase/outcome_code`，`lookup_tool_id` 仅对 unmanaged 行返回工具 ID）；`CoreToolContract` 宿主侧只读辅助 `AsyncTaskManager.task_authorization_valid`/`task_tool_id` 保持；HTTP/网络协议、正式 Core/DSH 集成、跨机器认证、多租户或远端多进程环境不在本阶段范围内。

### 运行与验证

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -W error::ResourceWarning spikes/tools-runtime/core_example.py
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s spikes/tools-runtime/tests -v
```

`core_example.py` 实际创建 T 服务主进程与合成 Core 子进程，在 `spikes/tools-runtime/` 下独占 0700 短路径临时目录中通过 Unix socket 完成列目录、异步派发/查询、取消忽略 SIGTERM 的进程后端子任务、断开重连后按原身份重查、丢弃一次提交回包后的只读重查，并打印 PID 回收、服务/管理器/执行器关闭结果；不依赖 `TMPDIR` 长度、不改 cwd。`tests/test_core_contract.py` 覆盖身份映射、作用域隔离、伪造字段、异常帧/超长/慢半帧/连接上限/响应上限、真实跨进程 IPC 与进程后端、多连接同键争用、丢失回包不重放、SQLite 重启摘要/Unknown/错参错工具预检后仍可查询且正确重试不重放、存储故障（查询与提交）、受管授权撤销/到期/换授权/换连接隔离与重启不读取 SQLite、本管理器已有受管任务时原始授权相同/不同参数/工具均拒绝且 SQLite 损坏不掩盖已确认进程任务、重启后原始授权边界、Manifest 工具复用同一契约、绑定切换使既有连接/半帧收到 `STALE_CONNECTION` 且新连接正常、超长/共享父目录拒绝、socket 替换保护/身份核对/启动与 thread.start 失败回滚、客户端严格响应信封/关联/结果结构（含状态等字段为数组/对象不逃逸 `TypeError`）与无关联错误处理、不自动重试及超时不重发。

## 稳定性/故障验收 CLI（P4）

`stability_acceptance.py` 是可供用户重复运行的本地合成稳定性/故障验收工具，**默认不进入快速 unittest 发现**（不放在 `tests/` 下，也未被 unittest 测试用例调用）。它不访问网络、真实桌面或私有数据，只创建自建 0700 短路径临时目录（位于 `spikes/tools-runtime/` 下，退出自动删除）、本地 Unix socket、临时 SQLite 文件与自建合成子进程；证据 JSON 通过外部 `--output` 路径输出，不要提交到仓库。

### 命令与参数

```bash
# 短时快速冒烟（负载循环 12s + 约 2s 显式空闲超时验证）
PYTHONDONTWRITEBYTECODE=1 python3 -W error::ResourceWarning \
  spikes/tools-runtime/stability_acceptance.py \
  --duration 12 --sample-interval 1 --output /tmp/tools-runtime-soak-smoke.json

# 空闲间隔回归冒烟：各周期批次间隔 >2s，验证每批当轮连接不会复用已空闲超时的 socket
PYTHONDONTWRITEBYTECODE=1 python3 -W error::ResourceWarning \
  spikes/tools-runtime/stability_acceptance.py \
  --duration 10 --sample-interval 1 --auth-interval 3 --queue-interval 4 \
  --sqlite-interval 3 --process-interval 4 \
  --output /tmp/tools-runtime-soak-idle-gap.json

# 阶段九同负载四组短时对照（governed/legacy/collector-only/runtime-only）
for PROFILE in governed legacy collector-only runtime-only; do
  PYTHONDONTWRITEBYTECODE=1 python3 -W error::ResourceWarning \
    spikes/tools-runtime/stability_acceptance.py --duration 30 \
    --sample-interval 3 --retention-profile "$PROFILE" \
    --output "/tmp/tools-runtime-retention-${PROFILE}.json" || exit 1
done

# 完整 30 分钟（1800s）真实时长验收：本轮未运行，待本地 Codex 独立验收执行
PYTHONDONTWRITEBYTECODE=1 python3 -W error::ResourceWarning \
  spikes/tools-runtime/stability_acceptance.py \
  --duration 1800 --output /tmp/tools-runtime-soak-1800.json
```

- `--duration`：真实单调时长秒数（默认 `1800`），使用 `time.monotonic()` 计时并按实际挂钟记录起止；不做时间加速、不以空 sleep 代替工作负载，循环持续执行各类负载直到达到请求时长；循环结束后额外执行一次显式空闲超时/只读重查验证（约 `frame_timeout_s + 0.05s`，默认约 2.05s），证据同时记录总实际时长 `monotonic_elapsed_s`、工作负载循环时长 `workload_loop_elapsed_s` 与额外验证时长 `idle_scenario_extra_s`，以及循环次数与各类负载首末相对时间。
- `--output`（必填）：仓库外证据 JSON 路径；原子写入（同目录临时文件 + `os.replace`）；若路径在本次私有临时工作目录内会拒绝执行。退出不会删除用户指定的 `--output` 文件。
- `--sample-interval`（默认 5s，最小 0.1s）、`--cycle-interval`（默认 0.5s）、`--auth-interval`（默认 1s）、`--queue-interval`（默认 3s）、`--sqlite-interval`（默认 1s）、`--process-interval`（默认 3s）控制周期性负载与采样节奏。
- `--retention-profile {governed,legacy,collector-only,runtime-only}`（默认 `governed`）：由两个独立开关组成——运行时治理开启时启用 `max_full_receipts=64/seal_compacted_requests=True`、SQLite 运行时 `evict_durable_requests=True`、管理器 `seal_terminal_tasks/compact_retired_grants=True` 与 `max_retired_grants=2048`/`max_tracked_tasks`（阶段十默认 governed/runtime-only：main 512、auth 128、sqlite 128，冷层保留窗口 64/32/32）、共享 `SqliteHistoryStore` 冷层（页大小 4096、`max_bytes=32MiB`、`max_pages=8192`、日志预留 8 页、插入余量 2 页）、SQLite 服务存储容量（页大小 4096、`max_bytes=8MiB`、`max_pages=2048`、日志预留 8 页、插入余量 2 页）、路由缓存上限 128；采集紧凑开启时启用 `bytearray` 执行账本与槽位子进程记录。`governed`=开/开，`legacy`=关/关（旧采集结构 + `max_terminal_history` 原有行为），`collector-only`=关/开，`runtime-only`=开/关；四组使用完全相同的真实时长负载、采样、工作负载计数、副作用/故障/进程/清理断言与证据结构，便于独立对照采集与运行时成本。证据 `retention_limits`/`retention` 同时记录两个开关的准确布尔值与 `collector.profile`。
- 退出码：`0` 仅当所有断言/时长/负载贯穿/副作用次数/预期故障/清理检查通过且无异常；任何断言失败、异常或提前结束返回非零，并仍尽量写入带失败阶段、类型、消息与已收集证据的 JSON；参数错误由 argparse 返回非零。

### 真实本地路径与负载

CLI 启动三个 `LocalCoreService`（`soak-main`、`soak-auth`、`soak-sql`）绑定同一 `ToolRuntime`/`AsyncTaskManager` 组合（SQLite 服务单独临时库与 `ProcessExecutor` 主进程工具），由 `SyntheticCore`、原始 Unix socket 帧与真实子进程共同执行：

- **多连接同键竞争**：两个独立 `SyntheticCore` 连接经 barrier 同时提交同一 `(operation, tool_call_id, tool, arguments)`，断言两提交均被接受、handler 实际执行恰一次、迟到不同参数提交被拒绝 `REQUEST_CONFLICT` 且零执行。
- **断线/丢回包重查**：原始 socket 发送 `submit_task` 帧后立即关闭不读回包；用新连接仅进行只读 `query_task` 重查（绝不重投），断言最终 `terminal/OK`、结果一致、重复查询同摘要且实际执行仍恰一次。
- **授权撤销/到期与绑定切换**：通过 `TaskAuthorization` 提交阻塞处理器，撤销或推进管理器受控时钟到期后，验证同授权及切换原始 `Authorization` 的新连接查询/取消均 `denied/PERMISSION_DENIED`、无回执/工具/状态泄漏、handler 被取消且恰执行一次；授权撤销/到期与拒绝计数单独记录。
- **队列积压/容量**：填满 `max_concurrency=2` 与 `max_queue_size=4` 后第 7 个提交断言 `rejected/QUEUE_FULL`、查询 `not_found`；先取消排队项再取消运行项，断言仅运行中 2 个 handler 实际执行、排队/溢出项零执行、取消终态齐全、队列/槽回收。
- **SQLite 临时故障与恢复**：独立临时库先创建未受管基线行；持有一个本地连接 `BEGIN EXCLUSIVE` 锁住写/读时通过 Core 提交新请求与查询旧基线，断言 `storage_error/STORAGE_UNAVAILABLE`、零执行且不误判成功；释放锁后用同一身份重试成功执行恰一次，查询基线得到未受管 `evidence="persistent"` 无正文摘要，验证临时故障恢复且不重放。
- **进程启停/取消/异常**：主服务进程工具由宿主绑定处理器在参数校验后注入固定私有 trace 文件（schema 仅暴露 `mode/value`）。每周期执行正常进程成功、忽略 SIGTERM 进程取消（等 trace 就绪后取消，断言 SIGKILL/`force_kills`、PID 回收、无额外行）、崩溃进程 `terminal/unknown/OUTCOME_UNKNOWN` 及重复提交不重放、失败进程 `terminal/TOOL_FAILED` 且不泄漏原始异常详情；等待较慢子进程 trace 就绪期间通过同批连接只读进度查询保持活跃，验证批内连续复用且不因空窗被服务端空闲超时误伤。每个直接子进程在确认退出时立即逐一记录回收证据（`trace_index/pid/mode/reaped_at_rel_s/reaped_at_utc`）并校验 executor `started/exited`；结束时仅对**未确认回收**的自建子进程做 `os.kill(pid, 0)` 检查，不再探测已确认回收的历史 PID，避免 30 分钟运行中 PID 复用造成假阳性，且不降低逐一核验标准。
- **异常协议帧与同连接复用**：每循环向真实主服务发送畸形 JSON 帧，断言服务返回 `MALFORMED_JSON` 后在同一连接继续发送 `list_tools` 正常请求并得到成功响应，证明同连接复用与服务可用性。
- **显式空闲超时与只读重查**：每个独立工作批次使用当轮创建的连接并在批次结束关闭（不复用跨批次可能长时间闲置的 socket），批内连续多次请求验证复用；循环结束后在主服务（默认 `frame_timeout_s=2.0`）上保持同一连接真实空闲超过 2 秒，断言服务端在受控有界时间内发送无关联 `FRAME_TIMEOUT` 并关闭连接（旧连接后续读取为 `CONNECTION_CLOSED`/已关闭），绝不盲目重派；随后显式新建连接按原身份只读 `query_task` 两次，断言返回同一终态回执且 handler 实际执行仍恰一次，并在证据 `workloads.idle_timeout_requery` 记录配置超时、实际空闲/观察时长、错误码、重查消息 ID 与执行次数。

### 指标、证据与判定

- **自观测指标**：仅观测本进程与自建子进程，不扫描其他桌面/私有进程。macOS 通过 `libproc.proc_pidinfo(PROC_PIDTASKINFO=4)` 读取当前 RSS 与线程数（结构含 `pti_policy` 字段，96 字节）；峰值 RSS 用 `resource.getrusage(RUSAGE_SELF).ru_maxrss`；CPU 用 `resource.getrusage(RUSAGE_SELF)` user/sys 秒；线程同时记录 OS 线程数与 `threading.active_count()`；FD 用 `os.listdir('/dev/fd')`（扣除枚举目录 FD）；子进程用 `ProcessExecutorStats.live_children` 与每个直接子进程退出后的即时逐一 `os.kill(pid, 0)` 回收确认（结束时只探测未确认项）；连接数取自三个自建服务当前 `_conns`；队列/活动槽/授权/任务数取自三个管理器 `stats()`，并纳入阶段九 `sealed_tasks/retired_grants/runtime_*`（含 `runtime_retention_candidates/peak/pruned`）与三个服务 `route_cache_*`；调用与预期故障计数来自验收记录器（紧凑账本或 legacy 字典/集合）；待处理临时事件数也纳入样本（`pending_events`），每轮结束释放事件并断言最终为 0。记录每样本快照及首末/峰值、CPU 差值、观测到的队列/运行/子进程/连接/授权/事件/墓碑/候选/路由峰值。
- **实测内容记录**：证据 JSON 包含 `schema_version`、`tool`、`status`、`started_at_utc`/`finished_at_utc`、`environment`（平台、系统/架构、Python 版本/实现、可执行路径、PID、CPU 数、可得的 Git SHA、指标来源说明与隔离声明）、`parameters`（含 `retention_profile/retention_limits` 两开关与上限）、`timing`（monotonic/wall 起止、时长、请求覆盖标志）、`workloads`（每类工作负载次数、实际/期望执行次数、预期故障计数、进程 trace 模式期望/实际、逐子进程回收证据 `process_children` 与汇总、`pending_events_end`、首末相对时间、观测峰值、重复执行检查含 `actual_expected_match/unexpected/missing` 与异常）、`metrics`（全部样本、首末/`sampled_peaks`/合并观测峰值 `peaks`/退出后指标）、`reclamation`（各管理器 `reclaim` 回执）、`retention`（profile、`runtime_governance_enabled`、`collector_compact_enabled`、采集账本/子进程结构统计、三个管理器最终治理统计与路由缓存统计）、`cleanup`（服务/管理器/执行器关闭回执、socket 删除、临时目录删除、剩余线程、FD 基线/最终值、已确认/未确认子进程与残留 PID、清理错误）与 `judgment`（通过检查计数、失败检查、失败详情、异常、判定依据）。预期故障与真实异常/失败分开记录，状态、首末端、峰值、受控异常与真实错误均可直接检索。
- **预期故障与异常分离**：上述可预期拒绝/故障（冲突、队列满、畸形帧、撤销/到期拒绝、SQLite 锁不可用、进程取消/崩溃/失败、丢回包、显式空闲帧超时）计入 `expected_faults` 并逐项断言；未预期异常/断言失败进入 `failure`/`anomalies` 并使状态失败、退出码非零。成功/拒绝/预期故障、实际副作用次数（每种 handler 与每个唯一身份恰一次；未执行身份为零）均有断言，不只记录指标。
- **退出清理检查**：要求三个服务 `CLOSED`（`active_connections=0`、`lingering_threads=0`）、三个管理器 `SHUTDOWN_COMPLETE`（`unfinished_tasks=0`、`lingering_workers=0`）、执行器 `CLOSED`（`active=0`、`live_children=0` 且 `started/exited` 等于逐项登记的进程总数）、逐子进程回收证据完整、socket 文件移除、自建临时目录移除、仅对未确认回收子进程探测无残留、无残留新线程、FD 数确定性回到启动基线（本轮四 profile 双版本实测 baseline=final=3）、冷层统计保存后显式 close 再删目录、无清理错误；任一失败非零退出并留证。
- **长测内存/身份记录说明（阶段九更新）**：临时事件字典每轮结束即释放（不随运行时长累计 Event）。默认 `governed` profile 下，采集侧用稠密 `bytearray` 账本与 `_ProcessChild` 槽位，不再为每个唯一执行值/子进程长期保留元组集合与字典对象；运行时用 `max_full_receipts` 限制完整回执并用同步/有界候选集合，把已压缩记录降为 `_SealedRequest` 槽位（32 字节紧凑指纹），只在未受管缓存与 SQLite 工具/完整指纹/阶段/结果精确一致时驱逐内存条目（managed/Unknown/写失败/异常/差异保守留槽位）；管理器把已回收终态任务降为 `_SealedTask` 槽位（紧凑指纹并可共享运行时字节）、把失效授权降为 `_RetiredGrant` 槽位并可选按 `max_retired_grants` 淘汰最旧失效墓碑；Core 路由缓存按 LRU 上限淘汰。严格副作用/身份核验仍保留每个唯一值的密集计数位与每个子进程的逐一回收证据（最终证据仍需完整 `process_children` 与全部采样），管理器/运行时槽位墓碑与 SQLite 行仍按唯一身份数量线性增长（不是恒定内存）；`max_tracked_tasks/max_retired_grants` 提供容量保护并在超限时显式失败/淘汰最旧失效授权。`legacy` profile 用于同负载复现阶段八前旧增长形态；`collector-only`/`runtime-only` 分别只打开两个独立开关，便于在相同负载下分别观察采集侧与运行时侧的结构/资源变化；四组证据开关与实际启用的选项一致。CLI 不删除任何真实执行/回收/防重放证据来放宽断言，也不宣称恒定 RSS；1800 秒完整曲线本轮未运行、本文不写未实测结论，按本地 Codex 独立验收流程另行执行；本交付只做 30 秒同参数四组短时对照（见上文阶段九与验证范围）。
- **环境限制**：macOS 指标依赖 `proc_pidinfo` 与 `/dev/fd`；其他平台回退为 `ru_maxrss` 峰值与 `None` 等不可用值并在证据 `metrics_source` 如实标注，未在其他平台验证。CLI 只观测本进程/本次自建进程，不提供整机资源监控、内核级 FD/CPU 统计或网络指标。证据 JSON 含本机路径/平台等信息，只写用户指定外部路径，不应提交到仓库。
- **验证范围**：阶段九交付时已用 Python 3.12/3.15 的 `-W error::ResourceWarning` 跑通 150 项 unittest、7 个示例、双版本短时稳定性/故障冒烟及 30/12 秒四组对照；阶段十返修完成后双版本复验全测 177 项、7 示例、专项 311 项（双版本均 311 项通过，多次复验约 1 秒）、12 秒四组 `governed`/`legacy`/`collector-only`/`runtime-only` 对照与空闲间隔冒烟全部通过（详见阶段十验证记录）；完整 1800 秒长测本轮未运行，不声称已跑满 1800 秒或验证 1800 秒长期内存曲线；按本地 Codex 独立验收流程另行执行。

## 超时、取消与可信假设

默认超时、调用覆盖 `timeout_s` 与 `cleanup_grace_s` 统一要求为正值、有限且不超过 `threading.TIMEOUT_MAX`。非法默认超时使声明返回 `INVALID_DECLARATION`，非法调用覆盖返回 `INVALID_REQUEST`，非法 `cleanup_grace_s` 在构造运行时抛出 `ValueError`；这些校验都在请求认领/记录创建前完成，等待时长在进入 `Condition.wait` 前也会截断到该安全上限。截止时间在认领请求时确定；worker 在锁内检查启动前是否已到截止时间（已到则不调用处理函数），并在锁内记录完成时再次检查。即使 worker 先于调用线程拿到锁，过了 deadline 的启动或完成也只会得到 `TIMEOUT`，不会返回 `OK`。

处理函数在后台守护线程执行。超时、上游 `CancellationToken.cancel()` 或插件停用/卸载会设置取消原因并触发发给处理函数的令牌。处理函数可通过 `is_cancelled`、`wait(timeout)`、`raise_if_cancelled()`（抛出 `ToolCancelled`）协作退出，并在 `finally` 中清理。运行时会等待处理函数结束至多 `cleanup_grace_s`，然后写入终态回执/持久终态并移除活动记录；所有等待者都会在占位完成、终态写入失败或存储错误后退出。

取消边界：只有处理函数协作检查令牌才能保证及时清理和停止。超时/取消回执不保证已发生的副作用被回滚；若默认进程内处理函数忽略令牌，运行时无法强制终止 Python 线程，回执可能在处理函数仍运行时返回，之后仍可能发生迟到副作用。可选的 P2 进程后端仅对受信本地插件使用独立子进程，可在取消/超时/停用/关闭时按 SIGTERM→限时升级 SIGKILL 强制终止并 `wait` 回收直接子进程，但同样不回滚已发生副作用、不保证后代进程被清理，且不是安全沙箱。生命周期停用/卸载会先拒绝新调用，向在途调用发送 `PLUGIN_STOPPED` 取消，等待在途回执落定后再执行钩子。插件、钩子和数据库写入方均为本机可信代码，不提供沙箱、权限隔离、资源配额或恶意代码防护；声明校验、异常捕获和存储校验用于保持接口一致与回执安全，不是安全边界。

## 限制与未验证项

- 已在本机 Python 3.12 与 3.15 验证（阶段十五完成后最终 260 项 unittest（含阶段十五 16 项公平门/证据/取消关闭/池/异常/CLI 回归，阶段十四独立验收阻断返修后为 244 项；含 10 项域校验缓存/失败闭合/原位换库/同进程写串行化/诊断边界、7 项稳定性留存/锁释放/null receipt 严格诊断/spool 完整性、2 项诊断 CLI 冒烟）、7 个示例、专项 `retention_tier_acceptance.py` 311 项、专项 `reliable_history_acceptance.py` 67 项本机多进程/小配额/迁移竞态/在途维护与封存/双库中间窗口合成崩溃回归（含旧 18 页/64 竞争者等额度验收）、专项 `reconcile_acceptance.py` 34 项双库对账真实子进程/忙/并发/修复中断/旧库/配额/隐私回归、阶段十三 `domain_binding_acceptance.py` 82 项持久域两阶段中断恢复/重启/多进程/迁移/替换拒绝零副作用/目标承诺/hook 窗口/写锁内校验回归、性能专项 `reliable_history_perf.py`、阶段十四 `dual_store_perf_diagnostics.py` 双版本同接口/长期/采集器与运行时归因诊断、稳定性流式样本/证据与短时 `stability_acceptance.py` 四 profile 冒烟（确定性 close、`sqlite_host_store_closed`、`sampling_storage`、`lock_release_ok`、null receipt 严格诊断与 spool 完整性、ResourceWarning 严格零告警），以及 governed 合成故障恢复压力/同负载反复复跑（见阶段十四独立验收阻断返修节），均带 `-W error::ResourceWarning`；阶段十/十一/十二历史结果为 177/193/209 项与 311 项旧冷层检查）；完整 1800 秒长测本轮未运行，不声称已跑满 1800 秒或验证 1800 秒长期内存/磁盘曲线；按本地 Codex 独立验收流程另行执行。冷层与可靠历史路径仅验证本机 POSIX/macOS 本地文件系统、受控小配额/故障注入、真实本机多进程与合成 `os._exit` 崩溃点，未验证其他 Python 版本、其他平台、网络文件系统或跨主机的 SQLite 锁/`flock` 行为；未做真实磁盘满/掉电/断电恢复、真实生产级长期高负载压测和不可信插件隔离验证。可靠终态采用同 payload 长度固定占用 `terminal_padding` 避免 WITHOUT ROWID 收缩页布局/再平衡申请新页，但保留预留足迹（`VACUUM` 保留行摘要而不缩行回收，靠显式扩容恢复容量；真实磁盘满/IO/日志失败仍会回滚保留 `claimed` Unknown，原 `SqliteStore` 双库终态仍可能失败，运行时保守返回 `TERMINAL_WRITE_FAILED` 并保留两库 Unknown）；双 SQLite 文件无法跨库原子提交，已知崩溃窗口保守 Unknown/`STORE_UNTRUSTED`/保留 `claimed` 行为见阶段十一说明；`seal_unknown_claims()` 无参为安全无操作，显式列表仅在独占活跃守卫锁可取得时生效，不提供超时释放/重领、自动对账（阶段十二仅提供宿主显式只读预览/安全修复）或 Unknown 自动解决；v1→v2 迁移需在无并发 v1 写入/在途执行的维护窗口完成，旧二进制不识别 v2 schema/守卫锁不得用于升级后库。
- 不提供自动对账、跨重启自动恢复、分布式 exactly-once 或 Unknown 自动解决；仅提供宿主显式、默认只读预览的 `reconcile_dual_stores` 及运维 CLI 修复“host SQLite 已终态、cold 仍 claimed 且身份/工具/完整指纹/归属严格匹配、无活跃守卫”的窄窗口，其余情形保留 Unknown/不可信/冲突；不会自动重放 `unknown`，也不会因过期自动接管占用。数据库损坏/不可信时拒绝执行，不静默退回内存。
- 不持久化插件声明/注册表，只持久化请求占用、状态摘要与 schema v2 最小 `ownership` 归属标记；每个新实例需自行注册/启动工具后才可调用或查询。不持久化授权/grant/权限绑定/原始参数/结果正文；受管归属标记不是持久授权凭据，旧 v1/ownership=NULL 行不伪造归属且失败闭合。摘要回执不能替代原始结果。
- JSON 接口是进程内 T 实验适配层，不是正式 Core/DSH/JSON-RPC 协议；未验证真实 IPC/传输层、跨进程认证、模糊测试/性能压测或与 A/核心策略的集成。
- 异步任务管理器只管理经其提交的任务，不同步限制同一运行时上的直接 `invoke` 调用并发；任务记录与授权状态只在管理器内存中，队列、任务记录、撤销/到期状态与授权跨重启丢失。默认配置保留完整终态历史；可选的 `max_terminal_history`、`max_tracked_tasks` 与 `reclaim` 只约束管理器/对应运行时内存缓存中的任务条目与终态重数据，不是进程硬内存上限：默认下最小墓碑、运行时 `_requests` 条目、授权表与 SQLite 行不会自动删除，保留完整数据的任务正文大小不设字节上限，内存参数比较指纹恒为定长 SHA-256 摘要且回收后不再保留原始参数/结果正文，清理中/等待中的终态任务可能暂时超过 `max_terminal_history`，存在运行时并发直调等待者时对应正文在最后一个等待者取得深拷贝后自动延期压缩。阶段九显式启用 `max_full_receipts/seal_compacted_requests/evict_durable_requests`、`seal_terminal_tasks/compact_retired_grants/max_retired_grants`、`route_cache_limit` 与紧凑采集后，重数据/对象/事件改为槽位墓碑（指纹以 32 字节紧凑保存、`.fingerprint` 还原完整 64 hex；管理器可共享运行时字节）、严格未受管投影精确一致才驱逐的运行时内存驱逐（异常/缺行/差异/Unknown/写失败/managed 保守留槽位紧凑证据）与有界 LRU；候选集合与活跃完整回执同步且按 O(1) 移除，统计含当前数/峰值/修剪数；槽位墓碑仍按唯一任务/请求/授权数量线性占用并受 `max_tracked_tasks/max_retired_grants` 容量上限约束（超限拒绝 `CAPACITY_EXCEEDED` 或极旧授权重复撤销返回 `GRANT_NOT_FOUND`，不影响任何任务访问拒绝/防重放/Unknown/冲突/取消语义）；`max_full_receipts` 在运行中 worker、等待者或清理中记录未安全释放时可被暂时超过；紧凑账本按每工具键最大数值分配稠密字节数组，稀疏值也占用对应索引字节；最终 `process_children` 与采样证据仍按子进程/样本数线性增长；SQLite 行与磁盘仍按唯一身份增长且从不删除；managed SQLite 记录永不驱逐而保留槽位内存证据。不合作处理线程或阻塞的取消回调无法被强制终止，超时/取消/撤权/到期/关闭只返回有界回执并隔离占用的并发槽，不会回滚已发生副作用或自动重放；不提供业务调度、优先级或用户策略。
- 任务授权的到期判定依赖管理器单调/注入时钟与调度时机，自定义时钟需要宿主推进后调用 `maintain()` 或管理器 API；不提供墙钟到期、跨重启授权恢复/撤销、SQLite 授权或权限绑定、管理员回执查询后门、强制线程终止或副作用回滚。SQLite 仅存最小 `ownership` 标记，不是授权凭据；默认回收后的最小墓碑仍占用管理器内存并计费 `max_tracked_tasks`，阶段九启用 `seal_terminal_tasks` 后缩为槽位墓碑、`compact_retired_grants` 后失效授权缩为 `_RetiredGrant` 槽位（仍随失效授权数量线性占用，除非设置 `max_retired_grants` 淘汰最旧失效墓碑并接受其重复撤销降级为 `GRANT_NOT_FOUND`）；`TaskAuthorization` 查询不读取 SQLite/运行时旧摘要，而原始 `Authorization` 未受管调用仍保留原有权限/摘要查询语义，两者边界如上。`SqliteStore.lookup_invocation` 对 managed 行的投影继续屏蔽 `tool_id/fingerprint/phase/outcome_code` 且不修改；runtime 对其保守不驱逐，避免放宽投影或削弱授权保护。四 profile 独立对照能准确切换采集/运行时开关，但单次实时短测的 RSS/实时循环周期数仍受宿主负载与 GC 时刻影响，不能当作精确内存分摊或性能基准。未做同一运行时多管理器/多进程并发压测、超大结果体积压测或恶意插件资源耗尽验证。
- Manifest 是单一插件声明文件，不提供安装仓库、文件读取、签名/信任链、多文件事务或跨重启插件注册持久化；兼容性仅校验 `manifest_version=1` 与显式 `runtime_api_min/max` 范围，宿主绑定必须由可信代码提供并自行保管。未做不可信清单模糊测试、性能/压测或真实产品插件生态集成验证。
- 进程后端（P2）只支持并已在本机 macOS（POSIX）与 Python 3.12/3.15 验证；Windows、Linux 其他环境、非 POSIX 进程组/信号语义未验证。它是受信本地 Python 插件的进程级故障隔离，不是安全沙箱：无 OS 级资源/权限约束，子进程继承同一用户文件系统与网络访问能力；插件模块顶层代码会在子进程启动时执行；`max_input_bytes`/`max_output_bytes`/`max_stderr_bytes`/`max_processes` 不是 CPU/内存/磁盘/后代进程配额，不限制插件在子进程内或自行派生的资源使用。不支持后代进程追踪/限制/回收，逃逸或已退出直接子进程遗留的后代可能存活并持有管道；要求受信插件自行清理后代、不得 daemonize。每次调用按需启动新子进程（非常驻 worker 池），启动延迟与进程数随调用变化；selector 创建/注册/select 与暂时/永久管道 I/O 故障通过受控 mock 注入真实合成子进程验证，未做真实内核 FD 耗尽、硬件 EIO、不可信插件模糊测试、长时间稳定性、高并发/大量输出性能压测或跨平台验证；`protocol_errors` 是协议与传输故障的聚合计数。`cleanup_grace_s` 短于执行器终止宽限期时同步回执可先返回，此期间真实执行器槽和异步管理器槽仍占用至 `wait` 回收；`close` 超时只保证不提前放槽，不保证在返回时已回收仍在强杀中的孤儿/异常内核态进程（SIGKILL 后 `wait` 会阻塞到直接子进程被回收）。
- 合成 Core 契约与本地 IPC（P3）是 T 实验契约，不是正式 Core/DSH 集成、A–T 协议或真实 A 联调；只在本机 macOS（POSIX）与 Python 3.12/3.15 验证，Windows/其他 Unix 变体未验证。仅使用本地 Unix domain socket；不存在 TLS、网络、跨机器、SO_PEERCRED/对端认证、多租户或正式密钥体系；socket 访问者继承端点宿主绑定的作用域/授权，因此必须由宿主控制隔离临时目录与 socket 权限（还受宿主进程/同用户其他进程信任边界影响），未做不可信本机客户端隔离。socket 绝对路径总字节数不得超过 100；超长路径直接拒绝，不提供 chdir/相对路径回退，永不改变宿主进程 cwd；父目录必须属当前用户且不可 group/other 写（拒绝共享父目录），测试与示例需在受控位置创建独占 0700 短路径目录（本仓实现位于 `spikes/tools-runtime/` 下并只清理自建路径）。socket 清理在 lstat 身份核对与 unlink 之间仍有同用户极小竞态窗口，身份不匹配一律不删；只保证不误删已观察到的普通文件/符号链接/其他 socket，不防同用户恶意抢占父目录（父目录私有与属主校验是前提）。支持多连接到单服务端点（每连接同一时刻只处理一个请求-响应对，可按顺序多次复用但不支持流水线、跨连接共享流式订阅或服务端主动推送；等待下一帧头与收齐该帧共用 `frame_timeout_s` 总期限，空闲超过该期限服务端发 `FRAME_TIMEOUT` 并关闭，客户端不自动重发，需显式重连后按原身份只读查询）；并发连接/线程数受 `max_connections` 限制，未做高并发、1800 秒正式长测、慢速/洪泛或模糊测试（短时 stability CLI 冒烟覆盖合成路径，但不替代长期验收）。绑定切换使既有连接/未完成半帧失效，新连接使用新绑定；已捕获绑定快照并开始派发的已受理调用按旧快照完成（不是原子中止已受理调用），未做跨进程/多宿主绑定切换并发验证。原始 `Authorization` 提交前预检是只读优化，与运行时 SQLite 原子 claim 之间仍可能有跨进程竞态：claim 始终保证冲突时不执行 handler；本进程若在预检后才遇到另一进程抢先占用，管理器仍可能记录该冲突任务的进程视图，查询旧持久证据应使用其正确身份/授权；单进程重启后先错参/错工具再查询/正确重试的路径已由该身份预检保证不遮蔽；本管理器已有任务记录时预检不运行，直接由管理器鉴权/幂等处理。任务授权/撤销/到期、异步任务记录与队列只在管理器进程内存；重启后不恢复/重授 grant、不恢复运行/队列，SQLite schema v2 仅持久化最小 `ownership` 归属标记（不保存授权对象、grant_id、权限绑定、原始参数或结果正文），使重启后新管理器、原始授权或同名新 grant 不能读取 managed 行摘要/Unknown/工具映射、不能取消或猜参、碰撞提交被拒绝/冲突且零执行；legacy v1/ownership=NULL 行不伪造归属并失败闭合 `STORE_UNTRUSTED`；原始 `Authorization` 未受管任务保留旧摘要/Unknown 行为。`scope_id` 仍是宿主路由/信任命名空间，建议继续保持持久域隔离作为纵深防御，但不再作为新受管行跨重启保护的唯一依靠；ownership 标记不是授权凭据，不能恢复旧 grant。没有跨重启任务恢复协议或与真实 Core 对话历史/业务对账集成。`stop` 超时返回 `CLOSE_TIMEOUT` 时不声称线程已回收；原子请求帧/响应上限为配置值，不是系统级带宽/内存配额；未验证正式 Core 插件生态、超长会话历史、多进程共享同一管理器/执行器或真实 A 集成。
- 阶段十二性能优化、只读预览与对账边界（阶段十三已新增持久域绑定并见上节）：缓存双模式连接与观测计数仅省略重复连接/整表解码/全表分配，不改变 `synchronous=FULL`、持久事务、守卫锁、满额固定占用或损坏校验；schema 校验在同一读事务快照绑定 `schema_version+user_version+data_version`，写操作在 `BEGIN IMMEDIATE` 内强制完整重验；普通可写句柄 `stats()` 在缓存 RW 连接上的只读事务采样，自身写入增量更新计数且不改变该连接 `data_version`，热路径近 O(1)；外部提交/损坏改变 `data_version` 时完整扫描逐行严格解码校验并清缓存，真正只读句柄仍只用 `mode=ro`。只读连接严格 `mode=ro`/`query_only`，`open_existing`/`open_existing_readonly` 不改原库/不建 sidecar/不切日志模式；干净 WAL 库预览使用 `immutable=1` 维护窗口视图，**存在非空 `-wal` 时保守 blocked/`StoreUnavailableError`**，并发 WAL 写入期间不提供在线一致预览，需先检查点/静默；写句柄内部只读连接使用普通 `mode=ro` 看见 WAL 提交。确定性 `close()` 仅关连接不释放活跃 claim guard；CLI 在统计保存后删目录前显式关闭，跨 fork/文件替换仍按 PID/inode 重建。固定 48 字节 claim 占位降低行占用，但旧 256 字节 v2 claimed 行仍兼容并可同旧 payload 修复；等长搜索不足时明确 `StoreCapacityError` 回滚而不写较短行；`terminal_padding` 仍保留预留足迹、VACUUM 不缩行回收、容量恢复靠 `set_limits`。30 秒性能/稳定性短测与固定基准不能代替 1800 秒长测。CLI 运维 `--output` 在 apply 前拒绝输入库及 sidecar/lock 路径别名（符号链接/硬链接/inode）与危险目标，使用随机独占 0600 临时文件+fsync+原子替换且不覆盖固定 `.tmp`。阶段十二对账当时没有密码学域标识，**正确配对同一持久域两库是宿主信任边界**：误配可能使匹配的身份/工具/指纹/归属 claimed 冷行继承 host 终态（managed 绑定/权限快照只从 cold 保留）；阶段十三已通过持久域绑定在可靠 v2 双库强制 active 匹配、运行时/对账前置拒绝与锁内复核消除该误配风险，但仍保留文件/目录访问权限与维护窗口前提；对账仅修复 host 权威终态→cold claimed 且无活跃守卫的窄情形，公开修复方法已移除，内部修复仅由主入口在 host `BEGIN IMMEDIATE` 锁内重读/重验绑定后以私有 authority 令牌调用；不修复双未决、单边缺失、反向 cold 终态/host claimed、显式 Unknown、冲突、旧 v1/NULL 归属或不可信/损坏行，不删除/覆写证据、不调用 handler、不创建/重领身份；分页用每库独立 `ORDER BY LIMIT/OFFSET` 归并（无 4096/8192 偏移上限），每页仅保留 O(limit) 预读缓冲，游标 `rc1:<host>:<history>:<merged>` 为脱敏数字且任意非末页可续，`offset` 以同一流式归并跳过前缀、`request_ids` 实际消费至多 `limit+1`；修复在最终 `BEGIN IMMEDIATE` 内按完整冷行快照（token hash、manager/grant binding、source、权限快照、回执、padding 等）复核，变化跳过不覆写，独立 apply 重新取快照；`entries.request_id` 仅在 host 与 v2 cold 共同确定 unmanaged 时回显，managed/旧 v1/单边缺失一律 null，`apply_requested` 与 `applied`（实际 repaired>0）分离；不向 Core/IPC/管理器任务 API 提供修复入口；报告不含工具映射/完整指纹/绑定/权限/grant/令牌/参数/结果/受管身份与路径。运维/验收 CLI 的崩溃与并发为合成本机进程，未验证跨主机/网络文件系统/真实断电/磁盘满/恶意篡改，1800 秒本轮未运行，待本地 Codex 独立验收执行。
- 未接入 A 的调用决策、认知或产品流程；调用时机、是否换新 `request_id` 及副作用对账完全由上游决定。未涉及真实桌面、系统权限、网络或其他外部副作用，示例与测试仅使用临时文件、SQLite 临时库和合成计数。
- 阶段十四双库快速校验与诊断边界：快速路径每次仍在两库读事务中真实读取 `user_version`/`sqlite_master` 完整对象 DDL/单行元数据并校验 active 角色、域与互相 peer 承诺及钉住期望，未使用 TTL 或仅版本号缓存；仅未钉住的明确兼容/未初始化状态回退原完整检查/自动绑定/legacy，已钉住及任何 BUSY/LOCKED/IO/连接/ROLLBACK/畸形/绑定差异单次失败闭合、保留原错误分类并释放缓存，不二次读取重试，保留 7 次/op 域校验与写锁内 4 次 expected-domain 复核。阶段十四原为缓存一个 host `mode=ro` 连接/RLock 串行；阶段十五据慢提交公平性/取消关闭实测改为 `_FairRWGate`（真实 ticket 顺序验证/有界样本/队首取消重派/异常退出清理）+ 默认 4 个有界 host 只读缓存槽（每槽独立完整文件签名 dev/ino/size/mtime_ns/ctime_ns），仅同 inode 且 `PRAGMA data_version` 前进时复用，同 inode 同尺寸原位换库/非零截断/签名变化使所有空闲槽关闭、活跃槽 close-on-release，`close()`/`maintenance()` 失效并清理，只读预览一次性 `immutable=1` 不缓存/不建 sidecar；`close()` 先唤醒门等待者但不等待 writer/活跃读事务，仍可能等待 `_domain_read_lock` 内 stat/建槽/PRAGMA 探测临界区（不宣称无阻塞/有界时间、不增业务超时/重试）；宿主文件/目录与协作进程仍是信任边界，不防不受限恶意并发文件操作。独立验收阻断返修补充：阶段十四曾让同进程 host `claim`/`finish_terminal` 写事务（busy_timeout 0.05s，synchronous FULL）与 query 快速域校验/宿主查找读通过实例 `_domain_io_lock` RLock 串行（阶段十五已替换为公平读写门+有界只读池与取消/关闭感知，见阶段十五节），消除偶发提交>50ms 导致 query `PRAGMA user_version` SQLITE_BUSY→storage_error/null receipt→旧验收 AttributeError 的根因；不改 busy_timeout/不重试/不加 sleep 循环/不减负载/不跳任何授权域锁内检查；外部进程锁仍按单次 busy_timeout 失败闭合；collector-only/legacy 无域校验且旧第 32 轮恢复 submit 偶发问题与此路径不同、仍仅保留诊断未猜测修复。稳定性验收 null receipt 严格失败并留下状态/阶段/锁/执行/域检查/SQLite probe 脱敏诊断（无路径/ID），`_SampleSpool.iter_lines` 源缺失/截断/字节/行数/摘要/首末不符明确失败且不发布不完整证据；锁释放 rollback/close 任一失败为显式验收失败并留证；样本流式 82 字段/时点/顺序/完整证据、仅首末2样本内存、process_children 流式、最终 trace 单次解析、`sampling_storage`/`cleanup.process_trace.file_bytes` 明示、不使用强制 GC；诊断 CLI 采集器/运行时分离归因、全线程与精确 handler 次数校验。短测 RSS 受 OS/分配器/SQLite 页缓存影响非单调，不代表 1800 秒长期曲线；collector-only 历史偶发恢复 `STORAGE_UNAVAILABLE` 尚未复现且根因未验证，保留诊断、未重试/超时/降载/猜测修复；完整 1800 秒及四组 90 秒长测待本地 Codex 独立最终验收。
