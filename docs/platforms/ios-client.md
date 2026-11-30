# iOS Client 工程说明

## 当前实验实现

[IOS-01 独立客户端](../../clients/ios/README.md)与 [IOS-02 / PR #168](https://github.com/lgw2023/U-AETHERIA/pull/168) 已合并，提供 SwiftUI 四页、内存 Mock、Debug Simulator 前台 WKWebView 和既有 Spike B 只读资源桥。[渲染验收范围](../../clients/ios/renderer/README.md)区分合成画布、固定摘要原画与 Hiyori 开发样本。

当前 [IOS-03 / Issue #171](https://github.com/lgw2023/U-AETHERIA/issues/171)增加确定性的本地分段对话、取消与原回合核对，以及直接读取现有 OpenAPI/Event 草案的兼容 fixtures。进入后台退役本地旧流，恢复只核对既有回合；草稿仍需显式发送。[运行与验收说明](../../clients/ios/dialogue/README.md)记录 Mock 权威、候选 DTO 和真实公共接口的区别。此实现不连接真实 Mac；iOS 17 等配置仅用于实验，不冻结下述平台选型。实际通过范围以 PR 绑定提交的验收记录为准。

## 技术方向

采用 SwiftUI 原生应用。网络层实现 ADR-0022 API 契约；本地缓存使用 SQLite/Core Data 候选方案，选型以离线缓存、加密、迁移和 Swift 生态评估为依据。Live2D Native/Metal 与 Web 渲染需对照授权、性能、内存、资源复用和可访问性测试。

## 职责

- Mac 配对、设备身份、连接状态和撤销。
- 角色列表、对话、记忆/关系浏览与用户编辑命令。
- 前台 Live2D、动作和表情；前台语音属于 VOI-001（P1 Proposed）。
- 已同步内容的本地缓存、离线草稿与冲突展示。
- 用户通知偏好；本地通知按实际能力与授权提供。APNs 注册、发送方与服务拓扑仍待 [OD-017](../implementation/open-decisions.md#od-017)，不作为首版已确定依赖。
- 用户主动分享图片/屏幕内容属于 PER-003（P1 Proposed），不是 macOS PER-002 的已交付等价能力。

## 生命周期

App 前台时建立连接、订阅事件并同步缓存。进入后台时按系统允许的短时任务收尾，停止依赖常驻连接的假设。重新进入前台时检查 Mac 可达性、凭据有效性和事件 cursor。离线内容标记为 pending_local，不更新角色权威版本。未发送草稿不自动发送；已明确提交且允许离线排队的命令在恢复后重新校验权限和 expected_version。排队资格由 [OD-026](../implementation/open-decisions.md#od-026) 统一决定。

## 隐私与 App Store

权限用途说明必须准确描述麦克风、通知、相册/文件选择和其他实际使用能力。维护 PrivacyInfo.xcprivacy 与第三方 SDK 清单；不引入不必要的分析 SDK。iOS 构建遵循 ADR-0027 的渠道策略。

## 未决事项

最低 iOS、设备型号、Swift 版本、Live2D 渲染方式、本地数据库、缓存加密、是否启用 APNs、发送方与配套服务、分享扩展形态和后台音频使用场景。
