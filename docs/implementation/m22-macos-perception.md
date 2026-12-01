# D7 M2.2 · macOS Perception L1

从 `41a3d54` 的 M2.1 建立本机试验。默认 Host 无感知采集进程。显式预览提供四项本地用途授权。Core 用本机 Owner 与安装身份管理授权，Host 监督独立的 Native Helper，设置界面通过专用管道提交用户操作。桌宠只读取类别状态并可发起暂停、打开设置。DSH 保持原有对话输入。[代码和复现命令](../../spikes/perception/README.md)

## 接口和系统能力

| 类别 | 原生来源 | 允许的数据与检查 |
|---|---|---|
| 前台应用 | NSWorkspace 激活和退出通知、frontmostApplication | 有效 Bundle ID、显示名。启动、恢复和低频校验时重读；排除或未知身份时只返回原因码。 |
| 空闲 | CGEventSourceSecondsSinceLastEventType，combined session、any input | 五秒桶和 active / idle。独立授权时不读取应用。配置应用排除规则后，另查前台 grant，再本地执行排除。 |
| 窗口元数据 | AXIsProcessTrusted、前台应用的 AXFocusedWindow | 仅允许规则命中的标准窗口标识、可见性及边界；焦点或身份不明时抑制。 |
| 窗口标题 | 同一受限窗口的 AXTitle | 独立授权、受限长度、拒绝控制字符和路径。普通窗口元数据采集不请求 AXTitle。 |

