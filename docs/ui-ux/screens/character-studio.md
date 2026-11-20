# Character Studio

**Feature IDs:** ID-001, AVA-001, VOI-001, REL-001  
**状态：Proposed UI contract；VOI-001 仍为 P1 Proposed。**

## 目的

创建、编辑角色身份、人设和视觉资源。角色身份与模型、衣装、声音、DSH session、设备解耦。

## 信息架构

- Identity：显示名、称呼、语言、简介、身份卡。
- Personality：Core Persona、Mutable Traits、字段锁定、自动演化开关。
- Appearance：模型包、衣装、立绘、表情、动作能力和预览。
- Voice：音色引用、TTS/ASR Provider（仅在能力已配置时显示）。
- Boundaries：互动边界、主动程度、成人内容偏好与当前授权控制。
- History：人格版本、用户修改、自动演化候选和回滚。

## 关键交互

1. 编辑身份/人格时携带 expected_version；冲突时保留本地草稿并展示差异。
2. Core Persona 字段默认用户控制；自动演化字段逐项显示 mutability 与 lock state。
3. 自动演化候选可查看变更前后、理由、证据来源和置信说明；用户可接受、拒绝或锁定字段。
4. Appearance 选择资源后先验证 manifest/许可/兼容性，再进入暂存加载；Renderer 首帧成功后才更新当前绑定。
5. 模型不支持某动作/表情时显示 capability unavailable，不把缺失能力显示为加载失败。
6. 角色复制分“复制角色设定”和“创建角色副本”；默认不复制私人经历、关系、权限、承诺、Provider 凭据和设备配对。

## 状态

- Loading：读取角色 projection。
- Dirty：本地有未提交修改。
- Saving：提交中，禁止重复提交。
- Conflict：expected_version 过期，保留草稿。
- Candidate Pending：存在待审人格演化。
- Asset Validating/Staging/Loading：资源各阶段分别展示。
- Renderer Degraded：保留旧资源并允许文字聊天。
- Offline：允许本地草稿，不显示 Mac 权威保存成功。

## 无障碍

所有字段可键盘访问；差异视图不只靠颜色；模型预览可暂停；Reduce Motion 生效；VoiceOver 可读资源名称、许可状态和当前应用衣装。

## 验收

覆盖用户修改优先、字段锁定、版本冲突、自动候选拒绝、回滚、资源首帧确认、换装失败回退、角色复制隐私边界和离线草稿。
