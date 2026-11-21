# P0 功能闭环与规格完整性矩阵

**状态：Proposed product-design baseline。** Feature Catalog 定义优先级/承诺；本矩阵检查每个 P0 功能是否同时具备用户行为、UI、接口/IPC、数据、权限、失败路径和验收。完整不等于已实现。

## 1. P0 Feature Coverage

| Feature ID | 功能 | 产品规格 | UI 入口 | API / IPC | 数据 | 失败/权限 | 验收 |
|---|---|---|---|---|---|---|---|
| ID-001 | 角色身份与生命周期 | [Identity](feature-specifications/ID-001-identity.md) | Character Studio | POST/GET/PATCH characters；归档/复制接口待定义 | Owner/Character/Actor | 跨 Owner、版本冲突、离线草稿 | ID-01..03 |
| DIA-001 | 文字聊天与历史 | [Dialogue](feature-specifications/DIA-001-dialogue.md) | macOS/iOS Chat | POST turns、GET 指定 turn、WebSocket；历史列表分页待定义 | Conversation/Turn/Message | DSH unavailable、断线、幂等 | API-01/02、UI-03 |
| DIA-002 | 插话、取消、失败恢复 | [Turn Control](feature-specifications/DIA-002-turn-control.md) | Composer/Timeline/Operation Status | POST cancel、GET turn/operation | Turn/Operation/Tool refs | Unknown 不重放副作用 | DIA-03/04 |
| MEM-001 | 记忆提取、检索、证据查看 | [Memory](feature-specifications/MEM-001-memory.md) | Memory Center | GET memories/detail | Memory/Evidence | scope 过滤、索引降级 | MEM-01/04 |
| MEM-002 | 纠正、遗忘、删除 | [Correction & Forgetting](feature-specifications/MEM-002-memory-correction-forgetting.md) | Memory Center | PATCH memory、POST forget、GET operation；Delete/分阶段回执待定义 | Versions/Tombstones/Derived refs | 清理部分失败、旧备份复活 | MEM-02/03、REL-02 |
| PER-001 | 前台应用/空闲观察 | [Perception](feature-specifications/PER-001-perception.md) | Permission Center/Pet Window | Perception IPC | Observation/Permission | OS 权限拒绝、provider 失效 | PRC-01/02、PER-03..06 |
| PER-002 | 用户授权屏幕理解 | [Screen Understanding](feature-specifications/PER-002-screen-understanding.md) | 一次性分享入口/Permission Center | Perception IPC | Temporary Resource/Observation | 敏感窗口、撤权竞态、Provider scope | PER-03..06 |
| PRO-001 | 主动决策与投递 | [Proactive](feature-specifications/PRO-001-proactive.md) | Pet Window/Proactive Settings | proactive-settings + internal engine | Trigger/Decision/Delivery | DND、Busy、Expiry、Cooldown、Consent | PRO-01..04 |
| AVA-001 | Live2D 角色表现 | [Avatar](feature-specifications/AVA-001-avatar.md) | Pet Window/Character Studio | avatar presentation + Renderer IPC | Asset Package/Binding/Generation | 资源失败、unsupported、权限/许可 | AV-01..05 |
| DEV-001 | iPhone 配对与同步 | [Device Sync](feature-specifications/DEV-001-device-sync.md) | Device Settings/iOS Companion | pairing challenges/pairings/events | Device/Installation/Pairing/Cursor | 撤销、Host Offline、cursor conflict | DEV-01/02 |

## 2. 统一 P0 用户状态要求

每个 P0 页面/组件按适用情况必须定义：
- Initial / Loading
- Ready / Empty
- Saving / Processing
- Offline / Host Unavailable
- Permission Denied / Revoked
- Conflict / Stale Version
- Partial Failure / Unknown Outcome
- Completed / Recoverable Failure

UI 不得把 accepted 说成 completed，不得把客户端缓存说成 Mac 权威状态，不得把推断候选说成已提交记忆/人格/关系。

## 3. 统一跨模块不变量

