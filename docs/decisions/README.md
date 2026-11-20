# U-AETHERIA 架构决策记录

本索引记录产品已确认选择、技术提议和待验证事项。**ADR 状态表示决策状态，不表示代码已实现。** 实机验收结果必须附平台、版本、输入、预期、实际结果和证据位置。

## 产品基线

| 用户选择/确认 | 约束 |
|---|---|
| Windows + macOS | 协议首版覆盖两端；平台能力分别报告并实测 |
| Live2D 优先 | 先复现本机 YUI Origin、Lolita、Sister，再以可分发模型验证公开版 |
| Hybrid 复用 | 按能力复用、适配或重写；逐项记录版本与许可 |
| Complete 规划 | 先规划完整系统，再分阶段交付 |
| DSH Agent 后端 | 陪伴 DSH 环境独立管理模型、插件、凭据和会话 |
| 人格成长 | 日常习惯、性格、核心人设均可随经历演化；用户可查看、编辑、回滚 |
| 渐进式披露 | 首次询问前台应用、空闲、截图；后续在相关场景提示能力 |

## 决策状态说明

- **已确认**：产品负责人已明确选择；实现细节仍可能待验证。
- **提议**：架构建议，尚未获得明确批准。
- **已验证**：有可复现测试证据，并记录版本/平台。
- **已取代**：由后续 ADR 明确替代，保留历史原因。

## ADR 索引

| ADR | 主题 | 状态/核心问题 |
|---|---|---|
| [0001 独立桌面应用](0001-application.md) | 角色和桌面生命周期 | 提议：谁管理角色、窗口和进程？ |
| [0002 DSH Agent 后端](0002-harness.md) | DSH 运行时与隔离 | 产品已确认，SDK/profile 接入待验证 |
| [0003 状态与事件](0003-state-and-events.md) | 单写入边界、幂等、Outbox | 提议：如何可靠恢复？ |
| [0004 记忆与人格](0004-memory.md) | 五层记忆、证据和纠正 | 提议：何种经历成为长期认知？ |
| [0005 Live2D 与语音](0005-avatar.md) | 语义动作、衣装、播放回执 | Live2D 顺序已确认，渲染方案待验证 |
| [0006 感知与主动互动](0006-perception.md) | 环境观察、授权和打扰策略 | 首次询问已确认，策略待验证 |
| [0007 上游复用](0007-reuse.md) | 代码、接口、素材与许可 | Hybrid 已确认，逐项复用待审 |
| [0008 旧数据迁移与回退](0008-migration.md) | 快照、增量、撤回和恢复 | 提议 |
| [0009 对话和声音的生效时刻](0009-dialogue-and-audio.md) | 流式、打断、工具和承诺生效 | 提议 |
| [0010 关系、情绪与自主目标](0010-character-growth.md) | 人格演化与角色自主目标 | 人格成长已确认，算法待验证 |
| [0011 资料授权、遗忘与删除](0011-data-permissions.md) | 用途授权、遗忘、删除和备份 | 提议 |
| [0012 双平台发布](0012-desktop-release.md) | DSH 运行时、安装、升级和恢复 | 平台/隔离已确认，交付路线待定 |
| [0013 渐进式披露](0013-progressive-disclosure.md) | 首次询问和场景提示 | 产品已确认，UI/触发策略待验证 |
| [0014 身份与关系主体](0014-identity-and-relationship-subjects.md) | Owner、Character、Actor、Experience | 提议 |
| [0015 本地安全与密钥](0015-local-security-and-secrets.md) | 进程认证、权限、凭据和威胁模型 | 提议 |
| [0016 模型路由与上下文](0016-model-routing-and-context.md) | DSH 与 Core 的推理任务边界 | 提议 |
| [0017 调度与时间](0017-scheduler-and-time.md) | 持久提醒、时区、睡眠恢复 | 提议 |
| [0018 角色资源包](0018-avatar-assets-and-packaging.md) | 模型、衣装、动作、许可和资源生命周期 | 提议 |
| [0019 可观测性与质量门禁](0019-observability-and-quality.md) | Trace、测试、指标和发布阻断 | 提议 |
| [0020 多角色与跨设备同步](0020-multi-character-and-sync.md) | 本地隔离、异机迁移和同步边界 | 提议；首版不做自动同步 |

## 架构与工程文档

- [架构总览](../architecture/overview.md)
- [模块边界与写入所有权](../architecture/module-boundaries.md)
- [进程、回合与关闭生命周期](../architecture/lifecycle.md)
- [协议目录](../protocols/README.md)
- [数据库设计](../database/README.md)
- [实施路线](../implementation/roadmap.md)
- [验收矩阵](../implementation/acceptance-matrix.md)
- [待决事项](../implementation/open-decisions.md)
- [安全威胁模型](../security/threat-model.md)
- [上游复用矩阵](../references/upstream-matrix.md)
- [ADR 证据索引](../evidence/README.md)

## 评审顺序

1. 先评审 0001 → 0002 → 0003：进程所有权、DSH 运行时、可靠状态。
2. 再评审 0014 → 0015 → 0016：身份、安全、模型路由。
3. 接着评审 0004 → 0010 → 0011：记忆、成长、数据权限。
4. 然后评审 0005 → 0006 → 0017 → 0018：表现、感知、调度、资源。
5. 最后评审 0008、0012、0019、0020：迁移、发布、质量和同步边界。

## 从评审到实机

| 阶段 | 证据 |
|---|---|
| Gate 0 | ADR 状态与依赖清晰；身份、写入所有权、事件契约经评审 |
| Spike A | 陪伴 DSH 独立运行、插件/审批/退出和工作环境隔离 |
| Spike B | YUI 三套本机衣装和公开模型在 Windows/macOS 的实测 |
| Spike C | 记忆召回、纠正、幂等、崩溃恢复和删除标记 |
| M0–M5 | 见[实施路线](../implementation/roadmap.md)及[验收矩阵](../implementation/acceptance-matrix.md) |

## 当前阶段

当前仓库是文档与证据库，不是可运行应用。先完成 DSH 独立运行、Live2D 双平台、状态/记忆三个 Spike，再冻结工程契约并建立 Monorepo。所有性能数字、Provider 选择和打包方式以实测为准。
