# W01 开发者工作台 · W02 联合诊断 · W03 多次运行对比 · W04 本地采集与脱敏接入 · W05 实时性能监控与异常检测（离线只读 + 独立本机实时模式）

U-AETHERIA 的独立离线只读开发者工作台，位于 `spikes/workbench/`，不依赖其他线接口、后端服务、CDN 或远端字体。直接用现代浏览器以 `file://` 打开 `index.html` 即可使用；无构建步骤、无网络请求、无数据落盘。

在 W01 四线任务、测试、资源、日志与失败定位，以及 W02 性能/日志联合诊断之上，W03 新增可一键体验的**多运行快照对比与性能回归分析**：打开页面顶部即显示默认对比摘要；展开后可按稳定的「任务 ID + 测试 ID」对齐，查看新增失败、持续失败、恢复、耗时明显变慢、无显著变化、新增、缺失、不可比较项，以及 CPU 均值/峰值（百分点）与内存峰值（MB / 相对百分比）变化、可调异常规则、多次运行趋势、各次来源/时间，并从结果打开对应运行的失败日志、测试详情或峰值诊断。

W04 在离线工作台之外新增**显式调用的本地采集 CLI**（仅本机 Node 内置能力，无联网、无新依赖）：实际运行本目录受控 W 测试（`tests/unit.test.mjs` 36 项真实单测；另含受控合成隐私/失败夹具），在目标 Node 测试进程内真实采集 CPU/RSS，按白名单构造最小字段脱敏回执并做 v1.0 兼容扩展以明确标注 **W 线工作台自检（不冒充 A/R/H/iOS 真实运行）**。生成的实测回执可直接单份导入工作台查看结果/日志、使用 W02 诊断，并在 W03 中导入两份进行跨次对齐与资源对比。

W05 新增**显式启动的本机受控实时性能监控**：独立 Node 负载进程 `W-MONITOR` 低负载周期执行真实 W 工作台逻辑并真实采样自身 CPU/RSS；由隔离临时 Chrome 通过 `file://` 打开本地 `monitor.html` 实时视图，只接受本机驱动推送的受控帧（无网络服务、无监听端口、无持久化）。支持可配置阈值异常区间、暂停/恢复/停止、时限自动结束、窗口关闭/信号/失败清理；结束时自动生成脱敏快照（v1.0 + 可选 `meta.monitor`，≤96 点保留首尾、全局峰值与异常起止/CPU/RSS 峰值，完整真实样本与异常区间另存 JSONL 并记录 SHA-256）供离线工作台 W02 诊断与 W03 对比。另提供独立无人值守长测命令（默认 1800 秒，隔离 headless，控制锁定，真实单调计时，足时且首末样本覆盖足时后自动退出并报告完整/不完整）。

**E / M / P / B 在展示与筛选时一律归入 A 线**（显示为 `E→A`、`M→A`、`P→A`、`B→A`）。W 用于 W04 工作台自检与 W05 实时监控快照，不属于 A/R/H/iOS 四线，也不计入四线真实运行。工作台不修改核心策略、角色判断、任务数据或其他线代码；`schemaVersion` 保持 `"1.0"`，旧 v1.0 文件无需修改。

## W04 本地测试采集与脱敏接入

### 简短命令与退出码

在仓库根目录显式调用（目标与输出均为必填；仅允许白名单目标；不覆盖已有文件；生成回执位于被忽略的 `evidence/`）：

```bash
node spikes/workbench/tools/collect-run.mjs --target w-unit --out spikes/workbench/evidence/w04-real-run-1.json
node spikes/workbench/tools/collect-run.mjs --target w-unit --out spikes/workbench/evidence/w04-real-run-2.json
node spikes/workbench/tools/collect-run.mjs --target w-fixture --out spikes/workbench/evidence/w04-fixture-fail.json
node spikes/workbench/tools/collect-run.mjs --help
```

以上证据文件名若已被上次验收生成，CLI 会按「不覆盖已有文件」拒绝；请换用新文件名，或直接运行统一验收脚本（脚本仅清理并重建这 3 个自有忽略证据文件，同时运行 CLI 双快照与失败夹具验收）。

- `w-unit`：实际直接运行 `tests/unit.test.mjs`（36 项真实 W 单测；不嵌套调用采集器/浏览器验收），按每组 12 项生成 3 个任务 `W-UNIT-01/02/03`（每任务失败上限同为 12，全部测试失败时仍能保留完整有效诊断），稳定测试 ID `T-W04-UNIT-001..036`，当前实际结果 36 通过、0 失败、0 跳过，36 条脱敏事件日志；通常因任务很短只有 2 个真实采样点。
- `w-fixture`：运行受控合成夹具 `tests/fixtures/w04/privacy-fixture-tests.mjs`（测试名、错误、stdout/stderr、跳过原因与环境变量含虚构隐私哨兵）；实际结果 1 通过 / 1 失败 / 1 跳过；退出码 `2` 且写出保留脱敏失败诊断的有效回执；虚构哨兵绝不进入回执或 CLI 输出。
- `w-slow`：受控合成延迟夹具，仅用于验证超时/取消清理，不用于正常产出。
- `w-partial`：受控合成残缺夹具 `tests/fixtures/w04/incomplete-fixture-tests.mjs`（白名单预期 3 项、实际仅运行 2 项），用于验证预期测试集合不完整时以采集错误 `4` 退出且不写回执。
- 选项：`--interval-ms`（默认 100，50–1000）、`--timeout-ms`（默认 8000，100–60000）；要求 `ceil(timeoutMs/intervalMs)+2 <= 96`，避免超过回执采样上限；`--out` 必须是 `spikes/workbench/` 内已存在目录下的新 `.json` 文件，越界/非 `.json`/已存在均拒绝且不回显输入路径。
- 退出码：`0` 成功（无失败测试，回执已写）；`2` 目标测试有失败但保留脱敏诊断回执；`3` 采集超时（终止进程组、清理临时产物、不写回执）；`4` 采集/采样/白名单映射/预期测试集合不完整/完整性标记缺失或事件/采样写入失败/格式校验失败（清理、不写回执）；`1` 参数、写入边界或不覆盖等用法错误；`130`/`143` 收到 SIGINT/SIGTERM 取消（清理后退出）。成功提示只输出目标与计数，不回显任何 `--out` 文件名或路径。

### 实际采样口径与限制（不是整机、也不是采集外壳）

- **覆盖范围**：目标 Node 测试进程**自身**。采集器通过 `--import tools/w04-sampler-hook.mjs` 把采样钩子注入受控子进程；`w-unit`/`w-fixture`/`w-slow` 不派生子进程或后台常驻任务，因此只采目标测试进程自身，采集器父进程**不计入**。目标进程若自行派生子进程，其子进程不在采样内（受控白名单目标不这样做）。采样钩子与 Node 运行时本身带来的少量开销计入目标进程指标。
- **CPU 基准**：在目标进程内用 `process.cpuUsage()`（user+system 微秒增量）除以墙钟毫秒增量与 `os.availableParallelism()` 逻辑核数，得到 `cpuPct`；**100% 表示占满本机全部逻辑核**，单核满载约为 `100/逻辑核数%`；`meta.collection.logicalCpus` 记录逻辑核数，`cpuBasis="logical-cpu-capacity-share"`。不使用整机 CPU 或 `ps`/外部命令。首个采样点为进程启动至首次采样的平均 CPU 占比，其后每个采样点为相邻采样区间增量均值。
- **RSS 单位**：`process.memoryUsage.rss()` 字节数除以 `1,000,000`（十进制 MB，1 MB = 1,000,000 字节），写入既有 `memoryMB` 字段并在 `meta.collection.rssUnit` 标为 `"MB"`；工作台图表、采样表、W02 诊断、W03 资源卡/趋势/表均统一显示十进制 `MB`，与 W01-W03 既有 `memoryMB` 的 MB 口径一致。**旧 W04 MiB 回执（`rssUnit="MiB"`）会被 Schema/核心校验明确拒绝并提示重新采集**，不做静默换算或混用。包含 Node 运行时、测试文件与已加载数据，不是子进程或整机内存。文件大小上限中的 `1 MiB` / `4 MiB` 仍指文件字节上限，与内存计量无关。
- **采样时间与短任务**：采样点时间为真实 ISO 8601 UTC 毫秒时间戳；钩子加载时记录首个采样点，之后按 `--interval-ms` 间隔采样，目标进程退出时若时间戳推进则记录末个采样点。**不补点、不伪造时间戳、不延长任务来凑样本**；短任务可能只有 1–2 个点（本机 36 项 W 单测约 80ms，常见为初始点+退出点 2 个点）。日志时间戳为报告器真实观察到测试完成事件的时刻；`meta.generatedAt` 为进程退出后的采集结束时刻，`meta.timezone="UTC"`。
- **W03 可比性保持严格**：除了采样点数、跨度与相对采样时刻外，W03 还校验 W04 `meta.collection` 采集口径：仅一侧为 W04 本地采集、或双方采集目标/tool/line/scope/cpuBasis/rssUnit/逻辑核数/采样间隔/超时配置/数据来源不同，即使采样时刻完全一致也会标记「需复核（采样条件不一致）」、省略异常结论（不判超阈值/不判回归），并展示差值。两次独立真实快照的采样点数、跨度或相对时刻常因短任务而有毫秒差异，W03 会如实标为「需复核（采样条件不一致）」；测试结果仍按稳定任务/测试 ID 对齐。不会为通过 W03 资源异常判定而放松采样条件或补点。
- **毫秒级时间展示**：针对 W04 短任务，工作台资源窗口显示真实采样跨度（如「最近 61 毫秒 · 2 个采样点」，不再显示「最近 0 分钟」）；资源图轴标签、图点提示、采样数据表、采样点下拉、W02 锚点/窗口/最近样本/窗口日志/Sample 表/日志时间与主日志时间均显示 `HH:mm:ss.SSS`（UTC）并按毫秒给出相对时间；W04 对比运行卡、选项与趋势表显示毫秒级生成时间。W04 图表在 3 点以上只标首尾时间避免轴标签重叠，390px 窄屏已验证不横向溢出；普通 W01-W03 样例的秒/分钟显示保持原样。
- **完整性标记与写入失败保护**：报告器写 `event` 记录且仅在全部写入正常时追加脱敏完整性标记 `events_complete`（profile/target/count）；采样钩子写带连续 `seq` 的 `sample` 记录且仅在无写入错误时追加 `samples_complete`（profile/count/intervalMs）。任何事件/采样/完整性标记写入失败都会标记失败状态并停止写标记；采集器严格校验标记唯一且在末尾、计数/序号/profile/target/间隔一致，并校验白名单预期测试集合完整（`w-unit` 36 项、`w-fixture` 3 项等），缺失/重复/额外/损坏记录均以采集错误 `4` 退出且不写回执。正常失败夹具仍保留有效诊断并退出 `2`；超时 `3` 与取消 `130/143` 行为保持不变。
- **限制**：采样点数 ≤ 96；测试事件 ≤ 120、单任务测试 ≤ 30、日志 ≤ 240、回执 ≤ 1 MiB；超时默认 8 秒、取消由信号触发并强杀目标进程组；临时目录建在工作台 `evidence/.w04-tmp-*`（SSD1、权限 `0700`、被忽略目录，正常/超时/取消/错误路径均清理）；只支持白名单受控目标，不接受任意命令/文件/后台运行；改测试名或新增测试需同步更新 `tools/w04-profiles.mjs` 白名单，否则明确以采集错误退出而不输出未映射名称；错误详情、堆栈、原始测试名、路径、标准输出/错误与环境变量均被丢弃，失败回执只保留通用脱敏原因与安全定位 `w04://<taskId>/<testId>`。

### 隐私白名单与可复用接入路径

- `tools/w04-profiles.mjs`：白名单目标、任务与测试静态映射（`w-unit` 按受控静态测试名映射；合成夹具按顺序映射为安全名称），不内嵌任何哨兵；`tools/w04-reporter.mjs`：自定义 Node 测试报告器，只输出已映射的安全测试字段与脱敏完整性标记，忽略 `details.error`、文件路径、stdout/stderr 等原始事件，写入失败时不再写完成标记导致采集失败；未映射测试只输出安全占位导致采集失败，不回显原始名称。
- `tools/collect-run.mjs`：固定 argv 启动目标子进程（无 shell、无命令拼接、`detached` 进程组、`stdio:'ignore'` 丢弃原始标准输出/错误、最小白名单环境变量且不传递调用方任意环境），输出前用 `assets/workbench-core.js` 校验格式，再以 `openSync(..., 'wx')` 独占创建（不覆盖）。成功与错误输出均不回显用户传入的 `--out` 文件名/路径。超时/取消终止整个自建目标进程组并在 finally 清理工作台 `evidence/.w04-tmp-*` 临时目录。
- `tools/w04-receipt.mjs`：可复用的白名单回执构造器，不接收原始文本/错误/路径，只按安全事件与真实采样重建 v1.0 回执并校验长度、引用、时间窗口、上限与白名单预期测试集合完整；`w04-sampler-hook.mjs` 只写带序号的真实采样与脱敏完整性标记（写入失败不写完成标记）。`tools/w04-integrity.mjs` 提供写入失败状态与事件/采样完整性日志严格校验。后续自有 W 工具接入可新增白名单 profile 与受控映射，不扫描其他工程或真实日志，不执行导入数据。
- 错误与日志不回显敏感数据：所有 CLI 错误消息为通用描述，不回显传入目标/路径/文件名/测试名/异常文本；回执仅含白名单固定标题/摘要/标签/安全测试名、通用失败原因、安全定位与数值/时间，无命令行、路径、环境变量、堆栈、stdout/stderr。
- 浏览器保持 `file://` 离线只读、无持久化、无动态 HTML、导入数据不执行；采集工具不被页面加载。实测回执与证据均位于被忽略的 `spikes/workbench/evidence/`，不进入 Git；未读取真实桌面、浏览器资料、凭据或真实私有日志。

### 工作台中的 W 标注与 W04 实测复验

- `meta.collection` 是 v1.0 的**可选向后兼容扩展**（严格闭合字段：`line="W"`、`tool="w04-collector"`、`target` 仅 `W-UNIT`/`W-FIXTURE`/`W-SLOW`、`scope="target-test-process"`、`cpuBasis="logical-cpu-capacity-share"`、`rssUnit="MB"`、`logicalCpus`、`sampleIntervalMs`、`timeoutMs`），任务 `line` 新增 `W`；旧数据无 `collection` 时校验、展示、W03 对比均保持不变。一致性约束：含 `collection` 时至少一个任务且所有任务线别必须为 `W`，`W-UNIT` 必须配 `source="redacted-local"`（真实 W 自检），`W-FIXTURE`/`W-SLOW` 必须配 `source="synthetic"`（受控合成夹具）；`W` 线任务不得缺少 `collection`；禁止将合成夹具标为真实运行。
- 工作台检测到 W 采集回执后：真实回执显示 `W 工作台自检 · 非 A/R/H/iOS 真实运行` 徽标与 `W n（工作台自检）`，受控合成夹具显示 `W 受控合成夹具 · 非真实项目运行` 徽标与 `W n（受控合成夹具）`；徽标标题含目标/范围/CPU 基准/RSS 单位（十进制 MB）/采样与超时；动态出现 `W` 线别筛选页签，任务/测试与详情线别显示 `W`；W03 真实回执运行卡显示 `W 自检` 与「W 工作台自检（非 A/R/H/iOS）」，合成 W 夹具显示 `W 合成夹具` 与「W 受控合成夹具（非真实项目）」，选择项前缀 `[W]`。真实 W 回执 `source="redacted-local"`、标题 `W04 本机实测 · W 工作台单元测试`；合成隐私夹具 `source="synthetic"`、标题 `W04 受控合成夹具 · 脱敏与失败路径`，明确区分。
- 复验：用单份导入 `evidence/w04-real-run-1.json`，应见 W 标注、3 个任务（每组 12 项测试）、36 条脱敏日志、资源图与真实采样点、毫秒采样跨度与毫秒时间（图轴、采样表、采样选择、日志、W02 诊断）；W02「CPU 峰值」诊断可联动采样与日志；在对比视图多选导入 `w04-real-run-1.json` 与 `w04-real-run-2.json`，应按生成时间排序、36 项稳定任务/测试 ID 全部对齐（当前无失败/新增/缺失），资源卡以 MB 展示实测 CPU/RSS 差值，短任务采样跨度/时刻不同则显示「需复核（采样条件不一致）」并保留差值；单份导入 `evidence/w04-fixture-fail.json`，应见 `W 受控合成夹具` 非真实标注、1 个 `W-FIXTURE` 任务（1 通过/1 失败/1 跳过）、失败卡定位到 `L-W04-FIX-002`、W02 诊断可用，且页面与回执中不出现任何虚构隐私哨兵；导入旧 `rssUnit="MiB"` 回执会被拒绝并提示重新采集；混合 W 与无采集元数据快照（即使采样时刻相同）或不同逻辑核数 W 回执对比时均标记需复核且不出现「超阈值」/回归判定。

## W05 实时性能监控与异常检测

### 显式启动、实时/离线区分与关键接口

W05 **不在离线静态页内自动运行**：`index.html` 仍是纯离线只读工作台，但默认单份视图顶部新增常显的 `#w05Entry`「实时监控入口与离线/合成数据区分」，写明以下命令与实时/离线/合成数据的边界。W05 实时视图是独立的本地 `monitor.html`（严格 CSP、仅加载本地 `assets/monitor.css` 与 `assets/monitor.js`），由显式启动的本机命令使用已安装 Playwright 的隔离临时 Chrome/Chromium 以 `file://` 打开；Node 驱动仅通过 Playwright 受控函数 `window.w05SendControl`（Playwright `exposeFunction('w05SendControl', ...)`）与 `window.W05Monitor.applyFrame` 推送白名单事件与白名单帧，**无网络服务、无监听端口、不读取现有浏览器 profile、不持久化**。页面标注「实时 · 本机受控 W 负载（非离线合成）」；未收到受控帧时显示等待态，不绘制任何合成曲线或伪造样本；离线静态工作台样例/夹具/导入快照仍明确标注离线/合成/本地脱敏回执，不冒充实时采样。

从仓库根目录运行：

```bash
# 普通桌面可视化（默认打开独立隔离有头 Chrome；暂停/恢复/停止；默认 60 秒）
node spikes/workbench/tools/monitor-run.mjs --duration 30

# 隔离无头短测（自动化/CI 风格；结束后自动保存桌面/窄屏实时截图）
node spikes/workbench/tools/monitor-run.mjs --headless --duration 10 --interval-ms 500 \
  --cpu-threshold 10 --mem-threshold 256 --screenshots

# 指定新目录（必须位于 spikes/workbench/ 内且不存在；缺省自动创建 evidence/w05-session-<随机>）
node spikes/workbench/tools/monitor-run.mjs --headless --duration 10 \
  --out-dir spikes/workbench/evidence/w05-my-run

node spikes/workbench/tools/monitor-run.mjs --help
```

- 可视化命令默认启动隔离的有头 Chrome 窗口（自动解析本机 Playwright；若本机全局模块不在常见位置，可执行 `NODE_PATH="$(npm root -g)" node spikes/workbench/tools/monitor-run.mjs --duration 30`）。隔离临时配置由 Playwright 自动创建并清理，不读取真实桌面或现有浏览器配置。日常自动验收只运行 `--headless`，不弹出/操作真实桌面窗口。
- `--stdio-control` 是供无头自动化测试使用的受控本机 stdin 单行白名单控制（只接受 `pause` / `resume` / `stop`，其余行忽略），不是任意命令接口；页面按钮/键盘（Tab 聚焦 + Enter/Space）走 Playwright 受控绑定调用同一控制逻辑。
- 输出目录禁止覆盖：`--out-dir` 必须是 `spikes/workbench/` 内已存在父目录下的新目录（无 shell、无递归创建、拒绝已存在/越界/符号链接逃逸），文件以 `wx` 独占创建（权限 `0600`）；缺省路径为 `evidence/w05-session-<随机>`。成功与错误提示不回显调用方传入的路径/文件名；快照、报告与原始证据均不包含调用方路径、原始命令或环境变量。
- 退出码：`0` 正常结束且清理完成（达到时限 `limit-reached` 或人工停止 `stopped`）；`1` 参数/输出边界错误；`2` 窗口关闭等不完整结束（已清理，报告/快照 `complete=false`）；`4` 运行/目标/清理失败或采样停滞/覆盖不足/时钟回退/时长超出格式上限（已清理，报告 `complete=false`、`status=failed` 并记录 `errorCode`）；`130`/`143` 收到 SIGINT/SIGTERM 中断（已清理，写不完整报告/快照，退出码保留）。

### 受控目标与真实采样口径

- **白名单真实目标 `W-MONITOR`**：`tools/w05-target.mjs` 是由驱动以固定脚本路径、固定数值参数（`--interval-ms`）和最小环境变量启动的独立 Node 进程（`stdio:['ignore','ignore','ignore','ipc']`，仅通过受限 IPC 上报白名单消息；不派生其他进程）。它低负载周期（`workIntervalMs = clamp(intervalMs/2, 50…250ms)`）执行真实 W 工作台核心逻辑：克隆并校验 `data/sample.json`、`samples/runs/run-1.json`、`samples/runs/run-2.json`，运行 `summarizeDataset`、`compareDatasets`、`getResourceMetrics`、`fingerprintDataset`；在自身进程内用 `process.cpuUsage()` 与 `process.memoryUsage.rss()` 采样。不支持任意命令、任意脚本、PID 扫描、其他线数据或桌宠目标。
- **范围**：仅目标 Node 负载进程自身，不含监控驱动、隔离 Chrome、浏览器页面或整机；目标进程内的工作负载与 Node 运行时本身计入。
- **CPU 基准**：`cpuPct = 目标进程 cpuUsage(user+system 微秒增量) / (墙钟毫秒增量 × 逻辑 CPU 数) × 100`；`cpuBasis="logical-cpu-capacity-share"`，**100% 表示占满全部逻辑核**；`meta.monitor.logicalCpus` 记录本机逻辑核数。首个样本为进程启动到首次采样的平均占比，其后为相邻采样区间增量；暂停恢复后重置基线，只计算恢复后的真实区间。不是整机 CPU，不是单核百分比。
- **RSS 单位**：`memoryMB = process.memoryUsage.rss() / 1,000,000`（十进制 MB，1 MB = 1,000,000 字节）；`rssUnit="MB"`。包含 Node 运行时、W 核心、样例数据与目标工作负载。
- **采样时间与数量**：每个样本带真实 ISO 8601 UTC 毫秒时间戳，驱动校验严格递增后分配连续 `seq` 与监控分段 `segment`；间隔默认 500ms（长测默认 1000ms），范围 100–60000ms。**不补点、不伪造时间、不加速、不模拟时钟**。前端曲线只显示最近有界的 180 个真实样本（帧最多 240 点）；完整真实样本始终逐行流式写入 `samples.jsonl`，驱动内存不随长测样本总量线性增长。
- **真实目标负载**：本机实测初始样本约 12–14% CPU（进程启动阶段），之后低负载约 0.1–0.4% CPU（按全部 10 逻辑核容量计），RSS 约 62–66 MB（十进制，随 Node/W 核心加载缓慢上升）；具体值随机器/运行时波动，均来自目标进程真实采样。

### 可配置阈值、异常区间与暂停/恢复/停止语义

- **阈值配置**：`--cpu-threshold`（0–100，默认 70，单位 %）与 `--mem-threshold`（0–65536，默认 256，单位十进制 MB）；有效判定为逻辑「或」：样本 `cpuPct ≥ cpu 阈值` **或** `memoryMB ≥ memory 阈值`（**含等号**）。阈值为 0 时任何非负样本都会命中；非法/越界值在启动前以用法错误拒绝。
- **异常区间**：同一区间从第一个命中样本开始、到连续命中的最后一个样本结束（起止均为实际命中样本时间，单点区间起止相同）；峰值是区间内最大真实 CPU/RSS 值及对应实际样本时间（并列取最早样本）。区间记录含 `id`、`startAt/endAt`、`startSeq/endSeq`、`sampleCount`、实际阈值、`cpuPeak`、`memoryPeak`、`cpuBreached`/`memoryBreached`（区间内是否有该指标命中）、`ongoing`。页面与日志明确展示起止、两个峰值、命中指标与阈值依据。
- **连续性规则（有明确依据）**：仅当样本属于**同一分段 `segment`**、序号连续（`seq = 上一命中样本 seq + 1`）、时间严格递增且相邻实际采样间隔不超过 `max(2 × intervalMs, intervalMs + 250ms)` 时才延续同一异常区间；否则关闭旧区间并开启新分段区间。超容差采样间断、缺失序号、恢复后的新分段都会切断异常区间，不把间断当作连续异常。
- **暂停**：向目标发送暂停后目标清除采样定时器并确认；驱动增加 `pauseCount`，立即关闭仍开启的异常区间（截止到最后真实命中样本），不产生任何补点；暂停期间不接收/写入样本，状态为「已暂停采样」，`sampleCount` 不增长。**时限按单调墙钟继续计时**（暂停不延长截止时间）；暂停期间到达时限会正常结束并如实标记 `durationSatisfied` 可能为 false。恢复时目标重置 CPU 基线、启动新采样计时，驱动递增 `segment`（`segmentCount`），恢复后的命中属于新异常区间，不跨暂停合并；页面曲线在分段/超容差间断处断线，不连接成连续折线。目标低负载 W 工作循环在暂停期间继续运行（暂停仅停止采样与异常连续性；页面/README 明确说明）。
- **停止**：页面「停止并结束」（或受控 stdin `stop`）触发 `stopped`：停止目标、关闭活动异常区间、保留真实样本生成快照（`complete=true`，`durationSatisfied` 按实际覆盖判定）并清理；显式不完整原因（窗口关闭/信号/目标失败）写 `complete=false`，快照任务/测试标记失败并保留真实样本，不伪造完成。
- **时限自动结束与单调上限/采样停滞保护**：`elapsedMs` 为驱动单调计时（`performance.now()`）到结束请求时刻。真实首末覆盖分别记录为 `coverageMs = 最后样本时间 − 首样本时间`（样本时间戳跨度）与 `monotonicCoverageMs = 最后样本到达单调时刻 − 首样本到达单调时刻`（驱动接收单调跨度，防墙钟跳变虚增覆盖）；`durationSatisfied = elapsedMs ≥ duration && coverageMs ≥ duration && monotonicCoverageMs ≥ duration`。正常采样时在单调计时达到 `--duration` 且双覆盖均足时自动结束为 `limit-reached`（通常约时长加不足一个采样间隔；若时刻容差边缘会等到下一真实样本，不补点）。为避免无限等待：
  - **覆盖收尾宽限上限**：`finishGraceMs(intervalMs) = min(1500, max(500, intervalMs + 250))` 毫秒；到时限后若仍运行且双覆盖未足，最多等待该宽限（加 500ms 状态轮询），超过即异常结束为 `failed`、`errorCode="w05-coverage-incomplete"` 并清理；采样间隔大于短会话时不会再等到下一个间隔或无限阻塞，常规短监控按时（有界）结束，覆盖不足不伪造补点/不判完整；暂停中到时限按 `limit-reached` 结束且 `durationSatisfied=false`。
  - **采样停滞保护**：目标 ready 后首样本超过 `initialSampleStallMs(intervalMs) = max(600, min(1500, intervalMs + 500))` 毫秒未到，或运行中（非暂停）距上次收到样本超过 `sampleStagnationLimitMs(intervalMs) = max(2 × intervalMs + 250, 1200)` 毫秒，异常结束为 `failed`、`errorCode="w05-sample-stagnant"` 并清理；目标未 ready 总体启动等待上限 5000ms（`w05-target-start-timeout`）。
  - **系统钟回退/顺序保护**：样本时间戳必须严格递增，否则失败 `w05-sample-order`；结束请求时若墙钟早于会话开始或早于末样本超过 1s，标记 `clockRegression=true`、状态 `failed`、`errorCode="w05-clock-regression"`，不尝试导出时间窗矛盾快照，仅保留真实原始证据与不完整报告；单调覆盖判定确保墙钟向前跳变也不能代替真实时长。
  - 所有异常结束路径都停止/终止目标、关闭隔离浏览器与文件句柄并写不完整报告/已有真实样本快照；长测完成判定额外要求 `elapsedMs/coverageMs/monotonicCoverageMs ≥ requiredDurationMs`、`pauseCount=0`，覆盖不足或停滞绝不能通过长测。
  - **时长上限与收尾余量**：CLI 可请求时长明确收窄为 `1–3500` 秒（`--duration`；长测正式时长 `1800–3500` 秒），快照/schema 格式上限保持 `durationMs ≤ 3,600,000` 毫秒（3600 秒）；预留 100 秒余量覆盖最大 1500ms 收尾宽限 + 500ms 状态轮询，因此 `elapsedMs` 记录真实值、不截断也不会因到时限后的正常收尾超出格式上限。极端外部停顿导致真实 `elapsedMs > 3,600,000` 时标记 `durationExceedsFormat=true`、`errorCode="w05-duration-exceeds-format"`、状态 `failed` 并跳过快照（不截断、不伪造），报告保留实际值；1800 秒及最大 3500 秒输入均可用。`startedAt/endedAt` 为真实 UTC 时间，`endedAt` 取结束请求时刻（不含清理耗时）。
- **窗口关闭 / 信号 / 失败清理**：驱动监听 Playwright 页面关闭/浏览器断开、SIGINT/SIGTERM、目标异常退出/错误消息、控制超时与帧拒绝。所有路径统一停止/强制终止目标进程组（IPC `stop` → SIGTERM → SIGKILL 兜底）、关闭隔离浏览器、关闭原始 JSONL 文件句柄、移除信号监听；清理字段写入报告 `cleanup`。窗口关闭/信号/失败在已有真实样本时仍导出实际快照（状态 `window-closed`/`interrupted`/`failed`，`complete=false`，任务失败），不写完成假象；无样本时只写不完整报告。

### 96 点限制、完整证据、下采样与完整性哈希

- **不丢头尾与峰值**：`--duration 1800 --interval-ms 1000` 原始样本约 1800+ 点，超过 v1.0 快照 96 点上限。快照仍为严格 v1.0 + 可选 `meta.monitor` 兼容扩展，最多 96 点；选择算法固定可复现：强制保留 `seq=0`（首）、`seq=N−1`（尾）、全局 CPU 峰值样本、全局内存峰值样本，以及**每个异常区间的起点、终点、CPU 峰值、内存峰值**对应真实样本；不足 96 点时按最大序号间隔中点均匀补齐，优先靠近大空档中心；所有选中点均按原始 `seq` 从真实样本读取，**不插值、不生成假时间戳或假数值**，按时间升序输出。强制点超过 96 时按「首、尾、全局峰值、各异常 CPU/内存峰值、异常起止」优先级截断并在报告 `snapshotSelection` 记录 `mandatoryCount`、`preservedMandatoryCount`、`omittedMandatoryCount`；完整异常峰值/起止同时保留在快照日志 `w05://W-MONITOR/anomaly/<id>`（日志上限 240）与完整证据中。常规实测/自检均 `omittedMandatoryCount=0`。
- **完整原始证据**：输出目录中 `samples.jsonl` 逐行保存**全部真实样本**（`seq,segment,at,cpuPct,memoryMB`），`anomalies.jsonl` 逐行保存**全部已关闭异常区间**；`report.json` 记录 `sampleCount`、`anomalyCount`、`anomalies`（最多 300 段完整记录，超出时 `anomaliesTruncated=true`，完整记录仍在 `anomalies.jsonl`）、全局 `metrics`（CPU 均值/峰值/峰值时间、RSS 均值/峰值/峰值时间）、起止/单调时长/覆盖、阈值、目标工作周期计数、`liveView`（页帧数/本地请求/外部拦截/错误/CSP/截图）、`cleanup` 与 SHA-256 完整性。快照 `meta.monitor.rawSamplesSha256` 等于 `samples.jsonl` 文件 SHA-256；报告 `integrity` 同时给出 `rawSamplesSha256`、`anomaliesSha256`、`snapshotSha256`。
- **下采样策略口径**：`meta.monitor` 记录 `sampleCount`、`snapshotSampleCount`、`downsampled`、`downsamplePolicy`（未下采样为 `"none"`；下采样为 `"preserve-first-last-peaks-gap-fill"`）、`anomalyCount`、`pauseCount`、`status`、`complete`、阈值、逻辑核数、间隔、起止/时长与原始哈希。核心校验强制 `snapshotSampleCount === resources.samples.length`、`downsampled === (sampleCount > snapshotSampleCount)`、策略与下采样一致、`sampleCount/snapshotSampleCount` 与样本上限一致。
- **快照内容**：`source="redacted-local"`、`line="W"`、唯一任务 `W-MONITOR`、唯一测试 `T-W05-MONITOR-01`、`meta.timezone="UTC"`、`meta.generatedAt=endedAt`；完整会话写入一条脱敏 info 日志 `L-W05-SESSION`，每个异常一条 warn 日志（显示起止、CPU/RSS 峰值与阈值依据，最多 239 条异常日志）；不完整会话则任务/测试 `failed`，`L-W05-SESSION` 为 error 并产生通用脱敏 failure（`F-W05-MONITOR-01`）定位到该日志。快照最大 96 点、≤1 MiB，可直接导入离线工作台。
- **W02/W03 兼容与会话/资源统计保护**：工作台识别 `meta.monitor` 后显示徽标 `W 实时监控快照 · 非 A/R/H/iOS 真实运行`（标题含目标/范围/CPU 基准/RSS 单位/采样间隔/阈值/快照点数/下采样/状态/暂停次数）、`W n（实时监控快照）`、毫秒时间显示与 W02 资源图/诊断/日志；W03 运行卡显示 `W 监控` 与「W05 实时监控快照（非 A/R/H/iOS）」。`meta.monitor` 与 `meta.collection` 互斥；仅一侧为 W05 实时监控、W05 与 W04 混合、或双方 `tool/line/target/scope/cpuBasis/rssUnit/logicalCpus/intervalMs/thresholds/downsamplePolicy/数据来源` 不同均触发「需复核（采样条件不一致）」且不判超阈值；同口径但真实采样跨度/时刻/点数不同也保守标需复核，保持 W03 可比性保护；旧 v1.0/W04 语义不变。
  - **监控会话时长不判明显变慢**：W03 对齐行带 `monitorSession=true`、`durationRegressionExcluded=true`、`durationBasisNote`。按 `(taskId,testId)` 对齐、状态翻转（新增失败/持续失败/恢复）与失败日志定位完全保留；通过→通过即使会话时长从 10 秒变 30 秒也保持「无显著变化」、`slower=false`，不计入明显变慢与退化；行内仍展示双方真实时长与差值/百分比，但文案明确为「监控会话时长（仅展示）…不参与明显变慢判定」，并给出原因注释「会话时长非单测耗时」；W03 结论附加监控会话说明。普通 W01-W04 测试耗时规则不变。
  - **快照资源统计范围与降级复核**：`compareResourceRuns` 返回 `monitorScope`（基线/候选的 `snapshotPoints/rawSampleCount/downsampled/downsamplePolicy/status/complete/pauseCount/meanScope/completeFullSession` 及 `anyMonitor/anyDownsampled/anyIncomplete/anyPaused/fullSessionMeansComparable`），资源横幅显式追加「快照统计范围：基线 …；候选 …」。对 `meta.monitor` 额外保护：任一侧不完整（`complete!==true` 或状态非 `limit-reached/completed`，如中断/窗口关闭/失败/人工提前停止）、任一侧 `pauseCount>0`、原始样本数 `sampleCount` 不同、或任一侧为保峰下采样快照（`downsampled`/策略非 `none`/原始样本数>快照点数，含双方均下采样，即使原始样本数相同）时，资源对比降级为「需复核」并列出明确原因，`comparable=false`、全部资源异常判定为 false（`anyAbnormal=false`），仅展示快照范围差值；下采样时均值标签标为「均值（快照点）」、明细标注「快照点均值非全程真均值」「保峰下采样按快照样本统计」，绝不将保峰快照均值当全程真均值作异常判断。只有双方均为完整 `limit-reached/completed`、无暂停、未下采样、原始样本数一致且通过既有采样点数/跨度/相对时刻/口径检查的监控快照才可判资源异常；常规 W04 旧快照资源语义保持原样。

### 实时页面与证据

- `monitor.html` + `assets/monitor.js` + `assets/monitor.css`：独立实时页；CPU/RSS 双 SVG 曲线（真实时间轴、阈值虚线、异常区间阴影、暂停/分段/超容差断线、点 `<title>` 显示真实时间与数值、点数/异常数/异常列表/最近样本表均设上限，DOM 与内存有界）；状态/单调时长/目标时限/样本数/异常数/阈值/当前值与全局摘要卡；异常区间列表显示起止、持续时长、CPU/RSS 峰值与是否达到阈值、命中依据与样本序号范围；最近 8 个真实样本表；控制按钮与键盘焦点样式；390px 窄屏单列不横向溢出。页面 `window.W05Monitor` 仅暴露 `applyFrame` 与 `getDiagnostics`，帧校验严格白名单字段/范围/枚举/数组上限，拒绝畸形/注入/超长帧且不抛异常、不改变已显示状态；无 `innerHTML`/动态脚本/`eval`/网络 API/存储/`postMessage`/当前挂钟计时。
- 输出目录（每次新建）包含：`snapshot.json`、`report.json`、`samples.jsonl`、`anomalies.jsonl`；可选 `live-desktop.png`、`live-narrow.png`（`--screenshots` 或长测默认开启，真实隔离 headless 页面结束时截取）。页面/快照/报告/日志均为白名单字段与纯文本/数值，不含原始路径、PID、命令、环境或目标原始输出（目标 `stdio` 丢弃，仅 IPC 白名单消息）。

### W 目标负载资源排查与最小优化

- **排查对象与工作量**：`W-MONITOR` 的 `runWorkCycle` 每个周期对固定的 `data/sample.json`、`samples/runs/run-1.json`、`samples/runs/run-2.json` 各做一次 `validateDataset`（克隆输入），随后 `summarizeDataset`、`compareDatasets`、`getResourceMetrics`、`fingerprintDataset`；长测默认 `intervalMs=1000` 时 `workIntervalMs=250ms`（4 周期/秒，约 3×4=12 次校验/秒）。仪器计数确认旧实现每个校验周期恰好构造 **3 次 `Intl.DateTimeFormat`**（分别来自 3 个固定快照 `meta.timezone` 校验，均为 `Asia/Shanghai`），`Intl.NumberFormat` 为 0 次；无减少/跳过任何校验或数据。
- **受控等量短基准证据**（脚本 `evidence/w05-target-perf-bench.mjs`，结果 `evidence/w05-target-perf-bench.json`，受控独立 Node 进程，全部运行同一份工作量并核对 `tasksTotal/compareTotal/compareHash/fingerprintLength` 完全一致；短基准不等同于 1800 秒实测）：
  - 直接微基准：重复 6000 次 `new Intl.DateTimeFormat('zh-CN', {timeZone:'Asia/Shanghai'}).format(...)` → RSS `+194.18 MB`（JS `heapUsed +1.38 MB`、`external/arrayBuffers 0`）；复用单个 formatter 做 6000 次 `format` → RSS `+8.6 MB`。
  - 等工作量 2000 周期（同步）：旧路径（禁用缓存命中，每次构造 Intl）`dtfCalls=6000`、RSS `+218.92 MB`、耗时 987ms；优化后 `dtfCalls=1`、RSS `+25.54 MB`（约 400 周期后进入平台，随后仅约 `+2.7 MB`）、耗时 884ms；两者工作量校验和完全一致（`tasksTotal=18000`、`compareTotal=26000`、`compareHash=52000`、`fingerprintLength=3366`）。
  - 等工作量 500 周期（4ms 定时节奏）：旧路径 `dtfCalls=1500`、RSS `+67.80 MB`；优化后 `dtfCalls=1`、RSS `+17.88 MB`；校验和仍完全一致。
  - 结论边界：等量对照和高频直接微基准把增长来源指向重复构造 `Intl.DateTimeFormat` 的原生（非 JS 堆）内存开销，而不是 JS 对象图；但不据此把相关性说成已确定的底层泄漏机制，也不把短基准结果当作正式 1800 秒长测数据或静态阈值调优依据。
- **最小优化**：仅修改 `assets/workbench-core.js:isValidTimeZone`，用 `Map` 缓存该时区名的布尔校验结果，最多 **32** 条、满时 FIFO 淘汰最旧条目；命中缓存直接返回布尔结果、不再构造 `Intl.DateTimeFormat`；非法时区仍构造一次并判 false 后缓存，结果与错误语义不变。缓存为私有闭包、仅保存至多 32 个长度 ≤64 的时区字符串与布尔值，任意用户输入都不会造成缓存无限增长；不修改输入数据、校验字段、日志、错误文案、隐私边界、采样频率、阈值或真实样本；不强制 GC、不引入依赖/网络/持久化。优化后同一初始化/校验/对比/指纹工作量仅首周期首次时区构造 1 次 Intl，后续复用缓存。
- **回归**：`tests/w05-core.test.mjs` 增加时区缓存回归，使用隔离 VM 计数 `Intl` 构造：固定样例重复校验 200 次仅构造 1 次 `DateTimeFormat`，结果与正常核心一致且 0 次 `NumberFormat`；非法时区重复 5 次仍拒绝且错误不含原值、仅首次构造；80 个不同合法时区后最早条目已被 32 条 FIFO 淘汰（再次校验新增 1 次构造）、最近条目仍命中（0 次新增），证明缓存有界且语义不变。W01-W04 原 98 项回归、隐私与校验全部保留通过。

### 独立 1800 秒无人值守长测

正式长测命令（可复制，从仓库根目录运行；**默认恰好要求 1800 秒，控制锁定，无暂停/提前停止，强制隔离 headless，不加速/不模拟时钟**）：

```bash
node spikes/workbench/tools/w05-long-run.mjs
```

- 默认时长 1800 秒（可显式 `--duration-seconds <1800–3500>`，不可低于 1800 或高于 3500，除非明确 `--self-test --duration-seconds <1–60>`）；采样间隔默认 1000ms（`--interval-ms` 可按 100–60000 调整，样本数更多时仍由 96 点下采样 + 完整 JSONL 保留）；阈值选项同 monitor-run；`--headless` 恒启用；每 500ms 向实时页推送有界状态帧。
- 运行中页面与驱动均锁定控制（`locked=true`，暂停/恢复/停止按钮禁用、忽略控制），不调用暂停；`pauseCount` 必须为 0。结束条件同时要求真实单调计时达到时长、样本时间戳跨度与接收单调跨度均覆盖达到时长（且真实采样流无停滞；收尾宽限有明确上限），通常约 1800 秒 + 不足一个采样间隔（约 1800–1802 秒），**不会提前结束、不会无限等待或用模拟时钟凑时**；采样停滞/覆盖不足/时钟回退会失败清理并报告不完整。
- 自动在 `evidence/` 新建唯一目录 `w05-long-<随机>`（不覆盖已有文件；权限 `0700`），输出 `report.json`（完整异常记录与完整性哈希）、`long-run-report.json`（长测结论 `complete`、要求/实际单调时长、首末覆盖、样本/异常数、CPU/RSS 指标、清理证据、失败原因列表）、`snapshot.json`（≤96 点脱敏快照）、`samples.jsonl`、`anomalies.jsonl`、`live-desktop.png`、`live-narrow.png`。若被信号中断、窗口关闭或运行失败，同样清理并写出 `complete=false` 的 `long-run-report.json`，明确报告「不完整」并非零退出。
- 判定函数（`tools/w05-core.mjs:evaluateLongRunCompletion`）要求全部满足：`report.complete=true`、`status="limit-reached"`、`elapsedMs ≥ 要求时长`、`coverageMs ≥ 要求时长`、`monotonicCoverageMs ≥ 要求时长`、`durationSatisfied=true`、`pauseCount=0`、清理字段 `targetExited/browserClosed/rawFilesClosed/temporaryArtifactsRemoved=true`。不完整时报告具体原因（如「单调计时不足」「首末样本实际覆盖不足」「单调首末样本覆盖不足」「清理证据不完整」）。`long-run-report.json` 同时记录 `coverageMs`、`monotonicCoverageMs`、`metrics`、`anomalies`、`integrity`、`liveView`、`cleanup` 与 `evaluation.reasons`。
- **短时等价验证**（仅验证同一条长测链路，不冒充 1800 秒认证，且**不放进日常短回归**）：

```bash
node spikes/workbench/tools/w05-long-run.mjs --self-test --duration-seconds 4 --interval-ms 500
```

自检输出明确标注 `selfTest=true`、`certifies1800Seconds=false`，只验证与正式长测相同的隔离 headless、真实目标采样、单调计时、流式证据、快照导出与清理链路，不冒充 1800 秒认证；每次运行新建 `evidence/w05-long-selftest-<随机>/` 目录，不覆盖已有长测/证据、不参与日常自动回归。最近一次自检口径示例：退出码 `0`，`long-run-report.json` 中 `complete=true`、要求 `4000 ms`、单调计时 `4179 ms`、时间戳/单调首末样本覆盖 `4008 / 4007 ms`、真实样本 9 点、暂停 0 次、异常 0 段、CPU 均值/峰值 `1.3572% / 11.6482%`、RSS 均值/峰值 `57.78 MB / 64.14 MB`、清理四项全 true，证据在 `spikes/workbench/evidence/w05-long-selftest-TtHEBX/`。正式 1800 秒长测由操作者运行上方命令并等待自然结束（自动回归不运行正式长测；`run-acceptance.sh` 不启动、不读取、不覆盖任何正式长测目录）。

### 工具与限制清单

- `tools/w05-core.mjs`：无 I/O/时钟/随机纯逻辑（阈值、异常跟踪、连续性切断、96 点选择、长测完成判定）；`tools/w05-target.mjs`：白名单 `W-MONITOR` 真负载与进程内真实采样；`tools/w05-browser.mjs`：隔离 Playwright/Chrome 打开本地 `monitor.html`、拦截所有外部请求并计数、受控推送/截图；`tools/w05-session.mjs`：会话生命周期/流式证据/异常与暂停/清理/报告编排（支持依赖注入以在单测验证窗口关闭与目标失败路径）；`tools/w05-snapshot.mjs`：脱敏快照构造并调用工作台核心校验；`tools/monitor-run.mjs`：可视化/无头 CLI；`tools/w05-long-run.mjs`：独立长测 CLI。
- **限制**：W05 目标是本机 W 自有低负载 Node 进程，不监控整机/A/R/H/iOS/桌宠/其他线，也不接收任意命令或 PID 扫描；CPU 为全部逻辑核容量占比（目标单线程低负载时数值较小，页面按阈值/实际值自动取纵轴上限，阈值可按需调低观察告警），RSS 为进程十进制 MB，不包含子进程/整机；异常规则是单样本绝对值阈值（CPU/RSS 或关系、含等号、同分段连续序号与容差内才合并），不是统计显著性检测，且阈值跨暂停/恢复不会合并；暂停仅停采样，目标 W 负载仍运行，时限按墙钟继续；常规采样在时限+有界收尾宽限内取得真实首末覆盖，目标停止采样/覆盖不足/时钟回退/顺序错误会在单调上限/停滞上限内异常失败清理，不补点不判完整；CLI 时长输入上限 3500 秒、格式上限 3600 秒（100 秒收尾余量），不静默截断实际值（极端超格式时失败并跳过快照）；快照 96 点下采样在极端情况（强制点 >96，如极多异常区间）按优先级截断并完整记录于报告/异常 JSONL/日志，常规场景强制点均保留；报告 `anomalies` 数组最多 300 段（其余在 `anomalies.jsonl`），快照异常日志最多 239 段 + 1 会话日志；原始 JSONL 文件随运行时长线性增长（1800 秒×1 秒约 1800 行，内存/前端有界）；前端只显示最近 180 点/最近 20 段异常/最近 8 样本；W03 对监控会话时长只展示不判明显变慢（非单测耗时），不完整/暂停/不同原始样本数/保峰下采样快照资源对比降级需复核并明确标记快照统计范围，不把快照点均值当全程真均值；默认有头 Chrome 可视化需本地桌面会话与已安装 Playwright（本机自动解析常见全局路径，否则设置 `NODE_PATH="$(npm root -g)"`），自动化验收仅覆盖隔离 headless，未实测真实有头窗口人工拖拽/关闭；窗口关闭清理通过注入依赖单测覆盖，SIGTERM/暂停/恢复/停止/目标失败/采样停滞/覆盖不足/时钟回退与真实 headless 采样已实测；首次启动/每 500ms 状态帧由驱动推进，不依赖页面挂钟；仅支持 macOS/Node 当前环境，未覆盖 Windows；正式 1800 秒长测不在日常自动回归内，需操作者运行正式命令等待完成，自动化只验证同链路 4 秒自检并明确不冒充 1800 秒结果；实时监控与离线工作台数据域显式分离，快照/报告为本地脱敏 W 监控数据，不代表 A/R/H/iOS 或其他线真实运行。

## W06 可视化调试与自动诊断报告

### 入口、时间线与交互

- **显著入口**：顶部 masthead 新增「可视化调试」按钮 `#debugOpenTopBtn`；工作台首屏保留原 W03 对比横幅、W05 入口与态势总览层次，只在其间新增 `#w06Entry`「从快照时间线到可复核的脱敏报告」卡片与主按钮 `#debugOpenBtn`。打开后进入独立 `#debugPanel`（`state.view='debug'`），隐藏 `#workbenchMain`/对比面板，顶部按钮可返回；调试视图与 W03 对比组、当前工作台数据均只在内存中读取，不自动写盘、不联网、不持久化。切换快照（导入/恢复样例/从 W03 打开运行）会重置筛选、选择与报告并清空旧预览；W03 基线/候选/规则变化会把已隐藏的旧报告标记为废弃并清空，重新打开后按当前选择重新生成。
- **关键事件时间线（峰值与异常分开、中性表述）**：从当前单份快照提取失败/阻塞（failure，关联失败日志时间优先；缺日志时退回任务更新时间并标注低时间精度与 `failure-time-fallback` 限制）、错误/警告日志（error_log/warn_log）、快照样本资源阈值命中（resource_anomaly，仅 `meta.monitor.thresholds` 存在时按含等号阈值判定）与 CPU/内存采样峰值（resource_peak，分类统一中性显示「资源峰值」，不再使用“非异常/峰值≠异常”标签）。每条资源峰值事件及资源摘要显式带 `thresholdStatus`（`hit`/`below`/`not-configured`）、`thresholdHit`（`true`/`false`/`null`）、`thresholdBasis` 与说明：命中时写“该指标命中阈值（≥…），另见资源阈值命中事件”，未命中写“该指标未命中阈值（<…）”，未设阈值写“未设阈值，仅展示峰值，不作异常判定”；普通峰值（未设阈值或未命中阈值）不判为异常，命中指标 `isAnomaly=true` 且仍由独立资源阈值命中事件给出异常上下文，时间线/详情/筛选/JSON/Markdown 完全一致。W05 会话不完整/含暂停时追加 `monitor_state` 事件。事件按绝对时间（`Date.parse`）排序，同刻按类别顺序与稳定 tieKey 排序；时间展示统一为快照 `meta.timezone` 本地时间（含毫秒）并同时提供 UTC ISO，正确处理跨时区输入（如 `+08:00` 与 `Z` 同刻）。所有别名在完整快照上按确定性顺序分配（任务-01、测试-01-01、失败-01-01、日志-001、采样-001、事件-001），筛选后不重排别名，保证界面与报告可稳定关联。
- **筛选/选择/空态**：支持按类别（失败/阻塞、错误日志、警告日志、资源阈值命中、资源峰值、监控状态）、线别（A/R/H/iOS/W；E/M/P/B 归一为 A）与任务（显示 `任务-xx · 线别 · 原始标题`，仅界面文本）筛选；`重置筛选`/空态内重置按钮恢复全部；空结果显示原因与重置入口、报告给出“当前筛选范围内没有关键事件”结论，不把空结果误说成完整快照无异常。事件按钮可用键盘 Tab/Enter/Space 选择，选中态保留焦点；选中事件右侧展示关联测试/失败记录、直接关联日志与前后相邻日志（带 ±ms 时间差与 same-time/before/after）、附近最多各 2 个 CPU/RSS 采样（时间差、阈值命中、峰值标记）、同刻事件列表与采样缺口说明。原始字段仅在右侧详情以 `textContent` 本地展示并明确标注“仅本地界面显示，不进入报告”，不执行任何 HTML/Markdown。
- **W02 联动**：选中失败/错误/警告日志事件可点「在工作台打开 W02 联合诊断」→ 返回工作台、定位关联日志/失败并打开 W02 时间窗（失败事件显示 `来源：失败定位`）；对应资源峰值/阈值命中事件按采样点打开 W02（峰值事件显示 `来源：CPU/内存峰值`，阈值命中显示 `来源：采样数据表`），无可用日志/采样引用时按钮禁用并说明原因。
- **数据缺口与快照类型兼容**：W05 非下采样与 W04 采集回执按声明采样间隔（容差 `max(2×interval, interval+250ms)`）检测缺口并估算缺失点数；通用快照无间隔声明时按相邻间隔中位数启发式提示；下采样 W05 快照不按快照间隔误判缺口，明确“间隔不等，无法据此判断原始采样中断”。W05 保峰下采样快照标出 `snapshot-downsampled`：均值/峰值仅快照统计范围、非全程真均值、异常起止边界不确定；`complete!==true` 或状态非 `limit-reached/completed` 标为不完整、`pauseCount>0` 标为含暂停，均给出相应限制与建议；日志达到 240 上限或监控 `anomalyCount` 多于警告日志时提示日志可能截断；缺少采样/仅 1 点、空任务/日志/采样均安全处理。已兼容合成样例、W04 实测采集回执与 W05 实测监控快照。

### 自动诊断报告、对比范围与隐私

- **报告格式与预览**：核心函数 `buildW06SingleReport` / `buildW06ComparisonReport` 生成白名单重建的结构化对象（`reportType="u-aetheria-w06-diagnostic-report"`、`formatVersion="1.0"`、`deterministic=true`、`scope`、`conclusions`、`suggestions`、`confidence`、`dataLimits`、`timeline`/`focus`/`comparison`、`resources`、`evidence`），`renderW06Markdown(report)` 生成可读 Markdown，`serializeW06ReportJson(report)` 生成独立可解析 JSON。浏览器 `#debugPanel` 始终显示当前结论摘要、证据引用、建议、置信边界、数据限制与 Markdown 预览（另有可展开 JSON 预览）；每次筛选/选择/快照/对比规则变化立即递增修订号重算，旧结论不沿用。结论与建议按可排查性排序：错误/警告与真实异常（资源阈值命中、监控不完整/暂停、采样缺口、日志截断等）优先，随后信息项与峰值详情，最后才是“未发现失败/错误日志/未达到规则”等未发现问题项；资源阈值命中结论的证据引用先列关联峰值采样别名，再列其他簇内样本。
- **单份 vs W03 对比**：报告范围选择 `single`（默认）只使用当前工作台快照（报告范围写入当前类别/线别/任务筛选与选中事件，结论只针对当前筛选范围并提示范围边界，不含任何 W03 默认运行组信息）；`comparison` 只使用 W03 当前选中的基线→候选运行（别名 `运行-01`/`运行-02`…）与当前规则/阈值，覆盖完整选中对比（不随 W03 列表筛选裁剪，不混入其他默认运行）。对比报告明确列出：新增失败/持续失败/恢复/明显变慢/新增/缺失/不可比较/无显著变化计数与行级耗时变化、当前耗时/CPU/内存规则数值与监控阈值、资源可比性及原因、CPU 均值/峰值与内存峰值前后值及差值，并保留 W05 监控会话时长只展示、不参与明显变慢判定的规则。同一运行对比标注 `same-run`，差值为 0 不判回归/改善。
- **资源评估可复查语义**：`resources.reviewReasons` 为按结构化字段自行生成的脱敏原因数组（`code`+`text`），不使用核心原始 `mismatchReasons` 文本拼接；`resources.mismatchReasons` 仅为这些脱敏文本的兼容副本。采样跨度差异精确到毫秒并给出相差值（如正式快照 `1802047 ms` vs `1800610 ms`，相差 `1437 ms`），相对采样时刻列出首个不同点的偏移毫秒，下采样策略映射为清晰脱敏说明（保留首尾、全局峰值、异常端点与间隔补点），不回显原始策略枚举或"策略 下采样策略"式含混文案。`resources.evaluation` 明确 `evaluated/status/verdict/label/reasonCode/reasonTexts/abnormal/note`：可比时按规则给出 `evaluated-normal`/`evaluated-abnormal`；不可比或无采样时为 `not-evaluated`，`anyAbnormal`、`cpuAvgAbnormal`、`cpuPeakAbnormal`、`memoryPeakAbnormal` 均为 `null`，逐指标 `comparisons.*.evaluation` 为 `not-evaluated`，Markdown/JSON 统一写“未判定（资源口径不可比/缺少资源采样）”，不再出现“达到规则：否”；零分母（基线内存峰值为 0）为 `not-applicable`，明确“不适用（零分母不计算相对变化，未判定）”，与真正判定未超阈值区分。逐项耗时也给出 `durationEvaluation`（监控会话排除、零基线耗时 `not-applicable` 等）。
- **下载与隐私**：仅在用户点击「下载 Markdown 报告（脱敏）」`#debugDownloadMdBtn` 或「下载结构化 JSON（脱敏）」`#debugDownloadJsonBtn` 时用 Blob + `<a download>` 触发浏览器下载，不自动写盘、不联网、不持久化。下载文件名固定为 `w06-single-diagnosis.redacted.md/.json` 或 `w06-comparison-diagnosis.redacted.md/.json`，不含任何导入文件名/标题/标识。报告完全采用白名单重建与稳定本地别名：原始标题、任务/测试/失败/日志 ID、路径、自由文本日志/失败原因/摘要/标签、文件名、账号/密钥样式文本、HTML、Markdown 链接及原始 `meta.monitor.target/tool` 等均不进入报告或下载名；采样/事件只保留结构化数值、枚举、时间、固定中文模板与别名；对比不可比原因会先把协议元数据标识替换为固定描述再输出。浏览器用 `textContent`/DOM 节点构建，无 `innerHTML`/动态脚本/`eval`/网络 API/持久化。

### 样例、可选正式快照复验与限制

- **日常验收样例**：`tests/w06-browser-acceptance.cjs` 通过真实 UI 点击下载并保存脱敏样例 `evidence/w06-sample-single.md/.json`（W05 实采 A 单份）与 `evidence/w06-sample-compare.md/.json`（W03 中 W05 A→B 对比），同时保存界面截图 `desktop-w06-debug.png`、`narrow-w06-debug.png`（390px 无溢出）、`desktop-w06-compare-report.png` 与逐项结果 `w06-browser-report.json`；这些文件由统一验收脚本清理/重新生成，均位于忽略的 `evidence/`。
- **可选正式长测快照复验（不参与日常回归、只读输入；每次使用全新目录）**：

```bash
node spikes/workbench/tools/w06-formal-recheck.mjs --out-dir spikes/workbench/evidence/<新目录>
```

-  该命令只读普通文件 `evidence/w05-long-DcCS5K/snapshot.json`（优化前）与 `evidence/w05-long-qNw5z9/snapshot.json`（优化后），先校验输出边界再读输入；在全新目录生成 `pre-single.report.md/.json`、`post-single.report.md/.json`、`pre-to-post-comparison.report.md/.json` 与 `summary.json`，并执行 41 项实际核对。最新修正后在全新目录 `evidence/w06-formal-recheck-final-02/` 实测通过（原 `w06-formal-recheck/` 等既有证据未被修改/覆盖）：两份快照均为 `1799→96` 保峰下采样（`sourceType=redacted-local`、`snapshotKind=w05-monitor`）；优化前元数据异常 1 段、快照阈值命中 17/96 点、内存峰值 **327.06 MB @ 2026-12-16T15:45:54.051Z**，时间线峰值事件改用中性「资源峰值」：CPU 峰值事件“未命中阈值”、内存峰值事件 `thresholdStatus=hit`/`isAnomaly=true`“命中阈值且另见资源阈值命中事件”，异常结论排首位并优先引用峰值采样 `采样-088`；优化后元数据异常 0 段、快照阈值命中 0 点、内存峰值 **68.80 MB**，峰值均“未命中阈值”、`isAnomaly=false`，结论为“资源峰值：均未命中当前阈值 / 快照样本未命中资源阈值”；对比报告基线 `运行-01` → 候选 `运行-02`：1 项 W 监控对齐行保持 `unchanged`/`monitorSession=true`/`regressions=0`，CPU 均值/峰值与内存峰值 327.06→68.80 MB（**-258.26 MB / -78.96%**）按快照范围展示，`comparable=false`，`resources.evaluation.status=not-evaluated` 且 `anyAbnormal=null`；结论首条用简短原因概览（3 项：采样跨度/相对采样时刻/下采样策略），资源与可比性章节及 JSON 给出完整脱敏细节：采样跨度 `1802047 ms` vs `1800610 ms`（相差 `1437 ms`）、相对采样时刻偏移（第 2 点 `23020 ms` vs `19021 ms`）及保峰下采样策略（保留首尾/全局峰值/异常端点/间隔补点，不是全程真均值）；结论按“资源口径不可比（首）→ 监控会话时长仅展示 → 未发现新增失败”排序，不再出现“达到规则：否”或含混策略文案；当前规则默认 20%/50ms、8pp/10pp/15%、监控阈值 CPU≥70%/RSS≥256MB 均写入报告；两份正式快照所在目录及已有长测证据未被修改/覆盖。
- **通用报告 CLI 与安全边界**：`tools/w06-report.mjs --single/--compare ... --out-dir <evidence 新目录>` 与 `tools/w06-formal-recheck.mjs` 共用 `tools/w06-safe-io.mjs`：输出必须是 `evidence` **真实目录**直接子目录中的全新目录（`realpath` 校验父级，拒绝 `evidence/link-out/new` 等父目录符号链接越界、拒绝 `evidence` 根/既有目录/嵌套写入/覆盖），拒绝 `w05-long-*` 受保护命名（保护所有正式长测目录）；输入读取前用 `lstat`+`fstat` 核对普通文件（拒绝 `/dev/null` 等设备、目录、符号链接、FIFO 等特殊文件）且上限 1 MiB；所有 CLI 错误使用固定脱敏文案（不回显原始路径、参数、键名、键值、校验路径或 Node 原始错误），成功输出也不回显任意 `--out-dir` 原文；报告先完整写入 `evidence/.w06-tmp-*` 暂存目录，成功后再原子重命名，失败自动清理，不残留可误当成功的半成品。
- **限制**：报告是确定性本地规则与白名单重建结果，不是通用根因分析器；不推断责任归属或代码因果；原始自由文本仅在界面本地详情可选查看（不进入报告）；别名在单次快照/对比内稳定，不保证跨不同快照可对应；W05 下采样快照的均值/峰值不是全程真均值、异常边界无法精确确定，不完整/暂停/日志截断/缺失采样时结论仅覆盖可见范围；W03 对比报告不受 W03 列表筛选影响，仅按当前选中的基线与候选完整对比；报告仅支持现代浏览器与本地 Node，Markdown/JSON 为固定版本 `1.0`，修改格式需同步更新测试与 README。

## W07 跨工程统一可观测性（真实适配器 + 显式协议）

### 入口、来源区分与覆盖缺口

- 工作台顶部「统一可观测性」按钮与首屏 `#w07Entry` 卡片进入 `#w07Panel`；固定展示 8 条线：A/R/H/iOS 为内置主覆盖目标，V/T/D 为未接入内置实际生产者的协议线，W 为适配器/观测层自身。V/T/D 外部实测只支持符合协议的本地脱敏 JSON，来源归属标为「外部脱敏协议（非内置采集）」，绝不计入内置主覆盖通过或内置采集结论；`synthetic` 合成示例始终标「非实测」，同一回执/同一 W07 档案禁止混入 synthetic 与实测来源，整批原子拒绝并保留原档案。
- 未导入回执时全部线显示未运行/未接入占位、主覆盖内置通过 `0/4`，不显示全绿；「载入合成协议示例（非实测）」或导入 `data/w07-synthetic-protocol.json` 可验证 V/T/D/W 协议（8 线均 `synthetic`/`protocol-synthetic`）。导入支持多选 1–6 份、每份 ≤1 MiB、合计 ≤4 MiB；重复轮次、校验失败、混源均整批拒绝，脱敏错误不回显文件名/路径/原始 JSON/哨兵。
- 总览可按轮次、线别、状态与关键词筛选至观测/任务/测试/脱敏日志；「在 W01/W02/W06 打开」仅使用**已观测目标**视图，排除未运行/未接入缺口任务与日志，保留 `meta.source` 真实来源、不混入内置默认样例；筛选仅含缺口时禁用这些入口并提示，不会把 V/T/D/W 缺口显示为通过或失败。W06 额外显示 `w07-scope` 数据限制，明确 V/T/D 未接入与 W 观测层不是真实失败；W03 仅载入 W07 已观测轮次并复用稳定身份对齐。下载报告固定文件名 `w07-comparison.redacted.md` / `w07-comparison.redacted.json`，全部状态仅内存，不持久化、不联网。
- 界面耗时保留有意义精度（如 `0.354 ms`），不再把小于 0.5ms 舍入为 0；未运行 V/T/D/W 在表格/趋势显示「未运行」，不显示 `0 ms` 也不参与耗时回归。

### 可重复真实采集命令（离线、白名单、结构化身份）

```bash
node spikes/workbench/tools/w07-collect.mjs --profile all --out spikes/workbench/evidence/w07-real-round-1.json
node spikes/workbench/tools/w07-collect.mjs --profile all --out spikes/workbench/evidence/w07-real-round-2.json
node spikes/workbench/tools/w07-h-check.mjs   # 单独查看 W 侧 H 资产只读一致性核验 JSON
```

- CLI 仅接受 `--profile all`（默认）、`--out <evidence 直接子目录中的全新 .json>` 与可选 `--timeout-ms 500–60000`（默认 30000）。退出码：`0` 回执写出且主覆盖通过；`2` 回执已写出但存在失败/不完整/无测试/跳过/主覆盖缺口；`1` 参数/边界/校验失败且不写半成品；取消信号清理子进程与临时文件后 `130/143`。
- 真实目标只读不改生产者：A 通过 W 内 `python3 -B tools/w07-py-unittest-adapter.py` 实际 discover/运行 `spikes/reference-core` unittest（11 项，逐项真实 `perf_counter_ns` 耗时）；R 使用 `node --test --test-reporter=tap spikes/avatar/art-preview/tests/core.test.cjs`（6 项）；H 使用 `tools/w07-h-check.mjs` 只读一致性核验（4 项，不是真人动态验收或整线验收）；iOS 使用 `node --test --test-reporter=tap clients/ios/renderer/tests/host.test.cjs`（14 项，iOS 渲染宿主逻辑，不是设备）。V/T/D 无内置生产者时写入 `unavailable/not-run/not-integrated` 缺口；W 写入观测层缺口。
- 用例身份与结构校验：`tools/w07-test-catalog.mjs` 保存真实用例名与稳定脱敏 ID（A-REF-01..11、R-ART-01..06、H-ASSET-01..04、IOS-HOST-01..14）及本地受控检查位置映射；采集库按真实用例名/名称哈希映射，不按返回顺序猜身份。逐项必须同时满足身份已知且唯一、数量与目录一致、状态/总数/失败/跳过与汇总一致、每项有正的真实耗时、退出码与状态一致；任何仅汇总、截断、缺项、重复、未知身份、计时缺失/为 0、计数矛盾、取消/未完成或退出码矛盾都标 `incomplete`（附固定缺口代码）而非全绿，不反推/伪造逐项成功或失败，不产生 0 ms 测试或让未计时项参与耗时回归。
- 每任务最多 12 条 failure 定位记录（iOS 14 项可全部失败）：失败计数与 14 个 failed 测试完整保留，仅前 12 条提供失败定位/日志，并显式写入 `failure-records-truncated` 缺口与报告/界面说明；非 W07 数据仍严格拒绝缺失 failure 的 failed 测试。目标缺失、超时、中断、退出异常、输出不完整、无测试/用例数变化、跳过、失败分别映射到明确状态/原因，全部目标缺席时仍产出 8 线未运行/缺口回执且不伪造通过。`meta.generatedAt` 取全部检查结束后的实际时刻，不早于任何 `lines[].startedAt`。
- 目标资源为 `/usr/bin/time -l` 目标进程树 rusage 单次摘要：CPU 均值为逻辑核容量份额，内存峰值为十进制 MB（macOS `time -l` 字节换算，避免把字节误乘 1024）；缺失/中断/未运行明确 `available=false` + 原因，不写 0 或外壳资源。目标版本指纹由目标/测试文件内容 SHA-256 生成，与「目标版本」语义一致（不是模型版本）。

### 版本化统一回执、独立扩展 Schema 与显式协议

- 基础文件仍为 `schemaVersion="1.0"`；`schema/workbench-v1.schema.json` 不包含 W07 扩展，**W07 必须使用独立扩展 Schema `schema/w07-observability-receipt-v1.schema.json`**，并配合 `assets/workbench-core.js` 的 `parseW07ReceiptText` / `validateDataset` 做语义闭合校验（`parseW07ReceiptText` 不执行任何内容、不回显原始值）. 格式标识：`meta.w07.format="u-aetheria-w07-observability-receipt"`、`formatVersion="1.0"`、`kind="unified-real"|"synthetic-protocol"`、`adapter="w07-cross-project"`、`roundId`、`lines[1..8]`；`meta.source` 与 `kind` 必须一致，与 `meta.collection`/`meta.monitor` 互斥；旧 v1.0 无 `meta.w07` 数据继续兼容。
- `lines[]` 字段：`line`（A/R/H/iOS/V/T/D/W；E/M/P/B 兼容归 A 并保留 `sourceLine`）、`sourceType`（`redacted-local`/`synthetic`/`unavailable`；unified-real 只能 redacted-local/unavailable，synthetic-protocol 只能 synthetic/unavailable，禁止混源）、`targetId`（线别命名空间前缀且全局唯一）、`targetLabel`、`targetKind`、`status`、`cause`、`profile`、`startedAt`/`endedAt`/`durationMs`/`exitCode`、`version{adapterVersion,targetVersion,targetHash}`、`tests{total,passed,failed,skipped}`、`resource{...}`、`gaps[{code,text}]`。闭合校验：`tasks/logs` 与 `lines` 一一对应、计数与逐项状态一致、状态/cause/exitCode 不得矛盾（如 passed/failed 退出码冲突、timeout/interrupted 必须 exitCode=null、not-run 必须无测试/无退出码）；失败>12 的 W07 特例必须含 `failure-records-truncated` 且保留 12 条唯一失败定位；单线视图顶层 `resources.samples` 仅允许与 `meta.w07.lines[0].resource.samples` 完全一致的副本，多目标顶层 samples 必须为空。
- 归属判定为本地常量：只有固定内置 A/R/H/iOS 目标 ID + 固定 profile + 固定 targetKind 才计 `built-in-adapter`；V/T/D 或其它自声明组合计 `external-protocol`；合成计 `synthetic-protocol`；未运行计 `unavailable`。显式本地脱敏 JSON 接入使用 W07 面板「导入 W07 回执（可多选）」或普通导入路径（W07 回执在 W01/W02/W06 也仅进入已观测视图）；W07 档案按时间排序并分配固定别名 `轮次-01/02…`，档案禁止混源；无实际生产者时可导入 `data/w07-synthetic-protocol.json` 验证协议，不冒充实测。

### 跨轮次对比、目标版本、可比性与报告隐私

- 复用 W03 稳定任务 ID + 测试 ID 对齐（跨线目标 ID 已命名空间化，跨线相同测试 ID 不冲突）；对比报告 `u-aetheria-w07-observability-comparison` v1.0 确定性离线生成。线别可比性检查来源类型、来源归属、目标/目标类型、配置、适配器版本、**目标版本**指纹、运行完整性、资源条件（scope/method/单位/CPU 口径/逻辑核数）及合成/不可用状态；目标版本差异仍展示状态/测试/耗时趋势供参考，但该线标不可比、对应 W03 行 `non_comparable`、耗时差为 null，不判回归/变慢/新增失败。W07 与非 W07 数据混合对比时全部对齐行强制 `non_comparable`；目标不同、来源归属变化、资源条件不匹配均严格保护。
- 报告导出逐项白名单重建：仅输出固定轮次/线别别名、本地目标/对比项别名、固定枚举/固定中文模板与结构化数值/哈希/计数；不建议保留任意 `targetId`、`profile`、`adapterVersion`、`resource.reason`、`gaps` 自由文本/未白名缺口码、`meta.title`/`roundId`/原始测试 ID 等；来源归属、版本别名、资源原因与缺口均以固定文案或本地别名表示，原始名称/路径/HTML/Markdown/账号/密钥/哨兵不会进入 Markdown 或 JSON 报告。V/T/D/W 未运行在报告显示「未运行」，不显示 0 ms；外部协议与合成均有明确非内置/非实测警告。
- 输出边界：`tools/w07-io.mjs` 校验 evidence 根目录必须是工作台内真实目录（拒绝 evidence 自身或父级符号链接、跳出工作树、工作台外/嵌套/受保护命名 `w05-long-*`、`w06-independent*`、`w07-independent-*`）；暂存文件写完后用 `linkSync` 原子发布且 never-clobber，竞态出现同名目标时失败且不覆盖既有证据；已有 `w05-long-*` 与 `w07-independent-1.json` 不被读取/写入/清理。

## W08 工程质量中心与持续回归管理（多轮 W07 + 独立项目级本地检查）

### 入口、布局与操作

- 首屏使用紧凑入口条 `#w08Entry`（非大卡片，不继续堆首屏卡片）+ 顶部「质量中心」按钮进入 `#w08Panel`；支持桌面 1440px 与 390px 窄屏、浅色按钮/焦点/禁用态可读、键盘 Tab/Space 操作；仅内存、不自动保存、不联网、不扫描目录。
- 轮次档案：支持显式追加 1–8 份 W07 回执（每份 ≤1 MiB、合计 ≤4 MiB）、载入 ≤4 MiB 的 W08 脱敏档案、载入一键 4 轮合成故障样例、清空、逐轮移除；最多 24 轮，按 `generatedAt` 升序排序，相同时间以 `roundKey` 哈希稳定排序，不丢轮次。错误导入/重复轮次/混源（synthetic 与 redacted-local 混入）整批拒绝并保留当前档案、选择与摘要不变；错误文案脱敏不回显文件名/路径/哨兵。
- 基线/截止：分别选择基线轮次与截止轮次；仅比较两者之间（含两端）轮次，基线之前与截止轮之后不进入结论/趋势/复验清单；基线晚于截止时显示选择无效、不输出发现、禁用报告导出；单轮/空数据不判断新增、恢复、稳定或退化；单轮实际失败明确列为当前失败/待复验，不声称新增回归。
- 优先事项与复验清单：按 P0 优先处理 / P1 尽快复验 / P2 补充证据 / P3 观察确认排序；支持按线别、类别、优先级、关键词筛选并重置；每条显示稳定本地别名、原因、轮次时间线、来源哈希/失败/日志引用、下一步复验动作；`复验清单` 与当前筛选联动。
- 定位回证据：内存中已载入原始 W07 脱敏回执时，可为发现项回到具体 W07 线/轮次/测试、W01 任务/测试或 W02 脱敏日志，轮次行可直接打开 W07；重载的脱敏档案未随档案保存原始 W07 回执时，不伪造任务/日志，禁用原始定位并显示脱敏证据详情（别名/来源哈希/失败/日志引用）及明确说明。重载档案后再次追加原始回执时执行精确重关联：逐份核对轮次键、来源哈希与重建摘要完全一致，只为缺原始回执的已存轮次恢复导航，不增加轮数、不覆盖历史/基线/筛选/摘要；同键冲突、批内重复、已关联重复或混入新回执的冲突批次均原子拒绝且状态不变。
- 历史趋势：按区间轮次展示 8 线（A/R/H/iOS/V/T/D/W）状态、测试计数、耗时、CPU 均值、RSS 峰值、目标版本指纹/适配器别名；未运行线明确显示未运行/不可用且不显示 `0 ms`，资源保留单次 rusage 短测边界说明。
- 项目级本地检查独立区域：显式选择 `scripts/local_checks.py` 生成的 `summary.json`（≤1 MiB 普通文件，拒绝符号链接/目录/特殊文件），只读分析且不读取同目录/附属日志、不运行脚本；与 W07 分线轮次独立展示、不自动建立任何关联。展示四组 `contracts/synthetic/art-preview/native-workshop` 的声明/结果、退出状态与退出码（支持负信号码）、脚本 SHA-256、起止与微秒精度时长、checkout/final_checkout 一致性、dirty/clean_commit、平台类别/Python 主次版本哈希及矛盾/阻断项；目标提交 SHA 必须是完整 40 位或 64 位 Git SHA 并与 checkout/final_checkout 完整精确相等，短前缀视为格式无效并阻断。真实 10 字段 `scripts/local_checks.py` 摘要保持兼容；带显式 `w08_synthetic_demo: true` 的合成演示摘要（如 `data/w08-local-checks-synthetic.json`）明确标记为合成演示且 `localEvidenceReady` 恒为 false，不硬编码特定 SHA。缺组、非零（含负码）、脏树、提交不符/未提供/格式非法、矛盾、合成演示或未验证均阻断；报告与界面仅声明“summary 声明字段完整度（未核验实际日志、签名或运行），不授予合并结论”，绝不授予合并结论，也不出现可合并宣称。
- 当前问题与历史风险：每条发现/报告/复验队列明确标识 `nature`（当前问题/历史风险/证据缺口/待复核）与 `currentState`（当前失败/当前通过/当前跳过/未观测等），摘要给出当前问题数、历史风险数与当前失败数；当前恢复（含历史复发）只作历史风险，不冒充当前失败；早期失败恢复后仍检测近期持续变慢并作为当前问题单列。
- 导出/回读：显式点击导出固定文件名 `w08-quality-history.redacted.json`（≤4 MiB，可再次载入还原）与 `w08-quality-report.redacted.md` / `.json`；相同档案/目标输入下确定性一致，报告含来源哈希、稳定别名、规则与规则说明、轮次/趋势/复验清单/证据引用/项目检查独立结果；档案与报告均白名单重建，不保留原始 targetId/profile/targetLabel/title/roundId/路径/命令/日志文本/账号密钥。

### 多轮回归判定规则（版本化 `w08-rules/2`）

- 轮次与身份：W07 回执经白名单档案重建；每轮 `roundKey=sha256(roundId)`、`sourceHash=sha256(canonical W07 receipt)`；线/目标/配置/测试身份以 SHA-256 稳定哈希映射为 `目标-线-前缀` / `检查项-线-前缀`，不按顺序猜身份；切换/重排轮次或重载档案不改变稳定匹配。
- 当前与历史分离：`currentProblem` 表示当前问题，`historicalRisk` 仅用于当前截止轮已有效通过但历史曾失败（含历史复发）的恢复记录；`evidenceGap` 表示覆盖/未复验/待复核。报告/界面/队列统一展示 `nature/natureLabel`、`currentState/currentStateLabel`、`historicalTags`，摘要计数含 `currentProblemCount`/`historicalRiskCount`/`currentFailureCount`。
- 失败类（不跨间隙）：先检查截止轮是否有效 failed/passed，只有线别上下文兼容且轮次/测试均为有效观测才能比较。窗口完整时：`new_failure`=截止轮失败且此前有效观测全部通过（有通过基线且此前从未失败）；`persistent_failure`=截止轮失败、历史已出现失败且首次失败后至该轮前未见有效通过（`fail→fail` 与 `pass→fail→fail` 均为连续失败）；`recurrence`=历史曾失败后出现有效通过再在截止轮失败（优先按复发判定，不按连续失败）；没有通过基线不判新增。**缺测/跳过/无结果/不兼容轮次不得过滤后拼接**：窗口不完整时截止轮失败判 `current_failure`（当前失败，P0），原因包含 `current-failure`/`incomplete-history` 并注明不宣称新增回归/连续失败；单轮失败同样判 `current_failure`（`no-prior-observed`），明确当前失败/待复验；单轮通过不编造稳定/恢复结论。
- 当前恢复与历史复发：窗口完整且截止轮通过时，历史曾失败判 `recovered`（当前恢复，历史风险，P3，动作明确不代表当前失败）；若曾出现失败→通过→再次失败→当前通过，追加原因 `historical-recurrence` 与历史标签，仍保持 `currentState=passed`、`currentProblem=false`，不冒充当前失败；窗口不完整时截止轮通过只判 `unverified`，不误判恢复。
- 变慢类与恢复后检测：相邻有效通过轮次耗时为有限正数；增幅 ≥30% 且绝对增加 ≥0.5 ms 记为一次变慢转换；末尾连续 ≥2 次变慢转换为 `persistent_slowdown`（持续变慢），仅末尾 1 次为 `new_slowdown`（新增变慢）；未计时/无效耗时记 `unverified`。对早期失败后恢复的测试，继续对截止轮连续通过段检测近期变慢并作为当前问题（`post-recovery-slowdown`）与历史恢复风险并列，绝不由 `recovered` 掩盖持续变慢。
- 上下文兼容：同线比较要求目标标识、配置、目标类型、来源归属、适配器版本、目标版本指纹/目标哈希、资源采样口径（是否可用及 scope/method/单位/CPU 基准/逻辑核数）一致；任一变化将相关测试与整线标记 `review_needed`（待复核），不跨间隙误报稳定/恢复/退化；外部脱敏协议 V/T/D 线标 `external-protocol`，不计入内置采集。
- 覆盖/缺口：主覆盖 A/R/H/iOS 缺席、未运行、不完整、跳过、无测试记 `coverage_missing`（覆盖缺失）；测试缺项、跳过、历史不完整记 `unverified`（未复验）；V/T/D/W 未接入列已知缺口（`not-integrated`/`w-self`），不计失败/恢复/退化；失败定位截断仍保留完整失败计数/测试状态并显式说明。
- 合成演示：`synthetic-protocol` 轮次不混入实测档案；真实 `findings/counts` 始终为空，演示结果单独放 `demo` 并全部标 `demo=true/excludedFromReal=true`，界面横幅与报告明确合成非实测，不误报真实通过/恢复/退化。
- 相同时间/空数据/单轮/无效选择：同时间按 `roundKey` 稳定排序；空档案/无效选择不输出发现、禁用报告导出；基线晚于截止无发现；截止轮之后数据不进入 findings/timeline/verification/趋势轮次；单轮实际失败判当前失败/待复验，单轮通过无发现且 `comparisonAvailable=false`。

### 版本化档案格式、独立 Schema 与命令

- 版本化档案：`format="u-aetheria-w08-quality-archive"`、`formatVersion="1.0"`、`rules.rulesVersion="w08-rules/2"`，独立 Schema：`schema/w08-quality-archive-v1.schema.json`（与 W07/基础 v1.0 分离，支持 0–24 轮、稳定哈希/别名、`rules`、`projectSummary` 独立快照含 `syntheticDemo`、完整 `targetCommit`）；本地检查输入摘要形状：`schema/w08-local-checks-summary-v1.schema.json`（真实 10 字段形状兼容，可选 `w08_synthetic_demo: true` 显式演示标识）。运行时由 `assets/workbench-core.js` 的 `parseW08ArchiveText`/`w08ValidateArchive`/`parseW08LocalChecksSummaryText` 做严格键白名单、来源/kind 互斥、别名公式、资源/计数/枚举/时间/哈希闭合校验，错误仅返回脱敏计数/固定文案。
- 一键体验样例（可直接加载）：`data/w08-synthetic-history.json`（4 轮合成故障样例，覆盖新增失败/连续失败/修复后复发/当前恢复（历史风险）/持续变慢/覆盖缺失/未复验/待复核，全部合成非实测）；`data/w08-local-checks-synthetic.json`（真实 `local_checks.py` 10 字段形状的合成 4 组通过摘要，含 `+00:00` 与 6 位小数，并带显式 `w08_synthetic_demo: true`，因此始终明确标记合成演示、真实就绪为否，不硬编码特定 SHA）。
- 持续开发命令（一次命令新建/追加真实 W07 采集并生成新档案+报告，拒绝覆盖既有文件/报告目录与重复轮次；输出只能是 `spikes/workbench/evidence` 真实目录下新文件/新子目录且原子发布/失败清理）。`collect` 在写出新档案/报告后评估**本轮**采集质量：主覆盖 A/R/H/iOS 完整通过 => `ok=true`、退出码 0（已知 V/T/D/W 未接入缺口与纯性能抖动/变慢发现不阻断）；出现实际失败、超时、中断/输出不完整、跳过或无测试 => 仍保留新档案与报告，但输出 `ok=false`、`collectionQuality.status`（failed/incomplete/skipped/no-tests）、`roundQualityStatus`、`exitCode=2` 并以 2 退出，适合无人值守告警；参数/校验/IO 失败退出 1 且不写出；SIGINT/SIGTERM 取消清理临时目录并以 130/143 退出不写出。
```bash
node spikes/workbench/tools/w08-quality.mjs collect --out spikes/workbench/evidence/<新档案.json> --report-dir spikes/workbench/evidence/<新报告目录>
node spikes/workbench/tools/w08-quality.mjs collect --from spikes/workbench/evidence/<既有档案.json> --out spikes/workbench/evidence/<新档案.json> --report-dir spikes/workbench/evidence/<新报告目录>
node spikes/workbench/tools/w08-quality.mjs archive --receipt <W07回执.json>... --out spikes/workbench/evidence/<新档案.json> --report-dir spikes/workbench/evidence/<新报告目录> [--summary <summary.json>] [--target-sha <完整GitSHA>]
node spikes/workbench/tools/w08-quality.mjs report --archive spikes/workbench/evidence/<档案.json> --report-dir spikes/workbench/evidence/<新报告目录> [--summary <summary.json>] [--target-sha <完整GitSHA>] [--baseline 轮次-01] [--cutoff 轮次-02]
node spikes/workbench/tools/w08-quality.mjs validate --archive spikes/workbench/evidence/<档案.json>
```
- 只读项目级本地检查 CLI（直接读取 `--summary` 显式指定的普通文件，允许 SSD1 外部证据普通文件，不扫描同目录、不读取附属日志、不写任何文件；输出 JSON 或 Markdown 到标准输出）。目标必须是完整 40/64 位 Git SHA；短前缀被拒绝；合成演示摘要明确不就绪；就绪只表达声明字段完整度、不授予合并结论：
```bash
node spikes/workbench/tools/w08-local-checks.mjs --summary /Volumes/SSD1/<明确证据目录>/summary.json --target-sha <完整40/64位GitSHA>
node spikes/workbench/tools/w08-local-checks.mjs --summary /Volumes/SSD1/<明确证据目录>/summary.json --target-sha <完整40/64位GitSHA> --format markdown
```
真实 `scripts/local_checks.py` 原始 10 字段 summary 由该命令直接分析；`data/w08-local-checks-synthetic.json` 已带显式演示标识，用于体验合成演示非就绪语义，不冒充真实声明。
- 输出边界：`tools/w08-io.mjs` 校验 `evidence` 根目录为工作台真实目录（拒绝自身/父级符号链接越界）、输出为直接子新 `.json` 或新目录、拒绝受保护命名 `w05-long-*`/`w06-independent*`/`w07-independent-*`/`w08-independent-*`/`w09-independent-*`、既有目标拒绝覆盖（原子发布）；输入显式普通文件拒绝符号链接/目录/设备/超限；错误脱敏不含路径/哨兵。未改动正式长测、独立历史档案或其他线文件。

## W09 无人值守本地巡检与告警生命周期

W09 把 W07 白名单真实采集、W08 脱敏质量/档案与告警生命周期、按 UTC 日汇总的脱敏日报串成本地前台有界巡检：默认一次运行，支持显式间隔与有界次数，不安装常驻任务、不联网、不执行输入命令。运行产物只写入 `spikes/workbench/evidence/` 真实目录下的新子目录（暂存后原子发布、拒绝覆盖），合成演示与离线回放严格与实测隔离。

### 入口、视图与操作

- 工作台顶部新增「巡检告警」按钮 `#w09OpenTopBtn` 与紧凑入口条 `#w09Entry`（保留 W01–W08 入口与 4 个本地 `<script>`，无 `<a>`/内联/外链）；面板 `#w09Panel` 离线只读、仅内存，不自动导入、不扫描目录、不保存。
- 显式操作：导入 W09 巡检状态 JSON 或按日日报 JSON（单份 ≤6 MiB；状态 ≤2 MiB；严格白名单校验，错误脱敏且保留当前状态）、一键载入合成演示样例（`data/w09-synthetic-patrol-state.json` 与核心构造一致）、清空、返回工作台。
- 总览显示来源（本地脱敏实测/离线回放/合成演示）、明确 UTC 日期选择、基线状态与版本、巡检健康、问题数/去重合并/恢复/复发/覆盖缺失/仍需跟进/确认回归/单次抖动消退/当日复验等摘要；**所选 UTC 日的展示、摘要、健康、基线、复验与证据严格按该日日末（`asOfCutoff`）事件快照还原，不包含未来告警、未来恢复/复发、未来复验、未来抖动消退或未来最近状态**。历史因裁剪/旧格式无快照不足时明确显示 `historyRestorable=false`、原因与不可还原告警数，并按可证事件保守显示（不回填未来值）；日报 JSON 内嵌的 `state` 明确标注为完整当前状态快照（`stateSnapshotNote`），仅供回读/切日，不参与当日报表展示/汇总。合成演示显示显著横幅，明确模拟复验 `executed=false`、`excludedFromReal=true`，不冒充真实执行或合并结论。
- 告警列表按稳定身份去重，支持线别/状态/类型/关键词筛选与重置；详情显示脱敏稳定身份键、初判与当前状态、阻塞缺口、截至所选日末状态说明、可操作复核建议、初判/复验前后对照表（耗时、基线中位数、复验结论、执行来源、原因）和证据追溯（轮次别名/轮次键/sourceHash/失败与日志引用/目标与测试别名）；缺口区显示数据缺口、历史还原可完整性、比较提交/跨提交授权信息（固定基线完整提交与当前轮次完整提交）与 V/T/D/W 已知未接入缺口（非失败、非告警）；轮次表逐轮标注真实 W07 采集、离线回放（未执行）或合成演示（模拟）。**复验通过不会抹除测试失败初判；缺测、不兼容、跳过、空结果、超时、未接入线别均不作为恢复依据；不兼容版本/口径下仍保留实际当前失败/缺测告警与限次复验，但不做历史对比/恢复/性能结论**。
- 导出仅显式点击触发：固定脱敏文件名 `w09-daily-<UTC日期>.redacted.md`、`w09-daily-<UTC日期>.redacted.json`、`w09-patrol-state.redacted.json`；JSON 日报内嵌同 `stateFingerprint` 的完整状态，可重新导入回读（回读时由核心重算日报并逐字段比对，摘要/状态/未知字段篡改均拒绝）。导出物与 UI 仅含白名单脱敏字段，不暴露原始测试名、路径、日志、命令或环境；窄屏 390px 无横向溢出，键盘 Tab/Enter/Space/筛选/导出可用。

### CLI：模式、参数与退出码

```bash
# 默认真实一次前台巡检（只运行 W07 白名单采集；自动写入 evidence 新目录）
node spikes/workbench/tools/w09-patrol.mjs
# 真实短间隔多轮有界巡检（显式间隔；可指定新输出目录/状态延续/复验上限/UTC 日报日）
node spikes/workbench/tools/w09-patrol.mjs --runs 3 --interval-ms 1000 --retests 1 --out-dir spikes/workbench/evidence/<新目录>
node spikes/workbench/tools/w09-patrol.mjs --runs 1 --retests 0 --from spikes/workbench/evidence/<上次目录>/w09-patrol-state.redacted.json --out-dir spikes/workbench/evidence/<新目录>
# 显式跨干净提交比较：状态固定基线完整 SHA 必须匹配 --baseline-sha，且基线与当前工作树均干净（仍校验目标/配置/资源口径）
node spikes/workbench/tools/w09-patrol.mjs --runs 1 --retests 0 --from spikes/workbench/evidence/<固定基线目录>/w09-patrol-state.redacted.json --baseline-sha <固定基线完整40/64位GitSHA> --out-dir spikes/workbench/evidence/<新目录>
# 离线回放：导入 W08 脱敏档案或既有 W09 状态（不执行采集；归档历史不绑定当前 Git 提交）
node spikes/workbench/tools/w09-patrol.mjs --mode replay --archive spikes/workbench/evidence/w08-real-archive-3rounds.json --out-dir spikes/workbench/evidence/<新目录>
node spikes/workbench/tools/w09-patrol.mjs --mode replay --state spikes/workbench/evidence/<目录>/w09-patrol-state.redacted.json --date 2026-12-19 --out-dir spikes/workbench/evidence/<新目录>
# 合成演示（模拟复验，非实际执行；严格隔离）
node spikes/workbench/tools/w09-patrol.mjs --mode synthetic --out-dir spikes/workbench/evidence/<新目录>
```
- 参数：`--mode real|replay|synthetic`（默认 `real`，默认 `--runs 1` 一次运行）；`--runs 1..8`；`--runs>1` 必须显式 `--interval-ms 100..600000`（串行限频）；`--timeout-ms 500..60000` 传给 W07 单轮采集超时；`--retests 0..2`（默认 1，仅当轮真实异常时最多实际复采次数，不递归触发，且复用 W07 白名单采集；**每次复验前重新判定是否仍需复采：异常已未复现/不兼容即停止剩余复验，仍异常或无效不完整才在预算内继续**）；`--baseline-sha <完整40/64位小写/十六进制SHA>`（真实模式显式跨干净提交比较授权；必须与状态固定基线提交精确匹配、基线与当前工作树均干净且可验证，不接受短前缀/合成/回放；默认不自动跨提交或信任脏树/未知版本；仍按目标/配置/资源口径校验）；`--from` 延续脱敏状态（真实模式拒绝合成状态；回放 `--archive` 可沿用）；`--out-dir` 必须为 `evidence` 真实目录下新子目录（也可省略自动生成 `w09-patrol-<UTC时间>-<随机>`）；`--date` 明确 UTC 日报日（默认最新巡检日，无记录日如实显示缺口）；`--task-id` 同任务互斥锁标识（默认 `default`）。回放模式二选一 `--archive`/`--state`，不接受 runs/interval/timeout/retests/`--baseline-sha`；合成模式拒绝外部状态/档案与 `--baseline-sha`。真实模式日志/状态不含绝对路径、原始输入名或哨兵。
- 退出码：`0` 完成且无真实待跟进告警（离线回放/合成演示不冒充实际执行）；`2` 完成且存在真实待跟进告警（状态/日报已写入）；`1` 参数/输入校验/状态/IO/基线错误（不写半成品、既有证据不变）；`75` 同一 `task-id` 并发重入被任务锁拒绝（锁为 `evidence/.w09-patrol-lock-<task-id>.json`，进程正常/错误/信号均清理，不自动删除异常残留锁）；`130/143` SIGINT/SIGTERM 取消（杀死子进程组、清理暂存与任务锁、不发布半成品目录）。输出先写 `evidence/.w09-tmp-*` 暂存目录，全部成功后原子重命名为新输出目录，新目录 0700/文件 0600；失败/取消清理暂存，不覆盖用户或其他证据，不清除历史 `w05-long-*`/`w06-independent*`/`w07-independent-*`/`w08-independent-*`/`w09-independent-*`。stdout 仅输出机器可读 JSON 摘要（模式、是否执行、是否关注、退出码、UTC 日与 `asOfCutoff`、历史可还原性、基线、比较提交/跨提交授权、**按所选日截止的**告警汇总/当前跟进数、缺口、knownGaps、文件名、实际写出字节 `fileBytes`、`evidence/<目录名>`；真实模式另含实际执行轮次数、复验实际次数与每轮真实版本集合），错误只输出固定脱敏 stderr。写出前按实际 UTF-8 字节校验状态 ≤2 MiB、日报 Markdown/JSON ≤6 MiB，并在暂存目录逐文件校验实际字节与回读一致；超限/不一致安全失败并清理暂存，不留下半成品。
- GitHub/本地版本：真实模式每轮（含每次复验）**采集前后**都用固定只读 `git -C <repo> rev-parse HEAD` 与 `git -C <repo> status --porcelain --untracked-files=normal` 记录当前树完整 40 位提交与脏状态（查询失准则标 `git-worktree-unavailable` 并显示缺口，不伪造提交）；若同一轮采集前后提交或脏状态变化，本轮版本不可靠，CLI 以退出码 1 安全停止、清理暂存/锁且不写出半成品；跨轮次版本变化时按该轮真实版本记录，默认保守判不兼容（不推断恢复/不做性能与历史对比结论），仅显式 `--baseline-sha` 完整匹配固定基线且两边干净工作树时可跨提交比较（仍校验目标版本/配置/资源口径；报告/状态/UI/CLI 明确列出固定基线与当前轮次两个完整提交及跨提交授权标记）。离线回放归档使用 `replay-archive-unbound`/`replay-synthetic-unbound` 且 `gitCommit=null`，历史轮次绝不凭空绑定当前提交，也不能借 `--baseline-sha` 冒充跨提交；合成演示为 `synthetic-demo`。每轮记录来源/版本/执行标记，基线快照版本与样本轮次一致（忽略 `capturedAt` 时间戳）。

### 规则 `w09-rules/1`：基线、防抖、复验与告警生命周期

- **固定稳健基线与版本/口径兼容**：前 3 轮完整兼容通过的真实/回放（或合成演示）样本收集为基线队列并固定（`baselineRuns=3`），此后跨运行保持、不自动滚动，基线参考轮次与样本轮次保留；基线收集期间首批/中段出现异常或复验只保留告警与复验证据，不把失败/不完整轮次计入基线样本，后续连续干净通过样本补足 3 轮后才固定；版本（Git 提交/脏状态）、目标标识/版本、适配器、配置、资源采样口径变化记兼容性告警并阻塞旧告警恢复，不兼容轮次不推断恢复或性能对比；**不兼容轮次仍检查实际当前失败/缺测/跳过并保留对应 failure/coverage_missing 当前告警与限次复验资格（分类 `current_failure`、原因含 `incompatible-no-comparison` 与版本/口径原因，不用于跨不兼容历史对比结论）**；`insufficient-baseline`（某测试基线有效耗时样本 <3）记录数据缺口，不判定性能退化；W08 项目级 summary 与分线巡检语义隔离，不参与告警、不授予合并/发行结论。
- **性能防抖与稳健统计**：仅对通过且耗时有效的测试与固定基线中位数比较；必须同时满足相对 `>=30%` 且绝对 `>=0.5 ms` 双阈值才记异常；单次异常创建「待确认」告警（`confirmed=false`，非确认回归），下一独立轮次再异常或实际复验仍异常才升级「持续」确认回归；单次抖动在独立正常轮次后标「恢复」且 `transientNoise=true`、不计确认回归；复验正常不升级确认也不标恢复，保留初判与结果。
- **失败判定与生命周期（最近连续可比证据窗口）**：从当前轮沿时间回溯取**最近连续可比有效窗口**（直到最后一个屏障：缺测/跳过/无结果/无效/版本或目标口径不兼容/容量裁剪起点），不跨缺口拼接连续失败/复发/恢复；窗口内失败按新失败/持续失败/复发/当前失败分类（与 W08 同类保守语义；缺口后首个失败只列当前失败并待确认，不称连续失败；缺口后重新出现的新失败与后续有效恢复可按最近窗口重新判定，不再因 `prunedRounds>0` 或旧缺测永久污染后续独立问题），并在 `run.gaps`/`initialJudgement.reasonCodes` 保留 `incomplete-history`/`history-pruned` 等缺口提示；测试失败首次为「待确认」，独立重复或复验仍异常为「持续」；有效完整通过可「恢复」并保留历史，恢复后再异常为「复发」（保留初判/稳定身份/次数/首末时间/复发计数）。失败后缺口/跳过期间不推断恢复；缺口前旧异常需在最后屏障后积累足够连续有效通过证据才可恢复（默认 `confirmSamples=2`），缺口后新出现并再次失败的告警在随后无屏障有效通过可恢复；容量裁剪后旧证据不可见时按窗口保守处理并保留裁剪缺口。
- **自动复验**：仅针对当轮真实异常（failure/slowdown/coverage_missing 活动告警；兼容性不触发），默认最多 1 次、规则硬上限 2 次实际 W07 采集（`--retests 0..2`），串行执行、不递归；**每次复验前重新检查关联异常是否仍需复采：最近复验结论为未复现（`not-reproduced`）或版本不兼容（`incompatible`）即停止剩余复验，仍异常（`still-anomalous`）或无效不完整（`inconclusive`）才在预算内继续**，实际复验次数、告警 `retestSummary`、状态、报告 `dayRetestCount` 与 CLI `executedRetestRuns`/退出码保持一致；复验结论区分仍异常/未复现/无效不完整/不兼容，记录初判与每次复验（含轮次/时间/耗时/执行来源/原因），**测试失败初判不会被复验通过抹除**；**复验轮是完整 W07 白名单采集，若出现不相关失败/缺测/跳过，除关联告警复验结果外还会保留对应当前失败/覆盖告警（`retest-extra-failure`/`retest-extra-coverage`），不悄悄当作全绿，不触发新复验递归，使报告汇总与退出码保持非全绿（exit 2）**。合成演示中的复验为模拟 `simulated-demo`/`executed=false`；离线回放不执行采集；真实模式仅在真实异常时实际复采（自动化用受控合成/回放覆盖复验规则，真实短间隔巡检为干净通过无异常，未在实际 W07 故障上触发真实复验）。
- **稳定身份、合并、幂等与跨批**：`identityKey = sha256(type + line + targetKey + testKey)`，`alertId=告警-<线别>-<前8位>`，不按显示名合并、不混线（同一测试 ID 跨线也是两个身份）。重复异常观测合并到同一告警并递增次数/更新首末时间/事件日志；同一轮次键同内容重复输入幂等跳过（状态字节不变、不重复计数），同键不同内容拒绝；`--from` 状态跨批/跨日延续；日汇总使用 UTC `YYYY-MM-DD`，**日报按所选 UTC 日末（`asOfCutoff=day+T23:59:59.999Z`）从事件快照还原当日已知告警状态/当前观测状态/分类/出现与确认次数/复发与抖动消退/阻塞与恢复引用/每次复验/证据引用/更新与首末时间**，只展示当日或此前已知告警，汇总 `alertsTotal`/仍需跟进/待确认/持续/恢复/复发/覆盖缺失/确认回归/抖动消退/状态累计出现次数、巡检健康、基线时点版本/样本轮次、执行来源与已知缺口均按日截止；无巡检日期显示 `no-patrol-runs` 数据缺口，不冒充连续在线观测；历史因事件/轮次/告警裁剪或旧格式事件无快照不足时，标记 `historyRestorable=false`、`historyRestoreIssues`、`historyRestoreNote`、不可还原告警数及 `history-unrestorable` 缺口，不从未知历史/未来回填；告警明细带 `asOfRestorable`/`asOfHistoryIssues`/`asOfHistoryNote`。
- **状态与缺口**：`pending` 待确认、`persistent` 持续、`recovered` 恢复、`recurrence` 复发、`coverage_missing` 覆盖缺失（另有兼容性告警与待确认/持续状态）；V/T/D/W 未接入/未运行只列 `knownGaps`（非失败、非告警），主覆盖缺失/跳过/不完整/无测试/无效耗时为数据缺口或覆盖告警；`fallback` 兼容性告警、阻塞恢复原因、裁剪缺口（`history-pruned`）均显式展示。
- **容量边界**：内嵌脱敏档案最多 24 轮（优先保留固定基线轮次与最新轮次，超出裁剪并记录 `prunedRounds`）、最多 160 条告警、480 条事件、单告警最多保留 6 条复验记录；状态**实际写出序列化 UTF-8 字节**上限 2 MiB（`w09SerializeState`/裁剪循环按 pretty 序列化字节约束，解析文本按实际字节拒绝超限）、日报 JSON/Markdown 与实际写出上限 6 MiB；CLI 在暂存目录逐文件校验实际字节与回读一致，仍超限则脱敏失败并清理暂存（不写出半成品/不留锁）；退出码/报告/UI 明示裁剪缺口与 `historyRestorable`，不假装完整历史。

### 版本化格式、独立 Schema 与样例

- 状态：`format="u-aetheria-w09-patrol-state"`、`formatVersion="1.0"`、`rules.rulesVersion="w09-rules/1"`、`timezone="UTC"`、`sourceMode=redacted-local|synthetic`；独立 Schema `schema/w09-patrol-state-v1.schema.json`。核心 `assets/workbench-core.js` 导出 `parseW09StateText`/`w09ValidateState`/`w09SerializeState`/`w09ApplyReceipt`/`w09ApplyArchive`/`w09RetestEligible`/`w09BuildDailyReport`/`parseW09DailyReportText`/`w09SerializeDailyReportJson`/`w09RenderDailyMarkdown`/`w09BuildSyntheticState`，严格白名单键、身份哈希公式、枚举/时间/UTC 日期/版本来源/事件序列/计数器/嵌套压缩/大小限制闭合校验；**事件日志扩展记录告警可变快照（状态/计数/确认/恢复引用/分类/阻塞/首末更新等）、证据引用与每次复验记录，新增 `blocked` 事件转换**（核心兼容旧 13 键事件并保守标记其按日快照不可还原）；状态内嵌 W08 脱敏档案固定 `projectSummary=null`/`targetCommit=null`，不携带 W08 项目摘要或合并结论。
- 日报：`reportType="u-aetheria-w09-daily-report"`、`formatVersion="1.0"`、`deterministic=true`、`day=YYYY-MM-DD`、`timezone="UTC"`，独立 Schema `schema/w09-daily-report-v1.schema.json`；包含 `asOfMode="utc-day-end"`、`asOfCutoff`、`historyRestorable`、`historyRestoreIssues`、`historyRestoreNote`、`unrestorableAlertCount`、`stateSnapshotNote`、`comparisonCommits`（固定基线/当前轮次完整提交与跨提交授权）、`stateFingerprint`、按日截止的基线/巡检健康/汇总/告警详情（含初判/复验/证据/建议/日快照还原标记）/当日恢复复发复验/轮次/数据缺口/已知缺口/限制，以及明确标注仅供回读/切日的 `state` 完整当前状态快照；回读校验重算并比对全量字段，Markdown 确定性由同结构渲染（展示字段按日截止，完整状态快照另注）；CLI stdout/JSON/Markdown/UI 使用同一核心日截止口径。样例 `data/w09-synthetic-patrol-state.json`（9 轮/2 UTC 日/25 条事件/8 条告警，覆盖待确认单次性能抖动、持续确认回归、失败待确认→复验通过不抹除→持续→恢复→复发、线覆盖缺失恢复、测试覆盖缺失、目标版本兼容性待复核、单次未复现复验及模拟复验；全部合成非实测）。
- 仅支持当前 macOS Node/Chrome 环境与本地 `file://` 页面；日常测试用受控时钟/合成/注入回执覆盖失败复验、性能噪声、兼容性/缺测/跳过、状态延续/幂等/恢复/复发、跨日统计、并发锁/取消/输入安全；真实短间隔多轮巡检为 W07 白名单 A/R/H/iOS 小型套件干净运行，不代表整线/全项目、不替代正式长测；未做常驻调度/长测/真实故障注入或断电恢复，真实异常自动复验路径由受控合成/回放覆盖，W07 实时故障未在生产目标注入。

## W10 工程质量门禁与自动化决策中心

W10 把 W09 真实巡检/按日日报、四组 `scripts/local_checks.py` 项目检查摘要、版本化策略、可配置性能/资源预算与限时已知问题豁免串成离线只读本地门禁：输入现有证据后立即看出本次提交会因何阻断、如何复验解除、哪些已知问题获准限时豁免，以及相对上次报告是新增/持续/确证修复/复发还是未复验。**结果只作本地建议，绝不授予合并/发布/审批权限，现行四组本地检查与合并授权流程不变；不执行合并/发布、不安装 Git hooks、不运行任意命令或项目脚本、不联网、不保存。** 真实与合成严格隔离，合成演示永不产生真实放行退出码 0。

### 入口、视图与交互

- 工作台顶部新增「质量门禁」按钮 `#w10OpenTopBtn` 与紧凑入口条 `#w10Entry`（保留 W01–W09 入口、4 个本地 `<script>`、无 `<a>`/无内联样式/无外链）；面板 `#w10Panel` 离线只读、仅内存，不自动导入、不扫描目录、不持久化。
- 显式操作：导入多份证据/策略/豁免 JSON（`w10FileInput`，按格式自动识别四组本地检查 summary、W09 状态或按日日报、W10 策略、W10 豁免声明；单份 ≤6 MiB、合计 ≤8 MiB，整批校验原子拒绝并保留当前状态）、单独「导入上次 W10 报告」（`w10PreviousInput`，回读校验后用于跨报告复核）、载入合成演示样例（运行时由核心确定性构造，不固化大快照/长哈希）、重新评估、清空。
- 模式选择（`precheck` 提交前预检仅开发参考 / `merge` 合并前本地评估）、策略选择（默认 `w10-default-local-gate` / 严格 `w10-strict-local-gate` / 导入自定义策略）、显式目标完整 Git SHA 输入（40/64 位，不接受短前缀/通配）与重新评估；决策摘要显示通过/警告/阻断/证据不足、退出码、评分/等级、评分构成、风险计数、V/T/D/W 已知缺口、本地四组状态、项目级与跨线风险摘要；合成演示/非真实证据显示显著横幅且不产生 exit 0。
- 告警式发现列表支持线别/严重度/类别/关键词筛选与重置；每条显示稳定编号（`W10-XXXXXXXX`，基于规则/线/范围/对象键稳定）、严重度、线别、规则、标题、实测/阈值、豁免与跨报告复核标记、处置与复核建议；详情区显示完整事实、原始/有效严重度、证据定位（轮次别名/告警/分组标签，不含路径或原始日志）、豁免标识与复核建议；详情「查看详情与证据」/关闭与筛选均支持键盘。
- 豁免审计区列出每条本地声明的规则/线/对象/范围/目标完整 SHA/有效期/原因、状态（生效应用/未匹配/过期/尚未生效/无效/冲突）、有效期剩余与到期提醒、应用发现编号及无效代码；明确本地声明不代表真正审批、豁免不改变原始事实、到期自动失效。跨报告复核区显示新增/持续/确证修复/复发/未验证计数与逐项原因/证据。证据定位区显示本地摘要四组状态/时间/目标/checkout/合成标记、W09 所选 UTC 日/日末切片截止（仅切日）/执行来源/新鲜度实际目标主巡检执行时间与年龄（不再用日末 cutoff 造成同日负年龄）/目标初始轮次与复验分立/合法固定基线与历史参照参考轮次/无效轮次/活动/恢复告警/缺口/已知缺口/指标观测、策略/预算与比较提交/跨提交授权；跨报告区显示严格新证据判定原因与说明。
- 导出仅显式点击触发：固定脱敏文件名 `w10-gate-report.redacted.md` 与 `w10-gate-report.redacted.json`；JSON 内嵌**归一化输入切片**（策略、W08 摘要快照、W09 所选日末证据切片、豁免声明、上次报告上下文；**不嵌入 W09 完整状态/未来轮次/原始日志/路径/账号/密钥**），回读时由核心按内嵌输入确定性重算并逐字段比对与指纹校验，篡改/未知字段/超限拒绝且保留当前状态。窄屏 390px 可换行无横向溢出；零外部网络/零存储/零动态 HTML/CSP 校验通过。

### 只读本地 CLI：命令、输入与退出码

```bash
# 提交前预检（默认 precheck；显式完整目标 SHA，按显式评估时刻/当前 UTC 时钟）
node spikes/workbench/tools/w10-gate.mjs \
  --local-summary spikes/workbench/evidence/<本地检查summary.json> \
  --w09 spikes/workbench/evidence/<W09状态或按日日报.json> \
  --target-sha <完整40/64位目标GitSHA> --mode precheck --now <UTC ISO时间> --format json

# 合并前评估 + 自定义策略/限时豁免/上次报告跨报告复核；可选 --out-dir 原子写新证据目录
node spikes/workbench/tools/w10-gate.mjs \
  --local-summary <summary.json> --w09 <W09状态或日报.json> --w09-day <YYYY-MM-DD> \
  --policy data/w10-policy-example.json --waivers <本地豁免声明.json> --previous <上次W10报告.json> \
  --target-sha <完整SHA> --mode merge --now <UTC ISO时间> \
  --out-dir spikes/workbench/evidence/<新目录>

node spikes/workbench/tools/w10-gate.mjs --help
```

- 参数：`--local-summary <路径>`（`scripts/local_checks.py` 原始 10 字段 summary.json，兼容 W08；合成演示需 `w08_synthetic_demo:true`）；`--w09 <路径>`（W09 状态或按日日报 JSON；日报输入固定使用所选日报 day 的日末快照字段，不能用未选日/未来内嵌完整状态，`--w09-day` 仅用于状态输入且不可改选日报日）；`--policy <路径>`（省略用内置默认策略，示例 `data/w10-policy-example.json`）；`--waivers <路径>`；`--previous <路径>`（只读回读校验后的上次 W10 报告）；`--target-sha <完整40/64位SHA>`（**必填**，短前缀/通配拒绝）；`--now <UTC ISO时间>`（评估时钟，默认当前 UTC 时间；可控时钟用于复验/测试）；`--mode precheck|merge`（默认 `precheck`）；`--format json|markdown`（默认 json）；`--out-dir <evidence/新目录>`（可选；拒绝覆盖/受保护命名 `w10-independent-*`/越界/符号链接；暂存后原子发布，文件 0600/目录 0700，写出前实际字节与回读校验，报告 ≤4 MiB）。全部输入为显式普通文件，拒绝符号链接/目录/设备/超限，不扫描同目录，不执行项目脚本或任意命令，不联网；错误脱敏不含路径/哨兵。
- 输出与退出码（JSON 同时含 `decision` 与 `exitCode`，stdout 输出完整报告；错误 stdout 为空且 stderr 固定脱敏前缀 `W10 门禁评估失败：`）：
  - `0` / `pass`：通过（仅本地建议，不授予合并权限；合成/演示永不通过；需真实四组通过、真实目标 W09 完整有效且预算达标）；
  - `10` / `warn`：警告（存在未确认性能变慢、已豁免/即将到期豁免、预检过期警告等；豁免不改变事实且不算修复）；
  - `20` / `blocked`：阻断（硬性本地组失败/矛盾、真实测试失败、版本/目标/脏树/未来/过期完整性、兼容性、覆盖率缺口之外的定义性阻断、硬规则越权等）；
  - `30` / `insufficient`：证据不足（缺四组摘要/组缺失或未运行、W09 缺失/未执行/离线回放/合成演示/错 SHA/脏树/缺测/基线未固定/历史不可还原、预算指标缺失/单位或范围不兼容等）；
  - `1`：参数、输入文件、策略/豁免/报告校验或 IO 错误（不写半成品；错误脱敏）；
  - 决策优先级：存在未豁免阻断 → `blocked`；否则存在未豁免证据不足 → `insufficient`；否则存在警告/已豁免/到期提醒 → `warn`；否则 `pass`。硬阻断最终风险评分归零，证据不足上限 59 分，缺项不得分且不得被其他得分/豁免抵消。

### 规则 `w10-rules/1`：本地检查、W09 截止证据、预算与评分

- **四组项目检查（hard）**：`contracts`/`synthetic`/`art-preview`/`native-workshop`。逐组识别声明缺失/结果未运行/失败退出码/信号、缺少脚本 SHA-256 指纹、声明与结果矛盾（results/scripts suite mismatch、clean_commit/checkout 不一致、时间倒置等来自 W08 分析）、目标完整 SHA 不匹配、起止头部不同/脏树、合成演示、过期（precheck 警告 / merge 阻断）与未来证据（始终阻断）；声明完整度不代表已核验实际日志/签名，W10 不重新运行脚本。缺少四组本地检查时即使 W09 完整通过也仍是证据不足，**W09 小型套件绝不替代全项目检查**。
- **W09 有效目标轮次/复验/历史基线分清（hard）**：只对所选 UTC 日末快照字段与所选日轮次对应的脱敏档案行数据做判定（状态输入先由 W09 核心按所选 UTC 日构建日末快照；日报输入不读取未选日/未来完整状态字段；历史输入按所选日当时的证据评估）；要求至少一个真实执行（`executed=true`、`synthetic=false`、版本来源 `git-worktree`、干净、提交精确等于目标完整 SHA）且采集质量通过、A/R/H/iOS 主覆盖完整、所有测试真实通过与行/测试状态正常的**目标主初始**轮次（非固定基线参考轮次）；复验轮次单列，不能替代初始轮次；离线回放/未执行/合成演示/错 SHA/脏树/时间错位/未来或过期/历史不可还原/缺线缺测/测试跳过或失败/兼容性问题均不得冒充真实通过；W09 告警按所选日状态处理：真实测试失败（待确认/持续/复发）阻断且不可豁免，性能变慢待确认仅警告，确认持续/复发变慢阻断但可按精确对象限时豁免，覆盖缺失/兼容性问题不可豁免，已恢复历史保留记录且可作为同目标同策略下的当前通过证据（要求快照可还原）；V/T/D/W 为既有已知缺口（非失败、非告警、不计分、不冒充覆盖，始终明确列出并说明 W09 只代表小型套件）。
- **W09 新鲜度（按真实目标主巡检执行时间）**：新鲜度以最新一条真实有效目标提交主巡检**初始**轮次的 `generatedAt` 实际执行时间计算（账本记录 `freshnessAt`/`freshnessAgeHours`/`freshnessAgeMs`/`freshnessStale`/`freshnessBasis=latest-valid-target-main-initial-run`），UTC 日末 `asOfCutoff` 仅用于所选日切片，不再用日末 cutoff 计算年龄（避免同日负年龄）。错版本/脏树、固定基线/历史参照轮次、复验轮次、离线回放/未执行、合成/演示、未来轮次均不能刷新新鲜度；历史输入不采用未选日/后续日轮次。超过策略 `maxW09AgeHours` 严格边界（恰等于上限不算过期，+1ms 即过期）在 merge 为 `W09-STALE-EVIDENCE` 硬阻断、precheck 为警告；未来证据（超过策略未来偏移或晚于评估 UTC 日）为硬阻断且不能刷新新鲜度；未提供有效目标主轮次时新鲜度标 `unavailable`，不得以基线参考轮次冒充通过。
- **合法跨干净提交固定基线/历史参考轮次（严格限定）**：仅当 W09 明确授权跨干净提交（`comparisonCommits.crossCommit=true`、固定基线 `baseline.status=fixed` 且干净、`comparisonCommits.baseline.gitCommit` 精确绑定固定基线提交、`comparisonCommits.runs` 对当前目标提交 `crossCommitAuthorized=true` 且各版本干净），且当前所选日存在新鲜真实目标主轮次时，旧基线提交的同日归档轮次（干净、精确绑定固定基线、完整主覆盖/归档/采集质量通过、非未来）才可作为合法参考轮次（同日同提交固定基线轮次亦不计入目标主轮次）。参考轮次只作参考，**不计入当前缺证补齐、预算/时效或目标通过**，目标异常仍要求当前目标主轮次；未授权跨提交、错版本/脏树/未知版本、无实际目标主轮次或仅有复验轮次时严格拒绝（`W09-TARGET-MISMATCH`/`W09-BASELINE-VERSION`/`W09-DIRTY-TREE`/`W09-TARGET-RUN` 等阻断/证据不足）。
- **可配置性能/资源预算（`BUDGET-*`）**：策略可配置阈值/线别/严重度（默认 4 条：测试耗时 `ms` per-test ≤2000、平均 CPU `pct` per-line-run ≤80、峰值 RSS `MB` per-line-run ≤512、CPU 时间 `ms` per-line-run ≤60000；严格策略阈值更紧）。测试耗时来自所选日有效目标初始轮次档案测试 `durationMs`（按线/目标/测试聚合最坏值，同对象多次评估稳定编号）；CPU/RSS/CPU 时间来自所选日有效目标初始轮次行级 `resource`，要求 `rssUnit=MB`、`cpuBasis=logical-cpu-capacity-share`、逻辑核有效且资源 `scope` 在同一对象观测中一致；缺失、无效、单位/口径不兼容或范围不一致标记 `W10-METRIC-GAP` 缺口（`insufficient`，不可豁免、不补零、不计通过分、不得以其他预算通过抵消）；超出阈值生成预算发现（含稳定编号、线、目标/测试、实测值/单位/范围、阈值、严重度、证据轮次别名、处置与复核建议），策略预算或已确认 W09 性能回归可按精确对象申请限时豁免；本地检查摘要本身不含资源指标，缺失时按缺口处理。
- **限时已知问题豁免（显式本地声明，不代表真正审批）**：声明必须精确匹配规则（仅当前策略预算编号或 `W09-SLOWDOWN`）、线（仅 A/R/H/iOS，拒绝 ALL）、目标别名/测试别名（拒绝通配/ALL）、范围、完整目标 SHA、起止有效期（UTC ISO，时长不超过策略 `maxDurationDays`）、安全原因（拒绝路径/标记/控制字符），同一 waiverId 重复无效，同对象/版本/规则/范围重叠时间窗声明互相冲突均无效；硬规则（四组本地检查、版本/目标/脏树完整性、真实测试失败、覆盖/兼容性、历史不可还原、预算/指标缺口、未来/过期时间完整性、豁免审计告警）永不可豁免（越权声明判无效且原阻断仍在）；过期/尚未生效声明不生效；到期前 `reminderHours` 内产生 `W10-WAIVER-EXPIRING` 警告与提醒；豁免仅将有效严重度降为警告，保留原始严重度/实测事实/发现，不计为修复，预算分不得分，决策至少为 `warn` 而非 `pass`；有效但未匹配声明审计为 `not-matched`。
- **跨报告复核（严格时间链 + 新的有效复验证据）**：`--previous`/UI 导入上次 W10 报告须通过完整回读校验；上次报告 `evaluatedAt` 晚于本次评估时刻视为未来报告/时间倒流，禁止未来报告与时间链倒流，校验失败（CLI 退出码 1、UI 保留当前状态）；`chronicle` 时间链（`firstSeenAt <= lastSeenAt <= 上次报告 evaluatedAt`）亦校验。当前发现与上次报告/历史链对比：上次不存在当前出现 → `new`（新增）；上次存在当前仍存在 → `ongoing`（持续，即使当前豁免仍为持续不算修复）；只有**同目标/同策略/同对象**且由**时间严格晚于上次报告评估时刻的新鲜有效复验证据**支持时，当前仍出现才判 `recurrence`（复发，历史链须为已确证修复），当前消失才判 `confirmed-fixed`（确证修复）；当前报告必须完整有效（目标有效、四组本地检查有效齐全、W09 目标有效且新鲜真实目标主轮次、无关键缺测/指标缺口、非合成/演示），旧证据时间更早或相同（旧证据重放）、过期、未来、错目标、策略变化、关键缺测、合成/演示报告、换对象、仅豁免、未复验或恢复观测时间不晚于上次评估时刻均判 `untested`（未复验/未确认，附原因与说明），绝不伪造修复或复发。同一证据在相同/后续评估时刻重复评估允许且保持持续/无凭空修复；`chronicle` 保留历史链并拒绝篡改。
- **评分与跨线风险**：评分基础 100 分构成：四组本地检查各 10 分 + 本地完整性 15 分 + W09 有效目标轮次/基线/覆盖/历史 15 分 + W09 活动健康 10 分 + 预算合规 20 分（按预算条数均分）；缺失/无效/口径不兼容/超阈/仅豁免均不得分，不补零；每条有效警告（含已豁免降级/到期提醒/未确认变慢）扣 5 分（上限 100）；硬阻断最终得分 0（等级 `F`），证据不足上限 59 分（`D`），警告按分数 `B/C`，通过 `A`；跨线风险摘要按 A/R/H/iOS 活动发现与 V/T/D/W 已知缺口单列，并单列本地四组与项目级发现；任何单线通过/豁免/得分不能抵消硬阻断。

### 版本化格式、Schema 与报告回读

- 策略：`format="u-aetheria-w10-gate-policy"`、`formatVersion="1.0"`、`rulesVersion="w10-rules/1"`、`timezone="UTC"`、`policyId`、`freshness`、`waiver`、`budgets`（严格白名单键、预算编号唯一、指标/单位/范围组合闭合校验）；`policyFingerprint=sha256(canonicalStringify(策略基础字段))`。独立 Schema `schema/w10-gate-policy-v1.schema.json`；示例 `data/w10-policy-example.json`（与核心默认策略一致，无固化长哈希）。
- 豁免：`format="u-aetheria-w10-waiver-declarations"`、`formatVersion="1.0"`、`declarations`（≤60 条）；独立 Schema `schema/w10-waivers-v1.schema.json`（README 模板字段：`waiverId/ruleId/line/targetAlias/testAlias/scope/targetCommit/startAt/endAt/reason`）。
- 报告：`reportType="u-aetheria-w10-gate-report"`、`formatVersion="1.0"`、`deterministic=true`、`rulesVersion="w10-rules/1"`、`evaluatedAt`、`mode/modeLabel`、`decision/decisionLabel/exitCode`、`localAdviceOnly=true`、`mergeAuthority="not-granted"`、`precheckOnly`、`notice`、`targetCommit/targetStatus`、`policy`、`scoring`、`riskSummary`（含 `byLine/localSuites/projectWide/knownGaps`）、`findings`（稳定编号/键/规则/类别/线/范围/对象/原始与有效严重度/豁免/跨报告状态/实测/阈值/事实/证据/处置/复核建议）、`evidenceChecks`、`waiverAudit`、`crossReportReview`（含 `chronicle`）、`evidenceLedger`、`knownGaps`、`policyBoundaries`、`limitations`、归一化 `inputs` 与 `reportFingerprint=sha256(canonicalStringify(报告去指纹))`；独立 Schema `schema/w10-gate-report-v1.schema.json`。核心 `assets/workbench-core.js` 暴露 `w10DefaultPolicy`/`w10StrictPolicy`/`w10ValidatePolicy`/`parseW10PolicyText`/`w10SerializePolicyJson`/`parseW10WaiversText`/`w10NormalizeW09Input`/`w10EvaluateFromRawInputs`/`w10EvaluateNormalizedInputs`/`w10ValidateGateReport`/`parseW10GateReportText`/`w10SerializeGateReportJson`/`w10RenderGateReportMarkdown`/`w10BuildSyntheticBundle` 等；报告 JSON/Markdown 确定性由同结构渲染，回读校验重算全量字段并比对，容量上限策略 64 KiB、豁免 256 KiB、本地摘要 1 MiB、W09 按 W09 上限、W10 报告 4 MiB。归一化 W09 证据、豁免与上次报告上下文均做严格字段白名单/类型/上限/安全文本校验（拒绝未知字段、路径/URL/HTML 标记/控制字符、非法哈希/枚举/时间链、超限数组或嵌套），恶意或篡改输入在评估与回读阶段脱敏拒绝且不回显哨兵。


## W11 自动化工程验证流水线与统一任务编排中心

W11 将本树允许的真实任务串成前台有界、离线、只读证据链：项目级本地检查（仅实际运行 `scripts/local_checks.py synthetic` 组或显式导入既有 `summary.json`）、W09 真实 W07 白名单巡检（默认足够轮次：固定 3 轮基线 + 至少 1 次目标主巡检，支持既有真实状态延续与显式完整基线 SHA，异常复验由 W09 负责）、W10 真实门禁评估（支持 `precheck|merge` 与策略/豁免/上次报告传递）、脱敏归档与交付检查清单。**W11 不运行需联网/安装/改其他目录的其余三组，不递归运行完整 `run-acceptance.sh`，不运行任意命令或外部代码，不联网、不发送远端通知、不授予合并/发布/审批权限。** 真实执行与合成演示严格隔离；执行错误、检查失败、告警、证据不足、取消、跳过与完成分开记录；任何缺证/失败/取消/脏树不会被包装成绿色通过，非零真实退出码可追溯。恢复仅复用仍有效的原始检查/巡检结果，W10 门禁/归档/清单每次重跑；precheck 预检、人工 `--now` 时钟覆盖与缺少必要阶段的部分计划不得可交付；Git 状态在运行/恢复执行前与交付前双重核对完整 SHA、干净/脏状态及脏树内容指纹（相同 `dirty` 布尔不代表内容未变）；路径安全检查拒绝任意中间目录符号链接。

### 一键真实命令、只读计划预览与显式导入

以下命令在仓库根目录或 `spikes/workbench` 均可运行（输出路径相对 `spikes/workbench/evidence`；外部证据父目录必须是显式参数，**CLI 不硬编码用户名或本次证据路径**）：

```bash
# 1) 只读计划预览：校验版本化配置/DAG/越权字段，不执行、不写文件、不上锁
node spikes/workbench/tools/w11-pipeline.mjs plan \
  --config spikes/workbench/data/w11-pipeline-example.json --format json

# 2) 一键真实闭环（默认计划：synthetic 本地组 → 3 轮基线+1 目标主轮次 W09 → W10 门禁 → 归档 → 清单）
#    用显式环境变量传入仓库外真实目录（例如已预建的 SSD1 外部证据父目录；或平台显式临时父目录做隔离测试）
W11_EXTERNAL_PARENT="<仓库外已存在真实目录，不能是符号链接/仓库内/相对跳转>"
node spikes/workbench/tools/w11-pipeline.mjs run \
  --config spikes/workbench/data/w11-pipeline-example.json \
  --artifact-parent "$W11_EXTERNAL_PARENT" \
  --out-dir evidence/w11-run-<唯一名称>

# 3) 显式导入完整四组项目 summary、策略/豁免/上次 W10 报告，并覆盖模式/时钟/目标校验
#    注意：--now 人工时钟仅用于受控复验，清单 evaluation-clock 必选条会标 failed，绝不冒充当前可交付。
node spikes/workbench/tools/w11-pipeline.mjs run \
  --config spikes/workbench/data/w11-pipeline-example.json \
  --local-summary <既有 summary.json> \
  --policy spikes/workbench/data/w10-policy-example.json \
  --waivers <有限豁免声明.json> --previous <上次 W10 报告.json> \
  --mode merge --target-sha <当前完整40位HEAD> --now <UTC ISO时间> \
  --out-dir evidence/w11-run-<唯一名称>

# 4) W09 延续既有真实状态（或显式完整基线 SHA 跨干净提交授权）
node spikes/workbench/tools/w11-pipeline.mjs run \
  --config spikes/workbench/data/w11-pipeline-example.json \
  --w09-from <既有真实 W09 状态.json> --w09-baseline-sha <固定基线完整40/64位SHA> \
  --local-summary <summary.json> --out-dir evidence/w11-run-<唯一名称>

# 5) 显式恢复：校验旧检查点/回执/证据/时效/当前 SHA+脏状态+内容指纹/配置/输入；仅原始检查与巡检可复用，W10/归档/清单按本次时钟重跑
node spikes/workbench/tools/w11-pipeline.mjs resume \
  --run-dir evidence/w11-run-<旧目录> --out-dir evidence/w11-run-<新目录> \
  --config spikes/workbench/data/w11-pipeline-example.json \
  --artifact-parent "$W11_EXTERNAL_PARENT" --local-summary <相同 summary.json> [相同选项]

# 6) 回读校验与历史对比（只读，不写文件）
node spikes/workbench/tools/w11-pipeline.mjs verify --receipt evidence/w11-run-<名称>/w11-receipt.redacted.json
node spikes/workbench/tools/w11-pipeline.mjs compare \
  --previous <上次回执.json> --current <当前回执.json> --format markdown
```

- **本地检查真实运行边界**：默认计划 `project-local-checks.config.source=auto/run-synthetic` 仅实际执行 `python3 scripts/local_checks.py synthetic --output-parent <显式安全外部父目录>`，外部原件（`u-aetheria-checks-*`）只写在该显式外部父目录，不修改/删除原件，回执只内嵌经 W08 回读校验的脱敏 `summary.json` 与哈希、不记录外部路径或原始日志。**synthetic 单组不是全项目齐备**：W11 任务会诚实标 `insufficient`（部分 suite 范围，缺少 contracts/art-preview/native-workshop）或实际失败 `check-failed`，W10 基于真实部分摘要继续给出缺组阻断/缺证（不伪造其他组为 0）；完整四组需显式导入既有四组 `summary.json`。**证据真实性边界**：W11 真实证据（`w11-real-*`、浏览器真实回执导出）由实际执行 `scripts/local_checks.py synthetic` 的真实部分 suite 产物生成，或由该真实产物显式导入生成；受控四组全通过样例只作为单测/预检测试夹具（临时目录、用后清理），禁止写为 `w11-real*` 或宣称实测四组；本环境**未实测完整四组**，W10 的完整四组正向受控样例由 W10 测试独立覆盖，完整四组需用户在正常本机另行实测/导入。显式外部父目录必须为绝对路径、已存在真实目录、位于仓库/工作树外且无符号链接/`..`；仅允许真实 SSD1 外部目录或显式平台临时目录；仓库内、受保护命名、符号链接或相对跳转均启动前脱敏拒绝。沙箱/Linux 等宿主若限制工作树父级临时目录写入，实际检查失败会如实记录 `check-failed`，绝不改写为通过；应在正常本机干净提交上复验。**测试证据父目录环境变量**：自动化测试默认在 `/tmp` 自建临时外部父目录并在成功/失败后清理；可显式传入已存在真实 SSD1 外部父目录（不硬编码用户名/本次路径）做独立验收：`W11_TEST_EXTERNAL_PARENT="<SSD1 外部真实已存在父目录>" NODE_PATH="$(npm root -g)" bash spikes/workbench/tests/run-acceptance.sh`（兼容别名 `W11_EXTERNAL_PARENT`）；设置后 CLI/浏览器测试把 `u-aetheria-checks-*` 原件保留在该父目录（不删除用户目录/原件），未设置时默认本机验收仍可直接运行。
- **输入与来源隔离**：`--local-summary`、`--w09-from`、`--policy`、`--waivers`、`--previous` 全部是显式普通文件，拒绝符号链接/目录/设备/超限/未知字段/非法结构；真实流水线拒绝合成演示状态的本地摘要、W09 状态/报告与上次 W10 报告；W09 延续状态 `from` 路径在计划与 CLI 中均拒绝 `..`/相对跳转/URL/主目录；`--w09-baseline-sha` 必须与既有固定基线完整提交精确一致且必须有 `from`，延续状态轮次不足以固定 3 轮基线并生成目标主巡检时启动前拒绝；`--target-sha` 必须等于当前完整 40 位 HEAD（拒绝短前缀/错目标）。**W09 本次新增主巡检**：`w09-patrol` 对比 `--w09-from` 旧状态的全部旧轮次键与当前输出/日报，必须存在本次新产生、未被旧状态或固定基线顶替的当前完整提交/真实非合成初始目标主轮次，且本次 `executedPrimaryRuns >= 1`；旧状态里的旧目标轮次不能替代本次新执行。
- **参数化超时/重试/取消**：计划每任务 `timeoutMs`（100..3600000）与 `retries`（0..2）；仅超时/子进程临时启动错误等 `transient` 错误在限次内重试，**首次失败及每次尝试日志摘要保留**，不吞首次失败、不对非临时检查失败/W09 exit 2/W10 决策码重试刷绿；SIGINT/SIGTERM 取消会向子进程组发送终止并清理锁/临时目录，写出 `canceled` 脱敏回执，退出码 130/143。同一流水线并发重入以原子锁文件拒绝（退出码 75），不覆盖运行目录。
- **受限配置与启动前拒绝**：计划格式 `u-aetheria-w11-pipeline-plan/1.0`、规则 `w11-rules/1`；仅五种白名单任务类型（同类型至多一个，任务数 1..12），严格字段/类型/范围/重复 id/未知依赖/自依赖/循环检测（Kahn 拓扑与依赖层），非法配置在启动前退出码 1 脱敏拒绝；示例 `data/w11-pipeline-example.json` 与 Schema `schema/w11-pipeline-plan-v1.schema.json`。`maxConcurrency` 1..4（默认 `1` 串行，独立节点在配置上限内有限并发）；上游 `error/timed-out/canceled/skipped` 使下游 `skipped` 并记录 `dependency-*` 原因，检查失败/阻断/缺证仍继续执行门禁/归档/清单以生成准确结论与定位。
- **进度事件与输出目录**：默认 stdout 实时输出机器可读 JSONL 进度事件（`run-started`、`task-queued`、`task-started`、`task-attempt-failed`、`task-retry`、`task-finished`、`task-skipped`、`task-restored`、`run-canceled`、`run-finished`，序号连续、含尝试/退出码/耗时/脱敏原因），最后输出 `w11-final` 摘要行（`--progress none` 仅隐藏进度事件，最终摘要行仍输出）；`events.jsonl` 同内容落盘。输出目录为 `evidence/w11-*` 新目录（拒绝覆盖/受保护前缀/符号链接/嵌套/工作台外），目录 0700、文件 0600，含：`w11-receipt.redacted.json/.md`、`checkpoint.json`（每次事件/任务状态后原子替换并回读校验）、`events.jsonl`、`logs/<task>-attempt-<n>.log`（脱敏有限日志，不落原始日志，阈值 ≤256 KiB）、`artifacts/local-checks/summary.json`、`artifacts/patrol/w09-report.json`、`w09-state.json`、`w09-report.md`、`artifacts/gate/w10-gate-report.redacted.json/.md`、`artifacts/archive/w11-archive.redacted.json`、`artifacts/checklist/w11-delivery-checklist.json/.md`，以及 `inputs/` 下经校验的显式输入脱敏副本；所有路径/URL/凭据/控制字符/HTML 标记在日志与文本中脱敏，错误不回显原始路径/参数。
- **恢复语义**：`resume` 只接受 `evidence` 真实目录直接子目录的旧运行，拒绝符号链接/受保护命名/同目录/既有输出目录；验证旧 `checkpoint.json` 严格字段与指纹、旧 `w11-receipt.redacted.json` 回读及与检查点一致、旧归档/清单 runId 与流水线及内部指纹一致、`events.jsonl` 字节哈希/计数/序号、全部证据引用字节哈希与按类型回读（任意中间目录/末端符号链接一律拒绝）、尝试日志哈希、当前完整 Git HEAD/干净脏状态/脏树内容指纹、`configFingerprint`（不含人工 `--now`，允许按本次时钟重评）、`planFingerprint` 与输入哈希。**只复用仍安全有效的原始检查/巡检结果**（`project-local-checks`、`w09-patrol` 语义终态），按本次评估时钟与策略重验时效（本地摘要/W09 目标主巡检过期、未来或缺失则明确拒绝）；**W10 门禁、脱敏归档、交付清单不属于可复用原始结果，每次恢复必须按本次时钟/当前策略与豁免重新运行并生成当前 runId 的归档与清单**，不得复制旧门禁/旧归档/旧清单冒充本次结果；原始任务复制到新目录标记 `restored=true`/来源旧 runId 并保留原尝试，`restoredFromRunId` 指向旧运行；旧 gate/archive/checklist 及旧目录所有文件字节/哈希完全不变。旧检查点若为脏树但缺少内容指纹，不得仅凭相同 `dirty` 布尔复用（明确拒绝）；相同 `dirty` 布尔但内容指纹变化视为漂移拒绝。任何篡改、符号链接、缺文件、回读/runId 不一致、SHA/脏状态/内容指纹/配置/输入变化、过期原始输入均退出 1 且不创建新目录。
- **统一回执与可回读校验**：`w11-receipt.redacted.json`（≤4 MiB，严格键/字段/类型/长度/安全文本/脱敏哨兵检查，`evidenceFingerprint` 与 `receiptFingerprint` 由规范化内容重算；回读时重新校验并重算）内嵌脱敏 `localSummary`、`w09Report`、`w10Report`；真实回执禁止合成演示任务/证据/发现及合成标记；W09 报告须绑定当前 HEAD/脏状态；W10 报告目标须与回执 Git 一致；归档字段仅引用 `artifacts/archive/*.json` 且禁止 `deliveryReady=true`；**真实完成回执只有在五类必要阶段（`project-local-checks`、`w09-patrol`、`w10-gate`、`redacted-archive`、`delivery-checklist`）全部 `passed`、`merge` 门禁 `pass/0`、工作树干净、未使用人工 `--now` 覆盖且清单 `ready` 且全部必选通过时才可 `pass/deliveryReady=true`**；precheck 预检、人工 `--now` 时钟覆盖、缺少 W09/W10/归档/清单等必要阶段的部分计划一律不得 `pass` 或标 `deliveryReady`（至少 `insufficient/30`，有检查失败/门禁阻断/脏树时 `blocked/20`）。回执内嵌清单 `runId`/流水线必须与回执当前 runId 一致；归档/清单产物由引擎与恢复校验强制当前 runId/流水线/Git 状态一致（不再接受旧 runId 恢复兼容）。Git 状态支持可选 64 位工作树内容指纹 `git.digest`（真实运行/恢复必须写入并核对；旧单测夹具可缺省，但旧脏检查点缺指纹拒绝恢复）。`w11-receipt.redacted.md` 由同结构确定性渲染中文报告；`checkpoint.json` 为内部原子检查点（版本化字段+事件摘要）；`w11-archive.redacted.json` 与 `w11-delivery-checklist.json` 均有独立 Schema 与回读校验；合成演示回执带 `syntheticDemo=true`、`receiptKind=synthetic-demo`、任务/尝试 `demo` 来源，**永不 `pass` 或可交付**。Schema：`schema/w11-receipt-v1.schema.json`、`w11-archive-v1.schema.json`、`w11-checklist-v1.schema.json`、`w11-comparison-v1.schema.json` 与 `w11-pipeline-plan-v1.schema.json`；5 个 Schema 均完整声明嵌套对象 `properties`/`required`/类型/空值/`additionalProperties:false` 白名单（含任务尝试/证据引用/事件/输入/归档摘要/清单摘要与条目/对比摘要与发现/内嵌 W08/W09/W10 证据），git 支持真实 64 位 `digest` 与合成无 digest 形态，并通过本机 `jsonschema` CLI 对真实回执/归档/清单/对比/计划及合成产物、异常与恢复产物实测；离线单测内置无依赖 Draft 2020-12 子集校验器对实际生成产物做回归，并拒绝各层未知字段。
- **交付检查清单与归档**：清单条目覆盖四组本地检查齐备度/失败（真实 synthetic 部分 suite 明确标缺少四组，不冒充齐备）、真实 W09 巡检与目标主轮次、W10 门禁结论与回读一致、`w10-merge-mode`（precheck 预检必选缺失/不可交付）、`evaluation-clock`（显式 `--now` 人工时钟必选失败/不可交付）、执行完整性（无错误/超时/取消/依赖跳过）、归档/内嵌证据 runId 与回读一致性、工作树干净、仅本地建议信息项；缺证/失败/脏树/执行错误/precheck/人工时钟/缺门禁或部分计划显示 `missing/failed` 且 `not-ready`，不标可交付；归档按与回执一致的保守决策计算（precheck/`--now`/缺阶段/脏树不显示 pass），仅脱敏只读快照，不是审批/交付授权，归档不包含原始日志、绝对路径或外部原件。
- **历史对比**：仅同规则版本、同流水线、同计划指纹且同来源（真实/合成）且时间顺序严格递增（同回执自比除外；当前早于上次/时间反转/相同跨运行时间戳整份不可比）才可比较；按任务展示上次/当前状态、时长差（两侧均有效才比）、恢复/改善/退化/新增失败/持续失败/移除/不可比；**失败→缺证不算改善或恢复**（记不可比）；任务恢复仅在非合成、当前整份回执实际通过、任务当前 `passed`、当前任务在新时间真正完成且非日志证据指纹不同于旧证据时成立；复用同一旧输入/旧任务结果、当前被其它硬阻断、取消/跳过/执行错误/计划变化/源混杂/缺测均不宣称恢复或改善。W10 发现对比仅在双 `merge` 模式、同策略指纹/目标提交/时间递增且门禁证据完整时可比较；**发现恢复必须复用 W10 严格跨报告复核 `confirmed-fixed` 证据**（当前报告 `crossReportReview.previousReportFingerprint` 与上次嵌入报告指纹一致且非合成、当前整份回执实际通过、当前门禁 `merge` 通过/0）；上次已豁免发现、缺少/指纹不匹配的严格复核、复用旧输入/未复验、对象/策略/模式/目标变化、其它硬阻断或覆盖缺证均不得宣称修复，只列 `unconfirmedFindings`；对比 JSON/Markdown 均带 `comparisonFingerprint` 并可回读校验；缺测或不可比时明确输出原因，不虚构修复。
- **退出码与决策**：`0` 本地建议通过（仅在干净提交、完整五阶段计划、全部证据/`merge` 门禁/清单必选通过且未使用 `--now` 时可能，仍非合并权限）；`10` 警告；`20` 阻断（检查失败/门禁 blocked/真实工作树脏强制阻断）；`30` 证据不足（缺组/缺证/门禁 insufficient/清单不可就绪、precheck 预检、人工 `--now` 覆盖、缺必要阶段的部分计划且无阻断）；`1` 参数/配置/输入/恢复校验/执行错误，以及运行/恢复执行前或交付前检测到 Git SHA/脏状态/内容指纹漂移（拒绝执行或不产出可交付物；运行中其它执行错误仍写脱敏回执与诊断并保留证据）；`75` 同流水线锁占用/并发重入；`130/143` SIGINT/SIGTERM 取消。W09 退出码 `0` 通过、`2` 告警（任务 `warning`，不重试/不伪装 0）、`1/75/130/143` 执行错误/取消；W10 退出码 `0/10/20/30` 分别映射任务 `passed/warning/blocked/insufficient` 并保留 `gateExitCode`，`1` 为执行错误；W11 顶层决策按任务/门禁/脏树/清单/模式/时钟/必要阶段综合，不吞首次失败、不把告警/缺证/取消/预检/人工时钟包装为通过。
- **CLI 子命令**：`plan`（只读预览，支持 json/text）、`run`、`resume`（可传新的 `--now` 重评 W10，旧配置身份不因时钟变化失配）、`verify`（回执严格回读，json/markdown）、`compare`（历史对比，json/markdown）；全部严格参数/重复/未知参数拒绝、路径/输入安全校验、脱敏错误；`--help` 显示用法。`plan` 只用配置+参数语法/路径校验，不读取执行输入、不写文件、不上锁；`run --plan-only`/`run --dry-run` 等价只读预览。兼容别名：`--plan`=`--config`、`--output-parent`=`--artifact-parent`、`--resume-from`=`--run-dir`、`--import-local-summary`=`--local-summary`、`--import-w09-state`=`--w09-from`、`--import-policy`/`--import-waivers`/`--import-previous-report` 对应 `--policy`/`--waivers`/`--previous`；同时给出别名与正式名按重复参数拒绝。`--now` 为显式人工 W10 评估时钟，仅受控复验/复审使用，不代表当前可交付。

### 浏览器只读入口（file://）

`index.html` 增加紧凑 W11 入口与只读面板（保留原 W07–W10 入口与面板）：仅显式本地导入 W11 回执 JSON（一次最多 2 份，第一份上次/第二份当前用于对比）或载入运行时确定性生成的合成演示样例（当前+上次快照），在内存中严格校验回读/指纹/大小（单份 ≤4 MiB），不启动服务、不自动执行命令、不读取本地路径、不联网、不使用持久化、不动态写 HTML；非法/篡改/超限导入整批拒绝且保留当前状态并脱敏告警。面板展示摘要/脱敏来源/Git 完整 SHA 与脏状态/任务计数、阶段时间线与依赖、状态/失败/缺证/警告/已恢复/跳过筛选与关键词、阶段详情（尝试/重试/首次失败保留/恢复来源/脱敏日志摘录/证据别名与指纹）、W09/W10 门禁证据追溯（告警/复验/发现/策略/豁免声明）、机器可读进度事件、历史对比表与发现对比（含未确认/不宣称修复发现）、交付清单/归档/输入指纹；支持导出回执 JSON+Markdown、清单 JSON+Markdown、对比 JSON+Markdown（固定脱敏文件名 `w11-receipt.redacted.json/.md`、`w11-delivery-checklist.json/.md`、`w11-comparison.redacted.json/.md`），导出前回读校验失败不下载。390px 窄屏无横向溢出、键盘可筛选/打开详情/Escape 关闭/重置/聚焦导出按钮、零外部请求、零存储、CSP 严格。

### 测试与验收

W11 由 `run-acceptance.sh` 阶段 24–26 显式执行：核心单测（受限计划/DAG/版本化回执/归档/清单/合成演示永不通过/脱敏与篡改拒绝/严格历史恢复正反例/W10 严格复核与未确认发现/预检与人工时钟不可交付/runId 与 Git 指纹守卫/Schema 与静态边界）、CLI 与引擎验收（只读计划、参数与路径安全、**受控四组样例仅作测试夹具并强制 precheck 不可交付且不写 `w11-real*`**、真实 `scripts/local_checks.py synthetic` 显式外部父目录与真实部分 suite 证据、真实 W09 巡检/W10 门禁/策略/上次报告传递闭环、DAG 并发/串行/依赖跳过、超时/临时重试/首次失败保留/非临时不重试/信号取消、锁并发退出 75 与 SIGINT 取消清理子进程树/锁/临时目录、显式恢复仅复用原始检查/巡检并重跑 W10/归档/清单及 runId 一致性/旧目录不变/中间符号链接与篡改/失效/配置/输入/SHA/脏树内容指纹拒绝、受控 Git 模拟执行前/交付前漂移、W09 延续新增主巡检、verify/compare 回读），以及隔离浏览器验收（入口/合成演示/真实 synthetic 执行回执与真实导入回执/筛选详情与 W09-W10 追溯/严格历史对比/六类固定导出与磁盘回读/非法与篡改原子拒绝/390px 键盘/零外网零存储 CSP/旧入口回归，生成 2 张 W11 截图、6 个导出物与 `w11-browser-report.json`）。真实运行证据 `w11-real-receipt.redacted.json/.md`、`w11-real-archive.redacted.json`、`w11-real-checklist.json/.md`、`w11-real-events.jsonl`、`w11-real-synthetic-receipt.redacted.json/.md`、`w11-real-synthetic-summary.json` 均来自真实 `scripts/local_checks.py synthetic` 实际部分 suite 执行（当前环境如实 `check-failed` 或正常环境 `insufficient`，绝不冒充四组）；临时运行目录、锁、默认 `/tmp` 外部测试父目录与单测输入在成功/失败路径清理；若显式设置 `W11_TEST_EXTERNAL_PARENT` 则保留该 SSD1 父目录内 `u-aetheria-checks-*` 原件而不删除，不触碰既有历史证据或受保护命名。开发期脏树会诚实阻断为 `blocked/20` 且清单 `clean-checkout` 失败；提交后应在干净完整 SHA 上复验。自动化在受限沙箱中若无法写入工作树父级临时目录，真实 synthetic 组实际失败会如实记为 `check-failed` 并保留证据，绝不伪造通过。


## W12 跨工程统一控制台与开发运行中心（本机前台回环 + 独立页面）

W12 是在 W07–W11 真实白名单能力之上新增的**本机显式前台运行中心**：提供独立同风格页面 `w12.html`（由本机回环服务打开）与工作台静态入口 `#w12Entry`（`file://` 页面保持只读离线零网络，不变成网络客户端）。默认**不运行任何任务**；只有用户显式启动前台进程并在浏览器点击预定义动作才执行。**无守护进程、无外网、无第三方脚本、无安装/依赖、无任意命令/路径/环境注入、无宽松 CORS、无合并/发布权限。** 受控演示只在页面内存中显式隔离展示，不进入真实任务/状态/证据/导出；真实任务保留 W09/W10/W11 的真实告警/失败/缺证/取消与真实退出码，任务完成不等于工程全部通过。单线复用 W07 `collectProfile`/`createRealExecutor` 真实测试解析判定（不是仅凭退出码 0），W11 运行中通过有界逐行 JSONL 增量显示真实阶段/依赖/当前节点，逐线测试计数/任务后 CPU/内存与警告/失败/缺口来自已校验实际 W09 日报/W11 回执。

### 一条命令 / Finder 一键启动（自动会话，无需手工找 token）

```bash
# Finder 本线一键入口（前台、可关停、默认不运行任务、无安装/无持久化/无系统或账户配置改动）：
# 双击 spikes/workbench/w12-console.command 等同于 --auto-ssd1-parent --open：
# 仅当仓库位于真实 /Volumes/SSD1 卷内时，校验并用/按需创建仓库外专用真实目录
# /Volumes/SSD1/U-Aetheria-W12-Evidence（0700，拒绝符号链接/仓库内/其他位置），启动服务并请求默认浏览器打开本次 localhost 地址。
# 自动测试/预检（不监听、不创建目录、不弹浏览器、不执行任务）：
spikes/workbench/w12-console.command --dry-run

# CLI 同等一键/显式方式（前台有界，Ctrl+C/关闭终端/SIGINT/SIGTERM/SIGHUP 停止）：
node spikes/workbench/tools/w12-center.mjs --auto-ssd1-parent --open
W12_ARTIFACT_PARENT="<仓库外已存在真实 SSD1 父目录>"
node spikes/workbench/tools/w12-center.mjs --artifact-parent "$W12_ARTIFACT_PARENT" [--open]
# 既有测试约定（与 W11 一致；命令行参数优先；保留原显式 --artifact-parent 与无人值守用法）
W11_TEST_EXTERNAL_PARENT="$W12_ARTIFACT_PARENT" node spikes/workbench/tools/w12-center.mjs

# 可选受限参数（未知/重复/越界一律启动前脱敏拒绝）
#   --dry-run                     仅预检参数与安全外部父目录/位置（不监听端口、不创建目录、不打开浏览器、不执行任务）
#   --open                        仅显式指定时启动成功后请求系统默认浏览器打开本次 127.0.0.1 页面；自动测试请用 --dry-run
#   --port 0|1024..65535          默认 0：系统分配 127.0.0.1 临时端口，避免端口冲突
#   --max-duration-minutes 1..720 默认 60：到期自动取消任务/仅清理可核验归属资源并退出 0
#   --max-concurrency 1..4        默认 2：仅安全独立小任务可并行；W09/W11 完整/恢复默认独占
node spikes/workbench/tools/w12-center.mjs --help
```

启动后终端只打印**不含令牌**的 `http://127.0.0.1:<临时端口>/w12.html` 地址与本机限制摘要（不打印 cookie/CSRF、不打印外部父目录绝对路径，路径不落盘）；在浏览器打开该地址即可操作。会话 cookie 名称包含本次临时端口（`w12_session_p<port>`，`HttpOnly; SameSite=Strict; Path=/`），同域 `127.0.0.1` 多实例不同端口互不覆盖、互不串会话；页面内 CSRF 令牌自动下发/注入，**不进入 URL 查询、日志、回执、快照、导出或仓库**；服务重启后旧会话 cookie/CSRF 立即失效（401/403），任务记录为本次进程内存态，磁盘旧证据不被覆盖/删除。未配置安全外部父目录时服务仍可启动用于单线/巡检/演示/离线查看，但 W11 完整默认计划与恢复保持不可用（`409 artifact-parent-not-configured`，前端无法绕过）。`--auto-ssd1-parent` 与显式 `--artifact-parent` 不可同用；位置不安全/未找到本机 Node 时明确拒绝，不安装依赖、不改系统/账户配置。

### 统一工程视图与真实动作（有限预定义动作）

- **A / R / H / iOS**：`run-line` 复用 `W07 collectProfile`/`createRealExecutor` 执行既有固定白名单套件/只读检查（A = 参考核心不变量、R = 素材预览核心逻辑、H = W 侧只读资产一致性、iOS = 渲染宿主逻辑非设备），按 W07 真实测试结果解析判定，**不是仅凭进程退出码 0**：零测试/无测试（no-tests）/全部跳过/含跳过/输出不完整/退出异常/实际失败即使退出码 0 也不显示成功（分别显式 insufficient/check-failed 等）；不经过 shell、不接受任意命令参数/路径、使用最小环境变量与有界输出；原始 stdout/stderr 不落盘，只保留脱敏摘要、失败测试定位、缺口、真实测试通过/总数、退出码与任务后 rusage 资源汇总。单线通过只代表该小型套件，不代表整线/工程通过；取消/超时保留宽限并终止子进程树。
- **V / T / D**：无已授权工程适配器，明确显示「未接入」，按钮禁用、不执行、不伪造，不访问其他工作树；W09 报告中列为其未接入/未运行缺口（非失败）。
- **W**：`run-patrol` 启动 W09 真实多线巡检（默认固定参数 `--mode real --runs 4 --interval-ms 100 --retests 1`，内部复用 W07 多线采集与异常限次复验；性能采样/大任务独占）；`run-w11-full` 一键真实 W11 完整默认计划（`scripts/local_checks.py synthetic` + W09 主轮/异常复验 + W10 门禁 + 归档/清单，仅真实 Git、无生产模拟开关；项目检查原件只通过服务启动时显式安全外部 `--artifact-parent` 输出，前端只看到「已配置/未配置」，无权改路径）；`w11-verify` 只读回读校验 W11 回执（重算指纹/结构，并复检来源归属/无符号链接、提取已校验逐线摘要，与「复验」对应）；`w11-resume` 显式恢复来源 W11 运行目录（遵守 W11 阈值：校验旧指纹/时效/当前 SHA+脏状态+内容指纹/配置输入与来源证据归属/无链接，只复用有效原始检查/巡检，W10 门禁/归档/清单每次重跑新 runId）。
- **已校验实际报告与逐线摘要（W09/W11）**：W09 输出实际日报经 `parseW09DailyReportText` 回读校验且核对 attention/退出码/待跟进计数，再从实际 W07 回执摘要按线整理测试通过/总数/失败/跳过/资源/告警类型；按 `failure`/确认回归(slowdown 持久/复发)/覆盖缺口/兼容性/未确认性能变慢/已恢复/其他分类，不把 exit 2 一概当性能提示或整线通过。W11 回执经 `w11ParseReceiptText` 回读校验（含运行中增量 JSONL 事件与终态决策），从回执 patrol 任务内嵌 W09→W07 逐线摘要、已校验 W09 报告、W10 门禁发现与本地检查摘要提取；缺失字段显式“未提供”，不虚构；`w11-verify`/`w11-resume` 同样输出逐线对比与报告摘要。W11 默认计划/恢复/回读任务和 W09 任务展示逐线对比卡片（A/R/H/iOS/V/T/D/W），单线任务也显示本线真实结果并标注其他线未提供。
- **任务完成不等于工程通过**：界面/快照明确区分执行状态（queued/running/completed/canceled/timed-out/error）与结果（passed 仅本地/小套件、warning、blocked、insufficient、check-failed、error、canceled、timed-out），保留 W09/W10/W11 真实告警/分类/逐线失败定位/缺证/取消/真实退出码；永不授予合并/发布/审批权限；受控演示与真实严格隔离。

### 队列、依赖、并发、冲突与有界资源

- 控制端只能提交预定义动作与不透明来源任务 ID（`w12t-<16位hex>`，服务生成）；严格字段白名单，拒绝未知字段/任意命令/路径/环境参数/越界/超长请求体（≤8 KiB）。
- 有界预设：`maxConcurrency` 默认 2（1..4 可配）；待处理（运行+排队）上限 10；排队上限 8；内存历史保留 40（裁剪仅移除最旧终态内存记录，**不删除磁盘证据目录**）；提交限流 20 次/10 秒（429 + `Retry-After`）；单任务超时（单线 90s、W09 巡检 300s、W11 完整/恢复 600s、回读 60s）；服务最长时长默认 60 分钟（1..720 可配）；shutdown 等待后强制终止子进程树。参数化小上限由单测/服务模块注入验证。
- **调度规则**：安全独立小任务（A/R/H/iOS 单线、W11 回读）可并行到并发上限；W09 巡检与 W11 完整/恢复为**独占**（性能采样/大任务，不与任何其它任务并行，等待当前运行任务全部结束）；FIFO 队列，排队任务给出明确等待原因码/中文说明（并发占满、独占等待、独占运行中、前方独占优先、待处理上限等）；同目标活跃任务防重复提交/避免重入（409 `duplicate-active`）；失败/阻断/取消只影响自身与依赖不满足的下游，不阻塞其他无关任务；取消排队立即生效不启动子进程，取消运行中发送取消信号并留出信号宽限（3s）终止子进程树；**清理只允许本任务明确创建或可核验归属的具体路径/锁**：自有 `.w12-tmp-*` 精确临时根、路径含 taskId 且内容 format/taskId 匹配的 W09 锁、路径对应 pipelineId 且内容 format/pipelineId/已观测 runId 匹配的 W11 锁；优先由 W09/W11 子进程自行清理，**彻底不按前缀/前后快照差集扫描删除**任何同前缀临时目录/锁/哨兵，无法证明归属则保留并在诊断诚实说明，不承诺全清；重试创建新任务记录并保留旧记录/旧证据/`retriedFromTaskId` 来源链；恢复/校验要求来源任务已终态且有 W11 回执，否则 409 明确依赖拒绝。
- **浏览器刷新重连与运行中实时事件**：页面每 600ms 同源轮询 `/api/state`；W11 子进程 stdout 采用有界逐行 JSONL 增量接收（UTF-8 拆包缓冲、单行上限、超长行丢弃、按 `runId+seq` 去重、不向界面/状态/快照暴露原始输出），任务运行中即更新真实阶段/当前节点/状态/耗时/依赖/排队与启动/结束事件；`task.stages` 与 `liveStage` 写入内存状态，刷新页面只重连本次进程状态即可续看已发生阶段与当前节点，不重复提交/重启任务；任务详情展示当前阶段、依赖关系/阶段队列（状态/耗时/退出码/消息）与事件时间线；单页收口关闭本次服务并验证本任务资源清理且并发同前缀哨兵保留。受控演示期间停止轮询、不发 API 请求、不创建任何真实任务。

### 本机安全边界与静态资源白名单

- 仅绑定 `127.0.0.1`，仅接受 Host 精确等于 `127.0.0.1:<port>` 的请求；无 CORS 放行头；仅允许 GET/POST，`GET` 接口只读不触发任务，动作接口 `GET` 返回 405；拒绝 URL 查询/片段（会话信息不落 URL）；静态资源固定白名单（`/`、`/w12.html`、`/assets/styles.css`、`/assets/w12.css`、`/assets/w12.js`、`/assets/workbench-core.js`、`/assets/w11-core.js`），无目录浏览/任意文件读取/写入。
- 所有 `/api/*` 需有效会话 cookie（名称含端口 `w12_session_p<port>`，`/api/state` 等只读端点同样要求；同域不同端口多实例隔离）；写请求额外强制 `Origin` 精确同源、`Sec-Fetch-Site`（如存在）必须 `same-origin`、`X-W12-CSRF` 精确匹配页面 meta 令牌、`Content-Type: application/json`、请求体上限与 JSON 校验；敏感会话值不记录/不返回/不写日志；CSP 为 `default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; ...`，无内联脚本/样式、无第三方脚本、无 localStorage/sessionStorage、安全 DOM（不使用 innerHTML 写数据）；错误响应/日志脱敏不回显绝对路径/用户路径/令牌。
- 快照/回执导出与 W11 恢复/回读统一经 `tools/w12-evidence.mjs` 校验：逐段 lstat 拒绝证据根/任务证据目录/产物任一层符号链接（父目录链接同样拒绝）、拒绝越界/异任务产物路径、校验 W11 回执归属字段（`runId`/`receiptFingerprint` 与当前任务一致）、W09 日报指纹归属与任务结果快照身份/指纹，拒绝被替换/伪造的异任务证据（409 `evidence-ownership-rejected` / `evidence-integrity-rejected`，422 `receipt-invalid`，静态脱敏消息不含路径）；服务端仅允许读取自身已生成的 `evidence/w12-<taskid>...` 相对产物并再次回读校验；快照导出前用 W11 核心哈希重算指纹并严格 Schema/字段白名单校验；W12 快照离线校验同样执行严格任务/事件/阶段/逐线摘要/资源字段白名单与指纹校验。

### 最小本机接口与格式说明

仅同源 `127.0.0.1` 页面/客户端使用；所有响应 `Cache-Control: no-store`、严格 CSP、无 CORS 头：

| 方法与路径 | 作用 | 说明 |
| --- | --- | --- |
| `GET /`、`GET /w12.html` | 独立控制台页面 | 下发 `HttpOnly; SameSite=Strict` cookie 与页面 meta CSRF 令牌（不打印/不落 URL） |
| `GET /assets/{styles.css,w12.css,w12.js,workbench-core.js,w11-core.js}` | 固定静态白名单 | 无目录浏览，其他路径 404 |
| `GET /api/state` | 当前公开状态（脱敏） | `format=u-aetheria-w12-state/1.0`、`demo=false`、limits/stats/lines/tasks/events/config 布尔状态；不含令牌/绝对路径/原始输出 |
| `GET /api/tasks/<id>` | 单个任务详情 | 不透明任务 ID；不存在/已裁剪 404 |
| `GET /api/tasks/<id>/export.json`、`.md` | 导出脱敏任务快照 | 附件下载；`format=u-aetheria-w12-snapshot/1.0`，含 `snapshotFingerprint`（W11 核心规范化哈希）与 `limitations`；Markdown 同源回读渲染 |
| `GET /api/tasks/<id>/w11-receipt.json`、`.md` | 导出 W11 脱敏回执 | 仅带 W11 回执的任务；读出后先回读/重算指纹，失败 422；可导入既有 W11 离线工作台查看 |
| `POST /api/actions` | 提交预定义动作 | 仅 `{action:"run-line",line:"A"|"R"|"H"|"iOS"}`、`{action:"run-patrol"}`、`{action:"run-w11-full"}`、`{action:"w11-verify",sourceTaskId}`、`{action:"w11-resume",sourceTaskId}`；拒绝未知字段/未知动作/任意路径命令 |
| `POST /api/cancel` | 取消排队或运行中任务 | 仅 `{taskId}`；排队任务立即取消，运行中任务终止子进程树并仅清理可核验归属的本任务锁/临时根（不扫描删除同前缀外部临时目录） |
| `POST /api/retry` | 重试到新记录 | 仅 `{taskId}`；仅终态任务可重试，新记录保留 `retriedFromTaskId` 与旧证据链 |

错误统一为 `{ok:false,error:{code,message}}`（脱敏固定中文，不回显堆栈/路径/会话）；常见状态码：400 参数/格式/未知字段、401 会话无效、403 Host/Origin/Sec-Fetch-Site/CSRF 拒绝、404 未知资源/任务、405 方法不允许、409 重复活跃目标/依赖未满足/不可取消/未配置外部父目录、413 请求体/导出超限、415 非 JSON、422 W11 回执回读/篡改拒绝、429 限流/队列上限（附 `Retry-After`）、503 正在关闭、500 已脱敏内部错误。**W12 快照 Schema**：`schema/w12-snapshot-v1.schema.json`（严格顶层/任务/事件/工程字段/资源口径/来源链与证据目录白名单；不含绝对路径与任何会话字段）；受控演示不写入该格式，离线快照入口仅接受 `syntheticDemo=false` 的 `source=w12-center-server` 真实快照并通过指纹校验。

**资源口径与缺测（明确区分 W12 墙钟、任务后采样汇总、无实时数据）**：监督耗时 = 本机前台任务开始→结束墙钟时间（W12 墙钟）。单线复用 W07 真实资源摘要：CPU 口径为目标进程树 rusage 任务后汇总 `logical-cpu-capacity-share`（逻辑核容量占比，附 logicalCpus/cpuTimeMs），内存为任务后最大常驻集 `memoryPeakMB`（十进制 MB，`rssUnit=MB`），`measurementTiming=post-run-summary`；**这些是任务结束后的 rusage 汇总快照，不是实时采样、不是整机监控**。多线 W09/W11 逐线保留各线 CPU/峰值内存（`lineSummaries`），任务级不虚构单一均值/峰值（`cpuAvgPct=null`/`memoryPeakMB=null`、`measurementTiming=mixed-supervision-and-post-run-summary`），明确提示逐线查看；W07 明确不可用时 `cpuAvailable=false`/`memoryAvailable=false` 并显示原因，缺测字段不补零/不虚构。W09/W11 的告警分类/缺口/门禁/清单/指纹来自各自已校验真实脱敏产物；`reportSummary` 严格标注来源与 `validated=true` 及口径。**界面/快照/Markdown/Schema 同步**：任务详情展示阶段/当前节点/依赖/耗时、W12 墙钟与任务后采样口径、真实 CPU 均值/峰值内存或未提供原因、A/R/H/iOS/V/T/D/W 逐线测试通过总数/失败定位/资源/告警/缺口对比卡片、报告摘要；W12 快照 Schema 新增 `stages`/`liveStage`/`lineSummaries`/`reportSummary`/扩展 `resource` 字段与事件 `label/status/durationMs`，Markdown 同步渲染，离线快照查看也展示资源口径/阶段/逐线对比/报告摘要。**导出与离线查看**：W12 快照 JSON/Markdown 可下载；页面「离线快照」入口在本地内存读取 JSON，严格字段白名单 + SHA-256 指纹回读校验，有效则只读展示、篡改/损坏/未知字段明确拒绝且不改实时任务；W11 回执导出物可离线导入 W11 工作台。**入口**：`index.html` 紧凑 `#w12Entry` 展示 Finder/CLI 启动方式、连线方法与本地离线控制台入口按钮（通过既有 `app.js` 仅执行 `file://` 相对本地跳转到 `w12.html`，不新增脚本/不联网/无 `<a>` 外部跳转、旧入口保持）；独立页面 `w12.html` 直接以 `file://` 打开时自动进入离线只读模式（禁用真实动作按钮、不发起任何请求，可查看内置受控演示与离线快照），并显示清晰连线方法（Finder `.command` / CLI `--artifact-parent` / `--open` / `--dry-run`）。

### 受控演示与真实隔离

页面「载入受控演示」按钮仅在内存中渲染两条明确标注「受控演示（非真实执行）」的示例任务（`demo-w12-*`），不调用 API、不创建服务任务、不写证据、不可取消/重试/恢复/导出；演示期间停止轮询并隐藏真实任务/事件/摘要/工程视图，退出演示后恢复真实状态。服务端状态恒为 `demo:false`，真实任务列表/快照/导出永不含 `demo-*` 任务或合成演示字段。

### 模块、证据与测试命令

- 模块：`tools/w12-core.mjs`（动作校验/队列调度/限流/历史/阶段与当前节点/脱敏快照与严格回读/引擎）、`tools/w12-runner.mjs`（复用 W07 `collectProfile`/`createRealExecutor` 单线真实判定与任务后资源、W09 实际日报校验/逐线提取、W11 增量 JSONL 实时事件/回执校验/逐线提取、显式归属清理守卫）、`tools/w12-evidence.mjs`（证据路径/符号链接/归属校验，供导出/恢复/回读复用）、`tools/w12-server.mjs`（回环 HTTP/按端口隔离会话/CSRF/静态白名单/所有权导出）、`tools/w12-center.mjs`（前台启动/时长与信号清理/`--auto-ssd1-parent`/`--open`/`--dry-run`）、`w12-console.command`（Finder 本线一键入口）；页面 `w12.html`、`assets/w12.js`、`assets/w12.css`；Schema `schema/w12-snapshot-v1.schema.json`；测试 `tests/w12-core.test.mjs`（9 项）、`tests/w12-cli.test.mjs`（3 项）、`tests/w12-browser-acceptance.cjs`（7 项）。
- 浏览器验收证据：`evidence/desktop-w12-center.png`、`narrow-w12-center.png`、`w12-browser-report.json`、`w12-browser-snapshot.json/.md`、`w12-browser-w11-receipt.json/.md`；运行日志：`w12-core-tests.log`、`w12-cli-tests.log`、`w12-browser-acceptance.log`。测试自有任务证据目录（`w12-task-w12t-*`、`w12-w12t-*-w11/-w09`）、输入临时目录 `.w12-browser-inputs-*`、测试自建精确哨兵与临时根、默认 `/tmp` 外部临时父目录在成功/失败路径按精确归属清理；**不扫描/不按前缀差集删除任何同前缀其他临时目录/锁/哨兵**；若显式设置 `W11_TEST_EXTERNAL_PARENT`/`W11_EXTERNAL_PARENT`，保留该外部父目录内 W11 检查原件而不删除；不覆盖任何历史证据（`w12-independent-*` 等历史前缀不被触碰）。
- 独立运行命令：
  ```bash
  # 单测/服务/真实 CLI（临时外部父目录使用默认 /tmp 并在结束时清理）
  node spikes/workbench/tests/w12-core.test.mjs
  node spikes/workbench/tests/w12-cli.test.mjs
  # 真实 headless Chrome 浏览器验收（需本机全局 Playwright 与 Chrome；本机回环 + 默认临时父目录或显式 W11_TEST_EXTERNAL_PARENT）
  NODE_PATH="$(npm root -g)" node spikes/workbench/tests/w12-browser-acceptance.cjs
  # 完整回归（32 阶段，含 W12 阶段 27–29 与 W13 阶段 30–32；可用 W11_TEST_EXTERNAL_PARENT 指定 SSD1 外部真实父目录留证）
  NODE_PATH="$(npm root -g)" bash spikes/workbench/tests/run-acceptance.sh
  ```

## W13 实时性能监控与跨工程可观测性中心（集成 W12 控制台 + 独立持续观测程序）

W13 在 W12 已有 `w12-console.command` / `tools/w12-center.mjs` 本机前台服务与 `w12.html` 图形控制台内**自动接入实时性能监控**：不新增常驻服务、不安装依赖、不联网、不修改 W12/W07 原有执行与任务后 rusage 口径；`w12.html` 新增可展开/收起的 `#w13Section` 实时监控面板，并新增只读接口 `GET /api/w13/*` 与脱敏快照 Schema `schema/w13-monitor-snapshot-v1.schema.json`。监控只观测**本次 W12 服务显式启动的白名单任务自有子进程树**（A/R/H/iOS 单线与 W09/W11/W 入口任务；V/T/D 缺授权适配器未接入、不执行、不伪造任何实时/测试数据），不接受客户端传入任意 PID、命令、路径或环境变量，不采集整机/其他任务/无关进程/真实桌面私有信息。W13 实时序列与 W12/W07 **任务结束后一次性 rusage 汇总**严格分开展示、互不替代；任何监控结果仅作观测提示，不授予合并/发布/审批。

### 采样源、时钟、单位与缺测语义

- **macOS 真实采样**：固定本机 `/usr/bin/python3 -I` 助手 `tools/w13-macos-proc.py` 以 stdin/stdout JSON 行协议运行，只通过 `proc_pid_rusage(pid, 4)`（`mach_timebase_info` 真实查询换算 user/system CPU 毫秒、start token、rss/cpuTime/线程/磁盘累计字节；无法查询 timebase 时显式 `timebase-unavailable`，不猜 125/3，不返回未证实 footprint）、`proc_pidinfo(PROC_PIDTBSDINFO, 3)`（真实 pid/ppid/start tvsec+tvusec；**不读取/不返回 comm/name/命令行/路径/环境变量**）、`proc_pidinfo(PROC_PIDTASKINFO, 4)`（线程数）与 `proc_listchildpids`（自有根递归后代，最多 32 根/192 进程/深度 24/8 错误并标 `errorsTruncated`）采样；调用方 `callerPid` 必须等于 helper 启动时真实父进程，根必须为调用方直接子进程（真实 ppid 校验，否则整请求 `not-owned-root`），子进程 parent mismatch/身份竞态记录错误并拒绝，读取 rusage 前后与返回前复核 ppid/startToken/存活/CPU 不回退防 PID 复用/竞态；helper 在 EPIPE/stdin EOF 时安全退出且不输出崩溃堆栈；每次成功 sample 附带顶层 `sampleClock`（`mach_absolute_time` 同域开始/结束 ticks 与 `mach_timebase_info`，仅当单调区间、Python `time.monotonic_ns()` 换算交叉校验及全部进程 `startToken≤endTicks` 同域单位验证通过时 `verified=true`；不增加进程字段）。`tools/w13-provider.mjs` 发送 `requestId+callerPid`、按请求 ID 隔离 pending 并校验 `callerPid/helperPid`、根真实父进程与可回根归属图，丢弃未知/旧代响应；监听 spawn/stdin/stdout error，ready/sample 超时或退出清理 pending/ready 并最多重启一次，`stop` 发送 quit + SIGTERM + 700ms SIGKILL 兜底并等待退出且不抛 EPIPE。Linux 实现对自有根及后代只读 `/proc/<pid>/{stat,status,io,task/children}`，先核验真实 `stat` ppid/starttime 再读 `status/io`，读取前后复核；`VmRSS` 缺失/不可读时显式缺测（不猜 4096 页），`io` 缺失时磁盘 I/O 为 `null`，`CLK_TCK` 必须通过固定 `/usr/bin/getconf`/`/bin/getconf` 取得（不可得则 CPU 能力 false 并显式 `clock-tick-unavailable`，不猜 100Hz）；Linux 适配器仅由受控 `procRoot` 单测覆盖，未在真实 Linux 主机验证；其他平台使用显式缺测 provider，不伪造 0。
- **时钟与实际间隔**：`monotonic(hrtime.bigint)+wall(Date.now)`；每任务记录首样本单调对齐、实际间隔 min/mean/max、最大间隔、覆盖窗口/覆盖率；只有实际写入样本（含缺测样本）才推进下一实际间隔，过期/被拒结果或失败采样不推进 CPU/磁盘基线。**首个有效样本只建立每进程累计基线**：`quality=partial`、`missingReason=cpu-baseline`、`cpuPct=null`（绝不用注册后极短间隔除启动累计 CPU）；后续已见同 `startToken` 进程按各自最后观测以来的 CPU 增量÷该进程自身单调间隔÷逻辑核容量求和；**从第二点起，可确认在上一有效采样点之后新创建的后代，按完整有效采样窗口（当前与上一有效采样的单调时间差）把其首次累计 CPU 时间计入树占比**：优先使用同域已验证 `sampleClock`（`startToken=ri_proc_start_abstime` 晚于上一采样结束且不晚于当前采样结束；若同域可信时钟显示出生在上一采样结束前/当前结束之后则不回退推断），否则仅在上一有效样本完整遍历（无缺根/采样错误/截断/外来进程）且可靠归属回上一轮已有根时确认；新根未在上一轮根集合且无时钟证明时不得冒认，纯监督/父进程 CPU 不作为整树 CPU 代理。**无法确认的新生后代不计入本次树占比（仅将其累计 CPU 计入任务累计一次），样本标 `partial`/`new-descendant-unverified` 明示可能低估**；已见进程缺失后重现保留旧基线只取增量，缺测样本不推进/清空基线且跨缺测窗口不重复累计 CPU/I/O；累计 CPU/磁盘只加首次观测累计一次与后续增量。采样失败/`result.errors`/`errorsTruncated`/缺根/磁盘不可用均标 `partial`；采样粒度/极短任务可能漏掉极短进程切换，保留实际覆盖而不补点。根进程在采样请求进行期间自然退出且返回时已无存活根时丢弃该过期尾部观测，不伪造尾部缺测；JS 接收端再次复核本次根登记/inode 对象仍存活有效，拒绝伪造 `callerPid`/helper 进程/外来父链与过期结果。
- **单位与口径**：CPU=`logical-cpu-capacity-share`（100%=全部逻辑核容量占比，非整机 CPU；附 `logicalCpus`/累计 CPU 时间）；RSS=`MB`（`1 MB=1,000,000 bytes` 十进制，进程树常驻内存合计，共享页可能重复计入，不代表整机可用内存）；线程=进程树线程合计；磁盘 I/O=平台支持的进程累计读/写字节，进程退出后保留已观测增量。
- **缺测语义**：平台/字段不可用、助手异常、根缺失或零间隔时样本质量记 `ok/partial/missing`，缺测字段保持 `null`（**绝不当 0**，不参与峰值/均值），缺测样本计入 `missingSampleCount` 并聚合为 1 条 `sampling-degraded` 告警；首样本基线/无法确认在上一有效采样点后新创建的后代/缺根/采样错误或截断/磁盘字段任一进程缺失分别使样本 `partial`（原因 `cpu-baseline`/`new-descendant-unverified`/`partial-root-missing`/`partial-sampler-errors`/`disk-io-unavailable`），其中 `new-descendant-unverified` 明示其首次累计 CPU 未计入树占比、显示可能低估且不以监督/父进程 CPU 冒充整树；磁盘不可用时整样本 `diskAvailable=false` 且磁盘字段 `null`；PID 复用（startToken 变化）、跨任务 PID 登记、非自有/伪装结果（callerPid/helperPid/父链/畸形 sampleClock 不合法）全部拒绝并分别计入 `integrity` 计数，不污染峰值。
- **预算告警降噪**：默认预算 `cpuPct:80`、`rssMB:512`、`threads:128`（可经服务选项/测试注入配置）；每任务每指标至多 1 条聚合告警（`cpu-budget`/`memory-budget`/`thread-budget`/`sampling-degraded`），记录 `exceedSampleCount`、`firstAt/lastAt`、`rawExceedances/rawMissingSamples/rawEvents/emittedAlerts/suppressed`，不逐样本刷屏。
- **疑似持续增长**：仅基于真实 RSS 样本（至少 4 个有效样本、窗口 ≥1200ms、ΔRSS ≥10MB、线性斜率 >0、正向增量比例 ≥0.7、R² ≥0.6）给出「疑似持续增长」提示，明确**不能断言内存泄漏**，不构成性能回归结论。
- **并发资源竞争观察**：仅分析本次服务观测到的任务执行窗口重叠（重叠 ≥50ms）及采样合计峰值上界（各任务峰值相加，标注「上界/非同一时刻测量」）；区分单纯重叠与有资源压力依据的疑似竞争提示：仅当合计峰值上界达到 CPU ≥ max(5%, 50%×CPU 预算) 或 RSS ≥ 50%×RSS 预算时 `suspected=true`，低用量单纯重叠保持 `suspected=false`；`taskIds` 排序后 `actions/projects` 同步对应防错配；仅提示可能，不作因果、性能退化或泄漏断言。
- **可比基线对比**：仅同动作/线别/平台/采样来源/方法/口径/单位/采样间隔/逻辑核数、双方任务已完成且有效样本 ≥2、缺测比例 ≤25%、未截断时可比；仅展示候选−基线 informational 差值，不判定性能回归/泄漏/合并；不可比仅列原因、不输出差值判定。
- **有界与清理**：默认采样间隔 100ms（100–5000ms 可配）、单任务存储样本上限 480（观测峰值/告警在存储截断后仍准确累计并标记 `samplesTruncated`）、历史记录上限 40、单任务告警上限 8、导出上限 2 MiB；关闭服务时取消活动采样、清理定时器/根登记并终止采样助手；任务结束/取消/服务关闭均记录终态与 `stopReason`，`postRunResource` 来自 W12 任务后 rusage 并与实时字段分开。

### 图形控制台集成（`w12.html` / `assets/w13.js` / `assets/w13.css`）

展开 `#w13Section` 后可见（仅保留单一 W13 范围说明，不再重复 `w13ScopeMeta` 段）：按工程归因卡（A/R/H/iOS/W 延用 W12 白名单；V/T/D 明确未接入不伪造）；采样来源/平台/能力/降级/时钟/实际间隔/单位/缺测语义/预算与运行态、W12 任务后 rusage 区分、工程边界；历史记录列表（最多 40 条，点击或键盘选择查看/回放）；实时峰值卡（CPU/RSS/线程/自有进程/累计 CPU 时间/平台磁盘/有效与缺测样本/实际间隔与覆盖）；SVG CPU/RSS 真实样本曲线（横轴点与回放游标均按样本实际 `monoMs` 比例定位而非按序号等距；缺测断线不补点、无数值 CPU 不绘假点；时间范围/样本数放 SVG 外可换行 `.w13-chart-range` 说明，回放序号独立放 SVG 外 `.w13-chart-replay-note` 避免与首末时间重叠，桌面与 390px 窄屏均不横向溢出；悬停/标题提示样本信息）；真实样本表（缺测行明确标缺测/不补零；`new-descendant-unverified` 行明确标注“新生后代创建时间无法确认，未计入其首段 CPU，树占比可能低估”并在图表下方提示）；历史回放（播放/暂停、下一样本、滑块、`aria-pressed`、当前行标记）；预算告警降噪统计与列表；疑似增长提示（含不能断言泄漏说明与斜率/R²/窗口）；与 W12 任务后 rusage 并排对照；并发重叠观察（逐对显式显示 `suspected` 判定：仅窗口重叠且未达压力阈值明确写「仅重叠未判竞争」，达阈值才写疑似竞争提示，均保留合计峰值上界/非同时测量说明）；完整性拒绝计数与平台限制；可比基线与候选选择、对比按钮与不可比原因；导出 W13 快照 JSON / 报告 MD；离线快照只读校验入口（选择文件仅在内存读取 ≤2 MiB，实现与核心/Schema 等价的顶层/任务/样本/峰值/聚合/增长/告警/告警统计/完整性/任务后 rusage/并发对嵌套字段白名单与值域/一致性校验 + SHA-256 指纹校验，未知嵌套字段、非法嵌套值/类型、缺测补零、磁盘字段不一致、并发动作非法等即使重算指纹也拒绝，渲染异常受控显示失败，不改实时任务）；`file://` 直接打开时自动离线只读（零网络、零存储、禁用导出/对比/实时按钮，显示离线说明与 V/T/D 不伪造）；受控演示期间 W13 面板隐藏并停止轮询，退出演示恢复。

### 只读接口与快照格式

- 所有 `/api/w13/*` 仅允许 `GET` 且需与 W12 相同的有效按端口会话 cookie（无 cookie 401）；不接受查询参数（400）、未知路径/非法或不存在任务 404、`POST/PUT/DELETE` 等统一 405 `method-not-allowed`（防止类似“监控/写动作”混用）；不提供任意 PID/命令/路径/配置写入端点；同源、Host/Origin/CSRF 与现有安全头/CSP 保持。
- `GET /api/w13/state`：`{ok:true,format:'u-aetheria-w13-state',config,runtime,summary,recent,concurrency,globalAlerts,limitations}`；`recent` 仅为不含完整样本的有界摘要列表（历史≤40），用于轮询与选择。
- `GET /api/w13/tasks/<w12t-16hex>`：单任务完整观测记录（含真实样本、峰值、聚合、增长、告警、完整性、任务后 rusage 与限制）。
- `GET /api/w13/tasks/<id>/export.json|md`：服务端构造快照 → `verifyW13Snapshot` 严格回读校验 → 输出 `Content-Disposition: attachment; filename="w13-monitor-<id>.json|md"`；超 2 MiB 413；不包含绝对路径、PID/命令行/环境、会话 cookie/CSRF/外部父目录等，含 `snapshotFingerprint`（W11 规范化 SHA-256）。
- `GET /api/w13/compare/<baseId>/<candidateId>`：返回可比性、原因、informational 指标差值（不可比时 `metrics:null`），不存在任务 404。
- W13 快照 Schema `schema/w13-monitor-snapshot-v1.schema.json`：严格顶层/任务/样本/峰值/聚合/增长/告警/完整性/任务后 rusage/并发分析字段白名单；`syntheticDemo:false`、`source:'w12-w13-realtime-sampler'`；缺测字段允许 `null`、禁止 0 补零；说明首个有效样本为累计基线（`cpuPct=null`、`partial/cpu-baseline`）、后续已见进程按实际间隔取增量、可确认在上一有效采样点后新创建的后代按完整有效采样窗口计入首次累计 CPU、无法确认的新生后代标 `partial/new-descendant-unverified` 说明可能低估（不以监督进程 CPU 当整树 CPU）、采样错误/截断/缺根/磁盘不可用标 `partial`；并发仅记录单纯重叠与压力上界提示并保持配对一致；Schema 与导出 JSON/Markdown/离线严格校验及 README 同步。

### 持续观测专项程序（`tools/w13-observer.mjs`）

面向连续实测（默认至少 1800 秒）的独立 CLI：创建**本次进程内真实 W12 回环服务**（`port:0`、无磁盘任务持久化、W13 自动启用），通过真实页面会话/CSRF 循环提交白名单 `run-line` 任务（A/R/H/iOS 轮转），同时读取 `/api/state` 与 `/api/w13/*` 汇总真实观察数据，使用 `process.hrtime.bigint()+Date.now()` 记录实际起止，结束时写出末次快照与脱敏报告并关闭服务与采样助手。

```bash
# 输出目录必须是仓库/worktree 外、真实父目录下的新目录（不存在，自动 0700；拒绝相对路径/已存在/符号链接/仓库内）
node spikes/workbench/tools/w13-observer.mjs \
  --out-dir "<仓库外新目录>" \
  --duration-seconds 1800
# 可选参数：--cycle-interval-ms 1000 (500..5000) --sample-interval-ms 100 (100..5000) --help
# 自动化短测（真实时钟约 10 秒）：
node spikes/workbench/tools/w13-observer.mjs --out-dir "<仓库外新目录>" --duration-seconds 10
```

- 仅接受固定白名单参数，拒绝未知参数/任意 `--line`/`--command`/`--pid`/任意配置；不读取环境命令，不访问外部网络/数据中继；报告不泄露绝对输出目录、路径、URL、会话/令牌/凭据。
- 输出：`observations.jsonl`（有界单调心跳含 `heartbeatCount/heartbeatGapMs`、真实单调/墙钟时间、有效样本计数与资源开销，不写入路径/凭据）、`w13-last-snapshot.json/.md`（最后一次完成任务的脱敏快照/报告，可由 W13 离线入口回读）、`report.json/.md`（真实时钟/墙钟回归标记、计划/实际时长、负载动作/白名单线别/任务提交/完成/真实失败/提交错误/`loadHealthy`/有界尾部负载、采样源/有效样本首末偏移/最大跨任务有效间隔/单调心跳与策略/峰值/缺测、服务与采样助手加权 CPU 均值（累计 CPU/单调窗口，峰值仅统计 ≥250ms 间隔）/RSS/重启、清理含 `shutdownError`、限制）。
- 完成谓词：`complete = durationSatisfied && coverageSatisfied && loadHealthy && cleanupOk && !failureReason && !stopSignal`。`durationSatisfied` 要求真实单调与墙钟均足计划时长且无墙钟回退；`coverageSatisfied` 要求至少 2 个有效样本（`quality!=missing` 且 `processCount/threadCount/cpuTimeMs/rssMB` 为真实数值，首样本 CPU 基线 partial 算有效资源样本）、含至少 1 个数值 CPU 样本、首个有效样本偏移 ≤ 起始容差（max(1500ms, 2×sampleInterval)）、末个有效样本偏移 ≥ 计划时长 − 结束容差（max(1500ms, cycle+2×sampleInterval)）、**最后有效样本减首有效样本跨度 ≥ 完整计划时长 `plannedDurationMs`（旧末容差不能替代完整跨度）**、最大跨任务有效间隔 ≤ max(5000ms, 3×cycle)、单调心跳 ≥2 次且最大心跳间隔 ≤ max(3000ms, 3×observeEvery) 且无墙钟回归；全缺测、跨度不足、仅首末覆盖但中段长断档或起止不足均不通过；任务之间周期空载属设计节奏，不插值补点；若有效样本首末跨度未达完整计划时长，则按 `tailBudgetMs=max(3000, min(15000, cycle+3000))` 有界尾部按周期继续白名单负载轮转，直至首末有效样本跨度达标或预算耗尽，耗尽仍不足则不通过；`loadHealthy` 要求 `tasksFailed=0 && submitErrors=0`（真实失败/提交错误使完成失败）；`cleanupOk` 要求 shutdown 未抛错且服务确实 `closed=true`、活动采样器 0、助手终止、运行/排队任务 0、临时根残留 0（shutdown 异常不得记为 `serverClosed=true`）。`complete=true` 退出码 0，否则 4；SIGINT 130 / SIGTERM 143。默认自动回归只运行约 10 秒短测验证真实时钟/有效覆盖/心跳/加权开销/清理/脱敏与参数安全；**1800 秒正式长测不在自动回归内**，由操作者在正常本机以仓库外显式新目录运行并保留实际起止/资源/清理证据。受当前执行沙箱限制无法写入的指定外部 dev 目录，程序本身不绕过路径与归属校验。

### 模块、证据与测试命令

- 模块：`tools/w13-core.mjs`（采样中心/进程树归因/PID 复用与跨任务拒绝/数据模型/聚合/增长/并发/对比/快照校验/Markdown 报告/预算降噪/有界清理）、`tools/w13-provider.mjs`（macOS libproc 助手封装、Linux procfs、显式缺测降级）、`tools/w13-macos-proc.py`（固定 libproc 助手）、`tools/w13-process-tracker.mjs`（AsyncLocalStorage 自有任务上下文/子进程登记，不接受客户端 PID）、`tools/w13-observer.mjs`（持续观测专项）；`w07-collector.mjs`/`w11-process.mjs` 仅加自有根登记 hook，`w12-core.mjs`/`w12-server.mjs`/`w12-center.mjs` 接入 W13 生命周期、只读 API、静态资源与启动提示；页面 `w12.html`、`assets/w13.js`、`assets/w13.css`；Schema `schema/w13-monitor-snapshot-v1.schema.json`。
- 测试：`tests/w13-core.test.mjs`（14 项：快照/报告/脱敏/严格回读与 Schema；进程树/PID 复用/跨任务/外部进程拒绝；缺测与平台磁盘缺失降级/告警聚合；真实 macOS libproc 采样、sampleClock 同域 verified 与助手清理；增长/预算降噪/并发/可比基线；有界历史/样本截断保留峰值/关闭清理；静态安全边界；归属硬约束与协议健壮性（直接子进程/非自有拒绝/EPIPE/超时重启/旧响应隔离）；Linux procfs 归属/身份/竞态与不猜页大小/时钟换算；采样准确性（首样本基线/缺测间隔/部分树重现不重复累计/errors 截断/过期与伪造拒绝）；并发单纯重叠与压力上界区分/配对一致；观测有效覆盖/全缺测拒绝/中段断档/首末容差/心跳/墙钟回退/清理 shutdown 异常；观测首末有效样本跨度 >= 完整计划时长且旧末容差不足；新生后代完整采样窗口 CPU 归属/同域时钟或完整遍历确认/未确认 new-descendant-unverified 低估且不冒认新根/畸形 sampleClock 拒绝）；`tests/w13-cli.test.mjs`（2 项：真实 W12 任务、W13 只读 API、首样本基线与真实 R 短任务新后代树占比核对、导出回读/隐私、可比/不可比、并发、负例、取消清理、bind 失败清理预热助手；持续观测 CLI 10 秒真实时钟短测、参数/输出目录安全、有效样本首末跨度 >= 计划时长与尾部轮转/心跳/加权开销/脱敏/清理）；`tests/w13-browser-acceptance.cjs`（5 项：file:// 离线只读零网络零存储/V/T/D 不伪造；真实 W12 CLI 回环 W13 实时采样/归因/图表/告警/增长/rusage/并发/真实 R 短任务新后代占比核对；可比与不可比对比/导出 JSON+MD 回读/离线导入/重算指纹后的未知嵌套字段与非法嵌套值仍拒绝且无渲染异常；受控演示隐藏并停轮询/390px 无溢出/键盘回放/W12 交互；全新 file:// 离线导入真实快照/严格嵌套拒绝/合法 new-descendant-unverified 原因码接受并提示可能低估/零网络）。
- 证据：`evidence/w13-core-tests.log`、`w13-cli-tests.log`、`w13-browser-acceptance.log`；浏览器验收 `desktop-w13-center.png`、`narrow-w13-center.png`、`w13-browser-report.json`、`w13-browser-snapshot.json/.md`；测试自建 `.w12-tmp-*`/任务证据按 W12 精确归属清理，短测观测输出在临时父目录创建并在断言后清理，不覆盖任何既有历史证据；W13 不持久化历史到磁盘（内存历史上限 40，服务重启清空，磁盘旧证据不被覆盖）。
- 独立运行命令：
  ```bash
  node --test spikes/workbench/tests/w13-core.test.mjs
  node --test spikes/workbench/tests/w13-cli.test.mjs
  NODE_PATH="$(npm root -g)" node spikes/workbench/tests/w13-browser-acceptance.cjs
  # 完整回归（32 阶段，含 W12 阶段 27–29 与 W13 阶段 30–32）
  NODE_PATH="$(npm root -g)" bash spikes/workbench/tests/run-acceptance.sh
  ```

## 直接打开与本地加载

1. 用本地浏览器直接打开 `spikes/workbench/index.html`（`file://` 静态页面）。启动即加载内置合成样例作为「当前工作台」，并预置 W03 内置合成运行组（3 次运行）作为「对比组」；顶部对比横幅立即显示默认基线 `#1 → 候选 #3` 的退化、CPU 与内存摘要。默认工作台顶部常显 W05 实时监控入口 `#w05Entry`（仅静态说明与可复制命令，不在本页内采集、不写本页状态）；实时监控由上文 W05 CLI 独立启动并在独立 `monitor.html` 展示。顶部「可视化调试」按钮与 `#w06Entry` 可打开 W06 时间线调试与脱敏诊断报告（见 W06 章），不会替换或隐藏首屏原有层次。
2. 点击顶部「展开运行对比」进入对比视图，点击「返回工作台」/「收起」回到单份查看；对比横幅始终可见并显示「当前工作台」上下文，两者数据相互独立。
3. 单份查看：点击右上角「导入本地 JSON」选择 `.json`（≤ 1 MiB），仅内存校验与展示；成功后切换回工作台视图、重置筛选与旧诊断、更新「当前工作台」标签，但**不改变对比组**。错误文件保持当前单份数据与诊断不变；刷新页面恢复内置单份样例与内置运行组。
4. 「恢复样例」回到 W01 内置单份样例并清理旧诊断；W03 对比组的恢复使用对比面板内的「恢复内置运行组」。
5. 对比组多份导入：在对比面板点击「导入运行 JSON（多选）」，选择 **2–6 个 `.json` 文件**（单份 ≤ 1 MiB，合计 ≤ 4 MiB，仅接受 `.json`）。整批原子校验：任一文件解析/结构失败、出现重复、数量或总大小超限，整批不替换当前对比组，错误逐条显示在对比面板提示区（不静默丢弃）；全部通过时替换对比组，按 `meta.generatedAt` 绝对时刻正序排列（乱序输入自动排序），默认基线为最早、候选为最晚，重置规则与筛查条件并清空旧结果，不替换当前工作台数据。
6. 对比面板还提供「清除对比」（清空运行组与全部结果、规则/筛查复位；当前工作台若来自旧对比运行则标记为独立快照且数据不变）与「恢复内置运行组」。

随附合成资料（全部为合成/脱敏替代值，无真实私有数据）：

- 内置 `data/sample.json`（镜像 `data/sample.js`）：W01/W02 默认单份场景。
- `samples/diagnosis-scenario.json`、`samples/redacted-receipt-sample.json`：W02/导入流程场景。
- `samples/runs/run-1.json`（基线，4 任务/12 测试/4 日志/8 采样点，17:00）、`samples/runs/run-2.json`（中间，11 测试，17:45）、`samples/runs/run-3.json`（候选，12 测试，18:30）：W03 内置运行组，也可直接多选导入。
- `data/compare-runs.js`：内置运行组的 `file://` 静态镜像；修改 `samples/runs/run-*.json` 后运行 `node spikes/workbench/tools/embed-runs.mjs` 重新生成，单测会检查同步。
- `tests/fixtures/compare-edge-a.json` / `compare-edge-b.json` / `compare-edge-c.json`：W03 边界夹具（同名任务、跨任务重复测试 ID、零基线耗时/内存、阈值恰好命中、乱序采样、空样本、无交集），仅用于验证。
- `tests/fixtures/time-edges.json`、`tests/fixtures/injection.json`：W02 时间边界与安全验收夹具。
- `tests/fixtures/w04/privacy-fixture-tests.mjs`、`tests/fixtures/w04/privacy-sentinels.json`、`tests/fixtures/w04/slow-fixture-tests.mjs`、`tests/fixtures/w04/incomplete-fixture-tests.mjs`：W04 受控合成隐私/失败/超时/残缺测试集夹具；其中哨兵均为明确标注的虚构字符串，不是真实路径、账号或日志。
- `tools/collect-run.mjs`、`tools/w04-profiles.mjs`、`tools/w04-reporter.mjs`、`tools/w04-sampler-hook.mjs`、`tools/w04-receipt.mjs`、`tools/w04-integrity.mjs`：W04 本地采集 CLI 与可复用白名单脱敏回执构造/完整性校验路径。
- `evidence/w04-real-run-1.json`、`evidence/w04-real-run-2.json`、`evidence/w04-fixture-fail.json`：由本地采集/验收生成的两份独立真实 W 单测回执与一份失败夹具回执（位于忽略目录，不进入 Git；首次使用先运行下方 CLI 命令或统一验收脚本生成）。

`data/sample.js` 仍用 `node spikes/workbench/tools/embed-sample.mjs` 生成与校验。

## W03 运行对比：默认示例与预期值

内置运行组使用同一套稳定任务/测试 ID，但故意包含重名测试 ID 跨任务（`A-E-R1` 与 `R-R3` 都有 `T-COMMON-01`）、新增/缺失任务与测试、跳过/运行中项。打开页面即可在对比横幅看到：

- 基线 `#1`（2026-12-16 17:00:00 · Asia/Shanghai）→ 候选 `#3`（2026-12-16 18:30:00 · Asia/Shanghai）。
- **退化 2 项**：`新增失败 1`（`A-E-R1 / T-ECHO-02`，通过 400 ms → 失败 460 ms，+60 ms / +15.0%，候选失败日志 `L-ECHO-02-R3`）；`明显变慢 1`（`A-M-R2 / T-MEM-01`，200 ms → 520 ms，+320 ms / +160%，达到 ≥20% 且 ≥50 ms 阈值）。
- 其余测试：`持续失败 1`（`A-M-R2 / T-MEM-03`，基线/候选失败日志分别为 `L-MEM-03-R1` / `L-MEM-03-R3`）；`恢复 1`（`A-M-R2 / T-MEM-02`，600 ms → 580 ms，基线失败日志 `L-MEM-02-R1`，候选通过）；`无显著变化 4`（含两个 `T-COMMON-01`，分别属于 `A-E-R1` 与 `R-R3`）；`新增 2`（测试 `A-E-R1 / T-ECHO-04`、新增任务 `H-R4 / T-H-R4-01`）；`缺失 2`（测试 `A-E-R1 / T-LEGACY-01`、缺失任务 `iOS-R0 / T-IOS-OLD`）；`不可比较 2`（`A-E-R1 / T-ECHO-03` 基线通过→候选跳过；`R-R3 / T-MAT-02` 基线运行中→候选通过）。
- 合计 14 项，`退化 = 新增失败 + 明显变慢 = 2`。
- **CPU**：均值 44.5% → 55.1%，变化 **+10.6 pp**（原始 10.625 pp，默认阈值 ≥8 pp，超阈值）；峰值 50% → 65%，变化 **+15 pp**（默认阈值 ≥10 pp，超阈值）。
- **内存峰值**：1,950 MB → 2,350 MB，变化 **+400 MB**、相对 **+20.5%**（默认阈值 ≥15%，超阈值）。
- **采样条件**：基线/候选均 8 点、跨度 35 分、5 分钟等间隔相对采样时刻一致，因此可作异常判定；运行卡片与趋势表分别显示各次来源（合成样例/内置或导入文件名）与生成时间/时区。

### 操作与复验步骤

1. 打开对比视图，确认 3 张运行卡片按 `#1/#2/#3` 时间正序显示来源、生成时间（含时区）、任务/测试/日志/采样数与各指标；CPU 趋势图有均值/峰值两条线（6 个点），内存峰值趋势线有 3 个点；展开「查看各次运行指标表」可看到三次运行 `44.5/47.4/55.1%`、`50/56/65%`、`1,950/2,120/2,350 MB`。
2. 结论区与资源卡展示上述计数、前后值与增量；默认规则输入为 `20 % / 50 ms / 8 pp / 10 pp / 15 %`。
3. 切换基线与候选：
   - 选基线 `#2`、候选 `#3`：共 12 项；新增失败 1（`T-ECHO-02`）、明显变慢 1（`T-MEM-01`）、持续失败 1（`T-MEM-03`）、恢复 1（`T-MEM-02`）、无显著变化 6、新增 1（`T-ECHO-04`）、缺失 0、不可比较 1（`T-ECHO-03`）；CPU 均值 +7.75 pp、峰值 +9 pp、内存峰值 +230 MB（+10.8%），均未超默认阈值（阈值内）。
   - 点击「交换」或聚焦按钮按 `Enter`：`#3 → #1` 时方向反转，新增失败 1（`T-MEM-02`）、恢复 1（`T-ECHO-02`）、明显变慢 0（`T-MEM-01` 变快只记无显著变化）、缺失 2、新增 2；CPU 均值 55.1%→44.5%（-10.6 pp）、内存峰值 2,350→1,950 MB（-400 MB / -17%，反向相对分母为基线 2,350），全部阈值内。再次交换恢复默认。
4. 规则可调与保护：把「耗时相对增幅」改为 `200`，`T-MEM-01` 从明显变慢变为无显著变化，退化变为 1；把 CPU 均值阈值改为 `11`，均值项显示阈值内而峰值仍超阈值；把内存阈值改为 `25`，内存卡变为阈值内；输入空值或越界数字时保留上一条有效规则、结果不变并显示「规则未更新：…」；点击「恢复默认规则」复位全部输入、结论与卡片状态。全部阈值均允许输入 `0`：阈值为 0 表示任何实际正向增长（变化值 `> 0`）才命中，持平和下降永不触发；例如把五项规则都设为 0 时，`T-ECHO-01`（300→320 ms）与 `T-MEM-01` 变为明显变慢，而 `T-COMMON-01`、`T-MAT-01`（50→50 / 100→100 ms）仍为无显著变化；把基线与候选设为同一运行（或交换为下降方向）时所有资源与耗时判定均为未触发/阈值内，不出现「阈值内 `<0`」矛盾说明。
5. 筛查定位：类别下拉（全部/新增失败/明显变慢/持续失败/恢复/不可比较/新增/缺失/无显著变化，含数量）、线别（全部/A/R/H/iOS）、关键词（任务/测试 ID、标题、测试名、状态、失败/日志 ID、类别与说明）组合过滤；无结果时显示空态并可「重置对比筛选」；搜索 `T-COMMON-01` 命中两条不同任务的结果；搜索 `回声一致性` 命中 `A-E-R1` 的 6 条。
6. 从结果查看对应运行（不会跨运行错配）：
   - 在 `A-M-R2 / T-MEM-02`（恢复）点「基线失败日志」：工作台载入 `#1` 第 1 次运行副本，选中 `A-M-R2`，聚焦 `L-MEM-02-R1` 并显示 `F-MEM-02-R1`，不存在候选运行日志；点「候选测试详情」：载入 `#3`，`T-MEM-02` 为通过、无失败卡、聚焦该测试项。
   - 在 `A-M-R2 / T-MEM-03`（持续失败）分别点基线/候选失败日志：分别聚焦 `L-MEM-03-R1` / `L-MEM-03-R3`，标题/生成时间/任务集合与所选运行一致（`#1` 含 `iOS-R0`，`#3` 含 `H-R4`）。
   - 在 `A-E-R1 / T-ECHO-02`（新增失败）点「候选失败日志」：载入 `#3`，聚焦 `L-ECHO-02-R3`，失败原因为合成运行 R3。
   - 资源卡上的「基线/候选 CPU 峰值诊断」「基线/候选 内存峰值诊断」：按所选运行载入工作台并复用 W02 诊断；例如候选 CPU 峰值载入 `#3`、锚点 18:25:00（窗口内 3/8 点、警告 `L-WARN-R3`）；基线内存峰值载入 `#1`、锚点 17:00:00（窗口内 2/8 点、含 1,950 MB，无窗口日志）。
   - 对比组保持原基线/候选与结果不变，顶部「当前工作台」标签明确变为该运行副本；返回对比后可继续操作。
7. 多份导入与边界复验：
   - 多选导入 `samples/runs/run-3.json`、`run-1.json`、`run-2.json`（乱序）：按时间重排为 `#1/#2/#3`，提示逐条列出文件映射，当前工作台不变，筛查/规则复位。
   - 导入 `tests/fixtures/compare-edge-b.json`、`compare-edge-a.json`、`compare-edge-c.json`（乱序）：排序为 A（20:00）、B（20:30）、C（21:00，Asia/Shanghai）；默认 A→C 共 8 项：新增 1（C 的 `H-Y3/T-Y3`）、缺失 7（A 的 7 项），退化 0，资源「不可比较（候选无采样）」，趋势只对非空采样运行绘点。
   - 把候选改为 B（A→B）：新增失败 1（`R-X2 / T-DUP`，候选日志 `L-DUP-B`）、明显变慢 1（`A-E-X1 / T-EDGE`，250 ms → 300 ms，恰好 +50 ms / +20%，达到阈值）、恢复 1（`A-E-X1 / T-BASE-FAIL`，基线日志 `L-BASE-FAIL-A`）、无显著变化 2（`A-E-X1 / T-DUP` 与 `T-ZERO`）、新增 1（`T-NEW`）、缺失 1（`T-BASE-ONLY`）、不可比较 1（`T-SKIP`，基线跳过→候选通过，不判为恢复）；同名任务「同名任务」的两个任务及两个 `T-DUP` 分别对齐：`A-E-X1/T-DUP` 为无显著变化，`R-X2/T-DUP` 为新增失败。资源：CPU 均值 0%→25%（+25 pp）、峰值 0%→50%（+50 pp）超阈值；内存峰值 0→100 MB（+100 MB），基线峰值为 0 时相对变化显示「相对变化不适用（基线 0）」且不触发内存相对上升异常；`T-ZERO` 耗时 0→100 ms 显示 +100 ms 且相对 N/A，不因零基线误报变慢。
   - 采样条件差异：若导入边界 A 与一个 3 点/15 分的候选（可用 `tests/fixtures/compare-edge-c.json` 在内存中改采样构造），会显示「需复核（采样条件不一致）：样本点数不同 / 采样跨度不同」，仍展示差值但不作异常判定，不出现 `NaN` / `Infinity`。
   - 错误/重复/上限：坏 JSON、错误版本、重复内容或同标题+生成时间、一次 7 份（>6）、单份 >1 MiB、合计 >4 MiB 均整批拒绝并逐条列出错误，旧对比组与当前工作台保持不变；清除对比后运行/结果 DOM 清空且控件禁用，恢复内置运行组后回到默认 3 次/14 项/默认规则。

### 对齐、统计口径与边界

- **稳定键**：按 `(taskId, testId)` 对齐；测试 ID 只在任务内唯一，跨任务允许重复；任务按 ID 而非标题对齐，因此同名任务不会合并、改名不会错配。缺失/新增区分任务级与测试级；不计入退化或恢复。
- **测试分类**：通过→失败=新增失败；失败→失败=持续失败；失败→通过=恢复；通过→通过且实际正向增长并同时满足耗时相对/绝对阈值=明显变慢，否则无显著变化；仅基线存在=缺失；仅候选存在=新增；任一侧为 `skipped` / `running`（或基线不是通过与失败的普通状态组合）归不可比较，不误判恢复/改善/变慢。基线运行中、候选失败也不判为新增失败（仅提示）。
- **耗时**：`delta = candidate - baseline`；相对增幅仅在基线耗时 `> 0` 时计算，否则为 `null` 并显示「相对变化不适用（基线 0 ms）」；变慢必须满足 `delta > 0`、`delta` 达到绝对阈值且 `delta / baseline` 达到相对阈值（阈值使用数值稳健比较，`≥` 即命中，但不按界面显示精度取整；显示按四舍五入）。只有两侧均为通过/失败状态时才计算耗时增量，跳过/运行中不计算假增量；基线耗时为 0 时不触发变慢。
- **CPU**：均值 = 全部采样 `cpuPct` 算术平均（使用 Neumaier 补偿求和降低均值累积误差），峰值 = 最大 `cpuPct`；变化单位为百分点（`pp = candidate - baseline`），基线 0 可正常计算百分点差；只有 `delta > 0` 且达到阈值才触发异常，持平和下降永不触发；不计算 CPU 相对百分比。
- **内存**：峰值 = 最大 `memoryMB`；变化 `MB = candidatePeak - baselinePeak`；相对百分比仅在基线峰值 `> 0` 时计算，基线 0 时 `null`（不显示 0% 或无穷大）；只有 `deltaMB > 0`、相对百分比达到阈值且基线峰值 `> 0` 才触发异常；持平和下降永不触发。
- **资源异常规则**：默认 `耗时相对 ≥20% 且绝对 ≥50 ms`、`CPU 均值上升 ≥8 pp`、`CPU 峰值上升 ≥10 pp`、`内存峰值上升 ≥15%`。规则阈值均允许为 `0`，含义为“任何实际正向增长（变化值 > 0）即命中”；持平（含 `+0` / `-0`）与下降永不触发，因此不再使用 `delta >= 阈值` 直接比较，而是先通过稳健正增长判断（`> 0`）再做阈值比较。所有正增长与阈值比较采用相对容差 `1e-12` 的数值稳健比较，吸收十进制小数差值、百分比换算与均值累积误差（例如 CPU 均值 24.3→32.3 原始浮点差为 7.999999999999996，仍应命中 8 pp；22.3→32.3 原始差为 9.999999999999996，仍应命中 10 pp；内存 100.1→115.115 命中 15%、耗时 250.1→300.12 ms 命中 +20% 且 +50.02 ms），但不按界面显示精度（如 0.1 / 1 位小数）取整；明显低于阈值的差值（如 8.01 pp、15.01%、50.03 ms）不会误报。无样本、采样条件不一致、不可比较、零分母（基线内存峰值 0 / 基线耗时 0）保护全部保留；计算用原始值，展示按四舍五入，零阈值的说明与卡片/横幅文案保持数值一致。
- **采样条件**：仅当基线/候选均有采样，且采样点数、采样跨度（毫秒）与相对采样时刻数组完全一致时，才进行资源异常判定；任一不同（含单侧/双方空采样）只展示前后值与差值并标记「需复核（采样条件不一致）」或「不可比较」，不判为异常。采样数量/时长差异是保守降级，不推断原因。
- **空数据/零基线**：无采样时指标为 `null` 显示 `—`，不显示 0；基线为 0 不产生 `NaN` / `Infinity`，不触发相对百分比异常或耗时变慢；零阈值下持平与下降不触发；缺失、跳过、运行中不参与恢复/改善统计；空组时对比面板显示空态且控件禁用。
- **非因果声明**：测试耗时、CPU、内存差异只表示观测差异，不等同于代码因果；界面与 README 均提示结合采样条件、样本量、阈值与基线可比性判断。
- **清除/替换**：清除、恢复内置组或成功导入新批组都会重建结果、重置筛查与规则；失败批次不改动现有对比组，错误提示常驻直到关闭或下一次操作；对比组与当前工作台副本分离，打开运行会载入独立副本并切换工作台。

## W02 性能与日志联合诊断（保留）

内置合成样例下：

### 1. 从资源峰值查附近警告/错误

1. 点击「02 / 资源趋势」工具栏的 `CPU 峰值`（或 `内存峰值`；默认样例两者都在 14:40）。
2. 默认窗口 `前后 5 分钟`（含端点 14:35:00–14:45:00）：锚点 14:40，来源 `CPU 峰值`，全局资源；采样 `窗口内 3 / 12 点`（14:35 / 14:40 / 14:45），相对 `早 5 分` / `同刻` / `晚 5 分`；CPU 区间 61.3%–82.3%（均值 73.4%），内存 2,130–2,320 MB（均值 2,213 MB）；日志 `筛选范围 · 窗口内 10 条（错误 1 · 警告 2 · 信息 6 · 调试 1）`。
3. 时间窗改为 `前后 10 分钟`：采样 `5 / 12 点`，日志 `19 条（错误 2 · 警告 3 · 信息 13 · 调试 1）`；级别 `错误` 命中 `L-AE-03`；`警告` + 搜索 `基线` 命中 `L-A04-01`。
4. 也可点击图上采样点、展开采样表点「选择」或用「选择采样点」下拉；日志范围可切 `筛选范围 / 当前任务 / 全部日志`；「恢复全时段」查看全部 12 点与 19 条；「收起诊断」清空状态并把焦点还给 `CPU 峰值`。

导入 `samples/diagnosis-scenario.json`：`CPU 峰值` 锚点 14:41，前后 5 分钟命中 `4 / 7` 点、`5` 条日志（错误 1 · 警告 1 · 信息 2 · 调试 1）；`内存峰值` 锚点 14:36，命中 `3 / 7` 点、`4` 条日志（含右端点 14:41:00 调试日志）。

### 2. 从失败/日志反查前后资源

- 内置样例选中失败任务 `A-E-01`，点失败卡片「查看前后资源」（或日志「看资源」/ 诊断日志「设为锚点」）：失败日志 `L-AE-03` 在 14:41:55，窗口 14:36:55–14:46:55，命中 `2 / 12` 点（14:40 早 1 分 55 秒 / 14:45 晚 3 分 5 秒），窗口日志 11 条（错误 2 · 警告 2 · 信息 6 · 调试 1），锚点日志高亮标记，图表显示阴影与锚点线。
- `samples/diagnosis-scenario.json` 失败卡「查看前后资源」：锚点 14:40:45，命中 `3 / 7` 点，最近样本 14:41:00（晚 15 秒）。
- 日志反查不改任务详情/筛选；锚点日志所属任务被筛选隐藏时，诊断日志范围自动切到「全部日志」；已筛掉目标时也可在主日志/诊断日志的「全部日志」点失败日志的「失败定位」，自动清任务筛选、选中目标任务并聚焦正确日志。

### 3. 时间边界规则

- 所有时间按绝对时刻比较、按 `meta.timezone` 显示（含秒）；`2026-12-16T15:00:00+08:00` 与 `2026-12-16T07:00:00Z` 视为 `同刻`。
- 窗口为对称闭区间 `[锚点 - 窗口, 锚点 + 窗口]`，可选 `5 / 10 / 15 / 30` 分钟，端点计入；日志与采样可同刻，多条同刻日志按时间再按 ID 稳定排序；资源采样同一绝对时刻重复会被校验拒绝（不同时区写法同样视为重复）。
- 资源采样导入按时间升序，允许乱序/不等间距，图表横轴按真实时间比例，窗口阴影按时间裁剪；窗口无样本显示最近全局样本与相对时间，锚点越界不画锚点线，无日志/空数据有明确空态。

### 4. 键盘与窄屏（W01/W02/W03/W04）

- W02 图上采样点 `role="button"` 可 `Tab` 聚焦、`Enter`/`Space` 设为锚点；诊断日志「设为锚点」替换按钮时焦点移入诊断面板；收起后回 `CPU 峰值`。
- W03 对比面板所有选择/交换/规则/筛查/操作按钮为原生控件；结果打开运行后焦点落在对应日志/测试项/诊断面板；清除、恢复、规则错误与焦点上下文均有测试。
- 390px 下 W01 单份视图、W03 对比视图与 W04 实测回执（含动态 `W` 线别页签）均单列排布、无横向溢出；W03 运行卡片、资源卡、趋势卡、结果项与按钮自动换行，指标表在自身滚动容器内横向滚动，不撑开页面。

## 数据格式 v1.0（保持兼容）

参考独立 Schema：`schema/workbench-v1.schema.json`（JSON Schema 2020-12 风格）。**`schemaVersion` 仍为 `"1.0"`**；W02/W03 未改动格式，W04 仅做最小向后兼容扩展：`meta.collection` 为**可选**闭合对象（旧文件不要求），任务 `line` 允许 `W`（只用于 W 线工作台自检，不属于 A/R/H/iOS），旧 W01/W02/W03 数据文件无需修改即可继续校验、单份查看、批量对比与 W02 诊断。对比与诊断均由现有 `tasks.failures`、`logs`、`resources.samples` 推导，运行时由 `assets/workbench-core.js` 本地校验。

```json
{
  "schemaVersion": "1.0",
  "meta": {
    "title": "快照标题（1–80 字符）",
    "source": "synthetic | redacted-local",
    "generatedAt": "2026-12-16T06:50:00Z",
    "timezone": "Asia/Shanghai",
    "note": "来源与脱敏说明（1–240 字符）",
    "collection": {
      "line": "W",
      "tool": "w04-collector",
      "target": "W-UNIT",
      "scope": "target-test-process",
      "cpuBasis": "logical-cpu-capacity-share",
      "rssUnit": "MB",
      "logicalCpus": 10,
      "sampleIntervalMs": 100,
      "timeoutMs": 8000
    }
  },
  "tasks": [
    {
      "id": "A-E-01",
      "line": "A | R | H | iOS | E | M | P | B | W",
      "title": "任务标题",
      "status": "queued | running | passed | failed | blocked",
      "updatedAt": "2026-12-16T06:42:00Z",
      "summary": "任务摘要",
      "tags": ["标签"],
      "tests": [
        {
          "id": "T-AE-02",
          "name": "测试名",
          "status": "passed | failed | running | skipped",
          "durationMs": 528,
          "summary": "测试摘要"
        }
      ],
      "failures": [
        {
          "id": "F-AE-01",
          "testId": "T-AE-02",
          "logId": "L-AE-03",
          "location": "src/emotion/echo_parser.ts:142:17",
          "reason": "失败原因"
        }
      ]
    }
  ],
  "logs": [
    {
      "id": "L-AE-03",
      "taskId": "A-E-01",
      "testId": "T-AE-02",
      "at": "2026-12-16T06:41:55Z",
      "level": "error | warn | info | debug",
      "message": "日志正文",
      "location": "src/emotion/echo_parser.ts:142:17"
    }
  ],
  "resources": {
    "samples": [
      { "at": "2026-12-16T06:50:00Z", "cpuPct": 46.2, "memoryMB": 1968 }
    ]
  }
}
```

关键约束（详见 Schema 与 `assets/workbench-core.js`）：

- **严格闭合**：根节点、`meta`、任务、测试、failure、日志、资源采样、`meta.collection` 与 `meta.monitor` 均不允许未定义字段；`schemaVersion` 仅接受 `"1.0"`；`meta.collection` 可省略（旧文件兼容），出现时必须包含全部 9 个白名单字段且值符合枚举/范围（`line="W"`、`tool="w04-collector"`、`target` 仅 `W-UNIT`/`W-FIXTURE`/`W-SLOW`、`scope` 仅 `target-test-process`、`cpuBasis` 仅 `logical-cpu-capacity-share`、`rssUnit` 仅 `MB`（旧 `MiB` 拒绝）、`logicalCpus` 1–1024 整数、`sampleIntervalMs` 50–5000、`timeoutMs` 100–600000 且不小于采样间隔）。`meta.monitor` 可省略（旧文件/W04 兼容），出现时包含全部 21 个白名单字段（`line="W"`、`tool="w05-monitor"`、`target="W-MONITOR"`、`scope="target-process"`、`cpuBasis="logical-cpu-capacity-share"`、`rssUnit="MB"`、`logicalCpus` 1–1024、`intervalMs` 100–60000、`startedAt/endedAt`、`durationMs` 0–3600000（3600 秒为格式上限；CLI 请求上限 3500 秒预留收尾余量，实际 `elapsedMs` 不静默截断）、`status` 枚举、`complete`、`thresholds{cpuPct 0–100, memoryMB 0–65536}`、`sampleCount` 1–1000000、`snapshotSampleCount` 1–96、`downsampled`、`downsamplePolicy` 枚举、`anomalyCount`、`pauseCount`、`rawSamplesSha256` 64 位小写十六进制）；`meta.collection` 与 `meta.monitor` **互斥**。
- **ID**：`[A-Za-z0-9][A-Za-z0-9._-]+`，2–40 字符；任务 ID、failure ID、日志 ID 全局唯一；同一任务内测试 ID 唯一（跨任务可重复，W03 按任务 ID + 测试 ID 对齐）。
- **时间**：带时区 ISO 8601（`Z` 或 `±HH:MM`）；`meta.timezone` 需为有效 IANA 时区名（如 `Asia/Shanghai`），仅用于显示。
- **线别归一化**：接受 A/R/H/iOS 与兼容别名 E/M/P/B；运行时写入归一化 `line`（E/M/P/B → A）并保留 `sourceLine`；`W` 为独立的工作台/监控自检线，不归入 A/R/H/iOS，仅用于 W04/W05 回执并在界面明确标注。含 `meta.collection` 的回执所有任务线别必须为 `W`，且 `source` 与白名单 `target` 对应（`W-UNIT` → `redacted-local`；`W-FIXTURE`/`W-SLOW` → `synthetic`）；含 `meta.monitor` 的快照所有任务线别必须为 `W` 且 `source` 必须为 `redacted-local`；`W` 线任务必须附带 `meta.collection` 或 `meta.monitor`，二者不可同时出现；`meta.monitor.snapshotSampleCount` 必须等于 `resources.samples` 数量且满足 `downsampled/sampleCount/策略` 一致性，状态 `limit-reached/completed` 必须 `complete=true`，`window-closed/interrupted/failed` 必须 `complete=false`；互相矛盾的数据在校验阶段拒绝。
- **引用完整性**：failure 必须指向本任务状态为 `failed` 的测试；日志必须存在且同属当前任务，日志 `testId` 非空时需与 failure 的测试一致；每个 `failed` 测试至少有一条 failure；日志的 `taskId`/非空 `testId` 必须存在。W03 每个运行各自维护 failure→log 映射，打开运行时只解析该运行副本。
- **单位与范围**：`cpuPct` 为 `%`（0–100）；`memoryMB` 为数值范围 0–65536 的十进制 MB 内存口径（1 MB = 1,000,000 字节；W04 回执在 `meta.collection.rssUnit="MB"` 明确 `process.memoryUsage().rss() / 1,000,000`，旧 W04 `MiB` 值被拒绝）；资源采样按绝对时刻不可重复，运行时按时间升序。W04 的 `cpuPct` 基为全逻辑核容量占比（`100%` 占满全部逻辑核，`meta.collection.logicalCpus` 给出核数），不是单核百分比或整机采样。
- **单文件上限**：任务 ≤ 60；每任务测试 ≤ 30、failure ≤ 12、标签 ≤ 6；日志 ≤ 240；资源采样 ≤ 96；单份 JSON ≤ 1 MiB；字符串有明确长度上限。
- **W03 对比组上限**：一次多选 2–6 份运行；单份 ≤ 1 MiB；合计 ≤ 4 MiB；整批原子校验，按规范化内容指纹与「标题 + 生成时间 + 时区 + 来源」身份去重；超限/重复/错误整批拒绝并明确列出，不静默丢弃、不残留旧结果。

## 合成样例与脱敏边界

- 随附 W01/W02/W03 样例（含 `samples/runs/run-*.json` 与边界夹具）中的任务、测试、日志、路径、时间与资源数值**全部为合成内容**，不含真实账号、真实日志、真实桌面内容、窗口标题、凭据或浏览器资料。
- W04 **真实回执**（`w04-real-run-1/2.json`）来自本机实际执行 W 工具自有单测 `tests/unit.test.mjs`：只保留白名单纯 W 测试的静态名称、稳定 ID、真实通过状态与耗时、实际进程 CPU/RSS 采样和真实时间；原始错误/路径/命令/环境变量/标准输出等不采集，不含 A/R/H/iOS 真实运行数据，也不冒充四线真实运行。
- W04 **受控合成夹具**（`w-fixture` / `w-slow` / `w-partial` 与 `privacy-sentinels.json`）刻意包含虚构哨兵名称、路径、错误、stdout/stderr、跳过原因与环境变量，仅用于验证白名单脱敏、失败定位、超时/取消清理与不完整集合拒绝；夹具回执 `source="synthetic"`、目标为 `W-FIXTURE`/`W-SLOW` 并明确标注受控合成实测，不来自真实项目，不得标为真实运行。
- `meta.source` 是数据自声明字段：`synthetic` 显示「合成样例」，`redacted-local` 显示「本地脱敏回执」；工作台不联网核验来源，也不保证导入文件完成真实脱敏；请勿把未脱敏的真实数据放入离线页面或证据。
- 单份数据与 W03 对比组都只在当前页面内存中存在；不使用 `localStorage` / `sessionStorage` / `IndexedDB` / Cookie，不下载、不上传、不写文件；刷新后恢复内置样例与内置运行组。
- 测试与截图使用合成样例、合成边界/注入夹具、受控合成隐私哨兵夹具与 W 工具自有单测的真实脱敏回执；未读取真实桌面、其他工程、真实私有日志或现有浏览器配置。
- 证据与生成回执位于被 `.gitignore` 忽略的 `spikes/workbench/evidence/`，不进入 Git。

## 安全设计

- **CSP**：`index.html` 的 meta CSP 为 `default-src 'none'`、`script-src 'self'`、`style-src 'self'`、`connect-src 'none'`、`object-src 'none'`、`frame-src 'none'`、`base-uri 'none'`、`form-action 'none'` 等；仅加载本地脚本 `data/sample.js`、`assets/workbench-core.js`、`data/compare-runs.js`、`assets/app.js`。
- **无任意 HTML**：全部动态内容（含 W03 对比横幅、运行卡片、趋势 SVG、资源卡、规则/错误提示、结果项、按钮）使用 `document.createElement` / `createElementNS` 与 `textContent` 构建；无 `innerHTML`、`outerHTML`、`insertAdjacentHTML`、`document.write`；无内联事件处理器、无内联样式、`eval` / `new Function` / 动态脚本；无 `<a>`、图片、iframe、object/embed 注入面。
- **无网络能力**：不调用 `fetch`、XHR、WebSocket、EventSource、sendBeacon；不引用外部字体、CSS、JS、图片或链接；CSP `connect-src 'none'` 阻止连接。`assets/app.js` 中 `http://www.w3.org/2000/svg` 仅是 SVG 命名空间字符串；Schema 中 `$schema` 不会被运行时加载。
- **不受控文件防护**：单份导入仅接受 `.json` ≤ 1 MiB；W03 多选导入先校验数量/总大小/扩展名/单份大小，再按 UTF-8 文本读取并逐个做 JSON 解析与严格 Schema 校验、重复指纹/身份检查；全部错误在对比面板内以纯文本列表显示（最多展示 12 条并明确标注剩余数量），当前对比组与工作台不受影响。
- **恶意字段处理**：运行标题/来源/文件名、任务标题、测试名、摘要、日志、失败原因等一律纯文本渲染；即使包含 `<img onerror>`、`<b onmouseover>`、`<script>` 也只显示字面文本；ID 经正则校验后才进入 `data-*` 属性；W03 恶意输入验收覆盖对比面板与打开运行后的详情。
- **W04 本地采集边界**：仅显式白名单目标（`w-unit` / `w-fixture` / `w-slow` / `w-partial`），固定 argv 无 shell/无命令拼接，不接受任意路径或用户命令；检测到 `W04_COLLECTOR_ACTIVE=1` 时拒绝嵌套调用。目标子进程 `stdio:'ignore'` 丢弃原始 stdout/stderr，只传最小内部环境变量；报告器只按白名单文件写出安全事件与脱敏完整性标记，不写原始名称/错误/路径/堆栈；回执构造器再按白名单重建并调用 `workbench-core.js` 校验格式/长度/引用/时间窗口/上限/预期测试集合完整，失败只回通用错误。输出限定在 `spikes/workbench/` 内且使用独占 `wx` 创建，不覆盖已有文件；成功与错误提示均不回显用户传入输出文件名/路径；临时目录仅含白名单事件/采样/完整性标记，位于工作台 `evidence/.w04-tmp-*`（权限 `0700`、忽略目录），在正常、超时、取消与错误路径清理；超时/取消强杀自建目标进程组。采集工具不被浏览器页面加载，不引入脚本/网络能力；虚构隐私哨兵测试验证回执、CLI 输出、错误与页面均不回显敏感原值。核心校验拒绝旧 W04 `MiB` 内存单位、`collection` 与任务线别/来源矛盾以及合成夹具冒充真实目标。
- **W05 实时监控边界**：`monitor.html` 使用与静态页同等严格的 CSP（`default-src 'none'`、`script-src 'self'`、`style-src 'self'`、`connect-src 'none'` 等），仅加载本地 `assets/monitor.css` 与 `assets/monitor.js`，无内联脚本/样式/事件、无 `<a>`/iframe/object/embed/外链/URL；`monitor.js` 不含 `innerHTML`/动态代码/网络 API/存储/`postMessage`/当前挂钟计时，全部动态内容通过 `createElement(NS)` 与 `textContent` 构建；只暴露受控 `applyFrame` 与 `getDiagnostics`，严格白名单校验帧字段/类型/范围/枚举/数组上限（样本/帧 ≤240 点、异常 ≤60 段，畸形帧返回 false 且不改状态），图表/异常列表/样本表各有界（180/20/8）。隔离 Chrome 由 Playwright 以 `file://` 打开，无 HTTP 服务器/监听端口，上下文 `offline` 且拦截所有 `http(s)/ws(s)` 并计数，外部请求零容忍；不读取现有浏览器 profile、不操作真实桌面。白名单目标 `tools/w05-target.mjs` 由固定脚本路径 + 单一数值间隔参数启动，`stdio` 忽略原始输出，仅受控 IPC 白名单消息；驱动不接受任意命令、不扫描 PID、不调用其他线；输出目录限 `spikes/workbench/` 内不存在的新目录、文件 `wx`/`0600`、拒绝覆盖，失败/取消/窗口关闭/目标失败统一清理目标进程组、隔离浏览器与文件句柄；报告/快照/日志仅白名单固定字段与非敏感数值/时间，聚合哈希核对完整证据；不自动加载任何外部数据或写持久化。`--stdio-control` 只接受 `pause/resume/stop` 三词白名单。`w05-long-run.mjs` 默认强制 1800 秒、headless、锁定控制；`--self-test` 须显式传入且仅用于短时链路验证，不宣称 1800 秒认证。
- **W06 报告与导出边界**：`index.html` 当前加载 5 个本地脚本（原 4 个 + W11 共享核心 `assets/w11-core.js`）、无内联脚本/样式/事件/`<a>`/外链；`app.js` 与 `workbench-core.js` 无 `innerHTML`/动态代码/网络 API/持久化。报告生成全部由 `workbench-core.js` 纯函数完成，不读文件/环境/时钟/随机；白名单重建只保留别名、结构化数值、枚举、时间与固定中文模板，原始标题/标识/路径/自由文本/文件名/HTML/Markdown 链接不进入报告文本、预览与下载名；动态 DOM 仅 `createElement`/`textContent`，本地原始详情不参与报告。浏览器下载仅在按钮点击事件中通过 Blob + `download` 属性触发，固定脱敏文件名，不自动写盘。`tools/w06-report.mjs` 与 `tools/w06-formal-recheck.mjs` 共用 `tools/w06-safe-io.mjs`：输入读取前核对普通文件（`lstat`+`fstat`/`O_NOFOLLOW`，拒绝设备/目录/符号链接/特殊文件）与 1 MiB 上限；输出仅允许 `evidence` 真实目录直接子目录中的全新目录（`realpath` 校验，拒绝父目录符号链接越界、既有目标、嵌套写入与 `w05-long-*` 保护命名），先写 `evidence/.w06-tmp-*` 暂存目录再原子重命名，失败清理无半成品；所有错误为固定脱敏文案，原始路径/参数/键名/键值/校验路径和 Node 原始异常不回显，成功输出不回显任意 `--out-dir` 原文；正式长测快照仅可选只读复验，不参与日常自动回归。
- **W07 统一可观测性边界**：`index.html` 当前恰好 5 个本地脚本（原 4 个 + W11 共享核心）、无内联/事件/`<a>`/外链，`app.js`/`workbench-core.js` 无动态 HTML/网络/持久化；W07 视图动态节点全部 `createElement`/`textContent`，回执校验拒绝路径/HTML/URL/控制字符和字段注入，错误只返回脱敏错误计数。CLI `tools/w07-collect.mjs` 仅运行固定白名单 profile（A 通过 W 内 `python3 -B` unittest 适配器逐项真实计时，R/iOS 使用 Node TAP 结构化输出，H 只读核验），无 shell/任意命令/任意路径，显式最小环境变量（`PATH`、`HOME/TMPDIR` 指向 `evidence/.w07-tmp-*`），spawn 子进程组超时/取消/输出超限强杀并清理临时目录；原始 stdout/stderr 仅内存解析身份/状态/耗时，不写回执/日志/错误；报告导出逐项白名单重建（本地别名、固定枚举/模板、结构化数值/哈希），不保留任意 targetId/profile/adapterVersion/resource.reason/gaps 文本/title/roundId/原始测试 ID。`tools/w07-io.mjs` 校验 `evidence` 根目录为工作台真实目录（拒绝其自身/父级符号链接越界与工作台外/嵌套/受保护命名 `w05-long-*`、`w06-independent*`、`w07-independent-*`），暂存 `0600` 后通过 `linkSync` 原子发布且不覆盖竞态目标；不回显任意输出路径/命令/标题/原始异常。W 侧 H 检查脚本只读公开索引/元数据，不写文件、不启动子命令、不读取原始素材；不读取或扫描其他工作树、真实桌面、私有日志或凭据，不使用禁用的中继/上传服务。

## 测试与复验

全部测试离线重复执行，使用本机 Node、全局 Playwright 与 `/Applications/Google Chrome.app`；不安装依赖、不联网。Playwright 使用自动创建的隔离临时配置，不读取现有浏览器 profile，并将上下文设为离线。

在仓库根目录运行：

```bash
bash spikes/workbench/tests/run-acceptance.sh
```

或分开运行：

```bash
node --test spikes/workbench/tests/unit.test.mjs
node --test spikes/workbench/tests/w04-core.test.mjs
node --test spikes/workbench/tests/w04-cli.test.mjs
NODE_PATH="$(npm root -g)" node spikes/workbench/tests/browser-acceptance.cjs
node --test spikes/workbench/tests/w05-core.test.mjs
node --test spikes/workbench/tests/w05-cli.test.mjs
NODE_PATH="$(npm root -g)" node spikes/workbench/tests/w05-browser-acceptance.cjs
node --test spikes/workbench/tests/w06-core.test.mjs
node --test spikes/workbench/tests/w06-cli.test.mjs
NODE_PATH="$(npm root -g)" node spikes/workbench/tests/w06-browser-acceptance.cjs
node --test spikes/workbench/tests/w07-core.test.mjs
node spikes/workbench/tools/w07-collect.mjs --profile all --out spikes/workbench/evidence/w07-real-round-1.json
node spikes/workbench/tools/w07-collect.mjs --profile all --out spikes/workbench/evidence/w07-real-round-2.json
node --test spikes/workbench/tests/w07-cli.test.mjs
NODE_PATH="$(npm root -g)" node spikes/workbench/tests/w07-browser-acceptance.cjs
node --test spikes/workbench/tests/w13-core.test.mjs
node --test spikes/workbench/tests/w13-cli.test.mjs
NODE_PATH="$(npm root -g)" node spikes/workbench/tests/w13-browser-acceptance.cjs
```

W04 浏览器验收依赖 CLI 阶段生成的 `evidence/w04-real-run-1.json`、`w04-real-run-2.json`、`w04-fixture-fail.json`（CLI 测试会清理并重新生成这些自有忽略产物；单独运行浏览器验收前请先运行 CLI 或直接使用统一验收脚本）。`w04-cli.test.mjs` 独立清理其固定证据产物后调用采集器直接运行白名单 `tests/unit.test.mjs`；`tests/unit.test.mjs` 不调用采集器或浏览器验收，且嵌套调用会被 `W04_COLLECTOR_ACTIVE=1` 保护拒绝。

W05 浏览器验收依赖 W05 CLI 阶段生成的真实快照 `evidence/w05-run-a/snapshot.json`、`w05-run-b/snapshot.json`（W05 CLI 测试会先清理并重新生成自有目录 `w05-run-a`/`w05-run-b`/`w05-run-interrupted`；单独运行 W05 浏览器验收前请先运行 W05 CLI 测试或直接使用统一验收脚本）。W05 CLI 端到端会真实启动隔离 headless Chrome 与受控目标，不使用 `NODE_PATH`（验证本机全局 Playwright 自动解析）；测试前不清除 W04 或既有长测目录；`w05-run-interrupted` 保留为信号清理证据，暂停/停止测试的哨兵目录在断言后清理，不留下敏感路径命名产物。正式 1800 秒长测与 `--self-test` 均不在 `run-acceptance.sh` 内。

W06 浏览器验收依赖 W04 CLI 与 W05 CLI 阶段生成的脱敏证据 `evidence/w04-real-run-1.json`、`evidence/w05-run-a/snapshot.json`、`evidence/w05-run-b/snapshot.json`（单独运行前请先运行对应 CLI 或直接使用统一验收脚本）；W06 核心单测与 W06 CLI 安全单测不依赖任何证据文件或正式长测快照（CLI 测试仅使用 `samples/runs/run-1.json`/`run-2.json`、受控临时目录/符号链接与 `evidence/` 内自有输出，不触碰任何真实 `w05-long-*` / `w06-independent` 目录，失败与结束自动清理）。W06 浏览器验收通过真实点击下载保存 4 份样例报告并产生 3 张截图，全部在运行前清理并由 `run-acceptance.sh` 重新生成；`w06-formal-recheck/`、`w06-formal-recheck-final-02/` 与任何正式长测目录均不在清理列表内。

W08 由 `run-acceptance.sh` 阶段 15–17 显式执行：核心单测、CLI 测试与真实第三轮 W07 采集+三轮档案/报告生成（`evidence/w08-real-archive-3rounds.json`、`w08-real-report-3rounds/`），以及离线浏览器验收（生成 `w08-quality-history.redacted.json`、`w08-quality-report.redacted.md/.json`、3 张 W08 截图与 `w08-browser-report.json`）。验收清理只删除明确列出的自有验收文件；W08 固定报告目录清理改为仅 `rm -f` 该目录内已知两个报告文件后 `rmdir`（目录非空则保留且不递归删除），不使用 `rm -rf` 固定目录；W08 测试自有临时文件位于 `evidence/.w08-tmp-*` 并在结束/错误/取消路径清理；不清除任何 `w05-long-*`、`w06-independent*`、`w07-independent-*`、`w08-independent-*` 或正式长测/历史档案。

W09 由 `run-acceptance.sh` 阶段 18–20 显式执行：核心单测与静态/Schema/样例边界、CLI 测试（参数/真实短间隔三轮 W07 白名单巡检/`--from` 延续/回放/合成演示/并发锁/取消/输入路径安全）及真实短间隔三轮巡检落盘证据（新目录 `evidence/w09-patrol-real-<UTC时间>-<pid>/`，含 `w09-patrol-state.redacted.json` 与 `w09-daily-<日期>.redacted.md/.json`）、隔离浏览器验收（生成 `w09-daily-2026-12-19.redacted.md/.json`、`w09-patrol-state.redacted.json`、3 张 W09 截图与 `w09-browser-report.json`）。验收清理仅删除明确列出的 W09 自有测试/浏览器导出文件与日志，不使用 `rm -rf` 固定证据目录，不触碰 `w05-long-*`/`w06-independent*`/`w07-independent-*`/`w08-independent-*`/`w09-independent-*` 或既有历史证据；W09 临时目录 `.w09-tmp-*` 与锁在成功/失败/取消路径清理；真实巡检落盘目录按唯一名保留为本次证据。

W10 由 `run-acceptance.sh` 阶段 21–23 显式执行：核心单测（策略/退出码/四组本地检查/W09 目标主巡检新鲜度精确边界与基线/错版本/回放/未来/复验/历史不刷新、跨干净提交参考轮次正反例、预算指标与单位、限时豁免、严格时间链/新证据跨报告复核、输入导出回读安全/Schema 与静态边界）、CLI 测试（参数/退出码 0-10-20-30-1/真实形状证据与限时豁免/严格跨报告与未来上次报告拒绝/新鲜度实际执行时间与同日无负年龄/跨干净提交授权参考/实际调用 W09 白名单产物缺证判定/路径安全/脱敏/原子输出与回读），以及隔离浏览器验收（真实形状导入/合成样例/模式策略切换/筛选详情/豁免审计/跨报告/导出 JSON+Markdown 回读与篡改拒绝/窄屏 390px/键盘筛选重置/零网络零存储与 CSP，生成 `w10-gate-report.redacted.md/.json`、`w10-browser-report.json` 与 `desktop-w10-gate.png`、`narrow-w10-gate.png` 2 张证据截图）。验收清理仅删除明确列出的 W10 自有测试/浏览器导出文件与日志，不使用 `rm -rf` 固定证据目录，不触碰 `w05-long-*`/`w06-independent*`/`w07-independent-*`/`w08-independent*`/`w09-independent*`/`w10-independent-*` 或既有历史证据；W10 测试自有临时输入/输出目录使用 `.w10-cli-inputs-*`/`w10-cli-*` 唯一命名并在成功/失败路径清理，`w10-independent-*` 为受保护前缀拒绝覆盖。

W11 由 `run-acceptance.sh` 阶段 24–26 显式执行：核心单测 8 项、CLI/引擎测试 9 项与隔离浏览器验收 7 项；固定自有真实 synthetic 闭环证据与浏览器导出物在验收开始清理后重新生成，测试自有临时目录 `.w11-cli-inputs-*`/`w11-cli-*`/`.w11-browser-inputs-*`/`w11-browser-real-*-*` 与默认 `/tmp` 外部测试父目录在成功/失败路径清理（若设置 `W11_TEST_EXTERNAL_PARENT` 则保留用户 SSD1 父目录内 `u-aetheria-checks-*` 原件），不使用 `rm -rf` 固定历史证据目录，不触碰 `w05-long-*`/`w06-independent*`/`w07-independent-*`/`w08-independent*`/`w09-independent*`/`w10-independent-*`/`w11-independent-*` 或既有历史证据；`w11-independent-*` 为受保护前缀拒绝覆盖。

W12 由 `run-acceptance.sh` 阶段 27–29 显式执行：核心单测 9 项、CLI/服务测试 3 项与隔离浏览器验收 7 项；固定自有 W12 浏览器导出/截图/报告在验收开始清理后重新生成，测试自有 W12 任务证据目录（`w12-task-w12t-*`/`w12-w12t-*-w09/w11`）、临时输入目录 `.w12-browser-inputs-*`、测试自建精确哨兵与临时根、默认 `/tmp` 外部测试父目录在成功/失败路径按精确归属清理（若设置 `W11_TEST_EXTERNAL_PARENT` 则保留该 SSD1 父目录内 `u-aetheria-checks-*` 原件），不按前缀扫描删除任何并发同前缀临时目录/锁/哨兵，不触碰 `w05-long-*`/`w06-independent*`/`w07-independent-*`/`w08-independent*`/`w09-independent*`/`w10-independent-*`/`w11-independent-*`/`w12-independent-*` 或既有历史证据；W12 服务只在测试期间临时启动并在结束后关闭（真实 W09/W11 子进程取消/关闭与同前缀哨兵保留验证），不对其他服务发请求。

W07 真实两轮采集由 `run-acceptance.sh` 阶段 12 显式执行并写出 `evidence/w07-real-round-1.json`/`w07-real-round-2.json`；W07 浏览器验收依赖这两份回执（单独运行前请先执行上述两条采集命令或直接使用统一验收脚本；若缺失浏览器脚本会在不覆盖前提下生成）。W07 核心/CLI/浏览器测试不触碰任何历史 `w05-long-*`/`w06-independent`/既有证据：自有临时文件位于 `evidence/.w07-tmp-*` 并在结束/失败/超时/取消路径清理，浏览器验收通过真实点击下载保存 `w07-comparison-report.md/.json` 并生成 3 张 W07 截图。

验收共 **282 项**（完整保留原 218 项 = 原 176 项 + W04 19 项 + W05 24 项 + W06 22 项 + W07 15 项 + W08 17 项 + W09 21 项 + W10 21 项；W11 新增 24 项：核心 8 + CLI/引擎 9 + 浏览器 7；W12 新增 19 项：核心 9 + CLI/服务 3 + 浏览器 7；W13 新增 21 项：核心 14 + CLI/服务与持续观测短测 2 + 集成浏览器 5，含原有 218 项回归）。根证据目录共 43 张浏览器全页截图（原 19 张 + W05 4 张 + W06 3 张 + W07 3 张 + W08 3 张 + W09 3 张 + W10 2 张 + W11 2 张 + W12 2 张 + W13 2 张），另有真实 W05 CLI 输出目录内 2 张实时截图及短时长测自检目录内 2 张截图：

- **数据/静态单测（原 36 项完整保留）**：W01/W02 的数据校验、E/M/P/B 归一化、fail/日志引用、BOM/坏 JSON/超大/非 JSON、筛选/回落/日志范围/失败定位/资源摘要、静态安全审计、时间工具/峰值/诊断/边界/global 日志/反查；W03 合成运行组与内置镜像同步、默认分类/对齐/计数与失败日志映射、跨任务重复测试 ID、同名任务、交换方向、规则阈值精确命中与可调、零基线耗时/内存、空样本/采样条件不一致、无交集、运行中/跳过/缺失/新增不计入退化恢复、筛查组合、批量导入校验（数量/单份/总量/扩展名/重复/错误/原子拒绝/BOM/乱序指纹）、`locateTestFailure` 与无 `NaN`/`Infinity` 检查、数值稳健与零阈值边界（CPU 小数 24.3→32.3 / 22.3→32.3、96 点均值累积、内存与耗时小数、明显低于阈值不误报、阈值 0 下正增长命中且持平/下降不触发、+0/-0、无样本/零分母/采样不一致保护）。W04 仅同步 W 线枚举与可选 `collection` Schema 断言，未减少原覆盖。
- **W04 核心/脱敏/一致性单测（9 项）**：旧 v1.0 无 `collection` 兼容、W 线/可选 `collection` 校验与字段约束拒绝（不回显非法原值；旧 `MiB`、未知 target、source 与 target 矛盾、W 线/任务混用、无任务回执均拒绝）、白名单目标与稳定测试 ID/受控静态名称（36 项分为 3×12，全部失败仍满足每任务 failure≤12）、回执白名单构造与失败引用/日志定位、未映射/原值不回显、边界与上限保护（无事件/无样本/预期集合缺失/重复/耗时/时间窗/采样倒序/CPU 内存越界/逻辑核/间隔超时/97 点/非有限值）、W 线指纹与 W03 跨次 36 项对齐/过滤器/W 线与无 collection 混合对比及目标/核数/间隔/超时不同需复核、完整性写入失败状态/事件与采样标记校验/序号与计数及白名单集合完整、工具静态审计（无联网/shell/任意命令/原始 HOME/哨兵内嵌/临时目录位于 evidence）。
- **W04 CLI 端到端（5 项）**：参数与写入边界（显式白名单目标、越界/非 `.json`/已存在文件拒绝且不覆盖、不回显哨兵、非法间隔/超时/采样上限、嵌套保护、拒绝伪命令）；真实采集运行 `w-unit` 两次生成独立快照（回执 Schema 校验、36 通过/3 任务/36 日志、真实耗时/时间/CPU/RSS 十进制 MB 采样、元数据口径、两次对齐与资源指标、成功提示不回显输出路径/文件名、无路径/原值/哨兵）；`w-fixture` 失败退出码 `2` 且回执保留失败定位/日志/跳过并彻底丢弃含哨兵名称/错误/路径/stdout/stderr/环境值，含哨兵 `--out` 文件名成功提示与回执均不回显哨兵；`w-partial` 预期测试集合缺失退出码 `4`、不写回执、无临时残留；`w-slow` 超时退出码 `3`、SIGTERM 取消退出码 `143`、不写回执、观察 `evidence/.w04-tmp-*` 权限 `0700` 且清理无残留。
- **浏览器验收（原 43 项完整保留 + W04 5 项 = 48 项）**：完整保留 W01/W02 的离线启动、KPI、四线别名、双图与数据表、详情/日志、安全 DOM、失败定位、筛选一致性与空态、键盘、单份导入/刷新/错误/注入/空数据、390px 窄屏、双向诊断、窗口/级别/搜索/全范围、失败前后资源、键盘选点、同刻/跨时区/越界、清理旧诊断、已筛掉目标失败定位、窄屏诊断；W03 默认对比横幅与 3 次趋势、资源卡与采样条件、筛查/空态/重置、键盘交换方向反转与阈值内、规则调整/非法输入/恢复默认、零阈值 UI、小数稳健 UI、回归/持续失败/恢复结果打开对应运行日志与详情、按运行峰值诊断、多份导入乱序/错误/重复/版本/数量/单份/总大小原子拒绝与旧组保持、边界夹具、恢复内置组、单份导入与对比组隔离、恶意对比输入、清除/恢复/独立快照、桌面与 390px 窄屏对比布局；W04 新增：单份真实回执 W 标注/W 线页签/36 项日志/图点/W02 CPU 峰值诊断、毫秒采样跨度/图轴不重叠/采样表与下拉/主日志与诊断毫秒时间（`desktop-w04-real.png`）；两份真实回执批量导入、按时间排序与毫秒生成时间、`[W]`/`W 自检` 标记、36 项稳定对齐无新增/持续/恢复/缺失/不可比较、筛选 W 线、真实 MB 资源卡与短任务采样需复核口径、趋势与指标表（`desktop-w04-compare.png`）；失败夹具回执 `W 受控合成夹具` 标注、1 通过/1 失败/1 跳过、失败卡定位 `L-W04-FIX-002`、脱敏日志/W02 诊断且虚构哨兵不在 DOM（`desktop-w04-failure.png`）；旧 `MiB` 回执被拒、无采集元数据对照快照与 W 回执采样完全一致仍标需复核、逻辑核数不同 W 回执需复核且资源卡统一 MB 不出现超阈值；390px W 实测回执窄屏无溢出/毫秒图轴/日志时间/W 页签/诊断与旧样本不显示 W 的兼容验证（`narrow-w04.png`）。
- **W05 核心/异常/下采样/快照/W03 保护/时序/边界/时区缓存单测（11 项）**：阈值归一化/非法拒绝/CPU 与 RSS 恰好等号命中/阈值 0/边界下方不命中；异常连续合并、起止/CPU 与内存峰值依据、并列取最早、超容差/序号不连续/分段变化/暂停显式关闭均切断区间、不跨暂停合并、批次与流式一致；1800 点下采样严格保留首尾、全局峰值、3 段异常起止/CPU/RSS 峰值、只选真实点、确定性、最多 96 点、小样本全量与强制点 >96 优先级截断；快照构造调用核心校验（v1.0+`meta.monitor`、下采样 96 点、脱敏字段、note≤240、日志 warn/info、原始哈希、不完整快照 failed/failure/error 日志、非法 monitor/tool/target/source/count/哈希/status/互斥/线别拒绝、旧 v1.0 兼容、Schema 定义）；W03 可比性保护（W-MONITOR 会话时长 10s→30s 仅展示且不判明显变慢、`slower=false`、无退化；失败/持续失败/恢复仍按状态并保留失败日志定位；完整全量快照可比且可按规则判异常；保峰下采样快照均值变化不判异常并降级复核；不完整/含暂停/不同原始样本数/阈值/间隔/逻辑核数/跨 W04 或普通快照混合均复核且不误报；`monitorScope` 范围字段）；注入依赖验证窗口关闭与目标异常退出均清理依赖、保留真实快照并标记 `complete=false`、目录不泄露；会话单调上限与采样停滞保护（无首样本/中途停滞/短会话间隔过大覆盖不足/样本时间回退均在可控上限内失败清理且不补点，正常短监控按时完整结束、真实时间戳与单调覆盖均足）；长测完成判定默认 1800 秒、严格单调/双覆盖/无暂停/状态/清理逐项失败原因；最大时长与收尾余量边界（输入上限 3500 秒、最大收尾/轮询余量仍可导出合法 3600 秒格式内快照、超格式拒绝且不截断）；核心校验时区缓存（重复固定样例 200 次仅 1 次 `Intl.DateTimeFormat` 构造、结果一致、0 次 `Intl.NumberFormat`，非法时区仍拒绝且错误不泄露原值，80 个不同合法时区验证 32 条 FIFO 上界及最早淘汰/最近命中）；W05 静态安全审计（`monitor.html` CSP/单本地脚本/无内联/无外链；`monitor.js` 无动态 HTML/联网/存储/`postMessage`/挂钟/随机；CSS 无 `@import`/`url()`/外链；工作台 W05 入口常显且区分实时/离线/合成；目标与驱动无 shell/外网模块/监听端口）。
- **W05 CLI 端到端（6 项）**：参数/输出边界（帮助含 1–3500 与 3600 格式上限说明、未知/缺值/越界时长（3501/3600/3601）/间隔/阈值拒绝、工作台外/已存在目录/不存在父级拒绝、哨兵路径不回显、长测不可缩短/自检上限/无目录残留）；实采 A（真实 headless 隔离 Chrome + W-MONITOR 目标、真实样本严格递增/CPU% 范围/十进制 RSS、全局均值/峰值与原始行一致、异常起止与峰值逐项匹配真实样本、阈值等号、快照核心校验/W02 资源指标与日志、真实目标 W 工作循环执行、完整性三哈希、时间戳与单调覆盖 ≥2s、桌面/窄屏实际实时页 PNG 签名与大小、外部请求/页面错误/CSP 为 0、清理全 true、产物与输出无路径/哨兵）；实采 B 与 W03 对比（A 2 秒 / B 3 秒不同会话时长：1 项 W 稳定对齐、时长差 >500ms 且 >20% 仍 `unchanged`/`slower=false`/0 退化、带不参与变慢原因；原始样本数不同等资源差异降级复核且无超阈值；阈值/间隔/核数/W04 混合/无 metadata 混合均复核）；真实暂停/恢复/停止（stdin 白名单控制、无效行忽略不执行、暂停期间样本数不增长、恢复后新分段、暂停真实间隔 >800ms 无补点、异常区间均不跨暂停分段且分别存在于两段、停止快照校验、哨兵目录名不回显于输出/报告/快照/原始证据）；SIGTERM 清理（退出码 143、不完整报告/快照核心校验、任务失败/error 日志、完整性哈希、清理四项 true、目标/浏览器/文件句柄真实关闭、无路径泄露）；最大时长边界（`--duration 3500` 可启动并保留实际 `requestedDurationMs=3500000`，SIGTERM 后不完整快照核心校验且实际时长在格式范围内，日志/输出不泄露路径；上限外参数启动前拒绝）。
- **W05 浏览器验收（7 项，独立隔离 headless 上下文离线）**：监控页初始等待态/CSP/无合成曲线/控制禁用/明确区分离线与合成；受控帧真实窗口曲线、阈值/峰值/异常起止与依据、键盘 Enter 暂停、暂停不补点且状态保持；恢复新分段断线图（两个独立 path 段 5+2 点不连接）、进行中异常与已结束异常分离、键盘 Space 恢复/Enter 停止、6 类畸形/注入/超长帧全部拒绝且不改状态/不生成元素；390px 监控页无横向溢出、图表/异常列表宽度、表格滚动容器、键盘焦点可见、窄屏截图；离线工作台 W05 入口与命令断言、真实快照 A 导入后的 W 徽标/标题/线别/日志/资源窗口/毫秒图轴/采样表/W02 CPU 峰值诊断/无路径或 NaN 泄漏、桌面与窄屏截图；真实快照 A(2s)/B(3s) 在 W03 对比（W 监控卡片、`[W]` 选项、T-W05-MONITOR-01 对齐、会话时长展示且 `data-category=unchanged`、无退化/新增/缺失、结论说明、资源卡 MB/% 与原始样本数差异复核保护、快照统计范围显示、不含协议/阈值/间隔/核数口径误报、无超阈值/NaN），并导入合成构造的 9/1800 保峰下采样候选验证「均值（快照点）」「快照点均值非全程真均值」「保峰下采样按快照样本统计」「需复核」及无异常判定；收口（零网络/零失败文件请求/零页面/控制台/CSP 错误、9 个本地 `file://` 请求覆盖 monitor.html/css/js 与工作台 7 个本地资源、无持久化、4 张截图字节数校验）。
- **W06 核心单测（7 项）**：时间线模型（跨时区 `+08:00`/`Z` 同刻 4 事件排序、E→A 线别归一、失败日志时间优先、阻塞任务、相邻日志时间差、附近采样、中性「资源峰值」+ `thresholdStatus`/`thresholdHit`/`thresholdBasis`、未设阈值普通峰值不判异常、同刻计数、W02 联动引用、类别/线别/选中/筛选失效与空筛选）；报告隐私白名单与确定性；W05 下采样/不完整/暂停/日志截断/缺口/单点/空快照（命中指标峰值事件 `isAnomaly=true` 且描述明确“命中阈值/另见资源阈值命中事件”，未命中指标中性说明且不误判；异常结论优先引用实际峰值采样别名并排在首位、未发现问题项在后；下采样边界不确定/均值非全程、元数据异常、截断 240 日志、缺口估算、confidence low）；W04 采集回执兼容（未设阈值中性峰值、原始字段不泄漏）；W03 对比报告（新增失败/恢复/明显变慢/新增/缺失、当前规则/阈值、`evaluation` 结构化判定、`reviewReasons` 脱敏原因与精确毫秒跨度/偏移、不可比 `not-evaluated`/`null` 不写“达到规则：否”、无采样 `missing-samples`、零分母内存相对项 `not-applicable`、监控下采样/不完整/暂停原因、同运行保护、隐私与单份不混入对比信息）；W05 监控对比（下采样不可比、策略清晰说明、会话时长排除、统计范围/阈值/规则/置信边界/因果边界与结论排序）；静态安全（core/app 无动态 HTML/网络/持久化、W06 入口与下载按钮、CSS 无外链）。
- **W06 CLI 安全与受控验收（8 项）**：有效单份/对比 CLI 输出固定脱敏文件名、可解析、目录/文件权限、成功不回显任意 `--out-dir` 原文且无暂存残留；未知/缺值/重复参数与帮助固定文案不回显哨兵且不创建输出；畸形 JSON/未知键/重复 ID 校验失败脱敏（不回显原始键值、校验路径、输入/输出路径）且无输出/半成品；输入安全（拒绝 `/dev/null` 设备、符号链接、目录、1 MiB+1 超大文件，读入前核对且不创建输出）；输出边界（父目录符号链接越界不写工作台外、既有目标拒绝覆盖、嵌套写入拒绝、`w05-long-*` 受保护命名拒绝、evidence 外路径拒绝）；正式复验 CLI 参数/输出边界拒绝且不读取或触碰正式长测目录（仅参数/边界路径，使用受控临时符号链接与受保护命名）；共享安全 I/O 原子性（暂存写入失败/目标竞争清理无半成品、脱敏错误不含路径哨兵）；测试收口（自有临时路径/符号链接全部清理、无 `.w06-tmp-*` 残留、未污染 `evidence` 根）。全部测试仅在工作台内受控路径写入，不触碰实际 `w05-long-*`/`w06-independent`。
- **W06 浏览器验收（7 项，独立隔离 headless 上下文离线）**：显著入口与首屏层次（顶部按钮 + `#w06Entry`、打开后隐藏工作台/对比横幅、零自动下载/零持久化/零错误）；交互（类别/线别/任务筛选、键盘 Enter 选择、空态与重置、修订号/预览随视图同步）；隐私哨兵与恶意文本（恶意标题/ID/日志/HTML/Markdown 链接/文件名不进入预览与下载文件/下载名、无元素注入、异常 JSON 导入保留当前快照与报告、W02 失败日志联动、恢复样例清空旧报告）；W05/W04 实测与下采样/不完整/暂停/日志截断兼容（真实 W05 A 阈值命中、中性资源峰值及阈值状态、W02 采样联动、9/1800 下采样边界不确定、interrupted+暂停 2 次限制、W04 无阈值中性峰值且原始字段不入报告、240 日志截断）；单份与 W03 对比报告（真实 W05 A 单份下载为样例并校验峰值中性/异常优先/峰值采样证据；W03 导入 W05 A/B 后对比报告、资源评估未判定/精确毫秒跨度原因/无原始策略与“达到规则：否”/监控会话时长保护、规则 20%→45% 与交换基线/候选后隐藏旧预览并重新生成、清除对比回单份且禁用对比范围）；桌面与 390px 窄屏无横向溢出与桌面/窄屏/对比截图；收口（零外部网络/零失败文件请求/零页面/控制台/CSP 错误、无持久化、本地请求、10 次显式下载均为固定脱敏文件名、4 份样例报告与 3 张截图字节数）。
- **W07 核心单测（6 项）**：协议/来源闭合（8 线、V/T/D/W 独立、E/M/P/B 归 A、合成/实测混源与 source/kind 冲突拒绝、字段/计数/资源/标题/路径/HTML 注入拒绝、退出码与状态冲突拒绝、W04/W05 元数据互斥、跨线命名空间冲突拒绝、旧 v1.0 兼容）；归属/缺口/W06/W03/W01 适配（内置/外部协议/合成/不可用归属，外部 V/T/D 与外部 A 不计内置主覆盖，未接入缺口不进 W06 失败/阻塞并显示 `w07-scope`，全目标缺席不伪造，单线/已观测适配保留 `meta.source`，W01/W06 仅已观测且不混默认样例，跨线相同测试 ID 对齐无冲突，W07 对非 W07 全部行不可比）；14 项全失败/12 上限、精确耗时与未运行展示、报告逐项白名单隐私哨兵（targetId/profile/adapterVersion/resource.reason/gaps/title/roundId/testId 均以本地别名/固定文案重建，不进入 JSON/Markdown）、目标版本差异标不可比但不误报、外部协议与合成警告；失败上限专项（14 failed 计数完整、12 failure 定位、显式 `failure-records-truncated`、非 W07 仍严格拒绝缺失 failure）；W03 跨模式保护（W07 对非 W07、目标/版本变化 `non_comparable`、0 退化/变慢）；安全与离线静态审计（4 脚本、无动态 HTML/网络/存储/外链、独立扩展 Schema 与显式协议样例、H 脚本只读、catalog/io 模块与入口完整）。
- **W07 CLI/真实采集与受控状态（4 项）**：两轮独立真实跨线采集（A 通过 W 内 `python3 -B` unittest 适配器 11 项真实逐项正耗时、R 6、H 4、iOS 14、稳定脱敏 ID 由真实用例名映射、目标进程树 rusage 真实资源与十进制 MB、版本 SHA-256 指纹、V/T/D/W `unavailable/not-run` 缺口、generatedAt 不早于所有开始、回执/输出无路径/命令/真实用例名/标题/哨兵、0600 权限与无临时残留、两轮回执可对比且 35 项对齐）；结构化身份与失效路径（Python/Node/H 仅汇总、截断、缺项、重复、未知身份、计时缺失/0、计数矛盾、取消、退出码矛盾、14 项全失败上限、全目标缺席、超时/取消/输出超限/资源缺失/适配器缺失、真实子进程组超时与取消清理、`generatedAt` 实际结束时刻）；CLI 输出与根目录边界（未知/缺值/重复参数、受保护 `w05-long-*`/`w06-independent*`/`w07-independent-*`、已存在拒绝覆盖、嵌套/工作台外/符号链接父目录与 **evidence 根目录符号链接越界拒绝**、原子发布竞态不覆盖、错误脱敏/无残留）；H 只读一致性脚本 4 项真实通过且输出无路径。
- **W07 浏览器验收（5 项，独立隔离 headless 上下文离线）**：显著入口与首屏（占位 8 线未运行、V/T/D/W 缺口、不混默认样例、按钮禁用、零存储/网络/错误）；合成协议示例（8 线合成标记/`protocol-synthetic`、非实测提示、筛选 V、W01 仅显示合成已观测适配数据）；两轮真实回执导入（文件名/标题哨兵不回显、内置目标检查通过+真实资源、V/T/D/W 未运行且不显示 0 ms、筛选 not-run 缺口禁用 W01/W02/W06 且不作为真实失败、W01 仅 4 个已观测任务且失败/阻塞=0/0 不混默认样例、W02 联动、W06 报告显示 `w07-scope` 且无阻塞/默认样例）；跨次档案与趋势（目标别名、目标版本/耗时/测试 35 项对齐、V 未运行不显示 0 ms、内置主覆盖通过、不可比原因、无“全部通过”误报、下载固定文件名 Markdown/JSON 两次确定性、无原始目标 ID/标题/路径/命令/哨兵、W03 仅含 W07 已观测轮次 35 项且无缺口任务/默认样例、桌面截图）；混源回执整批拒绝原档案保留、两份合成哨兵回执互比不可比且报告不含哨兵、外部脱敏协议 V 线标「外部协议」且不计入内置采集、普通导入 W07 回执仅进已观测视图保留来源、无效注入整批拒绝错误脱敏、窄屏 390px 无溢出、键盘 Tab/Space 可用、最终零外部网络/失败文件请求/页面/控制台/CSP 错误与 3 张截图/报告文件校验。
- **W08 核心单测（8 项）**：档案白名单重建/隐私哨兵剥离/确定性/拒绝重复混源未知键超限；多轮回归规则（新增失败/连续失败/修复后复发/当前失败/当前恢复/变慢/覆盖/未复验/待复核/稳定、上下文不兼容/跳过/缺席/资源口径变化、同时间戳、基线切换/截止隔离/过滤与复验清单）；当前问题与历史风险边界（fail→缺测/跳过/无结果/不兼容不再拼连续失败、单轮失败/历史不完整判当前失败，完整兼容窗口 fail→fail 与 pass→fail→fail 判连续失败、失败后通过再失败优先复发且无通过基线不判新增、fail→pass→fail→pass 当前恢复+历史复发不冒充仍失败、早期恢复后持续变慢单列当前问题且不掩盖）；本轮采集质量评估（通过/实际失败/超时/中断/不完整/无测试/跳过、已知 V/T/D/W 缺口与纯性能抖动不阻断、退出码 0/2）；回执精确重关联（轮次键/来源哈希/重建摘要核对、仅恢复定位不增轮不覆盖历史、重复/同键冲突/批内重复/冲突批次原子拒绝、重关联+新轮混合）；项目级本地检查（真实 `+00:00`+6 位小数 isoformat、负信号码、缺组、脏树、clean_commit 矛盾、checkout 变化、时间倒置、完整 SHA 精确匹配/前缀非法/不匹配/未提供、真实 10 字段兼容与显式演示标记不就绪、声明完整度语义、未知键/坏形状脱敏拒绝、平台原文剥离、独立归档不关联轮次）；合成演示真实/演示隔离；样例/Schema/静态安全/文档边界。
- **W08 CLI/真实三轮与边界（4 项）**：三轮真实 W07 采集/增量追加/报告（每轮 `collectionQuality.passed=true`、退出码 0、已知 V/T/D/W 缺口不阻断、A/R/H/iOS 真实通过、稳定别名、趋势、报告 3 轮与无原始 ID/路径/命令/哨兵泄露、0600/0700 权限与临时清理、拒绝覆盖、重复轮次与混源拒绝）；独立本地检查 CLI（只读显式 summary、合成演示标记不就绪、真实 10 字段形状完整 SHA 就绪/前缀拒绝/不匹配阻断、真实形状/负码/缺组/脏树/矛盾/时间倒置、同目录哨兵日志不读取、不写文件、错误脱敏、就绪语义未核验日志/签名）；合成档案/项目摘要/完整 SHA 归档重载、演示摘要快照非就绪与 `report`/`validate`/`archive` 行为；输出/输入边界（未知参数、越界/嵌套/受保护命名/扩展名/符号链接父目录/既有目标不覆盖、报告目录不覆盖、拒绝符号链接/目录/超限输入、脱敏错误无路径/哨兵）。
- **W08 浏览器验收（5 项，独立隔离 headless 上下文离线）**：紧凑入口条与初始空态/禁用/浅色按钮与焦点对比/页头隔离；4 轮合成故障样例（真实发现 0、演示 8 类/9 项 excludedFromReal、当前恢复为历史风险/当前问题分列、筛选/基线截止隔离/趋势/导出确定性/错误选择禁用报告、规则与阈值可见）；三轮真实档案重载/导出回读/真实 W07 回执追加与移除恢复/项目摘要独立核对（合成演示摘要完整 SHA 仍不就绪并明确标识、真实 10 字段摘要完整 SHA 精确匹配才声明就绪、短前缀无效、不匹配/脏树负码矛盾缺组阻断、错误摘要脱敏保留前一状态、声明完整度语义、不授予合并结论）；单轮失败判当前失败/待复验（不称新增/连续），回读档案后以原 W07 回执精确重关联恢复 W07/W01/W02 定位且不增轮，同键冲突+新回执混合批次原子拒绝、重载快照未重挂不伪造原始定位；窄屏 390px 无溢出/键盘 Tab/Space/零存储/零外部网络/零失败文件请求/零页面控制台 CSP 错误/3 张截图/固定名下载与持久化三轮档案、报告回读校验。
- **W09 核心单测（10 项）**：合成演示状态/按 UTC 日末快照还原 2 日日报（day1 仅 4 条告警/4 次复验/无 day2 复发恢复抖动消退/无未来值，day0 无记录日缺口，day2 8 条/5 跟进/3 恢复/1 复发，Markdown/JSON 按日截止且内嵌完整状态快照明确标注）/样例确定性/回读与原始标识剥离、模拟复验 `executed=false`/demo 隔离；实测与合成状态互拒、Git 版本不可伪造；固定基线 3 轮稳健中位数、相对+绝对双阈值、单次抖动待确认/复验不抹除/重复异常确认回归/复验仍慢确认/新测试样本不足缺口；失败待确认→复验通过不抹除→持续→恢复→复发、线/测试覆盖缺失、目标版本不兼容阻塞、缺测/跳过不误判恢复、完整窗口 fail→pass 恢复与不跨缺口拼连续失败；稳定身份跨线不合并、幂等重放字节一致、跨日日报新增/去重/恢复、24 轮裁剪保留基线/缺口显式；离线回放 W08 项目 summary/targetCommit 严格剥离且不授予合并结论、合成档案隔离、无巡检日数据缺口、报告摘要/状态/未知字段/身份/超限/非法版本篡改拒绝；复验资格仅当轮异常不递归/不超上限/兼容性不复验；**最近连续可比证据窗口（裁剪后新故障→有效通过可恢复、旧缺口→新失败按当前失败判定并保留缺口提示、缺口后需连续有效通过才恢复、首批/中段异常与复验不污染基线且保留初判）**；**版本不兼容/目标口径不兼容仍保留当前失败/缺测与限次复验、显式跨干净提交 `--baseline-sha` 授权与脏树/不匹配不授权、复验不相关失败/缺测不被忽略、重试资格随复验结果收敛**；Schema/样例/5 脚本页面/无 `<a>`/无动态 HTML/无存储网络/eval/README 说明静态边界。
- **W09 CLI/真实短间隔巡检与安全（6 项）**：参数/模式/区间/超时/日期/任务标识/基线 SHA 非法均脱敏退出 1 不创建锁输出；真实短间隔三轮 W07 白名单巡检（`--runs 3 --interval-ms 300`，真实 Git 提交/脏状态与工作树一致、3 轮真实执行、3 轮基线固定、knownGaps V/T/D/W、0600/0700 权限、状态/日报核心回读、实际文件字节 ≤2 MiB/≤6 MiB 与 `fileBytes` 一致、按日截止与比较提交字段、无原始路径与泄漏、临时与锁清理）；`--from` 跨批延续基线样本与参考轮次、离线回放状态指纹一致不执行、合成演示输出与样例一致/模拟复验/合成隔离、合成按 day1 指定日期输出仅 4 告警且 Markdown 无未来日期、合成 W08 档案离线回放 synthetic/excludedFromReal 与幂等；**`--baseline-sha` 受控假 Git 端到端跨干净提交 A→B 授权并列全提交、不匹配/脏树/未知版本拒绝、每轮采集前后 Git 变更安全停止不写出、实际字节与回读校验**；同任务并发锁退出 75 拒绝重入且首任务完成、SIGTERM 取消退出 143 清理子进程/暂存/锁且不发布半成品、既有输出目录拒绝覆盖且标记保留；输入/路径安全（符号链接/目录/超限/越界/嵌套/受保护命名/不存在档案均脱敏退出 1，真实状态承接合成档案混源拒绝）。
- **W09 浏览器验收（5 项，独立隔离 headless 上下文离线）**：入口紧凑/既有 W01–W08 入口保留/初始空态/浅色按钮与焦点对比/禁用/语义隔离提示/键盘 Enter 样例；合成样例导入（2 UTC 日切换、**day1 按日末快照仅 4 条告警/待确认 3/持续 1/当日复验 4/无未来日期与未来详情、day1 详情仅初判+1 次复验、基线 3/3 与历史可还原提示**、摘要/基线/缺口/knownGaps V/T/D/W、无原始标识、线别/状态/类型/关键词筛选与重置、待确认/复发详情复验前后对照与证据追溯/轮次表合成标注、截图 `desktop-w09-demo.png`）；复发/覆盖缺失筛选、Markdown/JSON/状态导出固定文件名解析与确定性、JSON 指纹回读一致、回读后导出相同、状态回读；真实巡检产物导入（真实执行/版本/采集质量/knownGaps/告警空态、真实日报 JSON 解析与回读、不冒充合成、截图 `desktop-w09-patrol.png`）；非法/篡改/未知字段哨兵/超限导入拒绝且保持状态、390px 无溢出、键盘筛选与 Space 重置、零外部网络/失败请求/页面控制台 CSP 错误/零存储、仅 7 个本地资源、3 张截图（含 `narrow-w09-patrol.png`）与固定名下载白名单。
- **W11 核心单测（8 项）**：受限计划/DAG（默认/示例一致、指纹稳定、未知字段/未知类型/重复类型/未知依赖/自依赖/循环/越界并发/超时/重试/W09 from 路径跳转/baseline 联用/未知配置拒绝）；合成演示（回执/归档/清单回读指纹、严格隔离、永不通过或可交付）；回执/归档/清单篡改与安全拒绝（未知字段、HTML/路径哨兵、遍历证据引用、演示通过/可交付、mergeAuthority、指纹/大小、对比指纹）；历史对比基础语义（失败→缺证不计改善、不把 insufficient 当修复、同回执/同计划可比与不同计划不可比、JSON 回读篡改拒绝）；严格历史恢复正反例（W10 跨报告严格复核 confirmed-fixed 正例；缺严格复核/上次报告指纹不匹配/策略或模式变化/豁免旧发现/当前其它硬阻断/时间逆序/复用旧任务证据均不宣称恢复，未确认单列）；回执/清单/归档内部一致性与可交付守卫（precheck 与人工 `--now` 不得 pass/ready/delivery-ready、清单 runId 必须一致、非法 Git 指纹拒绝、resume 脏树内容指纹与遗留缺指纹拒绝）；**Schema 离线回归（无依赖校验器实际校验计划/合成回执/归档/清单/对比正常与异常恢复结构、嵌套/空值/digest，并逐层拒绝未知字段）**；静态边界（入口/新旧脚本/白名单执行器无 shell/动态代码/外网、无生产 Git 模拟环境变量分支、示例与 5 个 Schema 无固化长哈希/ID 缺失/`additionalProperties:false` 无 `properties`、含 `w11-git.mjs` 静态扫描）。
- **W11 CLI/引擎测试（9 项）**：只读计划预览与 verify/compare 回读、未知/重复参数/短 SHA/受保护命名/仓库内外部父目录/越界路径拒绝；真实生成回执/归档/清单/对比及 precheck、`--now`、恢复、失败/取消产物逐一通过离线 Schema 校验；受控四组样例仅作测试夹具（真实 W09/W10/归档/清单闭环、precheck 明确 `w10-merge-mode` 必选缺失且不可交付、来源 imported 声明不冒充真实执行、不写 `w11-real*` 且输出清理）；真实 `scripts/local_checks.py synthetic` 显式安全外部父目录（原件保留、摘要回读与诚实部分 suite 分类、真实 W09/W10 组合、脱敏扫描、真实证据写入 `w11-real*`、恢复仅复用 local/patrol 且门禁/归档/清单重跑新 runId、W10 evaluatedAt 按新 `--now` 更新且清单时钟必选失败不可交付、旧目录全文件哈希不变、过期原始输入明确拒绝）；引擎 DAG 有限并发重叠/串行/依赖执行错误跳过；超时临时错误限次重试与首次失败保留/非临时不重试/信号取消回执；CLI 并发锁退出 75、SIGINT 终止子进程树并清理锁/临时目录、保留取消回执；显式恢复校验（仅原始任务 restored、门禁/归档/清单重跑与内部 runId/流水线/Git 指纹一致、旧目录不改写、篡改产物/回执/检查点、输入/配置变化、同目录/既有目录/符号链接旧目录、**中间目录与日志目录符号链接、脏树内容指纹变化/缺失、SHA/脏状态**全部拒绝）；受控 Git 注入模拟（测试通过引擎 `gitProbe` 注入执行前/交付前/恢复漂移，相同 dirty 布尔但内容指纹变化拒绝可交付并保留诊断或拒绝执行；正式 CLI/`snapshotGit` 在伪造模拟环境变量下仍只读真实 Git，不改真实 Git）；W09 延续真实新增目标主巡检（旧状态旧目标轮次不得顶替，新 state/report 均含新增 roundKey 且旧状态不变）。
- **W11 浏览器验收（7 项，独立隔离 headless 上下文离线）**：入口紧凑/旧入口/初始空态与禁用；合成演示（永不通过/可交付、状态筛选/关键词、W09/W10 证据追溯、尝试日志/证据引用、严格历史对比含未确认发现、事件/清单）；清除后显式导入两份真实 W11 回执（第一份真实执行 `scripts/local_checks.py synthetic` 部分 suite，第二份显式导入同一真实摘要，绝不伪造四组；回读、来源/决策诚实、筛选详情、同计划对比不宣称修复、输入指纹）；导出回执/清单/对比 JSON+Markdown 到磁盘并由 W11Core 重新解析校验（固定名、无路径/URL 泄露、导出为真实 synthetic 部分 suite 证据）；非法/篡改导入原子拒绝且保持状态、告警脱敏；390px 无横向溢出、键盘筛选/Enter 详情/Escape 关闭/重置/导出焦点、截图；零外部网络/失败文件请求/页面/控制台/CSP 错误、零存储、7 个本地资源、旧入口回归与固定证据落盘。
- **W12 核心单测（9 项）**：预定义动作/未知字段/任意路径命令/非法线别拒绝与脱敏/快照指纹/Schema/篡改拒绝；单线 W07 真实解析映射受控覆盖（通过但零测试/全部跳过/含跳过/不完整/失败即使退出 0 均不得成功，失败定位/缺口，资源可用/缺测显式）；阶段/当前节点实时更新与多线逐线摘要/任务后资源/报告摘要合并、快照 Schema/Markdown 同步；W11 逐行增量解析（UTF-8 拆包、超长行丢弃、重复 seq 去重、final 解析、不暴露原始输出）；证据归属安全（回执 runId 归属不匹配、异任务产物路径、证据目录/父目录符号链接拒绝且消息不含路径）；队列调度（默认不运行、小任务并行、独占/FIFO/等待原因、重复提交、取消排队与运行中、失败不阻塞、重试新记录保留旧记录、依赖校验、W11 恢复/回读来源链）；有界限制（限流 429+Retry-After、排队上限、待处理上限、未配置父目录拒绝、历史裁剪保留磁盘证据、shutdown 清理、快照 Schema）；本机 HTTP 安全边界（Host/Origin/Sec-Fetch-Site/CSRF/按端口会话、GET 只读不触发、静态白名单/查询拒绝/请求体上限、W11 回执/快照导出与篡改 422、符号链接/异任务证据替换 409 且错误体不含路径、旧服务会话失效、限流、最大时长自动关闭、CSP/令牌/路径不落状态与导出）；多实例同域不同端口 cookie 会话隔离。
- **W12 CLI/服务测试（3 项）**：参数/外部父目录/端口/时长/并发/未知重复参数脱敏退出 1 且不启动服务；Finder/CLI 一键启动预检与位置安全（`.command --dry-run` 与 `--auto-ssd1-parent --open --dry-run` 不启动/不创建/不弹浏览器、错误路径脱敏、假卷安全创建 0700 与符号链接拒绝、位置不安全拒绝、浏览器打开命令仅本次 127.0.0.1 页面）；真实前台启动（仅 127.0.0.1 临时端口、按端口 cookie、日志无路径/令牌）、真实 W09 运行中与排队任务取消及本任务锁/临时清理并保留并发同前缀哨兵、真实 H 线与 R 线 W07 真实判定/测试计数/任务后资源、真实 W09 完整多线巡检逐线测试/资源/告警分类摘要与已校验报告、重试新记录、快照 Schema/指纹/脱敏回读（含多线真实快照）、SIGTERM/SIGINT 与真实 W11 运行中服务关闭取消（实时阶段已出现、本任务锁无残留、同前缀哨兵保留）及退出码、服务重启旧会话失效、`W11_TEST_EXTERNAL_PARENT` 约定生效（含平台临时父目录兼容）、未配置父目录 W11 明确拒绝。
- **W12 浏览器验收（7 项，独立隔离 headless 上下文）**：`file://` 工作台 W12 入口紧凑可见（Finder/CLI 连线说明、离线大厅入口按钮本地跳转、脚本数/旧入口不变、`w12-console.command --dry-run` 不弹浏览器不建目录）与 W12 页面离线只读零网络零存储；真实回环启动仅 127.0.0.1、按端口会话 cookie 不落 URL/日志、统一视图 8 卡与默认空态；点击真实 H 线及另一线 R 线（W07 真实测试通过/总数、任务后 CPU 均值/峰值内存、失败定位/缺口与逐线对比卡、筛选/键盘）；点击真实 W11 完整默认计划：**W11 未结束且 `finishedAt=null` 时状态与页面已出现真实 `local-checks` 运行中启动事件/当前节点/依赖/耗时**，运行中刷新续看已发生阶段与当前节点且不重复提交，完成后断言逐线测试/资源/仅未确认或确认告警分类/已校验报告摘要/W 工作台状态与 V/T/D 缺口、真实退出码/门禁/不可交付守卫；点击 W11 回读校验与显式恢复（逐线摘要/资源/报告摘要、重跑门禁/清单、旧来源保留）、导出 W11 回执与快照 JSON/Markdown 并离线回读（含资源/阶段/逐线对比展示）与篡改拒绝；受控演示隔离（停止轮询、无真实任务/操作、退出恢复）；390px 窄屏无溢出（含逐线摘要卡）、仅同源本机请求、无控制台/CSP/页面错误、截图、关闭服务清理与固定证据落盘。
- **W13 核心单测（14 项）**：W13 快照/Markdown 报告/严格回读/隐私脱敏与缺测字段白名单（缺失不补零、指纹与 Schema、哨兵不泄露、篡改/未知字段拒绝、首样本 partial 基线）；自有进程树归因、PID 复用/跨任务/外部进程拒绝；缺测/降级与平台磁盘缺失（缺测聚合告警降噪、null 不当 0、离线快照校验）；真实 macOS libproc 采样准确性与助手清理（真实忙碌子进程 CPU 增长/RSS/线程/真实 parentPid/startToken 稳定/仅必要字段无 footprint/助手不可用显式降级）；疑似持续增长不能断言泄漏/预算告警降噪/并发资源竞争/可比与不可比基线（首样本 CPU 基线不触发 CPU 告警、原始超阈降噪、R vs R 可比差值、不同线别/未结束不可比仅原因无差值）；有界历史/样本截断保留观测峰值/报告体积有界/关闭清理采样器；静态安全边界；归属硬约束与协议健壮性（真实 helper 只接受调用方直接子进程、非自有/助手自身根拒绝且不返回数据、EPIPE 无堆栈退出、超时/迟到响应按 requestId/generation 隔离、旧 helper 清理与新队列不偏移、ready 超时重启、伪装 helper 根父进程拒绝）；Linux procfs 受控临时 procRoot 验证真实 stat ppid/starttime 与 status/io 读取、根/子 ppid 不匹配拒绝、VmRSS 缺失不猜 4096 页、CLK_TCK 不可得显式缺测；采样准确性（首样本 CPU 基线 null/partial、缺测后按距上次有效基线真实间隔归一、部分树缺失重现仅取增量不重复累计 CPU/磁盘、新 PID 只建基线、errorsTruncated/errors 标 partial、过期根退出与伪造 callerPid 结果拒绝）；并发区分低用量单纯重叠与达到阈值压力上界、actions/projects 随排序 taskIds 同步、保留上界与非因果说明；观测完成判据（1800s 有效样本覆盖通过/全缺测拒绝/中段 100s 长断档/首末容差/无数值 CPU/心跳断档/墙钟回退/清理 shutdown 异常或残留拒绝、加权 CPU 统计不含伪峰值基准）；观测有效样本跨度必须 >= 完整计划时长（旧末容差内跨度 1798s 失败、补足跨度后通过，跨度不足仍与中段断档/心跳断档叠加判失败）；新生后代完整采样窗口 CPU 归属（完整遍历确认新后代首次累计按完整窗口计入而非只算父进程、同域 verified sampleClock 在上一轮不完整时仍可确认、时钟显示出生在上一采样结束前不回退推断而标 partial/new-descendant-unverified 且仅计已见父进程、缺测后完整窗口不重复累计、新根无时钟不得冒认、畸形 sampleClock 拒绝；累计 CPU 只加一次）。
- **W13 CLI/服务与持续观测短测（2 项）**：真实 W12 任务实时采样/归因/API/导出/可比对比/负例/取消清理（真实 H/R 任务、首样本 partial 基线、真实 R 短任务新后代首段按完整窗口计入并与树累计 CPU 增量/间隔/逻辑核占比核对（不退化 new-descendant-unverified）、源/时钟/单位/实际间隔、与任务后 rusage 分开、详情字段白名单不含 PID/命令/路径/令牌、导出 JSON/MD 指纹与 Schema/脱敏、R 同线可比与 H/R 不可比、并发窗口重叠与上界、无会话/查询/方法/路径/任意 PID/命令拒绝、运行中取消后采样器归零与无临时残留、端口占用导致服务 bind 失败时清理预热采样助手且不遗留活动采样器）；持续观测专项 CLI 真实时钟约 10 秒短测（足时/有效样本首末跨度 >= 完整计划时长且尾部轮转达标/首末容差/最大有效间隔/单调心跳/加权 CPU 均值/负载健康与有界尾部/源/样本/开销/清理含 shutdownError/脱敏报告/observations/末次快照 Schema/参数未知与仓库内输出目录拒绝/清理）。
- **W13 集成浏览器验收（5 项，独立隔离 headless 上下文）**：`file://` W13 面板离线只读/零网络零存储/操作禁用/V/T/D 未接入不伪造；真实 W12 CLI 回环 W13 实时采样/工程归因/单一范围说明/图表与样本表/告警降噪/疑似增长/与 rusage 区分/并发重叠与上界及 suspected=false 文案/真实 R 短任务首点 null 与新后代完整窗口占比核对/真实 monoMs 坐标与回放游标对齐/外部范围与回放说明无重叠；可比基线 informational 对比与不可比原因、UI 导出 JSON+MD 回读校验/Schema/脱敏、离线快照导入只读与指纹篡改拒绝；受控演示隐藏 W13 并停止轮询、退出恢复、键盘摘要展开/收起/滑块/回放、390px 无溢出（表格内部滚动）、窄屏图表外部说明换行与游标无重叠、按钮可读性与 W12 原有详情/导出保持；全新 `file://` 离线页面导入真实快照只读、篡改拒绝、重算指纹后的未知嵌套字段/非法嵌套类型/磁盘字段不一致/缺测补零/并发对非法动作或未知字段仍被结构与值域校验拒绝、合法 new-descendant-unverified 原因码严格校验接受且 UI 明示可能低估、受控有效快照验证非等距 monoMs 时间轴比例、缺测断线、外部范围/回放说明换行与 suspected=false 文案、无未捕获渲染异常且拒绝后可恢复导入有效快照、零网络零存储。
- **离线与安全收尾（原浏览器验收）**：仅本地 `file://` 资源请求（当前 7 个：`index.html`、`styles.css`、`data/sample.js`、`workbench-core.js`、`w11-core.js`、`compare-runs.js`、`app.js`），零非文件请求、零网络尝试、零失败文件请求、零页面错误、零控制台错误、零 CSP 违规、无持久化存储；W05 浏览器收口另行验证监控页与工作台共 10 个本地文件零外部请求。

证据产物位于 `spikes/workbench/evidence/`（由该目录下 `.gitignore` 单独忽略）：

- `unit-tests.log`、`w04-core-tests.log`、`w04-cli-tests.log`、`browser-acceptance.log`、`w05-core-tests.log`、`w05-cli-tests.log`、`w05-browser-acceptance.log`、`w06-core-tests.log`、`w06-cli-tests.log`、`w06-browser-acceptance.log`、`w07-core-tests.log`、`w07-collect.log`、`w07-cli-tests.log`、`w07-browser-acceptance.log`、`w08-core-tests.log`、`w08-cli-tests.log`、`w08-browser-acceptance.log`、`w09-core-tests.log`、`w09-cli-tests.log`、`w09-real-patrol.log`、`w09-browser-acceptance.log`、`w10-core-tests.log`、`w10-cli-tests.log`、`w10-browser-acceptance.log`、`w11-core-tests.log`、`w11-cli-tests.log`、`w11-browser-acceptance.log`、`w12-core-tests.log`、`w12-cli-tests.log`、`w12-browser-acceptance.log`、`w13-core-tests.log`、`w13-cli-tests.log`、`w13-browser-acceptance.log`：最近一次运行日志；
- `browser-report.json`、`w05-browser-report.json`、`w06-browser-report.json`、`w07-browser-report.json`、`w08-browser-report.json`、`w09-browser-report.json`、`w10-browser-report.json`、`w11-browser-report.json`、`w12-browser-report.json`、`w13-browser-report.json`：旧浏览器验收、W05–W13 浏览器验收的逐项检查结果、本地请求记录、下载/UI 回读清单、错误与截图清单；
- `w08-real-archive-3rounds.json`、`w08-real-report-3rounds/`、`w08-quality-history.redacted.json`、`w08-quality-report.redacted.md/.json`：三轮真实 W07 采集脱敏档案与质量报告/浏览器导出回读产物；`desktop-w08-overview.png`、`desktop-w08-demo.png`、`narrow-w08-overview.png`：W08 桌面真实档案、桌面合成演示与 390px 窄屏截图；
- W09 证据：`w09-patrol-real-<UTC时间>-<pid>/`（统一验收阶段真实短间隔三轮 W07 白名单巡检落盘目录：`w09-patrol-state.redacted.json`、`w09-daily-<UTC日期>.redacted.md/.json`）；浏览器验收导出回读物 `w09-daily-2026-12-19.redacted.md`、`w09-daily-2026-12-19.redacted.json`、`w09-patrol-state.redacted.json`、`w09-browser-report.json`、`desktop-w09-demo.png`、`desktop-w09-patrol.png`、`narrow-w09-patrol.png`；可载入合成样例 `data/w09-synthetic-patrol-state.json`（9 轮 2 日 8 告警，全部合成非实测）；Schema `schema/w09-patrol-state-v1.schema.json` 与 `schema/w09-daily-report-v1.schema.json`。测试自有临时文件仅位于 `evidence/.w09-tmp-*` 与任务锁 `.w09-patrol-lock-*.json` 并在成功/失败/取消路径清理；`w09-patrol-real-*` 唯一目录保留为证据，不覆盖其他证据。
- W10 证据：`w10-gate-report.redacted.json`、`w10-gate-report.redacted.md`（浏览器验收真实形状通过报告导出回读）、`w10-browser-report.json`、`desktop-w10-gate.png`、`narrow-w10-gate.png`；Schema `schema/w10-gate-policy-v1.schema.json`、`schema/w10-waivers-v1.schema.json`、`schema/w10-gate-report-v1.schema.json`；参数化简例 `data/w10-policy-example.json` 与运行时核心确定性生成的合成演示样例（`w10BuildSyntheticBundle`，不固化大快照/长哈希）；W10 测试自有临时目录 `.w10-cli-inputs-*`/`w10-cli-*` 在成功/失败路径清理，`w10-independent-*` 为受保护输出前缀。
- W11 证据：`w11-real-receipt.redacted.json/.md`、`w11-real-archive.redacted.json`、`w11-real-checklist.json/.md`、`w11-real-events.jsonl`、`w11-real-synthetic-receipt.redacted.json/.md`、`w11-real-synthetic-summary.json`（**全部来自真实执行 `scripts/local_checks.py synthetic` 的实际部分 suite 证据 + 真实 W09 短巡检 + 真实 W10 门禁 + 归档 + 清单**；当前脏树/受限环境 synthetic 实际失败如实记录 `check-failed`、不可交付，正常本机干净提交复验可得到实际部分通过 `insufficient`，仍不代表四组齐备；**W11 未实测完整四组**，受控四组样例只在 CLI 单测临时夹具中验证 precheck 非交付，不落盘为 `w11-real*`；W10 完整四组正向受控样例由 W10 单测独立覆盖）；浏览器导出回读物 `w11-receipt.redacted.json/.md`、`w11-delivery-checklist.json/.md`、`w11-comparison.redacted.json/.md`、`w11-browser-report.json`、`desktop-w11-pipeline.png`、`narrow-w11-pipeline.png`（由真实 synthetic 执行回执与导入同一真实摘要的回执生成，非伪造四组）；计划示例 `data/w11-pipeline-example.json` 与 Schema `schema/w11-pipeline-plan-v1.schema.json`、`schema/w11-receipt-v1.schema.json`、`schema/w11-archive-v1.schema.json`、`schema/w11-checklist-v1.schema.json`、`schema/w11-comparison-v1.schema.json`；测试自有临时目录 `.w11-cli-inputs-*`/`w11-cli-*`/`.w11-browser-inputs-*`/`w11-browser-real-*-*` 与默认 `/tmp` 外部临时父目录在成功/失败路径清理（显式 `W11_TEST_EXTERNAL_PARENT` 时保留该 SSD1 父目录内 `u-aetheria-checks-*` 原件），`w11-independent-*` 为受保护输出前缀。
- W12 证据：`desktop-w12-center.png`、`narrow-w12-center.png`（真实回环页面桌面/390px 窄屏全页截图）、`w12-browser-report.json`、`w12-browser-snapshot.json/.md`（真实显式恢复任务脱敏快照，含绑定指纹与来源链，可离线回读）、`w12-browser-w11-receipt.json/.md`（真实 W11 完整默认计划回执导出，可离线导入 W11 工作台）；Schema `schema/w12-snapshot-v1.schema.json`；独立页面 `w12.html` 与 `assets/w12.js`、`assets/w12.css`；本机服务默认临时端口、仅 127.0.0.1，任务记录内存态、磁盘旧证据保留不被覆盖，W12 测试自有任务目录/临时目录在成功/失败路径清理（显式外部父目录约定保留原件）。
- W13 证据：`desktop-w13-center.png`、`narrow-w13-center.png`（W12 控制台内 W13 实时面板桌面/390px 窄屏全页截图）、`w13-browser-report.json`、`w13-browser-snapshot.json/.md`（真实 R 线任务 W13 脱敏快照/报告，含指纹与字段白名单，可离线只读校验回读）；Schema `schema/w13-monitor-snapshot-v1.schema.json`；日志 `w13-core-tests.log`、`w13-cli-tests.log`、`w13-browser-acceptance.log`；持续观测 CLI 短测输出位于临时父目录并在断言后清理；正式 1800 秒长测由操作者用 `tools/w13-observer.mjs --out-dir <仓库外新目录> --duration-seconds 1800` 在正常本机运行并保留 `report.json/.md`、`observations.jsonl`、`w13-last-snapshot.json/.md`，不覆盖历史证据，不写入仓库。
- 可直接打开/导入的脱敏实测 JSON：`w04-real-run-1.json`、`w04-real-run-2.json`（两份独立真实 `w-unit` 快照）、`w04-fixture-fail.json`（受控合成失败夹具回执，回执有效但 CLI 退出码 `2`）；
- W05 证据目录：`w05-run-a/`、`w05-run-b/`（真实短时实采，含 `snapshot.json`、`report.json`、`samples.jsonl`、`anomalies.jsonl`，A 另含 `live-desktop.png`/`live-narrow.png`）、`w05-run-interrupted/`（SIGTERM 不完整清理证据）；`w05-browser-report.json` 与 4 张 W05 浏览器全页截图：`desktop-w05-monitor.png`、`narrow-w05-monitor.png`、`desktop-w05-workbench.png`、`narrow-w05-workbench.png`；短时等价长测自检目录 `w05-long-selftest-TtHEBX/`（含 `long-run-report.json`、`report.json`、`snapshot.json`、`samples.jsonl`、`anomalies.jsonl`、`live-desktop.png`、`live-narrow.png`）；目标负载短基准脚本与结果 `w05-target-perf-bench.mjs`、`w05-target-perf-bench.json`。正式 1800 秒长测运行后会在 `evidence/w05-long-<随机>/` 新增同类证据，不覆盖任何已有长测或上述目录。
- W06 证据目录：`w06-sample-single.md/.json`、`w06-sample-compare.md/.json`（真实 UI 主动下载的脱敏样例：W05 A 单份与 W03 中 W05 A→B 对比）、`w06-browser-report.json`、`desktop-w06-debug.png`、`narrow-w06-debug.png`、`desktop-w06-compare-report.png`；可选正式长测快照复验目录 `w06-formal-recheck/`（首轮）与 `w06-formal-recheck-final-02/`（修正后新版，`pre-single.report.md/.json`、`post-single.report.md/.json`、`pre-to-post-comparison.report.md/.json`、`summary.json`，41 项核对；由只读命令 `tools/w06-formal-recheck.mjs` 生成，不参与日常回归，所有既有目录均未修改/覆盖）；通用 CLI 为 `tools/w06-report.mjs`、共享安全 I/O 为 `tools/w06-safe-io.mjs`。
- 桌面（1440×1000 全页，19 张中的 14 张）：`desktop-initial.png`、`desktop-failure-located.png`、`desktop-filtered.png`、`desktop-empty-filter.png`、`desktop-injection.png`、`desktop-diagnosis-peak.png`、`desktop-diagnosis-failure.png`、`desktop-diagnosis-scenario.png`、`desktop-diagnosis-time-edges.png`、`desktop-compare-default.png`、`desktop-compare-edge.png`、`desktop-w04-real.png`、`desktop-w04-compare.png`、`desktop-w04-failure.png`；
- 窄屏（390×844 全页，5 张）：`narrow-initial.png`、`narrow-failure-located.png`、`narrow-diagnosis.png`、`narrow-compare.png`、`narrow-w04.png`。
- W05 浏览器全页截图（4 张）：`desktop-w05-monitor.png`、`narrow-w05-monitor.png`、`desktop-w05-workbench.png`、`narrow-w05-workbench.png`；另有真实 headless 监控运行生成的 `w05-run-a/live-desktop.png`、`w05-run-a/live-narrow.png` 与短时自检 `w05-long-selftest-TtHEBX/live-desktop.png`、`live-narrow.png`。
- W06 浏览器全页截图（3 张）：`desktop-w06-debug.png`、`narrow-w06-debug.png`、`desktop-w06-compare-report.png`。
- W07 证据：`w07-real-round-1.json`、`w07-real-round-2.json`（两轮独立真实跨线采集的本地脱敏回执，可直接在 UI 多选导入；A/R/H/iOS 真实，V/T/D/W 明确缺口）、`w07-comparison-report.md/.json`（真实两轮 UI 主动下载的脱敏对比报告）、`w07-browser-report.json`、`desktop-w07-overview.png`、`desktop-w07-compare.png`、`narrow-w07-overview.png`；以及静态显式合成协议示例 `data/w07-synthetic-protocol.json`（非实测，可导入验证 V/T/D/W 协议）。

## 限制与未验证项

- W08 质量中心仅分析显式本地文件/内存数据，不自动持久化、不联网、不扫描目录或附属日志、不运行全仓检查、不提供定时任务；真实三轮采集样本仅包含 W07 白名单 A/R/H/iOS 小型目标套件与 V/T/D/W 未接入缺口，不代表整线/全项目或合并结论。回归判定为固定版本化规则 `w08-rules/2`（30% 且 0.5 ms 慢转换、连续 2 次为持续变慢、完整兼容窗口才判新增/连续/复发（fail→fail 与 pass→fail→fail 为连续失败，失败后通过再失败优先复发，新增要求此前全部通过；单轮失败或历史不完整才列当前失败/待复验）、当前恢复与历史复发分离、早期恢复后仍检测近期变慢、上下文不兼容待复核、缺项/跳过/不完整不跨间隙拼接），不是统计显著性检验；同测可同时有当前问题与历史风险两条发现，不推断根因。档案只保存稳定哈希别名与脱敏证据引用，不保存原始 W07 回执；重载档案后回到 W07/W01/W02 原始任务/日志需按精确重关联重新挂载对应原始 W07 回执（校验轮次键/来源哈希/重建摘要；不增轮不覆盖历史），否则仅显示脱敏证据详情。项目级 `summary.json` 仅按显式选择的普通文件离线分析（允许 SSD1 外部证据普通文件，不读取同目录内容），不重新执行 `scripts/local_checks.py`、不重算仓库脚本哈希；“本地就绪”仅表示 summary 声明字段完整度，未核验实际日志、签名或运行，不授予任何合并结论；目标提交必须为完整 40/64 位 Git SHA 且精确相等，不接受前缀且不硬编码特定 SHA；带 `w08_synthetic_demo:true` 的摘要始终标记合成演示且不就绪，真实 10 字段原始摘要保持兼容。`collect` 写出档案/报告后按本轮主覆盖质量返回 0 或 2（已知 V/T/D/W 缺口与纯性能抖动不阻断），信号取消 130/143 不写出。自动化以真实 10 字段形状受控摘要覆盖正反边界，未执行全仓 `local_checks.py` 或读取历史长测/独立证据；该只读 CLI 为显式真实 `summary.json` 提供直接分析入口，不将真实复验委派用户；仅验证当前 macOS Node/Chrome，未覆盖其他平台。
- W13 实时监控仅采样本次 W12 显式白名单任务的自有子进程树（A/R/H/iOS/W 入口；V/T/D 无授权适配器未接入，不执行、不伪造），不读取整机/其他任务/无关进程/命令行/环境/路径/真实桌面/私密凭据，不联网、不安装依赖/守护进程/常驻部署、不接收客户端 PID/命令/路径；采样助手为固定 `/usr/bin/python3 -I` + macOS libproc（真实计时换算由 `mach_timebase_info` 查询、真实 ppid/start 身份与前后复核；无法取得则不猜测并显式缺测），helper 只返回必要字段（不含 comm/name/命令行/路径/环境/未证实 footprint），JS 接收端与 helper 双重拒绝非调用方直接子进程/伪造 callerPid/helper/父链与旧响应；Linux procfs 适配器仅通过受控临时 `procRoot` 的 provider 单测覆盖、未在真实 Linux 主机验证（不猜页大小 4096/时钟 100Hz，`CLK_TCK` 必须由固定 getconf 获取，不得则显式缺测），其他平台/助手不可用时字段显式缺测（null 不补零）；CPU 为逻辑核容量占比非整机、RSS 为自有进程树常驻合计（共享页可能重复计入且非整机可用内存）、磁盘 I/O 为自有进程累计字节（平台/字段不可用缺测），单个样本 CPU 首点只建累计基线 cpuPct=null/partial，后续已见进程按各自实际间隔增量归一求和，从第二点起可确认在上一有效采样点后新创建的后代按完整有效采样窗口计入首次累计 CPU（macOS 验证同域 mach_absolute_time 与 startToken=ri_proc_start_abstime，或上一轮完整遍历+可靠归属确认），无法确认的新生后代标 partial/new-descendant-unverified 并不计入本次树占比（可能低估，不把纯监督/父进程 CPU 当整树 CPU）；已见进程缺测/部分树缺失保留基线、重现只取增量不重复累计 CPU/I/O；采样错误/截断/缺根/磁盘不可用标 partial、采样粒度/极短任务可能漏掉极短进程切换，尾部根退出竞态不伪造样本；预算告警按任务/指标聚合降噪（每任务/指标至多 1 条、缺测 1 条），阈值/样本/历史/告警/导出均有界，内存历史重启清空但不覆盖磁盘旧证据；疑似持续增长为启发式趋势观察（至少 4 有效样本/窗口/增幅/斜率/上升比例/R²），**不能断言内存泄漏**；并发分析仅基于本次服务观测到的任务执行窗口重叠与合计峰值上界（非同一时刻测量），低用量单纯重叠不标疑似竞争、仅达到资源压力观察阈值才作疑似提示，**不作因果/性能回归/泄漏断言**；可比基线对比仅在严格同口径/样本足够/缺测≤25% 且未截断时显示 informational 差值，不判定性能回归/泄漏/合并，不可比仅列原因不输出差值；W13 实时采样与 W12/W07 任务后 rusage 口径/窗口/方式不同，严格分开、互不替代；W13 快照/报告离线校验实现与核心/Schema 等价嵌套严格字段白名单+值域/一致性校验 + SHA-256 指纹完整性校验（拒绝未知嵌套字段/非法嵌套值/缺测补零/磁盘不一致/并发动作非法并捕获渲染异常；非加密签名/不可抵赖审计），不授予合并/发布/审批；浏览器验收在本机无头 Chromium/Chrome 桌面 1440×1000 与 390px 窄屏进行（当前沙箱以 Playwright 无头 Chromium 兼容回读导出 blob，未改产品导出端点），未覆盖 Firefox/Safari/真实触屏/完整 WCAG；持续观测 CLI 自动回归仅运行约 10 秒真实时钟短测（参数/路径/白名单/有效样本首末覆盖与最大跨任务间隔/单调心跳/加权 CPU 均值/有界尾部/真实失败与退出清理/脱敏），完成判定要求最后有效样本减首有效样本跨度 >= 完整计划时长（旧末容差不足以通过，尾部按有界周期继续轮转直至达标），且不把全缺测、中段断档、负载失败/提交错误或 shutdown 异常当作完成；**未在自动回归中运行 1800 秒正式长测**；其输出目录必须为仓库/工作树外新目录，受执行沙箱限制不绕过对外部 dev 目录的写权限，正式 1800 秒证据需在正常本机运行并保留实际起止、资源开销与退出清理报告。
- W12 本机控制台为显式前台有界服务，不安装守护进程/开机启动/后台常驻/系统/账户配置，不联网、不发送外部请求/数据中继、不使用私密凭据/真实桌面/现有安装；页面/服务只允许本机回环 127.0.0.1 临时端口；Finder 入口仅在仓库位于真实 `/Volumes/SSD1` 卷时自动使用/按需创建仓库外固定专用目录 `/Volumes/SSD1/U-Aetheria-W12-Evidence`（拒绝符号链接/仓库内/其他位置/非目录），其他位置拒绝；显式 `--artifact-parent`/`W11_TEST_EXTERNAL_PARENT`/`W11_EXTERNAL_PARENT` 语义保持且命令行优先；自动测试使用 `--dry-run` 不弹浏览器/不建目录/不启动服务。A/R/H/iOS 单线复用 W07 真实解析/资源但仅执行既有白名单小型套件/只读检查，V/T/D 无授权适配器不执行不伪造，单线成功不代表整线/工程通过；W09 巡检与 W11 完整/恢复/回读任务完成不等同工程全部通过、不授予合并/发布/审批；逐线测试/资源/告警缺口来自已校验实际报告/回执，缺失显式保留“未提供”，不把 exit 2 一概当性能提示；W12 监督耗时为墙钟，CPU/内存在 W07 中为任务后 rusage 汇总快照（非实时采样/非整机监控），多线不虚构单一均值/峰值；W12 任务历史/事件/队列/请求体/导出/快照均按预设上限有界，内存历史裁剪不删除磁盘旧证据但旧任务不再能通过内存 API 直接恢复/校验（磁盘证据仍保留，可用既有 W11 CLI/离线工具显式查看）；服务重启会失效旧会话并丢失内存任务历史（磁盘证据保留），不提供崩溃恢复持久化任务队列；取消/关闭清理仅针对明确归属的本任务临时根、可核验任务锁并优先依赖 W09/W11 子进程自清，**不扫描删除同前缀/并发临时目录，无法证明归属则保留**，若运行环境强制 SIGKILL/断电/外部进程并发干扰仍可能残留，不保证瞬时状态全清；页面仅在当前 macOS Chrome headless 验证桌面 1440×1000 与 390px，未覆盖 Windows/Firefox/Safari/真实触屏/完整 WCAG 人工验收；Finder `.command` 仅在本机 macOS 仓库位于 `/Volumes/SSD1` 时设计，未做真实用户双击弹窗自动化（测试用 dry-run 验证不弹浏览器），未覆盖其他桌面环境；真实 `scripts/local_checks.py synthetic` 单组不代表完整四组，W12 浏览器验收按工作树实际 Git 状态诚实保留 blocked/insufficient 等退出码与决策，不依赖恰好干净或性能无抖动；受控演示为页面内置静态样例，严格隔离不参与任何真实执行/证据/状态/导出。
- W11 自动化流水线为前台有界离线本地编排：只运行白名单固定参数任务（显式 `python3 scripts/local_checks.py synthetic --output-parent <显式安全外部父目录>`、W09 真实 W07 白名单巡检、W10 真实门禁评估与内部脱敏归档/清单），不运行需联网/安装/改其他目录的其余三组，不运行完整 `run-acceptance.sh` 作为节点（避免递归），不执行任意用户命令/shell/外部代码、不安装依赖、不联网、不发送远端通知、不写其他目录（本地检查原件仅写显式安全外部父目录）；不授予合并/发布/审批权限，不替代最终干净提交上的完整四组本地检查。真实 `synthetic` 单组只是实际执行单组检查，**永远不代表四组齐备**；完整四组需显式导入既有完整 summary 或在本机另行运行，W10 在缺组/脏树/缺 W09 时诚实给出证据不足/阻断。开发期工作树脏时 W11 强制 `blocked/20` 与清单 `clean-checkout` 失败，提交后须在干净完整 HEAD 上复验；本交接环境为受限写沙箱，真实 `scripts/local_checks.py synthetic` 在写工作树父级临时目录被拒绝时实际失败并如实记录 `check-failed`，未把该失败改写成通过，也未在沙箱内写入外部 SSD1 预建目录；用户可在正常本机用显式外部安全父目录运行一键命令或验收复验干净版。W09 小型套件不代表整线/全项目；W10 门禁基于显式输入做本地建议，不是审批；历史对比仅在规则/流水线/计划/来源一致、时间顺序递增、当前实际通过且复用 W10 严格跨报告复核证据时断言恢复，不推断因果；恢复仅复用通过指纹/回读/任意路径段无符号链接/当前完整 SHA+脏状态+脏树内容指纹/配置/输入校验且本次时钟下仍有效的原始检查/巡检结果，W10 门禁/归档/清单每次重跑并生成当前 runId，不保证崩溃/断电瞬时的旧运行目录完整性，依赖事件与检查点原子写入的本地文件系统语义；precheck 预检与人工 `--now` 时钟覆盖明确标不可交付；Git 内容指纹覆盖 status、tracked diff 与未忽略未跟踪文件内容；生产 `tools/w11-git.mjs`/CLI 只读取真实 Git，不读取任何模拟环境变量；漂移受控模拟只在测试中通过引擎 `gitProbe` 依赖注入完成（含执行前/交付前/恢复漂移与生产不受模拟变量影响测试），不改真实 Git；日志脱敏为白名单字符与路径/URL/凭据替换，不提供加密签名/不可抵赖审计/多用户权限模型；已验证当前 macOS Node/Chrome，未覆盖 Windows、真实系统文件对话框或完整 WCAG 人工验收；真实 synthetic 全组与干净提交通过结果需由用户在正常本机环境复验；W11 未实测完整四组，受控四组样例仅为测试夹具，W10 完整正向受控样例独立保留在 W10 测试中。
- W10 为离线只读本地门禁建议：不安装 hooks/守护进程/定时任务，不执行合并/发布、不运行 `scripts/local_checks.py` 或任意项目命令、不联网、不保存、不扫描目录；四组本地检查仅分析显式 `summary.json` 的声明字段/结果/脚本指纹/目标/脏树/时效/合成标记与 W08 规则矛盾，不独立核验真实日志/签名/运行，也不能替代最终提交上实际执行 `scripts/local_checks.py`；W09 证据严格只按所选日报/状态 UTC 日末快照字段裁剪，不把完整状态或未选日当当前证据；W09 新鲜度按最新有效目标主巡检实际执行时间而非日末 cutoff（基线/历史参照/复验/回放/错版本/未来不刷新，同日不产生负年龄），历史输入按所选日当时证据；合法跨干净提交参考轮次仅在 W09 明确授权、干净精确绑定固定基线和存在新鲜目标主轮次时只作参考，不计入缺证补齐/预算/时效/目标通过；性能/资源预算依赖 W09 目标主轮次测试耗时与行级 resource，目前只支持 `ms`/`pct`/`MB` 与 `per-test`/`per-line-run`、`rssUnit=MB`、`cpuBasis=logical-cpu-capacity-share`、一致 scope 的可比口径，单位/范围不兼容或缺失按缺口不补零；本地检查摘要不含资源指标时预算记缺口；W09 小型白名单套件不代表整线/全项目；合成演示永不产生真实放行 exit 0，严格与真实隔离；限时豁免仅为显式本地声明、非审批、不改事实、不计修复，硬规则/关键缺证/真实失败/版本与时间完整性不可豁免；跨报告对比依赖显式导入上次报告，拒绝未来上次报告与时间倒流（`chronicle` 时间链有界并校验），同目标/同策略/同对象且时间严格晚于上次报告评估时刻的新鲜有效复验证据才可确证修复/复发，旧证据重放/过期/未来/错目标/关键缺测/合成文件/豁免均不伪造修复/复发；评分是按可验证项加权的确定性风险分级，不是统计置信度或因果推断；报告 JSON 回读依赖核心确定性重算（要求相同 `w10-rules/1` 与归一化输入切片），不含加密签名/外部时间戳/多用户审批；已验证当前 macOS Node/Chrome，未覆盖 Windows、真实文件对话框或完整 WCAG 人工验收；真实验收使用受控固定时钟/合成夹具与真实 W09 短巡检产物，未在生产目标注入真实故障或运行全仓本地检查。
- W09 巡检是显式本地前台有界任务/回放/合成演示，不安装定时器、系统调度或常驻服务，不代表连续在线观测；未运行日/区间以数据缺口显示；UTC 日期汇总不自动换算本地时区；不发送外部通知、不接触真实桌面/隐私/密钥、不执行输入命令、不联网。真实模式只运行 W07 白名单采集（当前为 A/R/H/iOS 小型目标套件，V/T/D/W 未接入缺口），真实三层基线固定样本来自当前 Git 工作树（脏状态如实记录并显示）；固定基线建立后不自动滚动，Git 提交/脏状态或目标版本/配置/资源口径变化记兼容性缺口并阻塞旧告警恢复/性能比较，默认不自动跨提交；跨干净提交比较需每次显式 `--baseline-sha` 精确匹配固定基线完整提交且两边工作树干净，仍校验目标/配置/资源口径，脏树/未知版本/回放/合成不自动授权（本轮未提供自动滚动基线，跨提交授权不修改固定基线）；性能判定为基线中位数+相对 30% + 绝对 0.5 ms 双阈值与独立二次确认/复验确认，不是统计显著性检验，单次异常为待确认非确认回归；失败/性能/覆盖/兼容性告警生命周期为确定性规则，不推断根因；复验仅当轮异常最多 2 次实际采集，保留初判且复验通过不抹除失败，离线回放与合成演示中复验为未执行/模拟并明确标注；本轮自动化以受控合成/注入回执覆盖失败复测/性能噪声/兼容性/缺测/恢复复发/跨日/幂等/容量，真实短间隔多轮巡检无真实异常、未在生产目标注入真实故障或做长时/常驻验证，真实异常自动复验路径未在真实 W07 故障上触发（由受控合成/回放覆盖）；Windows/其他平台、真实系统文件选择器、读屏/WCAG 人工验收未覆盖；单份状态/日报导入验证通过 Playwright 注入文件选择事件，未测试真实文件对话框；状态/告警/事件/轮次采用有界容量（24 轮/160 告警/480 事件/状态 2 MiB/日报 6 MiB），超限裁剪显式记录缺口但会丢失最旧非基线轮次细节，裁剪后部分历史日统计可能受限，且历史日若因裁剪/旧格式缺少完整快照会标记不可完整还原并按可证事件保守显示；日报展示/汇总/证据按 UTC 日末快照截止，内嵌 state 是明确隔离的完整当前状态快照；复验按需停止与不相关失败保留由受控回执覆盖，真实短间隔巡检无真实故障；W08 项目级 summary 与 W09 分线巡检语义隔离，不读取项目 summary、不授予合并/发行结论；仅验证当前 macOS Node/Chrome。
- 仅在本机 macOS 的 headless Google Chrome（Playwright）实测，桌面 1440×1000、窄屏 390×844；未实测 Firefox、Safari、真实手机/触屏或完整 WCAG/读屏人工验收；W04 进程组超时/取消清理在 POSIX 信号与进程组路径实测，未覆盖 Windows。
- 文件导入（单份与多份对比）验证经 Playwright 注入文件选择事件（隐藏 `input[type=file]` 与 `File.text()` 路径），未测试真实操作系统文件对话框的鼠标交互；不支持拖放导入；共 19 张截图为本地页面全页截图（含真实 W 单测脱敏回执页面）。
- 工作台与对比均为静态快照分析，不做实时轮询/同步/刷新/编辑/导出/持久化；刷新会重置为内置样例与内置运行组；规则与筛查不持久化。
- 对比组一次最多 6 份运行、单份 ≤ 1 MiB、合计 ≤ 4 MiB；不做超过 6 份的全量趋势或跨多次历史归档；对比只选一个基线与一个候选，趋势图展示当前对比组内全部运行（最多 6 个点）。
- 对齐仅按任务 ID + 测试 ID；不尝试猜测改名任务/测试的对应关系，也不对齐跨运行的绝对时间点或日志正文；新增/缺失/跳过/运行中/无交集不纳入退化或恢复统计。
- 采样条件判定采用严格一致（点数、跨度、相对时刻数组完全相同，且 W04 采集口径/目标/范围/CPU 基准/内存单位/逻辑核数/采样间隔/超时配置/来源一致）；仅一侧为 W 采集、目标/核数/配置等不同或采样窗口/频率不同都会被保守标为「需复核」而不判异常（即便采样时刻完全一致也不判回归）；异常规则是启发式阈值而非统计显著性检验，不能证明代码因果；未实现置信区间、多样本显著性检验或跨运行方差分析。数值稳健比较采用相对 `1e-12` 容差以吸收浮点/均值累积误差，仍不等同于任意精度十进制算术；容差内的差异会按持平处理。
- 基线 CPU/内存/耗时为 0、空采样、单侧缺失、无交集、采样条件不一致等边界返回 `null`/空态/降级标记，不产生假零、`NaN` 或 `Infinity`，但也不会给出超出规则范围的推断。
- W04 采集仅覆盖本目录白名单 W 工具测试与受控合成夹具：不扫描其他工程或真实日志，不接受任意命令/目标/路径，不读取其他线数据；仅采样目标 Node 测试进程自身（不含其可能派生的子进程/整机/采集器外壳），首点为进程启动至首次采样均值，短任务常见仅 1–2 个采样点；CPU 为逻辑核容量占比（100%=全部逻辑核），RSS 字段 `memoryMB` 按十进制 MB（1 MB = 1,000,000 字节）计算，旧 W04 MiB 回执不支持并已被明确拒绝；因隐私策略只保留白名单静态测试名与通用失败原因，不保留原始错误/堆栈（需原始调试信息请在本工具之外排查）；`w-unit` 当前固定映射 36 项真实单测，测试重命名/新增需同步白名单 profile，否则安全失败退出而不输出未映射名称；写入失败/事件或采样记录不完整/预期测试集合缺失均拒绝产出回执（依赖脱敏完整性标记），但无法避免操作系统在致命崩溃/断电时留下空临时目录之外的全部极端场景（正常、错误、超时与取消路径已清理）。W04 真实回执只是 W 工作台自检的本地实测数据，不代表 A/R/H/iOS 或其他线真实运行，合成夹具明确标为非真实项目运行且不能冒充真实目标；浏览器 W04 验收依赖 CLI 阶段生成的证据回执；`meta.source` 为数据自声明，不校验脱敏真实性，请勿把未脱敏原始数据放入页面或证据；大文件直接拒绝而非流式处理；仅面向现代浏览器（依赖 `File.text()`、`Intl`、`TextEncoder`、CSS Grid、SVG）。
- W05 实时监控只监控白名单 `W-MONITOR` 本机 Node 负载进程自身（不监控整机、浏览器、驱动、其他线或桌宠，不扫描 PID/不接受任意命令/不联网/不监听端口/不持久化）；CPU 为全逻辑核容量占比（100%=全核，目标低负载时数值很小，页面按阈值/实测值自适应纵轴），RSS 为十进制 MB 进程内存；异常为单样本绝对值阈值（CPU/RSS 或关系、含等号），仅当同分段、序号连续且相邻真实间隔 ≤`max(2×interval, interval+250ms)` 才合并区间；暂停只停止采样（目标 W 负载继续），不补点、不延长墙钟时限，恢复开启新分段并切断异常区间；常规采样在时限+有界收尾宽限内取得真实时间戳与单调首末覆盖，目标停止采样/覆盖不足/时钟回退/顺序错误在单调上限或停滞上限内异常失败清理，不补点、不判完整；CLI 输入上限 3500 秒、格式上限 3600 秒预留 100 秒收尾余量，不静默截断实际值（极端超格式则失败跳过快照并保留真实报告）；完整原始样本/异常流式写入 JSONL（随运行时长线性增长），内存与前端图表/列表/表格有界（窗口 180 点/20 段/8 行，帧上限 240 点/60 段）；快照 96 点下采样保留首尾/全局峰值/异常起止与 CPU/RSS 峰值，常规强制点均保留，极端强制点 >96 时按优先级截断并记录 omitted 计数（完整数据在 JSONL/报告/日志）；报告 `anomalies` 最多 300 段（完整在 `anomalies.jsonl`），快照异常日志最多 239 段+1 会话日志；核心时区校验使用最多 32 条 FIFO 布尔结果缓存，避免重复构造 Intl.DateTimeFormat，非法时区仍拒绝且错误语义/隐私不变，任意输入缓存有界；W03 对监控会话时长仅展示不判明显变慢（会话时长非单测耗时），不完整/含暂停/不同原始样本数/保峰下采样快照资源对比降级需复核并明确标记快照统计范围，不把快照点均值当全程真均值；默认有头可视化命令复用本机全局 Playwright 打开隔离 Chrome（自动解析本机常见全局路径，否则需 `NODE_PATH="$(npm root -g)"`），自动验收只覆盖隔离 headless，未人工验证真实桌面有头窗口关闭/交互，窗口关闭清理由依赖注入单测覆盖，信号/暂停/恢复/停止/目标失败/采样停滞/覆盖不足/时钟回退/真实实采已实测；`--stdio-control` 是显式测试/自动化控制，不是任意命令通道；正式 1800 秒长测不在日常自动回归内，由操作者运行 `node spikes/workbench/tools/w05-long-run.mjs` 等待完成，自动化只运行同链路 4 秒自检（证据 `w05-long-selftest-TtHEBX/`，明确非 1800 秒认证）；W05 快照/日志为本地 W 监控脱敏数据，不代表 A/R/H/iOS 真实运行；仅支持 macOS/Node 当前环境，未覆盖 Windows。
- W07 内置适配器只覆盖四个小型目标（A/R/iOS 已有套件 + W 侧 H 资产只读一致性检查），**不代表整线、真人动态验收、设备验证或全项目验收**：A 11（W 内 python unittest 适配器真实逐项耗时）、R 6、H 4、iOS 14 项真实运行；V/T/D 无内置生产者，仅支持显式外部脱敏协议与合成示例（均明确标注非内置/非实测），W 为适配器/观测层自身；不执行仓库其他脚本或 `scripts/local_checks.py`，不修改生产者，不读取原始素材/桌面/私有日志。资源为单次目标进程树 rusage 摘要（macOS `time -l` 的字节换算十进制 MB；不含子进程/整机），不作为连续监控或异常阈值；目标版本指纹为相关文件内容 SHA-256，不能证明代码因果。每任务最多 12 条失败定位，超过时失败计数仍完整并显式说明截断；Python/Node/H 结构化身份必须匹配本地白名单目录，新增/缺失/改名/仅汇总等会标 `incomplete`，需要同步更新受控目录后再采集；未计时项不会被伪造为 0 ms。归档仅保存在页面内存（刷新重置），W07 对比最多 6 份回执、仅单基线/单候选；合成示例仅用于协议验证，不纳入实测结论。仅在本机 macOS Node/Chrome 验证，未覆盖其他平台或网络环境。
