# AVA-A4 快速语义切换下的原生回执

## A3 的两条未确认记录

按原始 `chat.jsonl` 和 `relaunch.jsonl` 复算，A3 控速短测观察到 92 条原生阶段、92 条 Core 确认。长跑所带功能段为 96 条原生阶段、94 条确认。两组历史数值保留在 [A3 验收报告](avatar-a3-quick-chat-acceptance.md)。

长跑中的 thinking 命令为 `98bdb8cc5a2357cc394b17bd57c4df53cf873fb3b77add2e35afa95eb4d18b4a`。Core epoch 为 `dd32b901ebb04690912e5bddc997c793`，窗口 generation 为 1，operation 为 `BD70FF6F-7171-40BC-ADC9-DE1DA8003358`，turn_id 为 `980b5503d81f4f6790511eaac7e01eae`。同一窗口日志中，seq 140、141 的 accepted 和 started 在 142、144 收到确认。143 的 visual_committed 与 148 的 interrupted 均缺少对应响应记录。接替它的 speaking 命令从 145 开始，到 153 收到 completed 确认。原日志只保存成功响应，无法从中读出这两次的返回码或发送次数。

以主线 `3cc2801` 运行确定性夹具，相关实现与 A3 交接提交 `82c5e0b` 相同。让 Core 确认 thinking 的前两阶段，随后引入首个 delta，再递交原命令的后两阶段。speaking 尚未下发时，旧 visual 与当下语义的 keys 不符；speaking 已经下发时，旧 visual 又无法选择 previous。两种交错均实际返回 `stale_presentation`。旧 Delivery 的确认因此停在 started，随后 interrupted 的画面前置条件也返回 `stale_presentation`。原生串行队列可以完整复现这条链。

## 结算规则和审查发现

