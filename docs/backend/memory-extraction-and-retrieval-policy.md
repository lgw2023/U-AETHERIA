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

## 9. AVA-A25 显式选段与版本召回

Core 根据同一有效会话内已完成且未撤回的 Owner 消息确定角色和主体。Owner 选一段完整语义，至多 1000 个 Unicode 码点、4096 个 UTF-8 字节。超限须重新选择。首版登记表为 `owner-extractive-zh-1`。

| 规范主题 | 可接受的本人陈述 |
| --- | --- |
| `preference.drink` | 饮品、口味和选择条件 |
| `preference.food` | 饮食和餐食偏好 |
| `interest.reading` | 阅读题材、材料及情境 |
| `preference.communication` | 对交流、回复或解释方式的偏好 |
| `schedule.workday` | 明确的工作日安排 |
| `schedule.routine` | 明确陈述的日常或每周惯例 |

模型可返回一项候选或 `no_candidate`。引用必须与选段完全一致。值最多 180 个码点，保留原陈述及条件，可略去已登记的中性开场。限定项最多六项，每项均须是值中的原文。Core 校验主题、字段、边界、权限和来源；重复键、额外字段、未知主题、超长结果、错误引用或来自模型的主体 ID 均使结果失效。命中原文只能验证出处，含义、主体、时间和条件仍由 Owner 审核。多项事实需分别选段。已知转述、假设、否定歧义、其他主体、敏感内容与控制模式受本机规则限制。该中文规则只能识别已登记的信号。

本机无信号保留在原 `memory_extractions` 账本。一次明确的辅助补提可以复用同一合法 Evidence，并在 `assisted_results` 关联 attempt、原提议、引用和限定条件。同源已有候选、拒绝或抑制决定时维持原裁决。候选在 A5 原队列审核，模型无写入 MemoryItem 的接口。审核修改保留 Owner 归属。同主体同主题同值按原机制去重，异值需要显式更新，旧版本保留有效区间。停止使用沿现有 tombstone 和来源链生效，未关联文本的语义遗忘仍属开放范围。

辅助生成或纠正的版本默认只供本机检索。准确版本的文字聊天同意回执和当前 A9 记忆类别许可同时有效时，Core 在相关性排序与前五项截取前过滤资格。接收方、角色、证据和权限须仍匹配。在线发送 `type/content`，本机 Manifest 留下版本、来源及用途回执。关闭用途、更换路由、失去来源或纠正会影响当前投影与派生回复。重新授权使用新回执。其他目的（人格、关系、情绪及主动互动）继续按各自的精确来源、规则和授权办理。

[原生操作](../ui-ux/screens/memory-center.md#从一句聊天中提出新记忆macos-a25) · [专项验收](../quality/avatar-a25-assisted-memory-acceptance.md)

## 10. AVA-A28 普通对话的本机相关性排序

`zh-topic-phrase-v2` 读取本轮输入。Core 在当前 Owner、角色、主体及用途下物化有效候选，再用本机词表评估。准确版本的用途回执、接收方绑定、来源有效性和观察类记忆的排除规则仍由同一个过滤入口执行。A6 预览沿用其接收方边界。

具体值的匹配分为 200 加命中词长度之和，已登记主题线索为 100，字面短语为 20 加词长。询问牛奶时，其他饮品单靠同属饮品无法取得主题分；询问工作日范围时，排班事实也可按主题命中。旧主题可按具体值或字面短语匹配。第一人称请求中若明示给孩子、伴侣或顾客挑选，本机也会抑制本人的偏好。并列取最近有效起点，再按稳定标识及版本排序。前五个正分版本进入原 Context Budget，按完整条目裁剪。普通聊天只发送获准的类型与原文。查询版本和所用引用保留在本机 Manifest。

检索输入上限 512 个码点，匹配正文上限 512 个码点，字面短语至多 16 个。单次最多物化 513 条允许版本，第 513 条用于发现超限，超限时省略自动记忆。资格查询另有 500,000 个 SQLite 虚拟机指令预算，按 1,000 条检测。管理界面的字面搜索、分页和准确版本的证据核对各走原入口。多义、复合句和未登记表达仍可能漏召回或误召回。使用质量、负例和性能数据见[专项评测](../quality/avatar-a28-memory-relevance-acceptance.md)。
