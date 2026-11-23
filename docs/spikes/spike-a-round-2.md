# Spike A 第二轮验证报告

2026-11-22 · D6 · **三项真实运行时原型验收通过**。在同一个受控 macOS 环境验证了实时文本、定向回合取消、工具执行证据对账。首轮标准 SDK 的接口缺口通过实验桥接覆盖，生产接入仍需评审。 [首轮报告](spike-a-results.md) · [复现命令](../../spikes/dsh-runtime/README.md) · [脱敏运行记录](evidence/spike-a-round-2.json)

## 环境与拓扑

- macOS 26.5.1（25F80）、Apple Silicon arm64、Python 3.12.13、Node.js 26.3.0。U-AETHERIA 验证从 PR #22 的修正提交 `e48a5c8cde29f300ca7e54bb0f0050f76362bab4` 继续。[修正提交](https://github.com/lgw2023/U-AETHERIA/commit/e48a5c8cde29f300ca7e54bb0f0050f76362bab4)
- 真实运行 npm `@deepseek-ai/dsh@0.2.2-rc.5`，上游发布提交 `9c2670d3bce5275e0d1610272958121af87787bb`。在标准 `sdk` profile 加载本仓库的 Cordis 插件。Provider 是 loopback 上可暂停的 Messages SSE 夹具。沿用独立 HOME、DSH_HOME、工作目录、只读默认预设和合成凭据。探针关闭 Bash 和插件管理工具，仅发出固定的测试工具调用。 [DSH 发布](https://github.com/deepseek-ai/deepseek-harness/releases/tag/dsh-v0.2.2-rc.5)
- Python Core Adapter 直接启停自有 DSH。Core SQLite 持有排队记录、业务 operation、运行身份映射及完整消息，DSH 持有物理执行日志。本轮真实链路从 Core 到 DSH，Host→Core 私有 stdio 候选沿用首轮夹具证据。 [Core Adapter](../../spikes/dsh-runtime/bridge/adapter.py) · [运行时插件](../../spikes/dsh-runtime/bridge/runtime.mjs)

## 实时文本

Provider 发出第一块 SSE 后等待 Core 收到首个增量，再额外保留 50 ms 挂起窗口以便按毫秒核对时钟。探针记录 Provider 首块时间、DSH 的 `agent/assistant-stream` 帧时间、插件调用写入的时间和 Core 接收时间。它在 Provider 结束前检查完整消息表仍为空，收到真实终态后检查独立保存的完整文本。

| 观测点 | 记录字段 |
| --- | --- |
| Provider 首块 | `provider_first_ms`，计时零点 |
| DSH 实时帧 | `runtime_frame_ms` |
| 桥接写入 | `bridge_write_ms` |
| Core 接收增量 | `core_receive_ms` |
| Provider 发送结束帧 | `provider_end_ms` |
| Core 收到并提交完成消息 | `core_complete_ms` |

探针断言时间顺序以及 `core_receive_ms < provider_end_ms`。原始采样见脱敏 JSON。临时增量按 attempt 和 revision 消费，完整消息从 DSH 的 `assistant/message` 取得，等到对应 `turn/end` 和持久化屏障后由 Core 提交。这组时间含人工挂起，不能用来估计产品时延。

## 回合取消和排队

Core 先持久化 operation，再用标准 `session/prompt` 拿到 DSH message ID。插件以实际 `turn/start` 和用户消息确定消息所属 turn，以实时流的 start 帧关联 attempt。取消匹配 session、message、turn、当前 attempt 和正在运行的 agent，再调用 `agent.cancel({ kind: 'user' }, { keepInbox: true })`。进程身份跟随这次启动的私有管道。

- 取消应答只表示已受理。Core 等待 DSH 的 `turn/end` 返回 `aborted:user` 才提交 `cancelled`，取消中的增量不再投递，取消回合的片段不写入完整消息表。在工具进入执行函数后、写出合成副作用前打断，也收到相同终态，副作用为零。
- 原型每个 session 只向 DSH 投递一个未结算的普通输入。后续输入留在 Core 的持久队列，只有上一回合结算且驱动显式推进时才按顺序投递。重启后先恢复原 DSH session，未派发项保留，已派发但无终态的项进入 Unknown。
- 实测逐项篡改 session、message、turn 和 attempt 均被桥接拒绝。下一条输入进入同一 DSH session 的新 turn 后，分别重发旧取消给 Core 和桥接，均被拒绝，后一回合正常完成。

## 持久工具对账

探针的工具只向临时文件追加一条合成记录。真实 DSH 流程生成 `tool/call` 和 `tool/result`。Core 绑定原 operation、session、用户 message、turn 和 tool call ID。恢复请求调用 DSH 自己的 `sessionPersistence.open(sessionId, 'read')`，匹配原消息所属 turn 中的 tool call 与后续成功结果，并返回该结果的持久 event sequence。运行时的会话修复可能生成中断结果，查询只接受真实匹配的成功回执。

| 自有 DSH 被 SIGKILL 的位置 | 强杀时副作用数量 | 重启后工具执行 / 原回合 | 重复提交原 ID 的变化 |
| --- | ---: | --- | --- |
| 工具执行函数内，副作用前 | 0 | 工具 Unknown，原回合 Unknown。日志没有成功回执 | 0 |
| 合成副作用写入并 fsync 后，工具返回前 | 1 | 工具 Unknown，原回合 Unknown。日志没有成功回执 | 0 |
| DSH 持久化屏障已返回、桥接交付可信回执前 | 1 | 工具执行结果恢复成功，原回合仍为 Unknown。证据为原结果的 event sequence | 0 |

恢复路径只读旧执行证据。测试用独立副作用文件计数作为断言，Core 不读取该文件来推断结果。证据不足时，即使测试装置知道副作用是 0 或 1，Core 也保留 Unknown。第一、二处的 Unknown 在标准会话 resume 修复前后保持一致。三处均验证重发同一 operation、查询和 resume 不会再次请求 Provider。第三处的标准 SDK stdout 可能出现未经过持久化屏障的原始 `session.event`，Core 由桥接的可信回执确认工具结果。

## 原型新增协议

标准 SDK 的 stdio JSON-RPC 继续处理 `initialize`、`session/prompt`、`session/resume`、`session/wait` 和 `shutdown`。实验 `v1` 是 Core 父进程继承给 DSH 插件的独立 socketpair，使用按行 JSON 和整数请求 ID。只绑定启动时指定的一个测试 session。 [上游标准 SDK 协议](https://github.com/deepseek-ai/deepseek-harness/blob/9c2670d3bce5275e0d1610272958121af87787bb/packages/sdk/protocol/README.md)

| 桥接消息 | 内容与权限边界 |
| --- | --- |
| `ready`、`turn`、`attempt`、`delta` | 版本、绑定的 session/message/turn/attempt、流序号与时间。增量是临时显示数据。 |
| `cancelTurn`、`terminal` | 请求带目标身份；应答仅为 accepted。终态来自持久的 DSH turn；完成时包含已提交的助理消息。 |
| `tool_call`、`receipt`、`toolReceipt` | 提供精确执行身份和持久证据。只暴露合成工具的结果状态与 event sequence。Core 自己把它映射到 operation。 |
| `configureFault`、`checkpoint` | 验证专用。故障门槛通过此通道触发和记录，进程由父进程发 SIGKILL。 |

## M0 启动建议

建议在批准后启动 M0 的窄骨架，先落定 macOS Host supervisor、Mac Core 的 operation/turn 状态和单写入边界、可替换 DSH Adapter、固定版本 profile、合成 Provider 集成测试与诊断接口。Host→Core 保留私有 stdio 候选。把本轮三条真实断言作为任何替代适配方案的回归门槛。

M0 期间确认上游是否能维护实时流、精确取消和可信工具回执的稳定接入面。当前插件依赖固定版本的内部事件与持久日志语义，socketpair 只验证了私有进程原型。仍需验证慢消费与背压、长期日志查询、运行身份与生命周期，以及真实工具的回执和权限。签名发行、完整 UI、Live2D 和 iPhone 配对按各自阶段推进。生产协议冻结仍由相关 ADR/OD 评审。 [OD-024](../implementation/open-decisions.md#od-024) · [OD-032](../implementation/open-decisions.md#od-032)
