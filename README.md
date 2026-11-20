# U-AETHERIA

U-AETHERIA 是一个面向个人 AI 陪伴的开源平台。它以稳定角色身份、长期记忆、人格演化和关系成长为核心，通过 Live2D 呈现角色，并使用独立配置的 DeepSeek Harness（DSH）承担 Agent 对话、工具与插件执行。

## 当前产品基线

- **主机：** macOS Companion Host，拥有 Companion Core、SQLite、感知服务和陪伴专用 DSH 的生命周期。
- **移动端：** iPhone Client，通过显式配对连接 Mac。Mac 离线时只提供缓存浏览、草稿和有限本地功能，不提供完整云端陪伴。
- **发行：** macOS 独立发行；iOS 目标渠道为 App Store，使用 TestFlight 测试。
- **视觉：** Live2D 优先；本机 YUI 资源用于获准的开发验证，公开发行只使用有明确分发授权的资产。
- **代码许可：** 自有软件采用 Apache-2.0。第三方代码、SDK、模型、美术、语音和角色资源分别授权。
- **治理：** Founder-led；社区欢迎贡献，项目方向、官方发布和维护者任命由 Founder 最终负责。
- **复用：** Hybrid，按能力决定复用、适配或重写。
- **人格成长：** 日常习惯、性格和核心人设均可随经历演化，用户可查看、修改和回滚。

## 从这里开始

- [架构决策索引](docs/decisions/README.md)：ADR-0001 至 ADR-0027。
- [架构总览](docs/architecture/overview.md)：进程拓扑、模块职责和互动生命周期。
- [平台工程](docs/platforms/README.md)：macOS Host、iOS Client 和能力矩阵。
- [API 契约](docs/api/README.md)：OpenAPI、WebSocket、错误与重试语义。
- [数据库设计](docs/database/README.md)：实体模型、SQLite 草案和数据生命周期。
- [部署与运维](docs/operations/README.md)：安装、运行、备份、升级、恢复和故障排查。
- [隐私与数据处理](docs/privacy/README.md)：数据清单和 iOS 隐私发布检查。
- [实施路线](docs/implementation/roadmap.md)：Spike、里程碑和退出条件。
- [安全威胁模型](docs/security/threat-model.md)：信任边界与安全控制。
- [社区入口](docs/community/README.md)：治理、贡献、维护者和资源包规范。
- [上游复用矩阵](docs/references/upstream-matrix.md)：固定版本、能力边界和许可审计。
- [规划与源码证据](docs/evidence/README.md)：原始讨论、旧桌宠规划和 N.E.K.O 本地基线。

## 核心架构原则

1. Character Identity 与 DSH session、模型、衣装、设备解耦。
2. Mac Core 是首版角色状态和认知数据的权威写入者。
3. DSH 是 Agent 执行权威；Core 是角色上下文、记忆、关系和权限策略权威。
4. iPhone 通过 API 使用同一个角色，不运行第二套权威人格/记忆系统。
5. 感知、保存、模型处理、通知和主动展示分别授权。
6. 首版本地优先，不建设云端 Core 或强制云同步。
7. 软件许可不覆盖第三方 SDK、Live2D 模型、角色资源或用户数据。

## 项目状态

当前仓库是架构、证据和开发规范库，尚不是可运行应用。ADR 与 API/SQL 示例明确区分已确认产品方向、架构提议和待验证实现细节。完成 DSH 独立运行、Live2D 双平台、Mac-iPhone 配对和状态/记忆 Spike 后，再冻结生产契约并建立应用 Monorepo。
