# D7 窄范围 M0 运行骨架初验

2026-11-23 获准启动窄范围 M0。交付范围为命令行、一个本地业务会话、串行输入与受控合成工具。完整 UI、Live2D、配对和发行按各自阶段推进。M0 原型证据用于后续契约评审。 [命令与复现](../../m0/README.md) · [脱敏实测](../../m0/evidence/m0-runtime-macos.json) · [D6 前置证据](../spikes/spike-a-round-2.md)

## 运行与持久边界

| 部件 | 本轮实现 |
| --- | --- |
| macOS Host | 前台 Python supervisor。CLI 经私有目录内的 Unix socket 连接 Host。Host 持有实例锁，用私有父子 stdio 启动独立 Core，检查 IPC 版本，Core 提供可查询的运行代次。 |
| Mac Core | Python 3.12 标准库事件循环和 SQLite。Core 持有独占写锁，分别持久化 operation、待派发队列、回合、完整消息及工具执行证据。Schema 以 SQLite `user_version=1` 管理，拒绝不支持的版本。实验表与项目生产迁移草案分开。 |
| DSH Adapter | Python 异步接口封装提交、实时事件、精确取消、终态查询与持久工具回执，另有可替换 Mock。真实版本锁在 npm `@deepseek-ai/dsh@0.2.2-rc.5`，仓库保存传递依赖 lockfile。Core 启动专用 SDK profile 并复用 D6 的 Cordis 桥接，标准 SDK 继续走 stdio，扩展走继承的私有 socketpair。 |
| 工具与数据 | 只连接本机合成 Provider。受控 Agent 的工具清单限为 `spike_effect`，只向临时工作区的固定文件追加标记。工具执行前，Core 为原回合落盘 call ID，再发放一次性许可。进程诊断只输出固定分类码。 |

### 恢复语义

- 排队记录先提交到 SQLite。Core 以 FIFO 自动推进，一次只派发一个 DSH 输入，终态结算后才推进下一条。在向 DSH 发请求前将队列项转为 `dispatching`。进程中断时，已处于派发窗口的操作保守进入 Unknown，原 ID 再提交返回原操作。未派发项保留并继续执行。
- 正常连续回合使用同一个 DSH session。DSH 每次重启选择新的运行 session，旧 session 仅通过上游持久化接口冷读，避免恢复旧 Agent inbox 后补跑。原业务历史保留在 Core SQLite，新 DSH session 暂时没有重建旧对话上下文。
- 回合终态和工具执行证明分开写入。Core 只接受原 session/message/turn 的可核验终态，及原 tool call 对应的持久成功回执。只找到工具回执时，`effect_state=succeeded`，`turn_state` 仍保持 Unknown。准备派发时已经中断且未取得 DSH message ID 的回合缺少对账身份，保持 Unknown。
- Host 正常结束时先要求 Core 停止，Core 关闭自有 SDK。断管也触发关闭。Core 或 DSH 退出后由其上一级启动替代进程，一次 Host 启动最多替换 Core 三次。DSH 连续短时故障最多重启三次。Host 用自己创建的 Core 进程组进行超时收尾，状态查询继续报告降级，未派发项保存在 SQLite。

### 本机传输边界

Host→Core 采用私有父子 stdio NDJSON，适用于本轮一对一监督关系。管道随进程代次更换，CLI 不接触该管道。CLI socket 受 0700 目录和 0600 socket 保护，可供同一用户进程连接。它只提供命令白名单。Core→DSH 的 stdio 和继承 socketpair 延续已验证路径。 [ADR-0015](../decisions/0015-local-security-and-secrets.md) · [OD-024](open-decisions.md#od-024)

- 一帧上限 128 KiB。有界客户端数量、请求/读取/写入超时，单次模型回合使用 45 秒执行期限。超过上限的 IPC 帧断开或拒绝。
- 可丢弃增量使用有界队列和轮询尾部。慢消费者可以拉取持久结果，增量不阻塞 Core 写入。桥接积压时先丢弃增量，关键事件无法投递时断链并走持久对账。取消受理与真实终态分别报告。
- 启动目录、运行时环境、模型请求与故障探针分开隔离。状态查询只显示生命周期、队列和运行身份。显式 `get` / `watch` 返回用户请求的消息内容。
- 适用范围为受控本机进程。稳定上游接口、长会话读放大、负载与背压基准、签名进程身份及 macOS 安装后的生命周期继续在 M0 后续任务验证。

## macOS 实测

macOS 26.5.1（25F80）、Apple Silicon arm64、Python 3.12.13、Node.js 26.3.0、npm 11.16.0。用锁定 npm 依赖和 loopback 合成 Provider。 [DSH 上游发布](https://github.com/deepseek-ai/deepseek-harness/releases/tag/dsh-v0.2.2-rc.5)

- 校验三个不同 PID 的实际父子关系。暂停 Provider 时取得实时文本，取消后已排队输入自动完成，随后读取完整结果。同一个健康运行 session 的请求包含前轮上下文。
- 独立强杀 Core 或 DSH，验证 Host 存活、未派发输入继续完成、原回合 Unknown、重复提交无模型重发。强杀 Host 后 Core 和 DSH 通过断管收尾，重启复用状态目录并清理旧 socket。该次退出从 DSH 读到异常终态，受影响回合恢复为 `failed`。
- 注册工具正常回合取得终态和持久回执。三处强杀结果如下。每组均继续推进后续排队输入，重发原 operation 时副作用和模型请求次数不变。

| DSH 强杀点 | 副作用次数 | `effect_state` | `turn_state` |
| --- | ---: | --- | --- |
| 执行前 | 0 | `unknown` | `unknown` |
| 执行后、结果持久化前 | 1 | `unknown` | `unknown` |
| 结果持久化后、桥接交付前 | 1 | `succeeded` | `unknown` |

无第三方运行时的 M0 检查和首轮 Spike 夹具由 本地 contracts 检查 运行。上述真实运行结果由独立 macOS 集成入口产生。 [复现步骤](../../m0/README.md)

## 下一轮

优先把故障恢复后的上下文重建接到 Mac Core 已提交消息，并明确每类工具的可重放性与回执规则。对上游桥接能力建立兼容性回归，测量长对话、慢消费者和运行时反复重启的上限后，再评审是否冻结正式本机协议。 [OD-024](open-decisions.md#od-024) · [OD-032](open-decisions.md#od-032)
