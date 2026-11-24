# PER-002 用户授权的屏幕理解

- **Status:** Committed direction
- **Priority:** P0
- **Platform:** macOS
- **ADR:** 0006、0011、0013、0015
- **UI:** Permission Center、Pet Window 感知指示、一次性屏幕理解入口

## 1. 目标

在用户明确授权的范围内，对指定窗口/屏幕内容进行一次性或受限上下文理解，为当前对话或用户明确请求提供上下文。PER-002 不等同于持续录屏，也不等同于默认保存截图。

## 2. 授权维度

分别检查：
- 本次屏幕采集；
- 本地临时处理；
- 发送给当前指定 Provider；
- 保存摘要或来源引用；
- 从内容提取长期记忆；
- 后续主动行为使用该观察结果。

授权必须有 scope、purpose、recipient、permission_version 和有效期。一次性用户分享不自动扩展到其他窗口或未来会话。

## 3. 处理流程

User Initiated/Explicitly Granted → OS Permission Check → Sensitive Window Gate → Capture → Temporary Processing → Minimal Summary/Reference → Core Validation → Optional DSH Context → Expiry/Cleanup。

原始图像默认只存在短期内存或受控临时资源；未授权时不保存、不外发、不进入 DSH。敏感窗口识别结果 unknown 时默认不采集。

当前屏幕、指定窗口和限定裁剪共用同一按需理解入口。采集请求绑定目标、有效期、权限版本、回合及唯一采集方。Host 仅接收匹配采集方与请求的回执。多个聊天窗口可以展示同一状态，采集权由 Host 绑定给实际持有系统能力的连接。

## 4. 撤权与迟到结果

撤权先递增 permission_version，停止 Provider、取消队列、清理临时资源。Core 在 Provider 回调、Provider 请求发送、Memory 提交和主动投递前分别验证版本。旧版本结果直接丢弃并记录最小诊断。

## 5. 接口边界

采集启动/停止通过内部 Perception IPC command；观察摘要通过 Observation event/受控引用进入 Core。公共 REST API 不提供任意屏幕路径或任意文件上传能力。当前 Command Registry 中的 `perception.observation.start` / `perception.observation.stop` 是协议提案，需与最终平台实现对齐，不另用未注册的 `observation.start/stop` 作为协议名。

## 6. UI 状态

Not Authorized、Ready for One-time Share、Capturing、Processing、Shared with Provider、Saved Summary、Expired、Revoked、Cleanup Pending。用户必须能查看最近观察记录、接收方和保留状态。

工作／娱乐情境提示使用单独偏好。关闭时即时撤下已显示和排队的情境提示。手动屏幕理解仍依据独立授予的授权和当前范围执行。

## 7. 验收

- L1 元数据授权不能读取屏幕像素。
- 一次性屏幕分享不会默认变成持续观察。
- 敏感窗口识别为 unknown 时不采集。
- Provider recipient 不匹配时不外发。
- 撤权后迟到截图/摘要不能进入 DSH、Memory 或 Delivery。
- 原始图像按策略清理；UI 不显示未完成清理为已完成。
- 聊天镜像窗口先返回时，Host 仍等待唯一采集方的有效回执。权限撤回或请求跨回合后，采集方的迟到回执同样失效。见 [E2E-T27](../../quality/end-to-end-acceptance-matrix.md#neko-定制衍生用例)。


## 场景规格

本次屏幕分享的用户场景、敏感窗口边界和不可扩展授权规则见 [Perception Scenarios](../perception-scenarios.md) 与 [Observation Domain & Lifecycle](../../backend/observation-domain-and-lifecycle.md)。

## M2.3 设计评审补充（Proposed）

首期采用用户主动发起的单次屏幕理解：系统 picker 选择一个窗口或一台显示器，ScreenCaptureKit 获取单帧；裁剪如开放，仅在本机内存完成。不得建立后台持续录屏或周期截图。

Screen Recording/TCC、一次性 local_capture、指定 Vision Provider 的 provider_processing、原图 local_storage、摘要保存、memory_extraction 和 proactive_use 是不同授权。默认不保存原图、不外发、不自动提取记忆。L1 四类 grant 不包含 L2 屏幕像素权限。

推荐技术与安全规则见 [M2.3 设计与授权评审](../../implementation/m23-screen-understanding-design.md) 和 [Screen Capture Policy](../../backend/screen-capture-policy.md)。本节为设计提案，Provider、保留期限、目标模式和协议仍待 Founder 审批及 Spike 验证。
