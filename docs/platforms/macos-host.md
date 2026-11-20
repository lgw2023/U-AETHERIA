# macOS Host 工程说明

## 职责

macOS Host 管理 Electron Main/Renderer（当前候选）、Companion Core、陪伴专用 DSH Runtime、Perception Provider、SQLite、资源目录和 iPhone 配对 API。

## 进程生命周期

Main 是应用启动/退出协调者；Core 是业务数据唯一写入者；DSH 由独立 adapter 管理；Perception 只在授权有效时启动。每个子进程记录 installation_id、process_generation、版本、健康状态和退出码。退出时只停止本安装启动的进程，不影响用户工作 DSH。

## 原生能力

需要原生权限的能力可以通过 Swift helper 或 Electron 原生模块实现。前台应用/窗口、ScreenCaptureKit、通知、麦克风、辅助功能等分别登记 capability 和权限状态。helper 的进程认证、IPC、签名和升级与主应用一起审计。

## 本机 API

默认只允许配对局域网设备访问。服务发现不作为身份认证。REST/WebSocket 使用加密通道、配对凭据和角色范围授权。具体 listener 绑定、TLS 证书、Bonjour service type、证书轮换待 ADR-0023 Spike。

## 数据与运维

SQLite 由 Core 独占写入；启用 WAL、外键和迁移版本。备份包含一致性数据库快照与资产 manifest。健康页分别显示 Core、DB、DSH、Perception、API 和资源状态。

## 待验证

Electron 与 SwiftUI 的长期边界、最低 macOS、Apple Silicon/Intel、ScreenCaptureKit 权限行为、登录启动、签名/公证、自动更新和 Core 打包方式。
