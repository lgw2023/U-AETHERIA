# iOS Chat

**Feature IDs:** DIA-001、DIA-002；VOI-001 前台语音仍为 P1 Proposed。

## 目的
提供移动端文字聊天；前台语音仅在 VOI-001 被纳入相应版本、配置完成且获准时显示。

## 区域
Navigation Header、Message Timeline、Composer、Voice Controls、Connection Banner。

## 交互
REST 创建 turn；WebSocket 流式更新；App 进入后台时保留已提交消息和草稿。重连按原 request/idempotency key 核对，不重复创建 turn。

## 状态
Online、Sending、Accepted、Streaming、Tool Running、Interrupted、Unknown、Offline、Pending Local、Conflict、Host Unavailable。202 Accepted 不显示为完成；Unknown 查询原操作。语音播放与 Live2D 口型回执独立记录，停止本机播放不等于取消任务。
