# Backend Engineering

Companion Core 是首版单一权威业务进程。领域模块通过应用服务和 Repository 协作，不为每个模块拆微服务。认知名词见下方术语表；产品范围、ADR、领域规格和机器契约之间的权威与联动更新规则见 [文档协同规范](../implementation/documentation-coordination.md)。

- [分层架构](layers.md)
- [领域模型](domain-model.md)
- [陪伴认知领域术语表](companion-cognition-glossary.md)
- [事务与 Repository](transactions-and-repositories.md)
- [事件处理](event-processing.md)
- [Memory Pipeline](memory-pipeline.md)
- [Memory & Experience Domain Model](memory-domain-model.md)
- [Memory Extraction & Retrieval Policy](memory-extraction-and-retrieval-policy.md)
- [Experience 与 Memory 生命周期](../specifications/experience-memory-lifecycle.md)
- [Persona Schema & Evolution Rules](persona-schema-and-evolution.md)
- [人格演化引擎](personality-evolution-engine.md)
- [Relationship Domain Model](relationship-domain-model.md)
- [关系状态引擎](relationship-engine.md)
- [Goal & Commitment Domain Model](goal-and-commitment-domain-model.md)
- [目标与自主性引擎](goal-autonomy-engine.md)
- [Cognitive Context Assembly Contract](cognitive-context-assembly.md)
- [陪伴状态与上下文投影](companion-state-projections.md)
- [Emotion & Behavioral State Model](emotion-and-behavior-state.md)
- [Identity & Actor Domain Model](identity-and-actor-model.md)
- [Observation Domain & Lifecycle](observation-domain-and-lifecycle.md)
- [macOS 感知策略](perception-policy.md)
- [Proactive Trigger & Delivery Model](proactive-trigger-and-delivery-model.md)
- [Scheduler & Time Policy](scheduler-and-time-policy.md)
- [主动行为决策策略](proactive-decision-policy.md)
- [Avatar Presentation Coordinator](../specifications/avatar-presentation-coordinator.md)
- [DSH Adapter](dsh-adapter.md)
- [模型路由](model-routing.md)
- [主动决策引擎实现边界](proactive-engine.md)
- [插件安全](plugin-security.md)
- [后台任务](background-jobs.md)

## 权威边界

Core 验证并提交身份、记忆、人格、关系、权限和投递状态。DSH 负责 Agent 执行与工具调用；Perception Provider 负责按授权采集；Renderer 负责表现回执。以上组件均不能绕过 Core 写入权威认知状态。
