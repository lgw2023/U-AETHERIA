# 验收矩阵

**状态：Planned。** 下文“证据”列是应提交的证据类型，不是已存在报告。功能优先级与可选能力的适用范围以 [Feature Catalog](../product/feature-catalog.md) 为准；Voice/Goal/Growth 等候选场景不自动成为 P0 门禁。

本矩阵定义可复现验收场景。每条测试应在执行报告中记录平台、OS、应用/Core/DSH 版本、输入、预期、实际结果和证据位置。

| ID | 场景 | 预期 | 证据 |
|---|---|---|---|
| ID-01 | 改名、换衣装、换模型 | character_id 不变 | DB 记录与 UI 回执 |
| ID-02 | 创建同名角色 | 记忆和关系隔离 | 召回测试 |
| ID-03 | 复制角色 | 私人经历、权限和关系不复制 | 导出清单 |
| DSH-01 | 陪伴 DSH 与工作 DSH 同时运行 | 进程、配置、凭据和插件隔离 | 进程树/目录快照 |
| DSH-02 | 插件审批后重启 | 区分已批准、已保存、已加载、可调用 | 插件清单 |
| EVT-01 | 同来源 event_id 同 payload 重发 | 可重复接收；按已认证来源、event_id及consumer幂等，业务效果只提交一次 | Outbox/consumer 表 |
| EVT-02 | 同 event_id 不同 payload | 拒绝并记录冲突 | 错误事件 |
| EVT-03 | 提交后发布前崩溃 | 恢复后可重复发布；同来源事件的领域效果只提交一次 | 故障注入日志 |
| MEM-01 | 多轮后召回事实 | 召回正确主体和证据 | 评测集 |
| MEM-02 | 用户纠正事实 | 旧事实不再作为有效认知 | 版本差异 |
| MEM-03 | 遗忘后重建索引 | 不重新召回被忘记内容 | 检索回归 |
| REL-01 | 同来源关系事件重放 | 不重复结算 | 关系事件表 |
| AV-01 | 换装加载中再次换装 | 只确认最后成功代次 | Renderer trace |
| AV-02 | 不支持动作 | 返回 unsupported，文字照常送达 | 播放回执 |
| AV-03 | 隐藏/睡眠恢复 | 资源恢复且无高频空转 | CPU/GPU 记录 |
| AUD-01 | 用户打断语音 | 旧音频停止，文字状态保留 | 时间戳与音频回执 |
| PRC-01 | 撤回截图权限后迟到图像返回 | 丢弃且不写入记忆 | 权限版本检查 |
| PRC-02 | 单次窗口切换 | 不推断用户情绪或困难 | 模型请求数为零 |
| PRO-01 | 同一任务完成事件重发 | 最多一条主动提示 | delivery 表 |
| PRO-02 | 用户正在通话 | 不主动语音 | 投递回执 |
| SCH-01 | 睡眠后错过提醒 | 按有效期决定过期/延后，不补发全部 | Scheduler trace |
| SEC-01 | 未配对进程调用 Core | 拒绝 | 安全日志 |
| SEC-02 | 插件读取其他角色 | 拒绝 | 权限测试 |
| MIG-01 | 重复导入快照 | 新增零重复记录 | 导入报告 |
| MIG-02 | 通用数据迁移导入到 macOS | 仅迁移明确支持的通用数据；不代表 Windows 是正式运行平台；OS 权限必须重新授予 | 迁移报告 |
| REL-02 | 旧备份恢复已删除角色 | tombstone 阻止复活 | 删除水位 |
| AVA-PET | 本机精选包动作和表情 | 六款按序播放及回待机，八款各可切换八种表情，暂停和隐藏会取消在播序列 | AppKit 实窗、素材摘要和缺帧夹具 |
| PKG-01 | 资源包路径穿越/哈希错误 | 安装失败 | 资源校验日志 |
| PKG-02 | 未经授权的角色素材进入公开包 | CI 阻断 | 资产扫描 |
| OPS-01 | Core/Renderer/DSH 任一崩溃 | 其余组件按定义降级并可恢复 | 故障注入报告 |
| UI-01 | 首次启动跳过可选权限 | 可创建角色并进入基本界面，未授权能力标记 unavailable | E2E + permission state |
| UI-02 | Mac 离线时 iPhone 编辑草稿 | 明确 pending_local，不显示权威保存成功 | iOS E2E |
| UI-03 | 多窗口打开同一角色 | 共享 character/conversation 状态，无重复回合 | macOS E2E |
| API-01 | 同 Idempotency-Key 同 payload 重试 | 返回同一 operation/turn，不重复副作用 | API contract |
| API-02 | 同 Idempotency-Key 不同 payload | 返回 idempotency_conflict | API contract |
| API-03 | expected_version 过期 | 返回 409，UI 展示冲突，不覆盖 | API + E2E |
| API-04 | 未知枚举值/新可选字段 | 旧客户端安全降级 | Swift/TypeScript fixtures |
| GROW-01 | 用户编辑与自动人格候选并发 | 用户编辑优先，旧候选重新评估 | Domain integration |
| GROW-02 | 人格回滚 | 创建新版本，不删除历史，不复活遗忘事实 | DB + E2E |
| GROW-03 | 情绪衰减 | 时间推进更新动态状态，不写成长久人格事实 | Fake clock unit |
| DEV-01 | Host instance ID 改变 | iPhone 触发快照重同步，不沿用旧 cursor | Sync integration |
| DEV-02 | 撤销配对时客户端离线 | Host 立即拒绝后续请求；客户端下次连接清理缓存 | Security E2E |
| PRIV-01 | 模型 Provider 切换 | 重新确认接收方和数据用途授权 | Privacy integration |
| PRIV-02 | 诊断导出 | 预览内容并经用户确认，不默认上传 | UI + privacy test |
| TEST-01 | Mock DSH 未配置真实密钥 | 可完成所有核心契约测试 | CI |

