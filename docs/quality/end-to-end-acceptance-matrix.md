# End-to-End Acceptance Matrix

涉及跨设备配对或同步的用例待连接方式选定后另订产品验收。本机数据与权限用例继续适用。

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

## Neko 定制衍生用例

使用合成角色、消息、媒体和工具回执。以下新项目用例为 Planned，候选能力按现有功能优先级安排验证。[Neko 来源与既有实测](../evidence/neko-local/customization-audit.md)

| Test ID | 场景与步骤 | 通过条件 | 证据 |
|---|---|---|---|
| E2E-T21 | E2E-02 · 生成时先清显示，再另行清当前上下文。重启 Host、切换模型、重新连接。 | 清显示后模型仍可继续当前对话。清上下文产生新代次，历史仍可看，旧流式输出和归档原文均未自动回填到近期窗口。 | 会话代次、清空边界、消息 ID、ContextManifest |
| E2E-T22 | E2E-05 · 创建同文不同 ID 的消息和关联录音。先提交含一条旧版本的选择，再以有效集合提交，丢回执后调换顺序重试。 | 首次整批拒绝。有效批次只产生一个 operation，未选同文消息仍可读。处理期间的一处故障可按原操作恢复，目标原文、关联回放和模型近期上下文已失效。 | 目标版本、operation ID、消费者回执 |
| E2E-T23 | E2E-05/07 · iPhone 缓存旧消息后离线，在 Mac 删除；随后 iPhone 重连，并恢复删除前的备份。 | Mac 提交后屏蔽新读取并提示仍待设备确认；iPhone 重连原子清理消息、预览、媒体引用与游标，恢复先应用更高水位再开放检索。 | 同步回执、缓存事务、恢复水位 |
| E2E-T24 | E2E-03/09 · 同一问题命中原文及整理后的记忆，分别让两路超时，之后切换向量编码并重建索引。 | 两路正常时返回各自有效证据和来源。一侧失败只降低对应结果。旧编码向量及已撤回来源不被命中；关键词降级可辨识。 | 检索状态、来源版本、索引代次 |
| E2E-T25 | E2E-04 · 从离席状态触发普通搭话，再在用户在线时启动生成并使用户离席。随后独立触发一次角色输出和一次真实用户活动。 | 已离席时不进入生成，途中离席时无文字、语音或邀请。角色输出不更新用户活动，真实活动后按当前门禁重新评估，过期或重复候选不补发。 | 活动状态、抑制阶段、投递回执 |
| E2E-T26 | E2E-02/09 · 用两个同名但类型不同的工具目标，依次发送追问、否定和「再试试」，并模拟外部写操作结果未知。 | 明确类型与目标保留，否定操作不执行，跨角色任务引用被拒绝。未知写操作查询原回执，副作用执行次数不增加。 | 计划参数、授权结果、工具回执 |
| E2E-T27 | E2E-08 · 聊天镜像先返回失败，真实采集方稍后提交回执。复跑时先撤权，再关闭情境提示并测试获准手动读屏。 | 合法采集方可正常完成，撤权后迟到结果被丢弃。情境提示消失，持有独立授权的手动入口仍能使用。 | 采集方与请求 ID、权限版本、UI 状态 |
| E2E-T28 | E2E-02/09 · 候选语音覆盖长回复、跨日重播、倍速、首段前断开、部分音频后断开、重试时打断。 | 实时与重播互斥且单路输出，倍速保持音高和尾音。仅满足条件的空音频有一次恢复尝试。部分音频按实际状态保留，打断后没有旧音频或口型恢复。 | 播放回执、归档状态、打断和首声时间 |
| E2E-T29 | E2E-02 · 按日期、关键词和发言人分页浏览含同一时间戳的消息。跳转原文后返回，过期一张测试附图。 | 分页无重复或漏项，返回保留定位。到期后图片不进入模型请求，历史仍可显示获准附件凭据。 | 游标、消息 ID、附件过期状态 |
| E2E-T30 | macOS · 让桌宠缩小并移到另一显示器；验证自启动、进度唤出、取消聊天窗口导航。 | Hit area 可操作，菜单未越过屏幕工作区。候选静默启动模式在唤出后可见进度。取消导航后各聊天窗口仍能更新，同一事件在每个窗口只显示一次。 | 多屏记录、安装态窗口及连接轨迹 |

## 完成门槛

每个 E2E 测试需记录 Feature IDs、ADR、平台/OS、版本、前置数据、步骤、实际结果、日志/trace、测试状态和已知缺陷。Planned、Blocked、Passed、Failed 必须分开；没有实机或自动化证据不得标记 Passed。
