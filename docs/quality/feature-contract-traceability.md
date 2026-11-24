# 产品功能到工程契约追踪矩阵

**状态：Proposed traceability baseline。** Feature Catalog 是产品优先级权威来源；OpenAPI、IPC Registry、Event Registry、SQL migrations 和 UI specs 分别是对应契约来源。本矩阵用于发现规格断层，不代表功能已经实现。

| Feature ID | 用户能力 | 产品规格 | API / Operation | Event / Command | 核心实体 | UI 入口 | 验收 |
|---|---|---|---|---|---|---|---|
| ID-001 | 角色身份与生命周期 | [ID-001](../product/feature-specifications/ID-001-identity.md) | POST/GET /characters；GET/PATCH /characters/{character_id}；复制/归档/恢复公共路由及内部命令映射待 OD-021 | identity.character.created/updated | owners, characters, actors | Character Studio | ID-01..03 |
| DIA-001 | 文字聊天与历史 | [DIA-001](../product/feature-specifications/DIA-001-dialogue.md) | POST /characters/{character_id}/turns；GET /characters/{character_id}/turns/{turn_id}；历史列表路由待 OD-021；WebSocket stream | dialogue.turn.accepted, dialogue.message.committed | conversations, turns, messages | macOS/iOS Chat | API-01/02、DIA-01/02 |
| DIA-002 | 插话、取消与失败恢复 | [DIA-002](../product/feature-specifications/DIA-002-turn-control.md) | POST /characters/{id}/turns/{turn_id}/cancel；GET turn/operation | dialogue.turn.interrupted, agent.tool.status_changed | turns, operations, tool refs | DialogueTimeline | DIA-03/04 |
| MEM-001 | 记忆提取、检索、证据查看 | [MEM-001](../product/feature-specifications/MEM-001-memory.md) | GET /characters/{id}/memories、detail | memory.candidate.created, memory.item.committed | memory_items, memory_evidence | Memory Center | MEM-01, MEM-04 |
| MEM-002 | 纠正、遗忘、删除 | [MEM-002](../product/feature-specifications/MEM-002-memory-correction-forgetting.md) | GET/PATCH /characters/{character_id}/memories/{memory_id}; POST /characters/{character_id}/memories/{memory_id}/forget; GET /operations/{operation_id} | memory.item.corrected, memory.item.forgotten | memory_items, tombstones, derived refs | Memory Center | MEM-02/03, REL-02 |
| GROW-001 | 证据驱动人格演化（Proposed / 优先级 TBD） | [Persona Schema](../backend/persona-schema-and-evolution.md)、[Character Growth](../product/character-growth.md) | GET/PATCH /characters/{character_id}/persona; GET .../persona/versions; POST .../persona/rollback | personality.evolution.proposed, personality.version.committed | persona_versions, evolution_candidates | Character Studio / Evolution Inbox | GROW-01..05 |
| REL-001 | 多维关系和变化历史 | [Relationship Model](../backend/relationship-domain-model.md)、[Relationship Policy](../product/relationship-experience-policy.md) | GET /characters/{character_id}/relationship; GET /characters/{character_id}/relationship/events | relationship.state.changed | relationships, relationship_events | RelationshipPanel（P1） | REL-01, GROW-06 |
| PER-001 | 前台应用/空闲观察 | [PER-001](../product/feature-specifications/PER-001-perception.md) | Host → Perception IPC；`permission.local_capture.change` 已登记为候选 | perception.observation.created, permission.grant_changed | permissions, observations | Permission Center / Pet Window | PRC-01/02, PER-03..06 |
| PER-002 | 用户授权屏幕理解 | [PER-002](../product/feature-specifications/PER-002-screen-understanding.md) | 用户显式发起；Capture IPC 候选，尚未登记正式命令 | M2.3 事件候选，当前通用 `perception.observation.created` 不定义原图载荷 | permissions, temporary resource refs | Permission Center / Share entry | PER-03..06 |
| PRO-001 | 主动决策与投递 | [PRO-001](../product/feature-specifications/PRO-001-proactive.md) | GET/PUT proactive-settings + internal policy engine | proactive.decision.created, proactive.delivery.completed | proactive_decisions, deliveries | Pet Window / Notification Bubble | PRO-01..04 |
| AVA-001 | Live2D、动作、表情、衣装 | [AVA-001](../product/feature-specifications/AVA-001-avatar.md)、[角色美术](../art-direction/README.md) | PUT /characters/{character_id}/avatar/presentation + Renderer IPC | avatar.presentation.requested, avatar.presentation.receipt | asset_packages, presentation_bindings | AvatarStage / OutfitSelector | AV-01..29、AVA-PET；[ART-QA](../art-direction/asset-quality-standard.md)（Planned） |
| DEV-001 | iPhone 配对、撤销、离线缓存 | [DEV-001](../product/feature-specifications/DEV-001-device-sync.md) | POST /devices/pairing-challenges; POST /devices/pairing-challenges/{challenge_id}/redeem; GET /devices/pairings/{pairing_id}; POST /devices/pairings/{pairing_id}/revoke; GET /events | device.pairing.activated/revoked, sync.cursor.advanced | devices, installations, pairings, cursors | Device Settings | DEV-01/02 |
| VOI-001 | ASR/TTS 与播放回执（P1 Proposed） | [Audio System](../specifications/audio-system.md) | Audio endpoints TBD | Audio events TBD | audio sessions, deliveries | Composer/Audio Controls | AUD-01 |
| ADL-001 | 成人内容资格、同意与边界（P1 Proposed） | [Adult Content Policy](../product/adult-content-and-consent.md) | Consent/Eligibility Core commands; public HTTP endpoints TBD | consent.grant_changed, content.eligibility.evaluated | consent grants, policy decisions, audit events | macOS Adult Content Settings；iOS 无入口 | ADL-01..07 |
| EXT-001 | 第三方扩展（P2 Proposed） | [Extension SDK](../specifications/extension-sdk.md) | Extension SDK TBD | extension lifecycle TBD | extension manifests, grants | Extension Manager | SEC-02 |
| GOAL-001 | 角色自主目标与承诺 | [Goal Model](../backend/goal-and-commitment-domain-model.md)、[Goal Engine](../backend/goal-autonomy-engine.md) | Goal Core service; public endpoints TBD | goal.state.changed | goals, commitments | Character Studio / Proactive controls | GROW-07/08 |

