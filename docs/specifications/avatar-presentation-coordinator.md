# Avatar Presentation Coordinator

> macOS Public Alpha 默认使用栖光 H01。下文涉及 DeepSeek 外观、八模型安装和返回旧默认形象的操作仅适用于历史本地版本。

**Module:** MOD-13 · **状态：Proposed domain/presentation contract**  
**关联：** ADR-0005、ADR-0018；AVA-001、Emotion/Behavior、Conversation、Voice、Proactive、Asset Manager。

## 1. 目标与边界

将 Core 的角色语义状态、对话意图和用户互动转换为一致的视觉表现计划，并协调 Renderer 的动作、表情、注视、口型和衣装通道。

Coordinator 负责选择和仲裁表现，不负责推断用户心理，不修改人格/记忆/关系/同意，也不直接控制任意 Cubism 参数。模型资源只声明能力，不能决定产品策略。

## 2. 表现决策输入

每次决策可读取：
- character_id、active_turn_id、current_presentation_generation；
- Character semantic state：idle/listening/thinking/speaking/resting/unavailable 等；
- Core-approved expression/motion intent；
- user interaction intent：tap、drag、look-at、explicit action；
- playback_id、audio state、viseme timeline（若启用 Voice）；
- user preferences：Reduce Motion、动作强度、自动眨眼/注视开关；
- renderer capability manifest、current outfit/model binding；
- window visibility、app lifecycle、thermal/resource state；
- permission/content policy（仅当表现涉及受限媒体/资源时）。

不得把未经验证的 Emotion 数值直接映射成固定表情，也不得让一次表情回执反向写入人格。

## 3. 表现通道

| Channel | 内容 | 典型持续性 | 仲裁方式 |
|---|---|---|---|
| Base Pose / Ambient Motion | 待机、呼吸、轻微姿态 | 持续 | 最低优先级，可暂停 |
| Expression | 表情预设/参数组 | 短时或状态保持 | 可被用户/对话/安全意图覆盖 |
| Motion | 身体动作、手势 | 离散动作 | 有限并发，支持抢占/排队 |
| Gaze | 注视目标/方向 | 状态性 | 用户隐私和可访问性优先 |
| Lip Sync | viseme/口型时间线 | 与实际播放绑定 | playback_id 严格关联 |
| Outfit / Model Binding | 模型、衣装、资源组合 | 持续 | generation 切换，不与短动作抢占 |
| Portrait / Static Fallback | 静态立绘/头像/占位 | 持续 | Renderer 不可用时使用 |

## 4. 语义状态与表现意图

语义状态描述“当前正在发生什么”，表现意图描述“希望角色如何表达”。两者不是一对一关系：

- listening 可由静态注视表达，不一定播放动作；
- thinking 可以是轻微表情/姿态，也可以保持静止；
- speaking 的口型仅在音频实际播放且 Voice 已启用时运行；
- text-only speaking 不应伪造嘴型时间线；
- resting 由用户偏好/明确状态触发，不从用户离线或窗口隐藏推断；
- unavailable 使用静态占位或立绘，不阻断文字聊天。

同一状态可以选择不同表达，具体映射由资源能力、用户偏好和当前上下文决定。

## 5. 优先级与仲裁

建议优先级由高到低：
1. Stop / Safety / Consent or Policy Revocation：立即停止受影响的动作、口型或媒体；
2. User-directed interaction：用户明确点击的动作/停止/静止；
3. Active playback lip-sync：仅对当前 playback_id 有效；
4. Explicit dialogue reaction：当前回合获准的表达意图；
5. Ambient state motion：待机/呼吸等背景表现。

该顺序是设计候选，具体 Motion/Expression 通道能否并行由模型和 Renderer 验证。抢占必须定义：被抢占动作是 cancel、interrupt、queue 还是 resume；不得默认恢复已过期命令。

## 6. 命令与回执

PresentationIntent 至少包含 command_id、character_id、turn_id（可空）、source_event_id、semantic_state、expression_intent、motion_intent、gaze_intent、playback_id（可空）、generation、priority、interrupt_policy、expires_at、required_capabilities 和 policy_version（适用时）。

