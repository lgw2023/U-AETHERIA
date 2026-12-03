# IOS-12 私有人格控制权威 · 开发候选

关联 #232。固定基线 main 7fbfa25d3f8445df40cb1e1eb6a3eabfc837e9a5 / tree 7728a31654415c51c6b0ad5d0822b8db3e26993a，schema20，A27 #230/#231 独立。新增命令仅当前可信本机 Owner 私有 Host/Core，不改公开 API，不新增迁移。

## 权威与原子确认

原 persona_control 保持旧 digest、输入、返回值和自动版本之后手工 edit 的既有优先语义。仅将其已存在的交易内业务变更与 persona_reviews INSERT 抽为 _control_locked。新 owner.persona_control_receipts=1 表示三个新增命令可用；旧 Core 禁止降级。

- persona_control_stamp：精确 owner_id/character_id/conversation_id。只读一致快照、active角色及anchor。返回 permission_version、anchor_version（会话生命周期 version）、persona_version、control_revision（该角色 persona_reviews 最大 seq，空为0）、memory_revision（该角色 memory_reviews 最大 seq，空为0）。
- persona_control_guarded：同 scope + request_key、expected_permission_version、expected_anchor_version、expected_control_revision、expected_memory_revision、change（原 action shape，含 expected_persona_version）。七种人工 action，拒绝 auto。BEGIN IMMEDIATE 后读权威角色及 anchor、核对权限和 anchor 版本；按同键原 hash 先找历史回执，否则严格比较 PersonaVersion 和两个修订号，再调用原 _control_locked。新路径不自动 rebase。候选 CAS、字段可写、锁、有效依据和回滚来源仍由实际 Persona 域裁决。写回执与状态变化在同一事务，错误回滚。persona_reviews 的 AUTOINCREMENT seq 覆盖旧及新人工控制，不因 lock/pause 不推进 PersonaVersion 或 ABA 而失去修订。memory_revision 使已审核来源的变更退休确认；不是全部外部证据资格的代次，域继续按写入时实际资格重查。anchor_version 防同会话归档恢复后旧确认复活，不把角色人格改为会话私有。
- persona_control_outcome：同 scope/key/四原 expected 数值，去掉 change，改传 payload_sha256。只读一致快照，允许原角色/anchor 归档，核对精确旧指纹。匹配持久行返回 committed 和最小 receipt；无行且原权限或 anchor 生命周期确实推进时返回 not_committed（连续同一 authority 下旧命令已永久被挡），同代次缺行仍 unknown，即使 control/memory revision 变化也保守处理。未来代次拒绝。不跨数据库恢复/更换 authority 推断，不再次执行控制。

payload_sha256 = SHA256(紧凑排序 ASCII JSON(change))。新 request_hash = digest(["persona-control-guarded-v1",[owner,character,conversation],key,permission,anchor,control,memory,payload_sha256])。原键仍按 Owner+Character 唯一；桥需要另外冻结完整原 scope，拒绝异角色重新解释 key。旧 hash 不冒充新 receipt。

guarded 成功仅返回 receipt，outcome committed 返回 outcome + receipt。receipt 固定 action/version/control_revision；候选动作额外 status/candidate_version。不返回字段 ID、值、锁状态、暂停状态、目标 ID、理由、来源或当前授权。客户端用原冻结命令解释结局，另行读取当前视图。锁/暂停/拒绝/编辑候选可能保持人格版本，实际控制修订推进。历史核对不恢复权限或自动重发。

Host/Core 都核对精确字段；仅非 SDK persona_control_guarded 的 persona_permission_changed 精确透传，旧 PUBLIC_ERRORS 与 IOS-11 memory 权威透传不变。其余冲突 version_conflict；不得把通用 502 推断为未提交。

## 固定交接提交 8f12785 的测试边界与后续计划

远端 Python 3.13.5 对新 persona_control_authority.py 和 test_persona_control_authority_protocol.py 使用真实 SQLite、stub 域/identity、真实 SQL 锁及事务，8/8通过。受测 blob 分别 93e898f1272c776bf18472e1b5f567c048cc614e 和 66ec8a4ed8c954a4bf007c89664981b92928a643。未运行完整 Store、Host/Core。新增真实 Store、Peer 传输测试源码需完整 checkout 实跑；后续桥接、Swift、Xcode 原生仍待完成。

下一步私有 iOS12 opt-in：stamp、current/version、候选列表、候选详情（真实 A26 全部实际送审证据及 model_cited）、control、outcome。读使用真实 scope + stamp 前后核对及独立 lease；候选页过滤后可短页甚至空页仍有 next cursor。权限/角色/anchor变化撤下正文；依据有效性由 Core 每次重读，不把 stamp 当无限期证据许可。候选接受不等于外发许可。新写由 guarded 独占，原命令冻结并以 outcome 只读核对，冲突保留草稿且重新确认。锁和暂停不会停止 A27 所有后台用途。原 IOS-11基线 143/117/202/29、16阶段、10桥16附件。正式 persona-network 第17阶段与第11原生桥另建，实际 Store.VERSION 动态核对、普通15用途表零行；A27 并行合入需另核查控制修订单调性、用途及 schema。GitHub Actions关闭。完整本机证据留SSD。


### 远端追加实跑记录

Python 3.13.5 对实际 Peer.call/read/send/receive 源码（内存 transport，conversation 常量 stub）新增6项错误透传测试，6/6通过。关闭隔离 SQLite 测试连接、修正大小写负例后，三个隔离套件在同一次执行中合计22/22通过，无资源泄漏警告。实际最终受测 Git blob：authority 93e898f1272c776bf18472e1b5f567c048cc614e、authority protocol 66ec8a4ed8c954a4bf007c89664981b92928a643、bridge 7f01b5a71225b76da11937bbd1c4bcea35360544、bridge protocol bcaaae5b5debbcf3c1429b0f876c9146c6fe1c47、wire f00f60cb70afa5810856db7b13b9761162d9d778、wire protocol a1b6b260728d3aa769080f18c64f363738ef811b。完整真实 Store、Host/Core、Swift 与 Mac 尚未执行；前文早期隔离测试记录的旧测试 blob 仅用于历史对照。

Mac 实现及可重复执行的验收入口见[角色人格管理中心](../../clients/ios/core-persona.md)。
