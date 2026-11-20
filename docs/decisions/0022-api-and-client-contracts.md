# ADR-0022 API、协议版本与客户端 SDK

**状态：架构方向已确认；端点、错误码和生成工具待验证。** 确认日期：2026-11-20。依赖 ADR-0003、0014、0015、0016、0021。

## 决策

建立独立、版本化的 Companion Public API，供 macOS Renderer、iPhone 和未来受信任客户端使用。客户端不得直接访问 SQLite、内部 Repository 或 DSH 私有接口。DSH 仍只通过 DSH Adapter 接入 Core。

## 协议分工

| 通道 | 用途 | 语义 |
|---|---|---|
| HTTPS REST | 角色、记忆、关系、设备、权限、资源元数据的查询与命令 | 请求/响应；写入支持幂等键和 expected_version |
| WebSocket | 对话流、状态事件、投递回执、同步通知 | 有序连接内传输；断线后以持久事件游标恢复 |
| JSON Schema | Event、Command、Receipt 和跨语言 payload | 与 ADR-0003 的 Envelope 保持一致 |
| OpenAPI 3.1 | REST 路由、参数、响应、认证和错误结构 | API 文档与客户端生成的契约来源 |
| Swift/TypeScript SDK | 客户端封装 | 由 OpenAPI/Schema 生成或以契约测试验证；不得手工漂移 |

## API 规则

- URL 主版本采用 /api/v1；不兼容语义变化提升主版本。
- 兼容新增字段使用可选字段；客户端必须忽略未知可选字段。
- 所有时间采用 RFC 3339/UTC；需要日历语义时另带 IANA timezone ID。
- 所有请求使用 request_id；非幂等写入另带 Idempotency-Key。
- 并发修改使用 If-Match/expected_version；冲突返回明确的 409，不静默覆盖。
- 分页使用稳定 cursor，不使用易漂移的 offset 作为事件同步游标。
- 错误统一返回 code、message、request_id、retryable、可选 details。
- API 接受请求不等于业务已完成；需要通过 operation/delivery receipt 确认。
- 连接认证与角色数据授权分离；每个请求在服务端再次执行 owner、character、scope 和 permission-version 检查。

## 对话流

创建 turn 返回 turn_id 与状态；WebSocket 传输 delta、tool status、turn completed/interrupted/failed 等事件。每个 delta 使用稳定 message_id 与 sequence，客户端按序去重。断线重连通过 cursor 查询已提交事件，不把已显示片段重复拼接。工具副作用状态以 DSH 最终回执为准。

## 客户端兼容

服务端暴露 /api/v1/meta，返回 API 主次版本、最低客户端版本、能力标志和服务器实例 ID。iOS 与 macOS 客户端在连接时协商能力；不支持的能力返回 unsupported，不可伪装成功。iOS 客户端缓存只读模型和待提交草稿，权威状态以 Core 响应为准。

## 安全

仅在配对网络接口或明确配置的本地接口监听；生产默认拒绝不安全 HTTP。配对密钥不放入 URL、日志或深链明文。服务端验证请求来源、认证凭据、有效期、权限版本和速率限制。跨网络 Relay 不属于本 ADR 的首版承诺。

## 未决事项

OpenAPI Generator 版本、WebSocket 序列化格式、流式 delta 的具体字段、最大消息尺寸、压缩、速率限制数值、证书固定策略和 API 保留窗口均需通过原型及威胁模型确定。

## 验收

TypeScript 与 Swift 对同一 fixtures 通过 schema 测试；旧客户端遇到新可选字段仍工作；错误版本明确拒绝；断网重连不重复消息和工具；重复写请求不产生重复效果；过期权限不能读取或提交数据。


## 实施规格映射

- [OpenAPI](../api/openapi.yaml)
- [数据契约](../api/data-contracts.md)
- [WebSocket](../api/websocket.md)
- [客户端兼容](../api/client-compatibility.md)
- [前端 API Client](../frontend/api-client.md)
