# Cognitive Context Assembly Contract

**Module:** MOD-03 · **状态：Proposed application-level contract**  
**关联：** ADR-0004、ADR-0016；Memory、Personality、Relationship、Emotion、Goal、Policy、DSH Adapter。

## 1. 目标

为每个 DSH 回合组装最小必要、可追溯、按权限裁剪的角色上下文。Context 是某一回合的只读快照，不是权威记忆库，也不是长期人格本身。

## 2. 上下文组成

| 区块 | 内容 | 来源 |
|---|---|---|
| System/Runtime Rules | 当前产品规则、工具策略、输出约束 | Core Policy / DSH profile |
| Character Identity | 稳定身份、称呼、语言和角色简介 | Identity Projection |
| Persona | 当前有效 PersonaVersion 的允许字段 | Personality Service |
| Recent Conversation | 当前对话窗口和本轮必要历史 | Conversation Service |
| Relevant Memory | 与本轮有关且授权、未过期、未遗忘的记忆 | Memory Retrieval |
| Relationship | 当前 Actor/scope 的必要关系摘要 | Relationship Service |
| Emotion/Behavior | 有效的短期状态和行为意图 | Emotion/Behavior Service |
| Goals/Commitments | 当前相关目标、双方约定和实际进度 | Goal Service |
| Boundaries/Permissions | 本轮可用能力、内容边界和同意状态 | Policy/Consent |
| Environment Context | 当前授权观察的最小摘要 | Perception Projection |

不是每个区块每轮都必须存在。没有相关信息时应省略，不生成虚构默认事实。Persona 的字段锁定是写入约束，不是可见性约束；锁定字段仍按当前授权、有效期和 scope 参与上下文组装。

## 3. 构建顺序

1. 建立 owner/character/conversation/actor/scope 和当前权限快照。
2. 获取 Identity、Persona、Boundary/Policy 版本。
3. 读取当前 Conversation 和本轮消息。
4. 在安全过滤后检索相关 Memory/Evidence。
5. 读取当前 Actor/scope 的 Relationship、Emotion、Goals/Commitments。
6. 读取允许的 Environment Context。
7. 按本轮 token/context budget 裁剪，保留关键边界和当前任务。
8. 生成 ContextManifest，记录实际注入区块、来源 ID、版本、权限版本和裁剪原因。
9. 将 Context Snapshot 交给 DSH Adapter；DSH 只使用本轮获准投影。

## 4. ContextManifest

建议字段：context_id、owner_id、character_id、conversation_id、turn_id、actor_id、scope_id、generated_at、expires_at、persona_version、memory_versions、relationship_version、emotion_version、goal_versions、permission_version、provider_recipient、included_refs、excluded_reasons、budget_profile、generation。

Manifest 不应包含明文密钥或无必要的原始敏感内容。日志默认只保留 ID、版本、长度和排除原因，不记录完整 Prompt。

M1.0 已验证 Core 按 Owner/Character/Conversation 生成每个文字回合的运行时快照，Identity 包含版本化资料和角色 Actor。近期回合与 Experience References 被同一作用域和预算选择，历史证据保留原始来源 ID。诊断元数据保存作用域、资料/对话/本机权限版本、Hash 和裁剪。在新 DSH Session 中沿用 `systemPrompt.context`，未分配的 M0 历史继续走独立投影。正式预算和完整权限快照分别沿 OD-006 与权限契约评审。[M1.0 初验](../implementation/m10-identity-conversation.md)

M1.1 的独立 Memory Projection 使用明确 Subject、有效权限版本和经审核的 Memory Version，附带证据引用。当前普通 DSH 对话保留原入参和预算。对已知遗忘来源，Core 在构建近期会话历史时过滤对应回合，并检查抑制水位以刷新待派发快照。[M1.1 实测](../implementation/m11-memory-pipeline.md)

## 5. 版本与失效

以下变化必须使相关 Context/Session 失效或在下一回合重建：
- PersonaVersion 更新；
- Memory correction/forget/delete；
- 已注入的 Relationship Candidate 被用户纠正；
- Permission/Consent revoke 或 scope 变化；
- Character archive/delete；
- 当前 Actor 或 scope 变化；
- Provider recipient 变化；
- 角色切换或 Host instance 变化。

正在生成的旧回合如何处理，按 Turn Cancel/Unknown 规则对账；不得把新版本静默拼入已开始的旧 Prompt。涉及撤权/遗忘时，应立即停止继续使用旧上下文并使迟到输出失效。

## 6. 上下文优先级

