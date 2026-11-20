# 陪伴认知领域术语表

**状态：Proposed canonical glossary。** 当不同文档出现不同表达时，先按本表理解；若需改变语义，更新本表并同步模块规格。

| 术语 | 规范含义 | 不应混淆 |
|---|---|---|
| Owner | 本地资料所有者/数据归属根 | OS 用户名、角色 |
| Character | 有稳定身份的陪伴角色 | 模型、Prompt、Live2D 文件 |
| Actor | 事件行为主体 | 被描述对象 |
| Subject Actor | 记忆/关系所描述的主体 | 说话者/事件执行者 |
| Experience | 可追溯的已发生事件 | Memory、模型输出 |
| Evidence | 支持认知候选的来源引用 | 独立事实本身 |
| Memory Candidate | 待 Core 验证的记忆提议 | 已提交记忆 |
| Memory Item | Core 验证提交的记忆认知 | 原始对话 |
| Fact | 带主体、来源和有效时间的事实/偏好 | 推断 |
| Reflection | 对经历的解释或推断，必须标明性质 | Fact |
| Persona | 角色长期自我定义与性格状态 | 当前情绪 |
| Core Persona | 核心价值观、核心性格、自我定义和边界 | Character Identity |
| Mutable Trait | 可依据经历变化的习惯、兴趣、偏好或表达方式 | Dynamic State |
| Dynamic State | 短期情绪、精力、社交意愿等状态 | 长期人格 |
| Relationship | 角色对特定 Actor/scope 的关系认知 | Permission、Consent |
| Consent | 某参与者对特定目的/范围的当前同意状态 | 关系亲密度 |
| Permission | 对采集、处理、保存、外发或投递等用途的授权 | OS 权限单项状态 |
| Goal | 角色或用户希望持续推进的目标 | 已接受的现实任务 |
| Commitment | 双方明确约定的事项 | 单方面模型推测 |
| Task/Operation | 需要执行并有状态/回执的动作 | 角色愿望 |
| Projection | 为某消费者生成的受限只读状态视图 | 权威领域数据 |
| Context Snapshot | 某一回合实际注入 DSH 的版本化上下文 | 长期记忆库 |
| Delivery Receipt | 内容实际显示/播放/送达的回执 | 已读/已理解 |
| Tombstone | 阻止被遗忘/删除数据复活的传播标记 | 普通软删除标志 |

## 认知分类与领域对象的关系

ADR-0004 的 Recent、Summary、Fact、Reflection、Model 是记忆的认知用途分类；Experience、Evidence、Candidate、MemoryItem、Tombstone 是领域对象与生命周期概念。两组分类正交，不可互相替代。

## 角色认知的四种主体视角

- Self Model：Character 对自身身份、人格和目标的认知。
- User Model：Character 对 Owner 的事实、偏好和边界认知。
- Relationship Model：Character 对 Character↔Actor 关系的认知。
- Context/World Model：当前对话、任务和授权环境的有限摘要。

各视角必须保留 subject、scope 和 evidence provenance。
