# End-to-End Acceptance Matrix

**状态：Planned acceptance suite。** 所有场景在执行报告产生前均为 Planned；本文件不表示已实现或已通过。

| E2E ID | 场景 | 主要模块 | 关键验收 | 平台 |
|---|---|---|---|---|
| E2E-01 | 首次创建并呈现角色 | Identity, Policy, Asset, Avatar, Host | 角色可创建；可选权限可跳过；Avatar/DSH 降级准确 | macOS |
| E2E-02 | 日常聊天到视觉表达 | Conversation, Context, DSH, Avatar, Voice | 文字权威提交；表现独立回执；不强制成长 | macOS/iOS |
| E2E-03 | 共同经历到角色成长 | Experience, Memory, Persona, Relationship, Emotion, Goal | 各领域独立候选/提交/no-op；证据可追溯 | Mac Core |
| E2E-04 | 环境感知到主动搭话 | Perception, Policy, Proactive, DSH, Delivery | 观察不自动投递；Final Gate；静默有效 | macOS |
| E2E-05 | 记忆遗忘跨设备传播 | Memory, Index, Context, Sync, Pairing | tombstone 先行；缓存/cursor 原子应用；部分失败可见 | macOS/iOS |
| E2E-06 | 换装与表现恢复 | Asset, Policy, Presentation, Renderer, Sync | Preview 不提交；最新 generation 生效；失败保留旧衣装 | macOS/iOS |
| E2E-07 | 配对/离线/重连 | Pairing, API, Sync, Client | Mac 权威；pending_local；冲突不覆盖 | macOS/iOS |
| E2E-08 | 权限撤回与迟到结果 | Permission, Perception, Context, Proactive, Delivery | 旧 permission_version 被拒绝；清理 receipt 可追踪 | macOS |
| E2E-09 | 部分故障下的降级陪伴 | Core, DSH, Memory, Avatar, Voice, Sync | 可选模块故障不阻断文字主链 | macOS/iOS |

## E2E-01 至 E2E-09 关键测试

| Test ID | 输入/故障 | 预期结果 | 证据 |
|---|---|---|---|
| E2E-T01 | 创建角色时拒绝所有可选权限 | 角色可创建，未授权能力明确 unavailable | UI state + Core record |
| E2E-T02 | 创建后 Avatar 首帧失败 | 角色仍存在，静态 fallback 可用 | Renderer receipt |
| E2E-T03 | 对话中 Renderer 崩溃 | assistant message 正常提交 | Turn/Renderer trace |
| E2E-T04 | 对话产生无长期价值内容 | Memory no-op，不强制成长 | Candidate decision |
| E2E-T05 | 同一 Experience 重放 | Memory/Relationship/Goal 不重复结算 | event_id/inbox |
| E2E-T06 | 用户纠正事实后旧 Persona candidate 到达 | 旧候选 stale/rejected | version/provenance |
| E2E-T07 | Observation 通过但无用户价值 | Proactive silent/no-op | decision reason |
| E2E-T08 | DND 开启，普通 Character Goal trigger 到达 | 不投递 | policy decision |
| E2E-T09 | 撤权后迟到 Observation 到达 | 拒绝，不进入 Memory/DSH/Delivery | permission_version |
| E2E-T10 | Forget 操作时 iPhone 离线 | Mac tombstone 提交；客户端下次同步应用 watermark | sync receipt |
| E2E-T11 | Search index 重建期间发起检索 | 不返回 tombstoned 内容 | retrieval trace |
| E2E-T12 | 换装快速连续选择 A→B→C | 仅 C 当前 generation 可提交 | Renderer generation |
| E2E-T13 | 试穿衣装后取消 | Active Binding 不变 | binding version |
| E2E-T14 | iPhone 离线预览/申请换装 | 预览不提交；若获准离线排队则pending_local，不显示已应用 | client state |
| E2E-T15 | Pairing revoke 时 iPhone 离线 | Host 拒绝旧凭据；客户端下次连接清理 | auth result/cache receipt |
| E2E-T16 | 事件应用成功但 cursor 提交失败 | 本地事务回滚或幂等恢复，不跳过事件 | client DB transaction |
| E2E-T17 | DSH tool outcome unknown | 查询原 tool_call_id，不重复执行 | operation audit |
| E2E-T18 | Delivery accepted 但没有 displayed receipt | 不显示已展示/已读 | delivery receipt |
| E2E-T19 | Voice 不可用，text response 已提交 | 保留文字，不伪造口型/播放完成 | message/playback receipt |
| E2E-T20 | Memory service unavailable | 聊天可继续，明确记忆能力降级 | capability projection |

## 完成门槛

每个 E2E 测试需记录 Feature IDs、ADR、平台/OS、版本、前置数据、步骤、实际结果、日志/trace、测试状态和已知缺陷。Planned、Blocked、Passed、Failed 必须分开；没有实机或自动化证据不得标记 Passed。
