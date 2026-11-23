# DIA-002 回合控制、插话与失败恢复

- **Status:** Committed
- **Priority:** P0
- **Platforms:** macOS / iPhone
- **ADR:** 0003、0009、0022
- **UI:** Composer、DialogueTimeline、ToolProgress、OperationStatus

## 1. 目标

用户能够在生成过程中插话、取消生成、查看工具执行状态，并在断线或 Host 重启后恢复真实状态。文本生成取消与外部工具副作用取消必须分开表达。

## 2. 行为定义

- Interrupt：用户提交新输入，旧回合按策略停止继续生成；是否取消正在运行的工具取决于 DSH 可取消能力。
- Cancel Turn：对指定 turn_id 发出取消命令。
- Cancel Tool：对指定 tool_call_id 发出取消请求；只有执行方确认才标记 cancelled。
- Recover：查询原 turn/operation/tool_call 状态，不创建新的副作用请求。
- Unknown：无法确认外部副作用是否完成；只允许对账，不盲目重试。

## 3. API/协议

- POST /characters/{character_id}/turns/{turn_id}/cancel：body 携带 expected_generation（可附 reason），请求追踪 ID 与 Idempotency-Key 使用 OpenAPI 定义的 header，返回 202 Operation；不把 request_id 再写成未定义的 body 字段。
- GET /characters/{character_id}/turns/{turn_id}：查询原回合状态。
- GET /operations/{operation_id}：查询异步取消/工具状态。
- WebSocket 传输 delta、tool status 和 turn lifecycle event。
- DSH Adapter 将取消映射到上游运行时能力；上游不支持取消时返回明确的 unsupported/unknown，不伪造成功。

M1.0 本机插话只向同一对话当前活动回合发出定向取消，新输入继续按持久队列派发。Core 读取 DSH 终态后提交取消历史，流式片段单独处理。公开取消 Operation 与回执映射继续评审。[M1.0 实测](../../implementation/m10-identity-conversation.md)

## 4. 状态

Turn：Created → Accepted → Streaming → Completed / Interrupted / Failed / Unknown。
Tool：NotStarted → Running → CancelRequested → Cancelled / Succeeded / Failed / Unknown。
取消命令自身也有 operation 状态。Turn Interrupted 不代表工具副作用已回滚。

## 5. UI 状态

Sending、Streaming、Cancel Requested、Interrupted、Recovering、Unknown Outcome、Completed、Failed。Unknown 显示“正在核对”，提供查询状态入口，不显示成功/失败猜测。

## 6. 验收

- 同幂等键重复取消返回同一 operation。
- 用户插话停止旧 delta/音频/口型，不覆盖新回合。
- 工具完成后收到取消不回滚已发生副作用。
- 网络断开后查询原 turn_id/tool_call_id。
- Core/DSH 重启后恢复状态并对账，不自动重复执行未知副作用。
