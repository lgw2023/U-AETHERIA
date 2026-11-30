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

## IOS-03 当前实验

[本地对话预览](../../../clients/ios/dialogue/README.md)复用四页 App 的唯一草稿与消息缓存。显式发送后只计一次用户提交，临时片段单列并标为未核对；本地 Mock 最终快照确认后，以稳定消息 ID 加入完整合成回复。流结束提示不直接完成回合。

“停止生成”先停用旧片段，再等待停止回执和原回合核对。“核对状态”保留原提交身份，未知结果不重发。切页不新建回合；离线或后台返回只核对原回合，新草稿保持未发送。清理、撤销、重置同步退役回调并清除本轮内容。

回复分段和最终加入记录不主动滚动或重新聚焦输入框，允许用户继续编辑下一份草稿。状态、临时片段、停止和核对均为原生可访问控件，最大字号时按钮纵向排列。Debug 的手动事件控件只在显式测试参数下出现。

当前驱动没有 REST/WS 连接，也没有真实工具执行；契约兼容样例按当前 Proposed 定义验证。实际布局、辅助功能和生命周期结果以 IOS-03 受测提交的 Mac 回执为准。
