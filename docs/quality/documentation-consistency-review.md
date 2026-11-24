# 文档概念一致性与协同复核

**日期：2026-11-21。**

**输入基线：** `main@36beb96bef77275c7d0c9c11db8d03f8d5a96bdb`。

**历史工作范围：** 2026-11-21 的 D0–D5 产品、模块、契约与交付规划复核。第 7 节记录 2026-11-24 的工程基线。

## 1. 结论

文档覆盖已较广，主要冲突来自同一概念在不同阶段、平台或抽象层被重复定义。本轮直接修改相关定义与使用处，并建立[文档协同规范](../implementation/documentation-coordination.md)，把未决内容归并到[唯一OD队列](../implementation/open-decisions.md)。

可由已有决定和实际契约确定的错误已修正；需要选择默认策略或完成技术验证的事项保持Open/Deferred。两类结果分别记录，文档PR合并不使候选自动成为Approved/Frozen，也不证明功能已实现。

## 2. 覆盖范围与协作方式

- 固定同一提交取得全部301个基线文件，其中279个Markdown；逐文件核对Git blob SHA，原文与修改副本分开。
- 认知/产品、架构/契约/数据库、UI/平台/安全/运维三个领域并行审阅；ADR、阶段规划、质量、CI与历史来源另做统筹。
- 对字段锁定、承诺成立、草稿恢复、撤权用途和D5/D7阶段做了跨领域反向复核，修正了第一次编辑后仍残留的歧义。
- 历史证据正文保持原始快照；索引明确它们的来源项目、日期和非现行规范身份。上游/旧端测试不能当作U-AETHERIA实现结果。
- 本轮应用代码、SQL、JSON及workflow未变。机器契约仅修正OpenAPI两个HH:mm时间字段的小时范围，其余待定字段保持草案并显式登记缺口。

## 3. 已处理的冲突与歧义

“已统一”表示定义和引用已修正，不表示对应产品或技术能力已验证。

