# U-AETHERIA 模块依赖关系图

**状态：Proposed dependency baseline。** 箭头表示逻辑依赖/数据流，不等于同步调用，也不决定进程边界。

## 1. 依赖图

```mermaid
flowchart TD
  UI["macOS UI / iPhone Client"] --> API["API / IPC Boundary"]
  API --> ID["Identity & Pairing"]
  API --> CONV["Conversation"]
  API --> MEM["Memory Commands"]
  API --> PERM["Permission / Policy"]
  CONV --> CTX["Context Orchestrator"]
  CTX --> ID
  CTX --> MEM
  CTX --> PERS["Personality"]
  CTX --> REL["Relationship / Consent"]
  CTX --> GOAL["Goal / Commitment"]
  CONV --> DSH["DSH Adapter"]
  DSH --> EXT["Companion DSH Runtime"]
  OBS["Perception Providers"] --> PERM
  OBS --> MEM
  OBS --> PRO["Proactive Engine"]
  GOAL --> PRO
  REL --> PRO
  PERM --> PRO
  PRO --> DEL["Delivery"]
  DEL --> UI
  CONV --> VOICE["Voice"]
  VOICE --> AV["Avatar Renderer"]
  ASSET["Asset Manager"] --> AV
  PERS --> AV
  REL --> PERS
  MEM --> PERS
  CORE["Core Domain Services"] --> DB["Persistence / SQLite"]
  CORE --> BUS["Outbox / Event Inbox"]
  PAIR["Pairing / Sync"] --> API
  PAIR --> BUS
  SEC["Security / Diagnostics"] --- API
  SEC --- PERM
```

## 2. 关键依赖规则

- UI 依赖 API/Use Case，不依赖 Core 私有 Repository 或 SQLite。
- iPhone 只依赖配对 API，不连接 DSH、Perception Provider 或 Mac 数据目录。
- Conversation 依赖 Context Orchestrator 获取投影，依赖 DSH Adapter 执行 Agent 请求。
- Context Orchestrator 读取领域服务投影；不直接修改 Memory、Personality 或 Relationship。
- DSH Adapter 将模型/工具结果转为候选、执行状态和回执；Core 负责授权与权威提交。
- Perception 先经 Permission Policy，Observation 再进入 Memory/Proactive 的受控流程。
- Proactive Engine 不能绕过 Permission、DND、Busy、Expiry 和 Delivery Final Gate。
- Avatar Renderer 只接收语义表现意图和获准资源，不接收完整记忆或私人关系历史。
- Voice 与 Avatar 通过 turn/playback/generation 关联；音频失败不回滚已提交文字。
- Asset Manager 负责资源校验与许可元数据；Policy 决定当前渠道能否使用/分发。
- Pairing/Sync 依赖 API、事件持久化和授权版本；不得成为角色状态写入者。

## 3. 禁止依赖

- UI → SQLite / Core private tables。
- iPhone → DSH runtime / Perception daemon / filesystem。
- DSH → Core database direct write。
- Renderer → Memory / Relationship direct read。
- Perception → Proactive direct delivery。
- Goal Engine → external tool direct execution。
- Relationship score → Permission / Consent decision。
- Asset metadata → Character Identity mutation。
- Notification receipt → user-read inference。
- Model-generated output → direct persistence without domain validation.

## 4. 数据流主链

### 4.1 日常对话

Client → API → Identity/Permission check → Conversation → Context Projection → DSH Adapter → DSH → Core validation → Message/Outbox commit → UI/Avatar/Voice delivery receipts。

### 4.2 记忆形成与人格演化

Conversation/Perception → Experience → Memory Candidate → Evidence/Scope validation → Memory Commit → Reflection Candidate → Personality field policy → User approval/auto policy → Persona Version commit。

### 4.3 主动搭话

Perception/Scheduler/Goal → Trigger validation → Deduplication/Expiry → Permission/DND/Busy gate → Candidate generation → Final gate → Delivery → Actual receipt → Preference feedback。

### 4.4 角色表现