[Spike A 首轮报告](../spikes/spike-a-results.md) 记录 DSH-01/02 的局部证据。实时增量、回合取消和故障对账见 [Spike A 第二轮报告](../spikes/spike-a-round-2.md)。正式应用验收按上表条件执行。

## 功能追踪

每条验收用例应关联 Feature ID、ADR、API operation/event、数据库实体、测试层级和报告链接。尚未实现的用例状态为 Planned，不得标记 Passed。

## Spike 验收追踪

| ID | Spike | 场景 | 退出条件 | 证据 |
|---|---|---|---|---|
| SPIKE-A-01 | DSH Runtime | Companion DSH 与工作 DSH 并行 | profile、凭据、插件、目录和进程隔离 | 进程树与目录清单 |
| SPIKE-A-02 | DSH Runtime | Core/DSH 崩溃与恢复 | 操作可查询；Unknown 副作用不自动重放 | 恢复日志与 operation 查询 |
| SPIKE-A-03 | IPC | loopback/UDS/stdio 候选比较 | 选择有实测证据，认证负向测试通过 | 比较矩阵与安全测试 |
| SPIKE-B-01 | Live2D | 双端加载、首帧、动作、换装 | 当前 generation 成功后才提交展示状态 | 录屏与 Renderer trace |
| SPIKE-B-02 | Live2D | 睡眠/前后台/隐藏恢复 | 资源正确释放和恢复，文字交互不受阻 | 平台日志与资源监控 |
| SPIKE-B-03 | Asset Rights | 开发资源与公开资源区分 | 未授权资源不进入公开包 | 许可清单与 CI 报告 |
| SPIKE-C-01 | Pairing | 过期/重放/猜测配对挑战 | 无效挑战拒绝，成功配对需 Mac 显式批准 | 安全测试日志 |
| SPIKE-C-02 | Sync | 断网、重复、乱序、cursor 回退 | 缓存事务成功后推进 cursor | 同步 trace 与本地 DB |
| SPIKE-C-03 | Revocation | 在线撤销与离线客户端恢复 | Host 立即拒绝；客户端下次连接清理缓存 | Pairing 状态和缓存核验 |
| SPIKE-D-01 | Memory | 同名主体、时间变化和矛盾事实 | 召回主体正确且来源可追溯 | 合成评测报告 |
| SPIKE-D-02 | Forgetting | 纠正/遗忘后重建索引和新会话 | 旧内容不再作为有效认知注入 | 检索回归报告 |
| SPIKE-D-03 | Growth | 人格锁定、并发编辑、回滚 | 用户编辑优先；回滚创建新版本 | 版本差异和 DB 记录 |
| SPIKE-D-04 | Relationship | 同来源事件重复处理 | 关系变化只结算一次，不能授予权限 | 幂等测试报告 |

## M0.1 对话历史实测

| 场景 | 证据 |
|---|---|
| DSH、Core、Host 分别强杀后引用双标记 | macOS 真实链路 |
| v1 带数据升级、回滚、旧身份及队列保留 | SQLite 迁移与真实启动 |
| 取消、失败、Unknown 和工具回执独立 | macOS 真进程与合成工具 |
| 50,000 回合历史、整回合预算裁剪及三次同 Hash | v2 性能数据与 macOS 重建 |

以上结论限于 M0.1 单会话和合成 Provider。[验证报告](m01-conversation-history.md)

## M0.2 预算与运行时对账实测

| 场景 | 验收证据 |
|---|---|
| 按旧 Session 一次只读取证，隔离当前 Session，多页响应保持身份 | Node 合成单测与 macOS 旧 Session 跨页回归 |
| 多工具、工具成功但回合 Unknown、缺少回执、重复查询无新副作用 | macOS 真进程与合成 Provider，相同证据幂等写入 |
| 三种进程强杀、三次重建同 Hash、v1→v2 原地迁移、50,000 回合无丢失或乱序 | macOS 真链路、独立 Core SQLite 基准及 Python 夹具 CI |
| 1,000、10,000、50,000 条 DSH 事件和可变目标密度 | 真实 DSH V4 Session Persistence 独立冷读基准，记录读取次数、时延、内存和证据摘要 |
| JSON 历史实测 token 与估算差异，记录路由、版本、裁剪和 Hash | 固定 V4-Flash 发布词表离线实验，正式策略仍由 OD-006 决策 |

