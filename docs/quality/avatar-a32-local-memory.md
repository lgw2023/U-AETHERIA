# A32 云端 API 记忆发现与 Mac 连续选段验收

Core 将候选、审核、版本、用途授权和 Manifest 保存在 SQLite。完整消息发现可选阿里云百炼或 OpenAI 官方 API。原生窗口核对的授权仅覆盖当前角色和会话中新完成的合格本人消息。已有的有效本机完整消息授权会自动沿用到配置的 API，保留原会话、待处理来源、已用次数和截止时间，无需再次确认。已撤销或到期的授权保持失效。

## 选择发现服务

在 Host 环境中提供所选服务的凭据。Core 优先使用 OpenAI 的 `OPENAI_API_KEY`，默认模型为 `gpt-6.3-astra`，推理强度 high。仅有百炼凭据时使用 `huawei_dashscope` 和 `deepseek-v4.1-flash`。明确配置的提供方和模型优先，变更接收方或模型后需重新授权。服务接收方分别固定为百炼北京地域的 Chat Completions 和 OpenAI 的 Responses API。单次调用的输出上限为 4096 tokens。OpenAI 请求设置 `store=false`。

要固定渠道或覆盖模型，在该 Core 的私有状态目录写入 `memory-api.json`。文件仅包含非秘密配置。例如：

```json
{"provider":"openai","model":"gpt-6.3-astra"}
```

`provider` 可取 `dashscope` 或 `openai`。凭据由启动 Host 的环境提供。Mac 开发会话若在交互式 zsh 中配置凭据，可执行 `export OPENAI_API_KEY huawei_dashscope` 后启动 Host。桌面启动器可以连接该 Host。普通包启动自有 Host 时也会传递启动环境中已有的这两个凭据。Renderer 的子进程环境会剔除发现服务的凭据。

首次授权时依次打开“角色记忆”“持续认知”“开启本机发现”“核对 API 完整消息授权”。确认页显示会话、服务、模型、HTTPS 接收地址、凭据引用、次数和期限。每次发送固定系统指令及一条通过筛选的本人消息。建立 API 授权后，更换服务、模型或凭据会使现有授权失效。发送时再次核对授权，额度单次记账。发送失败、撤权或 Core 冷恢复后均不会自动重发。普通聊天使用独立的聊天路由和记忆版本用途授权。

## Mac 专项

从干净 PR head 在日常 A30 之外准备普通签名候选包和隔离输出目录。以下变量分别指向本机既有 DSH、Node、素材、候选包和证据目录。两次真实发现专项分别向对应服务发送三条合成消息，普通聊天均使用本机回环。每个证据文件保留逐项结果和失败步骤。

```sh
python3 -Bm unittest m0.tests.test_memory_api m0.tests.test_full_message_claim m0.tests.test_local_discovery m0.tests.test_local_discovery_migration m0.tests.test_memory_review_wire -v
python3 -Bm m0.tests.api_discovery_integration --provider dashscope --dsh "$DSH" --output "$EVIDENCE/dashscope.json"
python3 -Bm m0.tests.api_discovery_integration --provider openai --dsh "$DSH" --output "$EVIDENCE/openai.json"
python3 spikes/avatar/local_app/prepare.py --node "$NODE" --dsh "$DSH" --art-pack "$ART_PACK" --output "$CANDIDATE_APP"
clang -fobjc-arc -framework AppKit -framework ApplicationServices spikes/avatar/tests/CredentialWindowControl.m -o "$EVIDENCE/CredentialWindowControl"
PYTHONPATH=.:spikes/avatar python3 spikes/avatar/pet/proactive_installed.py --app "$CANDIDATE_APP" --dsh "$DSH" --control "$EVIDENCE/CredentialWindowControl" --selection-sequence --output "$EVIDENCE/native-selection"
python3 scripts/local_checks.py --output-parent "$EVIDENCE/gates"
PYTHONPATH=.:spikes/avatar python3 spikes/avatar/pet/continuous_discovery_acceptance.py --seconds 1800 --dsh "$DSH" --output "$EVIDENCE/residency"
```

分别报告三条合成消息的发送、提议、校验、待审数。转述不得入队，带换行的周末限定须保留，独立作息保留原文选区。第三例另建会话，按待审、接受 v1、允许 v1、纠正 v2、允许 v2、撤权、重新允许和遗忘八阶段，逐轮核对实际聊天正文和持久化 Manifest。API 耗时按客户端从发送至观察到结算的时间统计，RSS 采样对象为本机 Core。

普通包从 LaunchServices 启动，在同一 Renderer 和同一会话连续核对 15 条选段，记录来源序号、范围、窗口判定与同源重选。造源聊天回环 POST、预览新增 HTTP、手动提取尝试分别计数。完整日志、合成数据和日常回退包保留在 Mac，仅分享脱敏回执。

