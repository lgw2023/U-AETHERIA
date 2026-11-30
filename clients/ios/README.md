# iPhone 客户端 · IOS-01 / IOS-02

[IOS-01 / PR #124](https://github.com/lgw2023/U-AETHERIA/pull/124) 已完成并合入主线：独立 SwiftUI App、可移植 Swift Package 状态机和确定性 Mock，包含陪伴、对话、记忆、设置四页。当前 [IOS-02 / Issue #166](https://github.com/lgw2023/U-AETHERIA/issues/166) 接入前台渲染候选，交付状态与生命周期、Simulator Debug 宿主、合成回归和静态降级；操作说明见 [Renderer README](renderer/README.md)。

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
| 发送到 Mock | 仅在线且角色已载入、草稿非空时接受；产生一条固定回复和对应 Mock 回执 |
| 模拟断开 | 保留本次运行中的示例缓存与草稿；发送按钮禁用 |
| 模拟重连 | 恢复在线；草稿继续等待手动发送，缓存不会自动重新载入 |
| 清除本机预览数据 | 清除角色、消息、记忆、草稿与可见回执；保留示例 Host 和连接状态 |
| 重新载入合成示例 | 仅在线且缓存为空时可用；保留此时新写的草稿，不发送它 |
| 模拟撤销 | 立即清空缓存、草稿及 Host；阻止重新载入和发送，直到显式重置 |
| 重置预览 | 回到未开始状态，之后可重新开始 Mock |

草稿最多保留 4,000 个完整 Unicode 字符；聊天保留最近 60 条消息。内容只属于当前 App 进程，结束本次运行后消失。后台切换本身不等于退出进程。时间来自固定合成时钟，界面标为“示例时间”，不代表真实同步时间。

默认未配置渲染桥时，角色舞台显示中性系统符号和说明。配置后可运行标明来源的合成画布、已核验本机静态原画或既有 Hiyori 开发样本。DeepSeek 默认形象与八形象素材沿用固定路径和摘要，没有替代绘制；图像、模型和 SDK 不进入 Git。

## 代码布局

| 路径 | 职责 |
|---|---|
| `App/` | 四页、共用状态与前台 WKWebView 宿主；Debug Simulator 的局部 ATS 配置 |
| `Packages/AetheriaPreview/Sources/` | Mock 与独立 Avatar 生命周期状态机；无 UI、网络或磁盘依赖 |
| `Packages/AetheriaPreview/Tests/` | 连接、草稿、清理、撤销、回执、确定性与有界数据测试 |
| `AetheriaPreview.xcodeproj/` | iPhone App、UI 测试 Target 和共享 Scheme |
| `UITests/` | 原 5 项回归及新增 3 项渲染首帧、生命周期、静态策略和失败时文字操作测试 |
| `renderer/` | 私有前台宿主、合成 Adapter、Node 与实际 Chromium 回归 |
| `scripts/renderer_bridge.py` | 只读 loopback 开发资源桥；复用 Spike B 资源校验与 Web Adapter |
| `scripts/validate.py` | 本轮自动验收入口及证据记录 |

`PreviewStore` 只把页面操作送入 `PreviewSession`。状态机不自行创建异步任务；`reconnect()` 不调用发送或载入。未来真实传输层应在协议验证后单独接入，不把 Mock 回执映射为 Mac 已提交。

## 自动检查

仅运行可移植状态测试：

```sh
swift test --package-path clients/ios/Packages/AetheriaPreview \
  --scratch-path ../u-aetheria-ios-package-build
```

完整 iOS 自动入口（含 IOS-02）：

```sh
python3 clients/ios/scripts/validate.py \
  --output-parent ../u-aetheria-evidence
```

脚本依次运行 Renderer Python、Node、Chromium、Swift Package、Simulator `build-for-testing` 与 `test-without-building`。Chromium 使用现有 `spikes/avatar/art-preview` 锁定的 Playwright，复用本机已安装的浏览器；缺失时通过同一官方安装入口准备。UI 阶段自动启动正常与失败两个临时合成桥，将配置仅注入测试 Runner，结束时关闭桥并删除临时运行文件。直接从未配置桥的 Xcode Test 入口运行新增用例会明确失败，请使用本脚本完成正式验收。

优先选择已启动、iOS 17 或以上的可用 iPhone Simulator。可以用 `--simulator-id <UDID>` 或 `IOS_SIMULATOR_ID` 指定已存在的设备。脚本不擦除或关闭模拟器，构建目录与 `.xcresult` 均保存在仓库外。

默认采用工具链自己的 SwiftPM 构建引擎；需要复现指定引擎时，可传入 `--swift-build-system native`、`swiftbuild` 或 `xcode`，以已安装工具链的 `swift test --help` 支持项为准。实际选择会完整保存在阶段命令中。

`summary.json` 记录完整提交 SHA、前后工作树状态、平台、Swift/Xcode 版本、模拟器、各阶段命令和实际退出码。缺少工具链或 Runtime 时记录 `blocked` 并返回 2；失败或工作树不干净时不能作为正式通过证据。人工 UI 检查始终另记，不由自动测试推导为通过。

合并前还须在同一个干净最终提交运行仓库四组检查：

```sh
python3 scripts/local_checks.py --output-parent ../u-aetheria-evidence
```

遵循 [本地检查与工程交付](../../docs/delivery/ci-cd.md)，不启用 GitHub Actions。最终运行结果记录在 PR，并绑定实际被测 SHA；缺少 macOS 或 Simulator 验收时保持 Draft。

## Simulator 人工验收

记录实际 Xcode 版本、iOS Runtime、设备型号、被测 SHA、结果及截图位置。只输入合成文字。

- [ ] 四页首次进入、载入示例后的状态与 Mock 标记清楚；角色占位无替代美术。
- [ ] 在线编辑草稿，断开后继续编辑；重连后文字不变、发送计数不增，点击发送才增加。
- [ ] 清理后各页不再显示旧角色/消息/记忆/草稿；重连不恢复缓存，显式载入才恢复。
- [ ] 在线及离线各模拟一次撤销；全部页面清理，发送/载入禁用，显式重置后才能重开。
- [ ] 浅色、深色和最大辅助功能字号下，页面文字、按钮、状态和输入可读、可达。
- [ ] VoiceOver 顺序与按钮名称可理解，状态变化有播报；状态不只靠颜色传达。
- [ ] 横竖屏和键盘出现/收起后可以继续编辑、发送及切换页面；减少动态开启时无依赖动画的操作。

## 后续开发线

| 工作包 | 下一项交付 |
|---|---|
| IOS-01 | 已完成；PR #124 合并，Issue #122 Completed，完整结果见下方 |
| IOS-02 | 当前首个切片：接入既有 [Spike B](../../spikes/avatar/README.md) Web 候选；生命周期、首帧、静态降级与来源验收，详见 [运行与验收](renderer/README.md) |
| IOS-03 | 完成对话流/中断/恢复的客户端状态与契约 fixtures，按已验证公共接口接入 |
| 配对与同步 | 通过 Spike C 验证身份、信任、撤销和缓存事务后，逐步替换 Mock；不在 IOS-01 内提前定义生产路由 |

第三线的代码入口保持在 `clients/ios/`；主线 Core、SQLite 迁移、公共 API/Event 和现有 Avatar 工程由对应开发线继续推进。

## IOS-01 已完成的验收记录

最终受测 `9153aa7d6c774f071faf64b4b8e95cc1fbe061df` 已通过四组仓库检查、25 项状态测试、Simulator 构建和 5 项 UI 测试；实际最大字号、横屏发送、四页深浅色、减少动态、缓存生命周期与真机 VoiceOver 已按实际版本收齐。陪伴页连续读序使用 iOS 26.6.2，其余三页使用同一签名版本在 iOS 27.2.1 完成。[正式回执](https://github.com/lgw2023/U-AETHERIA/pull/124#issuecomment-7236471719) · [连续读序最终回执](https://github.com/lgw2023/U-AETHERIA/pull/124#issuecomment-7265726857)。

PR #124 合并提交为 `856e5fa62d338d1228a7d781a79a37ca8c3a3b63`；合并后的 iOS 内容与受测版本一致。前序构建、控件标识、大字号输入区与 VoiceOver 焦点修复，以及各轮失败/补验证据保留在 PR 历史记录中。这里的通过结论属于 IOS-01；IOS-02 新提交仍须完成本轮正式门禁。
