# IOS-11 原生角色长期记忆中心

在 Simulator 的 Debug 构建中，使用已有 Core 会话配置，传入 `--preview-core-session --preview-core-memory`，从「对话 → 角色长期记忆」进入。要使用跨角色和会话选择，同时开启 IOS-07～10 的参数。启动测试桥时须单独打开 `memory_center`。当前角色和会话来自桥的已核对绑定。

「待审候选」可读取详情、查看冲突和来源、接受、拒绝、编辑或更新同题记忆。「有效记忆」按关键词、类型和主体检索，支持翻页、版本化纠正和停止使用。来源按需读取，每页至多十条，保留来源会话、消息序号和身份。只有 Core 实际返回引文时才展示引文。

每次确认固定原作用域、权限、目标、版本、载荷和请求键。结果待核对时，在原角色与会话中点击「核对原请求」读取只读历史结局。Core 重启后先在「连接」重新连接。确认提交后重新读取当前记忆；未知时保留原请求；权限已推进且 Core 确认未提交时，用户可以重新读取并确认新的审核。

`clients/ios/scripts/memory_network_checks.py --output <仓库外目录>` 调用产品客户端与独立 Host/Core 通信。完整 `validate.py` 另起原生夹具，将本次 XCResult 的 `memory-native` 附件与该夹具的 HTTP、逐次 SQLite 快照、记忆投影及写入回执对账。

## 2026-12-02 · Mac 第二次解阻复验与 A26 组合候选

