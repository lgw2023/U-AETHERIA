# 系统状态机

状态机中的运行状态、角色行为和角色情绪必须分离。状态迁移由 Core 或所属客户端模块负责，UI 仅投影状态。本文件使用领域语义名称；HTTP/WS/IPC 的实际字段、大小写和枚举以各自 Schema 为准，不把每张状态机直接合并进一个 wire enum。

## Companion Runtime
Starting → Ready | Degraded | Failed；Ready ↔ Degraded；Ready/Degraded → Stopping → Stopped。失败恢复需新 process_generation。Ready 只表示 Core 与 DB 可服务，不代表 DSH、Perception、Avatar 全部可用。

## Dialogue Turn
Created → Accepted → Streaming → Completed；Streaming → Interrupted | Failed；排队、工具运行和流式生成可在不同阶段重叠，不强制每个回合都经过同一线性路径。工具状态独立记录 NotStarted / Running / Succeeded / Failed / CancelRequested / Cancelled / Unknown；只有执行方确认才进入 Cancelled。生成取消不等于工具取消。Unknown 必须对账，不能盲目重试副作用。

当前 POST turn 仅枚举 accepted/queued，GET turn.status 仍是未限定 string；Message.content_status 为 streaming/committed/interrupted/failed。领域状态到 API、DSH 和 WS 的完整映射见 [数据契约](../api/data-contracts.md)，缺口归 [OD-023](../implementation/open-decisions.md#od-023)。

## Character Behavioral State
Available、Engaged、Resting、Away 是行为投影，不是身份生命周期。可被用户输入覆盖；自动状态必须带 source、valid_until 和 confidence。情绪另存为连续值与更新时间，不可把“sad”当作 runtime failure。

## DSH Runtime
Stopped → Starting → Connected；Connected → ModelUnconfigured / Degraded / Disconnected；Disconnected → Starting。插件状态分 Installed、Approved、Configured、Loaded、Available，不能合并成单一 enabled。

## Pairing
ChallengeCreated → AwaitingApproval → Active → Revoked | Expired。任何请求都校验当前 Pairing 状态；撤销后刷新/访问凭据失效。

## Sync
Offline → Connecting → Syncing → Connected；Connected → Offline；Syncing → Conflict。缓存应用与 cursor 前进必须在一个本地事务中提交。Conflict 进入用户处理或安全重取，不能 last-write-wins 覆盖人格/记忆/授权。

## Avatar
Unloaded → Loading → Ready → Playing；Loading → Failed；Playing → Interrupted/Ready。每次模型切换增加 generation，只有当前 generation 的首帧回执能更新角色当前展示资源。

## Permission
Unknown → Prompted → Granted / Denied；Granted → Revoked / Expired。permission_version 每次改变递增；采集开始、模型发送和投递前都检查版本。

## Cross-Module Operation

任何跨模块异步流程应由稳定 operation_id 表示，并使用以下通用状态语义：

Requested → Accepted → Running → Completed / Failed / Cancelled / Expired / Unknown。

- Accepted：权威接收方已受理，不代表所有下游完成。
- Running：至少一个必需阶段正在执行。
- Completed：该 Operation 定义的全部必需阶段均有成功 Receipt。
- Failed：确定失败，记录可恢复阶段和错误码。
- Cancelled：执行方确认取消；不推断已发生副作用被回滚。
- Expired：超过 expires_at，不再执行新的副作用。
- Unknown：无法确定副作用状态，必须查询原 operation_id。

一个业务流程可以有多个子 Operation。父流程只有在所有必需子阶段完成后才能 Completed；可选能力降级需记录为 Degraded，不阻断核心流程。

当前 HTTP Operation.status 仅有 accepted/running/completed/failed/unknown/cancelled。Requested、Expired、Degraded、Cleanup Pending 和 Partial Failure 是此处的领域阶段/能力结果，尚未完整映射到 HTTP 状态与 progress/receipt 字段；不得发送未声明枚举或将其压成虚假的 completed，见 [OD-021](../implementation/open-decisions.md#od-021)。

## E2E Capability State

用户体验的总体状态由 Core/Client Capability Projection 组合，不应使用单一全局 Online/Offline 代替：
- Core Ready/Degraded/Unavailable；
- DSH Configured/Unconfigured/Disconnected；
- Memory Ready/Degraded/Unavailable；
- Perception Granted/Denied/Revoked/Unavailable；
- Avatar Ready/Degraded/Unavailable；
- Voice Disabled/Ready/Unavailable（P1）；
- Sync Connected/Offline/Conflict/Revoked；
- Delivery Available/Restricted/Unknown。

Core Ready 不代表全部可选能力 Ready。UI 应逐能力表达状态，手动文字聊天能力由实际 Core/DSH 状态决定。
