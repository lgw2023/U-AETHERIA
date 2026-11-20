# UI 组件级交互契约

**状态：Proposed。** 组件结构与行为基线；最终视觉 Token、尺寸和 Figma 组件以设计评审后产物为准。

## 1. 组件契约模板

每个共享组件必须记录：
- Purpose / Platforms / Feature IDs
- Inputs（数据、只读状态、版本）
- User actions
- Emitted intents/events
- Loading / Empty / Error / Offline / Permission denied / Conflict states
- Accessibility（键盘、VoiceOver、动态字体、Reduce Motion）
- Analytics/diagnostics（默认不上传个人内容）
- Acceptance scenarios

UI 组件只发送命令或意图；业务规则和权威写入由 Core 执行。

## 2. 核心组件

| 组件 | 输入 | 用户操作 | 主要状态 | 约束 |
|---|---|---|---|---|
| AvatarStage | active binding、semantic state、presentation intent、generation、capabilities | 点击、拖动、停止、静止、缩放、隐藏 | unloaded/loading/ready/playing/interrupted/degraded/failed | 不写人格/关系；支持静态降级；区分 preview 与 active |
| AvatarAppearanceStudio | character presentation projection、asset manifest、license、compatibility | 试穿、应用、恢复默认、查看许可 | previewing/applying/applied/unsupported/rights-restricted/failed | 试穿不提交 active binding；首帧 receipt 后才显示应用成功 |
| AvatarAssetLibrary | package metadata、source、rights evidence、content rating、platform support | 导入、查看、安装、更新、禁用、卸载 | scanning/validating/installed/missing/incompatible/failed | 不把本地导入显示为官方认证；渠道策略优先 |
| InteractionControls | user preference、hit area capability、behavior state | 点击、触摸、注视开关、静止/恢复 | enabled/disabled/unsupported | 交互不自动授予同意/权限或关系变化 |
| CharacterHeader | character summary、persona version | 打开资料、切换角色 | loading/ready/archived | 显示稳定角色，不以模型资源作为身份 |
| DialogueTimeline | messages、turn status、delivery receipts | 发送、重试、复制、引用 | empty/streaming/interrupted/failed/offline | 重试沿用 request identity；不得重复工具副作用 |
| Composer | text、attachments、capabilities | 输入、提交、取消 | idle/composing/submitting/disabled | 权限与能力状态明确；不伪装离线提交成功 |
| EmotionIndicator | transient emotion projection、updated_at | 查看状态解释 | available/stale/unavailable | 不将单一情绪图标当作事实 |
| MemoryCard | memory summary、evidence refs、version | 查看、纠正、遗忘 | active/corrected/forgotten/pending | 必须显示来源与更新时间 |
| EvidenceViewer | source refs、visibility scope | 查看允许的来源 | loading/available/restricted/deleted | 严格执行 owner/character/scope 过滤 |
| RelationshipPanel | dimensions、events、subject | 查看历史 | loading/empty/available | 关系数值不授予权限或同意 |
| PersonalityDiff | current/prior version、evidence | 接受、拒绝、锁定、回滚 | candidate/committed/conflict | 自动候选与用户编辑必须区分 |
| OutfitSelector | asset manifest、license、compatibility | 预览、安装、切换 | validating/installing/ready/failed | 新资源首帧成功后才确认切换 |
| PermissionRow | purpose、recipient、grant/version | 授权、撤回、查看说明 | unknown/granted/denied/revoked | 每个用途单独授权 |
| ProactiveToast | decision、reason、delivery channel | 回复、稍后、静音 | pending/delivered/suppressed/expired | 通知投递不代表已读 |
| DeviceStatus | pairing、host reachability、cursor | 重连、撤销、重新配对 | paired/offline/revoked/conflict | 离线草稿明确 pending_local |
| ProviderSelector | provider registry、data disclosure | 选择、切换、测试 | configured/unconfigured/error | 切换接收方时重新展示数据用途 |

## 3. 交互状态一致性

- Loading 表示正在执行；不能提前显示保存成功。
- Empty 表示没有数据；与加载失败区分。
- Offline 表示服务端不可达；离线草稿必须显式标记。
- Permission denied 与 unsupported 是不同状态。
- Conflict 必须展示冲突对象和可执行恢复动作，不静默覆盖。
- Stale 数据必须显示更新时间或刷新状态。
- 所有异步操作关联 request_id/operation_id，避免重复提交。

## 4. Live2D 专项行为

AvatarStage 支持窗口显示/隐藏、拖动、缩放、模型切换、衣装切换、动作播放和动作打断。点击角色本体与点击辅助控件的命中区域分开。鼠标穿透/窗口置顶必须可配置，并提供键盘/菜单等替代操作。

动画不作为唯一状态表达方式。Reduce Motion 下应提供静态姿态或低动态模式。全屏应用、多个显示器和系统空间切换由 macOS 专项规格定义。

## 5. 无障碍

所有交互控件提供可访问名称、角色和状态；焦点顺序稳定；错误可被 VoiceOver 读取；颜色不作为唯一信息；动态字体不裁切；键盘可完成主要操作；减少动态效果设置应影响系统动效与 Avatar 动效。

## 6. 验收

每个组件至少覆盖正常、空、加载、错误、离线、权限拒绝和冲突中适用的状态。页面 E2E 应组合验证组件之间的状态传播。
