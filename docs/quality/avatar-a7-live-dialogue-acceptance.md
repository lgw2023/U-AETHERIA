# AVA-A7 快捷聊天文字路由

本次正式试航由用户选择 DeepSeek 官方 API，模型 `deepseek-flash`，最多两次推理，每次最多 256 输出 tokens。锁定版本支持通过 `deepseek-official` 调用兼容 DeepSeek Messages 的服务。仓库模板中的服务、endpoint 与模型均留空。[Provider 登记及官方依据](../privacy/provider-processing-register.md#ava-a7-原生快捷聊天)

## 在本机选择与启用

从仓库根运行。使用 Python 3.12、Node 及已按锁文件安装的 DSH。为本次试航建立独立、短路径的私有目录。保留该目录可供停止后检查实际出站正文及结果。

```sh
umask 077
CORE_STATE="$(mktemp -d /tmp/ava-a7-core-XXXXXX)"
PET_STATE="$(mktemp -d /tmp/ava-a7-pet-XXXXXX)"
A7_OUT="$(mktemp -d /tmp/ava-a7-evidence-XXXXXX)"
DSH="$PWD/m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js"
cp m0/live-route.example.json "$CORE_STATE/live-route.json"
```

1. 编辑上述配置，填写服务名称、服务方指定的 HTTPS Messages base URL 和明确选择的模型 ID。客户端在该 base 下访问 `/v1/messages`。支持独立域名、端口及网关路径。若 base 已以 `/v1` 结尾，只追加 `/messages`。唯一的明文入口是标为合成服务的 IPv4 loopback 夹具。
2. 阅读并确认发送范围。每轮发送当前输入、角色名称/描述/语言，以及该角色在当前会话和同一授权下近期已完成回合的实际问答文字。历史最多 16 回合，并受 8192 字节估算预算约束。A5 记忆管理可继续使用。A6 预览、Persona、Social 及感知试验须在独立合成 Host 启动。
3. 设置专用环境变量（模板使用 `AETHERIA_DIALOGUE_KEY`），由本机安全输入或已有的项目秘密管理器提供值。Key 不写入 JSON。核对 `max_calls` 和 `max_output_tokens`；模板提出 **2 次、每次 256 tokens**，启用该范围后才可发送。Core 对每个新 operation 预留一次额度，取消、失败和 Unknown 均占用；重复 operation 与进程重启沿用原记录。
4. 运行离线检查，查看服务、模型、endpoint、类别、凭据是否存在、额度和 `grant`。确认后把该值写入 `approved_scope`，设置 `enabled: true` 并再次检查，状态应为 `enabled`。若出现 `approval_required`，请重新核对变更的字段；若为 `credential_source_mismatch`，请检查此次陪伴运行目录中覆盖环境的凭据来源。

```sh
python3.12 -Bm aetheria_m0 --state "$CORE_STATE" route-check
```

## 两轮有限试运行

配置完毕后，在仅含 `live-route.json` 的新状态目录运行下一条命令。它编译 AppKit 验收版本，创建虚构角色和新会话，用真实输入框发送合成代号，再在同一会话要求沿用代号续写。每轮使用稳定 operation；脚本不自动补发。保留输出目录和 Core 状态目录。若服务响应太快而没观察到原生增量，专项会留下部分证据，此次调用仍计入额度。

```sh
caffeinate -di python3.12 -B spikes/avatar/pet/live_dialogue_acceptance.py \
  --dsh "$DSH" --live-state "$CORE_STATE" --output "$A7_OUT/trial"
```

交互使用可通过桌宠启动同一路由。打开菜单中的快捷聊天，选择角色与会话并发送；当前服务、模型和连接状态取自 Core。点击取消回复可终止活动回合，查看所选回合的依据可核对其接收方。已有 Host 时仅传入 UI 目录和 `--core-state` 即可连接。同一试运行目录继续使用既有额度。

```sh
python3.12 -B spikes/avatar/pet_window.py --state "$PET_STATE" --core-state "$CORE_STATE" \
  --start-host live --node "$(command -v node)" --dsh "$DSH"
```

**停用**时，将本机 JSON 的 `enabled` 改为 `false`。Core 会撤回队列、结束活动请求并回收 DSH。修改 endpoint、模型、额度等字段也会使运行中的授权失效。要结束 Host 或在重新核对授权后重新连接，使用下列命令停止旧 Host，再按上文启动。遇到鉴权或模型失败，需要修正配置并重新启动。断连结果未知时，通过原 operation 读取旧回合；同接收方恢复后用 DSH 会话日志只读对账。

```sh
python3.12 -Bm aetheria_m0 --state "$CORE_STATE" stop
```

## 本地验收与证据索引

以下命令使用本机合成数据。常驻专项先预检原生窗口在当前 Space 可见且未遮挡，核对赋图摘要、同一命令回执与跟随进度，再关联同一 Renderer 的窗口号、轮询读数与资源样本，连续测量至少 1800 秒。结束后核对退出、计时器与所属进程。

```sh
python3.12 -Bm unittest m0.tests.test_live_route
python3.12 -Bm m0.tests.live_integration --dsh "$DSH"
caffeinate -di python3.12 -B spikes/avatar/pet/live_dialogue_acceptance.py --dsh "$DSH" --output "$A7_OUT/native"
caffeinate -di python3.12 -B spikes/avatar/pet/live_dialogue_acceptance.py --dsh "$DSH" --residency --output "$A7_OUT/resident"
python3 scripts/local_checks.py
```

| 私有证据 | 可核对的事实 |
|---|---|
| Core SQLite 的 live_admissions、conversation_turns、context_builds 与 conversation_history | 接纳的路由、operation/turn、绑定的 DSH session、终态和取消原因 |
| live-runtime 下该授权的 witness 目录 | 每个 session 的 request.json 是客户端交给 fetch 的实际序列化正文；单凭这一文件不能确认外部服务收件 |
| 同一 session 的 response.json 与 sse | 实际 HTTP 状态、服务返回的请求标识、原始响应流；汇总区分 message ID 与请求 ID，缺失字段记为 null |
| native.jsonl、本机夹具 preflight.json、正式试航 native-turn-*.json、summary.json | 原生增量、终态文字、选中的旧回合、赋图及 Core 回执、实际两轮的路由和用量 |
| resources.jsonl、window-links.json | 同一 Renderer 的资源样本、进程树、窗口与原生追踪记录关联 |
| 本地四组 summary.json | 提交、平台、各组退出码及 clean_commit |

私有状态目录、原始正文、完整日志和数据库留在本机。Issue #79 的关联 PR 记录受验提交、完成的专项、脱敏证据索引及真实服务试运行状态。
