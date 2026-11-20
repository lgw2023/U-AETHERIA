# Design System 基线

## 设计 Tokens

颜色、字体、尺寸和动效参数在首轮 Figma/原型评审后以 token 文件为唯一来源；此处先定义语义槽位，不预先固定品牌色值。

### Color roles
- background / surface / elevated-surface
- text-primary / text-secondary / text-disabled
- accent / accent-contrast
- success / warning / danger / info
- border / separator / focus-ring
- character-bubble / user-bubble / system-message

### Typography
定义 display、title、body、caption、monospaced-data 五类层级。iOS 支持 Dynamic Type；macOS 支持系统字体缩放和键盘可读焦点。

### Spacing and shape
采用统一 spacing scale、corner radius scale、elevation/shadow scale。具体数值在视觉原型评审后冻结，避免各页面自行创造。

### Motion
动效分为 feedback、navigation、avatar-performance。系统 UI 动效遵循 Reduce Motion；Live2D 可以单独降低帧率或静止。任何状态变化同时提供文字或图标，不只依靠动画。

### Components
Button、TextField、MessageBubble、CharacterHeader、AvatarStage、MemoryCard、EvidenceLink、RelationshipTimeline、PermissionRow、DeviceStatus、OfflineBanner、ConflictResolver、AssetPreview、PlaybackControls、EmptyState、ErrorState、LoadingSkeleton。

### Avatar semantics
Core 发送语义动作（idle、listen、think、speak、greet、agree、refuse、rest 等候选）；模型资源声明映射能力。Renderer 管理动作优先级、抢占、衣装 generation 和播放回执。不得将情绪数值直接映射为强制表情。

## Accessibility
颜色对比、键盘焦点、VoiceOver、字幕、动态字体和减少动态效果需要进入验收。Live2D 不得遮挡唯一的交互控件。
