# 聊天、流式输出与打断

1. 用户选择角色并输入；UI 生成稳定 request_id/idempotency_key。
2. REST 创建 turn；202 只表示接受。
3. WebSocket 订阅该 turn 的 deltas/tool status。
4. 客户端按 message_id + sequence 去重和渲染。
5. 语音/Avatar 独立消费语义输出并回传 receipt。
6. 用户插话：客户端立即停止旧音频/表现；向 Core 请求中断生成。已启动工具单独显示状态。
7. 网络断开：保留本地输入草稿，查询原 request_id 状态；不得创建新回合替代未知请求。
8. 完成后拉取权威消息，更新历史和上下文游标。
