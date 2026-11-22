# Goal & Commitment Domain Model

**Module:** MOD-08 · **状态：Proposed domain specification**  
**关联：** ADR-0010、ADR-0017；Memory、Personality、Relationship、Proactive、DSH Adapter。

## 1. 目标

让角色可以有自己的兴趣、持续目标和共同约定，但不依赖固定剧本或剧情任务树。角色自主目标是陪伴连续性的表达，不是控制用户行动的机制。

## 2. 必须区分的对象

| 对象 | 发起者 | 语义 | 完成依据 |
|---|---|---|---|
| Character Goal | Character/模型候选，经 Core 验证 | 角色希望持续关注/尝试的方向 | 角色内部状态或明确证据 |
| User Goal | Owner 明确表达 | 用户希望实现的目标 | 用户确认或外部证据 |
| Shared Commitment | Owner 与 Character 明确约定 | 双方约定的跟进事项 | 约定定义的完成条件/回执 |
| Task/Operation | 用户授权的执行请求 | 现实世界工具/系统动作 | 执行方 receipt/status |

“角色想帮用户整理桌面”不等于用户已要求整理桌面；“我们下次继续聊”不等于系统已创建现实任务；工具成功也不自动证明 Shared Commitment 完成。

## 3. Goal Schema

Goal 建议包含 goal_id、owner_id、character_id、goal_type、origin、title、motivation、source_event_ids、evidence_refs、subject_actor_id、scope、priority、status、created_at、review_at、expires_at、visibility 和 version。

SharedCommitment 另记录 parties、commitment_text、accepted_by、delivery_receipt、success_criteria、due_at（可选）、status 和 evidence_refs。

Task/Operation 由执行系统独立保存 tool_call_id、approval、side_effect_scope、status、receipt 和 recovery state。

## 4. 生命周期

Proposed → Accepted/Active → Paused → Completed / Abandoned / Expired。

- Proposed：候选，不执行、不提醒。
- Accepted：用户明确接受；未来低风险角色内部目标自动接纳的范围由 [OD-005](../implementation/open-decisions.md#od-005) 决定。Shared Commitment 始终需要双方明确表达和相应送达证据。
- Active：允许内部反思和按策略生成候选提醒；外部副作用仍需单独授权。
- Paused：用户暂停、相关权限失效或目标策略暂缓。DND 是投递约束，通常只暂缓提醒候选，不等于用户暂停或放弃目标。
- Completed：满足预先定义的成功条件并有证据。
- Abandoned：用户或角色终止目标，保留原因。
- Expired：超过有效期，不自动复活。

## 5. 自主性边界

- 角色可以提出目标，也可以主动放弃目标。
- 角色可以有不以用户为中心的轻量兴趣，但不能伪造用户承诺。
- 用户拒绝/暂停不构成关系惩罚，不反复催促。
- Goal Engine 不直接调用工具或发通知；分别交给 DSH 权限流程和 Proactive Engine。
- 目标优先级不能覆盖 DND、用户边界和渠道策略。
- Goal 完成/失败不自动改变 trust/intimacy。
- 目标候选基于已遗忘/撤权证据时必须失效或重新评估。

## 6. 交互与控制

用户可查看角色目标及动机、接受/拒绝、暂停/恢复、标记已完成、删除或调整可见性。对共享承诺，用户可查看约定原文和确认/送达证据。角色自己的兴趣不应全部变成需要用户完成的任务清单。

## 7. 验收

未接受目标不创建现实操作；承诺必须有双方表达和送达证据；工具完成不自动结算承诺；用户拒绝不扣关系；过期目标不补发；目标失败保留实际结果；无固定剧情前置条件。
