# Internal IPC Command Contract Standard

**状态：Proposed engineering standard；IPC transport 选择仍由 ADR/Spike 决定。**  
**范围：** macOS Host/Core 与 DSH Adapter、Perception Provider、Renderer、Asset Manager、Scheduler 等内部组件之间的命令、事件和回执。

## 1. Transport independence

命令 envelope 和 payload schema 不绑定 HTTP、UDS、stdio 或其他传输。传输选择见 [Process IPC](../specifications/process-ipc.md) 与相关 Spike；任何实现都必须满足同一认证、授权、幂等和时效语义。

## 2. Command / Event / Receipt

- Command：请求执行某个动作。当前 [Command Envelope](command-envelope.schema.json) 必需字段为 request_id、command_type、schema_version、source、requested_at、payload；source 是含 principal_id/instance_id 的对象。owner_id、character_id、turn_id、correlation_id、expires_at、permission_version、idempotency_key 为当前可选字段，是否按命令必需须由注册表和校验规则补齐。
- Event：领域提交或来源报告的事实；字段以 [Event Envelope](event-envelope.schema.json) 为准。scope 是授权概念，由 owner/character/actor 与事件类型规则表达，当前没有名为 scope 的通用 envelope 字段。
- Receipt：执行方报告 accepted/started/completed/rejected/failed/cancelled/unknown/unsupported 等实际阶段。
- Operation：跨越异步阶段的可查询执行记录；状态以权威执行方为准。

不能将 Command Accepted 伪装成 Event Completed，也不能把 Renderer/Provider 的 accepted receipt 当作真实显示/采集完成。

文档中的 command_id 是领域动作标识，不能擅自添加到 `additionalProperties: false` 的 Command Envelope；当前统一请求身份使用 request_id。issued_at 的当前字段名为 requested_at。causation_id、policy_version、generation、command payload hash 等扩展须先定义明确承载位置和兼容策略，统一由 [OD-023](../implementation/open-decisions.md#od-023) 收敛。

## 3. Security context

IPC receiver 必须验证：
- sender process identity / code-signing identity（平台支持时）；
- channel authentication / nonce / replay window；
- authenticated principal 和 owner/character/scope；
- command-specific capability；
- permission_version / policy_version；
- expiry、generation 和当前 lifecycle state。

同机进程不自动可信。Renderer 不得读取 Core 数据库；DSH 不得直接写领域表；Perception 不得直接投递；Goal 不得直接执行外部工具。

## 4. Idempotency and replay

当前 envelope 必须包含稳定 request_id；需要可重试副作用的命令还须落实幂等身份与账本，不能用链路追踪替代幂等。重放策略由 registry 声明；现有条目均为 idempotent，以下其他值是后续能力提案：
- idempotent：同 ID 同 payload 返回原 operation；
- reject_replay：超过 nonce/expiry 窗口拒绝；
- query_only：只允许查询既有 operation，不允许重新执行；
- never_replay：不可自动重放的副作用命令。

同一请求/幂等身份对应不同规范化 payload 时拒绝为 protocol/idempotency conflict；错误码和摘要承载方式仍待冻结。传输重连不得改变逻辑请求身份。未知副作用必须查询原 operation。

## 5. Version and expiry

涉及授权、资源绑定、上下文、播放或异步采集的命令必须验证相应 permission_version/policy_version/generation/expires_at。哪些值放 envelope、payload 或已认证上下文，按当前 Schema 与命令映射分别定义，不能把领域字段全塞入 envelope。Receiver 在接收时和执行副作用前都检查；不得把旧命令自动 rebase 到新状态。stale_permission/stale_policy/stale_generation 是待统一的错误语义。

## 6. Payload design

Payload 只包含执行所需最小字段，不包含完整 Memory/Persona/Relationship。大媒体通过受控 resource reference 传递，引用必须绑定 owner、scope、purpose、expiry 和 hash。禁止任意 filesystem path、shell command 或未声明脚本作为普通 payload。

## 7. Error and receipt fields

Receipt 建议关联 request_id、领域动作 ID（如有）、operation_id、receiver_id、status、阶段时间、error_code、retryable、相应 generation/policy_version 和 result_ref。Receipt Schema 尚未统一，不能据此声称所有命令已有这些返回字段。错误 message 不包含私人内容、凭据或堆栈。

## 8. Registry freeze checklist

每个命令必须登记 producer、receiver、permission/capability、payload schema ref、idempotency/replay policy、expiry、side-effect class、operation query path、failure semantics、audit requirement、version compatibility 和 fixture。

## 9. Current status

当前 command-registry.json 为 0.1.0-draft。上述标准是收敛提案，不代表已选择 IPC transport 或冻结全部命令 payload。
