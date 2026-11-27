# AVA-A13 原生角色生命周期验收

2026-11-27 至 11-28 在 macOS 26.5.1 arm64、Xcode 26.6（17F113）、Python 3.12.13 上使用隔离数据库、合成像素、本机 DSH 与 loopback HTTP 验证。新增真实 Provider 请求为 **0**。基线为 `048091e3782b6f18d44f6795634546b73ef643ba`。四项 A13 原生功能短测在干净实现提交 `d5e0a8ea31170b5c95dfad279f2869ffe3a668f3` 上重跑，均退出 0。解锁后在干净提交 `e28aed9a63affc6b3bec4736718e19d7996bf272` 上完成受阻原生专项与连续可见常驻。[Issue #115](https://github.com/lgw2023/U-AETHERIA/issues/115) · [PR #117 与最终 SHA 门禁](https://github.com/lgw2023/U-AETHERIA/pull/117)

## 用户路径与实测

快捷聊天打开 **管理角色…**，按完整 ID 选择在用或已归档角色。**复制基本资料…** 展示源名称、简介、语言及版本，用户可修改新名称。归档与恢复均先显示目标和影响。成功后管理窗读取目标当前资料并选中该 ID。用户在快捷聊天显式点 **绑定** 或 **新建会话**。

| 专项 | 实际核对 |
| --- | --- |
| 列表与输入 | 未绑定会话创建源角色，打开空列表、全归档列表和无选中状态。18 个同名在用角色分为 16、2 项，两页 ID 无交集。切换归档筛选后从第一页重读。重复打开返回同一窗口。中文 marked text 期间确认被阻止，回车完成复制。 |
| 复制范围 | 源有模型与衣装引用、聊天、获准记忆、手动与成长人格、锁定和暂停记录。副本只有新身份的默认领域行及本次回执。新 Character 与 Agent Actor、权限 v1、空白 Persona v1 与全新角色对照。逐表比对源角色行及副本行数，副本会话数为零，资源引用为空。 |
| 双击、冲突、重启 | 源资料从 v3 变为 v4，原预览被拒绝，新名称保留。用户核对新版本并重新确认。双击只产生一个副本。故意丢失成功回执，在另一客户端编辑、归档副本，再重启 Host、Core 与 Renderer，恢复出的目标是同一个副本的当前归档 v3。 |
| 旧归档回执 | 归档成功后截断回执，另一客户端恢复，同键重试只返回原结果。界面重读到 active v3，会话仍绑定原 ID。 |
| 资料保存 | 已提交编辑丢回执再归档，用原键核对成功；未提交编辑在归档后重试被拒绝，原键与草稿保留。延迟返回的旧 active 资料不能使归档窗口可写。新原生编辑方法在旧 Host 上安全拒绝。 |
| 草稿与窗口 | 归档当前角色后原会话的草稿、历史、ID 保留，发送停用。实测同时扣住 Memory 与 Persona 读取，再归档原角色，回调返回后失效正文被清除。恢复后源角色的人格草稿仍可编辑，同名副本不会取得该草稿。 |
| SQLite 与幂等性 | 009 原表升级，旧摘要的 create/edit 回执均可重放。010 故障恢复旧表、行、约束与 user_version。复制、归档、恢复的回执插入分别注入失败，检查整库写前、写后转储相等，包括 queued。两连接同键竞争只创建一次，异载荷与异方法重用键被拒绝。同状态同版本无变化，旧版本冲突。 |
| 流与冷恢复 | AppKit 聊天控件已显示旧增量时扣住下一次前缀回调，归档撤回旧增量、撤销目标 queued，另一角色回合完成。独立交错在 driver 无让出点的同一段执行中完成归档再恢复，在途前缀返回空，事件游标读不到旧增量，迟到助手正文落库数为 0。冷测令 Core 停在事务提交之后，从 DSH 原会话查到迟到终态，重启后账本为 unknown → failed，原请求仅一次。 |

## 恢复后的新会话

三个见证回合各用一段空历史新会话。对每次发送核对接收端 HTTP 正文、持久 Context Manifest 与 AppKit 的所选回合依据。

| 接收配置与时点 | 历史条数 | Memory 项 | Persona 项 |
| --- | ---: | ---: | --- |
| A9+A12，归档前，权限 v3 | 0 | 1，工作日为周一 | 2，手动习惯与人工接受的成长表达风格 |
| 同一 grant，恢复后，权限 v5 | 0 | 0 | 1，手动习惯「记下日期」，场景「写观察记录时」 |
| A9，恢复后，权限 v5 | 0 | 0 | 0，路由未启用人格 |

成长字段「先给短结论」依赖的旧许可证据已失效，原 Persona 版本仍为 v3。显式重绑原会话后逐项比对其 **9 条**历史记录。单独归档的另一个会话保留原状态。原生功能专项共有 6 个本机模型请求，用于准备与对照聊天。归档和恢复前后组合路由配置逐字节一致，同 grant 的准入数相等，生命周期操作本身的 HTTP 增量为 **0**。

## 连续常驻

上海时间 2026-11-27 23:37:08.537 至 2026-11-28 00:07:09.427，单调时钟连续 **1800.878 秒**。正式计时前已打开管理窗，窗口上的图像摘要与同一命令的原生赋图一致，Core 回执的命令 ID 为 `9c222505eb3b05899db64eaa3b62dec2d868c89d496373af3ab613c209a46d72`。独立 20 秒短测单独归档。

全段使用 Renderer PID 81429、桌宠窗口 16562、管理窗口 16576。56 个资源样本各自关联原生窗口及 trace 序号，最大时间差 75.982 毫秒。56 条窗口记录均在当前 Space，`visible=true`、`occluded=false`。跟随读取从 55 到 7247，相邻样本最小增量 128，并发峰值 1。管理窗打开时读取 1 次，空闲请求增量 0，请求并发峰值 1。

| 进程 | CPU 中位 / 峰值（%） | RSS 中位 / 峰值（MiB） |
| --- | ---: | ---: |
| renderer | 2.35 / 5.00 | 91.59 / 109.22 |
| host | 0.40 / 0.90 | 17.69 / 17.97 |
| core | 0.30 / 0.60 | 18.64 / 24.91 |
| dsh | 0.00 / 0.00 | 49.75 / 313.22 |

图像及表情缓存全段分别为 1、8，trace 丢失 0。Renderer 正常退出码 0，退出时计时器 0，已观测的所属进程全部退出。

此前锁屏时，18:13 与 20:48 两次预检均记录桌宠位于当前 Space 且遭遮挡，合格时长为 0。两次夹具均终止 Renderer（退出码 −15）。随后一次已解锁测量于 23:22:42 开始，675.607 秒后首次记录遮挡，最后采样为 688.009 秒，Renderer 由夹具终止（−15）。该次的 22 个样本与五项已通过专项收录在 `visible-u3QNqK/index.json`，合格常驻段从新一轮预检后单独计时。

## 回归与自审

| 范围 | 本次执行与结果 |
| --- | --- |
| Core / bridge | Identity、cognitive、live、live_persona 与 A13 冷恢复集成通过。Core 单元测试 106 项通过。针对最终的 active 编辑兼容调整，生命周期与 quick_chat 共 20 项通过。本次重跑 quick_chat 13 项、Node 本机 transport 1 项，均通过。 |
| A3 / A4 | A3 快捷聊天、A4 回执交错与压力专项均退出 0。原遮挡与赋图超时记录保留。 |
| A5 / A6 / A8 / A9 | 原生记忆、上下文依据、流式连续性、A8 transport、本机 live-memory 专项通过。 |
| A7 / A10 | A7 合成本机对话、A10 的 A7 与 A9 两种路由均退出 0，每种路由使用独立状态目录。 |
| A11 / A12 | A11 functional、cold、review、correction 通过。A12 使用本机 prepare、四路由 matrix、prefix-correct、prefix-forget 及 loopback rehearsal，均退出 0。预演持久准入 3 次，新增真实调用 0。 |
| 门禁 | 完整报告提交上的 contracts、synthetic、art-preview、native-workshop 结果、受验 SHA 和 clean_commit 见 PR 正文与仓库外索引。 |

**A4 回执分类**

| 场景 | 原生阶段 | Core 确认 | Core 拒绝 | 本地终止 | 待结束阶段 | 未完成尝试 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 回执交错 | 64 | 60 | 1 | 3 | 0 | 0 |
| 队列压力 | 80 | 12 | 20 | 48 | 0 | 0 |

四项 A13 短测与 A12 loopback rehearsal 均在 `d5e0a8ea31170b5c95dfad279f2869ffe3a668f3` 上通过，至本轮受验提交只新增本报告。美术 PR #116 合入 main 后，本分支整合了 `e3e9b7ecfe69a2aac95cdcdefcf70214c37397a7` 的 9 个文档及证据文件。对 A5、A6、A8、A9，原运行记录注明工作区有修改。A8 transport、A11 四种模式、A12 准备、路由矩阵及两种前缀交错的原提交与本轮实现也有源码差异。这些专项均已在本轮受验提交上重新运行，逐项 SHA 和退出记录见索引。

自审沿三条调用链核对。Core 写事务先按 Owner 和键读回执，再检查版本与状态，提交后才唤醒 driver。原生先保存冻结载荷，重放后按返回 ID 再读资料。运行中回合检查权限代次，历史读取继续使用已完成记录的投影规则。Identity 回归曾发现历史投影受影响，修正后重跑通过。A10 已发布的迁移、公共 OpenAPI 和 Command Registry 保持原版本。GitHub 仓库设置读取结果为 Actions disabled。

## 本机复现与证据

在仓库外新建私有目录，使用项目固定 DSH。以下夹具只使用本机服务，每种模式使用全新状态目录。

```sh
umask 077
export PYTHONPATH="$PWD:$PWD/spikes/avatar"
DSH="$PWD/m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js"
OUT="$(mktemp -d /tmp/a13-XXXXXX)"
python3.12 -Bm unittest m0.tests.test_lifecycle_receipts m0.tests.test_profile_receipts spikes.avatar.tests.test_quick_chat
python3.12 -Bm m0.tests.lifecycle_integration --state "$OUT/cold-db" --dsh "$DSH"
for entry in quick_chat workshop_receipt live_dialogue; do
  caffeinate -di python3.12 -B "spikes/avatar/pet/${entry}_acceptance.py" \
    --output "$OUT/$entry" --dsh "$DSH" || exit 1
done
for mode in a7 a9; do
  caffeinate -di python3.12 -B spikes/avatar/pet/character_editor_acceptance.py \
    --mode "$mode" --output "$OUT/editor-$mode" --dsh "$DSH" || exit 1
done
for mode in functional races stream windows resident; do
  caffeinate -di python3.12 -B spikes/avatar/pet/character_lifecycle_acceptance.py \
    --mode "$mode" --core "$OUT/$mode-db" --output "$OUT/$mode" --dsh "$DSH" || exit 1
done
python3 scripts/local_checks.py
```

本机私有根目录为 `/Volumes/SSD1/.codex/avatar-a13-115-evidence`。下表给出相对于它的位置。

| 索引 | 证据 |
| --- | --- |
| `accepted-functional/`、`accepted-functional-db/` | 创建、复制、全归档、分页、重启；归档前、恢复后 A9/A12 正文与原生依据，原始库和 HTTP 见证 |
| `accepted-races/`、`accepted-stream/`、`accepted-windows/` | 原始请求键、冻结参数、旧回执、延迟回调、UI 草稿、键盘、原窗口与 Renderer 日志 |
| `cold-db/`、`cold.log`、`lifecycle-final.log`、`active-edit-regression.log` | 归档后的真实 DSH 冷对账、SQLite 事务与迁移、旧 Core 能力 |
| `core-identity-rerun.log`、`core-cognitive.log`、`core-live*.log`、`core-units-final.log` | 相关 Core 回归 |
| `a3/` 至 `a12-*/`、`native-results*`、`native-extra` | 各原生专项、失败现场、实际退出码 |
| `steady/preflight.json`、`residency/visibility.json`、`residency/preflight-cleanup.json` | 短测赋图回执与独立可见性预检、所属进程退出核查 |
| `gates/` | 各次门禁的完整 SHA、平台、clean_commit、各组日志与退出码；最终运行目录见 PR |
| `visible-mlliB2/index.json` | 逐项受验 SHA、复用与重跑记录、真实试航开关、最终门禁目录 |
| `visible-mlliB2/probe/`、`visible-mlliB2/resident/`、`visible-mlliB2/resident-run.json` | 独立短测、正式预检回执、原生事件、按窗口关联的资源样本、正常退出与所属 PID |
| `visible-u3QNqK/a4/summary.json`、同级各专项及 `*-run.json` | 交错与压力的阶段、结算与重试统计，各专项输出、执行命令及退出码 |
