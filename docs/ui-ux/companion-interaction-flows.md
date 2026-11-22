# Companion Interaction Flows

**状态：Proposed interaction contract；页面视觉稿仍待 Figma 交付。**  
**端到端权威场景：** [E2E Scenario Catalog](../architecture/end-to-end-scenario-catalog.md)。

## 1. 日常陪伴主流程

Mac Host 启动 → Core health → 当前 Character Projection → Avatar ready/degraded → Permission/Capability Projection → Proactive state → 用户可聊天或继续工作。

启动时不自动弹出所有权限请求。未授权感知时仍可文字聊天；DSH 未配置时显示 setup required；Avatar 加载失败时显示静态立绘/头像；可选模块故障不阻断文字主链。

## 2. 首次创建角色

Welcome → Create/Import Character → Identity/Persona Basics → Asset Preview/Apply → Provider Setup (skippable) → Purpose-specific Permissions (skippable) → Character Home。

角色创建成功与 DSH、Avatar、Perception 成功状态分离。角色 ID 创建成功后，即使模型未配置或资源失败，也应显示准确的 capability state。

## 3. 日常对话与表现

Composer → API/Identity/Permission Gate → Conversation Turn → Context Snapshot → DSH → Core Validation/Message Commit → Text Delivery → Presentation Coordinator → Renderer Receipt。

文字提交、动作显示、音频播放分别有回执。Renderer/Voice 失败不撤销已提交文字。Voice 未启用时不产生 lip-sync 播放回执。

## 4. 长期成长

Committed Conversation/Observation → Experience → Evidence → Memory Candidate → Core Validation → Memory Commit/No-op → Reflection Candidates → Personality/Relationship/Emotion/Goal independent decision → Context Projection refresh。

每个领域可以 no-op；用户纠正、锁定、scope 和 permission 优先。Core Persona 默认自动演化策略仍是 Founder 待决事项，不能在 UI 文案中固定为“默认用户控制”或“默认自动提交”。详见 [OD-001](../implementation/open-decisions.md#od-001)。

## 5. 主动搭话

Observation/Reminder/Commitment/Goal → Trigger Validation → Dedupe/Expiry → Permission/Consent/Busy/DND Gate → Value/Frequency Gate → Candidate Generation → Final Gate → Visual/Text/Voice Delivery → Actual Receipt → User Response/Ignore。

UI 必须区分角色表达意图、Core 决策、渠道 accepted、实际 displayed/played 和用户回复。静默/no-op 是合法结果。忽略/拒绝只影响来源频率，不影响关系。

## 6. 记忆纠正与遗忘

Memory Center → Memory Detail → Evidence Viewer → Correct/Forget → Preview Impact → Confirm → expected_version command → Tombstone/Version Commit → Index/Context/Cache invalidation → Sync → Operation Receipts → Completed/Partial Failure。

冲突时显示服务端当前版本和用户草稿，不覆盖。跨设备清理未完成时显示清理中/部分完成，不提前显示全部完成。

## 7. 人格演化

Evolution Inbox → Candidate Diff → Evidence/Scope → Accept/Reject/Lock (when required by field policy) → Commit Receipt → Version History。

自动提交字段仍可回看来源、差异和回滚。字段默认策略以最终批准的 Persona Field Policy 为准；回滚创建新版本，不恢复已遗忘资料。

## 8. 角色表现与换装

Select → Preview (temporary only) → Manifest/Rights/Compatibility Validation → Stage Load → Current Generation First Frame → Commit Active Binding → Receipt。

失败保留旧模型/衣装；Preview 不提交；动作命令可独立失败，不影响对话。详见 [E2E-06](../architecture/end-to-end-scenario-catalog.md#e2e-06-角色换装与表现恢复)。

## 9. 感知控制与撤权

Permission Center → Select Data Category/Purpose/Recipient → Explain Scope → Grant → Active Indicator → Recent Observations → Pause/Revoke。

撤权先更新相应 permission_version，阻断被撤销用途/范围的后续采集、外发或投递，并拒绝依赖旧 grant 的迟到结果。UI 显示受影响能力及 revoked/cleanup pending；收到适用范围内清理 receipts 后才显示完成。独立授权的历史不会因关闭另一采集用途而自动删除，也不能继续用于已撤回的模型处理。Forget/Delete 单独说明与执行；第三方 Provider 已接收的数据按披露的 Provider 规则报告。

## 10. iPhone 与 Mac 离线

iPhone 显示 Host Offline、last_synced_at；允许查看获准缓存和保存本地草稿。草稿标记 pending_local，重连后先取 Mac 权威状态；未发送草稿继续保留，用户明确提交且获准排队的命令才按当前权限和 expected_version 处理。不得在离线时显示 Memory/Persona/Presentation Binding 已写入 Mac。Pairing revoked 时 Host 立即拒绝旧凭据；客户端下次可达时清理缓存并要求重新配对。

## 11. macOS Pet Window 轻量行为

角色窗口默认低打扰，提供打开完整聊天、静音主动行为、暂停感知、隐藏、恢复和紧急退出。点击角色只触发明确 hit-area intent，不直接作为亲密度变化。鼠标穿透模式保留菜单栏/快捷键恢复。

## 12. 全局状态表达

所有页面共同遵守：
- accepted 不等于 completed；
- pending_local 不等于 Mac 已保存；
- Avatar started 不等于 completed；
- notification accepted 不等于 displayed/read；
- Memory candidate 不等于已记住；
- Permission prompt dismissed 不等于 grant；
- Unknown 必须对账，不能自动重放副作用。