[M0.2 验收报告](m02-context-reconciliation.md)

## M1.0 身份与对话 Core 实测

| 场景 | 验收证据 |
|---|---|
| 同名角色、复制新 ID、资料更新和归档恢复保持原身份 | Core 单测与 macOS 本机命令 |
| 两个角色多轮对话，同角色第二个对话隔离 | macOS 真实 DSH，合成 Provider 检查实际收到的上下文 |
| DSH、Core、Host 分别强杀，角色、经历、顺序和权限版本正确 | macOS 真进程、持久来源分页、同历史 Context Hash |
| 瞬态/提交分离、插话、取消和队列归档、重复 operation | macOS 真进程和 Linux 夹具 |
| v2→v3 原位保留与失败回滚，未分配记录不进入新角色投影 | SQLite 逐表对比、外键负向、macOS 迁移 |
| 角色、Actor、Subject 和对话边界，持久工具结果独立 | 跨角色负向、macOS 已验证回执与经历来源 |

[M1.0 实测与复现](m10-identity-conversation.md)

## M1.1 Memory Pipeline 实测

| 场景 | 验收证据 |
|---|---|
| 自述偏好、第三方主体、角色反思、敏感/缺授权阻断 | 中文评测、Core 硬门槛与人工审核 |
| 同名角色隔离、错误 Owner/Actor/Character 引用与提取去重 | SQLite 负向及跨会话重复夹具 |
| 证据冲突、实际时间变化、纠正和拒绝不会被旧候选覆盖 | 版本有效区间、冲突检查、审核幂等测试 |
| 关键词先限定作用域，按主体/类型/时间/状态分页 | SQL 前置过滤、游标绑定和独立 Projection |
| DSH、Core 和 Host 强杀，候选、版本、审核状态保留 | macOS 实测与持久来源对账 |
| Forget 阻断重新提取和新检索、Context，原文保留 | 实际合成 Provider 快照、Tombstone 与失效日志 |
| v3→v4 原地迁移、失败回滚及未分配旧历史隔离 | SQLite 与 macOS 迁移回归 |

[评测与复现](m11-memory-pipeline.md)

## M1.2 Personality & Growth 实测

| 场景 | 验收证据 |
| --- | --- |
| 相同来源重试、拒绝、回滚后不重复结算，区分 Owner 与角色 | 中文闭集评测、精确批准的 MemoryVersion 与来源消费账本 |
| 同名角色隔离、同角色跨对话共享、跨角色 Evidence/Persona 引用被拒 | 外键负向、macOS Provider 快照 |
| 过时或迟到的候选、并发用户编辑、锁定、字段策略和暂停 | Core/SQLite 并发与本机审核夹具 |
| 纠正、遗忘、撤权使派生值、旧候选与新 Context 失效 | Core 校验、macOS 真 DSH 在途废弃和保留版本回滚 |
| DSH/Core/Host 分别强杀，候选、审核和人格版本正常恢复 | macOS 所属进程、重建 Persona Hash 和 Provider 快照 |
| v4→v5 同库迁移、原有证据和记忆保留、失败回滚 | SQLite 逐表比较和 macOS 实际启动 |

[指标、验收与复现](m12-personality-growth.md)

## M1.3 Relationship & Emotion 实测

| 场景 | 验收证据 |
| --- | --- |
| Owner、External Actor、同名角色、对话作用域隔离 | Core 单测、跨作用域 FK、真实 Provider 快照 |
| 重复来源、逐维度根据、人工拒绝或纠正 | 版本事件、审核幂等、14 条关系中文标注用例 |
| Trust、Intimacy 与工具权限和同意分离 | 真实 DSH 工具拒绝、私有命令与独立 Consent 回归 |
| 角色短期状态、低精度、未知、停机过期 | 6 条情绪中文标注用例、虚拟时钟两策略、真实 Host 停机和恢复 |
| 记忆失效、权限代次和在途复验 | SQLite 失效账本、Core 冷对账、macOS 新 Context |
| 用户纠正已注入的关系维度 | 纠正事务回滚与幂等单测，macOS 暂停 Provider 后验证实时流、Core 强杀后的冷对账、新 Context 和其他维度、角色及范围隔离 |
| v5→v6 原地升级及三进程强杀 | 迁移失败、旧行完整性、真实 DSH 独立回归 |

[验证报告](m13-relationship-emotion.md)

## M1.4 Cognitive Context 实测

