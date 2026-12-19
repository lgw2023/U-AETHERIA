# 窄范围 M0 运行骨架

在仓库根目录操作。需要 Python 3.12 或更新版本。真实 DSH 路线需要 macOS、Node.js 26 和 npm。用私有状态目录，各命令传入同一个短路径，例如在每个终端设置 `AETHERIA_M0_STATE=/tmp/aeth-m0-demo`。目录由 Host 以 0700 创建或复用。

## 启动真实 DSH 和本地合成 Provider

```sh
npm ci --ignore-scripts --prefix m0/runtime
python3 -B -m m0.tests.provider --port 8765
```

在另一个终端启动前台 Host。Core 和 DSH 都由它管理。

```sh
AETHERIA_M0_STATE=/tmp/aeth-m0-demo
python3 -B -m aetheria_m0 --state "$AETHERIA_M0_STATE" start \
  --adapter dsh --node "$(command -v node)" \
  --dsh m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js --provider-port 8765
```

再打开一个终端查询和操作。等 `status` 显示 `runtime: ready` 后开始。

```sh
AETHERIA_M0_STATE=/tmp/aeth-m0-demo
python3 -B -m aetheria_m0 --state "$AETHERIA_M0_STATE" status
python3 -B -m aetheria_m0 --state "$AETHERIA_M0_STATE" submit --id demo-1 '你好'
python3 -B -m aetheria_m0 --state "$AETHERIA_M0_STATE" watch demo-1
python3 -B -m aetheria_m0 --state "$AETHERIA_M0_STATE" get demo-1
python3 -B -m aetheria_m0 --state "$AETHERIA_M0_STATE" cancel demo-1
python3 -B -m aetheria_m0 --state "$AETHERIA_M0_STATE" stop
```

`submit` 返回排队或原 operation 状态。调用方重试同一输入时应保留 `--id`，同 ID 换内容会返回 `id_conflict`。取消只受理当前有 DSH turn 身份的回合，结束后的取消返回 `accepted: false`。CLI 可用 Ctrl-C 或 `stop` 收尾，停止命令等待 Host 关闭监听。状态目录保留业务 SQLite、独立运行时目录和合成工具标记，复测可用新的短目录。

无 DSH 的进程与队列验证使用单独的状态目录和 `start --adapter mock`。Mock 输入 `hold` 可用于在另一终端测试取消。

## 回归命令

```sh
python3 -B -m unittest discover -s m0/tests -v
python3 -B -m unittest discover -s spikes/dsh-runtime -v
python3 -B -m m0.tests.integration \
  --node "$(command -v node)" \
  --dsh m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js
```

第三条在 macOS 启动真实 Host、Core、DSH 及本地合成 Provider，包含三处工具强杀。故障注入只针对回归自身启动的进程和临时目录。D6 探针仍有[独立入口](../spikes/dsh-runtime/README.md)。运行范围、故障语义和证据见 [M0 初验报告](../docs/implementation/m0-runtime.md)。

## M0.1 历史重建

M0.1 引入了 SQLite v2 原地升级。当前 Core 在同一迁移链中继续升级至 v6。新 DSH Session 恢复可用的近期历史，`status` 的 `context` 显示当前快照版本、序号范围、裁剪和 Hash。完整历史由 Core 保存。测试用例覆盖升级失败回滚、消息角色投影、多工具和独立终态。

```sh
python3 -B -m unittest discover -s m0/tests -v
python3 -B -m m0.tests.context_integration \
  --node "$(command -v node)" \
  --dsh m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js
python3 -B -m m0.tests.history_benchmark
```

第二条在 macOS 上以锁定的真实 DSH 和合成 Provider 强杀测试进程，并验证重建。第三条用运行时 Schema 测量 50,000 个合成回合。M0 原有真实 DSH 回归仍可独立运行。[M0.1 合同与初验](../docs/implementation/m01-conversation-history.md)。

## M0.2 按 Session 冷读与预算校准

