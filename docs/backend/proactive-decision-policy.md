# Proactive Decision Policy

**状态：Proposed；触发阈值、冷却时间和个性化策略待基线评测。**

## 1. 目标

角色可以在有明确用户价值的时机主动搭话，也可以保持沉默。主动性不是持续通知，不通过频率证明角色存在感。

## 2. Trigger 分类

- User-defined schedule：用户明确设置的提醒。
- Commitment due：用户与角色约定的到期事项。
- Meaningful context change：授权的环境变化，且有可行动的帮助。
- Conversation continuation：用户明确允许的未完成对话跟进。
- Character-initiated goal：角色目标产生的提议，但不得伪装为系统事实或用户承诺。

每个 Trigger 包含 source_event_id、created_at、expires_at、scope 和 dedupe_key。

## 3. 决策流水线

Ingest → Validate Source → Deduplicate → Expiry → Permission → DND/Busy → Sensitive Context → Cooldown/Frequency → User Value → Generate Candidate → Final Gate → Delivery.

任何阶段都可以输出 suppress。Final Gate 在实际显示/播放前再次检查 DND、用户输入状态、权限版本、窗口敏感级别和候选过期时间。

## 4. 打扰预算

维护全局与每角色的主动频率偏好、冷却、静默时段和最近拒绝/忽略信号。默认策略与数值待产品确认和试用评估。用户可选择静默或获准的视觉、文字、系统通知、语音渠道；Reminder 是时间任务类别，仍需指定实际渠道。语音渠道必须单独启用，且 VOI-001 的 P1 范围不因 PRO-001 属于 P0 而改变。

拒绝/忽略只用于调整投递偏好，不作为关系惩罚或人格伤害。连续被忽略应降低主动频率，而不是升级通知强度。

## 5. 生成与投递

模型生成的文本是 Candidate，Core 检查事实依据、内容边界、重复主题和敏感信息。Delivery 建立唯一 delivery_id，记录 accepted、displayed、played、dismissed、suppressed、expired、failed 等实际状态。不同渠道回执独立，音频播放不代表用户已听懂。

## 6. 可解释性

每次主动行为可查看触发来源、选择渠道、为何此时、使用了哪些授权上下文以及如何暂停。通知表面内容遵循锁屏/共享屏幕隐私策略。

## 7. 验收

同 trigger 重放不重复投递；过期候选不补发；DND/通话/输入状态阻止不合适渠道；撤权后迟到候选丢弃；拒绝不会降低关系；静默决策不产生空通知。


## Trigger、Delivery 与时间规格

Trigger 与 Delivery 的领域对象见 [Proactive Trigger & Delivery Model](proactive-trigger-and-delivery-model.md)；时间任务见 [Scheduler & Time Policy](scheduler-and-time-policy.md)；产品抑制规则见 [Proactive Decision Matrix](../product/proactive-decision-matrix.md)。
