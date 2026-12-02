# IOS-10 · 跨角色显式选择与会话作用域隔离（桥接开发候选）

[Issue #224](https://github.com/lgw2023/U-AETHERIA/issues/224)。基线 `f1ea7d1e9c84a0f74355b348152d14a7fd5c688b`，tree `1734a4d9fddc8f2fd265da980131574997f34383`，包含 IOS-09、A24、#219；A25 #220/#223 独立开发。仅修改 iOS，复用 A13/Core 角色生命周期、A15 会话和 IOS-04~09 已验收路由。不新增共享 Core 命令、迁移或公共 API。

## 用户路径及权限边界

只在 Debug Simulator 显式开启 Core/会话/管理/重置及新角色能力（拟用 `--preview-core-roles`）时展示角色选择。用户先浏览当前 Owner 在用角色，再浏览候选角色的在用会话。两类目录各一页最多16项，按稳定 ID 前进；同名可区分，空角色不自动创建会话。明确选中目标后验证角色权限及资料版本、会话生命周期及 metadata 版本；候选失败或过期，原绑定及草稿不动。现有客户端未决聊天、管理/重置必须先核对；禁止自动发送、自动新建、自动回到默认角色。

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

## 已实现与远端验证范围

- role_selection.py：角色/目标会话目录、候选四版本检查、精确 tuple grant、redacted observations 和 SQLite scope grant/schema/五表计数。
- bridge.py/management.py：独立 opt-in；所有既有业务请求使用其经过校验的完整不可变 scope，A15 目录 parent/cursor/target、IOS-08 管理 cursor 和原审计按实际角色校验；旧 fixture 不开放新路由。原证据断言保留，未用最终目录状态替代未来新增的逐时观察 oracle。
- test_role_selection_protocol.py：Python 3.13.5 隔离 stub/内存 SQLite 8/8 通过；实测 Git blobs module `bbbc2355aeee5caf8f666443a8dd391f4414e294`、tests `b3485b3f852710532df330c2c6ff1a7f29ac8163`。这不是完整 checkout、Core、HTTP 或 Swift 的实跑。
- test_role_selection_integration.py：实际桥边界与真实 Host/Core 多角色、不同历史、搜索/定位、管理和 reset 的测试源码，待实跑。远端候选尚非可发布客户端。

## Mac 后续实施

Swift 独立严格 DTO/transport/client，使用有界 URLSession。保持当前桥/Owner；角色与会话目录及候选有独立 lease。只在已确认的候选仍匹配源 binding lease、generation、目标身份与版本时接纳新工作区，失败、后台、断连等退休候选而不修改源。通过 /ios10/session 得到目标 selection 后进行对应的原 session 校验与绑定，不以源 envelope 当作目标。必要时重复核对候选 stamp，禁止在角色或会话发生变化时继续采用旧选择。初次/恢复普通 CorePreviewTransport 固定已确认 tuple；旧 pending 的 reset recovery 只从默认会话取相同桥/Owner 的新 generation，不能用默认角色覆盖原跨角色 tuple。沿实际 DTO 校验调整。

当前 CoreConversationDrafts 有同角色 guard；扩展专门的已核对同 bridge/owner 跨角色路径，全键仍为 bridge/owner/character/conversation，保持全局8份 parked 非空草稿、每份4000 Unicode scalars，无静默驱逐。旧同角色调用的严格 guard 不放宽。成功后原子切换全部 operation/history/search/locate/management/reset 作用域，旧页退役；恢复原角色草稿。未决/Unknown/管理与 reset 待决全部阻止换绑。角色选择与现有会话切换在角色 fixture 均需新握手，旧 fixture 沿用 IOS-07。

新增独立 role-network（预计15阶段）和第九套原生 UI fixture；分别使用实际 Host/Core、至少两角色和各自多会话、空角色/重名/归档/分页，播种真实合成历史。验证跨角色 A→B→A、B 内换会话、空角色、CAS、旧 cursor/target/operation/receipt、权限与生命周期竞态、Core 重启/Home/迟到回应、管理/重置和草稿隔离。原 operation 按原身份一次接纳。角色浏览/选择零业务写入或聊天准入。分别生成逐次 HTTP 与只读 SQLite 角色/会话投影 oracle、独立网络/原生证据、同次 XCResult 新附件。role_grants_match_ledger 只证明 tuple 存在，不能代替目录逐时状态/版本/内容对账。新校验负例包括跨角色伪造、篡改版本、漏写、过期 lease、混合 fixture。

最终保留 IOS-09 113 Core bridge/113 renderer Python/194 Swift/27 UI 全部逐名回归、八桥十四附件及全部14阶段。新增角色阶段与原生数量以实际门禁为准。每个新 profile 精确核验实际 Store.VERSION，live_admissions/proactive_attempts/proactive_grants/proactive_idle_use/social_use 实际 SQL 零行。并行 A25 合入时核对其迁移与实际依赖，不硬编码 schema 18。

同一最终干净提交串行仓库4组及完整 iOS 门禁，全部退出0、零跳过、两摘要 clean_commit=true；同正式构建深浅色、最大字号、横屏键盘、减少动态、AX、焦点、草稿及历史搜索回归。失败保全、清理 owned 资源、DCO、非强制快进、回执 GitHub 回读一致。PR Draft / Issue Open 直至远端核树合并；GitHub Actions 保持关闭。仅合成 profile / mock adapter，真机、VoiceOver 实听、真实 Provider、完整真实素材、生产同步按未执行范围明确记录。完整本机证据留 Mac。
