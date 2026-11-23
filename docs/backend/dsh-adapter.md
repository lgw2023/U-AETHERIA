# DSH Adapter Contract

DSH Adapter 是 Core 与独立陪伴 DSH Runtime 之间的唯一集成边界。

## 能力
- start/restore/rotate session generation；
- create turn、stream delta、cancel generation；
- list tools/plugins and runtime health；
- receive approval requests and tool receipts；
- correlate DSH session/request/tool IDs with product turn IDs；
- query unknown operation status；
- stop only the Companion-owned runtime.

## D6 首轮接口缺口

标准 SDK 的 `session/resume` 恢复会话，`session/wait` 等待空闲。精确的回合取消和工具结果查询仍需适配方案。Core 负责关联 operation、DSH session/message 与 tool call ID。断线后仅凭同一调用的可靠执行回执决议 Unknown。[Spike A 验证报告](../spikes/spike-a-results.md)

## D6 第二轮桥接原型

标准 SDK 负责会话提交和恢复。实验桥接复用 DSH 的实时帧、按运行身份调用原生取消，并提供同一工具调用的持久回执查询。Core 按真实回合终态提交，等待队列和 ID 去重由 Core 管理。未取得持久回执时保留 Unknown。协议及边界见 [Spike A 第二轮报告](../spikes/spike-a-round-2.md)。

## M0 实际接口

异步 Adapter 由独立 Core 调用。包含提交、实时取帧、定向取消、持久结果查询及一次性工具许可。Core 保留跨进程重启的业务队列和 operation 状态，旧运行 session 冷读对账。[M0 初验](../implementation/m0-runtime.md)

## M0.1 历史重建

Core 在派发前经 Adapter 的 `seed_history` 把版本化快照注入新 Session。锁定 DSH 的桥接使用 `systemPrompt.context`。原 Session 仅冷查 tool call 和 turn 证据，独立的工具回执与回合状态以 Core 对账结果为准。[M0.1 初验](../implementation/m01-conversation-history.md)

## M0.2 按 Session 批量对账

`reconcile_session(session, targets)` 输入原生用户消息 ID、可选原生回合号和是否需要终态，按输入顺序返回可用证据。Core 分组后由同一个 Adapter 逐 Session 调用，检查两级身份再幂等写入。工具调用和回执关联到同一原生回合与 call ID，回执可在回合 Unknown 时独立恢复。

`openReconciliation`、`reconcilePage` 和 `closeReconciliation` 是 Core 专用桥接 RPC。桥接拒绝当前 Session 和有活跃 Agent 的 Session，用 `SessionPersistence.open(id, 'read')` 读旧 Session 并构建一次索引。页上限为 24 个 operation、128 KiB，超限的单条证据保留 Unknown，其他项继续返回。不可读、身份歧义、回执缺失或修复占位均保留对应未知状态。此流程仅查询旧 Session，恢复在另一个 Session 进行。[实现与实测](../implementation/m02-context-reconciliation.md)

## M1.0 角色作用域

产品 Turn、Message 和 Conversation 由 Core 生成。每个带角色回合的 DSH Session 使用对应 Conversation 的 Core 快照及原生独立身份。当前 Adapter 继续使用同一历史扩展入口，支持可选 Identity 和 Experience References，并将原生 assistant/tool 时间交给 Core 记录来源。计划轮换时冷查刚离开的 Session，异常恢复时按 M0.2 批量查询待定证据。[M1.0 实测](../implementation/m10-identity-conversation.md)

## 不变量
- DSH session 不等同 Character ID 或 Conversation ID。
- 角色上下文由 Core 组装；DSH 不成为长期记忆权威。
- 工作 DSH 事件必须由用户显式配对并最小化传输。
- 工具副作用结果以 DSH receipt 为准。
- 模型/插件配置生效状态区分 approved、saved、loaded、available。
- DSH 不可用时不静默切换其他 Provider。

## M1.4 私有认知预览

Core 为该回合选择投影，用现有 `systemPrompt.context` 传输，SQLite Manifest 留在本机。当前用户输入照常由 `session/prompt` 独立提交。晚到终态按 Core 的原始接收方与实际注入来源复验，DSH 旧日志始终只作为冷读证据。[集成验证](../implementation/m14-cognitive-integration.md)
