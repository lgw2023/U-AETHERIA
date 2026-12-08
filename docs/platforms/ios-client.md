# iOS Client 工程说明

## 当前实验实现

[IOS-01 独立客户端](../../clients/ios/README.md)、[IOS-02 / PR #168](https://github.com/lgw2023/U-AETHERIA/pull/168) 与 [IOS-03 / PR #174](https://github.com/lgw2023/U-AETHERIA/pull/174) 已合并，提供 SwiftUI 四页、内存 Mock、Debug Simulator 前台 WKWebView、本地分段对话、取消与原回合核对。[渲染验收范围](../../clients/ios/renderer/README.md)区分合成画布、固定摘要原画与 Hiyori 开发样本；[对话说明](../../clients/ios/dialogue/README.md)记录本地 Mock 与当前公共契约草案 fixtures。

IOS-03 受测提交 `81126990188159337054bad7bd4c20a1b5a606c9` 已通过仓库四组、当时的 iOS 七阶段、83 项 Swift 测试和 12 项原生 UI 测试；实际 VoiceOver 实听未执行。合并提交为 `487bd147f9fbde95d5f96f2b48f7908bac0467d0`。[Mac 回执](https://github.com/lgw2023/U-AETHERIA/pull/174#issuecomment-7272942889)记录布局、生命周期、草稿和焦点专项结果。

[IOS-04 / PR #183](https://github.com/lgw2023/U-AETHERIA/pull/183) 已通过 Mac 验收并合并，[Issue #180](https://github.com/lgw2023/U-AETHERIA/issues/180) 已完成。仅 Debug Simulator 显式启用时，独立 Core 会话模式使用真实 `URLSession`，经 `127.0.0.1` 临时 HTTP 桥访问既有私有 Host/Core 和 SQLite；专属 profile 只运行 `mock` adapter 的合成数据。默认四页及原有 12 项 Mock 回归继续保留。进入后台退役旧响应，恢复查询原 operation；草稿仍需显式发送，连接失败不会生成本地成功回执。

IOS-04 最终受测提交为 `b3920c069866269be2f1673ebb62c101a4595d44`，代码树为 `ddf113c6eeed57aeb158a41a92e774b2c3281394`，合并提交为 `f47ff8959dd703d8d0779c093e1a36be810e66b9`。仓库四组与当时的 iOS 九阶段在同一干净提交全部退出 0、零跳过，108 项 Swift 测试、4 个真实网络场景和 16 项原生 UI 通过。四份原生附件已与 **UI 阶段自己的 SQLite audit** 逐项匹配，正常桥 3 个 operation、丢回应桥 1 个。实际 VoiceOver 实听和真机验收未执行，IOS-02 全套真实素材专项未重跑。[Mac 回执](https://github.com/lgw2023/U-AETHERIA/pull/183#issuecomment-7276341621)与 [Core 会话说明](../../clients/ios/core-session.md)记录这次历史验收。

[IOS-05 / PR #191](https://github.com/lgw2023/U-AETHERIA/pull/191) 已验收并合并，Issue #189 已完成。独立历史页复用 A18 的 `conversation_history_window` 和 `conversation_status`，仅保留最多 20 条、120 KiB 的一页，沿 Core cursor 在固定快照中翻页。状态查询只提示新消息，不替换当前页；显式“回到最新”才读取新快照。作用域、Core generation 或历史 lifecycle 改变后清除旧页并要求显式重新载入，历史读取不修改在途操作或草稿。

IOS-05 最终受测 `b8ef6d83bba0a0a7aa5279c704b55f6dc8bbdf6e`、tree `125df6211686139cb22012e4b2aface1883742c5` 的仓库四组、当时十阶段、130 项 Swift 和 18 项原生 UI 全部通过，零跳过、两摘要均为干净提交。六份附件与 UI 自己的 SQLite 对账一致，三桥为 3、1、25 个 operation；历史桥 24 completed、1 cancelled、74 条历史。同一构建完成七组界面专项和 51 张截图；VoiceOver 实听、真机及 IOS-02 完整真实素材专项未执行。[Mac 回执](https://github.com/lgw2023/U-AETHERIA/pull/191#issuecomment-7279406839)。合并为 `fb9769c187356155ed11bedc7b4d1792969bb605`，核对树为 `7f66d4a0e6ff7049d959ee6df53a16389e635984`，iOS 子树与受测版本一致。

[IOS-06 / Issue #195](https://github.com/lgw2023/U-AETHERIA/issues/195) 复用 A19，为固定当前会话提供关键词搜索、发言人筛选、空批继续查找、命中原文及前后文、返回原结果位置。搜索独立于 operation 和普通历史，最多保留一页结果及一页原文；加上普通历史总计三个有界页。查询按 UTF-8 字面语义匹配，定位始终使用同一 signed target。恢复后保留已见页，由用户显式继续/核对原文；新的消息仅在重新搜索后进入结果。

IOS-06 已通过 Mac 正式验收并合并。受测 `56a740dd3c7684404fc09111a1457d5a8e685269`、tree `103094ffcdba55a4411bb83279260894b75f9f9d`；四组、当时十一阶段、Swift 156/156 和原生 UI 20/20 全部通过。合并提交 `55cdfd50005128a2507678a04368a2029ca97f1c`，实际合并 tree `afd43765861cea88ac30649cbd4d2f97c3706775`，iOS 子树与受测一致。[正式回执](https://github.com/lgw2023/U-AETHERIA/pull/198#issuecomment-7284214524)记录八附件及同构建十组专项、99 张截图。第四套 UI 搜索桥通过真实提交创建 70 个 completed seed，再由两项原生用例各提交一次，共 72 个 operation；原 3/1/25 三桥保持。八份原生附件分别与 UI 自己对应桥的 SQLite 对账，搜索完整性另与独立字面查询 oracle 核对。详见 [Core 搜索说明](../../clients/ios/core-search.md)。这些实验尚未交付公共 API、设备配对或产品同步；iOS 17 等配置不冻结下述平台选型。

[IOS-07 / PR #203](https://github.com/lgw2023/U-AETHERIA/pull/203) 已验收合并：同角色已有会话分页选择、候选握手和有界草稿隔离。组合受测 `2b5b2207922a87405c1e7d26fc8b014bc856d8a1`，合并 `07cbabdebc08585e6e87fb437d890dbffab7ac0f`。详见 [组合正式回执](https://github.com/lgw2023/U-AETHERIA/pull/203#issuecomment-7303985440)。

[IOS-08 / PR #214](https://github.com/lgw2023/U-AETHERIA/pull/214) 已验收合并：创建、改名、归档、恢复与持久回执重放。A23 组合受测 `dbc99b077d35037d37a5f7c5d85b262d7d871dda`，仓库四组和十三阶段、190 Swift、26 UI、七桥十三附件通过，合并 `5ca65dc037a62cab6b4324bea3be5f010703292e`。A24 的101项交叉桥回归当时通过；包含 A24 的完整 schema 18 原生组合回归已于 IOS-09 正式验收补齐。详见 [正式回执](https://github.com/lgw2023/U-AETHERIA/pull/214#issuecomment-7312269521) 与 [会话管理](../../clients/ios/core-management.md)。

[IOS-09 / PR #222](https://github.com/lgw2023/U-AETHERIA/pull/222) 已验收合并，Issue #221 Completed：A20 持久上下文重置、原回执恢复、完整历史及草稿保留。正式受测 `389f64e5fab95400c1c361cfc9188cd1907b95a3`，合并 `f1ea7d1e9c84a0f74355b348152d14a7fd5c688b`，tree `1734a4d9fddc8f2fd265da980131574997f34383` 与受测完全一致。包含 A24 与 #219 的仓库4组、iOS14阶段、113 Core bridge、113 renderer Python、194 Swift、27 UI、八桥十四附件通过。[Mac 回执](https://github.com/lgw2023/U-AETHERIA/pull/222#issuecomment-7318933162) · [上下文重置](../../clients/ios/core-context-reset.md)。

[IOS-10 / Issue #224](https://github.com/lgw2023/U-AETHERIA/issues/224) 开发候选：跨角色显式选择与会话作用域隔离。新私有桥候选与隔离协议测试已提交，真实 Host/Core、Swift 和原生验收待完成。[实施契约](../../clients/ios/core-roles.md)。

## 技术方向

采用 SwiftUI 原生应用。网络层实现 ADR-0022 API 契约；本地缓存使用 SQLite/Core Data 候选方案，选型以离线缓存、加密、迁移和 Swift 生态评估为依据。Live2D Native/Metal 与 Web 渲染需对照授权、性能、内存、资源复用和可访问性测试。

## 职责

- 设备身份、配对与撤销属于后续连接方案的候选职责，待产品选型后制定需求和验收。
- 角色列表、对话、记忆/关系浏览与用户编辑命令。
- 前台 Live2D、动作和表情；前台语音属于 VOI-001（P1 Proposed）。
- 已同步内容的本地缓存、离线草稿与冲突展示。
- 用户通知偏好；本地通知按实际能力与授权提供。APNs 注册、发送方与服务拓扑仍待 [OD-017](../implementation/open-decisions.md#od-017)，不作为首版已确定依赖。
- 用户主动分享图片/屏幕内容属于 PER-003（P1 Proposed），不是 macOS PER-002 的已交付等价能力。

## 生命周期

未来若交付跨设备同步，前台客户端应按所选连接方式建立连接、订阅事件并同步缓存。进入后台时按系统允许的短时任务收尾，停止依赖常驻连接的假设。重新进入前台时检查 Mac 可达性、凭据有效性和事件 cursor。离线内容标记为 pending_local，不更新角色权威版本。未发送草稿不自动发送；已明确提交且允许离线排队的命令在恢复后重新校验权限和 expected_version。排队资格由 [OD-026](../implementation/open-decisions.md#od-026) 统一决定。

## 隐私与 App Store

权限用途说明必须准确描述麦克风、通知、相册/文件选择和其他实际使用能力。维护 PrivacyInfo.xcprivacy 与第三方 SDK 清单；不引入不必要的分析 SDK。iOS 构建遵循 ADR-0027 的渠道策略。

默认预览使用系统 Photos 单选，只读取用户确认的一项。选图默认留在内存；用户明确保存后，沙盒 Application Support 内保留一张从展示像素重新生成的 PNG。保存文件和专用目录启用 `NSFileProtectionComplete` 并排除系统备份。App 不保存原件、来源路径、照片标识、EXIF/GPS 或安全作用域书签，不请求全库访问权限，也不向 Mac 或服务端传输这张图片。清除操作只删除 App 自有副本，系统照片原件由照片库管理。正式角色绑定与跨设备缓存由生产连接方案另行处理。

## 未决事项

最低 iOS、设备型号、Swift 版本、Live2D 渲染方式、本地数据库、缓存加密、是否启用 APNs、发送方与配套服务、分享扩展形态和后台音频使用场景。
