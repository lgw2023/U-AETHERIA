# IOS-08 会话管理 · 开发候选

[Issue #212](https://github.com/lgw2023/U-AETHERIA/issues/212) 承接已验收合并的 IOS-07。复用 Core A15 持久会话命令。本分支包含 Swift 状态与传输、原生管理入口、协议探针与独立原生验收。最终受测提交、执行结果和证据索引见 [PR #214](https://github.com/lgw2023/U-AETHERIA/pull/214)。

## 操作范围

仅 Debug Simulator 同时使用三个参数：
`--preview-core-session --preview-core-conversations --preview-core-management`。
对应 owned bridge 使用 `multi_conversation=True, conversation_management=True`；旧 fixture 不开放管理路由。

会话页“管理会话…”打开独立管理界面。显式读取在用/归档目录，每次最多16条；点击目标先读取当前版本及权限，之后才能确认写入。新建为无标题，不自动切换；重命名允许清空标题；归档当前绑定被阻止，先切换到其他 active 会话；归档保留历史与草稿，结束旧队列/投递资格，不撤回已经发生的外部动作；恢复不切换或发送。

只允许当前原 operation 已确认终态（或 idle）、在线前台、没有候选切换时写入。未决管理命令阻止新发送或切换，原管理 key/版本/标题不被改写。断开、后台或 Core generation 变化后不自动重放；同一 authority 显式核对时沿原请求恢复。只有 Core 的明确 409 version_conflict/id_conflict 结束该 pending；其他不明错误保留。若 authority 已永久不可用，当前开发模式没有跨 authority 恢复或持久离线日志；不能将待决显示为成功或取消。App 进程结束后内存状态不保留。

## 私有 HTTP

所有路由 POST，通用请求字段 bridge_id/core_generation/character_id/conversation_id（最后一个是当前绑定，而非编辑目标）；owner 由桥固定注入。沿用 Bearer、严格 Host/Origin/JSON、128 KiB 响应和 32 KiB 请求限制。

| 路由 | 额外请求字段 | 回复 |
|---|---|---|
| /ios08/conversations | filter_state(active/archived), cursor | conversations |
| /ios08/target | target_id | target, permission_version |
| /ios08/create | request_key, expected_permission_version | request_key/action/receipt/current |
| /ios08/rename | request_key, expected_permission_version, target_id, expected_metadata_revision, title | 同上 |
| /ios08/archive | request_key, expected_permission_version, target_id, expected_version | 同上 |
| /ios08/restore | request_key, expected_permission_version, target_id, expected_version | 同上 |

写入 payload 原样传 Core 的 conversation_*_receipted；不替换 CAS 版本，不将 generation 当作业务版本。Core durable receipt 是历史提交结果，current 是重新读取的当前行，后者可能有更高版本及不同状态。旧回执不可覆盖较新 current；同键异载荷拒绝。标题按 Core 的 80 Unicode 码点和精确 trim 集合（空格、tab、CR、LF、U+3000）验证，原始输入随命令保留。

management.py 记录实际尝试 key/digest 和已验证回执（包括故障注入丢回应），最终只读 SQLite 对账，不直接写入数据库。未观察到成功回执但已经存在持久 key 的情况不算成功对账。管理目录是可变目录，不能用最终行强行匹配旧快照；新增 UI 证据必须按每次观察时的独立只读投影、实际 HTTP 和持久 receipt 三方对账，不放宽 IOS-07 既有静态目录审计。

## 验证入口

候选增加 core_bridge/tests/test_management.py（协议、SQLite 审计及真实 HTTP -> Host/Core 用例）、CoreConversationManagementTests.swift（含 recovery），CoreManagementProbe 和 management_network_checks.py。validate.py 已加入 management-network，合计13阶段。网络用专属合成 profile，故意丢第一次创建回执；原 key 重放，改名/清空/旧回执、版本冲突、归档/恢复后重放；预期5个持久 receipt key、8份有效桥写回复（含丢弃一次）、7份 Swift 观察、零聊天 operation。实际数量以运行和 SQLite 对账为准。

独立网络排障：
```sh
python3 -B clients/ios/scripts/management_network_checks.py --output /ABS/EVIDENCE/management-network
```

第七套 UI fixture 单独启动合成 Host/Core，先通过 Core 建目录并通过 HTTP 播种 A/B 历史，再记录每次目录、目标和写请求当时的只读 SQLite 投影。故障注入分别在目标改名确认后制造版本冲突、在另一个目标写入后丢回应并模拟后续改名。测试通过可访问性控件读取原命令和实际结果，附件保留当前绑定、草稿、显式发送计数和前后历史。正式入口自动导出同一次 XCResult 的附件并核对三份管理记录，索引位于 `management-runtime/management-joined.json`。既有六桥及十份附件仍按 IOS-07 说明核对。独立重核命令如下。

```sh
python3 -B clients/ios/scripts/management_test_support.py \
  --runtime "$IOS_OUTPUT/management-runtime" --exported "$IOS_OUTPUT/ui-attachments" \
  --output "$EVIDENCE/rechecked-management"
```

最终同一干净提交串行仓库四组与 iOS 13 阶段，全退出0、零跳过、两摘要 clean_commit=true；新增原生专项通过、真实 XCTest 附件独立对账后才可合并。深浅色、最大字号、键盘、横屏、减少动态、AX、返回焦点；同构建证据与失败保全；清理 owned 进程/配置/资料及恢复 Simulator。VoiceOver 实听、真机、完整真实素材按实际记录。GitHub Actions 保持关闭。A20/A21/A22/A23 为已合并共享主线，禁止启用真实 Provider、主动陪伴配置或情境采集。原 Mac 受测提交 9832545b437b380df1222d335ede9471d8b26e79 的 schema 为 16；A23 组合候选的 schema 为 17。网络及原生证据必须与受测 checkout 的 `aetheria_m0.store.VERSION` 精确相等，不能接受旧版本或任意更高版本。实际 SQLite 的 live_admissions、proactive_attempts、proactive_grants 和 proactive_idle_use 行数均须为 0；检查每次原生观察、起止快照与最终审计。A23 组合仍待 Mac 正式门禁，不将原回执改称 schema 17 实测。
