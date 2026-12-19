# Live2D 换装与表现资源绑定

> macOS Public Alpha 默认使用栖光 H01。下文涉及 DeepSeek 外观、八模型安装和返回旧默认形象的操作仅适用于历史本地版本。

**Feature ID:** AVA-001  
**状态：Proposed UX flow。**

## 当前 macOS 普通应用

1. 连接已有 Core，从快捷聊天绑定角色与会话。
2. 在「外观管理…」选择默认 DeepSeek、基础装 E02 或工作装 W01。每张卡有自己的安装、修复、资源详情和窗口预览。
3. 独立窗口预览在管理窗播放。点击「应用衣装」或「应用默认形象」后，由真实桌宠的可见首帧和匹配的 Core 确认更新当前使用。
4. 换装后可手选表情或显式播放动作。选择「恢复自动表现」重新跟随当前绑定会话。

[普通应用阶段验收](../../quality/macos-avatar-integrated-r01.md)

## macOS Live2D 规划流程

1. 用户在 Character Studio / Avatar Appearance Studio 选择衣装或资源包。
2. 页面展示作者、来源、版本、许可、内容分级、兼容性、依赖和资源大小。
3. 用户选择 Preview（试穿）或 Apply（应用）。Preview 只建立临时 presentation generation，不改变 Active Binding。
4. Asset Manager 校验 manifest、文件 hash、相对路径、依赖、许可和当前发行渠道。
5. Renderer 以新 generation 加载资源；旧模型继续显示。
6. 当前 generation 首帧成功并返回 receipt 后，Core 更新 Active Binding。
7. 失败则保留旧衣装，展示错误、重试和恢复默认入口。
8. 角色 ID、人格、聊天、记忆和关系不因换装改变。

## iPhone 前台流程

1. 用户浏览已同步或本地安装且兼容的衣装。
2. Mac 在线时提交选择请求；Mac Core 验证许可、兼容性和 generation。
3. Mac 确认后同步新的 Active Binding。
4. Mac 离线时只保存本地预览/草稿（pending_local），明确显示“仅在此设备暂存”；命令是否允许排队见 [OD-026](../../implementation/open-decisions.md#od-026)，不显示权威已应用。
5. iPhone 后台/锁屏停止非必要渲染；回到前台重新获取当前 generation。

## 异常处理

- 许可不适用：禁止应用并解释原因。
- manifest/hash/依赖错误：不激活资源。
- 快速连续选择：仅最后 generation 可提交。
- 新资源加载失败：旧资源继续显示。
- 资源缺失：静态立绘/头像 fallback，并提供重新定位。
- 卸载仍被角色引用的资源：先要求替换或解除绑定。

## 关联规格

详见 [Outfit & Presentation Binding](../../specifications/outfit-and-presentation-binding.md)、[Avatar Appearance Studio](../screens/avatar-appearance-studio.md) 和 [AVA-001](../../product/feature-specifications/AVA-001-avatar.md)。
