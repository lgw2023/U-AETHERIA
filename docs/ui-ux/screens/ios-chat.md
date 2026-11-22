# iOS Chat

**Feature IDs:** DIA-001、DIA-002；VOI-001 前台语音仍为 P1 Proposed。

## 目的
提供移动端文字聊天；前台语音仅在 VOI-001 被纳入相应版本、配置完成且获准时显示。

## 区域
Navigation Header、Message Timeline、Composer、Voice Controls、Connection Banner。

## 交互
REST 创建 turn；WebSocket 流式更新；App 进入后台时保留已提交消息和草稿。重连按原 request/idempotency key 核对，不重复创建 turn。

历史删除依据 Mac Core 的删除水位和回执更新缓存。收到已提交的删除事件后，失效对应消息、预览和媒体引用，与 cursor 一起应用。iPhone 是否提供发起批量删除的入口待平台与离线命令评审。Host 不可达时，UI 仅展示可核实的本机状态。见 [删除传播](../../database/deletion-and-propagation-matrix.md#消息单删与批量删除提案)。

## 状态
Online、Sending、Accepted、Streaming、Tool Running、Interrupted、Unknown、Offline、Pending Local、Conflict、Host Unavailable。202 Accepted 不显示为完成；Unknown 查询原操作。语音播放与 Live2D 口型回执独立记录，停止本机播放不等于取消任务。
