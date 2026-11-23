# M1.4 Cognitive Context Orchestrator

M1.4 从合并 PR #29 的 `6b98155` 起步。Core 的只读编排层面向固定 DSH 0.2.2-rc.5 与本机合成 Provider。仅在有角色的回合与显式 `--cognitive-context-preview` 下启用。独立 Persona/Social 回归保留，正常 DSH 继续使用原历史路径。预览的路由范围限于配置的 IPv4 loopback 合成接收方。

## 组合与归属

| 区块 | 纳入条件与来源 |
| --- | --- |
| Policy、Identity | 现行 Owner、Character、Conversation、角色 Actor、Owner Subject、权限代次及角色资料版本。接收方绑定 provider/model/loopback port。硬门禁保留在 Core。Consent 与工具没有额外授权。 |
| Conversation | 当前对话的近期完整状态单元，附带稳定 Turn ID、序号和 Experience 引用。Completed、Cancelled、Failed、Unknown 各自保留。已纠正或忘却的直接引用来源不再重投影，SQLite 权威原文仍可审计。 |
| Memory | 用当前输入前 160 字符构建最多 16 个关键词，先按 Owner、Character、Subject、角色私有范围、权限及有效证据过滤，再查最多五条已审核的 Fact/Summary。无可用关键词时跳过。 |
| Persona | 当前 PersonaVersion 的有效字段，按字段记录起源版本和证据。 |
| Relationship | 当前角色与 Owner 的角色私有关系，按维度记录候选、版本、有效期和证据。 |
| Emotion | 已审核、有效的角色自身状态。窗口与策略另行显式启用，未知或过期省略。 |

Memory 的检索词生成可替换。闭集中文双字与英文词匹配用于验证门禁和相关性入口，短词召回和噪声测试仍需更大语料。M1.4 的授权范围只覆盖 Owner 主体。Goal、Environment、Proactive 留待各自阶段，GOAL-001 沿用 P1。

## Manifest、预算与存储

Core 在现有 v6 `context_builds.metadata` 保存 `cognitive_manifest`，通过 `conversation_contexts` 和回合绑定。Manifest 包含权限、接收方、区块与版本、稳定来源 ID、纳入和排除原因、截止位置、裁剪数和估算值。Memory 的精确版本可展开查询完整证据链，逐条记录的证据引用有界。Manifest 只存溯源和诊断字段。Context Hash 对规范化载荷、所选来源、预算配置和编排器版本计算，生成时间和 DSH Session ID 均在 Hash 输入之外。SQLite v6 可直接读取，复用现有编号迁移及失败回滚测试。

必需策略和身份字段优先保留。当前输入仍走独立 `session/prompt`。预览基线以 8,192 ASCII JSON 字节估算，内含 512 字节包装预留，最多 16 个近期回合。身份介绍、历史回合、MemoryItem、Persona 字段、关系维度和情绪各按完整单元纳入。历史按预算保留最近连续的可用单元，超出部分保留 SQLite 原文。必需区块本身超限返回 `context_budget_exceeded`。两个可复现实验配置由测试比较，紧预算可调换区块优先级并降低上限。运行时 Tokenizer 字段仍为空，离线校准沿用 M0.2。[固定词表校准](m02-context-reconciliation.md#tokenizer-校准与待审预算)

19 个合成回合的固定预算夹具得到以下结果。两种配置都保留 Policy、Identity、Memory 和 Persona，测试确认 57 条权威历史记录保持完整，重新构建的 Hash 分别一致。

| 试验配置 | 字节上限 / 回合上限 | 估算字节 | 纳入 / 裁剪回合 |
| --- | --- | ---: | ---: |
| 基线 | 8,192 / 16 | 7,840 | 2 / 17 |
| 紧预算 | 2,200 / 4 | 1,695 | 0 / 19 |

## 失效与恢复

统一检查返回领域、原因、来源引用和是否需拒绝在途结果。派发检查还处理普通资料、Persona、Relationship 版本变化及情绪自然过期。对已经开始的生成，普通更新和自然过期保留起始快照。权限及接收方变化、归档、被纠正的同范围关系维度、记忆遗忘和证据失效会阻断迟到输出，Core 移除可见增量并拒绝提交完整旧助手回复。冷对账验证旧日志映射后复查同一份 Manifest。权威工具回执仍单独按持久证据处理。

跨回合验证以已记录的来源及其直接依赖为边界。多轮自然语言转述、Provider 端副本清理和物理删除仍需 OD-027 决策。合成预览只授予对话及本机认知试验用途，Consent 的产品授予与撤销流程、生产接收方披露策略均由各自契约决定。

## 回归与复现

在仓库根目录执行以下命令。Linux Contracts 使用合成夹具。macOS 入口启动三个真实进程并使用隔离数据库和合成 Messages Provider。

```sh
python3.12 -B -m unittest m0.tests.test_cognitive -v
python3.12 -B -m unittest discover -s m0/tests -v
npm ci --ignore-scripts --prefix m0/runtime
python3.12 -B -m m0.tests.cognitive_integration \
  --node "$(command -v node)" \
  --dsh m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js
```

合成中文数据覆盖已审核事实、待审候选、Reflection、External Actor、角色自身摘要、无关键词及转义边界。[中文夹具](../../m0/tests/cognitive_zh_cases.json)

- **macOS 真实 DSH** 在 macOS 26.5.1 arm64、Python 3.12.13、Node 26.3.0 与 DSH 0.2.2-rc.5 验证强杀 DSH、Core、Host 后的角色与对话重建。暂停 Provider 后的关系纠正和记忆遗忘从事件查询移除增量，旧助手回复未提交。冷对账先从 DSH 读到已持久化的旧 `completed` 回复，Core 重启后将原回合从 `unknown` 收敛为 `failed`。旧请求未重放。普通模式、无情绪策略及 M0～M1.3 原入口均通过。[脱敏实测](../../m0/evidence/m14-cognitive-macos.json)
- **Linux Contracts** 分开运行协议和数据库契约、合成 Core、Node 对账、既有迁移与失败回滚、M1.4 组合及预算回归。

## M2 工程门槛

M2 可复用同一个回合身份、Manifest 来源和失效入口来验证桌面表现的只读状态适配。感知授权、屏幕与音频来源，以及从观察到披露的权限路径须走 M2 单独验证。OD-001～006 与 OD-027 保持开放。
