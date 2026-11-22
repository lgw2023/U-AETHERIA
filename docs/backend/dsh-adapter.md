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

## 不变量
- DSH session 不等同 Character ID 或 Conversation ID。
- 角色上下文由 Core 组装；DSH 不成为长期记忆权威。
- 工作 DSH 事件必须由用户显式配对并最小化传输。
- 工具副作用结果以 DSH receipt 为准。
- 模型/插件配置生效状态区分 approved、saved、loaded、available。
- DSH 不可用时不静默切换其他 Provider。
