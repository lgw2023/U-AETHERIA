# U-AETHERIA 架构总览

**文档状态：** 设计基线；模块与协议仍按 ADR 标记提议/已确认。  
**目标平台：** Windows、macOS。  
**产品形态：** 独立桌面陪伴应用；Live2D 优先；DSH 为 Agent 后端。

## 1. 核心原则

1. 角色身份、人格、共同经历和关系由 Companion Core 管理，不依赖 DSH 会话、模型、衣装或设备。
2. DSH 是 Agent 对话、模型调用、工具和命令执行的权威运行时；Core 是角色上下文、认知状态和产品策略的权威。
3. 每类持久化业务状态只有一个写入所有者；跨模块通过版本化事件和命令协作。
4. 感知、模型处理、保存、展示和主动发言是不同用途，分别检查授权。
5. Live2D 只消费语义表现意图，不直接决定人格或关系。
6. 首版本地优先；异机迁移通过用户发起的快照完成，不默认持续云同步。
7. 所有上游代码和资源按固定版本、具体文件和许可证审查。

## 2. 逻辑模块

| 模块 | 权威职责 | 禁止承担 |
|---|---|---|
| Desktop Shell | 窗口、托盘、启动/退出、OS 权限入口 | 写角色记忆和关系 |
| Companion Core | 角色身份、回合协调、人格、记忆、关系、情绪、目标、权限策略 | 直接执行任意系统命令 |
| DSH Adapter | 陪伴 DSH profile 生命周期、Agent 回合、工具结果和审批事件 | 成为角色长期记忆的唯一存储 |
| Perception | 产生带来源/时间/授权版本的环境观察 | 推断未被观察到的用户心理事实 |
| Proactive Scheduler | 到期任务、主动候选和冷却唤醒 | 绕过勿扰和权限直接发声 |
| Avatar Renderer | Live2D 模型、衣装、动作、表情、口型与播放回执 | 修改人格或关系 |
| Voice Provider | ASR/TTS/播放与取消 | 自行归档原声 |
| Asset Manager | 资源安装、校验、引用和许可元数据 | 将未授权资产打入公开包 |

## 3. 运行时拓扑

```text
┌──────────────────── Desktop Shell (Electron Main) ───────────────────┐
│ window / tray / lifecycle / OS permissions / secure IPC               │
│      │ narrow preload bridge                                          │
│      ▼                                                                 │
│ Renderer (Vue 3 + PixiJS + Live2D Cubism)                              │
│ chat / character editor / avatar / audio output / delivery receipts   │
└──────────────┬──────────────────────────────────┬─────────────────────┘
               │ authenticated local channel     │
               ▼                                  ▼
       Companion Core                       Perception Service
       Python service                       Windows / macOS providers
       ├─ identity & turns                  ├─ active app/window
       ├─ personality & memory              ├─ idle state
       ├─ relationship & emotion            └─ authorized screen capture
       ├─ dialogue context
       ├─ permissions & scheduler
       └─ event/outbox/repositories
               │
               ▼
       DSH Adapter ───────────────► Companion DSH runtime/profile
       (SDK/profile boundary)       agent / model / tools / commands
               │
               ▼
       SQLite + FTS + asset store + optional vector index
```

该图是逻辑拓扑，不要求每个逻辑模块都单独进程。首版建议 Core 为单一权威写入服务；Perception 独立进程是候选，需以平台权限和故障隔离试验决定。Renderer 通过 Main 的窄 IPC 桥访问 Core，不直接持有 Core 凭据。

## 4. 一轮互动的责任流

1. Renderer 提交输入和稳定客户端 request_id。
2. Core 校验角色、会话代次、授权，创建回合并组装上下文。
3. DSH Adapter 将请求交给陪伴 DSH；DSH 管理模型流、工具和审批。
4. Core 接收结果、校验候选记忆/表现意图/关系变化。
5. Renderer 显示文字、播放语音和动作，并分别返回实际回执。
6. Core 按送达证据提交消息、承诺、关系和记忆事件。
7. 后台反思任务可延迟执行，不阻塞下一轮对话。

用户打断回复不等同于取消已启动工具；工具状态以 DSH 回执为准。角色切换或权限撤回会使不匹配的迟到表现和数据请求失效。

## 5. 部署与数据边界

陪伴 DSH 使用独立 DSH_HOME、profile、工作目录、凭据域和插件集合。工作用 DSH 如需发送任务摘要，必须由用户配对的工作端 Host 适配器发送最小事件；不默认传输命令、提示原文、文件内容或工具输出。

SQLite 是 Core 的本地业务权威数据源。DSH 保留 Agent 执行轨迹。模型、录音、截图和 Live2D 资源放在资源目录，通过清单和摘要引用。向量索引、缓存和缩略图均为可重建派生数据。

## 6. 关键 ADR

- 产品与进程：0001、0002
- 可靠状态：0003、0008、0009
- 认知与关系：0004、0010、0014
- 表现与环境：0005、0006、0018
- 权限与运行：0011、0015、0016、0017
- 交付与质量：0012、0019、0020
