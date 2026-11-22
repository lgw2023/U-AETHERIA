# U-AETHERIA End-to-End Interaction Contract

**状态：Proposed cross-module contract**  
**范围：** macOS Companion Host、iPhone 配对客户端、Companion Core、DSH、Perception、Avatar/Asset、Voice（P1）、Sync/Delivery。  
**权威来源：** Feature Catalog、ADR、OpenAPI、Protocol Registry、各模块规格。本文件定义模块协作，不替代各领域的数据契约。

## 1. 总体原则

1. Mac Core 是首版角色认知和业务状态的唯一权威写入者；iPhone 保存受限缓存和离线草稿。
2. UI 发送命令/意图并消费投影，不直接修改领域数据或访问 Core 私有数据库。
3. DSH 是 Agent 执行运行时；它输出生成结果、工具状态和候选，不拥有角色记忆/人格/关系。
4. Perception 只提交经过授权的最小 Observation；Observation 不自动成为 Memory 或主动消息。
5. Avatar Renderer 只消费语义表现意图与资源能力；表现回执不修改人格/关系。
6. Domain Event 是已提交事实；Observation/Receipt 记录来源报告，仍需验证。Command 是执行请求；Projection 是只读视图；Receipt 不自动证明用户已读或所有阶段成功。
7. 每条跨模块流程必须携带足够的 correlation、scope、version、expiry 和 idempotency 信息。
8. 任何流程可在明确节点 no-op、suppress、defer 或 degrade；不要求每个模块都参与每次互动。

## 2. 协作对象与语义

| 对象 | 语义 | 生产者/权威方 | 消费者约束 |
|---|---|---|---|
| Command | 请求某模块执行动作 | 调用方，经 API/IPC 认证 | 不等于执行成功 |
| Domain Event | 已提交的领域事实 | 对应领域唯一写入者 | 按 event_id 幂等消费 |
| Projection | 某消费者可见的只读状态 | 对应领域服务/Core | 不反向写回权威状态 |
| Operation | 可查询的异步操作 | 接收命令的权威执行方 | Unknown 必须对账 |
| Receipt | 执行方对实际结果的回报 | Renderer/Delivery/DSH/Sync 等 | 区分 accepted、started、completed、displayed、played |
| Context Snapshot | 单一回合使用的版本化认知快照 | Context Orchestrator | 过期/权限变化后失效 |
| Capability Manifest | 资源或平台支持能力声明 | Asset Manager/Platform | 声明能力不等于权限或资格 |

## 3. 关联标识

跨模块请求按需携带：
- request_id：同一次逻辑 API/IPC 请求的稳定追踪 ID，网络重试沿用；
- correlation_id：跨模块业务流程关联；
- causation_id：直接触发当前事件/命令的上游 ID；
- event_id：稳定事件身份；
- operation_id：异步操作身份；
- turn_id / conversation_id：对话上下文；
- owner_id / character_id / actor_id / subject_actor_id / scope_id：数据主体和可见范围；
- permission_version / policy_version：授权与策略快照；
- expected_version：乐观并发控制；
- idempotency_key：命令重试身份；
- generation：异步上下文、Renderer 或媒体输出代次；
- expires_at：时效边界。

禁止将 cursor、sequence_no、generation 或 display name 当作 event_id、character_id 或 idempotency_key。

## 4. 权威写入者

| 数据域 | 唯一权威写入者 | 其他模块允许做什么 |
|---|---|---|
| Character / Actor Identity | Identity Core | 读取 Identity Projection、提交身份命令 |
| Conversation / Turn / Message | Conversation Core | DSH 返回候选/执行状态；UI 提交用户命令 |
| Experience / Memory / Evidence | Experience/Memory Core | Perception/DSH 提供带来源候选 |
| Persona Version / Field Policy | Personality Core | 用户提交显式编辑命令；Reflection 提出候选 |
| Relationship State | Relationship Core | Memory/Conversation 提供来源证据 |
| Emotion Projection | Emotion Core | Behavior/Dialogue 提供输入事件 |
| Goal / Commitment | Goal Core | Scheduler/Proactive 消费到期/状态 |
| Permission / Consent / Distribution Decision | 对应 Policy/Consent Core | 模块申请判定并消费结果 |
| 已接受的 Observation | Core Observation 服务 | Perception Provider 采集临时数据并提交受控最小记录 |
| Proactive Decision / Delivery | Proactive / Delivery Core | DSH 提供候选，Client 返回实际回执 |
| Asset Package / Manifest | Asset Manager | Renderer 读取校验后的资源 |
| Active Presentation Binding | Core Presentation Binding | Renderer 返回首帧/播放回执 |
| Pairing / 服务端同步进度 | Pairing/Sync Core | iPhone 原子应用缓存与本地 cursor，再报告已应用进度；不直接写服务端记录 |
| Context Snapshot | Context Orchestrator | DSH 消费当前回合投影 |

