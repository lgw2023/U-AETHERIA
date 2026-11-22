# Mac ↔ iPhone Local Sync Protocol

**状态：Proposed protocol contract；不提供云同步。**  
**依据：** ADR-0020、ADR-0023、DEV-001、API/WebSocket、iOS Cache Schema Draft。

## 1. Authority and scope

Mac Host Core 是唯一权威写入者。iPhone 是配对客户端，可持有获准缓存和离线草稿。同步只在 Mac 与已配对 iPhone 之间进行，不包含云端 Core、Relay 或多用户协作。

## 2. 同步标识与当前字段映射

| 概念 | 当前字段/承载位置 | 不可混同 |
|---|---|---|
| 同步权威实例/恢复世代 | OpenAPI Meta.server_instance_id；iOS SQL 草案暂名 host_instance_id | 不是每次启动变化的 process_generation，也不是安装身份 installation_id |
| 事件来源组件实例 | Event Envelope.source.instance_id；Inbox 草案 source_instance_id | 不是客户端同步 cursor 或 Host 同步世代 |
| 事件身份 | Event Envelope.event_id | 不表示排序、数据库版本或已送达 |
| 已应用进度 | GET /events 的 next_cursor；客户端本地 cursor | 不因连接、收到一条消息或 delivery receipt 自动前进 |
| 快照身份 | snapshot_id / snapshot watermark（领域提案） | 当前 OpenAPI 尚无 snapshot/ACK 路由 |

