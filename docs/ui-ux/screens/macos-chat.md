# macOS Chat

## 目的
提供完整文字、语音、附件和工具交互。

## 区域
- Header：角色头像/名称、Host/DSH 状态、角色切换。
- Timeline：用户/角色消息、附件、引用、工具状态和时间。
- Composer：文字、附件、语音输入、发送和打断。
- Side Panel：可选上下文、记忆证据和工具执行详情。

## 数据
Conversation、Turn、Message、Delivery、ToolReceipt。REST 创建回合；WebSocket 接收 delta/status；REST 查询最终 turn。

## 交互
发送、停止生成、取消工具（单独操作）、重试未知请求、复制/导出、跳转原始证据。未知状态必须提供“核对状态”，不自动重复执行。

## 状态
Empty、Loading History、Sending、Accepted、Streaming、Tool Running、Interrupted、Unknown、Offline Draft、Failed。
