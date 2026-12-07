# Database & Sync Design Acceptance Matrix

涉及跨设备配对或同步的用例待连接方式选定后另订产品验收。本机数据与权限用例继续适用。

**状态：Planned design tests。** 只有在测试执行记录、版本、fixture 和结果被附加后才可改为 Passed。

| ID | Scenario | Expected result | Contract |
|---|---|---|---|
| DB11-T01 | Owner A character 与 Owner B child row 组合写入 | 复合 FK/事务校验拒绝 | Ownership Contract |
| DB11-T02 | Owner A Actor 被 Owner B Memory/Message 引用 | 写入失败并记录安全原因，不自动修正 owner | Relational Integrity |
| DB11-T03 | Character Actor 映射到 actor_type=external | 事务/触发器拒绝 | Identity Model |
| DB11-T04 | 同一角色不同 persona version | version 单调递增且唯一 | Migration/Persona |
| DB11-T05 | 同一 source_event_id 重放 | 领域效果只提交一次 | Inbox/Idempotency |
| DB11-T06 | 同 event_id 不同 payload_hash | protocol conflict，不覆盖首条 | Event Inbox |
| DB11-T07 | 同一 Idempotency-Key 同 payload 并发请求 | 只创建一个 Operation/副作用 | Idempotency |
| DB11-T08 | 同一 Idempotency-Key 不同 payload | 返回 conflict，不执行第二次 | API Contract |
| DB11-T09 | 相同幂等 key 在资源版本已推进后重放 | 返回原结果；新 key + stale If-Match 返回 409 | API Contract |
| DB11-T10 | Outbox 写入时领域事务回滚 | 两者一起回滚，不出现幽灵事件 | Outbox |
| DB11-T11 | Outbox 发布后进程崩溃 | 可重发；消费者幂等 | Event Reliability |
| DB11-T12 | Inbox 消费完成但 ack 丢失 | 重放不重复副作用 | Inbox |
| DB11-T13 | Forget 提交但 FTS 清理延迟 | 新检索立即过滤 tombstone | Deletion Matrix |
| DB11-T14 | 旧备份恢复且 tombstone watermark 更新 | 新水位先应用，旧记忆不复活 | Backup/Restore |
| DB11-T15 | Delete Character 与资源被其他角色共享 | 仅解除该角色引用，不误删共享资源 | Asset Lifecycle |
| DB11-T16 | 同一 asset package version 内容被覆盖 | 校验拒绝；版本不可变 | Asset Mapping |
| DB11-T17 | Mac Host instance_id 改变但旧 cursor 仍在 iPhone | 要求完整 snapshot resync | Sync Protocol |
| DB11-T18 | Snapshot 分区 hash 校验失败 | staging 丢弃，旧 active cache 保留 | Sync Protocol |
| DB11-T19 | iPhone 缓存数据应用成功但 cursor 写入失败 | 本地事务回滚或幂等重放，不跳过事件 | Sync Protocol |
| DB11-T20 | 同 event_id 同 hash 重放 | 已应用事件不重复变更 | Sync Protocol |
| DB11-T21 | 同 event_id 不同 hash | 暂停流并报告 protocol conflict | Sync Protocol |
| DB11-T22 | 若 OD-026 批准人格离线提案，iPhone 离线编辑 | 只保存本地提案，不显示 Mac 已保存；未发送草稿不自动重试 | DEV-001 |
| DB11-T23 | pending command 依赖的 permission_version 已过期 | 拒绝提交，不自动刷新旧授权 | Sync Protocol |
| DB11-T24 | Pairing revoke 时 iPhone 离线 | Host 立即拒绝旧凭据；客户端下次连接先清理再开放缓存 | Pairing |
| DB11-T25 | Pairing revoke 后旧 refresh credential 重放 | 认证失败，不发放新 session | Security |
| DB11-T26 | Migration 中途磁盘满/进程崩溃 | 原库保留，暂存库不激活 | Migration Policy |
| DB11-T27 | Migration 发现跨 Owner 孤儿行 | quarantine report，不静默重分配 | Migration Plan |
| DB11-T28 | Migration 重复执行 | 检测当前 schema/checksum，不重复损坏 | Migration Plan |
| DB11-T29 | DB 恢复但最新撤权水位不可获得 | 受影响角色隔离，不直接开放 | Deletion/Restore |
| DB11-T30 | WAL 中有已提交事务的备份恢复 | 数据完整且与资源 manifest 对账 | Backup/Restore |
| DB11-T31 | FTS/Embedding 从权威数据重建 | 已遗忘数据不重新出现 | Derived Data |
| DB11-T32 | 删除 tombstone 清理任务重试 | 幂等，receipt 可追踪，状态不回退 | Deletion Operation |
| DB11-T33 | iPhone 缓存 key 丢失/撤销 | 私密缓存不可读，需重新同步 | Security decision pending |
| DB11-T34 | iOS 后台挂起期间 event stream 断开 | 恢复前台后 cursor handshake，无后台实时保证 | Platform/Sync |
| DB11-T35 | 大资源下载中断 | 从受控 transfer checkpoint 恢复，最终 hash 校验 | Asset/Sync |

## Required evidence

每项测试记录：test ID、schema/migration version、macOS/iOS version、SQLite version、fixture seed、执行步骤、实际结果、日志/trace ID、状态（Planned/Blocked/Passed/Failed）和已知缺陷。没有执行证据不得标记 Passed。
