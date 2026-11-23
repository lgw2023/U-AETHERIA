# 数据实体与关系模型

## 主体与身份

- Owner：本地资料所有者。
- Character：长期角色身份。
- Actor：用户、角色、Agent 或系统等行为主体。
- Device：物理/逻辑设备身份，例如 Mac Host 或 iPhone。
- Installation：设备上的一次应用安装实例；重装可产生新的 installation_id。
- Pairing：Owner 授权某个 iPhone Installation 连接指定 Mac Host 的关系。
- DeviceSession：一次连接会话，使用短期凭据并可撤销。
- DSH Runtime：陪伴专用 DSH 实例，不是角色身份。

## 认知与经历

- Conversation / Turn / Message：产品对话记录；与 DSH Agent session 通过外部 ID 关联。
- Experience：由一条或多条来源事件构成的可追溯经历。
- MemoryItem：Fact、Summary、Reflection 等认知条目，带状态、置信证据、scope 和有效版本。
- Evidence：指向原始消息、观察摘要或其他事实的来源。
- PersonaVersion：人格字段快照、父版本、差异、来源和证据。
- SelfModel：角色对自身的有效认知版本。
- RelationshipState：character 与 subject actor 之间按维度保存的状态。
- RelationshipEvent：带旧值、新值、原因、预期版本和幂等键的变化。
- EmotionState/Event：短期连续状态与触发历史。
- Goal / Commitment：角色目标与双方约定，状态和实际执行回执分开。
- Consent / Boundary：私密互动意愿和边界；独立于关系数值。

## 观察、调度与交付

- PerceptionObservation：低敏摘要或受限资源引用，带来源、观测时间、授权版本和过期时间。
- ProactiveDecision：候选动作、跳过原因、决策策略版本和送达结果。
- ScheduledTask：持久化任务和幂等键。
- Delivery：文字、音频、动作等独立通道的状态和回执。
- Outbox / EventInbox：可靠事件发布、接收去重和冲突记录。
- DeviceSyncCursor：每个 Pairing 的最后确认 cursor；cursor 不等同于 event_id。
- OfflineDraft：iPhone 本地待提交草稿，含 client request ID、创建设备和依赖版本。

## 资源

- AssetPackage / AssetFile：资源包版本、许可、摘要、文件清单。
- Outfit / Motion / Expression：资源包声明的能力。
- CharacterPresentation：角色当前资源绑定。
- MediaArtifact：截图、录音、生成图片等资源引用及可见范围。

## 关键关联

```text
Owner 1 ── N Character
Owner 1 ── N Actor
Owner 1 ── N Device ── N Installation
Host Installation 1 ── N Pairing ── 1 Client Installation
Pairing 1 ── N DeviceSession / DeviceSyncCursor
Character 1 ── N PersonaVersion
Character 1 ── N Conversation 1 ── N Turn 1 ── N Message
Character 1 ── N MemoryItem ── N Evidence
Character + SubjectActor ── N RelationshipEvent
Experience N ── N Actor (ExperienceParticipant)
Character 1 ── N Goal / Commitment / EmotionEvent
Character 1 ── N Presentation ── N AssetPackage
Turn 1 ── N Delivery
SourceEvent 1 ── N DerivedCandidate
```

关系维度、交互主体和 scope 是复合业务键的一部分。Owner/Character/Actor 的归属必须由复合外键或等价事务约束证明。群体经历不意味着每个参与者共享全部私密细节。

## M1.0 运行库映射

SQLite v3 中，`owners`、`characters`、`character_profiles` 和 `actors` 保存稳定身份与资料。 `conversations` 绑定 Owner/Character，`conversation_turns` 把产品 Turn 固定到作用域、Operation 和对应 Context。v2 原生回合与完整历史继续保存，新增 Message ID 及其来源通过 `experience_sources` 与历史关联。记录权威发言和验证结果时，Actor 表示发言或执行者，Subject 保留已解析主体，未解析主题为空。旧行缺少新增归属关系并保留为 `legacy/unassigned`。[运行库迁移](../../aetheria_m0/migrations/003.sql)

## M1.1 运行库映射

`memory_subjects` 保留角色范围内的 Owner/Character Actor 引用和经确认的 External Actor。 `memory_evidence` 引用 `experience_sources` 并带用途权限，`memory_extractions` 关联证据、候选和规则版本。 `memory_versions` 和 `memory_source_links` 由审核记录衔接，保留按有效期查询的老版本。 `memory_tombstones`、`memory_suppressed_sources` 与 `memory_invalidations` 记录后续过滤依据。 [实际迁移](../../aetheria_m0/migrations/004.sql)

## M1.2 运行库映射

`personas` 持有 Owner/Character 作用域和暂停状态。 `persona_fields` 定义字段组、结构、可变策略、可见性和证据要求。 `persona_versions`、`persona_field_values`、`persona_change_history` 保存版本链、字段快照、引入版本和差异。 `evolution_candidates` 与 `evolution_candidate_changes` 分别保存建议的基线/状态和字段级前后差异。 `evolution_evidence` 同时引用精确的 MemoryVersion Source Link 与原始 Experience Event，还用字段/来源唯一键记录消费。 `persona_reviews` 和 `persona_locks` 记录审核与当前锁定。Identity、Memory、临时状态、关系与目标各自拥有生命周期。[实际迁移](../../aetheria_m0/migrations/005.sql)

## M1.3 运行库映射

SQLite v6 的 `relationship_scopes`、`relationships`、`relationship_versions` 及 `relationship_events` 保存作用域、对象和版本链。 `relationship_candidates`、`relationship_reviews`、`relationship_consumption` 持有待审材料、用户操作和按维度去重的来源。 `emotion_observations`、`emotion_candidates` 与 `emotion_states`、`emotion_state_versions` 分离时效输入、候选和已审核状态，`emotion_reviews` 保留审核。两域通过不同用途的 `social_evidence_sets` 和 `social_evidence_links` 引用相同权威 MemoryVersion、Evidence 与 Experience，域专属视图和失效账本供审阅。[006 迁移](../../aetheria_m0/migrations/006.sql)

## M1.4 认知快照元数据

SQLite v6 延用 `context_builds.metadata` 中的版本化 JSON。预览新增 `cognitive_manifest`，沿 `conversation_contexts` 与带作用域的回合绑定。只存接收方、用途、稳定来源、版本、裁剪、预算及 Hash，区块内容由既有领域记录负责。旧快照沿旧格式复验，未分配历史与角色作用域继续分开。[验证](../implementation/m14-cognitive-integration.md)
