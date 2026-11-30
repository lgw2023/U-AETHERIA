# iPhone 客户端 · IOS-01 至 IOS-05

[IOS-01 / PR #124](https://github.com/lgw2023/U-AETHERIA/pull/124)、[IOS-02 / PR #168](https://github.com/lgw2023/U-AETHERIA/pull/168) 和 [IOS-03 / PR #174](https://github.com/lgw2023/U-AETHERIA/pull/174) 已合并，依次交付 SwiftUI 四页与确定性 Mock、前台渲染候选、本地分段对话与停止/核对。[对话运行说明](dialogue/README.md)和 [Renderer README](renderer/README.md)分别记录已有实验的输入与验收范围。

[IOS-04 / PR #183](https://github.com/lgw2023/U-AETHERIA/pull/183) 已通过 Mac 验收并合并，提供独立 Core 会话模式。该模式仅在 Debug Simulator 显式启用，以真实 `URLSession` 经 `127.0.0.1` 临时 HTTP 桥连接既有私有 Host/Core，并核对 Core 的 SQLite 结果；运行专属合成 profile 和 `mock` adapter。历史验收范围见下方，运行方式见 [Core 会话说明](core-session.md)。

当前 [IOS-05 / Issue #189](https://github.com/lgw2023/U-AETHERIA/issues/189) 在同一模式增加独立历史页：读取最近一页、固定快照向前/向后翻页、新消息提示与显式回到最新。实现及验收工具链已具备，**等待本轮最终提交的 Mac 构建、真实网络与原生验收**。详细行为与证据要求见 [Core 历史说明](core-history.md)。

默认四页继续使用内存 Mock，不调用 Provider 或持久化用户内容。IOS-02 的只读资源桥与 IOS-04 的 Core 会话均由 Debug Simulator 显式配置；真机与 Release 不启用这些桥。IOS-04 尚未交付公共 API、设备配对或产品同步。Mac 唯一权威的产品方向见 [ADR-0021](../../docs/decisions/0021-macos-ios-client-architecture.md)；API 与配对设计分别见 [ADR-0022](../../docs/decisions/0022-api-and-client-contracts.md)、[ADR-0023](../../docs/decisions/0023-device-pairing-and-local-sync.md)。

## 打开与运行

在具有 Xcode 和 iPhone Simulator Runtime 的 Mac 上，从仓库根目录执行：

```sh
open clients/ios/AetheriaPreview.xcodeproj
```

选择共享 Scheme `AetheriaPreview` 和一个 iPhone Simulator 后运行。工程直接引用本地 `Packages/AetheriaPreview`，无第三方包或工程生成器。App Target 和模块名均为 `AetheriaPreviewClient`，与领域包 Target 和模块 `AetheriaPreview` 分开；App 产物仍为 `AetheriaPreview.app`。

当前实验配置为 iOS 17、Swift 5 语言模式及 Swift Package tools 5.9；需支持 iOS 17 部署目标且包含可用 iOS Simulator SDK 的 Xcode 工具链。Package 的 macOS 13 条目用于在 Mac 执行状态测试。这些配置不确定产品的最低系统或支持设备矩阵；正式选型仍由 [iOS 平台规格](../../docs/platforms/ios-client.md) 管理。此工程面向 Simulator 预览，尚未配置发行签名、图标和商店提交材料。

## 默认四页 Mock 的行为

| 操作 | 结果 |
|---|---|
| 开始 Mock 预览 | 载入“示例 Mac”、示例伙伴、两条合成对话和两条只读合成记忆 |
| 发送到 Mock | 仅在线、角色已载入且没有未决回合时接受非空草稿；立即记录一次用户提交，逐段显示合成回复，核对完整结果后加入消息记录 |
| 停止生成 | 停用旧片段并请求停止；受理回执与最终回合状态分别展示，核对后才显示中断 |
| 核对状态 | 查询本地 Mock 保存的原回合；不创建新提交，未知结果仍保留原身份 |
| 模拟断开 | 保留示例缓存、新草稿和原提交身份，退役旧流；发送按钮禁用 |
| 模拟重连 | 恢复在线并核对尚未完成的原回合；草稿继续等待手动发送，空缓存不会自动重新载入 |
| 清除本机预览数据 | 清除角色、消息、记忆、草稿与可见回执；保留示例 Host 和连接状态 |
| 重新载入合成示例 | 仅在线且缓存为空时可用；保留此时新写的草稿，不发送它 |
| 模拟撤销 | 立即清空缓存、草稿及 Host；阻止重新载入和发送，直到显式重置 |
| 重置预览 | 回到未开始状态，之后可重新开始 Mock |

草稿最多保留 4,000 个完整 Unicode 字符；聊天保留最近 60 条消息。输出期间可以编辑下一份草稿，片段和最终消息不会主动滚动页面或抢走输入焦点。切页保留回合；进入后台停止投递，返回后核对原回合。内容只属于当前 App 进程，结束本次运行后消失。时间来自固定合成时钟，界面标为“示例时间”，不代表真实同步时间。

默认未配置渲染桥时，角色舞台显示中性系统符号和说明。配置后可运行标明来源的合成画布、已核验本机静态原画或既有 Hiyori 开发样本。DeepSeek 默认形象与八形象素材沿用固定路径和摘要，没有替代绘制；图像、模型和 SDK 不进入 Git。

## IOS-04 Core 会话

通过正式 Runner 提供临时配置，并显式传入 `--preview-core-session`，可在独立的原生会话页发送合成文字、查看 Core 临时前缀和完整结果、请求停止及核对原操作。断开、重连和 Home 返回保留原 operation/turn 与未发送草稿；提交回执丢失后继续查询原 operation。连接失败显示错误，不从默认 Mock 生成成功结果。此模式与既有四页 Mock 回归并存。

Core 是真实跨进程权威，回复仍由既有 `mock` adapter 合成。IOS-03 的四段本地脚本与独立取消 Operation 属于该 Mock 实验；IOS-04 展示 M0 的实际前缀和取消受理布尔回执。详细运行约束以 [Core 会话说明](core-session.md)为准。

## IOS-05 Core 历史

Core 模式的“历史”页展示当前合成会话已经保存的记录，包括用户、助手、工具调用、工具结果与终态。客户端只保留一页，沿 Core 返回的签名 cursor 翻页，不拼接无界消息列表。新消息到来时只更新提示；当前页、快照水位和阅读位置继续保留，点“回到最新”才读取新快照。

历史读取拥有独立任务与响应 lease，不取消运行中的生成、不重复提交，也不修改下一份草稿。断开与进入后台退役历史请求，同一作用域下保留已见页；恢复后核对水位。authority、Core generation 或历史 lifecycle 改变时清除旧页并要求显式重新载入。普通读取失败保留已见页；无效 cursor 禁用旧翻页入口。

本切片复用已合并 A18 的 `conversation_history_window` 与 `conversation_status`，没有新增 Core 命令、数据库迁移或公共 API。生产配对、Keychain/TLS、离线持久缓存与产品同步继续按既有 Proposed 决策推进。

## 代码布局

| 路径 | 职责 |
|---|---|
| `App/` | 四页、Mock 对话驱动、前台 WKWebView 宿主，以及独立的 Core 对话/连接/历史 Store/View；Debug Simulator 的局部 ATS 配置 |
| `Packages/AetheriaPreview/Sources/` | 缓存、对话与 Avatar 状态机、草案 DTO，以及各自持有任务/lease 的 Core 操作与历史客户端、私有 DTO 和有界 URLSession 传输 |
| `Packages/AetheriaPreview/Tests/` | 状态、清理、回调退役、有界数据及 Core 传输测试；共享 JSON fixtures 供 Swift/Python 核对 |
| `Packages/AetheriaPreview/Executables/CoreSessionProbe/` | 用实际 Swift 客户端访问独立 Host/Core，输出原操作和内容证据供 SQLite 核对 |
| `Packages/AetheriaPreview/Executables/CoreHistoryProbe/` | 实际 Swift 历史分页、快照保持、最新水位、在途操作与无效请求探针 |
| `AetheriaPreview.xcodeproj/` | iPhone App、UI 测试 Target 和共享 Scheme |
| `UITests/` | 既有 12 项四页/渲染/本地对话、4 项 Core 操作及 2 项历史分页/恢复场景，共 18 项 |
| `dialogue/` | 对话实验说明与直接读取 canonical OpenAPI/Event 的契约检查 |
| `renderer/` | 私有前台宿主、合成 Adapter、Node 与实际 Chromium 回归 |
| `core_bridge/` | 临时 HTTP 到既有私有 Host/Core 的适配、专属合成 profile、真实 SQLite 审计与生命周期管理 |
| `scripts/renderer_bridge.py` | 只读 loopback 开发资源桥；复用 Spike B 资源校验与 Web Adapter |
| `scripts/core_network_checks.py`、`scripts/core_test_support.py` | 实际 Swift 网络探针、临时 Core 夹具和持久化证据核对 |
| `scripts/history_network_checks.py`、`scripts/history_test_support.py` | 独立历史夹具、通过实际 submit 播种多页记录、Swift/原生回执与同阶段 SQLite 对账 |
| `scripts/validate.py` | 本轮自动验收入口及证据记录 |

默认模式由 `PreviewStore` 协调同一份 `PreviewSession` 草稿/缓存、独立 `DialoguePreviewSession` 及内存 `DialoguePreviewDriver`。其值类型状态机没有异步任务；驱动负责可取消的本地分段投递，并独立保存合成最终结果。Core 模式由 `CoreSessionStore` 保留草稿，`CorePreviewClient` 管理实际传输、操作身份、查询和响应 lease。两条路径各自核对原回合，默认 Mock 回执不代表 Core 已提交。

## 自动检查

仅运行可移植 Foundation 状态与传输测试：

```sh
swift test --package-path clients/ios/Packages/AetheriaPreview \
  --scratch-path ../u-aetheria-ios-package-build
```

在项目已有 Python 虚拟环境安装锁定的验约依赖，再运行完整 iOS 自动入口：

```sh
python3 -m pip install -r clients/ios/scripts/requirements-checks.txt
python3 -B clients/ios/scripts/validate.py \
  --output-parent ../u-aetheria-evidence
```

当前入口按顺序执行十阶段：

| 阶段名 | 内容 |
|---|---|
| `dialogue-contracts` | 当前 OpenAPI/Event 草案与共享对话 fixtures |
| `core-bridge` | 私有 HTTP 边界、实际 Host/Core 集成与 SQLite 审计检查 |
| `renderer-python` | Renderer Python 检查 |
| `renderer-node` | Renderer Node 检查 |
| `renderer-browser` | 实际 Chromium 检查 |
| `swift-package` | Foundation 状态、契约与传输测试 |
| `core-network` | 实际 Swift URLSession → Host/Core → SQLite 的四场景探针 |
| `history-network` | 独立 Swift 历史分页、固定快照、新消息/最新页及在途操作探针，与自身 SQLite 对账 |
| `simulator-build` | Simulator `build-for-testing` |
| `simulator-ui-tests` | Simulator `test-without-building` 与夹具证据/清理检查 |

IOS-04 已验的 108 项 Swift Package 测试继续保留，本轮增加历史 DTO、真实 TCP 和状态/并发测试；原生 UI 从 16 项扩展至 18 项，其中原有 12 项继续覆盖默认 Mock。新增源码尚待 Mac 实际编译和运行，不能把历史通过计为本轮通过。验约直接读取仓库 OpenAPI 与 Event Schema；WebSocket 候选仍标为 Proposed。Chromium 使用现有锁定的 Playwright 和官方安装入口。

UI 阶段自动启动正常/失败渲染桥，以及正常、丢提交响应、历史三套专属 Core 桥，以 Base64 注入 Runner，结束时关闭夹具并删除临时运行文件。历史桥先通过真实 submit 创建 23 个合成 operation，两个历史 UI 用例再各提交一次。直接从未配置桥的 Xcode Test 入口运行这些用例会明确失败，请使用本脚本完成正式验收。真实 Core 检查需要系统允许私有 Unix socket；受执行环境限制而未执行的检查不计通过。

`core-network` 自动将 Swift 观察到的 operation、turn、generation 和内容与实际 SQLite 核对，`history-network` 另核对逐页内容与固定快照。原生阶段自动核对桥账本、提交次数、历史和清理；四份 Core operation attachment 须与 UI 自己的 `core-runtime/` 对账，两份历史 attachment 须与 UI 自己的 `history-runtime/` 对账。网络探针或另一阶段的数据库不能替代原生证据。具体步骤见 [Core 会话说明](core-session.md)与 [Core 历史说明](core-history.md)。

优先选择已启动、iOS 17 或以上的可用 iPhone Simulator。可以用 `--simulator-id <UDID>` 或 `IOS_SIMULATOR_ID` 指定已存在的设备。脚本不擦除或关闭模拟器，构建目录与 `.xcresult` 均保存在仓库外。

默认采用工具链自己的 SwiftPM 构建引擎；需要复现指定引擎时，可传入 `--swift-build-system native`、`swiftbuild` 或 `xcode`，以已安装工具链的 `swift test --help` 支持项为准。实际选择会完整保存在阶段命令中。

`summary.json` 记录完整提交 SHA、前后工作树状态、平台、Swift/Xcode 版本、模拟器、各阶段命令和实际退出码。缺少工具链或 Runtime 时记录 `blocked` 并返回 2；失败或工作树不干净时不能作为正式通过证据。人工 UI 检查始终另记，不由自动测试推导为通过。

合并前还须在同一个干净最终提交运行仓库四组检查：

```sh
REDOCLY_TELEMETRY=off python3 scripts/local_checks.py --output-parent ../u-aetheria-evidence
```

遵循 [本地检查与工程交付](../../docs/delivery/ci-cd.md)，不启用 GitHub Actions。最终运行结果记录在 PR，并绑定实际被测 SHA；缺少 macOS 或 Simulator 验收时保持 Draft。

## Simulator 人工验收

记录实际 Xcode 版本、iOS Runtime、设备型号、被测 SHA、结果及截图位置。只输入合成文字。

- [ ] 四页首次进入、载入示例后的状态与 Mock 标记清楚；角色占位无替代美术。
- [ ] 在线编辑草稿，断开后继续编辑；重连后文字不变、发送计数不增，点击发送才增加。
- [ ] 清理后各页不再显示旧角色/消息/记忆/草稿；重连不恢复缓存，显式载入才恢复。
- [ ] 在线及离线各模拟一次撤销；全部页面清理，发送/载入禁用，显式重置后才能重开。
- [ ] 浅色、深色和最大辅助功能字号下，页面文字、按钮、状态和输入可读、可达。
- [ ] 原生辅助功能标签、顺序和操作可达；状态不只靠颜色传达。实际 VoiceOver 实听另行记录，不由结构检查推导。
- [ ] 横竖屏和键盘出现/收起后可以继续编辑、发送及切换页面；减少动态开启时无依赖动画的操作。
- [ ] 对话流式、停止、核对及恢复的新增操作按 [IOS-03 专项](dialogue/README.md#mac-验收)执行；输出期间编辑新草稿不丢字、不抢焦点。
- [ ] IOS-04 独立模式按 [Core 会话专项](core-session.md)验证真实完成、取消、断线/Home 恢复及丢回执后的原操作核对，并完成原生 receipt 与 SQLite audit 的逐项核对。
- [ ] IOS-05 按 [Core 历史专项](core-history.md)验证多页完整性、新消息不移动旧页、显式最新、在途读取不影响取消，以及离线/重连/Home 后页与草稿保持；完成两份历史附件与同阶段 SQLite 的核对。

## 工作包状态与后续路线

| 工作包 | 下一项交付 |
|---|---|
| IOS-01 | 已完成；PR #124 合并，Issue #122 Completed，完整结果见下方 |
| IOS-02 | 已完成；PR #168 合并，Issue #166 Completed，Debug Simulator 前台 Web 候选与实际资源验收详见 [运行说明](renderer/README.md) |
| IOS-03 | 已完成；PR #174 合并，本地对话流/中断/核对状态及契约 fixtures 的 Mac 验收见下方 |
| IOS-04 | 已完成；PR #183 合并，Issue #180 Completed，真实 Core 操作与原生回执通过，详见下方和 [Core 会话说明](core-session.md) |
| IOS-05 | 已实现，待 Mac 验收；Issue #189 跟踪固定快照历史分页、连续阅读与逐字段证据，详见 [Core 历史说明](core-history.md) |
| 配对与同步 | 通过 Spike C 验证身份、信任、撤销和缓存事务后，逐步替换 Mock；不在 IOS-01 内提前定义生产路由 |

第三线的代码入口保持在 `clients/ios/`；主线 Core、SQLite 迁移、公共 API/Event 和现有 Avatar 工程由对应开发线继续推进。

## IOS-01 已完成的验收记录

最终受测 `9153aa7d6c774f071faf64b4b8e95cc1fbe061df` 已通过四组仓库检查、25 项状态测试、Simulator 构建和 5 项 UI 测试；实际最大字号、横屏发送、四页深浅色、减少动态、缓存生命周期与真机 VoiceOver 已按实际版本收齐。陪伴页连续读序使用 iOS 26.6.2，其余三页使用同一签名版本在 iOS 27.2.1 完成。[正式回执](https://github.com/lgw2023/U-AETHERIA/pull/124#issuecomment-7236471719) · [连续读序最终回执](https://github.com/lgw2023/U-AETHERIA/pull/124#issuecomment-7265726857)。

PR #124 合并提交为 `856e5fa62d338d1228a7d781a79a37ca8c3a3b63`；合并后的 iOS 内容与受测版本一致。前序构建、控件标识、大字号输入区与 VoiceOver 焦点修复，以及各轮失败/补验证据保留在 PR 历史记录中。这里的通过结论属于 IOS-01。

## IOS-02 已完成的验收记录

最终受测 `c9532291b5b436af870360fde5040ec00f66949d` 的仓库四组和 iOS 六阶段全部 exit 0，42 项状态、24 项 Python、14 项 Node、7 项 Chromium 及 8 项原生 UI 通过。Simulator 深浅色、最大字号、横屏、系统减少动态、合成生命周期、DeepSeek 原画和 Hiyori 首帧/迟到资源专项通过；实际 VoiceOver 实听未执行。完整结果见 [Mac 回执](https://github.com/lgw2023/U-AETHERIA/pull/168#issuecomment-7268311433)。

PR #168 合并提交为 `34022a13c51b66bc2f13ae39f69803e7b376006c`，887 个文件叶条目的预期合并树与实际树一致。

## IOS-03 已完成的验收记录

最终受测 `81126990188159337054bad7bd4c20a1b5a606c9` 在同一干净提交完成仓库四组与当时的 iOS 七阶段，全部退出码 0、零跳过；83 项 Swift Package 测试和 12 项原生 UI 测试通过。实际分段回复、停止与核对、草稿/焦点保留、切页及 Home 恢复、清理后迟到回调、深浅色、最大字号、横屏和系统减少动态专项通过。实际 VoiceOver 实听未执行，IOS-02 真实素材专项未重跑。[Mac 验收回执](https://github.com/lgw2023/U-AETHERIA/pull/174#issuecomment-7272942889)。

PR #174 合并提交为 `487bd147f9fbde95d5f96f2b48f7908bac0467d0`。

## IOS-04 已完成的验收记录

最终受测 `b3920c069866269be2f1673ebb62c101a4595d44`、代码树 `ddf113c6eeed57aeb158a41a92e774b2c3281394` 的仓库四组与当时 iOS 九阶段在同一干净提交上全部退出 0、零跳过。32 项 Core bridge（含 8 项实际 Host/Core）、33 项 Python、108 项 Swift、4 个真实网络场景和 16 项原生 UI 通过。四份原生附件与 UI 阶段自己的 SQLite 逐字段一致，正常桥 3 个 operation、丢回应桥 1 个，每项只接纳一次提交。[Mac 验收回执](https://github.com/lgw2023/U-AETHERIA/pull/183#issuecomment-7276341621)。

正式 UI 使用 iPhone 17 Pro Max，同一构建在 iPhone 17e 完成深浅色、最大辅助功能字号、横屏、键盘、减少动态与焦点专项。实际 VoiceOver 实听、真机验收未执行，IOS-02 全套真实素材专项未重跑。

PR #183 合并提交为 `f47ff8959dd703d8d0779c093e1a36be810e66b9`，合并树 `db32261d4c276e0fcfebf8af641a0d13dc569350` 已独立核对；合并后的 iOS 子树与受测版本一致。IOS-05 必须在自己的最终干净提交完成仓库四组、当前十阶段及本轮专项。
