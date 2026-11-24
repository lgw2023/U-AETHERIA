# 模块规格索引与覆盖状态

**状态：Design inventory。** 本表盘点现有文档与逻辑模块的映射，指出哪些模块已有专门规格、哪些仍只有 ADR/总览描述。链接存在不代表模块已批准或实现。

| Module ID | 模块 | 当前权威/主要规格 | 覆盖判断 | 下一步 |
|---|---|---|---|---|
| MOD-01 | Identity & Character | [Identity & Actor Model](../backend/identity-and-actor-model.md)、[ADR-0014](../decisions/0014-identity-and-relationship-subjects.md)、[ID-001](../product/feature-specifications/ID-001-identity.md) | M1.0 已验证本机身份与角色生命周期 | 补公共复制/归档/恢复 API 与 Actor 解析策略 |
| MOD-02 | Conversation | [生命周期](lifecycle.md)、[时序图](sequence-diagrams.md)、[API](../api/README.md) | M1.0 已验证作用域、分页、插话、取消和恢复 | 冻结公开操作、状态和多端并发语义 |
| MOD-03 | Context Orchestrator | [Context Assembly](../backend/cognitive-context-assembly.md)、[State Projections](../backend/companion-state-projections.md)、[ADR-0016](../decisions/0016-model-routing-and-context.md) | M1.4 本机预览组合既有只读投影，按来源复验并记录 Manifest | 生产预算、优先级和 Provider 披露待决策 |
| MOD-04 | Memory & Experience | [Memory Domain Model](../backend/memory-domain-model.md)、[Extraction/Retrieval Policy](../backend/memory-extraction-and-retrieval-policy.md)、[生命周期](../specifications/experience-memory-lifecycle.md)、[ADR-0004](../decisions/0004-memory.md) | M1.1 已验证人工审核、版本化记忆、关键词检索和局部失效 | 决定自动晋升、默认投影、保留与清理 |
| MOD-05 | Personality Evolution | [Persona Schema](../backend/persona-schema-and-evolution.md)、[演化引擎](../backend/personality-evolution-engine.md)、[成长策略](../product/personality-growth-policy.md) | M1.2 已验证本机证据建议、审核、版本、回滚和显式 Context 投影 | Founder 决定 Core Persona 默认自动演化范围 |
| MOD-06 | Relationship & Consent | [Relationship Domain Model](../backend/relationship-domain-model.md)、[关系成长策略](../product/relationship-experience-policy.md)、[成人内容政策](../product/adult-content-and-consent.md) | M1.3 验证本机对象隔离、关系审核和纠正；维度仍 Proposed | 完善通用 Consent 模型和用户可见语义 |
| MOD-07 | Emotion & Behavior | [Emotion & Behavioral State Model](../backend/emotion-and-behavior-state.md)、[ADR-0010](../decisions/0010-character-growth.md) | M1.3 验证角色 Actor 短期状态、停机过期和可替换投影 | 维度、衰减和用户可见方式待评审 |
| MOD-08 | Goal & Commitment | [Goal & Commitment Domain Model](../backend/goal-and-commitment-domain-model.md)、[目标引擎](../backend/goal-autonomy-engine.md)、[ADR-0017](../decisions/0017-scheduler-and-time.md) | 已有领域规格提案 | 调度协作和承诺验收细则待评审 |
| MOD-09 | Permission & Distribution Policy | [感知策略](../backend/perception-policy.md)、[ADR-0011](../decisions/0011-data-permissions.md)、[ADR-0027](../decisions/0027-distribution-and-content-policy.md) | [M2.2](../implementation/m22-macos-perception.md) 验证本机分类 grant 和撤权 | 统一 Policy Decision/Grant、数据用途与渠道权威仍待评审 |
| MOD-10 | DSH Adapter | [DSH Adapter](../backend/dsh-adapter.md)、[Spike A](../spikes/spike-a-dsh-runtime.md) | [D6](../spikes/spike-a-dsh-runtime.md) 和 [M0.2](../implementation/m02-context-reconciliation.md) 验证专用 DSH 生命周期与历史对账 | 上游扩展支持、工具审批、生产进程身份及资源预算待定 |
| MOD-11 | Perception | [Observation Domain](../backend/observation-domain-and-lifecycle.md)、[Perception Policy](../backend/perception-policy.md)、[场景目录](../product/perception-scenarios.md) | [M2.2 本机 L1](../implementation/m22-macos-perception.md)；[M2.3 设计基线](../implementation/m23-screen-understanding-design.md) | 虚拟扩展屏、M2.3 技术和隐私验收、采样及保留策略待定 |
| MOD-12 | Proactive & Delivery | [Trigger/Delivery Model](../backend/proactive-trigger-and-delivery-model.md)、[Scheduler Policy](../backend/scheduler-and-time-policy.md)、[Decision Matrix](../product/proactive-decision-matrix.md) | 领域和决策矩阵提案已建立 | 默认频率、冷却、DND 例外需 Founder/用户研究确认 |
| MOD-13 | Avatar & Asset | [Presentation Coordinator](../specifications/avatar-presentation-coordinator.md)、[State Mapping](../specifications/avatar-state-to-expression-mapping.md)、[Outfit Binding](../specifications/outfit-and-presentation-binding.md)、[Interaction Model](../specifications/avatar-interaction-model.md)、[AVA-001](../product/feature-specifications/AVA-001-avatar.md) | [M2.0 双端工程实测](../implementation/m20-live2d-renderer.md)、[M2.1 桌宠窗口](../implementation/m21-macos-pet-window.md)、[Workshop 本机回归与资源边界](../quality/avatar-workshop-macos-regression-2026-11-24.md) | 生产动作混合、支持设备、资源许可与发行门槛待评审 |
| MOD-14 | Voice | [音频规格](../specifications/audio-system.md)、[ADR-0009](../decisions/0009-dialogue-and-audio.md) | Proposed P1 | 明确录音、ASR、TTS、播放和口型的优先级与权限 |
| MOD-15 | Pairing & Sync | [DEV-001](../product/feature-specifications/DEV-001-device-sync.md)、[ADR-0023](../decisions/0023-device-pairing-and-local-sync.md)、[生命周期](lifecycle.md) | 较完整提案 | 统一 installation/device/pairing/session/cursor 术语 |
| MOD-16 | macOS Host Shell | [macOS Host](../platforms/macos-host.md)、[进程生命周期](lifecycle.md) | [M0 Host/Core 监督](../implementation/m0-runtime.md)、[M2.1 AppKit](../implementation/m21-macos-pet-window.md) 和 [M2.2 Helper](../implementation/m22-macos-perception.md) 已本机验证 | 生产签名身份、受支持安装和升级仍待定 |
| MOD-17 | iPhone Client | [iOS Client](../platforms/ios-client.md)、[iOS 页面规格](../ui-ux/screens/ios-companion.md) | iPhone Simulator 的 Renderer Spike 有证据，配对和 iPhone 产品 UI 仍为规格 | 验证配对、缓存、前后台、草稿与同步状态 |
| MOD-18 | Platform API & IPC | [OpenAPI](../api/openapi.yaml)、[IPC](../specifications/process-ipc.md)、[协议注册表](../protocols/README.md) | 公共 API、命令和事件为草案；本机 M0 IPC 有试验证据 | 产品传输、scope、身份、版本和重放仍需冻结 |
| MOD-19 | Persistence & Event Infrastructure | [数据库](../database/README.md)、[事件处理](../backend/event-processing.md)、[持久化契约](../specifications/persistence-contracts.md) | 本机 [Core `v1–v7`](../../aetheria_m0/migrations/) 可执行；公共数据模型、同步和事件草案待决策 | 统一生产 baseline、权威写入方和完整生命周期 |
| MOD-20 | Security & Diagnostics | [信任边界](../security/security-architecture-and-trust-boundaries.md)、[工具权限](../security/tool-and-plugin-capability-policy.md)、[隐私](../privacy/README.md)、[事故流程](../operations/security-incident-runbook.md) | WP-12 已形成跨域设计提案；实现与值守证据待补 | 核对实际 Provider、密钥/缓存、责任人与发行证据 |

