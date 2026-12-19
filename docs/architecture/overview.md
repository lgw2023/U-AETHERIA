# U-AETHERIA 架构总览

**文档状态：** 设计基线；模块与协议仍按 ADR 标记提议/已确认。  
**主端：** macOS Companion Host。  
**移动端：** iPhone 客户端基线冻结。

**产品形态：** 本地优先的个人 AI 陪伴平台。macOS Public Alpha 唯一公开默认主角为栖光，DSH 负责 Agent 后端。

## 1. 核心原则

1. 角色身份、人格、共同经历和关系由 Companion Core 管理，不依赖 DSH 会话、模型、衣装或设备。
2. Mac Core 是首版角色状态的权威写入者；iPhone 通过 API 提交命令，不直写权威数据库。
3. DSH 是 Agent 对话、模型调用、工具和命令执行的权威运行时；Core 是角色上下文、认知状态和产品策略的权威。
4. 每类持久化业务状态只有一个写入所有者；跨模块通过版本化事件和命令协作。
5. 感知、模型处理、保存、展示、通知和主动发言是不同用途，分别检查授权。
6. Live2D 只消费语义表现意图，不直接决定人格或关系。
7. 首版本地优先。跨设备配对和同步待产品确定连接方式后另订需求与验收；相关逻辑模块保留为设计参考。
8. 所有上游代码和资源按固定版本、具体文件和许可证审查。

## 2. 逻辑模块

| 模块 | 权威职责 | 禁止承担 |
|---|---|---|
| macOS Desktop Shell | 窗口、托盘、启动/退出、OS 权限入口与组件监督 | 写角色记忆和关系 |
| iPhone Client | 前台交互、Live2D、缓存、配对；语音/通知按 Feature 阶段与能力开放 | 成为角色状态第二权威 |
| Companion Core | 角色身份、回合协调、人格、记忆、关系、情绪、目标、权限策略 | 直接执行任意系统命令 |
| DSH Adapter | 陪伴 DSH profile 生命周期、Agent 回合、工具结果和审批事件 | 成为角色长期记忆唯一存储 |
| Perception | 产生带来源/时间/授权版本的 macOS 环境观察 | 推断未被观察到的用户心理事实 |
| Proactive Scheduler | Mac 上到期任务、主动候选和冷却唤醒 | 绕过勿扰和权限直接发声 |
| Avatar Renderer | macOS/iOS Live2D 模型、衣装、动作、表情、口型与播放回执 | 修改人格或关系 |
| Voice Provider | ASR/TTS/播放与取消 | 自行归档原声 |
| Asset Manager | 资源安装、校验、引用和许可元数据 | 将未授权资产打入公开包 |
| Pairing / Sync | 设备配对、认证、cursor、缓存刷新和撤销 | 首版提供云端 Core |

## 3. 运行时拓扑

```text
┌────────────────────── macOS Host ───────────────────────┐
│ Desktop Shell / Electron Main / optional Swift helpers  │
│   ├─ Renderer (Vue + PixiJS + Live2D)                    │
│   ├─ Companion Core (Python, authoritative writer)      │
│   ├─ SQLite + FTS + asset store                          │
│   ├─ Perception Providers                               │
│   ├─ DSH Adapter → Companion DSH Runtime                 │
│   └─ REST / WebSocket API + Pairing Service              │
└───────────────────────┬─────────────────────────────────┘
                        │ paired encrypted local API
                        ▼
┌────────────────────── iPhone ───────────────────────────┐
│ SwiftUI Client                                           │
│   ├─ Live2D foreground renderer                          │
│   ├─ API / WebSocket client                              │
│   ├─ local cache + offline drafts                        │
│   ├─ Voice / Share / Notifications                       │
│   └─ Keychain pairing credentials                        │
└─────────────────────────────────────────────────────────┘
```

该图是逻辑拓扑，不要求每个逻辑模块都单独进程。Electron/Vue/PixiJS、Python Core 与可选 Swift helper 是 [ADR-0021](../decisions/0021-macos-ios-client-architecture.md) 的候选实现，不表示已经冻结。Core 为单一权威写入服务；Perception 是否独立进程以平台权限和故障隔离验证决定。iPhone 不直连 SQLite 或 DSH 私有接口，图中的 Voice/Share/Notifications 不自动成为 P0 承诺。

## 4. 一轮互动的责任流

1. 客户端提交输入和稳定 request_id。
2. Core 校验角色、适用的设备配对、会话代次和授权，提交用户消息/回合受理与 Outbox，再组装上下文。
3. DSH Adapter 将请求交给陪伴 DSH；DSH 管理模型流、工具和审批。
4. Core 校验生成结果并提交 assistant message 与对应 Outbox；流式 delta 可先展示为未完成内容，不代替正式提交。
5. 当前客户端显示文字，按已启用能力播放语音/动作，分别返回实际回执。文字提交不依赖 Avatar/Voice 成功。
6. Memory、Personality、Relationship、Goal 各自验证证据并独立提交或 no-op；涉及“已告知/已承诺/已完成”的结论还必须满足其送达、接受或执行证据，不能单凭生成文本推断。
7. 每次领域变更与自己的 Outbox 原子提交；iPhone 只同步获准投影。消息提交、投递完成、播放完成和用户已读分别记录。

用户打断回复不等同于取消已启动工具；工具状态以 DSH 回执为准。角色切换、设备撤销或权限撤回会使不匹配的迟到表现和数据请求失效。

## 5. 部署与数据边界

陪伴 DSH 使用独立 DSH_HOME、profile、工作目录、凭据域和插件集合。工作用 DSH 如需发送任务摘要，必须由用户配对的工作端 Host 适配器发送最小事件；不默认传输命令、提示原文、文件内容或工具输出。

SQLite 是 Mac Core 的本地业务权威数据源。iPhone 只保存最小化缓存和离线草稿。DSH 保留 Agent 执行轨迹。模型、录音、截图和 Live2D 资源放在资源目录，通过清单和摘要引用。向量索引、缓存和缩略图均为可重建派生数据。

## 6. 关键 ADR

- 产品与进程：0001、0002、0021
- 可靠状态：0003、0008、0009、0022、0023
- 认知与关系：0004、0010、0014
- 表现与环境：0005、0006、0018
- 权限与运行：0011、0015、0016、0017
- 交付与治理：0012、0019、0024、0025、0026、0027


## 7. 全局模块蓝图

本总览中的逻辑模块表是快速摘要。完整模块命名、分层、权威职责和首发范围以[全局模块地图](system-module-map.md)为准；模块 Accountable/Responsible 分工以[模块职责矩阵](module-responsibility-matrix.md)为准；依赖方向和禁止依赖以[模块依赖关系图](module-dependency-map.md)为准；现有规格覆盖情况以[模块规格索引](module-spec-index.md)为准。

后续新增或拆分模块必须使用[模块规格模板](module-spec-template.md)，同时更新 Feature Traceability、ADR 和验收矩阵。逻辑模块不自动成为独立进程；进程拆分必须由平台能力、权限隔离或故障隔离需求支持，并经 ADR/Spike 评审。
