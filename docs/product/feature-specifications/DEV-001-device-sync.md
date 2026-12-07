# DEV-001 Mac/iPhone 配对与同步

- Status: Deferred
- Priority: P0（原追踪顺序，当前发布暂缓）
- Platforms: macOS / iOS
- ADR: 0021, 0022, 0023

局域网设备发现与直连已退出产品范围，包括通过 Bonjour 发现以及按局域网地址直连。未来如需配对或同步，先确定连接方式、用户入口与数据范围，再制定安全和验收要求。以下内容供届时评审使用。

## 目标
iPhone 访问 Mac 上同一角色；Mac 离线时可浏览缓存和保存草稿。

## 权威
Mac Core 唯一权威写入。iPhone 缓存和草稿不等于角色状态更新。

## 配对
Mac 创建短时挑战；iPhone 提交设备证明；Mac 用户确认；创建 Pairing；凭据进入 Keychain。

## 同步
cursor 只在缓存事务提交后前进。未发送草稿保留在本地，重连不自动发送。用户已明确提交、且按 [OD-026](../../implementation/open-decisions.md#od-026) 获准离线排队的命令保留原 request_id/idempotency_key；恢复时先重验权限、版本和有效期，已发送但结果未知时先查询原操作。人格、记忆、关系和授权冲突不能 last-write-wins。

## 后续评审的验收候选
未配对设备无法读取；撤销凭据失效；Mac 离线显示 pending_local；重连后重复提交不重复效果；host instance 变化触发快照重同步。

## 同步语义

- Snapshot 用于初次配对、Host instance 变化和 cursor 不可恢复。
- Incremental Events 用于常规追赶；事件应用与 cursor 前进必须在客户端同一事务提交。
- Offline Draft 是尚未发送的内容，须由用户明确提交；只有获准排队/重试的已提交命令才保留原 request_id/idempotency_key、版本前置条件与有效期。草稿与命令都可显示 pending_local，但不因此获得自动发送资格。
- Conflict 不允许 last-write-wins 覆盖人格、记忆、关系和权限；进入用户解决或重新拉取。
- Pairing revoke 后 Host 立即拒绝新请求；客户端下次连接清理授权缓存。

## 状态与错误

Unpaired、Awaiting Approval、Paired、Connecting、Syncing、Offline、Pending Local、Conflict、Revoked、Cache Cleanup。Host 不可达不等于配对撤销；服务端 401/403/410 的处理应与网络超时区分。

## 关联规格

平台边界见 [Capability Matrix](../../platforms/capability-matrix.md)；进程生命周期见 [Lifecycle](../../architecture/lifecycle.md)；安全协议见 [Device Pairing](../../security/device-pairing.md)。


## 详细协议与数据边界

Mac 权威同步、Snapshot/Incremental Event、离线命令、冲突和 Pairing revoke 语义见 [Mac ↔ iPhone 同步设计记录](../../database/mac-iphone-sync-protocol.md)。实体/缓存映射见 [Production Entity-to-Table Mapping](../../database/production-entity-table-map.md)。对应验收见 [Database & Sync Acceptance Matrix](../../quality/database-sync-acceptance-matrix.md)。
