# Avatar Presentation Coordinator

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
