# ADR-0001 由独立桌面应用管理角色与桌面会话

**状态**　提议，2026-11-20。2026-11-21 协同澄清：本页的 Electron/Vue、Python/FastAPI 和桌面 IPC 均是候选实现；当前首发平台以 [ADR-0021](0021-macos-ios-client-architecture.md) 的 macOS Host + iPhone Client 为准。Windows 规划保留为后续范围，不构成并行首发承诺。

## 决策问题

同一角色需要在桌面常驻，在 DSH 工作会话关闭后保留历史和衣装，还要能从 N.E.K.O 导入档案。哪个程序应该拥有这个角色的生命周期？

## 提议

在独立仓库维护 U-AETHERIA。候选 Electron 主进程管理窗口、托盘、启动、退出及子进程。Vue 3 与 TypeScript 渲染界面和 Live2D。Python Companion Core 负责角色状态、记忆检索、上下文选择和桌面投递，通过 FastAPI 提供本机接口。平台感知单独运行，按授权启动。桌面应用管理独立配置的陪伴 DSH，通过适配器交由 DSH 处理聊天生成、插件、命令和 Agent 配置。完整功能依赖 DSH，桌面窗口和角色资料可以独立恢复。[DSH 后端职责](0002-harness.md)

| 拟建位置 | 责任与边界 |
| --- | --- |
| `apps/desktop` | Main 启动 Core、等待就绪，向 Renderer 暴露窄 IPC 接口。Renderer 负责显示、输入和播放回执。 |
| `services/companion-core`、`migrations` | 人格、记忆、关系、情绪、回合关联、语音编排、主动策略与权限检查共享一个写入边界。Core 管理数据库迁移及感知子进程。 |
| `services/perception` | 首发 macOS 取得获准的系统事件；Windows 为后续适配。Swift helper/Rust 等原生适配候选及依赖由平台验证决定。 |
| `packages`、`plugins` | 共享事件契约、角色表现及 DSH 接入接口放在 packages。DSH 宿主、轻量界面与工具入口放在 plugins。 |
| `assets`、`tests` | 仓库只纳入可随项目分发的资源和合成夹具。用户档案、私有模型和录音存放在独立数据目录。 |

这些是拟议的代码位置。逻辑模块可以在 Core 内协作，跨进程接口只在涉及不同生命周期、权限或故障处理时引入。若采用 Electron，建议 Renderer 只经 Main 的 preload 桥访问 Core；Main 与 Core 的本机认证传输仍须比较 UDS/stdio/loopback，WebSocket 是候选之一，不等同于 Mac–iPhone 设备配对。这样由一个入口检查桌面请求的身份，代价是需要维护 IPC 映射和重连逻辑。

Main 启动时先确定数据目录和唯一写入实例，取得 Core 的协议与数据版本，再开放角色编辑及发送入口。Core 暂时不可写时保留草稿并显示恢复状态。桌面桥只向当前窗口开放其需要的操作，按窗口和会话代次失效。连接使用每次启动协商的本机地址与临时凭据，敏感值不进入可分享的诊断日志。感知服务按能力报告“可用、未授权、暂时失败”，单个采集器失败只暂停该来源。

退出顺序拟为停止接受新回合、取消过期表现与采集、给已提交操作留出结算机会、写下仍未知的外部执行状态，最后释放自有进程。重启按持久记录恢复，不补播过期动作。TS/Python 的契约兼容与双平台运行时的发版责任见 [本地状态与事件](0003-state-and-events.md) 和 [桌面发布](0012-desktop-release.md)。

## D6 首轮候选

Host 与自有 Core 首选私有 stdio RPC 继续原型验证，利用父子管道传输、独立进程代次和 EOF 收尾。Core 重启后从持久 operation 状态恢复。实验用 Python 代替桌面壳，应用栈仍见 OD-014，生产传输仍见 OD-024。[Spike A 验证报告](../spikes/spike-a-results.md)

第二轮在真实 DSH 验证了 Core Adapter；新增的私有 socketpair 仅用于 Core 与 DSH 插件间的运行能力桥接。Host→Core 仍以私有 stdio 作为原型候选。[第二轮报告](../spikes/spike-a-round-2.md)

## D7 窄范围 M0

本轮使用 Python 命令行 Host 和独立 Python Core，Host→Core 通过私有 stdio 运行，Core 用 SQLite 持有单写入边界。桌面壳及正式通信待 OD-014/024 评审。[M0 初验](../implementation/m0-runtime.md)

## 取舍

DSH 插件方案能直接使用宿主会话和 UI，但角色的可用性会取决于相应 profile 是否运行。Fork N.E.K.O 能较快沿用本机表现和插件，却也要长期维护上游的运行、数据和发布结构。独立应用最费力的是双平台打包、Python 运行时、子进程收尾和恢复。选择它的理由是桌面交互和角色档案可以独立演进，通用 Agent 能力随兼容的 DSH 版本升级。

## 验证与重审

当前在 macOS 空白用户目录规划安装验证；Windows 支持窗口获批后复用同组场景。创建角色并换衣装。依次关闭 DSH、重启 Renderer、终止 Core，再从托盘退出。预期 DSH 离线时可读已提交历史，窗口重建后仍显示该角色，Core 重启后按记录恢复，应用正常退出时自有子进程全部结束。若某平台无法独立装载运行时，先重审该进程如何打包。仅为实际验证的平台登记结果；iPhone 客户端按 ADR-0021/0023 单独验证。
