# U-AETHERIA

U-AETHERIA 是面向 Windows 与 macOS 的桌面陪伴应用。它以稳定角色身份、长期记忆和人格成长为核心，由 Live2D 呈现角色，并使用独立配置的 DeepSeek Harness（DSH）承担 Agent 对话、工具与插件执行。

项目当前处于架构设计与可行性验证阶段。ADR 表达产品已确认选择和仍待验证的实施提议；文档中的 Schema、SQL 和接口示例在通过原型与契约测试前均为草案。

## 从这里开始

- [架构决策索引](docs/decisions/README.md)：ADR-0001 至 ADR-0020、状态和评审顺序。
- [架构总览](docs/architecture/overview.md)：进程拓扑、模块职责和一轮互动。
- [模块边界](docs/architecture/module-boundaries.md)：唯一写入所有者和依赖方向。
- [进程生命周期](docs/architecture/lifecycle.md)：启动、回合、退出和崩溃恢复。
- [协议目录](docs/protocols/README.md)：事件、命令、回执及 JSON Schema。
- [数据库设计](docs/database/README.md)：实体模型、DDL 草案和数据生命周期。
- [实施路线](docs/implementation/roadmap.md)：Spike、里程碑与退出条件。
- [验收矩阵](docs/implementation/acceptance-matrix.md)：可重复的功能和故障测试。
- [待决事项](docs/implementation/open-decisions.md)：尚未拍板的产品和工程问题。
- [安全威胁模型](docs/security/threat-model.md)：信任边界和安全控制。
- [上游复用矩阵](docs/references/upstream-matrix.md)：固定版本、能力边界和许可审计。
- [规划与源码证据](docs/evidence/README.md)：原始讨论、旧桌宠规划和 N.E.K.O 本地基线。

## 已确认的产品选择

- Windows 与 macOS 同为目标平台。
- Live2D 是首要视觉形式；先以本机 YUI 三套衣装验证，再以可分发模型验证公开版。
- 采用 hybrid 复用：按能力决定复用代码、适配接口或重新实现。
- 先规划完整产品，再分阶段交付。
- DSH 承担 Agent 对话、工具和插件执行；桌宠管理独立的陪伴 DSH 环境。
- 人格、性格与日常习惯可随经历演化，用户可查看、修改和回滚。
- 首次感知逐项询问，后续功能采用渐进式披露。

## 架构原则

角色身份与 DSH session、模型、衣装和设备解耦；Core 是角色状态与认知的权威写入边界；DSH 是 Agent 执行权威；感知、保存、模型处理和主动展示分别授权；首版本地优先，跨设备通过显式快照迁移，不默认云同步。

## 当前阶段

当前仓库是文档与证据库，不是可运行应用。优先完成 DSH 独立运行、Live2D 双平台和状态/记忆三个 Spike，再冻结工程契约并建立 Monorepo。所有性能数字、Provider 选择和打包方式以实测为准。
