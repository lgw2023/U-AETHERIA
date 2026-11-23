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

每个 grant 独立版本化。Core 在 SQLite 事务中校验 expected_version 并提交版本、状态和幂等回执，清除旧临时观察与租约。Host 等关联进程退出后返回设置回执。同一请求重试返回原回执。整组暂停或撤权使用同一事务。每次读观察均验证有效期，缓存带到期清理。Core 重启恢复授权并重新签发 Helper 租约，旧进程的帧不会跨越本代绑定。

Host 向 Helper 发送单类别的 `perception.observation.start`。关闭管道是本机传输的停止信号；Host 崩溃同样使描述符失效。标准客户端只能打开设置、读汇总状态和暂停。只有 Host 持有的 Core 管道接收采集帧，桌宠桥不传递原始观察。接收方固定 local_core，用途固定 local_capture。应用排除项、特定窗口允许项和授权回执持久化，观察值只进内存。

## 验证记录

Linux 合成测试覆盖类别隔离、授权重试及并发版本冲突、批量撤权失败回滚、迟到回调、替换 Helper、Core 重启、TTL、有界缓存、敏感范围和独立用途，检查原有认知投影和业务表。macOS 使用真实原生设置、独立进程和 loopback 合成 DSH 路由。实测数值和未完成项随本 PR 更新。

OD-007、OD-008、OD-027、OD-031、OD-033、OD-034 仍开放。试验中的采样值、授权窗口、AX 规则与暂存上限需要 Founder 和隐私评审。M2.3 需单独授权屏幕用途。

### 已取得的 macOS 证据

操作者通过设置逐项授权。对两扇合成应用窗口执行六次交替激活，六次匹配、零漏报，发起激活到 Core 接收分别为 137、6、14、12、3、13 毫秒。单次标签无法代表任意第三方应用。Helper 被 SIGKILL 后，原 Core、DSH 存活，手动对话完成。Core 强杀和 Host 重启均保留逐类 grant；暂停后缓存和 Helper 数均为零。试验期间由感知引发的 loopback 模型请求为零。[运行记录](../../spikes/perception/evidence/macos-trial.json)

在独立 LaunchServices 应用中，AX 信任和屏幕录制预检均为 false。Quartz 仍能取得指定合成窗口的编号、边界与所有者 PID，未返回标题。桌宠一侧使用 AX 的逐属性接口；获得产品授权后，窗口身份仍须命中用户规则。[系统能力对照](../../spikes/perception/evidence/window-apis.json)

在 186 × 248 逻辑点的 Hiyori 上每段采样 20 次。四项采集并行时，Web 可见段的 Helper 合计 RSS 中位数为 43.87 MiB，Core 为 0.7% 单核 CPU；Metal 分别为 43.75 MiB 和 0.85%。Helper 的 CPU 在此采样精度下中位数为 0%。Web 可见段 Renderer 加 WebKit 服务的 CPU 从关闭感知的 39.1% 到开启的 39.55%，对应 Core 为 0.1% 到 0.7%。开启后的 Metal 可见段为 9.0%。M2.1 两小时基线为 Web 36.1% 和 Metal 8.6%。两次运行包含系统并行负载，差值用于描述该次样本。每个后端隐藏后测量了 Renderer、Helper 和 Core，随后强杀 Renderer 并核对其余进程。[同机分段测量](../../spikes/perception/evidence/pet-costs.json)

M0～M1.4 八个真实 DSH 入口、Spike A 桥接、M2.0 macOS 与 iPhone 模拟器的 Web/Metal 路径已重跑。M2.1 首帧、设置和进程监督通过。M2.1 虚拟扩展屏、再次驻留、M2.2 的真实会话切换与跨睡眠验证独立记录。[回归摘要](../../spikes/perception/evidence/baseline.json)
