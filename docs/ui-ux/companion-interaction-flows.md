# Companion Interaction Flows

**状态：Proposed interaction contract；页面视觉稿仍待 Figma 交付。**

## 1. 日常陪伴主流程

Mac Host 启动 → Core/DSH health → 当前角色 projection → Avatar ready/degraded → Perception permission state → Proactive policy state → 用户可聊天或继续工作。

启动时不自动弹出所有权限请求。未授权感知时仍可文字聊天；模型未配置时显示明确 setup 状态；Avatar 加载失败时显示静态角色/文字界面。

## 2. 主动搭话流程

Observation/Reminder → Policy Preview → Dedupe/Expiry → Permission & Busy Gate → Candidate Generation → Final Gate → Visual/Text/Voice Delivery → Receipt → User Response/Ignore.

UI 必须区分：角色有想法、Core 决定投递、通知已显示、用户已回复。不得把生成候选直接显示为已送达。

## 3. 记忆纠正流程

Memory Center → Memory Detail → Evidence Viewer → Correct → Preview before/after → Confirm → expected_version write → Operation status → Updated version.

冲突时显示服务端当前版本和用户编辑草稿；不覆盖。遗忘/删除展示影响范围、派生摘要、搜索索引、缓存和 DSH session 的清理进度。

## 4. 人格演化流程

Personality Evolution Inbox → Candidate Diff → Evidence → Accept/Reject/Lock Field → Commit receipt → Version History.

自动提交字段仍可回看来源和回滚。Core Persona 默认用户控制。回滚是新版本，不会恢复遗忘资料。

## 5. 角色表现流程

Select Outfit → Manifest Validation → Stage Load → Renderer First Frame → Commit Binding → Receipt. 失败保留旧模型/衣装；UI 不提前显示新资源已应用。动作命令可独立失败，不影响对话。

## 6. 感知控制流程

Permission Center → Select data category/purpose/recipient → Explain scope → Grant → Active Indicator → Recent Observations → Pause/Revoke.

撤权后 UI 立即显示 revoked/pending cleanup；收到全部清理 receipt 后才显示完成。每项用途分别授权。

## 7. iPhone 与 Mac 离线

iPhone 显示 Host Offline、last_synced_at；允许查看缓存、编辑本地草稿。草稿标记 pending_local，重新连接后做 expected_version 冲突检查。不得在离线时显示 Memory/Persona 已写入 Mac。Pairing revoked 时缓存转入清理状态，下次连接清理并要求重新配对。

## 8. macOS Pet Window 轻量行为

角色窗口默认低打扰，提供打开完整聊天、静音主动行为、暂停感知、隐藏、恢复和紧急退出。点击角色只触发明确定义的 hit-area intent，不将点击行为直接当作亲密度变化。鼠标穿透模式保留菜单栏/快捷键恢复。
