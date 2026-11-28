# 进程与 IPC 规范

**状态：Proposed；具体传输协议由 Spike A 与 macOS Host 原型决定。**

## 1. 进程职责

| 进程/组件 | 职责 | 权威数据 |
|---|---|---|
| Desktop Main | 窗口、单实例、OS 生命周期、权限入口、子进程监督 | 无角色业务写入权 |
| Renderer | UI、Live2D 展示、用户输入 | 仅 UI 状态 |
| Companion Core | 领域服务、权限策略、SQLite、事件和 API | 唯一角色业务写入者 |
| Companion DSH | Agent、模型、工具和插件执行 | DSH 自身执行轨迹 |
| Perception Provider | OS 观察、截图采集、输入事件归一化 | 原始观察临时数据；授权摘要交 Core |
| iPhone Client | 前台交互、缓存、离线草稿 | 本地缓存和草稿 |

逻辑模块不要求一模块一进程。进程拆分必须有权限隔离、故障隔离或平台 API 的明确理由。

## 2. IPC 传输待验证项

候选方案：
- HTTP/REST loopback：易调试、可复用 OpenAPI；需处理本机认证和端口占用。
- Unix Domain Socket：本地访问控制较明确；需验证 Electron/Python/Swift 跨语言支持。
- stdio RPC：适合父子进程生命周期绑定；需定义 framing、日志隔离和流式背压。

