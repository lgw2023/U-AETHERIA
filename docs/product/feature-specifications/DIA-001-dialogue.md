# DIA-001 对话与回合

- Status: Committed
- Priority: P0
- Platforms: macOS / iOS
- ADR: 0009, 0021, 0022

## 目标
提供连续、可打断、可恢复的自由对话。角色不依赖固定剧情树。

## 主流程
客户端创建请求追踪 ID 和 Idempotency-Key；Core 校验 owner/character/device/permission；持久化用户消息与 turn；DSH 执行生成；Core 通过 WebSocket 推送 delta/tool status。Core 提交最终消息后记录注册事件 `dialogue.message.committed`；WebSocket 草案的 `turn.completed` 是流状态消息，不能当成已注册的同名领域事件。

## 状态
Created → Accepted → Streaming → Completed/Interrupted/Failed/Unknown。工具状态独立于文本生成状态。

## UI
Composer、StreamingText、ToolProgress、Interrupt、Retry/Status query。202 只显示“已受理”。未知结果显示“正在核对”，不显示成功。

## 验收
重复请求不重复 turn；断线恢复不重复拼接；用户打断立即停止旧音频和后续 delta；已执行工具不因插话被错误回滚。

## 接口与边界补充

- REST：POST /characters/{character_id}/turns 创建回合；GET /characters/{character_id}/turns/{turn_id} 查询状态及该回合已提交消息。当前 OpenAPI 未定义回合列表或完整历史分页端点，不能写成 GET /characters/{character_id}/turns 已存在。
- WebSocket：仅传输 delta、tool status、turn lifecycle；断线后以 REST 查询和 cursor 恢复。
- 回合写入由 Conversation/Core 权威提交；DSH 仅提供执行结果。
- 文字消息提交与音频播放、Avatar 表现分别记录回执；后两者失败不撤销已提交文字。
- 详细取消语义见 [DIA-002](DIA-002-turn-control.md)。HTTP 字段位置、响应和已登记路由以 [OpenAPI](../../api/openapi.yaml) 为准；完整历史、恢复游标和事件映射的缺口需按 [接口操作矩阵](../../api/operation-idempotency-pagination-matrix.md) 收敛。

## 完整状态与异常

Loading、Accepted、Streaming、Tool Running、Completed、Interrupted、Failed、Unknown、Offline Draft、Conflict。客户端重连不得拼接重复 delta；WebSocket `message.delta` 按 `message_id + sequence` 识别片段，并验证当前角色/回合代次。持久 Message 的 `sequence_no` 用于其领域顺序，不代替流片段序号。Core/DSH 不可用时保留草稿，不能伪造 assistant message；版本/幂等冲突必须保留用户输入。

## 历史与当前会话

以下为设计提案。Core 以已提交的消息 ID、角色、会话和提交顺序恢复聊天与模型近期窗口。本轮输入及获准工具结果遵守 [上下文组装规则](../../backend/cognitive-context-assembly.md)。重连、重启和切模型时按消息 ID 去重，沿用当前上下文代次和清空边界。旧端的 30 条按消息计数，用于导入验收。新端窗口容量由上下文预算评审确定。

M0.1 已验证 macOS Core 重建近期对话：新 DSH Session 可引用已提交的早期消息。取消、失败和 Unknown 保留各自状态，裁剪后的较早记录仍保存在 Core。[M0.1 初验](../../implementation/m01-conversation-history.md)

M1.0 已验证同名角色分别沿原对话进行文字交流，并可通过本机命令分页访问已提交历史。作用域和历史来源都由 Core 持久化，M0 未分配资料独立保留。公开历史分页和恢复接口仍由 OD-021 评审。[M1.0 初验](../../implementation/m10-identity-conversation.md)

AVA-A15 在 Mac Core 与 AppKit 提供角色内会话管理。标题是本机整理资料，有独立的资料修订号。生命周期推进会话版本并取消目标会话的排队请求。旧在途回合在归档后无法提交助手正文，即使会话迅速恢复。已提交历史仍可按稳定 ID 读取，模型近期上下文继续按已有投影及授权选择记录。角色已审核的记忆与派生人格仍按原资格使用，停用记忆在「角色记忆」操作。管理预览固定本轮已保存历史的水位，显式刷新才获取新快照。[本机流程](../../ui-ux/screens/macos-chat.md#ava-a15-会话管理)

AVA-A18 在本机快捷聊天提供最近页、双向翻页与回到最新。Core 的私有只读窗口按 Owner、角色和会话选取已提交记录。游标固定权限、生命周期、水位、方向和边界，Core 重启后重新取快照。原生窗口最多保留两页。发送回执按原 operation 与作用域单独核对；会话近期上下文、记忆与人格仍使用原投影。[macOS 操作](../../ui-ux/screens/macos-chat.md#ava-a18-长会话阅读) · [A18 本机验收](../../quality/avatar-a18-history-window-acceptance.md)

AVA-A19 在 macOS 角色会话管理窗提供关键词搜索、只读原文预览、返回原结果及显式定位到快捷聊天。Core 在角色或单会话快照内逐批检索已提交的文字，按完整消息身份校验原文。公开跨平台历史契约继续按 OD-021 评审。[Mac 操作](../../ui-ux/screens/macos-chat.md#ava-a19-搜索历史) · [本机记录](../../quality/avatar-a19-history-search-acceptance.md)

历史浏览以稳定排序和绑定过滤条件的游标加载正式记录。搜索结果按消息 ID 跳转原文，返回结果时恢复阅读位置。仍在授权有效期内的附件可供追问。媒体过期后只展示可获准的附件类型或数量凭据，凭据记录附加行为，缺少来源时显示状态未知。删除消息时关联凭据随来源清理。

| 用户操作 | 结果 |
|---|---|
| 仅清显示 | 当前界面隐藏此前已显示的消息，模型上下文及可浏览历史继续保留。 |
| 清当前上下文和显示 | Core 建立新上下文代次，旧回合迟到输出失效。新轮从清空边界后建立近期上下文。有效长期记忆仍按既有授权和检索规则使用，旧消息可在历史中查看。 |
| 删除单条或多条消息 | 预览所选消息和清理范围，确认后由 Core 提交一个 Delete Source 操作。即时抑制、派生记忆重新评估及跨设备清理见 [删除传播矩阵](../../database/deletion-and-propagation-matrix.md#消息单删与批量删除提案)。 |

历史、清理和删除的公开接口与事件载荷在契约评审后冻结；操作与回执归 [OD-021](../../implementation/open-decisions.md#od-021)，分页/批次/幂等归 [OD-022](../../implementation/open-decisions.md#od-022)，iPhone 发起与离线资格归 [OD-026](../../implementation/open-decisions.md#od-026)。验收见 [E2E-T21、T22、T23 和 T29](../../quality/end-to-end-acceptance-matrix.md#neko-定制衍生用例)。
