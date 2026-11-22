# HTTP API Engineering Contract Standard

**状态：Proposed engineering standard；需 ADR/API review 批准后冻结。**  
**范围：** macOS Core 对受信任客户端提供的 HTTP API。现有具体路由以 [OpenAPI](openapi.yaml) 为准；本文补齐跨 operation 的一致性规则。

## 1. Authority and transport

- Mac Companion Core 是业务状态权威；API Layer 负责认证、授权、输入验证、幂等、路由和响应映射。
- iPhone 和 macOS UI 不直接访问 SQLite、Repository、DSH 私有 API。
- REST 用于命令提交和权威状态查询；WebSocket 用于增量流、通知和执行状态，不成为第二套写入 API。
- 仅在 loopback/LAN 传输不构成认证。角色业务请求必须绑定认证 principal 与作用域；iPhone 请求另校验 installation/pairing，本机用户不凭空创建手机 Pairing。配对前的最小 metadata/challenge 流程使用独立 bootstrap 授权，不能据此开放角色数据。
- API Version、App Version、Event Schema、DB Schema、DSH Adapter 和 Asset Package 版本分别管理。

## 2. Request identity

写入请求按适用情况携带：
- Authorization：短期凭据，不在 URL/query 中传递；
- X-Request-ID：每次逻辑请求稳定，重试沿用；
- Idempotency-Key：非幂等写操作必需，重试沿用；
- If-Match / expected_version：修改版本化资源必需；
- Content-Type / Accept：明确 JSON 与 schema version。

owner_id、device_id、installation_id、permission scope 从认证/配对上下文解析，不信任请求体自报值。character_id 是目标资源，服务端必须验证归属。用户可见显示名不能作为授权依据。

## 3. Idempotency contract

幂等范围建议为 owner_id + principal_id + operation_scope + key_digest。character_id 作为 operation_scope 的一部分或 payload 内容，必须由每个 operation 明确决定。

处理规则：
1. 第一次请求先校验认证、授权、schema 和 payload，再在同一事务内登记 key、payload_hash、业务受理状态和 Outbox。
2. 相同 scope/key + 相同 canonical payload：返回原 operation/resource 状态，不重复创建副作用。
3. 相同 scope/key + 不同 payload_hash：409 idempotency_conflict。
4. 并发同 key：只有一个请求获得创建权，其余等待/返回同一 operation。
5. 结果 Unknown：保留原 operation_id，查询/对账；不得用新 key 重做未知外部副作用。
6. 幂等记录保留期限未批准；不得在重试窗口内提前清理。

HTTP 2xx 的具体语义由 operation 定义。202 必须返回可查询的受理身份：通常为 operation_id 或 turn_id；当前配对 redeem 返回 pending_approval 的 pairing_id。配对前状态查询的认证和完整握手仍是待补契约。200/201 只有在响应明确描述的状态已提交时才能使用。

## 4. Resource concurrency

- If-Match/expected_version 对应服务端单调递增 version。
- 版本不匹配返回 409 version_conflict，并提供当前 version 或可重新读取的资源标识。
- 服务端不得自动覆盖用户明确编辑。
- PATCH 只修改请求明确包含的字段；字段缺失与显式 null 必须有 schema 语义。
- 回滚、复制、归档、遗忘等领域命令应是独立操作，不伪装成普通 PATCH。

## 5. Pagination and event cursor

- 列表分页使用 opaque cursor；cursor 与 event_id、entity ID 分离。
- cursor 必须绑定 owner、pairing/client、查询范围和 server_instance_id。
- server_instance_id 变化、cursor 不可识别或删除水位不连续时，返回 resync_required 并要求 snapshot。
- 客户端只在数据应用事务提交后推进 cursor。
- 分页排序必须稳定，使用 created_at + stable ID 或领域定义的排序键。
- 分页默认/最大 page size、cursor expiry 和排序规则须在具体 operation 中定义，未定义不得假定。

## 6. Error contract

所有错误遵循 [errors.md](errors.md) 的 ErrorResponse，客户端按稳定 code 决策，不解析 message：
- 400 invalid_request / schema_validation_failed；
- 401 unauthenticated / credential_expired；
- 403 permission_denied / pairing_revoked；
- 404 not_found（跨 Owner 资源不得泄漏存在性）；
- 409 version_conflict / idempotency_conflict / state_conflict；
- 410 expired / operation_expired；
- 413 payload_too_large；
- 422 policy_rejected / unsupported_capability；
- 429 rate_limited + Retry-After；
- 503 host_unavailable / dependency_unavailable。

只有 retryable=true 且遵守 Retry-After 的操作才可自动重试；权限拒绝、版本冲突、策略拒绝不可盲目重试。

## 7. Async operation contract

Operation 至少暴露 operation_id、operation_type、status、created_at、updated_at、expires_at（如适用）、progress summary、result reference、error code 和 retry/recovery guidance。

Accepted ≠ Completed；Unknown ≠ Failed；Cancelled 不代表已完成副作用回滚。GET /operations/{operation_id} 查询必须验证 Owner/Character/Pairing scope。

## 8. Sensitive data

- 不将 API Key、refresh token、private key、原始截图、录音、私密记忆放入 URL、错误 message 或普通日志。
- 请求/响应 payload size 上限按 operation 定义并经实测确定。
- 数据外发前由 Policy 校验 purpose、recipient、scope、permission_version。
- 诊断和审计只记录必要标识、状态、错误码和时间。

## 9. Compatibility and deprecation

新增可选字段和可识别未知枚举可兼容；删除字段、改变语义、收紧必填字段、改变授权范围属于破坏性变化。弃用需给出替代 operation、最低客户端版本、迁移期限和 telemetry/诊断证据。服务端拒绝过期客户端时必须保留可导出的本地草稿。

## 10. Operation freeze checklist

每个 API operation 冻结前必须有：Feature ID、Owner、auth principal、scope、request/response schema、success status semantics、error codes、idempotency scope、concurrency behavior、pagination（如适用）、side effects、events/outbox、audit fields、rate/size limits、compatibility fixtures 和 UI state mapping。
