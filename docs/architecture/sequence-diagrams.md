# 关键交互时序图

以下为逻辑时序，实际进程边界由 ADR-0021 与 Spike 确定。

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
  Core->>DB: create turn and user message
  Core->>DSH: invoke with context snapshot
  DSH-->>Core: stream deltas / tool events
  Core-->>UI: WebSocket deltas
  DSH-->>Core: final result
  Core->>DB: commit assistant message and outbox
  Core-->>UI: turn.completed
```

## 2. 记忆纠正/遗忘

```mermaid
sequenceDiagram
  participant UI
  participant Core
  participant DB
  participant Index as Search Index
  participant DSH
  UI->>Core: correction/forget command + expected_version
  Core->>DB: transaction: version, tombstone, outbox
  Core->>Index: invalidate derived entries
  Core->>DSH: expire or rotate affected context generation
  Core-->>UI: operation accepted
  Index-->>Core: invalidation receipt
  Core-->>UI: operation completed
```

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
  Mac->>DB: persist pairing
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
  participant Source as Conversation / Authorized Perception
  participant Core as Companion Core
  participant Exp as Experience / Evidence
  participant Mem as Memory Service
  participant Reflect as Reflection / Personality
  participant Rel as Relationship / Emotion / Goal
  participant Ctx as Context Orchestrator
  participant DSH as DSH Runtime
  participant UI as UI / Avatar / Delivery
  Source->>Core: committed interaction / authorized observation
  Core->>Exp: record event, actor, subject, scope, time
  Exp->>Mem: eligible evidence references
  Mem->>Mem: candidate validation / conflict / dedupe
  Mem-->>Core: committed memory projection or no-op
  Core->>Reflect: request reflection from valid evidence
  Reflect-->>Core: persona / relationship / goal candidates
  Core->>Core: validate versions, policy, user edits and boundaries
  Core-->>Reflect: commit / reject / stale
  Core->>Ctx: request current scoped context
  Ctx->>DSH: versioned minimal context snapshot
  DSH-->>Core: response and proposed actions
  Core->>UI: validated response / semantic presentation intent
  UI-->>Core: actual display / playback receipts
```

该流程不是每次互动都必须经过所有成长模块。Memory、Personality、Relationship、Emotion 和 Goal 可独立选择 no-op；只有确有证据和产品价值时才更新。DSH 输出仍是候选/执行结果，不直接提交人格、关系或记忆。

## 8. 感知到主动搭话的决策闭环

```mermaid
sequenceDiagram
  participant OS as macOS Observation Provider
  participant Policy as Permission / Sensitive Context
  participant Core as Companion Core
  participant Obs as Observation Store
  participant Pro as Proactive Engine
  participant DSH as DSH Runtime
  participant Client as Pet Window / Delivery
  OS->>Policy: observation request + scope + permission_version
  Policy-->>OS: allow / suppress
  OS->>Core: minimal Observation + expiry + version
  Core->>Policy: validate current permission/scope
  Policy-->>Core: accepted / rejected
  Core->>Obs: store permitted minimal record
  Core->>Pro: Trigger candidate (if applicable)
  Pro->>Pro: dedupe / expiry / DND / busy / cooldown / value
  Pro->>DSH: generate candidate only if allowed
  DSH-->>Pro: message/action proposal
  Pro->>Policy: final gate before delivery
  Policy-->>Pro: allow / suppress + reason
  Pro->>Client: deliver candidate or remain silent
  Client-->>Core: displayed / played / dismissed receipt
```

观察被接受不代表必须生成主动消息；Trigger 也不代表必须投递。任何阶段都可静默或抑制。撤权后旧 permission_version 的观察、候选和迟到回执不得继续推进新投递。

## 9. Avatar 表现意图与 Renderer 回执

