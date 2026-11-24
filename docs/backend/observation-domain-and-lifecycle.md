# Observation Domain & Lifecycle

**Module:** MOD-11 · **状态：Proposed domain specification**  
**关联：** ADR-0006、ADR-0011、ADR-0013；PER-001、PER-002；Permission、Memory、Context、Proactive。

## 1. 目标

定义 macOS 环境观察事件的来源、范围、授权、临时处理和派生数据生命周期。观察是有限的环境信号，不是对用户心理、意图或困难的直接事实判断。

## 2. 能力类别

| 类别 | 示例 | 允许用途 | 默认边界 |
|---|---|---|---|
| L1 App Context | 前台 App 身份、前后台变化 | 当前上下文、用户授权的场景判断 | 不读取屏幕像素、不推断用户情绪 |
| L1 Idle Context | 距上次活动的粗粒度空闲状态 | 休息提醒/忙碌状态参考 | 不记录精确键鼠轨迹 |
| L1 Window Metadata | 窗口所属 App、用户允许的有限元数据 | 识别当前工作上下文 | 标题可能含敏感内容，必须可单独关闭/过滤 |
| L2 Screen Understanding | 用户明确选择的窗口/屏幕截图 | 当前请求或明确授权范围内的理解 | 不默认持续截图、不默认保存原图 |
| L3 Coarse Input Activity | 粗粒度输入活动统计（不含按键内容） | 当前不属于首版默认能力 | 需独立 ADR、单独授权和产品批准 |

系统音频采集是独立的 PER-004（P2 Proposed），不等同于 ADR-0006 中提出的 L3 粗粒度输入活动统计；当前不纳入首版默认能力。功能范围和优先级统一由 [Feature Catalog](../product/feature-catalog.md) 维护。

L1 授权不包含 L2；允许读取 App 名称不代表允许读取窗口标题；一次性分享不转为持续观察。L3 不属于当前 P0 默认能力；不得把粗粒度活动统计实现为原始键击/文本记录。

## 3. Observation 结构

Observation 建议包含：
- observation_id、owner_id、host_installation_id、character_id（可为空，若尚未指定角色）；
- source_provider、source_type、source_instance；
- observed_at、received_at、expires_at；
- capture_scope、window/app reference、data_category；
- permission_id、permission_version、purpose、recipient；
- minimal_payload_ref、content_hash（适用时）；
- sensitivity、visibility_scope、processing_status；
- derived_from、retention_policy_id。

原始内容与摘要分开引用；不要把截图二进制或窗口全文直接广播到通用 Event Bus。

## 4. 观察状态

Requested → Permission Checked → Captured → Processing → Accepted / Suppressed / Rejected → Expired / Cleanup Completed。

- Permission Denied：未开始采集。
- Sensitive Suppressed：命中敏感应用/窗口或无法确认。
- Expired：超出使用时限，不再进入新请求。
- Revoked：权限版本失效，所有迟到结果拒绝。
- Cleanup Pending：临时媒体或派生数据尚有清理任务。
- Failed：Provider 错误；不能伪装为“没有观察到变化”。

## 5. 敏感上下文处理

用户可维护敏感 App/窗口排除清单。系统识别为 unknown、排除规则不可用或 scope 不清时，屏幕内容按不采集处理。用户可以手动选择一次性窗口，但只能覆盖本次、指定范围和用途。

窗口标题、文件名、URL、通知内容可能含敏感信息；应按独立 data_category 处理。默认优先使用 App 身份和低敏状态，不为“更聪明”而自动扩展采集范围。

## 6. 处理与派生

Observation 可以用于当前对话、生成临时摘要、形成 MemoryCandidate 或触发 Proactive Candidate，但这些用途分别检查：
- 是否允许当前 Provider 读取；
- 是否允许保存摘要/引用；
- 是否允许提取长期记忆；
- 是否允许主动行为使用；
- 当前角色和 scope 是否匹配。

原始截图/录音不因生成摘要而自动长期保存。Observation 过期不必自动删除用户明确保存的 Memory，但 Memory 必须保留合法来源和授权链。撤回某一用途授权会阻断该用途并使相关候选失效；是否继续保留已提交历史、允许其用于模型/记忆，分别按当前授权判断。Forget/Delete 是独立的用户操作，不从“关闭采集”自动推导。

## 7. 撤权与竞态

撤权先递增 permission_version，再停止受影响用途的 Provider、取消相关队列、清理临时媒体并标记相关旧 Observation 无效。每个异步边界（采集完成、发送 Provider、候选提交、Context 注入、主动投递）都重新验证当前目的、范围和版本。旧版本结果不能因为已经进入队列而继续使用；未受影响的独立授权不会因此扩展或被隐式授予。

## 8. 验收

L1 不读取像素；L2 每次采集必须有适用的一次性或明确受限预授权；窗口敏感状态 unknown 时不采集；撤权后相关迟到结果不进入 Provider/Memory/Context/Delivery；Observation 到期不再被新回合使用；原始媒体不默认长期保存，受控临时资源按策略清理；用户可查看最近观察来源和用途。

## M2.2 本机 L1 预览

M2.2 本机观察携带 Owner、Installation、来源、类别、作用域、双时间戳、有效期、grant ID 和版本、用途、接收方、敏感度及处理状态。Core 仅保留有上限的内存缓存，暂停、撤权与 Helper 重新绑定会清除对应样本。 [M2.2 工程记录](../implementation/m22-macos-perception.md)

收到系统入睡或登录会话退出前台的通知时，Core 清除该类别的观察并封存当前 Helper 租约。唤醒或会话重新激活后，Host 重新向 Core 核对有效授权并申请新租约。跨越这段时间的旧回调即使带有更新的时间戳，也无法重新填充缓存。

## M2.3 L2 Screen Image Lifecycle（Proposed）

屏幕图像是独立于 L1 App/Idle/Window Metadata 的高敏 Observation。一次请求只绑定一个 capture_id、一个 Owner/Character/Conversation/Turn scope、一个系统 picker 目标、一个 capture_generation 和短有效期。目标 ID 仅在本次内存请求中使用，不作为长期身份。

建议状态：Requested → Permission Checked → Picker Presented → Target Selected → Capturing → Captured → Awaiting Provider Approval → Sending → Processing → Result Ready → Cleanup Completed；取消、拒绝、过期、撤权和失败为独立终态/中间状态。Provider 上传前必须再次检查 recipient-specific grant。已上传后撤权需标记真实外发状态、尽力取消后续处理并丢弃迟到结果。

原图默认只驻留易失性资源；数据库只可保存必要的请求/清理回执元数据，不保存图像字节或用户路径。保存原图、保存摘要、Memory extraction 和 Proactive use 分别授权。详情见 [M2.3 design](../implementation/m23-screen-understanding-design.md)。