Renderer Receipt 区分 accepted、started、completed、interrupted、unsupported、failed、stale_generation。accepted 不代表已显示；started 不代表完成。所有回执携带 command_id、generation、时间和错误信息。

## 7. Generation 与竞态

- 模型/衣装切换创建新的 presentation_generation。
- 用户连续换装时，只允许最新 generation 成为 active binding。
- 旧 generation 的动作、口型和异步资源加载回执全部失效。
- speaking 被打断时取消对应 playback 和 lip-sync generation。
- 用户切换角色时，旧角色命令不得作用于新角色。
- Renderer 重启后从 Core 当前投影恢复，不把旧播放状态当成仍在进行。

## 8. 降级策略

优先级：Live2D 完整表现 → 低动态/静态 Live2D → 静态立绘/头像 → 中性占位。降级不改变角色身份、人格和对话状态。若动作缺失，报告 unsupported 并选择无动作/静态表达，不伪造成功。

## 9. 验收

覆盖多通道竞争、动作抢占、用户停止、播放打断、旧 generation 迟到回执、角色切换、Reduce Motion、隐藏/睡眠、模型能力缺失、Renderer 崩溃恢复和静态立绘降级。

### generation 与故障恢复原型

同一 Renderer 租期内，每次选择、隐藏或重建递增 generation。旧 epoch/generation 无权提交绑定。Web 在暂存画布校验像素、切到可见画布并等待刷新后确认。首次加载失败显示静态立绘；更新失败保留先前确认的衣装。停止、被抢占及不支持各自产生独立结果。Core 只读意图关联当前回合和已提交的来源事件，Renderer 回执只进入表现域。[M2.0 双端实测](../implementation/m20-live2d-renderer.md)

### macOS 桌宠可见性

AppKit 撤下窗口或到达试验装载期限时，在私有表现缓存中先递增 generation 并清除待确认绑定。WKWebView 读回非透明像素，在下一次合成机会通过只接受主文档的原生通道提交首帧。窗口附着、可见性和缓存代次同时有效才能更新已确认衣装。重载从最新确认衣装和当前代次开始。认知状态保持由 Core 管理。[桌宠原型](../../spikes/avatar/pet/README.md)

### 本机工坊动作和表情

macOS 桌宠收到手动菜单选择时，原生播放器在同一个图像视图中显示一套动作帧或一张表情。每次只保留一个播放计时器。改选动作或表情会取消旧计时器；隐藏、睡眠、暂停和减少动态会终止在播动作并恢复待机。表情和等待确认只绘制一次。角色身份、对话和情绪由 Core 管理。[桌宠菜单与素材覆盖](../../spikes/avatar/pet/README.md)

### AVA-A1 绑定会话的本机原生路径

默认 DeepSeek 工坊窗口以启动参数绑定一个角色和一个会话。AppKit 的 WorkshopFollower 每 250 ms 至多发起一次状态读取，上一请求结束后才会再读。launcher 将绑定附到 Host 的私有 IPC。Core 按本地 Owner、角色和会话过滤已提交的 user 历史，以最大的 history_seq 选择 operation，再用原有投影生成语义。较旧回合的工具结果、回复或终态晚到时，绑定继续指向较新的用户提交。两次读取之间已经结束的短暂状态会被合并。空会话显示待机。

| 私有 M0 方法 | 输入与效果 |
|---|---|
| `workshop_state` | launcher 提供角色、会话、窗口标识和 generation。窗口标识取自私有窗口目录路径的摘要。Core 返回可续期的两秒表现意图，包含 core_epoch、operation、turn_id、command_id 和语义。 |
| `workshop_receipt` | 同一绑定附带上述标识及有序 stages。Core 按已下发的 command_id 结算，并校验窗口作用域、版本、租期与阶段进度。相同进度重试返回首次确认。 |
| `workshop_retire` | 终止这一窗口代次的投递。隐藏、关闭、静止、手动接管、偏好变化和过期均可触发。新代次由 launcher 的私有表现缓存分配。 |

