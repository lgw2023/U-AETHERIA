# Frontend Error Handling

统一将服务端 error.code 映射为本地化说明和可恢复动作。不要向普通用户显示内部堆栈。

- network_unavailable / host_unavailable：Offline Banner，保留草稿。
- unauthenticated：停止受保护请求并核对凭据/会话；Pairing 仍有效时可走批准的刷新流程，不能把暂时认证失败直接当成撤销。
- device_revoked：停止同步及受保护缓存访问，执行本机凭据/缓存清理并显示结果；重新配对须由用户明确发起。
- permission_denied / permission_revoked：解释受影响功能。
- version_conflict：显示版本差异。
- idempotency_conflict：停止自动重试并提供诊断 ID。
- provider_unavailable：保留已提交文字，不伪造回复。
- asset_invalid / asset_missing：保留旧模型，提供资源修复。
- operation_unknown：查询原操作，不重复执行。
