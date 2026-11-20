# Relationship State Engine

**状态：Proposed；维度定义、量表和自动更新策略需用户研究与 AI Spike 验证。**

## 1. 领域边界

Relationship 描述 Character 对特定 Actor、交互范围和时间段的关系认知。关系不是全局好感度，不是权限，不是同意，不是可供模型随意调整的奖励值。

唯一关系范围建议为 owner_id + character_id + subject_actor_id + scope_id。scope 可以区分 private conversation、shared workspace 或其他明确场景，不能跨 scope 自动推断亲密关系。

## 2. 维度候选

候选维度：familiarity、trust、intimacy、attachment、respect、tension。它们是不同维度，不得合并为单一分数。量表、可见名称和范围需要评审；UI 先展示趋势和证据，不将未经校准的 0–100 数字伪装成心理测量。

## 3. 变化候选

RelationshipChangeCandidate 至少包含：
- candidate_id、relationship_id、subject_actor_id、scope_id
- dimension、proposed_delta 或 proposed_state
- source_event_id、evidence_refs、reason
- expected_relationship_version、permission_version
- confidence、created_at、expires_at

Core 验证事件来源、主体、scope、重复结算、事件是否已撤回/遗忘、用户边界和当前版本。模型只能提议，不能直接写关系状态。

## 4. 结算规则

- 同一 source_event_id 对同一 relationship dimension 只能结算一次。
- 关系状态变更与 relationship event ledger 在同一事务提交。
- 同一事件可能影响多个维度，但每个维度都必须有独立证据和解释。
- 不把礼貌、沉默、付费、性内容、拒绝或用户不在线直接解释为信任/亲密变化。
- 用户可以查看变化来源、纠正错误归因、关闭自动关系演化或重置指定 scope。
- 时间衰减只作用于明确标记为 transient 的状态；长期关系不因时间经过自动惩罚。

## 5. 同意与边界

成人互动、角色扮演和身体边界使用独立 Consent/Boundary state，不从 intimacy、attachment 或历史行为推导。每次具体互动按当前授权范围判断；撤回即时生效。关系事件不得授予工具权限、数据权限或更高成人内容等级。

## 6. 验收

同事件重放不重复结算；跨 Actor/Character/scope 不串线；关系变化可追溯；用户纠正优先；撤回同意不受关系值影响；成人边界独立于亲密维度；关系数值不参与权限判定。


## 领域深化

关系主体、候选维度语义和禁止归因见 [Relationship Domain Model](relationship-domain-model.md)；产品体验见 [Relationship Experience Policy](../product/relationship-experience-policy.md)。
