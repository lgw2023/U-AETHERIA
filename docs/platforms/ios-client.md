# iOS Client 工程说明

## 当前实验实现

[IOS-01 独立客户端](../../clients/ios/README.md)、[IOS-02 / PR #168](https://github.com/lgw2023/U-AETHERIA/pull/168) 与 [IOS-03 / PR #174](https://github.com/lgw2023/U-AETHERIA/pull/174) 已合并，提供 SwiftUI 四页、内存 Mock、Debug Simulator 前台 WKWebView、本地分段对话、取消与原回合核对。[渲染验收范围](../../clients/ios/renderer/README.md)区分合成画布、固定摘要原画与 Hiyori 开发样本；[对话说明](../../clients/ios/dialogue/README.md)记录本地 Mock 与当前公共契约草案 fixtures。

IOS-03 受测提交 `81126990188159337054bad7bd4c20a1b5a606c9` 已通过仓库四组、当时的 iOS 七阶段、83 项 Swift 测试和 12 项原生 UI 测试；实际 VoiceOver 实听未执行。合并提交为 `487bd147f9fbde95d5f96f2b48f7908bac0467d0`。[Mac 回执](https://github.com/lgw2023/U-AETHERIA/pull/174#issuecomment-7272942889)记录布局、生命周期、草稿和焦点专项结果。

[IOS-04 / PR #183](https://github.com/lgw2023/U-AETHERIA/pull/183) 已通过 Mac 验收并合并，[Issue #180](https://github.com/lgw2023/U-AETHERIA/issues/180) 已完成。仅 Debug Simulator 显式启用时，独立 Core 会话模式使用真实 `URLSession`，经 `127.0.0.1` 临时 HTTP 桥访问既有私有 Host/Core 和 SQLite；专属 profile 只运行 `mock` adapter 的合成数据。默认四页及原有 12 项 Mock 回归继续保留。进入后台退役旧响应，恢复查询原 operation；草稿仍需显式发送，连接失败不会生成本地成功回执。

IOS-04 最终受测提交为 `b3920c069866269be2f1673ebb62c101a4595d44`，代码树为 `ddf113c6eeed57aeb158a41a92e774b2c3281394`，合并提交为 `f47ff8959dd703d8d0779c093e1a36be810e66b9`。仓库四组与当时的 iOS 九阶段在同一干净提交全部退出 0、零跳过，108 项 Swift 测试、4 个真实网络场景和 16 项原生 UI 通过。四份原生附件已与 **UI 阶段自己的 SQLite audit** 逐项匹配，正常桥 3 个 operation、丢回应桥 1 个。实际 VoiceOver 实听和真机验收未执行，IOS-02 全套真实素材专项未重跑。[Mac 回执](https://github.com/lgw2023/U-AETHERIA/pull/183#issuecomment-7276341621)与 [Core 会话说明](../../clients/ios/core-session.md)记录这次历史验收。

当前 [IOS-05 / Issue #189](https://github.com/lgw2023/U-AETHERIA/issues/189) 已实现独立历史页及其任务/响应 lease，等待最终提交的 Mac 验收。它复用 A18 的 `conversation_history_window` 和 `conversation_status`，仅保留最多 20 条、120 KiB 的一页，沿 Core 返回的 cursor 在固定快照中翻页。状态查询只提示新消息，不替换当前页；显式“回到最新”才读取新快照。作用域、Core generation 或历史 lifecycle 改变后清除旧页并要求显式重新载入，历史读取不修改在途操作或草稿。

本轮入口新增 `history-network`，共十阶段；Swift 测试保留 IOS-04 的 108 项并增加历史测试，原生 UI 为原 16 项加历史 2 项，共 18 项，均须取得本轮 Mac 结果。历史 UI 使用第三套独立桥，23 个实际提交的播种 operation 加 2 个原生 operation，共 25 个；原正常桥 3 个及丢回应桥 1 个继续单独核对。两份历史原生附件须与 UI 自己的历史桥审计核对，详见 [Core 历史说明](../../clients/ios/core-history.md)。这些实验尚未交付公共 API、设备配对或产品同步；iOS 17 等配置不冻结下述平台选型。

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
