# iOS Companion

## 目的
在 iPhone 前台与同一角色互动。

## 区域
- Avatar Stage：前台 Live2D；可关闭动画以节省电量。
- Character Header：角色名、最近同步时间、Mac Host 连接状态。
- Recent Interaction：最近对话/主动消息。
- Quick Entry：进入聊天、语音、查看记忆。

## 离线
展示 Offline Banner 和 last_synced_at；允许查看授权缓存、保存草稿。不能在离线状态显示人格已成长或记忆已写入 Mac。

## 生命周期
App 前台建立连接；后台停止依赖常驻 WebSocket。回到前台重新验证 pairing、host_instance_id 和 cursor。
