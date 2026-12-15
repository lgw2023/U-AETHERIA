# IOS-05 · Core 历史分页与连续阅读

[Issue #189](https://github.com/lgw2023/U-AETHERIA/issues/189) 在已验收的 [IOS-04 Core 会话](core-session.md)中增加独立“历史”页。**IOS-05 已通过 Mac 正式验收并由 PR #191 合并**：受测 `b8ef6d83bba0a0a7aa5279c704b55f6dc8bbdf6e`，tree `125df6211686139cb22012e4b2aface1883742c5`；仓库四组及当时十阶段均退出 0，130 项 Swift、18 项原生 UI 及六份同阶段 SQLite 附件核对通过。[正式回执](https://github.com/lgw2023/U-AETHERIA/pull/191#issuecomment-7279406839)。本文保留该切片的行为和复验说明；当前 IOS-06 完整入口已扩展为 [十一阶段](core-search.md#正式门禁)。

入口仍是 Debug Simulator 的 `--preview-core-session`，使用临时 loopback 桥、专属合成资料目录和既有 `mock` adapter。记录来自真实 Host/Core 的 SQLite。IOS-05 复用已合并 A18 的 `conversation_history_window` / `conversation_status`，没有修改 Core、迁移、共享 Renderer 或公共 API/Event。

## 用户行为

| 操作或事件 | 页面结果 |
|---|---|
| 首次打开历史 | 读取当前会话最近一页，定位到页末；失败后保留明确错误，由用户再次点“回到最新” |
| 较早记录 / 较新记录 | 原样传回 Core 签名 cursor，读取同一 `as_of` 快照的一页，定位到该页开头 |
| 核对新消息 | 仅查询历史水位；有新增记录时提示“有新消息”，不替换当前页或移动阅读位置 |
| 回到最新 | 显式读取新快照并定位到页末；内容恰好相同也重新定位 |
| 对话完成或取消 | 独立核对历史水位，保留正在阅读的页与下一份草稿 |
| 断开 / 进入后台 | 退役当前历史请求，同一作用域下保留已见页；翻页不可用 |
| 重连 / 返回前台 | 取得有效 scope 后查询水位，旧页继续可读，不发送草稿或重提原操作 |
| 临时读取错误 | 已见页继续保留，显示错误，允许重试 |
| `invalid_cursor` | 保留已见页，禁用旧 cursor，要求显式回到最新 |
| authority、Core generation 或 lifecycle 改变 | 清除旧页及 cursor，要求显式重新载入；旧任务响应不能覆盖新状态 |

历史客户端和 operation 客户端分别持有可取消任务、lease 与状态。浏览不调用 operation 的停止或发送接口。普通历史客户端只保留一页，不累积全部历史；每页最多 20 条、Core JSON 预算 120 KiB，HTTP 整体上限沿用 128 KiB。IOS-06 另外独立保留一页搜索结果与一页定位原文，总计三个有界页。

记录按照 `seq` 升序展示，支持实际 Core 的 `user`、`assistant`、`tool_call`、`tool_result`、`terminal`。终态是历史记录的一部分，不把一次已完成操作误算成固定两条历史。`content_omitted=1` 显示明确的省略说明；未知 kind、重复或逆序 seq、错 scope 及不一致 cursor 拒绝整页，不能拼成似乎成功的结果。

历史页面的头部、控件与记录可滚动，大字号下操作纵向排列。状态查询不会触发页导航；只有成功的显式页请求更新 `lastAppliedPageLease`，供“回到最新”和翻页定位使用。实际阅读位置、最大字号、横屏与辅助功能可达性由 Mac 专项验证。

## 私有路由与字段

两个新增路由沿用 IOS-04 开发桥前缀，不成为生产路由：

| 路由 | 请求字段 | Core 调用与回复 |
|---|---|---|
| `POST /ios04/history` | `bridge_id`、`core_generation`、`character_id`、`conversation_id`、`cursor` | `conversation_history_window`；`history` 为原始有界页 |
| `POST /ios04/history-status` | 上述四个 scope 字段，无 cursor 和 operation | `conversation_status`；`history_status` 提供 `history_seq`、`lifecycle` |

第一页的 cursor 为 null；其余请求使用 Core 返回的完整 cursor 对象。桥注入自身 owner，检查 `history_window == 1` 能力、请求 scope 及调用前后的 generation。鉴权、Host/Origin、loopback、JSON 严格字段、连接与正文限额沿用既有桥。

成功 envelope 包含 `protocol: 1`、bridge/generation、owner/character/conversation。历史页字段为 `owner_id`、`character_id`、`conversation_id`、`version`、`lifecycle`、`permission`、`as_of`、`items`、`older`、`newer`。item 保留 `seq`、`operation`、`turn_id`、`kind`、nullable `state`、nullable `source_event_id`、nullable `message_id`、nullable `content`、整数 `content_omitted`。

cursor 的 owner/scope、version/lifecycle/permission、direction、anchor、as_of、signature 必须完整相符。客户端保留 opaque JSON 字段并原样回传语义内容，不生成页码、改锚点或重签。无效签名由 Core 拒绝；Swift 端将 `invalid_cursor` 作为安全错误显示。

## 代码归属

| 路径 | 职责 |
|---|---|
| `App/CoreSessionStore.swift`、`CoreSessionView.swift` | 独立历史页、草稿和 operation 协调、导航定位、显式测试回执 |
| `Packages/AetheriaPreview/Sources/AetheriaPreview/CoreHistory*.swift` | 有界 DTO、复用既有 URLSession collector 的传输、独立任务/lease |
| `Packages/AetheriaPreview/Tests/AetheriaPreviewTests/CoreHistory*Tests.swift` | 页与 cursor 验证、真实 TCP、冻结快照、迟到响应、恢复及 operation 隔离 |
| `core_bridge/bridge.py`、`core_bridge/tests/test_history*.py` | 两个只读路由、真实 Core/SQLite 与 HTTP 边界回归 |
| `Packages/AetheriaPreview/Executables/CoreHistoryProbe/` | 真正 Swift 客户端的分页与并发网络探针 |
| `scripts/history_network_checks.py`、`history_test_support.py` | 独立合成数据、同阶段 SQLite 逐字段对账、原生附件 CLI |
| `scripts/validate.py`、`renderer_test_support.py` | 十阶段入口、第三 UI Core 桥及 Base64 配置注入 |

## 正式门禁

在已有 Mac、当前登录用户和已有 iPhone Simulator 上，从同一个最终干净提交串行执行：

```sh
REDOCLY_TELEMETRY=off python3 scripts/local_checks.py --output-parent ../u-aetheria-evidence
python3 -B clients/ios/scripts/validate.py --output-parent ../u-aetheria-evidence --simulator-id EXISTING_UDID
```

IOS-05 验收时的 iOS 入口依次为 `dialogue-contracts`、`core-bridge`、`renderer-python`、`renderer-node`、`renderer-browser`、`swift-package`、`core-network`、`history-network`、`simulator-build`、`simulator-ui-tests`。当前 IOS-06 在 `history-network` 后增加 `search-network`；复验须使用完整当前入口。每个必需阶段均须退出 0、零跳过，两份摘要的 `clean_commit` 均须为 true。缺少工具链或系统不允许私有 Unix socket 时，按实际 failed/blocked 记录，不计通过。

IOS-05 在原 16 项原生 UI 上增加 2 项，共 18 项，已通过 Mac 验收；IOS-06 再增加 2 项搜索场景。`core-network` 继续验证原四场景；`history-network` 用另一套独立 Host/Core 验证完整分页、返回较新页、冻结页上出现新消息、显式最新、在途读取、取消与恢复，以及错 scope、过期 generation、篡改 cursor 三项真实 HTTP 拒绝。

仅为调试可单独执行网络阶段；它不能替代上述正式完整入口：

```sh
python3 -B clients/ios/scripts/history_network_checks.py --output ../u-aetheria-evidence/ios05-history-network
```

## 三套 UI Core 夹具

| 夹具 | 资料与提交预期 | 证据 |
|---|---|---|
| 原正常桥 | IOS-04 三个 operation，每项一次提交 | `core-runtime/` 对应 audit |
| 原丢回应桥 | IOS-04 一个 operation，丢 HTTP 回应后只核对原提交 | `core-runtime/` 对应 audit |
| 新历史桥 | 23 个已完成 seed + 原生新完成 1 个 + 原生取消 1 个，共 25 个，每项一次提交 | `history-runtime/audit.json`、`seeds.json`、`summary.json` |

23 个 seed 均通过实际 HTTP submit 进入 Core，等待完成；不直接写 SQLite。seed 正文为合成 Unicode 文字。网络探针的桥位于 `history-network/authority/`，与 UI 桥完全独立，不能拿它的账本替代 UI 回执。

桥审计增加成功 `history_reads`、是否截断、是否与实际 SQLite 一致。逐页记录含完整 scope、generation、version/lifecycle/permission、as_of、前后页标志，以及 seq、operation、turn、source event、message ID、kind、state、内容省略标记和 SHA-256。原始 cursor/signature、token、临时配置路径不进入公开回执。

## 正式 XCResult 的原生回执

保留 IOS-04 四份原生附件与 UI 自己的正常/丢回应 audit 对账。本轮另外从同一次正式 `ui-tests.xcresult` 导出：

- `history-native-paging`：初始最近页直到最早页的完整遍历，返回较新页，新消息后保留原页，显式最新；含一次 completed operation。
- `history-native-active`：在途读取前/中、取消后离线、重连/Home 后页面；含一次 cancelled operation，以及 `before_reconnect < after_reconnect < after_home` 的真实历史响应 lease。

active 场景的顺序是“在途阅读 → 显式取消 → 断开/重连/Home 恢复”。运行中断连与 Home 后再取消仍由 IOS-04 原有场景覆盖。两个历史场景的 next draft 都必须保持，分页场景另断言键盘可继续追加文字。

`--preview-history-evidence` 仅供上述显式 UI 夹具，在连接页提供当前页 JSON 和历史 lease；JSON 从实际接纳的页编码，排除签名 cursor。原生测试逐项核对页面文字与该页，附件再交给 SQLite 校验器。导出后执行：

```sh
python3 -B clients/ios/scripts/history_test_support.py \
  --audit /ABS/FORMAL_IOS_OUTPUT/history-runtime/audit.json \
  --seeds /ABS/FORMAL_IOS_OUTPUT/history-runtime/seeds.json \
  --receipts /ABS/EXPORTED/history-native-paging.json /ABS/EXPORTED/history-native-active.json \
  --output /ABS/EXPORTED/history-native-joined.json
```

请用实际路径替换占位符。核对包含完整初始遍历无漏重、固定 as_of、返回页一致、旧页保持、显式最新、两项原 operation/turn/generation、真实状态查询、恢复 lease 递增、SQLite 终态/内容摘要与每项只提交一次。CLI 退出 0 及输出必须随本轮 Mac 回执登记。

## Mac 界面专项与验收记录

- [ ] 同一正式构建检查历史页深浅色、最大辅助功能字号、横屏、系统减少动态；标题、提示、分页、记录和错误状态均可读、可达。
- [ ] 旧页阅读时新提交、取消或核对水位只改提示，不替换页面、不移动阅读位置。显式回到最新定位页末，同页重复点击也有效。
- [ ] 对话在途时阅读/翻页不取消生成；回对话后原 operation/turn、临时前缀、下一份草稿保持，原停止仍可完成。
- [ ] 断开、重连、Home 返回后保留已见页及草稿，成功历史响应 lease 递增；返回输入框可继续追加文字，布局与焦点无异常跳动。
- [ ] 记录原生辅助功能标签、顺序、可达性；VoiceOver 实听和真机仅按实际执行情况记录。共享 Renderer 未变，IOS-02 全套真实素材专项不由本轮结果推导。
- [ ] 保留所有失败日志及 XCResult。正式证据绑定最终完整 SHA 和 tree，推送 tip 必须相同，所有修复 DCO 签署。
- [ ] 清理本轮桥、Host/Core、探针、临时连接配置和合成资料，恢复 Simulator 原设置与启动状态，不擦除已有设备。记录清理核验结果。

正式配对、信任/撤销、Keychain/TLS、离线持久化与产品同步仍依既有 OD-023/026/028/029 等 Proposed 决策推进，不由 IOS-05 的 loopback 历史实验推定完成。GitHub Actions 继续关闭。Mac 验收记录齐备后，本地 Codex 核对受测提交和文件树，按授权整合。
