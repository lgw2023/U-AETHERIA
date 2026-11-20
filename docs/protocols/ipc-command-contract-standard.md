# Internal IPC Command Contract Standard

**状态：Proposed engineering standard；IPC transport 选择仍由 ADR/Spike 决定。**  
**范围：** macOS Host/Core 与 DSH Adapter、Perception Provider、Renderer、Asset Manager、Scheduler 等内部组件之间的命令、事件和回执。

## 1. Transport independence

命令 envelope 和 payload schema 不绑定 HTTP、UDS、stdio 或其他传输。传输选择见 [Process IPC](../specifications/process-ipc.md) 与相关 Spike；任何实现都必须满足同一认证、授权、幂等和时效语义。

## 2. Command / Event / Receipt

- Command：请求执行某个动作；带 command_id/request_id、command_type、schema_version、issued_at、expires_at、correlation_id、causation_id、principal/context 和 payload。
- Event：已经提交的领域事实；带 event_id、event_type、schema_version、occurred_at、received_at、source、scope、payload 和 payload hash。
- Receipt：执行方报告 accepted/started/completed/rejected/failed/cancelled/unknown/unsupported 等实际阶段。
- Operation：跨越异步阶段的可查询执行记录；状态以权威执行方为准。

不能将 Command Accepted 伪装成 Event Completed，也不能把 Renderer/Provider 的 accepted receipt 当作真实显示/采集完成。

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

命令必须包含 command_id 或 idempotency_key。重放策略在 registry 中声明：
- idempotent：同 ID 同 payload 返回原 operation；
- reject_replay：超过 nonce/expiry 窗口拒绝；
- query_only：只允许查询既有 operation，不允许重新执行；
- never_replay：不可自动重放的副作用命令。

同一 command_id 不同 payload hash 是 protocol_conflict。传输重连不得改变 command identity。未知副作用必须查询原 operation。

## 5. Version and expiry

涉及授权、资源绑定、上下文、播放或异步采集的命令必须携带对应 permission_version/policy_version/generation/expires_at。Receiver 在接收时和执行副作用前都检查。版本过期返回 stale_permission、stale_policy 或 stale_generation；不得把旧命令自动 rebased 到新状态。

## 6. Payload design

Payload 只包含执行所需最小字段，不包含完整 Memory/Persona/Relationship。大媒体通过受控 resource reference 传递，引用必须绑定 owner、scope、purpose、expiry 和 hash。禁止任意 filesystem path、shell command 或未声明脚本作为普通 payload。

## 7. Error and receipt fields

Receipt 建议包含 command_id、operation_id、receiver_id、status、accepted_at、started_at、completed_at、error_code、retryable、generation、policy_version 和 result_ref。错误 message 不包含私人内容、凭据或堆栈。

## 8. Registry freeze checklist

每个命令必须登记 producer、receiver、permission/capability、payload schema ref、idempotency/replay policy、expiry、side-effect class、operation query path、failure semantics、audit requirement、version compatibility 和 fixture。

## 9. Current status

当前 command-registry.json 为 0.1.0-draft。上述标准是收敛提案，不代表已选择 IPC transport 或冻结全部命令 payload。
