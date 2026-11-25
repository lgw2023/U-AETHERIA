# AVA-A3 原生桌宠快捷聊天验收

目标 Mac 运行 macOS 26.5.1（25F80）、arm64、Xcode 26.6（17F113）、Python 3.12.13、Node 26.3.0 和锁定的 DSH 0.2.2-rc.5。使用当前登录会话、隔离 Host/Core、可控 loopback Provider 及内存合成的 DeepSeek 表情板和工作帧。图像摘要取自 AppKit 播放器自己的 NSImageView。原画外观沿用 [A2 视觉实测](avatar-a2-native-acceptance.md)。

产品与 30 分钟测量构建为 `20cac7a011576d64eee8edab061463c4c1663d87`。逐阶段控速短测构建为 `3fb89320a6658cffd24d36477f0b6f000e989a34`，两者之间只改动测试。两次均从干净工作树构建，已包含主线 PR #58。

## 用户路径

| 操作 | 本机结果 |
| --- | --- |
| 桌宠菜单打开快捷聊天，重复打开，隐藏后再打开 | 同一窗口编号、一个 AppKit 聊天窗口。按角色名称选择鲸鲸、绑定现有会话，再为星星显式新建会话。 |
| 输入“你好”“再聊一轮”，重复触发发送 | Core 每轮各有一条用户消息。窗口先显示 `synthetic`，此时 Core 的终态回复为空。完成后显示 `synthetic reply`，两轮历史与 Core 逐条相符。 |
| 中文组字和换行 | NSTextView 有 marked text 时触发发送，确认“你”并插入换行，Core 历史仍为空。 |
| A 生成时切换到 B | Core 仍报告 A 为 running，释放 Provider 后 A 完成。B 的历史仅含 B 内容，原生回执属于 B 且 generation 增长。 |
| 暂停动作、手动惊讶、恢复自动，再取消回复 | Stop 与手动期间文字仍为 running。恢复后有同一回合的 speaking 回执。Core 接受取消后，历史显示已取消，Core 终态为 cancelled。 |
| 关闭、重开、重新启动桌宠 | 关窗停止聊天计时器。重开能看到在途回复并取消。新 Renderer 使用新的 launcher bridge，未传角色或会话参数，恢复已保存的 B 和权威历史。 |
| Core 断连、超长输入、会话归档 | 隔离 socket 暂时断开时发送禁用。重新连接后草稿完整，修正后发送成功。归档后出现重新选择提示，绑定 A 后读回 A 的历史。 |

短测的 92 条 `workshop_visual` 与 92 条 Core `workshop_ack` 按 command_id、generation 和阶段序列逐一对应，重复确认 0。首轮用户回合的 operation 为 `C19CC1A5-9213-4FB1-9380-B2725E635066`。其 speaking 命令为 `77f0cf04ff0e433e1bfb6d091916824c15c807ef5c6e32e237a3982b468f7886`，generation 为 1。窗口显示增量时，原生视图已从待机切换到自然微笑，Core 依次确认 accepted、started、visual_committed、completed。释放 Provider 后窗口显示终态回复，桌宠恢复待机。工作完成时“认真”、替换时 interrupted、Reduce Motion、缺图与 Renderer 缺席的行为另由本次 A1 回归核对。

## 回归与复现

从仓库根目录执行[快捷聊天验收命令](../../spikes/avatar/pet/README.md#ava-a3-快捷聊天验收)。本机私有证据目录为 `ava-a3-20261125`。其中 `gated/` 保存控速短测的两次窗口日志与结果，`accepted/` 保存常驻测量，`a1-final/` 保存 A1，`native/`、`portrait/` 保存合成夹具报告。各次运行的提交和构建环境见对应 summary 或 provenance。

| 检查 | 结果 |
| --- | --- |
| M0 全量 unittest / Avatar Python unittest | 80 / 78 项通过 |
| AppKit Workshop / PortraitView | 9 / 8 组通过 |
| A1 Host/Core/DSH → 原生图像与回执 | 合成素材模式通过，含工作动作中断、隐藏、重启和缺图 |
| 发布与 instrumentation 构建 | 均编译通过，仓库及两个应用包通过 public_guard |
| 正式 launcher 监督与外部聊天入口 | 测试窗口 SIGKILL 后 Renderer 重启，Stop 和窗口几何恢复。独立外部聊天应用收到打开事件，退出桌宠保留附接的 Host，自有 Host 正常退出。 |

## 快捷聊天与桌宠连续常驻

2026-11-25 上海时间 11:07:35.214 至 11:37:38.102，在同一个重启后的 Renderer 中连续实测 **1802.919 秒**。此前的功能步骤、编译和重启时间均未计入。57 组资源采样的最大间隔为 33.106 秒。每组均有一个桌宠面板、一个聊天窗口，聊天保持已绑定、可发送，跟随采样峰值并发为 1。原生 trace 丢失数为 0。

| 进程 | CPU 中位 / 采样峰值 | RSS 中位 / 采样峰值（MiB） |
| --- | ---: | ---: |
| Renderer | 2.3% / 5.3% | 60.94 / 105.84 |
| Host | 0.4% / 0.8% | 15.67 / 18.19 |
| Core | 0.3% / 0.4% | 16.23 / 24.31 |
| DSH | 0.0% / 0.0% | 41.17 / 294.73 |

最后一组跟随读数为 7235 次，在途 0。两个 Renderer 正常退出，退出码均为 0，聊天、跟随和动作计时器均已清理。Host、Core、DSH、Renderer 和视图报告的 6 个 WebKit 服务 PID 在退出后逐一核验，残留 0。保存的 `controls.json` 仅来自本次合成快捷聊天窗口，历史区和输入区的可访问性尺寸分别为 545 × 245 和 545 × 80 pt。

长跑所带功能步骤共有 96 条原生阶段记录、94 条 Core 确认。其中一次快速 thinking → speaking 的旧命令有两条本地阶段（visual_committed、interrupted）未获 Core 确认，证据中按未确认保留。逐阶段控速短测另在相同产品代码上取得上文 92/92 的对应结果。提前终止以整合主线、修正窗口生命周期的两次预跑保留为 partial，未计入正式时长。
