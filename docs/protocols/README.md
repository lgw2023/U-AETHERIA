# 跨进程协议

本目录定义 TypeScript、Python、Electron 和 DSH Adapter 之间的可验证契约。示例是设计草案，未经 ADR 评审和契约测试前不代表稳定 API。

## 协议约定

- JSON UTF-8；时间戳 RFC 3339，事件同时保存发生时间与接收时间。
- 所有消息有 schema_version；事件另有 event_id，命令有 request_id。
- owner_id、character_id、turn_id、session_generation 在适用时必填。
- Event 是已经发生的事实；Command 是请求执行的意图；Receipt 是执行方报告的结果。三者不可混用。
- 同一 event_id 重发必须保持 payload 摘要一致；同 ID 不同 payload 是冲突。
- 有时效的消息必须有 expires_at；执行方在处理和实际投递前都检查时效。
- 新增可选字段可向后兼容；改变必需字段语义必须提升主版本或发布新 schema。
- 传输层认证和业务授权分别处理，见 ADR-0015。

## 文件

- event-envelope.schema.json：事件信封。
- command-envelope.schema.json：命令信封。
- ADR-0003：持久化、幂等、Outbox 和消费游标语义。

## 事件目录

| Event | Producer | Consumer | 持久化 |
|---|---|---|---|
| dialogue.turn.started | Core | DSH Adapter / UI | 是 |
| dialogue.message.committed | Core | Memory / UI | 是 |
| agent.task.completed | 配对工作 DSH Host | Core | 是 |
| perception.observation.created | Perception | Core | 按授权摘要持久化 |
| memory.candidate.created | Dialogue/Reflection | Memory | 是 |
| relationship.change.proposed | Dialogue/Reflection | Relationship | 是 |
| avatar.command.requested | Core | Renderer | Outbox/短期 |
| avatar.playback.receipt | Renderer | Core | 是 |
| audio.playback.receipt | Voice/Renderer | Core | 是 |
| permission.revoked | Permission Service | 所有相关消费者 | 是 |
| scheduler.task.due | Scheduler | Proactive/Commitment | 是 |

## 命令与回执

命令执行结果应返回 accepted、completed、rejected、failed 或 unknown，并保留执行方 ID。accepted 不代表副作用已完成。传输层事件可重发，业务消费者必须幂等。Renderer 瞬时帧数据、鼠标坐标和口型采样不进入持久事件日志；只保存必要的开始/完成/失败回执。

## 兼容性测试

每个 Schema 至少有 valid、missing-required、unknown-optional、wrong-version、expired、duplicate-id 和 conflicting-payload 样例。TypeScript 与 Python 都必须通过相同 fixture。
