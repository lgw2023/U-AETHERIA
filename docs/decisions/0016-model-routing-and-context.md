# ADR-0016 模型路由、上下文编排与推理任务边界

**状态**　2026-12-05 已确认项目统一通过云端 API 运行 AI 模型推理，以减少设备内存和算力占用。DSH 承担聊天、Agent、插件和命令执行。其余路由与上下文编排细节为提议。依赖 ADR-0002、0004、0006、0009。

## 决策问题

日常对话、工具执行、记忆提取、人格反思、屏幕理解、ASR、TTS 和媒体生成有不同要求。若 Core 与 DSH 各自保存模型配置、凭据和历史，会产生路由分裂与上下文重复；若所有任务都强行走一个 Agent 回合，又会增加延迟和工具权限。

## 提议：DSH 是 Agent 执行权威，Core 是陪伴上下文与认知编排权威

| 工作 | 权威执行方 | 说明 |
|---|---|---|
| 用户与角色的 Agent 对话 | DSH | Core 准备获准上下文；DSH 负责模型流、工具和执行状态 |
| Agent 工具/命令 | DSH | 沿用 DSH 工具注册、审批、执行和回执 |
| 人格、记忆和关系状态 | Core | 模型只提出候选，Core 校验来源、版本、权限和幂等后提交 |
| 简单环境分类 | 本地规则/Perception | 不为每次窗口变化调用 LLM |
| 复杂屏幕理解 | 获准的视觉 Provider | 明确接收方、输入范围和留存策略 |
| 记忆提取与反思 | Core 编排的后台任务 | 具体经 DSH 还是专用 Provider，Spike 决定 |
| Embedding / 检索 | Memory Provider | 可无向量退化到关键词检索 |
| ASR / TTS | Voice Provider | 独立可取消；原声留存另行授权 |
| 图片/视频生成 | Media Provider | 用户显式触发或授权后执行 |

Core 是编排权威不表示 Core 可以绕过 DSH 执行命令或插件。Core 只拥有角色数据写入权、上下文选择权和产品策略权。

## 推理位置

产品中的文本生成、记忆提取、反思、图像理解、语音识别与合成、向量编码及生成式媒体，凡需模型推理，均调用为该用途配置的云端 API。已有设备端推理入口迁移到云端。缺少服务、授权或连接时报告该能力不可用，按下表降级。新增能力按各自阶段实现和验收。

Core 在本机保存 SQLite 记录并核对来源、版本、用途和接收方。关键词检索、确定性规则、采集、播放与 Live2D 渲染继续在设备上执行。

## 路由契约

每次推理任务形成 InferenceRequest，包含 task_id、task_type、purpose、correlation_id、provider/model 逻辑选择、输入数据引用及分类、角色/回合/授权版本、token/时延/费用预算，以及 streaming/cancel/retention 要求。

InferenceResult 包含实际 provider/model、请求 ID、耗时、用量（若可得）、结束原因、输出引用和错误类别。密钥不得进入请求或结果日志。

## 首版路由建议

| task_type | 路线 | 失败降级 |
|---|---|---|
| companion_turn | 陪伴 DSH profile 当前 Agent 模型 | 显示可重试错误，不静默切未经授权的模型 |
| agent_tool | DSH 工具执行链 | 以最终回执为准；未知结果不重试副作用 |
| memory_extract | 经批准的轻量模型任务 | 保留候选，不阻塞下一轮 |
| memory_reflect | 可选高能力模型任务 | 延后，不直接修改人格 |
| screen_understanding | 获准视觉 Provider | 丢弃过期截图，不转交未授权 Provider |
| embedding | 获准的云端向量编码 API | 本机关键词检索 |
| asr / tts | 用户选择的 Voice Provider | 保留文字通道，不重发已送达文字 |
| media_generation | 用户配置的 Provider | 失败保留意图，不自动重复扣费请求 |

上述是候选默认值，不是已确认的模型或服务商。供应商、端点、区域、数据保留政策和费用由用户配置。

## 上下文组装

Core 每轮按以下顺序组装：当前输入和目标；有效人格版本；关系摘要；短期情绪；近期对话；经过 scope/授权/有效状态过滤的记忆；获准且未过期的环境摘要；相关承诺、目标和已完成工具结果。

预算不足时，先裁掉过期观察、低相关推测和重复摘要；不得删除当前输入、工具安全上下文和权限约束。记忆排序参数由 ADR-0004 评测集确定，不在此固定权重。

DSH Session 保存 Agent 执行轨迹；Core 的角色历史和认知状态是陪伴产品权威来源。每轮通过 turn_id 与 DSH session/request 关联。开新会话不代表旧数据已删除，清理遵循 ADR-0011。

M0.1 以 Core 近期完整回合快照重新创建运行时，使用估算 token 上限、固定截断顺序和稳定内容 Hash。此实现为对话实验预算，正式 tokenizer、作用域及失效规则仍由 OD-006 评审。[M0.1 初验](../implementation/m01-conversation-history.md)

M0.2 在 V4-Flash 固定修订离线校准实际历史区块，Core 记录当前路由、估算版本和 Tokenizer 使用情况。预算方案按具体模型、Tokenizer 与消息模板版本划分系统、人格和角色、历史、当前输入、工具定义和输出预留。历史按完整回合裁剪，超额必需区块由调用方明确处理。候选预算数值、模型别名映射和生产计量仍待 OD-006 评审。[M0.2 校准](../implementation/m02-context-reconciliation.md#tokenizer-校准与待审预算)

M1.0 的角色回合使用按 Owner、Character 和 Conversation 建立的独立运行时快照。身份和经历引用采用既有估算上限，与角色资料、对话和本机权限版本关联。每个带角色的回合使用新 Session 是本机验证的隔离实现，复用运行时的方案需要重测上下文失效。正式模型路由、权限与预算沿现有评审推进。[M1.0 初验](../implementation/m10-identity-conversation.md)

M1.1 提供独立、只读的 Memory Projection，以角色、对话、主体和权限验证有效版本，附带证据引用。默认会话预算与注入区块延续此前实现，已有遗忘来源在下一份会话投影排除。[M1.1 投影证据](../implementation/m11-memory-pipeline.md)

M1.4 的显式本机预览复用 DSH `systemPrompt.context`。Core 先绑定用途、角色、Actor、对话和合成接收方，再按可替换的试验预算组合只读区块。Manifest 关联实际选中的证据和版本，派发与接收均按结构化失效原因复验。正式默认值继续由 OD-006 审议。[M1.4 验证](../implementation/m14-cognitive-integration.md)

## 更换模型、重试和故障

模型切换默认从下一回合生效。正在执行的回合记录实际模型；工具执行不因 UI 选择变化自动重启。重试遵循 ADR-0003 幂等规则。结果未知的工具操作先查询状态。DSH 不可用时可读已提交角色状态，但不得绕过 DSH 伪造 Agent 回复。

## 验证与重审

对话、工具、视觉、记忆提取、Embedding、ASR/TTS 分别做 Spike，记录请求进程、模型、输入数据、授权、延迟、费用和取消行为。测试模型切换、DSH 离线、Provider 超时和工具未知结果。若后台任务绕开 DSH，须证明独立凭据、日志和授权不会形成第二套失控体系。


## 实施规格映射

- [模型路由规范](../backend/model-routing.md)
- [DSH Adapter](../backend/dsh-adapter.md)
- [数据处理清单](../privacy/data-inventory.md)