## 5. 端到端场景协作矩阵

| 场景 | 触发入口 | 必须参与 | 可选参与 | 最终权威结果 |
|---|---|---|---|---|
| 首次创建角色 | macOS First Run | UI、API、Identity、Policy、Asset | DSH setup、Pairing | Character Created |
| 日常聊天 | macOS/iOS Chat | API、Identity、Conversation、Context、DSH、Persistence | Memory、Avatar、Voice | Message/Turn Commit |
| 长期成长 | 已提交互动/授权观察 | Experience、Memory、Policy | Personality、Relationship、Emotion、Goal | 各领域独立提交或 no-op |
| 主动搭话 | Trigger | Proactive、Policy、Delivery | Perception、Scheduler、DSH、Avatar、Voice | Delivery Decision + Receipt |
| 记忆遗忘 | Memory Center | Memory、Policy、Operation、Index/Cache invalidation | Sync、DSH Context rotation | Tombstone + verified cleanup receipts |
| 换装 | Appearance Studio | Asset Manager、Policy、Presentation Binding、Renderer | Sync | Active Binding receipt |
| Mac/iPhone 同步 | Client connect | Pairing、API、Sync、Persistence | UI Conflict Resolver | Client cache + cursor commit |
| 权限撤回 | Settings/OS callback | Permission、相关 Provider、队列/Context/Delivery | Sync/Client cleanup | New permission version + cleanup status |

## 6. 日常对话协作契约

1. UI 提交 turn command，携带 request_id、idempotency_key、character_id 和当前会话信息。
2. API 从认证主体解析 owner/device，不信任客户端自报 owner_id。
3. Identity/Pairing/Permission 校验角色、设备和当前能力。
4. Conversation 持久化用户消息和 turn；事务提交后发出受理事件。
5. Context Orchestrator 构建当前权限、主体、人格、记忆和边界快照。
6. DSH Adapter 调用 DSH；工具请求按独立审批与副作用策略执行。
7. Core 校验生成结果并提交 assistant message；DSH 输出不能直接写记忆或人格。
8. UI 接收文本流和状态；Avatar/Voice 分别执行表现/播放并返回实际回执。
9. 回合结束后 Memory 可产生候选；其他成长模块可独立 no-op。
10. 断线恢复查询原 turn/operation，不重新创建未知副作用。

业务 Message/Turn Commit、各通道 Delivery Receipt、用户接受与现实任务完成是四种不同证据。对话持久化不等待 Avatar/Voice；承诺或关系推断按所属领域另行验证送达、接受与事实，不从 completed 字面推断全部完成。

## 7. 成长协作契约

Conversation/Observation 的已提交事件先形成 Experience 和 Evidence。Memory、Personality、Relationship、Emotion、Goal 各自接收可用投影并独立判定是否变化。每个候选均需验证主体、scope、证据、版本、授权和用户编辑状态。不得以一次模型输出同时直接写入五个领域。

成长模块不要求强同步完成。对话消息可以先提交，记忆/人格候选稍后处理；UI 应明确显示“记忆处理中/候选待确认”，不能把未完成候选伪装成已记住。

## 8. 表现协作契约

Core 只输出 semantic state/intent。Presentation Coordinator 查询 active binding 和 manifest，决定动作/表情/注视/口型通道与优先级，再向 Renderer 发命令。Renderer 回执只更新表现状态。用户 Stop/Still、安全停止、角色切换或 generation 变化使旧命令失效。资源失败时使用静态立绘/占位，文字对话继续。

## 9. 平台边界

- macOS Host：权威 Core、数据库、Perception Provider、DSH Adapter、Asset Manager、桌宠窗口和本地资源。
- iPhone：配对 API 客户端、前台 UI、有限资源缓存、受限本地草稿。
- iPhone 不直接访问 Mac 数据目录、SQLite、DSH Runtime 或 Perception Provider。
- 离线草稿不成为权威认知数据，未发送草稿在重连后仍保留本地。只有用户已明确提交且获准离线排队的命令才以原 idempotency identity 恢复，并做适用的版本和权限检查。
- Pairing revoke 后 Host 立即拒绝后续请求；离线设备在下次可达时清理缓存。

## 10. 跨模块变更门槛

任何新增跨模块功能必须说明：触发源、命令、领域事件、Projection、权威写入者、关联 ID、scope、permission/policy version、幂等键、过期时间、错误/Unknown 处理、UI 状态、验收 ID 和兼容性影响。
