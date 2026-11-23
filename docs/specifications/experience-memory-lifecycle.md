# Experience 与 Memory 生命周期契约

**状态：Proposed；保留期限、自动晋升阈值和存储分层待 Spike 验证。**

## 1. 领域对象

- Experience：一次可追溯的互动/事件记录，保留参与者、时间、scope 和来源。
- Evidence：支持某个事实/反思的来源片段或资源引用。
- MemoryCandidate：模型/规则提出的记忆候选，尚非有效记忆。
- MemoryItem：Core 验证并提交的可检索记忆。
- ReflectionCandidate：基于有效经历的解释/总结候选。
- PersonaVersion：经策略验证提交的人格版本。
- Tombstone：遗忘/删除传播标记。

## 2. Memory 分类

| 类型 | 用途 | 晋升/更新原则 |
|---|---|---|
| Summary | 跨会话摘要 | 由有效来源生成；重算为新的候选版本，保留已提交版本与用户修正 |
| Fact | 可验证事实与偏好 | 保留主体、时间有效性和来源 |
| Reflection | 角色对经历的解释 | 明确标注为推断，不伪装事实 |
| Model | 用户/角色的自我与关系认知模型 | 推断性认知，受证据、scope 和人格字段策略约束；不是 LLM/Provider 模型，也不直接写 Core Persona |

Recent 是短期会话上下文层，Fact/Summary/Reflection/Model 是认知条目的用途类型，两者不处于同一分类轴。完整实体和类型定义以 [Memory Domain Model](../backend/memory-domain-model.md) 为准。

## 3. 候选 Schema

MemoryCandidate：candidate_id、owner_id、character_id、subject_actor_id、memory_type、content/summary、source_event_ids、evidence_refs、observed_at、received_at、valid_from/valid_until、confidence、importance、visibility_scope、permission_version、expected_memory_version、created_at、expires_at。

Core 验证主体归属、scope、证据可访问、权限仍有效、重复/冲突、时间有效性和用户纠正/遗忘状态。模型输出永远不是权威数据。

## 4. 冲突与时间

事实按 subject + predicate + scope + valid-time 识别冲突；新事实不自动覆盖旧事实。允许保留多个不同有效期的事实。用户明确纠正创建新版本并标记旧值 superseded。证据不足时保留候选或拒绝晋升。

## 5. 检索与上下文构建

Retrieval 先执行 Owner/Character/Actor/visibility/permission 过滤，再做关键词/语义召回和排序。DSH Context Builder 只接收已授权、未过期、未遗忘的投影；原始证据仅按明确需要和授权提供。每个注入片段带 memory_id/version/source refs，供审计和回归。

## 6. 遗忘/删除状态机

Requested → TombstoneCommitted → SourceSuppressed → DerivedSummaryInvalidated → SearchIndexPurged → CacheInvalidated → DSHContextGenerationRotated → ReceiptsVerified → Completed。

每一步返回 receipt。部分失败时显示清理中/需要重试，不显示 fully forgotten。遗忘与删除语义区分：Forget 让认知不再被使用；Delete Source 删除指定原始来源；完整删除按用户选择的影响范围执行。

## 7. 可重建数据

FTS、向量索引、摘要缓存和角色上下文缓存是可从有效源重建的派生数据。已提交的 Summary MemoryItem 仍是带版本、来源和用户修正的权威认知记录；重新总结须产生经验证的新版本，不能当缓存直接覆盖。重建必须读取 tombstone watermark；备份恢复先应用最新 tombstone/permission watermarks，再生成索引。

## 8. 验收

跨角色隔离、同名主体、时间冲突、纠正优先、重复候选去重、遗忘后索引重建、旧 DSH session 失效、删除回执、过期候选清理和源媒体默认不归档。

## M1.1 已实测阶段

本机 Memory Pipeline 已跑通 `Experience Source → Evidence → Pending → Review → Memory Version`。纠正关闭旧有效区间并追加版本。Forget 提交局部 Tombstone 和版本失效日志，新检索和上下文排除已知来源，原始对话仍可查。后续清理消费者、保留期、物理删除与备份水位继续按 OD-027 评审。[M1.1 实测](../implementation/m11-memory-pipeline.md)
