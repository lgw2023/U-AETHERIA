# 私有 Core 记忆审核权限 CAS 与历史结局（IOS-11 解阻候选）

关联 IOS-11 #227/#228，三项真实 Mac 阻断见 [回执](https://github.com/lgw2023/U-AETHERIA/pull/228#issuecomment-7338721078)。基础 schema 19 不新增迁移，不修改 A25/A26 记忆内容、主体、证据、模型或 Persona 规则。旧 memory_review 调用、request_hash 和 durable receipt 继续兼容；只把既有变更与回执 INSERT 抽为交易中复用的 helper。新能力 owner.memory_review_receipts=1，旧 Core 不启用新入口。公共 REST/同步契约未变。

## 两个新增私有命令（仅当前可信本机 Owner Host/Core）

memory_review_guarded: owner_id, character_id, conversation_id, request_key, expected_permission_version, target_id, change。
memory_review_outcome: owner_id, character_id, conversation_id, request_key, expected_permission_version, payload_sha256。

Host 与 Core 均精确检查字段。Owner 必须与真实本机 Owner 相等，角色及原会话 anchor 必须在其 scope 中。写路径 BEGIN IMMEDIATE 后才读取角色/anchor 状态及权限，核对 active、冻结 permission 和旧 Core 目标 CAS；所有动作包括 reject/forget 共用同一事务和原 domain rules，写回执与目标变化同提交、同回滚。旧 Mac 调用没有新权限 CAS，保持既有语义；新客户端禁止降级到旧写命令。

payload_sha256 = SHA256(compact sorted ASCII JSON([target_id, change]))。新 request_hash = SHA256(compact sorted ASCII JSON(["memory-review-guarded-v1",[owner,character,conversation],request_key,expected_permission_version,payload_sha256]))。原 key 仍按 Owner+Character 保存；新 digest 与旧 digest 域分离，包含原 anchor、原权限，已有 legacy receipt 不可冒充 guarded receipt。不存额外原文，不改原 schema。Bridge/客户端额外冻结该次完整 key/anchor/载荷，不跨角色重新解释。

outcome 使用同一只读一致 SQLite 快照，通过本机 Owner、原角色和 anchor、key、原 permission 与 payload digest 核对历史，不要求角色仍 active；不重新执行原命令、不读取当前记忆正文、来源或重新开启授权。匹配持久行返回 {"outcome":"committed","receipt":{"action":...,"status":...,"version":...,"memory_version":...}}（memory_version 仅 accept/update）。不返回目标 ID、文字、来源或当前对象。hash 不同返回 id_conflict。没有匹配行且当前 permission 等于原值，返回 unknown，可能仍在途；绝不解释为失败或自动创建新 key。无行且实际 permission 严格大于原值，返回 not_committed：同一连续 authority 的单调权限已封闭旧 guarded 写入，在一致快照前无提交、之后也不能用该旧代写入。不是对其他命令、其他 key 或其他角色作结论；不跨数据库回退/更换 authority 推断。未来 epoch 拒绝。客户端对已恢复历史与当前投影独立处理；只读 outcome 的成功不授予正文权限或自动重试。归档后 UI 仍撤下正文；committed 只清原 pending，not_committed 结束旧 pending 后若要写入须重新读权限并经用户确认；unknown 保持待核对。

## 远端测试和 Mac 验收

新 authority 模块 Git blob b619822401427da057ea77b9bfdd592d1f08b2ff 在远端 Python 的独立 SQLite/stub domain harness 7/7 通过（含两连接写锁顺序、已提交/未提交、原 hash、跨 anchor、旧 epoch、最小披露）。这不是实际 Store、Host/Core 或 Mac 通过。新增真实 Store 回归 test_memory_review_authority.py 及后续 HTTP 测试须在完整 checkout 执行。复现旧三例保留在固定旧 SHA 0a3dcb97d922a063d761539bc920403a7bdd9361；新候选要把第三例改为严格零写并核对前两例的历史结果。覆盖旧 epoch 无行与同 epoch unknown、旧回执无正文、异键/角色/anchor/载荷/权限、事务回滚、Core 重启、旧 Mac 兼容及 A26 联动。正式验收依仓库原门禁与 IOS-11 新16阶段。A26 不需要额外 schema 编号；若其并行变更 memory.py/host.py/core.py 或 memory_commands.py，以两条开发线协调重合处并实跑共享契约，不覆盖其用途/数据规则。
