# 核心用户旅程

## J01 首次启动与创建角色

端到端完整场景见 [E2E-01](../architecture/end-to-end-scenario-catalog.md#e2e-01-首次相遇创建并呈现角色)。

1. 用户安装并启动 macOS Host。
2. 欢迎页解释本地数据位置、Mac 主端与 iPhone 客户端关系。
3. 用户创建角色或导入角色卡；名字相同不自动合并。
4. 用户设置基础人设、语言、称呼和初始边界。
5. 用户选择 Live2D 资源；缺失/未授权资源不能进入公开包。
6. 用户配置 DSH 模型与凭据；未配置时仍可浏览和编辑角色。
7. 逐项询问应用活动、空闲、截图、麦克风、通知等能力。
8. 完成后进入桌宠与聊天。

成功条件：角色有稳定 ID；所有权限均可跳过；模型未配置时 UI 不伪装可聊天。

## J02 日常聊天

跨模块契约见 [E2E-02](../architecture/end-to-end-scenario-catalog.md#e2e-02-日常陪伴自由对话到视觉表达)。

用户从桌宠或聊天窗输入。Core 验证角色、权限和幂等键，创建 turn，DSH 生成，客户端流式展示。文字、语音、动作分别记录实际回执。用户可打断；已执行工具按真实状态对账。

## J03 记忆纠正与遗忘

跨设备遗忘传播见 [E2E-05](../architecture/end-to-end-scenario-catalog.md#e2e-05-记忆纠正与遗忘跨设备传播)。

用户从 Memory Center 查看事实和来源；选择纠正或忘记。Core 创建版本化命令，失效依赖该事实的摘要、反思和索引；旧 DSH 上下文会被换代或清理。UI 展示处理进度和最终结果。

## J04 主动搭话

授权 Observation、用户提醒、共同承诺或角色目标形成 Trigger。Trigger 先校验来源、主体、scope、permission_version 和 expires_at，再执行去重、DND/Busy、敏感上下文、冷却/频率和用户价值判断。Proactive 可 no-op、suppress、defer 或生成候选；只有通过 Delivery Final Gate 才可投递。用户可关闭来源、渠道或整体暂停。观察不等于记忆，Trigger 不等于投递，静默是正常结果。

端到端场景见 [E2E-04](../architecture/end-to-end-scenario-catalog.md#e2e-04-环境感知到主动搭话)。

## J05 Mac 与 iPhone 配对

端到端场景见 [E2E-07](../architecture/end-to-end-scenario-catalog.md#e2e-07-maciphone-配对离线和恢复)。

Mac 创建短期配对挑战，iPhone 扫码并在 Mac 确认设备和权限。配对成功后 iPhone 拉取最小缓存。Mac 不可达时进入离线缓存状态，草稿标记 pending_local；恢复后按原 request ID 提交并处理冲突。

## J06 换装和资源安装

端到端场景见 [E2E-06](../architecture/end-to-end-scenario-catalog.md#e2e-06-角色换装与表现恢复)。

用户预览资源包、许可、兼容性和内容等级。资源管理器校验哈希、路径和 manifest，安装到暂存目录，成功加载首帧后切换当前衣装。失败时保留旧模型。

## J07 权限撤回

端到端场景见 [E2E-08](../architecture/end-to-end-scenario-catalog.md#e2e-08-权限撤回与迟到结果)。

用户关闭感知/模型发送/通知/音频等用途权限。Core 增加 permission_version，停止新采集，取消排队请求并丢弃迟到结果；已提交的历史数据按用户选择保留、遗忘或删除。

## J08 故障与恢复

统一降级规则见 [Cross-Module Failure & Recovery Matrix](../architecture/cross-module-failure-and-recovery-matrix.md) 和 [E2E-09](../architecture/end-to-end-scenario-catalog.md#e2e-09-多模块部分故障下的降级陪伴)。

DSH 不可用时显示后端状态，保留输入草稿，不生成伪造回复。Mac 睡眠恢复后重检 DSH、数据库、权限和过期任务；不补播过期动作或主动语音。

## J09 长期陪伴与角色成长

1. 用户与角色进行自由对话或授权的环境观察进入 Core。
2. Core 记录 Experience，明确区分行为主体、被描述主体、时间和 scope。
3. Memory Pipeline 评估是否形成长期记忆；无长期价值时允许 no-op。
4. Reflection 可提出人格、关系和目标候选；Emotion 更新短期动态状态。
5. 各领域独立验证证据、版本、用户编辑、权限和锁定策略。
6. 用户可查看记忆来源、人格差异和关系变化依据；按字段策略确认/拒绝/锁定/纠正。
7. Context Orchestrator 在后续回合使用最新有效投影。
8. 角色的表达风格、动作和主动行为可逐步反映成长，但不强制每次互动产生变化。

成功条件：用户能理解“角色为什么这样记得/表达”；不同认知主体不混淆；每项变化可追溯、可纠正；用户拒绝、沉默或离线不受到关系惩罚；角色不依赖固定剧情推进。

端到端场景见 [E2E-03](../architecture/end-to-end-scenario-catalog.md#e2e-03-长期成长共同经历到人格关系变化)。
