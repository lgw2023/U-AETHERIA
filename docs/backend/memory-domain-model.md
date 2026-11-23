# Memory & Experience Domain Model

**Module:** MOD-04 · **状态：Proposed domain specification**  
**关联：** ADR-0004、ADR-0011、ADR-0014；MEM-001、MEM-002；Identity、Conversation、Perception、Personality。

## 1. 目标

定义角色如何将互动与授权观察转化为可追溯、可检索、可纠正和可遗忘的认知。Memory 不是聊天全文的别名，也不是模型 Prompt 的永久文本。

## 2. 两套分类不能混用

现有文档包含两套不同分类，需明确用途：

**认知用途层（ADR-0004）：**
- Recent：近期原文/短期会话连续性。
- Summary：阶段性总结，带原文引用和适用区间。
- Fact：有来源、主体和有效期的事实/偏好。
- Reflection：基于经历的解释或推断，必须标注推断性质。
- Model：用户与角色的自我/关系认知；其内容受人格字段策略约束。

Recent 是上下文层，不必写成持久 MemoryItem。Summary 经验证提交后是带版本、来源和用户纠正记录的权威 MemoryItem；临时摘要缓存/索引才是可重建投影。Model 是认知模型，不能与 LLM 模型或 Provider 混称。

**领域对象/生命周期层：**
- Experience：发生过的互动或事件。
- Evidence：支持某项候选的来源片段或引用。
- MemoryCandidate：待验证的提取结果。
- MemoryItem：Core 已提交的记忆。
- ReflectionCandidate：待验证的解释。
- Tombstone：遗忘/删除传播标记。

前者描述“记忆承担什么认知用途”；后者描述“数据以什么对象和状态流转”。不能将两套分类当成同一层级的五张表。

## 3. 记忆形成闭环

Conversation / Authorized Observation → Experience → Evidence References → Extraction Candidate → Validation → MemoryItem → Retrieval Projection → Context Use → Correction / Forget / Delete。

每一步都保留来源、主体、scope、时间和版本。未经 Core 验证的 Candidate 不得进入长期记忆、人格、关系或 DSH 权威上下文。

## 4. Experience 结构

Experience 至少表达：
- experience_id、owner_id、character_id；
- event/source_event_id、event_type；
- actor_id、subject_actor_id、participant_refs；
- occurred_at、received_at、valid_time（适用时）；
- scope_id、visibility_scope、sensitivity；
- permission_version、source_type、source_ref；
- delivery/interaction receipt（适用时）；
- status、version、created_at。

Experience 记录“发生了什么”；Memory 是从一个或多个 Experience 提炼的认知。已提交的角色发言可以作为“角色表达过该内容”的经历，但发言中的模型猜测不是外部事实证据。消息已提交、用户已看到和双方达成约定分别记录；不得把自身生成内容循环当成新的独立证据。

M1.0 的 `experience_sources` 已覆盖用户发言、已提交角色发言和有持久回执的受控交互，保存稳定来源与发言者或执行者。未解析的发言主题留空，Core 以角色作用域组装和查阅；跨重启保留原始 ID。事实提取、候选评审与晋升在 M1.1 分别实施。[经历来源实测](../implementation/m10-identity-conversation.md#经历来源和上下文)

## 5. Evidence 结构

EvidenceRef 至少包含 evidence_id、source_event_id、source_type、source_locator、actor/subject、observed_at、received_at、scope、permission_version、content_hash（适用时）、visibility_status。

EvidenceRef 尽量指向最小必要片段，不复制整段敏感原文。原始截图/录音是否保留由独立授权与保留策略决定；摘要存在不代表原媒体必须长期保存。

## 6. MemoryItem 结构

MemoryItem 至少包含：
- memory_id、owner_id、character_id、subject_actor_id；
- memory_type（Fact/Summary/Reflection/Model 等认知用途）；
- predicate/topic 与 content/summary；
- source_event_ids、evidence_refs；
- observed_at、received_at、valid_from、valid_until；
- confidence、importance（数值标定待评测）；
- visibility_scope、sensitivity、permission_version；
- version、status、supersedes/superseded_by；
- created_by、created_at、updated_at、expires_at（如适用）。

事实陈述、用户明确偏好、角色推断和角色自我模型必须可区分。Reflection 不能在 UI 或 DSH Context 中伪装为 Fact。

## 7. 主体、范围与时间

- subject_actor_id 表示“这条认知说的是谁”，不是谁说了这句话。
- scope/visibility 在召回前过滤，不能只在最终展示时隐藏。
- valid time 表示事实在现实中适用的时间；transaction time 表示系统何时收到/记录。
- 时间变化事实保留多个有效区间；新值不无痕覆盖旧值。
- 主体不确定、证据冲突或授权不明时，候选保持 pending/rejected，不猜测归属。

## 8. 冲突类型

至少区分：
1. 同一事实的时间更新：旧值结束有效期，新值开始有效期。
2. 用户明确纠正：用户纠正建立优先版本，旧候选不能覆盖。
3. 证据互相矛盾：保留来源和有效范围，必要时标记 unresolved。
4. 主体冲突：不同 Actor 的事实不能合并。
5. Scope 冲突：private conversation 的内容不能自动进入 shared workspace。
6. 推断与事实冲突：推断不得覆盖明确事实。
7. 影响该用途的授权撤回/遗忘：相关来源使用失效，依赖候选重新验证；关闭采集不自动删除另行获准保存的历史。

## 9. 质量与检索边界

Retrieval 顺序：授权与主体过滤 → 生命周期/有效期过滤 → 候选召回 → 去重与冲突处理 → 相关性/时效/证据排序 → Context Budget 裁剪 → 附带来源引用。关键词、语义和混合权重不在本规格定值，沿用 ADR-0004 的比较评估方法。

## 10. 验收

覆盖主体错配、同名角色、时间有效性、矛盾事实、用户纠正优先、Reflection 不冒充 Fact、scope 过滤前置、授权撤回、遗忘后重建索引、旧 DSH session 失效和原始媒体不默认归档。

## M1.1 本机实现

SQLite v4 以 M1.0 Experience Source 为权威原文。Evidence 保存最小来源引用与本次用途权限，候选保存可审查内容与来自多个对话的 Evidence。MemoryItem 按角色、主体、类型和主题持有独立版本，人工审核和修正关联 Owner Actor、原请求和来源版本。External Actor 在本机由 Owner 显式确认，作用域限定到当前角色。Forget 对已知来源及相关版本写入抑制与失效记录。[领域实现与评测](../implementation/m11-memory-pipeline.md)

M1.2 通过精确的 Memory Projection 查询已审核、当前有效的 Fact 和 Summary，成长用途需另行显式同意。成长证据关联精确 MemoryVersion Source Link 与原始 Experience，借此在纠正、遗忘或撤权后重新判断人格字段是否有效。[人格证据链](../implementation/m12-personality-growth.md#本机写入与证据)
