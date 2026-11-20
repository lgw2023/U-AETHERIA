# 模块边界与数据写入所有权

本文把 ADR 中的职责整理为开发接口约束。若与 ADR 冲突，以已确认的 ADR 为准；提议事项需评审后才成为实现要求。

## 1. 唯一写入所有者

| 数据域 | 唯一写入者 | 其他模块如何请求变更 |
|---|---|---|
| Owner / Character / Actor | Identity Service | Core command |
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
| 感知原始事件 | Perception Service | Core 验证并归档获准摘要 |

模型输出只能产生候选，不能直接写数据库或执行文件操作。每个候选包含 source_event_id、evidence_refs、expected_version 和 idempotency_key。

## 2. 进程边界建议

首版采用 Electron Main、Renderer、Companion Core、陪伴 DSH 四个运行主体。Perception 可独立进程以满足 OS 权限和故障隔离；不要为每个逻辑模块启动独立微服务。Voice Provider 可作为 Core 管理的子进程或外部服务，按具体引擎决定。

## 3. 依赖方向

- Renderer → Main preload API → Core public API。
- Core → DSH Adapter interface → DSH SDK/profile。
- Perception → versioned event contract → Core。
- Core → semantic avatar command → Renderer。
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

## 5. 故障隔离

- Renderer 崩溃：Core 保留已提交状态；重建窗口时查询当前角色和未完成投递。
- Core 崩溃：Main 显示恢复状态；DSH 工具结果以 DSH 为准，Outbox 和未结算回合恢复后对账。
- DSH 离线：角色档案和历史可读；Agent 对话不可伪装成功；用户输入可保留草稿。
- Perception 失效：关闭该来源，不影响手动聊天。
- Avatar 失效：文字仍可送达，回执标记表现失败。
- Voice 失效：保留文字；不自动重播已确认送达内容。
