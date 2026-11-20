# Companion API

API 是 macOS Core 对受信任客户端提供的唯一产品接口。Renderer 和 iPhone 不直连 SQLite、内部 Repository 或 DSH 私有 API。

## 契约文件

- openapi.yaml：REST API 草案，OpenAPI 3.1。
- websocket.md：流式回合、事件订阅和断线恢复。
- errors.md：统一错误结构与重试语义。
- ADR-0022：版本、兼容、认证和 SDK 决策。
- ADR-0023：配对、cursor 与 Mac 权威同步。

## 状态

这些文件是首版 API 契约草案，不代表已经部署的接口。实现前需完成 Schema 校验、认证/授权审查和 Swift/TypeScript 契约测试。

## 通用约定

- API base path：/api/v1。
- 认证：配对设备短期 Bearer Token；密钥不得放入 URL。
- 写请求：Idempotency-Key；可修改资源使用 If-Match/expected_version。
- 分页：cursor。
- 时间：RFC 3339；存储 UTC。
- 所有响应包含 request_id。
- 业务提交以服务端 receipt/事件为准，HTTP 2xx 只表示该 API 层处理结果。
