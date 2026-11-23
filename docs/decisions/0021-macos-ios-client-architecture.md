# ADR-0021 macOS 主端与 iPhone 配对客户端架构

**状态：已确认产品方向；实现细节待验证。** 确认日期：2026-11-20。依赖 ADR-0001、0002、0005、0006、0014、0015、0020。

## 决策

1. macOS 是首版 Companion Core 的权威主机，负责角色状态、人格、记忆、关系、主动策略、感知编排及陪伴专用 DSH。
2. iPhone 是配对移动客户端，不运行完整 DSH，也不承载角色权威状态。
3. Mac 可用且网络可达时，iPhone 连接 Mac Core；Mac 离线时，iPhone 只能浏览本地已缓存内容、编辑本地草稿和执行明确标注为本地的有限操作。离线操作不得伪装成已同步或已改变角色权威状态。
4. 首版不提供云端 Core、强制账号体系或自动云同步。远程 Relay 是未来独立决策，不得将 Mac 本地端口直接暴露到公网。
5. macOS 与 iOS 使用各自原生系统能力和 UI 技术，共享领域模型、API 契约、事件语义和资源 manifest，而非强求共享整个客户端实现。
6. macOS 继续保留既有 Windows 目标的规划兼容性，但当前优先交付顺序调整为 macOS 主端与 iPhone 客户端；Windows 具体交付窗口另行评审。

## 平台职责

| 能力 | macOS 主端 | iPhone 客户端 |
|---|---|---|
| Companion Core / SQLite 权威写入 | 是 | 否 |
| 陪伴 DSH Runtime | 是 | 否 |
| 人格、记忆、关系更新 | 权威提交 | 查看/提交命令，由 Mac 确认 |
| Live2D | 桌面常驻与互动 | App 前台互动 |
| 前台应用/窗口感知 | 经用户授权 | 不提供等价全局监测 |
| 屏幕理解 | 经系统及应用分用途授权 | 用户主动分享/选择内容 |
| 主动决策 | 持续运行的本地主循环 | 接收 Mac 决策结果；不依赖常驻后台 Agent |
| 语音 | 本地设备与授权 Provider | 前台语音交互 |
| 通知 | macOS 通知 | 前台投递/适用本地通知；APNs 及发送服务仍待 OD-017，不作首发已具备能力 |
| 离线 | 主机本地运行 | 缓存浏览、草稿和有限本地功能 |

上表是平台职责分配，不改变 [Feature Catalog](../product/feature-catalog.md) 的优先级：VOI-001 语音、PER-003 iOS 主动分享为 P1 Proposed；APNs 见 [OD-017](../implementation/open-decisions.md#od-017)。

iOS 不提供 macOS 桌面式的全局应用监测能力。屏幕分享、后台任务、音频及通知均遵循 iOS 生命周期和权限规则。不得以私有 API、持续后台保活或不透明采集绕过系统限制。

## 客户端技术方向

- macOS：现有 Electron/Vue 桌面壳可继续作为首选候选；原生 Swift helper 用于明确需要原生系统 API 的能力。是否将主壳逐步迁移为 SwiftUI，待性能、权限和维护成本原型比较后决定。
- iOS：SwiftUI 原生应用；Live2D Native/Metal 或 Web 渲染方案通过 Cubism 授权、性能、资源复用和 App Store 兼容性测试选定。
- 共享层：OpenAPI、JSON Schema、版本化领域模型和测试 fixture。Swift 客户端由 OpenAPI Generator 或等价方案生成/校验，工具选型待验证。
- Core：沿用 Python Companion Core 的候选方案；iOS 不直接运行 Python Core。

Spike A 首轮验证范围为 macOS Host、Core 与 DSH 的本机进程通信。iPhone 仍由配对服务连接 Mac Core。配对、缓存与离线行为由 Spike C 验证。[Spike A 验证报告](../spikes/spike-a-results.md)

## 网络与配对

iPhone 通过用户发起的配对流程连接 Mac。首选局域网发现和加密连接；服务发现、证书信任、密钥轮换和跨子网连接方式由 ADR-0023 定义。配对失败时提供手动连接/二维码等候选路径，最终 UX 待 Spike 决定。不得要求用户开放公网端口。

## 未决技术事项

- macOS 最低版本、Apple Silicon/Intel 支持窗口。
- iOS 最低版本、设备支持矩阵。
- Live2D iOS Native 与 Web 渲染的选型。
- macOS Electron + Swift helper 与全 SwiftUI 的长期边界。
- iPhone 前台、锁屏、后台通知与音频的具体能力矩阵。
- 同一局域网以外是否提供用户自建 VPN 指南；不等同于官方 Relay。

## 验收

Mac Core 停止时，iPhone 明确显示离线状态，只展示缓存并允许保存草稿；不得显示“记忆已保存”或“角色已成长”。Mac 恢复后按 ADR-0023 对账。Mac 与 iPhone 同一角色的文本、人格版本、衣装选择和授权状态一致。拒绝系统权限后相关能力显示 unavailable，不阻断基本聊天。App Store 构建不包含桌面专属权限或不支持的后台运行假设。


## 实施规格映射

- [产品概览与用户旅程](../product/README.md)
- [平台能力矩阵](../platforms/capability-matrix.md)
- [macOS/iOS 信息架构](../ui-ux/information-architecture.md)
- [前端工程边界](../frontend/architecture.md)

### 双端表现候选验证

AppKit 与 UIKit 探针通过相同资源清单在 Mac 与 iPhone Simulator 实测 Metal 和 WKWebView。Mac Core 可以在 Renderer 离线时完成下一回合。设备支持窗口、生产壳及真机热管理仍依 OD-013～015。[M2.0 双端实测](../implementation/m20-live2d-renderer.md)

### M2.1 macOS 应用壳候选

桌宠 launcher 可连接已有 Host，也可显式启动并管理 Host。关闭独立角色窗口保留角色会话；退出 launcher 时只收尾自己启动的 Host。AppKit 处理显示器和输入，Core 通过有作用域的本机 IPC 确认表现回执。WKWebView 与 Metal 使用同一窗口生命周期。此实现提供 OD-014 的验证输入。[M2.1 报告](../implementation/m21-macos-pet-window.md)
