# AVA-A15 原生会话管理验收

Issue [#130](https://github.com/lgw2023/U-AETHERIA/issues/130)，交付见 [PR #132](https://github.com/lgw2023/U-AETHERIA/pull/132)。基线为 A14 合并 `b9a8b8ed1885937cca1e03166ac92f2b14dfa7ae`。本分支纳入并行美术 #129 和 #133 的合并。

## 操作路径

在 macOS 桌宠打开「快捷聊天」，选角色后点「管理会话…」。管理窗按角色和状态分页，可新建、保存或清除本机标题、预览已保存历史、归档、恢复并显式绑定。新建和回执恢复按稳定 ID 定位。快捷聊天的「新建会话」在同一持久创建完成后绑定，结果待核对时显示「继续新建」。

归档停止目标会话发送，保留原绑定、草稿及已保存历史，撤销目标的 queued 和失效的在途回复。恢复使用同一 ID，取消的回合保持取消。角色归档期间可浏览历史，写入需先在「管理角色」恢复角色。标题只进入本机整理界面及持久会话资料。

## 自审与证据

审查沿 AppKit 控件、launcher bridge、Host 字段校验、Core 命令直至 SQLite 和 driver。迁移 012 原地扩展会话表。新请求在事务中校验父角色权限代次与目标版本。命名写资料修订号，归档和恢复写会话版本。成功回执与对应变更原子提交，重放按原 ID 读取当前资料。普通路线与认知路线在接收前缀、增量、终态与冷对账时核对会话生命周期。独立的已完成历史投影继续按原资格生成。

在 A14 基线执行的确定性夹具中，普通路径在单次归档和归档后立即恢复两种交错都曾把迟到终态写成完成。对应回归通过后，历史保留原有助手记录，失效助手终态不落库。基线与通过日志分别保存在 `baseline-late-terminal.log` 和 `core-final-units.log`。

测试环境为 arm64 macOS 26.5.1、Xcode 26.6、Python 3.12.13。原始日志、数据库及本机出站和接收正文保存在仓库外 `/Volumes/SSD1/.aetheria-a15`。测试使用合成数据和本机 HTTP，真实 Provider 新增请求为 0。以 PR 中的完整 head、最终门禁摘要和证据索引核对记录。

## 原生短测结果

| 专项 | 实测 |
| --- | --- |
| 操作与固定水位 | 无绑定时打开管理窗。新建按返回 ID 选中，显式绑定。中文组字后保存标题，允许同名及清除。两种状态超过一页，各页最多 16 项。父角色归档禁用写入。归档重开后恢复原 ID、标题、绑定和草稿。 |
| 并发历史 | 第一轮水位 34，另一客户端提交后沿旧水位翻页，既有条目逐条无重复。刷新后水位 43，新消息出现一次。覆盖空记录、终态、超预算正文占位和切换角色后的迟到回调。 |
| 回执 | 管理与快捷新建各产生一个会话。注入丢回执与绑定失败，切换角色及重启后仍返回原 ID。另一客户端给已创建会话改名并归档后，重放得到该会话的当前资料。丢归档回执后，经另一个客户端恢复并改名，原键只恢复回执。 |
| 在途 | A7、A9 和 A12 本机流式均覆盖归档和恢复。过期前缀与旧助手终态失效，目标 queued 撤销且不会补发。确定性夹具覆盖观察前的归档再恢复、在途前缀、迟到增量和终态、原表现回执作用域及其他会话隔离。固定 DSH 断开后，用原 operation、turn、attempt 冷对账，接收端总计一次 Prompt。 |
| 投影与额度 | 改名期间持续流式，固定输入的上下文和 Hash 相同。管理操作新增 Provider 和准入均为 0。A12 原会话归档后保留 9 项既有历史，角色权限代次维持 1。绑定同角色空历史新会话后，原生依据、Core Manifest、客户端出站与本机接收 HTTP 核对一致，使用获准的「工作日：周一」、手动习惯及带两个来源的成长表达风格。出站不含本机整理标题。 |
| 兼容 | 使用 A14 受验 head `96ff59e075784488ee4d132415f0f04b55bf0ea2` 启动 schema 11 Host。A15 AppKit 显示升级提示，旧库新增会话 0。 |

功能短测初次发现冲突草稿已写入磁盘而输入框为空。AppKit 的 field editor 会复用编辑字符串，标题派发前现在复制成独立的请求值。重新读取资料时结束旧编辑会话。修正后功能短测退出 0，冲突草稿和关窗重开均通过。原失败记录保留在仓库外。

Core 单元组 120 项、固定 DSH 的 identity、context、cognitive、live、live_persona、lifecycle、reconciliation 及 Node transport／reconciliation 4 项均退出 0。Core 夹具逐项比对迁移前后的 rowid、持久历史、上下文、来源、Identity/Service 回执和 grant 用量，注入迁移失败及四类写入的回执插入故障。快捷聊天 bridge 单元回归 15 项通过。

## 连续可见常驻

北京时间 2026-11-28 14:42:11.036 至 15:12:14.058，共 **1803.011 秒**。同一 Renderer PID 65820、桌宠窗口 26452、管理窗 26469 与水位 3 的只读历史预览保持打开。预检核对当前 Space、实际无遮挡的原生赋图，以及相同 command ID 的 Core 完成回执。57 个资源样本关联 57 条原生窗口与 trace 记录，另有 60 条可见性采样。最大关联间隔 140.993 ms。

跟随读取从 55 增至 7252，逐样本递增。跟随请求及管理请求的峰值并发各为 1。管理和历史专用请求、空闲 Provider 请求的增量各为 0。肖像缓存 1 张，表情缓存 8 张。trace 丢弃 0，活动动画计时器峰值 0。正常退出码 0，退出计时器 0，所属进程全清理。

| 进程 | CPU 中位／峰值 | RSS 中位／峰值 MiB |
| --- | --- | --- |
| Renderer | 1.9%／5.0% | 44.109／105.328 |
| Host | 0.3%／0.9% | 13.766／17.969 |
| Core | 0.3%／0.6% | 14.531／25.063 |
| DSH | 0.0%／0.0% | 6.078／302.609 |

启动与编译时的干净受验源码为 `51f96891fba195825f2a276b745c3b0b034072cf`。后续运行时代码差异限快捷创建的目标切换守卫和标题编辑器冻结／移焦。常驻通过管理窗新建且未打开标题编辑器，两个分支的行为由后续独立短测覆盖。比较见 `resident-to-head-runtime.diff`。第一轮在修订源码时主动结束，最后一个样本为 232.070 秒，单独保存在 `resident1`。连续时长取第二轮完整运行。

## 既有原生专项与资源补验

A3–A14 的 27 项适用原生短测串行通过。重放 A3 快捷聊天和手动控制、A4 表现回执、A5 记忆、A6 上下文预览、A7 文字、A8 流式与传输、A9 记忆授权、A10 角色资料、A11 人格审核、A12 四路由及原生冷恢复、A13 角色生命周期、A14 服务设置和未决回执。保留初跑失败样本。`accepted-native.json` 记录 7 项 A15 与 27 项前序专项的受验 SHA、源码差异、退出码和所属进程清理结果。A7、A9、A12 真实试航配置继续停用，配置摘要与准入记录前后一致，原用量分别为 2/2、3/3、3/3。

初跑 A12 矩阵的 A7 子场景期间，macOS 报告交换空间不足。该测试 Renderer 的 PID 为 93928，日志中的峰值 RSS 为 116.078 MiB。系统告警中 20.60 GB 的构成缺少同期进程内存核算证据。恢复验证后对 18 轮短测采集 7,217 个资源样本。A12 矩阵重跑的 A7 子场景中，Renderer 内存占用采样峰值为 103.9 MiB，计入已归属的 WebKit 进程后的合计采样峰值为 132.9 MiB。监测短测的最高合计采样值为 146.456 MiB，出现在 A9。中止保护触发 0 次，监测期间系统卷最少可用 4,921 MiB。`memory-incident.json` 与各轮 `*.resources.jsonl` 保留取证。

## 证据索引

仓库外 `index.json` 索引每个原生短测的完整受验 SHA、起止、退出码、进程清理及最终源码差异。`resident-clean` 包含预检、窗口/trace、资源样本、管理和历史样本及退出记录。各原生场景分别保存在 `native-runs`，Core 集成索引为 `core-integration.json`。`trials-before.json` 和最终离线复核文件保存既有试航配置摘要及用量对比。

## 复现

在仓库根执行。使用项目的 Python 3.12 虚拟环境和项目锁定的 DSH 0.2.2-rc.5。输出和 Core 状态目录使用仓库外的新路径。

```sh
umask 077
export PYTHONPATH="$PWD:$PWD/spikes/avatar"
python3 -B -m unittest m0.tests.test_conversation_manager spikes.avatar.tests.test_quick_chat
node --test m0/tests/test_live_transport.mjs m0/tests/test_reconciliation.mjs

for mode in functional recovery a7 a9 a12 unknown; do
  caffeinate -di python3 -B spikes/avatar/pet/conversation_manager_short_acceptance.py \
    --mode "$mode" --dsh "$DSH" --output "$A15_OUT/$mode" --core "$A15_OUT/$mode-db" || exit 1
done
caffeinate -di python3 -B spikes/avatar/pet/conversation_manager_short_acceptance.py \
  --mode unsupported --old-host "$A14_CHECKOUT" --dsh "$DSH" \
  --output "$A15_OUT/unsupported" --core "$A15_OUT/unsupported-db"

caffeinate -di python3 -B spikes/avatar/pet/conversation_manager_acceptance.py \
  --seconds 1800 --dsh "$DSH" --output "$A15_OUT/resident" --core "$A15_OUT/resident-db"

python3 scripts/local_checks.py --output-parent "$A15_OUT/gates"
```
