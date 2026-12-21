# M7 大脑 v3 验收与静默观测

## 复验

使用本机已安装的 ONNX 权重设置 AETHERIA_MEMORY_ONNX_DIR。单独运行以下命令，保留全部样本。两个负载脚本只生成隔离的合成库。

- python3 -B -m m0.tests.experience_load_benchmark 同库 1,024 条独立观察、64 个来源窗口、513 条已审核记忆。先建 ONNX 索引，单列一次首建，以及 100 次从 prepare 到 build_live_memory 返回的组装。检查实际命中、互动日、概述、来源上限和 P95 ≤15 ms。
- python3 -B -m m0.tests.recall_load_benchmark 单独测 513 条，空服务 30 次、热态 100 次、三路 300 次。要求全命中，后两组 P95 分别 ≤10 和 ≤20 ms。
- python3 -B -m unittest m0.tests.test_companionship m0.tests.test_chapters m0.tests.test_evolution m0.tests.test_reply_status m0.tests.test_continuity
- node --test m0/tests/test_live_transport.mjs
- 带本机 DSH 路径运行 chapters、care、evolution、continuity、natural_chat 等 integration 模块。

## 权限与数据

保留 v30。chapter_reviews 仅提供旧授权原始字节。新授权绑定 chapters_v2 和新版反思指令。只对相同绑定且摘要匹配的旧审批续接 after。核对原额度、分类、关怀和双向历史授权。新旧章节一并失效和修剪。回退旧程序前须停机独占并备份当前库，旧程序对新扩展授权默认关闭。不得用遗忘前备份恢复用户历史。

同一授权期内以新增候选行推进日期集合。撤回在同一事务轮换经验修订号。权限、召回代际、外部写入或时效改变时重建轻量状态，按 128 行分批核验准入编号与散列。原文只核验本次候选，状态不保留原文。批处理和切窗后预热。摘要由本人原话中的主题摘录合并，回应状态仅来自单独获准的只读核对。跨项目只保留有原词依据的话题，不能把做法套到别的项目。临时拒绝玩笑约束半小时，明确长期边界优先。余韵最多三日，半衰期一天，仅在开场注入。已进入对话的轮次不重复注入跨窗概述和整窗摘录，保留按问题检索的片段。未反思的当前输入由前台模型按当下表达处理。

## 计数

Core 的标准错误由本机 Host 日志接收。只汇总 growth_v2 前缀后的 JSON。ts 为秒。按版本、按 lane 分开汇总，未发出和 brake 单列。reflection 与 chapters 分别累加 sent、parsed、evidence_valid、persisted。分母为实际记账的已发批，另算相邻阶段转化。章节只推进游标无新证据不算落库。部分拒绝和成功可以同批出现，reasons 不能相加推导失败批数。异常终止时以 memory_batches 的 sent_at 和最终状态核对未结批。

章节实质落库率为 sum(substantive_saved) / sum(substantive)，正常跳过率为 sum(skipped) / sum(skip_expected)。只计已发送批，分母为零时不报百分比。按模型声明的 fresh 证据和节点在校验前分组，混合批以新增优先。新增节点被拒仍占分母。只有无新增、纯撤回、寒暄、纯提问等批次成功推进游标且无其他错误时才算正常跳过。未能分类的发送失败或无效响应计入 unclassified，三类总数应等于 sent。模型漏报仍需对照仿真脚本核查。

概括标题只用于归类，不充当事实、活动证明或原话。撤掉来源后重新选取有依据的标题，逐节点核验原文、编号和日期。

timeout 表示超时，format 格式错误，stale_id 无效编号，boundary 边界或反例，window 切窗失效，invalidated 授权或快照失效，cancelled 任务取消，transport 传输失败，storage 持久化失败，scene_unanchored 场景无原文锚点，evidence 证据错误，empty 无新增可存证据。projection 的 us 用于统计 P50、P95，off_scene 为该轮剔除集合的去重来源数。日志不写对话、提案、编号或散列。

后台静默计数，使用隔离仿真复核事实归因、跨窗连续性、个性化可撤回性、情绪与界限。无需手工填表或等待固定天数。发现隐私串用、遗忘复活或越权立即暂停对应链路。P2 和工具执行须另行评估与授权。

## 单一模型与授权迁移

A 线前台、提取、复核、反思、章节与关怀均只允许 DeepSeek V4.1 Flash 1214（本机 API ID 为 `deepseek-flash`），测试共用这一限制。旧版说明中的后台模型安排已废止。加载配置、校验批次和实际发送时均检查绑定，任一角色不匹配就拒绝请求。更换绑定时停用旧授权，新授权须再次核对历史起点、用途、类别与批次额度。只读备份不作为运行配置。

## 真实复验发现的编号漂移

一次纠偏会改变下一次请求中的活动编号。即时纠偏、反思和章节共用撤回证据，同一来源已执行的撤回不能在下一份编号表中再次生效。同次明确指定的多个目标一起处理。静默反思优先处理最近日期，同日按原话顺序处理，避免收尾句抢在主题前。重复纠偏拒绝与仅推进游标的空批均按实际结果记账。
