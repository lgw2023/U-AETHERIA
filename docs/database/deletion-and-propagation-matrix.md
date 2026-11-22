# Data Correction, Forgetting, Deletion & Propagation Matrix

**状态：Proposed lifecycle contract；保留期限和不可删除例外仍待确认。**  
**依据：** ADR-0011、ADR-0008、ADR-0020、ADR-0023；Data Lifecycle、Retention Policy、Memory Domain Model。

## 1. Operation semantics

| Operation | Meaning | Source data | Derived data | Identity |
|---|---|---|---|---|
| Clear View | 清空当前 UI 展示/滚动位置 | 不变 | UI projection 可丢弃 | 保留 |
| Clear Context | 结束当前会话上下文/轮换 DSH session | 历史消息按策略保留 | 当前 Context Snapshot/session cache 失效 | 保留 |
| Correct | 用户修正事实或记忆内容 | 建立新版本/纠正记录，旧版本标记 superseded | 摘要/索引/Context 重新生成 | 保留 |
| Forget | 角色不再使用指定认知及依赖推断 | 建立 tombstone/forget marker；原文是否删除由用户选择和策略决定 | 相关 Reflection/Summary/FTS/Embedding/Context 失效 | 保留 |
| Delete Source | 删除指定消息/观察/附件等原始来源 | 按用户范围删除或隔离原记录 | 依赖项重新评估；不可证明独立的派生认知一并失效 | 保留 |
| Delete Memory Item | 删除特定记忆记录 | 删除所选 MemoryItem 或保留最小 tombstone | 相关检索/摘要缓存清理 | 保留 |
| Archive Character | 停止新回合/主动行为，保留历史 | 保留 | 主动/上下文 projection 停止 | 保留，可恢复 |
| Delete Character | 删除角色及用户选择范围内数据 | 进入删除 operation/tombstone 流程 | 清理关系、索引、资源引用、缓存和备份水位 | 不可复用；墓碑防复活 |
| Revoke Pairing | 设备失去访问授权 | Mac 权威角色数据不变 | 客户端受保护缓存下次可达时清理 | 保留 Owner/Character |
| Uninstall Asset | 移除资源包 | 角色认知/消息不变 | 先替换绑定，再删除文件/缩略图 | 保留 Character |

## 2. Dependency graph

删除/遗忘传播必须沿来源依赖关系执行，而不是只删除一张表：

Source Message/Observation/Media
→ Experience / EvidenceRef
→ MemoryItem / Summary / Reflection
→ Persona/Relationship/Goal candidate or committed version (if provenance-dependent)
→ FTS/Embedding/thumbnail
→ Context Snapshot / DSH Session projection
→ iPhone cache / notification preview / pending queue
→ Backup restore watermark.

传播时按依赖强度处理：
- Direct source: 直接删除/遗忘的目标。
- Derived dependent: 可从来源重建的摘要/推断/候选；必须失效或重新验证。
- Independent confirmed state: 只有在有独立证据和明确规则时才可保留；必须保留 provenance，不能假设独立。
- Audit/tombstone: 仅保留阻止复活和证明操作状态所需的最小元数据。

## 3. Propagation state machine

Requested → Authorized → Tombstone Committed → New Reads Blocked → Derived Invalidation → Context/Session Invalidation → Device Sync Pending → Backup Watermark Applied → Cleanup Verified / Partial Failure.

- Tombstone Committed 后，新检索/Context 必须先过滤。
- 旧索引可以异步物理清理，但不能继续提供结果。
- DSH 旧 session 不能成为权威；轮换/清理失败时不得把旧上下文注入新回合。
- iPhone 重连时先同步/应用所需 tombstone，再开放受影响的私有投影；不能为了阻止旧内容读取而同时阻断清理通知通道。本地离线缓存有效期与撤销行为由 Pairing/Cache policy 定义。
- 备份不能在恢复时覆盖较新的 tombstone watermark。
- 删除/遗忘完成状态必须定义 required consumers；可选设备离线时可标记 partial/pending，而不是假报所有副本完成。

## 4. Operation and receipts

DeletionOperation 建议记录 operation_id、owner_id、target_type/id、scope、requested_by、expected_version、tombstone_id、policy_version、required_consumers、completed_consumers、failed_consumers、backup_watermark、status、created_at、completed_at。

这是领域操作模型。当前 OpenAPI Operation 只有总体 status、结果引用和时间等基础字段，尚无完整 required_consumers/逐阶段回执；Partial Failure、Cleanup Pending 不得直接当作当前 HTTP status，映射缺口见 [OD-021](../implementation/open-decisions.md#od-021)。

每个消费者 receipt 记录 consumer_id、target_ref、watermark/version、status、processed_at、error_code。不得在普通日志写被删除的正文或摘要。

### 消息单删与批量删除提案

1. 预览所选消息、所属角色、可定位的媒体及预期清理范围。单条是同一流程的一项选择。新操作按 owner、character、conversation、message_id 和预期版本核对整组选项，去掉重复 ID。同文消息各有独立身份。任何选项陈旧或越权时拒绝整批提交。
2. Core 在同一事务写入已接受目标的 tombstone、一个 operation 和相应 Outbox。已授权的同幂等键、同一规范化目标集合返回原操作，顺序变化不影响集合身份。同键改选其他目标返回冲突。
3. 提交后拒绝目标的新读取，撤下消息与证据投影，停止关联回放，作废可能继续使用目标的回合和上下文代次。用剩余合规上下文开启新回合。外部工具状态继续对账。
4. 各消费者按同一 operation 重试清理，覆盖历史与近期窗口、搜索索引、依赖记忆、关联录音、DSH 投影及已配对缓存。共享媒体先解除该消息引用，剩余有效引用都清除后再回收资产。离线设备等待同步确认，外部接收方按可核实的处理状态报告。
5. 旧档身份经导入映射确认后可参与同一流程。身份无法对齐的记录进入迁移隔离预览。是否提供仅删除隔离归档项的操作及其回执，见 [OD-021](../implementation/open-decisions.md#od-021)；批次/版本/幂等约束见 [OD-022](../implementation/open-decisions.md#od-022)，iPhone 发起与离线资格见 [OD-026](../implementation/open-decisions.md#od-026)。

对应 [E2E-T22 和 T23](../quality/end-to-end-acceptance-matrix.md#neko-定制衍生用例)。

## 5. Backup and restore ordering

1. 将恢复包导入隔离目录。
2. 校验格式、数据库和资源 hash。
3. 获取当前权威 tombstone/permission watermarks（若当前主机/来源可用）。
4. 先合并更高水位，再重建索引和 Context。
5. 对账离线客户端、DSH session、通知预览和待处理操作。
6. 只有验证不复活后才开放角色。
7. 无法获得最新水位时，对受影响角色保持隔离，不以旧备份推断“没有删除”。

## 6. Open decisions

- 聊天原文保留期限及 Forget 是否仅隐藏认知、还是同步删除源文本；
- 角色删除的默认范围和可撤销窗口；
- 备份中 tombstone 的保留期限与跨设备合并；
- 第三方 Provider 已接收数据的删除请求/合同边界；
- 诊断日志、通知预览和 OS 缓存的删除范围；
- 用户离线设备何时必须重新配对/擦除缓存。

## 7. Acceptance

区分 Clear View/Context/Correct/Forget/Delete；新检索先过滤 tombstone；旧索引重建不复活；DSH 旧 session 不注入；客户端缓存/cursor 原子清理；备份恢复先应用最新水位；partial failure 不伪装 completed；Character ID 不因 Archive/恢复改变。
