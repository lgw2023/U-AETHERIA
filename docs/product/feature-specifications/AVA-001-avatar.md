# AVA-001 拟人角色形象与动态表现

- **Status:** Committed
- **Priority:** P0
- **Platforms:** macOS / iOS foreground
- **ADR:** 0005、0018、0021
- **Primary module:** MOD-13 Avatar & Asset
- **UI:** macOS Pet Window、Avatar Appearance Studio、Avatar Asset Library、iOS Avatar Experience

## 1. 产品目标

以稳定视觉身份呈现同一 Character，通过立绘/头像、Live2D 模型、动作、表情、衣装和（Voice 启用时）口型建立连续的具身表达。角色视觉表现应受人格风格、当前行为状态、对话语义、用户偏好和资源能力共同影响，而不是随机播放动画。

默认主角与主要桌宠为 DeepSeek 蓝色大肥鱼，是当前 AVA-001 的主线优先开发对象。桌宠运行版的外观与现有动作必须直接以[八模型精选包 Release 草稿](https://github.com/lgw2023/U-AETHERIA/releases/tag/untagged-5887282df95f6fd0dc90)中的 `eight-model-workshop-assets-2026-11-24.zip` 和 `deepseek-pet-window.gif` 为准，不得另行设计替代形象。U-AETHERIA 另有原创女性辅助陪伴角色“栖光”，不属于任何模型拟人角色体系；其制作按辅助节奏推进，不替换默认主角。GPT、Gemini、Claude、DeepSeek、Kimi、Grok、Qwen、GLM 的拟人化形象构成独立模型角色体系，保留已有八款设计与资源，R 系列推进[蓝色大肥鱼 Q 版分层和连续动作](../../art-direction/feiyu-studio.md)，其余七款暂缓扩展，不作为当前主线前置条件。现有八款资源能力保持既有事实：六款透明 Q 版待机帧，Qwen/GLM 白底全身立绘；六款工坊动作与八款半身表情按实际接入能力使用。各角色以实际接入的能力为准。[本机操作](../../../spikes/avatar/pet/README.md)

## 2. 身份与表现分离

- Character Identity 使用稳定 character_id。
- Presentation Profile/Binding 引用 package_id、package_version、outfit_id 和 mapping_version。
- 改名、换装、换模型、切换动作映射不改变 character_id、记忆、关系或人格。
- 资源缺失不删除角色；静态立绘/头像是正式降级路径。
- 同一角色多套衣装属于表现资源，不复制角色身份。

## 3. 语义表现

Core 发送语义 intent，Renderer 根据 manifest 能力映射到具体参数、动作和表情。LLM 不得指定任意文件路径或 Cubism 参数。

表现输入分为 Persona 风格、Dynamic Emotion、Behavioral State、Dialogue Intent、User Interaction、Renderer Capability 和 Accessibility Preferences。情绪只是可选调制信号，不强制输出表情；角色可选择静止。详细规则见 [Avatar Presentation Coordinator](../../specifications/avatar-presentation-coordinator.md) 与 [State-to-Expression Mapping](../../specifications/avatar-state-to-expression-mapping.md)。

## 4. 表现通道和协调

独立协调 Base Pose/Ambient Motion、Expression、Motion、Gaze、Lip Sync、Outfit/Model Binding 和 Portrait/Static Fallback。动作抢占、打断、恢复和回执由 Presentation Coordinator 处理。Lip Sync 仅与实际播放的 playback_id 关联；Voice 未启用或 text-only 时不伪造音频口型时间线。

## 5. 资源与衣装

资源包 manifest 声明模型入口、动作/表情/口型/hit area 能力、文件 hash、依赖、许可、内容分级和渠道范围。每套衣装可拥有不同映射能力，缺失动作返回 unsupported 或静态替代。

换装使用 generation：
1. 选择/试穿产生 pending selection；
2. 校验许可、兼容性、文件与依赖；
3. Renderer 加载新资源；
4. 当前 generation 首帧成功后提交 Active Binding；
5. 失败保留旧衣装。

资源包版本不可变。卸载前检查引用；资源删除不删除角色记忆或聊天历史。

## 6. 用户交互

支持可配置的点击/触摸反馈、拖动、悬停、注视和静止/恢复。交互只产生明确语义事件，不自动授予同意、权限、关系增长或长期记忆。用户可关闭自动表情、注视和动作，并启用 Reduce Motion。

详见 [Avatar Interaction Model](../../specifications/avatar-interaction-model.md)。

## 7. 平台体验

- macOS：常驻桌宠、透明窗口、拖动、多显示器、位置记忆、低功耗待机和快捷聊天。
- iPhone：仅承诺前台角色表现、聊天、换装预览和触控反馈；后台/锁屏不承诺持续 Live2D 动画。
- iPhone 离线选择仅为 pending_local，Mac Core receipt 成功后才更新权威绑定。
- 两端可使用不同 Renderer，但共享 character_id、资源引用和语义表现契约。

## 8. 资源生态与许可

精选包保留逐件来源与授权，本机图片通过私有桥加载。公开发行资源必须具备覆盖对应渠道的许可与权利证明。Apache-2.0 软件许可不覆盖模型、美术、声音、字体或 Cubism SDK。社区资源审核见 [Avatar & Asset Community Policy](../avatar-asset-community-policy.md)。

## 9. 状态与回执

Renderer：Unloaded、Loading、Ready、Playing、Interrupted、Failed、Degraded。命令回执区分 accepted、started、completed、interrupted、unsupported、failed、stale_generation。accepted 不代表已显示；播放回执不代表用户已理解。

## 10. 验收

- 换装/换模型不改变 character_id。
- 快速连续换装只提交最新 generation。
- 新资源失败时保留旧资源。
- 不支持动作返回 unsupported，文字交互继续。
- 用户停止动作后不被低优先级待机动作自动恢复。
- text-only 不伪造 lip-sync。
- Voice 打断后旧音频/口型停止。
- Reduce Motion 提供静态/低动态替代。
- iOS 后台/锁屏不承诺持续动画。
- 无许可/渠道不兼容资源不得激活或导出。
- Renderer 崩溃不影响 Companion Core 和文字聊天。

## 11. 角色美术与制作交付

造型、Q 版比例、表情、动作分镜、衣装和建模交付以[角色美术目录](../../art-direction/README.md)为制作入口，视觉质量场景集中在[ART-QA](../../art-direction/asset-quality-standard.md)。蓝色大肥鱼为默认主角；栖光为 U-AETHERIA 原创女性辅助角色；八模型拟人角色为独立体系，定位见 [OD-041](../../implementation/open-decisions.md#od-041)。

当前制作优先级：先完善蓝色大肥鱼主线；栖光作为女性辅助形象，逐步完成女性 Q 版母版、八表情、正侧背和关键动作；八模型拟人角色暂不要求同步补齐，后续独立排期。各角色仍需检查跨形态识别点、画布与脚底锚点、透明边缘和动作连续性。美术建议不新增 API/IPC/manifest 字段，也不改变 AVA-001、GROW-001 或 VOI-001 的优先级。交付顺序见[推进计划](../../art-direction/delivery-plan.md)。
