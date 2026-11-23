# D7 M2.1 · macOS Pet Window

M2.1 的桌宠可以从仓库命令启动，在透明窗口中显示角色，从菜单栏切换衣装、控制动作、移动位置、隐藏或退出。窗口崩溃后 launcher 重建 Renderer，文字对话由原 Host 和 Core 继续处理。测试平台为 Mac mini M4、macOS 26.5.1、Xcode 26.6，使用本地合成 Provider 与 DSH 0.2.2-rc.5。[运行、采样与复现](../../spikes/avatar/pet/README.md)

## 窗口与状态

AppKit 接管角色的完整指针序列。拖动达到 5 点后锁定手势，抬起时只保存位置。穿透模式让下层应用接收输入；菜单栏、Dock 重开及快捷键可以恢复交互。窗口使用逻辑点、屏幕 UUID 与工作区相对坐标。接入、移除、重排显示器时重新投影到可见区域，当前显示器的 backing scale 单独用于画布。旧偏好中的位置字段格式损坏时，窗口恢复到主屏工作区。透明窗按用户设置选择普通或浮动层级，与全屏应用共享 Space。[Apple 窗口集合行为](https://developer.apple.com/documentation/appkit/nswindow/collectionbehavior-swift.struct)

私有窗口偏好独立于 v6 Core 库。Web 与 Metal 使用同一面板和资源清单。Core 按当前角色、会话、operation 与 epoch 发出语义命令，只确认实际收到的有来源回执。隐藏、超时和进程重建均隔离旧 generation。用户手动停止后，即使 Renderer 重启也保持静止，恢复动作后才重新评估 Core 命令。每代 Web 命令缓存有 128 项试验上限，保留有效命令的幂等身份。状态面板显示 Host、Core、Renderer、角色及资产。实测经菜单放大、缩小后，重启 Renderer 将窗口恢复到原位置和尺寸，误差在 1 点以内。“聊天窗口”通过 LaunchServices 打开显式配置的本机应用，独立接收进程确认启动。[本机 IPC](../api/operation-idempotency-pagination-matrix.md#m21-本机表现回执)

## 首帧长尾

M2.0 的约 56 秒样本未留逐阶段时间戳。M2.1 单独记录 Host 就绪、资源校验、Renderer 启动、WK 导航及内容就绪、JS、PixiJS、Cubism、模型加载、实际像素、可见帧和 Core 接收。新目录冷启与已填充缓存启动均创建新进程和非持久 WKWebView；OS 文件缓存依系统当时状态。

在一个已显示的真实 WKWebView 上，将 Web 视图从窗口移除并重新装载模型。25 ms 时模型加载完毕，79 ms 时已读出非透明像素；进入等待可见帧阶段后，WebKit 没有提供下一次可确认的合成机会。AppKit 在 8,010 ms 收回该代、释放 Web 容器并显示原生静态立绘。独立的暂停确认夹具在 8,006 ms 触发相同保护。恢复后新 Web 容器重新校验当前绑定。该实验隔离出一种可复现的长尾成因；原始 56 秒样本的具体成因仍无法唯一归属。

| 从场景触发到 Core 确认，毫秒 | 次数 | P50 | P95 / 最大 |
|---|---:|---:|---:|
| 新目录冷启 | 5 | 535 | 680 / 680 |
| 已校验缓存启动 | 5 | 621 | 744 / 744 |
| Renderer 强杀后重建 | 5 | 704 | 779 / 779 |
| 隐藏后恢复 | 5 | 178 | 209 / 209 |
| 最小化后恢复 | 5 | 801 | 852 / 852 |
| 连续三次换装 | 5 | 1,139 | 1,394 / 1,394 |
| 窗口跨显示器 | 5 | 99 | 206 / 206 |

首帧对比使用 Hiyori 和本机获准衣装。换装统计含竞争代次和最后一次对应的真实 Core 回执。首帧超时从可见窗口开始等待，在 AppKit 运行循环独立处理。P95 为最近秩，5 个样本时等于最大值；8 秒及本轮分布仅用于工程验证。[各次启动阶段与失败样本](../../spikes/avatar/evidence/m21/startup.json) · [窗口切换记录](../../spikes/avatar/evidence/m21/displays.json)

## 显示器与故障实测

- 一台 HP 527pu 在 1× 原模式和硬件公开的 2× HiDPI 模式均运行 AppKit 窗口，随后恢复原模式。混合场景使用这台实体 1× 屏与 WindowServer 的独立虚拟 2× 屏，后者经过接入、分辨率变化、坐标重排、移除与重接。移除后落入主屏工作区，重接找回保存的屏幕。实际画布读回分别为 384 × 512、768 × 1024。虚拟测试使用单独的 WindowServer 工具，未计作两台物理面板的线缆验收。[显示器记录](../../spikes/avatar/evidence/m21/displays.json)
- 在虚拟屏创建独立 AppKit 应用，让其窗口进入真正的全屏 Space。桌宠的 Space 通知、可见性与浮动层级均经实际观察。角色窗口收到点击和拖动；拖动未发角色命令，穿透后由另一个进程的窗口收到鼠标按下。辅助功能从菜单恢复交互、打开设置，恢复快捷键也产生了实际交互状态变化。[生命周期回归](../../spikes/avatar/pet/displays.py) · [真实进程记录](../../spikes/avatar/evidence/m21/supervision.json)
- 暂停合成 Provider 后，向实际 Renderer 发送 SIGKILL，在原回合仍在途时核对 Host、Core、DSH 均存活。原回合、下一回合及桌宠退出后的新回合都完成。DSH 在后续角色回合可按既有规则轮换 Session。Renderer 由 launcher 自行恢复，绑定代次前进，静止偏好保留。另一次强杀 Core，Renderer PID 保持，重新接收新 Core epoch 的有效回执。附接 Host 在退出后继续运行；显式管理的 Host 在退出后收尾其 Core 和 DSH。[四进程与键盘验收](../../spikes/avatar/evidence/m21/supervision.json) · [Core 重启样本](../../spikes/avatar/evidence/m21/startup.json)

## 驻留与系统睡眠

两种后端分别使用 Hiyori、384 × 512 点面板、独立的 Host/Core/DSH 与私有资源缓存。每轮持续 7,200 秒，在四分之一和四分之三处各隐藏 5% 时长，随后显式恢复。采样记录进程 RSS、CPU、整机 GPU、WebKit 内容/网络/GPU 服务、帧间隔、模型资源和回执。WebKit 各服务的 PID 在试验构建中从本视图取得。不同进程 RSS 的和包含可能共享的驻留页。真实睡眠要求 powerd 的 Sleep 与 Wake 同应用释放资源、新代次首帧和进程记录相符。[采样器](../../spikes/avatar/pet/residency.py) · [电源事件核验](../../spikes/avatar/pet/power.py)

19:12:29 至 19:15:21，内核记录了 172.027 秒睡眠，powerd 记录从 Deep Idle 唤醒。Web 在睡前释放了全部画布，唤醒后以 generation 11 恢复此前 generation 9 的 Hiyori，并收到 Core 回执。Metal 释放纹理与绘制资源，从 generation 5 恢复到 6。两套 Renderer、Host、Core、DSH 各自保留原 PID。从应用收到唤醒通知到首帧，Web 用时 11.344 秒、Metal 用时 11.312 秒，含等待解锁后窗口重新可见的时间。共发起三次系统睡眠请求，前两次在熄屏后立即收到 HID 输入，内核睡眠计数仍为零。一次完整周期足以验收恢复流程，睡眠尾延迟仍需更多样本。[睡眠、首帧及 Core 记录](../../spikes/avatar/evidence/m21/power.json)

两小时驻留采样继续运行。

## 22 项验收

| 项目 | 本轮证据 |
|---|---|
| 1、2 透明窗口与换装 | AppKit 透明无边框，独立 WK 证实角色像素。三次急切换装只提交最后成功的新代次 |
| 3～6 拖动、穿透、恢复与置顶 | 真实系统鼠标输入、下层窗口回执、辅助功能菜单、快捷键及浮动/普通级别切换 |
| 7～10 位置、DPI、显示器和 Spaces | 单屏 1×/2×、混合屏、重排、热插拔与全屏应用，证据列明真实及虚拟显示器 |
| 11、12 隐藏释放与恢复 | 实际关闭、最小化和隐藏后原模型画布为零，恢复重新读取资源并以新 generation 确认首帧 |
| 13 真实睡眠 | 内核睡眠 172.027 秒，powerd 与双后端的资源释放、新代次、衣装、进程及真实首帧记录相符 |
| 14 两小时驻留 | 按完整 7,200 秒资源序列核验 |
| 15、16 首帧长尾与静态降级 | 实际 WK 容器分离及确认停滞两类故障，原生超时、静态立绘、恢复闭环 |
| 17～20 故障隔离与停止 | 正常 launcher 驱动，真实 DSH 在途，Renderer/Core 分别强杀，静止偏好跨重建，窗口关闭后继续文字 |
| 21 辅助功能 | 通过专用测试进程的 AXMenuBarItem 操作真实菜单，快捷键在穿透状态恢复交互 |
| 22 基线 | 本机重跑 M0～M1.4 八个真实 DSH 入口、Spike A 真实桥接、M2.0 Mac/模拟器 × Web/Metal、真实 Renderer 强杀、Core/参考/资源和调度套件、50,000 条历史、DSH 冷读及固定 Tokenizer 校准；Linux 在 PR 上运行独立合成门禁。[各套件与双平台帧数](../../spikes/avatar/evidence/m21/regressions.json) |

## 后续决策

OD-010、011、012、014、027 保持开放。置顶和快捷键默认值、最终 CPU/GPU 和能耗门槛、正式应用壳与 SDK 发行类别需 Founder 审阅。Hiyori 仅用于本机验证，YUI 仅按已授权的本机 macOS 范围使用。公开工程包含源码、合成测试和脱敏数值。[M2.0 许可清单](m20-live2d-renderer.md)
