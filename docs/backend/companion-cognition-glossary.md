# 陪伴认知领域术语表

**状态：Proposed canonical glossary。** 本表统一认知领域名词；它不覆盖已确认 ADR，也不把候选默认值变成产品承诺。概念权威、冲突处理和联动更新规则见 [文档协同规范](../implementation/documentation-coordination.md)。

| 术语 | 规范含义 | 不应混淆 |
|---|---|---|
| Owner | 本地资料所有者/数据归属根 | OS 用户名、角色 |
| Character | 有稳定身份的陪伴角色 | 模型、Prompt、Live2D 文件 |
| Character Identity | 稳定 character_id 及由 Identity 管理的基本资料 | 可版本化 Persona、可替换 Presentation |
| Actor | 事件行为主体 | 被描述对象 |
| Subject Actor | 记忆/关系所描述的主体 | 说话者/事件执行者 |
| Experience | 可追溯的已发生事件 | Memory、模型输出 |
| Evidence | 支持认知候选的来源引用 | 独立事实本身 |
| Memory Candidate | 待 Core 验证的记忆提议 | 已提交记忆 |
| Memory Item | Core 验证提交的记忆认知 | 原始对话 |
| Summary Memory | 经验证提交、带来源/版本/纠正记录的总结类 MemoryItem | 可丢弃并重建的摘要缓存 |
| Fact | 带主体、来源和有效时间的事实/偏好 | 推断 |
| Reflection | 对经历的解释或推断，必须标明性质 | Fact |
| Persona | 角色长期自我定义与性格状态 | 当前情绪 |
| Core Persona | 核心价值观、核心性格、自我定义和边界 | Character Identity |
| Mutable Trait | 可依据经历变化的习惯、兴趣、偏好或表达方式 | Dynamic State |
| Dynamic State | 短期情绪、精力、社交意愿等状态 | 长期人格 |
| Field Lock | 禁止字段被自动演化改写的用户控制 | visibility_scope；锁定不等于隐藏 |
| Relationship | 角色对特定 Actor/scope 的关系认知 | Permission、Consent |
| Consent | 某参与者对特定目的/范围的当前同意状态 | 关系亲密度 |
| Permission | 对采集、处理、保存、外发或投递等用途的授权 | OS 权限单项状态 |
| Goal | 角色或用户希望持续推进的目标 | 已接受的现实任务 |
| Commitment | 有明确承诺者、内容和成立依据的承诺；区分用户个人约定、角色承诺表达与共同约定 | 模型推测、已执行任务 |
| Shared Commitment | 双方明确表达，或用户明确请求并由角色接受且具备相应送达依据的共同约定 | 单方承诺、提醒设置或只有消息持久化 |
| Task/Operation | 需要执行并有状态/回执的动作 | 角色愿望 |
| Projection | 为某消费者生成的受限只读状态视图 | 权威领域数据 |
| Context Snapshot | 某一回合实际注入 DSH 的版本化上下文 | 长期记忆库 |
| Committed Message | 已写入 Conversation 的消息版本 | 文字已显示、音频已播放、双方已达成承诺 |
| Delivery Receipt | 内容实际显示/播放/送达的回执 | 已读/已理解 |
| Reminder | 用户设定的时间任务或到期意图 | 文字、通知、语音等实际投递渠道 |
| Tombstone | 阻止被遗忘/删除数据复活的传播标记 | 普通软删除标志 |

## 认知分类与领域对象的关系

ADR-0004 的 Recent、Summary、Fact、Reflection、Model 是认知用途/上下文层次；Experience、Evidence、Candidate、MemoryItem、Tombstone 是领域对象与生命周期概念。Recent 表示近期上下文，不必作为一种持久 MemoryItem；Model 表示角色对自己、用户或关系的认知模型，不是 LLM/Provider。两组分类正交，不可互相替代。

Experience 可以记录“角色说过一句话”；该记录只能证明表达发生过，不能证明这句话中描述的外部事实成立、用户已经收到，或双方已达成 Shared Commitment。后者分别需要来源、送达和双方表达证据。

## 用户控制动作不能互相替代

| 动作 | 影响 | 不自动发生 |
|---|---|---|
| Correct | 建立新的优先版本，失效旧推断和相关投影 | 无痕覆盖历史 |
| Forget | 阻止选定认知及相关来源再次被提取/召回/注入 | 删除所有原始对话 |
| Delete Source | 删除选定原始数据，重新评估依赖 | 允许失去来源的推断继续作为事实 |
| Clear Context | 重建本轮/会话上下文或 generation | 遗忘长期记忆 |
| Clear Display | 改变本地显示/视图 | 删除 Core 数据 |
| Revoke Grant | 阻断对应 purpose/scope 的后续读取/处理/投递，相关在途结果失效 | 自动删除所有历史，或自动保留其他用途的使用权 |
| Persona Rollback | 生成新版本并引用恢复来源 | 恢复遗忘证据/权限，重置去重记录 |

清理完成以所选范围的回执为准；停止读取可先于物理清理完成。详细生命周期见 [MEM-002](../product/feature-specifications/MEM-002-memory-correction-forgetting.md)。

## 角色认知的四种主体视角

- Self Model：Character 对自身身份、人格和目标的认知。
- User Model：Character 对 Owner 的事实、偏好和边界认知。
- Relationship Model：Character 对 Character↔Actor 关系的认知。
- Context/World Model：当前对话、任务和授权环境的有限摘要。

各视角必须保留 subject、scope 和 evidence provenance。