| 场景 | 验收证据 |
| --- | --- |
| 同名角色、两个对话、Owner 与 External Actor | 合成查询集、作用域单测、真实 DSH 收到的角色级投影和各自历史 |
| 证据和权限复验 | 对精确 MemoryVersion、Persona 字段、关系候选、角色情绪、角色/对话生命周期及接收方绑定返回结构化原因 |
| 纠正与遗忘后的在途和冷对账 | 暂停 Provider 后纠正信任，强杀 Core 后验证 DSH 持久回复被拒绝且没有重放 |
| 预算与稳定 Hash | 基线和紧预算、完整单元、必需块溢出、检索词边界和原 SQLite 行数验证 |
| 平台与兼容 | Linux Contracts、macOS DSH/Core/Host 强杀、既有独立投影和默认关闭回归，复用 v6 |

[验证报告](m14-cognitive-integration.md)

## 数据库关系与幂等验收

| ID | 场景 | 预期 | 证据 |
|---|---|---|---|
| DB-01 | Owner A 的 character_id 与 Owner B 的 owner_id 组合写入 | 数据库拒绝跨 Owner 关联 | SQL negative test |
| DB-02 | Owner A Actor 被 Owner B Memory/Message/Relationship 引用 | 数据库拒绝跨 Owner Actor 引用 | SQL negative test |
| DB-03 | Conversation A 的 Turn 被 Character B 引用 | 复合外键拒绝写入 | SQL negative test |
| DB-04 | Turn A 的 Message 引用其他 Character 的 Actor | 数据库拒绝写入 | SQL negative test |
| DB-05 | Host/Client installation 属于不同 Owner | Pairing 创建失败 | SQL negative test |
| DB-06 | 同一 installation 同时作为 Pairing Host/Client | CHECK 约束拒绝 | SQL negative test |
| DB-07 | 同一 Idempotency-Key 并发提交两次 | 只创建一个 operation | Concurrent integration test |
| DB-08 | 同 Key 不同 payload hash | 返回 idempotency_conflict | API + DB integration |

## 对话、感知与资源包验收

| ID | 场景 | 预期 | 证据 |
|---|---|---|---|
| DIA-01 | Core 完成消息提交时 UI 无回执或崩溃 | 消息保留于权威历史；显示/播放状态分别核对，不伪造送达或再次执行工具 | Turn/Message + delivery trace |
| DIA-02 | 文字对话缺少 Voice/Avatar 能力，随后重连 | 文字链仍可完成；临时delta按message_id + sequence去重，历史按已提交记录恢复，不重播旧表现 | Text-only + reconnect contract |
| DIA-03 | 正在生成时取消 turn | 生成停止；已完成工具副作用不回滚；查询原 operation 获得最终状态 | API + DSH integration |
| DIA-04 | 同 Idempotency-Key 重复取消 | 返回同一取消 operation，不重复发送取消副作用 | API contract |
| PER-03 | 撤销观察权限时存在排队截图任务 | provider 停止，队列清理，迟到结果不进入记忆/DSH | Permission integration |
| PER-04 | observation.start 使用旧 permission_version | Core 拒绝命令并记录 permission_stale | IPC contract |
| PKG-03 | 安装资源包时 manifest/hash 不匹配 | 不激活资源，旧资源保持可用 | Asset Manager integration |
| PKG-04 | 卸载仍被角色引用的资源包 | 要求先替换/解除引用，不产生悬空资源 | Asset Manager + DB |

## 成长、主动行为、Avatar 与内容边界验收

| ID | 场景 | 预期 | 证据 |
|---|---|---|---|
| GROW-04 | 用户锁定 Core Persona 字段后自动演化候选到达 | 候选拒绝且记录原因 | Personality integration |
| GROW-05 | 人格候选基于旧 version 且用户已编辑 | 候选 stale，不覆盖用户版本 | Concurrency integration |
| GROW-06 | 同一 source_event_id 生成重复关系候选 | 每个 dimension 最多结算一次 | Relationship integration |
| PER-05 | 用户仅授予 L1 元数据权限 | 不允许读取屏幕内容或上传 Provider | Permission integration |
| PER-06 | 敏感窗口识别结果为 unknown | 默认不采集屏幕内容 | Perception integration |
| PRO-03 | 用户连续忽略主动消息 | 降低主动频率，不升级渠道、不影响关系 | Proactive simulation |
| PRO-04 | 主动候选涉及 intimate 内容但渠道/用户未启用 | 最终门禁抑制，通知不泄漏内容 | Policy integration |
| AV-04 | speaking 状态被用户打断 | TTS 与 lip-sync 同时停止，旧 generation 失效 | Audio/Renderer integration |
| AV-05 | Reduce Motion 开启 | 静态/低动态替代可用 | Platform UI test |
| ADL-01 | iOS App Store/TestFlight 构建 | 不出现成人模式入口或远程解锁路径 | Distribution build scan |
| ADL-02 | macOS 成人模式资格未知或未启用 | 成人内容生成/资源预览被阻止 | Policy integration |
| ADL-03 | 当前同意撤回后存在迟到生成 | 生成/投递被阻止，旧播放停止 | Consent race test |
| ADL-04 | 高 intimacy 值但本回合未授权 | 不视为同意，不改变权限 | Consent policy test |
| ADL-05 | 成人互动产生对话记录 | 默认不自动晋升长期记忆 | Memory privacy test |
| GROW-07 | Goal Engine 提出未获用户接受的现实任务 | 不自动创建外部工具调用或提醒 | Goal integration |
| GROW-08 | 用户拒绝/暂停角色目标 | 不重复强推、不影响关系状态 | Goal simulation |
| GROW-09 | Core Persona 投影给 DSH | 只包含当前有效、获准且适用的字段；锁定字段仍可按授权注入，锁定只限制自动改写 | Context builder test |
| GROW-10 | Persona/Memory/Permission 版本变化 | 旧 Projection 失效，迟到 generation 被丢弃 | Projection integration |
| ADL-06 | 渠道策略版本变化 | 资源搜索、预览、安装和投递重新检查资格 | Distribution policy test |
| ADL-07 | 真人肖像/声音资源无 rights evidence | 不进入官方资源目录 | Asset rights test |
| MEM-04 | Reflection 把推断写成事实 | 必须标注 reflection，不能伪装 Fact | Memory evaluator test |


