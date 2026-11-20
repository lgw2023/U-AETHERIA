# API Client Contract

## Responsibilities
- REST 请求、WebSocket 生命周期、鉴权刷新、重连和 cursor recovery。
- request_id / idempotency_key 的创建与持久化。
- API version/capability negotiation。
- 统一错误映射和本地化。
- trace/request correlation；禁止记录 Token 和私人 payload。
- 取消请求与回合 generation 绑定。

## Retry
GET 可按策略重试；写请求只能沿用原 Idempotency-Key。409 拉取新版本；401 刷新或重新配对；403 不重试；503 在 Mac-host 模式保留草稿；Unknown 查询原 operation。

## WebSocket
连接只承载事件和流式 delta；REST 创建业务命令。每条消息校验 schema、sequence 和 character scope。断线先恢复事件，再发送离线草稿。
