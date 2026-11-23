# Personality Evolution Engine

**状态：Proposed；候选阈值、自动提交范围和反思模型待 AI Spike 验证。**

## 1. 目标与边界

将长期互动中可验证的经历转化为可审阅、可回滚的人格版本变化。人格不是每轮 Prompt 的自由文本，也不是关系分数的副产物。Identity、Core Persona、Mutable Traits、Dynamic State、Relationship State、Goals/Commitments 独立建模、更新和投影；逻辑分层不要求每类对象使用独立物理表。

## 2. 字段级策略

每个 persona field 必须带：
- field_id、value、schema_version
- mutability：immutable / user_only / auto_with_evidence / dynamic
- lock_state、visibility_scope、sensitivity
- provenance_policy、evidence_refs
- confidence、valid_from、valid_until
- created_by、created_at、version

Core Persona 的默认自动提交范围尚未确定，统一追踪于 [OD-001](../implementation/open-decisions.md#od-001)。`user_only` 和用户逐字段启用 `auto_with_evidence` 是候选方案，不能作为既定默认值。Mutable Traits 也按获准字段策略和用户设置演化。`dynamic` 表示短期状态分类，不将 Dynamic State 写入 PersonaVersion。字段策略不得由模型输出自行改变。

`user_only` 字段只接受明确用户编辑或用户明确采纳的变更；`auto_with_evidence` 才允许按已批准策略自动提交；`immutable` 不接受普通演化流程修改。`lock_state` 阻止自动改写，不决定读取可见性：锁定且当前有效、获准的字段仍可进入 DSH Context。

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
- 回滚不重置证据消费/去重记录；同一来源不得因回滚而重新结算相同变化。

## 5. 失败与并发

用户编辑与自动候选并发时，用户编辑优先。候选在模型执行期间若 permission_version、memory version 或 persona version 变化，提交前必须重新验证。提交成功但事件发布失败时由 Outbox 恢复发布，不重复写入版本。

## 6. 验收

覆盖字段锁定、各字段策略的允许/拒绝路径、用户编辑优先、旧版本候选冲突、证据遗忘后候选失效、回滚创建新版本且不重放证据、重复候选抑制、跨角色 evidence 隔离和模型输出不可信字段注入。测试显式指定 `user_only` 或 `auto_with_evidence`，不能用测试默认值替代 OD-001 的产品决定。


## 字段与产品策略

Persona 字段结构和版本规则见 [Persona Schema & Evolution Rules](persona-schema-and-evolution.md)；产品控制语义见 [人格成长策略](../product/personality-growth-policy.md)。默认策略只在 OD-001 关闭并同步 ADR 后更新，不在本引擎中另立默认值。

## M1.2 本机反思与审核

`ReflectionAdapter` 接收当前角色/基线和获准 MemoryVersion 的类型、内容与来源引用，返回单字段建议。Core 对照闭集规则、角色主体及独立回合重新验证；拒绝模型变更身份、权限、锁和字段策略。CPU 本机规则不发网络请求。底层版本、字段差异和审核记录同事务提交。对外 Outbox 及事件契约仍待评审。相同已评估版本沿用旧候选，证据消费账本跨人工拒绝、纠正和回滚保留。候选的权限、记忆版本、证据或有效期变化会重新判断可用性；历史保留失效前后的版本链并按现行权限审阅。[测试与边界](../implementation/m12-personality-growth.md)
