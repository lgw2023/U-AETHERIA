# M0.2 上下文预算与运行时对账实测

从已合并 M0.1 的 `main` `023cc861` 开始。Mac Core 持有业务历史和副作用账本。DSH 重启后仍创建新 Session，从 Core 投影近期历史。旧 Session 只提供持久证据。

## 按 Session 冷读

本次验证锁定 `@deepseek-ai/dsh`、`dsh-session-persistence-jsonl` 和 `dsh-token-meter` `0.2.2-rc.5`。`SessionPersistence` 提供 `stat`、只读 `open` 和分页 `read(offset, length)`，无按用户消息、原生回合或 tool call ID 查询的接口。JSONL+Zstd 后端先从已验证的日志得到事件数组再切片，按日志身份和修订号最多缓存两个已解码的冷日志。重复逻辑读可能命中缓存。应用层分页用于限制 IPC 帧大小。[持久接口源码文档](https://github.com/deepseek-ai/deepseek-harness/blob/2e39e70496aa02986ca6a820c5d497e816b69d7e/packages/session/session-persistence/README.md) · [JSONL 后端源码文档](https://github.com/deepseek-ai/deepseek-harness/blob/2e39e70496aa02986ca6a820c5d497e816b69d7e/packages/session/session-persistence-jsonl/README.md)

Core 一次列出有原生消息身份的 Unknown 回合和待查回执，按原 Session 组织。专用桥接用一次只读 `open` 和 `read` 构建用户消息、原生回合、工具调用和工具回执的关联索引，再关闭 DSH 日志句柄。每轮仅持有一个桥接索引。证据以最多 24 个 operation 的响应页交付，页上限 128 KiB。页满时将余项留到下一页，单条超限时仅保留该项现有状态。结束后释放索引。这个流程由 Core Adapter 调用专用桥接，标准 SDK 继续承载实时提交。[Adapter 契约](../backend/dsh-adapter.md)

索引依据原生回合区间、普通用户消息来源、回合编号、调用名与 call ID、工具结果来源和事件顺序。Core 核对回传消息身份和已知回合号，使用既有写入规则。收到匹配的持久成功回执可独立恢复工具成功。失败回执记录为执行结果失败，副作用仍为 Unknown。缺失、歧义、回合被中断或出现 DSH 的合成修复结果时，相关未知状态保留。冷读入口没有工具许可或 `session/resume` 路径。相同证据重查后的写入保持幂等。

## DSH 日志性能

macOS 26.5.1 arm64、Node 26.3.0。每组用真实锁定版 Session Persistence 写入三个独立 V4 日志，分别填充 1,000、10,000 或 50,000 条合成事件。每个目标回合含两次工具调用，语料包含持久成功、失败、无回执、`interrupted` 与未闭合回合。每种规模按 4、32 和最多 128 个目标回合每 Session 比较旧路径逐项查询、新路径单次读和索引。每种模式在独立 Node 进程中各跑三次，交替次序，表中展示总耗时中位的那次运行。

| 事件每 Session | 对账回合每 Session | 逻辑读 逐项→批量 | 总耗时 ms 逐项→批量 | 批量建索引 ms | 进程峰值 RSS MiB 逐项→批量 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 32 | 288 → 3 | 159.9 → 18.0 | 0.2 | 91.8 → 81.9 |
| 10,000 | 32 | 288 → 3 | 317.0 → 91.4 | 2.5 | 128.4 → 124.7 |
| 50,000 | 4 | 36 → 3 | 381.4 → 309.9 | 5.6 | 249.1 → 243.7 |
| 50,000 | 32 | 288 → 3 | 890.3 → 309.5 | 5.8 | 284.2 → 243.6 |
| 50,000 | 128 | 1,152 → 3 | 2,614.5 → 313.9 | 5.4 | 306.4 → 243.3 |

九种负载的原生身份、终态和回执摘要逐组一致。最大负载批量路径确认 285 个有证据的回合终态、99 个 Unknown，以及 456 个成功、309 个失败、3 个缺失回执。逻辑读取量由 5,760 万事件降至 15 万。计数包括缓存命中的持久层逻辑读，未清空 OS 页缓存。RSS 取 Node 进程峰值，采样堆增量与各次样本也保留。计时覆盖 DSH 日志服务和关联算法，排除 Core SQLite、桥接 IPC 分页及 Provider。[原始冷读数据](../../m0/evidence/m02-dsh-cold-read.json)

## Tokenizer 校准与待审预算

当前原型路由明示 `deepseek-official/deepseek-v4-flash`，请求指向本地合成 Provider。锁定 DSH 的 `dsh-token-meter` 文档描述的是字符密度估算。离线校准使用 `deepseek-ai/DeepSeek-V4-Flash` 发布的 BPE `tokenizer.json`，固定仓库修订 `60d8d70770c6776ff598c94bb586a859a38244f1`、文件 SHA-256 和 `tokenizers==0.22.2`。本地计数适用于该文件和测量文本，未加入模型消息模板和额外特殊 token，也未向线上 Provider 发请求。别名、新模型修订及服务端计费用量需各自校验。[DSH Token Meter](https://github.com/deepseek-ai/deepseek-harness/blob/2e39e70496aa02986ca6a820c5d497e816b69d7e/packages/llm/token-meter/README.md) · [DeepSeek 固定版 Tokenizer](https://huggingface.co/deepseek-ai/DeepSeek-V4-Flash/blob/60d8d70770c6776ff598c94bb586a859a38244f1/tokenizer.json) · [Provider 用量规则](https://api-docs.deepseek.com/quick_start/token_usage/)

每类语料用真实 Core Schema 和 Context Builder 生成 24 回合的快照。按同一份已投影历史比较 Core 的 ASCII 规范 JSON、桥接实际注入的 JSON、及包含声明和标签的完整历史区块。现行估算用 ASCII JSON 字节数加固定开销。

| 样本 | Core ASCII JSON token | 桥接 JSON token | 桥接历史区块 token | 现行估算 | 估算倍数 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 英文 | 1,653 | 1,638 | 1,665 | 6,849 | 4.11× |
| 中文 | 3,869 | 1,062 | 1,089 | 7,677 | 7.05× |
| 中英混合、引号与转义 | 4,197 | 1,886 | 1,913 | 8,105 | 4.24× |

线上产品预算待 OD-006 批准。离线评审用 `deepseek-official/deepseek-v4-flash` 的 32,768 token 工作预算作为样例：系统 4,096、人格与角色 4,096、历史 8,192、当前输入 4,096、工具定义 4,096、输出预留 8,192。预算配置应绑定具体 Provider、模型修订、Tokenizer 和消息模板版本。最终核算应覆盖完整组装结果，输出预留纳入总窗口。超限先从最旧的完整回合裁剪历史。若必需区块仍超限，返回显式预算错误。缺少经验证的 Tokenizer 或模板时继续使用带版本的保守估算，并区分估算与实测。

运行时沿用 16 回合、8,192 估算上限。Core 的 `status.context` 和 `context_builds.metadata` 另记 `route`、`budget_policy=ascii-json-bytes-v1` 及 `tokenizer=null`，与预算、裁剪数量、序号边界、上下文版本和 Hash 同存。离线证据另记 Tokenizer 版本、各区块测量、样本裁剪和对应 Hash。投影仅选择待发送区块，完整历史留在 Core。[OD-006](open-decisions.md#od-006) · [Tokenizer 校准原始数据](../../m0/evidence/m02-token-budget.json)

## 回归与复现

- macOS 真 Host、Core、DSH 和本地合成 Provider。覆盖三种进程分别强杀、重复请求、迁移保留旧身份和队列、三个相同的 Context Hash、取消和失败无完整助手回复。跨页查询 27 个目标两次，恢复同一批已知终态和两个工具回执，旧工具执行次数和 Provider 请求次数保持一致。已执行但缺回执时，工具与回合均为 Unknown。有持久成功回执时，工具成功与回合 Unknown 独立保留。既有 M0 回归也通过，包括三处工具强杀。[macOS 运行记录](../../m0/evidence/m02-runtime-macos.json)
- 本地 contracts 检查 运行 Python 合成夹具、Node 冷读索引单测和文档契约检查。独立的 Core SQLite 基准保留了 50,000 个回合的 150,000 行有序历史。七次扫描的中位耗时为 264.3 ms，有界投影和序列化中位耗时为 3.1 ms，三次重建 Hash 一致。[回归与复现命令](../../m0/README.md#m02-按-session-冷读与预算校准)
