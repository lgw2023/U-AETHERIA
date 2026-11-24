# Data Inventory and Processing Map

## Product defaults

- Companion Core runs locally on the Mac Host.
- iPhone connects to the paired Mac; no mandatory account or cloud Core in the first release.
- No default analytics or telemetry upload is specified.
- User-initiated diagnostics require preview and confirmation.
- API credentials are stored in OS credential stores, not role exports.
- Screenshots, recordings, private memories and conversation contents are not included in routine logs.

## Data categories

| Data | Primary location | Processing purpose | Default external transfer |
|---|---|---|---|
| Character identity/persona | Mac SQLite | Character continuity | Selected persona/context fields only for an authorized model/DSH route; no independent full-profile transfer |
| Conversation/messages | Mac SQLite | Dialogue history and context | Only content required by selected model provider/DSH route |
| Memory/evidence | Mac SQLite | Recall and growth | Only selected context required for an authorized inference |
| Relationship/emotion/goals | Mac SQLite | Character state and behavior | No independent transfer; selected context may enter an authorized model request |
| Window/app metadata | Mac local event store | Contextual awareness | No by default |
| Screenshot | Mac temporary/local store per permission | User-authorized visual understanding | Only to the selected authorized vision provider |
| Voice input/audio | Device/Provider temporary path | ASR and playback | Depends on selected ASR/TTS provider and explicit settings |
| iPhone cache | iPhone local store | Offline browsing and drafts | Mac only when paired and connected |
| Pairing credentials | Keychain | Device authentication | Never exported in role backup |
| Diagnostics | Local export | Troubleshooting | Only after user explicitly shares it |

## Provider disclosure

Every model, vision, ASR, TTS or media provider must have a registry entry with provider name, endpoint, region (if known), data categories sent, retention information, and user authorization state. The UI should disclose the selected recipient before sensitive content is sent.

## Retention and deletion

Retention periods for conversation originals, screenshots, audio, diagnostic logs and iPhone cache are still product decisions. Do not invent a fixed retention promise before implementation. Forgetting and deletion must propagate within the selected scope to dependent summaries, embeddings, caches and queued payloads as defined by ADR-0011. Permission revocation stops the affected purpose and invalidates work relying on that grant; it does not itself mean all independently authorized historical records are deleted. Retained records still require a valid grant before any later use.

## Public release gate

Before release, compare this inventory to actual network requests, SDK behavior, App Store privacy declarations and the public privacy policy. Any newly introduced analytics, crash reporting or cloud service requires an updated inventory and ADR review.


## Provider Processing Register

具体外部接收方、端点、区域、数据类别、用途、保留条款和用户控制应维护在 [Provider Processing Register](provider-processing-register.md)。当前没有经本文件确认的具体 Provider 名单或保留承诺；发布前必须从实际运行配置和网络流量生成并核对。

## M2.2 本机 L1 预览

本机 SQLite 保存类别级授权与回执、有效期、用户维护的应用排除项及指定窗口允许项。应用名、空闲桶、窗口边界和可选标题仅驻留在有界内存，按 TTL、撤权及生命周期清除。公开诊断只含数值和状态。 [M2.2 工程记录](../implementation/m22-macos-perception.md)

## M2.3 Screen Understanding 数据分类（Proposed）

| Data | 处理位置 | 默认持久化 | 默认外发 |
|---|---|---|---|
| 单帧原始图像 | Host 管理的易失性 artifact | 否 | 否；需本次 provider_processing grant |
| 本机裁剪/缩放结果 | 易失性处理 | 否 | 否；发送前再次确认 |
| Vision 请求文本 | 当前 Conversation / VisionAdapter | 沿用对话规则 | 仅发给明确选择的 Provider |
| Vision 响应摘要 | Core 当前 turn | 按对话历史规则 | 不再转发给其他 Provider |
| Memory Candidate | Memory pipeline | 不自动创建 | 不自动外发 |
| 原图长期保存 | 尚未实现 | 默认关闭 | 不适用 |

原始图像不得进入 SQLite、Event Bus、普通日志、崩溃转储、诊断包或备份。若未来实现原图保存，必须单独定义加密、保留期限、删除水位、备份恢复和 UI 回执（OD-027）。实际 Vision Provider、endpoint、region、训练/保留条款必须从运行配置和服务协议核实（OD-031）；未知字段不得猜测。
