# 模块边界与数据写入所有权

全局模块 ID 与分层见[系统模块地图](system-module-map.md)；责任分工见[模块职责矩阵](module-responsibility-matrix.md)；依赖禁区见[模块依赖关系图](module-dependency-map.md)。本文件聚焦数据写入所有权，不重复定义完整模块目录。

本文把 ADR 中的职责整理为开发接口约束。若与 ADR 冲突，以已确认的 ADR 为准；提议事项需评审后才成为实现要求。

## 1. 唯一写入所有者

| 数据域 | 唯一写入者 | 其他模块如何请求变更 |
|---|---|---|
| Owner / Character / Actor | Identity Core | 身份命令 |
| Device / Installation / Pairing | Pairing Core | 配对命令 |
| 核心人格、习惯和人格版本 | Personality Service | 带证据的 evolution candidate |
| 原文消息与回合 | Conversation Service | Dialogue Coordinator |
| 事实、摘要、反思和索引状态 | Memory Service | memory candidate / correction |
| 关系状态与关系事件 | Relationship Service | relationship candidate |
| 短期情绪 | Emotion Service | emotion observation |
| 目标与承诺 | Goal / Commitment Service | 候选或用户明确输入 |
| 权限与授权版本 | Permission Service | 用户设置/OS 授权回调 |
| 调度任务 | Scheduler | create/update/cancel command |
| 资源清单与绑定 | Asset Manager | install/select/remove command |
| 主动决策与送达状态 | Proactive / Delivery Service | event + delivery receipt |
| DSH Agent 执行轨迹 | DSH | Adapter 只读/关联 |
| 感知原始临时数据 | Perception Provider | 按授权处理/清理，非角色权威状态 |
| 已接受的 Observation 记录 | Core 的 Observation 领域服务 | Provider 提交来源、授权版本与最小摘要/引用 |
| iPhone 缓存与本地草稿 | iOS Client | 本地存储；提交后由 Core 决定是否接受 |

上述业务 Service 是 Companion Core 内部的唯一领域写入者；“用户编辑”指用户命令经对应 Service 提交，不是另一个数据库写入者。模型输出只能产生候选，不能直接写 Core 数据库；工具由 DSH 在审批与产品授权通过后执行。候选的来源、证据、版本和幂等身份按领域 Schema 定义。iPhone 离线草稿不属于权威业务写入。

## 2. 进程边界建议

首版采用 macOS Desktop Shell、Renderer、Companion Core、陪伴 DSH 和 iPhone SwiftUI Client。Perception 可独立进程以满足 OS 权限和故障隔离；不要为每个逻辑模块启动独立微服务。Voice Provider 可作为 Core 管理的子进程或外部服务，按具体引擎决定。

## 3. 依赖方向

- macOS Renderer → Host 窄接口（Electron 候选使用 preload）→ Core public Use Case；传输待 IPC 决策。
- iPhone Client → paired HTTPS/WebSocket API → Core。
- Core → DSH Adapter interface → DSH SDK/profile。
- Perception → versioned event contract → Core。
- Core → semantic avatar command → 当前客户端 Renderer。
- Renderer → delivery receipt → Core。
- 所有模块 → shared contracts；不得反向依赖某个 UI 实现。

## 4. 必须避免的循环

1. DSH assistant 输出不能无条件触发新的主动对话。
2. Avatar 播放回执不能修改关系，只能作为已发生表现的证据。
3. 任务完成事件不直接增加好感或信任。
4. 记忆检索不能直接改变人格；反思候选需经 Personality Service。
5. 角色模型文件不能决定角色身份。
6. 权限提示被查看不等于授权。
7. 资源下载成功不等于许可允许分发。
8. 语音重播不创建新对话回合或重复结算关系。
9. iPhone 缓存更新不代表 Mac 权威状态已更新。
10. APNs 投递不等同于角色消息已在客户端显示或播放。

## 5. 故障隔离

- Renderer 崩溃：Core 保留已提交状态；重建窗口时查询当前角色和未完成投递。
- Core 崩溃：Main 显示恢复状态；DSH 工具结果以 DSH 为准，Outbox 和未结算回合恢复后对账。
- DSH 离线：角色档案和历史可读；Agent 对话不可伪装成功；用户输入可保留草稿。
- Perception 失效：关闭该来源，不影响手动聊天。
- Avatar 失效：文字仍可送达，回执标记表现失败。
- Voice 失效：保留文字；不自动重播已确认送达内容。
- Mac Host 离线：iPhone 进入 offline cache 模式，只能浏览允许缓存的数据和保存草稿。
