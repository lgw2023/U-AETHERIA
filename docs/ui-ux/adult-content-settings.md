# Adult Content Settings UI

**状态：Proposed；受 ADR-0027 渠道策略约束。**

## 页面目标

为符合资格的 macOS 发行渠道提供清晰、主动、可撤回的成人内容设置。iOS App Store/TestFlight 构建不呈现成人能力入口。

## 页面区块

- Eligibility：用户年龄资格、角色成年资格、当前发行渠道可用性。
- Content Categories：明确列出允许/关闭的类别；默认关闭。
- Consent & Boundaries：角色边界、场景授权、暂停和撤回。
- Memory Handling：成人互动是否允许形成特定偏好记忆，默认不自动归档。
- Privacy：锁屏隐藏、通知预览、音频输出和共享屏幕保护。
- Resource Policy：资源分级、许可、真人肖像/声音权利状态和举报入口。

## 状态

Unavailable by Channel、Eligibility Required、Disabled、Enabled、Consent Requested、Granted、Revoked、Expired、Policy Blocked。

## 交互规则

- 用户必须主动打开设置并确认资格与边界。
- 任何渠道策略不允许的能力直接隐藏或显示不可用原因，不提供绕过链接。
- 撤回立即阻止新生成和投递；当前播放停止。
- 成人内容不进入桌宠主动通知默认渠道。
- 设置页不得将关系分数作为资格条件。
- iOS 只展示符合该渠道的普通角色边界/隐私设置，不展示成人模式切换。

## 验收

渠道 capability matrix、资格检查、默认关闭、撤回即时生效、锁屏预览保护、成人记忆默认关闭、iOS 无入口和资源举报可用。
