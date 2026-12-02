# Provider Processing Register

**状态：Proposed privacy governance artifact; must be populated from actual build/runtime configuration before public release.**  
关联：ADR-0011、ADR-0015、ADR-0024、ADR-0027；Data Inventory。

## 1. Purpose

The register is the canonical inventory of third-party recipients that may process user data. A provider appearing in code or a DSH profile does not automatically mean it is active or authorized. Runtime disclosure must reflect the selected endpoint, region and enabled capability.

## 2. Required provider record

| Field | Meaning |
|---|---|
| provider_id | Stable internal identifier |
| legal/provider_name | Contracting entity or service operator |
| service_category | LLM, Vision, ASR, TTS, media, notification, crash/analytics |
| endpoint_host | Actual network recipient; no secrets |
| region | Processing/storage region if known |
| data_categories | Exact categories sent: message, selected memory, image, audio, metadata, etc. |
| purpose | Specific operation and product purpose |
| retention_terms | Provider-declared retention and training terms; cite contract/source internally |
| subprocessors | Known subprocessor list/reference |
| user_control | Where user enables/disables and revokes |
| credential_owner | DSH or Core credential manager |
| active_state | configured, enabled, disabled, unavailable |
| policy_version | Current disclosure/permission version |
| last_reviewed | Date and reviewer |
| evidence_ref | Contract, official docs or legal review evidence |

## 3. Product rules

- Provider setup and data permission are separate. Configuring an API key does not authorize every data category.
- Model, Vision, ASR and TTS are separate processing purposes, including when they share a provider or endpoint. A grant may cover several purposes only when each purpose and data category is explicitly disclosed and included in its scope; a shared contract or API key alone does not combine grants.
- Before first sensitive transfer, disclose recipient, purpose, data category and available controls.
- Context assembly sends the minimum relevant excerpt; never send the entire memory store by default.
- A provider change invalidates prior recipient-specific authorization until re-evaluated.
- If region or retention terms are unknown, mark unknown; do not invent a privacy guarantee.
- Diagnostics, telemetry and crash reporting are separate providers and disabled unless explicitly approved.
- Local-only mode must be enforced by network routing/configuration, not just a UI label.

## 4. Provider change/revocation

Changing provider, endpoint, region, model route or enabled feature triggers:
1. Recompute data categories and recipients.
2. Compare with existing grants and disclosure version.
3. Require renewed user choice if purpose/recipient scope expands.
4. Stop queued requests for the old provider where possible.
5. Record the new policy version and affected operation IDs.
6. Keep prior provider history only as minimal audit metadata, not credentials or content.

## 5. Release evidence

For each release candidate, export a provider register generated from actual runtime configuration and compare it with observed network traffic using synthetic markers. Archive provider terms, endpoint/region, data categories, user controls, privacy policy wording and App Store declarations.

## 6. Initial provider inventory status

No provider names, endpoint regions, retention promises or training terms are hard-coded by this document. Populate entries only from actual selected DSH/Core configuration and current provider agreements. Unconfigured provider slots remain inactive.

## M2.2 本机 L1 预览

The M2.2 preview registers local_core as the sole observation recipient for local_capture. The synthetic loopback chat endpoint receives only the independent dialogue input. Provider processing, memory extraction, proactive use and local observation storage require separate future decisions. [M2.2 report](../implementation/m22-macos-perception.md)

## M2.3 Vision Provider 处理要求（Proposed）

Vision Provider 是独立 service_category / purpose，不因现有 LLM/DSH 配置或 API key 自动启用。每次屏幕图像发送前，必须登记并披露 provider_id、legal/provider_name、endpoint_host、region（未知则明确 unknown）、model/route version、data_categories（原图或裁剪图、用户问题、必要元数据）、purpose、retention_terms、training_terms、subprocessors 和 user_control。

provider_processing grant 必须绑定本次 capture_id 与具体 recipient/route。Provider、endpoint、region、model 或数据类别变化时，旧 grant 不再适用。当前没有已批准的 Vision Provider 或图像路由；不在本文件中预填供应商、地区或保留承诺。M2.3 技术 Spike 需验证当前 DSH SDK 的图像能力；未验证前使用独立 VisionAdapter 作为候选边界。

## AVA-A7 原生快捷聊天

