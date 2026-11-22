# 关键交互时序图

以下为目标逻辑时序，实际进程边界由 ADR-0021 与后续验证确定。图中的领域命令/阶段不自动成为 REST 字段或事件注册名；当前线协议覆盖见 [E2E 映射](e2e-api-ipc-event-map.md)。Core 内部服务共享单写者边界，DSH 调用均经过 Adapter。

## 1. 文字对话

```mermaid
sequenceDiagram
  participant UI as macOS/iOS UI
  participant API as Companion API
  participant Core as Companion Core
  participant DB as SQLite
  participant DSH as DSH Runtime
  UI->>API: POST turn + request_id + idempotency_key
  API->>Core: authorize + deduplicate
  Core->>DB: commit turn, user message and outbox
  Core->>DSH: invoke with context snapshot
  DSH-->>Core: stream deltas / tool events
  Core-->>UI: WebSocket deltas
  DSH-->>Core: final result
  Core->>DB: commit assistant message and outbox
  Core-->>UI: turn.completed stream status
  UI-->>Core: independent display receipt
```

## 2. 记忆纠正/遗忘

```mermaid
sequenceDiagram
  participant UI
  participant Core
  participant DB
  participant Derived as Index and Context
  UI->>Core: correct or forget with stable identity
  Core->>Core: validate scope and version policy
  Core->>DB: correction version or forget tombstone + outbox
  Core-->>UI: operation accepted
  Core->>Derived: invalidate affected projections
  Derived-->>Core: individual cleanup receipts
  Core->>Core: check all required consumers
  Core-->>UI: completed or cleanup pending
```

