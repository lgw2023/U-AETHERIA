# Memory Extraction & Retrieval Policy

**Module:** MOD-04 · **状态：Proposed policy specification**  
**关联：** ADR-0004、ADR-0011；Memory Domain Model、Memory Pipeline、Context Orchestrator。

## 1. 目标

明确何时值得形成长期记忆、什么内容不能自动保存、如何处理冲突，以及本轮上下文如何安全检索。所有阈值和权重均待评测，不在此预设数值。

## 2. 哪些内容可以成为候选

候选来源：
- 用户明确要求记住的内容；
- 用户明确表达且有稳定主体的偏好/事实；
- 多次互动中出现、具有跨会话价值的稳定模式；
- 经授权观察到、对当前或未来交互有明确帮助的事件摘要；
- 角色自身经历、用户明确确认的共同约定或重要事件。

不应仅凭以下情况自动晋升：
- 一次性闲聊、随机玩笑或临时情绪；
- 模型生成的猜测、角色编造的回忆；
- 单次窗口切换、应用打开、空闲状态；
- 主体不明确或证据无法访问的描述；
- 未授权屏幕、录音、附件或 Provider 内容；
- 已撤回、已遗忘、已过期或超出当前 scope 的来源。

## 3. 候选评估维度

MemoryCandidate 可以携带 importance、confidence、recurrence、recency、stability、user_explicitness、future_utility、sensitivity 和 evidence_quality。它们用于评估，不等同于真伪概率或用户价值的客观分数。

Core 必须执行硬门槛：Owner/Character/Actor 正确、来源可访问、权限有效、scope 合法、未遗忘、时间有效、非重复、无未解决的用户纠正冲突。硬门槛失败时不得通过加权总分抵消。

## 4. 冲突决策

| 情况 | 处理 |
|---|---|
| 用户明确更正 | 创建新版本/纠正记录；旧值不再作为当前事实 |
| 时间变化 | 保留旧有效区间并创建新有效区间 |
| 两条来源矛盾 | 保留双方证据，标记 unresolved；必要时询问用户 |
| 主体不明确 | 保持候选，不归属给 Owner |
| Reflection 与 Fact 冲突 | 明确事实优先；Reflection 降级/失效 |
| 来源被遗忘或该用途授权撤回 | 相关候选和依赖项失效，重新验证；历史保留与后续用途分别判断 |
| 同事件重复提取 | 幂等去重，不重复晋升 |

## 5. 检索流程

1. 确定当前 owner、character、subject、conversation 和 scope。
2. 应用授权、可见范围、状态、有效期和 tombstone 过滤。
3. 从允许集合中执行关键词和可选语义召回。
4. 去重、合并同一事实版本，并处理矛盾。
5. 结合相关性、时效、重要性和证据质量排序。
6. 按本轮 Context Budget 裁剪；保留引用和记忆版本。
7. 输出给 Context Orchestrator 的只读 Projection。

不允许先从全局索引召回其他角色内容，再依靠 Prompt 或 UI 隐藏。检索索引必须支持按 owner/character/scope 约束，或由安全层保证等价隔离。

### 历史原文与整理后的记忆

用户要求回忆时，Core 可并行检索获准的历史原文和 MemoryItem。首路命中后仍评估另一路。两路各报告命中、无结果、超时或不可用，并在同一 Context Budget 内按相关性选择。原文保留时间、发言人和消息引用，记忆保留有效版本、证据引用与纠正状态。内容裁剪或某一路失败时保留相应标记，避免把部分结果解释为完整结论。用户纠正和 tombstone 过滤同时作用于两路。

向量身份包含模型版本和查询／文档编码版本。切换编码时将旧向量隔离，使用兼容索引或显式降级至关键词，在暂存索引完成验证后切换。验收覆盖一侧失败、两路冲突、无向量、索引重建以及旧来源撤回。见 [E2E-T24](../quality/end-to-end-acceptance-matrix.md#neko-定制衍生用例)。

## 6. 记忆的生命周期与用户控制

Recent/Summary/Fact/Reflection/Model 的认知用途、Experience/Evidence/Candidate/MemoryItem 的领域对象，以及 Forget/Delete 状态机，统一见 [Memory Domain Model](memory-domain-model.md) 和 [Experience/Memory Lifecycle](../specifications/experience-memory-lifecycle.md)。已提交 Summary 的版本/纠正记录不能当成临时摘要缓存随意丢弃重建。

用户可查看证据、纠正、忘记、删除、导出和调整自动记忆偏好。用户明确要求记住不意味着可忽略敏感类别、权限或法定保留要求；需遵循产品授权策略。

## 7. 评估方法

使用合成中文评测集，覆盖别名、代词、时间变化、同名主体、用户纠正、跨角色隔离、反思误判、撤权、遗忘、无向量降级。记录 Recall@K、Precision@K、wrong-subject rate、stale-memory leakage、correction persistence、index rebuild cost。先形成基线，再决定权重和门槛。

## 8. 验收

候选可解释、主体正确、用户纠正优先、scope 过滤前置、冲突保留、重复不晋升、撤权/遗忘后候选失效、重建索引不复活旧内容、无向量时有明确降级行为。

M1.1 使用本机显式选择的对话来源与闭集中文验证规则，提取后默认进入人工审核。角色发言和工具交互分别按来源种类校验。关键词在限定作用域和生命周期的 SQLite 集合上匹配，分页绑定权限版本与审核修订。可选 Memory Projection 排除同题下与明确 Fact 竞争的推断，正式调用优先级仍由 OD-006 评审。[评测及边界](../implementation/m11-memory-pipeline.md)
