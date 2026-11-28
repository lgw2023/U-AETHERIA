# Character Studio

**Feature IDs:** ID-001, AVA-001, GROW-001, VOI-001, REL-001
**状态：Proposed UI contract；VOI-001 仍为 P1 Proposed，GROW-001 优先级和核心人格默认策略待 OD-001。**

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
2. Core Persona 默认自动提交范围尚待 [OD-001](../../implementation/open-decisions.md#od-001)；不得在页面预设“默认用户控制”或“默认自动提交”。每字段显示当前实际 mutability、锁定状态与变更记录。锁定约束自动改写，不阻止已获准的有效字段进入角色上下文。
3. 自动演化候选可查看变更前后、理由、证据来源和置信说明；用户可接受、拒绝或锁定字段。
4. Appearance 选择资源后先验证 manifest/许可/兼容性，再进入暂存加载；Renderer 首帧成功后才更新当前绑定。
5. 模型不支持某动作/表情时显示 capability unavailable，不把缺失能力显示为加载失败。
6. 复制创建新的 character_id，先预览所选身份/初始设定；默认不复制私人经历、关系、权限、承诺、Provider 凭据和设备配对。编辑、改名或换装继续使用原 character_id。
7. 归档停止该角色的新回合和主动行为，保留所选可恢复资料；恢复沿用原身份并重新检查当前权限，不重放过期任务。归档、删除和从备份恢复是不同操作。
8. 复制/归档/恢复是 [ID-001](../../product/feature-specifications/ID-001-identity.md) 的产品流程；当前公共 API/IPC 尚未全部映射，见 [OD-021](../../implementation/open-decisions.md#od-021)，页面按钮规格不能被当作已存在的接口。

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

## macOS 快捷聊天中的资料编辑

AVA-A10 实现 Character Studio 的基本资料切片。新建角色支持从空列表开始，保存后在快捷聊天选中该 ID，再由用户新建会话。编辑窗口固定目标与资料版本，同一窗口可重新聚焦，名称、简介与语言可用键盘修改。草稿按 Owner 和目标保存。发生冲突时并列提供保留的输入、当前版本的资料和两项处理操作。外观选择单独跟踪。[原生验收](../../quality/avatar-a10-character-editor-acceptance.md)

AVA-A11 的 **角色人格…** 窗口沿用角色选择框中的 ID。当前人格提供逐字段保存、清除与锁定。成长建议从角色本人的有效记忆及来源开始，用户明确许可评估后可审核建议。版本与控制提供历史预览、回滚和审计。人工编辑和审核在暂停自动提交期间继续可用。窗口显示 Core 返回的初始空白 v1，Identity 简介单独编辑。[人格管理与验收](../../quality/avatar-a11-persona-review-acceptance.md)

**管理角色…** 在快捷聊天尚未绑定会话时即可打开。窗口按稳定 ID 显示同名角色，在用和已归档分别从第一页开始读取。复制基本资料时可核对源名称、简介和语言，并填写副本名称。操作结束后选中 Core 返回的身份，聊天的会话绑定由用户显式选择。归档确认列出撤销与保留的内容，恢复确认说明记录保留和新回合可用依据的区别。[A13 本机验收](../../quality/avatar-a13-character-lifecycle-acceptance.md)
