# U-AETHERIA A 系列架构评审

请以独立架构师的视角，基于这个版本的完整源码和测试做一次只读评审。我们要决定下一阶段哪些能力可以继续迭代，哪些边界需要先整理。最关心两个问题：随着陪伴时间变长，角色能否延续真实共同经历、保持个性并尊重用户改变主意？再加一种模型或一种陪伴行为时，有多少模块必须跟着改？

我们期待用户在 macOS 上与同一个角色相处数月甚至数年。她应当能区分自己与他人的经历，记得约定如何变化，形成有依据的偏好，在合适的时机主动联系，也能在用户要求安静时停下来。请从这个目标反推现有设计的能力和局限。

## 评审基线

- 评审分支为 `lgw/review-a90-architecture`。此快照完整保留 A90 受 Git 跟踪的文件，额外添加本导读。源码取自本机 A90 提交 `17cc9beae1b765da38c43aa00c2b5bd99b9e5a44`，此编号仅用于本地追溯。请在报告开头写出实际读到的 GitHub 评审提交 SHA，确认能打开 [turn_sources.py](aetheria_m0/turn_sources.py) 和 [test_visible_meaning.py](m0/tests/test_visible_meaning.py)。如果只能读取默认分支，请先说明访问限制。
- A90 与远端 main 的共同基点是 A41 合入提交 `7e90263`。远端 `lgw/avatar-a42` 另行开发，未整支合入此基线。请勿假定不同分支上的宿主和 Core 已集成。
- [陪伴认知产品模型](docs/product/companion-cognition-model.md) 描述产品目标。[架构文档](docs/architecture/README.md)、[文字恢复设计](docs/delivery/a41-text-recovery.md) 和 [A32 起的记忆说明](docs/quality/avatar-a32-local-memory.md) 用于理解背景。请通过运行入口、调用方和测试辨认实际启用路径，区分默认能力、按配置启用的能力、实验和规划。
- 不评审绘图、建模、iOS 或独立工程线内部实现，仅在接口影响 A 系列行为时涉及它们。[Mem0 对照](spikes/memory-sidecar/README.md) 是检索实验，不能作为已接入日常对话的证据。

## 建议阅读顺序

| 范围 | 源码入口 | 需要回答的问题 |
| --- | --- | --- |
| macOS 宿主与 Core | [启动](spikes/avatar/local_app/Bootstrap.m)、[会话](spikes/avatar/local_app/session.py)、[Host](aetheria_m0/host.py)、[Core](aetheria_m0/core.py)、[Store](aetheria_m0/store.py) | 哪个进程管理生命周期，谁拥有状态写入权？常驻资源、并发、进程退出与恢复有哪些约束？ |
| 模型与对话 | [适配器](aetheria_m0/adapters.py)、[传输](aetheria_m0/live_transport.mjs)、[历史](aetheria_m0/history.py)、[回复范围](aetheria_m0/response_scope.py) | 聊天、记忆发现和主动生成如何选择模型、构建上下文、处理流式回复和失败？换供应商会触及哪些层？ |
| 认知与记忆 | [上下文编排](aetheria_m0/cognitive.py)、[证据](aetheria_m0/evidence_graph.py)、[事件关联](aetheria_m0/event_links.py)、[记忆命令](aetheria_m0/memory_commands.py) | 信息如何从当轮输入变成可跨会话使用的经验？更正、撤权、删除的语义有何差别？ |
| 人格、情感与关系 | [人格建议](aetheria_m0/assisted_persona.py)、[关系证据](aetheria_m0/social_evidence.py)、[社交上下文](aetheria_m0/social_projection.py) | 哪些证据推动变化？短期情绪能否影响回复，同时不破坏长期人格稳定性？ |
| 环境理解与主动陪伴 | [环境权限](aetheria_m0/perception.py)、[情境陪伴](aetheria_m0/contextual_companion.py)、[主动策略](aetheria_m0/proactive.py) | 如何形成主动动机、判断时机并遵守用户边界？角色切换、失去授权或用户返回时会怎样？ |
| 能力评测 | [记忆](m0/tests/memory_evaluation.py)、[人格](m0/tests/persona_evaluation.py)、[主动生成并发](m0/tests/proactive_generation_races.py) | 哪些测试可以证明行为约束，哪些只能证明某种措辞命中？如何检查换说法、陌生场景与长期交互？ |

## 请先复原三条用户路径

