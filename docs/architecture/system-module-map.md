# U-AETHERIA 全局系统模块地图

**文档状态：Proposed architecture blueprint**  
**适用基线：** macOS Companion Host + iPhone 配对客户端；Mac Core 为首版权威业务状态写入者。  
**用途：** 统一产品能力、逻辑模块、运行组件和基础设施的命名与边界。本图不是最终进程部署图，也不表示模块已经实现。

## 1. 设计原则

1. 先按业务职责划分逻辑模块，再决定模块是否需要独立进程。
2. Companion Core 内部领域模块默认作为同一业务核心中的模块化组件，不按模块数量拆微服务。
3. 每个权威数据域只有一个写入所有者；其他模块通过命令、候选或事件请求变更。
4. DSH 是 Agent 执行运行时，不是角色身份、人格、记忆或关系的权威来源。
5. UI、Avatar Renderer、iPhone Client 消费受限投影，不直接写 Core 数据库。
6. 平台能力不对称：Mac 承担主机职责，iPhone 承担前台客户端职责。
7. 资源、权限、成人内容资格、模型 Provider 和用户数据均有独立生命周期。

## 2. 四层逻辑架构

```mermaid
flowchart TB
  subgraph UX["交互与呈现层"]
    PET["macOS Pet Window"]
    CHAT["macOS Chat / Studio"]
    IOS["iPhone Client"]
    AV["Avatar Renderer"]
    VOICEUI["Voice UI"]
  end
  subgraph CORE["Companion Core · 权威业务层"]
    ID["Identity"]
    CONV["Conversation"]
    CTX["Context Orchestrator"]
    MEM["Memory / Experience"]
    PER["Personality"]
    REL["Relationship / Consent"]
    GOAL["Goal / Commitment"]
    POLICY["Permission / Policy"]
    PRO["Proactive / Delivery"]
  end
  subgraph RUNTIME["执行与环境能力层"]
    DSH["DSH Adapter + Companion DSH"]
    OBS["Perception Providers"]
    VR["Voice Providers"]
    ASSET["Asset Manager"]
    PAIR["Pairing / Sync"]
  end
  subgraph INFRA["基础设施与支撑层"]
    DB["SQLite / FTS / Derived Index"]
    BUS["Outbox / Event Inbox"]
    IPC["IPC / REST / WebSocket"]
    STORE["Asset Store / Cache"]
    SEC["Credential Store / Audit / Diagnostics"]
  end
  PET --> CORE
  CHAT --> CORE
  IOS --> IPC
  AV --> CORE
  VOICEUI --> CORE
  CORE --> DSH
  CORE --> OBS
  CORE --> VR
  CORE --> ASSET
  CORE --> PAIR
  CORE --> DB
  CORE --> BUS
  CORE --> IPC
  ASSET --> STORE
  POLICY --> SEC
```

图中连线表达逻辑协作，不代表同步调用、进程连接或最终部署方案。具体通信方式由 API、IPC 和 Spike 结果确定。

## 3. 模块目录

