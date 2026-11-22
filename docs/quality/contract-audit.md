# 跨文档契约一致性审计

**审计基线：** 2026-11-20 工程文档升级阶段的历史快照；不是当前main的实时状态。
**状态：** 历史发现 + 2026-11-21 状态对照。最新跨文档结论见[概念一致性复核](documentation-consistency-review.md)。
**范围：** OpenAPI、协议 JSON Schema、事件目录、数据库草案、Feature Catalog、UI/UX 和验收矩阵。

## 1. 审计结论

该阶段发现同一概念多处定义、命名漂移和契约缺口。下表保留CA编号以追踪来源，并更新当前处置状态；审计P0/P1是问题严重度，不是Feature优先级。

## 2. Findings 与当前状态

| ID | 原严重度 | 原问题 | 当前状态与剩余条件 |
|---|---|---|---|
| CA-001 | P0 | Event名称在不同文档漂移 | Registry成为当前唯一名称草案；旧例明确为历史/外部输入，Catalog按27项对齐。领域批准仍待OD-023 |
| CA-002 | P0 | 早期Envelope缺payload_hash等字段 | 当前Schema已要求payload_hash；原“缺字段”判断已失效。条件scope及hash规范化仍待OD-023 |
| CA-003 | P0 | API对象/响应不够精确 | 已增加具名Schema，但精度、配对、状态与生命周期缺口仍待OD-021/022；不能称全部产品契约完成 |
| CA-004 | P0 | API幂等缺通用持久模型 | 已有operation矩阵及reference ledger；保留/响应快照/生产迁移仍待OD-022/025 |
| CA-005 | P0 | Owner/Character/Actor复合约束未汇入主模型 | reference约束和负向样例存在，单一编号生产迁移仍待OD-025 |
| CA-006 | P1 | 人格/资源/设备事件缺Schema映射 | 当前27项均有payload ref，结构性缺口已补；语义、兼容和条件字段审批仍待OD-023 |
| CA-007 | P1 | 目标体验把语音/关系混入P0 | 文档范围已澄清：Voice P1 Proposed、REL P1 Committed direction、GROW TBD；其细节按OD-001/003及Catalog处理 |
| CA-008 | P1 | Markdown规格被当作完整视觉交付 | 交接和组件规范存在，正式Figma/视觉token及实机无障碍证据仍未交付 |
| CA-009 | P1 | 本机IPC传输与身份未选定 | 候选写法已统一；选型和验证仍待OD-024 |
| CA-010 | P1 | 历史双桌面平台与当前范围混用 | 当前macOS/iPhone与历史Windows来源已分层；portable schema/迁移验证仍待冻结 |
| CA-011 | P1 | 资源/内容字段仅是命名草案 | 渠道规则与资产许可入口已对齐；Manifest具体字段/信任机制仍待OD-012/040 |
| CA-012 | P1 | API/WS版本、认证、流与事件混同 | REST写入口、WS投影、Event Envelope已区分；WS/Receipt/Snapshot共享fixtures仍待OD-021/023/026 |

## 3. 当前权威来源规则

统一见[文档协同规范](../implementation/documentation-coordination.md)。Feature Catalog管理产品承诺/优先级；ADR管理决定；Registry/Schema和OpenAPI分别管理当前机器草案；生产数据库以后以批准的编号migration为准。实现、验证与发行必须有对应证据，不能由Feature状态推断。

## 4. 冻结前处理顺序

1. 先批准 Event Registry 的 canonical 命名和 Envelope Schema，Catalog同步解释其语义。
2. 明确 API 的 idempotency ledger、错误响应、分页和异步 operation schema。
3. 把 owner/character/actor 的复合约束落到生产 migration。
4. 依据 P0/P1 功能决策细化 voice、relationship、avatar 的契约。
5. 建立 Figma 组件与页面交付链。
6. 所有变更生成 OpenAPI/Schema/SQL fixtures 并进入 CI。

## 5. 审计边界

本审计基于文档静态内容，不代表运行代码审计、API 实际部署验证或 SQLite migration 执行验证。需要决策的事项统一进入[OD队列](../implementation/open-decisions.md)，技术验证按D6授权推进；文档修订本身不改变其批准状态。


## 6. WP-10 复审状态（2026-11-20）

后续静态审计见 [WP-10 Engineering Contract Audit](wp10-engineering-contract-audit.md)。其中确认旧 CA-002（声称 Event Envelope 缺少 payload_hash）已被当前 `event-envelope.schema.json` 修正/覆盖；当前 schema 已将 payload_hash 列为必填。CA-001 通过将旧协议 README 事件列表明确标记为历史草案而降低命名歧义，但仍需保持 Event Registry 为唯一 canonical proposal。CA-003/004/005/009 仍未完全关闭。
