# Mac ↔ iPhone Local Sync Protocol

**状态：Proposed protocol contract；不提供云同步。**  
**依据：** ADR-0020、ADR-0023、DEV-001、API/WebSocket、iOS Cache Schema Draft。

## 1. Authority and scope

Mac Host Core 是唯一权威写入者。iPhone 是配对客户端，可持有获准缓存和离线草稿。同步只在 Mac 与已配对 iPhone 之间进行，不包含云端 Core、Relay 或多用户协作。

## 2. Pairing bootstrap

1. Mac 创建短时单次 challenge，绑定 host_instance_id、expiry 和拟授权能力。
2. iPhone redeem challenge 并提交 installation/device proof。
3. Mac 展示双方设备身份和请求能力，用户明确批准。
4. Pairing Core 建立 Pairing，签发短期 session credential。
5. 客户端安全存储凭据；具体密钥协议/轮换机制待 Security Spike。
6. 服务端发放 snapshot manifest：host_instance_id、schema/API version、snapshot_id、snapshot watermark、permission scope 和 resource manifest。
7. iPhone 校验 manifest 后将 snapshot 写入本地缓存；完成事务后提交本地 cursor。

mDNS/Bonjour 仅发现服务，不作为身份认证或授权。

## 3. Snapshot protocol

Snapshot 用于首次配对、host_instance_id 改变、cursor 失效/过期、删除水位不连续、schema 不兼容或服务端要求重同步。

Snapshot 至少包含：
- host_instance_id、snapshot_id、schema_version、api_version；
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
5. 旧 generation 在成功切换后清理；失败则保留旧缓存并报告 sync failed。

## 4. Incremental event protocol

- 事件带 event_id、event_type、schema_version、occurred_at、received_at、payload_hash、source_instance_id、scope 和 cursor。
- event_id 是事实身份；cursor 是某个 Pairing/Host Instance 的恢复位置。
- 事件严格按服务端定义顺序交付；客户端不能假定全局时间戳能代替序列顺序。
- 同 event_id + 同 payload_hash：幂等忽略/返回已应用。
- 同 event_id + 不同 payload_hash：protocol conflict，暂停该流并请求诊断/快照，不覆盖首条。
- unknown schema version：不执行未知副作用；记录兼容错误并要求兼容客户端或快照。
- 客户端按事件应用顺序，在单个本地事务中提交缓存变更、inbox marker 和 cursor。
- cursor 仅在事务成功后推进；事务失败则重试同事件。
- 事件批次有大小限制和 backpressure；具体上限待性能测试。

## 5. Offline commands and drafts

离线可保存的命令必须显式标记为允许离线排队。默认仅支持无外部副作用的用户草稿和明确可安全重放的命令。屏幕观察、权限授权、成人同意、工具执行、主动投递、资源发布和删除操作不得离线盲目执行。

每个 Pending Command 保留 command_id、request_id、idempotency_key、payload_hash、character_id、created_at、expected_version、permission_version、expires_at、status。重连时：
1. 先恢复 snapshot/events/tombstones；
2. 验证 Pairing 仍 active；
3. 检查命令是否过期、权限版本是否有效；
4. 以原 idempotency key 提交；
5. 若 expected_version 冲突，进入 Conflict，不自动覆盖；
6. 若 Operation Unknown，查询原 operation_id；
7. 记录结果 receipt，用户可查看并解决冲突。

## 6. Conflict policy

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

## 7. Revocation and offline device

Pairing revoke immediately invalidates server credentials and all future Host requests. An offline iPhone cannot receive remote wipe instantly. On next connection it must receive revocation before any cached private data is made available; clear protected cache/key material and require re-pairing. Exact encryption-at-rest and key destruction mechanisms remain a security decision.

## 8. Backpressure and lifecycle

- Mac sleep/shutdown pauses event stream; no synthetic cursor advance.
- Reconnect performs handshake and cursor validation.
- Host instance change or DB restore triggers snapshot resync.
- App backgrounding on iPhone suspends sync according to OS lifecycle; no persistent background connection guarantee.
- Large asset download is separate resumable transfer, verified by hash; event stream carries metadata/reference only.
- Client clock is not trusted for authorization/expiry; server time governs server-side expiry.

## 9. Observability

Expose last_synced_at, host_instance_id, cursor status, pending command count, conflict count, last error code, revocation state and cache generation. Do not expose raw cursor as an editable user setting.

## 10. Acceptance

First pair snapshot, incremental catch-up, duplicate event, same ID/different hash, cursor rollback, host instance change, client transaction crash, Mac offline, iPhone background, pending draft retry, permission revoke, Pairing revoke and tombstone resync all have deterministic fixtures.
