# 聊天、流式输出与打断

**Feature IDs:** DIA-001、DIA-002。页面：[macOS Chat](../screens/macos-chat.md)、[iOS Chat](../screens/ios-chat.md)。场景：E2E-02；取消验收：DIA-03、DIA-04，见 [验收矩阵](../../implementation/acceptance-matrix.md)。

1. 用户选择角色并输入；UI 生成稳定 request_id/idempotency_key。
2. REST 创建 turn；202 只表示接受。
3. WebSocket 订阅该 turn 的 deltas/tool status。
4. 客户端按 message_id + sequence 去重和渲染。
5. Core 业务消息提交、文字投递、Avatar 展示和启用后的语音播放分别记录；收到流式 delta 不代表最终消息已提交。语音属于 VOI-001（P1 Proposed），未启用时仍完成文字主链。
6. 用户插话：客户端立即停止旧音频/表现，并按用户意图向 Core 请求停止生成；取消任务/工具另按其可取消能力处理。只停止播放不自动取消任务；已完成副作用不因中断消失。
7. 网络断开：保留本地输入草稿；恢复可达后查询原 request_id/operation 状态，不创建新回合替代未知请求，也不自动发送未提交草稿。
8. 完成后拉取权威消息，更新历史和上下文游标。
