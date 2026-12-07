# iOS UI 规范

采用 SwiftUI 原生导航与系统交互。Tab：Companion、Chat、Memories、Settings。Live2D 只在 App 前台展示；后台不依赖持续运行 Agent。

## Mac 连接状态（待产品选型）

后续如交付跨设备连接，再按实际采用的方案制定状态展示与验收。既有设计候选包括展示 Host 名称、在线状态和最后同步时间。Mac 不可达时切换 Offline Banner；允许浏览获准缓存和编辑草稿。任何待提交内容均显示 Pending Local 标记。

## 触摸和无障碍

支持 Dynamic Type、VoiceOver、Reduce Motion、横竖屏适配和系统键盘。Live2D 触摸热区不能覆盖导航、输入和辅助功能操作。系统分享入口由用户主动调用。

## App Store 约束

页面、远程资源、角色卡和社区内容均受 ADR-0027 渠道策略约束；不能以远程配置绕过 App Review 要求。
