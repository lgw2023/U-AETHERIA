# D 系列数据可靠性演练（D01–D09 基础演练 + D10 共用基础层 + D11 统一验收入口 + D12 持续并发压力/资源观测 + D13 跨版本备份兼容与迁移恢复联合演练 + D14 Core 数据工程接口合同 + D15 数据库健康诊断与脱敏报告 + D16 自建 WAL 隔离一致快照诊断 + D17 独立逻辑一致性诊断 + D18 FTS5 真实查询一致性诊断 + D19 WAL 事务崩溃原子性演练 + D20 WAL 多读者分代快照与检查点推进 + D21 WAL 多写者冲突与安全重试 + D22 SQLite 幂等写入受理 + D23 Outbox/Inbox 可靠交接与结果未知对账 + D24 幂等受理与 Outbox/Inbox 真实进程崩溃冷恢复 + D25 增量事件分页接收与快照恢复 + D26 事件同步读取一致性与并发交接 + D27 权威事件与快照一致性审计 + D28 增量分页源端一致性审计 + D29 接收端本地一致性审计 + D30 有界批量分页复用审计 + D31 接收库整体回退检测与同步进度对账）

本目录是独立轻量 spike，仅使用 Python 3 标准库和 SQLite。所有仓库改动都限定在 `spikes/data-integrity/`，不接入应用运行时，不改变应用 schema、记忆策略或任何现有数据。D01 覆盖一致性检查、可验证备份与隔离恢复；D02 复用仓库实际编号 SQL `001..025` 做隔离迁移演练；D03/D04 共用同一套纯临时合成数据模型，演示仅测试格式的导出/隔离导入与 SQLite 副本空间回收；D05/D06 共用一条合成删除/撤权传播与旧快照恢复链路，D05 验证旧备份防复活与逐项权威覆盖，D06 在同一链路注入真实 SQLite 失败与确定性中断；D07/D08/D09 复用同一小型合成数据模型与工作区辅助函数，分别覆盖 12 万行 WAL 并发基准、多代备份保留轮转与旧快照禁复活恢复、隔离副本复合 B-tree/FTS5 索引维护与 ANALYZE；D10 抽出无反向依赖的 `common_drill.py` 并被既有演练模块实际接入；D11 通过 `data_integrity.py` 提供固定白名单单入口、结构化 JSON 与一键完整验收；D12 以独立读写 SQLite WAL 连接做持续并发压力、跨提交可见性、异常/取消/空窗口/丢写拒绝与进程资源观测，并提供独立固定 1800 秒 `soak` 入口；D13 从非空 v23/v24/v25 已验证旧备份出发，模拟原始源库不可用后独立恢复、迁移、再备份、再恢复、幂等/快照/墓碑/撤权/新增列默认值比对、跨 Python 版本实际往返、拒绝场景与中断重试，并明确离线时禁止激活；D14 以只读合成适配器实现面向 A 系列 Core 的数据工程接口合同、能力边界与可执行验收；D15 对合成 SQLite 做只读健康诊断、故障分类并生成脱敏诊断报告；D16 为工具自建并自持连接的 WAL 合成库通过固定只读事务视图与 SQLite backup API 生成隔离单库副本并交由 D15 只读诊断，保留 D15 对直接 WAL/sidecar 的拒绝；D17 在同一 D07 合成模型上使用独立可信基线/水位只读检查版本/作用域/同 ID 隔离/墓碑关联/删除残留或复活/版本回退/数据与检索文本错配等逻辑不变量，并与 D16 隔离快照联验；D18 在固定 D07/D09 unicode61 `items_fts` 合成模型上补足 FTS5 内部完整性与真实 MATCH 查询集/删除零召回检查，使用 D17 外部可信摘要水位与独立 FTS 预期集合区分业务逻辑错误、索引行漂移与倒排索引损坏，integrity-check 只跑隔离副本并区分无法完成检查与确证损坏，另设固定中英文混合/作用域隔离手写期望专项；D19 用固定子进程在 WAL 事务多中间点/COMMIT 前后立即 `os._exit`（含无 keeper 的最后连接冷重开），验证 items 更新/逻辑删除、deletions 墓碑与 FTS5 索引同步的崩溃原子性、旧/新 A/B 全态一致性、重试/重复读/重复写边界及非原子拆分反例，另设长读事务阻塞 TRUNCATE checkpoint 及释放后截断恢复专项；D20 在自建牺牲 WAL 副本上用真实独立连接固定 A/B 两代读视图并提交第三代 C，验证三代同时可见/互不串读与内容版本/删除墓碑/真实 MATCH，真实 PASSIVE/TRUNCATE 检查点边界推进、乱序释放不越过更老读者、全部释放后截断重开，并独立对照连接级自动 checkpoint 开/关的真实主库/帧/只读效果；D21 用真实独立写连接确定性复现 BEGIN IMMEDIATE 的 SQLITE_BUSY 有界等待与旧读视图升级的 SQLITE_BUSY_SNAPSHOT 扩展码，在释放锁/回滚并重读且期望版本状态匹配时有限重试，拒绝陈旧覆盖、重复写与删除复活，覆盖成功/冲突/预算耗尽/取消/中途失败无半写并独立核验版本、跨作用域同 ID、墓碑与 FTS5 检索；D22 在共享合成小表上验证可信上下文/权限分离、canonical payload、owner+principal+operation_scope（明确 character 维度）+key_digest 幂等账本、expected_version、稳定 operation 与 Outbox 同事务全或无、真实并发同 key 单次创建/变化、不同 payload 竞争、故障回滚、回包丢失与关闭重开重试，不把 request_id 当幂等键、不制定保留期；D23 复用 D22 合成模型与工作区，真实本地独立发件/收件合成库不跨库共用事务，接收侧 Inbox 与可观测效果按 event/operation 身份、内容与作用域绑定去重并原子提交，覆盖重复/冲突/跨域/并发投递、发件提交前后、收件中断、已提交回执丢失、重开恢复、重复/错误/无证据回执，以及结果 unknown 只允许查询原 operation/可信接收证据对账、禁止自动重放或新 key 重做未知副作用；D24 在 D22/D23 合成表与故障点上用固定白名单受控子进程在各事务/投递阶段写到达标记后 `os._exit`，父进程在子进程运行期间无存活数据库连接，退出后先核对标记再安全恢复仍锚定本轮自建发送/接收库的热日志并重开，独立核对每阶段资源/账本/operation/outbox/inbox/effect 实际行与状态，覆盖发件事务中断全无、提交后回包前找回原 operation、领取后未执行、收件事务中断无半写、收件回执丢失后对账恰一次效果、完成后重开重复对账，以及错误根/env/argv/链接/sidecar/超时/清理边界；D25 在自建合成权威事件流与独立 SQLite 接收投影上演练不透明 cursor（绑定 owner/character/pairing/查询范围/server_instance_id 与实例代次，严格规范编码）和流内 sequence_no/event_id/实体 version 分离，页内容与作用域做合成完整性绑定，快照携带受证明摘要覆盖的有界历史事件身份账本并禁止同代次遗忘/改写身份，同页重放已知 ID 不同 hash/type 返回 event_conflict，多页推进、关闭重开、同页重放、重复/乱序/缺页、删除与版本/tombstone 守卫、删除水位与实例变化 resync_required、可信当前快照恢复及后续增量、无效/跨范围/过旧快照拒绝、数据+去重+游标同事务原子持久化与中途故障整页回滚、提交后回包丢失重开重放、源锚点与 sentinel/链接/sidecar/受控连接/清理边界；D26 直接加固 D25 实际 fetch_page/fetch_snapshot（全部多 SELECT 纳入单一 SQLite 读事务，异常/中断/返回均释放）与合成流写事务读改写边界（追加/水位/实例切换在 BEGIN IMMEDIATE 后读取并在提交前受控停顿），用双受控连接与确定性事件握手在多条读取之间真实尝试更新，验证旧视图逐项一致、真实 SQLITE_BUSY 阻塞与解锁后重试提交、未提交写不可见、旧游标 resync 与快照恢复、读/写钩子错误/中断回滚、锁超时、调用方事务保护及无 sidecar/锁残留；D27 在同一读事务内审计快照（实例/范围/最大序号/水位、保留事件连续性与规范 payload 摘要、历史账本首见身份关系、实体最终状态/tombstone），无裁剪时从真实事件独立推导预期，清理后的历史由事务内持久化校验点摘要证明且不保存已清理原文，损坏源稳定拒绝签发且无写入/游标推进，先损坏再推进水位不能刷新证据掩盖缺口，恢复后继续；D28 直接加固 D25 真实 fetch_page，在同一读事务内复用 D27 全流审计后从已审计行集切片签发页面，首页/中间页/尾部空页/重复读取/清理后增量均不能绕过本页外损坏，失败无 page/events/next_cursor/绑定且保留 resync_required+snapshot_required 与旧错误分类；不覆盖整库协同改写、不自动修复、不新增生产协议/策略。D30 在 D25 真实分页逻辑上增加内部受控有界 `fetch_page_batch`：单个短读事务内完成一次完整 D27/D28 全流审计，再从同一已审计行集按原 page 格式/绑定/游标语义连续构造最多 `MAX_BATCH_PAGES` 页，事务结束即释放；无跨事务缓存、每批仍全扫、损坏整批拒绝且无部分结果/成功游标；只有已提交页的游标可用于断点续传，旧 `fetch_page` 入口与单页合同不变。D29 直接加固 D25 真实 apply_page/apply_snapshot，在同一接收端写事务内、任何修改与成功返回（含同页重放/尾部空页/快照重放）前校验持久游标真实规范编码、sync_state、实体版本/终态/墓碑/最后事件/实际内容摘要与历史去重首见关系及按范围有界校验点摘要/计数；损坏拒绝且不刷新、不返回成功游标，保持旧错误分类；承认全部记录连同证据整体回滚/协同改写无法仅靠本地识别，不自动修复。D31 在接收端之外、复用现有受控合成源端库独立表按范围保存最后确认进度（固定摘要/必要元数据，不存原始事件或游标），仅通过 D31 受控入口在接收端写事务内先比对既有确认并在接收后独立事务重读已提交且通过 D29 审计的接收状态单调确认，阻止整体回退被继续写入或新快照覆盖；保留原有离线 D25 API 不变，明确无确认/未上报区间与两库协同回退为检测盲区，不自动修复。

## 一键入口、计数与错误码

在仓库工作树根目录执行（两版本均建议加 `-B -W error`）：

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B -W error spikes/data-integrity/data_integrity.py accept
python3 -B spikes/data-integrity/data_integrity.py list
python3 -B spikes/data-integrity/data_integrity.py test [GROUP ...]
python3 -B spikes/data-integrity/data_integrity.py drill [GROUP ...]
python3 -B spikes/data-integrity/data_integrity.py benchmark
python3 -B spikes/data-integrity/data_integrity.py --help
# 需要完整 1800 秒长测报告时单独运行，不在 accept 内（固定时长，无路径/时长参数）：
PYTHONDONTWRITEBYTECODE=1 python3 -B -W error spikes/data-integrity/stress_drill.py soak
```

- 固定分组计数（实际从子进程结构化结果读取并校验完整性）：`d01` 18 测试/11 场景；`d02` 14/6；`d03-d04` 16/5（别名 `d03`/`d04`）；`d05-d06` 13/3（别名 `d05`/`d06`）；`d07-d09` 11/3（别名 `d07`/`d08`/`d09`）；`d10` 11 测试；`d11` 15 测试；`d12` 9 测试/1 快速场景（别名 `d12`）；`d13` 8 测试/5 场景（别名 `d13`）；`d14` 10 测试/4 场景（别名 `d14`）；`d15` 15 测试/4 场景（别名 `d15`）；`d16` 9 测试/4 场景（别名 `d16`）；`d17` 10 测试/4 场景（别名 `d17`）；`d18` 13 测试/5 场景（别名 `d18`）；`d19` 13 测试/6 场景（别名 `d19`）；`d20` 12 测试/3 场景（别名 `d20`）；`d21` 12 测试/4 场景（别名 `d21`）；`d22` 12 测试/3 场景（别名 `d22`）；`d23` 14 测试/3 场景（别名 `d23`）；`d24` 14 测试/3 场景（别名 `d24`）；`d25` 16 测试/3 场景（别名 `d25`）；`d26` 17 测试/3 场景（别名 `d26`）；`d27` 18 测试/3 场景（别名 `d27`）；`d28` 15 测试/3 场景（别名 `d28`）；`d29` 15 测试/3 场景（别名 `d29`）；`d30` 15 测试/3 场景（别名 `d30`）；`d31` 15 测试/3 场景（别名 `d31`）。原 D01–D09 合计 **72 测试/28 场景**不变；加 D10–D31 合计 **360 测试**，全部演练共 **98 场景**（原 28 + D12 快速 1 + D13 5 + D14 4 + D15 4 + D16 4 + D17 4 + D18 5 + D19 6 + D20 3 + D21 4 + D22 3 + D23 3 + D24 3 + D25 3 + D26 3 + D27 3 + D28 3 + D29 3 + D30 3 + D31 3）；原 D10–D30 的 345 测试/95 场景保持不变并新增 D31 共 15 测试/3 场景（其中原 D10–D29 330 测试/92 场景、原 D10–D28 315 测试/89 场景、原 D10–D27 300 测试/86 场景、原 D10–D26 282 测试/83 场景、原 D10–D25 265 测试/80 场景、原 D10–D24 249 测试/77 场景、原 D10–D23 235 测试/74 场景、原 D10–D21 209 测试/68 场景与 D10–D19 185 测试/61 场景仍保留）；`accept` 另实际运行固定 **120000 行/1200 读/240 写**完整基准，不运行 1800 秒长测。
- `accept` 顺序运行全部 27 个测试组、25 个演练组和完整基准，输出版本化 JSON（`format="u-aetheria.data-integrity-report-v1"`、`format_version=1`），含各组名称/类别/状态/实测数量/耗时/退出码、总结果、`error_code`、平台摘要、基准摘要与完整性校验。`list`/`test`/`drill`/`benchmark` 使用同一报告格式。`list` 中任务 `d12_soak` 与 `long_soak` 字段明确标记固定 1800 秒长测不在 `accept` 内、需单独运行。子进程仅运行本目录固定入口且带超时与进程组清理；输出不回显原始日志、私有内容、密钥或绝对路径。
- 稳定错误码（同时给出 JSON `error_code` 与进程退出码）：`ok` 0；`invalid_argument` 2；`test_failure` 3；`scenario_failure` / `benchmark_failure` 4；`invalid_output` / `incomplete_output` 5；`execution_error` 6；`timeout` 7。无效命令/组名/额外参数返回参数错误；测试失败、场景失败、无效或不完整输出、执行异常/超时分别区分；任一必需组失败、测试/场景数量不完整或基准不完整均返回非零且不误报通过。
- 范围与边界：仅操作本工具在 `spikes/data-integrity/.runtime/` 自建的临时合成工作区，仅标准库 Python；不接受外部路径、任意脚本或任意命令，不运行 Host/Core，不改应用 schema/迁移 SQL/策略，不读取真实数据；所有输出与阈值仅为合成实验/本地验证，不代表生产 SLA。

## D 线六方向本线状态

| 方向 | 仓库已有参考/能力 | D 线证据（本目录） | 未做/边界 |
| --- | --- | --- | --- |
| 数据校验 | `docs/database/migration-policy.md` 要求 `integrity_check`/`foreign_key_check` 与水位校验；SQLite 提供只读 PRAGMA | D01 合成库一致性、WAL、外键、忙锁/并发检查；D02 预检含版本、结构指纹、`integrity_check`、`foreign_key_check`、旧数据快照和墓碑/撤权水位；D15 只读健康诊断与脱敏报告；D16 自建 WAL 固定视图隔离快照 + D15 诊断；D17 外部可信基线与水位对照的逻辑不变量诊断（可与 D16 快照联验）；D18 FTS5 内部完整性、真实 MATCH 预期结果集与删除零召回诊断（含固定中英文混合 unicode61/作用域隔离手写期望专项）；D19 WAL 事务崩溃原子性（items/墓碑/FTS5 同步）A/B 验证及长读事务阻塞 TRUNCATE checkpoint 释放后恢复专项；D20 WAL 多读者 A/B/C 分代快照、PASSIVE/TRUNCATE 检查点边界与自动 checkpoint 开/关真实对照；D21 WAL 多写者 SQLITE_BUSY/SQLITE_BUSY_SNAPSHOT 真实扩展码、受保护有限重试与冲突/复活/半写拒绝；D22 合成 SQLite 幂等写入受理（可信上下文/权限分离、canonical payload、owner+principal+character scope+key_digest 账本、expected_version、稳定 operation 与 Outbox 同事务、真实并发同 key 单效果、故障回滚/回包丢失/重开重试）；D23 本地独立发件/收件合成库 Outbox/Inbox 去重原子交接、重复/冲突/跨域/并发投递、回执错误/丢失/无证据不得误标完成、unknown 只查询原 operation/可信证据对账且禁止自动重放或新 key 重做；D24 受控子进程真实 `os._exit` 崩溃与冷恢复（发件事务各点、提交后回包前、领取后未执行、收件事务各点、回执丢失、完成后重开重复对账），逐阶段实际行/状态核对、标记证明与父进程无连接边界；D25 合成权威事件流+独立接收投影的分页 cursor 绑定/范围隔离、严格规范编码游标与页作用域/数据完整性绑定、序号/事件/版本与不透明游标分离、多页/重开/重放/重复/乱序/缺页/删除/版本与 tombstone 守卫、删除水位与实例变化 resync、可信快照恢复（有界证明覆盖历史事件身份账本）与无效/跨范围/过旧/遗忘或改写身份拒绝、同页重放已知 ID 不同 hash/type 冲突、数据+去重+游标原子事务回滚及回包丢失重放；D26 对 D25 实际读写函数做单读事务一致性与写事务读改写边界加固，双受控连接确定性握手验证同响应单已提交视图、新请求见新提交、真实 BUSY 阻塞/解锁重试、旧水位/旧实例 resync 与快照恢复、错误/中断/锁超时/调用方事务保护 | 未做通用业务不变量校验、真实/日用库校验、自动修复或生产监控；D16–D21 仅固定合成模型、合成基线与进程崩溃/受控锁边界；D22/D23 仅固定合成专用小表与本地合成接收库，不是生产 API/schema/保留期策略，不宣称生产 exactly-once，不访问外部系统或真实凭据/权限服务；D24 仅固定小表/受控子进程 `os._exit` 进程崩溃而非断电/内核崩溃/网络系统，不是生产灾备或通用库导入恢复；D25 仅固定合成权威流/接收投影小表与本地 SQLite，不新增正式协议或替 A 线制定分页/保留/重试策略，不宣称生产 cursor 签名安全或 exactly-once；D26 仅本地 rollback-journal DELETE 模式双连接确定性握手与有限 busy_timeout，不模拟真实网络/多主机/生产并发 SLA 或新协议/策略；D27 合成权威事件/快照审计与事务内校验点证据，覆盖重复/旧版本/tombstone、下游清理与跨范围/实例隔离，不覆盖整库协同改写、不自动修复、不新增正式协议或生产保留/审计策略；D28 分页全流审计与单读事务切片，覆盖本页外损坏/历史账本/投影/校验点/水位/代次与并发、中断和清理，每页额外扫描保留窗口，不替代生产性能/策略或正式协议；D29 接收端本地投影/去重/游标/校验点审计与事务内证据维护，覆盖同范围多路径损坏、跨范围隔离、刷新失败与外部还原，不能识别全部记录连同证据的协调回滚/改写，不新增正式协议或自动修复；D30 有界批量分页单次读事务/单次完整全流审计分摊每页审计，仍每批全扫且无跨事务缓存，批外损坏整批拒绝，不新增正式协议或性能/SLA 承诺；D31 接收端之外独立进度确认检测接收库整体回退，受控入口先对账后写入、提交与上报分离、只采信已提交重读且 D29 审计的接收状态与真实源游标绑定，不承诺识别两库协同回退/无确认区间，不新增正式协议或自动修复 |
| 迁移 | 仓库实际 `aetheria_m0/migrations/001..025.sql` 与 `Store.migrate` 的单步事务/外键检查/版本语义（仅作参考，未运行 Store） | D02 固定 SHA-256 清单、v23→25 与 v24→25 隔离演练、v25 幂等、未来/错版/不兼容拒绝、SQL 失败回滚、确定性中断与重试 | 仅覆盖 SQL 迁移层；未运行 Host/Core 或业务初始化，不支持 v1..v22 升级，不激活生产、不原地升级 |
| 备份 | migration policy 要求一致性备份；SQLite 在线备份 API | D01 可验证在线备份/摘要/元数据/WAL/并发忙锁/发布后中断；D02 旧版备份含 fixture、SQL 清单、旧快照与水位元数据并原子发布 | 未做生产备份调度、保留轮转、增量/压缩/加密/远程复制 |
| 恢复 | migration policy 要求保留快照直到恢复验证通过；`backup-and-restore.md`、`data-lifecycle.md` | D01 隔离恢复、拒绝覆盖原库/已有目标/别名/链接/sidecar；D02 验证备份后独立恢复旧版、失败后恢复与重试；D05 旧 SQLite 快照在隔离副本按作用域/逐项版本覆盖可信删除与撤权后，移除恢复目标两个作用域全部 active grant/paired pairing（保留已撤销标记/版本，不伪造撤权事实），关联缓存/队列不可用并精确按预期验证；拒绝复活、历史授权重启与篡改；D06 在同一恢复链路注入 SQLITE_FULL、ENOSPC/EIO、事务中/提交后/发布后中断并验证清理、发布后篡改移除与重试 | 未做生产自动回滚、跨设备恢复、真实权限/配对激活、物理擦除或大规模恢复演练 |
| 删除/撤权传播 | `docs/database/deletion-and-propagation-matrix.md`、`data-lifecycle.md`、`backup-and-restore.md` | D05 用合成源→证据→记忆→可检索文档/摘要/上下文/队列/设备缓存多跳传播，含多来源共享、同 ID 其他作用域隔离、幂等重复操作、最小无内容墓碑；权威库保留无关授权/配对/缓存/队列以便验证传播不误伤；只拒绝权威缺失/无法核实/回退/作用域错配/资料损坏，不回写正式策略 | 未实现真实激活/撤权、真实设备同步、OS 权限、生产保留期或物理擦除；不决定身份/正式策略 |
| 导入导出 | `docs/specifications/portable-export.md`（Proposed，正式格式/类别待产品确认）、`data-lifecycle.md`、`retention-policy.md` | D03 严格测试格式包：固定目录/JSON/JSONL、字段/类别白名单、预览不泄露内容、排除凭据/授权状态/已删除/受限/跨作用域数据、校验摘要与墓碑水位、以当前已验证源库同作用域删除状态为独立基准拒绝旧包回放/水位回退/漏墓碑/回退墓碑/复活已删 ID、严格拒绝重复 JSON 键与布尔冒充整数、暂存事务导入全新隔离库后才不覆盖发布；拒绝错版/篡改/缺件/链接/多余字段/重复/跨域并验证失败/中断清理 | 未实现正式 portable-export 格式或兼容承诺、ZIP/资源文件/加密、用户可选类别 UI、身份合并/重映射、设备同步包、quarantine 导出；未把 Proposed 擅定为正式策略 |
| 存储优化 | `data-lifecycle.md`/`retention-policy.md` 的派生数据/资源边界；SQLite `VACUUM INTO` | D04 在共享合成库副本上只删除可丢弃 `disposable_fill` 行，空间预检后 `VACUUM INTO` 新副本，实测记录前后文件字节/page_count/freelist_count，校验结构/索引/逻辑记录/关系/墓碑/完整性/外键及源不变，失败/中断不发布 | 未做生产清理、保留期决策、自动 VACUUM/归档/压缩、FTS/索引重建、性能基准；填充样例的回收指标不外推生产承诺 |
| 基准与维护 | `data-lifecycle.md`、`backup-and-restore.md`、`migration-policy.md` | D07 固定合成 12 万行/多作用域基准含真实 WAL 并发读写、结果断言、P50/P95/P99、吞吐、平台 RSS 单位、WAL checkpoint 前后、在线备份/独立恢复耗时与摘要；D08 多代备份序号/摘要、数量与字节预算预览、先验证新备份/恢复探针再轮转、最新损坏回退与当前删除集合覆盖恢复、空间/篡改/失败/中断拒绝；D09 隔离副本复合 B-tree 缺失检测/重建、ANALYZE、查询计划与延迟前后、逻辑/完整性/外键/删除过滤复核、可用时 FTS5 过期/缺失检测重建与删除召回验证 | 参数仅为合成实验；无生产基准门槛/SLA、保留策略或索引迁移；D08 仅是 D05 权威验证的简化合成演示；FTS5 仅在 SQLite 编译可用时验证 |

## 安全边界

- **只操作工具自己生成的临时合成库**：工作区固定创建在 `spikes/data-integrity/.runtime/ws-*` 下（与本仓库同盘的 SSD1 卷），正常结束后自动删除。
- **CLI 固定白名单、无路径参数**：各单组模块保留原 `drill`/`test`（`maintenance_drill.py` 另保留 `benchmark`）；统一入口仅接受 `list`/`test`/`drill`/`benchmark`/`accept` 及固定组名/别名，不接受任何外部路径、脚本、任意命令或 shell 参数。子进程限定本目录固定本地入口，带超时、进程组终止和回收。
- **来源校验**：`source/source.sqlite3` 内含与 `workspace.json` 一致的随机 nonce 和合成格式标记；工作区清单、目录、文件均拒绝符号链接、硬链接别名和工作区外路径。校验不通过的数据库不会被当作合成库继续处理。
- **恢复目标隔离**：恢复目标只能是当前工作区 `restore/` 的直接子文件；拒绝覆盖原库、已有目标、路径别名、符号链接、硬链接以及 `-wal`/`-shm`/`-journal` 残留。
- **工作区变更串行化**：同一工作区的备份、恢复、暂存清理和工作区清理通过根目录 `.lock` 上的非阻塞独占 `flock` 串行化；活跃操作期间其他进程立即收到 `WorkspaceBusyError`，不会清理或覆盖活跃暂存。
- **D02 隔离迁移边界**：工作区固定创建在 `spikes/data-integrity/.runtime/mig-*`；CLI 同样无路径参数。只把仓库实际 SQL `001..025` 执行到新建临时合成库，合成样例与期望值由本工具生成；不运行 Host/Core/业务服务，不改仓库 SQL 或应用 schema；只把通过完整校验的隔离副本发布到工作区 `targets/`，旧版恢复只发布到 `restores/`。
- **D03/D04 合成链路边界**：工作区固定创建在 `spikes/data-integrity/.runtime/life-*`；CLI 同样无路径参数。D03 包是 `test-only` 固定目录/JSON/JSONL 格式，`format_id` 明确带 `test-only`、`format_status=test-only-not-a-production-format`，不是 `uaetheria.portable-export` 正式包；导入只接受本工作区 `exports/`/`packages/` 内的合成包。D04 只在丢弃副本上删除合成 `disposable_fill` 行，不删除业务记录、不决定保留期、不修改源库。
- **D05/D06 合成恢复边界**：复用 `lifecycle_drill.Workspace`（`.runtime/life-*`，无外部路径参数），不读取真实库。当前工作区 `source/synthetic.sqlite3` 由本工具创建并带 `authority_meta`（随机 nonce/workspace_id、固定作用域、账本摘要）作为唯一合成权威；旧快照 `work/legacy-snapshot.sqlite3` 及 `legacy-snapshot.json` 是旧数据备份，只经哈希/结构/完整性校验后被覆盖，不反向覆盖权威。恢复目标只写入当前工作区 `imports/<name>.sqlite3`；恢复产物固定隔离：两个作用域均不留 active grant 或 paired pairing，活跃项移除并在无内容 `recovery_isolation` 记需重新授权，已撤销标记/版本及账本原样保留，相关设备缓存/队列不可用；权威库和旧快照不改。拒绝覆盖、符号链接、硬链接别名、遗留 sidecar 和越界路径。D06 的 SQLITE_FULL 只在临时暂存库用 `PRAGMA max_page_count` 触发真实 SQLite 错误码 13，不填满磁盘；ENOSPC/EIO 由测试钩子在实际暂存写入阶段注入；中断使用真实子进程 `os._exit`，不杀系统进程、不改机器电源/权限。
- **D07/D08/D09 合成维护边界**：复用 `lifecycle_drill.Workspace`（`.runtime/life-*`），CLI 无任何外部数据库或目录路径参数；测试表只包含 `maint_meta`、`items`、`deletions` 与可选 FTS5 表，不改应用 schema/索引/策略。所有入口先做空间预检（测试可注入可用字节数，不填盘），仅在本工作区临时文件/导出/导入目录操作，结束清理工作区；工作区按单进程串行使用。D08 仅识别规范文件名 `backup-gNNN.sqlite3/.json`（1≤NNN≤999）并删除本工作区已验证的旧代备份对；删除前在 `work/rotation-intent.json` 记录精确文件 SHA/大小，不根据前缀推断或清理未知/未验证孤立文件；未知文件、活动 `.staging-*`、符号链接/硬链接别名、损坏或未批准的不完整代保留或拒绝轮转。D09 只在 `work/.staging-index-*` 副本上重建索引，源库不改；FTS5 仅在 SQLite 支持时验证。
- **D10/D11 共用与统一验收边界**：`common_drill.py` 不导入任何 `*_drill.py`；统一入口仅在 `.runtime/` 工具自建工作区内运行固定本地入口，不清理未知残留/外部文件，不提供任意命令或路径；验收报告只输出结构化计数、状态、耗时、错误码、平台摘要与选定基准摘要，不回显原始日志、异常文本或绝对路径。
- **D12 持续并发压力边界**：复用 `lifecycle_drill.Workspace`（`.runtime/life-*`）与 D07 合成模型，只对工具自建 SQLite WAL 库开启独立读写连接；不读取真实库、不访问网络、不做系统级 `ps`/权限操作；资源观测使用本机 `resource.getrusage` 与 macOS `libproc`（Linux 回退 `/proc/self/statm`）读取本进程字节数，跨平台不可用时明确标记来源，不伪造指标。CLI 仅 `drill`/`soak`/`test [--json]`；`soak` 固定 1800 秒且不接受时长/路径参数，不嵌入 `accept`。外部 SIGINT/KeyboardInterrupt 先停止/唤醒并 join 线程，再关闭连接并只清理本次工作区，CLI 输出脱敏失败 JSON 与非零退出；清理判断只针对本次工作区，不统计/不删除其他独立运行的 `life-*` 工作区。不执行真实业务、生产 SLA 承诺或外部进程压力。
- **D13 跨版本兼容联合演练边界**：只复用 D02 的真实 `001..025` SQL 隔离链、固定清单和工具自建 `.runtime/mig-*` 工作区；不运行 Host/Core、不读写真实库、不做真实业务激活。跨 Python 交接仅通过本目录固定内部脚本与当前工具生成的受控工作区根路径参数在 `python3.12`/`python3` 间进行（无用户外部路径 CLI 参数）；分别报告 Python 与 SQLite 版本，不混为一谈。v25 新版备份 metadata 的 `watermarks` 使用严格 JSON 类型比较（键集合与逐值类型/值一致），拒绝 `true==1`、`3.0==3` 等宽松相等误通过。清理检查只针对本次演练自己创建的 `mig-*` 工作区，不统计/不删除其他独立运行的 `life-*`/`mig-*` 工作区。源库不可用时只做离线恢复/迁移/校验，报告明确 `offline_validation_only=true`、`latest_deletion_revocation_authority_verified=false`、`activation_allowed=false`、`activation_performed=false`、`no_activation=true`、`unsupported_without_authority=true`，不核实最新删除/撤权权威、不激活；若环境缺少第二个 Python 版本则按同进程回退并在报告标记，不宣称跨版本。
- **D14 Core 数据工程接口合同边界**：仅在工具自建 `.runtime/life-*` 合成工作区与固定合成适配器上执行只读合同验证；不调用 Host/Core、不读写真实数据库/凭据/安装、不联网、不写真实 schema 或策略。接口与错误语义参考仓库 `docs/api/engineering-contract-standard.md`、`docs/api/data-contracts.md`、`docs/api/errors.md` 与 `docs/database/ownership-and-transaction-contract.md`，明确为测试专用窄接口而非已冻结生产 HTTP API；请求/上下文/字段/权限/作用域白名单严格校验，拒绝未知版本、未知操作、越权作用域、任意路径/命令/敏感字段与离线激活；错误只回显稳定 code/映射且不回显输入值；所有 CLI 错误参数（未知命令/额外参数）返回脱敏失败 JSON（退出码 2、stderr 为空、不回显原值）且不接受选项缩写；清理只看本次工作区。
- **D15 数据库健康诊断边界**：仅在工具自建 `.runtime/life-*` 合成工作区上只读诊断合成 SQLite，不探测真实库、现有安装、私有数据或外部路径；路径先逐层拒绝链接/越界组件，再检查目标与 sidecar（`-wal/-shm/-journal`）别名，合成诊断范围仅支持无 sidecar 的 rollback-journal 库，WAL 头/已有 sidecar 明确拒绝且不在源旁新建或改动 sidecar；诊断只读且不改源库；诊断报告固定元数据/计数/摘要/枚举，不输出任何原始行内容、表列名、SQL、异常文本或绝对/相对路径。报告写入本次工作区 `work/` 时验证严格结构与无路径/控制字符后无覆盖发布，仅回收本次独占创建且身份一致的普通暂存文件，不发布替换/链接/篡改暂存，失败不误删源库或已有报告；所有 CLI 错误参数返回脱敏失败 JSON 且不接受选项缩写；不提供修复、删除、真实业务诊断或外部路径参数。
- **D16 WAL 隔离快照边界**：复用 D07 合成模型、D15 只读诊断与 D10 公共构件，仅在工具自建 `.runtime/life-*` 工作区操作本工具自建、自持写入连接的 WAL 合成库；快照读取只开只读连接并固定读事务读视图，通过 SQLite backup API 从固定视图生成本工作区 `work/snapshot-*.sqlite3` 单一 rollback-journal 副本（规范化 `journal_mode=DELETE`、无 sidecar），不复制主文件拼 sidecar、不执行 checkpoint、不手改源 sidecar；工具自建连接仅用于受控合成写入/修订，快照捕获阶段前后校验源主文件与 WAL 摘要不变，明确 SQLite 读锁/SHM 行为与受控写入的区别，不把 SHM 锁字节当作手工编辑。保留 D15 对直接 WAL/sidecar 的拒绝；不扩大任意路径访问，路径逐层拒绝链接/越界并校验来源 authority；发布使用独占暂存/身份复核/无覆盖硬链接，忙锁/超时由 SQLite backup progress 截止时间有界终止，绝不无限重试；失败/中断/发布后异常只清理本次自有暂存或同身份新目标，保护源与已有结果；CLI 仅 `drill`/`test [--json]`，错误参数脱敏且不接受缩写。
- **D17 逻辑一致性诊断边界**：同一固定合成 D07 模型（`maint_meta`/`items`/`deletions`），使用工具工作区外部可信 JSON 基线与水位对照（基线由规范合成生成器独立构建，不读取待诊断数据库内容，只存哈希/计数/水位/摘要），校验版本/作用域/同 ID 隔离/墓碑关联/删除残留或复活/版本回退/数据与检索文本错配等逻辑不变量；物理 `integrity_check`/`foreign_key_check` 仅作只读信息与报告字段，不用作逻辑损坏检测的替代或唯一门禁。诊断只读、不修复、不制定业务策略；拒绝缺失/无效/跨工作区基线、版本/权威/作用域不匹配、直接 WAL/sidecar 与不安全路径；报告与基线文件不含原文、ID、SQL、路径、密钥或异常文本，字段严格类型/时间/一致性校验；无外部路径 CLI，错误参数脱敏且不接受缩写。
- **D18 FTS5 一致性诊断边界**：混合专项独立使用固定 3 作用域×5 项合成语料与手写期望集合/真实绑定 owner+character 参数查询，不扩展通用分词器/产品语义，不回算待查库；只输出脱敏计数/布尔结果与严格校验报告；仅针对工具自建 `.runtime/life-*` 工作区中固定 D07/D09 unicode61 `items_fts` 合成模型（D18/D19 共用严格固定 schema 校验，列顺序/UNINDEXED/tokenize/shadow 表不可放宽），源库只读；FTS5 `integrity-check` 及任何可能写入的 FTS5 命令只在工作区内一次性独占隔离副本运行，不修改源库、不自动修复/重建/优化索引。复用 D17 文件外可信摘要/水位与外部可信 FTS 预期集合（哈希化预期索引行与按作用域/同 ID/删除零召回/真实 MATCH 结果集摘要），不从待查库或待查基线反推信任；检查前、D17 返回摘要、检查后/末尾多阶段源摘要串接，任何阶段变化或散列失败保留 `source_modified_during_diagnosis` 且不得健康；`mkdtemp` 前拒绝链接/危险 work 父目录。隔离副本创建/打开/读写、busy、普通 I/O 或清理碰撞/未识别项只记 `fts_integrity_check_incomplete`（`fts_integrity_check="incomplete"`、内部检查 `not_run`）而非确证倒排损坏；仅明确损坏标记才记 `inverted_index_integrity_failed`。零召回检查区分无删除查询 `skipped`、零查询全未跑 `not_run`、部分失败/命中 `fail`、完整零命中 `pass`，未跑/失败一律不得判过。严格拒绝直接 WAL/sidecar、不安全路径/链接、畸形观测与无 FTS5 能力（明示 `unsupported`）；报告只含聚合计数/摘要/固定分类，无原文/ID/SQL/路径/异常，严格校验与无覆盖发布；CLI 仅 `drill`/`test [--json]`，无外部路径/命令参数，错误参数脱敏且不接受缩写。
- **D19 WAL 崩溃原子性边界**：长读事务阻塞 checkpoint 专项只在自建牺牲副本与独立真实连接上执行，固定旧读者 A 快照后提交 B，真实有界 `TRUNCATE` checkpoint 证明确实 busy 且 WAL 未截断，释放旧读者后重试成功并关闭重开验证 B/真实 MATCH/删除零召回；不改变 D16/D17/D18 只读工具的 checkpoint 禁令；固定本地子进程入口（无 CLI 参数/外部路径/任意命令，父进程只传固定最小环境白名单：受控工作区根、白名单 case id、固定 crash point/冷标志及固定 Python 标志，不继承父进程额外变量，子进程拒绝多余环境键），仅在本工具自建 `.runtime/life-*` 工作区的 `work/cases/case-*` 独占牺牲副本上写入，基准源、已有结果与基线文件只读保护；子进程在变更前用只读连接严格核查完整代 A（全部 3 条 maint_meta、严格固定 FTS schema、6 作用域×12 行完整 items、空 deletions、全部 72 条 FTS 索引行），任一损坏/不匹配静默退出且无 marker/无写入；事务各阶段标记文件 fsync 后立即 `os._exit`；COMMIT 成功返回后立即退出并验证主文件未改、WAL 含未 checkpoint 提交。保留七点 keeper 存活场景，并新增无 keeper 冷重开（自建 WAL 副本后关闭初始化连接；写子进程为最后连接，退出后父进程重开前仅文件级核对 marker/主库/WAL，首次重开后经 D16 快照+D17/D18+MATCH 校验 A/B，再次打开一致；COMMIT 前回滚后执行真实写重试，COMMIT 后只把重复读/重开视为幂等并单独验证重复写被拒绝、回滚且状态不变，不混同写重放）；非原子拆分反例必须被检测；父进程对子进程有界超时；D18/D19 失败清理只回收已记录身份的本次副本/sidecar/自有 marker，未识别项、碰撞与已有文件绝不无条件 unlink。明确 `os._exit` 是进程崩溃，不模拟断电、内核崩溃、磁盘/缓存丢失或网络文件系统；报告不含原文/ID/SQL/路径/异常，严格校验字段/类型/标记与 A/B 一致性；CLI 仅 `drill`/`test [--json]`，错误参数脱敏且不接受缩写。
- **D20 WAL 多读者分代与检查点边界**：仅在本工具自建 `.runtime/life-*` 工作区的 `work/cases/case-*` 独占牺牲 WAL 副本上操作，复用 D19 签发 handle/工作区父级无链接/case 目录与主库 WAL/SHM 身份/keeper 绑定/authority 校验；PASSIVE、TRUNCATE、代提交、自动 checkpoint 设置与只读打开均只接受该 handle，不接受裸路径/复制/cold/别名替换。所有代由固定 D07/D17/D18 独立可信模型 A/B/C 核验；固定 3 个真实读者、真实 PASSIVE/TRUNCATE 结果（无效帧/成功非 0/0/0 拒绝）与 WAL 帧解析；自动 checkpoint 在独立牺牲副本上仅对照连接级阈值开/关的真实主库/帧/只读证据，不制定生产策略，不放宽 D16/D17/D18 只读工具 checkpoint 禁令。
- **D21 WAL 多写者冲突与安全重试边界**：仅复用 D19 固定合成模型与自建牺牲副本 handle；真实独立 `mode=rw` 写连接绑定 handle/case 身份与连接主库路径，不接受裸路径/外部连接；只依据真实 `sqlite_errorcode=5/517` 与名称判定 `SQLITE_BUSY`/`SQLITE_BUSY_SNAPSHOT`，不猜测错误文本。有限重试仅针对固定 A→B 合成计划，提交前完整核对受影响行/FTS/墓碑的期望 A 状态，重复/陈旧/删除复活直接拒绝；预算耗尽/取消/中途失败回滚无半写，不自动修复、不制定应用锁/重试/版本策略，不模拟网络文件系统/真实断电。
- **D22 SQLite 幂等写入受理契约边界**：契约依据 `docs/api/engineering-contract-standard.md` §3（幂等范围 owner+principal+operation_scope+key_digest、同 key 同 canonical payload 返回原 operation/当前状态、不同 payload `idempotency_conflict`、并发同 key 仅一次创建、结果 Unknown 保留原 operation 只查询/对账、保留期未批准不得写死）、§2/§4/§6/§7/§8 与 `docs/api/data-contracts.md`、`docs/api/errors.md`、`docs/database/ownership-and-transaction-contract.md` §3（幂等账本+业务变更+Outbox 同事务）。仅在本工具自建工作区 `work/` 直接子文件的合成专用小表 `synthetic_resources`/`operations`/`idempotency_ledger`/`outbox_events` 及 `contract_meta` 上演练：可信上下文/权限与请求 payload 严格分离并逐次重查（owner/principal/character 归属与 allowed_operation_scopes），payload 字段白名单/严格 JSON/canonical（键序、tags 排序去重、Unicode NFC）/整数与版本边界，operation_scope 明确包含 character 维度；幂等账本只存 key_digest（SHA-256），不存原始 key，验证 DB 字节无原始 key；`request_id` 仅校验不参与幂等键/不持久化。业务变更带 `expected_version`（create 必须 0，update 必须匹配当前版本），同一事务原子写入业务行、稳定 operation、幂等账本与 pending Outbox；中途任意阶段故障或 `KeyboardInterrupt` 回滚全部表且无残锁，提交后回包丢失/关闭重开同 key 重放原 operation 与当前资源状态（即使版本已推进），不同 payload 稳定 `idempotency_conflict` 与 `version_conflict` 区分，跨 owner/principal/character 作用域隔离；重放严格核对 operation 的 owner/principal/character/scope/operation_type/payload_hash/resource 与账本及 key_digest 派生 operation 身份一致，`get_operation` 对既有操作返回 HTTP 200 并核对账本，不同域仍拒绝/不泄露；外部写/查询入口先拒绝非空闲连接与错误角色且绝不回滚调用方事务，深层 JSON `RecursionError`、孤立 surrogate/UTF-8 编码错误与重复键/NaN 等均稳定脱敏拒绝而不抛裸异常；真实两个独立受控连接并发同 key 只产生一次创建与一次业务/Outbox 变化，覆盖同 payload 成功与不同 payload 竞争，有界等待无无限阻塞。写入仅接受本轮签发 store handle 绑定的受控连接（工作区父级无链接、目录/主库身份、无 WAL/SHM、受控 peer rollback journal 校验），拒绝裸路径/复制 handle/原生连接/别名与现有目标覆盖；`_begin_immediate_bounded` 与外部事务入口仅允许空闲连接，遇到调用方已有事务直接固定错误拒绝并保留其未提交数据与自行结束能力；源锚点/已有结果 sentinel 只读保护，异常路径与完整 drill 均不触碰无关 sentinel 工作区，清理仅回收本次自有 DB 文件。
- **D23 Outbox/Inbox 可靠交接与未知对账边界**：复用 D22 共享合成表/工作区/受控连接与权限/上下文校验，不改变 D14 只读边界，不调用真实 Host/Core/外部系统。发件与收件使用两个真实本地独立合成 SQLite 库（同一自建工作区下不同直接子文件与独立受控连接、不同事务，不跨库共用事务/不 ATTACH）；收件库绑定固定合成权威 owner-alpha + character-alpha + `character:character-alpha:resource_write`（同 owner 其他 character/scope 初次投递也拒绝为 `scope_conflict`）。接收侧按稳定 event/operation 身份、canonical payload_hash 与 owner/character/scope 绑定去重：envelope 复用 D22 严格 payload 规范化校验（字段白名单、`bool` 版本拒绝、canonical 键序/tags/NFC/哈希完全一致），首次新事件 event_id 必须与 operation_id+payload_hash 确定性绑定，拒绝未知字段、非规范内容、错误类型/哈希/事件类型/初始错域且无效果；重复投递返回同一 receipt/effect 不重复执行；同 event/operation 不同内容或作用域返回 `event_conflict`/`scope_conflict`。发件侧投递/对账前校验发件库 operation/Outbox/账本与事件确定性身份、作用域、内容及 pending/accepted、unknown/unknown、delivered/completed 状态对一致，不一致固定安全错误拒绝且无接收调用。Inbox 标记与可观测 `receiver_effects` 在同一收件事务原子提交，任意接收阶段故障/中断回滚两者；真实并发独立收件连接同 envelope 仅一次应用。发件侧投递前未开始传输的失败保留 pending 可安全重试；一旦尝试开始则用短事务原子领取 **仅** `pending+accepted` 的 Outbox+operation 转为 `unknown`（完整事件/操作/身份/内容/状态 CAS，不在调用接收端期间持有发件写锁），领取失败按最新已提交状态返回且绝不再调接收端；已送达但存储回执损坏走独立 CAS 隔离事务（仅当前仍为 delivered 且回执仍无效时清理为 unknown，若已被并发修复为有效 delivered 则不降级、不覆盖），旧完成/旧无效回执/旧隔离结果不能覆盖更新状态。回执必须匹配确定性预期 effect_id 且摘要自洽，并与受控接收端**已提交** Inbox+effect 证据一致（外部入口拒绝非空闲连接，不读取调用方未提交收件事务），无证据/冲突/损坏不完成；收件已提交但回执丢失/损坏/错误/无证据时不误标完成，unknown 自动投递 `deliver_due` 跳过；只允许 `reconcile_unknown` 查询原 operation/受控接收库可信 Inbox+效果证据，严格匹配 event/operation/owner/character/scope/payload_hash/确定性 effect_id 且短事务 CAS 验证最新发件身份/内容/状态未变、仍为 unknown+unknown 后才落盘有效 receipt 并标 completed，陈旧证据/错配/并发竞争不覆盖（竞争完成返回 already_delivered），无证据/不一致证据保持 `unknown_unresolved`/`evidence_conflict` 不误完成；unknown 期间新 key 更新同一资源被拒绝（`state_conflict`），禁止自动重放/新 key 重做未知副作用；收件中断回滚无效果，发件提交前回滚同事务全无、提交后回包丢失重试幂等。D22/D23 外部事务入口先拒绝非空闲/角色错误连接、绝不回滚调用方事务，深层 JSON/孤立 surrogate/编码错误稳定脱敏拒绝；清理/边界/脱敏与 D22 相同，报告只含计数/布尔/固定摘要，不含原文/键/ID/路径/SQL/异常。
- 不搜索、不探测、不读取任何真实库、日用数据库或私有数据；测试只使用本工具生成的临时合成库。

## 文件清单

| 文件 | 用途 |
| --- | --- |
| `integrity_drill.py` | 合成库生成、一致性检查、在线备份与摘要、备份校验、隔离恢复、演练与测试入口 |
| `test_integrity_drill.py` | 18 个专项单元测试（正常、WAL、损坏、截断、外键、篡改、中断/硬杀、覆盖拒绝、隔离恢复、来源守卫、并发同名校验、SQLite 忙锁、发布后中断、CLI） |
| `migration_drill.py` | D02 隔离迁移演练：清单校验、合成旧版样例、预检、验证备份、按步事务迁移、旧版恢复、失败/中断恢复与测试入口 |
| `migration_manifest.json` | 固定迁移编号 `001..025`、目标版本 25、支持起点 23/24 及每份实际 SQL 的 SHA-256 清单 |
| `test_migration_drill.py` | 14 个 D02 专项测试（多起点端到端、幂等、版本/结构拒绝、清单漂移、空间/备份、SQL 回滚、确定性中断、损坏/篡改、水位回退、无覆盖、清理、CLI） |
| `lifecycle_drill.py` | D03/D04 共用合成数据模型与工具：预览、导出包、严格校验、暂存事务导入、空间回收、验证与 JSON 演练/测试入口（低层摘要/fsync/守卫/工作区/发布走 `common_drill`，仅保留迁移域 schema 指纹/树摘要/值编码依赖） |
| `test_lifecycle_drill.py` | 16 个 D03/D04 专项测试（共享样例/预览、导出白名单/排除内容、隔离导入、包篡改/链接/字段/重复/跨域/水位/复活拒绝、自洽旧包回放/同最大水位漏墓碑/回退墓碑、重复 JSON 键/布尔冒充整数、导出失败/导入中断、无覆盖、D04 空间指标/记录保持/预检/失败/中断、清理、CLI） |
| `recovery_drill.py` | D05/D06 共用合成删除/撤权传播与旧快照恢复链路：旧 SQLite 快照、权威账本校验、多跳失效、逐项作用域覆盖、查询/关系复核、拒绝路径、JSON 演练与测试入口；D06 故障注入复用同一 `recover_snapshot()` 链路 |
| `test_recovery_drill.py` | 13 个 D05/D06 专项测试（多跳传播/多来源共享/作用域同 ID 隔离/幂等、权威无关授权/配对保持、恢复产物双作用域授权/配对/缓存/队列隔离与 18 项显式转换、逐项覆盖与同最大水位漏单/回退/错配/损坏/缺失拒绝、恢复防复活与历史授权不重启、注入恢复副本重新开启授权/配对拒绝发布、SQLITE_FULL 错误码 13、ENOSPC/EIO 暂存写入失败、子进程事务中/提交后/发布后中断清理、发布后保留成功目标与篡改移除不合规目标、覆盖/路径/sidecar 守卫、CLI JSON 与无内容泄露） |
| `maintenance_drill.py` | D07/D08/D09 共用合成模型与入口：D07 固定小规模演练/120000 行完整基准、真实 WAL 并发读写与在线备份恢复；D08 多代备份创建/验证/恢复探针、保留预览与安全轮转、最新损坏回退与当前删除集合恢复；D09 隔离副本复合 B-tree 重建、ANALYZE、FTS5 检测/重建、计划/延迟/数据复核；JSON 演练/基准与测试入口 |
| `test_maintenance_drill.py` | 11 个 D07–D09 专项测试（确定性 WAL 交握/线程出错唤醒/基准指标与摘要/空间预检、多代备份预览/预算/轮转中断重试/幂等、删除对中断的 intent 残留清理/未批准与最高代不完整/严格规范文件名/元数据布尔浮点类型拒绝、别名/篡改/空间/备份失败/最新损坏回退与禁复活恢复/不覆盖、D09 索引/FTS5 计划/延迟/数据/删除过滤/ANALYZE 复核、失败与子进程中断清理重试、覆盖/路径/sidecar 守卫、CLI JSON 与无原始记录） |
| `common_drill.py` | D10 无反向依赖共用基础层：SHA256/fsync、JSON/严格 JSON/整数/独占写入、文件与直接子目标守卫、工作区创建/打开、只读连接与 SQLite 一致性检查、带忙锁超时的在线备份、拒绝覆盖硬链接发布、结构化 unittest 运行器 |
| `test_common_drill.py` | 11 个 D10 共用层专项测试（摘要/fsync、严格 JSON 拒绝重复键/NaN/Infinity/溢出、布尔冒充/独占冲突、链接与递归清理边界、工作区创建/打开/清单拒绝、文件与目标守卫/越界/sidecar、原子发布冲突与 fsync 失败回滚/不误删并发替换/已有目标、单文件恢复与 D08 第一/第二链接 fsync 失败精确注入及重试、只读连接/完整性/外键、在线备份规范化/冲突/忙锁超时、结构化结果与隐私、真实链路复用） |
| `data_integrity.py` | D11 统一单入口（D01–D31）：固定白名单组、`list`/`test`/`drill`/`benchmark`/`accept`、结构化 unittest 校验、场景与基准摘要、稳定错误码、子进程超时与进程组清理、机读版本化 JSON |
| `test_data_integrity.py` | 15 个 D11 正负向测试（任务清单/帮助、单组与别名、场景选择、测试失败传播、无效/不完整输出分类、执行异常/超时、超时进程组清理、场景失败与隐私、基准摘要与失败、完整验收与失败传播、实际 CLI/无效参数/不泄露路径、真实退出码与报告退出码分离、严格 JSON/嵌套错误类型稳健性、测试与基准固定计数/范围/版本/有限数不变量） |
| `stress_drill.py` | D12 持续并发压力与资源观测：秒级快速 `drill`（4 窗口）与独立固定 1800 秒 `soak`（60×30s 窗口）；独立读写 WAL 连接、跨提交旧/新值可见性交握、完成周期/查询/删除过滤计数与窗口对账、点查/计数/过滤/删除隔离、版本/载荷核对、异常/取消/SIGINT 先停止唤醒 join 再关闭连接与清理、每窗口负载区间 RSS/CPU/WAL/临时空间采样、被动 checkpoint 与最终 `TRUNCATE`、精确最终行/账本/完整性/外键校验；JSON 报告、结构化 `test` 入口 |
| `test_stress_drill.py` | 9 个 D12 专项测试（快速演练结构/不变量/隐私/本次工作区清理与独立 sentinel 保留、真实周期/查询等式与读写窗口、资源单位/有界窗口/CPU 负载差值对账/检查点、读写失败有界退出、运行中取消、空窗口拒绝、丢写检测、固定 1800 秒契约与 CLI 禁止缩短、CLI 快速 JSON/受控 SIGINT 脱敏失败与无残留/无 traceback） |
| `compat_drill.py` | D13 跨版本备份兼容与迁移恢复联合演练：非空 v23/v24/v25 备份→源缺失恢复旧版→从恢复产物迁移→自定义可验证 v25 备份（水位严格 JSON 类型校验）→独立重放恢复→幂等/结构/业务摘要/墓碑/撤权/撤权版本/撤回时间/新增列默认值/新表空比对；跨 Python 实际交接、拒绝/篡改/覆盖/串包/回退/降级/未来版本/中断重试、离线禁止激活标记、仅本次工作区清理与 JSON 报告 |
| `test_compat_drill.py` | 8 个 D13 专项测试（三版本快速演练与离线标记/仅本次工作区清理与独立 sentinel 保留、跨 Python 实际版本交接、拒绝集合、中断保留旧备份与重试、v25 备份篡改/缺元信息/水位布尔浮点类型冒充/覆盖拒绝、新增列默认值与墓碑/撤权摘要、错标恢复产物与暂存清理、CLI 无外部路径参数） |
| `contract_drill.py` | D14 A 系列 Core 数据工程接口合同与合成适配器：版本化声明 `capabilities.describe`/`data.scope_summary`/`migration.preflight`/`activation.request`；严格版本/操作/上下文/作用域/字段白名单/类型/权限校验、expected_version 冲突、稳定错误映射、只读能力边界、始终拒绝离线/在线激活；JSON 报告、结构化 `test` 入口 |
| `test_contract_drill.py` | 10 个 D14 专项测试（能力清单/版本与操作严格性/严格 JSON、字段白名单与类型、权限与跨作用域拒绝、作用域摘要与版本冲突/源保护、迁移预检版本与字段、离线/在线激活拒绝、稳定错误映射、敏感输入/路径不回显、CLI JSON/仅本次工作区清理与 sentinel 保留/无外部路径参数、错误参数脱敏 JSON 与拒绝 `--json` 缩写） |
| `health_drill.py` | D15 合成 SQLite 健康诊断、故障分类与脱敏报告：工作区/别名路径守卫、只读打开、header/版本/schema/完整性/外键/锁与源摘要检查、固定故障目录、仅元数据诊断报告、严格报告校验与无覆盖发布、失败回收本次暂存/新目标保护源和已有报告；JSON 演练/测试入口 |
| `test_health_drill.py` | 15 个 D15 专项测试（健康报告结构与脱敏标记/源不变、缺失/坏头/损坏/外键/schema/表/锁故障分类、锁有界与恢复、符号链接/硬链接/越界路径拒绝、敏感内容与路径不泄露、报告无覆盖与注入失败保护、报告严格类型/时间/一致性拒绝篡改、负 `user_version` 分类且报告自校验、父级软链接与 sidecar 别名/不支持模式守卫且不新建 sidecar、暂存碰撞/替换/篡改/发布失败身份回收与原结果保护、CLI 错误参数脱敏 JSON/拒绝 `--json` 缩写/清理与 sentinel 保留、失败路径保护源与已有结果、受控异常注入覆盖初次读失败/打开失败/各阶段读错误与锁并验证发布及不外泄、二次摘要变化与坏头/不支持模式并存校验与发布） |
| `wal_snapshot_drill.py` | D16 自建自持 WAL 源的隔离一致快照诊断：固定只读事务视图、SQLite backup 隔离单库副本并规范化无 sidecar、D15 只读诊断与严格快照报告、源主文件/WAL 摘要保护与 SHM 策略、路径/来源/权威校验、独占暂存身份保护与有界 backup 忙锁/超时清理；JSON 演练/测试入口 |
| `test_wal_snapshot_drill.py` | 9 个 D16 专项测试（WAL 未 checkpoint 提交可见/主文件副本不含修订与 D15 直接 WAL 拒绝、固定视图下未提交/快照后独立连接并发提交/下一轮可见与时间边界、单库副本 D15 健康诊断与脱敏、路径/来源/权威/参数拒绝、已有结果与暂存碰撞/替换/篡改/中断/发布失败保护、有界忙锁超时与清理、快照报告严格校验拒绝篡改、CLI JSON/清理/错误参数脱敏/拒绝缩写、三个后缀暂存 sidecar 预存/中途注入拒绝与保留、源主库/WAL/SHM 固定视图后复核与身份替换/SHM 缺失/journal 拒绝、捕获哈希窗口并发写安全失败） |
| `logical_consistency_drill.py` | D17 独立逻辑一致性诊断：规范合成可信基线/水位构建与严格校验、只读 D07 模型逻辑不变量检查（版本/作用域/同 ID 隔离/墓碑关联/删除残留或复活/版本回退/数据与检索文本错配）、固定分类与健康/不一致/拒绝结构化报告、严格脱敏报告校验与无覆盖发布、D16 隔离快照联验；JSON 演练/测试入口 |
| `test_logical_consistency_drill.py` | 10 个 D17 专项测试（健康基线与水位/严格报告校验、物理检查正常下的数据/检索文本/删除残留/复活/墓碑错配识别、版本回退/发散/同 ID 作用域隔离/缺行多行/孤儿墓碑识别、基线缺失/格式/摘要/跨工作区/路径别名拒绝、数据库版本/权威/作用域/坏头/sidecar/路径拒绝、D16 固定/下一轮快照与基线 A/B 联验、报告发布失败/替换/篡改保护与一致性拒绝、CLI JSON/清理/错误参数脱敏/拒绝缩写、严格观测类型/范围/分数版本/BLOB/非整数键/负时间/重复键/深嵌套基线拒绝与 active→deleted 残留单次计数、外部可信摘要/水位拒绝同工作区有效基线替换/重写自摘要/缺失/类型错误） |
| `fts_diagnostic_drill.py` | D18 FTS5 内部完整性与真实 MATCH 一致性诊断（含独立中英文混合 unicode61 与作用域隔离专项）：固定 D07/D09 unicode61 合成模型、D17 外部可信基线/水位与独立 FTS 预期行集/查询结果集摘要、作用域/同 ID/删除零召回真实 MATCH、业务逻辑错误 vs 索引行漂移 vs 倒排索引损坏分类、隔离副本 integrity-check（不改源/不修复）、无 FTS5 能力明示 unsupported、严格脱敏报告校验/无覆盖发布与 JSON 演练/测试入口 |
| `test_fts_diagnostic_drill.py` | 13 个 D18 专项测试（健康基线/真实 MATCH/预期模型/严格报告校验与发布、索引行缺失/旧词/额外/重复/跨域/已删召回漂移、业务逻辑错误与索引故障区分、SELECT 正常但倒排损坏/MATCH 报错/internal check 失败、docsize 损坏仅内部检查捕获、可信基线替换与预期篡改/畸形观测拒绝、不安全路径/直接 WAL/源与报告发布失败保护、无 FTS5 显式 unsupported、CLI JSON/清理/脱敏/无效参数与缩写拒绝、MATCH 报错时零召回不判过与无删除查询区分、隔离副本创建/busy/IO 失败归为 incomplete 与碰撞 sentinel 保护、阶段间源摘要变化保留失败/严格固定 FTS schema/危险 work 父目录拒绝、固定中英文混合语料 unicode61 整体/子串/标点空格/大小写变音/短语前缀/作用域隔离真实 MATCH 手写期望及同数量错 ID/错域/已删残留/重复/查询失败/无 FTS5 反例与脱敏校验、固定手写总量校验拒绝 1/1 缩水/虚假零命中/全部通过改报 inconsistent 回归） |
| `wal_crash_drill.py` | D19 WAL 事务崩溃原子性演练（含长读事务阻塞 TRUNCATE checkpoint 与释放后截断恢复专项）：固定子进程最小环境入口在自建牺牲 WAL 副本的事务中间点/COMMIT 前后 `os._exit`（保留七点 keeper 场景并新增无 keeper 最后连接冷重开），标记证明到达点，验证主文件未改与 WAL 未 checkpoint 提交；变更前完整代 A 全量校验（items/墓碑/索引/严格 schema）、D16 快照+D17/D18 独立 A/B 全态校验、无混合/跨作用域误伤/已删召回/重复墓碑、回滚后写重试 vs 提交后重复读/重复写边界、非原子拆分反例、工作区/路径/链接/sidecar 校验、有界超时与按记录身份保护碰撞的清理、脱敏严格 case/JSON 报告 |
| `test_wal_crash_drill.py` | 13 个 D19 专项测试（A/B 可信基线与初始 A 态、全部 COMMIT 前中间点旧态 A 与标记/WAL 验证、COMMIT 成功后新态 B 与未 checkpoint 提交证明、重试及再次打开幂等、非原子拆分反例与 D17/D18 直接 WAL 拒绝边界/子进程固定入口拒绝、case 报告严格类型/一致性/脱敏拒绝、子进程非法 root/点/非 A 态/超时与 OS 错误脱敏、CLI JSON/清理/限制/无效参数不泄露、无 keeper 冷重开 COMMIT 前后与回滚重试/重复读/重复写边界、完整代 A 别作用域/索引/墓碑/schema 拒绝与最小环境及清理保护 sentinel/硬链接、真实长读事务固定 A 后提交 B/旧读 A 新读 B/有界 TRUNCATE busy 与 WAL 帧状态/中断清理重试/释放后截断/关闭重开 B+MATCH+D16/D17/D18 校验/无残留锁、handle 绑定工作区父级无链接/case 目录与主库 WAL/SHM 身份/keeper 绑定与 fault_hook 后重验/路径错配别名替换拒绝不改变数据/无效帧与成功 0/0/0 校验） |
| `wal_generational_drill.py` | D20 WAL 多读者 A/B/C 分代快照与检查点推进演练：真实独立只读/写连接固定 A/B 视图并提交 C、内容版本/墓碑/真实 MATCH 三代隔离、真实 PASSIVE 边界推进与乱序释放守卫、TRUNCATE busy 与全部释放后 0/0/0 截断、关闭重开 C、D16/D17/D18 C 健康/A/B 不一致校验、独立牺牲副本自动 checkpoint 开/关真实效果对照、handle 绑定与脱敏严格报告/JSON 入口 |
| `test_wal_generational_drill.py` | 12 个 D20 专项测试（A/B/C 可信模型与 WAL 帧解析、三读者有序释放与检查点边界/截断/关闭重开、乱序释放不能越过更老读者、自动 checkpoint 开/关真实主库/帧/只读证据且不调用手动 checkpoint、裸路径/复制 handle/别名替换拒绝且数据不变、中断重试与碰撞 sentinel 安全清理、源/基线/sentinel 保护、严格报告校验与脱敏、CLI JSON/清理/拒绝缩写与错误回显、B/C 期望前代拒绝错序重复与中途失败/中断回滚无半写无残锁可重试、只跟踪本次工作区且无关 sentinel 工作区不受异常路径影响、按字段严格 summary 类型/成功值/关系/固定 limits 篡改回归） |
| `wal_conflict_retry_drill.py` | D21 WAL 多写者冲突与安全重试演练：两个真实独立写连接、BEGIN IMMEDIATE 忙锁有界等待与旧读视图升级真实 SQLITE_BUSY/SQLITE_BUSY_SNAPSHOT 扩展码、释放锁/回滚重读与期望版本状态守卫、固定受保护重试/陈旧覆盖/重复写/删除复活拒绝、预算耗尽/取消/中途失败无半写、busy 后竞争连接提交新版本/删除的真实重读拒绝负例、无墓碑/FTS 一致/整数边界守卫、D16/D17/D18 最终独立核验与关闭重开/无残留锁、仅本次工作区清理跟踪、来源/结果保护与按字段严格脱敏报告/JSON 入口 |
| `test_wal_conflict_retry_drill.py` | 12 个 D21 专项测试（A/B 基线与绑定连接/扩展码分类拒绝文本猜测、忙锁与快照升级场景、冲突后受保护重试成功与陈旧/重复/删除复活拒绝、预算耗尽/取消/中途失败回滚重试、单行受保护更新无删除墓碑/FTS 一致/版本整数边界与中途失败回滚无原文回显、最终版本/跨作用域同 ID/墓碑无重复/FTS 真实检索与关闭重开、源/基线/sentinel 保护、严格报告校验与脱敏、CLI JSON/清理/拒绝缩写与错误回显、busy 后竞争连接提交新版本/删除的真实负例重读拒绝与竞争者结果保持、只跟踪本次工作区且无关 sentinel 工作区不受异常路径影响、按字段严格 summary 类型/成功值/关系/固定 limits 篡改回归） |
| `idempotent_write_drill.py` | D22 SQLite 幂等写入受理合成契约演练（D22/D23 共用合成小表、工作区锚点、受控 store handle/连接与上下文/权限/payload 规范化/事务助手）：可信上下文与 payload 分离、canonical payload、owner+principal+character scope+key_digest 账本、expected_version、稳定 operation 与 pending Outbox 同事务、权限每次重查、跨域隔离、真实独立连接并发同 key 单效果/不同 payload 竞争、中途故障/中断回滚、提交后回包丢失与关闭重开重放、受控边界与 sentinel/源锚点保护、严格脱敏 JSON 报告与 CLI 入口 |
| `test_idempotent_write_drill.py` | 12 个 D22 专项测试（可信上下文/权限/schema/规范化与严格 JSON 校验及不回显、幂等重放/版本推进后返回当前状态/idempotency_conflict 与 version_conflict 区分/权限重查、作用域隔离/key_digest 仅持久化/request_id 非幂等键、真实并发同 key 同/异 payload 单效果、故障回滚/提交后回包丢失/关闭重开重试、受控 handle/连接/别名/sidecar/覆盖守卫与仅自有 workspace 清理及无关 sentinel 异常路径保护、严格报告类型/成功值/固定 limits/失败模板与篡改回归、CLI JSON 脱敏/无效参数拒绝、非空闲事务/角色守卫保留调用方未提交 sentinel 与原事务、get_operation HTTP 200 及重放 operation/ledger principal/scope/resource 一致性拒绝跨域篡改、深层 JSON RecursionError/孤立 surrogate/UTF-8 编码错误稳定脱敏拒绝） |
| `outbox_inbox_drill.py` | D23 合成 Outbox/Inbox 可靠交接与未知对账演练：复用 D22 工作区/合成表/受控连接；真实独立发件与收件合成 SQLite 库、不同事务；接收 Inbox+可观测效果原子去重（event/operation+payload_hash+scope）、重复/冲突/跨域/并发投递；发件 pending 安全重试、尝试开始标记 unknown、收件提交但回执丢失/损坏/错误/无证据不误标完成、重复回执、关闭重开、`deliver_due` 跳过 unknown、只查询原 operation/可信接收证据对账、unknown 期间新 key 拒绝、来源/sentinel 保护与严格脱敏 JSON 报告/CLI 入口 |
| `test_outbox_inbox_drill.py` | 14 个 D23 专项测试（接收去重/内容与作用域冲突/跨域/无效 envelope/角色与受控连接边界/接收各阶段故障回滚、真实并发同 envelope 单效果及不同 payload 竞争/独立事务与权威作用域、有效投递/重复回执/错误回执/存储回执篡改不误标完成与对账恢复、回执丢失 unknown/重开/可信证据对账/新 key 阻断与恢复后允许、无证据与接收中断/证据不一致/重开保持 unresolved 且不自动重放、pending 安全重试与发件提交前后边界、仅自有 workspace 清理与无关 sentinel 异常路径及锚点/覆盖/别名守卫、严格报告类型/成功值/固定 limits/失败模板与篡改回归、CLI JSON 脱敏/无效参数拒绝、before_attempt 等确定交错覆盖竞争者完成/竞争者回执丢失且仅一次接收调用、旧完成/旧无效回执不清退/覆盖竞争者已完成状态与并发对账 CAS、确定性 effect_id 篡改/伪造回执无证据/未提交收件事务不可见、严格规范化 envelope 初始错域/未知字段/bool 版本/非规范内容/事件身份与发件库 operation/Outbox/账本一致性校验、深层 JSON/孤立 surrogate 稳定脱敏拒绝、外部事务入口保留调用方未提交 sentinel 与原事务） |
| `crash_idempotency_drill.py` | D24 幂等受理与 Outbox/Inbox 真实进程崩溃冷恢复演练：复用 D22/D23 合成表、事务与故障点；固定白名单子进程入口/最小环境/无外部路径或任意命令，14 个故障阶段写到达标记后 `os._exit`；父进程子进程运行期间无存活 DB 连接，退出后先核对标记/退出码/无输出，再仅对签发锚定 handle 的同一发送/接收库执行受控热日志恢复（SQLite 恢复有效 hot journal；仅清理已核对归属/身份/零头惰性 journal）并经 D22 受控连接安全重开，不重建库/不通用导入；逐阶段独立预期核对资源/账本/operation/outbox/inbox/effect 实际行与状态；未知无证据不自动重投/新键不重做/不误标完成、有证据对账恰一次效果；错误根/env/argv/链接/sidecar/超时回收/父连接守卫/源与 sentinel 保护及严格脱敏 JSON/CLI 入口 |
| `test_crash_idempotency_drill.py` | 14 个 D24 专项测试（全部发件 COMMIT 前 6 阶段事务中断全无+同 key 重试一次、提交后回包前 `os._exit` 冷重开同 key 找回原 operation 并投递一次/重复无副作用、领取后未执行 unknown 无证据不自动重投/新键阻断、收件事务 4 阶段中断回滚 Inbox+effect 无半写、收件已提交回执丢失 unknown 重开可信证据对账恰一次效果、完成后重开重复对账无新效果、子进程错误根/缺 flag/额外 env/无效 stage/case/argv 拒绝、marker/journal/store 符号/硬链接及 WAL sidecar/复制 handle/通用导入边界拒绝、超时杀进程组回收无标记无状态变化、父进程存活连接/未提交事务阻止启动且不误回滚、无关 sentinel 工作区/异常路径与清理保护、严格报告类型/成功值/固定 limits/失败模板与篡改回归、必需命名场景精确 checks/summary、CLI JSON 脱敏/无效参数拒绝） |
| `pagination_recovery_drill.py` | D25 增量事件分页接收与快照恢复合成演练：复用 D22 工作区锚点/受控 store 边界与公共工作区清理；自建合成权威事件流库（stream_streams/stream_events/stream_event_identities/stream_snapshot_entities）与独立接收投影库（projection_entities/event_dedup/sync_state）；权威流拒绝同 ID 不同 hash/type 冲突并保留不随删除水位清理的历史事件身份账本；不透明游标绑定 owner/character/pairing/查询范围/server_instance_id/实例代次且与 sequence_no/event_id/实体 version 分离，严格唯一规范 base64url 编码/签名/重编码校验；页 `page_binding` 以合成摘要键绑定作用域与页字段/事件/游标，阻止跨同 owner/character 不同 pairing/查询范围仅换同位置合法 cursor 错投，同时保留 event_conflict/schema/顺序 resync 分类；快照携带受证明摘要覆盖、严格校验且上限 64 项的历史 event_ledger，首次恢复重建完整去重身份，同代次禁止遗忘/改写已有身份，新代次允许重建；严格 event-envelope 字段/payload 实际摘要校验、同事件重放无额外效果/同 ID 不同 hash/type 冲突（含已提交当前页重放返回 event_conflict）、版本与 tombstone 守卫；分页、关闭重开、重复/乱序/缺页、删除、删除水位不连续/未知游标/实例变化 `resync_required`+`snapshot_required`；可信当前快照恢复与后续增量，无效/跨范围/过旧快照拒绝不覆盖；页投影+去重+游标同一事务原子持久化与故障/中断整页回滚、提交后回包丢失重开重放不重复；源锚点/源摘要/调用方事务/链接/sidecar/句柄/清理与 sentinel 边界；严格脱敏 JSON 报告/CLI 入口 |
| `test_pagination_recovery_drill.py` | 16 个 D25 专项测试（游标绑定/不透明/范围隔离与输入权限拒绝、多页关闭重开同页重放与尾页实际行、乱序/缺页/页内缺项与源缺行拒绝不跳过、重复事件无额外效果/同 ID 不同 hash 冲突/实际 payload 摘要拒绝、旧更新与 tombstone 复活拒绝且实际行不变、删除水位断点与页水位不匹配及快照水位恢复、服务实例轮换旧游标/旧快照拒绝与新代快照恢复后续增量、可信快照恢复/重复/过旧/跨范围/篡改拒绝、页事务各阶段故障与 KeyboardInterrupt 回滚重试、提交后回包丢失重开重放无重复、快照事务各阶段故障与中断回滚重试、调用方未提交事务/角色/裸路径/复制句柄/硬链接/sidecar/清理保护/源锚点与无关 sentinel 保护、严格报告类型/成功值/固定 limits/失败模板与篡改回归、必需命名场景精确 checks/summary 与 CLI 脱敏/拒绝缩写、快照有界历史身份账本首次恢复/重放去重、同 ID 不同有效 hash 更高版本/另一实体冲突、权威流冲突拒绝不产可信快照、同代次遗忘/改写已有身份拒绝且实际行不变、严格游标规范编码反例/页 http_status 整型/页作用域绑定换合法 cursor 防错投与已提交当前页重放 event_conflict） |
| `sync_consistency_drill.py` | D26 事件同步读取一致性与并发交接演练：直接复用并加固 D25 实际 `fetch_page`/`fetch_snapshot` 与合成流写函数；读取在单一 SQLite 读事务内完成并在返回/错误/中断时释放；`append_event`/`set_deletion_watermark`/`rotate_server_instance` 在 BEGIN IMMEDIATE 后读取实例/状态并在提交前提供受控写钩子；响应锁定（rollback journal DELETE）只允许本工具实际受控写入事务产生、在锁保护写事务登记中记录同一文件 dev/ino、同主库设备/当前用户归属、普通单链接直接子 `-journal`，读事务、调用方手动事务、无关普通 journal、冒名/链接一律拒绝且不删除/不替换，提交/回滚/错误/关闭清理登记；`open_connection(timeout=...)` 按调用秒值设置真实有界 `PRAGMA busy_timeout` 并校验，`BEGIN IMMEDIATE` 总重试预算固定 0.5 秒与单次 SQLite 等待区分；双受控连接确定性握手（事件不靠 sleep/假计数）验证多读之间真实写尝试、旧视图逐项内容/摘要/游标一致、真实 SQLITE_BUSY 阻塞与解锁后成功、未提交追加/水位/实例切换不可见、下一请求见新提交、旧游标 resync、快照/后续增量恢复、读/写钩子错误与中断回滚、排他锁有界超时、调用方事务保护、写读改写不产生陈旧序号、源锚点/sentinel/清理边界；严格脱敏 JSON 报告/CLI 入口；D27 在真实 `fetch_snapshot` 同读事务内追加权威审计与合成 `stream_audit_checkpoints` 证据维护；D28 将同一全流审计用于真实 `fetch_page` 并在已审计行集切片签发页面；D29 在真实 `apply_page`/`apply_snapshot` 同写事务内校验接收端状态并原子维护有界 `receiver_audit_checkpoints`；D30 新增内部 `fetch_page_batch`（单读事务一次全量审计、从同一已审计行集连续构造最多 8 个原格式页），`fetch_page` 单页入口复用同一页构造/绑定逻辑不变；合成源端 schema 增加 `receiver_progress_acks` 独立进度确认表，接收端 apply 增加可选内部 `pre_apply_guard` 钩子供 D31 写事务内对账前置检查（旧调用默认 None 不变） |
| `test_sync_consistency_drill.py` | 17 个 D26 专项测试（读事务阻挡写者真实有界 BUSY 等待与重试提交、未提交追加隐藏与提交后新请求可见、读钩子错误/中断回滚释放锁、快照读事务阻挡水位写者与恢复、未提交水位隐藏与旧游标 resync、未提交实例切换隐藏与旧快照拒绝/新代快照恢复后续增量、实例切换写者与暂停读者真实 BUSY 等待、写钩子错误/中断无半写可重试、写者读改写边界阻止陈旧序号推进、排他锁有界超时与解锁后成功、调用方事务保护与 sentinel 保留、快照全读阶段钩子与账本/实体一致、读/调用方事务下无关普通 journal 与 symlink/hardlink 冒名及 SQLite 真实但非工具所有 journal 均拒绝且不误删/不替换、open_connection 不同 timeout 真实 busy 等待差异与 BEGIN 重试总预算/单次等待区分、严格报告类型/成功值/固定 limits/失败模板与篡改回归、CLI 脱敏/无效参数拒绝、必需命名场景精确 checks/summary、无关 sentinel 与残留清理） |
| `snapshot_audit_drill.py` | D27 权威事件与快照一致性审计演练：复用 D25 真实 `fetch_snapshot`/`append_event`/`set_deletion_watermark` 单一读事务与受控写路径；无裁剪时按真实事件序列独立推导预期账本首见与实体终态（合法重复、旧版本忽略、tombstone 版本更新、删除后 active 不复活），清理后以合成 `stream_audit_checkpoints` 固定大小摘要/计数证据校验（摘要覆盖保留事件来源、权限版本与时间等元数据但不存原文）；补强事件连续性（常量空间比较水位后跨度/序号，无大 range 分配）、规范 payload 重算、实体验证（缺失/旧版本合法摘要回退）、历史账本关系、`stream_streams.instance_generation`/当前代次/校验点代次一致、证据缺失/篡改拒绝、损坏后水位推进不可刷新、上限超限与损坏分类、跨范围/实例隔离、写入/读取钩子及刷新阶段任意异常回滚清理、失败只读无快照/无写入/无游标推进；严格脱敏 JSON 报告/CLI |
| `test_snapshot_audit_drill.py` | 18 个 D27 专项测试（无清理独立推导重复/旧版本/tombstone 与接收应用、缺行与 payload 损坏只读拒绝、历史账本关系与校验点篡改/缺失、投影缺失与合法摘要旧版本回退、多轮清理/重开/有界证据/增量接收、清理后投影/payload/缺口/账本/证据损坏与无清理水位保留前缀、损坏后水位推进不可掩盖、跨范围隔离、实例切换证据分离、写钩子错误/中断原子回滚、读钩子错误/中断与调用方事务保护、失败只读后外部恢复续跑、严格报告/失败模板/CLI 脱敏/命名场景/sentinel 清理、32 实体成功/第 33 实体与刷新阶段内部错误回滚且逐行不变/无登记/journal 泄漏/他连接续写、巨大上界常量空间区分超限与损坏、流行代次/校验点代次/合法格式元数据摘要反例） |
| `page_audit_drill.py` | D28 增量分页源端一致性审计演练：直接加固 D25 真实 `fetch_page`，复用 D26 单一读事务与 D27 全流审计/校验点，从同一已审计事件行集切片签发 page/cursor；覆盖首页、中间页、尾部空页、重复读取、合法重复/tombstone/空流、清理后 resync/快照/增量，定点验证本页外 payload+hash 合法对替换、event_id/权限/来源/时间元数据、历史账本、投影缺失/合法旧版本回退、校验点、水位/最大序号/代次、本页外丢行、跨范围隔离、读取中断/调用方事务/并发交接与清理；审计失败映射稳定 `resync_required`+`snapshot_required` 且无 page/events/next_cursor/绑定，保留旧错误分类和安全异常，失败不改源/证据/接收端；严格脱敏 JSON 报告/CLI |
| `test_page_audit_drill.py` | 15 个 D28 专项测试（首页/中间/尾部空页/重复读取/合法重复与 tombstone/接收实际行、空流与无效输入无泄漏、清理后旧游标 resync/快照/增量与本页外损坏拒绝、payload+hash 合法替换与 event_id 替换、权限/来源/时间元数据、历史账本、投影缺失与合法旧版本回退、校验点篡改/缺失、水位/巨大上界安全拒绝、流表代次损坏与写拒绝、本页外丢行与恢复续传、多范围隔离、读钩子错误/中断与调用方事务、并发暂停读者与写者 BUSY 旧视图/新页、严格报告/CLI 脱敏/命名场景/sentinel 清理） |
| `receiver_audit_drill.py` | D29 接收端本地一致性审计演练：直接加固 D25 真实 `apply_page`/`apply_snapshot`，同写事务内先校验持久游标规范编码/绑定/实例代次/水位/序号、sync_state、投影实体版本/终态/墓碑/最后事件/实际内容摘要、历史去重首见关系与按范围有界 `receiver_audit_checkpoints`（仅摘要/计数/元数据不存原文），修改后在提交前原子刷新证据；覆盖首次空库/空页/同页与尾空页重放/快照重放、清理后快照与代次切换、合法旧历史及后来同 ID 重复、投影缺失/合法旧版本回退/格式正确错配、历史去重丢失/孤儿、游标/校验点/超限/错误类型、快照不能覆盖损坏、跨范围与源隔离、故障/中断/丢回包/重开重放、刷新失败整笔回滚/其他连接续写、外部还原续传与清理；严格脱敏 JSON 报告/CLI |
| `test_receiver_audit_drill.py` | 15 个 D29 专项测试（初始分页/checkpoint/空尾页/重放、快照/空快照重放与后来同 ID 重复、清理快照/代次切换/增量、投影缺失/回退/错配、历史去重丢失/孤儿、游标/sync_state/校验点损坏、超限/错误类型/巨大序号安全拒绝、多范围隔离与源不变、故障钩子/中断回滚无残留、丢回包重开重放、刷新失败整笔回滚/其他连接续写、调用方事务保护、外部还原原游标续传、证据有界无原文、严格报告/CLI 脱敏/命名场景/sentinel 清理） |
| `batch_page_drill.py` | D30 有界批量分页演练：在 D25 真实分页/审计逻辑上复用内部 `fetch_page_batch`（单短读事务内一次 D27/D28 全流审计后按原 page 格式/绑定/游标语义连续构造最多 8 页，事务结束释放；每批仍全扫、无跨事务缓存）；覆盖逐页基线与批量逐字段对照、空流/尾页/恰好整页/上限截断 `has_more`、60 事件×页长 2×多批次真实调用/扫描行数/耗时观测、有效重复、跨范围隔离、部分应用后重开按已提交页游标续传、回包丢失/重放、旧游标/水位清理/代次切换、批外损坏整批拒绝无部分结果/成功游标、参数/中途异常/中断、双连接并发交接与清理 |
| `test_batch_page_drill.py` | 15 个 D30 专项测试（批量与逐页基线字段相等/空流/尾页/整页/截断、参数与上下文严格类型范围及调用方事务保护、60 事件真实审计调用/扫描行数/耗时观测与接收端底表、批外损坏整批拒绝无部分载荷、每批重审新提交/批间损坏/无缓存、旧游标/跨范围/水位清理/代次切换、部分应用重开续传、回包丢失提交/重放/续传、有效重复与历史、读钩子错误/中断回滚无泄漏、双连接并发交接有界、跨范围源与接收端隔离、清理快照/代次切换接收端应用、页构造中途异常无部分结果、严格报告/CLI 脱敏/sentinel 清理） |
| `progress_reconciliation_drill.py` | D31 接收库整体回退检测与同步进度对账演练：在现有合成源端库独立表 `receiver_progress_acks` 按范围保存固定摘要/必要元数据与覆盖全部语义字段/scope 的 `ack_digest` 记录完整性校验（不存原始事件或游标），D31 受控入口先验证确认记录自身完整性再读源/接收端工作区与范围绑定并重读 D29 审计通过的已提交接收状态，与既有确认比较识别整体回退/状态矛盾/确认损坏，阻止继续写入和新快照覆盖；受控应用调用真实 D25 `apply_page`/`apply_snapshot`（写事务内 `pre_apply_guard` 再次对账），提交后以独立源端写事务重读/比较并单调保存确认；应用失败时结合真实 `after_commit` 钩子到达证据与只读重读准确区分 `rolled_back`/`committed_unconfirmed`/`indeterminate` 并透传 `snapshot_required`，不沿用失真旧进度、不自动补写确认、不允许盲重投；覆盖同位置重放与等价快照不误判、初始/未上报盲区标注、迟到旧确认不倒退、无确认/未上报/两库协同回退边界、D30 分批部分应用/重开/跨范围隔离/未知结果/故障中断/调用方事务/清理水位与代次切换、外部还原续传，严格脱敏 JSON 报告/CLI |
| `test_progress_reconciliation_drill.py` | 15 个 D31 专项测试（初始/确认/真实确认行、推进/同位置重放/等价快照语义摘要、整体回退 D29 自检通过但 D31 拒绝并阻止写入/上报/新快照覆盖、清理水位快照推进与回退阻止、确认单字段损坏/重复/领先时损坏/实例与水位更新时损坏/有完整有效记录证据的同位置语义冲突不静默覆盖、源/工作区/上下文绑定与过期页/快照边界、正常代次与清理快照切换、D30 分批预取尾部不确认/重开续传、进度 after_compare/before_commit 故障对账确认、进度提交后回包丢失、页面与快照接收提交后回包丢失分别准确断言 `committed_unconfirmed`/`rolled_back`/`indeterminate`、`snapshot_required` 透传与重开对账无重复、进度中断与调用方事务保护无锁残留、离线 D25 未知进度/迟到旧确认不倒退、跨范围隔离、确认表固定元数据与 `ack_digest` 独立核对/事务行恢复夹具、严格报告/CLI 脱敏/sentinel 清理） |
| `README.md` | 本文档 |
| `.gitignore` | 忽略 `.runtime/` 与 `__pycache__/` 等生成物 |

## 一条命令执行

在仓库工作树根目录执行（旧单模块命令保持兼容）：

```bash
python3 -B spikes/data-integrity/data_integrity.py accept
python3 -B spikes/data-integrity/data_integrity.py list
python3 -B spikes/data-integrity/data_integrity.py test d10
python3 -B spikes/data-integrity/data_integrity.py drill d01
python3 -B spikes/data-integrity/data_integrity.py test d12 d13
python3 -B spikes/data-integrity/data_integrity.py drill d12 d13
python3 -B spikes/data-integrity/data_integrity.py test d14 d15
python3 -B spikes/data-integrity/data_integrity.py drill d14 d15
python3 -B spikes/data-integrity/data_integrity.py test d16 d17
python3 -B spikes/data-integrity/data_integrity.py drill d16 d17
python3 -B spikes/data-integrity/data_integrity.py test d18 d19
python3 -B spikes/data-integrity/data_integrity.py drill d18 d19
python3 -B spikes/data-integrity/data_integrity.py test d20 d21
python3 -B spikes/data-integrity/data_integrity.py drill d20 d21
python3 -B spikes/data-integrity/data_integrity.py test d22 d23
python3 -B spikes/data-integrity/data_integrity.py drill d22 d23
python3 -B spikes/data-integrity/data_integrity.py test d24
python3 -B spikes/data-integrity/data_integrity.py drill d24
python3 -B spikes/data-integrity/data_integrity.py test d25
python3 -B spikes/data-integrity/data_integrity.py drill d25
python3 -B spikes/data-integrity/data_integrity.py test d26
python3 -B spikes/data-integrity/data_integrity.py drill d26
python3 -B spikes/data-integrity/data_integrity.py test d27
python3 -B spikes/data-integrity/data_integrity.py drill d27
python3 -B spikes/data-integrity/data_integrity.py test d28
python3 -B spikes/data-integrity/data_integrity.py drill d28
python3 -B spikes/data-integrity/data_integrity.py test d29
python3 -B spikes/data-integrity/data_integrity.py drill d29
python3 -B spikes/data-integrity/data_integrity.py test d30
python3 -B spikes/data-integrity/data_integrity.py drill d30
python3 -B spikes/data-integrity/data_integrity.py test d31
python3 -B spikes/data-integrity/data_integrity.py drill d31
python3 -B spikes/data-integrity/data_integrity.py benchmark
python3 -B spikes/data-integrity/integrity_drill.py drill
python3 -B spikes/data-integrity/integrity_drill.py test
python3 -B spikes/data-integrity/migration_drill.py drill
python3 -B spikes/data-integrity/migration_drill.py test
python3 -B spikes/data-integrity/lifecycle_drill.py drill
python3 -B spikes/data-integrity/lifecycle_drill.py test
python3 -B spikes/data-integrity/recovery_drill.py drill
python3 -B spikes/data-integrity/recovery_drill.py test
python3 -B spikes/data-integrity/maintenance_drill.py drill
python3 -B spikes/data-integrity/maintenance_drill.py test
python3 -B spikes/data-integrity/maintenance_drill.py benchmark
python3 -B spikes/data-integrity/stress_drill.py drill
python3 -B spikes/data-integrity/stress_drill.py test
python3 -B spikes/data-integrity/compat_drill.py drill
python3 -B spikes/data-integrity/compat_drill.py test
python3 -B spikes/data-integrity/contract_drill.py drill
python3 -B spikes/data-integrity/contract_drill.py test
python3 -B spikes/data-integrity/health_drill.py drill
python3 -B spikes/data-integrity/health_drill.py test
python3 -B spikes/data-integrity/wal_snapshot_drill.py drill
python3 -B spikes/data-integrity/wal_snapshot_drill.py test
python3 -B spikes/data-integrity/logical_consistency_drill.py drill
python3 -B spikes/data-integrity/logical_consistency_drill.py test
python3 -B spikes/data-integrity/fts_diagnostic_drill.py drill
python3 -B spikes/data-integrity/fts_diagnostic_drill.py test
python3 -B spikes/data-integrity/wal_crash_drill.py drill
python3 -B spikes/data-integrity/wal_crash_drill.py test
python3 -B spikes/data-integrity/idempotent_write_drill.py drill
python3 -B spikes/data-integrity/idempotent_write_drill.py test
python3 -B spikes/data-integrity/outbox_inbox_drill.py drill
python3 -B spikes/data-integrity/outbox_inbox_drill.py test
python3 -B spikes/data-integrity/crash_idempotency_drill.py drill
python3 -B spikes/data-integrity/crash_idempotency_drill.py test
python3 -B spikes/data-integrity/pagination_recovery_drill.py drill
python3 -B spikes/data-integrity/pagination_recovery_drill.py test
python3 -B spikes/data-integrity/sync_consistency_drill.py drill
python3 -B spikes/data-integrity/sync_consistency_drill.py test
python3 -B spikes/data-integrity/snapshot_audit_drill.py drill
python3 -B spikes/data-integrity/snapshot_audit_drill.py test
python3 -B spikes/data-integrity/page_audit_drill.py drill
python3 -B spikes/data-integrity/page_audit_drill.py test
python3 -B spikes/data-integrity/receiver_audit_drill.py drill
python3 -B spikes/data-integrity/receiver_audit_drill.py test
python3 -B spikes/data-integrity/batch_page_drill.py drill
python3 -B spikes/data-integrity/batch_page_drill.py test
python3 -B spikes/data-integrity/progress_reconciliation_drill.py drill
python3 -B spikes/data-integrity/progress_reconciliation_drill.py test
# 正式 1800 秒长测（单独运行，不在 accept 内，固定时长，无时长/路径参数）：
python3 -B spikes/data-integrity/stress_drill.py soak
```

也可直接运行测试文件（同样建议加 `-B`）：

```bash
python3 -B spikes/data-integrity/test_integrity_drill.py
```

`-B`（或环境变量 `PYTHONDONTWRITEBYTECODE=1`）用于禁止生成 `__pycache__`。两条命令都可重复执行，运行结束会清理本次工作区；若 `.runtime/` 已空也会一并删除。

需要按 Python 版本复验并开启警告即错误时，使用：

```bash
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/integrity_drill.py test
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/integrity_drill.py drill
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/migration_drill.py test
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/migration_drill.py drill
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/lifecycle_drill.py test
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/lifecycle_drill.py drill
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/recovery_drill.py test
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/recovery_drill.py drill
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/maintenance_drill.py test
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/maintenance_drill.py drill
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/maintenance_drill.py benchmark
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/stress_drill.py test
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/stress_drill.py drill
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/compat_drill.py test
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/compat_drill.py drill
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/contract_drill.py test
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/contract_drill.py drill
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/health_drill.py test
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/health_drill.py drill
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/idempotent_write_drill.py test
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/idempotent_write_drill.py drill
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/outbox_inbox_drill.py test
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/outbox_inbox_drill.py drill
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/crash_idempotency_drill.py test
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/crash_idempotency_drill.py drill
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/pagination_recovery_drill.py test
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/pagination_recovery_drill.py drill
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/sync_consistency_drill.py test
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/sync_consistency_drill.py drill
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/snapshot_audit_drill.py test
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/snapshot_audit_drill.py drill
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/page_audit_drill.py test
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/page_audit_drill.py drill
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/receiver_audit_drill.py test
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/receiver_audit_drill.py drill
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/batch_page_drill.py test
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/batch_page_drill.py drill
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/progress_reconciliation_drill.py test
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/progress_reconciliation_drill.py drill
PYTHONDONTWRITEBYTECODE=1 python3 -B -W error spikes/data-integrity/integrity_drill.py test
PYTHONDONTWRITEBYTECODE=1 python3 -B -W error spikes/data-integrity/integrity_drill.py drill
PYTHONDONTWRITEBYTECODE=1 python3 -B -W error spikes/data-integrity/migration_drill.py test
PYTHONDONTWRITEBYTECODE=1 python3 -B -W error spikes/data-integrity/migration_drill.py drill
PYTHONDONTWRITEBYTECODE=1 python3 -B -W error spikes/data-integrity/lifecycle_drill.py test
PYTHONDONTWRITEBYTECODE=1 python3 -B -W error spikes/data-integrity/lifecycle_drill.py drill
PYTHONDONTWRITEBYTECODE=1 python3 -B -W error spikes/data-integrity/recovery_drill.py test
PYTHONDONTWRITEBYTECODE=1 python3 -B -W error spikes/data-integrity/recovery_drill.py drill
PYTHONDONTWRITEBYTECODE=1 python3 -B -W error spikes/data-integrity/maintenance_drill.py test
PYTHONDONTWRITEBYTECODE=1 python3 -B -W error spikes/data-integrity/maintenance_drill.py drill
PYTHONDONTWRITEBYTECODE=1 python3 -B -W error spikes/data-integrity/maintenance_drill.py benchmark
PYTHONDONTWRITEBYTECODE=1 python3 -B -W error spikes/data-integrity/stress_drill.py test
PYTHONDONTWRITEBYTECODE=1 python3 -B -W error spikes/data-integrity/stress_drill.py drill
PYTHONDONTWRITEBYTECODE=1 python3 -B -W error spikes/data-integrity/compat_drill.py test
PYTHONDONTWRITEBYTECODE=1 python3 -B -W error spikes/data-integrity/compat_drill.py drill
PYTHONDONTWRITEBYTECODE=1 python3 -B -W error spikes/data-integrity/contract_drill.py test
PYTHONDONTWRITEBYTECODE=1 python3 -B -W error spikes/data-integrity/contract_drill.py drill
PYTHONDONTWRITEBYTECODE=1 python3 -B -W error spikes/data-integrity/health_drill.py test
PYTHONDONTWRITEBYTECODE=1 python3 -B -W error spikes/data-integrity/health_drill.py drill
```

退出码：

- `drill` 全部场景符合预期返回 `0`；任一验收不变量失败返回 `1`，并输出 `status: "failed"` 的 JSON 报告。
- `test` 所有测试通过返回 `0`；有失败或错误返回 `1`。

`drill` 输出 JSON 报告，包含以下场景：

| 场景 | 验收内容 |
| --- | --- |
| `normal` | 普通合成库检查通过；备份校验通过；恢复到独立新位置并复核行数、nonce、摘要；原库与备份字节保持不变 |
| `wal` | WAL 中已提交但未 checkpoint 的 1001/1002 行进入备份；未提交的 9999 行不进入备份/恢复结果；WAL 源文件在备份恢复期间字节不变 |
| `corrupt` | 保持长度的页损坏被 `integrity_check` 检出；备份被拒绝；不发布任何备份；损坏源不被工具改动 |
| `truncated` | 截断库被检出；备份被拒绝；不发布任何备份；截断源不被工具改动 |
| `foreign_key` | `integrity_check` 为 `ok` 时，`foreign_key_check` 检出孤儿行；备份被拒绝；不发布结果 |
| `interrupted` | 注入备份中断和恢复中断后，不发布目标、不留暂存项、原库与已有备份不变，之后恢复可成功 |
| `overwrite_refusal` | 拒绝覆盖原库、已有目标、符号链接、硬链接、遗留 sidecar、恢复目录外路径、符号链接父目录和已有备份；原库/已有文件不变 |
| `concurrent_backup` | 两个独立子进程竞争同名备份：胜者在场时另一方因 `WorkspaceBusyError` 被拒绝，`cleanup_staging()` 同样被拒绝且活跃暂存保留；胜者发布后同名校验仍拒绝覆盖 |
| `concurrent_restore` | 两个独立子进程竞争同一恢复目标：仅一个成功发布，另一方被 `WorkspaceBusyError` 拒绝；目标已存在后的再次恢复被拒绝，活跃暂存不被清理 |
| `sqlite_busy` | 另一连接持有 `BEGIN EXCLUSIVE` 时，在线备份在限定时间内以 `SqliteBusyError` 失败，不发布、不残留、源库与已有备份不变；释放锁后重试成功 |
| `post_publish_interrupt` | 子进程在备份发布后与恢复 `os.link` 成功到删除临时硬链接之间执行 `os._exit`；重新打开工作区后清理可识别残留、重复清理无害，目标内容/摘要/链接数、源与已有备份均正确 |

函数层失败语义：

- 一致性失败：`check_database()` 返回 `CheckResult(ok=False, ...)`，不误报成功；若数据库来源/路径安全校验不通过则抛出 `SafetyError`。
- 备份/恢复/来源/覆盖失败：分别抛出 `VerificationError`、`SafetyError`、`WorkspaceBusyError`、`SqliteBusyError` 或 `DrillInterrupted`（均继承自 `DrillError`）；失败调用不会发布可用结果。
- 备份校验：`verify_backup()` 返回 `BackupVerification(ok=False, errors=[...])`，不误报成功。

## D01 实现要点

### 1. 一致性与 WAL

- 以 SQLite URI `mode=ro` 只读打开数据库，执行：
  - `PRAGMA integrity_check`，仅当结果恰为单行 `ok` 时通过；
  - `PRAGMA foreign_key_check`，仅当结果为空时通过；
  - 任一 `sqlite3.Error`、多行错误结果或外键违例都判定失败。
- 只读打开不会写入源数据库；测试对比源库（及 WAL 场景下的 `source.sqlite3-wal`）前后 SHA-256。
- WAL 场景由 `WalWriteSession` 构造：
  - 设置 `journal_mode=WAL`、`wal_autocheckpoint=0`，提交基础数据和 1001/1002 两行后保持连接打开，使已提交内容留在未 checkpoint 的 WAL 中；
  - 第二个连接执行 `BEGIN IMMEDIATE` 写入 9999 行但不提交，并保持事务打开。
- 备份使用 SQLite 在线备份接口（Python `sqlite3.Connection.backup`，逐页复制 `pages=1`）从只读快照复制：已提交 WAL 内容进入目标，未提交事务被排除，不依赖直接拷贝主库文件。
- 目标备份在暂存区用 `PRAGMA journal_mode=DELETE` 归一化为自包含单文件，避免备份文件依赖 `-wal`/`-shm`；校验时拒绝备份目录中的额外 sidecar 文件。

### 2. 可验证备份与发布边界

1. 预检源库（一致性 + 外键 + 合成来源）；失败直接拒绝，不创建暂存结果。
2. 在工作区 `backups/.staging-backup-<随机>/` 中通过在线备份 API 写入 `backup.sqlite3`，归一化日志模式为 `DELETE`。
3. 对暂存库重新以只读方式执行 `integrity_check`、`foreign_key_check`、合成来源/数据摘要计算，并计算文件大小与 SHA-256。
4. 写入 `backup.json`，对文件和目录执行 `fsync`；再对整个暂存目录执行完整备份校验（固定只允许 `backup.sqlite3` 与 `backup.json` 两项、校验元数据、大小、SHA-256、一致性、外键、合成摘要、页信息）。
5. 确认最终 `backups/<name>/` 不存在后，用同文件系统 `os.rename` 原子发布，并对父目录 `fsync`；发布后再校验一次，失败则只清理刚发布的目录并报错。
6. 已存在的备份目标（目录、文件、符号链接）一律拒绝覆盖。

`backup.json` 的必要元信息（示例）：

```json
{
  "format": "u-aetheria-sqlite-drill-backup",
  "format_version": 1,
  "synthetic_only": true,
  "created_at": "2025-01-01T00:00:00Z",
  "workspace_id": "<32位十六进制工作区ID>",
  "nonce": "<32位十六进制合成nonce>",
  "database_file": "backup.sqlite3",
  "database_size_bytes": 12288,
  "digest_algorithm": "sha256",
  "sha256": "<backup.sqlite3 的 SHA-256>",
  "page_size": 1024,
  "page_count": 12,
  "sqlite_user_version": 1,
  "integrity_check": "ok",
  "foreign_key_check": "ok",
  "synthetic_summary": {
    "format": "u-aetheria-sqlite-drill-synthetic-v1",
    "nonce": "<同 nonce>",
    "row_counts": {"drill_meta": 3, "parents": 3, "children": 40},
    "dataset_sha256": "<规范排序后的合成数据摘要>",
    "sqlite_user_version": 1
  },
  "source": {
    "synthetic": true,
    "journal_mode": "delete",
    "backup_api": "sqlite3.Connection.backup (SQLite Online Backup API)"
  }
}
```

独立校验摘要：对备份目录中的 `backup.sqlite3` 计算 SHA-256，与 `backup.json` 的 `sha256`、`database_size_bytes` 对比；任何文件字节改动、截断、附加 WAL 文件、元数据摘要或合成摘要字段不一致、SQLite 一致性/外键失败都会使 `verify_backup()` 返回失败，`restore_backup()` 随之拒绝恢复。干净备份重复校验保持成功，避免误报。

### 3. 隔离恢复

1. 先完整校验来源备份，失败立即拒绝。
2. 将备份逐字节复制到 `restore/.staging-restore-<随机>.partial`（独占创建、边复制边计算 SHA-256、`fsync`）。
3. 对暂存副本只读复核：文件大小/摘要、`integrity_check`、`foreign_key_check`、合成来源、合成数据摘要、页信息与元数据一致。
4. 再次校验目标安全条件，用 `os.link(staging, target)` 将已校验文件以**不覆盖**方式原子发布到目标文件名，然后删除暂存链接并对目录 `fsync`；`os.link` 在目标已存在时失败，不会覆盖。
5. 发布后通过公共只读检查入口再次执行一致性与外键检查、合成数据摘要和整文件摘要/大小校验，并确认无 `-wal`/`-shm`/`-journal` sidecar；若发布后复核异常，只删除本次刚发布的目标并报错。

默认恢复目标为 `restore/restored-<12位随机十六进制>.sqlite3`；重复恢复会得到彼此独立的新文件（不同 inode、无共享硬链接）。

恢复安全拒绝规则（抛出 `SafetyError`）：

- 目标为源库路径，或经 `..`、符号链接真实路径、`samefile` 判定为源库别名；
- 目标已存在（普通文件、目录、硬链接、有效/悬空符号链接）；
- 目标对应 `-wal`、`-shm` 或 `-journal` sidecar 残留存在（即使目标本身不存在）；
- 目标父目录不是工作区 `restore/`（包括工作区外路径、符号链接父目录、嵌套目录）；
- 目标文件名不是简单的 `*.sqlite3` 名称；
- 任何已有备份目标被再次写入。

### 4. 中断边界与清理策略

**备份边界**：最终目录 `backups/<name>/` 只在暂存目录完整校验并 `fsync` 后，通过一次 `os.rename` 出现。

- 发布前中断/异常/硬杀：最终目录不存在，源库与已有备份不变；隐藏暂存目录 `.staging-backup-*` 不视为可用备份。
- 进程内异常：`finally` 立即删除本次暂存目录。
- 硬杀（如 `os._exit`/SIGKILL）：可能残留 `.staging-backup-*`；后续调用 `Workspace.cleanup_staging()` 或工作区清理会删除它，之后可正常重试备份。不会误把残留当作备份。
- 发布后、`os.rename` 与目录 `fsync` 之后：备份已是完整校验结果；真实子进程在 `_after_publish_hook` 用 `os._exit(91)` 中断后，重新打开工作区仍能通过 `verify_backup()`，重复 `cleanup_staging()` 不删除任何已发布文件，同名校验继续拒绝覆盖。

**恢复边界**：目标文件只在暂存副本完整校验后，通过 `os.link` 一次出现。

- 发布前中断/异常/硬杀：目标文件不存在，源库、备份和已有恢复目标不变；最多残留隐藏 `.staging-restore-*.partial` 文件（非可用数据库）。
- 进程内异常：`finally` 删除本次暂存文件。
- 硬杀：可能残留 `.staging-restore-*.partial`，由 `cleanup_staging()`/工作区清理删除，之后可重试恢复。
- 发布后、删除暂存链接前硬杀：真实子进程在 `_after_publish_hook` 用 `os._exit(92)` 中断后，目标已是完整校验文件，并暂时多一个指向同一 inode 的隐藏暂存硬链接（两者 `nlink=2`、`samefile` 为真、摘要一致）。重新打开工作区调用 `cleanup_staging()` 只删除该暂存链接，目标恢复 `nlink=1` 且内容/摘要不变；重复清理返回空列表，不再触碰目标。该边界不扩大清理范围，只按前缀处理当前工作区 `restore/` 下的暂存项。

**清理**：正常 `Workspace.cleanup()` 先清理暂存，再删除整个合成工作区，并在 `.runtime/` 为空时删除该目录。`cleanup_staging()` 只扫描当前工作区的 `backups/` 与 `restore/` 两项前缀（`.staging-backup-*`、`.staging-restore-*`），不扫描其他工作区，也不删除已发布目标、已有备份或 `.lock` 文件。若进程被强杀留下 `.runtime/ws-*`，其中只会有本工具生成的合成数据；确认没有演练进程运行后，可安全执行 `rm -rf spikes/data-integrity/.runtime`。演练代码不会把临时目录指向其他位置。

### 5. 并发锁与 SQLite 忙锁有界退出

- **工作区互斥**：`backup_database()`、`restore_backup()`、`Workspace.cleanup_staging()` 与 `Workspace.cleanup()` 在操作开始时对当前工作区根目录 `.lock` 执行 `fcntl.flock(fd, LOCK_EX | LOCK_NB)`。冲突不等待、不轮询，立即抛出 `WorkspaceBusyError`；锁文件为普通文件、拒绝符号链接/硬链接别名。
- **失败与异常退出**：锁覆盖“检查目标是否已存在 → 写入暂存 → 校验 → 原子发布”的全过程。持锁进程正常退出、抛出异常、被 `os._exit` 或强杀后，内核自动释放 `flock`，残留 `.lock` 文件不妨碍重试；但不会自动扫除其他工作区或未释放的锁。
- **同名校验**：胜者持锁期间另一方在锁处被拒绝；胜者完成并释放锁后，同名备份/同目标恢复在锁内重新校验现有目标并抛出 `SafetyError`，不会覆盖或替换。仅一个进程进入暂存和发布路径，竞争失败者不会创建、清理或改写任何暂存/已发布数据。
- **SQLite 忙锁**：只读连接默认 `timeout=0.25s`；在线备份使用 `pages=1`、`sleep=0.01s`，并在进度回调中检查 0.5s 截止时间。若 SQLite 持续返回 `SQLITE_BUSY`/`SQLITE_LOCKED`（例如另一连接持有 `BEGIN EXCLUSIVE`），达到截止时间即抛出 `SqliteBusyError`，清理本次暂存且不发布；不会进入无限重试或忙等循环。释放 SQLite 锁后同名重试成功。
- **有界收尾**：测试/演练子进程通过 stdin/stdout 管道和 `select` 做确定性闸门同步，子进程自身带 10s 闸门超时，父进程读取/等待带超时，异常路径 `terminate` 后超时升级 `kill` 并 `wait` 回收；不使用随机 `sleep` 碰运气，不留孤儿进程。

## D02 隔离迁移演练

D02 只覆盖 **SQL 迁移层**：读取仓库 `aetheria_m0/migrations/001..025.sql`，把实际编号 SQL 执行到工具新建的临时合成库；不运行 `Store`、`Host`、`Core` 或业务初始化，不修改仓库 SQL、应用 schema、记忆策略或任何真实数据。

### 1. 迁移清单与固定版本

- `migration_manifest.json` 固定目标版本 25、支持升级起点 `[23, 24]`、幂等版本 25，以及 `001.sql..025.sql` 的编号/文件名/SHA-256。
- `load_migration_catalog()` 要求 25 个编号严格连续、文件名匹配、没有缺失/多余 `.sql`、文件非符号链接、内容 UTF-8 且实际 SHA-256 与清单完全一致；任何缺号、多号、改写或清单字段异常都抛出 `ManifestError` 并在产生备份/目标前拒绝。
- 参考结构由 `_reference_info()` 在同一进程内存库中从 0 顺序执行实际 SQL 到 v23/v24/v25 得到；以 `sqlite_schema` 规范化 SHA-256 作为结构指纹，不复用待测结果反推期望。v23/v24 源库和 v25 目标都分别与对应全新参考结构比对，错版或多余/缺失对象会抛出 `IncompatibleSchemaError`。

### 2. 非空合成样例与校验

`create_legacy_fixture()` 先执行实际 SQL 到指定起点，再用直接 SQL 写入非空合成样例并写入 `fixture.json`（仅合成工作区内部）：

- 历史对话：`conversation_history` 4 行、2 个 operation/turn，1 个带 `withdrawn_at` 的撤回轮次，`experience_sources` 关联到 history/turn/actor/conversation；
- 记忆与删除墓碑：`memory_items` 2 行（活跃/已遗忘）、`memory_versions` 3 版（含历史版本与当前活跃版本）、`memory_reviews` 3 行、`memory_tombstones` seq 1 指向 `mem-forgotten`、`memory_suppressed_sources` 引用 `ev-2`、`memory_invalidations` 保留 superseded/forgotten 水位；
- 权限撤销与版本水位：`characters.permission_version=2`、`conversations.version=3`、`proactive_settings.version=5`、`perception_grants` 的 `perm-frontmost-revoked` 为 `revoked/version=3`、`memory_evidence` 保留 perm 1/2、`sqlite_sequence` 记录 `memory_reviews=3`、`memory_tombstones=1`、`memory_invalidations=2`；`proactive_followups` 保留历史行；
- 新列/新表：v23 经 024 后 `proactive_settings.adaptive_pacing` 必须为默认值 `0`；v24 原有值 `1` 必须保留；025 的 `local_auto_followup_plans/items` 必须存在且为空。

旧行校验采用两层：`validate_fixture_explicit()` 对上述历史内容、关系、墓碑、撤权/版本和 `sqlite_sequence` 做显式断言；`legacy_snapshot_sha256()` 按**源版本参考结构**截取旧表和旧列（忽略目标新增列/新表），对所有行做规范编码排序摘要。目标/备份/恢复旧库必须同时通过结构指纹、`integrity_check`、`foreign_key_check`、显式样例与旧快照摘要检查。测试另行逐表逐旧列比较源与目标行，并显式断言字面历史值，避免用待测结果反推期待值。

### 3. 迁移流程与发布边界

1. `check_preconditions()`：检查工作区/来源安全、空间（按源大小预留 6 份副本 + 1 MiB 余量，可用空间不足抛 `DiskSpaceError`）、版本（未来版本 >25 或不在 23/24/25 抛 `UnsupportedVersionError`）、声明版本与 fixture/实际结构一致、只读 `integrity_check`/`foreign_key_check`、显式样例与旧快照摘要。
2. `create_verified_backup()`：仅对通过预检的合成旧库用 SQLite 在线备份 API 写入暂存目录，归一化 `DELETE` 日志模式，校验版本/结构/样例/旧快照/`integrity_check`/`foreign_key_check`；写入 `backup.json`（含 `sha256`、大小、`sqlite_user_version`、结构指纹、旧快照、fixture 摘要、迁移清单摘要、水位）并对文件/目录 `fsync`，再校验并 `os.rename` 原子发布到 `backups/<name>/`。已有备份目标拒绝覆盖；失败不发布。
3. `run_isolated_migration()`：先核对源预检结果，并在创建隔离副本前验证备份（缺失/篡改/摘要不符/版本不符直接拒绝，不产生目标或工作副本）；随后把已验证备份复制到 `work/.staging-migration-*`，**只在此副本**执行迁移。
4. 按步事务（`_apply_single_step` / `apply_migration_chain`）：每一步 `BEGIN IMMEDIATE` 执行对应编号 SQL，在事务内执行 `PRAGMA foreign_key_check`、`PRAGMA integrity_check`、写入 `PRAGMA user_version=<step>`，再提交；某步 SQL/检查失败时回滚该步事务并抛 `MigrationExecutionError`，不会留下该步的 DDL/数据/版本推进。测试用带破坏语句的 step 025 直接证明 `user_version` 停在 24、探针表不存在且结构仍等于 v24。
5. 全部步骤结束后验证最终库：`user_version=25`、结构指纹等于全新 25 参考、`integrity_check`/`foreign_key_check` 通过、显式样例与旧快照摘要保持、新列默认值/旧值正确、025 新表为空。验证通过前不发布任何目标；确认源/备份快照未变后，用 `os.link` 不覆盖发布到 `targets/<name>.sqlite3`，`fsync` 后删除暂存工作副本并再次只读复核目标；若发布后复核失败只删除本次刚发布目标。
6. `restore_from_backup()`：重新校验备份，原始复制到 `restores/.staging-restore-*.partial`，验证大小/摘要/版本/结构/fixture/旧快照后，以 `os.link` 不覆盖发布到独立 `restores/<name>.sqlite3`，并再次校验摘要与内容。源库、备份与已发布目标始终保留且不被改写。

### 4. 失败、确定性中断与拒绝路径

- **SQL 失败回滚**：`sql_failure_rollback_recover` 场景/测试在 v24 副本的 step 025 注入失败 SQL，断言 step 025 回滚、无目标发布、无暂存残留、源和备份不变；从已验证备份独立恢复 v24 旧版成功，再用正常 SQL 重试 v25 成功。
- **确定性中断**：`deterministic_interruption_recover` 场景/测试用真实子进程在 step 025 的 `before_commit` 阶段执行 `os._exit(93)`；目标未发布，`work/.staging-migration-*` 可识别残留；重新打开工作区只清理本工作区暂存（重复清理返回空列表），源/备份不变；从备份独立恢复 v24 后重试迁移成功。子进程由父进程带超时运行，超时由 `subprocess.run` 杀死并回收。
- **拒绝场景**：未来版本 26、过旧/不支持版本 22、v24 结构冒称 25、v25 结构含多余不兼容对象、缺失/篡改备份、损坏源/隔离副本、数据内容或权限/墓碑/版本水位回退、已有备份/目标/恢复目标或 sidecar 残留均拒绝且不覆盖。数据/水位回退由 `after_migration_hook` 在发布前篡改隔离副本，验证阶段拦截并清理，不产生目标。
- **清理边界**：`Workspace.cleanup_staging()` 只扫描当前工作区的 `work/`、`backups/`、`targets/`、`restores/` 下 `.staging-*` 前缀项，不扫描其他工作区，不删除已发布目标、已有备份或 `fixture.json`；重复调用幂等。失败/中断后的临时工作副本只位于当前工作区；`Workspace.cleanup()` 正常清空工作区并在 `.runtime/` 为空时删除该目录。
- `migration_drill.py drill` 输出 JSON 报告，场景：`v23_to_25`、`v24_to_25`、`v25_idempotent`、`sql_failure_rollback_recover`、`deterministic_interruption_recover`、`rejections`；顶层含 `status`、`synthetic_only: true`、`sql_layer_only: true`，场景包含应用步骤编号和 SQL SHA-256 清单摘要/步骤哈希。`migration_drill.py test` 运行 14 个 D02 专项测试。

### D02 限制与未验项

- 仅覆盖 SQL 迁移层；不运行 `Store`/`Host`/`Core`/业务初始化，不验证业务服务、IPC、Host/Core 行为或应用整体兼容性。
- 只支持 v23→25、v24→25 升级与 v25 幂等重跑；不覆盖 v1..v22 的迁移链，也不实现生产发布激活、原地升级、迁移编排/回滚服务或灰度。
- 合成 fixture 固定且非空，只覆盖 024/025 新增列/新表与旧数据保留路径；不对未来迁移做通用数据回填/性能/长时间压力验证。
- 顺序执行、单工作区无并发锁（D02 未引入并发迁移调度）；不包含断电、内核崩溃、磁盘满中途写入或网络文件系统语义验证。
- 依赖 POSIX `os.link`/`os.rename`/目录 `fsync`；未在 Windows、网络文件系统或分布式环境验证。

### D02 验收标准

1. 执行 `python3 -B spikes/data-integrity/migration_drill.py drill` 退出码 `0`，`status="ok"`、`sql_layer_only=true`，6 个场景全部 `passed=true`。
2. 执行 `python3 -B spikes/data-integrity/migration_drill.py test` 退出码 `0`，14 个测试全部通过（`python3.12` 与默认 `python3` 均以 `-B -W error` 重复验证）。
3. v23→25 与 v24→25：旧行、关系、历史内容、墓碑、撤权/版本水位和旧快照摘要保持；v23 新列 `adaptive_pacing=0` 默认、v24 原值 `1` 保留；目标结构指纹等于全新 25 参考；`integrity_check=ok`、`foreign_key_check` 为空；源/备份字节不变；旧版可从备份独立恢复。
4. v25 重跑不执行迁移 SQL、摘要/结构保持不变；同名目标/备份/恢复目标拒绝覆盖。
5. manifest 缺号、多号、哈希漂移、未来版本、错版/不兼容结构、缺失/损坏/篡改备份、数据或水位回退、空间不足均拒绝且不发布。
6. SQL 失败步骤回滚且可恢复旧版并重试；子进程确定性中断不发布目标，可识别暂存只在本工作区清理且重复清理幂等，源/备份不变。
7. 原 D01 命令、18 个测试、11 个演练场景与来源安全边界保持不变；运行后无 `.runtime/`、`.runtime/mig-*`、`__pycache__` 或孤儿进程残留。

## D03/D04 合成导出导入与副本空间回收

### 共用合成模型与仅测试格式声明

D03/D04 共用 `lifecycle_drill.py` 中的纯临时合成库、工作区、摘要/fsync/SQLite 只读辅助（复用 `migration_drill` 的低层工具）和同一份合成数据：`owners`、`characters`、`contacts`、`memories`、`tombstones`，以及明确不导出的 `sensitive_credentials`、`permission_grants` 和可丢弃填充 `disposable_fill`（450 行、约 700 字节/行，仅用于 D04 制造空闲页）。不引用应用 schema、不运行 Host/Core。

**重要：D03 包是 test-only 格式，不是正式 portable-export 格式。** `format_id` 固定为 `u-aetheria.test-only.d03-fixture-export`，`format_status` 固定为 `test-only-not-a-production-format`，`format_version=1`；`docs/specifications/portable-export.md` 仍是 Proposed，本实现不据此确定正式格式、字段、类别或兼容承诺。校验器显式拒绝 `uaetheria.portable-export` ID 与测试格式之外的版本。

合成样例包含可核对内容与排除哨兵：

- 允许导出：`owner-alpha`/`char-alpha` 作用域下的 owner、character、active contact `contact-1`、2 条 ordinary/active memory（`mem-1`、`mem-2`）、2 条最小 tombstone（`mem-deleted` 水位 1700000000900、`contact-deleted` 水位 1700000000800）；
- 必须排除：`sensitive_credentials` 凭据哨兵、`permission_grants` 授权状态哨兵、restricted memory 哨兵、status=deleted 的已删除内容哨兵、同 Owner 另一角色与其他 Owner 作用域哨兵、`disposable_fill` 填充。

### D03 导出、校验与隔离导入

固定测试包布局（仅 5 个类别/目录，禁止额外文件/目录）：

```text
manifest.json                      # 版本/作用域/类别/字段白名单/统计/大小/摘要/水位
owner/owner.json
characters/character.json
data/contacts.jsonl
data/memories.jsonl
tombstones/tombstones.jsonl        # 仅最小标识/时间，不含已删除内容
checksums/sha256sums.txt           # 5 个 payload 文件的 SHA-256 与大小校验
```

- **预览不泄露内容**：`preview_export()` 仅返回测试格式标识、作用域 ID、类别、计数、payload 大小、排除计数和墓碑水位，`contains_content=false`；测试断言 JSON 中不出现任何允许内容字符串，也不出现凭据/受限/已删除/跨作用域/授权哨兵。
- **字段/类别白名单**：`ALLOWED_FIELDS` 固定每类允许字段；manifest 的 `allowed_fields` 必须与之一致，记录/JSONL 行出现多余或缺失字段直接拒绝。包中固定 5 个 payload 文件；源库的凭据、授权、受限/已删除记忆、其他作用域与 `disposable_fill` 表不在类别中，导出后全包扫描确认无排除哨兵。
- **清单/摘要/水位**：`manifest.json` 含 `format_id/format_status/format_version/export_kind/export_id/created_at/owner_scope/character_ids/included_categories/excluded_categories/allowed_fields/counts/payload_size_bytes/files/payload_sha256/tombstone_watermark`。`files` 记录 5 个 payload 文件的大小和 SHA-256；`checksums/sha256sums.txt` 逐行对应；`payload_sha256` 是 checksums 文件的 SHA-256；`tombstone_watermark` 必须等于墓碑最大 `deleted_at`。
- **严格校验**：`validate_package()` 拒绝格式错版/非测试格式 ID、清单多余字段、缺件/多件、payload 篡改、checksum/size 摘要不符、符号链接文件/包目录、硬链接别名、工作区外/非 `exports/` 或 `packages/` 路径、记录多余字段、重复主键/墓碑、跨 owner/character 作用域、墓碑水位回退或不一致，以及活跃记录与被墓碑标识同一实体（删除内容复活）。JSON/JSONL 解析使用严格重复键检测（`_strict_json_loads`，拒绝任意层级重复键）；所有整数字段/计数/摘要大小/水位使用 `_is_int` 排除 `True/False` 冒充 `1/0`。
- **以本地可信源库删除状态为独立基准**：`validate_package()` 先通过 `_validate_source()` 验证当前工作区合成源库（来源/结构/完整性与水位），并读取同 `owner_scope`/`character_ids` 的当前墓碑映射作为基准。即使旧包自身清单、摘要、checksum 和 `tombstone_watermark` 完全自洽，也拒绝：包水位小于本地基准水位；漏掉任一本地当前墓碑；任一本地当前墓碑的 `deleted_at` 被回退（即使最大水位不变）；包内活跃 memory/contact 命中本地当前已删 ID（删除内容复活）。只拒绝，不把本地墓碑合并进导入库，不执行身份映射或正式保留策略决定。测试通过 `_simulate_source_deletion()` 仅更新合成源库与源水位，验证旧包回放被拒且源/旧包不变，再导出新包验证正常通过。
- **暂存事务导入**：`import_package()` 先完整校验包并保护包与源；把数据写入当前工作区 `imports/.staging-import-*.partial` 的新 SQLite 库，在单个 `BEGIN IMMEDIATE` 事务中按 FK 顺序插入 owner/character/contacts/memories/tombstones 和 `import_meta`，提交前执行 `foreign_key_check`/`integrity_check`；只读复核导入库 schema/摘要/字段/关系/计数/水位/无排除哨兵后才用 `os.link` 不覆盖发布到 `imports/<name>.sqlite3`，删除暂存并再次复核。导入库只含测试导入 schema（`import_meta`、`owners`、`characters`、`contacts`、`memories`、`tombstones`）和无排除内容；已有目标/sidecar 拒绝覆盖；重复导入到独立新目标产生相同摘要，不产生重复记录。
- **失败/中断**：`export_package()` 在暂存目录完整校验/摘要通过后 `os.rename` 原子发布，失败清理本次暂存，已有导出和源不变；`import_package()` 失败/中断不发布目标。子进程在导入发布前 `os._exit(95)` 的测试/演练验证目标不存在、仅当前工作区可识别 `.staging-import-*` 残留，由 `Workspace.cleanup_staging()` 清理且重复清理幂等，之后重试成功。
- **JSON 演练关键结论**：`d03_rejections` 输出 `self_consistent_old_package_rejected`、`same_max_tombstone_omission_rejected`、`duplicate_json_keys_rejected`、`boolean_integers_rejected`、`new_package_after_source_deletion_ok`、`new_package_after_same_max_tombstone_ok`、`old_package_unchanged`、`no_rejected_import_published` 等布尔结论，并在 `rejected_cases` 列出对应拒绝项。

### D04 副本空间回收

- **只处理副本与可丢弃填充**：`optimize_storage()` 只读取合成源，复制到当前工作区 `work/.staging-optimize-*` 副本；在副本上仅执行 `DELETE FROM disposable_fill` 制造空闲页（不触碰任何业务/核心表，不决定保留期）。源库字节和目录快照前后不变。
- **空间预检与拒绝覆盖**：预检可用空间（`2×源大小 + 1 MiB` 余量，可注入检查失败），不足抛 `StorageSpaceError` 且不产生暂存/目标；已有目标或 `-wal`/`-shm`/`-journal` sidecar 时拒绝且不改动。
- **VACUUM INTO 与验证**：删除填充行后确认 work 副本 `freelist_count>0`，使用 `VACUUM INTO ?` 写入新暂存副本；验证 `integrity_check=ok`、`foreign_key_check` 为空、schema/索引指纹与源完全一致、除 `disposable_fill` 外所有核心表记录/关系/墓碑/水位逐行一致、填充表已空、`freelist_count=0`，且文件字节数和 `page_count` 均小于回收前。验证通过后 `os.link` 不覆盖发布到 `optimized/<name>.sqlite3` 并再次只读复核；失败或发布前中断清理暂存、不发布半成品。
- **实测样例指标（仅本机当前合成样例，非生产承诺）**：`source_size_bytes=before_vacuum_size_bytes=450560`，`optimized_size_bytes=81920`，`reclaimed_bytes=368640`；`page_count` 110→20，`reclaimed_pages=90`，`freelist_count` 90→0；3 个索引、所有业务表/墓碑/关系与源一致。实际值以 `drill` JSON 输出为准。
- **拒绝/中断**：空间不足、暂存副本损坏（`after_vacuum_hook`）、源库损坏、已有目标、子进程在发布前 `os._exit(94)` 均拒绝/不发布；中断后仅当前工作区可识别 `work/.staging-optimize-*` 被精准清理且重复清理幂等，已有优化目标/其他结果/源不变，重试成功。

### D03/D04 限制与未验项

- 仅测试格式和临时合成数据模型；不是 `uaetheria.portable-export` 正式实现，不支持 ZIP/资源文件/加密/签名、正式格式版本迁移、用户选择类别/预览 UI、身份映射/同名角色冲突合并、设备同步包或 quarantine 导出；不访问真实包或真实库。
- D04 只用合成 `disposable_fill` 制造空洞并测量回收；不执行生产记录删除、不制定保留期、不自动运行 VACUUM/清理作业、不做 FTS/索引重建/归档压缩或大规模性能/并发测试；样例字节/页数指标不可外推为生产承诺。
- 无持久化签名防护：摘要/清单/校验只能发现相对包内容的错误与篡改；能同时重写 payload、manifest、checksums 并保持语义自洽的恶意包不在签名防护范围。未验证断电/内核崩溃、磁盘满中途写入、Windows/网络文件系统。

### D03/D04 验收标准

1. 执行 `python3 -B spikes/data-integrity/lifecycle_drill.py drill` 退出码 `0`，`status="ok"`、`test_only_format=true`，5 个场景全部 `passed=true`，并输出真实的 D04 前后字节/页/freelist 指标。
2. 执行 `python3 -B spikes/data-integrity/lifecycle_drill.py test` 退出码 `0`，16 个专项测试全部通过（`python3.12` 与默认 `python3` 均以 `-B -W error` 重复验证）。
3. 预览、导出包和导入库均不泄露任何排除哨兵；导出包字段/类别严格在白名单内，摘要与墓碑水位可独立复算；导入库关系、旧数据、墓碑水位正确且无凭据/授权/受限/已删除/其他作用域数据。
4. 错版/正式格式 ID、篡改、缺件/多件、符号链接/硬链接/越界、多余字段、重复、跨作用域、墓碑水位回退、已删除内容复活均拒绝且不发布；源和已有结果不变。完全自洽的旧包在源库新增同水位删除、推进水位或回退单个旧墓碑时间后均被本地基准拒绝；重复 JSON 键与布尔冒充整数均被严格拒绝；源更新后的新包仍可校验、导入。
5. D03 导出失败/导入中途中断不发布半成品、不污染源/已有包；清理幂等后可重试成功。
6. D04 实测 `optimized_size < before_vacuum_size`、`page_count` 下降、`freelist_count` 从正值降为 0，结构/索引/逻辑记录/关系/墓碑/完整性与外键一致、源不变；空间不足/损坏副本/已有目标/中断不发布且可清理重试。
7. 保留 D01/D02 的命令、测试（18/14）与演练（11/6）；运行后无 `.runtime/life-*`、`.runtime/mig-*`、`.runtime/ws-*`、`__pycache__` 或孤儿进程残留。

## D05/D06 删除/撤权传播、旧备份防复活与恢复故障演练

### 复用、范围与信任假设

- **共用链路**：`recovery_drill.py` 复用 `lifecycle_drill.Workspace`、`migration_drill` 的 SHA-256/fsync/只读 SQLite/路径守卫，以及 `lifecycle_drill` 的严格 JSON、工作区清理和测试辅助；不复制 D01–D04 的备份、迁移、包格式或空间回收实现。D05 和 D06 使用同一个 `recover_snapshot()` 链路，`drill` 与 `test_recovery_drill.py` 共用场景函数和同一合成模型。
- **仅合成事件与模型**：只模拟固定合成作用域 `A=(owner-alpha,char-alpha)`、`B=(owner-beta,char-beta)` 中的显式事件（删除 `src-main`、撤销 `grant-main`、撤销 `pair-main`）及历史账本条目；恢复隔离转换规则固定为“恢复副本两作用域不留 active 授权/paired 配对，历史仍活跃项移除并需重新授权”，不决定真实保留期/权限策略/身份合并/设备重配对，不调用真实激活或访问外部权威/网络/真实库。
- **信任假设**：当前工作区由本工具生成且带 `authority_meta`（格式、workspace_id、nonce、固定作用域、账本摘要）并通过结构/完整性/外键/逐条操作核对的源库，是唯一可信的当前删除/撤权权威。旧快照是不可信旧数据来源，只按哈希/元数据/结构与完整性校验后作为恢复输入，不能覆盖权威账本。权威缺失、损坏或无法核实时拒绝发布并保持隔离，不推断“没有删除”。`authority_meta` 摘要不是数字签名；若外部攻击者能同时把权威库与 attestation 重写为一个与旧快照不矛盾的全旧自洽状态，仅靠旧快照无法检测，生产需要外部可信单调水位/签名锚点。

### D05 实际覆盖（合成传播与旧快照恢复）

- 初始 SQLite 旧库含真实合成行，再以 `VACUUM INTO` 生成 `work/legacy-snapshot.sqlite3` 和摘要元数据 `legacy-snapshot.json`；随后当前权威库发生上述删除与撤权。旧快照故意保留删除前源内容及派生内容哨兵，证明“真实含数据”且不由工具物理擦除。
- 多跳传播沿 `sources → evidences → memories → search_docs / summaries / context_items / queue_items / device_cache` 执行：直接删除源内容；直接依赖记忆和**多来源共享记忆** `mem-shared`（同时依赖被删源证据与仍活跃的第二来源证据）都失效且清除内容；可检索文档、摘要、上下文失效；相关队列取消；设备缓存失效。撤销授权 `grant-main` 使旧快照中的活跃授权变为 revoked；撤销配对 `pair-main` 使配对撤销、对应设备缓存失效、设备待处理队列取消。**权威库**中未撤销的 `grant-unrelated`、`pair-unrelated`、无关记录与设备缓存/队列（`src-unrelated`/`mem-unrelated`/`doc-unrelated`/`ctx-unrelated`/device-b 缓存 valid/队列 pending）保持活跃；另一作用域 B 中**同 ID** 的全部表行（含授权/配对/缓存/队列）与旧快照逐行摘要一致。这是权威库传播状态，不等同于恢复产物。
- 重复提交相同 `operation_id` 返回 `duplicate_noop` 且权威逻辑快照/账本不变；同 ID 冲突目标被 `OperationConflictError` 拒绝且不写入。最小墓碑/撤权记录只含作用域、目标引用、时间、操作号与版本，schema 无 `content`/`text`/`payload`/`body` 字段，账本行无内容哨兵。
- 恢复先校验当前权威（`authority_meta`、schema、`integrity_check`、`foreign_key_check`、操作↔墓碑/撤权逐条一一对应、作用域、作用域水位）与旧快照（元数据、大小、SHA-256、schema、完整性、账本摘要/水位），再按快照到权威的**逐项**水位/时间/版本单调包含检查（不能只比最大水位）；在隔离暂存副本中按作用域逐条应用**所有**权威墓碑与撤权（含同一最大时间戳的多条记录以及 `record_version=5` 的配对逐项版本），生成无内容 `recovery_receipts`。
- **恢复副本显式隔离转换**：按 `backup-and-restore.md`，旧授权/活动配对不因恢复重新生效，因此只在恢复副本中移除全部 **active grant** 与 **paired pairing**（两个作用域均如此），不向权威写回、不改旧快照、不在 `revocations/operations/tombstones` 伪造新撤权事实或改水位；已撤销标记/版本原样保留。随后对因移除活跃配对而失去配对的设备，使关联有效缓存不可用（`invalidated`、内容清空、版本+1）并取消待发送队列（`cancelled`、版本+1）；无内容 `recovery_isolation` 精确记录转换（`removed`/`unavailable` 与 `requires_reauthorization`/`no_active_pairing`）。样例恰好 18 项：4 个活跃授权移除（A `grant-unrelated`；B `grant-main`/`grant-old`/`grant-unrelated`）、3 个活跃配对移除（A `pair-unrelated`；B `pair-main`/`pair-unrelated`）、5 个缓存不可用（A `device-b/cache-device-b`；B `device-a/cache-direct|shared|source` 与 `device-b/cache-device-b`）、6 个队列取消（A `queue-unrelated-b`；B `queue-direct/shared/source/unrelated-a/unrelated-b`）。恢复目标保留的撤销标记为 A `grant-main` v2、`grant-old` v1 与 `pair-main` v5；B 无撤销记录。目标 schema v2 仅新增无内容的 `recovery_receipts` 与 `recovery_isolation`。
- **预期构造与精确逐表校验**：从校验时捕获的当前权威逐表构造预期恢复结果并精确比对，不跳过整表：7 个业务表（sources/evidences/memories/memory_evidences/search_docs/summaries/context_items）与权威逐行一致（不因隔离改写无关业务数据）；账本表/authority_meta/watermarks 与权威一致（无伪造撤权）；permission_grants 仅保留预期已撤销行、pairings 仅保留预期已撤销行；device_cache/queue_items 为显式转换后的预期行；recovery_receipts/recovery_isolation 为预期元数据行。另实际 SQL 查库要求两个作用域 active grant=0、paired pairing=0、pending queue=0、valid cache=0，`historical_authorization_not_reactivated` 与 `unpaired_caches_and_queues_unavailable` 由查库零值计算；完整性/外键/语义/查询/关系通过后，再用 `os.link` 不覆盖发布到当前工作区新的 `imports/<name>.sqlite3`。源库与旧快照前后哈希不变，已有成功恢复目标不被修改。
- 查询与关系验证：权威仍保留无关授权/配对/缓存/队列与 B 作用域同 ID 数据；恢复目标两个作用域无任何 active 授权或 paired 配对，所有设备缓存不可用且队列取消，历史撤销授权/配对版本不变；活动可检索项 A 只有 `doc-unrelated`、B 业务数据仍活跃且同 ID 保留；活动记忆不关联已删源/失效证据；活动派生项不指向失效记忆；待处理队列不指向失效目标；失效行内容为空；业务表逐项与权威一致。
- 拒绝与篡改路径（10 项演练 + 单测）：权威缺失；账本摘要篡改（无法核实）；同一最大水位仍漏掉旧快照历史墓碑；同一最大水位仍漏掉历史撤权；作用域水位回退；墓碑/操作作用域错配；权威文件损坏；旧快照文件损坏；已有目标覆盖；目标 sidecar 残留。单测另覆盖 `nonce` 篡改、权威 sidecar、快照/权威符号链接、非法目标名、同最大水位下单条墓碑时间回退。还通过 `after_commit_hook` 在隔离恢复副本中重新开启授权/配对（A 把已撤销 `grant-main`/`pair-main` 改回 active/paired；B 插入 active grant/paired pairing），全部在发布前拒绝且无目标/暂存/源/快照/已有结果变化；`after_publish_hook` 在已发布目标注入 active grant（无论正常返回还是随后抛错），发布后校验均识别并移除该不合规新目标。
- 无真实激活、无物理擦除承诺：恢复目标是仅测试的隔离合成库，不调用任何激活/配对/OS 权限接口；逻辑内容清除不等于 SQLite 空闲页/旧备份的物理擦除。

### D05 JSON 演练结论

`recovery_drill.py drill` 输出 `format="u-aetheria.recovery-drill-report-v1"`、`synthetic_only=true`、`test_only_model=true`、`status="ok"`，3 个场景：

- `d05_propagation_recovery`：事件列表、权威逐表状态、墓碑/撤权/水位、`unrelated_business_preserved`、`other_scope_business_preserved`、`active_grants`/`active_pairings`/`pending_queues`/`valid_caches`（均为**权威库**保留状态）、`old_snapshot_had_deleted_content`、`tombstones_minimal_no_content_columns`；恢复结果含 `authorization_isolation_applied`、`isolation_policy`、`per_record_overlay`、`isolation_items`/`isolation_breakdown`、`recovered_matches_expected_state`、`ledger_matches_authority`、`business_tables_match_authority`、`authorization_isolation_matches_expected`、`recovered_active_grants`/`recovered_active_pairings`/`recovered_pending_queues`/`recovered_valid_caches`（两作用域均为空列表）、`revoked_grants_preserved`/`revoked_pairings_preserved`、`historical_authorization_not_reactivated`、`unpaired_caches_and_queues_unavailable`、`deleted_content_not_resurrected`、`derived_content_not_resurrected`、`unrelated_business_preserved`、`other_scope_business_preserved`、`source_unchanged`、`snapshot_unchanged`、信任假设与非承诺标志；对比字段明确区分权威一致项与显式隔离预期，不再用单一模糊布尔概括恢复结果。
- `d05_authority_rejections`：`all_rejected=true`、`rejected_count=10`、各拒绝项类别与 `no_target_published`/`existing_preserved`。
- `d06_fault_recovery`：见下节。

### D06 实际覆盖、模拟与未验证区别

- **真实 SQLite 失败（仅临时暂存库）**：在恢复写入事务内，通过临时暂存库 `PRAGMA max_page_count=<当前 page_count>` 制造真实 `sqlite3.OperationalError`，确认 `sqlite_errorcode=13`、`sqlite_errorname="SQLITE_FULL"`、`error_class="OperationalError"`；失败发生在实际事务写入（创建无内容回执表/写入期间），不是预检抛错。JSON 记录临时库 `page_count`/`max_page_count`（当前样例均为 36），**不填满实际磁盘**。目标未发布、暂存已清理、源/快照/已有成功结果不变，之后重试成功。
- **ENOSPC/EIO 模拟**：演练在隔离副本复制阶段实际写入首个 4096 字节块后，由私有测试钩子抛出 `OSError(errno.ENOSPC)`，包装为 `RecoveryStagingWriteError`；单测另验证 `EIO`。这是写入阶段故障模拟，不是真实磁盘满或硬件/文件系统 EIO。失败后部分暂存文件被清理、无目标发布、源/快照/已有结果不变，重试成功。
- **确定性进程中断与发布后篡改**：真实子进程在三个边界执行 `os._exit`：事务中提交前（96）、提交后发布前（97）、`os.link` 发布成功后删除暂存硬链接前（98）。父进程同步等待并设 15 秒超时，超时会 kill 并回收子进程；不随机杀进程、不改电源。96/97 均无目标，暂存残留由当前工作区 `cleanup_staging()` 精准清理且重复清理幂等；98 留下已发布目标与暂存硬链接，清理仅移除暂存，目标保持 `nlink=1`、完整性/账本/隔离/语义复核通过，不被错误删除。单测另验证：发布后钩子抛异常但目标仍合规时保留成功目标；发布后钩子篡改目标（重新注入 active 授权，正常返回或随后抛错）时，发布后校验失败并按发布 inode 只移除本次不合规新目标，不留下半成品或坏目标。所有场景最后重试发布成功。
- **不变量与 JSON 复核**：D06 报告含 `steps`（`step`、`stage`、`error_class`、`error_category`、`sqlite_errorcode`/`sqlite_errorname` 或 `errno`、`target_published`、`staging_cleaned`、`exit_code`、`cleanup_idempotent`、`published_target_preserved`、`target_nlink_after_cleanup`、`target_reverified` 等）、`invariants`（源/快照/已有结果不变、无半成品、发布目标保留、重试成功）、`verification`（权威/快照/已有目标/重试目标/发布边界目标复核与摘要，含 `*_historical_authorization_not_reactivated` 与 `*_isolation_items=18`）及 `simulation_scope` 声明。报告不含任何原文或内容哨兵。
- **未验证/模拟边界**：未执行真实磁盘填满、真实 OS ENOSPC/EIO 注入、随机 SIGKILL/断电/内核崩溃、真实设备同步或配对/授权激活、真实权限/OS 缓存清理、物理擦除、网络文件系统/Windows、并发大规模压力或性能基准；SQLITE_FULL 是实际 SQLite 错误码但由临时库页上限触发，ENOSPC/EIO 是应用层写入钩子模拟，中断是真实子进程确定性边界而非任意时序崩溃。本次专项验收运行 D05/D06 的 13 个测试与 3 个场景；D01–D04 文件、命令、测试与场景未改动。

### D05/D06 限制与未验项

- 仅固定合成 schema/事件/ID 与小型数据；不是正式生命周期策略、正式可移植包格式、真实 Host/Core 或生产备份恢复实现；不覆盖身份映射、同名冲突合并、多设备真实同步、网络传输或外部权威。
- 恢复副本的授权/配对隔离转换是合成测试方案（移除历史活跃项并记需重新授权，保留已撤销记录/版本与账本），不代表正式产品重新授权流程、设备管理 UX 或保留策略。
- 无持久化签名防护或外部单调锚点：旧快照相对当前权威的回退/漏单可被拒绝，但能同时自洽重写权威与 attestation 的全旧状态不在旧快照单独可检测范围；`authority_meta` 只用于合成演练的来源/账本一致性校验。
- 无真实激活、无物理擦除承诺：不调用激活/配对/权限/系统缓存接口；不保证 SQLite 空闲页、日志或旧快照中的已删字节被物理擦除。
- D06 仅模拟指定的写入/中断故障；未验证磁盘满、真实 OS 错误、断电、并发写入竞争、跨文件系统链接/fsync 语义差异或大规模数据恢复性能。

### D05/D06 验收标准

1. 执行 `python3 -B spikes/data-integrity/recovery_drill.py drill` 退出码 `0`，JSON `format="u-aetheria.recovery-drill-report-v1"`、`status="ok"`、`synthetic_only=true`，3 个场景全部 `passed=true`；D05 传播/恢复/拒绝标志为真，D06 含真实 `SQLITE_FULL` 错误码 `13`、ENOSPC 写入失败、96/97/98 子进程中断与最终复核。
2. 执行 `python3 -B spikes/data-integrity/recovery_drill.py test` 退出码 `0`，13 个专项测试全部通过（`python3.12` 与默认 `python3` 均以 `-B -W error` 重复验证）。
3. 旧快照真实含旧内容，当前权威传播保留无关授权/配对/缓存/队列和其他作用域同 ID 数据；恢复目标两个作用域均无 active grant、无 paired pairing、无 pending queue、无 valid cache，实际查库计数为零；已撤销标记/版本与账本原样保留且无伪造撤权；18 项显式隔离转换（4 授权、3 配对、5 缓存、6 队列）精确记录；业务表/账本逐表精确等于预期，不跳过整表；被删内容/派生物不复活；幂等重复操作无变化；最小墓碑/回执/隔离表无内容列/内容哨兵；源与旧快照哈希不变。
4. 权威缺失/无法核实/回退（含同一最大水位漏单条墓碑或撤权、水位回退、单条时间回退）/作用域错配/权威或快照资料损坏/已有目标覆盖/路径或 sidecar/符号链接均拒绝发布且不破坏已有结果；恢复副本中重新开启任一授权或配对（两个作用域）在发布前拒绝，无目标/暂存残留；发布后篡改目标被识别并移除不合规新目标；已撤销授权/配对不重启。
5. `SQLITE_FULL`（错误码 13）、ENOSPC/EIO 写入模拟、事务中/提交后/发布后子进程中断均不发布半成品；残留仅限当前工作区 `.staging-*` 且清理幂等；发布后合规成功目标保留且复核通过（含隔离与历史授权未重启）；重试成功；同类故障注入全部走同一 `recover_snapshot()`。
6. 保留 D01–D04 的命令、场景/测试计数（18/11、14/6、16/5），运行后无 `.runtime/`、`__pycache__`、孤儿进程或生成物残留；仅改 `spikes/data-integrity/`。

## D07/D08/D09 合成基准、多代备份轮转与索引维护

### 共用模型、命令与参数

- 共用小型合成模型：`maint_meta`、`items`（6 个 `(owner, character)` 作用域、同 ID、`active/deleted`、`payload/search_text/version/updated_at`）与 `deletions`（最小删除集合）；`items` 默认有必需复合索引 `idx_items_scope_state_updated(owner_id, character_id, state, updated_at, item_id)` 与无关索引 `idx_items_kind(owner_id, character_id, kind)`，D09 另建可选 FTS5 表。D07/D08 不建 FTS5；D09 仅在其可用时启用。
- 命令：`python3 -B spikes/data-integrity/maintenance_drill.py test` 跑 11 个专项测试；`drill` 快速运行 D07 小规模、D08、D09 三个场景并输出 JSON（`format="u-aetheria.maintenance-drill-report-v1"`）；`benchmark` 跑固定完整规模 D07 并输出 `format="u-aetheria.maintenance-benchmark-report-v1"`。所有测试/演练/基准只操作 `.runtime/life-*` 临时工作区，运行前空间预检，结束清理；无外部路径参数、无原始记录输出。
- 所有规模、预算、保留数量、索引/FTS 模拟均为合成实验参数，不是生产保留策略、索引迁移或性能门槛。

### D07 基准指标与边界

- **规模**：完整 `benchmark` 固定 6 作用域 × 20000 = **120000 行**（3 个 owner、2 个 character、跨作用域同 ID、约 9% 已删除且不参与活跃检索）；`drill`/单测使用固定 1800 行小规模保持回归快速，JSON 明确 `scale.mode`、`total_rows` 与 `scale_note`。**D09 索引维护固定 6 × 280 = 1680 行**，其延迟/结果只代表该小模型，不与 D07 120000 行负载混用；D09 JSON 的 `scale`/`setup.scale` 明示 1680 行与 D07 120000 行基准分离。
- **固定并发负载与确定性交握**：完整基准 **1200 次读查询**（2 次交握读 + 1198 次固定混合点查/活跃计数/`LIKE` 检索过滤/updated 范围聚合）与 **240 次单行活跃更新**（其中 1 次交握写 + 239 次稳态事务；只更新 `payload/version`，保持作用域/状态/检索文本/updated_at 稳定）。读写使用两个独立 SQLite 连接，WAL 模式、`wal_autocheckpoint=0`，**无任何 `time.sleep`**：`threading.Barrier` 释放后，写线程在首个 `BEGIN IMMEDIATE` 内更新并发出 `tx_open`；读线程用独立连接在写事务尚未提交时读取旧版本/旧载荷，发出 `precommit_done`；写线程等待该信号（超时 5s）后提交并发出 `commit_done`；读线程随后读取新版本/新载荷，再执行剩余固定查询与写线程剩余事务并发；事件/屏障超时 5s、线程 `join` 超时 30s。时间线强制校验：旧读开始于首个更新之后、完成于提交开始前；首个提交落在读线程读窗口内；提交后读在提交完成后完成；并核对旧版本由 1→新版本 2、新载荷一致。任一读写线程异常或超时都会设置 abort 并唤醒所有事件，使对端线程快速退出、回滚未提交事务、关闭连接并由主线程抛出 `BenchmarkError`（测试注入读写两端错误并断言快速唤醒与清理）。小规模 drill 固定 48 读/12 写。
- **指标定义与单位**：计时用 `time.perf_counter_ns()`；延迟/耗时单位 `ms`，P50/P95/P99 使用 nearest-rank（非插值），另记 min/max/mean 与样本数。**读延迟**为每次查询 SQLite `execute`+`fetch` 耗时，结果断言与协调等待不计入；**写事务延迟**为稳态每次 `BEGIN IMMEDIATE+UPDATE+COMMIT` 耗时（样本数 `write_updates-1`），交握事务与协调等待排除并单独在 `synchronization.handshake_writer_transaction` 报告（含 `open_to_commit_ms_includes_coordination`、`coordination_wait_ms`、`update_sql_ms`、`commit_sql_ms`）；吞吐分别为读查询数/读活跃时间窗秒与写次数/写活跃时间窗秒，活跃时间窗 = 线程总窗口 - 显式事件同步等待；报告同时给出线程总窗口、同步等待、活跃窗口、相对起始时间线（ns/ms）、握手旧/新版本验证与不变式。进程峰值 RSS 取 `resource.getrusage(RUSAGE_SELF).ru_maxrss`，macOS 原始单位 bytes，Linux KiB 换算 bytes，未知平台保留原始单位；JSON 记录 Python 版本、SQLite 版本、OS/machine；WAL 记录负载前、后、`PRAGMA wal_checkpoint(TRUNCATE)` 后的实际 WAL 字节数及 checkpoint 返回计数；在线备份与独立恢复用 `sqlite3.Connection.backup` 写入新文件并计时，比较源/备份/恢复摘要、计数、完整性/外键。不设性能通过阈值，结果不外推生产 SLA。
- **边界**：单进程、本机 SSD、小到中等固定负载，计时含本地 OS 页缓存暖态影响，不设性能通过阈值、不外推生产 SLA；摘要校验不输出原始行；仅代表固定合成模型与当前机器/Python/SQLite 组合。

### D08 多代备份、轮转与禁复活恢复

- **代次与可核验元数据**：在当前工作区生成 5 代递增内容（基础、追加、删除并追加、追加、再删除并追加），备份在 `exports/backup-gNNN.sqlite3` 与同名 `.json`；元数据含格式/工作区 nonce、序号 `seq`、文件名、大小、SHA-256、schema 指纹、完整性/外键、内容摘要、活跃/删除/删除集合计数与恢复探针结果；验证逐项复核元数据、文件 SHA/大小、结构/完整性/外键、数据一致性、内容摘要，以及可选 `sqlite3` 内存恢复探针（实际 backup API 恢复并复核摘要/计数）。
- **严格扫描与残留 intent**：`exports/` 只把严格规范的 `backup-gNNN.sqlite3`/`.json`（1≤NNN≤999，序号三位且文件名精确匹配，非符号链接、普通文件 `nlink=1`）识别为备份；`backup-g000.*`、`backup-g2.*`、带后缀/临时文件等非规范名称一律归为未知文件并保留。删除已验证旧代备份对前，先原子写入并 fsync `work/rotation-intent.json`（绑定格式版本/工作区 id/nonce/序号/两文件精确 SHA-256 与大小），再依次 unlink 数据库与元数据并 fsync；两者之间中断会留下单个规范文件与 intent。预览/重试只对 intent 中精确匹配（规范文件名、剩余文件 SHA/大小一致、`nlink=1`）且不在保留集合的已验证旧代残留执行清理；无 intent、哈希不符、非规范前缀孤儿、未批准不完整代均绝不删除，且安全条件不满足时拒绝轮转。若删除前写入 intent 后未 unlink 则视为 stale intent，仅清除 intent 本身，不删备份。`incomplete_generations`/`incomplete_bytes`/`approved_cleanup_residue_bytes`/`preserved_incomplete_bytes`/`required_bytes`/`delete_bytes`/`current_recognized_bytes`/`budget_range_bytes` 准确报告不完整代与预算范围（预算包含所有保留的损坏/未批准不完整/别名文件；经批准待清理的残留计入待删字节、不计入保留预算）。
- **保留预览/轮转安全字段**：`preview_rotation(max_keep>=2, max_bytes)` 仅统计已验证备份对，保留最新可用及上一可用兜底（至少 2 代；不足 2 代则保留现有）。`safety_ok` 表示无别名/未验证 intent/未批准不完整/最高规范序号代不完整或损坏；`within_budget` 单独表示保留预算是否满足；`blocking_reasons` 明确列出原因（如 `latest_generation_incomplete_or_corrupt`、`budget_insufficient`），`safe_to_rotate = safety_ok and within_budget`——最高规范序号代不完整/损坏时始终为 false，预算不足时 `safety_ok=true`、`within_budget=false` 且 blockers 明确区分。轮转在安全且预算满足时，先完成匹配 intent 的残留清理并清除 stale intent，再用恢复探针复核最新备份，删除旧代后对保留代（最新+兜底）逐个用恢复探针复核；预算不足抛 `RetentionBudgetError` 且不删任何文件，支持 `delete_hook`（整对删除后）与 `unlink_hook`（单文件 unlink 后）注入中断，重试安全且再次运行零删除（幂等）。只有带有效元数据且验证通过的旧代才会删除，无任意路径清理接口。
- **最新损坏回退与禁复活**：破坏最新代（序号 5）后验证失败；自动恢复从高到低跳过损坏代，选中上一可用代（序号 4）复制到 `imports/.staging-restore-*` 的隔离库，读取当前合成源库的不可变删除集合覆盖旧快照（写入删除标记/清空内容、补齐缺失的删除集合行，发现旧备份删除集合超出当前权威则拒绝），按“选中代 + 当前删除集合”构造预期内容摘要并逐项校验，再以 `os.link` 不覆盖发布到新的 `imports/<target>.sqlite3`；已有目标/sidecar/非法名称拒绝，源库与选中备份哈希不变，删除内容逻辑上不存在（不承诺物理擦除）。JSON 明示 `synthetic_current_deletion_authority_only` 与真实恢复仍需 D05 权威验证的说明；只追加业务/删除事件由合成辅助函数维护。
- **元数据严格类型**：`verify_backup` 要求 `format_version` 与 `sqlite_user_version` 为真正 JSON 整数（拒绝布尔 `true/false` 与浮点 `1.0` 冒充），同时保持序号/大小/计数的严格整数校验；回归覆盖 JSON 篡改后验证、显式代恢复拒绝、预览标记最新代损坏/拒绝轮转，以及恢复原元数据后复核通过。
- **拒绝与故障**：测试覆盖元数据/文件摘要篡改、严格类型冒充、最新与最高代不完整/损坏检测、空间预检不足（创建/轮转前拒绝且无残留）、备份复制/验证失败清理（无新备份/暂存残留）、整对删除中断与两文件之间 unlink 中断（intent 证实安全后清理重试；未批准残留/最高代不完整/哈希不符 intent 保留并拒绝）、未知/暂存/别名与非规范文件名保护、恢复覆盖/sidecar 拒绝与错误序号拒绝。

### D09 隔离副本索引维护

- **流程**：从健康合成源复制到 `work/.staging-index-*` 隔离副本；在副本上模拟复合 B-tree 缺失（删除 `idx_items_scope_state_updated`）和 FTS5 过期/缺失；检测后重建复合索引、重建 FTS5（仅活跃行）、执行 `ANALYZE`；验证通过才不覆盖发布到 `imports/<target>.sqlite3`。源库只读且前后 SHA 不变，不改任何应用索引。
- **验证**：记录修复前后 `EXPLAIN QUERY PLAN`（缺失时走主键/其他索引与临时排序，重建后出现 `USING INDEX idx_items_scope_state_updated`）；固定活跃范围查询在前后各跑固定样本（nearest-rank P50/P95 等 ms，不设阈值）并断言结果逐项相同、仅活跃且未返回已删除项；比较逻辑数据摘要、行数、`integrity_check`、`foreign_key_check`、保留无关索引 SQL/列定义；确认 `sqlite_stat1` 已由 ANALYZE 填充且查询计划/索引可用。
- **FTS5**：仅在当前 Python/SQLite 支持 FTS5 时测试；检测缺失/过期（索引行集合与活跃行不一致），重建为仅活跃行，验证删除 token 在修复前可被旧索引召回（样例 1 行）而修复后为 0、各作用域活跃 token 计数一致；不提供 FTS 时报告 `fts5_available=false`、`fts5_tested=false` 并跳过，不做虚假声明。
- **失败/中断与守卫**：`fault_hook` 在重建后/ANALYZE 前注入失败会回滚/清理暂存且不发布；子进程在发布前执行 `os._exit(91)` 的测试验证源/已有目标不变、仅当前工作区`.staging-index-*` 残留可由 `cleanup_staging()` 精准清理且重复清理幂等、重试成功；空间不足预检、已有目标/目标 sidecar/非法名称拒绝均覆盖。
- **未覆盖项**：仅固定合成表/查询/FTS5 默认 tokenizer；D09 规模固定 1680 行、延迟仅作同机同规模前后对比，不与 D07 120000 行负载混用；不验证应用真实索引、复杂查询回归、部分/表达式/覆盖索引、其他虚拟表、迁移并发、FTS5 外部内容表/触发器或性能 SLA；修复/统计变更仅作用于隔离副本，结果字段不含原始行。

### D07/D08/D09 验收标准

1. `python3 -B spikes/data-integrity/maintenance_drill.py drill` 退出码 0，`status="ok"`，3 个场景全部 `passed=true`，无原始记录/内容泄露。
2. `python3 -B spikes/data-integrity/maintenance_drill.py test` 退出码 0，11 个专项测试通过；`python3.12` 与默认 `python3` 均以 `-B -W error` 验证。
3. `python3 -B spikes/data-integrity/maintenance_drill.py benchmark` 退出码 0，`status="ok"`，固定 120000 行，1200 读/240 写（无 sleep），旧值/新值跨连接交握、提交在读窗口内且提交后仍有读，结果断言、读/写事务 P50/P95/P99、吞吐、窗口/同步等待、RSS/WAL/备份恢复指标与摘要一致。
4. D08 5 代备份摘要不同且可验证；预览/预算/轮转先验新备份与可恢复性、保留最新+兜底并复核、拒绝空间不足/篡改/别名/未知文件误删、最高代不完整/损坏与预算不足预览安全字段区分，未批准残留不删、已批准 intent 残留安全清理；两文件间 unlink 中断可清理重试且幂等；最新损坏回退上一可用代，应用当前删除集合后不复活已删内容且不覆盖已有目标。
5. D09 复合 B-tree 缺失检测/重建/ANALYZE、计划与查询延迟前后、查询结果/逻辑数据/完整性/外键/删除过滤/无关索引保留通过；可用 FTS5 时检测/重建并验证删除 token 零召回；失败或中断不改变源库并可重试；运行后无生成物/暂存残留。

## D10 共用基础层与 D11 统一验收

### D10 实际共用与暂保留

- **实际共用**（`common_drill.py` 无反向模块依赖，下列均已在真实运行链路替换而非仅新增未接入包装）：SHA-256（文件/字节）、文件与目录 `fsync`、JSON 字节/严格 JSON 拒绝重复键/NaN/Infinity/非有限与越界数值/严格整数/独占与替换字节写入；工作区运行时目录检查、创建、清单校验、打开与 `prune_runtime_root`（`integrity_drill`/`migration_drill`/`lifecycle_drill` 的 `Workspace.create/open` 共同调用，`recovery_drill`/`maintenance_drill` 通过 `lifecycle_drill.Workspace` 使用）；普通文件无符号链接/硬链接校验、工作区文件与直接子目标/拒绝覆盖/sidecar 守卫；SQLite 只读连接、`PRAGMA integrity_check`/`foreign_key_check` 统一读取；带有限忙锁超时的在线备份（integrity/migration/maintenance 三线实际调用，各自映射回原有异常类型与超时参数）；拒绝覆盖的暂存硬链接发布与父目录 fsync（integrity/migration/lifecycle/recovery/maintenance 五个发布链实际调用；硬链接后若目录 fsync 失败，共用层仅回收仍与暂存同一 inode 的新目标并重抛异常，绝不删除并发替换目标、已有目标或源；D08 双文件创建按暂存 inode 身份清理，避免半对与误删，保留各链发布后清理/验证/hook/异常约定）；`unittest` 发现与结构化结果运行器（五个旧模块 `run_unit_tests` 与 `--json` 选项、D10/D11 测试入口共用，旧默认文本输出不变）。
- **暂保留在各模块的业务/策略**：业务 schema、合成样例、数据摘要与语义校验、异常层级与兼容消息、各自事务/锁/故障注入边界、备份目录与元数据格式、D08 rotation intent、恢复链的 `VACUUM INTO` 与逐块 EIO 注入、D09 索引/FTS5 逻辑等不强行统一。`migration_drill` 的 schema 指纹、树快照、SQL 值编码等仍作为迁移域辅助，由旧导入/测试接口兼容使用（未把业务策略搬入 common）。
- **兼容性**：旧模块 CLI（`drill`/`test`，maintenance 另 `benchmark`）默认输出、函数/类/异常接口和全部 72 个旧测试保持；`test` 新增可选 `--json`（输出 `u-aetheria.unittest-report-v1` 结构化 unittest 结果，仅含计数与失败测试 ID，不含 traceback），供 D11 复用。共用层测试 `test_common_drill.py` 覆盖失败、冲突、忙锁超时、越界、硬链接/符号链接/sidecar、隐私及真实链路委托。

### D11 统一入口与验收语义

- **固定映射与复用**：`data_integrity.py` 内短小 `SPECS` 白名单绑定 27 个测试组与 25 个演练组（组名/别名固定），不含用户路径/脚本/命令；新增 `d12`（9 测试/1 快速场景）、`d13`（8 测试/5 场景）、`d14`（10 测试/4 场景）、`d15`（15 测试/4 场景）、`d16`（9 测试/4 场景）、`d17`（10 测试/4 场景）、`d18`（13 测试/5 场景）、`d19`（13 测试/6 场景）、`d20`（12 测试/3 场景）、`d21`（12 测试/4 场景）、`d22`（12 测试/3 场景）、`d23`（14 测试/3 场景）、`d24`（14 测试/3 场景）、`d25`（16 测试/3 场景）、`d26`（17 测试/3 场景）、`d27`（18 测试/3 场景）、`d28`（15 测试/3 场景）、`d29`（15 测试/3 场景）、`d30`（15 测试/3 场景）与 `d31`（15 测试/3 场景）纳入 `list`、`test`、`drill`、`accept` 的必需组校验，原 D01–D09 的 72 测试/28 场景检查保持不变，D10/D11 的 11/15 测试保持，D12/D13 的 9/8 测试保持，D14/D15 的 10/15 测试保持；D16/D17 的 9/10、D18/D19 的 13/13、D20/D21 的 12/12、D22/D23 的 12/14、D24 的 14、D25 的 16、D26 的 17、D27 的 18、D28 的 15、D29 的 15、D30 的 15 与 D31 的 15 测试保持；`new_tests_run`/`new_tests_passed` 统计 D10–D31（共 288）。所有子结果用严格 JSON 解码（拒绝重复键、NaN/Infinity、浮点溢出与越界整数、错误嵌套类型，异常均转为可解析稳定错误码）。测试结构化结果校验 `tests_run` 与通过/失败/错误/跳过/expected_failures/unexpected_successes 计数自洽、协议版本/套件名；组退出码始终保留真实进程退出码，报告值单独放在 `report_exit_code`，两者矛盾必判失败非零。演练仅保留并校验白名单场景名（未知名称直接无效且不回显任意 key/path/内容）；基准精确校验 120000 行、1200 读、240 写、活跃+删除=总行、读写样本数、握手版本递增、非负有限耗时/吞吐、确定性交握、WAL/备份摘要与 RSS 等。验收实际通过固定本地子进程运行原始入口与测试模块，不调用自身 `accept`；空测试（0 项）、缺失场景、计数不符、无效 JSON/字段、非零八退出码不一致均判失败，不能靠只判 `exit 0` 或硬编码数字通过。`list` 额外标记 `d12_soak` 任务与 `long_soak` 字段（固定 1800 秒、不在 `accept` 内、需显式运行）。耗时口径：顶层 `duration_ms` 保留实际墙钟耗时；`summary.tests.duration_ms` 与 `summary.drills.duration_ms` 分别为该类别所有组（含失败/超时组）实测 `duration_ms` 之和（四舍五入 3 位），基准耗时在 `benchmark.duration_ms` 单独列出；单独 `test`/`drill` 命令的 `summary.duration_ms` 同口径。
- **超时/错误处理**：每个子进程限定固定本地入口，`-B -W error`、禁用字节码、无 shell；超时向独立进程组发送终止信号并 `communicate` 回收（测试覆盖 0.25s 超时在限定时间内结束），不打印原始 stderr/stdout 日志或异常消息。错误码与退出码在顶部表格给出，参数错误 2、测试失败 3、场景/基准失败 4、无效/不完整输出 5、执行异常 6、超时 7。
- **边界与未验项**：仅当前 macOS/SSD1 工作树、本地 Python 标准库与合成小数据；未验证 Windows/网络文件系统、跨平台进程组信号差异、真实数据库/生产迁移/权限/密钥/网络操作；D10 共用层服务现有合成演练而非通用数据库运维库，D11 不改变任何旧模块业务策略或输出格式；D12 正式 1800 秒长测与 D13 跨平台/真实权限激活不在 `accept` 中，D12 长测需单独显式运行，D13 明确禁止离线激活；D14 仅测试专用合成适配器合同，不宣称生产 HTTP API 已冻结或接入真实 Core，D15 仅只读合成 SQLite 元数据诊断，不修复数据库、不验证真实安装/OS 诊断或生产恢复。

## D12 持续并发压力与资源观测

- **模型与并发负载**：复用 D07 的 6 作用域合成 `items`/`deletions` 模型（快速演练固定每作用域 80 行，共 480 行，约每 7 行 1 行已删除；`maint_meta` 保留）与 `lifecycle_drill.Workspace`。在工具自建的同一个 SQLite WAL 库上启用两个独立连接：写线程只以显式递增 `version` 和确定性 `payload` 更新活跃行（保留作用域/状态/search_text/updated_at/deletions 不变），读线程执行活跃点查、活跃计数、真实 `search_text LIKE` 过滤查询（结果必须与初始活跃集合前缀完全一致）并周期性验证已删除 ID 在活跃查询中零召回、不跨作用域。固定跨提交交握：写事务 `BEGIN IMMEDIATE` 更新探针行后发 `tx_open`，读线程在写事务未提交时读到旧 version/payload；写线程等 `precommit_done` 后 `COMMIT` 并唤醒，读线程再读到新 version/payload；报告显式校验 `precommit_old_value_verified`、`postcommit_new_value_verified`、`precommit_read_done_before_commit`、`postcommit_read_done_after_commit`、`postcommit_read_started_after_commit`。读循环按 version 核对确定性 payload 与版本单调/一致，不依赖有竞争的缓存。任一 worker 失败/超时都会 abort 并唤醒对端，有界 `join` 后关闭连接并抛错。
- **窗口与不变量**：快速 `drill` 固定 `0.8s / 4×0.2s` 窗口；正式 `soak` 固定 `1800s / 60×30s` 窗口，`duration_seconds` 仅接受 1800 且不接受时长/路径 CLI 参数，负载墙钟由 `time.monotonic()` 实测不低于 1800 秒（不含准备与收尾），报告 `is_formal_1800s_long_soak=true` 与 `formal_1800s_soak_completed=true` 仅在 1800 秒长测成功且达标时出现，快速演练始终为 `false`。每窗口必须有完成读周期与写进展且零错误；结束后等待线程 join、关闭读连接、执行 `PRAGMA wal_checkpoint(TRUNCATE)` 并要求 WAL 字节为 0，再用只读连接核对 `integrity_check=ok`、`foreign_key_check` 为空、全部行 key/kind/state/version/payload/search_text/updated_at 与写入期望精确一致、已删除行内容为空、deletion 账本逐行不变；丢写（只增期望不改库）与空窗口/失败/取消均不能误报成功。
- **读周期计数口径**：`read_cycles` 仅按完成的稳定读取周期计一次：每周期执行 3 个真实查询（活跃点查、活跃计数、过滤活跃查询），并在全局每第 4 个周期追加 1 个已删除行零召回过滤查询；跨提交交握的两条读单独计入 `handshake_queries`（窗口 0，成功运行为 2），不增加 `read_cycles`。每窗口与 `totals` 均输出 `read_cycles`、`queries`、`handshake_queries`、`base_cycle_queries`、`delete_filter_queries`，窗口另含完成周期范围 `first_cycle`/`last_cycle`；强制等式：`base_cycle_queries = 3 × read_cycles`、每窗口 `delete_filter_queries` 等于该周期范围中 4 的倍数个数、`queries = handshake_queries + base_cycle_queries + delete_filter_queries`、`totals.read_cycles = Σ windows.read_cycles`、`totals.delete_filter_queries = totals.read_cycles // 4`、读延迟样本数等于 `queries`、写批/写字精确求和；报告 `read_cycle_contract` 写明口径与等式，测试校验窗口/总量/实际读写无损失。
- **中断、取消与清理边界**：外部 SIGINT/KeyboardInterrupt 或内部取消/失败时，主线程立即设置 stop/abort 并唤醒所有事件（含交握手势），在有界超时内 join 读写线程；只有线程确认停止后才回滚/关闭连接并由包装层清理本次工作区；若线程 join 超时抛出 `StressWorkerShutdownError` 并拒绝跨线程关闭连接或清理。CLI 捕获 KeyboardInterrupt 后输出脱敏失败 JSON（`status="failed"`、`passed=false`、`interrupted=true`、`error_type="KeyboardInterrupt"`、场景 `passed=false`、`formal_1800s_soak_completed=false`，无 traceback/原始内容/路径）并以 `130` 退出；快速演练始终标记为 `quick`/非正式长测，不把短测或中断运行报成正式 1800 秒完成。测试用受控短测子进程（只向自己创建并确认已启动的测试子进程发送 SIGINT）验证线程停止、工作区清理、脱敏 JSON 与非零退出；并使用独立 sentinel `life-*` 工作区验证本次清理不统计、不删除其他运行中工作区。
- **资源观测**：每窗口采样有界列表（不累积逐操作记录）：当前 RSS（macOS `libproc.proc_pidinfo(PROC_PIDTASKINFO).resident_size`，Linux `/proc/self/statm` 回退，单位 bytes，来源写入 `current_rss_source`）、进程峰值 RSS（`getrusage(RUSAGE_SELF).ru_maxrss`，报告原始值与单位及 bytes）、数据库/WAL/SHM/工作区总字节、WAL 峰值与累计被动 checkpoint 次数及最后结果、最终 `TRUNCATE` 结果。CPU 使用 `resource.getrusage(RUSAGE_SELF)` 的**工作负载起止差值**而非进程累计：工作负载开始（线程启动前）与每个窗口边界各取一次 user/system 时间，窗口记录区间差值 `cpu_user_seconds_delta`/`cpu_system_seconds_delta`/`cpu_total_seconds_delta`，明确排除准备与收尾；`resources.cpu` 写明 `unit=seconds`、采样方法/范围、起止累计值、`user_seconds`/`system_seconds`/`total_seconds`（工作负载差值）、窗口求和 `window_sum_user_seconds`/`window_sum_system_seconds`/`window_sum_seconds`、`reconciles_with_window_sum` 与单核百分比；测试核对起止差值=总差值=窗口合计（允许 1e-6 秒舍入对账）。写线程按固定间隔执行 `PRAGMA wal_checkpoint(PASSIVE)`（快速每 0.2s、长测每 30s）控制 WAL；`cleanup` 仅报告本次工作区 `workspace_removed` 与 `cleanup_scope="current_workspace_only"`，不扫描/计数其他 `life-*` 工作区。
- **时间、写入与资源预算（设计目标，实测以报告为准）**：长测固定 60 窗口；写节拍 0.25s/批、每批 2 行活跃更新（约 4 批/秒，1800 秒约 7200 批/14400 次更新），读节拍 0.05s/周期（约 20 周期/秒，每周期 3 个查询并按每第 4 周期追加删除零召回查询，约 65 读查询/秒、1800 秒约 11 万次查询），30s 被动 checkpoint 约 60 次 + 最终 `TRUNCATE`。合成库约 156KB 量级、全部临时文件仅工作区 DB/WAL/SHM/元数据，预期临时占用远小于 10MB；JSON 仅保留 60 个窗口样本，无逐操作日志/无原始行内容。快速演练在本机观测的进程峰值 RSS 约 48MB（主要为 Python 进程基线）、负载区间 CPU 约 0.02s 量级随限速节拍较低；正式长测资源与周期计数以实际 `soak` JSON 报告为准。
- **JSON 报告结构**：格式 `u-aetheria.stress-drill-report-v1`、`format_version=1`、`scenario`、`mode`（`quick`/`long_1800s`）、`status`、`passed`、`interrupted`（成功为 false）、`scenarios`（`d12_quick_stress` 或 `d12_long_soak_1800s` 的 `passed`、`duration_seconds`、`formal_1800s_soak_completed`）、`is_formal_1800s_long_soak`、`formal_1800s_soak_completed`、`required_duration_seconds`、`duration_seconds`、`window_seconds`、`window_count`、UTC 起止、准备/收尾秒数、`read_cycle_contract`、`windows[]`（每窗口读周期/查询/交握/基础/删除过滤计数、`first_cycle`/`last_cycle`、写批/写字、读写延迟 min/mean/max ms、错误、RSS/CPU 区间差值/WAL/空间/检查点）、`totals`（读周期/查询/交握手势/基础周期/删除过滤、写批/写更新、错误、延迟样本、被动 checkpoint 数）、`handshake`、`invariants`（全部布尔，含周期对账与 CPU 窗口对账）、`resources`、`limits`、`cleanup`（`workspace_removed`、`cleanup_scope="current_workspace_only"`）。失败或中断时输出 `status="failed"`、`passed=false`、`interrupted`、`scenarios.<name>.passed=false` 与安全 `error_type`，退出码非零（SIGINT 为 130）；不输出绝对路径或原始数据。
- **独立运行 1800 秒长测与限制**：`accept` 不包含正式 1800 秒长测；需要完整长测报告时在仓库根目录单独执行（固定时长，无任何时长/路径/外部参数）：

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B -W error spikes/data-integrity/stress_drill.py soak
```

保留该命令 stdout 的完整 JSON 作为长测证据，核对 `duration_seconds >= 1800`、`window_count=60`、`windows` 每窗口均有完成读周期与写进展且 `errors=0`、周期/查询等式与延迟样本对账成立、`invariants` 全为真、`resources` 峰值/WAL/CPU（负载区间差值及窗口合计对账）与 `cleanup.workspace_removed=true`、`status="ok"`、`is_formal_1800s_long_soak=true`、`formal_1800s_soak_completed=true`；正式长测的实际资源与计数以该报告为准。限制：仅合成小数据集/单机本进程，不是最大吞吐基准、不做真实业务/真实库、不模拟断电/内核崩溃/网络文件系统，不提供 SLA；外部 SIGINT 的停止/join/脱敏失败/清理路径由受控短测子进程验证，正式 1800 秒报告不依赖该短测代替。

## D13 跨版本备份兼容与迁移恢复联合演练

- **非空 v23/v24/v25 联合路径**：对每个起点版本（23/24/25）使用 D02 实际 SQL `001..025` 生成非空合成 fixture（含记忆/对话/墓碑/撤权 grant/已撤回 turn/主动设置等），创建并验证旧版备份；记录备份目录树/数据库 SHA，删除工作区原始 `source/source.sqlite3`（并 fsync 父目录，报告 `source_unavailable=true`），确保后续不依赖原始源库。随后从已验证旧备份独立恢复旧版到 `restores/`，校验旧版结构/数据快照/哈希；从恢复出的旧版产物在线复制到隔离工作区并应用真实迁移链（v23→[24,25]，v24→[25]，v25→[] 幂等），不覆盖既有目标；对迁移后 v25 再用在线备份 API 创建自定义可验证 v25 备份（格式 `u-aetheria.compat-v25-backup-v1`，含工作区 id/nonce、SHA/大小、schema 指纹、legacy 快照/水位、应用步骤、manifest 摘要、离线禁止激活标记），metadata 逐字段校验且 `watermarks` 使用严格 JSON 深比较（键集合、列表长度、逐值类型与值完全一致，拒绝 `true` 冒充 `1`、`3.0` 冒充 `3`）后独立重放恢复到新的 `restores/` 文件并核对恢复文件 SHA 与备份元数据一致。再次对恢复出的 v25 副本验证幂等（`apply_migration_chain` 返回 `[]`、结构与业务数据摘要不变、完整/外键通过），重复独立恢复旧备份并再次迁移，要求第二次迁移快照与第一次完全一致且旧备份仍可校验/恢复。
- **比对内容**：迁移目标与独立恢复出的 v25 备份在以下方面逐项比对并全部要求为真：v25 schema 指纹、所有用户表列结构摘要、全用户表规范化业务数据摘要（覆盖所有行/列/表，含墓碑/撤权/新表）、`legacy_snapshot_sha256`、`memory_tombstones`/`memory_suppressed_sources`/`memory_invalidations`（数量、摘要与 `tombstone_seq=1`）、`perception_grants` 撤权记录（摘要与非回退 `revoked_grant_version=3`）、`conversation_turns.withdrawn_at`（摘要与期望 `1730000000900`）、水位字典（角色权限/会话/设置/墓碑/记忆审查与失效/撤权/撤回/adaptive_pacing）；`proactive_settings.adaptive_pacing` 在 v23 起点迁移后必须为新增列默认值 `0`（schema 默认 `0`），v24/v25 起点保留 fixture 原值，且 v25 新表 `local_auto_followup_plans`/`local_auto_followup_items` 均为空。报告不输出任何原始内容/绝对路径，只输出摘要、计数、布尔与版本/水位数。
- **跨 Python 实际往返**：优先从环境中固定名 `python3.12` 与 `python3`（不含用户路径参数）探测与当前解释器 minor 不同的另一个已安装解释器；通过本目录固定内部子进程脚本交接整个受控 `.runtime/mig-*` 工作区根路径，让另一 Python 版本执行“恢复旧备份→从恢复产物迁移→备份 v25→独立恢复 v25→幂等→再次恢复/迁移”，父进程随后独立复核全部产物/摘要/备份元数据与旧备份不变。报告分别记录 `parent_python_version`、`child_python_version`、`parent_sqlite_version`、`child_sqlite_version`、`python_versions_differ`、`sqlite_versions_differ`、`handoff_performed`、`child_exit_code`（不混淆 Python 与 SQLite 版本；当前环境 Python 3.15.2/3.12.13 均链接 SQLite 3.54.1，因此 Python 版本不同而 SQLite 版本相同会如实标记 `sqlite_versions_differ=false`）。若缺少第二个解释器则回退同进程并在报告明确指出 `available=false/handoff_performed=false`，不宣称跨版本。
- **离线禁止激活**：原始源库不可用期间只做隔离离线校验；由于无法接触最新权威，报告与每个版本详情明确写入 `offline_validation_only=true`、`source_database_unavailable=true`、`latest_deletion_revocation_authority_verified=false`、`activation_allowed=false`、`activation_performed=false`、`no_activation=true`、`unsupported_without_authority=true`、`authority_status="unsupported_without_live_authority"` 与人类可读禁止原因；不执行任何真实业务/权限/配对激活。
- **拒绝、篡改、中断与覆盖**：独立拒绝场景验证并报告：未来版本（`user_version=26` 调迁移链被 `UnsupportedVersionError` 拒绝）、备份版本错标（篡改 `sqlite_user_version` 后校验失败）、数据库页损坏（校验失败）、缺失备份元数据（校验失败）、跨工作区备份串包（另一工作区复制旧备份因工作区 id/nonce 不匹配拒绝）、删除/撤权记录回退（隔离副本删墓碑或降低撤权版本后 D02 显式校验拒绝）、降级（v25 副本标成 v23 被结构/版本拒绝；对 v25 重跑迁移链返回 `[]` 且版本保持 25）、覆盖（重复恢复同目标/重复迁移同目标均 `SafetyBoundaryError` 且原文件哈希不变）、旧备份始终校验通过且目录树不变。中断场景在恢复出的旧版迁移到 v25 的步骤 24 `after_sql` 注入 `MigrationInterrupted`：确认异常被观测、无目标/无暂存残留、旧备份与旧恢复产物不变且仍可校验，同目标名重试成功应用 `[24,25]`，旧备份仍可再次恢复。v25 自定义备份另有单元测试覆盖元数据版本/布尔冒充、水位 `true`/`3.0` 类型冒充、工作区 id 篡改、数据库篡改、缺失元数据/数据库与重复备份/恢复覆盖拒绝。
- **JSON 报告结构与清理范围**：格式 `u-aetheria.compat-drill-report-v1`、`format_version=1`、`synthetic_only=true`、`test_only=true`、`status`、5 个白名单场景 `v23_roundtrip`/`v24_roundtrip`/`v25_roundtrip`/`rejections`/`interruption_retry`（每个 `passed` 布尔及安全详情）、`cross_python_roundtrip` 汇总、`cleanup`、`duration_ms`、`limits`；各 roundtrip 场景含 21 项 `comparisons` 布尔、`snapshot_summary`（摘要/计数/墓碑/撤权/水位/新增列默认值）、`idempotence`、`target_backup_metadata`、`offline_activation_guard`、`cross_python`、`workspace_removed`。`cleanup` 仅核对本次演练各场景自己创建的工作区：`cleanup_scope="own_case_workspaces_only"`、`own_workspaces_removed`、`case_workspace_checks`（各 roundtrip 的 `workspace_removed`、rejections 的 `workspaces_removed`、interruption_retry 的 `workspace_removed`）、`other_workspaces_counted_or_touched=false`；不扫描、不计数、不删除其他独立运行中的 `mig-*` 或 `life-*` 工作区（测试使用独立 sentinel 工作区验证保留）。任一比较/拒绝/重试失败或本次工作区未清理会使 `status="failed"`、退出码 1；报告不含原始 fixture 内容或绝对路径。
- **限制**：仅在当前 macOS/SSD1 工作树、本工具合成 fixture 与真实 `001..025` SQL 链上验证；只覆盖 v23/v24/v25→25，不支持 v1–v22、生产原地升级、真实数据/权限/撤权权威核实、真实激活或离线恢复后的自动恢复业务；跨 Python 仅使用本机固定名解释器按受控工作区交接，未验证其他平台解释器布局/跨 SQLite 库文件版本兼容或同时多版本并发；不把本演练当作生产备份/迁移签名或灾难恢复认证。

## D14 Core 数据工程接口合同与合成适配器

- **契约依据与定位**：参考仓库 `docs/api/engineering-contract-standard.md`（身份/幂等/版本/错误/敏感数据/兼容性）、`docs/api/data-contracts.md`（owner/character/scope/permission_version/expected_version 与写入语义）、`docs/api/errors.md`（稳定错误 code/retryable 及不泄露堆栈/私密内容）和 `docs/database/ownership-and-transaction-contract.md`（权威存储、领域所有权与事务边界），定义测试专用、只读窄接口 `u-aetheria.a-series-core-data-engineering`，`contract_version=1`。仅用于本目录合成适配器可执行合同验证，不是已冻结生产 HTTP API，不调用真实 Core/Host、不修改 schema/迁移/角色/策略。
- **能力边界与操作白名单**：固定操作 `capabilities.describe`、`data.scope_summary`、`migration.preflight`、`activation.request`；只读能力 `data.contract.describe`/`data.inspect`/`data.migration.preflight`。`read_only=true`、`activation_supported=false`、`offline_activation_allowed=false`、`write_operations=false`、`external_paths_allowed=false`、`schema_migration_execution=false`、`backup_restore_execution=false`、`host_core_invocation=false`、`network_required=false`。认证上下文与请求分离：上下文严格字段 `principal_id/owner_id/character_ids/permissions/permission_version/session_mode/authority_verified`，请求只允许按操作白名单的 `contract_version/operation/scope/fields/expected_version/params`；任何未知字段（包括 `path/file/sql/command/secret/token/host/content/owner_override/force/online` 等）均稳定拒绝且不回显输入值或路径。
- **严格校验与可执行语义**：`handle_json` 使用 `common_drill.strict_json_loads` 拒绝重复键、NaN/Infinity、溢出数值；版本必须严格整数 `1`（布尔/浮点/字符串拒绝，合法整数但不等返回 `unsupported_contract_version`）；未知操作返回 `unsupported_operation`；`scope` 必须精确 `owner_id/character_id`，跨 Owner 返回 `not_found`（不泄露存在性），未授权角色/缺少所需权限返回 `permission_denied`，未知权限名、重复权限、布尔/非正 `permission_version`、非布尔 `authority_verified` 均按 schema 拒绝。`data.scope_summary` 在 D07 合成库上只返回请求字段子集（白名单 `active_count/deleted_count/total_count/scope_state_version`），计数器来自真实只读查询；`expected_version` 必须严格整数且不匹配时返回 `version_conflict`。`migration.preflight` 复用 D02 固定清单，只接受 `from_version/to_version` 白名单参数（支持 `supported_source_versions`→目标 25，返回 `eligible/from_version/to_version/target_version/applied_steps/manifest_sha256`），其它版本/顺序返回 `unsupported_schema_version`。`activation.request` 无论离线（`offline_activation_forbidden`）还是声称在线/已核实权威（`unsupported_without_authority`，合成适配器无真实权威与激活能力）都拒绝并标记 `no_activation=true`，从不执行激活。
- **稳定错误映射**：错误响应固定 `contract_code/api_code/http_status/retryable/message_key/no_activation`，映射包括 `schema_validation_failed`→400 false、`field_not_allowed`→`invalid_request` 400、`unsupported_contract_version`→`invalid_request` 400、`unsupported_operation`/`unsupported_schema_version`/`unsupported_without_authority`→`unsupported_capability` 422、`permission_denied`→403、`not_found`→404、`version_conflict`→409、`offline_activation_forbidden`→`policy_rejected` 422、`dependency_unavailable`→503 true；所有错误只输出固定枚举与安全 `request_id`（内部递增，不回显原始操作/参数），不输出异常文本、路径或敏感内容。
- **合成适配器与验收入口**：`SyntheticCoreAdapter` 复用 D03 `Workspace`（`.runtime/life-*`）、D07 合成 `items/deletions` 模型、D02 迁移清单与 D10 只读/守卫工具；适配器只读源库，结束时只清理本次工作区（`cleanup_scope="current_workspace_only"`，独立 sentinel `life-*` 工作区不被计数或删除），源库摘要前后不变。`contract_drill.py drill` 输出 `format="u-aetheria.core-contract-drill-report-v1"` JSON，4 个场景：`contract_surface_and_versions`、`scope_fields_permissions`、`activation_and_error_mapping`、`sanitization_and_source_protection`；每场景有 `passed` 与细项布尔 `checks`，报告不含原始输入/路径/敏感 sentinel，`test --json` 通过统一结构化 unittest 输出；CLI 仅接受 `drill`/`test [--json]`，不接受外部路径或额外参数；未知命令/额外参数/未知选项/未加 `allow_abbrev=False` 的缩写（如 `test --j`）均输出脱敏失败 JSON（退出码 2、stderr 为空、不回显参数原值），`--json` 长选项仍可用。
- **限制**：仅固定合成数据模型与只读合同，不实现写操作/事务幂等 Outbox/真实 HTTP/WebSocket/网络/真实 Core 适配器，不验证真实认证凭据、真实权限撤销传播或跨平台传输；`migration.preflight` 只读取 D02 固定清单/支持版本 23–25，不执行迁移；未来接入真实 Core 前须另立实现与权限/安全评审，不能把本合成合同报告当作生产 API 已冻结或已验收的证明。

## D15 数据库健康诊断、故障分类与脱敏报告

- **只读诊断流程**：复用 D10 `common_drill`（工作区路径/普通文件/无别名守卫、只读连接）、D03 `Workspace` 与 D07 合成模型。`diagnose_database()` 先对工作区范围与完整相对路径逐层 `lstat`：任何父级/目标软链接、越界组件、非目录、非普通文件或硬链接别名都在打开前拒绝，不先对完整路径 `lstat` 穿越父级软链接；随后在同一安全父目录内 `lstat` 守卫 `-wal/-shm/-journal` sidecar，拒绝 sidecar 别名，并明确拒绝已有的普通 sidecar 或 WAL header（`unsupported_journal_mode`）而不打开 SQLite，诊断范围仅支持无 sidecar 的 rollback-journal 合成库，不在源旁创建或改动任何 sidecar。通过只读 URI 连接后执行 `PRAGMA user_version/journal_mode/page_count/page_size`、`sqlite_master` 表/index 计数、`integrity_check`、`foreign_key_check`，并核对可选期望 schema 版本与表名集合（缺失只报告计数，不输出表名）。诊断全程只读，前后计算源摘要并要求 `source_unchanged=true`，不改源库、不修复/不删除。
- **故障目录与分类**：固定 `FAULT_CATALOG` 含 code/category/severity/retryable/message_key：`unsafe_workspace_path`（boundary，拒绝 `health=rejected`）、`missing_database`/`database_unreadable`（availability）、`database_locked`（availability，`retryable=true`，有界只读超时）、`invalid_or_truncated_header`/`database_corrupt`（corruption）、`foreign_key_violation`（referential_integrity）、`invalid_schema_version`/`future_schema_version`/`schema_version_mismatch`/`schema_structure_mismatch`（schema）、`source_modified_during_diagnosis`（integrity）、`unsupported_journal_mode`（unsupported，sidecar/WAL 合成范围外）。SQLite `PRAGMA user_version` 为负数时稳定分类为 `invalid_schema_version` 且保留负值元数据供严格自校验，不标健康；正常库 `health="healthy"/healthy=true/faults=[]`；异常/损坏库按上述编码分类且保持 `source_unchanged`（无法访问/拒绝时明确 `None`/拒绝状态）；外部锁只等待有界超时，释放后同库可恢复诊断。`database` 字段只含大小、页数/页大小、版本、模式、计数、完整性/外键状态、违规计数、WAL/SHM 字节、源 SHA 与源不变标志，不输出任何行内容、表列名、SQL 或异常原文。
- **脱敏诊断报告与失败保护**：报告 `format="u-aetheria.db-health-report-v1"`、`format_version=1`、`report_kind="database_health_diagnostic"`、健康/故障/检查状态/数据库元数据/`redaction`（三个严格布尔 false 标记 `raw_table_content_exported`/`absolute_paths_exported`/`sql_or_exception_text_exported` 与 `metadata_only_no_raw_content_no_paths` 策略）。`validate_diagnostic_report()` 严格校验精确顶层/嵌套字段、严格类型（拒绝布尔/浮点冒充整数、`0`/`1` 冒充布尔、非字符串枚举与不可哈希/非预期类型不抛裸 TypeError）、`YYYY-MM-DDTHH:MM:SSZ` 合法 UTC 时间、故障目录、源摘要及健康/故障/检查/数据库元数据跨项一致性（如 healthy 不得有失败检查、`source_unchanged=false`、完整性失败或外键违规；初次读失败可无摘要/`not_run`，已哈希后打开或各阶段读错误/锁可保留摘要与 `source_unchanged=true`，坏头/不支持模式可与二次摘要变化并存；故障归类与阶段检查状态严格对应），并拒绝任何 `/`、`\` 或控制字符；报告序列化及文件不得包含原始行内容、敏感 sentinel、文件名、工作区/repo/绝对路径或 SQL/异常文本。`write_diagnostic_report()` 将报告写入本次工作区 `work/diagnostic-<name>.json`：先严格校验，再以确定性暂存名独占创建 `O_EXCL` 并记录本次 fd 的 `(dev, ino)` 身份，`fsync` 后校验暂存仍是同一普通文件、无别名且内容未被篡改，再用无覆盖硬链接发布并做发布后身份/严格 JSON 复核；暂存碰撞（已有文件/目录/软链接）直接拒绝且绝不删除既有对象；暂存被替换为符号链接/硬链接/其他文件或内容被篡改时不发布，清理仅回收本次实际独占创建、身份相同且仍为无别名普通文件的暂存；发布后失败仅按同 inode 回收本次新目标，不误删已有结果或被替换目标；源库与已有报告字节不变，失败路径不留本次暂存。
- **JSON 演练入口**：`health_drill.py drill` 输出 `format="u-aetheria.db-health-drill-report-v1"` JSON，4 个场景：`healthy_diagnosis_report`、`fault_classification`、`unsafe_paths_and_failure_protection`、`sensitive_content_redaction`；每场景含 `passed` 与布尔 `checks`，顶层含 `fault_catalog`、`redaction_policy`、`cleanup`（仅本次工作区）与限制说明，不打印原始内容/路径/日志。`test --json` 输出结构化 unittest；CLI 仅 `drill`/`test [--json]`，无外部路径或命令参数，未知命令/额外参数/未知选项/缩写（如 `test --j`）均返回脱敏失败 JSON（退出码 2、stderr 为空、不回显原值），仅接受完整 `--json` 长选项。
- **限制**：仅只读合成 SQLite（D07 小模型）元数据/PRAGMA 诊断，不是修复工具、真实安装/OS 诊断器或生产监控系统；仅支持无 sidecar 的 rollback-journal 合成库，WAL/其它 journal 模式与已有 sidecar 明确列为不支持并拒绝，未验证真实库文件、加密页、损坏恢复修复、网络文件系统、Windows/跨平台锁语义或长期巡检；`database_locked` 是可重试分类但不自动重试/解锁；各阶段错误、锁与二次摘要变化的一致性仅通过测试内受控异常注入（monkeypatch 合成读连接/摘要函数，不扩展生产接口）验证，未验证真实磁盘 I/O 故障、断电或内核级损坏场景；脱敏规则针对工具固定报告结构，不替代生产日志脱敏审查。

## D16 自建 WAL 隔离一致快照诊断

- **模型与连接**：复用 D07 合成模型（`maint_meta/items/deletions`、`SCOPE_COUNT=6`、默认 12 行/作用域、每 7 项一个删除墓碑）、D15 只读诊断与 D10 公共构件。`create_wal_source()` 使用 D07 `create_synthetic_source()` 创建合成库，再由工具自己打开并保持一个写入连接，切换 `PRAGMA journal_mode=WAL`、设置 `wal_autocheckpoint=0`，在受控合成修订中提交一条未 checkpoint 数据（默认作用域 0 的 item 1 修订为版本 2，payload/updated_at 按 D07 确定性规范生成），使主文件暂不包含该修订而 `-wal` 包含它；连接由 `WalSource` 持有直至清理阶段。
- **固定读视图与隔离单库副本**：`open_wal_snapshot()` 先逐层守卫路径/别名并校验 WAL 源 authority/schema/表，随后用只读 URI 连接执行 `BEGIN` + 读取固定读事务视图；`WalSnapshotSession.capture()` 从该固定视图使用 SQLite `Connection.backup()` 复制到本工作区确定性独占暂存，规范化目标 `PRAGMA journal_mode=DELETE`，确认无 `-wal/-shm/-journal` sidecar，再用 D15 `diagnose_database()`/`validate_diagnostic_report()` 对隔离副本做只读诊断并要求 `health=healthy`、完整性/外键/结构通过、源摘要一致；发布前还以只读连接核对副本数据计数/内容摘要/版本和与固定视图完全一致，从而证明副本不是只复制主文件。最后以身份复核、无覆盖硬链接发布为 `work/snapshot-<name>.sqlite3`，发布后复核 SHA/单文件/无 sidecar。暂存创建前及 `staging_reserved` 后（SQLite 打开前）都检查暂存对应 `-wal`/`-shm`/`-journal` 任一碰撞（含符号链接/硬链接/目录）；失败清理绝不按名字删除暂存旁文件，只回收本次独立创建且身份一致的普通暂存主文件/同身份新目标，预存或注入的 sidecar 哨兵保持原样。
- **可见性与时间边界保证**：源连接与独立读写连接均为真实 SQLite 连接；固定读事务建立后，独立连接提交的修订在固定视图与副本中不可见，独立连接未提交事务的数据不可见，释放后下一轮快照可见已提交内容；测试/演练用线程事件在固定视图之后由独立连接提交，并覆盖未 checkpoint 提交、真实时间顺序与下一轮快照。`snapshot_stats()` 仅返回聚合计数/摘要/版本和，不回显原始行、ID 或内容。
- **源保护与 sidecar 区别**：快照捕获只使用只读连接与 SQLite backup，不执行 `PRAGMA wal_checkpoint`、不手改/复制源 sidecar；会话初始化后记录工具自持源主库/WAL/SHM 的 `(dev, ino)` 与普通无别名约束（要求 SHM 存在、WAL/SHM 无链接、拒绝不合适的 `-journal`），在固定视图建立后、每次哈希前及捕获期间逐次复核；哈希使用 `O_NOFOLLOW` 绑定 fd 并复核身份，防止源路径被替换后沿链接读取或快照/源指错。捕获前后分别计算绑定源主文件与 `-wal` SHA 并要求一致；快照报告明确 `checkpoint_performed=false`、`source_sidecars_manually_edited=false`、`source_main_unchanged=true`、`source_wal_unchanged=true`、`shm_policy="sqlite_shared_memory_locking_only"`（SQLite 自身读锁可触碰 `-shm`，与受控写入/WAL/主文件写入明确区分）。固定视图建立后、捕获哈希窗口开始前的独立连接提交对固定视图/副本不可见且允许（WAL 摘要可在哈希前变化）；捕获哈希窗口内（backup 前后）的并发写导致主文件/WAL 摘要变化即安全失败并清理自有暂存。源路径/父级链接/硬链接/来源 authority 不符均在打开前拒绝；D15 对直接 WAL/sidecar 的拒绝保持不变（D16 不作直接 WAL 写操作）。
- **失败、忙锁与发布保护**：`backup` 进度回调按 `backup_timeout_seconds` 截止时间检查 `SQLITE_BUSY`/`SQLITE_LOCKED`，到达截止即抛 `WalSnapshotBusyError` 终止，不无限重试；`fault_hook` 覆盖暂存创建后、备份后、发布前、发布后失败/`KeyboardInterrupt` 注入；暂存碰撞、替换为符号链接/硬链接/其他文件或内容篡改均不发布；失败仅回收本次独占创建且身份相同的普通暂存（及其自有 sidecar）或本次同身份新目标，保护源、已有快照和报告；`write_snapshot_report()` 使用相同独占身份/无覆盖发布。
- **结构化报告与入口**：快照报告 `format="u-aetheria.wal-snapshot-report-v1"`、`format_version=1`、`report_kind="wal_isolated_snapshot"`，含源保护摘要、快照摘要/行计数/内容摘要/版本和、严格校验后的 D15 诊断子报告及严格脱敏策略；`validate_snapshot_report()` 严格校验字段/类型/时间/摘要/健康标志/嵌套 D15 报告并拒绝 `/`、`\`、控制字符与任何原始/ID/路径/SQL/异常文本。`wal_snapshot_drill.py drill` 输出 `format="u-aetheria.wal-snapshot-drill-report-v1"`，4 个白名单场景 `wal_snapshot_isolation`/`d15_snapshot_diagnosis`/`source_path_and_failure_protection`/`busy_timeout_and_cleanup`；`test [--json]` 为固定结构化测试入口；CLI 仅 `drill`/`test [--json]`，错误参数（未知命令/额外参数/未知选项/缩写）返回脱敏失败 JSON（退出码 2、stderr 为空、不回显原值）且 `allow_abbrev=False`，仅接受完整 `--json`。
- **与 D17 联验**：D16 默认受控 WAL 修订遵循确定性约定（版本 2、payload 使用 revision 2、search_text 不变、updated_at 使用 revision-1 偏移）；D17 `trusted_revisions` 用同一公开约定生成外部基线 A/B，可分别验证固定快照只匹配基线 A、固定视图后的独立提交对基线 B 仍不可见，下一轮快照匹配基线 B 而不再匹配旧基线 A。
- **限制**：仅针对本工具自建的小型 D07 合成 WAL 库与本机 POSIX/Python 标准库 SQLite；不是通用 WAL 备份/修复/巡检工具，不读取真实数据库、不做真实业务或生产性能承诺；只使用固定合成模型，未验证加密页、跨平台 WAL/SHM 语义、网络文件系统、长事务/大库/OOM 压力或真实磁盘 I/O 故障；`-shm` 仅由 SQLite 自身锁管理，不声称其字节不变或人工控制；高并发场景仅验证固定快照一致性而非吞吐/SLA。

## D17 独立逻辑一致性诊断

- **独立可信基线与水位**：在同一 D07 合成模型上由规范合成生成器独立构建可信基线（不读取待诊断数据库内容），基线文件只保存格式/版本/模型/schema 版本、UTC 时间、工作区 authority 摘要、排序作用域哈希、同 ID 哈希、状态/版本/更新时间、内容/检索文本/墓碑摘要及作用域/全局水位（行数、active/deleted/deletion 计数、最大版本/更新时间），并带整体摘要校验；不存 owner/character/item_id 原文、payload、search_text、operation_id、workspace_id/nonce 或路径。`create_logical_baseline()`/`write_logical_baseline()` 独占无覆盖写基线，`load_logical_baseline()` 严格校验 JSON/类型/水位/摘要/工作区绑定（深嵌套畸形 JSON 引发的 `RecursionError` 稳定拒绝为 `baseline_invalid`）；缺失、畸形、摘要/水位篡改、跨工作区基线一律拒绝（`baseline_missing`/`baseline_invalid`/`baseline_mismatch`），不放宽为健康。**基线文件内自摘要不单独证明可信**：`create_trusted_logical_baseline()` 在可信生成时返回文件外部的预期摘要与水位，`diagnose_logical_database()` 必须显式传入 `trusted_digest`/`trusted_watermark`；缺失、类型/范围错误或与加载基线不一致（含同工作区替换为另一份自洽合法基线、改内容并重算自摘要）均拒绝为 `baseline_trust_mismatch`，绝不从待查数据或待查基线文件反推信任依据。信任锚仅来自合成生成流程的显式调用方，不引入凭据或生产策略。
- **只读诊断接口与报告**：`diagnose_logical_database(ws, db_path, baseline_path=...)` 先做与 D15 一致的逐层路径/别名/sidecar 守卫（保留直接 WAL/sidecar 拒绝，D16 规范化单库副本可通过），再只读读取 `PRAGMA user_version`、`maint_meta` 保留键、`items`/`deletions` 与 `PRAGMA integrity_check`/`foreign_key_check`，比较可信基线与水位。诊断不修复、不写源、不制定业务策略；前后校验源 SHA。输出 `format="u-aetheria.logical-consistency-report-v1"`、`format_version=1`、`report_kind="logical_consistency_diagnostic"`，`health` 固定 `healthy`/`inconsistent`/`rejected`，内含固定故障目录、严格枚举/类型 `checks`、`database` 聚合计数/水位/物理检查/源摘要、`baseline` 摘要元数据及严格 false 脱敏标志；`validate_logical_report()` 严格校验字段类型/UTC 时间/枚举/健康标志/故障-计数-检查-基线元数据一致性/序列化无 `/`、`\`、控制字符，不抛裸 `TypeError`；不输出原始值、ID、SQL、路径、密钥或异常文本。`write_logical_report()` 以独占暂存/身份复核/无覆盖硬链接发布，失败/中断/替换/篡改只回收自有对象并保护源和已有结果。
- **固定分类与关键不变量**：`FAULT_CATALOG` 固定 code/category/severity/retryable/message_key：边界 `unsafe_workspace_path`/`unsupported_sidecar`；基线 `baseline_missing`/`baseline_invalid`/`baseline_mismatch`/`baseline_trust_mismatch`；观测校验 `malformed_observation`；可读性 `database_unreadable`；权威/模型版本 `authority_mismatch`/`model_version_mismatch`；作用域 `scope_mismatch`/`scope_isolation_violation`（同 ID 跨作用域内容混用/错域）；行 `row_missing`/`row_unexpected`；水位/版本 `watermark_mismatch`/`version_regression`/`version_divergence`；墓碑 `tombstone_mismatch`/`tombstone_orphan`/`resurrection`/`deletion_residue`；内容 `data_mismatch`/`search_text_mismatch`；源保护 `source_modified_during_diagnosis`；物理检查 `physical_check_failed`（仅标记 SQLite `integrity_check`/`foreign_key_check` 异常，不在逻辑检查之前短路；物理正常时仍独立检测逻辑损坏）。观测行先做严格类型/范围/状态/键唯一性校验：`item_id`/`version`/`updated_at`/`deleted_at` 必须是范围内严格整数（绝不 `int()` 强转分数/文本），标识与文本必须为严格 `str`（BLOB/畸形文本拒绝），`items` 与 `deletions` 各自重复键（含墓碑）拒绝，错误稳定拒绝为 `malformed_observation` 且报告自身可校验/可发布、不回显原值；`items` 以“作用域哈希 + 同 ID 哈希”复合键对照，确保同 ID 不同作用域互不混淆；墓碑同时检查删除项/活跃项与 `deletions` 双向关联、删除元数据、孤儿墓碑、复活及删除残留（基线 active→观测 deleted 有残留只计 `deletion_residue` 一次）；版本按行和每作用域/全局水位检查回退/发散；数据与 `search_text` 分别比对内容摘要与空值形状；正常 D07 合成数据无误报，物理 `integrity_check`/`foreign_key_check` 正常时仍能识别逻辑损坏。
- **基线缺失/不匹配拒绝**：无基线、畸形/深嵌套/重复键 JSON、错版/错模型/错 schema、类型冒充（布尔/浮点冒充整数）、水位或摘要篡改、作用域/项排序/状态摘要不一致、路径链接/越界均返回 `rejected` 并输出固定拒绝码；跨工作区基线比较 authority 摘要拒绝为 `baseline_mismatch`；同工作区替换合法基线或改内容重算自摘要但缺少/不匹配外部 `trusted_digest`/`trusted_watermark` 拒绝为 `baseline_trust_mismatch`；数据库版本/模型格式变化为 `model_version_mismatch`，authority 变化为 `authority_mismatch`，作用域集合或同 ID 隔离错配分别归类，不误报健康；物理检查结果只作为只读信息保留并单独以 `physical_check_failed` 标记，不用作掩盖逻辑故障的门禁或替代逻辑不变量检查。
- **D16 隔离快照联验**：D17 直接对 D16 原始 WAL 源诊断时仍拒绝 `unsupported_sidecar`；对 D16 发布的单库副本可正常诊断。测试/演练用 D16 固定快照与独立连接提交，分别用基线 A（预期首条 WAL 修订）和基线 B（预期后续独立提交）对照：固定快照匹配 A、拒绝 B；快照后独立提交对固定视图不可见；下一轮 D16 快照匹配 B、不再匹配 A，且所有诊断报告均无原始内容/ID/路径/SQL/异常。
- **JSON 演练与入口**：`logical_consistency_drill.py drill` 输出 `format="u-aetheria.logical-consistency-drill-report-v1"`，4 个白名单场景 `baseline_healthy_and_watermark`/`logical_corruption_with_physical_ok`/`baseline_rejections_and_version_scope`/`d16_snapshot_logical_handoff`；顶层含 `fault_catalog`、脱敏策略、仅本次工作区清理与限制。`test [--json]` 为固定结构化测试入口；CLI 仅 `drill`/`test [--json]`，未知命令/额外参数/选项/缩写均脱敏失败 JSON（退出码 2、stderr 为空、不回显原值）并 `allow_abbrev=False`。
- **限制**：仅在固定 D07 合成模型（无 FTS5 虚拟表，检索文本指 `items.search_text`）与可信合成基线上验证，不是通用业务规则引擎、生产数据校验/修复器或策略决策器；不验证真实 schema/迁移、真实角色/核心策略、FTS5 索引字节、加密库、跨平台锁或真实数据库；基线生成器与信任锚（由可信生成阶段在文件之外显式持有的预期摘要/水位）仅属于本工具合成流程的信任边界，诊断不从待查基线文件或待查数据库反推信任依据，不在诊断内自动修复或重新生成，也不引入凭据或生产策略；物理完整性检查仅作信息保留，不替代 SQLite 自身检查，也不宣称逻辑报告可替代生产故障恢复。

## D18 FTS5 内部完整性与真实 MATCH 一致性诊断

- **范围与依据**：补足 D17 只检查 `items.search_text`、D09 主要比对虚拟表行的缺口。固定复用 D07 合成模型与 D09 `items_fts USING fts5(owner_id UNINDEXED, character_id UNINDEXED, item_id UNINDEXED, token_text, tokenize='unicode61')`：活跃项建立索引行，删除项不在索引中。D18/D19 共用严格固定模型校验（规范 DDL 精确匹配含全部 UNINDEXED/tokenize、精确列序与 shadow 表集合），取消 UNINDEXED、改 tokenizer、增删列或缺失 shadow 表均拒绝，不使用宽松 SQL 子串匹配。D18 同时接受 D17 基线文件与**文件外可信摘要/水位**（`baseline_digest`/`baseline_watermark`）以及工具在可信生成阶段从规范合成模型独立计算的 FTS 预期模型（`expected_rows` 为作用域哈希+同 ID 哈希+token 摘要排序列表，`queries` 为固定查询集每项预期结果集多集摘要/计数/是否零召回，`expectation_digest` 整体摘要；不含原文/ID/路径）。诊断不从待查数据库或待查基线反推信任。固定查询集覆盖 6 作用域、每项同 ID 跨作用域、作用域+同 ID、作用域+kind、以及每作用域与全局已删 item 的零召回查询（标准默认 12 行/7 删除间隔下为 108 个查询、7 个删除零召回查询）。预期结果集按 unicode61 词元化语义从可信 search_text 推导，实际执行真实 `WHERE items_fts MATCH ?` 并验证每项结果集合（排序多集摘要+计数，不是只比数量或 `SELECT` 虚拟表行）。
- **分类与覆盖**：固定故障目录：边界 `unsafe_workspace_path`/`unsupported_sidecar`、可读性 `database_unreadable`、基线 `logical_baseline_rejected`/`fts_expectation_invalid`、观测 `malformed_observation`、能力 `fts5_unavailable`、索引表 `fts_table_missing`/`fts_schema_mismatch`、业务逻辑 `business_logic_error`、索引 `index_row_drift`/`deleted_recall_leak`/`inverted_index_mismatch`/`inverted_index_integrity_failed`、完整性检查不可完成 `fts_integrity_check_incomplete`、完整性 `source_modified_during_diagnosis`。`logical` 摘要剔除 D17 的物理检查噪声后区分业务逻辑不一致；`index_row_drift` 统计缺失/旧词或跨域 token/额外/重复行；`deleted_recall_leak` 统计预期零召回查询命中数；仅当虚拟表逻辑行集与可信预期完全一致而真实 MATCH 结果仍错时记 `inverted_index_mismatch`；仅 MATCH 错误或隔离副本 integrity-check 明确返回损坏标记时才记 `inverted_index_integrity_failed`；隔离副本创建/打开/读写失败、busy/locked、普通 I/O/其他非损坏 SQLite 错误、行读取失败或清理碰撞记 `fts_integrity_check_incomplete`（`fts_integrity_check="incomplete"`、`fts_internal_integrity="not_run"`、`query_unavailable_count`/行检查状态反映未完成），绝不误报损坏或健康。零召回检查状态严格区分：模型无删除查询 `skipped`；存在零召回查询但全部未执行成功 `not_run`；部分错误/失配/命中泄漏 `fail`（有泄漏才加 `deleted_recall_leak`）；全部执行且零命中 `pass`；报告数据库新增 `query_unavailable_count`/`deleted_observed_count`/`deleted_query_error_count`/`deleted_query_mismatch_count` 并对账。测试/演练实际覆盖正常（66 行/108 真实查询`healthy`）、缺失行、旧词、额外行、重复行、跨域 token、已删召回、仅业务逻辑 payload 损坏而 FTS 正常、倒排 shadow 段损坏（普通 `SELECT` 仍返回 66 行但 MATCH 108 条报错、`deleted_zero_recall` 不判过且 integrity-check 失败）、docsize shadow 损坏（SELECT 与 MATCH 均看似正常，仅内部 integrity-check 捕获，证明内部检查非空测）、无删除查询模型健康但零召回 `skipped`；同时覆盖可信基线同工作区替换、预期篡改、畸形观测、直接 WAL/sidecar、路径链接与报告发布失败保护。
- **隔离副本、源摘要链与失败安全**：源库只读，普通 SELECT/MATCH 均在只读连接；`FTS5 INSERT('integrity-check')` 等可能写入的命令只对工作区内一次性独占隔离目录中的副本执行，`mkdtemp` 前先拒绝 `ws.root`/`ws.work_root` 符号链接、非目录、非直接子目录或 realpath 不一致的危险父目录；`mkdtemp` 返回非空既有/碰撞目录时保持其中所有项原样并判 incomplete；安全复制后退出清理只按记录的副本 inode 身份移除本次副本，sidecar 仅在由本次连接产生且为普通无别名文件时移除，未识别项/碰撞项绝不无条件 unlink；清理失败（含遗留碰撞项）判 incomplete 而非健康/损坏；不改源库、不自动 rebuild/optimize/修复。源摘要按检查前初始摘要 → D17 返回的 `database.source_sha256`/`source_unchanged`/源修改故障 → D17 后复核 → FTS 读取/查询后复核 → 隔离检查后最终复核串接；任一阶段不一致或摘要读取失败都保持 `source_modified_during_diagnosis`、`source_unchanged=false`、检查 fail、报告保留初始摘要且绝不健康，不再用后者覆盖前者。无 FTS5 能力时明确返回 `health="unsupported"`、`fts5_unavailable`、`fts5_capability="fail"` 且所有 FTS 检查 `not_run`，绝不把未运行判为通过；演练以受控能力标记模拟验证该负向分支。报告严格校验字段/类型/UTC 时间/健康-故障-检查-数据库-逻辑摘要一致性/脱敏标记且无 `/`、`\`、控制字符/原文/ID/SQL/路径/异常；`write_fts_report()` 独占暂存/身份复核/无覆盖发布，失败仅回收自有暂存或同身份新目标；源与已有报告保持原样。
- **中英文混合 unicode61 与作用域隔离专项**：独立专项不扩展通用 ASCII 预期器/分词/产品语义，固定 3 个作用域×5 项合成语料（S0 item3 已删除，S1 item3 以同 item_id 和独有词仍可见）与 40 条手写期望查询（6 条零召回；期望总结果数 46），全部用只读连接及真实绑定参数 `WHERE owner_id=? AND character_id=? AND items_fts MATCH ?` 过滤后比较完整结果多集/重复。覆盖连续汉字整体（`记忆花园`、`你好世界`、`北京上海`）与非任意子串（`记忆`/`花园`/`你好`区分整词与标点/空格分隔出的独立词元）、混合标点与空格/连字符分隔（`记忆，花园`、`hello-world`、`北京 上海`）、英文大小写与变音符号（`HELLO`、`Café`/`cafe`/`CAFÉ`、`naïve`/`NAIVE`）、短语与前缀（`"记忆 花园"`、`"记忆 中间 花园"`、`"hello world"`、`hel*`）、相同词/相同 item_id 跨作用域隔离、S0 已删除而 S1 仍可见及明确零召回。构造并验证反例：同数量错 ID（S0 `记忆花园` 结果由 `[1]` 换成 `[4]`，期望/实际数相同）、错域搬移行（S1 行移入 S0 导致跨作用域/已删召回失败）、已删残留（S0 item3 FTS 行重现）、重复结果、倒排损坏导致 MATCH 报错（`query_error_count>0`、`zero_observed_count=0`，不得当零命中）及无 FTS5 能力（`unsupported` 不判过）；并拒绝危险/外部路径。专项报告严格校验字段/类型/计数/一致性/脱敏，仅输出计数/布尔/摘要，无原始文本/ID/路径/SQL/异常，源与案例只读不变；生成/诊断不触碰产品 schema/策略。演练场景 `mixed_unicode61_scope_isolation` 返回全部布尔检查与脱敏诊断计数。报告校验锁定固定手写总量（`query_count=40`、`zero_query_count=6`、`expected_rows_total=46`），严格核对观测/错误/失配/重复/越域/零命中计数与检查项及健康状态，拒绝改小查询或行总数、虚假零命中、全部通过却改报 `inconsistent`，同时保持失败/不完整/拒绝报告可校验。
- **JSON 演练与入口**：`fts_diagnostic_drill.py drill` 输出 `format="u-aetheria.fts-diagnostic-drill-report-v1"`，5 个白名单场景 `healthy_fts_consistency`/`business_logic_and_index_drift`/`inverted_corruption_with_select_ok`/`trust_source_and_capability_safety`/`mixed_unicode61_scope_isolation`；每场景 `passed` 与细项布尔 `checks`，顶层含 `fault_catalog`、脱敏策略、仅本次工作区清理与限制。`test [--json]` 为固定结构化测试入口；CLI 仅 `drill`/`test [--json]`，未知命令/额外参数/选项/缩写均输出脱敏失败 JSON（退出码 2、stderr 为空、不回显原值）且 `allow_abbrev=False`。
- **验收**：`d18` 已纳入 `list`/`test`/`drill`/`accept` 必需组与计数校验（13 测试/5 独立命名场景；完整 `accept` 含 360 测试、98 场景与 120000 行基准，保留原 209 测试/68 场景与 D10–D19 185 测试/61 场景，由独立干净提交复验）；专项自测须用 `python3` 与 `python3.12` 以 `-B -W error` 运行 `data_integrity.py test d18`、`drill d18`，并核对源/基线/已有报告不变、隔离目录清理完成。
- **限制**：确证损坏/无法完成检查的分类依据本机 SQLite/FTS5 固定错误标记且保守区分（未识别错误归 incomplete，不冒判损坏）；混合专项仅验证固定 3 作用域/5 项语料与 40 条手写期望，不证明通用中文/Unicode 分词或 FTS5 查询计划/排序语义，且不改变既有 ASCII 预期器；仅固定 D07/D09 unicode61 小型合成模型与本机 Python 标准库 SQLite FTS5；未验证真实业务 FTS5 配置、自定义 tokenizer、外部内容表/contentless 表、FTS5 虚拟表多列/BM25 排序、真实大索引、并发写/损坏恢复或 FTS5 重建修复；隔离副本 integrity-check 只用于发现损坏且丢弃副本，不恢复源库；内部完整性行为依赖本机 SQLite 版本（双 Python 均 3.54.1），不同 SQLite 版本的 FTS5 shadow 结构/错误行为未验证；信任锚仍仅来自合成可信生成阶段的显式调用方，不引入凭据或生产策略。

## D19 WAL 事务崩溃原子性演练

- **两代可信模型与固定事务**：复用 D07/D17/D18 与 D16/D07 合成模型。代 A 为 `deleted_every=0` 的 72 活跃行（无墓碑、无 FTS 删除）；代 B 由合法合成生成器 `deleted_every=7`、受控修订与可检索文本修订定义：作用域 0 item 1 更新为版本 2/payload rev2/search_text `activeitem1 scope0 revisedtoken`（移除 `kindmemory` 以改变真实 MATCH 结果集合），作用域 1 item 2 更新为版本 2/payload rev2，所有 6 个作用域 item 7 逻辑删除（`items` 置 deleted/version2/payload/search 空、`updated_at` 规范值，写入 6 条 `deletions` 墓碑且无重复）并同步更新/删除对应 `items_fts` 行。A/B 各自有独立 D17 外部可信基线与 D18 FTS 预期（`expected_index_rows` 72/66，删除零召回查询 0/7）。事务固定步骤：更新两条活跃 item → 同步 FTS 两条 → 逻辑删除 item7 并写墓碑 → 删除 FTS item7 行 → COMMIT。
- **固定子进程与崩溃点**：同一模块通过固定入口（无 CLI 参数、无外部路径/任意命令；仅父进程设置受控环境：工作区根、白名单 `case_id`、固定 crash point）启动子进程；子进程 `Workspace.open` 严格校验清单/authority，逐层守卫 `work/cases/case-<id>/synthetic.sqlite3` 无链接/硬链接、主库与 `-wal/-shm` 普通无别名且无 `-journal`、WAL header 有效、`maint_meta` 与工作区一致、严格固定 FTS5 schema 有效且初始状态确为完整代 A（72 活跃、0 删除/墓碑、72 FTS 行、全部作用域行/索引逐字段与规范生成器一致）；任何校验失败静默退出码 64、无 marker、无写入。崩溃点固定 7 个：`after_begin`、`after_item_update`、`after_fts_update`、`after_tombstone_insert`、`after_fts_delete`、`before_commit`（均在 `BEGIN IMMEDIATE` 事务内）、`after_commit`（`COMMIT` 成功返回后）；子进程在对应点以 `O_EXCL` 写并 `fsync` 固定安全 marker 文件后立即 `os._exit(73)`，不调用正常关闭/回滚/仅抛异常；父进程校验退出码、marker 内容、无 stdout/stderr 及实际 DB 状态，证明真正到达故障点而非空测。
- **WAL 未 checkpoint 证明与 A/B 校验**：父进程先在本工作区 `work/cases/case-<id>` 独占创建自我持有的牺牲 WAL 副本（复制基准源后开启 WAL、`wal_autocheckpoint=0`、保持 keeper 连接打开，记录主文件/WAL 摘要）；不写基准源。`after_commit` 要求 marker `commit_returned=1`、主文件 SHA 与事务前一致、WAL 文件存在且增长（`wal_uncheckpointed_commit=true`），证明提交已在 WAL 但未 checkpoint；COMMIT 前各点要求旧态回滚且主文件不变、WAL/SHM 存在。父进程用 D16 `capture_wal_snapshot` 从固定只读视图生成隔离单库快照（规范化 DELETE）——D17/D18 直接 WAL/sidecar 拒绝边界保持不变，仅 D16 隔离快照交给 D17+D18——分别对独立可信 A/B 基线与 FTS 预期诊断：COMMIT 前所有点 D17/D18 均为 A `healthy`、对 B 均 `inconsistent`；`after_commit` 为 B `healthy`、对 A 均 `inconsistent`；并核对预期 FTS 查询集全部通过、删除零召回、无索引漂移、墓碑查询无重复（`duplicate_tombstones=0`）、无跨作用域误伤。报告 case 严格校验字段/类型/枚举/marker/commit/A/B/health/计数/check 一致性及无原文/ID/SQL/路径/异常。
- **完整代 A 前置校验、最小环境与安全清理**：子进程在任何写事务/写入之前先用只读连接核查全部预期源 A：`maint_meta` 精确 3 行键值与 authority、`user_version/schema`、D18/D19 共用严格固定 FTS schema（含全部 UNINDEXED/tokenize/列序/shadow 表）、全部 6 作用域×12=72 条 `items` 各字段与规范生成器完全相等、`deletions` 为空、`items_fts` 全部 72 条索引行及 token_text 完全相等（重复/额外/缺行/别作用域单点损坏/假墓碑/移除 UNINDEXED 均拒绝）；只读校验在 keeper 场景不触碰主库/WAL，校验失败静默退出无 marker/无写入，冷场景只清理由本次只读验证新建的普通 WAL/SHM sidecar。父进程仅以固定最小环境白名单启动子进程（不继承父进程凭据/路径等额外变量），子进程拒绝未允许环境键；无外部路径/命令参数。D18/D19 失败清理只回收有身份证据的本次对象：D19 case 目录清理只删除与创建时 `(dev,ino)` 一致的普通主库、已记录 inode 的 WAL/SHM、内容符合自有格式的 marker；未识别文件、碰撞项、外部硬链接、被替换链接或未知 sidecar 一律保留并返回清理失败（不使报告健康），保护已有文件/其他工作区。
- **重试、幂等、冷重开与反例**：保留现有七点（父 keeper 存活）场景：重试场景先崩溃于 `before_commit` 并验证旧态 A，再在同一牺牲副本以普通固定事务提交代 B，验证 B 健康且对 A 不一致；以两次独立 D16 快照/重开验证 B 状态与快照摘要/内容摘要/FTS 查询摘要一致、主文件与 WAL 未因只读重开改变，旧快照重复诊断可重复；基准源与已有 sentinel 结果字节不变。新增无 keeper 冷重开场景：工具自建副本经初始化连接切 WAL 后干净关闭（无任何 keeper/sidecar），写子进程作为最后连接在 COMMIT 前或 COMMIT 成功后立即 `os._exit`；父进程在首次重开任何 SQLite 连接前只做文件级核对 marker、主库 SHA 未变、WAL/SHM 普通存在（COMMIT 后 WAL 字节 >0 证明未 checkpoint 提交），随后首次以 D16 快照+D17/D18+真实 MATCH 校验旧 A 或新 B，再次重开/快照一致且主库/WAL 未因只读重开改变。冷 COMMIT 前验证旧 A 后执行真实写重试提交 B（区分回滚后重试）；冷 COMMIT 后只将再次打开/重复读取视为读幂等，并单独尝试重复写代 B 事务：安全拒绝（已删除目标非 active）、回滚、状态与查询摘要保持 B 不变（不把重复读取等同写重放，也不假设重复写天然幂等）。非原子拆分反例把步骤 1–2 单独提交而拆分删除/墓碑与 FTS 删除，D17/D18 对 A 与 B 均 `inconsistent` 且 B 视角捕获已删召回与索引行漂移。子进程固定入口测试非法 root/crash point、case 链接、非 A 态拒绝且无 marker/输出；父进程对子进程超时有界（5s，`TimeoutExpired` 归类脱敏错误）；所有失败不泄露路径/原始异常。
- **长读事务阻塞 checkpoint 与恢复专项**：在工具自建牺牲 WAL 副本上用独立真实连接固定旧读者 A 代快照（`BEGIN`+读 A：72 active/0 deleted/0 deletion/72 FTS、item7 active 可检索、item1 rev1/无 revisedtoken），再由既有子进程 `after_commit` 提交 B 并非正常退出；旧读者仍见 A（72 active、item7 active 且 `scope0 AND activeitem7` 命中），新读者见 B（66 active/6 deleted/6 墓碑/66 FTS、item7 deleted 零召回、`revisedtoken` 命中）。随后在已绑定 `_create_wal_case` handle 的 keeper 上实际执行 `PRAGMA wal_checkpoint(TRUNCATE)`（不新建可创建库的连接）：helper 仅接受本轮 handle，复核工具工作区及父级目录无链接、case 路径/目录身份、main 与 WAL/SHM 现有身份、keeper 绑定与 authority，并在 `fault_hook` 返回后、执行前再次完整复核；`timeout` 设置 `busy_timeout=250ms` 作为 SQLite 等锁限制，2s 只是 SQLite 调用返回后的耗时验收阈值（不强制中断同步 SQLite 调用）。实测返回 `busy=1`、WAL 帧 log>0、checkpointed 为合法 0..log 且 <log、WAL 字节/帧保持未截断且主文件不变；先以受控 `KeyboardInterrupt` 注入中断检查点尝试，证明确实清理连接、旧/新读者及 WAL 不变且可重试。释放旧读者后真实重试 checkpoint 必须严格返回 `0/0/0` 且 WAL 字节截断为 0；无效帧（如 `busy=1,log>0,checkpointed=-1`、成功帧非 0/0/0）一律拒绝；再用 D16 快照+D17/D18 独立 A/B 与真实 MATCH 校验 B 健康/A 不一致、无业务行/墓碑/索引丢失、删除零召回且无重复墓碑；关闭包括 keeper 在内的全部连接后以新连接重新打开确认 B、真实 MATCH/删除结果与无残留写锁（`BEGIN IMMEDIATE;ROLLBACK` 成功）。保护基准源/基线/已有结果并清理自有副本；helper 严格校验超时参数、对 SQLite/OS 错误脱敏为固定安全异常，不改变 D16/D17/D18 只读工具 checkpoint 禁令；专项回归覆盖合成工作区路径错配、别名替换（符号链接/硬链接/新 inode 替换）拒绝且数据不变。演练场景 `reader_blocks_checkpoint_recovery` 返回布尔检查与脱敏 checkpoint 计数摘要。
- **JSON 演练与入口**：`wal_crash_drill.py drill` 输出 `format="u-aetheria.wal-crash-drill-report-v1"`，6 个白名单场景 `crash_precommit_old_state`（6 个 COMMIT 前点）/`crash_after_commit_new_state`/`retry_reopen_idempotence`/`non_atomic_split_and_safety`/`cold_reopen_and_write_replay_boundary`/`reader_blocks_checkpoint_recovery`；含 `status`、场景细项布尔 `checks`、经严格校验的脱敏 case 报告、`redaction_policy`、`cleanup`（仅本次工作区）与限制说明（明确 `os_exit_process_crash_not_power_loss_or_kernel_crash`）。`test [--json]` 为固定结构化测试入口；CLI 仅 `drill`/`test [--json]`，错误参数脱敏且拒绝缩写，无外部路径/命令参数。
- **验收**：`d19` 已纳入 `list`/`test`/`drill`/`accept` 必需组与计数校验（13 测试/6 独立命名场景；完整 `accept` 含 360 测试、98 场景与 120000 行基准，保留原 209 测试/68 场景与 D10–D19 185 测试/61 场景，由独立干净提交复验）；专项自测须用 `python3` 与 `python3.12` 以 `-B -W error` 运行 `data_integrity.py test d19`、`drill d19`，并核对基准源/基线/已有 sentinel 不变、case 目录与工作区清理完成。
- **限制**：明确为 `os._exit` **进程崩溃**，不是断电、机器掉电、内核崩溃、文件系统/磁盘缓存丢失、fsync 失败或存储设备故障模拟；长读事务 checkpoint 专项固定单旧读者/单次 TRUNCATE，`busy_timeout=250ms` 才限制 SQLite 等锁，2s 仅为返回后耗时验收阈值不强制中断调用，不覆盖多读者、自动 checkpoint 策略、并发写公平性或真实文件系统级锁故障；重复读/重开幂等不等同写重放，重复写事务明确被拒绝而非宣称业务写幂等；SQLite `COMMIT` 返回成功仅代表进程/OS 可见的 WAL 提交，不证明介质持久性；仅本机 POSIX/Python 标准库 SQLite、D07 小型合成模型、单写者/固定 7 个崩溃点与固定 A/B 两代，不是随机时序扫描器、压力测试或真实业务事务验证；不能替代真实断电/故障注入、WAL 恢复损坏/加密/网络文件系统测试；不自动修复、不回写源库、不修改应用 schema/迁移/策略；报告与 case 仅合成流程信任边界。

## D20 WAL 多读者分代快照与检查点推进

- **范围与依据**：复用 D07 合成模型、D16 隔离快照、D17/D18 独立可信基线与 D19 自建牺牲 WAL 副本/来源身份守卫。固定三代：A 为 72 活跃/0 墓碑/72 FTS；B 沿用 D19 代 B（66 活跃/6 已删除/6 墓碑/66 FTS，作用域 0 item1 v2 且 `revisedtoken` 可检索、六个作用域 item7 deleted 零召回、作用域 1 item2 v2）；C 在 B 基础上固定修订作用域 0 item1→v3、作用域 1 item2→v3、作用域 2 item3→v2，并在三个作用域写入 `genctoken`，仍为 66 活跃/6 删除/6 墓碑/66 FTS 且 item7 不可检索。A/B/C 各有独立 D17 逻辑基线与 D18 FTS 预期，不从待查视图反推信任。
- **真实分代读视图**：在牺牲副本上以独立真实连接固定 A 代读事务后才提交 B，固定 B 代读事务后才提交 C；同时保持 A/B/C 三个只读视图。逐代核对完整内容版本（item1/item2/item3 v1→v2→v3、跨作用域同 ID 版本不同）、deleted/tombstones/重复墓碑、FTS 行数及带 owner/character 绑定的真实 MATCH（`activeitem7`、`revisedtoken`、`genctoken`、作用域+tokens）；三代互不串读，提交 C 后 A 仍全 A、B 仍全 B、C 见 C。
- **真实 PASSIVE/TRUNCATE 边界与释放**：不模拟检查点结果。使用 handle 绑定的 keeper 执行 `PRAGMA wal_checkpoint(PASSIVE)`，解析 WAL 帧（校验头 magic/page 大小/帧长）核对帧数；A+B+C 都在时 PASSIVE checkpointed=0；先释放最老 A 后推进到 B 读标记边界（>0 且 <总帧数，主文件改变但 WAL 帧保留）；再释放 B 后推进到总帧数；期间仍被读者阻塞时 TRUNCATE 返回 busy=1 且保留 WAL 帧；最后释放全部读者后 TRUNCATE 严格返回 0/0/0、WAL 帧/字节截断为 0。另在独立副本验证乱序先释放较新 B 而保留较老 A：PASSIVE 仍停在 0（不能越过更老读者）且 TRUNCATE busy；释放 A 后才推进并最终 0/0/0。关闭包括 keeper 在内全部连接后新只读连接重开 C，经 D16 快照+D17/D18 核验 C healthy、A/B inconsistent、66 行/6 墓碑/无重复/删除零召回/查询全执行零错误。受控 `KeyboardInterrupt` 注入检查点尝试中断后主库/WAL/三读者视图不变且可重试；源、基线与已有 sentinel 保护，清理仅回收本次自有身份对象（碰撞 sentinel 保护并重试成功）。
- **自动 checkpoint 开/关真实对照**：独立牺牲副本使用连接级阈值：off 保持 `wal_autocheckpoint=0`，on 设置为 1；同样提交代 B 且不调用任何手动 checkpoint。验证 off 主文件摘要不变、WAL 帧存在、只读新连接见 B；on 主文件摘要真实改变（自动 checkpoint 写主库）且只读新连接见 B；用 `immutable=1` 只读主文件证据确认 off 主库仍为 A（72 活跃/0 删除/v1/item7 active）而 on 主库已是 B（66 活跃/6 删除/v2/item7 deleted/`revisedtoken` 可检索），且正常只读连接在两副本均见 B。仅对照连接阈值效果，不制定生产策略。
- **写入绑定、前代顺序与报告**：新增代提交/PASSIVE/TRUNCATE/自动 checkpoint 设置/WAL 帧读取/只读打开均只接受本轮 `_create_wal_case` 签发 handle，复核工具工作区及父级无链接、case 路径/目录身份、main 与 WAL/SHM 身份、keeper 绑定与 authority，拒绝裸路径、复制/替换/cold/别名 handle 且不改变数据。B 写入前要求当前为完整 A、C 写入前要求完整 B（事务内再核验），拒绝 C 直接跳代、重复 B/C 与异常半态；B 调用 D19 事务及 C 自身事务在任何异常/`KeyboardInterrupt` 下均回滚，注入中途失败/中断后无半写、无残锁、已提交状态不变且可重试。`run_wal_generational_drill` 仅跟踪本次实际创建的 workspace 路径并核实其移除，不枚举/探测/删除 `.runtime` 下无关 `life-*`（测试在完整 drill 与异常路径并行放置独立 sentinel 工作区确认不受影响）。报告严格校验字段/类型/场景检查/计数/状态/清理与脱敏；summary 按字段区分 bool/int 并核验成功报告关键值/关系（自动开关主库变更、immutable/normal 行数、CLI 帧边界与 66/6/6/66 等），固定 limits 完整匹配；失败模板与真实失败仍可校验且不回显；无原文/ID/路径/SQL/异常；CLI 仅 `drill`/`test [--json]`，错误参数脱敏且拒绝缩写。
- **JSON 演练与验收**：`wal_generational_drill.py drill` 输出 `format="u-aetheria.wal-generational-checkpoint-report-v1"`，3 个必需命名场景 `generational_views_and_ordered_checkpoint`/`out_of_order_reader_release_guard`/`autocheckpoint_off_on_contrast`，场景含 `passed`、布尔 `checks` 与脱敏 `summary`；`test [--json]` 固定入口。`d20` 纳入 `list`/`test`/`drill`/`accept` 必需组与计数（12 测试/3 场景）；双 Python `-B -W error` 专项与完整 `accept`（360 测试/98 场景/120000 行基准，保留原 209 测试/68 场景及 D10–D19 185 测试/61 场景）验证。
- **限制**：仅固定 D07 模型、3 个固定代/3 个读者、单个 SQLite 本机版本与固定 PASSIVE/TRUNCATE 时序；不证明通用并发调度、busy 等待公平性、生产自动 checkpoint 策略、真实断电/内核/网络文件系统或性能 SLA；不向 D16–D19 只读模块开放写入检查点；报告与 case 仅合成流程信任边界。

## D21 WAL 多写者冲突与安全重试

- **范围与依据**：复用 D19 固定 D07 合成模型、A/B 两代可信基线与自建牺牲 WAL 副本 handle；不改变 D16–D20 只读/工具边界。真实两个独立 `mode=rw` 写连接由 handle 绑定创建（校验 handle 工作区/父级无链接/目录与 main/WAL/SHM 身份/keeper 绑定/authority、连接 `database_list` 主库路径与 WAL 模式），拒绝裸路径、外部连接和基准源。
- **真实扩展码冲突**：连接级 `busy_timeout=250ms`，W1 持有 `BEGIN IMMEDIATE` 时 W2 真实等待并收到 `sqlite_errorcode=5`/`sqlite_errorname=SQLITE_BUSY`（不按错误文本猜测），记录耗时作事后验收上界（<=2s），W2 无事务/无写入；W1 回滚后 W2 重试取得写锁成功。旧读视图升级：旧写连接持有 A 读事务，另一真实写连接提交 B 后旧连接仍读 A；旧连接尝试写（UPDATE）真实收到扩展码 `sqlite_errorcode=517`/`SQLITE_BUSY_SNAPSHOT`，事务保持到显式回滚；回滚后重读见 B，失败写无半写。
- **有限受保护重试与真实重读负例**：仅在真实 BUSY 冲突后通过回调释放锁/回滚旧事务并重新读取，且固定 A→B 计划的所有受影响行/FTS/墓碑与期望 A 状态逐字段匹配时才重试；提交前拒绝陈旧覆盖（版本/状态不符）、重复写（已处目标 B 或版本相同）与删除复活（deleted item 被更新/FTS 重现），拒绝后 B 完全不变且墓碑无重复。覆盖重试成功（真实 busy 一次→释放锁→重读 A 匹配→重试提交 B）、预算耗尽（2 次真实 busy 后 `RetryBudgetExhaustedError`，无事务/无半写，释放后可另行重试）、取消（busy 后取消立即停止且无半写）与中途失败（更新 items/FTS 后注入失败→回滚恢复完整原状态→再重试成功）。新增真实重读负例：第一次 busy 后、下一次取锁前由另一真实写连接分别提交冲突新版本（作用域 0 item1 v2 + 竞争 token + FTS）或冲突删除（全部 item7 + 墓碑/FTS 删除）；重试在 `BEGIN IMMEDIATE` 内重读必须拒绝（`StaleWriteConflictError`），竞争者结果完整保留、无 W2 半写、无残锁，跨作用域同 ID 与真实 MATCH 正确。`_guarded_item_update` 在同一写事务内额外核验目标无删除墓碑且 FTS 行与活跃行 search_text 精确一致，异常组合拒绝且不盲改；版本必须是 SQLite int64 范围内的正整数（越界固定错误不回显原值），写中途异常/中断回滚 items 与 FTS 且不回显原始值。
- **最终独立核验、并发竞争与保护**：D16 隔离快照+D17/D18 验证 B healthy、A inconsistent、66 FTS 行/6 墓碑/查询零错误/删除零召回；直接核对作用域 0 item1 v2 正确 payload/search、作用域 1 item2 v2、作用域 0 item2 与作用域 1 item1 保持 v1 的跨作用域同 ID 隔离、6 个 item7 全 deleted v2、每作用域恰一墓碑无重复、真实绑定 MATCH（`revisedtoken` 1、`activeitem7` 0、`activeitem1` 1、`activeitem2` 1）。关闭 keeper 后重开只读连接一致，独立写探针 `BEGIN IMMEDIATE;ROLLBACK` 成功确认无残留锁；源、基线、已有 sentinel 与自有清理保护。`run_wal_conflict_retry_drill` 仅跟踪本次实际创建的 workspace 路径并核实移除，不枚举/探测/删除 `.runtime` 下无关 `life-*`（完整 drill 与异常路径测试放置独立 sentinel 工作区确认不受影响）。报告严格校验类型/计数/检查/状态/脱敏；summary 全部为严格非负整数且按成功场景核验真实扩展码 5/517、耗时验收范围、重试/冲突/预算/取消计数、最终 66/6/6/66 与竞争场景计数，固定 limits 完整匹配；失败模板与真实失败仍可校验且不回显；仅布尔/计数/摘要，无原文/ID/路径/SQL/异常；CLI 仅 `drill`/`test [--json]`，错误参数脱敏且拒绝缩写。
- **JSON 演练与验收**：`wal_conflict_retry_drill.py drill` 输出 `format="u-aetheria.wal-conflict-retry-report-v1"`，4 个必需命名场景 `busy_writer_and_snapshot_upgrade_codes`/`guarded_retry_success_stale_duplicate_and_resurrection`/`retry_budget_cancel_midfailure_and_final_integrity`/`post_busy_competitor_conflict_reread`，场景含 `passed`、布尔 `checks` 与脱敏 `summary`；`test [--json]` 固定入口。`d21` 纳入 `list`/`test`/`drill`/`accept` 必需组与计数（12 测试/4 场景）；双 Python `-B -W error` 专项与完整 `accept`（360 测试/98 场景/120000 行基准，保留原 209 测试/68 场景及 D10–D19 185 测试/61 场景）验证。
- **限制**：仅固定 D07 合成模型、固定 A→B 事务计划与受控 busy/snapshot 冲突时序；不代替 A 线设定应用锁/重试/版本/删除恢复策略，不模拟真实网络文件系统、系统级锁故障、断电或随机并发压力；扩展码检验依赖 Python sqlite3 暴露真实 `sqlite_errorcode`/`sqlite_errorname`（本机双版本已验证）；报告与 case 仅合成流程信任边界。

## D22 SQLite 幂等写入受理

- **契约依据与定位**：参考 `docs/api/engineering-contract-standard.md` §3（owner/principal/operation_scope/key_digest 幂等范围、canonical payload 相同重放/不同 409、并发同 key 单创建、Unknown 保留原 operation 只查询/对账、保留期未批准不得提前清理）、§2/§4/§6/§7/§8，`docs/api/data-contracts.md`（严格分开的认证上下文/授权、owner/character/permission_version/expected_version、payload_hash、request_id 不代替幂等账本）、`docs/api/errors.md`（稳定 `idempotency_conflict`/`version_conflict`/`permission_denied`/`schema_validation_failed`、不泄露原始内容/堆栈）与 `docs/database/ownership-and-transaction-contract.md` §3（业务变更+幂等账本+Outbox 同事务提交）。仅为可执行合成契约演练，不是生产 API/schema/迁移/角色策略，不调用 Host/Core，不改 D14 只读边界。
- **共享合成模型与可信边界**：仅在本次自建 `.runtime/life-*` 工作区 `work/` 直接子文件创建 sender/receiver 合成小表（`contract_meta`、`synthetic_resources`、`operations`、`idempotency_ledger`、`outbox_events`；receiver 另有 `inbox_events`、`receiver_effects`），统一复用 D22/D23。store handle 绑定工作区父级无链接、work 目录身份、主库身份、角色与 authority meta；写入/投递/查询只接受本轮签发 handle 绑定的受控连接，拒绝裸路径、复制/替换 handle、未绑定原生连接、WAL/SHM、别名/链接与既有目标覆盖；受控并发连接仅在其活跃事务期间允许校验为常规文件的 rollback journal，事务外残留仍拒绝。源锚点与已有结果文件只读保护；失败清理仅回收自有 DB 文件，不删除源/锚点/sentinel；工作区仅跟踪本次创建，`run_idempotent_write_drill` 不枚举/探测/删除 `.runtime` 下无关工作区（完整 drill 与受控异常路径均另有独立 sentinel 工作区核对不变）。
- **上下文、canonical payload 与幂等账本**：可信合成上下文与请求 payload 严格分离，上下文需完整精确字段、合法 owner/principal/character 归属、活跃权限与 allowed_operation_scopes，每次调用（含重放）先重查授权；请求 payload 禁止伪造 owner/principal/character/permission/idempotency_key/request_id。create/update 字段白名单、`expected_version`（create 必须 0；update 正整数且 <=2^63-1，布尔/字符串拒绝）、严格 JSON 拒绝重复键/NaN/Infinity；字符串 NFC、tags 排序去重、JSON 键序无关形成 canonical payload 与 SHA-256 payload_hash；不合法/跨域/伪造字段稳定拒绝且不回显原值。幂等范围由 `owner_id + principal_id + operation_scope`（明确包含 `character:<id>:resource_write`）+ `key_digest` 构成，账本只持久化 SHA-256 key_digest；验证 DB 字节无原始幂等 key；`request_id` 仅校验格式，不参与幂等键也不持久化（同 request_id 不同 key 产生新 operation，同 key 不同 request_id 重放原 operation）。
- **事务全或无、重放与并发**：create/update 在 `BEGIN IMMEDIATE` 内先查幂等账本：同 key 同 payload 返回原 operation 及资源**当前**状态（即使后续其他 key 已推进版本；不重新套用旧 expected_version、不新增账本/Outbox/业务写入）；同 key 不同 canonical payload 稳定 `idempotency_conflict`；新 key 才核对资源存在/期望版本，陈旧覆盖返回 `version_conflict` 且无任何账本/operation/Outbox 副作用。业务行、稳定 operation ID、幂等账本、pending Outbox 同事务提交；任意阶段注入异常/`KeyboardInterrupt` 全部回滚、无半写无残锁；提交后回包丢失或关闭重开同 key 重试返回原 operation/当前资源状态且无重复副作用。真实两个独立受控连接并发同 key：同 payload 仅一次创建/业务变化，双方得到同一 operation（一创建一重放）；不同 payload 竞争仅一个成功、另一个 `idempotency_conflict`，资源/operation/Outbox 各仅一次；不同 scope 同 key 字面量相互隔离。有界 busy 等待，无无限等待/锁泄漏。外部入口拒绝非空闲连接/错误角色且绝不回滚调用方事务；`get_operation` 对既有操作返回 HTTP 200 并核验账本；幂等重放核对 operation 的 principal/scope/resource/operation_type/payload_hash 与账本及 key_digest 派生身份一致，篡改/跨域拒绝且不回显原值；深层 JSON `RecursionError`、孤立 surrogate/编码错误稳定脱敏为 `schema_validation_failed`。
- **JSON 演练与验收**：`idempotent_write_drill.py drill` 输出 `format="u-aetheria.idempotent-write-report-v1"`，3 个必需命名场景 `idempotency_replay_version_and_scope`/`concurrent_same_key_single_effect`/`fault_rollback_response_loss_and_reopen`，场景含 `passed`、布尔 `checks` 与全整数字段 `summary`；严格校验 summary 类型与成功关键值/关系、固定四项 `limits`、状态/清理一致性与脱敏（失败模板同样可校验、无原文/键/ID/路径/SQL/异常）。`test [--json]` 固定入口；CLI 仅 `drill`/`test [--json]`，拒绝缩写/额外参数并脱敏。`d22` 纳入 `list`/`test`/`drill`/`accept` 必需组与计数（12 测试/3 场景）；双 Python `-B -W error` 专项与完整 `accept`（360 测试/98 场景/120000 行基准，保留原 209 测试/68 场景及 D10–D19 185 测试/61 场景）验证。
- **限制**：仅固定合成专用小表/固定小型目录与受控本地 SQLite 连接，验证有限并发与确定性故障注入，不是生产幂等中间件、真实 HTTP API、schema/迁移/策略实现或通用压力测试；不模拟真实网络、断电/内核崩溃、网络文件系统、真实认证/权限服务或多进程分布式竞争；canonical 规范化规则仅为本合成契约固定示例，不代表通用 JSON 规范化标准；不定义/不宣称生产幂等保留期或清理策略；不验证跨设备/多实例协调、外部副作用执行或真实 Outbox 投递（由 D23 合成交接演练覆盖）；不预设防恶意签名/真实凭据/网络对抗边界，canonical 与确定性事件身份仅为本合成契约；不能把本报告当作生产 API 已冻结或已验收证明。

## D23 Outbox/Inbox 可靠交接与结果未知对账

- **契约依据与定位**：参考 `docs/api/engineering-contract-standard.md` §3/§7（稳定 operation、Accepted/Unknown 语义、未知只查询/对账不得用新 key 重做未知外部副作用）、§6 与 `docs/api/data-contracts.md`（event_id 与 payload_hash 冲突、request_id 与幂等语义）、`docs/api/errors.md`（未知结果查询优先、不盲目重试）及 `docs/database/ownership-and-transaction-contract.md` §3（跨进程/外部副作用不能包进单一 SQLite 事务，使用 Outbox/Inbox、稳定 ID、超时、对账与补偿）。仅为本地独立合成库上的可执行交接协议演练，不调用真实服务/网络/Host/Core，不宣称生产 exactly-once，不修改 D22 合成表契约或 D14 只读边界。
- **独立发件/收件库与接收去重**：D23 复用 D22 工作区、锚点、受控连接与幂等写入，在同一工作区创建真实独立发件与收件合成 SQLite 文件（不同受控连接、不同事务，不跨库共享事务/不 ATTACH；类型/角色/路径错配拒绝），收件库 authority 明确绑定固定合成 owner-alpha + character-alpha + `character:character-alpha:resource_write`（同 owner 其他 character/scope 初次投递也以 `scope_conflict` 拒绝且无效果）。接收侧在 `BEGIN IMMEDIATE` 内按稳定 event/operation 身份、canonical payload_hash、owner/character/scope 绑定去重：首次将 `inbox_events` 与可观测 `receiver_effects` 及 effect_id 同一事务原子提交；重复投递返回同一已提交 receipt/effect 不重复执行；同 event 或同 operation 不同内容/作用域返回 `event_conflict`/`scope_conflict` 且不新增效果；跨域/无效 envelope/哈希/角色/连接拒绝；任意接收阶段故障/中断回滚 Inbox 与效果两者，无半写无残锁可重试；真实两个独立收件连接并发投递同一 envelope 仅一次应用，另一返回重复 receipt；并发不同内容竞争仅一次应用、另一方冲突。
- **投递状态、回执与 unknown 对账**：发件写受理及 Outbox 与业务变更同事务（发件提交前失败全无）；D23 投递前尚未开始传输的失败保持发件 Outbox/operation 为 pending/accepted 并返回可安全重试，随后重试成功且仅一个效果；一旦开始尝试，先在发件独立事务将 Outbox 与 operation 标记 `unknown`，收件提交成功后再以有效 receipt（严格校验 version/event/operation/owner/character/scope/resource/event_type/payload_hash/effect_id/status 与摘要）在发件事务原子更新 delivered/completed。接收已提交但回执丢失、回执损坏、错误状态/错身份回执、或保存证据被篡改时，发件保持/降为 unknown，绝不误标 completed；重复回执/重复投递不新增效果；无证据或矛盾证据不得完成。unknown 只能由 `reconcile_unknown` 查询原 operation/受控接收库可信 Inbox+效果证据，完整一致才重建有效 receipt 并标 delivered/completed，且不再次调用接收执行；证据缺失返回 `unknown_unresolved`、证据冲突返回 `evidence_conflict`，保持 unknown 不重放；`deliver_due` 仅处理 pending 并跳过 unknown；unknown 期间 D22 幂等写入拒绝新 key 更新同一资源（`state_conflict`）且原 operation 查询在授权重查下报告 unknown；对账完成后新 key 方可继续；关闭/重开发件与收件连接后状态与证据持久、无重复效果。明确区分可安全重试的 pending 投递与外部副作用结果未知的 unknown，不把 unknown 当作失败/完成，不自动重放、不以新 key 重做同一未知副作用。
- **保护与报告**：仅接受本轮签发 handle 绑定的受控连接，校验工作区父级无链接、目录/主库/meta 身份、角色/路径独立、sidecar/别名/覆盖拒绝；源锚点与已有结果只读保护，异常/完整路径均不触碰无关 sentinel 工作区；清理仅回收本次自有 DB 文件且连接未关闭/存在未识别 sidecar 时保护不删除；所有失败/存储错误脱敏为固定安全异常，不输出原文、键、ID、路径、SQL 或异常。报告严格校验 summary 全整数与成功场景关键值/计数/状态一致、布尔 checks、固定四项 limits、清理状态与脱敏；失败模板可校验；CLI 仅 `drill`/`test [--json]`，无外部路径参数、拒绝缩写并脱敏错误参数。
- **原子领取、回执证据与对账 CAS**：发件侧只以短事务（`BEGIN IMMEDIATE` 后完整核对发件库 operation/Outbox/账本与同一事件/操作身份、内容、状态对）原子领取 `pending+accepted→unknown+unknown`，不在调用接收端期间持有发件写锁；领取失败按最新已提交状态返回（delivered 有效回执返回重复完成、unknown 返回 `outcome_unknown`、无效回执隔离）且绝不再调用接收端；两个独立发送连接以 `before_attempt`/`after_receiver_commit` 等确定性交错覆盖“旧读者遇到竞争者完成”“旧读者遇到竞争者回执丢失”“旧完成遇到竞争者先对账完成”“旧损坏回执遇到竞争者修复”，回归显式计接收调用次数（不只数 receiver_effects 行）并证明状态不倒退、无旧结果覆盖。已送达但存储回执损坏走独立 CAS 隔离（仅当前仍 delivered 且回执仍无效时清为 unknown；若已被并发修复为有效 delivered 则不降级），旧完成/旧无效回执返回不改变新状态。`_validate_receipt` 强制 `effect_id == 确定性预期 effect_id` 且摘要/字段/身份自洽，完成后还需读取受控接收端已提交 Inbox+effect 证据与预期一致（外部入口拒绝非空闲连接，不读取调用方未提交收件事务）；无证据/冲突/伪造合法 effect_id+重算摘要均不得完成。`reconcile_unknown` 同样只在最新发件身份/内容/状态仍与预期 envelope 一致且仍为 unknown+unknown 时 CAS 完成，并发对账仅一方更新、另一方返回 `already_delivered`，陈旧/错配证据不覆盖。外部事务入口先拒绝非空闲/角色错误连接且绝不回滚调用方事务；envelope 严格复用 D22 规范化与确定性事件身份、发件库 operation/Outbox/账本一致性校验，拒绝初次错域/未知字段/bool 版本/非规范内容/不一致；深层 JSON RecursionError、孤立 surrogate/编码错误稳定脱敏拒绝。
- **JSON 演练与验收**：`outbox_inbox_drill.py drill` 输出 `format="u-aetheria.outbox-inbox-report-v1"`，3 个必需命名场景 `receiver_dedup_conflict_and_concurrent_delivery`/`delivery_receipt_loss_unknown_and_reconcile`/`safe_retry_interrupt_and_unknown_no_replay`，场景含 `passed`、布尔 `checks` 与脱敏全整数 `summary`。`test [--json]` 固定入口。`d23` 纳入 `list`/`test`/`drill`/`accept` 必需组与计数（14 测试/3 场景）；双 Python `-B -W error` 专项与完整 `accept`（360 测试/98 场景/120000 行基准，保留原 209 测试/68 场景及 D10–D19 185 测试/61 场景）验证。
- **限制**：仅本地同一工作区两个合成 SQLite 小库与受控连接/确定性故障注入，不是网络消息队列、生产 Outbox 投递器、真实外部服务、真实 exactly-once 或分布式共识实现；不模拟网络分区/超时、进程被真实杀死后的恢复、断电/内核/文件系统缓存故障、多主机并发或真实凭据/权限服务；接收库固定合成权威 owner-alpha 与固定小表，不代表生产事件 schema/路由/保留或重试策略；对账依赖受控接收库内一致 Inbox/效果证据，不替代生产中外部系统回执/审计/补偿流程；unknown 期间阻断新 key 仅为合成演示的保守保护，不制定生产解锁/人工审批流程；不预设防恶意签名或真实凭据/网络对抗，不访问任何外部系统。

## D24 幂等受理与 Outbox/Inbox 真实进程崩溃冷恢复

- **契约依据与定位**：在 D22（幂等受理/stable operation/事务内 Outbox）与 D23（独立发件/收件库、Inbox+效果原子去重、unknown 只查询/可信证据对账）的合成表、实际函数与故障点之上，补足仅同步异常注入无法证明的进程级崩溃原子性与冷恢复；参考 `docs/api/engineering-contract-standard.md` §3/§7、`docs/api/data-contracts.md`、`docs/api/errors.md` 与 `docs/database/ownership-and-transaction-contract.md` §3 的 Unknown/跨库不共享事务/不自动重放语义。仅为本地受控合成演练，不调用 Host/Core/网络/真实凭据，不改 D14 只读边界，不宣称生产 exactly-once 或断电/灾难恢复认证。
- **受控子进程与到达证明**：固定白名单入口只有本模块（无外部路径或任意命令参数，子进程 argv 必须为空），最小环境仅白名单键（父进程显式传入固定 flag/workspace root/固定 case/stage 与字节码/no-user-site，另仅容忍本机 Python/macOS 自动添加的固定 `LC_CTYPE`/`__CF_USER_TEXT_ENCODING`，拒绝任何额外变量）；子进程重新打开同一工具自建 `.runtime/life-*` 工作区并校验 manifest/nonce/目录无链接，只允许锚定固定名 `sender-d24.sqlite3`/`receiver-d24.sqlite3` 且主库普通文件/nlink=1/无链接/无 sidecar/authority meta 一致的 store，拒绝任意角色/路径/链接/通用库导入。14 个固定阶段复用 D22/D23 实际故障点：`after_begin`/`after_resource_write`/`after_operation_write`/`after_ledger_write`/`after_outbox_write`/`before_commit`/`after_commit`、`after_sender_unknown`、`receiver_after_begin`/`receiver_after_inbox`/`receiver_after_effect`/`receiver_before_commit`/`after_receiver_commit` 与完成后 `after_completion`；命中阶段即独占创建并 fsync 固定内容到达标记后 `os._exit(73)`，错误/未到达以 64 退出且无 stdout/stderr。父进程在子进程运行前/后强制断言无任何存活受控数据库连接（连接注册表/工作区路径检查），先验证子进程退出码、无输出与标记内容，首次重开任何数据库连接前不执行 SQLite 访问。
- **同库安全恢复与不重建**：父进程仅接受本轮签发且仍登记在同一工作区/目录/主库身份与 meta 的 store handle；有效 SQLite hot journal 由窄范围恢复连接打开后触发 SQLite 自身回滚/恢复并消失；本次小事务 `os._exit` 留下的非 hot 惰性零头 journal，仅在重新核对仍为同一普通无别名文件、SQLite 恢复连接已关闭后按精确身份删除并 fsync 目录，不删除符号链接/硬链接/未识别 sidecar/其他文件，随后经 D22 `open_connection`（重验元数据/权威/受控连接）打开**同一**发送或接收库文件；不重建库、不复制替代库、不通过正常关闭伪装崩溃。恢复后可安全重开与再次关闭，无锁泄漏/无限等待，残留 journal/未识别项或元数据不符固定安全错误拒绝。
- **逐阶段独立实际行与状态预期**：`_expected_snapshot(stage)` 对 14 个阶段分别固定资源/账本/operation/outbox/inbox/effect 的行数、状态与内容关系：发件 COMMIT 前 6 阶段全部 sender/receiver 表 0 行且无 operation/outbox；`after_commit` 为 1 资源(v1 active)/1 账本/1 operation(accepted)/1 outbox(pending) 且无 receipt，父进程同 key 重放返回原 operation（HTTP 200、created=false）并按固定身份投递仅一次/重复无新效果；`after_sender_unknown` 与收件 COMMIT 前 4 阶段均为 sender 1 资源/1 账本/1 operation(unknown)/1 outbox(unknown) 且接收侧 0 Inbox/0 效果；`after_receiver_commit` 为 sender unknown/unknown + 接收 Inbox/效果各 1 且状态 applied、effect_id/内容摘要匹配；`after_completion` 为 delivered/completed + 有效 receipt + 接收 1/1。快照逐字段查询实际行（owner/principal/character/scope/operation_type/payload_hash/resource/event 身份/状态与确定性 effect_id/内容）并与阶段独立预期严格相等，不接受仅计数或空过。
- **未知与对账语义**：`after_sender_unknown` 及收件事务中断无提交证据时，父进程重开后 `deliver_due` 必须 0 尝试、`deliver_event` 返回 `outcome_unknown`、`reconcile_unknown` 返回 `unknown_unresolved`、新 key 更新同一资源被 `state_conflict` 拒绝，sender 保持 unknown/unknown、receiver 保持 0/0，不自动重投、不误标完成；`after_receiver_commit` 崩溃时接收端已提交 Inbox+效果各 1，重开后先证明仍为 unknown 且无自动投递，再由 `reconcile_unknown` 通过可信接收证据完成 delivered/completed，二次对账/重复投递无新效果，新的合法 key 才可推进资源版本且接收效果仍为 1（恰一次效果）；`after_completion` 崩溃重开后重复 `reconcile_unknown`/`deliver_event` 均返回已完成/重复且不发新效果，重新关闭打开后仍一致。
- **边界拒绝与清理**：验证错误 root（非工作区/work 目录/空）、缺 child flag、额外 env、无效 stage/case、多余 argv 全部以错误码退出且无标记/无数据库改动；marker 符号/硬链接、store/journal 链接、WAL/SHM sidecar、复制/畸形 handle、链接 store 与任意角色/路径 adoption 全部固定安全错误拒绝且不跟随/不删除外部目标；超时子进程杀进程组并等待回收（有界、无标记、无状态变化）；父进程存在存活/未提交连接时禁止启动子进程且不误回滚已有连接；仅清理本次自有工作区/store/已验证 marker，保护源锚点、已有结果/本地 sentinel 与无关 sentinel 工作区；异常路径清理不枚举 `.runtime` 其他工作区；失败无残锁/无残留/无无限等待。
- **JSON 演练与验收**：`crash_idempotency_drill.py drill` 输出 `format="u-aetheria.crash-idempotency-report-v1"`，3 个必需命名场景 `sender_crash_atomicity_and_response_recovery`/`receiver_crash_receipt_loss_and_reconcile`/`crash_boundary_safety_and_cleanup`，含 `passed`、布尔 `checks`、全整数且按成功场景精确校验的 `summary`、固定四项 `limits`、仅本次工作区清理与脱敏（不含原文/键/ID/路径/SQL/异常；失败模板同样可校验）；`test [--json]` 固定入口，CLI 仅 `drill`/`test [--json]`，无外部路径参数、拒绝缩写并脱敏错误参数。`d24` 纳入 `list`/`test`/`drill`/`accept` 必需组与计数（14 测试/3 场景）；双 Python `-B -W error` 专项与完整 `accept`（360 测试/98 场景/120000 行基准，保留原 D10–D23 235 测试/74 场景与 D10–D19 185 测试/61 场景）验证。
- **限制**：仅本机 POSIX/Python 标准库 SQLite、固定合成小表与 14 个确定性崩溃点/受控故障注入；`os._exit` 是进程崩溃，不模拟断电、内核崩溃、磁盘/文件系统缓存丢失、网络文件系统或真实服务；不验证多进程/多主机并发、生产热备/灾备、真实凭据/签名/网络协议、生产重试/保留期或外部副作用 exactly-once；不开放通用数据库导入/外部路径恢复/任意命令子进程；恢复范围仅限本轮工具自建锚定工作区与固定发送/接收合成库，不可替代生产故障恢复或安全审计。

## D25 增量事件分页接收与快照恢复

- **契约依据与定位**：依据 `docs/api/engineering-contract-standard.md` §5（opaque cursor 与 event_id/实体 ID 分离、绑定 owner/pairing-client/查询范围/server_instance_id、实例变化/不可识别 cursor/删除水位不连续返回 `resync_required` 并要求 snapshot、仅在数据应用事务提交后推进 cursor、稳定排序）、`docs/api/data-contracts.md`（cursor 仅分页/恢复、event_id 与 payload_hash 摘要语义、`server_instance_id` 与实体版本/流内序号分离）及 `docs/protocols/event-envelope.schema.json` 的合成子集。仅作为本地合成夹具演练，不新增正式协议、不改应用 schema/策略、不替 A 线定义分页大小/expiry/保留期或服务策略；固定合成操作使用 page_size 1..5（默认 2）、按流内 `sequence_no` 单调稳定排序、cursor 不做时钟过期但绑定实例代次/删除水位/摘要，并固定 owner-alpha/owner-beta 等合成归属与 pairing/查询范围目录。
- **合成权威流与接收投影**：复用 D22 工作区/锚点与受控连接/清理边界，在本轮自建 `.runtime/life-*` 的 `work/` 下创建独立 `stream-d25.sqlite3` 与 `receiver-d25.sqlite3`（各自受控句柄/连接、独立事务、不跨库共用事务）。权威流库保存固定合成事件流（`stream_streams`/`stream_events`/`stream_event_identities`/`stream_snapshot_entities`）与当前实例/代次/cursor 摘要键；`stream_event_identities` 在删除水位清理事件行后仍保留有界历史身份，供可信快照账本使用；接收库保存 `projection_entities`、`event_dedup`、`sync_state`，全部按 owner+character+pairing+查询范围隔离，不同范围即使实体 ID 相同也互不影响；cursor 绑定 owner/character/pairing/stream_scope/server_instance_id/instance_generation，与 `sequence_no`、`event_id`、实体 `version` 明显分离且对外不透明（`cur.<base64url>.<摘要>`，摘要键仅工具生成的合成夹具值，不是凭据）；游标解码严格只接受规范无填充 base64url 字符、唯一重编码与规范 JSON 字节，拒绝非法字符、额外填充、空白/非规范尾位等篡改，页 `http_status` 等字段严格整型。
- **事件信封与版本/tombstone 守卫**：逐事件严格校验合成事件信封字段/类型（`schema_version`、`event_id`、`event_type`、`source{principal_id,instance_id}`、owner/character、`permission_version`、`occurred_at`/`received_at`、`payload`、`payload_hash`），payload 仅允许固定 `entity.upsert{entity_id,version,value}`/`entity.deleted{entity_id,version}` 白名单字段并校验类型/边界；按 canonical JSON（排序键、紧凑分隔、NFC 值）重算实际 payload 的 SHA-256 与信封 `payload_hash` 比对，不信任声明摘要。同 `event_id` 同类型同实际摘要重复到达只记录 duplicate、不重复应用实体/不去重重复写入（同页重放、后续页重复事件均验证实际行/去重/游标）；同 `event_id` 不同 hash/类型必返回 `event_conflict` 并整页回滚；旧版本（`<=` 当前实体版本）拒绝 `version_conflict`，已删除实体被 upsert 复活拒绝 `state_conflict`，快照同实例也不允许旧版本/active 覆盖 tombstone；错误均在事务内回滚，实际投影/去重/游标保持原状。
- **分页、绑定与 resync_required**：`fetch_page` 按 cursor 或首分页读取当前实例/范围的连续页（`events` 每项为 `{sequence_no, envelope}` 两类字段），并生成 `page_binding` 合成完整性证明，绑定 owner/character/pairing/查询范围与页字段/事件/next_cursor/has_more/page_size/水位/实例代次；来源流缺行/序号断裂、cursor 未知/被篡改/跨 owner/character/pairing/scope 或跨 `server_instance_id`/代次、删除水位变化/游标位置早于水位、首次无游标但已有删除水位等均返回 `resync_required` 且 `snapshot_required=true`，不静默跳过任何缺失/乱序事件；接收端对乱序页、缺页、页内序号不连续、非空闲/错误角色连接、页水位与本地状态不连续同样拒绝且无部分写入；跨同 owner/character 不同 pairing 或查询范围即使换成同位置合法 cursor，也因页内容/作用域绑定不符返回 `resync_required`/`snapshot_required` 且无任何写入。同页/事件重放保持既有冲突与顺序检测分类：已提交当前页重放若已知 event_id 的类型/hash 不同返回 `event_conflict`（不再退化为 `resync_required`），实际 payload 摘要不符仍为 `schema_validation_failed`，缺页/乱序仍为 `resync_required`，所有拒绝均核实投影/去重/游标无变化。多页正常推进、关闭重开、同页重放、尾页重复均核对投影实际行/状态、去重计数与 sync_state 游标。
- **可信快照恢复与历史身份账本**：`fetch_snapshot` 返回当前实例/代次、捕获序号、删除水位、当前权威实体行（含 active/deleted tombstone 与最后事件摘要/序号/类型）、受证明摘要覆盖且有界（上限 64 条）的历史 `event_ledger`（每项 event_id/event_type/payload_hash/首次 sequence_no）及同绑定新 cursor，并校验权威流历史事件无同 ID 不同 hash/type 冲突后才签名（权威流追加同样拒绝冲突；直接冲突流返回 `event_conflict`，不生成可信冲突快照）；接收端在单事务中严格校验格式/绑定/证明摘要、cursor 与快照序号/水位/实例一致、账本严格升序唯一且每实体最后事件与账本一致、每实体 payload 实际摘要与字段/类型/唯一性，再原子替换该范围投影并按账本重建全部历史去重身份并提交新游标。首次从快照恢复的接收端可正确去重历史事件重放并拒绝历史 ID 的不同 hash/type；同代次禁止已有去重身份被遗忘或改写（缺失/错配返回 `resync_required`/`snapshot_required` 且不删除/不覆盖，重复当前快照返回 replayed 无变化）；有效/当前快照可从未同步/乱序/水位或实例变化恢复并继续后续增量；无效/篡改/跨范围快照拒绝；同实例过旧（捕获序号小于本地已提交、水位回退、实体版本回退/复活 tombstone）或旧实例代次快照返回 `resync_required` 且不覆盖本地较新数据；服务实例轮换后新代次快照可安全重建投影与新账本并继续新流增量，旧游标/旧代快照不得回退覆盖。
- **同事务原子持久化与故障边界**：`apply_page` 仅在单事务内按序处理事件并同时写入投影、去重记录与 sync_state 游标；`apply_snapshot` 在同一事务内清理旧投影/去重、写入快照实体与重建去重、更新游标；`after_begin`/`after_event_apply`/`before_commit` 与快照 `snapshot_after_clear`/`snapshot_after_insert`/`before_commit` 故障或 `KeyboardInterrupt` 必整页/整快照回滚（含数据、去重、游标/锁，无半写无残锁），重试后仅应用一次；`after_commit` 故障模拟提交后回包丢失，关闭重开同一接收库重试同页返回 replayed/duplicate 且实际行与游标不再变化；调用方已有未提交事务/错误角色先固定错误拒绝且绝不回滚其事务；写操作仅接受本轮签发 handle 绑定的受控连接，严格拒绝裸路径/复制或错配 handle/硬链接/符号链接/未知或冲突 sidecar，保护源库摘要、锚点与无关 sentinel 工作区，清理仅回收本次自有 store/workspace，不枚举或清理无关工作区，失败无残留。
- **JSON 演练与验收**：`pagination_recovery_drill.py drill` 输出 `format="u-aetheria.pagination-recovery-report-v1"`、3 个必需命名场景 `paged_incremental_replay_and_reopen`/`resync_required_and_snapshot_recovery`/`scope_version_tombstone_and_atomic_boundaries`，含 `passed`、布尔 `checks`、按成功场景精确校验的全整数 `summary`（含 `snapshot_history_identities=6`、`replay_conflict_rejections=1`、`cross_scope_page_binding_rejections=2` 等恢复/冲突/边界计数）、固定四项 `limits`、清理范围与脱敏（不含原文/键/ID/路径/SQL/异常；失败模板同样可校验）；`test [--json]` 固定入口，CLI 仅 `drill`/`test [--json]`、无外部路径参数、拒绝缩写并脱敏错误参数。`d25` 纳入 `list`/`test`/`drill`/`accept` 必需组与计数（16 测试/3 场景）；双 Python `-B -W error` 专项与完整 `accept`（360 测试/98 场景/120000 行基准，保留原 D10–D24 249 测试/77 场景与 D10–D19 185 测试/61 场景）验证。
- **限制**：仅本机 POSIX/Python 标准库 SQLite、固定合成权威流/接收投影小表与有限合成上下文目录，不模拟真实服务、多进程并发分页、网络分页、生产权限/签名/加密、真实游标密钥管理、游标 expiry/保留期策略或外部副作用 exactly-once；不新增或冻结正式协议，不替代 A 线策略设计；快照为合成当前实体快照+有界（≤64 项）历史身份账本，不是生产全量事件账本/CDC/任意增长保留；页/游标/快照完整性仅为固定合成摘要绑定，不是生产密码学协议或审计认证；`os._exit` 等进程级场景不在本组，D25 的故障通过受控事务钩子/中断模拟，不宣称断电或灾难恢复；不开放外部路径/通用数据库导入或任意命令。

## D26 事件同步读取一致性与并发交接

- **契约依据与范围**：依据 `docs/api/engineering-contract-standard.md` §5（稳定排序分页、opaque cursor、仅在数据应用事务提交后推进 cursor、实例/水位不连续 resync）与 `docs/api/data-contracts.md`，直接加固 D25 实际函数，不另造模拟实现，不新增正式协议或生产并发/重试/锁策略；仅使用本轮自建 `.runtime/life-*` 合成工作区、D25 受控 store/连接（rollback journal `DELETE` 模式；`open_connection(timeout=...)` 默认 0.25 秒并按调用值设置真实有界 `PRAGMA busy_timeout` 1..2000ms，不硬编码覆盖；`BEGIN IMMEDIATE` 另有固定 0.5 秒上层重试总预算）。
- **单读事务加固**：`pagination_recovery_drill.py` 的 `fetch_page` 与 `fetch_snapshot` 在受控连接空闲前提下先开启单一 SQLite 读事务，实例元数据/代次、流状态与删除水位、事件行、快照实体、历史事件身份账本与一致性事件行的全部多 SELECT 均在同一事务视图内执行；任何正常返回、resync 错误返回、钩子错误、`KeyboardInterrupt`、SQLite 忙/失败都在 finally 中回滚释放，调用方已有事务先固定拒绝且绝不回滚其未提交内容；读钩子阶段固定为 `after_cursor_key`/`after_instance`/`after_state`/`after_events`/`before_return`（快照另有 `after_entities`/`after_ledger`/`after_event_rows`），供 D26 确定性暂停验证。
- **写事务读改写边界与受控日志守卫**：`append_event`/`set_deletion_watermark`/`rotate_server_instance` 在 `BEGIN IMMEDIATE` 之后读取当前实例代次/水位/最大序号/历史身份并完成写入，提交前支持 `before_commit` 写钩子（错误/中断回滚无半写），避免旧视图计算陈旧序号或被并发提交穿插；写事务活跃期间受控 store 的普通直接子 `-journal` 只有同时满足以下条件才允许：本工具受控写函数在 `BEGIN IMMEDIATE` 成功后登记活动写事务、写入后实际 lstat 捕获并登记同一文件 `(dev,ino)`、文件为当前用户所有普通单链接直接子且与主库同设备/无链接、登记仍属同一受控连接/store；读事务、调用方手动 BEGIN/BEGIN IMMEDIATE、未登记普通 journal、符号/硬链接冒名、调用方手动写入产生的非工具所有真实 journal 一律拒绝且不删除/不替换；写事务提交/回滚/异常/中断/关闭连接均在锁保护下清理登记；登记与校验使用锁保护的纯值记录，不跨线程遍历连接登记或读取他线程 sqlite 连接属性；`-wal`/`-shm`/非法字符/未知 sidecar 仍严格拒绝，清理仍只回收本轮自有 store/workspace；SQLITE_BUSY/LOCKED 转为固定脱敏 `PaginationBusyError`（记录真实锁等待，不回显 SQL/异常文本）。`BEGIN IMMEDIATE` 单次等待由连接 `PRAGMA busy_timeout`（秒值转毫秒，1..2000ms）控制，上层重试总预算固定 `BEGIN_RETRY_TOTAL_SECONDS=0.5s` 且仅在每次失败后检查（单次尝试仍可能用满连接超时，故循环实际耗时上界约为总预算+单次等待 `B+T`，不是单次等待或总预算硬截止），两者分别测试 40/300/50ms 单次等待差异与重试预算行为。
- **确定性双连接交接**：不靠 sleep/假计数，D26 用独立线程创建受控连接并以事件握手：读者在固定读阶段暂停持锁时，写者在主线程调用 D25 真实追加/水位/实例切换写函数，真实提交被回滚日志读锁阻塞至有界 `busy_timeout` 返回 `PaginationBusyError`（检查实测等待时长在合理下界与上界内），读者继续读取得到与提交前基线逐项相同的响应（事件/信封/实际 payload 摘要/分页 `next_cursor`/`page_binding` 或快照实体/账本/水位/实例代次/`snapshot_digest`/cursor）；写者回滚无半写、释放读者后重试提交成功、下一次新请求看到新提交。另一握手让写者在 `before_commit` 停留未提交事务，读者并发请求仍只看到旧已提交视图；提交后旧游标按水位/实例变化返回 `resync_required`+`snapshot_required`，当前快照可安全应用到接收投影并经后续增量页恢复实际行/去重/游标；额外验证双写者 RMW 锁避免陈旧序号推进。
- **错误/中断/锁超时/调用方事务保护**：读/写钩子抛出错误与 `KeyboardInterrupt` 均回滚释放读/写锁且固定脱敏，随后立即写/读成功；受控写连接持有 `BEGIN EXCLUSIVE` 时读请求在有限真实等待后返回 `PaginationBusyError`，写连接回滚解锁后读请求恢复成功；调用方在受控连接开启未提交事务（含 sentinel 表/手动写入真实 journal）时调用同步读/写函数被固定拒绝但事务、未提交 sentinel 与自行回滚能力完整保留；读事务/调用方事务下无关普通 journal、symlink/hardlink 冒名均拒绝且不删除/不破坏或替换正在由 SQLite 使用的文件；写钩子错误/中断后登记立即清理，无陈旧 journal 放行；失败无残锁/无残留 journal/WAL/SHM，源锚点、无关 sentinel 工作区与已有结果受保护，不枚举/清理无关工作区。
- **JSON 演练与验收**：`sync_consistency_drill.py drill` 输出 `format="u-aetheria.sync-consistency-report-v1"`、3 个必需命名场景 `page_view_consistency_and_writer_handoff`/`snapshot_watermark_rotation_view_consistency`/`lock_timeout_error_interrupt_and_cleanup_boundaries`，含 `passed`、布尔 `checks`、按成功场景精确校验的全整数 `summary`（记录实际暂停视图、BUSY 阻塞/重试、未提交隐藏、旧游标 resync、快照恢复/增量、错误中断回滚、调用方事务、锁超时与未登记 journal 拒绝计数）、固定四项 `limits`、仅本次工作区清理与脱敏（不含原文/键/ID/路径/SQL/异常；失败模板同样可校验）；`test [--json]` 固定入口，CLI 仅 `drill`/`test [--json]`、无外部路径参数、拒绝缩写并脱敏错误参数。`d26` 纳入 `list`/`test`/`drill`/`accept` 必需组与计数（17 测试/3 场景）；双 Python `-B -W error` 专项与完整 `accept`（360 测试/98 场景/120000 行基准，保留原 D10–D25 265 测试/80 场景与 D10–D19 185 测试/61 场景）验证。
- **限制**：仅本地合成 SQLite 双连接、固定 `DELETE` 日志模式、有限 `busy_timeout` 与线程事件确定性握手；不模拟真实网络/多个主机/多进程高并发、长事务生产 SLA、WAL 并发写模式、优先级/取消调度或生产 exactly-once/锁策略；读/写钩子与 `PaginationBusyError` 仅用于本地合成确定性验证，不构成新协议或暴露给应用；不开放外部路径/任意命令/通用数据库导入，不修改应用 schema/迁移/角色策略。

## D27 权威事件与快照一致性审计

- **契约依据与范围**：依据 `docs/api/engineering-contract-standard.md` §5（稳定排序分页、opaque cursor、事务提交后推进 cursor、实例/水位不连续 resync）与 `docs/api/data-contracts.md`，在 D25 真实 `fetch_snapshot` 的同一 D26 读事务内补强只读审计，复用 D25 合成流写入口维护事务内证据；仅自建 `.runtime/life-*` 合成工作区和合成 `stream_audit_checkpoints` 表，不修改应用 schema/迁移/角色策略，不新增正式协议、生产保留/审计策略或自动修复。
- **同读事务审计与错误分类**：`fetch_snapshot` 在既有 `after_cursor_key`/`after_instance`/`after_state`/`after_entities`/`after_ledger`/`after_event_rows` 钩子之间读出实体、历史身份账本和完整事件行，随后才做全部审计与校验点查询；同一读事务内 `_stream_state` 额外读取 `stream_streams.instance_generation` 并校验其等于当前实例元数据代次（流的陈旧/篡改代次不能签发，也不得驱动写入），校验点代次/水位/计数/摘要须与当前状态一致。任一失败都在 finally 回滚读事务，稳定失败且无应用快照/无写入/无游标推进，不修改源库/其他范围/接收端。保留 D25 错误分类：账本行/冲突（事件行 id/type/hash 与账本不符）返回 `event_conflict` 409；账本超界/33+ 实体等超限返回 `payload_too_large` 413；payload 规范 JSON/摘要损坏、保留窗口缺口、账本首见关系、投影状态/tombstone、校验点缺失/不匹配或合法元数据被改返回 `schema_validation_failed` 400；流状态行/实例代次等流表安全不变量损坏返回固定 `PaginationSafetyError`。
- **无裁剪独立推导**：`deletion_watermark=0` 时所有序号 1..max 必须完整连续，每条事件重新解析严格 JSON、验证信封与规范 payload 字节并重算 SHA-256 payload 摘要；独立从真实事件序列推导历史账本首见（合法重复事件仅保留首次身份/序号/摘要，重复类型/摘要冲突拒绝）与实体最终状态（旧版本事件忽略、合法 tombstone、删除后更高版本 tombstone 更新；按既有合成契约删除后 active 不复活），逐字段对比 `stream_snapshot_entities` 与账本；实际 payload 损坏、事件丢行、历史首见序号/身份/摘要被改、投影缺失或回退为仍有合法摘要的旧版本均拒绝，源码中的投影行即使通过旧有“最后事件在账本中”检查也不能通过独立推导。保留事件的来源主体/实例、权限版本、发生时间与接收时间等格式合法且不影响 payload_hash 的元数据也纳入保留事件摘要（只参与合成摘要，不在证据表存原文），单独改写即被校验点不匹配拒绝；保留窗口不按 `range(watermark+1,max+1)` 分配列表，改用实际行数、首尾连续序号与跨度计数在常量空间比较，巨大/伪造上界（如 SQLITE_INT_MAX 水位/最大序号）安全失败且区分超限（`payload_too_large` 413）与损坏/缺口（`schema_validation_failed` 400）。
- **清理后有界证据**：新增仅合成 `stream_audit_checkpoints` 表，按实例/范围保存 `instance_generation`、`AUDIT_VERSION`、`max_sequence_no`、`deletion_watermark`、SHA-256 摘要及 `identity_count`/`retained_event_count`/`entity_count`；摘要承诺实例/范围/代次/水位/账本（首见身份、类型、摘要、序号）/保留事件摘要列表（序号、事件身份、类型、payload 摘要及格式合法元数据：来源主体/实例、权限版本、发生/接收时间）/当前实体列表，不额外保存已清理或留存事件原文（现有身份账本仍受 D25 的 64 条上限约束，只留身份/类型/摘要/首见序号；实体表受 32 条上限约束）；流表代次、当前实例代次与校验点代次三者一致也是签发前提。有水位时合法清理前缀允许缺失，但 `watermark+1..max` 必须完整无缺口，保留的旧前缀事件仍逐条验 payload/账本；账本首见序号在水位后必须与保留事件一致、保留事件与账本身份关系仍校验；当前投影/tombstone 语义仍校验，最终以当前状态重算摘要并精确匹配校验点代次/水位/计数/摘要，缺失或不匹配拒绝签发；空的新实例代次无状态时不要求旧代次证据且不复用旧代次校验点。
- **证据维护与防掩盖**：`append_event` 与 `set_deletion_watermark` 在 `BEGIN IMMEDIATE` 后先按当前账本/事件/实体/校验点审计既有状态（损坏、代次不符或证据缺失即拒绝写入，避免用损坏状态刷新证据），受控写入后在同一事务内重算并更新校验点；刷新阶段任何失败（包括 `_RequestError` 上限/校验失败、意外内部异常、`KeyboardInterrupt`、SQLite 忙）都在外层回滚本次自有事务并清理写登记/日志，转换为固定脱敏 `PaginationSafetyError` 不外泄内部异常，调用方已有事务由空闲前置守卫拒绝且绝不回滚；32 实体可写，第 33 实体触发上限时逐行回滚无残留，其他受控连接可继续写。`before_commit` 钩子暂停/抛出错误/`KeyboardInterrupt`/SQLite 忙回滚均连同事件/水位/校验点原子回滚，无锁/半写/残留；`set_deletion_watermark` 先审计再更新水位与清理前缀，故“先损坏再推进水位”被拒绝且水位/事件/校验点保持不变，不能掩盖水位后缺口或刷新证据；`rotate_server_instance` 建立新代次独立范围，旧代次证据保留且不被新代次复用（明确不证明已退役代次在切换后的完整性）。
- **隔离/恢复/边界与成本**：审计只读，失败不自动修复源；跨范围账本/事件/实体/校验点按 owner/character/pairing/scope 隔离，一个范围损坏不影响其他范围继续被审计；实例切换后新代次空快照可用，追加后生成新代次校验点；合成夹具仅用受控连接定点直接注入/恢复基表，不替换 SQLite 活动文件，验证失败前后源文件/接收端摘要不变、恢复后可继续快照/增量投影。成本：每次快照审计及受控写后刷新为线性扫描当前保留事件窗口 + 账本（≤64）+ 实体（≤32），并做 SHA-256 规范化摘要；持久证据固定为每实例/范围一行与固定长度十六进制摘要/整数计数，不随已清理事件增长；不承诺隐藏的协调整库改写（同时改写基表与校验点摘要/证据并保持自洽）、不承诺真实数据库/网络/多主机、不实现生产保留期/审计/修复策略或 SLA。
- **JSON 演练与验收**：`snapshot_audit_drill.py drill` 输出 `format="u-aetheria.snapshot-audit-report-v1"`、3 个必需命名场景 `cleanup_checkpoint_and_corruption_detection`/`bounded_evidence_scope_and_instance_isolation`/`failure_rollback_recovery_and_cleanup_boundaries`，含 `passed`、布尔 `checks`、按成功场景精确校验的全整数 `summary`（实测有效快照/损坏拒绝/各类检出计数、清理轮次/无已清理原文/跨范围与实例计数、写入与读取中断回滚/只读失败/恢复投影计数）、固定四项 `limits`、仅本次工作区清理与脱敏（不含原文/键/ID/路径/SQL/异常；失败模板同样可校验）；`test [--json]` 固定入口，CLI 仅 `drill`/`test [--json]`、无外部路径参数、拒绝缩写并脱敏错误参数。`d27` 纳入 `list`/`test`/`drill`/`accept` 必需组与计数（18 测试/3 场景）；双 Python `-B -W error` 专项与完整 `accept`（360 测试/98 场景/120000 行基准，保留原 D10–D26 282 测试/83 场景与 D10–D25 265 测试/80 场景）验证。
- **限制**：仅本地合成 SQLite 小表与自建夹具，不覆盖同时协调改写基表与校验点摘要/实体的整库改写，不 attest 已退役实例代次切换后的完整性，不保留已清理事件原文（仅身份账本与校验点摘要证据），不自动修复、不修改应用 schema/迁移/角色策略、不新增正式协议/生产并发/保留/审计/SLA 承诺。

## D28 增量分页源端一致性审计

- **契约依据与范围**：依据 `docs/api/engineering-contract-standard.md` §5（稳定排序分页、opaque cursor、只在数据应用事务提交后推进 cursor、实例/水位不连续 resync）与 `docs/api/data-contracts.md`，直接加固 D25 真实 `fetch_page`，复用 D26 单一读事务、D27 全流审计与合成校验点；不另造协议或签发函数，不为 A 线制定分页/重试/性能策略，仅自建 `.runtime/life-*` 合成工作区和小表。
- **同读事务全流审计与同视图切片**：`fetch_page` 保留原输入校验、游标解码/绑定/水位校验顺序和读钩子阶段（`after_cursor_key`/`after_instance`/`after_state`/`after_events`/`before_return`）；在同一 SQLite 读事务内读出当前范围完整实体、历史身份账本和全部保留事件行，调用 D27 `_audit_stream_rows` 完整审计（当前实例/代次/水位/最大序号、保留事件连续性与规范 payload 摘要、保留事件合法元数据摘要、历史账本首见关系、实体终态/tombstone、校验点证据与代次一致性），随后直接从已审计的同一事件行列表切片生成当前页事件、`next_cursor` 和 `page_binding`，不再只查询本页 `LIMIT`；首页、中间页、尾部空页、重复读取、合法重复事件、空流、清理后 resync/快照/增量均使用该单一视图。游标无效/跨范围/实例或水位不连续仍按原分类返回 `resync_required`+`snapshot_required`；有效游标不能越过损坏，本页之外任一行、历史账本、投影、校验点、水位/最大序号或流表代次损坏都在本读事务内被发现。
- **稳定拒绝与旧分类**：审计返回的 `_RequestError` 在 `fetch_page` 映射为既有 `resync_required`+`snapshot_required`（只含 `ok`/`code`/`http_status`/`retryable`/`snapshot_required`，无 `events`/`next_cursor`/`page_binding`/`page_size`/`has_more` 等），读事务在 finally 回滚；流状态安全不变量（如流表代次/形状）继续抛出固定脱敏 `PaginationSafetyError`；输入错误、权限/未认证、无效 page_size 保留原错误结果。失败不改源库、不刷新校验点、不推进接收端、无残锁/无 journal/sidecar，错误输入和巨大上界复用 D27 常量空间跨度比较安全失败，不触发大内存分配；旧 `fetch_snapshot` 路径不削弱，对相同损坏同样拒绝。
- **故障样本与独立断言**：`page_audit_drill.py drill` 在合成夹具定点注入旧局部校验会放行的样本：本页外事件 payload 与 hash 同时替换为另一组合法对、替换 event_id、改写权限版本/来源/时间等合法元数据、历史账本摘要篡改、投影缺失或回退为仍有合法摘要的旧版本、校验点篡改/缺失、水位/巨大最大序号/流表代次篡改、本页外丢行；每例验证页面与快照都拒绝、源文件/底表/校验点/接收端不变、恢复后可从原游标/快照继续，并实查底表与接收投影行。另有合法重复/tombstone/空流、多范围隔离（主范围损坏不影响 profile 清理后增量与页面）、读取钩子错误与 `KeyboardInterrupt` 回滚、调用方事务拒绝且不误回滚、并发确定性握手（读者暂停持读锁时写者真实有界 `PaginationBusyError`，释放后读者仍是旧已提交审计视图，重试提交后新页可见）及无写登记/journal/sidecar 残留。
- **成本与边界**：每次 `fetch_page` 从原先仅读 `page_size+1` 行增加为扫描当前范围全部保留事件窗口 + 历史身份账本（≤64）+ 实体（≤32）+ 校验点摘要比对，时间 O(保留事件数 + 账本 + 实体)，内存按实际行数线性；校验点仍固定大小且不保留已清理原文，仅本地合成小表验证，不构成生产分页性能/缓存/策略承诺。不覆盖协调同时改写基表与校验点证据的整库改写、不 attest 已退役实例代次、不自动修复，不修改应用 schema/迁移/角色策略或新增正式协议/SLA。
- **JSON 演练与验收**：`page_audit_drill.py drill` 输出 `format="u-aetheria.page-audit-report-v1"`、3 个必需命名场景 `page_flow_duplicates_cleanup_and_incremental`/`expanded_page_audit_detects_local_bypass_corruptions`/`page_isolation_concurrency_interrupt_and_cleanup_boundaries`，含 `passed`、布尔 `checks`、按成功场景精确校验的全整数 `summary`、固定四项 `limits`、仅本次工作区清理与脱敏（不含原文/键/ID/路径/SQL/异常；失败模板可校验）；`test [--json]` 固定入口，CLI 仅 `drill`/`test [--json]`、无外部路径参数、拒绝缩写并脱敏错误参数。`d28` 纳入 `list`/`test`/`drill`/`accept` 必需组与计数（15 测试/3 场景）；双 Python `-B -W error` 专项与完整 `accept`（360 测试/98 场景/120000 行基准，保留原 D10–D27 300 测试/86 场景与 D10–D25 265 测试/80 场景）验证。
- **限制**：仅本地合成 SQLite 小表夹具与确定性读/写握手，每页全量保留窗口审计仅作合成回归成本；不覆盖整库协调改写、不保留已清理原文、不自动修复、不证明生产并发/性能 SLA 或正式保留/分页策略。

## D29 接收端本地一致性审计

- **契约依据与范围**：依据 `docs/api/engineering-contract-standard.md` §5、`docs/api/data-contracts.md` 与 `docs/database/ownership-and-transaction-contract.md`，直接加固 D25 真实 `apply_page`/`apply_snapshot`，不另造协议或签发函数，不为 A 线制定策略；仅自建 `.runtime/life-*` 合成工作区和小表，不访问真实库、不自动修复、不改应用 schema/迁移/角色策略。
- **同写事务预审计与有界证据**：两个入口在完成入站页/快照结构校验后，于 `BEGIN IMMEDIATE` 写事务内、任何修改与成功返回（含同页重放、尾部空页、快照重放）之前，按范围校验 `sync_state`、`projection_entities`、`event_dedup` 与 `receiver_audit_checkpoints` 的完整一致状态：持久 cursor 必须通过真规范 base64url/JSON/HMAC 解码并绑定 owner/character/pairing/scope、server_instance_id、instance_generation、after_sequence_no=last_sequence_no、deletion_watermark 与水位≤序号；投影实体逐行校验版本/状态/规范内容/实际 payload 摘要/最后事件与去重记录的 event_id/type/hash/sequence_no 一致、状态与 tombstone 一致、实体最后事件不重复；历史去重按首见记录校验字段类型/唯一序号/≤sync 序号/时间格式与数量上限（≤64），投影数量上限（≤32），无主/孤儿行、sync 缺失、checkpoint 缺失/错配、历史丢失、回退为仍合法旧版本、格式正确但错配的内容均拒绝；首次空库（四表皆空）及合法空页/空快照合法。新增仅合成 `receiver_audit_checkpoints` 表按范围保存审计版本、实例/代次/最大序号/水位、cursor 摘要、全范围 canonical 状态摘要及 projection/active/deleted/dedup 计数，不存原文/事件 ID/实体 ID/游标原文。
- **原子维护与错误边界**：写入后、commit 前在同一事务内刷新校验点；校验点刷新自身抛出 `_RequestError`/意外异常也由外层统一回滚整笔事务（投影、去重、sync_state、证据全部恢复）、清理写登记与 journal，转换为固定脱敏 `synthetic_failure`，不外泄异常文本，其他连接可继续操作。本地状态损坏时 `apply_page`/`apply_snapshot` 稳定返回 `resync_required`+`snapshot_required`、无成功 cursor 字段、不刷新证据、不覆盖损坏痕迹；入站 page/snapshot 的原有错误分类（invalid_request/权限/schema_validation_failed/resync_required/event_conflict/version_conflict/state_conflict）保持不变；调用方已有事务由空闲前置守卫拒绝且不误回滚。所有失败/中断回滚本次自有事务，无残锁、写登记或 sidecar；不使用异常序号分配内存，超限/错误类型/巨大序号先做常量有界校验并拒绝。
- **合法流转与独立断言**：覆盖首次空库与合法空页、同页/尾部空页/快照重放、清理后的同代次快照（水位保留）、实例代次切换清空旧范围并重建证据、合法旧历史去重记录保留、后来同 ID 重复事件跳过但推进 sync_state 并刷新证据；对投影缺失/合法旧版本回退/错配内容、历史去重丢失/孤儿、cursor/sync_state/校验点损坏、超限与错误类型等多路径分别验证 `apply_page` 与 `apply_snapshot` 均拒绝且底表逐行不变，其他范围与源端不变；外部还原损坏前底表/证据后原 cursor 与新快照均正常续传，不自动修复。故障钩子错误/`KeyboardInterrupt`/提交后回包丢失、重开重放、刷新失败/其他连接续写与调用方事务均实查底表、接收投影行与证据行。
- **成本与限制**：每次 `apply_page`/`apply_snapshot` 额外扫描该范围投影（≤32）、去重（≤64）和一行固定大小证据并做 SHA-256 canonical 摘要，时间 O(范围行数)，内存按实际行数；合成小表验证，不构成生产性能/缓存/SLA 承诺。仅靠本地 SQLite 不能识别所有相关记录连同证据一起回滚或协同改写为另一自洽旧态，也不制造可信外部状态；不覆盖真实数据库/多主机/网络、不自动修复、不新增正式协议或生产策略。
- **JSON 演练与验收**：`receiver_audit_drill.py drill` 输出 `format="u-aetheria.receiver-audit-report-v1"`、3 个必需命名场景 `receiver_apply_replay_cleanup_and_generation_switch`/`receiver_corruption_rejected_without_refresh_and_external_restore`/`receiver_scope_isolation_refresh_failure_interrupt_and_cleanup`，含 `passed`、布尔 `checks`、按成功场景精确校验的全整数 `summary`、固定四项 `limits`、仅本次工作区清理与脱敏（不含原文/键/ID/路径/SQL/异常；失败模板可校验）；`test [--json]` 固定入口，CLI 仅 `drill`/`test [--json]`、无外部路径参数、拒绝缩写并脱敏错误参数。`d29` 纳入 `list`/`test`/`drill`/`accept` 必需组与计数（15 测试/3 场景）；双 Python `-B -W error` 专项与完整 `accept`（360 测试/98 场景/120000 行基准，保留原 D10–D29 330 测试/92 场景、D10–D28 315 测试/89 场景与 D10–D25 265 测试/80 场景）验证。
- **限制**：仅本地合成 SQLite 小表夹具与受控连接；不承诺识别全部记录与证据的协调回滚/改写，不引入外部可信状态、自动修复、生产保留/分页策略或正式协议/SLA。

## D30 有界批量分页与单次全量审计复用

- **依据与目标**：依据 `docs/api/engineering-contract-standard.md` §5，解决 D28 同一流连续翻页每页重复全量审计的成本；直接复用 D25 真实分页/页构造/绑定/游标、D26 单一短读事务与钩子、D27/D28 全流审计与校验点，不另造协议、不改变旧 `fetch_page` 入口或单页合同，不做 D31。
- **内部受控批量入口**：`pagination_recovery_drill.py` 新增 `fetch_page_batch(stream, conn, context, *, cursor=None, page_size=2, max_pages=MAX_BATCH_PAGES(8), read_hook=None)`；`max_pages` 严格 int 非 bool 且 1..8，`page_size` 严格 int 非 bool 且 1..5，非法参数稳定返回 `invalid_request` 400 且无 page/cursor；入站 cursor/context/权限/水位/实例代次错误保持原稳定分类（`unauthenticated`/`permission_denied`/`resync_required`+`snapshot_required`），无外部路径或应用协议参数。单个短读事务内完成一次完整 `_audit_stream_rows` 全流审计，再从同一已审计行集通过共享 `_page_from_audited_rows` 连续构造最多 `max_pages` 个原 `PAGE_FIELDS` 页面（每页独立 `has_more`、`page_binding`、`next_cursor`，可直接按顺序喂给 D25/D29 真实 `apply_page`）；`read_hook` 仅按一次读事务触发 `after_cursor_key`/`after_instance`/`after_state`/`after_events`/`before_return` 各一次。事务在成功、错误、中断、钩子异常和页构造中途异常时均回滚释放，无部分 pages/成功 cursor；旧 `fetch_page` 改用同一页构造/绑定 helper，旧测试与单页合同不变。
- **语义与拒绝边界**：`has_more` 逐页沿用旧单页语义（存在下一事件为真，恰好整页末页为假），外层 `has_more` 等于末页 `has_more`；空流/尾页空页返回一个空页且 `has_more=false`，尾部分页和上限截断正确，续批从末页 `next_cursor` 继续且与逐页基线逐字段一致。每批均重新全量审计该范围所有保留实体/历史账本/事件行，无跨事务缓存、无跳过审计、不以逐页 `fetch_page` 冒充批量；当前页外/批外损坏整批拒绝且无部分结果或成功游标，下一批重新审计能识别新提交、批间损坏、水位清理、旧游标与代次变化；只有已提交页面的游标可用于断点续传（批量外层 `next_cursor` 仅代表末页，未提交前不作为已提交断点）。D28 全流防线保留，每批成本仍为 O(该范围保留行数) 全扫 + O(`max_pages`×`page_size`) 页构造，内存按实际行数有界，无外部可信状态或自动修复。
- **对照基准与观测**：60 事件、页长 2、每批最多 4 页的合成对照中，逐页基线 30 次 `fetch_page` 真实审计调用/30 次查询；批量 8 批共 30 页，真实审计调用 8 次/查询 8 次，事件行扫描 1800→480、全部审计输入行 3780→1008，实测耗时约 48ms→13.5ms（真实 `perf_counter` 观测，随机器波动，不设墙钟提速门槛）；输出页与逐页基线逐字段相等，接收端底表/校验点由独立断言核对，后续同 ID 重复页跳过且保留历史首见记录。`d30` 报告记录实测调用/行数/微秒数及状态关系，不硬编码结果。
- **JSON 演练与验收**：`batch_page_drill.py drill` 输出 `format="u-aetheria.batch-page-report-v1"`、3 个必需命名场景 `batch_matches_sequential_baseline_and_audit_cost`/`batch_boundaries_has_more_and_whole_batch_rejections`/`batch_partial_apply_reopen_response_loss_and_cleanup`，含 `passed`、布尔 `checks`、按成功场景精确校验的全整数 `summary`、固定四项 `limits`、仅本次工作区清理与脱敏（不含原文/键/ID/路径/SQL/异常；失败模板可校验）；`test [--json]` 固定入口，CLI 仅 `drill`/`test [--json]`、拒绝缩写与错误回显。`d30` 纳入 `list`/`test`/`drill`/`accept` 必需组与计数（15 测试/3 场景）；15 专项测试覆盖逐页基线对照、空流/尾页/整页/截断、参数/上下文/调用方事务保护、60 事件真实观测、批外损坏整批拒绝、批间重审/新提交、旧游标/跨范围/水位清理/代次切换、部分应用重开续传、回包丢失重放、有效重复、读钩子异常/中断、双连接并发交接、跨范围隔离、清理快照/代次切换接收端应用、页构造中途异常无部分结果、严格报告/CLI 脱敏/sentinel 清理。
- **限制**：仅本地合成 SQLite 小表夹具与受控连接；每批仍全扫保留范围，批量仅减少重复审计/查询调用而不改变单次全扫成本；无跨事务缓存、无外部路径或正式应用协议、无生产性能/SLA/自动修复承诺，不覆盖真实数据库或整库协调改写。

## D31 接收库整体回退检测与同步进度对账

- **契约依据与边界**：依据 `docs/database/ownership-and-transaction-contract.md` 的 Client 原子应用缓存/cursor 后报告进度语义与 `docs/api/engineering-contract-standard.md` §5。仅本地独立合成演练，不增加正式协议/应用表/策略、不调用 Host/Core/网络、不改应用 schema/迁移/角色策略。D29 只能证明单接收库内部一致，若接收端 `projection_entities`/`event_dedup`/`sync_state`/`receiver_audit_checkpoints` 被一起恢复到自洽旧状态则本地无法发现；D31 在接收端以外、复用现有受控合成源端库的独立表 `receiver_progress_acks` 按 `workspace_digest+owner/character/pairing/scope` 保存最后确认进度，仅含 ack 版本、server_instance_id、实例代次、最大序号、删除水位、真实签发 cursor 摘要、语义状态摘要与 `ack_digest`（以源工作区真实游标密钥对全部语义字段/workspace/范围/版本计算的固定 HMAC-SHA256 记录完整性摘要）等固定元数据，不保存原始事件、实体内容或游标原文。
- **受控入口与绑定验证**：新增 `reconcile_progress`（只读对账分类）、`confirm_progress`（独立源端写事务重读/比较/单调确认）、`apply_page_reconciled`/`apply_snapshot_reconciled`（先对账、内部 `pre_apply_guard` 在 D25 接收端写事务内再次对账/边界检查，阻止回退被页面或新快照覆盖，随后调用真实 D25 `apply_page`/`apply_snapshot`，提交后再独立上报确认）；原有离线 D25 API 保持可用且默认无额外进度要求，明确只有 D31 受控入口提供额外保证。每次校验双方受控合成库归属/链接/工作区 meta 与实际源游标密钥一致，只采信已提交、重新读取且通过 D29 完整审计的接收状态；persisted cursor 必须等于按源工作区真实签发规则为当前范围/实例/代次/序号/水位生成的规范游标；进度须与当前源库实例/代次/水位边界绑定。新实例代次或清理水位须通过匹配当前可信源边界的快照推进，旧页/旧代次/旧水位/跨范围/跨工作区游标稳定拒绝（`source_boundary_changed`、`progress_binding_mismatch` 等），正常代次切换/清理快照可前进。受控应用失败时不沿用旧 precheck 进度：包装真实 `after_commit` 钩子记录提交到达证据，并以只读重读 D29 审计后的实际接收状态/确认对账；验证为提交前回滚报 `apply_outcome=rolled_back`、`receiver_commit_state=rolled_back`、`receiver_committed=false`，提交后失败报 `committed_unconfirmed`/`committed`/`true` 且带真实新 `receiver_progress` 与旧 `acknowledged_progress`/未确认盲区，既无提交证据又无法验证或状态异常变化报 `indeterminate`/`receiver_committed=null` 且不填旧进度；三者均 `blind_retry_allowed=false`、不自动写确认、保留顶层失败与 apply 错误码并透传真实 `snapshot_required` 等安全信号，页面与快照路径均以重开对账/无重复重放验证。
- **回退检测、单调确认与盲区**：对账比较接收端与既有确认的实例代次、实例身份、删除水位、最大序号与语义状态摘要（排除 `updated_at`/`applied_at` 本地时间及 `last_snapshot_digest` 等非语义重写信息），正常相同位置重放、等价快照及重放不误判且不重写确认；整体回退/低代次/低水位/低序号返回 `progress_rollback_detected` 且不自动降低或提升进度，状态同位置异内容返回 `progress_state_conflict`，确认记录每次读取先用覆盖全部语义字段/scope/workspace 的 `ack_digest` 验证自身完整性，单字段损坏、重复、外部 workspace、非真实签发游标摘要或损坏 `ack_digest` 均在比较/前进前返回 `progress_ack_corrupt`（接收端已领先未上报、源实例代次或清理水位更新时同样拒绝且不覆盖源确认/接收端）；验证通过却存在同位置不同语义状态摘要时保留 `progress_state_conflict` 分类，损坏或矛盾记录不静默覆盖。删除/移走全部确认或协同重写仍属检测盲区，不声称可识别。确认在源端 `BEGIN IMMEDIATE` 事务内重读源边界、接收状态与既有确认并比较后才单调写入，迟到/旧确认不倒退；接收提交与进度上报分离、不假设跨库原子性，确认前中断或提交后回包丢失可重开对账：接收已提交但未确认标为 `unacknowledged_progress`/盲区并由确认或重放补齐，确认已提交但回包丢失重开对账为已确认，不产生重复效果。无既有确认、既有确认前未上报进度、接收端整体回滚与确认行整体消失无法区分时均明确标记 `detection_blind_spot`/原因；不声称识别源库与接收/进度两库协同回退或改写，不自动修复，需要外部可信还原后恢复/续传。
- **故障与边界验证**：受控入口在源端/接收端调用方已有事务时抛出安全错误且不误回滚调用方事务；确认事务故障/中断回滚源端进度写入、清理写登记与 journal，无锁/sidecar 残留；应用提交后进度故障或中断保留接收已提交状态供重开对账；D30 批量仅预取的未应用页尾不会进入确认；跨范围确认与接收行相互隔离；`_restore_receiver_scope`/`_restore_ack_rows` 仅为本轮自建合成行的安全事务夹具（不替换库文件），用于构造可被 D29 自检通过的整体回退并验证 D31 先于写入/上报发现、拒绝且不覆盖痕迹，外部还原后按真实游标/快照继续；专项覆盖页面/快照提交后回包丢失重开对账、提交前回滚保留 `snapshot_required`、观察不可用时的 `indeterminate`、领先确认损坏与实例/水位更新损坏拒绝，以及单字段损坏与有效记录证据同位置冲突的分类区分。
- **JSON 演练与验收**：`progress_reconciliation_drill.py drill` 输出 `format="u-aetheria.progress-reconciliation-report-v1"`、3 个必需命名场景 `progress_advance_replay_snapshot_and_batch_partial`/`progress_rollback_ack_corruption_and_safe_stop`/`progress_scope_isolation_unknown_outcome_and_fault_boundaries`，含 `passed`、布尔 `checks`、按成功场景精确校验的全整数 `summary`、固定四项 `limits`、仅本次工作区清理与脱敏（不含原文/键/ID/路径/SQL/异常；失败模板可校验）；`test [--json]` 固定入口，CLI 仅 `drill`/`test [--json]`、拒绝缩写与错误回显。`d31` 纳入 `list`/`test`/`drill`/`accept` 必需组与计数（15 测试/3 场景）；双 Python `-B -W error` 专项与完整 `accept`（含 d25–d31 额外回归）验证。
- **可信假设与限制**：仅本地合成 SQLite 小表与受控连接；进度确认存于同一受控源端合成库但独立于接收端，若源端（连同进度确认）与接收端整体协同回退/改写为另一自洽旧态、删除/移走全部确认导致无确认历史，或接收提交与确认之间未上报区间，D31 仅能标记盲区而无法证明未发生回退；不引入外部可信硬件/服务/正式协议，不自动修复，不提供生产性能或 SLA 承诺。

## D01 限制与非目标

- 仅支持本工具固定生成的合成 schema（`drill_meta`、`parents`、`children`）；不是通用数据库检查器，不提供外部数据库路径入口，也不做修复。
- 锁只在同一本地工作区内串行化变更操作，且为立即失败策略（没有排队/阻塞等待或超时等待队列）；不协调多个工作区，不提供备份保留/轮转/清理、增量备份、压缩、加密、远程复制或 UI。
- SQLite 忙锁超时是固定的本地有界常量（连接 0.25s、在线备份截止 0.5s、重试间隔 0.01s），不提供 CLI 调参；适用于本合成小库，不用于调整生产数据库锁参数。
- `SHA-256 + backup.json` 用于发现损坏和相对元数据的篡改，不是数字签名；能同时恶意重写数据库和元数据并重新计算摘要的攻击者不在首版防护范围。
- `PRAGMA integrity_check`/`foreign_key_check` 验证 SQLite 结构与已声明外键，不验证业务语义；本 spike 的合成数据摘要仅针对固定合成表。
- 依赖 POSIX 文件系统与本地 `flock` 语义（同目录 `os.link`、目录 `fsync`、`os.rename`、`fcntl.flock`）；未在 Windows、网络文件系统或分布式锁环境验证。
- 仅在本机当前登录会话的 SSD1 工作树上用 Python 标准库 SQLite 验证；未做长时间高并发压力、随机 SIGKILL 时序扫描、断电/内核崩溃恢复，未接入真实应用或日用数据。

## D01 验收标准

1. 执行 `python3 -B spikes/data-integrity/integrity_drill.py drill` 退出码 `0`，JSON 中 `status` 为 `ok` 且 11 个场景全部 `passed: true`。
2. 执行 `python3 -B spikes/data-integrity/integrity_drill.py test` 退出码 `0`，18 个测试全部通过（`python3.12` 与默认 `python3` 均以 `-B -W error` 重复验证）。
3. 正常库与 WAL 场景：`integrity_check` 为 `ok`、`foreign_key_check` 为空；WAL 已提交的 1001/1002 进入备份和恢复结果，未提交的 9999 不进入；恢复后可复核合成数据，源库与已有备份字节不变。
4. 损坏、截断、外键异常：`check_database()` 返回失败；`backup_database()` 拒绝且不发布备份或残留暂存项；源文件不被改动。
5. 备份校验：干净备份可重复通过；数据库字节篡改、元数据摘要/合成摘要篡改、附加 sidecar、截断/损坏备份均被拒绝，恢复随之失败且无误报。
6. 异常中断：注入异常与子进程硬杀均不发布不完整结果；源库和已有备份保持完好；清理暂存后可恢复、重试成功。
7. 隔离恢复：恢复到独立新文件并通过一致性与合成数据复核；拒绝原库、已有目标、路径别名、符号链接、硬链接、sidecar 残留、恢复目录外路径和符号链接父目录。
8. 并发与忙锁：两个独立进程竞争同名备份/同一恢复目标时仅一个成功，另一方明确失败且不覆盖；活跃暂存不被清理；SQLite 独占锁下备份在限定时间内失败、无忙等、无发布，释放后可重试成功。
9. 发布后中断：备份发布后中断并重新打开工作区仍可校验，清理不伤备份；恢复 `os.link` 后、删除暂存链接前中断会留下同 inode 硬链接对，清理仅移除暂存使目标 `nlink=1`，重复清理无害，内容/摘要/源/已有备份正确。
10. 运行结束后无 `.runtime/`、`__pycache__`、孤儿进程或生成物残留；`git status` 仅显示 `spikes/data-integrity/` 下修改。

## 已验证环境

- 系统：macOS，工作树位于 `/Volumes/SSD1/.codex/worktrees/dsh-d01/U-AETHERIA`（分支 `lgw/dsh-d01`，D31 基线 `5deb5b114d430961748abea608350f56da33e35c`；D30 基线 `5c648a6551ffd40d6c6e7358321338329acd02db`；D29 基线 `c1c49d7057bcb2cd19beaac4c8f257c70367f363`；D28 基线 `c7fc320ab2f2388d9bca01a944caca203748d1d7`；D27 基线 `f056c13398cbe7d9cd1bf789433831f118bfe6a2`；D26 基线 `8ca01d8e2fa6ef36ea6cc0c2a77d59f775478a8b`；D25 基线 `de50c8993383195205565f35b4f5c00ab06ed7c6`；D24 基线 `e5a0d0347f11c4b4134790e045e88022fbe1f428`；D22/D23 基线 `0aad1af120195f38b8a04b63a24319fdb99a7f66`；D20/D21 基线 `796cedda4c1970fd36761f087c278b2e36cba350`；D18/D19 基线 `f8feae99f39ad5375f7f9b7498fef7cef3824831`；D16/D17 基线 `6452c5b7bc7d403818f7579c27f16af146b294f1`；D14/D15 基线 `43c4ddfe465396d08090197b38d5c6e86caf51fc`；D12/D13 基线 `ce934494ed75f410b005e0f79f47aae55be9e821`；D10/D11 基线 `f64f70efb7dff1a58840ba31744818e3984f91d6`；D07–D09 基线 `a9240032f54f79e1ea9297e5a0ec9e7dbdc51184`；D05/D06 基线 `cecac13f9b07ebd571fbb1317cf716a2e83e06b0`）
- Python `3.15.2` 与 `3.12.13`（标准库），均在 `-B -W error` 下验证；默认 Python 对应 SQLite `3.54.1`
- D01：18 个测试、11 个场景；D02：14 个测试、6 个场景；D03/D04：16 个测试、5 个场景；D05/D06：13 个测试、3 个场景；D07–D09：11 个测试、3 个演练场景 + 1 个 120000 行固定完整基准（D09 演练固定 1680 行，独立于该基准）；D10：11 个测试；D11：15 个测试与统一完整验收；D12：9 个测试、1 个秒级快速场景 + 独立固定 1800 秒 `soak`（`accept` 不含正式长测，单跑命令见上，正式结果以运行报告为准）；D13：8 个测试、5 个场景（含跨 Python 实际交接与离线禁止激活标记）；D14：10 个测试、4 个场景；D15：15 个测试、4 个场景；D16：9 个测试、4 个场景；D17：10 个测试、4 个场景；D18：13 个测试、5 个场景；D19：13 个测试、6 个场景；D20：12 个测试、3 个场景；D21：12 个测试、4 个场景；D22：12 个测试、3 个场景；D23：14 个测试、3 个场景；D24：14 个测试、3 个场景；D25：16 个测试、3 个场景；D26：17 个测试、3 个场景；D27：18 个测试、3 个场景；D28：15 个测试、3 个场景；D29：15 个测试、3 个场景；D30：15 个测试、3 个场景；D31：15 个测试、3 个场景；当前合计 **360 个测试、98 个演练场景** + 1 个 120000 行/1200 读/240 写基准（原 D10–D30 345 测试/95 场景、原 D10–D29 330 测试/92 场景、原 D10–D28 315 测试/89 场景、原 D10–D27 300 测试/86 场景、原 D10–D26 282 测试/83 场景、原 D10–D25 265 测试/80 场景、原 D10–D24 249 测试/77 场景、原 D10–D23 235 测试/74 场景、原 D10–D21 209 测试/68 场景与 D10–D19 185 测试/61 场景保留）；均仅使用本工具生成的临时合成库/合成包，未接触任何日用/真实数据库，未运行 Host/Core/业务初始化。
