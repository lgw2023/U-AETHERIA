# Companion API

API 是 macOS Core 对受信任客户端提供的唯一产品接口。Renderer 和 iPhone 不直连 SQLite、内部 Repository 或 DSH 私有 API。

## 契约文件

- [OpenAPI 3.1](openapi.yaml)：REST 路由草案。
- [WebSocket](websocket.md)：流式回合、事件订阅和断线恢复。
- [错误与重试](errors.md)：统一错误结构。
- [数据契约](data-contracts.md)：request、event、receipt、version 和 idempotency 语义。
- [交互流程](sequence-flows.md)：对话、人格、遗忘、配对和同步。
- [客户端兼容](client-compatibility.md)：版本协商与缓存恢复。
- ADR-0022：版本、认证和 SDK 决策。
- ADR-0023：配对、cursor 与 Mac 权威同步。

## 通道分工

REST 创建业务命令并查询权威状态；WebSocket 仅传输流式增量、事件和执行状态。断线后通过 REST cursor 恢复。写入使用 Idempotency-Key，版本化资源使用 If-Match/expected_version。

## 状态

所有接口均为设计草案，不代表已经部署。实现前需完成 OpenAPI lint、认证/授权审查、错误契约测试和 Swift/TypeScript fixtures 测试。
