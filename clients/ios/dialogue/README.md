# IOS-03 · 本地对话流、中断与状态核对

本切片对应 [Issue #171](https://github.com/lgw2023/U-AETHERIA/issues/171)，已通过 [PR #174](https://github.com/lgw2023/U-AETHERIA/pull/174) 合并，建立在 IOS-01 四页 Mock 和 IOS-02 前台 Renderer 上。默认“发送到 Mock”逐段显示合成回复，并核对本地 Mock 的完整结果后加入消息记录。所有输入、回合和草稿仅存在于当前 App 进程。后续 [IOS-04 Core 会话](../core-session.md) 使用独立入口接入实际 Host/Core，不替换本文的本地 Mock 行为。

真实 Mac 配对、REST/WS 连接、Provider 和工具执行均未接入。本包没有新增公共路由或修改 Core、SQLite、OpenAPI、Event Registry。

## 体验与结果

开始 Mock，进入对话页，输入合成草稿后显式发送。发送计数只增加一次，用户消息立即出现；固定合成回复分为四段，通常约两秒后完成核对。

| 操作或回执 | 当前行为 |
|---|---|
| 受理 | 显示 Mock 已受理，可以编辑下一份草稿；完整回复尚未加入记录 |
| 分段回复 | 临时正文明确标为未核对；按当前回合、callback lease 和消息序号接收 |
| 流结束提示 | 转入核对；提示本身不提交正文 |
| 完整结果 | 从独立 Mock 账本读取原回合结果，以稳定消息 ID 加入一条完整合成回复 |
| 停止生成 | 立即退役旧流，再记录独立的停止 Operation；最终是否中断仍由原回合核对确认 |
| 核对状态 | 只核对当前已提交回合；未知状态保留原提交身份，不能借此创建新提交 |
| 切换页面 | 保留当前回合，不重复提交 |
| 离线或后台 | 停止本地投递并退役回调；本地恢复场景让已受理 Mock 作业在其独立账本完成，返回后只核对该作业 |
| 清理、撤销、重置 | 先退役状态回调，再取消任务和清除 Mock 作业；晚到回调不能恢复旧正文 |
| 编辑新草稿 | 流片段、完成核对都不主动滚动或重新聚焦输入框；下一次发送仍需显式操作 |

正常用户只看到状态、临时正文、停止和核对操作。原生控件支持自适应字号，辅助字号下操作纵向排列，功能不依赖动画。后续片段不逐段触发 VoiceOver 播报，提交、核对结果等离散状态保留原生播报。

这份 Mock 账本可以按本地 request 身份找回受理结果。它不表示公共 API 已存在“request_id 查 turn”路由；真实受理回执丢失后的恢复接口仍需按公共契约验证。

## 实现分工

| 位置 | 职责 |
|---|---|
| `DialoguePreviewSession.swift` | 纯 Foundation 值类型；提交身份、回调 lease、片段去重、取消、核对与退役 |
| `PreviewSession.swift` | 一份草稿与消息缓存；新增只接收用户提交、投影已核对回复的方法，原同步 `sendDraft()` 回归入口保留 |
| `App/DialoguePreviewDriver.swift` | 独立内存 Mock 账本、四段脚本及可取消 Task；不从客户端临时正文构造权威结果 |
| `App/PreviewStore.swift` | 原子接收显式发送，协调连接、scene、清理及已核对消息投影 |
| `App/ChatView.swift` | 原生进度、临时正文、停止与核对；只有显式发送调整输入位置和焦点 |
| `DialoguePreviewContracts.swift` | 当前 REST 草案与 Proposed 流候选 DTO，供本地兼容测试使用 |
| `Tests/AetheriaPreviewTests/Fixtures/dialogue-contracts.json` | Swift/Python 共用的 61 组正负向样例 |
| `dialogue/tests/test_dialogue_contracts.py` | 从仓库 canonical OpenAPI 与 Event Schema/Registry 读取约束并验证样例 |

提交 request_id、幂等身份、预期权威 generation 与本地 callback lease 分开。断线、取消、查询更新或清理会退役 lease；重置周边预览时仍保持其计数单调，避免回执编号重新从 1 开始后接受旧回调。

同一消息的相同序号、相同内容不会重复拼接；缺序、同序不同内容、消息身份变化或缓存越界会退役流并进入核对。一次查询的迟到结果也不能覆盖后续查询。

临时正文上限为 16,000 个完整 Unicode 字符、65,536 UTF-8 字节和 1,024 个片段，核对消息与工具状态分别最多 32 项。这些是本地实验的内存限制，不是公共传输协议上限。草稿继续使用 4,000 个完整 Unicode 字符限制。

## 当前契约的边界

约束来源为 [OpenAPI](../../../docs/api/openapi.yaml)、[WebSocket 草案](../../../docs/api/websocket.md)、[客户端重试规则](../../../docs/frontend/api-client.md)及 Event Schema/Registry。

- 提交响应的 accepted/queued 只表示受理。取消 body 的 request_id 禁止出现，身份由请求 header 传递。
- 取消返回独立 Operation；其六种已定义状态与回合、工具状态分别处理。工具已完成的事实不会因取消改写为已回滚。
- `turn.completed` 是流提示；`dialogue.message.committed` 的事件 payload 只可能提供内容引用，不直接包含正文。
- GET turn 的 status 保持开放字符串，未知值进入待核对。
- Python 用当前 canonical schema 检查完整结构及 date-time 格式；Swift DTO 检查其类型与局部字段约束，并读取同一组 JSON。DTO 不是生产网络层的完整 Schema 验证器。
- OD-023 的 WS Schema/重放和 OD-026 的离线命令资格仍为未决。本地序号从 1 开始等策略只属于 Mock 候选；公共定义不因本包合并而冻结。

## 自动检查

在项目已有 Python 虚拟环境执行一次依赖安装：

```sh
python3 -m pip install -r clients/ios/scripts/requirements-checks.txt
```

开发时可以单独运行：

```sh
python3 -B -m unittest discover -s clients/ios/dialogue/tests -v
swift test --package-path clients/ios/Packages/AetheriaPreview \
  --scratch-path ../u-aetheria-ios-package-build
```

正式验收必须在同一干净最终提交运行两条入口：

```sh
REDOCLY_TELEMETRY=off python3 scripts/local_checks.py \
  --output-parent ../u-aetheria-evidence
python3 -B clients/ios/scripts/validate.py \
  --output-parent ../u-aetheria-evidence
```

IOS-03 验收时的 iOS 入口包含七阶段。当前入口已因 IOS-04 增加 `core-bridge`、`core-network`，按 [客户端自动检查](../README.md#自动检查)执行九阶段。原 Renderer 的正常/失败桥和 Base64 Runner 注入继续自动管理；本文的本地对话测试本身不需要 Core 桥，完整入口同时运行独立 Core 实验。

正式 summary 记录 head、前后工作树、平台、实际命令和退出码；缺失依赖或运行平台不能记作通过。保留每轮失败记录，源码改变后重新验收最终 SHA。

## 确定性的原生 UI 夹具

仅 Debug 显式传入 `--preview-dialogue-manual` 时，对话页出现“推进一次合成事件”“注入迟到片段”和状态诊断。这些控件调用正常驱动与状态机，不直接改写显示状态。

1. 显式发送后观察 accepted，用户消息一条、提交计数为 1。
2. 四次推进逐段显示原脚本；再推进一次收到完成提示，此时仍为 reconciling，完整回复尚未入缓存。
3. 点“核对状态”后 completed，完整回复只出现一次。
4. 另一场景在第一段后停止：先看到 cancelRequested 和独立 Operation 受理；注入真正已退役 token 的片段应无效，核对后才 interrupted。
5. 在途时离线/后台、清理/撤销/重置，分别验证原提交恢复与旧回调拒绝。重置后回执序号重用也不能绕过单调 lease。

Release 不启用这些测试控件。正常模式会自动定时投递并核对，原有 UI 回归继续使用默认路径。新增 UI 用条件等待和手动事件推进，不依赖固定睡眠猜测界面时序。

## Mac 验收

在已安装的 Xcode、Runtime 和已有 iPhone Simulator 上，复用本机项目 Python 环境。证据置于仓库外；记录完整 SHA、工作树前后状态、平台、各阶段真实退出码、summary SHA-256 和截图路径。

- 正常模式实际逐段显示至核对完成，最终回复与固定脚本文字一致，只新增一条用户消息和一条合成回复。
- 分段期间编辑下一份草稿，检查片段及最终结果都不丢字、不抢输入焦点、不强制滚动；完成后新草稿仍未发送。
- 分段期间停止，确认旧片段退役；受理与最终中断分别显示。Unknown 只核对原操作，不重发。
- 在途切页、模拟离线/重连及 Home 返回：记录原回合核对结果，提交数不变，草稿保留。
- 在途清缓存、撤销、重置；页面不恢复旧片段，显式重开后可再次发送。
- 浅色、深色、最大辅助字号及横屏下状态、说明、停止/核对操作可读、可滚动到可视区并点按；实际系统减少动态下可完成同样流程。
- 核对原生 AX 标签、顺序及新操作可达。实际 VoiceOver 实听单列，不把 Simulator 结构检查计作真机实听。

原 IOS-01/02 自动回归仍须全部执行。IOS-02 已有真实资源专项不作为 IOS-03 日常重测前置；如本轮修改涉及其代码路径，再按实际影响补测。本包不需要真机安装、真实配对或重做完整 IOS-01 真机旁白。

## 结果登记

最终受测提交为 `81126990188159337054bad7bd4c20a1b5a606c9`，同一干净提交上的仓库四组及当时的 iOS 七阶段均退出 0、零跳过，83 项 Swift Package 和 12 项原生 UI 测试全部通过。实际分段回复、停止与核对、草稿及键盘焦点、切页/Home 恢复、清理后迟到回调、深浅色、最大字号、横屏和系统减少动态专项通过。实际 VoiceOver 实听未执行，IOS-02 真实素材专项未重跑。

[Mac 验收回执](https://github.com/lgw2023/U-AETHERIA/pull/174#issuecomment-7272942889)保留失败轮次、最终正式结果与清理记录。PR #174 已合并，合并提交为 `487bd147f9fbde95d5f96f2b48f7908bac0467d0`。上述结论属于 IOS-03；IOS-04 必须按自己的最终干净提交重新验收。
