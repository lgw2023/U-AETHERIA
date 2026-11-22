# WebSocket 协议草案

**状态：Proposed；流消息与 Receipt Schema 尚未冻结，见 [OD-023](../implementation/open-decisions.md#od-023)。**

## Endpoint

配对客户端拟通过安全连接访问 /api/v1/stream。握手携带 Authorization Header，不在 query string 中携带 Token；具体客户端握手承载方式须由兼容性验证确认。

REST 提交创建/取消回合及其他业务命令，WebSocket 负责流式增量、状态、订阅和执行回执。旧草案中的客户端 turn.start、turn.cancel 不再作为并行写入入口；分别使用 OpenAPI 的 submitDialogueTurn、cancelDialogueTurn。回执报告已经发生的执行结果，不能借回执提交新的业务动作。

## 客户端消息

| type | 必需字段 | 语义 |
|---|---|---|
| subscribe | cursor, topics | 订阅允许的事件主题 |
| receipt.ack | event_id（有来源事件时）, delivery_id, status | 报告本设备实际结果；通道、代次和认证绑定仍需 Receipt Schema |
| ping | nonce | 保活和延迟测量 |

## 服务端消息

以下是连接内流消息 type，不是 Event Registry 中 event_type 的别名。持久事件使用 event 包装并保持完整 Event Envelope；cursor 属于同步/传输包装，不添加到禁止额外字段的内部 envelope。

| type | 必需字段 | 语义 |
|---|---|---|
| stream.ready | server_instance_id, cursor | 握手和同步起点 |
| event | cursor, event envelope | 包装获准事件；event_type 来自当前 Registry |
| turn.accepted | request_id, turn_id, status | 受理状态，对应已登记的 dialogue.turn.accepted 事实 |
| message.delta | turn_id, message_id, sequence, text_delta | 临时流片段，不等于 dialogue.message.committed |
| tool.status | turn_id, tool_call_id, status | 工具状态投影；持久事实为 agent.tool.status_changed |
| turn.completed | turn_id, message_id, final_sequence | 流完成提示；Registry 当前未登记 dialogue.turn.completed |
| turn.interrupted | turn_id, reason, last_sequence | 中断投影；相关事实为 dialogue.turn.interrupted |
| error | code, request_id, retryable | 协议/请求错误；不能单凭它推断工具副作用失败 |

流消息 Schema、与持久事件的去重关联、完成/失败事件注册和乱序恢复统一在 OD-023 收敛，不能由客户端自行扩展 Registry。receipt.ack 不是持久事件消费 cursor ACK；同步 ACK 与快照接口尚未定义，不能从一个 delivery receipt 推进整页同步水位。

## 顺序与恢复

- event_id 是事件身份；cursor 是某客户端可继续读取的位置，两者不可互换。
- 持久事件按已认证来源与 event_id 去重，并检查 payload_hash；同 ID 不同 hash 是冲突。
- message.delta 使用 message_id + sequence 去重。缺片段时查询已提交消息/原 turn；当前没有承诺按片段补发的专用 REST 路由。
- cursor 只能在本地缓存和事件应用同一事务成功后前进。
- 断线重连先恢复获准事件与删除/撤权水位，再处理用户已明确提交且获准离线排队的命令。未发送草稿继续留在本地，不因重连自动发送。
- turn.accepted 不表示完成；turn.completed 是流提示，权威消息和回合状态由 GET turn 核对。消息已提交仍不代表文字、音频或 Avatar 已送达。
- 临时 delta、音频片段和过期表现不因持久事件重放而再次播放。

## 流控与安全

slow_down / retry_after 是待定义控制信号。客户端不得无限缓存音频或屏幕数据。每条消息受大小上限约束，数值待实测。权限撤回、设备撤销和角色切换使不再获准的订阅与迟到投递失效。原始屏幕内容不得作为通用事件广播到其他设备。