WorkshopPlayer 受理后报告 accepted，开始执行图像选择时报告 started。将目标图像赋给 NSImageView 并请求显示后报告 visual_committed。静态选择此时可以完成；逐帧动作须待最后一帧的显示时长结束，并恢复当前思考表情后才能报告 completed。被替换的在播动作报告 interrupted，缺图时回到可用的待机图并报告 failed。每条回执携带截至该阶段的完整顺序，所以传输重试可补齐中间进度。测试从该视图的 CGImage 归一化采样并计算 SHA-256。[映射与降级](avatar-state-to-expression-mapping.md#ava-a1-deepseek-原生映射)

Core 在内存中为最多 128 个窗口保留代次下界，每个窗口保留当前及前一条投递。连续读取同一选择沿用 command_id；中途切换后再回到相同语义时，Core 用窗口内的下发序号分配新 command_id。当前用户回合内的这两条投递均可在各自最后一次下发的租期内补报阶段。Core 校验原 operation 的上下文、会话版本与角色权限版本；仅选择新画面时重新计算语义。每条投递最多缓存四个实际确认过的阶段前缀；重复请求在相同有效性校验后返回对应的原始确认时间。出现更新的用户回合后，旧回合仍能读回已有确认，新增进度只可补报已确认 visual_committed 的中断。中断需要已有画面确认，其他累计阶段可补齐合法前缀。确认只推进该投递的执行记录，同一进度返回首次确认，冲突终态被拒绝。新进程使用新的 Core epoch，依据已提交会话历史重建状态。Renderer 恢复时直接显示当前静态姿势。传输身份与生产回执契约仍属 OD-023、OD-024 的 Proposed 范围。上述方法仅用于本机 Host 到 Core 的原型通道。

### 栖光基础装呈现适配

已启用跟随的基础装与 DeepSeek 共用 WorkshopFollower 的 250 ms 读取、串行通信、单条在途读取、两秒命令租期和 A4 回执队列。基础装适配器令 PetOutfits 在已有可见图层准备一个候选。窗口重绑、手动接管、暂停、隐藏或目标变化会退休当前命令和候选。恢复时只读当前投影。

Core 为静态命令校验当前衣装租期、成功绑定和会话投递。可见 drawRect 回调把复核提交到跟随器的串行 I/O 队列，菜单可在等待响应期间接管。私有只读方法 `workshop_validate` 复核当前回合、语义与目标。回到主线程后再次检查候选代次、可见性和命令期限，成功后发送 visual_committed、completed。读图或绘制失败按实际阶段报告 failed，回到已核 E02。同一命令续期沿用既有结果。后台健康读取在 E02 也检查租期，失去控制的窗口只观察成功绑定。具体显示见[映射](avatar-state-to-expression-mapping.md#栖光基础装静态跟随-r01)。


### macOS 栖光基础装低频自然待机 R01

在基础装 E02 的自动表现上，用户可显式开启最低优先级的 Ambient Motion。协调器沿用当前角色、会话、桌宠窗口、衣装租约和 Core 投影。相同投影续租时保持原计划。新的语义命令、手动选择、轻触、主动陪伴和衣装接管均先退休原计划。独立外观预览使用自己的视图。

取得显示所有权后，单个一次性计时器先等待均匀抽取的 4000–9000 ms，再以首次 B01 赋图的单调时刻为原点，按 70、150、220 ms 的绝对截止时间切换至 B02、B01 和 E02。一次结束后重新抽取间隔。代次和计时器身份共同拦截迟到回调。超过当前屏幕两个刷新周期或下一段已无一个周期的呈现机会时，终止该次播放。退休时仅在原视图、衣装所有者及中性图仍匹配时恢复 E02。

暂停、减少动态、遮挡、隐藏、关窗和作用域失效均取消等待及播放。明确 Stop 后可通过恢复自动表现或重新开启自然待机重新取得资格。此层仅产生本地时序诊断。会话命令、绘制回执与 Provider 使用继续由原有业务路径负责。
