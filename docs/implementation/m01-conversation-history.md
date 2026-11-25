# D7 M0.1 对话历史与上下文重建

M0.1 从 PR #23 的合并提交 `fefb299` 开始。单个本地业务会话的权威历史保存在 Mac Core。Host、Core 和 DSH 继续分进程运行。上下文属于近期对话窗口，长期记忆、人格成长、UI、Live2D 和 iPhone 仍按各自阶段推进。[复现命令](../../m0/README.md)

## 权威记录与升级

| 记录 | 持久化和身份 |
| --- | --- |
| 用户消息 | 接收 operation 时同步写入队列和历史，保留完整输入。取得 DSH 局部身份后补充 session、message ID 和可用的原生事件序号。 |
| 助手消息 | 从成功回合的 DSH 完整消息取得文本，按原顺序和 message ID 记录，与回合终态同事务提交。流式片段仅用于展示。 |
| 工具调用 | 每个 `(operation, tool_call_id)` 独立建账，保存所归属回合、工具名称、原调用和副作用类别。当前每回合最多 8 次受控合成调用。 |
| 工具结果 | 持久 DSH 回执用原 session、message、turn、call ID 和 event sequence 对账。执行结果失败的证据仍可记录，副作用继续保持 Unknown，直到有可靠证据。 |
| 回合终态 | 保留 Completed、Cancelled、Failed 和 Unknown。先标记 Unknown、随后查到原终态时，保留两条状态事实。工具回执单独结算。 |
| 历史顺序 | Core 以 SQLite `conversation_history.seq` 提供稳定提交顺序，`(operation, entry_key)` 去重。重建时按该回合用户消息的序号排列完整回合。 |

启动时原地执行 SQLite v1 → v2。[001.sql](../../aetheria_m0/migrations/001.sql) 固化 M0 基线，[002.sql](../../aetheria_m0/migrations/002.sql) 在一个事务内扩展工具键并回填历史，通过外键检查后切换 `user_version`。v1 队列、operation、turn、tool ID、已保存回复和已知证据均保留。v1 的助手文本是合并记录，标注 `m0_backfill` 并保留全文，缺失的原生消息 ID 或事件时序留空。回填顺序以旧 operation 顺序及确定的类型顺序为准。v2 升级失败时回滚本次事务。需要退回 v1 程序时使用升级前备份，旧程序会拒绝打开 v2。

## 新 Session 的重建合同

Core 先冷读旧 DSH 日志核对终态和持久工具证据，再初始化新运行 Session 的历史快照。私有 `seedHistory` 在首个 SDK `session/prompt` 前调用一次，桥接通过上游 `systemPrompt.context` 把它作为角色标注的历史数据交给当前 Agent。历史没有进入 SDK 输入队列。旧 Session 没有调用 `session/resume`，工具历史没有转成可执行的模型工具块。即使 Provider 在无关新回合再次请求某个旧 tool call ID，Core 也只许可当前合成输入明确指定的调用。 [DSH 上游扩展点](https://github.com/deepseek-ai/deepseek-harness/blob/2e39e70496aa02986ca6a820c5d497e816b69d7e/packages/core/system-prompt/README.md)

| 原回合状态 | 模型收到的历史投影 |
| --- | --- |
| Completed | 原用户消息、已提交完整助手回复，以及已有工具执行状态。 |
| Cancelled / Failed | 原用户消息、终态和已有工具执行状态。 |
| Unknown | 未决状态和已有工具状态。未决请求的原文保留在 Core。 |
| 工具成功 / 回合 Unknown | 独立的工具成功事实。回合仍以 Unknown 投影。 |
| 工具副作用未知 | 工具状态为 Unknown，省略参数和原回执正文。 |

版本 1 最多取最近 16 个完整回合，历史部分预算为 8,192 个**估算 token**。Core 对转义后的 ASCII JSON 每字节估算 1 token，预留 512 给元数据和上下文包裹。按用户消息序号从新到旧选取连续后缀，遇到超过预算的回合即停止，发送时恢复正序。该估算独立于 Provider tokenizer，且只算此次重建增加的历史。裁剪只改变投影，完整历史继续保留。每次重建持久记录版本、全历史截止序号、首末选中序号、纳入和裁剪回合数、估算用量与规范 JSON 的 SHA-256，`status` 可查询当前快照元数据。

## 验证与性能

macOS 26.5.1（25F80）、Apple Silicon arm64、Python 3.12.13、SQLite 3.53.2、Node.js 26.3.0、固定 DSH `0.2.2-rc.5`。使用独立数据目录和合成 Messages Provider。真实进程间验证模型请求里收到正确角色的历史，Provider 从该历史返回两条早期回复标记。该结果验证数据链路。 [脱敏 macOS 记录](../../m0/evidence/m01-context-macos.json)

- 强杀 DSH、Core 和 Host 后，重新创建的真实 DSH Session 都能引用两个早期标记。取消、失败及 Unknown 投影保留真实状态。Core 用户历史序号正序且唯一，同一历史连续三次重建 Hash 一致。
- 真实应用从带数据的 v1 文件启动，保留文件、旧调用身份和持久证据，继续派发旧队列，并把旧回复交给新 Session。
- 同一 operation 的两个受控工具调用各自取得持久回执。随后在无关回合请求旧调用，Core 拒绝许可。分别在副作用已发生且回执缺失、回执已持久且回合未结算时强杀 DSH，工具状态分别为 Unknown 和成功，原回合均为 Unknown，重复提交未新增副作用。

基准使用实际 v2 Schema，以 50,000 个完整合成回合生成 150,000 条权威历史记录，在同一数据库内各测 7 次。全量查询包括读取有序历史并转换为 Python 记录；有界查询包括统计、投影、哈希和序列化，输出 12 个回合、7,689 字节，明确记录裁剪 49,988 个回合。全量读取的中位数为 256.950 ms，有界构建和序列化的中位数为 3.360 ms。最大值和 DB 大小见[性能数据](../../m0/evidence/m01-history-benchmark.json)。测试表明保留全量历史与有界构建可以同时实现，结果不含冷启动 I/O、真实 Provider 网络耗时或长旧 DSH 日志的对账耗时。

本地 contracts 检查 继续运行 M0/Spike 合成测试，并覆盖 v1 升级、事务失败回滚、投影、预算和 Hash。真实 DSH macOS 命令独立运行。[复现命令](../../m0/README.md)

## 后续边界

下一轮可将预算估算接到 Provider tokenizer，并测量长会话下历史查询及旧 DSH 日志对账的上限。扩大工具集合前应逐工具定义权限、结果可信度和副作用证据。历史浏览、主动清空边界和数据删除继续按现有产品契约评审。[OD-006](open-decisions.md#od-006) · [OD-032](open-decisions.md#od-032)
