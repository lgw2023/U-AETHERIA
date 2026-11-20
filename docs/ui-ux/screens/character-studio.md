# Character Studio

## 目的
创建、编辑角色身份、人设和视觉资源。

## Tabs
- Identity：名称、语言、称呼、基础设定。
- Personality：核心人设、可演化字段、锁定策略。
- Appearance：资源包、衣装、表情、动作映射。
- Voice：音色引用、ASR/TTS Provider（若已配置）。
- Boundaries：互动边界、主动程度和私密偏好。

## 写入
身份和人设修改带 expected_version；换装是 presentation command，只有 Renderer 首帧 receipt 后才确认当前展示资源。

## 防错
角色复制明确区分“复制设定”与“复制经历”；默认不复制私人记忆、关系、权限和设备配对。
