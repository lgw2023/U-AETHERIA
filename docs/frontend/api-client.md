# API Client Contract

## Responsibilities
- REST 请求、WebSocket 生命周期、鉴权刷新、重连和 cursor recovery。
- request_id / idempotency_key 的创建与持久化。
- API version/capability negotiation。
- 统一错误映射和本地化。
- trace/request correlation；禁止记录 Token 和私人 payload。
- 取消请求与回合 generation 绑定。

## Retry
GET 可按策略重试；同一已提交写请求的重试沿用原 request_id、Idempotency-Key 和 payload。409 拉取新版本并处理冲突；用户修改 payload 后属于新命令，不能冒用旧幂等身份。401 先核对凭据状态；只有仍有效的 Pairing 才可进入批准的刷新流程。device_revoked 进入撤销处理，不能自动刷新绕过。403 不自动重试；503 保留本地状态；Unknown 查询原 operation，不能创建新请求重复副作用。各操作的并发字段与缺口见 [Operation Matrix](../api/operation-idempotency-pagination-matrix.md)。

## WebSocket
连接只承载事件和流式 delta；REST 创建业务命令。每条消息校验 schema、sequence 和 character scope。断线先恢复权限/配对状态与权威投影，再处理待提交内容。未发送草稿必须保留为草稿；用户明确发起且获准排队的命令才进入重连提交流程，并重新校验权限和资源版本。离线排队资格见 [OD-026](../implementation/open-decisions.md#od-026)。
