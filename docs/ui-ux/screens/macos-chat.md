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

### 历史和清理

- 完整聊天工具栏与紧凑聊天菜单都能打开历史。支持角色、日期、发言人和关键词筛选，长列表增量加载。跳转原文及返回历史结果时保留选中项和阅读位置。
- 清理菜单提供「仅清显示」「清当前上下文和显示」和「选择消息」。每项显示对应范围。单条删除也可从消息菜单进入。
- 多选显示数量。确认页列出所选消息和清理范围，用户可在提交前退出。提交后展示 Core 的处理状态。部分失败提供查看清理进度的入口，沿原操作查询或重试。
- 归档语音可用时显示播放控件。启用候选连播功能时提供暂停、停止和连播开关。清除对应消息时关闭回放。

操作语义见 [DIA-001](../../product/feature-specifications/DIA-001-dialogue.md#历史与当前会话)。

## 状态
Empty、Loading History、Sending、Accepted、Streaming、Tool Running、Interrupted、Unknown、Offline Draft、Failed。
