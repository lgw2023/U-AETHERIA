# 首次启动与创建角色

**Feature ID:** ID-001。页面：[Character Studio](../screens/character-studio.md)。场景：E2E-01；验收：ID-01～ID-03，见 [验收矩阵](../../implementation/acceptance-matrix.md)。

## 当前 Mac 已实现的首次使用路径

Finder 打开 U-AETHERIA → 核对资料目录并选择启动或连接 Host → 保存并连接 → 打开「角色、文字服务与会话…」→ 创建或选择角色 → 离线核对并启用文字服务，或稍后设置 → 新建或选择会话并显式绑定 → 输入并发送第一条消息。下次打开可沿用同一配置，回到原角色、会话和草稿。文字服务停用时可以整理角色、会话和已保存历史。配置页显示 Core 和文字服务的实际状态。[本机运行说明](../../operations/macos-installation.md)

## 完整产品流程

1. Launch → Welcome：解释 Mac Host 本地数据权威、iPhone 配对关系和隐私默认值。
2. Welcome → Create/Import Character：用户创建或导入；明确“导入为新角色”与“更新现有角色”。
3. Character Basics：名称、成年状态（如适用）、称呼、语言、基础人设和边界。
4. Avatar Setup：选择可用资源包、预览动作/表情/衣装，展示许可和缺失项。
5. DSH Setup：选择/配置模型 Provider 与凭据；可稍后完成。
6. Permissions：按 [ADR-0013](../../decisions/0013-progressive-disclosure.md) 分别询问前台应用、空闲状态和截图能力，允许逐项拒绝或跳过。OS 权限在实际启用能力时请求；截图保存、指定模型处理和长期记忆分别授权，麦克风/通知等后续功能在相关场景提示。
7. Ready：进入桌宠与聊天。缺少 DSH 时显示“角色已创建，聊天后端尚未配置”。
8. Pair iPhone：作为可选后续步骤，不阻断 Mac 使用。

用户可随时返回设置修改权限；拒绝某项不应导致无关功能不可用。
