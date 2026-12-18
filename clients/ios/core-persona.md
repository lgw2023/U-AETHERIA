# IOS-12 · 角色人格管理中心

关联 #232。共享权威详见 [ios12-persona-control-authority.md](../../docs/quality/ios12-persona-control-authority.md)。基线 IOS-11 main 7fbfa25d3f8445df40cb1e1eb6a3eabfc837e9a5 / tree 7728a31654415c51c6b0ad5d0822b8db3e26993a，schema20。本轮集成已合入 main 的 A27 #231，实际 Store.VERSION 为 21。首期只管理已有 Persona 和已有候选，不提供模型反思、自动评估、角色观察新建、外发用途授权、后台调度、身份/资源或生产配对同步。

## 私有协议

独立 CoreBridge(persona_center=True, role_selection=True, multi_conversation=True)，drop_persona_response=True 仅合成故障夹具。建议 Debug Simulator --preview-core-persona；旧 Mock 与 IOS-04～11 fixture 不扩大。所有 /ios12 POST 继承原 bridge_id/core_generation/character_id/conversation_id envelope、Owner 注入、已核对 exact tuple grant、Bearer/Host/Origin、JSON 32KiB/128KiB 限制。Core owner 必须精确声明 persona_review=1/persona_control_receipts=1。禁止退回旧 persona_control 进行新写入。

| 路由 | 额外请求 | 额外回复 |
| --- | --- | --- |
| /ios12/status | 无 | stamp |
| /ios12/current | stamp | stamp, persona |
| /ios12/versions | stamp,cursor | stamp,items,next_cursor |
| /ios12/version | stamp,version | stamp,persona（历史详情） |
| /ios12/candidates | stamp,cursor | stamp,items,next_cursor |
| /ios12/inspect | stamp,candidate_id | stamp,candidate |
| /ios12/control | stamp,request_key,change | 原stamp,request_key,receipt |
| /ios12/control-outcome | 同原control请求 | 原stamp,request_key,outcome；仅committed含receipt |

stamp 精确五字段 permission_version/anchor_version/persona_version/control_revision/memory_revision；前3正整数，后2可为0。读取先后核对同 stamp，过期409。stamp 不是永久证据授权，Core 每次判断当前有效性；client lease 必须在换绑、重启、后台、撤权时退休。普通 read 无业务写入。current/历史 preview 来自 persona_get 的已过滤字段；历史版本的 schema/locked/paused 表示**当前控制**而非历史锁或暂停快照。版本 metadata 含 version,parent_version,restored_from,action,created_at,candidate_id；persona 含 paused/field_schema/fields/field_origins。历史 detail 另含 field_changes/reason/evidence_refs（Core 来源元数据，不把元数据称为原文）。schema 按 Core field_group/mutability 显示 writable/locked，identity/dynamic/relationship 不可写。value 采用 Core 精确 value/scene 两字段与240 ASCII JSON字节限制，清除 edit value=null；回滚追加新版本而不删除旧版本。候选列表不返回理由、值、引文和来源；inspect 显式读取真实证据。A26 详情保留全部 Core 返回的送审记录及 preview_number/model_cited、原 quote 和审核后的 content；失效内容/理由/证据撤下。不按引用标记过滤依赖。接受不等于模型用途授权。

页固定10条；cursor null 或 {binding,after}，binding 为 route/scope/bridge/generation/stamp 摘要，after 版本整数或候选稳定 ID。Core 可能过滤掉已失效候选，短页甚至空页仍可有推进的 next_cursor，客户端禁止提前判定结束。拒绝跨 scope、代次、stamp 或不推进游标。

control/outcome 原 change 使用 Core 七种人工 action 的严格 shape（edit,lock,pause,rollback,accept,reject,edit_candidate），expected_persona_version 必须等于 stamp。禁止 auto。bridge 前检前冻结完整原 scope/原 stamp/key/action/payload hash，任何异角色/anchor/载荷复用拒绝。实际写调用 guarded，先核对 stamp 再提交；Core 在事务中再次核对权限、anchor、人格/控制/记忆修订和目标 CAS。原成功回复是最小历史 receipt（action/version/control_revision，候选动作另 status/candidate_version），不是当前人格。outcome 不要求角色/anchor 仍 active，仍走原 grant、当前 Core generation、原冻结请求，只向 Core 发送 payload digest。committed 结束原 pending 后按当前权限另读；not_committed 结束原 pending，若继续必须重新读取、确认、新key；unknown 保留原 pending，不自动重发。归档/恢复角色或原会话生命周期推进的永久 fence 可证明原 guarded 命令未提交；同权限和anchor下查无行仍 unknown。历史回复不恢复失效内容。桥不使用 SQLite 作为产品权威；audit 只对实际 persona_reviews/request_hash 与最小回执、fenced no-row、是否已交付核对。网络和原生专项分别核对每次请求时的字段来源、锁和暂停状态。

## 固定交接提交 8f12785 的验收范围

