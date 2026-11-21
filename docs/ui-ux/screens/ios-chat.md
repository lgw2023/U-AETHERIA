# iOS Chat

## 目的
提供移动端聊天和前台语音。

## 区域
Navigation Header、Message Timeline、Composer、Voice Controls、Connection Banner。

## 交互
REST 创建 turn；WebSocket 流式更新；App 进入后台时保留已提交消息和草稿。重连按原 request/idempotency key 核对，不重复创建 turn。

历史删除依据 Mac Core 的删除水位和回执更新缓存。收到已提交的删除事件后，失效对应消息、预览和媒体引用，与 cursor 一起应用。iPhone 是否提供发起批量删除的入口待平台与离线命令评审。Host 不可达时，UI 仅展示可核实的本机状态。见 [删除传播](../../database/deletion-and-propagation-matrix.md#消息单删与批量删除提案)。

## 状态
Online、Sending、Streaming、Tool Running、Interrupted、Offline、Pending Local、Conflict、Host Unavailable。语音播放与 Live2D 口型回执独立记录。
