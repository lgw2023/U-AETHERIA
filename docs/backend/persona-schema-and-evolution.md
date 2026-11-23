# Persona Schema & Evolution Rules

**Module:** MOD-05 · **状态：Proposed domain specification**  
**关联：** ADR-0004、ADR-0010；Personality Evolution Engine、Memory、Identity、Context Orchestrator。

## 1. 目标

把“角色是什么样的人”表达为可审阅、可追溯、可演化的结构化状态，而不是每轮生成时自由改写的一段 Prompt。

## 2. 概念分层

| 概念 | 定义 | 变化方式 |
|---|---|---|
| Identity | 稳定角色身份与基本资料 | 用户明确编辑；不因反思改变 ID |
| Core Persona | 核心价值观、核心性格、自我定义、重要边界 | 现有产品决策允许经历驱动成长；字段策略细则待统一决策 |
| Mutable Traits | 兴趣、习惯、表达风格、偏好 | 可依据多次有效证据自动演化 |
| Dynamic State | 当前情绪、精力、社交意愿等短期状态 | 随事件和时间变化，不写入长期人格版本 |
| Relationship State | 角色对特定 Actor/scope 的关系认知 | 由 Relationship 模块独立结算 |
| Goals / Commitments | 角色自主目标与双方约定 | 由 Goal 模块独立管理 |

上述分层是领域语义，不要求每一层使用独立数据库表。

## 3. Persona Field

字段定义建议包括：
- field_id、display_name、description、value_schema；
- field_group、mutability、sensitivity、visibility_scope；
- provenance_policy、evidence_requirements；
- lock_state、user_override_state；
- valid_from、valid_until；
- created_by、created_at、version。

字段值应结构化且有边界。例如“喜欢安静”需要说明适用场景与来源，不应扩展成“永远不希望被打扰”。

## 4. 演化候选

EvolutionCandidate 至少包括 candidate_id、owner_id、character_id、base_persona_version、field_changes、evidence_refs、source_event_ids、subject_actor_id、scope、reason、confidence、created_at、expires_at。

Candidate 不是 PersonaVersion。模型不得自行改变 mutability、lock_state、sensitivity、scope 或 evidence policy。

## 5. 演化决策流程

1. Reflection 只读取当前有效、授权、未遗忘的 Experience/Memory。
2. 对每个字段分别提出变更，不将多个无关变化捆成一个模糊“人格升级”。
3. Core 校验来源、主体、scope、重复证据、有效期、权限版本和字段策略。
4. Core 对照当前 PersonaVersion 与 expected/base version。
5. 根据最终批准的字段策略，执行 auto-commit、user-confirmation 或 reject。
6. 提交时在单一事务写入 PersonaVersion、field diff、provenance 和 domain event。
7. 事件发布失败由 Outbox 重试，不重复创建版本。

## 6. 自动演化与用户编辑冲突

- 用户明确编辑优先于尚未提交的模型候选。
- 候选基于旧版本时标记 stale，不自动覆盖或盲目 rebase。
- 用户锁定字段后，自动候选必须拒绝；锁定不隐藏当前字段值，读取仍按 visibility_scope、授权和有效期决定。
- 用户拒绝候选后，避免同一证据立即重复提示；只有新证据或用户主动重新评估才可再次提出。
- 暂停自动成长不影响用户手动编辑。
- 用户可逐字段锁定，也可暂停整个角色的自动演化。

## 7. 回滚语义

回滚不是删除历史或把旧数据库快照覆盖回来。回滚创建新 PersonaVersion，parent 指向当前版本，restored_from 指向目标历史版本。旧版本继续可审阅；遗忘证据、撤回权限、删除资源和已完成外部任务不随人格回滚恢复。证据消费与去重记录也不回退，旧来源不能再次自动结算相同变化。

## 8. 未决策略

产品方向允许日常习惯、性格和核心人设随经历演化。Core Persona 的默认自动提交范围、保留为 user_only/immutable 的字段、用户控制粒度和 GROW-001 首发范围统一由 [OD-001](../implementation/open-decisions.md#od-001) 决定。`user_only` 是候选默认方案，不能从现有引擎示例推导为已批准事实。

具体字段策略在决策完成前保持 Proposed/TBD。无论最终采用何种默认策略，用户锁定、明确编辑优先、证据有效性和权限/同意独立性均须保持。

## 9. 验收

覆盖字段锁定、用户编辑优先、证据不足拒绝、旧版本候选冲突、字段级变更、回滚创建新版本、遗忘证据不复活、暂停自动演化和跨角色隔离。

## 10. 表达节奏和时段偏好

角色可选用时段化表达偏好，与长期人格版本和模型线路分别记录。Core 在每轮开始按角色配置的 IANA 时区解析有效偏好，为该轮提供自然的详略与语气提示。当前用户明确的详略要求优先于默认节奏，时段偏好遵循既有权限和内容边界。验证跨午夜、重启、切模型和用户指定详略时的连续性。

## M1.2 本机数据结构

`Persona` 每角色一份，Owner/Character 组成作用域。PersonaVersion 写入父版、回滚目标和引入候选，FieldValue 以原始引入版本保留派生来源，字段差异由独立表和可用快照重建。初始 v1 无派生值，读写稳定身份继续走 Identity。短期状态与关系字段定义只用于标注边界，SQLite 拒绝将其写进 PersonaVersion。字段作用域为角色私有，值包含 `value` 与 `scene`。临时 `review_only` 仅表示本机验证的人工流程。字段默认策略、自动阈值和更广 scope 需批准。[SQLite 运行库映射](../database/entity-model.md#m12-运行库映射)
