# Proactive Engine

## 输入
Perception Observation、ScheduledTask、Commitment、用户主动偏好、近期互动、DND、当前通话/输入状态和权限版本。

## 决策顺序
1. 去重、来源验证和有效期。
2. 用户暂停、勿扰、通话、输入中、睡眠/设备不可用。
3. 敏感窗口和数据 scope。
4. 冷却、频率、重复主题和最近拒绝。
5. 是否有明确用户价值；无价值则静默。
6. 生成候选。
7. 投递前再次检查状态和权限。
8. 按实际显示/播放回执记录结果。

## 输出
silent、visual_only、text、voice，以及用户已设定 reminder 的投递计划。Reminder 表示时间任务类别，仍需选择实际文字、通知或语音渠道；Silent 不创建用户可见通知。主动决策和主动送达分开记录。失败、过期、用户忽略或拒绝本身均不构成关系增减证据。


## 领域契约

完整 Trigger/Decision/Delivery 状态和抑制语义见 [Proactive Trigger & Delivery Model](proactive-trigger-and-delivery-model.md)；产品层决策矩阵见 [Proactive Decision Matrix](../product/proactive-decision-matrix.md)。
