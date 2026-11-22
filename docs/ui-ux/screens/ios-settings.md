# iOS Settings

**Feature ID:** DEV-001；权限与通知按当前 capability 分别显示。

## Sections
- Mac Host：配对主机、在线状态、重新连接。
- Pairing：设备身份、授权能力、撤销配对。
- Cache：缓存范围、清理和最后同步时间。
- Notifications：系统通知权限和角色主动通知偏好；APNs 发送方/服务方案未定，见 [OD-017](../../implementation/open-decisions.md#od-017)。
- Privacy：本地缓存、诊断导出、数据说明。
- About：应用版本、API 版本、支持链接。

## 安全交互
撤销配对需确认影响。Host 确认撤销后拒绝后续访问；客户端获知后阻断受保护缓存并执行本机凭据/缓存清理。若 iPhone 离线时用户只移除了本机连接，明确显示“已移除本机连接，尚未确认 Host 撤销”，不能把本地清理冒充服务端撤销。断线、清除缓存、撤销 Pairing 和删除 Mac 角色数据分别标注；具体离线撤销协调见 [OD-026](../../implementation/open-decisions.md#od-026) / [OD-028](../../implementation/open-decisions.md#od-028)。