## 覆盖状态定义

- **较完整提案：** 主要职责和核心流程已有文档，但仍需跨模块一致性评审。
- **已有提案：** 有模块核心设计，但存在重要字段、状态或验收细节待补。
- **部分覆盖/分散：** 相关内容存在于 ADR、API、UI 或其他模块文档，尚未形成单一模块规格。
- **契约草案：** 已有机器可读契约，但尚未批准/冻结或部署。
- **已实现/已验证：** 按表中链接记录已实现或验证的本机范围；发布范围另需对应验收。

## 下一轮模块深化顺序

1. MOD-01 Identity、MOD-02 Conversation、MOD-03 Context：建立产品主干与统一上下文边界。
2. MOD-04 Memory、MOD-05 Personality、MOD-06 Relationship/Consent、MOD-07 Emotion、MOD-08 Goal：统一陪伴成长模型。
3. MOD-09 Policy、MOD-11 Perception、MOD-12 Proactive：建立环境感知到主动表达的完整闭环。
4. MOD-13 Avatar/Asset、MOD-14 Voice：完善具身表达与媒体能力。
5. MOD-15 Pairing/Sync、MOD-16 Host、MOD-17 iPhone、MOD-18 API/IPC：完善平台协作。
6. MOD-19 Persistence、MOD-20 Security：完成支撑体系的交叉审计和设计闭环。
