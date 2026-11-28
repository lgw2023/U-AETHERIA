# macOS Host 工程说明

## 职责

macOS Host 管理 Electron Main/Renderer（当前候选）、Companion Core、陪伴专用 DSH Runtime、Perception Provider、SQLite、资源目录和 iPhone 配对 API。

## 进程生命周期

Host supervisor 是应用启动/退出协调者（Electron 候选中对应 Main）；Core 是业务数据唯一写入者；DSH 由独立 adapter 管理；Perception 只在授权有效时启动。每个子进程记录 installation_id、process_generation、版本、健康状态和退出码。退出时只停止本安装启动的进程，不影响用户工作 DSH。

## 原生能力

需要原生权限的能力可以通过 Swift helper 或 Electron 原生模块实现。前台应用/窗口、ScreenCaptureKit、通知、麦克风、辅助功能等分别登记 capability 和权限状态。helper 的进程认证、IPC、签名和升级与主应用一起审计。

## 本机 API

本机 UI/内部服务通过受限 IPC 或已认证本机 API 访问 Core；局域网 API 只允许已配对且获准的设备访问。loopback 绑定和服务发现均不作为身份认证。设备 REST/WebSocket 使用加密通道、配对凭据和角色范围授权。具体 listener 绑定、TLS 证书、Bonjour service type、证书轮换待 ADR-0023 Spike。

## 数据与运维

SQLite 由 Core 独占写入；启用 WAL、外键和迁移版本。备份包含一致性数据库快照与资产 manifest。健康页分别显示 Core、DB、DSH、Perception、API 和资源状态。

## 待验证

Electron 与 SwiftUI 的长期边界、最低 macOS、Apple Silicon/Intel、ScreenCaptureKit 权限行为、登录启动、签名/公证、自动更新和 Core 打包方式。

M2.1 的角色窗口拥有独立 PID，可通过菜单栏与键盘恢复。监督进程负责签发本地资源租期、识别自有 Host 与重启 Renderer。进程连接仅使用受限 Unix socket 与带租期的 IPv4 loopback。Core 重启时重获语义意图并按新 epoch 确认。[桌宠运行入口](../../spikes/avatar/pet/README.md)

固定本机应用由 AppKit Bootstrap 协调同一配置的重复打开。Python launcher 在包内启动私有 bridge 和预编译 Renderer。自有 Host 持有独占目录锁，启动方核对 Host PID；父管道关闭后 Host 结束本次 Core/DSH 链路。连接已有 Host 仅使用该目录的私有 socket。依赖路径、数据目录与操作入口见[本机安装说明](../operations/macos-installation.md)。
