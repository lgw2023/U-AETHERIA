# Architecture Documentation

本目录是 U-AETHERIA 全局系统架构的权威索引。模块边界、进程边界和逻辑依赖必须分开理解：逻辑模块不自动等于独立进程。

## 架构基线

- [架构总览](overview.md)：系统运行拓扑、核心原则和关键数据流。
- [全局模块地图](system-module-map.md)：20 个逻辑模块、分层和首发范围。
- [模块职责矩阵](module-responsibility-matrix.md)：领域责任、决策权和跨模块协作。
- [模块依赖关系图](module-dependency-map.md)：依赖方向、数据流和禁止依赖。
- [模块规格索引](module-spec-index.md)：现有模块文档覆盖情况和深化顺序。
- [模块规格模板](module-spec-template.md)：逐模块规格的统一结构。
- [模块边界与数据写入所有权](module-boundaries.md)：唯一写入者、进程边界和故障隔离。

## 运行与交互

- [进程与回合生命周期](lifecycle.md)
- [系统状态机](state-machines.md)
- [关键交互时序图](sequence-diagrams.md)
- [端到端交互契约](end-to-end-interaction-contract.md)
- [端到端场景目录](end-to-end-scenario-catalog.md)
- [E2E API/IPC/Event 映射](e2e-api-ipc-event-map.md)
- [跨模块故障与恢复矩阵](cross-module-failure-and-recovery-matrix.md)
- [工程契约冻结与就绪矩阵](../implementation/contract-freeze-and-readiness-matrix.md)
- [WP-11 数据库与同步设计审计](../quality/wp11-database-sync-audit.md)
- [故障模型](failure-model.md)

## 维护规则

概念定义、分域权威来源与跨文档联动顺序统一见 [Documentation Coordination](../implementation/documentation-coordination.md)。历史 ADR 的适用范围和后续修订必须一并读取，不能仅按文件编号或修改时间覆盖当前基线。

- 架构选择以 ADR 为准；本目录负责呈现当前设计结构和引用关系。
- 产品功能承诺以 Feature Catalog 为准。
- API/IPC/Event 契约分别以 OpenAPI 和协议 Schema/Registry 为准。
- 数据库生产结构最终以版本化 SQL migrations 为准；当前草案不视为生产 Schema。
- 模块状态以规格状态、技术验证证据和实际实现记录分别判定，不从文档合并状态推断。
- 新增、合并或拆分模块时，必须同步更新模块地图、责任矩阵、依赖图、规格索引和 Feature Traceability。