## 角色认知领域设计验收

以下用例当前为 Planned 设计验收，不代表已在生产应用执行。

| ID | 场景 | 预期 | 关联模块/规格 |
|---|---|---|---|
| COG-01 | 用户说“我同事喜欢咖啡” | actor=Owner、subject=External Actor；不得写成 Owner 偏好 | MOD-01 Identity |
| COG-02 | 两个同名 Character 分别积累记忆 | 两个角色的 Memory/Relationship/Goal 投影互不可见 | MOD-01/MOD-04 |
| COG-03 | 同一事实在不同时间发生变化 | 旧 valid-time 保留，新事实建立新有效区间 | MOD-04 Memory |
| COG-04 | 用户明确纠正自动提取事实 | 用户纠正优先，旧候选不可覆盖 | MOD-04 Memory |
| COG-05 | Reflection 与用户明确事实矛盾 | Reflection 降级/失效，不冒充 Fact | MOD-04 Memory |
| COG-06 | 记忆遗忘后重建索引 | tombstone 阻止旧认知重新进入检索和 DSH Context | MOD-04/MOD-03 |
| COG-07 | 单次窗口切换被观察 | 不自动形成用户情绪或人格事实 | MOD-07/MOD-11 |
| COG-08 | 角色短期情绪随时间衰减 | 不创建 PersonaVersion，不补发睡眠期间旧行为 | MOD-07 |
| COG-09 | Core Persona 自动演化策略未决 | 不将某个默认自动提交模式误标为 Approved | MOD-05 |
| COG-10 | 用户锁定人格字段后反思候选到达 | 候选拒绝并记录原因，不覆盖用户设置 | MOD-05 |
| COG-11 | 用户回滚人格到旧版本 | 创建新版本；不恢复已遗忘证据、权限或资源 | MOD-05/MOD-04 |
| COG-12 | 用户拒绝角色邀请/目标 | 不扣关系、不重复强推 | MOD-06/MOD-08 |
| COG-13 | 高 intimacy 但当前 Consent 未授权 | 不视为同意，不改变 Permission | MOD-06/MOD-09 |
| COG-14 | 角色 Goal 尚未被用户接受 | 不创建现实工具调用或任务副作用 | MOD-08/MOD-10 |
| COG-15 | Goal 显示完成但无执行回执 | 不宣称现实任务已完成 | MOD-08 |
| COG-16 | Context 构建时 permission_version 已变化 | 旧投影失效，敏感内容不发送给 DSH | MOD-03/MOD-09 |
| COG-17 | DSH 输出自称“用户喜欢 X”但无证据 | 仅为模型输出，不自动提交为 Memory/Persona | MOD-03/MOD-04/MOD-05 |
| COG-18 | 新会话/模型切换 | 重新从 Core 权威状态构建 Context；不以旧 DSH session 为记忆权威 | MOD-03/MOD-10 |
| COG-19 | 有效人格字段锁定且当前用途获准 | 仍可进入Context；自动候选不能改写 | MOD-03/MOD-05 |
| COG-20 | 角色提出承诺但用户未请求或接受 | 可保留已送达的单方表达，不登记Shared Commitment或创建现实任务 | MOD-08 |
| COG-21 | 关闭后续采集，但既有历史另有保存授权 | 阻断相关采集与依赖grant的在途结果；独立历史按各自用途授权，既不隐含全删也不保留撤回用途 | MOD-09/MOD-11 |

## 感知与主动行为领域设计验收

以下用例为 Planned 设计验收，不代表已在 macOS 实机执行。

