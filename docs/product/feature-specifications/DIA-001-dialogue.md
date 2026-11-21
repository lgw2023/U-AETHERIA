# DIA-001 对话与回合

- Status: Committed
- Priority: P0
- Platforms: macOS / iOS
- ADR: 0009, 0021, 0022

## 目标
提供连续、可打断、可恢复的自由对话。角色不依赖固定剧情树。

## 主流程
客户端创建 request_id 和 Idempotency-Key；Core 校验 owner/character/device/permission；持久化用户消息与 turn；DSH 执行生成；Core 通过 WebSocket 推送 delta/tool status；最终结果提交后发送 turn.completed。

## 状态
Created → Accepted → Streaming → Completed/Interrupted/Failed/Unknown。工具状态独立于文本生成状态。

## UI
Composer、StreamingText、ToolProgress、Interrupt、Retry/Status query。202 只显示“已受理”。未知结果显示“正在核对”，不显示成功。

## 验收
重复请求不重复 turn；断线恢复不重复拼接；用户打断立即停止旧音频和后续 delta；已执行工具不因插话被错误回滚。

## 接口与边界补充

- REST：POST /characters/{character_id}/turns 创建回合；GET 同路径/turn_id 查询状态。
- WebSocket：仅传输 delta、tool status、turn lifecycle；断线后以 REST 查询和 cursor 恢复。
- 回合写入由 Conversation/Core 权威提交；DSH 仅提供执行结果。
- 文字消息提交与音频播放、Avatar 表现分别记录回执；后两者失败不撤销已提交文字。
- 详细取消语义见 [DIA-002](DIA-002-turn-control.md)。

## 完整状态与异常

Loading、Accepted、Streaming、Tool Running、Completed、Interrupted、Failed、Unknown、Offline Draft、Conflict。客户端重连不得拼接重复 delta；以 sequence_no 去重。Core/DSH 不可用时保留草稿，不能伪造 assistant message。expected_version/idempotency 冲突必须保留用户输入。

## 历史与当前会话

以下为设计提案。Core 以已提交的消息 ID、角色、会话和提交顺序恢复聊天与模型近期窗口。本轮输入及获准工具结果遵守 [上下文组装规则](../../backend/cognitive-context-assembly.md)。重连、重启和切模型时按消息 ID 去重，沿用当前上下文代次和清空边界。旧端的 30 条按消息计数，用于导入验收。新端窗口容量由上下文预算评审确定。

历史浏览以稳定排序和绑定过滤条件的游标加载正式记录。搜索结果按消息 ID 跳转原文，返回结果时恢复阅读位置。仍在授权有效期内的附件可供追问。媒体过期后只展示可获准的附件类型或数量凭据，凭据记录附加行为，缺少来源时显示状态未知。删除消息时关联凭据随来源清理。

| 用户操作 | 结果 |
|---|---|
| 仅清显示 | 当前界面隐藏此前已显示的消息，模型上下文及可浏览历史继续保留。 |
| 清当前上下文和显示 | Core 建立新上下文代次，旧回合迟到输出失效。新轮从清空边界后建立近期上下文。有效长期记忆仍按既有授权和检索规则使用，旧消息可在历史中查看。 |
| 删除单条或多条消息 | 预览所选消息和清理范围，确认后由 Core 提交一个 Delete Source 操作。即时抑制、派生记忆重新评估及跨设备清理见 [删除传播矩阵](../../database/deletion-and-propagation-matrix.md#消息单删与批量删除提案)。 |

历史、清理和删除的公开接口与事件载荷在契约评审后冻结。验收见 [E2E-T21、T22、T23 和 T29](../../quality/end-to-end-acceptance-matrix.md#neko-定制衍生用例)。
