# 主动行为决策矩阵

**Feature ID:** PRO-001  
**状态：Proposed decision table；默认频率/冷却和例外策略待产品确认。**

## 1. 决策输入

每次决策至少考虑 Trigger 来源、用户意图、当前角色、当前对话、授权版本、观察有效期、敏感上下文、DND/忙碌/离席状态、最近投递、渠道偏好和候选内容敏感级别。

## 2. 决策矩阵

| 当前情况 | 决策 | 原因/说明 |
|---|---|---|
| 用户正在输入/说话 | Suppress/Defer | 用户当前互动优先 |
| 用户已离席 | Suppress 普通主动搭话 | 生成前和实际投递前都检查。定时提醒和任务回执按各自策略评估。见 [离席与返席](../backend/proactive-decision-policy.md#离席与返席) |
| 通话/会议状态明确 | 禁止主动语音；其他渠道按用户设置 | 避免打断与隐私泄漏 |
| DND/静默时段 | 默认 Suppress/Defer | 用户控制优先；显式允许的提醒例外另行设置 |
| Observation 已过期 | Expire | 不使用旧环境状态 |
| Permission 已撤回/版本过期 | Reject | 不得继续使用该来源 |
| 敏感窗口或敏感级别未知 | Suppress | 不暴露或处理不确定敏感内容 |
| 相同 dedupe_key 已投递 | Suppress Duplicate | 不重复打扰 |
| 最近有相似主题投递 | Defer/Suppress | 避免重复话题 |
| 角色目标尚未接受 | 不自动创建用户提醒或外部任务 | 用户可在目标界面查看提案；主动邀请策略按 [OD-005](../implementation/open-decisions.md#od-005) 决定，角色目标不能伪装为用户任务 |
| 用户明确设置提醒且仍有效 | 按渠道偏好评估 | 仍检查 DND 例外设置和过期 |
| 有帮助但时机不合适 | Defer 或 Silent | 不强制找替代渠道 |
| 无明确用户价值 | Silent | 静默是有效结果 |
| Avatar 不可用 | 可降级文字/静默 | 不把表现故障伪装成主动内容 |
| Voice 未启用/设备不可用 | 不发语音 | 不自动升级其他渠道 |

## 3. 输出类型

- Silent：没有用户可见动作。
- Visual Only：轻量动作/表情，不显示敏感内容。
- Text In-App：应用内消息或桌宠气泡。
- System Notification：按系统通知权限与锁屏隐私策略。
- Voice：需单独启用并满足设备/通话/忙碌策略。
- Reminder：用户明确设置的时间任务类别，实际投递须选择 Text In-App、System Notification 或 Voice；任务到期不等于已送达。

Silent 是决策结果，Visual/Text/Notification/Voice 是表现或投递方式，Reminder 是任务类别。现有 OpenAPI 草案的 `channels` 枚举尚需据此统一，产品文档不将混合命名解释为已经冻结的通道模型。

## 4. 抑制原因码候选

user_busy、dnd_active、quiet_hours、permission_revoked、permission_stale、sensitive_context、trigger_expired、duplicate_trigger、cooldown_active、frequency_budget、character_unavailable、channel_disabled、no_user_value、content_policy_blocked、provider_unavailable。

具体枚举应进入 Event/Command Registry 前再做协议评审；本表中的名称是产品设计候选，不是已发布枚举。

## 5. 用户反馈

回复、稍后、关闭、暂停来源、关闭全部主动行为是不同反馈。忽略不代表拒绝所有未来互动；连续忽略可降低来源频率，但不能提高打扰强度或影响关系状态。

## 6. 验收

每次主动决策有可解释 reason；同事件不重复投递；用户忙碌/DND/撤权优先；不把 Goal Candidate 当提醒；过期不补发；静默不生成空通知；语音不会因文字无人回应而升级。
