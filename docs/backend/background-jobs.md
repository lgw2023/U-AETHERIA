# Background Jobs

持久任务记录 task_id、task_type、payload_ref、scheduled_at、expires_at、timezone、idempotency_key、status、attempts、lease_owner、lease_until、next_retry_at 和 last_error。

任务 worker 采用 claim/lease，避免多次启动重复执行。睡眠恢复后：
- 过期任务标记 expired；
- 仍有效任务按 DND 和权限重新评估；
- 不补发全部错过的主动语音；
- 外部副作用未知时查询原执行 ID；
- 任务重试使用同一幂等键。
