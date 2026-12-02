# IOS-09 · 重新开始上下文

[Issue #221](https://github.com/lgw2023/U-AETHERIA/issues/221) 承接 IOS-08，并复用 AVA-A20 的持久上下文重置。起始主线 `5ca65dc037a62cab6b4324bea3be5f010703292e` 包含 A24。

## 用户语义与范围

仅 Debug Simulator 同时显式启用 `--preview-core-session --preview-core-conversations --preview-core-management --preview-core-context-reset`。从当前 Core 聊天页进入“重新开始上下文…”，先由真实 Core 预览角色名称、会话标题/编号/稳定 ID、代次、旧用户水位及各类待结束回合数，再明确确认。取消无写入。旧聊天和未发送草稿保留，获准长期记忆与人格仍按既有授权生效，不新建会话、不自动发送。普通历史、关键词搜索和原文是完整历史，不切换为 context-only。成功后旧回合仍可从历史或原操作核对入口读取，不能显示为新上下文回复。建议初版复用现有 Core 聊天页面，不增加当前上下文专用历史分页。

当前 iOS 自己的未决/Unknown 聊天应先停止并核对；IOS-08 待决管理、候选会话切换、重置确认/待决写入互斥。预览显示其他客户端的待结束回合数（观察时点），确认说明 A20 会撤回旧代未派发/旧回合后续资格，不撤回已发生的外部动作。用户水位或权限/生命周期/上下文版本变化后，由 A20 原 CAS 拒绝，不替换确认参数。用户再次读取预览和确认才产生新 key。没有已发请求的取消操作；未知结果要显式核对原请求。

## 私有协议

复用 CoreBridge 的 loopback、Bearer、Origin/Host/JSON/请求限制和不可变 scope。新 fixture 显式 `multi_conversation=True, context_reset=True`；需要管理回归时另外启用 `conversation_management=True`。旧桥不开放新路由。请求通用字段 bridge_id/core_generation/character_id/conversation_id；owner 固定由桥注入。仅接受：

| POST | 请求额外字段 | 成功回复额外字段 |
| --- | --- | --- |
| /ios09/reset-preview | 无 | preview |
| /ios09/reset | request_key、expected_permission_version、expected_version、expected_context_generation、expected_user_seq | request_key、receipt、current |

preview 为 A20 原投影，包含 owner_id/character_id/conversation_id、character_name、nullable title、number、pending、四个 expected 字段。pending 仅 queued/dispatching/running/cancelling/unknown，出现的计数均为正整型。expected_user_seq 可为0，其余版本正整数。写入映射 conversation_reset_context，Core owner/context_reset 能力必须为精确整型1。key 是 1–64 ASCII identifier；传原 CAS，不重读替换。reset receipt 包含 conversation_id/version/metadata_revision/state/changed/context_generation/context_boundary，严格校验 changed=true、active、version=原 expected_version、代次+1、边界=原水位。current 包含 scope、number/title/state/character_state/version/metadata_revision/context_generation/context_boundary，允许后续重置或归档后重放旧 receipt，同时核对当前状态不倒退。不可将历史 receipt 当作 current。

明确 version_conflict/id_conflict 时重新确认；不明 transport/stale_core/失去响应等保留 immutable pending。Core 进程 generation 仅属于传输，同一 authority（bridge/owner/character/conversation）重新握手后可显式重放原 key/payload，不跨 authority 恢复。预览读取和重置本身零 chat submit/cancel；A20 原事务负责撤回。若 current 已归档，应阻止聊天并明确状态，不静默重新绑定。命令与草稿仅存于当前开发客户端运行内，不宣称生产离线队列。

## 客户端与本机验收

`CoreContextResetTransport` 使用有界 URLSession 请求并独立校验预览、请求 key、历史 receipt 和当前投影。`CoreContextResetClient` 单独持有在途任务和 lease。退出前台、断开及重新握手会退役旧响应。恢复通过同一桥、Owner、角色及会话重放原命令，仅更新 Core 进程代次。待核对时可从私有桥握手续租原作用域，避免会话已归档时普通选中会话握手阻断回执恢复。已归档会话可继续阅览，发送暂停。

重置确认、执行和核对期间会阻止换绑、新发送及 IOS-08 写入。成功后对话页从新上下文等待发送。此前原操作仍可显式核对，旧提交与回复单独标识。完整历史、分页、搜索和原文沿用原读取会话及其位置。

在受测 checkout 运行：

```sh
REDOCLY_TELEMETRY=off python3 scripts/local_checks.py --output-parent <仓库外证据位置>
python3 -B clients/ios/scripts/validate.py --simulator-id <专用设备ID> --output-parent <仓库外证据位置>
```

两个入口在同一最终干净提交串行运行。iOS 共十四阶段，`reset-network` 使用自己的 Host/Core 及 Swift 探针；原生测试使用第八套桥。正式 XCResult 的第十四份回执与所属桥的 HTTP 请求、实际 SQLite 持久回执及当前投影、真实 Core 构建记录核对。原十三份附件继续分别与其所属桥的证据对账。两套 reset 夹具逐次检查实际 schema 与受测版本精确一致，检查 live_admissions、proactive_attempts、proactive_grants、proactive_idle_use 和 social_use 五表零行。

[Draft PR #222](https://github.com/lgw2023/U-AETHERIA/pull/222) 登记最终 SHA、门禁与同构建专项结果。
