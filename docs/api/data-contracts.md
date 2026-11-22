# API 数据契约约定

本文定义 REST、WebSocket 和本地缓存共享的语义。OpenAPI 负责当前 HTTP 字段；Event/Command JSON Schema 负责已登记的消息结构。领域概念、流消息、数据库列和 HTTP 字段不能凭同名推断等价；未映射字段保持契约缺口，见 [文档协同规范](../implementation/documentation-coordination.md)。

## 通用字段

| 字段 | 类型 | 规则 |
|---|---|---|
| request_id | string | 同一次逻辑请求的稳定追踪 ID；网络重试沿用；不同用户操作使用新 ID，不代替幂等账本 |
| idempotency_key | string | 写操作幂等范围内唯一；相同 key 不同 payload 返回冲突；持久化只保存摘要 |
| owner_id | string | 由认证上下文确定，不信任客户端指定值 |
| character_id | string | 目标角色；服务端验证属于认证 Owner |
| device_id / installation_id | string | 从已配对身份确定 |
| expected_version / If-Match | integer / HTTP header | 领域版本前置条件；HTTP 的承载形式以具体 operation 为准，不能互相擅自增补字段 |
| occurred_at | RFC3339 | 事件发生时间；服务端另记录 received_at |
| payload_hash | SHA-256 | canonical event payload 摘要；事件重放身份冲突检测 |
| permission_version | integer | 采集、模型发送、投递时重新检查 |
| source_event_ids | string[] | 派生认知必须可追溯 |
| cursor | opaque string | 只用于分页/恢复，不作为实体 ID |
| server_instance_id | string | 同步权威实例/恢复世代；与 installation_id、每次启动的 process_generation 分离 |
| generation | integer | 某个回合、上下文、表现或播放的失效代次；不同域的 generation 不共用一个计数器 |
| sequence / sequence_no | integer | 指定 stream/message 集合内排序；不是实体版本或跨设备恢复 cursor |

## 写入语义

- 2xx 表示响应所描述状态已接受/完成；202 表示异步受理。当前回合返回 turn_id、一般 Operation 返回 operation_id、配对 redeem 返回 pending_approval 的 pairing_id；三者分别查询，受理不表示业务或设备送达完成。
- 所有非幂等写入需要 Idempotency-Key。
- 相同 key + 相同规范化 payload 返回原结果；相同 key + 不同 payload 返回 idempotency_conflict。
- 幂等范围为认证 owner、principal、operation_scope 和 key digest；character 是否纳入 scope 由操作语义决定。
- 幂等账本与业务变更、Outbox 必须在同一事务边界内完成受理；外部副作用由稳定 operation_id 追踪。
- expected_version 不匹配返回 version_conflict，不静默覆盖。
- Owner/Character/Actor 归属从认证上下文和数据库复合约束双重校验。
- 客户端不能指定任意 filesystem path、DSH profile 路径或 Provider secret。

## Operation 状态

当前 OpenAPI Operation.status 为 `accepted`、`running`、`completed`、`failed`、`unknown`、`cancelled`。收到 operation_id 后通过 GET /operations/{operation_id} 查询。Unknown 表示外部副作用尚未核实，只能查询原 operation，不自动重复执行；Cancelled 不撤销已完成的副作用。

领域文档中的 Requested、Expired、Cleanup Pending、Partial Failure 是更细的阶段或结果，尚未完整映射进 Operation Schema。不能把这些词直接作为当前 status 值，也不能把缺少清理回执视为 completed，见 [OD-021](../implementation/open-decisions.md#od-021)。

## Turn 状态

领域回合可经历 Created、Accepted、Streaming、Completed、Interrupted、Failed；ToolRunning 是独立工具状态，不与消息内容状态合并。Unknown 用于结果未核实的执行记录，客户端查询原 turn/tool_call，不自动重做副作用。

当前 POST turn 的受理状态为 `accepted/queued`，GET turn.status 尚未枚举；Message.content_status 为 `streaming/committed/interrupted/failed`。这些字段与领域状态、WS `turn.*` 流消息的映射仍待 [OD-023](../implementation/open-decisions.md#od-023)。`committed` 只证明消息持久化，不能证明已显示、播放或被阅读。

## Delivery Receipt

文字显示、音频播放、Avatar 动作和通知投递需要独立的 delivery_id、channel、status、执行时间、错误和目标设备。表现回执携带 presentation_generation，音频回执关联 playback_id/播放代次；不同通道不强制复用同一 generation。通知送达不等于用户已读；音频开始不等于播放完成。此处为领域字段要求，当前尚无统一、冻结的 Receipt Schema。

## Memory Candidate

至少包括 candidate_id、character_id、memory_type、subject_actor_id、content/summary、source_event_ids、evidence_refs、confidence、visibility_scope、expected_memory_version、permission_version。模型只可提交候选，不能直接提交 MemoryItem。

## Event Envelope

必须与 `docs/protocols/event-envelope.schema.json` 一致。事件身份 event_id 与恢复位置 cursor 分开。相同 event_id 不同 payload_hash 视为协议冲突。事件名称以 `docs/protocols/event-registry.json` 的批准版本为准；当前注册表仍是提案。

## 主动意图与实际通道

Reminder 是提醒目的/任务类别，实际投递仍需选择 Text、Notification 或已启用的 Voice，并通过该通道授权。当前 OpenAPI ProactiveSettings.allowed_channels 的草案枚举仍含 `reminder`；它是待拆分的 wire 命名，不能推导为独立传输渠道或通知权限。枚举迁移、兼容映射和 UI 文案统一归 [OD-022](../implementation/open-decisions.md#od-022)。
