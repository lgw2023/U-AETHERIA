# API 交互流程与错误边界

以下描述目标业务顺序；现有路由和字段以 [OpenAPI](openapi.yaml) 为准，尚缺映射集中在 [Operation 矩阵](operation-idempotency-pagination-matrix.md)。流程词不自动成为 HTTP 字段或 status 枚举。

## 创建对话

POST turn → 202 accepted + turn_id → WebSocket subscribe → deltas/tool status → turn.completed → GET turn 确认权威消息。若 POST 超时，使用原 Idempotency-Key 查询/重试；不能新建 key。

## 编辑人格

GET persona/version → 用户编辑 → PATCH with If-Match → 200 new persona_version；409 时拉取新版本并让用户重新应用差异。自动演化候选不可覆盖用户编辑。

## 记忆遗忘

POST forget with Idempotency-Key → 202 operation_id → GET operation。目标清理顺序包括权威 tombstone、派生摘要/索引、DSH context 和设备缓存；当前 OpenAPI 尚缺各阶段/消费者回执与 forget 的版本前置条件，不能声称 GET operation 已暴露这些字段。Forget 表示停止认知使用，删除原文是另行选择的 Delete Source；accepted 不显示“已彻底删除”。

## 配对

Mac 本地用户创建 challenge → iPhone 扫码并验证 Host 身份/提交单次证明 → Host 用户确认设备与能力 → Pairing active → credential rotation。mDNS 只发现，不认证。当前 OpenAPI 尚未表达完整 proof、Host approval、配对前查询和凭据交付，不能把现有 redeem 请求体当作完整握手。

## 同步

GET events(cursor) → 客户端事务 apply events + update cursor → 按待定义同步 ACK 契约报告进度。遇到过期 cursor/server instance mismatch → snapshot resync；snapshot/ACK 尚无公开路由。事件缺口不能被静默跳过，delivery receipt 不能代替 cursor ACK。

## 权限撤回

用户撤回 → permission_version++ → stop acquisition → cancel queued work → invalidate pending model sends/deliveries → return receipt。第三方 Provider 已接收的数据按 Provider 保留规则另行处理并向用户说明。
