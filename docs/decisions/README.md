# U-AETHERIA 架构决策记录

本索引记录产品已确认选择、技术提议和待验证事项。**ADR 状态表示决策状态，不表示代码已实现。** 定义入口、层次与冲突处理统一见[文档协同规范](../implementation/documentation-coordination.md)；未决项只在[决策队列](../implementation/open-decisions.md)维护。 实机验收结果必须附平台、版本、输入、预期、实际结果和证据位置。

## 已确认产品基线

| 选择 | 当前约束 |
|---|---|
| 主端 | macOS Companion Host 管理 Core、SQLite 和 DSH。唯一发行目标为 macOS Public Alpha |
| 移动端 | iPhone 客户端冻结现有基线 |
| iOS 发行 | 暂停，不阻塞 macOS |
| 软件代码许可 | Apache-2.0 |
| 社区治理 | Founder-led，逐步授权领域 Maintainer |
| 角色表现 | 栖光是唯一公开默认主角。H01 类真人半身主舞台为 P0，C03 仅保留已验收的轻量挂件形态。蓝色大肥鱼与八模型仅作历史本地兼容选项，公开构建不收录其素材，也不以它们回退。 |
| 复用 | Hybrid，按能力复用、适配或重写 |
| 人格成长 | 日常习惯、性格、核心人设均可随经历演化；用户可查看、编辑、回滚；默认自动提交范围及GROW优先级仍待OD-001 |
| DSH | 陪伴环境独立管理模型、插件、凭据和会话 |
| AI 模型推理 | 统一使用按用途授权的云端 API，Core 在 Mac 管理 SQLite 与版本授权。见 [ADR-0016](0016-model-routing-and-context.md) |
| 感知披露 | 首次逐项询问前台应用、空闲和截图能力，后续渐进提示 |

## 决策状态

- **已确认**：产品负责人已明确选择；实现细节仍可能待验证。
- **提议**：架构建议，尚未获得明确批准。
- **已验证**：有可复现测试证据，并记录版本/平台。
- **已取代**：由后续 ADR 明确替代，保留历史原因。

## ADR 索引

| ADR | 主题 | 状态 |
|---|---|---|
| [0001 独立桌面应用](0001-application.md) | 角色和桌面生命周期 | 提议 |
| [0002 DSH Agent 后端](0002-harness.md) | DSH 运行时与隔离 | 产品方向已确认，SDK/profile 待验证 |
| [0003 状态与事件](0003-state-and-events.md) | 单写入边界、幂等、Outbox | 提议 |
| [0004 记忆与人格](0004-memory.md) | 五层记忆、证据和纠正 | 提议 |
| [0005 角色表现与语音](0005-avatar.md) | 语义动作、衣装、播放回执 | 栖光已确认，Metal 参数驱动待验证 |
| [0006 感知与主动互动](0006-perception.md) | 环境观察、授权和打扰策略 | 首次询问已确认，策略待验证 |
| [0007 上游复用](0007-reuse.md) | 代码、接口、素材与许可 | Hybrid 已确认，逐项复用待审 |
| [0008 旧数据迁移与回退](0008-migration.md) | 快照、增量、撤回和恢复 | 提议 |
| [0009 对话和声音的生效时刻](0009-dialogue-and-audio.md) | 流式、打断、工具和承诺生效 | 提议 |
| [0010 关系、情绪与自主目标](0010-character-growth.md) | 人格演化与角色自主目标 | 成长方向已确认；默认自动提交/首发范围待OD-001，算法待验证 |
| [0011 资料授权、遗忘与删除](0011-data-permissions.md) | 用途授权、遗忘、删除和备份 | 提议 |
| [0012 双平台发布](0012-desktop-release.md) | DSH 运行时、安装、升级和恢复 | 历史决策；首发平台范围由 0021 调整 |
| [0013 渐进式披露](0013-progressive-disclosure.md) | 首次询问和场景提示 | 产品方向已确认，UI/触发待验证 |
| [0014 身份与关系主体](0014-identity-and-relationship-subjects.md) | Owner、Character、Actor、Experience | 提议 |
| [0015 本地安全与密钥](0015-local-security-and-secrets.md) | 进程认证、权限、凭据和威胁模型 | 提议 |
| [0016 模型路由与上下文](0016-model-routing-and-context.md) | DSH 与 Core 的推理任务边界 | 云端 API 已确认，其余编排细节为提议 |
| [0017 调度与时间](0017-scheduler-and-time.md) | 持久提醒、时区、睡眠恢复 | 提议 |
| [0018 角色资源包](0018-avatar-assets-and-packaging.md) | 模型、衣装、动作、许可和资源生命周期 | avatar-stage-v2 待验证 |
| [0019 可观测性与质量门禁](0019-observability-and-quality.md) | Trace、测试、指标和发布阻断 | 提议 |
| [0020 多角色与跨设备同步](0020-multi-character-and-sync.md) | 本地隔离、异机迁移和同步边界 | 首版不做云同步；Mac-host 细化见 0023 |
| [0021 macOS / iPhone 架构](0021-macos-ios-client-architecture.md) | Mac 主端、iPhone 配对客户端 | 产品方向已确认，平台细节待验证 |
| [0022 API 与客户端契约](0022-api-and-client-contracts.md) | OpenAPI、WebSocket、版本和 SDK | 架构方向已确认，端点待验证 |
| [0023 设备配对与本地同步](0023-device-pairing-and-local-sync.md) | 设备身份、配对、游标和离线草稿 | Mac-host 已确认；跨设备连接待选型，局域网探针已归档 |
| [0024 部署与运维](0024-deployment-operations-and-release.md) | macOS Host、iOS 发布、备份和恢复 | 产品方向已确认，工具待验证 |
| [0025 Founder-led 治理](0025-founder-led-community-governance.md) | 项目决策权、维护者和社区贡献 | Founder-led 已确认 |
| [0026 Apache-2.0 与资产许可](0026-open-source-licensing-and-assets.md) | 软件、文档、SDK 和资源许可 | Apache-2.0 已确认，资产审计待完成 |
| [0027 发行渠道与内容策略](0027-distribution-and-content-policy.md) | App Store、macOS、UGC 和内容分级 | 渠道方向已确认，细则待验证 |