在仓库根目录分别执行。第一条是 本地 contracts 组的 Node 单测。第二条在 macOS 跑真实进程和本地合成 Provider，含 M0.1 的故障回归及实际旧 Session 跨页查询。第三条用锁定的 DSH 持久层独立测量冷读，输出合成数据的指标。两项真实 DSH 命令先执行 `npm ci --ignore-scripts --prefix m0/runtime`。

```sh
node --test m0/tests/test_reconciliation.mjs
python3 -B -m m0.tests.reconciliation_integration \
  --node "$(command -v node)" \
  --dsh m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js
node m0/tests/dsh_history_benchmark.mjs
```

可选的 Tokenizer 校准使用独立 Python 环境，仅读取发布方的固定版本词表并对合成语料本地计数。脚本校验版本和 SHA-256。

```sh
token_dir=$(mktemp -d)
python3 -m venv "$token_dir/env"
"$token_dir/env/bin/python" -m pip install 'tokenizers==0.22.2'
curl --fail --location --output "$token_dir/tokenizer.json" \
  'https://huggingface.co/deepseek-ai/DeepSeek-V4-Flash/resolve/60d8d70770c6776ff598c94bb586a859a38244f1/tokenizer.json'
"$token_dir/env/bin/python" -B -m m0.tests.token_budget \
  --node "$(command -v node)" --tokenizer "$token_dir/tokenizer.json"
```

[M0.2 报告与基准结果](../docs/implementation/m02-context-reconciliation.md)

## M1.0 角色文字对话

沿用顶部的 Host 和合成 Provider 启动方式。也可用 `--adapter mock` 启动本机夹具。运行时仅在私有 Unix socket 上接受命令。下面的 `CHARACTER` 和 `CONVERSATION` 分别取创建命令输出的 ID。

```sh
aeth() { python3 -B -m aetheria_m0 --state /tmp/aeth-m0-demo "$@"; }
aeth character-create '青岚' --description '合成角色卡'
aeth character-list
aeth conversation-create "$CHARACTER"
aeth submit --character "$CHARACTER" --conversation "$CONVERSATION" --id demo-m1 '你好'
aeth watch --character "$CHARACTER" --conversation "$CONVERSATION" demo-m1
aeth conversation-history "$CHARACTER" "$CONVERSATION" --limit 10
```

