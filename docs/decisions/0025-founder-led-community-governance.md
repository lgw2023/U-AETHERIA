# ADR-0025 Founder-led 开源治理与社区运营

**状态：已确认 Founder-led 治理方向；细节提议。** 确认日期：2026-11-20。

## 决策

U-AETHERIA 采用 Founder-led 开源治理。创始人/项目负责人保留项目方向、核心架构、官方发布、商标、维护者任命和治理文件的最终决策权。社区开放讨论、Issue、Pull Request、翻译、文档、测试和扩展贡献；贡献不自动产生仓库写权限或治理投票权。

## 决策权边界

| 事项 | 决策权 |
|---|---|
| 产品愿景、路线图和版本范围 | Founder 最终决定；公开讨论 |
| ADR 与核心架构 | Founder/指定 Maintainer 评审；Founder 处理争议 |
| 一般代码 PR | Code Owner/Maintainer 审查；按规则合并 |
| 安全漏洞 | 私下报告；安全负责人协调修复，避免公开披露未修复细节 |
| 官方发行、签名、发布密钥 | Founder/授权 Release Maintainer |
| 社区行为准则与封禁 | 指定 Community Maintainer 执行；可向 Founder 申诉 |
| 新 Maintainer 任命/撤销 | Founder 决定并记录理由 |
| 治理制度变更 | Founder 发布版本化变更并说明理由 |

Founder-led 不等于单人承担所有日常工作。可以授权领域维护者管理模块，但授权范围、期限和撤销方式应记录。

## 贡献流程

1. 先阅读 README、CONTRIBUTING、CODE_OF_CONDUCT 和 SECURITY。
2. 大型功能先开 Discussion 或 Design Proposal；涉及兼容性/安全/数据语义时新增 ADR。
3. Issue 使用模板，包含版本、平台、复现步骤和脱敏日志。
4. PR 关联 Issue/ADR，包含测试、迁移、许可证和用户影响。
5. 最终提交必须通过[项目本地检查](../delivery/ci-cd.md)，敏感模块需要对应 Code Owner 审核。
6. Maintainer 给出接受、请求修改或拒绝的明确结论。
7. 发布说明记录用户可见变化、迁移和已知问题。

## 社区阶段

- 初期：Founder 主导，社区贡献者无默认写权限。
- 稳定期：按 Core、Platform、SDK、Docs 等领域任命 Maintainer。
- 成熟期：可设 Maintainer Council 提供建议；是否转为基金会或独立组织需另行决策，当前不承诺基金会治理。

## 透明度

公开路线图、已接受 ADR、重大兼容性变化、安全公告和发行记录。对拒绝贡献提供技术理由，不要求社区成员同意项目所有设计。贡献者可以维护分支或第三方扩展，不得冒用官方名称或发布身份。

## 争议与行为处理

行为准则由指定人员执行。利益冲突、版权投诉、安全漏洞和社区行为事件分别处理。对内容审核和封禁保留必要记录，但限制访问和保留时间。用户角色档案与私人对话不得作为社区治理材料。

## 复审

每次重大版本或维护团队扩张时复审职责和权限。Founder 长期不可用、项目转让、商标控制和安全密钥交接属于需提前制定的连续性事项，见 docs/community/continuity-plan.md。
