# API 数据契约约定

本文定义 REST、WebSocket 和本地缓存共享的语义。OpenAPI 负责 HTTP 结构；Event/Command JSON Schema 负责异步事件结构。

## 通用字段

| 字段 | 类型 | 规则 |
|---|---|---|
| request_id | string | 每次客户端操作稳定 ID；重试沿用 |
| idempotency_key | string | 写操作幂等范围内唯一；相同 key 不同 payload 返回冲突；持久化只保存摘要 |
| owner_id | string | 由认证上下文确定，不信任客户端指定值 |
| character_id | string | 目标角色；服务端验证属于认证 Owner |
| device_id / installation_id | string | 从已配对身份确定 |
| expected_version | integer | 修改版本化实体时必需；冲突返回 409 |
| occurred_at | RFC3339 | 事件发生时间；服务端另记录 received_at |
| payload_hash | SHA-256 | canonical event payload 摘要；事件重放身份冲突检测 |
| permission_version | integer | 采集、模型发送、投递时重新检查 |
| source_event_ids | string[] | 派生认知必须可追溯 |
| cursor | opaque string | 只用于分页/恢复，不作为实体 ID |

## 写入语义

- 2xx 表示 API 层接受/完成所描述的操作；202 表示异步受理，必须返回 operation_id 或 turn_id。
- 所有非幂等写入需要 Idempotency-Key。
- 相同 key + 相同规范化 payload 返回原结果；相同 key + 不同 payload 返回 idempotency_conflict。
- 幂等范围为认证 owner、principal、operation_scope 和 key digest；character 是否纳入 scope 由操作语义决定。
- 幂等账本与业务变更、Outbox 必须在同一事务边界内完成受理；外部副作用由稳定 operation_id 追踪。
- expected_version 不匹配返回 version_conflict，不静默覆盖。
- Owner/Character/Actor 归属从认证上下文和数据库复合约束双重校验。
- 客户端不能指定任意 filesystem path、DSH profile 路径或 Provider secret。

## Operation 状态

Accepted、Running、Completed、Failed、Unknown、Cancelled。202 响应返回 operation_id；客户端通过 GET /operations/{operation_id} 查询。Unknown 表示外部副作用尚未核实，只能查询原 operation，不自动重复执行。

## Turn 状态

Created、Accepted、Streaming、ToolRunning、Completed、Interrupted、Failed、Unknown。工具状态独立记录。Unknown 表示结果未核实，客户端只能查询原 turn/tool_call，不得自动重新执行。

## Delivery Receipt

文字显示、音频播放、Avatar 动作和通知投递分别拥有 delivery_id、channel、status、started_at、completed_at、error_code、client_device_id 和 presentation_generation。通知送达不等于用户已读；音频开始不等于播放完成。

## Memory Candidate

至少包括 candidate_id、character_id、memory_type、subject_actor_id、content/summary、source_event_ids、evidence_refs、confidence、visibility_scope、expected_memory_version、permission_version。模型只可提交候选，不能直接提交 MemoryItem。

## Event Envelope

必须与 `docs/protocols/event-envelope.schema.json` 一致。事件身份 event_id 与恢复位置 cursor 分开。相同 event_id 不同 payload_hash 视为协议冲突。事件名称以 `docs/protocols/event-registry.json` 的批准版本为准；当前注册表仍是提案。
