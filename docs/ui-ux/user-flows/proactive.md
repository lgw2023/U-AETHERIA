# 主动行为设置与搭话

**Feature ID:** PRO-001  
**状态：Proposed UX flow。**

1. 用户从 Pet Window 打开 Proactive Settings。
2. 查看当前主动状态、最近投递/抑制原因和已授权触发来源。
3. 用户选择全局暂停、来源暂停、DND、允许渠道、静默时段和频率偏好。
4. 保存命令携带 expected_version；UI 等待 Core receipt 后更新状态。
5. Trigger 到达后 UI 不直接生成/发送消息；Proactive Engine 执行去重、过期、权限、忙碌、敏感窗口和冷却检查。
6. 用户收到视觉/文字/语音投递时可回复、稍后、静音来源或暂停主动行为。
7. 用户忽略/拒绝只用于调整频率偏好，不作为关系事件或惩罚。
8. 过期、撤权或策略不允许时显示 suppressed/expired 原因，不补发过期内容。

关键状态：Enabled、Paused、DND、Quiet Hours、Candidate Pending、Delivered、Suppressed、Expired、Failed。语音渠道需单独启用。


## 决策解释

Trigger 不等于投递。用户可查看本次来源、过期时间、所用授权范围、渠道选择和 suppress/defer 原因。DND/忙碌、敏感窗口、撤权和过期优先于角色自主目标。详见 [Proactive Decision Matrix](../../product/proactive-decision-matrix.md)。
