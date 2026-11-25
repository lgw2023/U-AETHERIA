# M1.1 Memory Pipeline 初验

基于 `main` 的 `103f4d57`。Mac Core 负责授权、候选、人工审核、长期记忆和逻辑遗忘的权威写入。M1.1 运行于单本机 Owner，复用 M1.0 角色、对话和经历来源及 M0.2 运行时。合成中文规则在本机运行，推理链路验证使用回环合成 Provider。

## 从经历到候选

本机 Owner 通过 `memory_extract` 显式选择一个已有 `source_event_id` 并确认此用途。Core 检查角色、来源状态与当前权限版本，记录轻量 Evidence Reference 和发生/接收时间，再调用可替换 Extractor。当前 `local-chinese-rules` 记录 `model=none` 和 `rules_version=zh-fixture-1`，以闭集校验明确偏好、工作日、用户报告的共同互动、已验证工具回执、角色反思与自述模型。Core 独立核验候选形状和原始来源，保存 `Pending Review`。更换 Extractor 不授予写入 MemoryItem 的能力。每个来源提取一次，跨会话同主题、同主体和同值可共用候选，仍分别保留来源与明确记住请求标记。

“我喜欢咖啡”的发言 Actor 和主体都是 Owner。“我同事喜欢咖啡”的发言 Actor 是 Owner，候选主体为未解析 External Actor。Owner 可为当前角色确认独立的 External Actor ID，再在审核中关联该 ID。同名标签独立保存，第三人称不会自动归给 Owner。角色发言只产生受支持的 Reflection 或 Model，自述型 Model 不写入 Persona。受限样本仅保存占位和来源引用，原文留在对话历史。主体不明、权限过期、来源失效及受限信息无法通过审核晋升。

## 审核、检索与上下文

本机审核支持接受、拒绝、编辑和显式时间更新。审核记录绑定请求键、作用域、请求摘要、目标、执行 Actor 和结果，重试返回原回执。冲突候选展示现有记忆版本或互斥来源。显式时间更新保留旧有效期，纠正追加优先版本，旧候选需满足原版本前置条件。审核通过的候选才由 Core 生成或关联 MemoryItem。

关键词检索先物化 Owner/Character/Subject/Scope、生命周期、权限与证据均有效的集合，再做精确/字面匹配和稳定排序，以有效起点、ID 与版本断开并列。检索支持角色、主体、类型、时间范围、可见范围和状态过滤。分页游标绑定过滤条件、权限版本和审核修订。审核和证据查询可按序继续。向量召回保持可替换边界，本轮使用 SQLite 字面检索。

独立 Memory Projection 验证当前 Conversation、Subject 和权限版本，返回已审核有效的 MemoryItem、类型、版本和最小证据引用。明确 Fact 优先于同主题推断，Reflection 仍带独立类型。此投影供本机验证，现有 DSH prompt 默认无长期记忆区块，8,192 保守估算上限沿用 M0.2。

## SQLite 与遗忘

编号 `004.sql` 将运行库从 v3 原地升级到 v4。迁移增加复合归属约束、主体、Evidence、Candidate、Item/Version、Review、Source Link、Tombstone 与 Invalidation。已有身份、操作、历史、快照及历次 Experience Source ID 保留。迁移不批量授权或提取旧来源。注入 SQL 故障验证事务回滚至 v3，成功升级后旧版按较新 Schema 拒绝启动。回退旧版使用升级前备份。[实际迁移](../../aetheria_m0/migrations/004.sql)

Forget 回执为 `suppressed_local`。事务记录 Tombstone、来源抑制和受影响版本的 Invalidation。新检索、独立 Projection 和后续 DSH 历史投影排除受影响内容及已知来源回合，阻断已知来源重复提取，原始对话继续可查。当前语义按来源关联和同角色、主体、主题生效。未获授权或未关联的历史文本不做全文语义扫描。已发送的 Prompt 和备份、跨设备、外部存储的完整清理仍由 OD-027 决策。

## 中文评测

24 条合成案例含第一/第三人称、共同互动、模型猜测、受限内容、明确记住、跨会话重复、别名和时间表达。18 条有预期候选，实际发出 15 条（含一个复用），14 个唯一候选。

| 指标 | 结果 |
| --- | ---: |
| Wrong-subject rate，按发出候选 | 0 / 15 |
| Duplicate rate，逐条重试与跨会话复用 | 0 / 24 |
| Evidence coverage，按发出候选及对应来源 | 15 / 15 |
| 预期候选召回 | 15 / 18（83.3%） |

审核结果为 10 个接受结果（含一次复用）、1 个拒绝、3 个受限门槛阻断及 1 个主体不明阻断。别名「拿铁」、口语第三人称和「上周还喜欢」是三条未命中用例。数字只描述当前闭集语料，通用事实提取、别名解析和敏感分类需要更广语料验证。[中文数据](../../m0/tests/memory_zh_cases.json) · [评测记录](../../m0/evidence/m11-memory-evaluation.json)

## 实测与复现

- macOS 26.5.1 arm64，Python 3.12.13，Node 26.3.0，DSH 0.2.2-rc.5。真实 Host、Core、DSH 配合本地合成 Provider，从已提交发言提取、接受、拒绝、纠正并逻辑遗忘。分别强杀三种进程，重启后核对 Candidate、Item 和 Review。v3→v4 保持同一文件和经历 ID，legacy/unassigned 无法提取。核对 Provider 实际收到的两次快照，已审核 Memory 默认不注入，Forget 后已关联的旧来源被排除，正式对话仍可查。[macOS 脱敏运行记录](../../m0/evidence/m11-memory-macos.json)
- 本地 contracts 检查 继续执行 SQLite 迁移/回滚、Owner/Character/Actor 外键负向、冲突、分页、权限、审核和合成中文评测。macOS M0/M0.1/M0.2/M1.0 独立真链路，以及原有持久层基准分别重跑。[启动与复现](../../m0/README.md#m11-本机记忆流程)

M1.2 可以消费经审核又可失效的受限 Memory Projection。默认自动晋升、敏感与推断处理分别由 OD-002 评审，真实注入优先级和预算按 OD-006，物理删除和保留期限按 OD-027。公开 REST 和 IPC Registry 的审核/证据等扩展仍经 OD-021 对齐。
