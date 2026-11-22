# Repository 与事务策略

## 规则

1. Core 是 Mac 权威业务数据库唯一写入进程；iPhone 可事务写入自己的受限缓存/草稿数据库，不因此成为领域权威。
2. 每个 use case 明确事务边界和 aggregate version。
3. 事务中同时提交业务状态、幂等记录和 Outbox 事件。
4. 外部网络调用、LLM、DSH、TTS 不放在 SQLite 长事务中。
5. 采用“先记录 operation，再执行外部副作用，再记录 receipt”的 Saga/状态机模式。
6. 不确定外部副作用结果时标记 Unknown 并查询原执行 ID。
7. 事务失败时不推进 cursor、不发成功 receipt。
8. 外键、CHECK、UNIQUE 和应用层授权共同保证完整性。

## Repository

Repository 只封装持久化，不隐藏权限判断。每个查询必须带 owner_id 和目标角色范围。禁止暴露任意 SQL 给插件或模型。
