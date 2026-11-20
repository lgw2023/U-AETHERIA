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
