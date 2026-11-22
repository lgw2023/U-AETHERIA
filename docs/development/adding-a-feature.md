# Adding a Feature

当前执行D0–D5文档设计：完成下列设计、映射与验收计划即可；第5–8项是D7正式实现后的流程，不因修改功能文档自动启动。定义入口与联动规则见[文档协同规范](../implementation/documentation-coordination.md)，未决选择登记[OD队列](../implementation/open-decisions.md)。

1. 在 Feature Catalog 中确认 ID、优先级和状态。
2. 关联 ADR；若改变架构/API/数据语义先提交设计提案。
3. 定义用户旅程、权限和失败路径。
4. 更新 OpenAPI/Event Schema/Data Dictionary。
5. 实现 Domain Rule 与 Application Use Case。
6. 实现 Repository/迁移和 Outbox。
7. 实现 macOS/iOS UI projection。
8. 增加 contract、unit、integration、E2E 和隐私测试。
9. 更新验收矩阵、运维和发布文档。
10. PR 由相应 Code Owner 审查。
