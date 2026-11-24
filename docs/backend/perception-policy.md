# macOS Perception Policy

**状态：Proposed；OS API、采样频率和敏感应用识别方案待 macOS Spike 验证。**

## 1. 能力层级

- L1 Context Metadata：前台 App bundle ID/name、前台状态、idle duration 等低敏元数据。
- L2 User-initiated Screen Understanding：用户明确触发或预先授权的指定窗口/屏幕内容理解。
- L3 Coarse Input Activity：粗粒度输入活动统计，不记录按键内容；不属于首版默认能力，需独立产品决策和授权。

L1/L2/L3 采用 [ADR-0006](../decisions/0006-perception.md) 和 [Observation Domain & Lifecycle](observation-domain-and-lifecycle.md) 的同一分类。系统音频是独立能力 PER-004，不是 L3；当前为 P2 Proposed，不能因 L3 授权而启用。窗口标题等敏感元数据也不由 App 身份/idle 授权自动包含。

## 2. Permission Grant

每项 grant 记录 permission_id、purpose、data_categories、capture_scope、recipient、retention_policy、permission_version、granted_at、expires_at、revoked_at。以下用途必须分开授权：
- 本地采集；
- 本地保存；
- 发送到指定 AI Provider；
- 提取长期记忆；
- 主动提醒或通知。

授予 L1 不代表授予 L2；授权屏幕理解不代表允许保存原图或建立长期记忆。

## 3. Observation Contract

Observation 包含 observation_id、source、observed_at、received_at、expires_at、permission_version、scope、data_category、minimal_payload_ref。当前用途只接收最小必要的短期投影；持久保存摘要/引用须另行获得对应授权。原始截图使用短期内存或受控临时资源，不进入通用事件总线，也不因生成摘要而默认长期保存。

## 4. Policy Gate

采集前、送往 Provider 前、写入 Memory 前、投递前分别检查：
1. permission status 与 version；
2. 应用/窗口敏感名单和用户临时暂停；
3. 当前用户可见性与角色 scope；
4. observation expiry；
5. Provider recipient 是否在 grant 范围内；
6. 对主动触发的处理和投递检查 DND/忙碌策略；DND 是打扰策略，不代替采集授权，也不自动取消用户当前明确发起的屏幕理解请求。

敏感窗口检测无法确认时按不采集处理。用户手动指定一次性窗口时，授权 scope 不扩展到其他窗口。

## 5. 撤权传播

撤权事务先递增 permission_version 并标记对应 purpose/scope 的 grant revoked，再停止受影响采集/处理、取消队列、清理临时媒体、使相关旧任务失效。属于被撤回授权的迟到结果即使已排队，Core 仍必须拒绝。关闭采集不等于删除全部历史，也不代表历史继续获准外发；已提交 Memory 的保存、模型使用和长期记忆权限分别复核。用户另选忘记/删除时执行相应传播流程并回执各派生存储。

## 6. 观察节奏与主动行为

L1 采用事件驱动优先，避免固定高频轮询；具体采样频率待实测。短时窗口切换只作为 context metadata，不单独触发模型推理或情绪推断。主动行为由独立 Proactive Engine 判断。

## 7. 验收

覆盖权限分用途、敏感窗口、临时暂停、撤权竞态、迟到截图、Provider 变更、过期 Observation、原始媒体不默认长期保存及临时资源清理、用户查看最近观察记录。


## Observation 领域规格

观察对象、状态生命周期、敏感上下文和派生使用规则见 [Observation Domain & Lifecycle](observation-domain-and-lifecycle.md)。用户场景见 [Perception Scenarios](../product/perception-scenarios.md)。

## M2.2 本机 L1 预览

M2.2 的逐类 grant 由 Core 版本化，AppKit 设置负责接收用户操作。空闲类别可独立运行。应用排除依赖额外应用授权，窗口类别依赖明确的窗口标识和系统 AX 权限。 [M2.2 工程记录](../implementation/m22-macos-perception.md)

## M2.3 L2 单次屏幕采集（Proposed）

L2 仅响应用户主动操作。使用系统 picker 选择一个窗口或一个显示器，并在目标确认后取得一帧。不得复用 L1 grant，不得在后台持续采集。系统 Screen Recording/TCC 状态和产品 local_capture grant 分开检查。

Provider 发送前必须有独立、单次、绑定 provider_id / endpoint / model route version 的 provider_processing grant。原图持久保存默认关闭；保存摘要、Memory extraction 和 Proactive use 各自独立授权。显示器 filter 若不能可靠排除用户敏感应用，则关闭显示器模式，回退到单窗口。目标身份 unknown、过期或 generation 不匹配时 fail closed。

M2.2 v7 的 perception_grants 固定 local_capture/local_core 且每个类别唯一，不足以表达 L2 的多 purpose/recipient。M2.3 需评审 v8 通用授权结构；不直接扩大 v7 表语义。详见 [Screen Capture Policy](screen-capture-policy.md) 与 [M2.3 设计评审](../implementation/m23-screen-understanding-design.md)。
