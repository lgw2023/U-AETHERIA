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

## Avatar 表现语义与视觉反馈

Avatar 的视觉表现与应用 UI 动效分开治理：

- UI Motion：导航、控件反馈、页面过渡，遵循系统 Reduce Motion。
- Avatar Performance：角色待机、动作、表情、注视和口型，由 Presentation Coordinator 管理。
- Static Presentation：静态立绘/头像/中性占位，是正式可用的降级模式。

Avatar 状态不作为唯一信息表达方式。Listening/Thinking/Speaking/Resting 等状态应有可访问文本说明；Renderer unavailable 时仍保留角色名称、聊天和必要状态。Emotion 不直接映射成固定颜色/表情，不以表情变化暗示用户心理事实。

## Avatar 组件扩展

AvatarStage 需支持：
- active binding 与临时 preview 的视觉区分；
- 当前模型/衣装加载状态和失败回退；
- 语义动作/表情预览，不暴露原始 Cubism 参数作为默认交互；
- Stop/Still、Reduce Motion 和低动态模式；
- 可访问的替代文本和不依赖 hit area 的控件。

OutfitSelector/AssetPreview 必须显示许可、内容分级、平台兼容和资源校验状态；试穿不等于应用，资源下载/安装不等于拥有再分发权。