[PR #228 Mac 复验回执](https://github.com/lgw2023/U-AETHERIA/pull/228#issuecomment-7343080754)：实际受测 `dd7f8b13f39264f23ffe9378c8af99d66db4ea1f` / tree `eb25092534979f1266aa071eb3f7e903b9ea75ed`。三个原竞态的 SQLite 结果已修正，前两例 HTTP/outcome 通过；第三例 guarded reject 在权限 1→3 后零写入、not_committed，但首次 POST 502 core_rejected 而非 409 memory_permission_changed。原因是 Peer.call 把私有精确错误折叠为 request_rejected。本机独立副本精确两行补丁后 Store+记忆32/32，全桥首次140/141（原 context-reset 丢回复 RemoteDisconnected 未出现），同一副本复跑141/141。旧失败保留，不视作当前实际 head 正式通过。

远端已将原补丁不变落地于 `28bc5f85163765a4b9550a3246741dd902c61a9c`，新增 m0.tests.test_memory_review_wire 的六项实际 Peer NDJSON 隔离回归，原 wire 5/6、补丁后6/6。仅 method=memory_review_guarded、非 SDK 且精确 memory_permission_changed 才透传；不扩大 PUBLIC_ERRORS，不将通用 request_rejected/502猜测为权限变化。使用实际 Peer.call/read/send/receive，内存 transport 和 conversation 常量 stub；不是完整 Host/Core 或 Mac。A26 的 wire 也应用同一两行，原 A26 blob 4f73a0cae65b1483dc3a7e0130c70e1d74231c74，修正 blob 1d11d588c6e777903fdccd8e29cd3af7a13b788c，隔离6/6。

main 已合入 A26 #229，实际提交 `a2b947735d785c0c094147aa45cddc11e574d653` / tree `6d4c06643e9c0227e9ac5d8e416935a63eb2dd5d`，Store.VERSION=20。IOS-11 分支整合此 main；以 A26 完整树为基底，四个重合文件 core.py/host.py/memory.py/wire.py 分别只移植原 guarded capability/dispatch、精确 Host 字段、交易 helper 和两行透传；保持 A26 role_observation/reflection、旧审核与新增 PUBLIC_ERRORS。没有新增迁移。新组合未实跑完整仓库/Mac；不得引用 schema19 的32项、141项或旧4+15门禁作为当前组合结果。

本地优先在实际合并 head 跑 wire、Store authority、旧 Memory/A25/A26、真实 HTTP 第三例，确认 409 + 零写入 + not_committed。再跑全桥并针对原 context-reset RemoteDisconnected 偶发失败进行确定性诊断和保留失败证据；不得用简单重跑或放宽断言掩盖问题。按当前 Store.VERSION 精确检查 schema20；迁移 019→020 与 A26 旧数据兼容，原十表外还要以实际 SQL 检查 role_observations、reflection_grants、reflection_attempts、reflection_evidence_review、reflection_text_grants，普通 IOS-11 本机提取夹具全部为零；独立 A26 合法种子另证。确认 guarded 修改没有破坏 A26 来源/记忆失效与依赖人格投影，实际遗忘观察后撤销派生字段、原 A25/A26 额度及用途授权不扩大。之后继续产品 Swift/SwiftUI、正式16阶段、第10原生桥和同次记忆附件。全程保留 Draft/Open、Actions关闭、不访问真实资料或 Provider。Mac 桌宠常驻要求按实际受影响范围及 AGENTS 执行，不能把 A26 原正式观测冒充新组合实测。

# IOS-11 记忆中心：共享 Core 解阻候选

关联 #227/#228 和 [共享 Core 新契约](../../docs/quality/ios11-memory-review-authority.md)。以 Mac 已复现提交 `0a3dcb97d922a063d761539bc920403a7bdd9361`（tree 8edce0a29874f571e1ed7a1234992c6749da0356）为直接基线；保留旧三例原始证据与 4+15 基线验收回执。当前是修复候选，不是新正式 Mac 验收。A25+IOS-10 schema19 原生组合已于旧提交补齐，后续仍按最终干净提交完整跑。

## 变更后的第七条私有路由

`/ios11/review` 的 HTTP 字段与原协议不变，但只调用 Core `memory_review_guarded`，不得降级到旧 `memory_review`。新增 `POST /ios11/review-outcome`，请求字段与 review 完全相同（原 scope、进程代次、expected_permission_version、target_id、request_key、change）。客户端无需另行实现 JSON hash；桥按原冻结载荷计算两级 digest，仅把 payload_sha256（不含正文）及原 scope/key/permission 送入只读 Core outcome。旧 Core 必须通过两项精确能力标记 assisted_memory=1、memory_review_receipts=1 才开放本模块。旧 IOS-04~10 夹具仍不开放新路由。

成功的 outcome 回复保留原 envelope、request_key、permission_version（**原命令权限**，不是现行授权），outcome 为 committed / not_committed / unknown。committed 独有 receipt：action/status/version，以及 accept/update 的 memory_version。不返回 memory_id/candidate_id、正文、证据或当前投影；若需要新对象 ID，另走当前获准的列表/详情读取。其他两个 outcome 不得含 receipt。仍检查桥身份、精确原 tuple grant 和当前 Core generation；只读 outcome 不要求原角色/anchor 当前 active，不执行 memory_review、无业务写入。只有新 Core 同一连续 authority 的实际权限已经推进且无匹配持久行才可证明 not_committed。同 epoch 查无记录仍 unknown。

桥在权限前检前即冻结该 key 的 scope/权限/target/action/digest（包括第一次被归档前检拒绝）；后续异载荷/异 anchor/异角色拒绝。不改变原 key、原 permission、原 CAS 或原 payload。Core 写事务检查权限；桥事后检查失败仍可能已提交，按原命令显式查询。桥 ledger audit 单独记录 memory_outcomes，与原持久 receipt 的最小投影匹配才计为已核对。not_committed 还需 SQL 无原行且权限实际推进；unknown 不算完成。证据上界、响应大小与最终代次检查保留。

## 客户端恢复与验收

- 有效权限下网络丢失可显式读取 outcome；committed 结束原待决，当前投影仅另行刷新。旧接受回执不能覆盖已纠正新版本。
- 归档/恢复导致读取拒绝，撤下正文和依据；不能用新角色替换 pending。允许在同一 bridge/Owner 的原 anchor 获得最新进程 generation 后仅核对历史 outcome（不能用普通 active-only 握手冒充原 scope；可用现有 bootstrap 代次核对路径，保留原目标）。恢复后不自动展示内容或重试。
- not_committed 结束旧 pending，若用户仍想写须重新读取当前权限/目标，重新确认新 key。unknown 仍阻止重复写与换绑；不把错误码或无行当作失败。不可跨数据库回退或 authority 推断。
- 原两条“缺失历史回执/过期 reject 写入”的复现测试在修复候选中分别改名并反向断言：test_lost_committed_receipt_resolves_after_archive_and_restore、test_reject_cannot_commit_after_checked_permission_has_expired。旧测试和日志固定于旧 SHA，不再把复现 bug 当作通过条件。第三条先归档后提交的测试增加 not_committed 检查。原 IOS-10 基线用例逐名保留。
- 先运行 m0.tests.test_memory_review_authority、旧 m0.tests.test_memory 等真实 Store/A25 相关回归；再运行 clients.ios.core_bridge.tests.test_memory_center_protocol、test_memory_center_integration 和完整现有桥测试。实际验证已提交/未提交的同码区别、事务内六动作权限 fence、回执最小披露、错 scope/hash、真实 Core 重启与故障回滚。旧 Mac memory_review 及旧 receipt digest 保持兼容。新 authority 的远端隔离 7 项通过不代表桥接、完整 Store 或 Mac 已通过。
- 通过后继续产品 Swift DTO/状态机、原生记忆中心、跨模块互斥、memory-network、第十桥和同次新增附件。严格区分只读 outcome 与 current，基线 140/116/197/28（旧三例语义转换的映射明确记录），最终新增测试数量以真实记录为准。复用旧网络诊断的 12 次合成聊天、10+1 证据分页、三版本、tombstone/invalidations/context suppression 和原历史回读，补齐新恢复契约实际 HTTP/客户端/SQLite 逐时对账。

下附原候选接口和产品范围供历史参考。原文中“尚无 Core 权限 CAS/只读回执”已由本节候选替代，原测试状态仍以实际新验收为准。

---

# IOS-11 · Core 角色长期记忆中心（桥接开发候选）

关联 Issue #227。基线为合入 IOS-10/A25 的 main 7644710aca08229ccffe9a1493c05fa3155702c6，tree 598b66d9671089d5f5765863fbe66b2dfb5d5330，schema 19。A26 #226 独立推进。限定 clients/ios 与 iOS 文档。复用 A5/A25 已有 Memory 权威，禁止新增公共 API、数据库迁移或真实 Provider 请求。

## 初期范围和用户语义

在 Debug Simulator 的既有真实角色/会话选择模式新增独立 opt-in（客户端建议 --preview-core-memory）。显示当前已核对角色；记忆权威为 Owner+Character，当前会话只是客户端 anchor。同角色不同会话可读取同一记忆；不同角色绝不共享数据。查看待审候选、有效记忆、筛选、主动打开证据、显式接受/拒绝/编辑/同题更新/纠正/停止使用。原始聊天继续保留；suppressed_local 表示已在本机停止使用，不表示物理删除或跨设备删除完成。

首期桥不暴露 memory_extract、memory_project、assisted_authorize/submit/recall 或源删除接口。普通候选通过独立合成 fixture 的真实 Core 本机提取播种；既有 A25 辅助候选经相同 review 权威处理，但不自动授予 recall 用途。首期 active search 固定为已有效记忆，不支持查看全部历史版本或 forgotten 内容。证据页普通来源提供原始来源身份和序号，不伪造原文；A25 有 Core 返回的获准 quote 时仅在显式证据页展示。已接受版本证据走现有 exact active fact/summary approved 权威；其他类型若此权威不支持，明确不可用，不放宽 Core 门禁。未解决主体、限制内容和失效候选不展示正文或证据；编辑只改内容，不改主体。完整原文定位如需要，走 IOS-06/10 既有独立 scope/target 核验，不能从证据元数据伪造签名定位凭证。

## 私有桥候选

CoreBridge 新参数 memory_center=True，必须同时启用 role_selection=True 与 multi_conversation=True。drop_memory_response=True 仅用于合成测试；第一笔成功 review 在完成最终 generation 和响应长度校验后故意丢回复。原 IOS-04~10 路由不变。沿用严格 POST、Host/Origin、Bearer、JSON 字段、32 KiB 请求/128 KiB 响应预算。

所有 /ios11/* 请求使用现有 bridge_id/core_generation/character_id/conversation_id，不允许客户端注入 owner_id。每个请求的精确三元组须先获 IOS-10 目标 grant，Core owner 必须精确返回 assisted_memory=1（本候选 A25 能力基线）；当前角色和 anchor 会话须 active。所有响应包含原 scope envelope 和实际 permission_version。status 为只读获取权限代次，其余请求带冻结的 expected_permission_version。bridge 前后复核实际角色权限和 anchor 生命周期；这不是 Core 审核事务内的权限 CAS。

| 路由 | 额外请求字段 | 额外响应 |
| --- | --- | --- |
| /ios11/status | 无 | permission_version |
| /ios11/candidates | expected_permission_version, cursor | items, next_cursor；固定 pending |
| /ios11/inspect | expected_permission_version, candidate_id | candidate |
| /ios11/search | expected_permission_version, query, cursor | items, next_cursor；固定 active |
| /ios11/evidence | expected_permission_version, target_kind, target_id, version, subject_actor_id, cursor | items, next_cursor |
| /ios11/review | expected_permission_version, target_id, request_key, change | request_key, receipt；独立重读 current |

search query 精确三个字段 keyword（至多80 Unicode scalars）、memory_type（null 或 Core 已有类型）、subject_actor_id（null 或稳定 ID）。页面固定10条。cursor 为 null 或 {binding, after}；binding 绑定路由、完整 scope、bridge、进程代次、权限和参数；after 保留 Core 原 cursor（candidate ID、证据 history_seq 或 search 原 dict）。binding 是防止误用的摘要，不是新的权限令牌。Core 的检索 cursor 仍独立验证实际 revision。拒绝非法类型、缺字段、错误 role/anchor/permission/generation、重复项和无进展游标；目录是可变读取不是冻结快照。UI 刷新才读取新列表，错误/权限/切换必须撤下原详情。

candidate 投影：id/version/permission_version/status/memory_type/topic/blocks/subject_actor_id/content；详情额外 conflicts（kind + 对应 ID/version）。受限、阻断、旧权限正文为 null，详情不得补造。active memory 投影：id/subject_actor_id/version/permission_version/status/memory_type/topic/content/assisted。列表不含 evidence_refs 或完整 Core 内部字段。evidence 的 target_kind=candidate 时 subject_actor_id=null、version=实际候选版本，前后核对同一候选；target_kind=memory 时使用实际 subject_actor_id 与 memory version，经 Core 现有 approved 门禁。证据投影 evidence_id/source_event_id/conversation_id/message_id/turn_id/actor_id/history_seq/source_kind/permission_version，quote 仅 Core 实际提供时保留。客户端严格解码有界字段，不把无 quote 的来源称为原文。

review change 精确 action+expected_version；edit/correct 另含原 content（非空、至多1200 Unicode scalars）；accept/update 可选 valid_from/valid_until（Core 毫秒时间，until 可 null）。reject/forget 不接受额外字段。Core 校验内容、冲突、有效时间、主体、证据和 CAS。receipt 是实际 Core 的 candidate_id 或 memory_id、version/status；accept/update 额外 memory_id/memory_version；forget 保持原 memory version，状态 suppressed_local。receipt 不等于当前对象，禁止用它覆盖更新的当前列表或详情。写入后显式重查当前投影。

## 不可变 pending 与必须验证的边界

在同一 owned bridge 生命周期内，request_key 一旦尝试即绑定完整 owner/character/conversation、permission、target、action 和 Core 原 request_hash（按 [target_id,change] 的排序紧凑 ASCII JSON SHA-256）。同 key 同原载荷/原权限可在同一 authority 新 Core generation 显式重放；异角色、异 anchor、异载荷拒绝。不跨 bridge/Owner 恢复，不向 Core 新增字段，不能把原 key 换成其他角色的新写入。客户端保持一个冻结 pending，确认时不可变；普通网络、后台、Unknown、迟到回执、归档、权限变化时不自动重发、不产生新 key、不以列表推断是否提交。

**已知契约限制：** Core memory_review 在查找持久 receipt 之前执行 memory.access；没有独立只读按 key 回执命令，也没有把 expected_permission_version 加入 review 的原子事务 CAS。桥的前后检查不能消除另一客户端在中间改变角色权限的竞态。归档/权限变化或 post-check 拒绝时，原写入可能已提交；客户端必须保留 Unknown、原身份与原 key/载荷，撤下失效内容并阻止重复写入/换绑，不允许修改原 permission 或把拒绝显示为未提交。如果权限代次变化后无法合法恢复，显示明确阻断，由本地 Codex 协调 Core 与 iOS 的契约修订；本包不得擅改共享 Core、绕过权限读表作为产品回执、放宽门禁或宣称已经原子解决。真实竞态若阻断正式交付，先登记证据与所需最小 Core 契约，保留 Draft。

Swift 复用原 bounded URLSession、独立读取/候选/写入 lease。Home/断连/换绑/权限或生命周期失效退役读取，编辑文字按原作用域保存；没有有效读取时撤下旧内容，不轮询或后台自动提取。记忆写入只在明确确认、在线前台、无 IOS-08/09 pending、未决聊天或角色/会话候选时发出；待核对阻止换绑/新写入，普通读取不取消对话。对 CAS 明确冲突要重新读目标，保留草稿，重新确认分配新 key；若先前已有未知提交，不把后续权限拒绝或冲突直接当作无写入。能力缺失/错误类型明确不可用。Mock 页面保持原样，不混用合成资料与真实 Core 显示。

## 测试与正式验收

远端 Python 3.13.5 已对隔离 MemoryCenter 与 stub Core/内存 SQLite 执行9项测试，全部通过。已实测文件 Git blob：
- memory_center.py b689393926c2b21f2ff07683f32bda901ffc3151
- test_memory_center_protocol.py 88f3c4e6e5144552b8ca930b7c7514277c6384bb

bridge.py 的接入及 test_memory_center_integration.py 是待实际完整仓库运行的源码。不要把隔离测试称作真实 HTTP/Host/Core 或 Mac 验收。首先运行真实边界、集成、既有全套桥回归，修复实测问题。检查全部真实 DTO、原生 Swift、独立 memory-network、原生第十桥及新增同次 XCResult 附件。网络和 UI 使用各自真实 Host/Core 和真实 SQLite 的合成角色、同角色至少两个会话、第二角色、真实已提交 Owner 消息与本机提取候选；覆盖分页、同题冲突/编辑/接受/拒绝/更新、纠正、停止使用、原历史保留、旧 evidence/版本、错 scope/Owner/actor、拒绝旧 key、同 key 回执丢失与真实 Core 重启、权限归档及迟到响应。普通 read-only 路径与审批前后业务计数对账。外部更改、旧回执、权限失效时不能用最终 SQLite 投影代替旧观察。

现有 memory_reads 记录 scope/代次和请求/响应 hash，memory_receipts_match_ledger 核对实际 memory_reviews 原 request_hash/action/目标/receipt 与未核对 committed key；它不是完整的逐时内容、来源或 tombstone oracle。新增阶段各自保存逐次 HTTP/Swift 或 UI 与 SQLite 只读投影、memory_versions、来源链、tombstone、invalidations、持久回执和真实 Context 行为对账；既有九桥十五附件全部保留，禁止用网络证据代替原生证据。证据验收负例覆盖伪造 scope、版本、回执、漏操作、来源、混合 fixture、过期 lease。真正授权的 A25 合成预播种如需独立辅助候选，单独记录合法 seed 计数，不使所有 assisted 表零的断言失真。

正式基线 IOS-10：125 Core bridge、116 renderer Python、197 Swift、28 UI、15阶段、九套桥、十五附件。新增 memory-network 后预计16阶段；全部实际数量以执行记录为准。补齐 A25+IOS-10 schema19 完整原生组合。每套新 profile 精确检查实际 Store.VERSION；普通本机提取 fixture 十张用途表（live_admissions/proactive_attempts/proactive_grants/proactive_idle_use/social_use/extraction_grants/extraction_attempts/assisted_results/assisted_versions/assisted_recall）实际 SQL 零行。A26 若并行合入，须检查实际新增门禁与默认关闭、模型用途表，禁止硬编码 schema。

同一最终干净提交串行仓库四组和完整 iOS 阶段，全部 exit0、零跳过，两份 summary clean_commit=true。正式同构建深浅色、最大字号、横屏键盘、减少动态、AX、焦点、原历史/搜索/草稿。只清理 owned 进程/Simulator/配置/资料。DCO、非强制快进、完整回执登记 Draft PR 并 GitHub 回读逐字节一致，完整本机证据留 SSD。GitHub Actions 保持关闭。真机、VoiceOver实听、真实素材、真实模型提取/召回授权、人格管理、生产同步留后续，未执行明确记录。