Correct 创建纠正版本，Forget 建立认知抑制/遗忘标记，不能把两者都画成删除来源。完整跨设备传播见第 12 节。当前 HTTP forget 尚缺版本前置条件，Operation 尚缺逐消费者清理字段，见 [OD-021](../implementation/open-decisions.md#od-021)。

## 3. 主动搭话

```mermaid
sequenceDiagram
  participant P as Perception/Scheduler
  participant Core
  participant Policy as Permission/Do-not-disturb
  participant DSH
  participant UI as Delivery Client
  P->>Core: observation/event with expiry and dedupe key
  Core->>Policy: evaluate current permissions and quiet rules
  Policy-->>Core: allow / suppress + reason
  Core->>DSH: generate proactive candidate (if allowed)
  DSH-->>Core: text / action proposal
  Core->>Policy: re-check before delivery
  Core->>UI: deliver or suppress
  UI-->>Core: actual display/audio receipt
```

## 4. Mac-iPhone 配对与同步

```mermaid
sequenceDiagram
  participant Mac
  participant Phone
  participant API
  participant DB
  Mac->>API: create short-lived challenge
  Phone->>API: redeem challenge + device proof
  API->>Mac: request host approval
  Mac->>API: approve device and requested scope
  API->>DB: Core commits pairing
  API-->>Phone: short-lived credential
  Phone->>API: GET events?cursor=...
  API->>DB: authorize pairing and read outbox
  API-->>Phone: events + next cursor
  Phone->>Phone: atomic cache apply + cursor commit
```

## 5. 语音回合

语音采集、ASR、文本回合、TTS、音频播放、口型回执是独立可取消阶段。语音识别未确认的 partial transcript 不创建正式用户消息；TTS 失败不删除已提交文字；打断后旧回合的迟到音频必须被 generation/token 丢弃。

## 6. 工具取消与未知状态

取消请求发给 DSH 后，Core 记录 cancel_requested。只有 DSH 确认取消才变为 cancelled；如果连接中断则为 unknown，恢复后查询原 tool_call_id。不得创建新的工具调用来“重试”一个状态未知的副作用。

## 7. 角色认知与成长闭环

```mermaid
sequenceDiagram
  participant Source as Committed Interaction
  participant Core
  participant Memory as Experience and Memory
  participant Growth as Domain Services
  participant Context
  Source->>Core: message or authorized observation
  Core->>Memory: validate source, actor, subject and scope
  Memory-->>Core: committed memory or no-op
  Core->>Growth: eligible evidence and current versions
  Growth->>Growth: independent candidate and policy validation
  Growth-->>Core: per-domain commit, pending, reject or no-op
  Core->>Context: refresh valid source versions
  Context-->>Core: next-turn context manifest
```

Growth 是 Personality、Relationship、Emotion、Goal 的图示分组，不是新写入模块。各领域分别维护自己的状态和证据，允许独立 no-op；DSH 输出不能直接提交人格、关系或记忆。Persona 默认自动演化范围仍由 OD-001 决定。

## 8. 感知到主动搭话的决策闭环

```mermaid
sequenceDiagram
  participant Provider
  participant Policy as Core Observation and Policy
  participant Proactive
  participant DSH
  participant Client
  Provider->>Policy: observation request and grant version
  Policy-->>Provider: allow or suppress
  Provider->>Policy: minimal observation and expiry
  Policy->>Policy: validate source, scope and current grant
  Policy->>Proactive: eligible trigger, if any
  Proactive->>Proactive: dedupe, expiry, DND, busy and value
  Proactive->>DSH: generate candidate if allowed
  DSH-->>Proactive: content proposal
  Proactive->>Policy: final delivery gate
  Policy-->>Proactive: allow or suppress with reason
  Proactive->>Client: deliver only if allowed
  Client-->>Proactive: actual channel receipt
```

Observation 被接受不代表必须产生 Trigger 或主动消息。任何阶段都可 no-op/suppress/defer；撤权后旧观察、候选和迟到回执不能授权新的投递。已发生回执可作为待验证执行记录，但不能扩大原授权。

## 9. Avatar 表现意图与 Renderer 回执

```mermaid
sequenceDiagram
  participant Core
  participant Coordinator
  participant Assets
  participant Renderer
  participant Audio
  Core->>Coordinator: semantic intent and user preferences
  Coordinator->>Assets: active binding and capabilities
  Assets-->>Coordinator: validated manifest and mapping
  Coordinator->>Renderer: resolved intent with generation and expiry
  Renderer-->>Coordinator: accepted or unsupported or failed
  Renderer-->>Coordinator: started and completed receipts
  Audio-->>Coordinator: actual playback and playback_id if enabled
  Coordinator->>Renderer: matching lip-sync cues
  Core->>Coordinator: user stop or lifecycle invalidation
  Coordinator->>Renderer: cancel affected commands
  Renderer-->>Coordinator: interrupted or stopped receipt
```

Renderer 只消费语义意图和资源能力，不读取 Memory/Relationship 正文。用户 Stop/Still、权限变化和 generation 变化使相关旧命令失效。没有真实 Voice 播放时不产生 lip-sync cue；表现回执不直接改写认知。

## 10. 首次创建角色到可用状态

```mermaid
sequenceDiagram
  participant UI as First Run
  participant API
  participant Core as Identity and Policy
  participant Avatar as Asset and Renderer
  participant Adapter as DSH Adapter
  UI->>API: create character with idempotency key
  API->>Core: validate owner and create
  Core-->>UI: character_id and creation receipt
  UI->>API: request presentation selection
  API->>Core: validate rights and channel policy
  Core->>Avatar: stage validated resource with generation
  Avatar-->>Core: first-frame receipt or failure
  Core-->>UI: active binding or fallback state
  UI->>API: optional provider setup and health request
  API->>Core: authorized setup use case
  Core->>Adapter: configure or query companion DSH
  Adapter-->>Core: configured, unconfigured or degraded
  Core-->>UI: capability projection
```

Character 创建、Avatar 加载和 DSH 配置是三个独立结果；Avatar/DSH 失败不撤销已创建角色。UI 不直连 DSH 或数据库，配置 Use Case 的具体 API/IPC 路由仍按覆盖矩阵补齐。

## 11. 跨模块成长提交边界

第 7 节描述共同输入，具体写入仍分域进行：

| 领域 | 提交前置 | 权威结果 |
|---|---|---|
| Memory | 来源、主体、scope、用户纠正与遗忘校验 | MemoryItem 新版本或 no-op |
| Personality | 有效证据、字段策略、锁定与基准版本 | Persona 新版本或 pending/rejected/stale |
| Relationship | 主体/维度、独立证据与同源效果去重 | 关系账本事件或 no-op |
| Emotion | 明确角色/用户主体及有效期 | 短期状态投影，不替代人格 |
| Goal/Commitment | 目标接受条件；承诺另需表达/接受证据 | 领域状态，不等于现实 Task 已完成 |

用户编辑、scope、permission 和证据有效性优先；任何一个领域成功不代替其他领域完成，UI 不显示统一的“全部成长成功”。

## 12. 记忆遗忘与跨设备清理

```mermaid
sequenceDiagram
  participant UI
  participant Core as Memory and Operation
  participant Derived as Index and Context
  participant Sync
  participant Phone as iPhone Cache
  UI->>Core: forget with stable request and applicable precondition
  Core->>Core: commit tombstone, operation and outbox
  Core-->>UI: authority suppression committed, cleanup pending
  Core->>Derived: invalidate index and context generations
  Core->>Sync: authorized tombstone projection
  Sync->>Phone: tombstone and synchronization watermark
  Phone->>Phone: atomic cache invalidation and cursor commit
  Derived-->>Core: individual cleanup receipts
  Phone-->>Sync: applied receipt
  Sync-->>Core: client receipt
  Core->>Core: verify required consumers
  Core-->>UI: completed or partial cleanup status
```

Mac 的权威 tombstone 提交不等于 iPhone 已清理。离线设备保持 pending cleanup；重连先处理删除/撤权水位，再开放相应旧缓存。HTTP Operation 对清理阶段的映射尚待补齐，不能直接发送领域中的 partial cleanup 作为未声明 status 值。