### Mac 原生配置（A37）

在日常应用的「本机连接…」中打开「记忆发现服务…」。应用显示当前资料、Owner、提供方、模型、完整接收地址和凭据来源。自有 Host 可在此停止连接并核对目标。从阿里云百炼或 OpenAI 中选择服务，留空模型名使用该服务的默认模型。保存设置、保存或替换专用凭据、移除凭据后，可明确重新连接。外部 Host 在此只读。

发现凭据的钥匙串账户按 Core 目录、Owner、完整消息发现用途、提供方及固定接收地址隔离。文字服务有独立账户和用途。受管配置保存在 Core 私有目录的 `memory-api.json` 和 `memory-api-managed.json`，两份非秘密记录的目标、模型和配置代次必须匹配。凭据代次也须一致，启动器只通过父子进程的私有管道交给自有 Host 和 Core。缺项、交互取消、授权拒绝或未完成修改时，发现服务保持不可用。显式重新核对设置可完成待决恢复，应用不会回退到环境凭据。未选择受管模式的旧 CLI 和旧配置沿用原环境变量行为。

配置服务和保存凭据不授予完整消息出站用途。首次启用受管模式以及更换模型、接收方或凭据后，须从「角色记忆」进入「核对云端完整消息授权…」，核对实际接收方再确认。已用次数和历史记录保留，原来源不会补发。SQLite 保持 schema 24。

## A45 起的共同经历

完整消息授权绑定模型和发现规则。升级到 `api-full-message-zh-2` 后，先在「角色记忆」核对并授权当前配置。旧 API 授权和待处理消息不会自动转给新规则。新规则仍限一条本人消息和一条待审候选。普通聊天、记忆发现、一次本机续聊分别授权。

例如 `我们俩今天把第一次一起等日出这件事叫作「木槿微光」。`。名字可使用中文双引号、直角引号「」或不加引号。当前只支持有限的中文命名句式、活动和 3 至 12 个汉字的名称。确认小标题时会保留原文证据，引用内容省略要求记住的指令和次日安排。模型只提出候选，Core 核对完整原文、归属和名称后，按当前角色内的名称归入同一主题。重复命名需要审核冲突。

接受后，单独核对聊天用途并授权具体版本。可换会话询问「还记得木槿微光是指什么吗？」或「我们第一次一起等日出那次叫什么？」。反查同时命中多条时不发送。询问「昨天那四个字」须符合本地日历、消息接收日期和四字标题条件。更正所指事件时保留名字并重新授权。换名需停止使用旧条目，重新提交新名字。「停止使用」不会删除聊天原文。

「安排一次续聊」只在本机下一次合格机会显示预览过的邀请，最长等待 24 小时。气泡不披露名字或经历正文。更正、停止使用、撤销计划和会话失效都会阻止原计划继续展示。此主题不加入自动续聊。已有获准角色情绪表情优先，其余情况使用平静表情，资源缺失时沿用原有回退机制。

## A46 的单次进展和行为观察

升级到 `api-full-message-zh-3` 时需重新核对完整消息发现授权。早期本地推理授权不会迁到网络服务。每次只处理一条获准的本人消息，发现间隔仍为十分钟，按原有次数和时间上限执行。仅本条、暂停和撤权仍由本机拦截。Astra 返回的模型、推理强度和存储设置不符时，发现失败。

一条进展候选保留整条原话，限 180 字，可能包括本人转述的安排。请逐条审核，按版本另行开启文字聊天用途。改期时原先的打算、收工余量和后续更新可以分开保留。用「昨天收工时还剩多少」「现在还差几张」区分接收日期和最近一次进展。也可以询问有明确指代的共同结果。多条相近记录可能需要补充说明。当前支持有限中文表达，无法自动判定任意两段话都在说同一件事。

更正用于修正同一条记录，重新授权前新旧正文都不会由这条记忆提供。后来发生的变化用新消息单独审核。停止使用按条生效，若要停用整件事，请核对相关条目。原消息和同会话历史有独立用途，撤销聊天引用不会删除原话。只看本条可排除本次历史。已更正或停止使用的来源和失效的引用回复不会再进入记忆聊天上下文。

在角色记忆中可单独安排一次本机续聊，进展气泡只问是否想继续，不包含正文。已审核的最后一项完成记录会阻止旧余量的续聊。同单位的新进展可能保守地挡住另一件事。单独发送「取消这次续聊」可撤回本会话单次邀请并跳过该角色下一个问候时段。普通聊天授权不安排续聊。

两次相同类别的角色行为观察可分别登记、接受和停止使用。成长建议仍需选择至少两个独立回合，单独核对模型用途，审核建议后另行授权聊天。单次经历不会直接改写人格。
