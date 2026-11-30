# iPhone 客户端 · IOS-01 / IOS-02 / IOS-03

[IOS-01 / PR #124](https://github.com/lgw2023/U-AETHERIA/pull/124) 已交付 SwiftUI 四页与确定性 Mock；[IOS-02 / PR #168](https://github.com/lgw2023/U-AETHERIA/pull/168) 已交付前台渲染候选、生命周期和静态降级。当前 [IOS-03 / Issue #171](https://github.com/lgw2023/U-AETHERIA/issues/171) 增加本地分段对话、停止与状态核对；[对话运行说明](dialogue/README.md)和 [Renderer README](renderer/README.md)分别记录两类实验的输入与验收范围。

默认四页运行内存预览，不连接真实 Mac、调用 Provider 或持久化用户内容。IOS-02 仅在 Debug Simulator 中显式接入本机只读渲染桥，读取已校验资源；真机与 Release 不启用该桥。Mac 唯一权威的产品方向见 [ADR-0021](../../docs/decisions/0021-macos-ios-client-architecture.md)；API 与配对设计分别见 [ADR-0022](../../docs/decisions/0022-api-and-client-contracts.md)、[ADR-0023](../../docs/decisions/0023-device-pairing-and-local-sync.md)。这里的 Mock 类型是客户端实验代码，不是新的公共协议。

## 打开与运行

在具有 Xcode 和 iPhone Simulator Runtime 的 Mac 上，从仓库根目录执行：

```sh
open clients/ios/AetheriaPreview.xcodeproj
```

选择共享 Scheme `AetheriaPreview` 和一个 iPhone Simulator 后运行。工程直接引用本地 `Packages/AetheriaPreview`，无第三方包或工程生成器。App Target 和模块名均为 `AetheriaPreviewClient`，与领域包 Target 和模块 `AetheriaPreview` 分开；App 产物仍为 `AetheriaPreview.app`。

当前实验配置为 iOS 17、Swift 5 语言模式及 Swift Package tools 5.9；需支持 iOS 17 部署目标且包含可用 iOS Simulator SDK 的 Xcode 工具链。Package 的 macOS 13 条目用于在 Mac 执行状态测试。这些配置不确定产品的最低系统或支持设备矩阵；正式选型仍由 [iOS 平台规格](../../docs/platforms/ios-client.md) 管理。此工程面向 Simulator 预览，尚未配置发行签名、图标和商店提交材料。

## 可体验的行为

| 操作 | 结果 |
|---|---|
| 开始 Mock 预览 | 载入“示例 Mac”、示例伙伴、两条合成对话和两条只读合成记忆 |
| 发送到 Mock | 仅在线、角色已载入且没有未决回合时接受非空草稿；立即记录一次用户提交，逐段显示合成回复，核对完整结果后加入消息记录 |
| 停止生成 | 停用旧片段并请求停止；受理回执与最终回合状态分别展示，核对后才显示中断 |
| 核对状态 | 查询本地 Mock 保存的原回合；不创建新提交，未知结果仍保留原身份 |
| 模拟断开 | 保留示例缓存、新草稿和原提交身份，退役旧流；发送按钮禁用 |
| 模拟重连 | 恢复在线并核对尚未完成的原回合；草稿继续等待手动发送，空缓存不会自动重新载入 |
| 清除本机预览数据 | 清除角色、消息、记忆、草稿与可见回执；保留示例 Host 和连接状态 |
| 重新载入合成示例 | 仅在线且缓存为空时可用；保留此时新写的草稿，不发送它 |
| 模拟撤销 | 立即清空缓存、草稿及 Host；阻止重新载入和发送，直到显式重置 |
| 重置预览 | 回到未开始状态，之后可重新开始 Mock |

草稿最多保留 4,000 个完整 Unicode 字符；聊天保留最近 60 条消息。输出期间可以编辑下一份草稿，片段和最终消息不会主动滚动页面或抢走输入焦点。切页保留回合；进入后台停止投递，返回后核对原回合。内容只属于当前 App 进程，结束本次运行后消失。时间来自固定合成时钟，界面标为“示例时间”，不代表真实同步时间。

默认未配置渲染桥时，角色舞台显示中性系统符号和说明。配置后可运行标明来源的合成画布、已核验本机静态原画或既有 Hiyori 开发样本。DeepSeek 默认形象与八形象素材沿用固定路径和摘要，没有替代绘制；图像、模型和 SDK 不进入 Git。

## 代码布局

| 路径 | 职责 |
|---|---|
| `App/` | 四页、Mock 对话驱动、共用状态与前台 WKWebView 宿主；Debug Simulator 的局部 ATS 配置 |
| `Packages/AetheriaPreview/Sources/` | 缓存、对话与 Avatar 生命周期状态机，以及当前草案 DTO；无 UI、网络或磁盘依赖 |
| `Packages/AetheriaPreview/Tests/` | 状态、清理、回调退役与有界数据测试；`Fixtures/` 的 JSON 与 Python 契约检查共用 |
| `AetheriaPreview.xcodeproj/` | iPhone App、UI 测试 Target 和共享 Scheme |
| `UITests/` | 原 8 项四页/渲染回归及流结束核对、停止、离线/后台恢复、清理后迟到回调测试 |
| `dialogue/` | 对话实验说明与直接读取 canonical OpenAPI/Event 的契约检查 |
| `renderer/` | 私有前台宿主、合成 Adapter、Node 与实际 Chromium 回归 |
| `scripts/renderer_bridge.py` | 只读 loopback 开发资源桥；复用 Spike B 资源校验与 Web Adapter |
| `scripts/validate.py` | 本轮自动验收入口及证据记录 |

`PreviewStore` 协调同一份 `PreviewSession` 草稿/缓存、独立 `DialoguePreviewSession` 及内存 `DialoguePreviewDriver`。值类型状态机没有异步任务；驱动负责可取消的本地分段投递，并独立保存合成最终结果。重连只核对原回合。未来真实传输层需按已验证接口另行接入，Mock 回执不代表 Mac 已提交。

## 自动检查

仅运行可移植状态测试：

```sh
swift test --package-path clients/ios/Packages/AetheriaPreview \
  --scratch-path ../u-aetheria-ios-package-build
```

在项目已有 Python 虚拟环境安装锁定的验约依赖，再运行完整 iOS 自动入口：

```sh
python3 -m pip install -r clients/ios/scripts/requirements-checks.txt
python3 -B clients/ios/scripts/validate.py \
  --output-parent ../u-aetheria-evidence
```

脚本包含七阶段：Dialogue contracts、Renderer Python、Node、Chromium、Swift Package、Simulator `build-for-testing` 与 `test-without-building`。验约直接读取仓库 OpenAPI 与 Event Schema；WebSocket 候选仍标为 Proposed。Chromium 使用现有锁定的 Playwright 和官方安装入口。UI 阶段自动启动正常/失败渲染桥，以 Base64 注入 Runner 后解码成完整 URL，结束时关闭桥并删除临时运行文件。直接从未配置桥的 Xcode Test 入口运行渲染用例会明确失败，请使用本脚本完成正式验收。

优先选择已启动、iOS 17 或以上的可用 iPhone Simulator。可以用 `--simulator-id <UDID>` 或 `IOS_SIMULATOR_ID` 指定已存在的设备。脚本不擦除或关闭模拟器，构建目录与 `.xcresult` 均保存在仓库外。

默认采用工具链自己的 SwiftPM 构建引擎；需要复现指定引擎时，可传入 `--swift-build-system native`、`swiftbuild` 或 `xcode`，以已安装工具链的 `swift test --help` 支持项为准。实际选择会完整保存在阶段命令中。

`summary.json` 记录完整提交 SHA、前后工作树状态、平台、Swift/Xcode 版本、模拟器、各阶段命令和实际退出码。缺少工具链或 Runtime 时记录 `blocked` 并返回 2；失败或工作树不干净时不能作为正式通过证据。人工 UI 检查始终另记，不由自动测试推导为通过。

合并前还须在同一个干净最终提交运行仓库四组检查：

```sh
REDOCLY_TELEMETRY=off python3 scripts/local_checks.py --output-parent ../u-aetheria-evidence
```

遵循 [本地检查与工程交付](../../docs/delivery/ci-cd.md)，不启用 GitHub Actions。最终运行结果记录在 PR，并绑定实际被测 SHA；缺少 macOS 或 Simulator 验收时保持 Draft。

## Simulator 人工验收

记录实际 Xcode 版本、iOS Runtime、设备型号、被测 SHA、结果及截图位置。只输入合成文字。

- [ ] 四页首次进入、载入示例后的状态与 Mock 标记清楚；角色占位无替代美术。
- [ ] 在线编辑草稿，断开后继续编辑；重连后文字不变、发送计数不增，点击发送才增加。
- [ ] 清理后各页不再显示旧角色/消息/记忆/草稿；重连不恢复缓存，显式载入才恢复。
- [ ] 在线及离线各模拟一次撤销；全部页面清理，发送/载入禁用，显式重置后才能重开。
- [ ] 浅色、深色和最大辅助功能字号下，页面文字、按钮、状态和输入可读、可达。
- [ ] 原生辅助功能标签、顺序和操作可达；状态不只靠颜色传达。实际 VoiceOver 实听另行记录，不由结构检查推导。
- [ ] 横竖屏和键盘出现/收起后可以继续编辑、发送及切换页面；减少动态开启时无依赖动画的操作。
- [ ] 对话流式、停止、核对及恢复的新增操作按 [IOS-03 专项](dialogue/README.md#mac-验收)执行；输出期间编辑新草稿不丢字、不抢焦点。

## 后续开发线

| 工作包 | 下一项交付 |
|---|---|
| IOS-01 | 已完成；PR #124 合并，Issue #122 Completed，完整结果见下方 |
| IOS-02 | 已完成；PR #168 合并，Issue #166 Completed，Debug Simulator 前台 Web 候选与实际资源验收详见 [运行说明](renderer/README.md) |
| IOS-03 | 当前切片：本地对话流/中断/核对状态与当前契约草案 fixtures；真实传输待公共接口验证后接入 |
| 配对与同步 | 通过 Spike C 验证身份、信任、撤销和缓存事务后，逐步替换 Mock；不在 IOS-01 内提前定义生产路由 |

第三线的代码入口保持在 `clients/ios/`；主线 Core、SQLite 迁移、公共 API/Event 和现有 Avatar 工程由对应开发线继续推进。

## IOS-01 已完成的验收记录

最终受测 `9153aa7d6c774f071faf64b4b8e95cc1fbe061df` 已通过四组仓库检查、25 项状态测试、Simulator 构建和 5 项 UI 测试；实际最大字号、横屏发送、四页深浅色、减少动态、缓存生命周期与真机 VoiceOver 已按实际版本收齐。陪伴页连续读序使用 iOS 26.6.2，其余三页使用同一签名版本在 iOS 27.2.1 完成。[正式回执](https://github.com/lgw2023/U-AETHERIA/pull/124#issuecomment-7236471719) · [连续读序最终回执](https://github.com/lgw2023/U-AETHERIA/pull/124#issuecomment-7265726857)。

PR #124 合并提交为 `856e5fa62d338d1228a7d781a79a37ca8c3a3b63`；合并后的 iOS 内容与受测版本一致。前序构建、控件标识、大字号输入区与 VoiceOver 焦点修复，以及各轮失败/补验证据保留在 PR 历史记录中。这里的通过结论属于 IOS-01。

## IOS-02 已完成的验收记录

最终受测 `c9532291b5b436af870360fde5040ec00f66949d` 的仓库四组和 iOS 六阶段全部 exit 0，42 项状态、24 项 Python、14 项 Node、7 项 Chromium 及 8 项原生 UI 通过。Simulator 深浅色、最大字号、横屏、系统减少动态、合成生命周期、DeepSeek 原画和 Hiyori 首帧/迟到资源专项通过；实际 VoiceOver 实听未执行。完整结果见 [Mac 回执](https://github.com/lgw2023/U-AETHERIA/pull/168#issuecomment-7268311433)。

PR #168 合并提交为 `34022a13c51b66bc2f13ae39f69803e7b376006c`，887 个文件叶条目的预期合并树与实际树一致。IOS-03 的新增源码须按自己的最终干净提交完成七阶段与仓库四组门禁，历史通过不替代新一轮验收。
