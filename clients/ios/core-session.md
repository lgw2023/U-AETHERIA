# IOS-04 · Simulator 与 Mac Core 的受控会话联调

[Issue #180](https://github.com/lgw2023/U-AETHERIA/issues/180) 将 iPhone 开发客户端接到实际运行的 Host/Core 与 SQLite。默认 IOS-01～03 四页仍使用内存 Mock；新入口单独显示“Mac Core 本机联调”，仅在 **Debug Simulator** 中通过 `--preview-core-session` 启用。

本轮验证的是客户端到权威进程的完整链路。Core 使用既有 `mock` adapter，输入和回复均为合成内容。桥每次创建新的私有资料目录、owner、character 和 conversation，不接受已有资料目录参数。正式配对、生产传输、离线缓存与同步仍按既有 ADR 和 Spike C 推进。

## 实际调用链与代码归属

`CoreSessionStore` 将原生操作交给 `CorePreviewClient`，后者使用 URLSession 访问 127.0.0.1 临时 HTTP 桥。桥通过既有 Host Unix socket 调用 Core，最终结果保存在本轮独立 SQLite。

| 路径 | 职责 |
|---|---|
| `App/CoreSessionStore.swift`、`CoreSessionView.swift` | 原生对话与连接页、唯一未发送草稿、状态和回执展示 |
| `Packages/AetheriaPreview/Sources/AetheriaPreview/CorePreview*.swift` | 私有 DTO、真实 URLSession、操作身份与生命周期控制 |
| `core_bridge/` | 仅四个 HTTP 路由、专用 Host/Core 生命周期、SQLite 证据与清理 |
| `Packages/AetheriaPreview/Executables/CoreSessionProbe/` | 同一 Swift 客户端对实际 Core 的四场景网络探针 |
| `scripts/core_network_checks.py`、`core_test_support.py` | 启动独立权威进程，核对提交和 SQLite 历史，记录证据 |
| `UITests/PreviewSmokeTests.swift` | 保留原 12 项，新增 4 项 Core 原生端到端用例 |

本轮不修改 `aetheria_m0/`、数据库迁移、公共 OpenAPI/Event 或共享 Renderer。桥调用现有 M0 命令，私有字段没有被包装成尚未实现的公共 API。

## 一次提交如何完成

1. 客户端从桥取得本轮 authority 与 Core generation。只有显式点击发送，才分配一个 operation ID 并发送一次 POST。
2. Core 接纳后，客户端取得真实 turn ID。运行中的 `stream_prefix` 是完整临时前缀；每次替换显示，不能直接加入完整回复记录。
3. 客户端轮询原 operation；只有 Core 持久状态为 `completed` 且包含回复，才显示“Core 已提交的回复”。
4. 停止接口的 `accepted` 只表示是否接纳停止请求。界面保留受理结果，再查询原 operation，区分最终 `cancelled`、`completed` 或其他结果。
5. 请求失败或提交 HTTP 回应丢失时，保留 operation ID 与已提交原文。重新连接或“核对原操作”只查询这个 ID，不重新提交。

未发送草稿属于 App 进程，恢复连接不会发送它。一次显式提交成功分配 operation 后清空当前草稿；随后输入的新草稿在片段、最终回复、切页、离线和 Home 返回期间继续保留。流更新不主动滚动，也不重新设置输入焦点。

Core 的 `mock` adapter 通常在几十毫秒内完成普通输入，最终回复为 `mock reply`。输入原样的 **`hold`** 后，adapter 产生 `mock` 前缀并等待 60 秒。Core 的回合期限为 45 秒，超时后账本状态为 `unknown`。验证重连或 Home 返回时，需在 45 秒内完成核对并请求取消。桥将输入原样交给 Core，分段内容来自 adapter。IOS-03 的四段内存回复仅用于默认 Mock。

## 私有传输映射

临时连接 JSON 只有三个字段：

```json
{"base_url":"http://127.0.0.1:PORT","token":"TEMPORARY_TOKEN","bridge_id":"BRIDGE_ID"}
```

上述占位示例不用于运行。实际端口、token 和 bridge ID 由本轮桥生成。请求通过 `Authorization: Bearer …` 携带 token；URL、查询参数、命令行和公开摘要不携带 token。

| 路由 | M0 实际命令 | 回复内容 |
|---|---|---|
| `GET /ios04/session` | `status` 及已创建的 scope | authority、generation、合成名称 |
| `POST /ios04/submit` | `submit` → `get`，必要时 `stream_prefix` | 原 operation、turn 状态、临时前缀 |
| `POST /ios04/snapshot` | `get`，必要时 `stream_prefix` | 原 operation 当前结果 |
| `POST /ios04/cancel` | `cancel` → `get` | 真实 `accepted` 与原 operation 当前结果 |

所有 POST 传入 `bridge_id`、`core_generation`、`character_id`、`conversation_id`、`operation`；只有 submit 增加 `text`。所有成功回复包含 `protocol: 1`、bridge/generation、owner/character/conversation。operation 投影包含 `id`、`turn_id`、`turn_state`、nullable `response` 和 nullable `effect_state`；`prefix` 为 null 或 `{text, cursor}`。

| 字段或状态 | 本轮含义 |
|---|---|
| `core_generation` | 实际 Core 进程 generation；通过新 handshake 接纳变化，随后核对原 operation |
| 客户端 lease / `lastAppliedLease` | 本机回调代次及实际应用过的响应代次，供迟到回调拒绝和恢复验证使用 |
| `prefix.cursor` | 当前临时前缀位置，可以回退；不是持久事件 cursor，也不是同步 ACK |
| `accepted` | Core 的取消受理布尔值；没有额外虚构的取消 operation ID |
| `effect_state` | 与回复状态分别展示的既有 Core 效果状态 |
| `unknown` | 保留原身份等待查询；不能推导为从未提交 |

authority 的 owner、character、conversation 与 bridge ID 在本轮固定。generation 改变时先清除旧临时前缀，再查询原 operation；旧代次响应不能覆盖新状态。当前驱动每轮最多轮询 400 次，间隔 150 ms，耗尽后保留身份等待显式核对。

桥只监听 IPv4 loopback，拒绝浏览器来源和非预期 Host，限制路由、JSON 字段、正文及连接数量。Swift 端拒绝重定向、Cookie、缓存和非 loopback 基址，响应在接收过程中受 128 KiB 上限限制。提交最多 4,000 个 Unicode code point，与现有 Core 的计数一致；它不同于默认 Mock 的完整字素计数。

## 运行方式

### 正式入口

使用项目既有 Mac、Python 环境及 Xcode，从干净的最终提交串行执行：

```sh
REDOCLY_TELEMETRY=off python3 scripts/local_checks.py --output-parent ../u-aetheria-evidence
python3 -B clients/ios/scripts/validate.py --output-parent ../u-aetheria-evidence --simulator-id EXISTING_UDID
```

iOS 入口包含九阶段：

| 阶段 | 验证内容 |
|---|---|
| `dialogue-contracts` | 既有 OpenAPI/Event 兼容样例 |
| `core-bridge` | HTTP/SQLite/清理单位测试与 8 项实际 Host/Core 集成测试 |
| `renderer-python` | 既有 Renderer 脚本、入口和新增 Core 证据校验测试 |
| `renderer-node` | 原 Renderer Node 回归 |
| `renderer-browser` | 原实际 Chromium 回归 |
| `swift-package` | 原 83 项及新增 25 项，共 108 项状态与真实 URLSession TCP 测试 |
| `core-network` | Swift 客户端对两个实际 Host/Core 的四场景联测，自动匹配 SQLite |
| `simulator-build` | Debug App 与 UI Runner 构建 |
| `simulator-ui-tests` | 原 12 项和新增 4 项，共 16 项原生 UI 用例 |

新增 Core 场景为普通提交完成、实际前缀与取消、断开及 Home 返回核对原操作、提交回应丢失后恢复。丢回应桥在 Core 接纳提交后断开一次 HTTP 回应，后续查询可用；客户端必须只提交一次。

UI 入口自动创建正常桥与丢回应桥，将 ASCII JSON 编成 Base64 注入临时 `.xctestrun`。Runner 将配置传给 App；配置缺失或非法明确失败，不回退成内存 Mock。正常桥预期 3 个 operation，丢回应桥预期 1 个。每个阶段使用自己的专用资料目录，前一个阶段的历史不能替代后一个阶段的证据。

缺少 Swift、Xcode、Simulator 或运行环境不允许 Unix socket 时，按实际失败/阻断记录，不能用测试替身把真实 Core 阶段标成通过。合并前九阶段及仓库四组必须在同一个最终干净提交上全部通过；Mac 证据未齐时保持 Draft。

### 单独观察界面

在仓库外准备本轮证据目录和连接文件路径，启动：

```sh
python3 -B -m clients.ios.core_bridge \
  --output ../u-aetheria-evidence/ios04-manual \
  --connection-file ../u-aetheria-evidence/ios04-connection.json
```

连接文件以 0600 创建；将其完整 JSON 编成 Base64，作为 `AETHERIA_CORE_CONFIG_BASE64` 传入 App，并添加 `--preview-core-session`。正式自动入口已完成这一步，人工专项可复用同一正式构建，由本地验收脚本临时注入。不要把配置或 token 粘贴到 PR、截图说明或命令日志。结束桥时发送 SIGINT/SIGTERM，桥停止自己创建的 Host/Core，删除自己的连接文件和临时资料目录，保留脱敏审计。

如需复现回应丢失，使用新的桥加 `--drop-submit-response`。该开关属于本地夹具，App 不能通过 HTTP 触发。无需停止日常使用的 Host，也无需读取其资料目录。

## 证据与 Mac 专项

每个桥的 `audit.json` 保存实际 SQLite operation/turn/scope、输入及回复摘要、history 条数、每个 operation 的已接纳 submit 次数、Core generation、Host/Core PID 和清理结果。token、草稿正文和临时资料路径不进入审计。所有已接纳提交必须能匹配账本；未归属 operation、孤立历史和截断的请求记录不能通过证据检查。

`core-network/summary.json` 自动将四个 Swift 客户端回执的 operation、turn、generation、输入/回复摘要与实际 SQLite 逐项核对，并验证用户/助手历史条数。`core-runtime/summary.json` 则验证原生阶段的 3 + 1 operation、每项只提交一次、历史一致性及清理。**原生 UI 读取到的身份在 XCResult attachment 中，验收人还需将四份 attachment 与本阶段两个 audit 逐项核对。**

- [ ] 普通提交：本机计数 1，Core operation 与 turn 可在 SQLite 审计定位；一条用户历史、一条 `mock reply` 助手历史。
- [ ] `hold`：看到实际 `mock` 前缀，再停止；先取得真实取消受理结果，最终为 cancelled，助手历史不增加。
- [ ] 运行中写下一份草稿，切页、断开/重连、Home 返回后，operation/turn 不变，提交数不增；`lastAppliedLease` 增加证明新查询已返回。
- [ ] Core 已接纳但 HTTP 回应丢失时，保留原 operation；核对后完成，SQLite 仍只有一次提交。
- [ ] 深浅色、最大辅助功能字号、横屏、键盘展开/收起和系统减少动态下，两个新页面的状态、草稿、停止与核对操作可读、可达。
- [ ] 输出/核对期间继续编辑新草稿，确认内容保留、键盘焦点与阅读位置稳定。记录实际原生标签和顺序；VoiceOver 实听另记。
- [ ] 默认模式原 12 项继续通过；新增模式没有把内存 Mock 的成功当作真实 Core 回执。
- [ ] 保留失败日志、正式 summary、XCResult 和四份回执核对表；恢复 Simulator/设置，确认本轮 HTTP、Host/Core、配置文件与临时资料目录均已清理。

IOS-02 真实素材专项和真机 Renderer 不由这轮 Core 结果推导；共享 Renderer 未变时沿用既有专项范围。实际通过结论只登记到绑定最终受测提交的 PR 回执，不用实现计划替代验收结果。
