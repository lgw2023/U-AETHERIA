# IOS-07 · 同角色已有会话选择与草稿隔离

[Issue #202](https://github.com/lgw2023/U-AETHERIA/issues/202) 承接已验收合并的 [IOS-06](core-search.md)，为 Core 模式增加同角色已有 active 会话目录与显式选择。本包已通过原 Mac 正式验收及 A20 组合补验，[PR #203](https://github.com/lgw2023/U-AETHERIA/pull/203) 已合并、Issue #202 Completed。组合受测 `2b5b2207922a87405c1e7d26fc8b014bc856d8a1`，实际 merge `07cbabdebc08585e6e87fb437d890dbffab7ac0f`。详见 [组合回执](https://github.com/lgw2023/U-AETHERIA/pull/203#issuecomment-7303985440)。下述十二阶段为本包历史验收口径；IOS-08 候选见 [会话管理](core-management.md)。

实施基线为 `159155ccceb2a3211c3fd32a0926ea7f38d510eb`，tree `826281e6fcd90001508d40dab6fbb8e20afc6f36`。只修改 iOS 和相关文档，复用主线 A15 的 `conversation_manage_list/get`，不依赖未合入 A20 的上下文重置。

## 用户路径

仅 Debug Simulator 同时显式使用 `--preview-core-session --preview-core-conversations` 时显示第五个“会话”页。默认四页 Mock 与 IOS-04/05/06 单会话夹具保持各自既有行为。

| 操作 | 实际行为 |
|---|---|
| 打开会话页 | 读取当前 owner/character 的 active 会话，每页最多 16 项 |
| 刷新、下一页 | 用户显式读取；只保留一页目录，不轮询、不自动扫全目录 |
| 相同标题 | 显示实际标题、编号及稳定 ID；选择依据 ID |
| 在此会话聊天 | 独立候选握手重新核对目标，成功后才切换发送、历史和搜索 scope |
| 选择失败或进入后台 | 退休候选响应，原会话、原草稿与原阅读页保持 |
| 当前会话重选 | 不重建客户端、不分配 operation、不改变草稿 |
| 未决或 Unknown 回合 | 可以浏览目录，切换按钮不可用；先停止并核对原回合，终态后可切换 |
| 切换成功 | 退休旧客户端及读取 lease，清旧历史/搜索/原文页和凭证，恢复目标会话的未发送草稿 |
| 重连 | 使用当前已确认的目标握手；沿原 operation 核对，不回到桥默认会话 |
| Home 返回 | 退休旧响应；未决原回合按既有规则核对，目录不自动刷新，草稿不自动发送 |

本包保留一个 operation 工作区。停止受理不等于终态已核对；提交回应丢失、Unknown、reconciling、accepted、streaming 等阶段均不允许丢弃工作区来切换。切换本身没有 submit、cancel、会话写入或模型请求。

### 草稿、页与身份的上界

当前草稿另存于 Store；值类型 vault 最多保存八份离开会话的非空草稿，每份不超过 4,000 Unicode 码点。交换先取出目标草稿，再放入原草稿；达到容量仍可回到已有草稿。超限时保留原 vault 和当前输入，显示具体原因，不静默驱逐文字。选择成功才采用预备交换，失败不产生任何草稿变化。

草稿 key 是 bridge、owner、character、conversation，不含 Core generation。同 authority 的 Core 重启或权限更新不删除用户未发送文字；权限/状态失效会阻止选择、退休候选和读取。真正更换 bridge、owner 或 character 时清除跨 authority 的草稿。

阅读内容总量仍为当前会话普通历史一页、搜索结果一页、定位原文一页，另加目录一页；不为每个会话保存历史缓存。原 IOS-05/06 的快照、target、cursor 和返回位置语义保持在各自完整 scope 内。

## 私有传输

仍使用 owned 临时合成 profile、既有 `mock` adapter、实际 Host/Core、IPv4 loopback、Bearer 和严格 Host/Origin/JSON/字节预算。owner 由桥注入。默认 `CoreBridge` 只接受原固定会话；仅独立 `multi_conversation=True` 夹具接受其 owned 角色下的目标。

| 路由 | 请求 | 成功回复 |
|---|---|---|
| `POST /ios07/conversations` | `bridge_id/core_generation/character_id/conversation_id/cursor` | 原 scope envelope + `conversations`：Core 原 `parent/items/next_cursor` |
| `POST /ios07/session` | `bridge_id/character_id/conversation_id` | 原标准 session envelope + `display_name` |
| `GET /ios04/session` | 无请求正文 | 继续返回桥默认会话，仅初始连接使用 |

显式 session 是允许更新 Core generation 的独立握手，随后使用的 transport 固定目标身份。普通 `CorePreviewClient.connect()` 的 `sameAuthority` 检查保持；不能借重新连接静默改会话。

每次请求将自己的不可变 scope 显式传入 operation、history、search、locate 处理函数，桥不保存客户端当前选择，也不临时修改全局 `_scope`。旧请求无法被改释为新会话请求。错角色、错 owner cursor、归档目标、旧 generation、非法字段和不支持会话管理的 Core 都按实际错误拒绝。

### A15 目录 cursor

目录固定 `filter_state=active`、`start_at=None`。cursor 精确包含 `owner_id/character_id/permission_version/filter_state/after`，按原 Core 字段保留回传，parent permission 变化使旧 cursor 失效。目录按 conversation ID 升序，每页最多 16 项，客户端核对顺序、唯一 ID/number、非前进 cursor、nullable title 和元数据版本。

这是可刷新的当前目录，不是固定历史快照。不能使用 A18/A19 签名 cursor 校验器替代，也不能把一轮遍历描述为并发写入下的冻结快照。

## 实现与原生证据

| 位置 | 职责 |
|---|---|
| `CoreConversationsContracts/Transport/Client.swift` | 严格 DTO、有界真实 URLSession、一页目录和独立 lease |
| `CoreConversationDrafts.swift` | 有界草稿交换；失败保持原值 |
| `App/CoreSessionStore.swift` | 候选握手、成功后原子替换、操作/读取退役与草稿接纳 |
| `App/CoreConversationsView.swift` | 原生目录、当前绑定、同名区分和显式选择 |
| `core_bridge/bridge.py` | 多会话独立夹具、每请求 scope、SQLite 对账 |
| `Executables/CoreConversationsProbe/` | 实际 Swift TCP、分页、目标握手、A/B 操作与恢复 |
| `scripts/conversation_test_support.py` | 真实 Core 播种、独立只读 SQLite oracle、网络/原生证据核对 |
| `scripts/conversation_network_checks.py` | 独立网络阶段、所属进程清理与退出结果 |

两套新桥各创建 18 个 active 同角色会话，包含同名、无标题和空会话；另有归档会话及另一角色同名会话用于排除验证。所有资料通过 Core 命令创建，A/B 各经真实 HTTP submit 完成一个种子回合。SQLite 只用于独立 oracle/audit，不直接插入种子行。

| 正式 UI 桥 | 最终 operation 预期 |
|---|---|
| 原 normal / drop / history / search | 继续为 `3 / 1 / 25 / 72` |
| `conversation-runtime/normal` | 两 seed + A/B 两个原生 completed = `4` |
| `conversation-runtime/dropped-response` | 两 seed + 一个原生 hold→cancelled = `3` |

新 dropped 桥在种子完成后才 arm 下一次 submit 丢回应；随后恢复/停止必须保留原 operation。每个 operation 恰好一次接纳。目录和握手的读取、A/B 的 operation/turn/history/搜索结果均按各自 SQLite scope 对账。

App 在 `--preview-conversations-evidence` 下输出实际已接纳的目录 DTO、绑定身份与 binding lease。UITests 还核对可见标题、草稿值、禁用按钮、读取清空和原操作身份，生成两份附件：

- `conversation-native-selection`：完整 16/2 目录遍历、同 ID 不换绑定、A→B→A→B 草稿与发送归属、旧阅读页清理、A/B 实际历史和搜索、A 命中原文、B 重连和 Home 返回保持目标与原 operation，并记录递增的核对 lease。
- `conversation-native-active`：丢回应 Unknown 与 hold 时阻止切换、按原 operation 核对并取消；随后断开/重连及 Home 后显式核对同一终态，草稿保留并继续追加，终态后可选择 B 再返回 A。

在途 hold 的检查须在 Core 已有 45 秒期限内完成；本例提前加载目录，完成短测后及时取消。IOS-04 原生场景继续覆盖在途跨断开/Home 的既有行为。

## Mac 正式门禁

在当前登录用户、项目 Python 3.12、已有 iPhone Simulator 上，于同一最终干净提交串行执行：

```sh
REDOCLY_TELEMETRY=off python3 scripts/local_checks.py --output-parent /ABS/EVIDENCE/verified
python3 -B clients/ios/scripts/validate.py \
  --output-parent /ABS/EVIDENCE/verified --simulator-id EXISTING_UDID
```

替换实际路径和 UDID，证据必须在 checkout 外。两入口及所有必需组/阶段退出 0、零跳过、前后 SHA 一致，两份 `clean_commit=true`。任何修复 DCO 签署并推送后，在新最终提交完整重跑，保留之前的失败日志/XCResult。

完整 iOS 顺序为：dialogue-contracts、core-bridge、renderer-python、renderer-node、renderer-browser、swift-package、core-network、history-network、search-network、**conversation-network**、simulator-build、simulator-ui-tests，共十二阶段。当前源码含 183 个 Swift 测试方法、22 个原生 UI 方法；这些数量必须由 Mac 实际运行结果确认，不能把源码计数当作通过。

单独排查新网络阶段可执行：

```sh
python3 -B clients/ios/scripts/conversation_network_checks.py --output /ABS/EVIDENCE/conversation-network
```

### 同一次正式 XCResult 的十份附件

从正式 `ui-tests.xcresult` 导出原四 Core、两 history、两 search 和新两 conversation 附件。原八份按 [Core 会话](core-session.md)、[Core 历史](core-history.md)、[Core 搜索](core-search.md) 既有入口对账。新两份使用：

```sh
python3 -B clients/ios/scripts/conversation_test_support.py extract-native \
  --export-directory /ABS/EXPORTED_XCRESULT_ATTACHMENTS \
  --output-directory /ABS/EVIDENCE/native-receipts
python3 -B clients/ios/scripts/conversation_test_support.py verify-native \
  --runtime /ABS/FORMAL_IOS_OUTPUT/conversation-runtime \
  --receipts /ABS/EVIDENCE/native-receipts/conversation-native-selection.json \
             /ABS/EVIDENCE/native-receipts/conversation-native-active.json \
  --output /ABS/EVIDENCE/native-receipts/conversation-native-joined.json
```

extract 只复制真实导出附件的原始字节，拒绝缺项或重复项。verify 必须使用 **UI 阶段自己的** normal/drop 两套 SQLite/audit/oracle；网络探针资料不能替代。保留所有 CLI 退出码、joined 结果、摘要 SHA-256、附件来源和 App 构建哈希。

## 同构建界面专项与验收记录

- 深浅色、最大辅助功能字号、横屏、键盘与减少动态；同名会话能区分，当前绑定明确，刷新/下一页/选择按钮可达且可读。
- A/B 草稿恢复后可继续在原输入框追加；无自动发送。记录非空草稿容量提示、失败/离线保持、未决操作禁用切换及恢复后的当前会话。
- 原生辅助功能标签、读序与可达性；切换后读序不保留旧历史/搜索。VoiceOver 实听按实际执行记录。
- 保留 IOS-05 旧页新消息坐标、连续两次回到最新、IOS-06 首次返回结果/再次打开命中、返回零新增请求及输入焦点回归。
- 新专项使用正式 App 构建，回读可执行文件/Debug dylib/Info.plist 哈希；若 Runner 需要重装，仍保持 App 构建相同并保留失败记录。
- 只清理本轮所属桥、Host/Core、探针、临时配置与合成资料；恢复 Simulator 原设置和原启动状态，不擦除已有设备。真机和 IOS-02 全套真实素材专项按实际范围记录。

本地 Codex 在 PR 登记 Mac 验收摘要及证据索引，核对最终提交 SHA、文件树与 PR head。按 #202 的验收要求，正式验收完成前保留 Draft 和开放的 Issue，验收与审查通过后按授权合并。GitHub Actions 保持关闭。

会话创建/改名/归档/恢复、跨角色选择、上下文重置、回合 Memory/Persona 依据、配对/生产同步/离线持久缓存不在本包交付中。