物理列别名在 [OD-025](../implementation/open-decisions.md#od-025) 收敛，实例轮换、快照与 ACK 在 [OD-026](../implementation/open-decisions.md#od-026) 收敛。本文不凭别名认定现有 SQL 已实现全部同步字段。

## 3. Pairing bootstrap

1. Mac 创建短时单次 challenge，绑定 server_instance_id、expiry 和拟授权能力。
2. iPhone redeem challenge 并提交 installation/device proof。
3. Mac 展示双方设备身份和请求能力，用户明确批准。
4. Pairing Core 建立 Pairing，签发短期 session credential。
5. 客户端安全存储凭据；具体密钥协议/轮换机制待 Security Spike。
6. 服务端发放 snapshot manifest：server_instance_id、schema/API version、snapshot_id、snapshot watermark、permission scope 和 resource manifest。
7. iPhone 校验 manifest 后将 snapshot 写入本地缓存；完成事务后提交本地 cursor。

mDNS/Bonjour 仅发现服务，不作为身份认证或授权。以上为目标握手；当前 OpenAPI 仅包含部分 challenge/redeem/status 路由，缺少完整 proof、Host approval、配对前查询和凭据交付，见 [API 覆盖矩阵](../api/operation-idempotency-pagination-matrix.md)。

## 4. Snapshot protocol

Snapshot 用于首次配对、server_instance_id 改变、cursor 失效/过期、删除水位不连续、schema 不兼容或服务端要求重同步。

Snapshot 至少包含：
- server_instance_id、snapshot_id、schema_version、api_version；
- pairing_id、scope/capability summary；
- snapshot_watermark / cursor base；
- 数据分区清单、每分区版本/数量/摘要；
- tombstone watermark、permission revocation watermark；
- 可缓存资源清单（hash、size、license/channel eligibility）。

客户端流程：
1. 暂存 snapshot 到 staging namespace。
2. 校验所有分区和资源 hash。
3. 在本地事务应用数据、invalidations、watermarks 和 cursor base。
4. 原子切换 active cache generation。
5. 旧 generation 在成功切换后清理；失败可保留旧缓存以供恢复，但涉及撤权、删除水位或实例不连续时继续隔离受影响数据，不能把“保留文件”理解为允许继续展示。

## 5. Incremental event protocol

- 事件内容遵循 Event Envelope：event_id、event_type、schema_version、occurred_at、received_at、payload_hash、source 对象和 payload；授权范围按事件类型与已认证上下文验证。source_instance_id 是 Inbox 的物理列别名，不能添加为当前 envelope 字段。
- 同步 cursor 放在传输/分页包装中。当前 GET /events 返回页面 next_cursor；逐事件 cursor 与完整 WS 包装尚未冻结，不能声称 envelope 已有 scope/cursor 字段。
- event_id 是事实身份；cursor 是某个 Pairing/Host Instance 的恢复位置。
- 事件严格按服务端定义顺序交付；客户端不能假定全局时间戳能代替序列顺序。
- 同 event_id + 同 payload_hash：幂等忽略/返回已应用。
- 同 event_id + 不同 payload_hash：protocol conflict，暂停该流并请求诊断/快照，不覆盖首条。
- unknown schema version：不执行未知副作用；记录兼容错误并要求兼容客户端或快照。
- 客户端按事件应用顺序，在单个本地事务中提交缓存变更、inbox marker 和 cursor。
- cursor 仅在事务成功后推进；事务失败则重试同事件。
- 事件批次有大小限制和 backpressure；具体上限待性能测试。

## 6. Offline commands and drafts

离线可保存的命令必须显式标记为允许离线排队。默认仅支持无外部副作用的用户草稿和明确可安全重放的命令。屏幕观察、权限授权、成人同意、工具执行、主动投递、资源发布和删除操作不得离线盲目执行。

本地草稿与待提交命令是不同对象。未发送草稿在重连后继续留在本地；只有用户已明确点击提交且该 operation 获准离线排队，才进入后续恢复流程。不能从 pending_local 标签推断用户已授权自动发送。

目标 Pending Command 记录本地 command_id、逻辑 request_id、idempotency_key、payload_hash、character_id、created_at、适用版本、expires_at 和 status。本地队列记录不等同于 IPC Envelope；现有 iOS SQL 草案尚缺部分字段与 Unknown/过期映射，不能视为冻结队列。仅设备本地的偏好不进入此队列。重连时：
1. 先恢复 snapshot/events/tombstones；
2. 验证 Pairing 仍 active；
3. 检查命令是否过期、权限版本是否有效；
4. 以原 idempotency key 提交；
5. 若 expected_version 冲突，进入 Conflict，不自动覆盖；
6. 若 Operation Unknown，查询原 operation_id；
7. 记录结果 receipt，用户可查看并解决冲突。

## 7. Conflict policy

| Data type | Policy |
|---|---|
| Mac-authoritative Character/Persona/Memory/Relationship | Mac wins as current authority; client edits become proposals with base version, never blind overwrite |
| User local preferences explicitly device-local | Device-local, no cross-device merge unless opted in |
| Chat draft not yet submitted | Keep local; user may submit/discard |
| Same request retry | Idempotent replay returns original result |
| Memory correction/forget/delete | Tombstone/version precedence; no last-write-wins |
| Permission/Consent/Pairing revoke | Revocation wins; stale commands rejected |
| Avatar selection | Mac active binding wins; iPhone selection is pending proposal until confirmed |
| Resource cache | Content-addressed hash; re-download if mismatch |
| Concurrent user profile edit | 409/version conflict; show diff and require explicit resolution |

## 8. Revocation and offline device

Pairing revoke immediately invalidates server credentials and rejects subsequent business requests. An offline iPhone cannot receive remote wipe instantly. When the client learns that pairing was revoked, it locks affected protected cache before further display, clears the required cache/key material and requires re-pairing. How a revoked/pre-auth client obtains an authenticated revocation result must be defined with bootstrap security; it cannot depend on an ordinary event subscription that now rejects its credentials. Encryption-at-rest, offline cache lifetime and key destruction remain security decisions.

## 9. Backpressure and lifecycle

- Mac sleep/shutdown pauses event stream; no synthetic cursor advance.
- Reconnect performs handshake and cursor validation.
- Host instance change or DB restore triggers snapshot resync.
- App backgrounding on iPhone suspends sync according to OS lifecycle; no persistent background connection guarantee.
- Large asset download is separate resumable transfer, verified by hash; event stream carries metadata/reference only.
- Client clock is not trusted for authorization/expiry; server time governs server-side expiry.

## 10. Observability

Expose last_synced_at, server_instance_id, cursor status, pending command count, conflict count, last error code, revocation state and cache generation. Do not expose raw cursor as an editable user setting.

## 11. Acceptance

冻结前必须具备首次快照、增量追赶、重复事件、同 ID 不同 hash、cursor 回退、实例变化、客户端事务中断、Mac 离线、iPhone 后台、草稿重试、撤权、配对撤销与 tombstone 重同步的确定性 fixtures；当前矩阵中的这些场景仍为 Planned，不把要求写成已有测试结果。
