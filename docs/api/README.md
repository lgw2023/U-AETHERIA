# Companion API

API 是 macOS Core 对受信任客户端提供的唯一产品接口。Renderer 和 iPhone 不直连 SQLite、内部 Repository 或 DSH 私有 API。

## 契约文件

- [OpenAPI 3.1](openapi.yaml)：REST 路由、请求/响应和通用错误响应。
- [WebSocket](websocket.md)：流式回合、事件订阅和断线恢复。
- [工程契约标准](engineering-contract-standard.md)
- [Operation ID / 幂等 / 分页矩阵](operation-idempotency-pagination-matrix.md)
- [错误与重试](errors.md)：错误类别、重试与 Unknown 状态语义。
- [数据契约](data-contracts.md)：request、event、receipt、version 和 idempotency 语义。
- [交互流程](sequence-flows.md)：对话、人格、遗忘、配对和同步。
- [客户端兼容](client-compatibility.md)：版本协商与缓存恢复。
- ADR-0022：版本、认证和 SDK 决策。
- ADR-0023：配对、cursor 与 Mac 权威同步。

## 通道分工

REST 创建业务命令并查询权威状态；WebSocket 仅传输流式增量、事件和执行状态。断线后通过 REST cursor 恢复。写入使用 Idempotency-Key，版本化资源使用 If-Match/expected_version。异步操作通过 GET /operations/{operation_id} 查询。

## 统一错误

每个 OpenAPI operation 使用 default ErrorResponse 兜底；已知业务错误使用可复用组件响应。客户端按 code 判断行为，不解析 message 文本。401 需要重新认证/配对，403 停止该用途，409 拉取最新版本，429 遵循 Retry-After，503 保留草稿并等待 Host 恢复。

## 状态

所有接口均为设计草案，不代表已经部署。实现前需完成 OpenAPI lint、认证/授权审查、错误契约测试和 Swift/TypeScript fixtures 测试。