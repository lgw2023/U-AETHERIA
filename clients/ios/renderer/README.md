# IOS-02 · 前台渲染接入与生命周期

[Issue #166](https://github.com/lgw2023/U-AETHERIA/issues/166) 延续已合并的 [IOS-01](https://github.com/lgw2023/U-AETHERIA/pull/124)。本切片把既有 [Spike B](../../../spikes/avatar/README.md) Web 候选接入 SwiftUI 陪伴页，建立首帧、资源所有权、静态策略和失败恢复。它使用本机 iPhone Simulator 的 Debug 构建；真实设备渲染和生产资源分发留在后续工作包。

## 可以体验的变化

| 情况 | 页面行为 |
|---|---|
| 未配置本机资源桥 | 保留明确的中性占位；四页 Mock 照常使用 |
| 配置合成来源 | 显示标明“合成渲染夹具”的几何画布，确认实际非透明首帧后进入显示状态 |
| 配置已核验静态来源 | 显示项目既有原画；默认 DeepSeek 蓝鱼，按既有清单校验摘要 |
| 配置 Hiyori 候选 | 使用现有固定 Web 脚本和已校验 Hiyori 资源，显示“Hiyori 模型测试” |
| 停止动态、减少动态、低电量或严重热压力 | 使用静态模式；每次有效模式变化重新确认当前首帧 |
| 切离陪伴页、进入后台、清缓存、撤销或重置 | 立即使当前请求失效，释放 Web 宿主及动画资源 |
| 返回前台或陪伴页 | 创建新代次，只接受当前新首帧；不恢复过期动作或口型 |
| 加载失败、超时或 Web 内容进程退出 | 显示原生降级说明和显式重试；草稿、聊天和记忆继续可用 |

角色像素不承担交互或辅助功能焦点。状态、说明和停止/恢复/重试均为原生控件，允许文字换行；Web 画面从辅助功能树隐藏。

## 代码和所有权

- `AvatarPreviewSession` 是独立 Foundation 值类型，原 `PreviewSession` 保持负责 Mock 数据。有效请求包含资源身份、单调代次和 animated/static 模式；相同上下文幂等，失败不自动循环重试。
- `AvatarPreviewStage` 合并 Tab、scene、角色、减少动态、低电量和热状态。`AvatarWebView` 等待 UIKit 正式挂窗且尺寸有效后才加载；12 秒首帧期限从实际加载开始。
- 首帧消息核对当前 WebView、主 frame、完整 URL、origin、代次、模式及来源。加载完成或旧消息不能直接证明首帧。移除宿主时清除消息处理器、代理、超时与 JS 资源。
- `host.js` 复用现有 `Coordinator` 和 `PixiAdapter`，合成、静态、模型来源分别实现适配。本地展示不调用 Core 命令或权威绑定接口。
- 共享 `spikes/avatar/web/renderer.js` 的最小兼容扩展跟踪尚未完成的 Pixi 准备，供新宿主取消；取消时立即释放已分配的 App/GL，迟到模型继续销毁。现有播放和通道接口保持原样。
- `renderer_bridge.py` 复用 `run.prepare`、`Catalog` 与固定静态图校验，只快照已经核验的字节。每次启动的随机端口/token、Host/Origin/Referer 和资源成员白名单限定访问；没有写入或转发接口。

## 平台及资源范围

桥地址必须是 `http://127.0.0.1:<port>/<token>/`。App 仅在 `DEBUG && targetEnvironment(simulator)` 读取 `--preview-renderer-url`；真机及 Release 不读取这个参数。只有 Simulator Debug 的 Info.plist 对 `127.0.0.1` 设置 HTTP 例外，不配置全局任意加载。此项依据 Apple 的 [iOS 17 起 IP 地址 ATS 规则](https://developer.apple.com/documentation/bundleresources/information-property-list/nsapptransportsecurity/nsallowslocalnetworking)。

| 来源 | 输入与授权范围 |
|---|---|
| `synthetic` | 原创代码即时绘制的非角色几何夹具，不需要图像、模型或 SDK |
| `portrait` | 已获准本机八形象包；调用 `portraits.read_portrait` 的固定路径和 SHA-256，默认 DeepSeek |
| `model` | 显式提供已获准 Hiyori.model3.json 与现有固定摘要 Web 脚本目录；沿用 Spike B 的 iOS 允许范围 |

YUI 不输入 iOS。图片、模型、脚本 vendor 和 SDK 均不加入 Git 或公开包。本机输入、署名与授权沿用 [M2.0 记录](../../../docs/implementation/m20-live2d-renderer.md) 和 [素材范围](../../../docs/quality/avatar-workshop-asset-rights-audit-2026-11-24.md)。本桥在 Simulator 中与 Mac 共享 loopback，不代表真实 iPhone 已与 Mac 配对。

## 自动验收入口

从干净的最终 PR 提交运行：

```sh
python3 scripts/local_checks.py --output-parent ../u-aetheria-evidence
python3 clients/ios/scripts/validate.py --output-parent ../u-aetheria-evidence
```

完整 iOS 入口现包含 Dialogue contracts、Renderer Python、Node、实际 Chromium、Swift Package、Simulator 构建和 UI 七个阶段；[IOS-03 说明](../dialogue/README.md)记录新增验约依赖。可以使用 `--simulator-id <已安装的 iPhone UDID>`。Chromium 复用 `spikes/avatar/art-preview` 的锁定依赖及本机浏览器；无需新建一套 SDK 或 Runtime。

UI 阶段自动创建正常与失败两个临时合成桥。生成的 `.xctestrun` 在原目录复制一份私有临时文件，以 Base64 传递两个地址。Runner 解码后将完整 URL 作为启动参数传给 App，避免 Xcode 展开测试路径时将 `http://` 改为 `http:/`。副本与原文件同目录，保持 `__TESTROOT__` 含义；原文件不被修改。阶段结束关闭桥并删除临时副本。缺少桥配置时，新 UI 用例失败，不跳过。无需人工抄 token 或为日常回归操作手机。

可单独执行开发检查：

```sh
python3 -B -m unittest discover -s clients/ios/scripts/tests -v
node --test clients/ios/renderer/tests/host.test.cjs
python3 clients/ios/scripts/renderer_browser_checks.py --output ../u-aetheria-evidence/ios-renderer-browser
swift test --package-path clients/ios/Packages/AetheriaPreview --scratch-path ../u-aetheria-ios-package-build
```

Node 测试运行宿主及真实 Coordinator/Adapter 的受控环境；Chromium 测试实际绘制画布，但 native handler 是模拟的。两者均不替代 WKWebView/Simulator，也不证明真实素材通过。Chromium 产物包含 `browser-results.json`、合成动态/静态 PNG。Swift 包保留 IOS-01 的 25 项状态测试，并新增 17 项表现生命周期测试；原生 UI 保留原 5 项，新增 3 项首帧/恢复、静态策略及失败时文字操作回归。

## 单独查看本机素材

本节用于 Mac 对原画和 Hiyori 的独立验收；正式自动入口始终使用合成来源。在仓库外准备本轮临时目录，启动以下一种桥并保持进程运行：

```sh
python3 clients/ios/scripts/renderer_bridge.py --source synthetic --connection-file <仓库外目录>/connection.json
python3 clients/ios/scripts/renderer_bridge.py --source portrait --appearance DeepSeek --art-pack <已授权八形象包目录> --connection-file <仓库外目录>/connection.json
python3 clients/ios/scripts/renderer_bridge.py --source model --model <已授权Hiyori目录>/Hiyori.model3.json --libs <既有Web脚本目录> --connection-file <仓库外目录>/connection.json
```

每次只选择一条命令；连接文件必须尚不存在。文件由脚本以 0600 创建，含本次 `base_url`。先用正式入口构建并安装 Debug App，再将该值作为 `--preview-renderer-url` 的参数启动同一 Simulator App。需要诊断时加 `--preview-renderer-test-diagnostics`，页面显示代次和模式。完整 URL 只用于这次本机启动，不写入 PR 摘要。结束对桥发送 SIGTERM 或 Ctrl-C，连接文件与临时缓存自动清理。

仅合成来源支持 `--fault load-failed`、`--fault empty-frame` 或 `--fault delayed --delay-ms 15000`。它们分别验证失败、空帧拒绝及原生首帧超时；不会用合成画面替换加载失败的真实角色。Debug 的 `--preview-ui-test-reduce-motion` 只在进程内启用静态策略，标签明确注明夹具来源，不改变系统设置。

## Mac 专项回执

正式门禁应绑定同一完整 SHA、前后干净工作树、实际工具链/Runtime/设备、各阶段退出码和原始摘要。随后在同一正式构建上记录：

1. 合成舞台实际出现；切四页、Home 后返回、清缓存、撤销与重开后代次正确，无旧画面恢复。
2. 动态/静态、缺失或失败桥、显式重试均可理解；故障时文字输入和显式 Mock 发送仍正常。
3. 深浅色、最大辅助功能字号和横屏下，状态与停止/恢复/重试控件可读、可达，画面不覆盖原生输入。检查新增控件的辅助功能标签及顺序；结构检查与实际 VoiceOver 实听分别记证。
4. 实际开启 Simulator 的系统减少动态，验证静态策略并恢复原设置。低电量/热压力分支以状态测试记录，不主动给设备制造热压力。
5. 用已有获准八形象原件核对默认 DeepSeek 蓝鱼，单独记录输入摘要与实际截图。Hiyori Web 候选另记真实首帧、停止、离页/后台释放和返回；禁止用合成结果替代这两项。

本包的真机 Renderer 为未实现范围，不要求为了 Simulator 宿主重新安装真机 App 或重做 IOS-01 全部旁白专项。新增控件若发现实际可访问性缺陷，修复后按新提交重跑适用检查。

正式结果以 Issue #166 对应 PR 的最终 head 回执为准。失败或未运行的必需本地门禁保持 Draft；GitHub Actions 保持关闭。
