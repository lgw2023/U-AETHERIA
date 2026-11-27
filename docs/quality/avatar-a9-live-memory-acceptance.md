# AVA-A9 真实文字路由使用获准角色记忆

在 macOS arm64、Python 3.12、Xcode 和仓库锁定版本 DSH（`0.2.2-rc.5`）上，接通 A5 原生角色记忆审阅、A6 按回合查看依据与 A7 显式文字路由。用户在本机接受角色记忆后，只有当路由配置显式包含 `approved_character_memory` 并完成对应授权指纹确认时，当前真实接收方才可在同角色会话中使用相关、已审核且当前有效的角色记忆。[Provider 登记](../privacy/provider-processing-register.md#ava-a9-真实文字路由的角色记忆范围) · [私有 IPC](../specifications/process-ipc.md#ava-a9-真实文字路由使用获准角色记忆)

## 配置与显式授权

原 A7 配置模板 `m0/live-route.example.json` 保持原三类发送范围（`current_input`、`character_identity`、`recent_conversation_text`），本机已有获准记忆不会自动外发。A9 提供独立非秘密模板 `m0/live-memory-route.example.json`，显式加入第四类 `approved_character_memory`，默认 `enabled: false`、服务／endpoint／模型留空，提案额度为 **3 次调用、每次最多 256 输出 tokens**。

新增或移除 `approved_character_memory` 会改变 `grant`（路由公开字段 SHA-256 指纹）。`ProviderRecipient.from_live` 同时绑定 `provider`、`model`、`mode`、`endpoint` 与 `grant`，不会仅凭相同 `provider`/`model` 将不同端点或不同授权范围视为同一接收方。传输层 `live_transport.mjs` 在出站前核对 `AETHERIA_HISTORY_V1` 结构：未启用 `approved_character_memory` 时拒绝任何 `memory` 字段；启用时只允许至多五条仅含 `type`（`fact` 或 `summary`）与 `content` 的最小记忆单元，绝不外发 `policy`、`persona`、`social`、内部 ID 或来源证据链。

## 最小记忆组合、失效与原生依据

Core 对启用 `approved_character_memory` 的回合采用独立的 `live_memory_v1` 组合策略，不构建也不依赖 Persona、Relationship、Emotion：

1. **优先级与完整单元裁剪**：沿用 8,192 ASCII JSON 字节估算预算（含 512 字节包装预留）与至多 16 个近期回合上限。必需最小角色身份与指令框架优先保留，其次纳入 `identity_profile`（角色描述）、至多五条当前角色与 Owner 主体范围内已审核有效的相关 `fact`/`summary`，最后按从近到远容纳同角色、同会话、同一 `grant` 的已完成问答。当前输入仍走独立 `session/prompt`。任一记忆条目或历史回合超限时按完整单元裁剪，并在本地 `cognitive_manifest` 记录 `outbound_mapping`、`memory_versions`、证据引用与 `excluded_reasons`。
2. **派发复核、在途失效与冷对账**：派发前核对最新 `memory_review_revision` 与资料版本；在途回合依赖的记忆被纠正、停止使用或证据失效时，Core 立即撤下增量与 A8 `stream_prefix`（bridge 读取前后双重校验），拒绝提交迟到终态，并将回合结算为 `failed`。Unknown 冷对账复查同一绑定 Manifest，不重放请求。已知被纠正／停止使用的直接来源回合及依赖失效记忆的旧助手回复从近期历史投影中剥离，SQLite 原始聊天记录继续保留可查。
3. **原生显示与模式隔离**：快捷聊天顶部连接栏显示 Core 实际模式、服务／模型、角色记忆启用状态与连接状态，并在待启用／需确认时说明“接受记忆为本机审核，外发由当前路由显式授权控制”。点击“查看回合记忆依据”按所选回合持久绑定的快照读取当时的实际接收方、是否启用／纳入角色记忆、当时版本及当前有效性：当前有效显示类型、版本、正文与来源位置；纠正后旧回合显示“当时 v1 · 已更新，此版本已失效”；本机停止使用后显示“当时 v1 · 已在本机停止使用”并撤下正文与来源；切换当前配置或失去当前接收方授权后保留旧回合当时的接收方和模式事实，同时撤下正文与来源。

## 本机准备与三次有限试航流程

从仓库根目录运行，建立独立 0700 私有目录。第一阶段使用本机合成 Host 与真实 AppKit 控件创建隔离虚构角色“试航员”、提交“我的工作日是周一”、提取并接受为 v1，随后停止合成 Host 并核对 `live_admissions = 0`，准备期不消耗真实调用。

```sh
umask 077
CORE_STATE="$(mktemp -d /tmp/ava-a9-core-XXXXXX)"
A9_OUT="$(mktemp -d /tmp/ava-a9-evidence-XXXXXX)"
DSH="$PWD/m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js"

caffeinate -di python3.12 -B spikes/avatar/pet/live_memory_acceptance.py \
  --dsh "$DSH" --prepare-state "$CORE_STATE" --output "$A9_OUT/prepare"
```

获准进行有限真实试航后，编辑 `$CORE_STATE/live-route.json`（已由准备步骤拷入非秘密模板），填写选定服务、HTTPS Messages base URL 与模型，在本机环境提供专用凭据引用（如 `AETHERIA_DIALOGUE_KEY`），执行离线检查并将核对无误的 `grant` 填入 `approved_scope`、设置 `enabled: true`：

```sh
python3.12 -Bm aetheria_m0 --state "$CORE_STATE" route-check
```

确认输出 `status: "enabled"` 且 `memory_enabled: true` 后，在同一 `$CORE_STATE` 上执行三次有限试航。脚本核对预备角色、v1 记忆与既有 `live_admissions`，保留同一 SQLite 数据库与额度，依次在三个新空历史会话验证：（1）接受 v1 后采用 v1；（2）经 A5 控件纠正为 v2 后新请求采用 v2、旧依据保留当时 v1 已更新；（3）经 A5 控件停止使用并保留数据库与额度重启 Host/Renderer 后，实际出站、Manifest 和原生依据均排除该记忆，原会话聊天仍可查。结束后自动将 `enabled` 置回 `false` 停用配置。

```sh
caffeinate -di python3.12 -B spikes/avatar/pet/live_memory_acceptance.py \
  --dsh "$DSH" --live-state "$CORE_STATE" --output "$A9_OUT/trial"
```

### 2026-11-27 三轮正式试航结果（脱敏）

在 macOS 26.5.1 arm64、Python 3.12.13、Xcode 26.6（17F113）和 DSH `0.2.2-rc.5` 上，针对受验实现 `4a3f69fffddceb19d34749fc8bc62f61989ba45b` 执行获准的三次有限试航：接收方为 DeepSeek 官方 API（base URL `https://api.deepseek.com/anthropic`，实际请求 `POST /anthropic/v1/messages`，`deepseek-official` / `deepseek-flash`，本机凭据引用 `AETHERIA_DIALOGUE_KEY`），限隔离虚构角色“试航员”，最多 3 次推理、每次最多 256 输出 tokens。准备期通过本机合成 Host 与 AppKit 控件接受 `v1`，消耗真实调用 0 次；试航完成后配置已停用（`enabled: false`），第 4 次提交按持久额度被 `live_budget_exhausted` 拒绝。

| 轮次 | 前置与操作 | HTTP / 终态 | 服务 SSE 文字事件 | AppKit 可见流式刷新 | 供应商输入 / 输出 tokens | 客户端出站 `request.json` SHA-256 | 核对结果 |
| :---: | --- | --- | ---: | ---: | ---: | --- | --- |
| 1 | 已接受 v1，新空会话 B | 200 / completed | 5 | 0 | 116 / 5 | `d81a705685b2674ceb7a77bab77fbe46e7b4a158f739a167ea82a959cf710544` | 出站 `memory` 为 v1、`turns` 为空、工具数 0；原生依据显示当时接收方与 `事实 · v1 · 当前有效`，模型回答采用 v1。 |
| 2 | A5 控件纠正为 v2，新空会话 C | 200 / completed | 5 | 0 | 116 / 5 | `86acf6d24b6791a5f02bda270ced9b400f9ae6c747259baf035f4e8837905579` | 出站 `memory` 更新为 v2；会话 B 第 1 轮依据显示 `当时 v1 · 已更新，此版本已失效`；模型回答反映纠正后的 v2。 |
| 3 | A5 停止使用，保留同一 SQLite 与额度重启 Host/Renderer，新空会话 D | 200 / completed | 9 | 0 | 106 / 9 | `8cd85e9c1c27d16a6b7a6e6d612110507fd5662d158577e32903127d0e9b32ce` | 出站 `AETHERIA_HISTORY_V1` 不含 `memory` 键且不含新旧记忆值，Manifest 记录 `memory_versions=[]` 与 `no_relevant_approved_item`；原生依据显示 `本回合已启用角色记忆，未纳入记忆`，旧第 1 轮依据显示 `当时 v1 · 已在本机停止使用`，原会话 1 用户消息仍可查；模型如实回复无相关记录。 |

三轮均为简短单句回答（5–9 输出 tokens），在单次 350 ms 原生轮询周期内完成并收到供应商 `message_stop` 与 message ID（检查的请求 ID 响应头未提供），按约定如实记录 `visible_stream_renders = 0`，未为捕捉中间帧追加调用；流式落后与丢片连续性由本机确定性夹具验证。客户端 `request.json` 证明本机交给 `fetch` 的出站字节，与供应商 HTTP/SSE 响应分开记录。

## 本机验收、常驻与门禁命令

以下命令全部使用本机合成服务与合成数据，不访问外部供应商：

```sh
DSH="$PWD/m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js"
A9_LOCAL="$(mktemp -d /tmp/ava-a9-local-XXXXXX)"
export PYTHONPATH="$PWD:$PWD/spikes/avatar"

python3.12 -Bm unittest m0.tests.test_live_route m0.tests.test_cognitive spikes.avatar.tests.test_quick_chat
python3.12 -Bm m0.tests.live_integration --dsh "$DSH"
python3.12 -Bm m0.tests.cognitive_integration --node "$(command -v node)" --dsh "$DSH"
caffeinate -di python3.12 -B spikes/avatar/pet/live_memory_acceptance.py --dsh "$DSH" --output "$A9_LOCAL/native"
caffeinate -di python3.12 -B spikes/avatar/pet/live_memory_acceptance.py --dsh "$DSH" --residency --output "$A9_LOCAL/resident"
python3 scripts/local_checks.py
```

| 私有证据 | 可核对的事实 |
| --- | --- |
| `prepare/summary.json`、预备 `core.sqlite` | 本机合成准备完成的角色、来源会话、v1 记忆与 `live_admissions = 0` |
| `native/` 下各 `*.json`、`a9-native.jsonl`、`rehearsal-*` | A7 兼容、授权门禁、v1/v2/停止使用、在途与前缀失效、归档与恢复、配置切换隔离及两阶段试航预演 |
| `live-runtime/<grant>/witness/<session>.{request.json,response.json,sse}` | 客户端实际交给 `fetch` 的序列化正文（区分于供应商侧回执）、HTTP 状态、消息 ID、用量与终止事件 |
| `resident/preflight.json`、`resources.jsonl`、`window-links.json`、`prefix-samples.json` | 当前 Space 可见无遮挡预检、赋图与回执对齐、连续 1800 秒以上同一 Renderer 资源、按需依据读取（空闲增量 0）与退出清理 |
| 本地四组 `summary.json` | 受验提交、平台、四组退出码及 `clean_commit` |

原始载荷、完整日志、数据库和密钥仅留在本机仓库外目录。关联 Issue #90 的 PR 记录脱敏结果、受验提交与真实试航状态。
