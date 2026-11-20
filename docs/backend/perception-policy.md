# macOS Perception Policy

**状态：Proposed；OS API、采样频率和敏感应用识别方案待 macOS Spike 验证。**

## 1. 能力层级

- L1 Context Metadata：前台 App bundle ID/name、前台状态、idle duration 等低敏元数据。
- L2 User-initiated Screen Understanding：用户明确触发或预先授权的指定窗口/屏幕内容理解。
- L3 Audio/System Capture：不属于首版默认能力；另行 ADR、单独权限与产品批准。

## 2. Permission Grant

每项 grant 记录 permission_id、purpose、data_categories、capture_scope、recipient、retention_policy、permission_version、granted_at、expires_at、revoked_at。以下用途必须分开授权：
- 本地采集；
- 本地保存；
- 发送到指定 AI Provider；
- 提取长期记忆；
- 主动提醒或通知。

授予 L1 不代表授予 L2；授权屏幕理解不代表允许保存原图或建立长期记忆。

## 3. Observation Contract

Observation 包含 observation_id、source、observed_at、received_at、expires_at、permission_version、scope、data_category、minimal_payload_ref。默认仅保留最小化摘要；原始截图使用短期内存/临时资源，不进入通用事件总线。

## 4. Policy Gate

采集前、送往 Provider 前、写入 Memory 前、投递前分别检查：
1. permission status 与 version；
2. 应用/窗口敏感名单和用户临时暂停；
3. 当前用户可见性与角色 scope；
4. observation expiry；
5. Provider recipient 是否在 grant 范围内；
6. 当前 DND/忙碌策略。

敏感窗口检测无法确认时按不采集处理。用户手动指定一次性窗口时，授权 scope 不扩展到其他窗口。

## 5. 撤权传播

撤权事务先递增 permission_version 并标记 grant revoked，再通知 Provider 停止采集、取消队列、清理临时媒体、使旧任务失效。所有迟到结果携带旧 version，Core 必须拒绝。若内容已派生为 Memory，执行用户选择的忘记/删除流程并回执各派生存储。

## 6. 观察节奏与主动行为

L1 采用事件驱动优先，避免固定高频轮询；具体采样频率待实测。短时窗口切换只作为 context metadata，不单独触发模型推理或情绪推断。主动行为由独立 Proactive Engine 判断。

## 7. 验收

覆盖权限分用途、敏感窗口、临时暂停、撤权竞态、迟到截图、Provider 变更、过期 Observation、原始媒体不落盘和用户查看最近观察记录。


## Observation 领域规格

观察对象、状态生命周期、敏感上下文和派生使用规则见 [Observation Domain & Lifecycle](observation-domain-and-lifecycle.md)。用户场景见 [Perception Scenarios](../product/perception-scenarios.md)。
