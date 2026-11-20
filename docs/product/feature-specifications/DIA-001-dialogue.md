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