本矩阵覆盖当前具有跨层契约设计的功能子集，不是另一个功能目录；PER-003、PER-004、MED-001、CLOUD-001 的状态和后续入口仍在 Feature Catalog。实体列为逻辑/目标映射，当前生产物理表尚未冻结。短写只作定位，精确路径/operationId 以 [API 映射](../api/operation-idempotency-pagination-matrix.md) 为准；列表/复制/归档/恢复/删除等缺口集中为 [OD-021](../implementation/open-decisions.md#od-021)。

## 规格断层与待办

1. Audio remains P1 Proposed; do not present ASR/TTS as committed release capability.
2. Extension SDK remains P2 Proposed; no production extension UI until permission model and SDK are approved.
3. Asset install/disable/uninstall are internal Asset Manager commands, not public HTTP routes.
4. Perception observations are internal Core/Perception flows; do not expose arbitrary screen content through public APIs.
5. Relationship dimensions and scale remain proposed; UI should prioritize evidence and trend over uncalibrated numerical scores.
6. Goal autonomy is bounded by Core policy and Proactive Engine; goals cannot directly execute tools or pressure the user.
7. ADL-001 is proposed for macOS independent distribution only; iOS App Store/TestFlight capability is unavailable under current ADR-0027 baseline.
8. Core Persona automatic evolution default remains an explicit Founder decision; see [OD-001](../implementation/open-decisions.md#od-001).
9. DIA-001 的聊天历史、清当前上下文和批量删除提案待冻结公开接口与回执契约；MEM-002 现有来源传播规则作为删除语义依据。见 [DIA-001](../product/feature-specifications/DIA-001-dialogue.md#历史与当前会话) 及 [Neko 衍生用例](end-to-end-acceptance-matrix.md#neko-定制衍生用例)。

## 完成标准

每个 Committed P0 Feature 必须具备唯一 Feature ID、明确验收、页面/组件状态、OpenAPI operation 或内部 IPC、事件及 payload schema（如涉及）、数据实体与迁移、正负向/离线/权限测试、实现状态和验证证据。未定义项标记 TBD，不虚构 operation ID 或表名。

## E2E 场景追踪

- [E2E-01 首次创建角色](../architecture/end-to-end-scenario-catalog.md#e2e-01-首次相遇创建并呈现角色)：ID-001、AVA-001。
- [E2E-02 日常对话与表现](../architecture/end-to-end-scenario-catalog.md#e2e-02-日常陪伴自由对话到视觉表达)：DIA-001、DIA-002、AVA-001、VOI-001（P1）。
- [E2E-03 长期成长](../architecture/end-to-end-scenario-catalog.md#e2e-03-长期成长共同经历到人格关系变化)：MEM-001、GROW-001、REL-001、GOAL-001。
- [E2E-04 环境感知与主动搭话](../architecture/end-to-end-scenario-catalog.md#e2e-04-环境感知到主动搭话)：PER-001、PER-002、PRO-001。
- [E2E-05 记忆遗忘跨设备传播](../architecture/end-to-end-scenario-catalog.md#e2e-05-记忆纠正与遗忘跨设备传播)：MEM-002、DEV-001。
- [E2E-06 换装与表现恢复](../architecture/end-to-end-scenario-catalog.md#e2e-06-角色换装与表现恢复)：AVA-001。
- [E2E-07 配对/离线/恢复](../architecture/end-to-end-scenario-catalog.md#e2e-07-maciphone-配对离线和恢复)：DEV-001。
- [E2E-08 权限撤回与迟到结果](../architecture/end-to-end-scenario-catalog.md#e2e-08-权限撤回与迟到结果)：PER-001、PER-002、PRO-001。
- [E2E-09 部分故障下的降级陪伴](../architecture/end-to-end-scenario-catalog.md#e2e-09-多模块部分故障下的降级陪伴)：DIA-001、AVA-001、DEV-001。

端到端验收 ID 与结果状态见 [E2E Acceptance Matrix](end-to-end-acceptance-matrix.md)。当前全部场景为 Planned，尚无实现/实机执行结论。

## P0 执行顺序与本机证据

按依赖排序。发布验收仍按原 Feature、OD 和用例 ID 跟踪。

| 顺序 | P0 | 本机证据 | 下个闭环 |
| ---: | --- | --- | --- |
| 1 | ID-001 | [M1.0](../implementation/m10-identity-conversation.md) scoped CRUD/生命周期 | 冻结公开复制、归档和恢复操作与版本，ID-01..03，OD-021/024 |
| 2 | DIA-001 | [M0.1/M1.0](../implementation/m01-conversation-history.md) 历史重建和本机流式 | 历史游标、公共查询和断线追赶，API-01/02，OD-021/022 |
| 3 | DIA-002 | [M0.2](../implementation/m02-context-reconciliation.md) 取消、恢复及 Unknown 对账 | 公共回执与副作用语义，DIA-03/04，OD-021/032 |
| 4 | MEM-001 | [M1.1](../implementation/m11-memory-pipeline.md) 审阅、提取及检索 | 公开证据查询、权限和默认晋升，MEM-01/04，OD-002/021 |
| 5 | MEM-002 | [M1.1](../implementation/m11-memory-pipeline.md) 局部失效及逻辑遗忘 | 持久删除传播、保留/备份水位，MEM-02/03，OD-025/027 |
| 6 | AVA-001 | [M2.0/M2.1](../implementation/m21-macos-pet-window.md) Renderer、回执与驻留；[工坊](avatar-workshop-macos-regression-2026-11-24.md) 本机动作 | 资源发行及支持矩阵；[美术样张与交付](../art-direction/delivery-plan.md)，AV-01..29、AVA-PET、ART-QA（Planned），OD-010..015 / OD-041 |
| 7 | PER-001 | [M2.2](../implementation/m22-macos-perception.md) 主屏 L1 与撤权 | 最终身份、策略和虚拟扩展屏，PRC-01/02，OD-007/033 |
| 8 | PER-002 | [M2.3](../implementation/m23-screen-understanding-design.md) 合并设计及 [Spike 分项证据](../implementation/m23-screen-understanding-spike-2026-11-24.md) | 技术 Spike、用途、目标过滤、Provider 和清理，SCR-01..17，OD-007/023/024/027/031/033/034 |
| 9 | DEV-001 | 配对、撤销、游标与缓存为规格 | 独立配对和加密缓存 Spike，DEV-01/02，OD-026/028/029 |
| 10 | PRO-001 | 调度与交付为规格，已有 L1 输入边界 | 评审默认节律，验证 DND、去重、重验和回执，PRO-01..04，OD-007/009 |
