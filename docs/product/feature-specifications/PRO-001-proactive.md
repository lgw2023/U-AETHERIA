# PRO-001 主动搭话

- Status: Committed direction
- Priority: P0
- Platform: macOS Host
- ADR: 0006, 0017, 0021

## 目标
角色可以在有意义的时机主动互动，但不打扰用户。

## 输入
授权感知、提醒、共同经历、工作事件、用户偏好、DND、通话/输入状态、最近拒绝和冷却。

## 处理
去重与过期 → 权限 → DND/忙碌 → 敏感窗口 → 频率/冷却 → 价值判断 → DSH 候选 → 投递前二次检查 → Delivery Receipt。

## 输出
静默、视觉动作、文字，以及 Voice 功能获准启用时的语音。用户提醒是时间任务类别，仍通过获准渠道投递。静默是正常结果，不生成“我不打扰”的通知；VOI-001 为 P1 Proposed，不因这里列出语音而成为 P0 依赖。

## 验收
同一事件重放最多一条有效投递；通话/DND 时抑制不合适渠道；撤权后相关迟到候选被丢弃；忽略或拒绝本身不产生关系增减。

## Trigger 与 Delivery 数据

每个 Trigger 有 source_event_id、dedupe_key、scope、created_at、expires_at。Decision 记录 action、reason_code、policy_version 和被抑制原因。Delivery 记录 delivery_id、channel、status、时间戳和设备回执。候选生成、系统受理、实际显示、音频播放、用户回复是不同事实。

## 用户控制与异常状态

用户可全局暂停、按来源暂停、设置 DND、选择渠道和调整频率。候选过期后不补发；重复事件不重复投递；权限或渠道策略变化后重新评估。忽略/拒绝只调整投递偏好，不产生关系惩罚。

## 关联规格

策略和最终门禁见 [Proactive Decision Policy](../../backend/proactive-decision-policy.md)；UI 交互见 [Pet Window](../../ui-ux/screens/macos-pet-window.md)。


## 决策规格

Trigger、Decision、Delivery 的状态语义见 [Proactive Trigger & Delivery Model](../../backend/proactive-trigger-and-delivery-model.md)；具体抑制条件见 [Proactive Decision Matrix](../proactive-decision-matrix.md)；时间和过期处理见 [Scheduler & Time Policy](../../backend/scheduler-and-time-policy.md)。