Apple 说明 Quartz 可返回窗口编号、所有者和几何数据，屏幕录制权限会影响标题可见性。候选对照只对独立合成窗口查一次编号，不枚举桌面。产品预览采用 AX 指定属性读取，以便在标题关闭时只请求获准字段。[Apple · 窗口元数据与隐私](https://developer.apple.com/videos/play/wwdc2019/701/) · [Apple · 输入空闲时间](https://developer.apple.com/documentation/coregraphics/cgeventsource/secondssincelasteventtype(_:eventtype:))

## 授权与撤权顺序

每个 grant 独立版本化。Core 在 SQLite 事务中校验 expected_version 并提交版本、状态和幂等回执，清除旧临时观察与租约。Host 等关联进程退出后返回设置回执。合成回归中，旧 Helper 在授权失效后进入退出流程。此时再次触发撤权同步，Host 仍保留该 PID 并等待子进程退出。同一请求重试返回原回执。整组暂停或撤权使用同一事务。每次读观察均验证有效期，缓存带到期清理。Core 重启恢复授权并重新签发 Helper 租约，旧进程的帧不会跨越本代绑定。

Host 向 Helper 发送单类别的 `perception.observation.start`。关闭管道是本机传输的停止信号；Host 崩溃同样使描述符失效。标准客户端只能打开设置、读汇总状态和暂停。只有 Host 持有的 Core 管道接收采集帧，桌宠桥不传递原始观察。接收方固定 local_core，用途固定 local_capture。应用排除项、特定窗口允许项和授权回执持久化，观察值只进内存。

## 验证记录

PR #33 在 Linux 上通过 Contracts 和 Avatar 两项检查。本机 Python 回归通过 76 项，含 Helper 入睡和用户会话切换后拒收旧租约的合成用例。合成测试覆盖类别隔离、授权重试及并发版本冲突、批量撤权失败回滚、迟到回调、替换 Helper、Core 重启、TTL、有界缓存、敏感范围和独立用途，检查原有认知投影和业务表。macOS 使用真实原生设置、独立进程和 loopback 合成 DSH 路由。实测数值和未完成项随本 PR 更新。

OD-007、OD-008、OD-027、OD-031、OD-033、OD-034 仍开放。试验中的采样值、授权窗口、AX 规则与暂存上限需要 Founder 和隐私评审。M2.3 需单独授权屏幕用途。

### 已取得的 macOS 证据

操作者通过设置逐项授权。对两扇合成应用窗口执行六次交替激活，六次匹配、零漏报，发起激活到 Core 接收分别为 137、6、14、12、3、13 毫秒。单次标签无法代表任意第三方应用。Helper 被 SIGKILL 后，原 Core、DSH 存活，手动对话完成。Core 强杀和 Host 重启均保留逐类 grant；暂停后缓存和 Helper 数均为零。试验期间由感知引发的 loopback 模型请求为零。[运行记录](../../spikes/perception/evidence/macos-trial.json)

在独立 LaunchServices 应用中，AX 信任和屏幕录制预检均为 false。Quartz 仍能取得指定合成窗口的编号、边界与所有者 PID，未返回标题。桌宠一侧使用 AX 的逐属性接口；获得产品授权后，窗口身份仍须命中用户规则。[系统能力对照](../../spikes/perception/evidence/window-apis.json)

在 186 × 248 逻辑点的 Hiyori 上每段采样 20 次。四项采集并行时，Web 可见段的 Helper 合计 RSS 中位数为 43.87 MiB，Core 为 0.7% 单核 CPU；Metal 分别为 43.75 MiB 和 0.85%。Helper 的 CPU 在此采样精度下中位数为 0%。Web 可见段 Renderer 加 WebKit 服务的 CPU 从关闭感知的 39.1% 到开启的 39.55%，对应 Core 为 0.1% 到 0.7%。Metal 可见段的 Renderer 从关闭感知的 8.1% 到开启的 9.0%，对应 Core 从 0% 到 0.85%。两后端关闭时的 Helper 数和观察频率均为零；开启时的可见段分别为每秒 0.325 和 0.278 条。M2.1 两小时基线为 Web 36.1% 和 Metal 8.6%。两次运行包含系统并行负载，差值用于描述该次样本。每个后端隐藏后测量了 Renderer、Helper 和 Core，随后强杀 Renderer 并核对其余进程。[同机分段测量](../../spikes/perception/evidence/pet-costs.json)

M0～M1.4 八个真实 DSH 入口、Spike A 桥接、M2.0 macOS 与 iPhone 模拟器的 Web/Metal 路径已重跑。M2.1 首帧、设置和进程监督通过。按主显示器范围再次启动后，AppKit 报告单屏 1×、透明窗口 186 × 248 点，位于工作区内，Core 已确认首帧。一次虚拟扩展屏复跑等待第二个显示器超时。主屏驻留和感知授权跨睡眠恢复分别取证。[回归摘要](../../spikes/perception/evidence/baseline.json)

睡眠试验中 Core 共收到 4 次来自 Native Helper 的系统入睡通知。该次记录只保留回调总数。四项 30 分钟授权在机器睡眠期间到期。powerd 记录两个 Sleep 和后台 DarkWake，随后记录完整 Wake。最后一段内核睡眠为 933.428 秒。完整唤醒后 Core 显示四项均 expired，运行中的 Helper 为零。此样本覆盖授权在睡眠中自然到期的分支。[内核、powerd 与 Core 对账](../../spikes/perception/evidence/expired-wake.json)

### 30 项验收的证据范围

| 验收项 | 当前证据 |
|---|---|
| 1～5 初始关闭及分类授权 | 新安装实际运行时没有 Helper。合成夹具分别检查 App、Idle、元数据和标题的独立 grant 与不同 payload，Idle 的独立授权路径不查看前台应用。 |
| 6 系统权限拒绝 | 独立原生客户端的 AX / Screen Recording 预检均拒绝。私有管道夹具返回 permission_denied 时，Core 同时保留产品 grant、报告系统拒绝，窗口观察数为零，手动文字回合仍能完成。授权未知窗口时实测返回敏感抑制。 |
| 7～10 暂停、版本、迟到、Core 恢复 | 真实设置暂停后缓存与 Helper 均归零。Core 在途回调检查类别、grant 版本、租约及有效期。睡眠与用户会话退出前台会封存原租约，合成时钟验证携带新时间戳的迟到帧同样被丢弃。竞争提交只成功一次。原地 v6→v7 故障回滚和 Core 实际强杀恢复分别测试。 |
| 11 撤权后重启 | 在原生设置撤销全部后，前台和空闲授权升至 v4、元数据和标题升至 v5。重新启动 Host，再强杀 Core，逐类版本均保持一致，采集进程和缓存均为零。私有管道合成回归覆盖同一路径。 |
| 12～14 像素、原始输入和私密文本 | Native Helper 使用指定 AX 属性、NSWorkspace 和 Quartz 空闲时间。只读窗口编号的 TCC 对照位于独立夹具。密码字段值、文档内容及原始输入没有采集入口。 |
| 15～17 排除、未知与诊断 | Core 与原生 Helper 分别校验敏感规则；临时样本只在设置界面展示。跨范围、额外字段、控制字符或路径在对应验证中被拒绝。实测记录只含类别、状态、夹具匹配结果、计时和资源值。 |
| 18～20 外发、记忆与主动投递 | 实机手动聊天前，loopback 合成 Provider 接收请求为 0。合成测试验证观察前后认知上下文相同、业务表无候选或操作，SQLite 转储中无观察标记。工程中没有感知到 Delivery 的调用入口。 |
| 21～23 应用切换与空闲 | 六次已知应用切换全部匹配。真实 Idle Helper 产生有期限的粗粒度状态。在测试自己的 AppKit 按钮投递合成输入后，Helper 记录 active，再记录 idle；8 秒阈值后 662 毫秒 Core 收到状态。 |
| 24～26 进程隔离 | 可见及隐藏成本试验结束后分别强杀 Web、Metal Renderer 并核对 Core、DSH、Helper。另强杀 Helper、Core，与真实 Host 重启分别取证。 |
| 27～28 隐藏与关闭 | 真实窗口隐藏、渲染挂起及窗口尺寸均来自既有 AppKit 确认。普通 Host 不建立感知 supervisor，全部关闭的预览有 0 个采集进程。 |
| 29～30 文字与有效期 | 手动文字回合在采集方故障后完成。Core 为每条观察设置期限，旧 lease 和旧版本无权回写。授权跨睡眠到期的实测记录显示恢复后仍无采集进程。 |

在原生设置重新逐项授权后，受限窗口元数据和独立标题均匹配指定合成窗口，两个 grant 均为 v6。夹具退出后 Core 重新核对前台状态。采集期间 loopback 模型请求数为零。该次空闲测试使用夹具自己的按钮回执标记输入时刻，报告保留匹配结果和延迟。[受限窗口与空闲实测](../../spikes/perception/evidence/scoped-window.json)


在第二次 30 分钟授权有效期间，通过原生设置撤销全部。前台与空闲授权升至 v10，元数据与标题升至 v11。Core 拒绝重送的合成窗口原生回调，原因为 `invalid_grant`。撤权后采集进程和临时观察均为零。[撤权与迟到回调](../../spikes/perception/evidence/scoped-window.json)

锁屏后四类采集均显示 suspended。用户解锁后，前台应用和空闲采集回到 active。本次切换前后，macOS 发出的 session_resigned 和 session_activated 数均为零。这次锁屏样本只用于验证桌面锁定期间的暂停。[本次锁屏和解锁](../../spikes/perception/evidence/lock-return.json)

排除合成应用后，四类采集都进入抑制状态。实测发现原生「移除排除」按钮把移除标志序列化为数字 1。修复后，Core 对此字段严格校验 JSON 布尔类型。再次使用原生设置新增和移除该规则，两个操作均已提交，撤权状态和零 Helper 均保持。Core 合成回归验证移除排除规则后四类新租约均可接受样本，旧租约被拒。首次在有效授权下复测时，夹具未能持续保持前台，四类重新采集的联合断言超时。[原生设置规则回归](../../spikes/perception/evidence/settings-rules.json)

11 月 24 日，在同一隔离安装的四项授权仍有效时，内核记录睡眠 **236.357 秒**。Core 收到四次 `will_sleep` 和四次 `did_wake`。四个 Helper 均更换 PID，Host、Core 保持原进程，四项授权版本与睡前一致。返回桌面后前台应用和空闲采集恢复；当前窗口未命中允许规则，元数据与标题均被抑制。[有效授权跨睡眠](../../spikes/perception/evidence/granted-wake.json)

同日重跑窗口过滤。夹具先确认它自己的窗口位于前台，再读取 Core 汇总状态。添加排除项后，四类都报告 `app_excluded`。移除该项后，四个 Helper 更新，允许窗口的四类状态全部恢复为 `active`。将无 Bundle ID 的独立合成进程置于前台后，应用、元数据和标题均报告 `app_unknown`；无应用排除项时，已单独授权的空闲采集继续工作。原允许规则保留。[状态、抑制原因和授权版本](../../spikes/perception/evidence/filters-macos.json)

同一轮授权中，操作者通过 macOS 快速用户切换进入另一个已有账户，再返回原账户。四项采集均进入 `suspended`。Core 分别记录四次 `session_resigned` 和四次 `session_activated`。返回后四个 Helper 全部更换，Host 和 Core 进程连续。前台与空闲采集恢复，窗口两项仍按当前允许规则过滤。记录仅包含原会话的状态与通知计数。[真实用户切换](../../spikes/perception/evidence/user-session-switch.json)

同次切换有一个并行采样器的本机状态请求超时。上述证据的独立探针在过滤实验结束后重新取基线，完整记录了四对通知。复现脚本现会在原截止时间内重试超时请求，并检查原 Host、原 Core、两类通知增量和替换后的进程。两项合成 IPC 测试覆盖短时缺样、仅收到部分通知及 Core 实际换代。

随后在原安装的设置窗口撤销全部授权。前台与空闲为 v16，元数据与标题为 v17；SQLite 只读复核四项均为 `revoked`。结束时有 0 个采集 Helper、0 条临时观察，本轮 loopback Provider 收到 0 次请求。[最终撤权回执](../../spikes/perception/evidence/final-revocation.json)

### 桌宠驻留复跑与阶段结论

第一次在 M2.2 分支复跑时，主屏窗口为 186 × 248 点。Web 连续计时 7,200.15 秒、Metal 7,200.14 秒，各取 240 个系统样本，两项任务退出码均为 0 并已卸载。第一次隐藏分别持续 361.00、360.98 秒，恢复后得到新首帧。第二次隐藏后都收到窗口恢复事件，截至退出均未得到新可见代次，结束前桌面处于锁定状态。严格的完整驻留判据在这次复跑中未通过。[第一次复跑分项](../../spikes/perception/evidence/baseline.json) · [M2.1 已合并的完整验收](m21-macos-pet-window.md)

11 月 24 日撤销四项感知授权后，再次在 1× 主屏以 186 × 248 点运行两套后端。每个测试进程持有临时防空闲休眠断言，退出后释放。两次隐藏均释放了渲染资源；Web 恢复得到真实帧与 Core 回执，Metal 恢复得到真实绘制帧，隐藏时绘制计数保持不变。两个后端均正常退出，各采集 241 组系统样本，测试任务已卸载。[两小时主屏驻留和每次恢复的数据](../../spikes/perception/evidence/primary-residency.json)

| 后端 | 连续驻留 | 两次实际隐藏 | 两次恢复至首帧 | 恢复后的代次 |
|---|---:|---:|---:|---|
| Web | 7,200.16 秒 | 361.98 / 360.99 秒 | 322.27 / 328.54 毫秒 | 3、5 |
| Metal | 7,200.17 秒 | 362.06 / 360.98 秒 | 233.52 / 184.99 毫秒 | 2、3 |

本轮约定的主屏回归和 M2.2 L1 实机验收已完成，可提交评审。此前虚拟扩展屏复跑超时仍保留在基线记录中。M2.3 可进入单独的设计与授权评审；屏幕像素、保存和模型处理均需定义各自的授权范围。

## AVA-A23 日常应用的受限模式

独立预览继续使用四类分项许可及原 30 分钟选项。日常 App 的自有 Host 另行协商 idle-only 能力，只向本机 Core 发布 idle_state 的 active 或 idle。启用需要本机采集许可和当前角色的 proactive_use。复用已有许可时保留原到期时间。敏感排除需要已有的独立前台应用许可。Helper 仅在本地比较应用标识，匹配、未知或变化均抑制该次采样。暂停、撤销、过期或 surface 丢失会收回采集租约。[操作说明](../ui-ux/user-flows/proactive.md#ava-a23-电脑互动状态)
