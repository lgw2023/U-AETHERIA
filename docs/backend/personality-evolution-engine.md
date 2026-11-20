# Personality Evolution Engine

**状态：Proposed；候选阈值、自动提交范围和反思模型待 AI Spike 验证。**

## 1. 目标与边界

将长期互动中可验证的经历转化为可审阅、可回滚的人格版本变化。人格不是每轮 Prompt 的自由文本，也不是关系分数的副产物。Identity、Core Persona、Mutable Traits、Dynamic State、Relationship State、Goals/Commitments 分开存储和投影。

## 2. 字段级策略

每个 persona field 必须带：
- field_id、value、schema_version
- mutability：immutable / user_only / auto_with_evidence / dynamic
- lock_state、visibility_scope、sensitivity
- provenance_policy、evidence_refs
- confidence、valid_from、valid_until
- created_by、created_at、version

Core Persona 默认 user_only；用户可以明确启用某个字段的 auto_with_evidence。Mutable Traits 可按用户配置自动演化。Dynamic State 不写入 persona version。字段策略不得由模型输出自行改变。

## 3. 候选生成与提交

1. Reflection 仅读取当前有效、授权、可见的 Experience 与 Memory。
2. 输出 EvolutionCandidate：candidate_id、base_persona_version、field_changes、evidence_refs、reason、confidence、subject_actor_id、scope。
3. Core 验证 evidence 存在、主体一致、来源未遗忘、权限版本有效、字段 mutability 允许、用户未锁定。
4. 依据字段策略决定 auto-commit、需要用户确认或 reject；阈值通过评测确定，不在本规格预填数值。
5. 提交事务同时写入新 PersonaVersion、diff、provenance 和 personality.version.committed 事件。
6. 若 base version 已变化，候选进入 stale/conflict 并重新评估，不自动 rebase 覆盖用户修改。

## 4. 用户控制与回滚

- 用户可锁定单字段、整组字段或暂停全部自动演化。
- 候选展示“当前值 → 建议值”、理由、证据和影响范围。
- 用户接受/拒绝是独立审计事件；拒绝不应被同一证据立即重复提示。
- 回滚创建新版本，parent 指向当前版本，restored_from 指向目标历史版本。
- 回滚不恢复已忘记证据、已撤回权限、已删除媒体或已卸载资源。

## 5. 失败与并发

用户编辑与自动候选并发时，用户编辑优先。候选在模型执行期间若 permission_version、memory version 或 persona version 变化，提交前必须重新验证。提交成功但事件发布失败时由 Outbox 恢复发布，不重复写入版本。

## 6. 验收

覆盖字段锁定、Core Persona 不自动修改、用户编辑优先、旧版本候选冲突、证据遗忘后候选失效、回滚创建新版本、重复候选抑制、跨角色 evidence 隔离和模型输出不可信字段注入。


## 字段与产品策略

Persona 字段结构和版本规则见 [Persona Schema & Evolution Rules](persona-schema-and-evolution.md)。Core Persona 默认自动演化策略仍待 Founder 决策，不以本引擎当前建议覆盖 ADR-0010。