1. Owner/Character/Actor scope 在每次读取、写入、事件消费和上下文构建时验证。
2. 角色身份独立于模型、衣装、声音、DSH session 和设备。
3. 模型输出产生候选，不直接写入权威领域状态。
4. 权限按采集、外发、保存、记忆提取、主动投递分别检查。
5. 幂等键与 operation_id 稳定；Unknown 副作用只对账，不自动重放。
6. 遗忘/删除 tombstone 优先于派生索引、缓存和旧备份。
7. 主动行为在生成前和投递前各执行一次策略检查。
8. Avatar/Voice 的失败不得阻断文字对话。
9. iPhone 离线操作只形成 pending_local 草稿，不提交权威认知状态。
10. 任何关系值都不能授予工具权限、数据权限或当前同意。

## 4. 仍需产品/架构确认的事项

| 项目 | 当前状态 | 不应擅自假定 |
|---|---|---|
| 角色复制/归档/恢复与删除的公共 API | TBD；产品语义已写入 ID-001/相关删除规格 | 不把 archive 当 delete，不把 Use Case 当已注册端点 |
| 复制角色的数据范围 | 默认只复制身份/用户选定人设；更多范围需确认 | 不复制私人经历/关系/权限 |
| 对话插话策略 | 需区分停止生成与取消工具 | 不假设所有工具可取消 |
| 记忆自动晋升阈值 | TBD，需评测基线 | 不填写臆测置信阈值 |
| 屏幕理解采样/临时保存时间 | TBD，需权限/平台设计 | 不等同持续录屏 |
| 主动行为频率和冷却默认值 | TBD，需用户研究 | 不设未经验证的频率数字 |
| Avatar 动作能力 | 由资源 manifest 声明 | 不假设每个模型动作一致 |
| iPhone 缓存类别与保留期 | 待隐私/安全确认 | 不默认缓存全部记忆/成人内容 |
| P0 是否要求无语音时完整可用 | 当前文字路径必须完整；Voice 为 P1 Proposed | 不把 ASR/TTS 升为 P0 |
| P0 关系可视化范围 | Feature Catalog 当前 REL-001 为 P1 | 不将完整关系面板列为首发阻断 |
| 人格演化的首发范围 | GROW-001 Proposed / 优先级 TBD，见 [OD-001](../implementation/open-decisions.md#od-001) | 不因现有 API/追踪 ID 将其自动计入 P0 |

## 5. 设计完成定义

P0 功能达到 In Review 前，必须具备：
- 用户故事、正常流程和至少一个失败/权限流程；
- 组件/页面及状态规格；
- API/IPC/Event 的权威契约引用；
- 核心数据实体和约束；
- Feature ID 到验收 ID 的映射；
- 明确未决事项和决策人。

达到 Approved 仍需 Founder 或授权负责人确认；PR 合并和 CI 通过本身不代表产品批准。

## 6. P0 Feature 与端到端场景映射

| Feature ID | E2E 场景 | 关键跨模块链路 |
|---|---|---|
| ID-001 | E2E-01 | First Run → Identity → Asset/Policy → Avatar/Capability |
| DIA-001 / DIA-002 | E2E-02、E2E-09 | UI → API → Conversation → Context → DSH → Core Commit → UI/Renderer |
| MEM-001 / MEM-002 | E2E-03、E2E-05 | Experience → Evidence → Memory → Context/Index → Sync |
| PER-001 / PER-002 | E2E-04、E2E-08 | Permission → Observation → Trigger → Policy → Proactive |
| PRO-001 | E2E-04 | Trigger → Decision → Final Gate → Delivery Receipt |
| AVA-001 | E2E-01、E2E-02、E2E-06、E2E-09 | Presentation Coordinator → Asset Manifest → Renderer → Receipt |
| DEV-001 | E2E-05、E2E-07、E2E-08 | Pairing → Snapshot/Events → Client Transaction → Cursor/Cache |

端到端场景详细定义见 [End-to-End Scenario Catalog](../architecture/end-to-end-scenario-catalog.md)；API/IPC/Event 映射见 [E2E Contract Map](../architecture/e2e-api-ipc-event-map.md)。

