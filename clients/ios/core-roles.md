# IOS-10 · 跨角色显式选择与会话作用域隔离

[Issue #224](https://github.com/lgw2023/U-AETHERIA/issues/224)。基线 `f1ea7d1e9c84a0f74355b348152d14a7fd5c688b`，tree `1734a4d9fddc8f2fd265da980131574997f34383`，包含 IOS-09、A24、#219；A25 #220/#223 独立开发。仅修改 iOS，复用 A13/Core 角色生命周期、A15 会话和 IOS-04~09 已验收路由。不新增共享 Core 命令、迁移或公共 API。

## 用户路径及权限边界

只在 Debug Simulator 显式开启 Core/会话/管理/重置及新角色能力（`--preview-core-roles`）时展示角色选择。用户先浏览当前 Owner 在用角色，再浏览候选角色的在用会话。两类目录各一页最多16项，按稳定 ID 前进；同名可区分，空角色不自动创建会话。明确选中目标后验证角色权限及资料版本、会话生命周期及 metadata 版本；候选失败或过期，原绑定及草稿不动。现有客户端未决聊天、管理/重置必须先核对；禁止自动发送、自动新建、自动回到默认角色。

此阶段不交付角色资源绑定、角色编辑、记忆/人格管理、跨 Owner、生产设备配对/同步。不得将原固定预览图或 persona 标成新角色真实资源。

## 私有桥协议

新 fixture `CoreBridge(..., multi_conversation=True, role_selection=True)`。管理/重置仍需要各自原开关。三个新 POST 均使用原 loopback、Bearer、严格 Host/Origin/JSON、32 KiB/128 KiB 限制。Owner 由桥固定注入，不接受请求提供 Owner。请求通用 envelope 为 bridge_id/core_generation/character_id/conversation_id（**已确认源绑定**）。成功回复也带源 envelope；候选目标在独立嵌套对象中，不能把两套身份混用。

| 路由 | 请求额外字段 | 额外回复 |
| --- | --- | --- |
| /ios10/characters | cursor（null 或 owner_id/after） | characters: items/next_cursor |
| /ios10/conversations | target_character_id, expected_permission_version, expected_profile_version, cursor | character, conversations（原 Core 会话页） |
| /ios10/session | target_character_id, expected_permission_version, expected_profile_version, target_conversation_id, expected_version, expected_metadata_revision | selection: owner_id/character_id/conversation_id, character, conversation |

角色投影严格为 owner_id/character_id/display_name/state/permission_version/profile_version（Core version 映射）；不返回介绍、模型、衣装、凭据或私人内容。仅 active 角色。角色目录不是冻结快照；cursor 不跨 Owner，排序和续页必须前进。候选会话 cursor 使用 A15 原 owner/character/permission/filter/after，必须匹配目标角色而不是源角色。会话投影在 selection 中为 conversation_id/number/title/state/version/metadata_revision。

Core owner 需精确声明 lifecycle_receipts=1、conversation_manager=1，旧 Core 拒绝。每次候选读取核对真实 Owner 与角色；角色目录与会话目录只读，不增加可用于业务请求的身份。角色及会话必须在握手时 active，版本不匹配要求重新读取并确认。最终 generation/响应预算检查后记录完整目标 tuple 的临时 scope grant（不代表业务授权或客户端成功接纳）。初始默认 tuple 以及已验证目标可以访问旧业务路由；在新 fixture 中每个其他目标，即使同角色，也必须先走 /ios10/session。/ios07/session 仅对已经 grant 的精确 tuple 恢复握手；/ios04/session 是初次 bootstrap 或原 reset 恢复时读取当前进程代次的入口，不是自动切换。普通旧 fixture 保持原同角色行为。

不维护桥端可变当前角色、也不临时更改 _scope。已核对的 tuple 在 owned bridge 生命周期内保留（最多4096，超限拒绝），Core 重启后可沿原身份重握手，不跨 bridge/owner。Grant 只代表已明确核对的身份；Core 对每个业务动作继续执行真实 scope/permission/lifecycle/CAS 检查。客户端必须退役迟到响应，权限变化后显式重新确认新选择；旧回执仅在原 scope 恢复。当前角色归档仍按既有 Core 语义保留允许的历史/原操作核对，禁止发送或静默绑定其他角色。

## 客户端与本机验收

在 Debug Simulator 使用 `--preview-core-session --preview-core-conversations --preview-core-management --preview-core-context-reset --preview-core-roles`。通过「会话」标签选择角色，按照完整稳定 ID 区分同名角色，再选择其会话。空目录支持返回并刷新。切换成功后打开聊天页，显示已确认的角色与会话。遇到版本冲突可在原工作区刷新并重新确认。

`CoreRolesTransport` 严格解析源 envelope、目标身份、四项版本和实际投影。角色握手本身可直接建立工作区。后续断线重连使用 IOS-07 的精确目标。IOS-09 结果待核对时，默认入口只提供原桥、原 Owner 的新进程代次，角色名、会话和原命令参数继续来自原工作区。

`CoreRolesClient` 使用单页状态与独立请求资格。后台、断连、作用域或未决状态改变时退役请求。草稿库在接纳候选时检查容量，恢复目标草稿并保存原草稿。旧工作区的操作、历史、搜索、原文、管理和重置结果在同一次主线程切换中退役。

`clients/ios/scripts/validate.py` 含独立的 `role-network` 阶段。网络和第九套原生 fixture 分别创建 18 个合成角色，通过真实 HTTP 播种 A、B 的聊天历史。两套 fixture 都在目录预览后改名以验证 CAS，随后在 B 的第二个会话丢弃 reset 回复并重启 owned Core。每次角色 HTTP 读取在锁内采集前后只读 SQLite 投影。验收逐次比较目录、分页游标、目标身份和版本，再核对 Swift 接纳的投影、实际绑定顺序和 SQLite 操作、回执。原生证据使用同次 XCResult 的 `roles-native` 附件。

正式门禁按顺序执行，证据目录位于仓库外。

```sh
REDOCLY_TELEMETRY=off python3 scripts/local_checks.py --output-parent "$evidence"
python3 -B clients/ios/scripts/validate.py --simulator-id "$simulator" --output-parent "$evidence"
```