| ID | 原冲突 | 本轮统一结果 | 定义/追踪入口 |
|---|---|---|---|
| DC-01 | 产品承诺、ADR批准、契约冻结、实现与验收状态混用 | 拆分状态维度；D为阶段、WP为工作包；D5规划与D7真实发行分开 | [协同规范](../implementation/documentation-coordination.md)、[冻结矩阵](../implementation/contract-freeze-and-readiness-matrix.md) |
| DC-02 | GROW-001在追踪矩阵存在但Catalog未登记 | 补登记Proposed/TBD；保持20个唯一Feature ID、10项P0，不自行分配首发优先级 | [Catalog](../product/feature-catalog.md)、[OD-001](../implementation/open-decisions.md#od-001) |
| DC-03 | ADR允许自动成长，Engine/UI又把Core Persona默认user_only写死 | 区分自动演化能力与默认提交策略；两个方向都不冒充获批默认 | [ADR-0010](../decisions/0010-character-growth.md)、[Personality Engine](../backend/personality-evolution-engine.md) |
| DC-04 | 锁定字段被排除出人格上下文；并发先到先得可能覆盖用户选择 | 锁定只限制自动写；有效且获准字段仍注入；用户明确编辑优先，旧候选重评 | [Persona Schema](../backend/persona-schema-and-evolution.md)、GROW-09/COG-19 |
| DC-05 | Recent/Model、Summary Memory与摘要缓存混同 | 区分认知用途、持久实体和派生缓存；纠正/遗忘/删除不套同一状态机 | [Cognition Glossary](../backend/companion-cognition-glossary.md)、[Memory Model](../backend/memory-domain-model.md) |
| DC-06 | 用户编辑、Perception Provider等被描述为第二数据库写入者 | 用户提交命令，Provider产生观察；权威领域写入在Mac Core事务边界内 | [Module Boundaries](../architecture/module-boundaries.md)、[Ownership Contract](../database/ownership-and-transaction-contract.md) |
| DC-07 | Goal被接受、角色单方承诺、双方约定和任务完成互相推导 | 单方表达、Shared Commitment、现实Task各自有证据；已送达不足以证明双方接受；DND通常仅抑制投递 | [Goal Model](../backend/goal-and-commitment-domain-model.md)、[ADR-0009](../decisions/0009-dialogue-and-audio.md) |
| DC-08 | 静默也发送“我先不打扰”通知；忽略反馈可能被当作关系扣分 | silent无投递；忽略/拒绝调节打扰，不惩罚关系或人格 | [Proactive Policy](../product/proactive-companion-policy.md)、PRO-14 |
| DC-09 | L3同时表示输入活动与系统音频 | L3统一为粗粒度输入活动；系统音频独立PER-004；L1/L2权限分开 | [Perception Policy](../backend/perception-policy.md)、[Scenarios](../product/perception-scenarios.md) |
| DC-10 | 提示、系统授权、配对、数据用途授权被合并；撤权被当作全删 | tip不授予权限；按purpose/scope/recipient撤回；已有历史按独立授权处理 | [ADR-0011](../decisions/0011-data-permissions.md)、[Permission Flow](../ui-ux/user-flows/permissions.md) |
| DC-11 | 复制、归档、恢复、导出与角色身份变更混同 | 复制新ID；归档/恢复保留ID；不复制私人经历/权限/凭据；恢复重验、不过期重放 | [ID-001](../product/feature-specifications/ID-001-identity.md)、[Portable Export](../specifications/portable-export.md) |
| DC-12 | 消息要等UI回执才入库，accepted/显示/播放/已读混成完成 | Core持久提交独立于表现；临时delta与历史分开；各通道保留真实回执 | [E2E Contract](../architecture/end-to-end-interaction-contract.md)、DIA-01/02 |
| DC-13 | HTTP/WS各有回合写入口，流消息被当作同名域事件 | REST创建/取消；WS流、订阅、回执；turn.completed不冒称已注册的dialogue.turn.completed | [WebSocket](../api/websocket.md)、[Event Catalog](../specifications/event-catalog.md) |
| DC-14 | 多套IPC字段与旧ADR Event示例并存 | IPC以当前Command Schema为草案；旧id/type/version示例明确历史输入及转换要求 | [Process IPC](../specifications/process-ipc.md)、[ADR-0003](../decisions/0003-state-and-events.md) |
| DC-15 | request/operation/event、version/generation、cursor/watermark混用 | 明确不同身份、并发、代次及水位；流片段使用message_id+sequence，领域Message序号另管 | [API Standard](../api/engineering-contract-standard.md)、[Local Sync](../database/mac-iphone-sync-protocol.md) |
| DC-16 | 重连自动发送未发草稿；pending_local被当成Host queued | 未发草稿保留；仅明确提交且获准排队的命令恢复并重验 | [DEV-001](../product/feature-specifications/DEV-001-device-sync.md)、[Client State](../frontend/state-management.md) |
| DC-17 | 配对撤销被描述为离线设备即时擦除 | Host立即拒绝；客户端获知撤销后清理；本机移除不伪报Host已撤销 | [Device Pairing](../security/device-pairing.md)、DEV-02/03 |
| DC-18 | Electron/Python被写成已定；旧Windows双平台覆盖当前首发 | 使用Host/Core职责与候选实现区分；当前macOS+iPhone，Windows为后续范围/旧数据来源 | [ADR-0021](../decisions/0021-macos-ios-client-architecture.md)、[Frontend](../frontend/architecture.md) |
| DC-19 | Voice/iOS分享/APNs/成人能力出现在架构后被提升为首发必有 | 保持Catalog优先级；APNs服务待OD-017；成人开关测试仅适用获批交付的Mac构建 | [Capability Matrix](../platforms/capability-matrix.md)、[ADR-0027](../decisions/0027-distribution-and-content-policy.md) |
| DC-20 | Avatar预览等于应用、无声音也表现为speaking或伪口型 | 预览独立；最新代次首帧回执确认Active；无Voice不伪造播放 | [Presentation Binding](../specifications/outfit-and-presentation-binding.md)、[Avatar Behavior](../specifications/avatar-behavior-model.md) |
| DC-21 | 备份是否加密未定与私密备份加密要求冲突；选范围可能绕过删除水位 | 要求与格式选型分开；恢复先隔离核验，选择范围不解除水位检查 | [Backup Policy](../operations/backup-encryption-and-recovery-policy.md)、[OD-027](../implementation/open-decisions.md#od-027) |
| DC-22 | 页面/矩阵列出不存在的历史/复制/归档/删除API与完整receipt | 标出真实method/path/operationId；未声明项作为OD-021缺口，不假造路由 | [Operation Matrix](../api/operation-idempotency-pagination-matrix.md)、[Feature Traceability](feature-contract-traceability.md) |
| DC-23 | HH:mm草案允许24–29小时 | start_local/end_local限定00–23小时、00–59分钟；只修确定范围错误 | [OpenAPI](../api/openapi.yaml) |
| DC-24 | Outbox被描述成发布恰好一次，decision/多通道delivery被合并计数 | 可至少一次传递；消费业务效果幂等；延后重评保留历史，各目标/通道独立回执 | EVT-01/03、PRO-05；[验收矩阵](../implementation/acceptance-matrix.md) |
| DC-25 | CI文档宣称链接/Feature/ADR检查已启用；历史审计被当当前事实 | 按实际workflow区分当前检查与未来门禁；CA/WP审计标明历史基线并指向本复核 | [CI/CD](../delivery/ci-cd.md)、[历史审计](contract-audit.md) |
| DC-26 | DCO要求与“DCO候选”冲突；软件许可被误延伸 | DCO sign-off要求保留，待启用的是自动门禁；文档CC BY 4.0和资产许可分别处理 | [OD-038/039](../implementation/open-decisions.md#od-038)、[ADR-0026](../decisions/0026-open-source-licensing-and-assets.md) |
| DC-27 | Runbook初始30分钟像SLA；发布监测像默认遥测 | 初始响应步骤不承诺时限；责任/SLA待定；监测限已批准统计和主动诊断 | [Incident Runbook](../operations/security-incident-runbook.md)、[OD-035](../implementation/open-decisions.md#od-035) |
| DC-28 | 待决项重复、索引断链、DIA-01/02缺失、SEC12审计与测试ID重名 | 90旧记录映射38组；修战略入口和WP索引；补DIA用例；审计改SEC12-F、测试保留SEC12 | [OD队列](../implementation/open-decisions.md)、[WP-12 Audit](wp12-security-privacy-operations-audit.md) |

## 4. 仍待决定或验证的内容

这些是已归口的设计缺口，不以另一篇文档的隐含默认替代：

| 范围 | 具体内容 | 统一入口 |
|---|---|---|
| 产品默认与范围 | Core Persona默认自动提交、GROW优先级、记忆晋升、关系量表、Goal接纳、感知/主动默认值 | OD-001..010 |
| API/协议 | 身份生命周期、聊天历史、Delete Source、权限写入；配对proof/批准/凭据；Operation清理阶段；WS/Receipt/Snapshot/ACK；幂等/If-Match/ETag/分页 | OD-021..026 |
| 机器草案尚有不一致 | pairing_code响应writeOnly注解；Reminder混在channel枚举；PersonaPatch约束与读取结构不同；忘记的版本前提；Avatar expected_version为可选 | [Operation Matrix](../api/operation-idempotency-pagination-matrix.md)、OD-021/022 |
| 数据与恢复 | 多套SQL合并成唯一生产模型、编号migration、保留期限、删除水位、离线资格、缓存及备份密钥 | OD-025..030 |
| 平台与发行 | 应用壳/Core、Live2D、IPC、支持矩阵、实际Provider、最终权限和发行证据 | OD-011..020、OD-028..035 |
| 治理 | 责任人落实、私密安全渠道、DCO自动化、文档许可、公开资源托管 | OD-035/038/039/040 |

每组都有牵头领域、检查点、依赖、定义入口和完成依据；未任命的领域没有填入虚构人员。D6技术执行与D7实现继续遵守现有阶段授权。

## 5. 本轮实际验证

| 检查 | 实际结果 |
|---|---|
| 固定基线完整性 | 全部301个原始文件Git blob SHA与输入提交一致 |
| Markdown文件、内部路径与锚点 | 281份Markdown、1268处相对链接；缺失文件/锚点0 |
| Feature与覆盖映射 | 20个唯一Feature ID，10项P0均覆盖P0 Closure/Traceability/UI Coverage；未知引用0 |
| Module/ADR索引 | 20个逻辑模块与规格索引一致；27项ADR均在索引 |
| 验收引用 | 总验收矩阵159个唯一场景ID（含Spike计划），已检查的两位编号引用/区间无缺失；状态仍Planned |
| OD归并 | 38个稳定锚点；原90条记录各映射一次，无遗漏/重复 |
| OpenAPI结构 | 30个path、35个operation、35个唯一operationId，内部$ref可解析；13个写操作保持原范围 |
| IPC/Event草案 | 9个命令、27个事件名称唯一；payload引用可解析；Schema结构检查通过 |
| HH:mm范围修正 | 对两个时间字段各检查100×100个两位小时/分钟组合，共20,000例；每字段只接受合法的1440个时间 |
| Markdown结构与差异 | 代码围栏成对；git diff --check通过；没有应用代码/SQL/JSON/workflow变化 |

这些检查在本轮临时静态核验中执行；未添加或宣称新的持续CI门禁，也未运行新的技术Spike。


结构检查不替代语义评审；静态通过也不等于已有生产API、迁移链、加密实现或平台验收。远端CI执行结果以本次PR的真实运行记录为准。

## 6. 后续维护入口

日常变更先读[文档协同规范](../implementation/documentation-coordination.md)，按定义入口及联动表更新；未决内容继续使用OD-ID。完成决策时同步ADR、产品、UI、契约、数据和验收，不再建立相互独立的待决表。历史审计保留编号供追踪，当前问题状态由对应OD与证据更新。

## 7. 2026-11-24 main 基线校准

固定 `main@824021525c73c9b3ea38b172386da6142f409a81`。PR #34 为 M2.3 设计基线，PR #35 为依赖本机私有素材的工作坊。基线的 [Documentation Contracts](https://github.com/lgw2023/U-AETHERIA/actions/runs/45343583416) 和 [Avatar Asset Boundary](https://github.com/lgw2023/U-AETHERIA/actions/runs/45343583400) 均通过。当前进度以 [实施路线](../implementation/roadmap.md) 为准。

| 核对面 | 实际证据与状态 |
| --- | --- |
| 20 个逻辑模块 | 20/20 在规格索引中有入口。D6、M0/M0.1/M0.2、M1.0–M1.4、M2.0–M2.2 的本机范围逐条链接实测。M2.2 虚拟扩展屏仍待补测。M2.3 设计已合并，生产实现未开始。 [模块索引](../architecture/module-spec-index.md) |
| 10 项 P0 | 10/10 具备产品规格、UI、接口/IPC、数据、权限/失败和验收的跨层条目。每项实现证据和待补闭环见 [P0 追踪](feature-contract-traceability.md#p0-执行顺序与本机证据)。 |
| 9 个 E2E | E2E-01 至 E2E-09 仍为 Planned。活跃 Core/DSH、桌宠回执和主屏 L1 有组件级/本机流程证据。 [产品 E2E](end-to-end-acceptance-matrix.md) |
| HTTP / IPC / Event | OpenAPI 3.1 草案 30 个 path、35 个唯一 operationId、13 个写操作声明幂等键。当前是 10 个候选命令和 27 个候选事件，全部 schema 指针、payload 与 envelope fixture 通过。第 10 条是 M2.2 的 `permission.local_capture.change`。审批、冻结及跨客户端生产实现证据仍待完成。 [冻结矩阵](../implementation/contract-freeze-and-readiness-matrix.md) |
| SQLite | 草案分别为 Core 26、relational reference 17、device sync 8、iOS cache 10。独立 M2.3 SQL 有 4 个提议表。本机运行链 `aetheria_m0/migrations/001.sql` 至 `007.sql` 迁到 v7，有 57 张应用表、28 个触发器及零 FK 违规。生产数据模型、完整同步链与恢复演练仍待交付。 [WP-11](wp11-database-sync-audit.md) |
| 38 组 OD | 35 Open、3 Deferred（008/018/040）。各项牵头领域、检查点和依赖以统一队列为准。保留 OD-007/023/024/027/031/033/034 的原值。 [待决队列](../implementation/open-decisions.md) |
| UI、设备与发行 | 无正式 Figma 交付记录。iPhone Simulator 有 Renderer 本机证据。iPhone Client、配对 TLS 与密钥、撤销和加密缓存、主动调度和同步、备份及恢复、Provider 实际登记、签名与公证、App Store 隐私验收均待对应生产范围证据。 [WP-12](wp12-security-privacy-operations-audit.md) |
| Git | 逐项对比 36 条原远端分支与 15 条原本地分支，关联合并记录、祖先与等价 patch。 [分支盘点](git-branch-audit-2026-11-24.md) |

### 本轮执行

macOS 26.5.1、Xcode 26.6、Python 3.12.13、Node 26.3.0、SQLite 3.54.1。`python3.12 -B scripts/validate_protocol_contracts.py` 校验 27 个事件和 10 个命令的 payload/envelope。`python3.12 -B scripts/validate_sqlite_contracts.py` 通过关系负向测试。`npx --yes @redocly/cli lint docs/api/openapi.yaml` 退出 0，27 个草案警告，含通用 4xx 缺失、tag 描述和 info license。依 CI 顺序执行 4 份草案，零外键违规。用 `Store` 另建临时库验证本机编号迁移。全量 Python 124 项、Node 9 项均通过，命令详见 [原生回归记录](avatar-workshop-macos-regression-2026-11-24.md#命令与证据)。

### WP-10、WP-11、WP-12 收敛顺序

1. WP-10 IPC 与 WP-12 身份门禁。先确认每个 sender/receiver 的认证来源、Owner/Character scope、permission/version、expiry 和 generation，执行错误主体、迟到及重放的负向测试。依赖 OD-021/023/024/032 和 SEC12-F01。
2. WP-10 公共协议。逐个审查 35 个 operation 的请求/成功/错误、分页、幂等、expected_version。绑定 10 个 command 与 27 个 event 的 producer、consumer、authority、重放和留存。依赖 OD-021/022/023/027，先完成文字主线，再挂接权限、表现和同步。
3. WP-11 单一生产 DB 路径。核对 FK、唯一、check 和 trigger；执行版本矩阵、backfill、rollback 与 `foreign_key_check`。同一事务边界明确 Outbox、Inbox、Idempotency、Operation、Tombstone 和 Sync Cursor 权威及回收。依赖 OD-025/026/027，覆盖 DB11-01 至 DB11-08。
4. WP-11/12 双端边界。验证配对 proof、可信 Host TLS、iPhone 设备密钥与缓存加密、失窃撤销和重连水位。依赖 OD-026/028/029，覆盖 SEC12-F01/F02。
5. WP-12 备份和运营。实测加密备份、隔离恢复、删除水位与 RPO/RTO；核对真实 Provider 配置及条款、诊断保留、响应责任和签名/公证/App Store 证据。依赖 OD-027/030/031/033/034/035，覆盖 SEC12-F03 至 F05 和发行门禁。

逐项落地时沿用 [Feature 追踪](feature-contract-traceability.md)、[ADR/OD](../implementation/open-decisions.md) 和[验收矩阵](../implementation/acceptance-matrix.md)的权威引用。

## 8. 2026-11-24 角色美术制作文档补充

以 `main@1dd01dfbc7b5b2185fd7b31609d450b4edf419b4` 核对现行工坊代码、产品与表现规范，新增[角色美术制作目录](../art-direction/README.md)和[交付计划](../art-direction/delivery-plan.md)。具体检查及证据范围见[外观文档审查](avatar-art-direction-review-2026-11-24.md)。

本轮新增 OD-041，当前队列为 39 组（36 Open、3 Deferred）；前文 38 组为对应历史基线。默认 DeepSeek 与八款外观保持，原创形象和美术数值为 Proposed；16 项 ART-QA 为 Planned。本次文档合入不增加原画、模型、Figma 或平台实测完成状态。
