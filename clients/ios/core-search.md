# IOS-06 · 当前会话关键词搜索与原文预览

[Issue #195](https://github.com/lgw2023/U-AETHERIA/issues/195) 在已经验收的 [Core 会话](core-session.md)与 [Core 历史](core-history.md)上增加独立“搜索”页。**已通过 Mac 正式验收并合并**：受测 `56a740dd3c7684404fc09111a1457d5a8e685269`，tree `103094ffcdba55a4411bb83279260894b75f9f9d`；合并 `55cdfd50005128a2507678a04368a2029ca97f1c`，实际树 `afd43765861cea88ac30649cbd4d2f97c3706775`，iOS 子树与受测一致。[完整回执](https://github.com/lgw2023/U-AETHERIA/pull/198#issuecomment-7284214524)记录四组/十一阶段全通过、Swift 156/156、UI 20/20、八附件对账及同构建十组专项。首次原文返回位移已由固定共享导航栏高度修复。

入口仍为 Debug Simulator 显式启用的 `--preview-core-session`。使用临时 IPv4 loopback 桥、专属合成 profile 和 `mock` adapter，实际 Host/Core 与 SQLite 提供权威记录。复用已合入 A19 的 `conversation_search` / `conversation_locate`，范围始终是当前握手确认的 owner、character、conversation。本包不修改 Core、迁移、共享 Renderer 或公共 API/Event。

## 阅读路径

| 操作 | 行为 |
|---|---|
| 输入关键词、选择发言人 | 输入独立于聊天草稿；编辑退役旧读取、清除旧结果和凭证，不自动发送查询 |
| 搜索 / 重新搜索 | 显式建立新搜索快照，返回最多 20 条倒序命中 |
| 继续查找 | 原样回传签名 cursor，替换当前结果页；不累积无界列表 |
| 空批但有 cursor | 显示仍可继续，允许用户查询较早候选；不当作整个会话无结果，不自动追扫 |
| 打开原文 | 按结果的完整 signed target 定位真实消息，核对 seq、message ID、operation、turn |
| 更早前文 / 较新后文 | 携带同一原 target 和对应 history cursor，继续读取原搜索截止水位内的上下文 |
| 核对原文 | 显式重新定位原 target；同一消息仍可重新滚到命中位置 |
| 返回搜索结果 | 不发请求；保留查询、筛选、结果页、选中项和实际滚动位置 |
| 新增消息 / 回合终态 | 当前结果及原文继续固定；显式重新搜索才纳入后来的消息 |
| 断开 / 进入后台 | 退役本客户端请求，保留同 scope 已见内容，禁用读取 |
| 重新连接 / 返回前台 | 保留页与查询，不自动重放搜索；用户显式继续或核对原文 |
| 无效 cursor | 保留已见内容，禁用旧凭证，要求重新搜索 |
| scope / generation / identity 失效 | 清除旧页和凭证，旧响应不能覆盖新状态 |

搜索和原文使用一个独立 task 与 lease；它不持有 operation 客户端或普通历史客户端。浏览不会发送消息、取消生成、改写下一份草稿或替换普通历史页。App 最多保留普通历史一页、搜索结果一页、定位原文一页，每页至多 20 条、120 KiB Core JSON，HTTP 整体响应上限 128 KiB。

结果列表在打开原文期间继续挂载但不接收触摸、不进入辅助功能读序，返回不重建 ScrollView。定位原文页只在成功的显式定位/翻页响应后移动位置。命中正文使用字面查找加粗并加下划线；最多标记前 64 处，完整正文保持，省略说明不参与关键词高亮。

## 私有 HTTP 契约

共同请求 scope 为 `bridge_id`、`core_generation`、`character_id`、`conversation_id`。owner 由桥注入。仍执行 Bearer、Host/Origin、严格 JSON 字段、32 KiB 请求、128 KiB 响应及调用前后 generation 校验；当前 generation 必须具有 `history_search == 1`。

| 路由 | scope 之外的字段 | 成功 envelope 之外的字段 |
|---|---|---|
| `POST /ios04/history-search` | `query`、`speaker`、nullable `cursor` | Core 规范化后的 `query`、`speaker`、原始 `search` |
| `POST /ios04/history-locate` | 原始 `target`、nullable history `cursor` | `location`：原始 `page`、`state`、`character_state` |

共同成功 envelope 保留 `protocol: 1`、bridge/generation 和 owner/character/conversation。两个请求都不接收 operation 字段，不允许省略 conversation 扩大搜索范围。

### 查询和继续游标

查询按 Python `strip()` 的 Unicode 空白集合去除首尾空白，随后为 1–128 个 Unicode 码点。内部空格、大小写和 UTF-8 字节保持；预组字形 `é` 与分解字形 `é` 不等价。Swift 用明确空白集合与 UTF-8 比较，不依赖 `String ==` 的规范等价判断。speaker 为 `all`、`user`、`assistant`。

Core 每批至多扫描 128 个候选、读取正文 256 KiB，结果至多 20 条/120 KiB。`search` 字段是 `items`、`next_cursor`、`as_of`、`scanned`、`scanned_bytes`。结果按 seq 递减，项保留消息、操作、回合、会话、kind、nullable occurred_at/title、会话 number/state/lifecycle、summary 和 target。

搜索 cursor 为 `literal-v1`、`order=seq_desc`，绑定 scope、permission/lifecycle、speaker、规范化查询 SHA-256、as_of、upper、offset 和 signature。长消息扫描允许 upper 不变而 offset 增加；客户端拒绝原样返回的无进展 cursor。原始 JSON 语义字段保留并回传，不重签或另造页码。

搜索 as_of 是可搜索消息的高水位，不等同包含 terminal 的普通历史水位。因此本页不套用普通历史的“有新消息”轮询，不因尾部 terminal 误报新搜索结果。

### 原文 target 与 history cursor

`locate-v1` target 绑定 scope、permission/lifecycle、seq、message_id、operation、turn_id、query、as_of 和 signature。首次 locate 必须在返回页中找到同一目标，且满足 `target.seq <= page.as_of <= target.as_of`。后续前后文沿 A18 cursor 读取，同时继续传回原 target；每次都由 Core 重新核验目标身份与授权。

普通 history 最新页仍要求无 newer cursor 且页末等于 as_of。居中 locate 页独立验证，可同时有 older/newer；不放宽原 IOS-05 的 latest 断言。定位后翻页不要求每页都含目标，但必须保持相同授权与快照。

## 实现位置

| 文件区域 | 职责 |
|---|---|
| `App/CoreSearchView.swift`、`CoreSessionStore.swift` | 查询输入、筛选、挂载结果页、原文/返回位置、显式诊断 |
| `Packages/AetheriaPreview/Sources/AetheriaPreview/CoreHistorySearch*.swift` | 严格 DTO、有界 URLSession、独立读取及 lease |
| `core_bridge/bridge.py` 和搜索测试 | 两条只读映射、签名对象透传、真实 SQLite 读取审计 |
| `Packages/AetheriaPreview/Executables/CoreHistorySearchProbe/` | 真正 Swift 网络、快照、空批继续、定位及操作隔离 |
| `scripts/search_test_support.py`、`search_network_checks.py` | 70 seed 专用夹具、独立 SQLite oracle、Swift/原生证据核对 |
| `UITests/PreviewSmokeTests.swift` | 两项原生搜索场景及八份总附件中的新增两份 |

## IOS-06 正式门禁与后续回归

以下十一阶段/二十项 UI 为 IOS-06 的历史验收范围。当前完整入口还包括 IOS-07 的 conversation-network 和两项会话 UI，当前门禁以 [Core 会话选择说明](core-conversations.md)为准。

在 Mac 当前登录用户、已有 iPhone Simulator 上，对同一最终干净提交串行运行：

```sh
REDOCLY_TELEMETRY=off python3 scripts/local_checks.py --output-parent ../u-aetheria-evidence
python3 -B clients/ios/scripts/validate.py --output-parent ../u-aetheria-evidence --simulator-id EXISTING_UDID
```

将 UDID 和证据目录替换为本机实际值。不得把证据写入 checkout。入口顺序为：`dialogue-contracts`、`core-bridge`、`renderer-python`、`renderer-node`、`renderer-browser`、`swift-package`、`core-network`、`history-network`、`search-network`、`simulator-build`、`simulator-ui-tests`，共十一阶段。

仓库四组和十一阶段都必须退出 0、零跳过；两份摘要均 `clean_commit=true`，前后完整 SHA 一致。Swift Package 保留原 130 项并增加搜索测试，原生 UI 保留原 18 项并增加 2 项，共 20 项。缺少 Swift/Xcode、真实浏览器或私有 Unix socket 权限时如实记 failed/blocked，不计通过，不调低门禁。

单阶段调试可用 `python3 -B clients/ios/scripts/search_network_checks.py --output /ABS/EVIDENCE/search-network`，不能替代完整入口。任何修复都须 DCO 签署，在新提交上重新完成两套正式入口。

## 独立夹具与证据

| UI 夹具 | 最终操作预期 | 审计目录 |
|---|---|---|
| IOS-04 正常桥 | 3 个，恰好一次接纳/operation | `core-runtime/` |
| IOS-04 丢回应桥 | 1 个，恢复原操作，恰好一次接纳 | `core-runtime/` |
| IOS-05 历史桥 | 23 seed + 1 completed + 1 cancelled = 25 | `history-runtime/` |
| IOS-06 搜索桥 | 70 completed seed + 1 completed + 1 cancelled = 72 | `search-runtime/` |

70 seed 通过真实 HTTP submit 提交并等到完成，产生 140 条可搜索消息。每个 user 正文含 `ios06` 和合成 Unicode 字面样本，只有最老 seed 含 `ios06 oldest`；因此搜索后者的第一批消耗 128 个较新候选而没有命中，仍有继续游标。最终搜索桥应为 71 completed、1 cancelled，215 条历史（含 72 条 terminal），具体身份与内容逐项从账本核对。

网络阶段使用另一套独立搜索 Host/Core。搜索审计记录 scope、generation、查询 hash、speaker、扫描预算、搜索位置、结果身份和摘要 hash；定位审计记录同一原 target 的安全身份和页内记录/content hash。签名、完整 cursor、token 和连接配置不进入公开附件。私有合成正文在退出前用于独立计算 SQLite 字面匹配 oracle，公开 oracle 只保留 hash 和期望身份。

证据链分别核验：原生/Swift 所见摘要与桥实际返回摘要一致；结果完整身份存在于本阶段 SQLite；完整遍历与同 as_of 的独立 UTF-8 字面查询无漏重、顺序一致；定位原文的逐字段与内容 hash 同 SQLite。摘要是片段，不与完整正文 hash 直接比较。

### 正式 XCResult 附件

保留原四份 Core 和两份历史附件，再从同一正式 `ui-tests.xcresult` 导出：

- `search-native-paging`：`ios06/user` 全部批次、assistant 筛选、靠后结果→原文前后翻页→返回；核对查询/结果/选中项与实际 frame，返回零新增请求。一次新 completed 后旧搜索与原文不变，重新搜索才纳入新消息；草稿可继续追加。
- `search-native-active`：`ios06 oldest/all` 空批继续找到目标；在途 hold 期间核对原文后仍能停止原 operation。取消后断开、重连、Home 返回保留查询/页/草稿，恢复不自动读取，显式核对原文产生递增 lease。

App 仅在 `--preview-search-evidence` 下提供实际已接纳 DTO 的安全 JSON。UITests 同时核对原生可见文字并附 JSON，不能用网络探针的数据库替代 UI 自己的数据库。导出后执行：

```sh
python3 -B clients/ios/scripts/search_test_support.py \
  --audit /ABS/FORMAL_IOS_OUTPUT/search-runtime/audit.json \
  --seeds /ABS/FORMAL_IOS_OUTPUT/search-runtime/seeds.json \
  --oracle /ABS/FORMAL_IOS_OUTPUT/search-runtime/search-oracle.json \
  --receipts /ABS/EXPORTED/search-native-paging.json /ABS/EXPORTED/search-native-active.json \
  --output /ABS/EXPORTED/search-native-joined.json
```

路径使用本轮真实目录。CLI 退出 0 与结果随 Mac 回执登记，另按 IOS-04/05 既有说明核对原六份附件。

## Mac 界面专项与交回

- [ ] 使用同一正式 App 构建检查深浅色、最大辅助功能字号、横屏、键盘和系统减少动态，搜索/筛选/继续/返回/原文前后按钮均可读可达。
- [ ] 靠后结果打开原文并翻页，返回后同一条记录坐标保持；再次打开同一命中仍能定位；结果返回不新增请求。
- [ ] 空批可继续，真实 Unicode 与组合字形遵守字面规则，省略正文只显示省略说明。
- [ ] 新消息、在途核对、取消、断开及 Home 恢复保持查询、阅读页和下一份草稿；原操作只提交一次，键盘恢复后可继续追加。
- [ ] 保留 IOS-05 旧页新消息坐标、连续两次回到最新、原输入焦点与按钮对比度回归，记录辅助功能标签、读序和可达性。
- [ ] 实际 VoiceOver 实听、真机和 IOS-02 完整真实素材仅按实际执行记录；本包共享 Renderer 无改动。
- [ ] 保留失败日志/XCResult，修复 DCO 签署，最终受测 SHA/tree 与推送 tip 一致，回执写入 PR 并回读核对。
- [ ] 清理本轮桥、Host/Core、探针、临时配置、合成资料；恢复 Simulator 原设置及原启动状态，不擦除已有设备。

IOS-06 的 PR #198 已合并，Issue #195 已 Completed；GitHub Actions 保持关闭。后续切片仍在其最终提交上收齐正式回执后核树整合。生产配对、信任/撤销、Keychain/TLS、持久缓存和公共历史/同步契约继续由既有 OD-021/022/026/028/029 跟踪；并行 A20 上下文重置不纳入这个切片。