| 用户场景 | 代码入口与追踪线索 | 希望确认的行为 |
| --- | --- | --- |
| 我发了一句话，生成中又按了停止，随后宿主重启 | [QuickChat](spikes/avatar/pet/QuickChat.mm) → [Host](aetheria_m0/host.py) / [IPC](aetheria_m0/wire.py) → [Core](aetheria_m0/core.py) 的 drive、event → [适配器](aetheria_m0/adapters.py)、[文字工作进程](aetheria_m0/text_worker.mjs)、[发送授权](aetheria_m0/text_authority.py)、[恢复](aetheria_m0/text_recovery.py) | 谁能发起请求、写入结果、决定回复可见？超时、断线、迟到结果与重试会不会造成重复发送或展示未核实的草稿？ |
| 我提到朋友的计划，后来补充计划取消了，换会话再问，随后停用这条记忆 | [持续发现](aetheria_m0/continuous_memory.py)、[记忆](aetheria_m0/memory.py)、[召回](aetheria_m0/memory_retrieval.py)、[上下文](aetheria_m0/cognitive.py)、[历史](aetheria_m0/history.py)、[来源](aetheria_m0/turn_sources.py)、[事实复核](aetheria_m0/fact_review.py) | 能否区分本人和他人、计划和事实、更正和后续变化？发现、审核、授权、外发、投递各阶段检查什么？旧历史、派生回复和在途任务是否会重新带入已停用内容？ |
| 我说今天只想安静一会儿，刚好有一条主动续聊正在生成 | [Core 调度](aetheria_m0/core.py)、[主动策略](aetheria_m0/proactive.py)、[生成](aetheria_m0/proactive_generation.py)、[续聊](aetheria_m0/auto_followup.py)、[Mac 气泡](spikes/avatar/pet/ProactiveCompanion.mm) | 谁负责决定是否打扰？新输入、暂停、冷却、撤权和重启如何影响已排队、已生成和已展示的内容？ |

## 请重点判断

1. 从 [Store](aetheria_m0/store.py) 追到 [身份](aetheria_m0/identity.py)、[人格](aetheria_m0/persona.py)、[关系](aetheria_m0/relationship.py) 和 [情绪](aetheria_m0/emotion.py)。哪些是长期事实，哪些是短时推断，哪些仅影响表达？请举一例说明它们如何影响实际回复，以及什么条件下不会生效。检查是否存在模型输出反过来充当成长证据的循环。
2. 对比 [模型路由](aetheria_m0/live.py)、[记忆发现](aetheria_m0/memory_api.py)、[表达](aetheria_m0/expression.py) 与 [措辞复核](aetheria_m0/wording_review.py)。哪些约束必须由程序保证？哪些语言判断可以交给模型？若换一个模型、改用另一种中文说法或新增一个场景，哪些规则会互相影响？请以实际调用链论证。
3. 请区分“保证用户边界”和“提升陪伴体验”的验证方法。参考 [Core 测试](m0/tests/) 和 [Mac 专项](spikes/avatar/pet/)，找出覆盖不足的跨会话、长期演化、并发与自然表达场景。说明静态阅读无法验证的部分，并设计最小的合成验证案例。
4. 以一年和三年的交互记录为假设，指出查询、存储、上下文预算、关系漂移和主动行为的潜在瓶颈。请标明假设，区分能从源码推导的风险和需要压测的数据。
5. 选一个具体扩展示例，例如新接入语音、视觉或工具调用。说明需要改动的模块、应复用的接口和需要新增的边界。请重点评估角色的判断和行为策略能否与模型供应商、设备及表现层分离。

## 希望收到的报告

- 用一页概括现状，给出最值得保留的设计、最需要优先处理的问题，以及是否建议先重构再扩展的判断。
- 用一张 Mermaid 图标出进程、依赖方向、状态写入方、外部模型和权限检查点。按上述三条路径说明正常流程及关键失败分支。
- 逐模块说明成熟度、长处和局限。单列一节讨论规则与模型的分工、角色成长和泛化能力，给出至少一个能验证结论的对照案例。
- 按影响和发生可能性排序，优先展开最多五项有证据的问题。每项提供文件路径、函数或行号、触发条件、用户后果、已有保护、最小改法和回归验收方式。区分已确认问题、推断风险和待验证假设。
- 画出建议的目标架构，标明保留、拆分、替换和新增的职责。给出未来一至三个迭代的顺序，说明哪些可以暂缓、每步收益与代价。若建议拆分或重写，请与保留现状的小步方案比较。

**请直接回答：如果由你接手，你会继续现有架构、局部重构，还是重做核心认知架构？为什么？你会先做哪五件事，各自如何验收？**

只需返回中文报告。无需修改代码、开 PR、调用模型、获取用户数据或运行托管 CI。请列明实际阅读范围及未能验证的事项。
