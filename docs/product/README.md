# 产品规格

本目录把 ADR 决策转化为可实现、可测试的产品需求。优先级表示开发顺序，不代表功能已实现。平台约束以 ADR-0021 至 0027 为准；具体功能状态须在 Feature Catalog 维护。产品状态、文档审批、接口冻结和实测结果是不同维度，联动规则见 [文档协同规范](../implementation/documentation-coordination.md)。

- [产品概览](product-overview.md)
- [用户旅程](user-journeys.md)
- [功能目录](feature-catalog.md)
- [按 Feature ID 的功能规格](feature-specifications/README.md)
- [P0 功能闭环矩阵](p0-feature-closure-matrix.md)
- [角色成长规格](character-growth.md)
- [陪伴认知产品模型](companion-cognition-model.md)
- [A 线真实记忆闭环升级设计案（阶段与默认值已定，数据库迁移待复核）](a-memory-loop-design.md)
- [人格成长与用户控制策略](personality-growth-policy.md)
- [关系成长与共同经历策略](relationship-experience-policy.md)
- [环境感知产品场景](perception-scenarios.md)
- [主动陪伴产品策略](proactive-companion-policy.md)
- [主动行为决策矩阵](proactive-decision-matrix.md)
- [角色具身体验](avatar-experience.md)
- [角色美术与制作交付](../art-direction/README.md)
- [Avatar 资源社区政策](avatar-asset-community-policy.md)
- [成人内容与同意机制](adult-content-and-consent.md)
- [功能规格模板](feature-spec-template.md)
- [验收标准](acceptance-criteria.md)

## 产品原则

1. 同一 Character 跨 Mac 与 iPhone 保持身份、人格、记忆和关系连续。
2. Mac 是首版权威主机。跨设备配对与同步的连接方式、交付范围及验收待后续产品决策。
3. 角色可以有自主表达、偏好和边界，不是固定剧本播放器。
4. 记忆和人格变化必须可追溯、可纠正、可回滚。
5. 感知、保存、外发模型、主动展示分别授权。
6. 视觉能力失败不能阻断基本文字交流。
7. 所有功能定义正常路径、权限拒绝、离线、失败和恢复状态。