Core semantic state → Presentation intent → Asset capability negotiation → Renderer → generation-matched receipt。表现结果不能反向修改人格或关系。

## 5. 依赖层级与循环控制

依赖方向原则上为：Platform/UI → Application/API → Domain Services → Persistence/Infrastructure ports。领域模块之间通过公开接口和事件协作，不能互相读取私有表。

若出现循环依赖，优先抽取只读 Projection、领域事件或窄接口；不得以共享全局状态对象消除编译依赖却扩大数据所有权。

## 6. 变更影响分析

任何模块新增/移除依赖，至少评估：
- 权威数据是否跨界；
- 是否形成同步调用环；
- 是否增加权限/敏感数据传播；
- 是否增加进程启动顺序或故障耦合；
- 是否影响 iPhone 离线能力；
- 是否改变 API/Event/DB 兼容性；
- 是否引入新的测试与恢复责任。

## 7. 跨模块协调补充

```mermaid
flowchart LR
  UI["macOS UI / iPhone Client"] --> API["API / IPC"]
  API --> CORE["Companion Core"]
  CORE --> ID["Identity"]
  CORE --> CONV["Conversation"]
  CONV --> CTX["Context Orchestrator"]
  CTX --> MEM["Memory"]
  CTX --> PER["Personality"]
  CTX --> REL["Relationship / Consent"]
  CTX --> EMO["Emotion / Behavior"]
  CTX --> GOAL["Goal / Commitment"]
  CONV --> DSH["DSH Adapter"]
  DSH --> DSHRT["DSH Runtime"]
  OBS["Perception Provider"] --> POLICY["Permission / Policy"]
  POLICY --> OBSERV["Observation"]
  OBSERV --> MEM
  OBSERV --> PRO["Proactive"]
  GOAL --> PRO
  PRO --> POLICY
  PRO --> DSH
  PRO --> DELIVERY["Delivery"]
  DELIVERY --> UI
  CORE --> PRESENT["Presentation Coordinator"]
  PER --> PRESENT
  EMO --> PRESENT
  PRESENT --> ASSET["Asset Manager / Manifest"]
  ASSET --> RENDER["Avatar Renderer"]
  RENDER --> CORE
  CONV --> VOICE["Voice · P1"]
  VOICE --> PRESENT
  CORE --> SYNC["Pairing / Sync"]
  SYNC --> API
  CORE --> DB["SQLite / Outbox"]
```

该图强调三个协调边界：
- **Core Application Coordination：** 编排 Identity、Conversation、Context 和领域提交；领域模块仍拥有自己的权威数据。
- **Policy Gate：** Perception、DSH 外发、Proactive Delivery、Asset 安装/分发均需经过对应用途/渠道决策。
- **Presentation Coordination：** Persona/Emotion/Behavior/Dialogue Intent 只提供语义输入，Coordinator 与 Asset Manifest 决定 Renderer 可执行表现。

## 8. 关键协作契约

| 协作边 | 输入 | 输出 | 禁止 |
|---|---|---|---|
| Conversation → Context | turn/actor/scope/current policy | versioned Context Snapshot | Context 直接写记忆 |
| DSH → Core | generated content/tool result/candidate | validated commit or rejection | DSH 直写领域表 |
| Observation → Memory | authorized Observation/EvidenceRef | Memory Candidate | 原始截图直接广播/长期保存 |
| Memory → Personality | valid evidence and reflection | Evolution Candidate | 记忆直接修改 Persona |
| Relationship → Proactive | scoped relationship projection | optional context signal | 关系值授予通知/工具权限 |
| Emotion → Presentation | short-lived state projection | optional expression modulation | 强制情绪表演 |
| Asset Manager → Renderer | validated manifest and active binding | capability-resolved resource | Renderer 自行解析任意路径 |
| Renderer → Core | generation-matched receipt | presentation status projection | 回执修改人格/关系 |
| Sync → iPhone | authorized snapshot/events | local cache + cursor | iPhone 成为第二权威 Core |