| ID | 模块 | 层级 | 主要职责 | 权威数据/产物 |
|---|---|---|---|---|
| MOD-01 | Identity & Character | Core Domain | Owner、Character、Actor、角色档案与身份生命周期 | Identity records |
| MOD-02 | Conversation | Core Domain | Conversation、Turn、Message、回合状态与取消协调 | Conversation records |
| MOD-03 | Context Orchestrator | Core Application | 汇集当前人格、记忆、关系、目标、边界和授权上下文 | Versioned context projection |
| MOD-04 | Memory & Experience | Core Domain | 经历、证据、记忆候选、事实、摘要、反思、纠正与遗忘 | Memory records / tombstones |
| MOD-05 | Personality Evolution | Core Domain | 人格字段策略、演化候选、版本、锁定和回滚 | Persona versions |
| MOD-06 | Relationship & Consent | Core Domain | Actor/scope 关系状态、同意和边界状态 | Relationship ledger / consent grants |
| MOD-07 | Emotion & Behavior | Core Domain | 短期情绪与行为状态投影 | Transient state projection |
| MOD-08 | Goal & Commitment | Core Domain | 自主目标、共同承诺和生命周期 | Goal / commitment records |
| MOD-09 | Permission & Distribution Policy | Core Policy | 数据用途授权、权限版本、渠道和内容资格决策 | Grants / policy decisions |
| MOD-10 | DSH Adapter | Runtime Adapter | 陪伴 DSH 生命周期、Agent 请求、工具状态与审批回执 | DSH execution references |
| MOD-11 | Perception | Runtime Capability | 按授权采集 macOS 环境观察并提交最小化 Observation | Observation records/references |
| MOD-12 | Proactive & Delivery | Core Domain | 触发去重、打扰策略、候选门禁、渠道投递与回执 | Decisions / delivery receipts |
| MOD-13 | Avatar & Asset | Presentation + Resource | 模型、立绘、衣装、动作、表情、资源包校验和表现回执 | Asset manifests / bindings |
| MOD-14 | Voice | Runtime Capability | ASR、TTS、播放、取消、口型时间线 | Audio operation / playback receipts |
| MOD-15 | Pairing & Sync | Platform Service | 设备身份、配对、认证、事件游标、缓存同步与撤销 | Pairing / sync state |
| MOD-16 | macOS Host Shell | Platform Shell | 启动、退出、窗口、原生权限入口、进程监督 | Host lifecycle state |
| MOD-17 | iPhone Client | Platform Client | 前台交互、授权缓存、离线草稿、能力报告 | Client cache / local drafts |
| MOD-18 | Platform API & IPC | Infrastructure | REST、WebSocket、本机 IPC、版本协商和错误映射 | Protocol contracts |
| MOD-19 | Persistence & Event Infrastructure | Infrastructure | SQLite、事务、Outbox/Inbox、迁移、派生索引 | Durable records / event state |
| MOD-20 | Security & Diagnostics | Cross-cutting | 凭据、安全审计、日志脱敏、诊断导出和故障恢复 | Security/audit records |

## 4. Core 内部领域分组

建议将 Companion Core 内部按业务边界组织为以下子域：

- **Identity & Interaction：** MOD-01、MOD-02。
- **Cognition & Continuity：** MOD-03、MOD-04、MOD-05、MOD-06、MOD-07、MOD-08。
- **Policy & Agency：** MOD-09、MOD-12。
- **Runtime Integration：** MOD-10、MOD-11、MOD-13、MOD-14、MOD-15。
- **Platform & Infrastructure：** MOD-16 至 MOD-20。

这只是代码/文档组织建议；不意味着必须拆分成独立服务或进程。

## 5. 横切能力

以下能力横跨多个模块，不另设“万能模块”：

- Observability：request_id、correlation_id、operation_id、trace 和结构化诊断。
- Versioning：API、事件、数据库、人格、记忆、资源包和 Projection 分别版本化。
- Idempotency：所有可重试命令和外部副作用有稳定身份与 Unknown 对账规则。
- Privacy：数据分类、用途限制、保留、导出、遗忘和删除。
- Accessibility：键盘、VoiceOver、动态字体、Reduce Motion 和替代交互。
- Localization：界面文案、时间、日期、数字和内容策略说明。
- Community Supply Chain：贡献者、资源许可、来源证明、审核和撤回。

## 6. 首版范围与后续能力

Feature Catalog 是优先级权威来源。模块存在不代表模块的所有能力都进入首发。

- 当前 P0 主干：Identity、Conversation、Memory、Perception、Proactive、Avatar、Pairing/Sync、Permission、基础 DSH Adapter；各模块仅承担对应 P0 Feature 要求的部分。
- Personality 的初始设定/读取参与角色主干；GROW-001 的自动演化范围和优先级仍待 [OD-001](../implementation/open-decisions.md#od-001)，不能由模块存在推定完整成长能力已列为 P0。
- P1 需单独确认：Voice、Relationship 的完整用户界面、Goal Autonomy、成人内容能力。
- P2/后续：通用 Extension SDK、系统音频感知、社区资源市场和其他集成。
- Deferred：官方云端 Core / Relay。

## 7. 设计交付要求

每个模块必须有独立模块规格，至少定义：目标/非目标、职责、数据所有权、输入输出、命令/事件、依赖、状态机、权限、失败模式、UI 触点、验收和阶段。具体责任见 [模块职责矩阵](module-responsibility-matrix.md)，依赖见 [模块依赖关系](module-dependency-map.md)，现有文档覆盖情况见 [模块规格索引](module-spec-index.md)。