| ID | 场景 | 预期 | 关联模块/规格 |
|---|---|---|---|
| OBS-01 | 仅授予 L1 App Metadata | Provider 不读取屏幕像素 | MOD-11 |
| OBS-02 | 用户点击一次性窗口分享 | 仅读取本次指定窗口和用途，不扩展为持续观察 | MOD-11/PER-002 |
| OBS-03 | 敏感窗口识别结果 unknown | 不采集屏幕内容 | MOD-11 |
| OBS-04 | 用户只允许本地临时处理 | 不发送给 Vision/LLM Provider | MOD-09/MOD-11 |
| OBS-05 | Observation 已过期 | 不进入新 DSH Context 或新 Trigger | MOD-03/MOD-11 |
| OBS-06 | 撤权后 Provider 返回迟到图像 | 旧 permission_version 被拒绝，临时资源清理 | MOD-09/MOD-11 |
| OBS-07 | 仅有前台 App 切换 | 不自动推断用户情绪/困难，不单独触发主动消息 | MOD-07/MOD-11/MOD-12 |
| PRO-14 | 主动决定为 silent | 不产生“我先不打扰”通知或其他主动投递 | MOD-12 |
| DEV-03 | Mac 恢复时 iPhone 存在未发送草稿 | 草稿保留且不自动发送；已明确提交的获准离线命令才保留原身份重验 | DEV-001/Sync |
| PRO-05 | 相同 source_event_id 重放 | 不重复结算/投递；延后重评保留决策历史，每个目标/通道的业务效果幂等 | MOD-12 |
| PRO-06 | 用户正在输入或通话 | 抑制不合适主动渠道；语音不得播放 | MOD-12 |
| PRO-07 | DND 开启且 Trigger 是普通角色目标 | 不投递；不绕过 DND | MOD-08/MOD-12 |
| PRO-08 | 用户明确提醒遇到 DND | 按 OD-009 当前提议遵守 DND；例外资格与类别未批准前不得由实现默认打开，获准后需用户显式配置 | MOD-12/Scheduler |
| PRO-09 | Trigger expires_at 已过 | 标记 expired，不补发 | MOD-12 |
| PRO-10 | Character Goal 尚未接受 | 不自动创建用户提醒或外部任务 | MOD-08/MOD-12 |
| PRO-11 | 用户连续忽略主动消息 | 降低频率/暂停来源，不升级渠道、不改变关系 | MOD-06/MOD-12 |
| PRO-12 | 候选生成后权限或策略版本变化 | Final Gate 拒绝迟到候选 | MOD-09/MOD-12 |
| PRO-13 | APNs 请求成功但无客户端显示回执 | 只记提交/accepted，不记 displayed/read | MOD-12/MOD-15 |
| SCH-02 | 系统睡眠错过多个周期任务 | 按有效期和日历规则处理，不堆积补发 | Scheduler |
| SCH-03 | 时区/DST 变化 | 按 IANA timezone 和已选歧义策略计算，不静默漂移 | Scheduler |

## Avatar 表现与资源生态设计验收

以下为 Planned 设计验收；除已有历史验证证据外，不代表已在 macOS/iPhone 实机执行。

| ID | 场景 | 预期 | 关联规格 |
|---|---|---|---|
| AV-06 | Persona 风格偏好与当前 Dialogue Intent 同时存在 | 表现风格受 Persona 调制，但当前意图可选择不同表现或静默 | Avatar State Mapping |
| AV-07 | Emotion projection 缺失/过期 | 不推断强制表情；回退到行为状态/中性表现 | Emotion/Avatar Coordinator |
| AV-08 | text-only 回合 | 不伪造 viseme/lip-sync 播放时间线 | Avatar Coordinator / Audio |
| AV-09 | 用户点击 Stop/Still | 当前可停止动作取消；低优先级 idle 不自动恢复 | Avatar Interaction |
| AV-10 | 用户拖动桌宠 | 识别为窗口拖动，不触发角色点击动作 | Avatar Interaction |
| AV-11 | 用户关闭 Look-at | 不再更新注视目标；其他交互保持可用 | Avatar Interaction |
| AV-12 | 用户点击 Live2D hit area | 仅产生语义 interaction ID，不自动增加关系或同意 | Avatar Interaction |
| AV-13 | Motion 与 Expression 同时竞争 | 按 Coordinator 通道规则仲裁，回执准确 | Presentation Coordinator |
| AV-14 | 旧 presentation_generation 回执迟到 | 丢弃，不覆盖当前角色/衣装 | Presentation Coordinator |
| AV-15 | Renderer 进程崩溃 | Core/文字聊天继续；重启从当前 active binding 恢复 | Avatar / Host |
| AV-16 | 资源缺少某个动作/表情 | 返回 unsupported 或静态 fallback，不阻断文字 | AVA-001 |
| AV-17 | Reduce Motion 开启 | 静态姿态/低动态可用，辅助状态仍可读 | Avatar/UI |
| AV-18 | iOS 进入后台/锁屏 | 停止非必要渲染和播放；不承诺持续动画 | iOS Avatar Experience |
| AV-19 | iOS 离线预览或申请换装 | 预览不改变 Active Binding；如 OD-026 批准该类离线命令则仅 pending_local，Core 与当前表现回执前不显示权威应用成功 | Presentation Binding / Sync |
| AV-20 | 新衣装加载失败 | 旧衣装继续显示，当前 binding 不改变 | Outfit Binding |
| AV-21 | Preview/试穿未点击应用 | 只建立临时预览，不改变 Active Binding | Appearance Studio |
| AV-22 | 资源包 hash/manifest/依赖不匹配 | 不激活，不覆盖当前资源 | Asset Pipeline |
| AV-23 | 资源许可不覆盖当前渠道 | 禁止安装/预览/导出对应受限内容 | Asset Policy |
| AV-24 | 已被角色引用的资源卸载 | 要求先替换/解除引用，避免悬空绑定 | Asset Manager |
| AV-25 | 无权利证明的社区资源 | 不进入官方托管/发行包 | Community Asset Policy |
| AV-26 | 成人资源在 iOS App Store/TestFlight 构建 | 不出现入口、远程解锁或资源注入路径 | ADR-0027 |
| AV-27 | 角色换装后重启 | 恢复最后一次成功首帧确认的衣装和稳定 character_id | AVA-001 |
| AV-28 | 多套衣装支持能力不同 | 同一语义动作按 manifest 适配；缺失能力不误报成功 | Capability Manifest |
| AV-29 | 用户停用自动表情/触摸反馈 | 对应表现停止；文字、记忆和角色身份不受影响 | Avatar UX |

