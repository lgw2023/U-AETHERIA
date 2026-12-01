# IOS-09 · 重新开始上下文（桥接候选）

[Issue #221](https://github.com/lgw2023/U-AETHERIA/issues/221) 承接 IOS-08。基线为 `5ca65dc037a62cab6b4324bea3be5f010703292e`，包含 A24 schema 18。**本次远端提交仅交付桥接协议、回执审计、测试及客户端实施契约。尚未实现 SwiftUI 或完成正式 Mac 验收。**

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

## 已写入的候选及证据

- `core_bridge/context_reset.py` 校验协议、保存有界预览/尝试/回复日志，与 SQLite durable receipt/digest 匹配。仅响应可用的回执能解开已持久但未核对的命令。审计读取实际 schema 和 live_admissions、proactive_attempts、proactive_grants、proactive_idle_use、social_use 行数，合成 fixture 必须为0。
- `core_bridge/bridge.py` 接入两路由和独立 `drop_reset_response` 夹具。丢回应在真实 Core commit 后注入。保留旧桥请求和证据口径。
- `test_context_reset_protocol.py` 隔离 stub authority 与内存 SQLite 的7项定向测试已实际运行通过；`test_context_reset_integration.py` 提供真实 Host/Core HTTP 测试和边界源码，尚待真实运行。原 scope、A/B 旧历史、新代 context window、CAS、后续外部重置后重放、零额外准入及持久 receipt 可核对。

## 本地开发与验收

参照 IOS-08 的 bounded transport 与 pending/lease，但独立 reset DTO/transport/client、互斥和原生入口。不能只将 Python 预览结果接到一个立即写入按钮。严格 DTO、确认时固定 key/payload、后台/断开退役响应但不遗失待决、明确冲突后重新确认、恢复后不自动发送。成功后退休旧对话工作区的显示资格，完整历史和搜索语义继续保持；不能因重置将同 authority 的未发送草稿清空。原 operation 若需查阅，按原 ID/代次核对，不重新提交或认作新回复。

增加真实 Swift URLSession probe、独立 `reset-network` 阶段（位于 management-network 后，共14阶段）。网络需实际 A/B、旧/新代、预览取消、用户水位冲突、丢回执同 key、后续外部 reset、重新握手、归档/权限错误。保留原七桥及其13份正式原生附件，新增独立 UI reset fixture；每次预览/回执/current 与该阶段自己的只读 SQLite 快照及 Core context 构建证据匹配。检查同一会话新代近期上下文不含旧标记，完整历史/搜索/原文仍可读，B 不变。不能用 network probe 资料代替原生资料。对证据的错 key/边界/代次/漏操作/旧 receipt 代替 current/混合 fixture 做负例。

同一最终干净 SHA 串行仓库4组与 iOS14阶段全 exit0、零跳过、两摘要 clean_commit=true。保留原190 Swift、26 UI、七桥 operation 3/1/25/72/4/3/3 与十三附件；新数量以实际运行记录。schema 从受测 checkout 的 Store.VERSION 精确核对，避免与 A25 等并行开发硬编码冲突。新增 profile 五项零计数使用实际 SQLite，只运行合成 mock，不开启真实 Provider、情境采集、主动陪伴和社会状态授权。

同正式构建专项覆盖深浅色、最大字号、横屏键盘、减少动态、AX、确认与取消、焦点及草稿、旧历史和搜索返回位置。原失败证据完整保留，只清理 owned 资源，恢复已有 Simulator 状态。DCO 签署修复，最终回执登记 PR 并从 GitHub 回读一致。正式门禁未通过前 Draft/Open，GitHub Actions 关闭。
