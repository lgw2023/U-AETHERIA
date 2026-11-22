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