Core 用当前用户回合选择画面，按已下发的 command_id 查找当前或前一条 Delivery 来结算。收据不更新画面、用户回合或绑定。原作用域、Core epoch、generation、最后一次下发的两秒租期、会话及角色权限版本、原 operation 上下文仍须有效。窗口退休或重建会封闭旧代次。新用户回合保留旧动作已赋图后的中断通道。见[本机表现规范](../specifications/avatar-presentation-coordinator.md#ava-a1-绑定会话的本机原生路径)。

审查时用 queued → running → cancelling 另行复现了 attentive → thinking → attentive 的 ID 冲突。第二次 attentive 过去沿用第一次的 ID，可能让已完成命令的迟到重试进入新的执行记录。窗口内的下发序号现区分两次执行；连续读取相同选择仍续用原投递。针对该序列的测试同时验证旧 ID 被拒绝、新 ID 能从 accepted 开始。另一个重放用例先确认 started 与 completed，再发起新回合。只缓存最后一次确认会拒绝历史 started 重试。现在每条 Delivery 最多缓存四个真实响应，可读回各自的首次时间戳；已完成的进度保持 completed。

Launcher 保留 Core 的明确拒绝和传输故障原因。Follower 对待投递阶段使用容量 16 的 FIFO，每项最多尝试 3 次。退休和退出在同一个串行队列上处置余项。[私有 IPC 说明](../specifications/process-ipc.md#ava-a4-原生执行回执)

## 本轮真实 AppKit 证据

当前登录会话运行 macOS 26.5.1 arm64、Xcode 26.6、Python 3.12.13、锁定 DSH 0.2.2-rc.5。夹具只使用独立 Host/Core、loopback Provider、合成表情板和工作帧，像素摘要来自测试进程自己的 NSImageView。A1、A4 和正式常驻使用干净提交 `ec3cc3c`。快捷聊天短测使用 `12466f8`，其增量让 launcher 的诊断也兼容未提供 attempt 的旧探针；使用 A3 原生二进制另外取得 16 条阶段与 16 个确认。

| 场景 | 原生阶段 | 发送尝试 | 收到 Core 确认 | Core 明确拒绝 | 本地终止 | 未结算阶段 / 无结果尝试 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A4 快速切换、失效与通信注入 | 64 | 69 | 60 | 1 | 3 | 0 / 0 |
| A4 连续交付 16 个新命令并断开回执通道 | 76 | 48 | 12 | 16 | 48 | 0 / 0 |
| A1 五个 Renderer 日志，含故意缺图的 failed 阶段 | 98 | 98 | 98 | 0 | 0 | 0 / 0 |
| A3 快捷聊天短测 | 92 | 92 | 92 | 0 | 0 | 0 / 0 |
| A3 连续常驻所带的功能段 | 92 | 92 | 92 | 0 | 0 | 0 / 0 |

在 A4 fixture 的 operation `rapid`、generation 1 上，thinking 命令为 `68428bb28f3b8634c7e1a5adca9faa408faadf80d764146f3f3ea8fd78bf2552`。旧 visual 到达 Core 前，夹具观察到首个文本增量并取得新的 speaking 命令 `70cca8e73d72cf2622d6a550fc779a5c721cf0d7f8124edbb881064fce7ab021`。旧 visual 在 seq 59 获得确认。旧 interrupted 的第一次 Core 响应被夹具丢弃，第二次尝试在 seq 72 取回完全相同的确认对象，原始 `received_at_ms=1795594510013`。新画面保持自然微笑，其像素摘要与工作帧不同。

69 次发送的结果为 60 个确认响应、1 个 `stale_presentation` 和 8 次临时通信失败。后者含一次丢失响应与七次连接重置。按逻辑阶段分类，60 项直接确认，1 项在 Core 退休后被拒绝，Stop 和带在途回执退出各终止 1 项，另有 1 项在第 3 次发送失败后以 `attempt_limit` 结束。故障夹具的原生 trace 丢失数和退出计时器数均为 0。

满载夹具在真实 Host 中依次提交 16 个新用户回合，同时中断 receipt 通信。29 个新到阶段以 queue_full 明确结束，15 个等待阶段达到原租期，4 个达到尝试上限。通信恢复时 Core 对已失效的历史投递返回 16 次 stale_presentation。最新回合重新获得画面确认，两个 Renderer 的退出码、剩余计时器和 trace 丢失数均为 0。

统计按 epoch、generation、command、operation、turn 和累计阶段链关联。一次响应只计一次，累计链只可覆盖同一投递已观察到的前缀。以上运行的累计覆盖和重复确认数均为 0。不同命令的 speaking completed 无法填补 thinking 的缺口。旧日志中的未知项与缺失的诊断字段按原样保存。[复现命令与统计口径](../../spikes/avatar/pet/README.md#ava-a4-快速切换与回执诊断)

## 回归

| 检查 | 结果 |
| --- | --- |
| Core / Avatar Python | 85 / 83 项通过。涵盖作用域、旧代次、重启、未知或被淘汰命令、原租期、归档与恢复、上下文失效、权限版本、累计阶段、冲突终态及幂等。 |
| AppKit Workshop / PortraitView | 9 / 8 组通过。Avatar JavaScript 6 项通过。 |
| A1 | 原生赋图、中断、手动、Stop、隐藏、合成睡眠通知、Core/Renderer 重启、缺图及缺动作均通过。 |
| A3 | 真实聊天窗口的两轮增量、跨角色会话切换、旧回合隔离、取消、重开、私有 socket 恢复、归档和 Renderer 重启均通过。 |
| 素材边界 | 发布与 instrumentation 应用编译通过，仓库和两种应用包通过 public_guard。 |

本机原始证据按运行分目录存放。A4 故障测量及满载记录见 `rapid-accepted/receipts.jsonl`、`rapid-accepted/pressure.jsonl`，快捷聊天见 `short-accepted/` 与 `accepted/`，A1 见 `a1-accepted/`。较早试跑保存为 partial，各自独立于正式常驻计时。

## 连续常驻与退出

正式测量用同一个重启后的 Renderer，从上海时间 2026-11-25 16:16:18.535 持续到 16:46:21.514，单调时钟实测 **1802.967 秒**。57 组资源样本，最大间隔 33.065 秒。每次均只有一个桌宠面板，聊天窗口保持同一绑定且可发送。跟随轮询峰值并发 1，原生 trace 丢失 0。

| 进程 | CPU 中位 / 采样峰值 | RSS 中位 / 采样峰值（MiB） |
| --- | ---: | ---: |
| Renderer | 2.3% / 5.7% | 67.34 / 97.70 |
| Host | 0.4% / 0.7% | 16.91 / 17.55 |
| Core | 0.3% / 0.4% | 18.06 / 23.77 |
| DSH | 0.0% / 0.0% | 40.31 / 180.52 |

两次 Renderer 退出码均为 0。退出检查确认聊天、跟随和动作计时器均已清理，已观测到的 Host、Core、DSH、Renderer 和 WebKit 服务 PID 残留 0。原始记录保存在本机私有证据目录 `ava-a4-20261125`。
