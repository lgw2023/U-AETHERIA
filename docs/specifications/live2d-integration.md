# Live2D 集成规范

**状态：Proposed；SDK 版本、渲染后端和可分发模型授权须经 Spike B 验证。**

## 1. 职责边界

Companion Core 决定角色语义状态与表现意图；Avatar Renderer 负责资源加载、参数映射、动作播放和回执。渲染器不得修改人格、记忆、关系、情绪或权限权威数据。

## 2. 语义表现命令

命令至少包含：
- command_id / request_id / character_id
- presentation_generation
- target_device_id
- expression_id / motion_group / motion_id
- outfit_id / package_id
- priority / interrupt_policy
- expires_at
- source_event_id
- permission_version（涉及音频/摄像头等敏感能力时）

命令必须有过期时间和 generation。角色切换、换装或新命令可使旧命令失效。Renderer 返回 accepted、started、completed、interrupted、unsupported、failed 等回执；回执必须包含错误码和实际播放时间。

## 3. 资源包

资源包应提供 manifest、文件摘要、模型/衣装/动作/表情能力清单、兼容的 Cubism/runtime 版本、内容分级、权利证明、分发渠道和作者信息。资源安装先校验路径、哈希、大小、格式和许可，再进入暂存目录；模型成功加载首帧后才切换当前资源。

不得将本机开发资源自动打入公开发行包。授权信息缺失时仅允许在许可范围明确的本地开发环境验证。

## 4. 参数与状态映射

建立独立的语义映射层：
- Emotion/Behavior → expression preset
- Actual TTS playback / viseme → mouth parameters（仅 Voice 已启用且实际播放；文字 delta 不生成伪口型）
- Motion intent → motion group / priority
- Outfit selection → resource binding
- User interaction → hit area / drag / tap event

模型参数名和动作命名属于资源包契约，不得硬编码到 Personality Core。不同角色模型可提供不同能力，客户端需通过 capability manifest 协商并优雅降级。

## 5. 生命周期

Unloaded → Loading → Ready → Playing；失败进入 Failed；播放可被 Interrupted。每次模型/衣装切换递增 generation。只有当前 generation 的首帧成功回执可提交展示绑定。应用睡眠、窗口隐藏、设备切换和资源卸载必须释放不再需要的渲染资源。

## 6. 平台验证

macOS 与 iOS 分别测 Native/Metal、Web 渲染候选，记录：
- Cubism SDK/runtime 许可与版本
- 首帧时间、帧率、内存、CPU/GPU、热状态
- 模型大小、衣装切换、动作混合
- 口型同步和音频中断
- 前后台切换、睡眠恢复、窗口隐藏
- 多模型并存与资源释放

## 7. 验收

无效/不支持动作不得阻断文字对话；加载失败保留上一个可用模型；快速连续换装只确认最后 generation；撤销资源许可或发现权利问题时可禁用资源包并保留角色身份和记忆。

### Spike B 可执行边界

Web Adapter 实现交互通道和 Core 本机只读意图。Native Adapter 用同一模型入口验证真实网格、运动曲线、纹理和 Metal 首帧。实验定义以运行器的能力为限。前台模拟器与真机验证分别记账。[M2.0 双端实测](../implementation/m20-live2d-renderer.md)
