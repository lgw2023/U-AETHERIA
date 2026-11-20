# 事件处理与 Outbox

## 类型区分

- Command：请求系统做某事。
- Domain Event：已提交的事实。
- Integration Event：跨进程/设备发布的事实投影。
- Candidate：模型建议，尚未成为事实。
- Receipt：某设备或执行器的真实结果。

## 提交顺序

在同一 SQLite 事务内提交业务行、idempotency record 和 Outbox event。后台 dispatcher 发送事件，消费者使用 Inbox 按 source_instance_id + event_id 去重。相同 ID 不同 payload hash 记录协议冲突并停止处理。

## 保留与重放

Outbox 有 delivery attempts、next_retry_at、lease_owner、lease_until、last_error、published_at。消费者 cursor 与事件身份分离。删除和权限撤回事件必须有高于普通缓存更新的水位。事件重放不应重新执行工具或重新计算关系。