已配置 Host 可直接从桌宠按名称选择角色、绑定会话和发送文字。[快捷聊天](../spikes/avatar/pet/README.md#从桌宠进入绑定会话) · [私有 M0 查询](../docs/specifications/process-ipc.md#ava-a3-本机快捷聊天查询)

历史可把返回的 `next_cursor` JSON 对象原样传给 `--cursor`。继续原对话使用 `conversation-resume CHARACTER CONVERSATION`。同对话可用 `submit --interrupt` 停止正在生成的回合并提交新输入，或用 `cancel --character … --conversation … OPERATION` 定向取消。角色编辑、归档、恢复使用查询得到的 `--expected-version`。复制只包含基础资料。

M1.0 引入了角色作用域的 SQLite v3，当前运行时继续迁移至 v6。旧无角色数据保留为 `legacy/unassigned`，沿用无作用域查询并保持独立。

```sh
python3 -B -m unittest discover -s m0/tests -v
python3 -B -m m0.tests.identity_integration \
  --node "$(command -v node)" \
  --dsh m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js
```

第二条在 macOS 运行真实进程故障和迁移回归，先按顶部命令安装锁定的 DSH。报告、原始证据和仍待评审的接口见 [M1.0 初验](../docs/implementation/m10-identity-conversation.md)。

## M1.1 本机记忆流程

启动 Host、创建角色和对话，先发送一条合成输入，例如「我喜欢咖啡」。用 `conversation-history` 取得对应用户消息的 `source_event_id`，再通过本机命令授权该来源、提取和审核。把输出中的候选 ID 填入 `CANDIDATE`，`SOURCE` 与 `CHARACTER` 取前序命令输出。

```sh
aeth memory-extract "$CHARACTER" --params "{\"source_event_id\":\"$SOURCE\",\"allow\":true}"
aeth memory-candidates "$CHARACTER"
aeth memory-inspect "$CHARACTER" --params "{\"candidate_id\":\"$CANDIDATE\"}"
aeth memory-review "$CHARACTER" --params "{\"target_id\":\"$CANDIDATE\",\"request_key\":\"approve-demo\",\"change\":{\"action\":\"accept\",\"expected_version\":1}}"
aeth memory-search "$CHARACTER" --params '{"query":{"keyword":"咖啡"}}'
aeth memory-audit "$CHARACTER"
```

用 `memory-project` 预览独立投影，参数包括 `conversation_id`、`subject_actor_id` 和当前 `permission_version`。普通对话维持原有历史预算。[本机接口](../docs/specifications/process-ipc.md#m11-本机记忆命令) · [迁移与评测报告](../docs/implementation/m11-memory-pipeline.md)

```sh
python3 -B -m unittest discover -s m0/tests -v
python3 -B -m m0.tests.memory_evaluation
python3 -B -m m0.tests.memory_integration \
  --node "$(command -v node)" \
  --dsh m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js
```

前两条适用于 Linux 和 macOS 合成夹具。第三条在 macOS 启动锁定 DSH 和本地合成 Provider，测试三进程故障及 Forget 后的实际新上下文。

## M1.2 本机人格成长

先用 M1.1 流程汇总并审核来自两个不同回合的「我们完成了散步」，取得 `MEMORY`。当前角色以 v1 起步，用 `persona-get` 取得实际人格版本与权限版本。示例中的 `CANDIDATE` 是评估回执返回的 ID。

```sh
aeth persona-get "$CHARACTER"
aeth persona-evaluate "$CHARACTER" --params "{\"memory_id\":\"$MEMORY\",\"memory_version\":1,\"expected_persona_version\":1,\"permission_version\":1,\"allow\":true}"
aeth persona-candidates "$CHARACTER"
aeth persona-inspect "$CHARACTER" --params "{\"candidate_id\":\"$CANDIDATE\"}"
aeth persona-control "$CHARACTER" --params "{\"request_key\":\"grow-demo\",\"change\":{\"action\":\"accept\",\"candidate_id\":\"$CANDIDATE\",\"expected_candidate_version\":1,\"expected_persona_version\":1}}"
aeth persona-versions "$CHARACTER"
aeth persona-audit "$CHARACTER"
aeth persona-control "$CHARACTER" --params '{"request_key":"restore-demo","change":{"action":"rollback","expected_persona_version":2,"target_version":1}}'
```

启动命令加 `--persona-context` 可在隔离测试目录验证 DSH 实际收到的获准字段。普通启动维持原有发送范围，状态仍显示人格版本。

```sh
python3.12 -B -m unittest discover -s m0/tests -v
python3.12 -B -m m0.tests.persona_evaluation
python3.12 -B -m m0.tests.persona_integration \
  --node "$(command -v node)" \
  --dsh m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js
```

[私有接口](../docs/specifications/process-ipc.md#m12-本机人格命令) · [实测与证据](../docs/implementation/m12-personality-growth.md)

## M1.3 本机关系与情绪

用 M1.1 命令审核两条不同回合的「我们共同核对了分工并各自兑现约定」。将审核回执的 Memory ID 填入 `MEMORY`，`OWNER_ACTOR` 取 `owner` 的 `actor_id`，`CANDIDATE` 取评估回执。

```sh
aeth relationship-evaluate "$CHARACTER" --params "{\"subject_actor_id\":\"$OWNER_ACTOR\",\"dimension\":\"trust\",\"expected_version\":0,\"permission_version\":1,\"memory_id\":\"$MEMORY\",\"memory_version\":1,\"allow\":true}"
aeth relationship-review "$CHARACTER" --params "{\"request_key\":\"approve-rel\",\"change\":{\"action\":\"accept\",\"expected_version\":0,\"candidate_id\":\"$CANDIDATE\"}}"
aeth relationship-get "$CHARACTER" --params "{\"subject_actor_id\":\"$OWNER_ACTOR\"}"
```

用 `--emotion-test-windows` 启动 Host 才会加载本轮情绪验证策略。角色自身情绪用获准共同活动 Memory、角色的 Actor ID、显式 `policy`（`window_hold` 或 `window_fade`）及 `ttl_ms` 提议，经 `emotion-review` 接受。`emotion-get` 按当前时间只读计算。用 `--social-context` 开启 DSH 上下文投影试验。真实 macOS 实测入口为 `python3.12 -B -m m0.tests.social_integration`，沿用顶部安装和 `--node`、`--dsh` 参数。[接口及完整复现](../docs/implementation/m13-relationship-emotion.md)

## M1.4 Cognitive Context Preview

在之前的真实 DSH Host 启动命令后加 `--cognitive-context-preview`，可用隔离合成数据验证统一投影。需要角色测试情绪时另加 `--emotion-test-windows`。有角色和对话的 `submit` 保持原用法，`status` 返回本轮 Manifest。

```sh
python3.12 -B -m m0.tests.test_cognitive -v
python3.12 -B -m m0.tests.cognitive_integration \
  --node "$(command -v node)" \
  --dsh m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js
```

[实测与边界](../docs/implementation/m14-cognitive-integration.md)

### 在已启动的 live Host 应用文字路由

准备固定运行时后，在需要的凭据环境中启动以下命令。为 Renderer 指定同一 `--core-state`，打开快捷聊天的“文字服务…”，填写凭据引用并离线核对。初次使用可以从空的私有状态目录开始。

```sh
python3 -m aetheria_m0 --state "$AETHERIA_M0_STATE" start --adapter live \
  --node "$(command -v node)" --dsh "$PWD/m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js"
```

原有私有 live-route.json 和 route-check 继续使用原 grant 算法。使用设置窗口管理后，外部修改会使已核对版本失效，需在窗口重新核对并显式应用。route-check 读取磁盘及运行它的进程环境。窗口从实际 Core 读取运行状态及凭据可用性。详见[原生操作路径](../spikes/avatar/pet/README.md#从快捷聊天配置当前-host-的文字服务)和[私有方法](../docs/specifications/process-ipc.md#ava-a14-本机文字服务)。

### 开发犬食

从仓库根目录用 `python3 -B -m aetheria_m0.dev --state "$AETHERIA_M0_STATE" start --adapter mock` 启动独立开发状态。其他参数与普通入口相同。开发入口在导入 Core 前默认设置 `AETHERIA_UNIFIED_GATEWAY=1 AETHERIA_SCHEMA_PIPELINE=1 AETHERIA_SCHEMA_V2=1 AETHERIA_EMOTION_PROJECTION=1 AETHERIA_PROACTIVE_HINTS=1`，保留显式覆盖。停止 Host 后将对应项设为 0 再启动即可回退。普通入口不变。仅有 live 适配器才启用完整协议，路由、数据用途和接收方仍须分别授权。

每次真实观察在私有目录按日期、提交、来源批次记录以下计数。仅统计已授权的真实开发会话，去重后按分子 / 分母汇总，分母为零记未观测。标明复核者，区分用户标注与开发助手判读。漏召、审核拦截和抽取失败另列。不保存原文、标识符、密钥或思考内容。合成回归单列。

|指标|分子|分母|
|---|---|---|
|混合锚点库误取率|经复核取错的条目|混合库中经核对的召回条目，按查询单锚点、多锚点、无锚点分层，未命中另记|
|上游非 JSON 偶发率|不可解析为 JSON 的完整响应|要求 JSON 且收到完整公开正文的请求，按用途分组，传输失败和结构错误另记|
|受托与持有误断率|经复核混淆角色的判断|真实对话中经核对的受托与持有判断|

日常桌宠每轮连续观察 180 秒，记录起止时间、资源占用和退出清理。合成窗口回环和独立模型冒烟均不计入上表。主动邀请被抑制时，`surface_unavailable` 表示桌宠窗口报告暂不可用，具体原因需结合窗口状态核对。`busy` 表示系统忙碌或仍在交互后的静默期。

犬食期间跟进两项体验问题。

- [ ] 重新打开人格窗口时恢复仍在排队的反思请求对应的 `_idleKey`，让「取消排队」直接可见。
- [ ] 结合日常反馈微调栖光主动邀请的语气，留意「随时欢迎」是否显得客套。

### 自然流式聊天

在开发入口的「文字服务」里填写 `deepseek-flash`，离线核对会显示「自然流式（只读）」。确认接收方、类别和额度后应用。版本 2 的新草稿使用 `reply_schema=natural_chat_v1`、`role_schema=semantic_roles_v1`、`public_chars=0`，由服务的 token 上限控制输出。协议变更会改变授权指纹，旧配置在重新核准前继续原行为。旧回合恢复仍按当时的协议处理。

- 聊天只请求正文。角色资料、近期对话和获准记忆分别提供，允许自然转述。AppKit 在生成中显示临时前缀，取消后撤掉。Core 仍核对接收方、会话、授权、流完整性和终态，成功后写入完整历史。聊天不要求引证，不改写、拼接或自动重发回复。
- 后台只从授权范围内的本人消息提取。新增候选检查来源、主语、事件阶段，以及对象、关系或约定的原文依据。审核时检查版本和冲突。默认分别核准采纳与文字聊天使用。召回的事件携带当事人类别和阶段，有明确生效时间且已到期的未结事件可提示在本次对话中询问。后台以原消息接收时的本地日期和星期计算「明天」「后天」「下周三」等明确计划日，不把日期或时区增发给提取模型。「下周」没有指定哪天，保留相对时间。核准的未来计划可提前回忆，到计划日才可询问进展。不会自动标为完成或主动联络。
- 「帮我记住下周汇报我好紧张」照常请求栖光的流式回复。只有完成回合才会按现有许可登记。快捷聊天在同一服务授权、同一上下文的最近 20 个已完成回合中显示独立的本地状态。已排队、需确认、已保存到本机与未保存取自实际记录。标签不进入历史正文或模型上下文。「记住这次教训」不显示标签。修改、停止使用仍需在「角色记忆」选择具体版本。

本机开发启动器使用 `python3 -m aetheria_m0.dev`，在导入协议前默认开启下列三个开关。普通入口不自动开启。升级程序不会改写已核准配置。重新核准文字服务会终止未完成的请求，需在「持续认知」重新核对跨会话授权，在「角色记忆」检查逐条文字聊天授权。新提取指令的指纹也会使旧提取许可失效。请先处理需要保留的队列。

自然模式按[记忆闭环设计](../docs/product/a-memory-loop-design.md)的 Stage ① 读取现有授权。Core 在开启记忆类别的路由启动后异步加载 `AETHERIA_MEMORY_ONNX_DIR` 指定的本机模型。进入会话后按授权建立内存索引。未配置、加载中或查询超时时，首轮可在同一权限下按字词与结构字段查找。普通事实沿用现有授权，模型提取的版本还须逐版核准聊天用途。只聊一次、拒绝使用记忆或授权失效时不投递。

混合排序对普通事实、事件、关系和未结约定统一评分。先选最多两条相关的本人稳定偏好或近期未完成计划作工作记忆，再跳过已选版本，合计最多五条，可为空。两组共用一个 `memory[]`，只有本机清单标注工作记忆。重名涉及不同人物时只排除有歧义的候选，第三方不进工作记忆。实际投递与模型回复分别核对。运行 `python3 -m unittest m0.tests.test_natural_recall m0.tests.test_hybrid_recall` 可复核授权、过期、主语、双问、冷启动和撤销。

#### 日常记忆分级试验

开发版的自然流式服务启用记忆类别后，可在「持续认知」选择「核对日常自动保存与聊天使用…」。默认关闭。它单独核准同一角色的跨会话完整消息提取、日常项自动保存与当前文字接收方使用。不设累计上限或到期日，按量计费。切换此选项会替换原后台授权，不把手审队列转为自动处理。原「核对同角色跨会话授权…」继续逐条审核。

候选的存储置信度固定为 0.5，无法据此分级。试验只接受整句可独立核对的本人肯定陈述，如「我一直喜欢喝绿茶」「我明天打算去旅游」。要求模型与原文一致、当前版本无冲突、证据单一且授权仍有效。近期聊天在回复下方单列自动保存的摘要，计划附本地换算月日。「查看」定位到标有「自动」的有效版本，「撤回」停止使用这条记忆并保留原始聊天。只撤销文字聊天用途时，本机记录仍在，回执同步标明已撤销。仅改计划摘要会按原消息接收时间复核计划日，纠正后的新版本仍需单独核准。普通闲聊产生待审候选时不显示标签。后台提取生成的摘要若引入原文没有的协议角色或字段标签，将按无效输出丢弃。出现其他待审事件或未结计划时保留人工核对。具名朋友、含条件、情绪或不确定信息不自动通过。隐私和敏感来源仍在外发前过滤。模型输出不合格时不会保存。

「撤销后台模型授权」会停止新增。已保存版本的文字使用可在「角色记忆」单独撤销。服务、凭据或权限变化使旧绑定失效。核准与逐版用途写入同一个事务，写入失败时保留待审状态。

以下专项使用隔离状态、本地合成服务和锁定的 DSH。原生测试需要 macOS。先按本页开头安装运行时。

```sh
export AETHERIA_UNIFIED_GATEWAY=1 AETHERIA_SCHEMA_PIPELINE=1 AETHERIA_SCHEMA_V2=1
DSH="$PWD/m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js"
python3 -B -m m0.tests.natural_chat_integration "$DSH"
python3 -B -m m0.tests.daily_memory_integration "$DSH"
export AETHERIA_DEV_CONTINUOUS=1
out=$(mktemp -d)
PYTHONPATH=.:spikes/avatar python3 -B spikes/avatar/pet/service_settings_acceptance.py \
  --mode natural --core "$out/core" --output "$out/out" --dsh "$DSH"
```

可选真实专项使用临时库、合成输入、已安装的本地向量模型与上述三个开关。设置 `AETHERIA_MEMORY_ONNX_DIR`、`AETHERIA_TRIAL_KEY` 后运行 `python3 -B -m m0.tests.natural_chat_live "$DSH" --send-synthetic`。会向 DeepSeek 官方接口发送 6 次聊天、3 次后台提取，按服务计费。仅推进测试库的空闲时钟。脚本检查候选、审核、逐版授权和三个空白会话的首问，需结合输出判读误丢和回复语义。

### 开发授权与验证

- 情绪风格需要 `AETHERIA_EMOTION_PROJECTION=1`、角色表达许可和带 `natural_chat_v1` 或 `grounded_reply_v3` 的 v2 路由。将 `current_emotion_style` 追加到记忆、人格或组合类别末尾后须重新核准接收方。只发送当前状态和强度，整块超预算便省略。风格不进入事实证据编号。
- 单次主动跟进沿用 `proactive_followup_preview` 和 `proactive_configure` 的 `followup_memory`、`followup_version`。只生成本地通用邀请，预览不会写许可。已结束事件、已结束关系、关闭的约定和失效祖先均不能触发。自动跟进和模型提示不继承许可。
- 模型生成的单次邀请另需 `AETHERIA_PROACTIVE_HINTS=1` 和独立授权。先用 `proactive_hint_preview` 核对当前会话、记忆版本、官方接收方、提示和额度。用 `proactive_configure` 选择模型模式，`authorization` 使用当前模型授权的 `review`、预览的累计 `max_calls`、空数组 `fields` 以及 `hint` 中的 `memory_id`、`memory_version` 和提示预览的 `review`。仅外发指令、触发类型、角色显示名、语言和通用邀请。模型不接收记忆原文、摘要和证据标识。保留忙碌、频率和静默限制，过期、撤权或版本变化后停发。
- 网关和两项协议开关同时开启时，连续记忆需要带 `semantic_roles_v1` 的已核准 DeepSeek Flash Messages 路由，启用低强度思考。通过 `cognition_api_review` 核对接收方、V3 指令、期限和预算，再用 `cognition_api_authorize` 单独授权。不兼容的配置拒绝发送。只处理授权后的消息。用 `cognition_status` 或 `cognition_history` 核对提议类型和结果，候选保留人工审核。
- 空闲反思使用本地 Core RPC。开启本会话本地认知，按 `cognition_growth` 选取同一字段的 2 至 4 条已审核角色观察。按现有 `reflection_preview`、`reflection_authorize`、再次预览流程核对独立许可。以和 `reflection_confirm` 相同的参数调用 `reflection_defer`，立即返回 `waiting_idle` 回执并占用一次预算。每次仅排一项，等待原界面的有效空闲租约，最长 15 分钟。取消用 `reflection_cancel`，重启不重发。用 `reflection_inbox` 获取待审建议，首次 `before=9223372036854775807`，后续传回 `next_cursor`。用现有人格审核操作采纳或拒绝。模型不能自动改写人格或开启聊天用途。

### 在快捷聊天审阅反思

1. 绑定角色会话，在「持续认知」中开启本机来源登记。为同一字段审核至少两次独立的角色观察。
2. 打开「角色人格…」，选择「表达风格」或「互动偏好」。点「有新的成长材料…」，核对证据与本次出站，确认独立额度后选「空闲时反思」。此选项需要低强度思考路由。排队即占用一次额度，可在「反思待审」取消排队。
3. 清空输入框，关闭快捷聊天并保持桌宠可见。等待上限为 15 分钟。稍后回到同一会话，打开「角色人格… → 反思待审」，可刷新列表或查看原请求。
4. 选择建议并点「审阅」，核对修改前后、理由和依据。「采纳」提交本次修改，「忽略」保留当前人格。锁定、证据失效或版本冲突时无法采纳。允许文字聊天使用该字段仍需单独授权。

### 开发入口的独立 Metal 预览

仅在 `python3 -B -m aetheria_m0.dev --state "$CORE_STATE" start` 的原有参数后追加
`--metal-preview "$CONFIG"`。普通入口不接受此选项。仅使用本人控制的私有配置（权限 0600），
其中 `binary` 和 `package` 为可信 MetalPreview 和已检 pose-v1 包的绝对路径，
`sha256` 为带有 `binary`、`package` 及 `shader` 三个小写十六进制摘要的对象。
着色器固定为程序旁的 Audit.metal。摘要用于核对同一构建，不能证明外来程序可信。
配置、可执行文件和素材均留在本机。省略开关后没有预览任务。配置、加载或审计失败
只结束预览。关闭 Metal 窗口保留快捷聊天和原桌宠，停止 Host 时回收预览进程。

原桌宠用 `python3.12 -B spikes/avatar/pet_window.py --core-state "$CORE_STATE"` 连接同一个
开发 Host。绑定后，预览只跟随 Core 已确认、租约有效且权限版本相符的角色与会话。
快捷聊天打开时仍可跟随。切换绑定先回收旧窗口，再以新代次启动。手动关闭或故障不会
在当前 Core 内循环重启。普通并行预览只跟随原桌宠已展示的邀请。透明模式采用下述独立回执。
八字段信号经子进程标准输入传输，调试日志仅输出状态变化。

5/5 的审核回合会隐藏草稿。预览在观察到该回合的倾听状态后，仅对同一回合已经入库、
通过审核的完整或缩短版公开回复触发一次短说话动作（最长 1.2 秒）。历史、取消和静默
回合不补播。此动作使用已检运动范围，未接音频。情绪跟随原有本地表情授权，
启动开关不授予记忆、情绪、主动邀请或模型服务权限。

本地定向复验可运行 `python3.12 -B -m unittest m0.tests.test_dev m0.tests.test_dev_metal m0.tests.test_avatar_signal`。
双开实测时分别记录 Metal、两个窗口及完整进程树的资源用量。通过原桌宠快捷聊天
核对倾听、公开回复后的说话和回闲。按实际授权核对情绪，邀请未自然出现时记为未观测。
关闭预览后确认原会话仍能回复，最后停止 Host 并核对进程回收。

#### 开发预览的透明桌面模式

仅为这一对开发子进程生成一次性随机标识（Python 里的 `uuid.uuid4().hex`），
在启动带 `--metal-preview` 的开发 Host 和与它配对的源码版 pet_window.py 时，
分别在子进程环境中设置相同的 `AETHERIA_DEV_METAL_DESKTOP`。不要写入登录配置。
省略时保留独立的 Studio 窗口。已安装应用不使用这条通路。

配对后，Metal 以透明、无边框、置顶的面板显示。左键在角色上按住拖动，右键调出原菜单，
从「快捷聊天…」进入聊天。菜单栏图标仍可使用。选择「关闭 Metal 预览并恢复原桌宠」
可以在同一会话切回。旧面板从启动即隐藏，首次等待最多约 12 秒。Metal 收到首帧匹配回调后
才发送窗口存活通知。通知中断约 6 秒后恢复旧面板，保留重配监听。正式关闭会取消订阅。
切换展示端时 AppKit 串行退订再申领，原身份与带有 `metal-` 前缀的新身份共用绑定，
Core 只发一份有效展示租约。两端都遵守原邀请设置、额度、权限版本和暂停条件。

透明模式下，AppKit 通过新身份领取事件并调用 `proactive_validate`。Core 只向这个已绑定的
Metal 子进程投影通过验证的事件 ID。空会话也可以使用邀请自己的短时命令。文字仍由原
AppKit 气泡绘制，位置取自 Metal 窗口当前屏幕和坐标。继续聊天、查看原因、关闭和暂停
一小时沿用原控件。断线时只回读原事件核对结果。见[双窗口验收](../spikes/avatar-studio/adapters/metal/README.md#透明桌面邀请验收)。

### 原生精简包的可选离线编码器

在已解压的 U-AETHERIA.app 同一目录放置 `MemoryEncoder/`，其中包含 `model_quantized.onnx`、`tokenizer.json` 和 `arm64.zip`。使用随包 Python 3.12.12 执行以下命令，从已有的本地模型和 arm64 依赖生成。版本为 Xenova/bge-small-zh-v1.5（修订及摘要见 `memory_embedding.py`）、numpy 2.5.5、onnxruntime 1.32.0 和 tokenizers 0.23.3。模型及依赖需要单独取得，均不随 DMG 分发。

```sh
"$APP/Contents/Resources/Runtime/python/bin/python3.12" -B spikes/avatar/native/pack_encoder.py \
  "$PACKAGES" "$MODEL" "$(dirname "$APP")/MemoryEncoder"
```

首次连接默认不含记忆。先在文字服务核准「已批准记忆」，再在角色记忆开启来源登记并核对类别授权。只在载入记忆检索时读取离线资源。依赖包和模型分别固定 SHA-256，不从资源目录直接导入代码。缺少资源或校验失败时，普通对话仍可用，批次提取保留待审。切换应用位置时可一并移动该文件夹。