共享 authority 隔离8/8、bridge PersonaCenter 隔离8/8（Python3.13.5，stub Core/域与真实内存/文件 SQLite）。受测 module/test blob: persona_control_authority.py 93e898f1272c776bf18472e1b5f567c048cc614e / test_persona_control_authority_protocol.py 66ec8a4ed8c954a4bf007c89664981b92928a643；persona_center.py 7f01b5a71225b76da11937bbd1c4bcea35360544 / test_persona_center_protocol.py 9ec179db444233370ac896bb26abfb1c7c85e82b。新增实际 Store、HTTP boundary 与 Host/Core 集成测试是待完整 checkout 实跑源码；真实 Mac 尚未验收。先执行新增测试和全部旧桥，再修正实际缺陷，不放宽断言。重点验证同PersonaVersion 的旧 Mac lock/pause ABA、真实角色/会话退役、事务后 HTTP409精确透传、只读历史结局、候选来源失效与回滚。旧 Mac digest、手工优先及 A26 依赖语义不变。

Swift/SwiftUI 待实现：独立严格 DTO、有界 URLSession、当前与历史独立 lease、分页、候选详情、编辑/清除、锁/暂停、版本回滚、接受/编辑后再审/拒绝、原键 outcome 与当前分离。角色人格跨同角色会话共享，原命令仍限定原 anchor；不把人格锁当作禁止用户手工编辑，或将暂停解释为 A27 后台任务开关。IOS-08/09/10/11 pending、未决聊天和新控制互斥；保留原草稿和工作区，冲突保留输入并重新核对。完成独立 persona-network 第17阶段与第11原生桥，同次新 XCResult 附件；两夹具各自实际 HTTP/SQLite/Swift 或 UI 对账，真实合成 A11/A26 已有候选，A26四来源含未引用依赖；校验十五用途表普通夹具零行，合法 A26种子另证。测试同 epoch unknown、两种权限/lifecycle fence、错 scope/key/version/引用、原键恢复、真实 Core 重启、失效与历史不复活，读/人工管理零模型准入。

保留 IOS-11 的143 Core bridge、117 renderer Python、202 Swift、29 UI、16阶段、10桥16附件全部基线。schema 精确引用实际 Store.VERSION。若 A27 合入，实际核对新用途/迁移/控制修订单调性及共享文件，保留两线规则。最终同一干净提交串行仓库四组、完整 iOS门禁（预计17阶段），全 exit0、零跳过，两摘要 clean_commit=true；同构建深浅色、最大字号、横屏键盘、减少动态、AX、焦点和旧工作区；共享 Core 受影响 Mac 原生/常驻按 AGENTS.md。DCO、非强制快进、失败保全、owned清理、GitHub回执回读；本地 Codex 核对 PR head 和受测文件树前，PR 保持 Draft，Issue 保持开放。GitHub Actions关闭，完整证据留本机SSD，真机/VoiceOver实听/真实素材/Provider/生产同步未测明确记录。


### 远端追加实跑记录

Python 3.13.5 对实际 Peer.call/read/send/receive 源码（内存 transport，conversation 常量 stub）新增6项错误透传测试，6/6通过。关闭隔离 SQLite 测试连接、修正大小写负例后，三个隔离套件在同一次执行中合计22/22通过，无资源泄漏警告。实际最终受测 Git blob：authority 93e898f1272c776bf18472e1b5f567c048cc614e、authority protocol 66ec8a4ed8c954a4bf007c89664981b92928a643、bridge 7f01b5a71225b76da11937bbd1c4bcea35360544、bridge protocol bcaaae5b5debbcf3c1429b0f876c9146c6fe1c47、wire f00f60cb70afa5810856db7b13b9761162d9d778、wire protocol a1b6b260728d3aa769080f18c64f363738ef811b。完整真实 Store、Host/Core、Swift 与 Mac 尚未执行；前文早期隔离测试记录的旧测试 blob 仅用于历史对照。


## Mac 客户端与验收入口

IOS-12 已接入 A27 合并提交 af4fdc1 的 021 迁移。Owner 能力同时发布 continuous_memory 和 persona_control_receipts。Debug Simulator 通过 `--preview-core-persona` 读取本次桥配置。在人格页显式复核字段、候选或历史版本后才可确认变更。换绑、后台或权限失效时撤下正文。停留在页面期间按读租约复核当前及已选详情，核对成功时保留输入中的草稿。桥代次变化后，用原请求的 scope、stamp、change 和 key 在同一 authority 上核对历史结局。

`clients/ios/scripts/validate.py` 将 persona-network 加在 memory-network 之后。网络探针和 XCTest 各启动独立 Host、Core、端口和 SQLite，分别保留 HTTP 事件、实际客户端响应及逐请求数据库快照。两套夹具先记录普通库的十五表计数，再用真实观察与记忆审核路径选择四份合成来源。预播种通过 A26 原权限、一次额度、DSH 和独立本机回环接收器，核对实际 POST、持久 attempt 与四条来源后关闭种子授权。回环结果只引用其中两条。此步骤使用 m0/runtime 锁定的本机依赖，也支持通过 AETHERIA_IOS_TEST_DSH 指定同版本入口。iOS 管理操作的模型请求增量为零。遗忘未引用来源后，当前视图、历史预览和回滚按实际依赖过滤。第十一桥的客户端观察只从当次 XCResult 的 persona-native 附件导出。

离线恢复以保留在 Simulator 客户端进程内的冻结命令为基础，覆盖网络断开、切换前后台与独立 Core 进程重启。
