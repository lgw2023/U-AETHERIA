# AVA-A12 真实文字路由使用获准角色人格

在快捷聊天选择并绑定角色，打开 **角色人格…**，在当前人格页保存字段值和适用场景。成长字段须先在 **角色记忆** 接受角色本人的多来源记忆，再到 **角色人格… → 成长建议** 允许评估该记忆版本，核对并接受建议。两种写入都在本机完成。多个会话共享同一角色的人格。

## 配置和查看

将 `m0/live-persona-route.example.json` 复制到私有 Core 状态目录并命名为 `live-route.json`。填写本次接收方和凭据引用，保持 `enabled: false`。离线运行以下命令，核对实际接收方、类别、费用额度和授权指纹。

```sh
python3.12 -Bm aetheria_m0 --state "$CORE_STATE" route-check
```

类别采用下表顺序。基础三类依次为 `current_input`、`character_identity`、`recent_conversation_text`。每次变更类别、接收方或额度都须重新核对 grant。

| 基础三类后的类别 | 实际出站 |
| --- | --- |
| 空 | 最小身份、当前输入、同会话同授权的近期对话 |
| `approved_character_memory` | A9 的相关 Owner 主体记忆 |
| `approved_character_persona` | 角色有效手动或人工接受字段 |
| `approved_character_memory`、`approved_character_persona` | 分别校验和裁剪的记忆与人格 |

获准后将完整 grant 填入 `approved_scope` 并启用，使用该状态目录启动 live Host。连接栏显示 Core 返回的类别与状态。选中聊天回合，点 **查看回合人格依据** 可查看其实际接收方、当时版本、字段、场景、手动或人工接受来源和当前资格。再点一次可收起。**查看回合记忆依据** 保留原入口。停用时把 `enabled` 改回 `false`，保留数据库、配置范围与已用额度。用同一状态目录重新运行离线检查。

## 本机验证

本机固定 DSH、真实 AppKit 控件、IPv4 loopback Messages/SSE 与合成像素共同验证。准备命令要求全新的私有目录。以下复制示例在准备 Host 完全退出后执行，所有夹具都使用独立数据库副本。真实试航使用原准备库。

```sh
umask 077
export PYTHONPATH="$PWD:$PWD/spikes/avatar"
DSH="$PWD/m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js"
OUT="$(mktemp -d /tmp/a12-XXXXXX)"
python3.12 -Bm m0.tests.live_persona_integration --dsh "$DSH"
node --test m0/tests/test_live_transport.mjs
caffeinate -di python3.12 -B spikes/avatar/pet/live_persona_acceptance.py \
  --mode prepare --core "$OUT/core" --output "$OUT/prepared" --dsh "$DSH"
for mode in matrix prefix-correct prefix-forget rehearsal resident; do
  mkdir -m 700 "$OUT/$mode-db" || exit 1
  cp "$OUT/core/core.sqlite" "$OUT/$mode-db/" || exit 1
  script=live_persona_trial.py
  if [ "$mode" = resident ]; then script=live_persona_acceptance.py; fi
  caffeinate -di python3.12 -B "spikes/avatar/pet/$script" \
    --mode "$mode" --core "$OUT/$mode-db" --output "$OUT/$mode" --dsh "$DSH" || exit 1
done
python3 scripts/local_checks.py
```

| 私有证据 | 核对内容 |
| --- | --- |
| `prepared.json`、准备库、`native.jsonl` | A11 手动值、两次独立观察、A5 接受、A11 评估与人工接受。准备产生两次合成推理、零次真实准入 |
| 四配置各自的 `witness.json`、`core.sqlite` 与 `live-runtime/<grant>/witness/` | 实际 HTTP 请求字节、回合持久 Manifest、原生状态与依据；回到旧 grant 时保留当时事实 |
| `prefix-correct`、`prefix-forget`、`live_persona_integration` 输出 | 两种人格路由分别复核纠正和停止使用、Core 前缀、迟到终态及 Unknown 冷对账。关窗或切换后按原窗口代次丢弃迟到读取 |
| 三轮预演的 `stage-1/one.json`、`two.json` 和 `stage-2/three.json` | 三个空历史会话。先发送两类字段，再编辑手动字段，最后停止使用成长来源并重启。第四次提交在本机额度检查处终止 |
| 常驻的 `preflight.json`、`resources.jsonl`、`native.jsonl`、`window-links.json`、`summary.json` | 赋图与同命令回执、当前 Space 和可见性、逐样本进程与窗口、持续跟随、依据按需读取、退出计时器与进程清理 |

