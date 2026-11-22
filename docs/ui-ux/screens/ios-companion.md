# iOS Companion

**Feature IDs:** DIA-001, DIA-002, MEM-001, MEM-002, AVA-001, DEV-001  
**状态：Proposed UI contract；iOS 为前台陪伴客户端，不承诺后台常驻 Agent。**

## 目的

在 iPhone 前台与同一角色互动，并查看 Mac Host 同步状态。

## 区域

- Avatar Stage：前台 Live2D；可关闭动画或降低帧率策略（具体阈值待平台实测）。
- Character Header：角色名、Host 连接、最近同步时间、当前角色版本。
- Recent Interaction：最近对话和已投递主动消息。
- Quick Entry：聊天、记忆中心、角色资料、设备状态。
- Composer：文字输入；语音入口仅在 VOI-001 能力实际可用且授权后展示。
- Sync/Offline Banner：Host Offline、Pending Local、Conflict、Pairing Revoked。

## 离线

展示 Offline Banner 和 last_synced_at；允许查看授权缓存、保存草稿。草稿标记 pending_local；恢复连接后先同步权威状态，未发送草稿继续等待用户发送。只有明确提交且获准排队的命令才重新校验权限与 expected_version 后处理。不能在离线状态显示人格已成长或记忆已写入 Mac。

## 生命周期

App 前台建立连接；进入后台时停止依赖常驻 WebSocket。回到前台重新验证 pairing、host_instance_id、permission watermark 和 cursor。Host 撤销后立即拒绝旧凭据；客户端获知撤销后阻断受保护缓存访问并清理，按需由用户重新配对。离线期间不能声称已远程清除该设备。

## 状态

Loading、Host Offline、Paired、Syncing、Pending Local、Conflict、Revoked、Cache Cleanup、Avatar Degraded。聊天失败与 Avatar 失败独立展示。

## 验收

断网草稿、恢复同步、版本冲突、cursor 重置、配对撤销、缓存清理、低电量关闭动画、后台恢复和语音未配置时的文字降级。
