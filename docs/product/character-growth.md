# Character Growth 产品规格

## 核心模型

人格成长由有来源的经历驱动，不是固定剧情树，也不是模型每轮自由改写 Prompt。Character 的稳定身份与模型、DSH session、设备和 Live2D 资源解耦。人格演化归属 GROW-001；优先级/首发范围见 [Feature Catalog](feature-catalog.md)，不由本跨领域概览另行定级。

## 状态分层

- Identity：稳定 ID、用户可编辑的基本资料和角色定义。
- Core Persona：价值观、核心性格、重要边界；用户可设置锁定策略。
- Mutable Traits：兴趣、习惯、表达风格和偏好，可由证据支持的反思自动演化。
- Dynamic State：短期情绪、精力、当前社交意愿，带时间和衰减。
- Relationship State：针对具体交互主体、scope 和维度的关系认知。
- Goals / Commitments：角色自己的目标与双方约定，执行状态独立于语言承诺。

## 演化流程

Experience/Event → Evidence → Candidate → Validation → Versioned Change → Context Projection。

候选必须携带 source_event_ids、evidence_refs、subject_actor_id、expected_persona_version、confidence、reason 和 scope。Core 检查证据有效、主体正确、权限有效、是否重复/冲突，以及用户是否已纠正或遗忘。通过后在单一事务中写入新版本和审计事件。

## 人格字段策略

每个字段声明：
- mutability：immutable / user_only / auto_with_evidence / dynamic。
- sensitivity：ordinary / personal / intimate。
- visibility_scope。
- confidence_threshold（数值待评测确定）。
- lock_state。
- provenance_policy。

`dynamic` 是短期状态分类，不将情绪等 Dynamic State 写入 PersonaVersion；`lock_state` 约束自动改写，字段可见性仍由授权与 visibility_scope 决定。人格中的“边界偏好”不能修改独立的 Permission、Consent 或发行策略。

用户手动修改优先于尚未提交的自动候选。自动候选若基于旧版本，遇到版本冲突必须重新评估。回滚创建一个新的版本，指向目标历史版本，不删除中间历史。回滚不得恢复已遗忘证据、已撤回授权或已删除资源。

## 关系和同意

关系维度可包括 familiarity、trust、intimacy、attachment、respect 和 tension；最终维度、量表与用户可见方式待评测。关系分值不授予权限。成人互动仅适用于成年用户与成年角色，必须检查当前、具体、可撤回的同意；过去同意和高亲密度不构成当前授权。渠道规则以 ADR-0027 为准：iOS App Store/TestFlight 不承诺成人能力；macOS 成人能力仍为独立提案，需资格、内容分级和边界设置。详见 [成人内容与同意机制](adult-content-and-consent.md)。

## 用户控制

Memory Center 提供查看证据、纠正、忘记、删除；Personality Evolution 提供变更差异、来源、锁定、编辑和回滚；用户可暂停自动成长或只锁定部分字段。

## 验收

1. 同一经历重放两次只产生一次有效变更。
2. 不同角色不能读取对方证据。
3. 用户纠正后，旧候选不能覆盖更正。
4. 回滚生成新版本并保留历史。
5. 遗忘后重建索引/新 DSH session 不重新注入旧事实。
6. 动态情绪随时间衰减，但不自动创建长期人格事实。
7. 关系状态不改变系统权限和同意状态。


## 深化规格索引

本文件定义产品层角色成长范围。具体领域边界分别见：[陪伴认知产品模型](companion-cognition-model.md)、[人格成长策略](personality-growth-policy.md)、[关系成长策略](relationship-experience-policy.md)、[Identity/Actor 模型](../backend/identity-and-actor-model.md)、[Memory Domain Model](../backend/memory-domain-model.md)、[Persona Schema](../backend/persona-schema-and-evolution.md)、[Emotion/Behavior](../backend/emotion-and-behavior-state.md)、[Relationship Domain Model](../backend/relationship-domain-model.md) 和 [Goal/Commitment Domain Model](../backend/goal-and-commitment-domain-model.md)。

Core Persona 默认自动提交范围、字段例外和 GROW-001 首发范围统一由 [OD-001](../implementation/open-decisions.md#od-001) 追踪。相关文档只引用该决定，不各自维护相互冲突的默认值。