## 本机实测记录

2026-11-27 在 macOS 26.5.1 arm64、Xcode 26.6（17F113）、Python 3.12.13 和 DSH 0.2.2-rc.5 上运行。四种路由的实际 HTTP 请求分别含 Memory / Persona 项数 0 / 0、1 / 0、0 / 2、1 / 2。相同显示名的另一角色发出空投影。两类有字段的请求均核对了原生依据、持久 Manifest、出站位置和内容摘要。

三轮 loopback 预演的版本依次为 v3、v4、v4，实际发送的人格字段数为 2、2、1。同库重启后保留已用两次的记录，第三次请求排除了失效来源。三轮均有 HTTP 200、SSE 终态和回合回执，观察到的可见流式中间帧均为 0。第四次提交由 Core 阻断，预演配置已停用。

Persona-only 与组合路由均通过纠正、停止使用及热回合与 Unknown 冷恢复的八组交叉测试。A8 前缀与迟到终态按实际字段依赖撤下。另用基线提交 `0e459a69de5452f13c2673d3bf44df617a190cb2` 的程序创建 A7 和 A9 Unknown 回合，再用本版本冷恢复，两组均取得原终态，重发为 0，原持久上下文元数据逐字节一致。

上海时间 16:25:59 至 16:56:02，同一 Renderer（PID 87251、窗口 13822）打开回合人格依据并连续可见 1803.063 秒。57 条资源样本逐条关联当前 Space、无窗口遮挡、PID、窗口与时间。跟随读取从 80 增至 7274，每次采样均有增长。预检查核对了原生赋图和同一命令的 Core 回执。

| 进程 | CPU 中位 / 峰值（%） | RSS 中位 / 峰值（MiB） |
| --- | --- | --- |
| host | 0.30 / 1.10 | 13.72 / 14.42 |
| core | 0.80 / 1.90 | 17.72 / 18.28 |
| dsh | 0.00 / 0.00 | 4.50 / 11.19 |
| renderer | 1.60 / 8.90 | 33.20 / 53.70 |

依据首开读取 1 次，空闲增量 0 次，依据和跟随读取各自的峰值并发均为 1。原生图像缓存 2、表情缓存 8，全程恒定。trace 丢弃 0，退出计时器 0，Renderer 退出码 0，所属进程全部退出。

本机仓库外证据目录为 `avatar-a12-108-20261127`。其中 `accepted-matrix/`、`accepted-prefix-*/`、`accepted-rehearsal/`、`steady/`、`upgrade.log`、`head-a12-recovery.log` 和 `gates/` 分别保存四组合、在途竞争、三轮预演、完整常驻、旧程序升级、路由恢复和四组门禁记录。正式服务离线检查为 disabled，剩余 3 次。

## 有限试航登记

待确认接收方为 DeepSeek 官方 API，`POST https://api.deepseek.com/anthropic/v1/messages`，provider `deepseek-official`，model `deepseek-flash`，凭据引用 `AETHERIA_DIALOGUE_KEY`。隔离角色「星笺试航员」，语言 `zh`，描述「虚构的观察记录伙伴」。配置为基础三类加 Persona，最多三次、每次最多 256 输出 tokens。该提案 grant 为 `8b446b0c2e1cd9bc75fcd65b9aacd0dbae9c889c2950e517beaa6935d47405e7`。

| 轮次 | 当前输入 | 预期人格字段 |
| --- | --- | --- |
| 1 | 写观察记录时，你会怎么开始？ | `habit` 记下日期，写观察记录时。`expression_style` 先给短结论，解释复杂问题时 |
| 2 | 写今天的观察记录，你会先做什么？ | `habit` 先写天气，写观察记录时。同一表达风格 |
| 3 | 请简短说明你现在写观察记录的习惯。 | `habit` 先写天气，写观察记录时 |

三个新会话均预期 `turns=[]`。成长证据仅在本机复验。正式运行入口为 `live_persona_trial.py --mode trial`，沿用准备库、已核对配置与本机环境凭据。脚本在完成或中止后停用配置。客户端 witness 保存实际交给 fetch 的字节，服务端 HTTP/SSE、message ID、usage、回答和原生中间帧分别记录。

本次新增真实调用为 **0**，真实配置为 **disabled**。真实试航结果、最终合并与 Issue 完成状态待授权后登记。工程和常驻的受验 SHA、实测时长、资源及门禁见关联 PR 的本机证据索引。[主任务 #108](https://github.com/lgw2023/U-AETHERIA/issues/108)