| 项目 | 2026-11-26 登记 |
|---|---|
| 外部服务、endpoint、模型 | DeepSeek 官方 API，base URL `https://api.deepseek.com/anthropic`，实际请求 `POST /anthropic/v1/messages`，模型 `deepseek-flash`。[官方 Messages 接口说明](https://api-docs.deepseek.com/guides/anthropic_api/) |
| 日常回归接收方 | 本机 A7 fixture，在 127.0.0.1 的临时端口接收 `POST /v1/messages`，模型 `a7-text-fixture`。运行时记录实际端口。 |
| 接口与用途 | 锁定 DSH 0.2.2-rc.5 的 `deepseek-official` API-key Messages 路由，用于原生快捷聊天的流式文字回复。 |
| 发送范围 v1 | 当前输入、角色名称/描述/语言、同角色同会话同授权范围内近期已完成回合的用户与助手文字。每次请求还含固定文字指令和推理参数。 |
| 用户控制 | 本次授权限一个隔离合成角色的新会话，最多两次请求，每次最多 256 输出 tokens。离线核对后显式启用。修改文件使在运行的旧授权失效。停用步骤见下方操作说明。 |
| 凭据 | 本次试航使用本机环境引用 `AETHERIA_DIALOGUE_KEY`。锁定 DSH 通过其凭据服务解析，Core/桥接检查选定来源，客户端在出站前核对所用值。配置、UI 和共享证据仅含引用或状态。 |
| 地区、留存、训练、下游处理方 | 处理地区、适用的留存与训练条款、下游处理方均为 unknown。 |
| 实际路由记录 | `route-check` 离线输出候选；Core 按 operation 持久记录接纳时的路由。每次试运行按服务响应填写请求标识、用量和实测状态。 |

SDK 的 `initialize` 校验 provider/model 并接受 `maxTokens`。定制单模型目录关闭官方 listing 和后台刷新。存储文件、启动环境、项目及 DSH home 的 dotenv 依次参与上游凭据解析。A7 接纳启动环境来源。此登记保留 OD-006 / OD-031 总项的原有状态。[SDK](https://github.com/deepseek-ai/deepseek-harness/blob/9c2670d3bce5275e0d1610272958121af87787bb/packages/sdk/server/README.md) · [API-key 路由](https://github.com/deepseek-ai/deepseek-harness/blob/9c2670d3bce5275e0d1610272958121af87787bb/packages/llm/llm-deepseek-api-key/README.md) · [凭据来源](https://github.com/deepseek-ai/deepseek-harness/blob/9c2670d3bce5275e0d1610272958121af87787bb/packages/credentials/credentials-local/README.md) · [操作与验收](../quality/avatar-a7-live-dialogue-acceptance.md)

## AVA-A9 真实文字路由的角色记忆范围

| 项目 | 2026-11-27 登记 |
| --- | --- |
| 外部服务、endpoint、模型 | DeepSeek 官方 API，base URL `https://api.deepseek.com/anthropic`（实际请求 `POST /anthropic/v1/messages`），provider `deepseek-official`，model `deepseek-flash`。已完成获准的三次有限试航并恢复 `disabled`。 |
| 日常回归接收方 | 本机 A9 loopback fixture（`127.0.0.1` 临时端口 `POST /v1/messages`，模型 `a9-memory-fixture` / `a9-trial-rehearsal`），日常回归与 1800 秒常驻仅使用本机合成服务。 |
| 显式发送范围 | 在原 A7 三类数据基础上显式加入 `approved_character_memory`：当前角色与 Owner 主体范围内最多五条相关、已审核且当前有效的 `fact`/`summary` 最小正文（仅 `type` 与 `content`）。内部 `memory_id`、证据来源链、权限版本及 Persona/Relationship/Emotion 均留在本地，不进入出站正文。 |
| 接收方绑定与用户控制 | 新增 `approved_character_memory` 改变 `grant` 指纹；接收方同时绑定 `provider`、`model`、`mode`、`endpoint` 与 `grant`。接受记忆属于本机审核，外发由路由显式授权独立控制。本次正式授权限隔离虚构角色最多 3 次推理、每次最多 256 输出 tokens（实测 3 次均 HTTP 200 完成，结束后已停用）；在途纠正或本机停止使用立即撤回本地可见增量与终态提交，但不构成供应商侧副本删除承诺。 |
| 凭据 | 本次试航使用本机环境引用 `AETHERIA_DIALOGUE_KEY`，仅由子进程环境传入，配置、UI、日志和共享证据仅含引用或状态。 |
| 地区、留存、训练、下游处理方 | 处理地区、适用的留存与训练条款、下游处理方均为 unknown。客户端 witness 仅证明本机交给 `fetch` 的出站字节，与供应商 HTTP/SSE 响应分开记录。 |

此登记仅记录 AVA-A9 的显式范围、单次试航与本机技术控制，OD-006 与 OD-031 总项继续保持 Open。[A9 操作与验收](../quality/avatar-a9-live-memory-acceptance.md)

## AVA-A12 角色人格有限试航

2026-11-27 的显式授权为 A7 三类加 `approved_character_persona`。接收方为 DeepSeek 官方 API，HTTPS base 为 `https://api.deepseek.com/anthropic`，provider 为 `deepseek-official`，model 为 `deepseek-flash`。凭据引用 `AETHERIA_DIALOGUE_KEY`。限隔离虚构角色、三个新会话、最多三次调用、单次最多 256 输出 tokens。实际请求 3 次，单轮输出分别为 5、15、10 tokens，合计 391 输入、30 输出 tokens。三次均取得 HTTP 200 和 SSE 终态。结束后已停用，持久额度剩余 0/3，第四次提交在本机被阻断。A7 和 A9 的历史额度均已使用完毕。

本机 loopback 验收使用相同 DSH 传输路径。新增外发类别限八个已提交有效人格字段及其场景，每项只含 field、value、scene。证据、审核、候选、origin 及版本仅保存在本机。处理地区、适用留存和训练条款、下游处理方仍为 unknown。OD-006、OD-031 继续按原记录跟踪。[精确 grant、输入、验收及停用流程](../quality/avatar-a12-live-persona-acceptance.md)

## AVA-A22 主动生成的独立用途

主动陪伴使用 A14 当前启用的 Messages 接收方和 A17 凭据。每个获准机会最多一次 POST，发送固定指令和一个 JSON 数据对象，其中含 scheduled_check_in、角色名称、语言。独立勾选且文字路由允许的有效人格字段，以 field、value、scene 三项发送。成长来源按原 MemoryVersion 再核对。API 鉴权头由受控 DSH 执行链设置。

每次最多 128 输出 tokens，并取文字服务上限与 128 的较小值。按角色、资料域和接收方记录的主动总额度为 1–8 次。模型可选择静默。失败、撤销和 Unknown 保留已用次数。验收接收方均为本机 IPv4 loopback，新增真实 Provider 请求 0。既有 A7/A9/A12 授权及使用记录独立保存。OD-006 和 OD-031 保持开放。[验收记录](../quality/avatar-a22-proactive-generation-acceptance.md)

## AVA-A23 本机主动决策用途

local_capture 的本机接收方是 Core。proactive_use 按 Owner、资料安装标识、角色和会话权限版本单独授权，数据类别限 idle_state。Helper 读取距最近输入的间隔，向 Core 发出的观察只含粗粒度状态及租约校验所需元数据。只有已配置敏感排除且另有有效前台应用许可时，Helper 才在内部核对应用标识。Core 在内存中短暂保留观察，持久账本记录授权、既有调度事件及最小结算原因。

Provider 仍按 A22 的 scheduled_check_in 使用固定指令、角色名称、语言和核准的可选人格字段。空闲或恢复状态、应用身份、时间戳及观察标识不会进入请求。普通聊天、记忆和关系记录与本机感知分开。[验收证据](../quality/avatar-a23-contextual-companion-acceptance.md)

## AVA-A24 本机用途

关系和角色情绪评估使用版本化的本机明确陈述规则。审核、纠正、固定短句选择、表情选择及其展示回执均在当前资料中处理。角色关系与自身情绪有独立用途开关，默认关闭。A22 获准生成短句时沿用原请求字段。关系、角色情绪、活动、记忆与来源引用留在本机。A24 不启用 `--social-context`。

## AVA-A25 选段提取及文字聊天召回

| 用途 | 用户确认 | 实际发送 | 本机记录 |
| --- | --- | --- | --- |
| `memory_extraction` | 角色、Owner 资料域、A14 路由版本、接收地址、模型、A17 凭据目标/来源/代次、选段类别、累计额度。每次确认准确原文 | 固定提取指令和已选文本。DSH transport 核对模型、流式协议与输出上限，最多一次推理 POST | 请求键、attempt、来源摘要/选区、权限与上下文代次、结算、经校验的提议及引用 |
| 文字聊天中的版本用途 | A9 记忆类别和当前版本的独立确认回执同时有效 | 普通文字请求的记忆数组仅含获准条目的类型和内容 | Manifest 记录版本与证据，回合依据可回看来源 |

提取额度累计 1–8 次，每次输出至多 256 tokens，并采用路由允许的更低上限。失败、超时、取消、Unknown、停用及重启均保留已准入的用量。配置、预览、授权和查询回执只在本机执行。已发送的选段受实际接收方的数据处理条款约束。真实 Provider 保留期限、区域和训练条款仍待 OD-031 核实。此次验证仅使用隔离 loopback 接收方。

### AVA-A26 人格反思及派生字段

用户明示的角色行为属于 Owner 报告。建立观察及审核在本机完成。确认反思后，当前文字服务收到固定指令、一个字段、经核对的当前值、选定的 2–4 条观察和临时编号。路由展示实际地址、Provider、模型、凭据引用、累计次数和单次上限。保留条款、地域和分处理方沿用该实际接收方的登记。角色 ID、来源 ID、路径和完整历史留在 Core。

模型理由随 pending 候选保存在本机。Owner 接受后可单独允许该字段进入普通文字聊天，外发载荷限 field、value、scene。撤销影响之后的使用。已经到达服务方的请求遵循该服务方的处理条款。