Spike A 必须比较启动时间、流式传输、崩溃恢复、安全性、跨语言实现成本和可诊断性。首轮支持以私有 stdio 继续 Host→Core 原型，UDS 与 loopback 保留为候选。比较范围和待补平台门禁见 [Spike A 验证报告](../spikes/spike-a-results.md) 与 [OD-024](../implementation/open-decisions.md#od-024)。

第二轮将标准 SDK stdio 和实验 socketpair 用于 Core→DSH，验证实时帧、按目标取消与持久执行回执。桥接只服务实验协议。Host→Core 的传输和生产认证仍按 OD-024 评审。[第二轮报告](../spikes/spike-a-round-2.md)

## 3. 统一请求与回执

当前请求字段以 [Command Envelope](../protocols/command-envelope.schema.json) 为准：schema_version、request_id、command_type、source、requested_at、payload 为必需；其他字段按命令补充约束。旧稿的 protocol_version/method/deadline_at 只是传输方案示意，不是并行支持的第二套 envelope，不能由客户端自行与 schema_version/command_type/expires_at 互换。

响应/Receipt、传输握手和流式 framing 尚未冻结，按 [IPC Command Standard](../protocols/ipc-command-contract-standard.md) 与 [OD-023](../implementation/open-decisions.md#od-023) 收敛。异步受理须关联可查询的 operation 或领域执行身份；accepted 不代表实际完成。

流式响应使用所属 stream/turn 的稳定 ID 和单调 sequence。重连后查询原执行状态；同步 server_instance_id 与每次启动 process_generation 分开，不假设旧连接仍有效。

## 4. 安全约束

- Renderer 经 Host 的窄接口访问 Core；若采用 Electron，则通过受限 preload。禁止暴露任意 Node、shell、文件系统或凭据访问。
- Main 与 Core 握手使用一次性随机凭据或 OS 可验证身份；凭据不得写入日志。
- 本机 Core 使用经评审的私有管道、loopback 或受控本地 socket；局域网访问只能由 Pairing Service 显式开放。
- IPC 方法采用 allowlist；每个方法声明权限、输入上限和副作用等级。
- 不能接受任意文件路径、任意 DSH profile 路径或 Provider secret。
- 每个请求校验 owner/character/device scope 和当前 permission_version。
- 插件不得直接连接 Core 私有数据库。

## 5. 生命周期与恢复

Main 启动顺序、Core Ready、DSH 可用状态和 Renderer 可交互状态必须分别表示。Core Ready 不代表 DSH/Avatar/Perception Ready。

- 子进程启动超时：记录诊断并进入 Degraded/Failed，不无限重启。
- 重启采用退避和次数上限；循环崩溃进入人工恢复状态。
- 关闭时停止新任务、取消可取消工作、等待有限时间、持久化 Outbox，再终止子进程。
- 强制终止后按 operation ID 对账；未知工具副作用不得自动重放。
- 每次 Core 启动产生新的 process_generation，迟到响应必须匹配 generation。

## 6. 日志与可观测性

结构化日志记录时间、process_generation、request_id、correlation_id、component、severity、error_code。禁止记录 API Key、原始截图、录音、私密对话和完整提示词。诊断包必须由用户预览确认。

## 7. Spike 退出条件

在 macOS 目标版本上完成冷启动、并发请求、流式输出、Core/DSH 强制退出、睡眠唤醒、端口/socket 冲突、凭据轮换、日志脱敏和关闭恢复测试；结果附环境、版本、脚本和原始证据，并更新 ADR-0001/0002/0015/0021。

## 8. 首批内部命令注册

内部命令不等同于公共 REST API。名称和 payload schema 由 [command-registry.json](../protocols/command-registry.json) 与 [command-payloads.schema.json](../protocols/command-payloads.schema.json) 管理。

| Command | 调用方 → 执行方 | 关键约束 |
|---|---|---|
| dialogue.turn.cancel | UI/API → Conversation Core | 仅取消生成和可取消工作；已完成外部副作用不回滚 |
| perception.observation.start | Host → Perception | 必须携带当前 permission_version 和获准观察类型 |
| perception.observation.stop | Permission/Core → Perception | 停止采集，丢弃旧 permission_version 的迟到结果 |
| asset.package.install | UI → Asset Manager | 只接受暂存资源引用；重新校验 hash、manifest、许可和内容策略 |
| asset.package.disable | UI/Policy → Asset Manager | 禁用资源，不删除角色身份和历史 |
| asset.package.uninstall | UI → Asset Manager | 检查引用与依赖后卸载；不得留下悬空资源引用 |
| consent.grant.request | UI → Consent Core | 资格、渠道、参与者、purpose 和 scope 全部通过后才可提交；授权必须有期限/版本 |
| consent.grant.revoke | UI/Policy → Consent Core | 立即撤销并使队列、生成和投递任务失效 |
| content.eligibility.evaluate | Asset Manager/Dialogue Policy → Distribution Policy | 每次按 channel/policy version 评估；不传递身份文件或年龄证明 |

所有命令使用当前 Command Envelope。调用方意图经 Core 校验后，由相应模块按注册表发送内部命令；表中的 UI 不是未经授权的协议生产者。异步命令必须关联可查询 Operation，回执状态按命令单独定义。内部幂等字段为 idempotency_key；Idempotency-Key 是 HTTP header，不能直接混作 IPC 字段。权限在受理和实际执行前分别检查。命令 accepted 不代表资源安装、观察启动或对话取消已经完成。

## 9. 感知与资源安全边界

- Perception Provider 只采集 permission grant 明确覆盖的数据类型；屏幕内容仅在用户授权后处理。
- 环境观察的原始数据不得作为通用 IPC event payload 广播；优先提交最小化摘要和受控资源引用。
- 权限撤回时，停止 provider、取消队列、递增权限版本，旧结果不得写入记忆或进入 DSH 上下文。
- Asset Manager 对导入包做路径、大小、哈希、格式、许可和内容标签校验；资源激活必须等待渲染器首帧/兼容性回执。
- 安装、禁用和卸载操作都必须可查询；Unknown 状态先对账，不自动重复产生外部副作用。

## M1.0 本机角色与对话命令

验证入口为同一状态目录内的私有 Unix socket 和 Host→Core stdio NDJSON。Host 过滤方法和字段，Core 根据状态目录解析本机 Owner 并执行所有读写。命令沿用 `{method, ...fields}` 请求与 `{result}` 或 `{error}` 回执。当前报文保留 128 KiB 帧上限。

- `owner` 返回本机 Owner/Actor。角色创建用 `profile`，读取/复制用 `character_id`，复制可带 `display_name`。编辑用 `profile` 和 `expected_version`，归档和恢复也带该版本。冲突返回 `version_conflict`。
- `conversation_create` 带 `character_id`，继续、归档和历史带 `character_id` 与 `conversation_id`。历史接受 `limit`（1–20）和上一页的 `cursor`，返回 `items` 和 `next_cursor`。错误作用域返回 `not_found`，错游标返回 `invalid_cursor`。
- 带角色的 `submit`、`get`、`cancel` 和 `events` 都要求 `character_id`、`conversation_id` 和 `operation`。提交还带 `text`，可选 `interrupt`。重复 ID 需匹配原输入、作用域、插话标志，差异返回 `id_conflict`。归档阻止新提交并返回 `archived`。取消响应 `accepted`，真实终态仍由 `get` 查询。
- `events` 仍用 `generation` 和 `after` 读取瞬态片段。正式历史同时给出提交序号、产品 Turn/Message ID 及可用的经历来源 ID。没有角色或对话的 M0 命令只读取或操作未分配范围。

该入口供本机验证。公开命令登记、设备身份、对话生命周期和回执映射留待 OD-021 等评审。[接口操作矩阵](../api/operation-idempotency-pagination-matrix.md#7-m10-本机操作证据)

## M1.1 本机记忆命令

所有方法带 `character_id`，由私有 Host socket 解析当前本机 Owner。消息和审核结果走相同的 NDJSON 帧限制。

| 方法 | 主要字段 | 回执 |
| --- | --- | --- |
| `memory_extract` | `source_event_id`、`allow=true` | `candidate_id` 或空。重试沿用原结果 |
| `memory_external_create` | `label` | 稳定 External `subject_actor_id` |
| `memory_candidates` / `memory_inspect` | 列表用可选 `status`、`after`、`limit`，详情用 `candidate_id` | 候选及可见阻断、冲突、来源摘要 |
| `memory_evidence` | `candidate_id` 或 `memory_id` 与 `memory_version`，可选 `after`、`limit` | 分页证据引用 |
| `memory_review` | `target_id`、`request_key`、`change.action`、`change.expected_version` | 接受、拒绝、编辑、时间更新、纠正或局部遗忘 |
| `memory_audit` | 可选 `target_id`、`after`、`limit` | 分页审核动作与结果 |
| `memory_search` | 可选 `query`、`cursor`、`limit` | 有权限且满足过滤的版本与证据引用 |
| `memory_project` | `conversation_id`、`subject_actor_id`、`permission_version`，可选 `keyword`、`limit` | 独立 Context 预览 |

`change.action` 使用 `accept`、`reject`、`edit`、`update`、`correct`、`forget`。 `edit` 可带 `content` 和已确认的 `subject_actor_id`，`correct` 用 `content`，`accept` 和 `update` 可带 `valid_from`、`valid_until`（UTC 毫秒）。 `query` 支持 `subject_actor_id`、`memory_type`、`from`、`until`、`visibility_scope`、`status`、`keyword`。错误通过当前帧返回 `subject_unresolved`、`sensitive`、`evidence_unavailable`、`memory_conflict`、`version_conflict` 等。相同审核键和请求内容返回先前回执。

AVA-A5 的 Renderer 通过 launcher 的私有窗口通道调用上述方法。聊天快照带当前绑定代次，历史行保留 Core 的 `seq` 和 `source_event_id`。提取请求携带角色、会话、绑定代次、消息序号、来源和显式的 `allow=true`。launcher 用有界的单行 `conversation_history` 读回校验同一会话的用户来源，再调用 Core。其余记忆操作校验当前绑定并按角色请求。候选证据页结合 `memory_inspect.blocks` 校验当前可见性。

原生审核把目标、原始版本、动作、内容和请求键作为一次意图保存在窗口内。传输中断返回未确认状态。手动重试沿用原载荷。窗口重开、Core 或 Renderer 恢复时从 Core 重读。审核审计可按目标和序号读取；当前回执字段仅足以核对动作和结果，精确重试依赖原审核键。

此入口用于本机验证。公开的审核、证据分页、保留和分阶段清理回执继续按 [接口矩阵](../api/operation-idempotency-pagination-matrix.md#8-m11-本机记忆操作)评审。

## M1.2 本机人格命令

在现有私有 Unix socket 上按 `character_id` 定位本机 Owner 的角色。命令沿用 128 KiB NDJSON 帧，无 DSH 写入入口。

| 方法 | 主要字段 | 回执 |
| --- | --- | --- |
| `persona_get` | 可选 `persona_version` | 当前或历史版本、可见字段、依据、版本差异和字段策略 |
| `persona_versions` / `persona_audit` | 可选整数 `after`、`limit` | 版本或审核记录及 `next_cursor` |
| `persona_evaluate` | `memory_id`、`memory_version`、`permission_version`、`expected_persona_version`、`allow: true` | 原有或新候选，或空候选及原因 |
| `persona_candidates` | 可选候选 ID `after`、`limit`、`pending_only`（默认 true） | 候选状态和游标。底层一页的候选若都失效，可返回空页与下一页游标 |
| `persona_inspect` | `candidate_id` | 当前/建议字段值、原因、锁定、候选版本及现行可见证据 |
| `persona_control` | `request_key`、`change.action`、`change.expected_persona_version` | 审核回执、创建的新版本或控制状态 |

分页每页 1–12 条。控制动作包括角色字段 `edit`、候选 `accept` / `reject` / `edit_candidate`、字段 `lock`、角色 `pause` 和版本 `rollback`。候选操作同时需要 `candidate_id`、`expected_candidate_version`。编辑值为 `{value,scene}`，手动编辑可以用空值清除字段。锁定用 `field_id` 和 `locked`，暂停用 `paused`，回滚用 `target_version`。同作用域审核键重试须携带相同请求；改动请求内容返回 `id_conflict`。他角色候选不可见；过时、失效、只读或已锁定分别由 `version_conflict`、`evidence_unavailable`、`field_read_only`、`field_locked` 表达。

公开命令、移动端授权、版本冲突及游标规范仍按接口矩阵评审。[接口矩阵](../api/operation-idempotency-pagination-matrix.md#9-m12-本机人格操作)

## M1.3 本机关系与情绪命令

私有 socket 以 `character_id` 和本机 Owner 定界。两域评估接收 `subject_actor_id`、`memory_id`、`memory_version`、`permission_version`、`expected_version` 与 `allow: true`。初始 head 为 0。

| 方法 | 额外参数与回执 |
| --- | --- |
| `relationship_evaluate` | `dimension`、可选 `scope_id`，返回候选和状态 |
| `relationship_get` / `relationship_events` | `subject_actor_id`、可选 `scope_id`，详情可带 `version`，事件页按版本 `after` |
| `emotion_evaluate` | 角色主体、显式测试 `policy` 与 `ttl_ms`，返回候选或到期状态 |
| `emotion_get` | 可选角色 `subject_actor_id`，返回当前投影 |
| 两域 `*_inspect` / `*_candidates` / `*_audit` | 详情用 `candidate_id`，候选游标为 ID，审核游标为序号 |
| 两域 `*_review` | `request_key`、`change.action`、`change.expected_version`；接受和拒绝需要 `candidate_id`。关系纠正需要 `subject_actor_id`、`scope_id` 和 `dimension` |

关系范围默认为 `character_private`，也可指定当前角色的活跃对话 ID。页长度为 1–12。相同审核键及内容重试沿用回执，内容变化返回 `id_conflict`。过时、失效、到期分别由 `version_conflict`、`evidence_unavailable`、`expired` 表达。纠正过的关系候选在详情中报告 `corrected`，原审核记录保留。`--emotion-test-windows` 加载试验策略，启动时未启用的策略不能用于评估或接受候选。UTC 时间戳及 TTL 以毫秒计。公开映射待 OD-021。

## M1.4 私有认知预览

本机 Host 的 `--cognitive-context-preview` 为角色对话使用统一投影，只接受现有 DSH 合成 loopback 配置。当前消息由原 `submit` 发送。`status.context.cognitive_manifest` 在预览派发后返回 ID、版本、用途、接收方、来源和估算，`conversation_history` 可查硬失效后的失败原因。Manifest 留在 Core，公开 Registry 沿用现稿。[组合与复现](../implementation/m14-cognitive-integration.md)

## M2.2 本机 L1 预览

M2.2 Host 按授权启动 Native Helper，并为本机设置建立独立私有管道。采集帧绑定 grant ID、版本、类别和本代租约。CLI 与 Renderer 无采集帧入口。文档命令映射、退出与限长规则见工程报告。 [M2.2 工程记录](../implementation/m22-macos-perception.md)

## M2.3 单次屏幕采集候选 IPC（Proposed，不冻结）

候选命令由 Core/Host 内部协调，不向 Renderer 暴露文件路径或任意文件上传：

| 候选命令 | 生产者 → 执行者 | 关键校验 |
|---|---|---|
| perception.capture.request | UI → Core/Host Capture Broker | 用户动作、当前 scope、一次性 local_capture grant、request_id、generation、expires_at |
| perception.capture.cancel | UI/Core → Host Capture Broker | capture_id、expected_generation；立即使旧回调失效 |
| perception.vision.process | Core → VisionAdapter | capture_id、provider_id、route_version、provider_processing grant |
| perception.vision.cancel | Core → VisionAdapter | 原 processing_id；取消能力与实际已发送状态分开回执 |

状态事件只含 capture_id、状态、reason_code、generation 和时间；图像字节不进入 Event Bus 或普通 JSON IPC。图像传输不能 Base64 塞入现有 128 KiB NDJSON 帧；XPC、FD 或 Host 私有短期 artifact handle 待 Spike 比较。以上名称和字段是候选，完成 Command/Event Registry 与 schema 审查前不作为可调用协议。

## AVA-A3 本机快捷聊天查询

已配置的 Host 在私有 Unix socket 上向 Core 转发下列只读方法。角色列表沿用 `character_list`，显式新建会话沿用 `conversation_create`。

| 方法 | 请求 | 返回与作用域 |
| --- | --- | --- |
| `conversation_list` | `character_id`，可选 `after` | 校验当前 owner 的角色，每页最多 16 项。每项含 `conversation_id`、本机显示编号 `number` 和 `state`。`next_cursor` 为空表示结束。 |
| `conversation_status` | `character_id`、`conversation_id` | 两者须属于同一 owner 和角色。返回会话与角色状态、`history_seq` 及 `current`。有在途回合时返回其 operation、turn_id 和状态，其次为最早排队项，空闲时为 null。查询归档会话保留其归档状态。 |

窗口以历史水位和 `conversation_history` 游标补读提交记录。生成期间使用下述 A8 只读前缀。发送使用 `submit` 的 operation 幂等语义，取消使用 `cancel` 并核对终态。桌宠通过 `workshop_state` 接收 Core 单独选出的最新用户回合，经 `workshop_receipt` 回执，切换或停用时调用 `workshop_retire`。这些方法用于本机 M0，跨平台契约继续按 Proposed 评审。[桌宠复现入口](../../spikes/avatar/pet/README.md#ava-a3-快捷聊天验收)

### AVA-A4 原生执行回执

本机 launcher 在同一串行通道上发送 state、receipt 和 retire。一次 receipt 指向已下发的窗口投递，携带原 core_epoch、generation、command_id、operation、turn_id 及有序 stages。Core 只更新该投递的内存进度。租期与版本校验、累计阶段及跨回合中断规则见[表现协调器](avatar-presentation-coordinator.md#ava-a1-绑定会话的本机原生路径)。

launcher 向原生窗口返回 Core 的确认对象，或带原因的 `rejected`、`unavailable`、`local_end`。明确拒绝随首次响应结束。连接中断、超时、无效帧及 Host 暂不可用可在原租期内重试。launcher 本地的旧窗口、错绑检查有独立的终止原因。AppKit 的串行 FIFO 最多保存 16 个阶段，含队首；每项最多发送 3 次，复用跟随轮询触发重试。队满时明确终止新到阶段。退休先处理已排在栅栏前的工作，对仍待投递的项记录 retired，然后发送 retire。退出等待串行栅栏并清理余项。投递结果没有设置视图或绑定的入口。

### AVA-A6 已绑定回合的记忆依据

Core 的 `status.context_mode` 和 `conversation_status.context_mode` 表示当前 Host 连接的统一预览模式，取值为 `ordinary` 或 `cognitive_preview`。快捷聊天随已提交用户消息保留 Core 的 `operation` 和 `turn_id`，可在回合结束后继续选择。

只读方法 `turn_memory_context` 接受 `character_id`、`conversation_id`、`operation`、`turn_id`。Owner 取自本地身份，如另传 `owner_id` 必须一致。Core 检查完整作用域、目标回合与归档状态，通过持久的上下文 session 关联读取派发清单。结果含当前模式、当时模式、回合状态、绑定状态及该清单的 Memory 版本。待派发时 `bound=false`、`turn_mode=null`。普通快照与没有 Memory 命中的预览快照各自保留当时模式。

展开依据时，Core 重查接收方、用途、权限、主体、精确版本及证据。获准条目提供摘要、类型和至多八处来源位置。已纠正或停止使用的旧版本只展示当时版本及当前状态。launcher 在返回原生显示字段前复核绑定，保留内部 ID 于 Core 诊断。此读操作不会提交模型请求。Provider 的接收以其请求归档核验。[A6 专项](../quality/avatar-a6-context-preview-acceptance.md)

### AVA-A8 本机正文前缀

私有 `stream_prefix(character_id, conversation_id, operation, turn_id)` 读取一个已绑定回合。Core 在 bridge 往返前后校验当前角色和会话、活动 operation、Adapter、原生 session/message/turn/attempt、上下文和本机路由授权。返回 `generation`、`operation`、`turn_id`、`attempt`、`prefix`。已失效或已结算时后两项为 null。当前 attempt 在 bridge 已结束、Core 尚在处理终态时，prefix 可为空。身份不符返回 `not_found`。

DSH 私有 `readPrefix` 按精确 session/message/turn/attempt 从活动 attempt 读取 `text` 和 `cursor`。cursor 为 text 的 UTF-16 长度。实测诊断字段 `bridge_skipped` 统计本 attempt 达到 socket 待写阈值时跳过的 delta，`peer_skipped` 统计本次 DSH bridge 连接中 Peer 队列达到 48 项时跳过的 delta。mock 适配器只返回正文和水位。既有 `events.after` 使用 Core 片段序号，每页至多 16 项、缓存至多 64 项。

bridge 每个活动 attempt 最多保存前 8,000 个 Unicode 码点，超限后临时水位封顶。终态沿用 Core 的 8,000 码点结算检查和既有错误/只读对账路径。私有 NDJSON 帧上限 128 KiB。每次原生轮询最多发起一次只读前缀请求，空闲时仅查会话状态与必要的历史页。新 attempt 重建前缀，结束或回收 DSH 时释放，Core 不持久化该缓冲。恢复已归档的角色或会话会推进对应权限或会话版本，旧 attempt 的临时正文继续撤下。归档、授权变动及 A6 投影失效时，Core 拒绝提供其正文。跨平台 IPC 契约仍为 Proposed。

### AVA-A9 真实文字路由使用获准角色记忆

本机私有配置 `live-route.json` 在原三类数据基础上支持显式第四类 `approved_character_memory`（模板见 `m0/live-memory-route.example.json`）。原 A7 配置保持三类范围，不自动外发本机已接受记忆。离线 `route-check` 与 Core `status.route`、`conversation_status.route` 额外返回布尔 `memory_enabled`，`context_mode` 在启用角色记忆的路由下报告 `live_memory`（未启用时为 `live`）。

启用 `approved_character_memory` 时，Core 按回合构建独立的 `live_memory_v1` 快照，接收方指纹同时绑定 `provider`、`model`、`mode`、`endpoint` 与 `grant`，不构建或校验 Persona、Relationship、Emotion。出站 `AETHERIA_HISTORY_V1` 仅含 `version`、最小 `identity`（`display_name`、`description`、`language`）、可选 `memory`（至多五条仅含 `type` 与 `content` 的已审核相关 `fact`/`summary`）及同角色同会话同 `grant` 的已完成 `turns`。完整 `memory_id`、版本、证据链、权限版本与 `outbound_mapping` 保留在本地 `context_builds.metadata.cognitive_manifest`。

`turn_memory_context` 对路由回合返回当时的持久 `route`、布尔 `memory_enabled`、`turn_mode`（启用记忆时为 `live_memory`）、`bound`、`turn_state` 与脱敏 `items`。展开依据时校验当前有效接收方与精确记忆版本；纠正、停止使用、配置切换或失去当前接收方资格时撤下正文与来源，同时保留所选回合当时的接收方与模式事实。在途记忆纠正、停止使用或证据失效复用 Core 硬失效结算与 `stream_prefix` 前后复核，Unknown 冷对账复查同一绑定 Manifest。跨平台契约继续保持 Proposed。[A9 验收说明](../quality/avatar-a9-live-memory-acceptance.md)

### AVA-A10 macOS 私有角色资料写入

Renderer 通过独立于会话绑定的三个桥接方法访问本机 Core。快捷聊天从当前 Owner 的角色列表选择目标。桥接逐项检查顶层字段，只允许资料中的 `display_name`、`description`、`language`。

| 桥接方法 | 请求字段 | Core 操作 |
| --- | --- | --- |
| `profile_get` | `owner_id, character_id` | `character_get`，核对返回的 Owner |
| `profile_create` | `owner_id, request_key, profile` | `character_create_receipted` 后按返回 ID 读取当前资料 |
| `profile_edit` | `owner_id, character_id, expected_version, request_key, profile` | `character_edit_receipted` 后按原 ID 读取当前资料 |

Core 的私有 `owner` 响应用 `profile_receipts: 1` 声明支持。两种带回执的方法名独立于旧方法，均要求 Owner ID 和请求键。旧 Host 会拒绝未知方法。

Core 在迁移 009 新建 `identity_receipts`。主键为 Owner 与请求键，摘要为方法及实际提交字段的规范 JSON 的 SHA-256，编辑摘要还包含目标角色和预期资料版本。写事务内先查回执，再创建身份或推进资料版本，并持久保存原操作结果。同键内容变化返回 `id_conflict`。已有调用可以省略请求键，沿用原方法语义。

桥接成功响应的 `receipt` 是原操作结果，`current` 是随后读取的权威资料，两者都只返回三个可见字段、资料版本及角色 ID。真实版本竞争返回 `version_conflict` 和 `current`。传输结果未知时保留原始请求，再次提交可恢复已提交的结果。该约定适用于本机桌宠与 Core 的私有通道。

### AVA-A11 macOS 私有人格审核

Host 的 `owner.persona_review == 1` 声明支持角色人格桥接。Renderer 传入选择框的 Owner 和 Character，桥接在检查聊天绑定前独立串行处理。七个 `persona_*` Core 命令沿用 M1.2；控制动作限 edit、edit_candidate、accept、reject、lock、pause、rollback，各动作校验专属字段。

私有选择器 `persona_memories` 从 `character_get` 获取角色 Actor，再按该主体调用 `memory_search`。选择精确版本后，`persona_sources` 使用带 Actor 的 `memory_evidence`，Core 先核对当前获准投影，再返回来源位置。分页以返回的游标为准。评估另需明确许可、记忆与权限版本及预期人格版本。

控制请求在派发前持久保存 Owner、Character、request_key 和完整 change。候选动作冻结候选版本。未知结果重试原载荷，取得回执后重新读当前视图。评估没有请求键，版本冲突转为只读核对。查看回合记忆依据仍使用 `turn_memory_context`；A6 本机认知预览的 Persona 来源见指定 operation/turn 的持久 Manifest。[验收](../quality/avatar-a11-persona-review-acceptance.md)

## AVA-A12 本机按回合人格依据

私有只读命令 `turn_persona_context` 采用 `character_id`、`conversation_id`、`operation` 和 `turn_id`。Core 核对当前角色/会话和操作归属，沿回合的 context session 查找持久 Manifest。返回当时路由、类别开关、版本和逐字段状态。当前仍有资格的字段附值、场景、来源类型及成长来源所在会话和消息位置。旧 A7/A9 回合返回当时未启用。原记忆命令继续按 Memory 类别独立解释组合回合。

Launcher 在往返 Core 前后检验绑定代次，AppKit 再核对窗口修订号与选择项。现有聊天状态附 Core 代次、记忆审核修订、权限版本和有效接收方 grant，供撤下打开的依据。有效期随依据返回。空闲时只读既有聊天状态。人格依据查询由点击触发。启动新 Host 或连接已有 Host 均显示 Core 状态。[操作与验收](../quality/avatar-a12-live-persona-acceptance.md)

### AVA-A13 私有角色生命周期

`owner.lifecycle_receipts = 1` 表示本机 Core 支持此切片。管理窗单独检查此能力。Renderer 经 launcher bridge 访问以下 M0 方法。

| 方法 | 请求参数 | 结果 |
| --- | --- | --- |
| `character_manage_list` | `owner_id`、`filter_state`（active 或 archived），可选互斥的 `after` 或 `start_at` | 按 ID 升序的同状态资料，最多 16 项及 `next_cursor`。after 为开区间，start_at 用于定位刚操作的 ID |
| `character_copy_receipted` | `owner_id`、源 `character_id`、`expected_version`、`display_name`、`request_key` | 首次创建的副本资料 |
| `character_archive_receipted`、`character_restore_receipted` | `owner_id`、目标 `character_id`、`expected_version`、`request_key` | 首次操作完成时的资料 |

迁移 010 保留 009 的两类回执并扩展方法约束。新摘要包含 Owner、方法及实际参数，已有 A10 摘要可在原 Owner 下重放。同键冲突返回 `id_conflict`。版本冲突返回 `version_conflict`。已归档角色的新资料编辑返回 `archived`。同版本重复达到目标状态的请求取得无变化回执。状态检查、版本更新、排队撤销、身份初始化和回执插入按各操作的范围使用同一写事务。launcher 收到回执后用返回 ID 读取当前资料，向原生分别返回 `receipt` 和 `current`。

A13 原生资料编辑调用 `character_edit_active_receipted`。它与 A10 编辑共享 `character_edit` 回执命名空间，并在同一事务中要求角色在用。旧 Host 遇到新方法时拒绝请求。

## AVA-A14 本机文字服务

私有 Host socket 上的 `owner` 返回 `service_settings=1`、adapter、owner_id 和 host_id。host_id 绑定私有状态目录，Owner 独立校验。无此能力的 Host 通过原有 status 读取模式。每个设置方法严格校验作用域与字段。公共协议仍为 Proposed。

| 方法 | 作用域之外的字段 | 结果 |
| --- | --- | --- |
| service_status | 无 | 当前运行时、磁盘配置、凭据引用可用性、额度、revision 与最近操作 |
| service_review | request_key、expected_revision、draft | 原配置版本和 grant、实际 Messages POST 地址及披露范围 |
| service_apply | 同上，另带 review_key | 核对原 revision 和 grant，返回异步操作 |
| service_disable | request_key、expected_revision | 撤销当前 Host 的文字准入并异步停用 |
| service_receipt | request_key | 原操作的阶段及最终结果 |

Core 将请求摘要及目标文件 revision 写入迁移 011 的 service_operations。Core 关闭新准入，撤销旧队列及在途回复，等待所属 DSH 退出，在同目录写临时文件并同步、再次比较原文件、原子替换和同步目录。在固定 DSH 完成本机握手、凭据来源检查及历史初始化后才写入启用回执。停用则等待 disabled supervisor 退出。文件与目标 revision 不符的未决操作在恢复时记录失败，文件匹配的未决操作由冷启动完成。同键重放先查账本，再读取当前状态。用量仍来自 live_admissions；未决的旧回合只在所属 grant 的本地运行目录核对。

## AVA-A15 私有会话管理

`owner.conversation_manager=1` 声明支持管理读取及持久写入。所有方法传 `owner_id` 和 `character_id`。管理窗从所选角色读取，独立于快捷聊天绑定。

| 方法 | 作用域之外的参数 | 响应 |
| --- | --- | --- |
| `conversation_manage_list` | `filter_state` 为 active 或 archived。可选 `cursor` 或 `start_at` | 父角色资料、最多 16 个按 ID 排序的项目和下一页游标。游标固定 Owner、Character、状态及角色权限代次。start_at 包含目标 ID |
| `conversation_manage_get` | `conversation_id` | 当前标题、资料修订号、生命周期版本、状态及父角色状态 |
| `conversation_manage_history` | `conversation_id`、可选 `cursor` 和 `limit` | 既有历史投影、`as_of` 和下一页游标。最多 20 项，单页 120 KiB。超限正文保留在库中并标记 `content_omitted` |
| `conversation_create_receipted` | `expected_permission_version`、`request_key` | 原操作回执和新建 ID 当前的资料 |
| `conversation_rename_receipted` | 同上，另带 `conversation_id`、`expected_metadata_revision` 和 `title` | 原操作回执及当前资料 |
| `conversation_archive_receipted`、`conversation_restore_receipted` | 同上，另带 `conversation_id` 和 `expected_version`，无需标题及资料修订号 | 原操作回执及当前资料 |

标题去除两端的空格、制表符、CR、LF 和 U+3000，最多 80 个 Unicode 标量。标题内部拒绝控制字符及 U+2028/U+2029。清除后 Core 存 NULL 并保留原会话编号。只递增 `metadata_revision`，会话状态转换只递增 `version`。标题的报错和长度规则在 AppKit 与 Core 一致。

迁移 012 原地扩展 conversations 并新增账本。Core 在 BEGIN IMMEDIATE 内先按 Owner 和 request_key 查回执，再校验方法与冻结载荷。新写入核对父角色活跃状态、权限代次和目标版本。归档撤销该会话的 queued，并在同一事务提交回执。回执插入失败回滚所有本次写入。成功重放从回执取原 ID 并读取当前资料。同键异方法或异载荷返回 `id_conflict`。完成提交后 Core 唤醒 driver，活动回合按原会话代次失效。

AppKit 持久保存管理请求后派发。快捷新建由 launcher 先保存请求，再通过同一 Core 方法取得 ID，然后显式绑定。绑定完成后确认原请求。新入口检测到旧 Core 时提供升级提示，旧 CLI 保留原生命周期方法。
