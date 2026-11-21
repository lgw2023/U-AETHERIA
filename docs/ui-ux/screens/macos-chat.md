# macOS Chat

**Feature IDs:** DIA-001、DIA-002；VOI-001（P1 Proposed）仅在相应能力可用时进入本页。

## 目的
提供完整文字、历史和工具进度交互。附件按实际支持的数据类别与授权显示；语音作为 VOI-001 的可选扩展，不阻断 P0 文字闭环。

## 区域
- Header：角色头像/名称、Host/DSH 状态、角色切换。
- Timeline：用户/角色消息、附件、引用、工具状态和时间。
- Composer：文字、附件、语音输入、发送和打断。
- Side Panel：可选上下文、记忆证据和工具执行详情。

## 数据
Conversation、Turn、Message、Delivery、ToolReceipt。REST 创建回合；WebSocket 接收 delta/status；REST 查询最终 turn。

## 交互
发送、停止本机播放、请求停止生成、请求取消任务/工具（按可取消能力单独展示）、核对原请求、复制/导出和跳转原始证据。停止播放不等于取消 Core/DSH 任务；取消请求不撤销已经发生的工具副作用。Unknown 先核对原 operation，再按结果决定后续动作，不提供盲目“重试未知请求”。

## 状态
Empty、Loading History、Sending、Accepted、Streaming、Tool Running、Interrupted、Unknown、Offline Draft、Failed。
