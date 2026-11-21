# Character Goal & Autonomy Engine

**状态：Proposed；自主程度、目标候选来源和主动触发阈值待用户研究与 Spike 验证。**

## 1. 产品原则

角色不依赖固定剧本、任务树或线性剧情推进。角色可以基于人格、用户明确偏好、共同经历和承诺形成有限、可解释、可撤销的目标；目标服务于持续陪伴，而不是把用户拖入预设剧情。

目标模块只产生候选目标、建议或对话意图；现实执行由应用用例转交 DSH，并通过独立的 Core/DSH 授权与审批。Goal 本身不直接调用工具或发送通知。

## 2. 目标来源

- Character preference：由用户设定或角色长期偏好派生。
- Shared commitment：用户与角色明确约定的事项。
- Continuity goal：维持对话上下文或跟进未完成话题。
- Self-maintenance：角色自身的休息、整理或表达计划，仅影响角色模拟状态。
- Contextual suggestion：授权环境上下文中发现的低风险帮助机会。

模型可以提出 GoalCandidate，但不能把推测写成用户承诺，也不能在没有用户授权时创建现实世界任务。

## 3. Goal Schema

Goal：goal_id、owner_id、character_id、goal_type、title、description、motivation、source_event_ids、evidence_refs、subject_actor_id、scope、priority、status、created_at、expires_at、review_at、user_visibility、permission_version。

GoalCandidate 另带 base_persona_version、confidence、proposed_actions、required_capabilities 和 consent requirements。模型输出不可信，Core 重新验证所有字段。

## 4. 生命周期

Proposed → Accepted/Active → Paused → Completed/Abandoned/Expired。

- Proposed：候选目标，默认不执行。
- Accepted：用户明确批准；角色内部低风险目标能否自动接纳及其范围仍由 [OD-005](../implementation/open-decisions.md#od-005) 决定，不能假定已有默认自动策略。
- Active：可以安排内部反思或生成提醒候选；实际投递由 Proactive 独立评估，外部副作用仍需单独审批。
- Paused：用户暂停或相关权限/目标策略要求暂停。DND 通常抑制投递，不自动改变目标生命周期。
- Completed：有证据证明完成。
- Abandoned：用户或角色有理由终止。
- Expired：超过有效期，不自动复活。

角色可以提出“想继续了解某个话题”之类的目标，但不能反复催促用户完成。用户可查看、暂停、拒绝或删除目标。

## 5. 目标与主动行为

Goal Engine 输出候选给 Proactive Engine；Proactive Engine 决定是否、何时、以何种渠道表达。Goal 本身不直接发送消息。所有表达经过 DND、忙碌、敏感窗口、权限、冷却和投递前复核。

## 6. 与关系/人格的隔离

目标完成或未完成不自动增加/降低关系值。用户拒绝目标不视为关系伤害。目标的真实经历可以成为 Reflection 候选证据，后续是否形成 PersonaVersion 由人格模块独立校验字段策略；Goal Engine 不直接修改 Core Persona。目标状态与角色的短期情绪独立建模。

## 7. 验收

无固定剧情依赖；拒绝目标不会被重复强推；过期目标不补发；目标不能绕过权限调用工具；完成状态有证据；用户可暂停/删除；目标失败不扣关系；跨角色目标隔离。


## 领域深化

Character Goal、User Goal、Shared Commitment 与现实 Task/Operation 的区别见 [Goal & Commitment Domain Model](goal-and-commitment-domain-model.md)。
