# M1.0 Identity & Conversation Core 初验

本轮基于 `main` 的 `3f7ab6f`，交付本机单 Owner 文字对话。Mac Core 独占 SQLite 写入，Host 管理客户端和 Core 生命周期，DSH 在独立进程中完成推理。使用 Python 3.12、SQLite、Node 26 和锁定的 `@deepseek-ai/dsh 0.2.2-rc.5`，沿用 M0.2 的 Adapter 和只读回执对账。

## 身份、对话与回合

Core 为状态目录创建一个本地 Owner 和对应 Actor。Character、角色 Actor、执行 Agent Actor 分别持有稳定 ID。Character Profile 有独立版本。角色复制仅生成新的身份、Actor 和基本资料，复制字段为名称、简介和语言。模型/衣装引用可单独编辑，本轮仍使用固定的 DSH 路由和无界面运行。角色归档阻止新对话和回合，撤出尚未派发的输入，并为这些输入写入取消终态。已派发回合仍按执行证据结算，也可单独取消。恢复沿用原身份并推进权限版本，已撤出输入留在历史。主动行为的入口在后续阶段实施，届时应沿用 Active 门禁。

Conversation 明确从属于 Owner 和 Character。Core 在接受输入时同事务分配产品 Turn ID、写入用户 Message 及其来源，随后由持久队列派发 DSH。提交的 Operation ID 与产品 Turn ID、Message ID 和 DSH Session/Message/Turn 各有独立用途。全库 Operation ID 重试需匹配原作用域、输入和插话标志。Core 以同一串行队列派发回合，插话只取消受理瞬间同对话正在生成的目标，保留队列顺序。取消结果以 DSH 原生终态为准，流式片段只保存在进程内。历史分页按 Core 提交序号，游标绑定对话和首次查询的序号上界，已有行可因后续对账补全原生关联。

## 经历来源和上下文

用户消息、提交的助手消息及有持久回执的受控交互各有独立 `source_event_id`。记录包含 Owner、Character、Conversation、Turn、`actor_id`、可空 `subject_actor_id`、`occurred_at` 和 `received_at`，并关联原历史行。用户和角色分别是对应发言的 Actor，未解析主题留空。工具结果用独立执行 Agent Actor，Subject 为该次受控交互所属角色。发生时间取 DSH 原生事件或 Core 接收时间，`timestamp_source` 标明来源。助手输出保留为发言证据。事实判定、敏感信息和 Reflection 的晋升策略由 OD-002 评审。

Core 对每个有角色的回合从该 Conversation 构建快照，生成独立 DSH Session，通过现有 `systemPrompt.context` 注入。首次连接可从未分配运行环境切换到角色。按作用域记录 Identity、角色有效权限和对话版本、近期完整回合及对应的 Experience References。快照的 SQLite 元数据保存来源 ID、版本、序号和 Hash。Context Hash 由确定性投影生成，采用既有 16 回合和 8,192 保守估算上限。每个带角色回合使用新运行代次，可防止旧 DSH inbox 串入下一轮，也带来每轮运行时启动开销。按计划轮换时仅冷查刚离开的 Session，Core 启动或异常恢复时按 M0.2 对所有待查 Session 批量对账。不确定回合及工具保持各自 Unknown 状态。

## SQLite v2 → v3

`003.sql` 在现有数据库添加 owners、characters、profiles、actors、conversations、产品 turn 归属、上下文链接及 Experience Sources，继续使用 v2 的 operation、原生 turn、queue、tool execution、messages 和历史表。移除旧版本或下载新版本前应使用常规数据库备份流程。迁移用事务和外键完整性检查，失败回滚到 v2。应用成功升级后旧版按未知 SQLite 版本拒绝运行，恢复旧版须使用升级前备份。支持 v1 经 002 串联升级。 [实际 SQL](../../aetheria_m0/migrations/003.sql)

未加产品归属的行标记为 `legacy/unassigned`。旧 operation 和 tool ID、消息、顺序、原生回执与 v2 上下文留在原库，旧入口仍可供 M0 回归和本机查询。新角色不会继承这部分历史，归属、删除和导入由 OD-025、OD-027 继续评审。

## 实测

- macOS 26.5.1 arm64、Python 3.12.13、Node 26.3.0，真实 Host、Core、DSH 和隔离的本地合成 Provider。两个同名角色分别引用各自的多轮标记，同角色第二个对话也保持隔离。分别强杀 DSH、Core 和 Host 后，继续从原身份与原对话恢复。两次按同一历史重建得到一致的 Context Hash。一处插话和一次定向取消保留各自取消状态及用户输入。一个已证实工具结果有独立执行 Actor，跨 Host 重启逐行核对了 16 条经历来源，工具执行计数保持不变。 [脱敏记录](../../m0/evidence/m10-identity-macos.json)
- v2 迁移测试逐表对比原 operation、队列、turn、消息、tool、历史和快照。故意在迁移末尾注入 SQL 错误后确认保留 v2 文件和版本。真实启动保持同一个数据库文件，原始五条历史仍可走旧查询，且完全未进入角色 Prompt。Linux 夹具覆盖跨角色 Actor/Conversation 的拒绝、游标、归档撤出队列及操作去重。
- 既有 M0 三处工具强杀与 M0.1/M0.2 实测在当前代码重新运行。本地 contracts 检查 继续验证 Python 和 Node 合成夹具、数据库草案、OpenAPI 与事件契约。 [启动和复现](../../m0/README.md#m10-角色文字对话)

## 接口与 M1.1

本机 CLI/IPC 已提供身份、对话、分页与回合控制。公开 REST、IPC Registry、取消操作回执、游标和最终迁移基线继续评审。普通会话只允许通过本机 Owner 策略接入，权限版本目前用于身份/生命周期边界，之后才连接权限授予和撤销子系统。 [操作矩阵](../api/operation-idempotency-pagination-matrix.md) · [OD-021](open-decisions.md#od-021)

M1.1 的数据前置已具备。Memory Pipeline 可从明确作用域的经历来源开始实现候选、证据和审查。用户明确记住、普通事实、敏感信息、模型推断和 Reflection 的默认处理仍需 OD-002 决策，保留与删除水位仍需 OD-027 决策。Core 是后续 Memory 和 Persona 的写入边界。
