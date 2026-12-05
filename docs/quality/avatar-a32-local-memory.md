# A32 云端 API 记忆发现与 Mac 连续选段验收

Core 将候选、审核、版本、用途授权和 Manifest 保存在 SQLite。完整消息发现可选阿里云百炼或 OpenAI 官方 API。原生窗口核对的授权仅覆盖当前角色和会话中新完成的合格本人消息。已有的有效本机完整消息授权会自动沿用到配置的 API，保留原会话、待处理来源、已用次数和截止时间，无需再次确认。已撤销或到期的授权保持失效。

## 选择发现服务

在 Host 环境中提供所选服务的凭据。Core 优先使用百炼的 `huawei_dashscope`，默认模型为 `deepseek-v4.1-flash`。只有 OpenAI 凭据时使用 `OPENAI_API_KEY`，默认 `gpt-6.2-sol`，推理强度 high。服务接收方分别固定为百炼北京地域的 Chat Completions 和 OpenAI 的 Responses API。单次调用的输出上限为 4096 tokens。OpenAI 请求设置 `store=false`。

要固定渠道或覆盖模型，在该 Core 的私有状态目录写入 `memory-api.json`。文件仅包含非秘密配置。例如：

```json
{"provider":"openai","model":"gpt-6.2-sol"}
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
