# WebSocket 协议草案

## Endpoint

配对客户端通过安全连接访问 /api/v1/stream。握手携带 Authorization Header，不在 query string 中携带 Token。

## 客户端消息

| type | 必需字段 | 语义 |
|---|---|---|
| subscribe | cursor, topics | 订阅允许的事件主题 |
| turn.start | request_id, character_id, text | 创建一次对话回合 |
| turn.cancel | request_id, turn_id | 请求取消当前生成；不等于撤销已执行工具 |
| receipt.ack | event_id, delivery_id, status | 报告客户端实际送达/播放状态 |
| ping | nonce | 保活和延迟测量 |

## 服务端消息

| type | 必需字段 | 语义 |
|---|---|---|
| stream.ready | server_instance_id, cursor | 握手和同步起点 |
| event | event_id, cursor, event_type, payload | 持久事件 |
| turn.accepted | request_id, turn_id, status | Core 已接受回合 |
| message.delta | turn_id, message_id, sequence, text_delta | 流式文本片段 |
| tool.status | turn_id, tool_call_id, status | DSH 工具状态摘要 |
| turn.completed | turn_id, message_id, final_sequence | 回合完成 |
| turn.interrupted | turn_id, reason, last_sequence | 回合中断 |
| error | code, request_id, retryable | 协议错误 |

## 顺序与恢复

- event_id 是事件身份；cursor 是某客户端可继续读取的位置，两者不可互换。
- 客户端按 event_id 去重，并按 cursor 恢复。
- message.delta 使用 message_id + sequence；重复片段丢弃，缺序列时请求补齐或重新获取最终消息。
- cursor 只能在本地缓存和事件应用同一事务成功后前进。
- 断线重连时先恢复事件，再提交离线草稿。
- 客户端收到 turn.accepted 不应显示为已完成；最终状态由 turn.completed 或可查询状态决定。

## 流控与安全

服务端可以发送 slow_down / retry_after。客户端不得无限缓存音频或屏幕数据。每条消息受大小上限约束；实际上限待实测确定。权限撤回、设备撤销和角色切换会使相关订阅失效。服务器不得将未授权的原始屏幕内容广播到其他设备。
