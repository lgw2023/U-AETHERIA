# AVA-A15 原生会话管理验收

Issue [#130](https://github.com/lgw2023/U-AETHERIA/issues/130)，交付见 [PR #132](https://github.com/lgw2023/U-AETHERIA/pull/132)。基线为 A14 合并 `b9a8b8ed1885937cca1e03166ac92f2b14dfa7ae`。本分支随后纳入并行美术 #129 的合并。

## 操作路径

在 macOS 桌宠打开「快捷聊天」，选角色后点「管理会话…」。管理窗按角色和状态分页，可新建、保存或清除本机标题、预览已保存历史、归档、恢复并显式绑定。新建和回执恢复按稳定 ID 定位。快捷聊天的「新建会话」在同一持久创建完成后绑定，结果待核对时显示「继续新建」。

归档停止目标会话发送，保留原绑定、草稿及已保存历史，撤销目标的 queued 和失效的在途回复。恢复使用同一 ID，取消的回合保持取消。角色归档期间可浏览历史，写入需先在「管理角色」恢复角色。标题只进入本机整理界面及持久会话资料。

## 自审与证据

审查沿 AppKit 控件、launcher bridge、Host 字段校验、Core 命令直至 SQLite 和 driver。迁移 012 原地扩展会话表。新请求在事务中校验父角色权限代次与目标版本。命名写资料修订号，归档和恢复写会话版本。成功回执与对应变更原子提交，重放按原 ID 读取当前资料。普通路线与认知路线在接收前缀、增量、终态与冷对账时核对会话生命周期。独立的已完成历史投影继续按原资格生成。

在 A14 基线执行的确定性夹具中，普通路径在单次归档和归档后立即恢复两种交错都曾把迟到终态写成完成。对应回归通过后，历史保留原有助手记录，失效助手终态不落库。基线与通过日志分别保存在 `baseline-late-terminal.log` 和 `core-final-units.log`。

测试环境为 arm64 macOS 26.5.1、Xcode 26.6、Python 3.12.13。原始日志、数据库及本机出站和接收正文保存在仓库外 `/Volumes/SSD1/.aetheria-a15`。测试使用合成数据和本机 HTTP，真实 Provider 新增请求为 0。正式本机专项、可见常驻与最终四组门禁完成后，以 PR 中的完整 head 和证据索引核对记录。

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
