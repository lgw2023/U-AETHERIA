# iOS Chat

**Feature IDs:** DIA-001、DIA-002；VOI-001 前台语音仍为 P1 Proposed。

## 目的
提供移动端文字聊天；前台语音仅在 VOI-001 被纳入相应版本、配置完成且获准时显示。

## 区域
Navigation Header、Message Timeline、Composer、Voice Controls、Connection Banner。

## 交互
REST 创建 turn；WebSocket 流式更新；App 进入后台时保留已提交消息和草稿。重连按原 request/idempotency key 核对，不重复创建 turn。

历史删除依据 Mac Core 的删除水位和回执更新缓存。收到已提交的删除事件后，失效对应消息、预览和媒体引用，与 cursor 一起应用。iPhone 是否提供发起批量删除的入口待平台与离线命令评审。Host 不可达时，UI 仅展示可核实的本机状态。见 [删除传播](../../database/deletion-and-propagation-matrix.md#消息单删与批量删除提案)。

## 状态
Online、Sending、Accepted、Streaming、Tool Running、Interrupted、Unknown、Offline、Pending Local、Conflict、Host Unavailable。202 Accepted 不显示为完成；Unknown 查询原操作。语音播放与 Live2D 口型回执独立记录，停止本机播放不等于取消任务。

## IOS-03 已交付的本地实验

[本地对话预览](../../../clients/ios/dialogue/README.md)复用四页 App 的唯一草稿与消息缓存。显式发送后只计一次用户提交，临时片段单列并标为未核对；本地 Mock 最终快照确认后，以稳定消息 ID 加入完整合成回复。流结束提示不直接完成回合。

“停止生成”先停用旧片段，再等待停止回执和原回合核对。“核对状态”保留原提交身份，未知结果不重发。切页不新建回合；离线或后台返回只核对原回合，新草稿保持未发送。清理、撤销、重置同步退役回调并清除本轮内容。

回复分段和最终加入记录不主动滚动或重新聚焦输入框，允许用户继续编辑下一份草稿。状态、临时片段、停止和核对均为原生可访问控件，最大字号时按钮纵向排列。Debug 的手动事件控件只在显式测试参数下出现。

该驱动没有 REST/WS 连接，也没有真实工具执行；契约兼容样例按当前 Proposed 定义验证。[PR #174](https://github.com/lgw2023/U-AETHERIA/pull/174) 已合并，受测 `81126990188159337054bad7bd4c20a1b5a606c9` 的 83 项 Swift 和 12 项原生 UI 测试、布局及生命周期专项通过；实际 VoiceOver 实听未执行。[Mac 回执](https://github.com/lgw2023/U-AETHERIA/pull/174#issuecomment-7272942889)记录本切片的实际结论。

## IOS-04 已验收的 Core 会话实验

[IOS-04 / PR #183](https://github.com/lgw2023/U-AETHERIA/pull/183) 已通过 Mac 验收并合并，[Issue #180](https://github.com/lgw2023/U-AETHERIA/issues/180) 已完成。独立原生 Core 会话页仅在 Debug Simulator 显式启用；通过真实 `URLSession` 和 `127.0.0.1` 临时桥访问专属合成 Host/Core，完整结果以实际 SQLite 为权威。默认四页 Mock 保持既有行为。

显式发送分配一次 operation，显示 Core 返回的 turn 与状态。临时前缀单独展示，完整回复由原操作查询确认；停止显示 Core 的实际取消受理结果，最终中断继续由原操作核对。断开、重连、切页及 Home 返回保留操作身份和下一份未发送草稿。提交回执丢失进入待核对，恢复时继续查询原 operation，不创建第二次提交；连接失败保留明确错误状态。

回复来自既有 `mock` adapter，当前模式使用私有开发传输；本页上方的生产 REST/WS、配对和同步仍属后续交付。最终受测 `b3920c069866269be2f1673ebb62c101a4595d44`、代码树 `ddf113c6eeed57aeb158a41a92e774b2c3281394` 已通过仓库四组、当时的 iOS 九阶段、108 项 Swift 及 16 项原生 UI；合并提交为 `f47ff8959dd703d8d0779c093e1a36be810e66b9`。四份 Core 原生附件已与 **UI 阶段自己的 SQLite audit** 逐项匹配，正常桥 3 个 operation、丢回应桥 1 个；Swift 网络探针属于另一套独立运行证据。

正式 UI 在 iPhone 17 Pro Max 运行，同一构建在 iPhone 17e 完成深浅色、最大辅助功能字号、横屏、键盘、减少动态和两个焦点场景，草稿位置及继续输入通过。实际 VoiceOver 实听和真机验收未执行，IOS-02 全套真实素材专项未重跑。[Mac 回执](https://github.com/lgw2023/U-AETHERIA/pull/183#issuecomment-7276341621)记录历史结果；详细运行与证据范围见 [Core 会话说明](../../../clients/ios/core-session.md)。

## IOS-05 已验收的历史阅读实验

[IOS-05 / Issue #189](https://github.com/lgw2023/U-AETHERIA/issues/189) 在 Core 模式增加独立“历史”页，复用 A18 的 `conversation_history_window` 与 `conversation_status`。页面只保留最多 20 条、120 KiB 的当前页；较早/较新操作沿 Core 签发的 cursor 读取同一固定快照。检查新消息仅更新提示，不换页、不移动阅读位置；显式“回到最新”才读取新快照。

历史读取使用独立任务与响应 lease，不取消在途生成、不重复提交，也不改写下一份草稿。断开和进入后台退役旧读取；同一作用域恢复后保留已见页并核对水位。作用域、Core generation 或历史 lifecycle 改变后清除旧页，等待显式重新载入；无效 cursor 停用旧翻页入口。

[PR #191](https://github.com/lgw2023/U-AETHERIA/pull/191) 已合并，Issue #189 已完成。最终受测 `b8ef6d83bba0a0a7aa5279c704b55f6dc8bbdf6e`、tree `125df6211686139cb22012e4b2aface1883742c5` 通过仓库四组、当时十阶段、130 项 Swift 和 18 项原生 UI，零跳过。六份原生附件与 UI 自己的 SQLite 逐项一致，三桥 operation 为 3、1、25。历史初始 69 条记录完整分页，恢复 lease 为 10 → 15 → 18；同一构建七组界面专项确认旧页坐标、连续两次回到最新和草稿追加。[正式 Mac 回执](https://github.com/lgw2023/U-AETHERIA/pull/191#issuecomment-7279406839)。合并提交 `fb9769c187356155ed11bedc7b4d1792969bb605` 的 iOS 子树与受测版本一致，详见 [Core 历史说明](../../../clients/ios/core-history.md)。

## IOS-06 已验收的当前会话搜索与原文

[Issue #195](https://github.com/lgw2023/U-AETHERIA/issues/195) 为 Core 模式增加“搜索”页，历史页可直接进入。输入独立于聊天草稿，显式搜索已保存的用户/助手消息，按全部/我的消息/助手消息筛选；查询遵守 Core 的字面 UTF-8 语义。继续查找沿原快照，空批仍有游标时提示可继续，不自动追扫。新消息不替换结果，重新搜索才读取新快照。

打开命中项显示真实消息及前后文，标识稳定 message ID 对应的原文；前后翻页继续使用原 signed target。返回结果时保留查询、筛选、结果、选中项和实际滚动位置，不新增 HTTP 请求。结果列表在预览时保持挂载，但从触摸及辅助功能读序中隐藏。正文高亮按字面匹配，省略说明不参与高亮。

搜索独立管理读取任务和 lease，不发送消息或停止 operation。断开/后台退役请求，同 scope 已见页保留；恢复后由用户显式继续或核对原文。scope/generation 改变后清旧页，失效游标要求重新搜索。最大辅助功能字号下筛选和动作纵向排列，控件参与页面滚动。

IOS-06 当时的完整入口为十一阶段、20 项原生 UI；搜索独立桥 70 seed 加两个原生 operation，最终 72 项。新增两份附件验证完整多批搜索、空批继续、原文身份、返回位置、新消息快照和在途/恢复隔离，与 **UI 自己的 SQLite 及字面查询 oracle** 对账。受测 `56a740dd3c7684404fc09111a1457d5a8e685269` 已通过四组/当时十一阶段、Swift 156/156、UI 20/20 与同构建十组专项；首次原文返回 52 pt 位移已修复，实际返回 frame 和请求数 11→11 保持。PR #198 已合并为 `55cdfd50005128a2507678a04368a2029ca97f1c`，iOS 子树与受测完全一致。[正式回执](https://github.com/lgw2023/U-AETHERIA/pull/198#issuecomment-7284214524)。回归要求见 [Core 搜索说明](../../../clients/ios/core-search.md)。

## IOS-07 同角色会话选择（已实现，待 Mac 验收）

[Issue #202](https://github.com/lgw2023/U-AETHERIA/issues/202) 在显式启用的 Core 模式增加“会话”页。目录只读、每页 16 项；相同标题以编号和稳定 ID 区分。浏览目录不改变聊天目标，“在此会话聊天”先核对候选目标，成功后切换发送、历史、搜索和原文的完整 scope。失败、断开或后台期间保留原工作区。

当前存在未决 operation（含 Unknown、停止已受理但终态待核对）时，目录可浏览，切换按钮不可用，原停止与核对仍可操作。选择成功后旧读取页和凭证退役；重连继续使用当前已确认会话，不跳回默认会话。未发送草稿按会话保留，八份离开会话的非空草稿加当前草稿、每份 4,000 Unicode 码点；容量满时明确提示并保留文字，不自动发送或驱逐。

新目录原生控件支持最大字号纵向布局、同名可辨识、明确当前绑定与状态说明。新增两项 UI 验证 A/B 草稿/发送/历史搜索隔离、丢回执后原操作核对和终态后切换；正式十附件必须来自同次 XCResult 并与 UI 自己的六桥 SQLite 对账。详细规则及专项见 [Core 会话选择](../../../clients/ios/core-conversations.md)。