安全边界、当前用户明确指令、当前回合事实、有效 Persona、相关记忆、关系/目标摘要和环境上下文之间的优先级需在 ADR-0016/Context Policy 中进一步批准。本规格只规定硬约束：安全/权限/同意不可被低优先级信息覆盖；用户明确纠正优先于模型推断；过期或遗忘信息不得进入上下文。

## 7. 验收

每轮可审计注入内容来源；跨角色/Actor/scope 不泄漏；撤权/遗忘后旧 Context 失效；Provider 变更触发重新披露和构建；预算裁剪保留关键边界；Renderer 不接收完整认知上下文；DSH session 不作为权威记忆。

## M1.2 本机 Persona Projection

Core 为有角色的回合记录人格版本。显式 `--persona-context` 把当前获准角色字段加到原有 DSH Context 文档并计入同一预算，快照只在诊断中记录版本和 Hash。两个会话可读同一角色人格，历史和运行时作用域各自保持隔离。派发前检查版本，开始生成后用起始快照重查记忆有效性和权限。证据失效时，本机丢弃相关迟到答复，后续重建不再投影已失效快照下的助手输出。原权威历史保留。仍在生成且只发生普通人格版本变更时，原回合保留起始快照，下一回合读取新版本。[真实 DSH 实测](../implementation/m12-personality-growth.md#macos-真实-dsh)

## M1.3 关系与情绪试验投影

私有读接口分别返回角色、主体、作用域、版本、证据、可用性和权限代次。显式 `--social-context` 将角色私有 Owner 关系与角色自身有效情绪的最小标签放入现有估算预算。派发前重算可用内容；已经开始的回合按起始授权核对失效，不因自然衰减重跑。外部主体与单对话关系由本机 API 显式查询。正式组合与预算优先级留待 OD-006。[试验范围](../implementation/m13-relationship-emotion.md#证据与运行时)

关系纠正以已经提交的版本事件为依据。相同 Owner、Character、Subject Actor、Scope 和 Dimension 下，纠正前已接受的候选引用即失效。普通接受更新保留在途快照，更新后的状态随下一回合投影。纠正保留旧事件、候选和审核记录，历史审计仍按证据权限读取。

Core 在消费实时帧、返回可见增量及接纳旧 DSH Session 的终态证据时复验起始快照。命中纠正失效的进行中回合或待恢复终态收敛为 `failed`，移出本机事件缓冲的旧增量并丢弃旧 DSH 助手回复。新 Context 用纠正后的投影，已提交历史保持可审计。[纠正回归](../implementation/m13-relationship-emotion.md#关系纠正与迟到回复)

## M1.4 Cognitive Context Orchestrator

显式 `--cognitive-context-preview` 为配置的合成 loopback DSH 路由绑定角色、当前对话、Actor、Owner Subject、权限代次、接收方和用途。Identity 与 Policy 必需，其余只读投影按完整单元预算和版本分配。当前输入由独立运行时消息承载。Memory 先过滤权限、角色和主体，再以输入的有限关键词匹配已审核 Fact/Summary。

Manifest 记录实际选中的来源和版本、区块裁剪、预算和语义 Hash。派发、在途事件、终态及冷对账共享有原因和来源的复验。硬失效阻断迟到输出，普通版本或时间变化触发下一次派发重建。私有预览根据现有授权运行，生产优先级、Consent 流程和接收方披露仍按对应契约评审。[M1.4 验证](../implementation/m14-cognitive-integration.md)

## AVA-A12 真实文字路由局部策略

`live_persona_v1` 在路由包含 `approved_character_persona` 时生效。预算采用 8192 ASCII JSON 字节估算，含 512 字节包装预留。必需最小身份优先，依次容纳描述、人格、已获准的相关 Memory、至多 16 个同角色同会话同 grant 的近期问答。按完整字段、记忆或问答裁剪。人格固定顺序为 values、core_trait、self_definition、boundaries、interest、habit、expression_style、interaction_preference。空块省略。出站单元只含 `field`、`value`、`scene`，工具清单为空。

Core 将人格版本、字段 origin、确切 MemoryVersion 与来源、摘要、slot、排除与预算裁剪原因保存在回合 Manifest。Memory 块使用 Owner 主体，派生人格使用 Character 主体和人工接受的不可变 origin。Persona-only 只在本机复验来源。锁和暂停控制写入。普通更新影响下次派发。来源资格丧失时撤回受影响的增量、前缀和迟到答复，后续投影过滤受影响的历史助手回复。已派发回合及 Unknown 冷对账沿原操作查找历史绑定。预览和 A9 沿用原策略与编排版本。[专项验收](../quality/avatar-a12-live-persona-acceptance.md)