## 架构与工程文档

- [架构总览](../architecture/overview.md) · [系统模块地图](../architecture/system-module-map.md) · [模块职责矩阵](../architecture/module-responsibility-matrix.md) · [模块依赖图](../architecture/module-dependency-map.md) · [模块规格模板](../architecture/module-spec-template.md) · [模块规格索引](../architecture/module-spec-index.md)
- [状态机](../architecture/state-machines.md) · [时序图](../architecture/sequence-diagrams.md) · [故障模型](../architecture/failure-model.md) · [模块边界](../architecture/module-boundaries.md) · [进程生命周期](../architecture/lifecycle.md)
- [产品规格](../product/README.md) · [UI/UX](../ui-ux/README.md) · [前端](../frontend/README.md) · [后端](../backend/README.md) · [开发者指南](../development/README.md)
- [工程规格](../specifications/README.md)：NFR、事件目录、IPC、Extension SDK、Live2D、音频、资源流水线。
- [契约一致性审计](../quality/contract-audit.md) · [技术 Spike 计划](../spikes/README.md)
- [平台工程](../platforms/README.md) · [API 契约](../api/README.md) · [数据库](../database/README.md)
- [部署与运维](../operations/README.md) · [交付与 CI/CD](../delivery/ci-cd.md) · [版本与发行管理](../delivery/release-management.md)
- [测试策略](../testing/README.md) · [AI 回归计划](../quality/ai-regression.md) · [文档建设路线](../implementation/documentation-roadmap.md) · [未来实施路线](../implementation/roadmap.md) · [验收矩阵](../implementation/acceptance-matrix.md) · [待决事项](../implementation/open-decisions.md)
- [隐私](../privacy/README.md) · [安全威胁模型](../security/threat-model.md) · [上游复用矩阵](../references/upstream-matrix.md)
- [社区治理](../community/README.md) · [社区运营](../community/operations.md) · [ADR 证据索引](../evidence/README.md)

## 评审顺序

1. 0001–0003：进程所有权、DSH 运行时、可靠状态。
2. 0014–0016：身份、安全、模型路由。
3. 0021–0023：Mac/iPhone 平台边界、API、设备配对。
4. 0004、0010、0011：记忆、成长、资料权限。
5. 0005、0006、0017、0018：表现、感知、调度、资源。
6. 0024–0027：发布运维、治理、授权与内容策略。
7. 契约一致性审计和 Spike 报告：完成命名、Schema、运行时和平台验证。

## 从评审到实机

| 阶段 | 证据 |
|---|---|
| Gate 0 | ADR 状态与依赖清晰；身份、API、写入所有权和权限契约经评审 |
| Spike A | 陪伴 DSH 独立运行、插件/审批/退出和工作环境隔离 |
| Spike B | Live2D 在 macOS/iOS 的授权、渲染、动作和内存实测 |
| Spike C | IOS-13 局域网探针已归档；未来配对、同步按选型验收 |
| Spike D | 记忆召回、纠正、幂等、崩溃恢复和删除标记 |
| M0–M5 | 见[实施路线](../implementation/roadmap.md)及[验收矩阵](../implementation/acceptance-matrix.md) |

## 当前阶段

当前仓库是架构、证据和开发规范库，不是可运行应用。当前先完成 D0–D5 文档设计；D6 的 DSH、Live2D、配对和认知 Spike 按阶段授权执行并记录证据，再按冻结矩阵收敛生产契约，D7 实现另按门槛启动。性能数字、Provider 选择、渲染后端和打包方式以实测为准。
