# Relationship Domain Model

**Module:** MOD-06 · **状态：Proposed domain specification**  
**关联：** ADR-0010、ADR-0014；Identity、Memory、Consent/Policy、Goal、Proactive。

## 1. 目标

描述角色对特定交互对象、特定 scope 和时间范围形成的关系认知。关系不是单一好感度、游戏奖励、权限或同意。

## 2. 关系主体

Relationship 唯一范围候选：owner_id + character_id + subject_actor_id + scope_id。Character 对 Owner 的关系与 Character 对其他 Actor 的关系分开。无法确认主体时不得把事件并入 Owner 关系。

## 3. 候选维度

ADR-0010 提出 familiarity、trust、intimacy、attachment、respect、tension。它们的语义、量表、是否全部保留及 UI 命名均待用户研究/评测确认。

| 维度 | 当前语义假设 | 不应推导 |
|---|---|---|
| Familiarity | 对彼此习惯、经历和表达方式的了解 | 信任或同意 |
| Trust | 对可靠性、诚实和边界遵守的预期 | 工具/数据权限 |
| Intimacy | 自愿分享和情感亲近程度 | 成人资格或本次同意 |
| Attachment | 持续情感连接的倾向 | 用户有回应义务 |
| Respect | 对自主性、能力和边界的认可 | 服从或控制权 |
| Tension | 尚未解决的分歧/不适或互动张力 | 惩罚、敌意或必须修复 |

这些定义是待评审语义，不是心理测量量表。

## 4. Relationship Event

每个变更候选包含 relationship_id、dimension、source_event_id、evidence_refs、reason、before/after 或 proposed_delta、expected_version、scope、permission_version、confidence 和 created_at。

只有 Core 可以提交状态；每个 source_event_id 对同一 relationship/dimension 最多结算一次。一个事件影响多个维度时必须分别解释。模型不得直接提交任意分值。

## 5. 不允许的归因

以下行为本身不构成关系增减证据：
- 用户拒绝、沉默、未回应或离线；
- 用户付费、订阅或购买资源；
- 用户同意过往某次成人互动；
- 角色完成或未完成某个自主目标；
- 单次窗口切换、应用打开或空闲时间；
- 礼貌表达或单一正向/负向情绪词。

用户可以纠正归因、暂停自动关系演化或重置指定 scope。长期关系不因时间经过自动扣分；仅明确标记 transient 的状态允许衰减。

## 6. 与 Consent/Policy 的边界

Consent 记录参与者、purpose、scope、当前状态、版本和有效期；Permission/Distribution Policy 决定数据/功能能否访问或分发。Relationship 不拥有这些状态。高 intimacy 不能代替本次授权，trust 不能授予工具权限，attachment 不能构成用户义务。

## 7. UI 与产品呈现

在量表未校准前，优先展示经历、变化理由和趋势，不展示伪精确百分比。用户可以隐藏维度或关闭自动关系演化。[Feature Catalog](../product/feature-catalog.md) 中 REL-001 为 P1 Committed direction；具体关系面板、量表和默认演化策略仍为 Proposed，不把完整数值系统作为 P0 首发条件。

## 8. 验收

同事件重放不重复结算；跨 Actor/Character/scope 不串线；拒绝/沉默不扣关系；关系不授予权限/同意；用户纠正优先；无证据的维度保持未知；遗忘来源后相关关系候选重新评估。

## M1.3 本机实现验证

Core 以 Owner、Character、Subject Actor、Scope 为关系键，角色私有和单一对话各自版本化。Owner 与已确认的 External Actor 使用独立关系，显式用途授权绑定精确 MemoryVersion。待审候选、审核、来源消费、关系版本和事件分开保存。纠正用新版本清除对应维度，历史依现行证据权限审阅。已结算的原事件不能再次作用于同一关系及维度。Prototype 使用三个 Proposed 无量表标签，每项至少两次明确经历。[端到端报告](../implementation/m13-relationship-emotion.md)
