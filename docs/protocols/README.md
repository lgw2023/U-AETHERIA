# 跨进程协议

本目录定义 Core、客户端、Host 与 DSH Adapter 之间的传输无关契约。TypeScript/Python/Electron 是当前候选实现语境；协议不以技术栈最终选型为前提。示例是设计草案，未经 ADR 评审和契约测试前不代表稳定 API。

## 协议约定

- JSON UTF-8；时间戳 RFC 3339，事件同时保存发生时间与接收时间。
- 所有消息有 schema_version；事件另有 event_id，命令有 request_id。
- Event envelope 必须符合 `event-envelope.schema.json`；payload_hash 为 canonical payload 的 SHA-256。owner_id、character_id、actor_id 等按事件类型 scope 条件要求。
- 命令必须符合 `command-envelope.schema.json`；owner/character scope 从已认证主体解析并再次授权。
- Domain Event 记录已提交的领域事实；Observation/Receipt 事件记录来源报告的观察或结果，仍需验证权限、来源和代次。Command 请求执行动作，不能仅因发布或 accepted 就视为已完成。名称含 requested 的事件只证明请求已发出。
- 同一 event_id 重发必须保持 payload_hash 一致；同 ID 不同 hash 是冲突。
- 有时效的消息必须有 expires_at；执行方在处理和实际投递前都检查时效。
- 新增可选字段可向后兼容；改变必需字段语义必须提升主版本或发布新 schema。
- 传输层认证和业务授权分别处理，见 ADR-0015。

## 文件

- event-envelope.schema.json：事件信封草案。
- command-envelope.schema.json：命令信封草案。
- event-registry.json：机器可读事件名称注册表提案。
- command-registry.json：内部 IPC 命令注册表提案。
- command-payloads.schema.json：内部命令 payload Schema 提案。
- event-payloads.schema.json：事件专属 payload Schema 提案；注册表通过 JSON Pointer 引用。
- [事件注册表](event-registry.json)：事件名、生产者、消费者、敏感级别与回放策略。

事件 payload Schema 状态为 Proposed。本地契约检查 检查 JSON/注册表引用，运行 `scripts/validate_protocol_contracts.py` 校验 Schema、自动合成的正向样例和空对象必填约束；这些检查不证明 payload 语义已批准，也未覆盖全部权限、时效、重放和跨语言负向场景。
- [事件目录](../specifications/event-catalog.md)：事件语义、生产者和消费者。
- [IPC Command Contract Standard](ipc-command-contract-standard.md)：命令、事件、回执、安全上下文、幂等和重放规则。
- ADR-0003：持久化、幂等、Outbox 和消费游标语义。

## 命名规则

Event Catalog 与 event-registry.json 中的名称是 canonical proposal。本文后续历史表保留旧名用于追溯，不表示旧名与新名同时稳定支持。特别是 relationship.change.proposed（提案）与 relationship.state.changed（已提交状态）是不同生命周期事件，不可简单别名。正式冻结前必须为每个事件定义 payload schema、scope、保留策略和兼容窗口。

## 历史事件草案（非稳定契约）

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

冻结前，每个 Schema 至少有 valid、missing-required、unknown-optional、wrong-version、expired、duplicate-id 和 conflicting-payload 样例。时效、权限和重放属于语义验证，不能只依靠 JSON Schema。TypeScript/Python/Swift 的适用客户端须使用相同 fixture；当前尚无完整跨语言证据，见 [OD-023](../implementation/open-decisions.md#od-023)。
