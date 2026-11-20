# 系统状态机

状态机中的运行状态、角色行为和角色情绪必须分离。状态迁移由 Core 或所属客户端模块负责，UI 仅投影状态。

## Companion Runtime
Starting → Ready | Degraded | Failed；Ready ↔ Degraded；Ready/Degraded → Stopping → Stopped。失败恢复需新 process_generation。Ready 只表示 Core 与 DB 可服务，不代表 DSH、Perception、Avatar 全部可用。

## Dialogue Turn
Created → Accepted → Streaming → Completed；Streaming → Interrupted | Failed；工具执行状态独立为 NotStarted / Running / Succeeded / Failed / CancelRequested / Unknown。生成取消不等于工具取消。Unknown 必须对账，不能盲目重试副作用。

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
