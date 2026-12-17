# A93 结构化对话和记忆协议

从 A91 和 PR-2 的本地优先架构继续。默认关闭。在 live Core 同时设置 `AETHERIA_UNIFIED_GATEWAY=1` 和 `AETHERIA_SCHEMA_PIPELINE=1` 启用。移除后一个变量并重启即可回到 PR-2 的新请求路径。旧请求仍按实际发出的协议恢复。权限、撤销、花费和已交付文本均不回滚。无需迁移数据库或变动原生显示组件。

## 一轮对话

1. Core 在本机私密和遗忘控制之后，向宿主提供的可信异步接口 `config.local_intent(instruction, text)` 请求 `intent_decision_v1`。接口仅接收这两项参数，当前产品启动器没有配置本机分类模型。缺席、400 ms 超时、异常和无效 JSON 都按无指令、无查询继续。按原有检查拒绝失效会话。本机分类不能获取聊天额度，不能从会话请求注入后端。没有 SQLite 事务或已发放的消息租约跨过分类等待。
2. 请求人、接收者、转述或假设、否定、置信度、原文引证和建议时长分别校验。仅本人直接明确指令可以触发动作。暂停阈值为 0.75，时长限制为 60 到 240 分钟。沿用原有静默、简短确认、继续安静和拒绝续聊的独立入口。重放复用原操作，安静时段与显示回执照常生效。
3. 查询只保留到操作领取，受角色、会话和代际约束。允许一个已定义的本人主题和最多四个当轮连续原文片段。先由 MemoryProjection 按主体、权限和独立回忆授权筛选，再以主题限定范围和原文匹配长度排序。不合并同名人物，不扩大关联事件依赖。无查询时不补猜，重启丢失临时查询也不重取。清单中的 recall_counts 记录查询规模、进入打分、命中、排名入选和预算后条数。版本、来源与实际路径由原清单记录，下发内容另查请求见证。
4. 在原有准入归档中加入 grounding。随机前缀和序号依次指向本轮本人、历史条目、已批准记忆、角色字段与角色身份。服务端仅获准看到本次投影，权限和版本映射留在 Core。生成指令直接选择新协议，绕过旧中文指导与逐句裁决。每一段声明须无缝拼回原文，事实、角色信息和栖光原话分别限制证据类型。原话须与已交付文本逐字匹配，声明上次完整交付还须有原样回执。没有回执时保守拒绝完整性声明。
5. `grounded_reply_v1` 在整份核验前不提供 delta 或流式前缀。见证有效但结构或引证错误，状态为 failed，get 和同操作重放带 `failure=grounded_reply_rejected`、`retryable=true`。重新发起须使用新操作，仍检查权限和预算。无自动重抽、替代话术或部分发布。见证损坏保留 unknown。仅验过见证的请求归档决定投影版本，热完成和冷恢复共用代码。

## 异步抽取

- `memory_extraction_v1` 沿用单独确认的整条选取，或另行授权的完整消息后台发现。协议版本进入授权摘要，旧授权不能直接复用。旧的窄范围自动提取授权不支持整条消息，结构化模式不提供该授权。选取只接受完整原文，拒绝通过截短改变归属。原有私密控制、来源资格、发送前复核、时限、额度和单次记账继续生效。
- 普通聊天完成的事务只登记机会。后台任务等待独立调度。新聊天先终止写入资格并发出取消，前台无需等待旧传输结束。提交前重新核对权限和尝试状态。迟到结果不能越过已终止的记录。
- 仅完整、可表示的本人持续性事实可进入待审候选。字段和存储主题有固定结构，实体内容来自原文。不得自行创建 Actor、主题键或目标版本。原表只有单主题的当前版本，开放偏好共用 preference.other，不能据此表达多个独立长期偏好。沿用原编辑限制，新主题的自由改写仍有限制。计划、结果、转述、关系和修正等无法无损表示的情况记 unrepresented，不写入事实。没有提供目标版本时，非空目标引用直接无效。模型输出不会写入永久人格。
- 对话可见来源不自动成为抽取来源。确认候选后仍需独立授权该版本用于跨会话回忆。撤权、遗忘和传递依赖继续由原账本执行。

## 复验

使用全新临时目录、已有本机 SDK 和模拟端点。以下检查无需付费凭据。先清除服务凭据并把 DSH 指向本机已安装的 CLI 文件。

```sh
umask 077
out="$(mktemp -d /Volumes/SSD1/a93-check.XXXXXX)"
export TMPDIR="$out" PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.
unset AETHERIA_SCHEMA_PIPELINE AETHERIA_UNIFIED_GATEWAY
python3 -B m0/tests/eval_open_zh_runner.py --offline --output "$out/old"
python3 -B m0/tests/eval_open_zh_runner.py --gateway fixture --output "$out/new"
python3 -Bm unittest m0.tests.test_evidence_verifier m0.tests.test_schema_pipeline m0.tests.test_model_gateway
node --experimental-sqlite --test m0/tests/test_live_transport.mjs
python3 -Bm m0.tests.schema_pipeline_integration --dsh "$DSH" --output "$out/integration"
python3 -Bm m0.tests.model_gateway_integration --dsh "$DSH" --races --output "$out/races.jsonl"
python3 scripts/local_checks.py --output-parent "$out"
```

集成夹具在内部开启双开关，旧网关回归保持 Schema 关闭。离线对照保留 PR-1 的全部位置和旧指标。按同一规则给合理稿和错误稿装入可追溯的相同来源，再分别破坏编号。真实引用仍可能对应错误推断，模型也可能把事实标成感受。脚本不对这两类问题打语义分。召回矩阵分别注入无查询及两个主题，用于核验筛选和预算，不代表模型选择了正确主题。新增留出集与原数据分开。

真实模型仍需分开测自然首答、后续、同稿结构归因、安静与转述、跨会话开放偏好、混合真假、事件发展、未交付原话及撤权。需另行批准模型、数据范围、目的和费用。达到产品门槛前保持默认关闭。
