# Engineering Specifications

本目录补充 ADR、产品规格与 API/数据库契约之间的可执行工程规范。本文档是设计提案，不代表实现已经完成。

## 权威来源

- 产品功能及承诺：`docs/product/feature-catalog.md`
- 架构决策：`docs/decisions/`
- HTTP 契约：`docs/api/openapi.yaml`
- 异步事件与命令结构：`docs/protocols/*.schema.json`
- 数据持久化：生产实现最终以版本化 SQL migrations 为准；当前 `docs/database/*-draft.sql` 均为草案
- 当前文档阶段：[Documentation Roadmap](../implementation/documentation-roadmap.md)；未来工程交付：[Implementation Roadmap](../implementation/roadmap.md)
- 跨文档概念、来源与联动变更：[Documentation Coordination](../implementation/documentation-coordination.md)

## 规格状态

| 状态 | 含义 |
|---|---|
| Proposed | 本目录提出的设计，尚待 ADR/负责人批准 |
| Approved | 已通过决策流程 |
| Validated | 已有可复现 Spike 证据 |
| Frozen | 经过批准与验证，兼容范围和变更门禁明确 |
| Implemented | 已进入代码 |
| Verified | 自动化或实机验收通过 |
| Released | 已进入正式发行 |

不得将文档存在、ADR 获批或接口草案视为代码实现完成。

完整阶段门槛以 [契约冻结与就绪矩阵](../implementation/contract-freeze-and-readiness-matrix.md) 为准；表中是摘要，不另建状态流。

## 目录

- [非功能需求与性能预算](nfr.md)
- [事件目录](event-catalog.md)
- [进程与 IPC 规范](process-ipc.md)
- [Extension SDK 规范](extension-sdk.md)
- [Live2D 集成规范](live2d-integration.md)
- [Avatar 语义行为模型](avatar-behavior-model.md)
- [Avatar Presentation Coordinator](avatar-presentation-coordinator.md)
- [Character State → Expression & Motion Mapping](avatar-state-to-expression-mapping.md)
- [Outfit & Presentation Binding](outfit-and-presentation-binding.md)
- [Avatar Interaction Model](avatar-interaction-model.md)
- [音频系统规格](audio-system.md)
- [角色与媒体资源流水线](asset-pipeline.md)
- [角色美术制作与质量验收](../art-direction/README.md)
- [Experience 与 Memory 生命周期](experience-memory-lifecycle.md)
- [成人内容与同意机制](../product/adult-content-and-consent.md)
- [持久化、幂等与关系完整性](persistence-contracts.md)
- [Portable Export / Import 格式](portable-export.md)

## 变更规则

跨模块数据语义、事件、权限、身份、同步或兼容性变化必须先更新对应 ADR/契约，再更新实现。任何未验证参数均标记为 TBD，并记录验证方法、责任阶段和退出条件。