```mermaid
sequenceDiagram
  participant Core as Companion Core
  participant Coord as Presentation Coordinator
  participant Assets as Asset Manager
  participant Renderer as Avatar Renderer
  participant Audio as Playback Service
  participant UI as Pet Window / iPhone
  Core->>Coord: semantic state + dialogue intent + user preferences
  Coord->>Assets: query active binding + capability manifest
  Assets-->>Coord: package/outfit/mapping + supported capabilities
  Coord->>Coord: arbitrate channels + generation + expiry
  Coord->>Renderer: PresentationIntent
  Renderer-->>Coord: accepted / unsupported / failed
  Renderer-->>Coord: started / completed receipt
  Audio-->>Coord: playback progress + playback_id (when Voice enabled)
  Coord->>Renderer: generation-matched lip-sync cues
  UI->>Coord: user stop / still / interaction intent
  Coord->>Renderer: interrupt / cancel old commands
  Renderer-->>Coord: interrupted / stopped receipt
```

Renderer 仅消费语义意图与资源能力，不读取 Memory/Relationship 正文，也不写回认知状态。用户停止、安全策略或 generation 变化使旧命令失效；Voice 未启用时不产生伪造 lip-sync cue。

## 10. 首次创建角色到可用状态

```mermaid
sequenceDiagram
  participant User
  participant UI as macOS First Run
  participant API
  participant ID as Identity Core
  participant Policy
  participant Asset as Asset Manager
  participant Renderer
  participant DSH
  UI->>API: create character + idempotency key
  API->>ID: validate owner + create
  ID-->>UI: character_id + created receipt
  UI->>Asset: inspect selected package/outfit
  Asset->>Policy: rights/channel/compatibility check
  Policy-->>Asset: allow / restricted
  Asset->>Renderer: stage validated resource
  Renderer-->>Asset: first-frame receipt or failure
  Asset-->>UI: active binding / fallback state
  UI->>DSH: optional provider setup/health
  DSH-->>UI: configured / unconfigured / degraded
  UI-->>User: character home + capability projection
```

Character 创建、Avatar 加载和 DSH 配置是三个独立结果；Avatar/DSH 失败不应撤销已创建角色。

## 11. 跨模块成长协作

```mermaid
sequenceDiagram
  participant Conv as Conversation
  participant Core
  participant Exp as Experience
  participant Mem as Memory
  participant Reflect as Reflection
  participant Persona
  participant Rel as Relationship
  participant Emotion
  participant Goal
  participant Ctx as Context
  Conv->>Core: committed message event
  Core->>Exp: record actor/subject/scope/time
  Exp->>Mem: eligible evidence refs
  Mem-->>Core: memory committed / no-op
  Core->>Reflect: request reflection from valid evidence
  Reflect-->>Persona: persona candidate
  Reflect-->>Rel: relationship candidate
  Reflect-->>Goal: goal candidate
  Core->>Emotion: short-lived state update request
  Persona-->>Core: committed / rejected / stale
  Rel-->>Core: committed / rejected / stale
  Goal-->>Core: committed / rejected / no-op
  Emotion-->>Core: current dynamic projection
  Core->>Ctx: refresh source versions
  Ctx-->>Core: next-turn context manifest
```

各领域提交独立进行；不要求同步完成。任何领域都可 no-op。用户编辑、scope、permission 和 evidence validation 优先于候选。

## 12. 记忆遗忘与跨设备清理

```mermaid
sequenceDiagram
  participant UI as Mac/iPhone UI
  participant Core
  participant Mem as Memory Core
  participant Index
  participant Ctx as Context
  participant Sync
  participant Phone as iPhone Cache
  UI->>Core: forget + expected_version + idempotency key
  Core->>Mem: commit tombstone + operation/outbox
  Mem-->>Core: tombstone committed
  Core->>Index: invalidate/purge derived entries
  Core->>Ctx: expire affected snapshots/session generation
  Core->>Sync: publish tombstone event
  Sync->>Phone: deliver authorized tombstone
  Phone->>Phone: atomic cache invalidation + cursor commit
  Index-->>Core: purge receipt
  Phone-->>Sync: applied receipt
  Sync-->>Core: client receipt
  Core-->>UI: completed or partial cleanup status
```

Mac 的权威 tombstone 提交不等于 iPhone 已清理。客户端离线时保持 pending cleanup；下次同步必须先应用 tombstone watermark，再允许读取旧缓存。

