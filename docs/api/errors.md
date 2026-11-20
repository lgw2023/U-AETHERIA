# API 错误与重试语义

## 统一错误对象

错误响应采用如下结构：

    {
      "error": {
        "code": "permission_revoked",
        "message": "This operation is no longer authorized.",
        "request_id": "req-...",
        "retryable": false,
        "details": {}
      }
    }

message 面向开发者或 UI 的本地化键；不得包含密钥、私人内容或内部堆栈。

## 错误类别

| HTTP | code 示例 | 客户端行为 |
|---|---|---|
| 400 | invalid_request | 修正请求，不重试 |
| 401 | unauthenticated | 重新配对/刷新凭据 |
| 403 | permission_denied / permission_revoked | 停止操作，展示授权原因 |
| 404 | not_found | 不泄露跨角色资源是否存在 |
| 409 | version_conflict / idempotency_conflict | 拉取最新版本并解决冲突 |
| 410 | expired / device_revoked | 丢弃过期操作或重新配对 |
| 413 | payload_too_large | 缩小输入，不自动重试 |
| 429 | rate_limited | 遵循 Retry-After |
| 503 | host_unavailable | 保留草稿；Mac-host 模式不切换云端模型 |

## 重试

- 网络超时后，写操作使用相同 Idempotency-Key 查询/重试。
- 不确定工具执行结果时先查询 DSH 回执，不再次执行副作用。
- 权限错误不可自动重试。
- version_conflict 不得静默覆盖用户更改。
- host_unavailable 时，iPhone 将内容标记为 pending_local。
