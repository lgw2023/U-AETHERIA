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

## IOS-03 已交付的本地实验

[本地对话预览](../../../clients/ios/dialogue/README.md)复用四页 App 的唯一草稿与消息缓存。显式发送后只计一次用户提交，临时片段单列并标为未核对；本地 Mock 最终快照确认后，以稳定消息 ID 加入完整合成回复。流结束提示不直接完成回合。

“停止生成”先停用旧片段，再等待停止回执和原回合核对。“核对状态”保留原提交身份，未知结果不重发。切页不新建回合；离线或后台返回只核对原回合，新草稿保持未发送。清理、撤销、重置同步退役回调并清除本轮内容。

回复分段和最终加入记录不主动滚动或重新聚焦输入框，允许用户继续编辑下一份草稿。状态、临时片段、停止和核对均为原生可访问控件，最大字号时按钮纵向排列。Debug 的手动事件控件只在显式测试参数下出现。

该驱动没有 REST/WS 连接，也没有真实工具执行；契约兼容样例按当前 Proposed 定义验证。[PR #174](https://github.com/lgw2023/U-AETHERIA/pull/174) 已合并，受测 `81126990188159337054bad7bd4c20a1b5a606c9` 的 83 项 Swift 和 12 项原生 UI 测试、布局及生命周期专项通过；实际 VoiceOver 实听未执行。[Mac 回执](https://github.com/lgw2023/U-AETHERIA/pull/174#issuecomment-7272942889)记录本切片的实际结论。

## IOS-04 Core 会话实验

[IOS-04 / Issue #180](https://github.com/lgw2023/U-AETHERIA/issues/180) 增加独立的原生 Core 会话页，已实现、待 Mac 验收。入口仅在 Debug Simulator 显式启用；通过真实 `URLSession` 和 `127.0.0.1` 临时桥访问专属合成 Host/Core，完整结果以实际 SQLite 为权威。默认四页 Mock 保持既有行为。

显式发送分配一次 operation，显示 Core 返回的 turn 与状态。临时前缀单独展示，完整回复由原操作查询确认；停止显示 Core 的实际取消受理结果，最终中断继续由原操作核对。断开、重连、切页及 Home 返回保留操作身份和下一份未发送草稿。提交回执丢失进入待核对，恢复时继续查询原 operation，不创建第二次提交；连接失败保留明确错误状态。

回复来自既有 `mock` adapter，当前模式使用私有开发传输，不是本页上方的生产 REST/WS、配对或同步交付。新增 4 项 UI 的真实 receipt 须在 Mac 与对应 SQLite audit 逐项核对；Swift 网络探针的自动核对属于另一套独立运行证据。详细运行与验收范围见 [Core 会话说明](../../../clients/ios/core-session.md)。