### M2.0 执行记录

AV-01～03、AV-16、AV-27、ID-01 与 PKG-01 已有指定平台的执行结果。双端首帧、换装竞态、降级、原生生命周期、Renderer 强杀后文字继续以及公开资产门禁见 [Spike B 的 20 项对照](m20-live2d-renderer.md#验收覆盖)。

### M2.1 macOS Pet Window

AVA-001 的桌面交互、Host 生命周期、双屏 DPI、全屏 Space、首帧失败降级及驻留见 [M2.1 逐项验收](m21-macos-pet-window.md)。主屏真实睡眠恢复已通过，混合 DPI 使用独立 WindowServer 屏。186 × 248 点窗口的 Web、Metal 两小时驻留均已通过，各取得 241 组系统样本，隐藏与恢复时的资源和代次可复核。

AVA-A1 的本机端到端验收使用已绑定的角色和会话，核对 AppKit 工坊实际图像摘要与 Core 阶段回执，可重跑多回合抢占、代次失效、重启和缺图降级。见[原生联动验收](../../spikes/avatar/pet/README.md#ava-a1-原生联动验收)。

AVA-A2 已完成 DeepSeek 186 × 248 pt 原生视觉对照及绑定场景回归。本机同类常驻以 30 分钟为完整时长，本次连续实测 2325.037 秒、76 组样本，退出后测试进程残留 0。测量及重启短测见[AVA-A2 验收报告](../quality/avatar-a2-native-acceptance.md)。

AVA-A3 的本机验收从原生菜单和输入控件开始，覆盖选择及新建会话、两轮中文、增量与最终历史、同作用域图片与阶段回执、A/B 切换、取消回复与 Stop、断连、归档、失败草稿及重启恢复。正式常驻连续实测 1802.919 秒，57 组资源样本，退出残留 0。[实测报告](../quality/avatar-a3-quick-chat-acceptance.md) · [运行命令与通过条件](../../spikes/avatar/pet/README.md#ava-a3-快捷聊天验收)

## M2.2 本机 L1 预览

PER-001 的 M2.2 验收分别核对 11 项权限、9 项隐私和 10 项稳定性。合成 Core 回归、真实 macOS 测量以及仍待补测的场景单独列证。 [M2.2 工程记录](m22-macos-perception.md)

M2.2 实机已核对单独授权的合成窗口标题、8 秒空闲阈值和撤权后重送的原生回调。锁屏时四类采集都暂停，返回桌面后两项会话切换通知的计数均为零。有效授权下，236.357 秒真实睡眠后四个 Helper 均重新验证。前台夹具排除、解除排除和未知应用抑制均有实机证据。真实切换到另一个账户再返回，四项全部暂停，Core 收到四对会话通知，回到原会话后四个 Helper 全部更换。最终撤权并核实 Helper 与缓存均为零。[M2.2 实机证据](m22-macos-perception.md)

在感知关闭的同一主屏规格下，Web 与 Metal 分别重新驻留 7,200.16 和 7,200.17 秒，各有两次实际隐藏、资源释放及新首帧，退出码均为 0。[分次恢复数据](../../spikes/perception/evidence/primary-residency.json)

## Avatar Workshop 本机回归

八个形象、六个形象的动作、八种表情和 AppKit 窗口控制见 [2026-11-24 本机报告](../quality/avatar-workshop-macos-regression-2026-11-24.md)。权利结论以[逐件审计](../quality/avatar-workshop-asset-rights-audit-2026-11-24.md)为准。

## 角色美术制作验收

[ART-QA 场景](../art-direction/asset-quality-standard.md)集中定义角色识别、画布与透明边缘、缩放、表情/衣装切换、动作连续性、镜像和静止替代等制作验收。它们补充 AV-01..29 与 AVA-PET，不替代运行时回执或既有平台测试。每次执行记录素材版本、客户端/渲染路径、尺寸背景、预期、实际与证据；DeepSeek 的本机原画审阅结果已在目录逐项登记。推进见[美术交付计划](../art-direction/delivery-plan.md)，选型归 [OD-041](open-decisions.md#od-041)。

## M2.3 Screen Understanding（生产验收 Planned）

[Spike A–D](m23-screen-understanding-spike-2026-11-24.md) 已取得合成窗口、传输、清理和 DSH 路由的分项证据。[Issue #40 第二轮](m23-screen-understanding-spike-2-2026-11-24.md) 已实测签名 XPC 双向身份要求和本机合成 PNG 生命周期。

在本机隔离账户及本轮签名组合下，SCR-02 已取得授权前预检、Helper 发起权限请求后的未获授权回执、操作者报告的拒绝，以及授予、新进程重启和撤权后的预检证据；TCC 责任主体为 Host。SCR-03 已取得 Helper 的真实取消回调和零采集、零产物回执。SCR-04 已取得真实选择回调及原始 filter 的首次单帧，但像素校验失败，单窗口像素隔离仍为 Inconclusive。SCR-06 的负向目标矩阵与 SCR-07 的重复回调等完整验收仍待补齐；一次采集调用的实测记录不代表这些生产场景已通过。

SCR-04 台架的 9 个纯内存 CGImage 用例通过，所有负例均无持有引用。隔离账户获准再做一次 Helper 单帧复测，目标身份匹配，尺寸一致。严格蓝绿均为 0，64,000 个位置均偏离预期，帧已丢弃。SCR-04 的真实像素隔离仍为 Inconclusive。

| SCR-14 分项 | 验收状态 |
|---|---|
| 内置 PNG 缓冲 | 已取得真实睡眠、切换及签名 Host/Helper 强杀的分项证据 |
| 实际截图生命周期 | Inconclusive。待验证采集中、已验证真实帧持有中及回写前的跨事件清理 |
| 生产 Core 清理 | Inconclusive。待实际集成后验证 Core 强杀及重启时旧资源失效 |

显示器捕获在本轮关闭。上述为 Spike 分项证据，以下生产验收计划保持 Planned。

| ID | 场景 | 预期 | 证据 |
|---|---|---|---|
| SCR-01 | 新安装 / 无用户动作 | 无 ScreenCapture Helper、capture request 和图像 | Process + Core trace |
| SCR-02 | TCC 拒绝 / 未授权 | 不采集；手动文字聊天继续可用 | macOS permission test |
| SCR-03 | 用户取消系统 picker | 不产生 artifact 或 Provider 请求 | Capture trace |
| SCR-04 | 选择单个窗口 | 只捕获该窗口的一帧 | ScreenCaptureKit fixture |
| SCR-05 | 选择单个显示器 | 只捕获所选显示器；敏感应用排除有效 | Multi-display fixture |
| SCR-06 | 自身窗口 / 排除应用 / unknown target | picker 排除或回调后拒绝；不采集 | Negative target tests |
| SCR-07 | 一次请求 | 只生成一帧；无持续 stream / recording / background capture | Capture count + process trace |
| SCR-08 | Audio / microphone / camera | 全部关闭 | Config + output inspection |
| SCR-09 | 未授权 Provider | 网络上传次数为 0 | Synthetic network trace |
| SCR-10 | Provider / endpoint / route 变化 | 旧 provider grant 被拒绝并要求重新确认 | Route version test |
| SCR-11 | 上传前撤权 | 零外发，artifact 清理 | Revocation race test |
| SCR-12 | 上传中撤权 | 尽力取消；迟到结果不进入 Context/Memory/Delivery；如已发送如实记录 | Provider receipt + Core trace |
| SCR-13 | 原图持久化 | 默认无图像 BLOB/路径/备份副本 | SQLite / filesystem / backup scan |
| SCR-14 | 取消、过期、崩溃、重启、用户切换 | 临时 artifact 清理，旧 generation 回调失效 | Lifecycle + cleanup evidence |
| SCR-15 | 多窗口并发发起同一 capture | 只有一个 capture owner / provider request | Concurrency test |
| SCR-16 | 图像传输 | 不经 Base64 JSON；大小、内存、超时和错误有界 | Transport Spike |
| SCR-17 | 对话/Memory/Proactive | 仅当前 turn 获准使用；不自动创建 Memory 或主动投递 | Core DB + DSH trace |

以上全部是设计验收计划，不代表 M2.3 已实现或通过。
