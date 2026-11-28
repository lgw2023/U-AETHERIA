# iPhone 客户端 · IOS-01

[Issue #122](https://github.com/lgw2023/U-AETHERIA/issues/122) 的首个代码切片：独立 SwiftUI App、可移植 Swift Package 状态机和确定性 Mock。四个 Tab 为陪伴、对话、记忆、设置。

本轮只运行内存中的预览。界面不连接真实 Mac，也不调用 Provider、持久化数据或申请系统权限。Mac 唯一权威的产品方向见 [ADR-0021](../../docs/decisions/0021-macos-ios-client-architecture.md)；API 与配对设计分别见 [ADR-0022](../../docs/decisions/0022-api-and-client-contracts.md)、[ADR-0023](../../docs/decisions/0023-device-pairing-and-local-sync.md)。这里的 Mock 类型是客户端实验代码，不是新的公共协议。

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

角色舞台使用明确标注的中性系统符号占位。正式 DeepSeek 默认形象和既有八形象素材沿用原有定义，本轮没有替代绘制或复制角色素材。

## 代码布局

| 路径 | 职责 |
|---|---|
| `App/` | 四个 SwiftUI 页面、共用状态提示、内存状态包装 |
| `Packages/AetheriaPreview/Sources/` | Foundation 值类型状态机与合成数据；无 UI、网络或磁盘依赖 |
| `Packages/AetheriaPreview/Tests/` | 连接、草稿、清理、撤销、回执、确定性与有界数据测试 |
| `AetheriaPreview.xcodeproj/` | iPhone App、UI 测试 Target 和共享 Scheme |
| `UITests/` | 四页导航、离线重连与手动发送、撤销清理，以及最大字号/横屏发送的 Simulator 回归测试 |
| `scripts/validate.py` | 本轮自动验收入口及证据记录 |

`PreviewStore` 只把页面操作送入 `PreviewSession`。状态机不自行创建异步任务；`reconnect()` 不调用发送或载入。未来真实传输层应在协议验证后单独接入，不把 Mock 回执映射为 Mac 已提交。

## 自动检查

仅运行可移植状态测试：

```sh
swift test --package-path clients/ios/Packages/AetheriaPreview \
  --scratch-path ../u-aetheria-ios-package-build
```

完整 IOS-01 自动入口：

```sh
python3 clients/ios/scripts/validate.py \
  --output-parent ../u-aetheria-evidence
```

脚本依次运行 Swift Package 测试、Simulator `build-for-testing` 和 `test-without-building`；优先选择已启动、iOS 17 或以上的可用 iPhone Simulator。可以用 `--simulator-id <UDID>` 或 `IOS_SIMULATOR_ID` 指定已存在的设备。脚本不擦除或关闭模拟器，构建目录与 `.xcresult` 均保存在仓库外。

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
| IOS-01 | 当前四页 Mock 切片，经最终本地门禁与 Simulator 验收后合并 |
| IOS-02 | 接入既有 [Spike B](../../spikes/avatar/README.md) 前台渲染候选，单独核对资源授权、生命周期和降级 |
| IOS-03 | 完成对话流/中断/恢复的客户端状态与契约 fixtures，按已验证公共接口接入 |
| 配对与同步 | 通过 Spike C 验证身份、信任、撤销和缓存事务后，逐步替换 Mock；不在 IOS-01 内提前定义生产路由 |

第三线的代码入口保持在 `clients/ios/`；主线 Core、SQLite 迁移、公共 API/Event 和现有 Avatar 工程由对应开发线继续推进。

## IOS-01 Mac 补验后的布局收尾

2026-11-28 的 Mac 交接报告记录：原提交 `573a1b3` 的仓库四组检查通过，但 Xcode 构建暴露 App Target 与 Package Target 的同名产物冲突。分支 `lgw/ios-01-mac-acceptance` 的 [de88d26](https://github.com/lgw2023/U-AETHERIA/commit/de88d269320cedfbc50a154f256b87fe3d8bb326) 修复该冲突及页面标识覆盖子控件标识的问题，并通过四组检查、25 项状态测试、模拟器构建和原有 3 项 UI 测试；环境为 macOS 26.5.1、Xcode 26.6、iPhone 17 Pro Simulator / iOS 26.5。这些是回传的 Mac 结果，原始证据保留在 Mac。

Mac 分支现已推送，本次已将其实际修复与大字号/横屏补丁 [255a14c](https://github.com/lgw2023/U-AETHERIA/commit/255a14cb64a0b8fab16ebee8b32a8f2c154a7905) 整合，保留两侧提交历史。Xcode Target、共享 Scheme、四页控件标识和构建输出目录的修复均保留；UI 测试同时采用准确的状态文字查询与内容区域滚动。**整合后的新提交仍须重新执行最终 Mac 验收，`de88d26` 的通过结果不代替新提交的结果。** [PR #124](https://github.com/lgw2023/U-AETHERIA/pull/124) 记录当前完整 head、各项实际结果与未完成项。

### 对话页修复

消息和输入区使用同一个稳定的滚动层级，避免在最大字号或横屏键盘下压缩输入区高度。辅助功能字号下，字数统计和发送按钮纵向排列；按钮和说明允许完整换行，不限制用户字号。旋转时输入框不因切换页面结构而重建。标识保留在具体控件上，不给页面容器设置会覆盖后代的标识。

### 新增回归与实际补验

UI 测试从 3 项扩为 5 项，新增最大字号和横屏发送场景。Debug App 接受 `--preview-ui-test-max-type`，仅在进程内注入 SwiftUI `.accessibility5`；测试附件记录这个夹具来源，不修改系统字号，也不把夹具通过记为系统设置或 VoiceOver 已验证。

新增最大字号测试分别在键盘显示时检查输入可用、在键盘收起后滚动到发送按钮和输入说明执行 `.textClipped` 审计并保存截图。Apple 的[可访问性审计](https://developer.apple.com/documentation/accessibility/performing-accessibility-audits-for-your-app)只覆盖当时可见元素，仍需实际查看截图。横屏测试验证旋转后草稿保留、键盘收起/重开、显式发送和切页返回后无重复消息。

在整合后的最终提交补验：

- [ ] 最大系统辅助功能字号：竖屏/横屏、键盘显示/收起时，发送文字与输入说明完整且可滚动访问。
- [ ] 横屏显式发送成功；发送后切换四页并返回，消息保留且无重复。
- [ ] VoiceOver 实际朗读顺序、草稿编辑、发送、离线/撤销播报与焦点恢复。
- [ ] 系统减少动态开启后检查进入对话、滚动定位、发送和切页；恢复原设置并记录实际状态。
- [ ] 在干净最终 head 完成仓库四组、状态测试、模拟器构建及全部 5 项 UI 测试；记录完整 SHA 与退出码。

Mac 已有证据应保留。系统卷容量恢复后复用现有 Runtime 和单个测试设备；通过验收脚本的 `--output-parent` 将构建与结果包放到有空间的仓库外目录。CoreSimulator 的系统卷占用仍需有可用空间；指定外置证据目录本身不能解决系统卷已满。不要为这次补验额外下载 Runtime 或批量重建模拟器。
