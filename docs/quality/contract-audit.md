# 跨文档契约一致性审计

**审计基线：** `docs/engineering-specification-upgrade` 分支当前版本。  
**状态：** Findings 已记录；本文不代表所有问题已修复。  
**范围：** OpenAPI、协议 JSON Schema、事件目录、数据库草案、Feature Catalog、UI/UX 和验收矩阵。

## 1. 审计结论

当前主要风险不是模块缺失，而是多个文件分别定义相同概念，存在命名漂移、契约过宽和权威来源不清。生产实现前必须完成以下 P0/P1 项。

## 2. Findings

| ID | 严重度 | 发现 | 证据/影响 | 建议处理 |
|---|---|---|---|---|
| CA-001 | P0 | Event Catalog 与 protocols README 使用不同事件名 | Catalog 提出 `dialogue.turn.accepted`、`memory.item.committed`；README 仍列 `dialogue.turn.started`、`memory.candidate.created` 等。若并存会造成消费者分叉 | 建立 canonical registry；旧名标记 legacy draft alias；冻结前选定唯一名称 |
| CA-002 | P0 | Event Catalog 的 envelope 字段与 JSON Schema 不完全对应 | Catalog 提议 payload hash；现有 envelope schema 没有 payload_hash；owner/character 等字段目前可选 | 决定 hash 放在 envelope 还是由 transport/storage 计算；明确按 event type 的条件必填规则 |
| CA-003 | P0 | OpenAPI 存在宽泛对象和无 Schema 响应 | `persona`、`relationship`、turn messages、events payload 使用 additionalProperties 或仅描述 | 定义可版本化的具体 schema；不在 Spike 前假定最终字段 |
| CA-004 | P0 | API 幂等与数据库草案缺少完整持久化映射 | API 要求 Idempotency-Key，但 schema draft 主要有 turns.client_request_id、deliveries.request_id，未见通用 operation/idempotency ledger | 设计 idempotency_records，明确 scope、payload hash、结果引用、保留周期 |
| CA-005 | P0 | 数据库领域归属与复合约束仍未在主 schema 完整体现 | 多个表仅以 character_id 外键关联；owner/character/actor 归属完整性依赖草案外的约束 | 将复合外键、唯一键和负向测试纳入生产 migration |
| CA-006 | P1 | Event Catalog 定义的部分事件在现有 envelope/README 中没有映射 | `personality.version.committed`、`asset.package.installed`、`device.pairing.activated` 等 | 建立 event registry 和 payload schema 文件，逐项评审 |
| CA-007 | P1 | Feature Catalog 状态与产品定位可能存在优先级张力 | Voice 是 P1 Proposed，但产品体验包含语音/口型；REL-001 为 P1 Committed direction | 明确 P0 的语音边界：仅播放、TTS、ASR、口型分别定级 |
| CA-008 | P1 | UI/UX 当前明确无正式 Figma 文件 | 页面文档是低保真规格，不是可交付视觉稿 | 增加组件契约、设计交接和原型验收规范 |
| CA-009 | P1 | Process IPC 方案尚未选择 | IPC 文档列 HTTP、UDS、stdio 候选；API 服务与本机 IPC 的安全边界需明确 | Spike A 对比后由 ADR 决策，不提前写死 |
| CA-010 | P1 | Migration 验收场景与平台承诺已调整，但数据格式仍需规范 | Windows 不属于当前正式运行平台；通用导入格式尚未定义 | 将导入格式独立为版本化 portable export schema |
| CA-011 | P1 | 资源/成人内容字段存在命名草案与发行策略引用 | Extension/Asset 文档出现 content_rating、adult_content、rights_evidence 等字段，但尚无正式 schema | 与 ADR-0027 和 Asset Manifest Schema 一起冻结 |
| CA-012 | P1 | API 与 WebSocket 的版本、认证、游标语义需要契约测试 | OpenAPI 仅为 draft；WebSocket 文档定义事件流但缺少 payload schema 注册 | 建立共享 fixtures 和兼容性门禁 |

## 3. 当前权威来源规则

| 概念 | 唯一权威来源 | 其他文件允许做什么 |
|---|---|---|
| 产品功能承诺 | Feature Catalog | 引用 Feature ID |
| 架构选择 | ADR | 说明执行状态，不复制决策正文 |
| HTTP API | OpenAPI | 生成客户端类型和契约测试 |
| 命令/事件 envelope | JSON Schema | 引用 Schema，不另造字段 |
| 事件语义/生产者/消费者 | Event Catalog（批准后） | 指向 payload schema |
| 生产数据库 | 版本化 migration | 数据字典解释字段语义 |
| UI 视觉 Token/组件 | Figma + token source（建立后） | Markdown 描述意图和交付规则 |
| 实现状态 | Feature Catalog 状态字段/交付记录 | 不从 ADR 状态推断 |

## 4. 冻结前处理顺序

1. 先批准 Event Catalog 的 canonical 命名和 envelope 扩展。
2. 明确 API 的 idempotency ledger、错误响应、分页和异步 operation schema。
3. 把 owner/character/actor 的复合约束落到生产 migration。
4. 依据 P0/P1 功能决策细化 voice、relationship、avatar 的契约。
5. 建立 Figma 组件与页面交付链。
6. 所有变更生成 OpenAPI/Schema/SQL fixtures 并进入 CI。

## 5. 审计边界

本审计基于文档静态内容，不代表运行代码审计、API 实际部署验证或 SQLite migration 执行验证。所有 Proposed 项目仍需 ADR、Spike 或产品负责人批准。


## 6. WP-10 复审状态（2026-11-20）

后续静态审计见 [WP-10 Engineering Contract Audit](wp10-engineering-contract-audit.md)。其中确认旧 CA-002（声称 Event Envelope 缺少 payload_hash）已被当前 `event-envelope.schema.json` 修正/覆盖；当前 schema 已将 payload_hash 列为必填。CA-001 通过将旧协议 README 事件列表明确标记为历史草案而降低命名歧义，但仍需保持 Event Registry 为唯一 canonical proposal。CA-003/004/005/009 仍未完全关闭。
