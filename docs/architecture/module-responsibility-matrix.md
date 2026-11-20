# U-AETHERIA 模块职责与协作矩阵

**状态：Proposed responsibility baseline。** 本文定义模块做什么、不做什么、由谁作出产品/架构决定。它不指定具体个人，也不把逻辑模块等同于团队或进程。

## 1. 责任定义

- **Accountable（最终负责）：** 对该领域的语义、边界和验收结果负责。
- **Responsible（执行负责）：** 负责提出设计、维护契约和实现/验证工作。
- **Consulted（必须咨询）：** 变更会影响其领域，评审时必须参与。
- **Informed（需要知会）：** 接收变更信息。
- 当前项目为 Founder-led：产品方向、优先级、正式 ADR 和发行决策由 Founder 最终确认。未来可授权 Maintainer 承担指定领域日常维护，但授权范围应记录。

## 2. 模块责任矩阵

| 模块 | Accountable | Responsible | 必须协作 | 不负责 |
|---|---|---|---|---|
| Identity & Character | Founder / Product | Identity Domain Owner | UI、Memory、Relationship、Pairing、DB | 不负责人格内容和模型会话 |
| Conversation | Founder / Product | Conversation Domain Owner | DSH Adapter、Context、UI、Delivery | 不负责模型内部工具执行 |
| Context Orchestrator | Founder / Architecture | Context Domain Owner | Memory、Personality、Relationship、Policy、DSH | 不拥有被投影数据的写入权 |
| Memory & Experience | Founder / Product | Memory Domain Owner | Conversation、Perception、Personality、Privacy、DB | 不决定人格字段自动演化策略 |
| Personality Evolution | Founder / Product | Personality Domain Owner | Memory、Relationship、UI、AI Evaluation | 不将模型候选视为已提交事实 |
| Relationship & Consent | Founder / Product | Relationship/Consent Domain Owner | Identity、Policy、Dialogue、Privacy、Adult Policy | 不授予工具权限或推断当前同意 |
| Emotion & Behavior | Founder / Product | Behavior Domain Owner | Dialogue、Personality、Avatar、Proactive | 不作为身份/人格/关系权威 |
| Goal & Commitment | Founder / Product | Goal Domain Owner | Memory、Conversation、Scheduler、Proactive | 不直接执行外部副作用 |
| Permission & Distribution Policy | Founder / Security | Policy Domain Owner | Perception、Voice、DSH、Asset、Delivery、Privacy | 不代替 OS 权限弹窗或渠道审核 |
| DSH Adapter | Founder / Architecture | Runtime Integration Owner | Conversation、Context、Security、DSH upstream | 不拥有长期记忆和角色人格 |
| Perception | Founder / Privacy | Perception Domain Owner | macOS Host、Policy、Memory、Proactive | 不推断未观察到的心理事实 |
| Proactive & Delivery | Founder / Product | Proactive Domain Owner | Scheduler、Policy、Conversation、UI、Voice | 不绕过勿扰/授权直接投递 |
| Avatar & Asset | Founder / Product | Avatar/Asset Domain Owner | Renderer、Design、Policy、Community | 不修改人格/关系；不裁定版权争议 |
| Voice | Founder / Product | Voice Domain Owner | Policy、Conversation、Avatar、Platform | 不默认保存原始录音 |
| Pairing & Sync | Founder / Security | Device/Sync Domain Owner | macOS Host、iOS、API、DB、Privacy | 不引入首版云端 Core |
| macOS Host Shell | Founder / Architecture | macOS Platform Owner | Core、Perception、Renderer、Packaging | 不直接写业务领域数据 |
| iPhone Client | Founder / Product | iOS Platform Owner | API、Sync、Avatar、Voice、UI | 不成为第二权威 Core |
| Platform API & IPC | Founder / Architecture | API/Protocol Owner | 所有服务端模块、前端、Security | 不定义业务领域规则 |
| Persistence & Event Infrastructure | Founder / Architecture | Data/Infrastructure Owner | 所有领域 Owner、Operations | 不决定业务语义和保留政策 |
| Security & Diagnostics | Founder / Security | Security/Operations Owner | 所有模块、Privacy、Release | 不默认收集或上传私人内容 |

## 3. 决策权边界

| 决策类型 | 提议者 | 必须评审者 | 最终批准 |
|---|---|---|---|
| 用户价值、功能优先级、默认行为 | Product/Domain Owner | UX、相关 Domain Owner | Founder |
| 跨模块架构和进程边界 | Architecture Owner | 受影响模块 Owner、Security | Founder / delegated Architecture Maintainer |
| API、事件、Schema 兼容变更 | Protocol Owner / Domain Owner | Client、Server、DB、QA | Founder / delegated Maintainer |
| 数据生命周期、敏感等级和保留 | Domain Owner / Privacy | Security、Legal as needed | Founder |
| macOS/iOS 平台能力承诺 | Platform Owner | Product、Architecture、QA | Founder |
| 第三方代码/SDK/资源许可 | Maintainer / Asset Owner | Security、Legal as needed | Founder |
| 正式发行和回滚 | Release Owner | QA、Security、Platform Owners | Founder |

## 4. 跨模块变更流程

1. 提交 RFC/Issue，说明变更目标、非目标和用户影响。
2. 列出受影响模块、权威数据域、API/Event/DB/UI 和兼容性。
3. 各 Domain Owner 评审语义和数据所有权。
4. 涉及跨模块边界时更新 ADR。
5. 更新模块规格、契约、验收矩阵和 Feature Traceability。
6. 设计评审通过后才进入技术 Spike 或实现任务。
7. 完成后更新状态、证据和变更日志。

## 5. 冲突处理

- 两个模块对同一数据域都声称写入权时，必须先确定唯一权威 Owner。
- 模块需要其他模块数据时，使用明确 projection/command/event，不直接读对方私有表。
- 安全/隐私规则与便利性冲突时，先满足已批准的权限和数据边界，再调整 UX。
- 产品优先级与技术可行性冲突时，保留产品目标，明确技术待验证项，不擅自降低需求。
- 文档冲突时，按权威来源表解决，不复制内容制造第二事实来源。

## 6. 领域 Owner 的文档交付

每个模块 Owner 维护：模块说明、输入输出契约、状态机、数据字典、依赖、异常/降级、权限、验收用例和未决事项。Owner 对文档完整性负责，不意味着其可以单方面改变已确认产品决策。
