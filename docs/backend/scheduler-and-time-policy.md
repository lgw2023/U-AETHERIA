# Scheduler & Time Policy

**Module:** MOD-12 / Scheduler integration · **状态：Proposed domain contract**  
**关联：** ADR-0017、ADR-0006；Goal、Commitment、Proactive、Conversation。

## 1. 目标

为用户提醒、共同承诺到期、角色目标复核和主动冷却提供可恢复的时间语义。Renderer Timer 只负责唤醒，不是任务权威存储。

## 2. 时间数据

- 所有绝对时间戳存 UTC instant。
- 用户日历时间同时保存 IANA timezone ID。
- 周期规则保存日历表达式、时区和 DST ambiguity policy。
- created_at、scheduled_for、claimed_at、executed_at、expires_at 分开记录。
- 模型生成的自然语言时间必须经用户确认/解析，不直接作为权威 due_at。

## 3. 任务类别

User Reminder、Shared Commitment Due、Goal Review、Proactive Cooldown、System Maintenance 分开标识。Proactive Cooldown 是策略状态，不必创建一条面向用户的提醒任务。角色自主目标不自动生成用户通知。

## 4. 到期与过期

每个任务有 due_at 和可选 expires_at。睡眠/Host 停机错过任务后，恢复时按任务类型与用户设置决定：
- 仍在有效期：可评估一次延后投递；
- 已过期：标记 expired，不补发；
- 重复周期任务：按日历规则计算下一次，不把错过的全部实例堆积发送；
- 状态未知：查询原 operation，不重复副作用。

用户明确设定的提醒与模型推断的“可能需要提醒”必须区分。默认遵守 DND；如需允许某类用户提醒覆盖 DND，必须提供显式用户设置。

## 5. 状态与幂等

Scheduled → Claimed → Running → Completed / Cancelled / Expired / Failed / Unknown。claim 必须原子化；task_id/idempotency_key 标识一次到期任务实例，其重试只能产生一次有效投递。周期规则与每次 occurrence 的身份分开，下一次正常到期不能复用上一实例的幂等键。外部工具执行与提醒投递分别管理状态。

## 6. 时钟变化

时区旅行、DST 和系统时钟跳变不得静默改变已确认的绝对时间。对本地日历重复规则，按保存的 IANA timezone 重新计算。若本地时间出现歧义或不存在，采用用户已选择或明确批准的策略；没有策略时保留待确认，不在实现中另设未登记的默认行为。

## 7. 验收

虚拟时钟覆盖 DST、跨时区旅行、睡眠恢复、时钟回拨、重复唤醒、任务过期、DND、用户取消、重复投递和 Unknown 副作用。睡眠期间不补发情绪驱动的闲聊。
