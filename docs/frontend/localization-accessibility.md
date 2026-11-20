# Localization and Accessibility

## Localization
所有用户可见文案使用稳定 key；时间按用户时区展示，存储使用 UTC；数字/日期格式使用系统 locale。角色生成内容不作为 UI 固定文案翻译。错误码和能力状态必须有中英文基础文案。

## Accessibility
macOS 支持键盘导航、焦点可见和 VoiceOver；iOS 支持 Dynamic Type、VoiceOver、Reduce Motion。语音消息提供可读字幕；Live2D 动作不作为唯一状态表达。颜色不是唯一状态标识。减少动态效果时可降低帧率或切静态立绘。
