# 产品功能到工程契约追踪矩阵

**状态：Proposed traceability baseline。** 本矩阵用于发现规格断层，不代表列出的接口/事件已实现。Feature Catalog 是产品优先级权威来源；OpenAPI、Event Registry、SQL migrations 和 UI specs 分别是对应契约来源。

| Feature ID | 用户能力 | API / Operation | Event | 核心实体 | UI 入口 | 验收 |
|---|---|---|---|---|---|---|
| ID-001 | 创建/编辑/复制/归档角色 | POST/GET/PATCH /characters | identity.character.created/updated | characters, persona_versions | Character Studio | ID-01..03 |
| DIA-001 | 文字聊天与历史 | POST/GET /characters/{id}/turns | dialogue.turn.accepted, dialogue.message.committed | conversations, turns, messages, deliveries | macOS/iOS Chat | API-01/02, UI-03 |
| DIA-002 | 插话、取消、失败恢复 | POST /characters/{id}/turns/{turn_id}/cancel | dialogue.turn.interrupted, agent.tool.status_changed | turns, operations, deliveries | DialogueTimeline | OPS-01 |
| MEM-001 | 提取、检索、证据查看 | GET /memories, GET /memories/{id} | memory.candidate.created, memory.item.committed | memory_items, memory_evidence | Memory Center | MEM-01 |
| MEM-002 | 纠正、遗忘、删除 | PATCH /memories/{id}, POST /forget | memory.item.corrected, memory.item.forgotten | memory_items, tombstones | Memory Center | MEM-02/03, REL-02 |
| PER-001 | 前台应用/空闲观察 | Capability/permission APIs；Perception Core IPC command | perception.observation.created | perception_observations, permissions | Permission Center | PRC-01/02 |
| PER-002 | 用户授权屏幕理解 | Perception Core IPC command（用户授权后） | perception.observation.created | resource refs, permissions | Permission Center | PRC-01 |
| PRO-001 | 主动决策、勿扰、冷却、去重 | GET/PUT proactive-settings | proactive.decision.created, proactive.delivery.completed | scheduled_tasks, deliveries | Proactive Settings/Toast | PRO-01/02, SCH-01 |
| AVA-001 | Live2D、动作、表情、衣装 | PUT avatar/presentation | avatar.presentation.requested/receipt | asset_packages, character_presentations | AvatarStage/OutfitSelector | AV-01..03 |
| DEV-001 | iPhone 配对、撤销、离线缓存 | pairing challenges, pairings, /events | device.pairing.activated/revoked, sync.cursor.advanced | devices, installations, pairings, cursors | Device Settings | DEV-01/02 |
| VOI-001 | ASR/TTS 与播放回执 | Audio endpoints not yet specified | audio events not yet registered | audio sessions, deliveries | Composer/Audio Controls | AUD-01 |
| REL-001 | 多维关系和变化历史 | GET /relationship, /relationship/events | relationship.state.changed | relationships, relationship_state, relationship_events | RelationshipPanel | REL-01 |
| EXT-001 | 第三方扩展 | Extension SDK API not yet specified | extension lifecycle events not yet registered | extension manifests, grants | Extension Manager | SEC-02 |

## 1. 发现的规格断层

1. DIA-002 的取消/插话行为在 API 中尚无明确的 cancel operation endpoint；WebSocket 有 turn.cancel 草案，但 HTTP 状态查询/恢复路径需统一。
2. PER-001/PER-002 的权限和 capability 可读取，但观察命令/上传摘要的 API operation 尚未定义。
3. VOI-001 仍为 P1 Proposed；音频事件未进入 Event Registry，不能把音频体验视为首发承诺。
4. EXT-001 为 P2 Proposed；SDK 文档是未来设计，不应在首发 UI 中显示为可用能力。
5. Asset 管理仅对客户端提供资源列表和表现选择；安装/禁用/卸载通过本地 Asset Manager IPC 命令，命令注册表已建立，具体安装 UI/API 状态仍待实现。
6. 关系事件有历史读取端点，但用户可见的 relationship dimension 枚举和更新策略尚需领域规格。
7. iOS 端离线草稿、同步 cursor 和 tombstone 清理需要有可验证的客户端缓存契约。

## 2. 完成标准

每个 Committed P0 Feature 必须具备：
- 唯一 Feature ID 和明确的产品验收条件。
- 对应 UI 页面/组件和所有必要状态。
- OpenAPI operation 或明确标注为内部 IPC。
- Event 类型及 payload schema（如涉及异步事件）。
- 数据实体、索引、唯一约束和迁移要求。
- 正向、负向、离线/失败和权限测试。
- 实现状态、验证证据和已知限制。

如果某能力没有独立 HTTP API，必须明确它是内部 Core service、IPC command 还是 DSH Adapter 调用，不能在矩阵中留成模糊的“后端处理”。

## 3. 维护规则

每次 Feature Catalog 变更都更新此矩阵；CI 后续应检查 Feature ID 引用有效性。未定义的 API、事件或数据库表使用 “待定义”，不虚构 operation ID 或表名。

| ADL-001 | 成人内容资格、同意与边界（Proposed P1） | Eligibility/Consent Core commands（HTTP endpoints TBD；渠道策略本地权威） | consent.grant_changed, content.eligibility.evaluated | consent_grants, content_policy_decisions, audit_events | macOS Adult Content Settings；iOS 不显示成人入口 | ADL-01..05 |
| GROW-001 | 人格证据驱动演化（Character Growth） | Persona GET/PATCH/versions/rollback | personality.evolution.proposed, personality.version.committed | persona_versions, evolution_candidates, evidence_refs | Character Studio / Evolution Inbox | GROW-01..05 |
| REL-001 | 多维关系和变化历史 | GET /relationship, GET /relationship/events | relationship.state.changed | relationships, relationship_events | RelationshipPanel | REL-01, GROW-06 |
| PER-001 | 授权环境感知 | Host → Perception Core IPC | perception.observation.created, permission.grant_changed | permissions, observations, observation_receipts | Permission Center / Pet Window indicator | PRC-01/02, PER-03..06 |
| PRO-001 | 主动决策与投递 | Proactive settings + internal policy engine | proactive.decision.created, proactive.delivery.completed | proactive_decisions, deliveries, dedupe ledger | Pet Window / Notification Bubble | PRO-01..04 |
| AVA-001 | Live2D 语义表现 | PUT /avatar/presentation + Renderer IPC | avatar.presentation.requested, avatar.presentation.receipt | asset_packages, presentation_bindings, deliveries | AvatarStage / OutfitSelector | AV-01..05 |
