# Spike A 首轮验证报告

2026-11-22 · D6 · 首轮结论为 **Inconclusive**。真实 DSH 完成隔离运行、审批、插件变更、会话恢复和新回合。实时文本增量、单回合取消与持久工具对账仍决定标准 SDK 能否承担完整陪伴链路。

关联 MOD-10、DIA-001/002、DSH-01/02、NFR-001/002/007、ADR-0001/0002/0015/0021 和 OD-024/032。[验证计划](spike-a-dsh-runtime.md) · [运行命令](../../spikes/dsh-runtime/README.md)。

## 环境与配置

| 项目 | 实测 |
| --- | --- |
| 工程基线 | `main` 的 `7a28e4e202c10031e6f4b9be2904ba0ebe53d4f6` |
| 主机和工具 | macOS 26.5.1（25F80）、Apple Silicon arm64、Python 3.12.13、SQLite 3.53.2、Node.js 26.3.0、npm 11.16.0 |
| 真正运行的 CLI | npm `@deepseek-ai/dsh@0.2.2-rc.5`，上游发布标签指向 `9c2670d3bce5275e0d1610272958121af87787bb`。本地参考源码为合入同版本发布线后的 `2e39e70496aa02986ca6a820c5d497e816b69d7e`。[上游发布](https://github.com/deepseek-ai/deepseek-harness/releases/tag/dsh-v0.2.2-rc.5) |
| Python SDK | PyPI `deepseek-harness-sdk==0.2.2rc2` 与 `deepseek-harness-runtime-bin==0.2.2rc2`，Python 3.13.11；单独通过公开 `DeepSeekHarness.run` 会话 smoke。[SDK 发布](https://pypi.org/project/deepseek-harness-sdk/0.2.2rc2/) |
| 运行拓扑 | 夹具为 Host → Core → Companion DSH，工作 DSH 作为独立进程。实际探针为同一个探针进程分别拥有两个 DSH 子进程，同时握手并独立关闭，Core 链路由夹具覆盖。 |
| 实际 profile | 各自的 `DSH_HOME/profiles/sdk`，分开设置 HOME、DSH_AGENTS_HOME、TMPDIR、XDG 路径、工作目录、Provider 端口及合成 key。采用 `read-only` 预设，关闭遥测。陪伴 profile 先禁用 `tool-bash`，工作 profile 保留，其余工具来自上游标准组合。Provider 只返回文本、`write` 和 `plugin_manager` 三类受控响应。 |
| 依赖与数据 | 夹具只用 Python 标准库。实际运行依赖独立安装的上游 MIT CLI 或 SDK，仓库未引入上游二进制、源码或资源。运行摘要保留状态、布尔值和时延，临时输入和工作目录自动清理。 |

## 真实运行时结果

Provider 为本地 Messages SSE 夹具。两套 DSH 的模型请求必须分别命中对应端口及凭据才能通过断言。

| 场景 | 结果 |
| --- | --- |
| 并行运行 | **Passed**。两个 PID 同时就绪，模型 endpoint、合成凭据、工具清单和数据目录隔离。陪伴进程被强杀、重启并退出后，工作进程仍能完成新对话。 |
| 文字输出 | **Passed** 完成态文本。Provider 发出首块 SSE 后暂停，探针等待 600 ms 仍未收到可展示的助理增量文本，放行后得到最终文本。DIA-001 的实时增量能力 **Inconclusive**。 |
| 一次性工具审批 | **Passed**。`write` 在只读模式显式请求一次限于工作区的写入批准。批准前无文件，拒绝后无文件，允许后仅在临时工作目录生成标记。审批、`tool/call` 和 `tool/result` 的调用 ID 一致。 |
| 插件批准和生效 | **Passed**。先列出实例中的插件 entry ID。拒绝启用时配置原样保留，批准后写入 profile 并返回 `restart-required`。现有运行时的工具清单不变，重启后模型请求出现 `bash` 注册。真实插件装载故障注入列入后续验证。 |
| Provider 失败 | **Passed**。合成端点故意挂起，配置 250 ms 空闲超时并停用重试，收到 `TIMEOUT`。新 home 缺失凭据时收到 `MISSING_CREDENTIAL`，对应端点零请求。 |
| 用户打断与运行时恢复 | **Blocked** 单回合取消。流仍在进行时调用 `session/cancel` 返回 `-32603`；固定版本的协议未声明该方法。**Passed** 进程级恢复。强杀后用原 DSH session ID 恢复并等待，Provider 未收到重发请求，新回合正常完成。SDK `shutdown` 退出码为 0。 |
| Unknown 工具对账 | **Blocked** 真实崩溃后按调用 ID 取持久回执。在线回执可以按调用 ID 关联；标准 SDK 的 `session/wait` 是空闲等待，`session/resume` 恢复会话，协议没有按 tool call ID 的查询接口。 |

一次完整执行的四次 SDK 初始化最小值 835.9 ms、中位数 842.0 ms、最大值 874.8 ms。含人工设置的 600 ms 暂停，原始 SSE 场景到完整文本为 670.7 ms。这是单机小样本记录。 [上游 SDK 协议](https://github.com/deepseek-ai/deepseek-harness/blob/2e39e70496aa02986ca6a820c5d497e816b69d7e/packages/sdk/protocol/README.md)

## 合成故障与 IPC

| 传输 | 已执行 | 选型依据与待补 |
| --- | --- | --- |
| 私有 stdio RPC | 进程间按行传输、128 KiB 帧限、独立继承凭据、版本/代次/序列校验、scope 拒绝、断管、Core 并发写锁、正常退出和卡死时杀进程组 | 父子关系和 EOF 容易管理，且 DSH 使用同类传输。下一轮补取消优先级、慢消费时的背压、分代重连和压力测试。 |
| UDS | 实际 socket 私有目录和 socket 权限、两帧传输、EOF、路径冲突 | 适用于需独立重连的本机进程，须明确 peer 身份、跨语言接口、stale socket 清理及权限测试。 |
| HTTP loopback | 仅绑定 `127.0.0.1`、缺凭据拒绝、鉴权后流式帧、重连和端口冲突 | 可复用 HTTP 工具链，监听端口和认证生命周期需要管理。iPhone 仍通过独立配对 API 接入。 |

Core 夹具在发给 DSH 前落盘 operation ID，收取流序号与执行回执，单独保留工具 ID。交付了两种注入场景。副作用已写入而回执丢失时，重启后按原 operation/tool ID 查回同一条持久回执。无回执时状态保持 `unknown`，同 ID 提交返回原操作；断言副作用总数仍为一。另覆盖聊天打断、工具运行中取消、插件未批准/保存/装载失败/可用状态，以及 Host 或 Core 被杀后下游通过 EOF 退出。这些断言来自确定性夹具。

## 仓库检查

macOS 本地通过 12 项 Spike A 夹具、11 项 Reference Core 测试、27 个事件与 9 个命令的 Schema/信封验证、4 份 SQLite 草案与关系负向夹具、改动文档链接及 `git diff --check`。OpenAPI lint 通过，保留草案原有 27 条警告。CI 的文档契约 workflow 增加 Spike A 合成测试；真实 DSH 与 SDK 通过上述独立命令复现。

## 首轮提出的验证项

[第二轮报告](spike-a-round-2.md) 记录了后续执行结果。

1. 先实现一个窄 DSH Adapter 原型，保留 Mac Core 权威写入。对比上游 live stream 与运行时取消能力，验证可实时转发文本及按 turn ID 打断。复用本地合成 SSE 的暂停场景和运行中工具；断言增量在 SSE 结束前出现，取消后有独立终态，下一轮仍可运行。
2. 在同一适配器接入可核验的持久工具回执。用固定 `operation_id`、DSH session/message 及 tool call ID，分别在执行前和执行后、回执送达前注入强杀，查询原调用并核对副作用次数。缺回执的调用保留 Unknown，直至有可靠证据。
3. 以私有 stdio 作为下一轮 Host → Core 候选。在签名 macOS Host 路径复测进程身份、睡眠唤醒、背压、诊断脱敏、凭据库和安装/升级的进程收尾。用受控的坏插件复现实际装载失败，补齐工具 capability 清单。外部模型凭据和线上 Provider 另按获准配置验证。配对、缓存和离线写入仍由 Spike C 验证。

[OD-024](../implementation/open-decisions.md#od-024) 与 [OD-032](../implementation/open-decisions.md#od-032) 保持 Open。正式 DSH-01/02、生产 IPC 和发行验收继续按各自条件执行。
