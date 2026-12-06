# D7 M2.3 · macOS Screen Understanding：设计与授权评审

**状态：Proposed / Design Review。本文只定义候选产品与工程契约，不代表 Founder 已批准、技术已验证或功能已实现。**
**基线：** main = a51cd3b38ce0f7a8a34c48030477bd81cf2970f2；M2.2 L1 已合并，M2.3 不改变现有 L1 行为。

## 1. 目标与非目标

M2.3 为用户提供一次明确发起、目标明确、用途可追踪的屏幕理解能力。用户选择一个窗口或一个显示器，系统只取得单帧图像；只有在另行允许指定 Vision Provider 处理后，才发送图像。

首期不做持续录屏、后台周期截图、自动观察、键盘/鼠标内容采集、系统音频、摄像头、自动记忆提取、主动投递或 iPhone 屏幕采集。L1 的前台 App、Idle、Window Metadata 和 Window Title grant 不包含任何屏幕像素权限。

## 2. 建议的首期产品范围

| 能力 | M2.3 建议 | 授权边界 |
|---|---|---|
| 单个窗口 | 首选目标；通过 macOS 原生选择器选择 | 本次请求、单帧 |
| 单个显示器 | 用户明确选择；不得默认捕获全部显示器 | 本次请求、单帧 |
| 裁剪区域 | 选定窗口/显示器后在内存中裁剪；只允许裁剪结果进入后续处理 | 不扩大原始采集目标；原始帧随后销毁 |
| 多窗口/全桌面录制 | 不支持 | 不提供持续流 |
| 本机临时预处理 | 解码、尺寸调整、裁剪、格式转换、哈希和有效性检查 | 随本次采集授权；不构成语义推理或持久保存 |
| 外部模型理解 | 通过独立 VisionAdapter；每次发送前确认具体接收方 | 单次、recipient-specific provider_processing grant |
| 保存原图 | M2.3 默认不实现持久保存 | 需要独立 local_storage grant、保留策略和删除回执 |
| 保存摘要/记忆 | 不自动保存；用户明确操作后再进入对应流程 | summary storage 与 memory_extraction 分开授权 |
| 主动使用 | 不进入 M2.3 | proactive_use 保持关闭 |

**建议默认：** 首先实现单窗口单帧；显示器单帧在过滤能力通过 Spike 后开放；裁剪只在内存中进行。任何无法确认目标身份或无法应用敏感排除规则的情况均拒绝采集。

## 3. 授权模型

macOS Screen Recording/TCC、系统选择器中的目标选择、U-AETHERIA 产品用途 grant、Provider 配置和互动 Consent 是不同状态，不得互相替代。

| 授权/状态 | 作用 | M2.3 默认 |
|---|---|---|
| OS Screen Recording | macOS 是否允许当前签名身份使用屏幕采集能力 | 未授权不采集；只在用户主动发起时检查/请求 |
| local_capture | 允许本次从用户选定目标取得单帧图像 | 一次性、短有效期、绑定 capture_id |
| local ephemeral processing | 本机短时解码、裁剪、缩放和编码 | 随本次 capture 流程披露；不落盘 |
| provider_processing | 允许将本次图像发送给指定 Vision Provider | 默认关闭；每次确认接收方 |
| local_storage / raw image | 保存原始截图 | 默认关闭；M2.3 首期不实现 |
| local_storage / summary | 保存派生摘要或引用 | 独立选择；不自动晋升 Memory |
| memory_extraction | 从结果形成长期记忆候选 | 默认关闭，另行确认 |
| proactive_use | 让观察结果参与主动行为 | M2.3 不开放 |

local_capture grant 只允许一次捕获及必要的易失性预处理（解码、裁剪、缩放、编码和有效性检查）；这些步骤不做语义推理，也不另行保存。图像语义推理由本次获准的云端 Vision Provider 执行，遵循 [ADR-0016](../decisions/0016-model-routing-and-context.md)。local_capture 不代表允许 Provider 处理、原图保存、摘要持久化、记忆提取或主动使用。Provider grant 必须绑定 provider_id、endpoint/region（可知时）、model/route version、数据类别、purpose、capture_id 和有效期。接收方、路由或数据类别变化时重新取得选择。

用户明确请求“看一下”并不代表授权将图像发送给某个模型。用户可以取消系统选择器，或只完成本机单帧预览而不外发。

## 4. 推荐 macOS 技术路线

候选 API：

1. **SCContentSharingPicker**：使用系统提供的 picker，让用户选择窗口或显示器；不自建可任意扩张范围的桌面选择器。
2. **SCContentSharingPickerConfiguration**：限制允许的选择模式，配置 excludedBundleIDs / excludedWindowIDs（它们用于 picker 选择排除），设置 allowsChangingSelectedContent=false。当前公开 SDK 没有 picker 麦克风/摄像头开关，音频及麦克风输出由采集配置关闭，采集链路不使用摄像头。
3. **SCContentSharingPickerObserver**：通过共享系统 picker 的 present() 展示无活动选择的 picker；didUpdateWith 回调返回 SCContentFilter（stream 参数可能为 nil），didCancelFor 处理用户取消。picker exclusions 只限制可选项，不替代最终目标校验。
4. **SCShareableContent / SCContentFilter**：取得可共享对象并把采集限制到所选目标；显示器模式必须另用 SCContentFilter(display:excludingApplications:exceptingWindows:) 从实际输出中排除敏感应用窗口，不能把 picker exclusions 误当作显示器内容过滤。只读取验证目标所必需的元数据，不顺便收集窗口标题。
5. **SCScreenshotManager.captureImage**：将 picker 返回并二次校验的 SCContentFilter 与 SCStreamConfiguration 交给 captureImage，一次取得 CGImage。此 API 接收 filter/config，不要求本项目启动 SCStream 或添加 SCRecordingOutput；本项目是否能在目标 macOS 版本上以 picker 的 nil-stream 回调直接执行单帧捕获，仍列为 Spike A 必测项。
6. **SCStreamConfiguration**：显式关闭 capturesAudio 和 captureMicrophone；摄像头不进入该链路。

Apple 官方资料：
- [ScreenCaptureKit framework](https://developer.apple.com/documentation/screencapturekit)
- [Capturing screen content in macOS](https://developer.apple.com/documentation/screencapturekit/capturing-screen-content-in-macos)
- [SCContentSharingPicker](https://developer.apple.com/documentation/screencapturekit/sccontentsharingpicker)
- [SCContentSharingPickerConfiguration](https://developer.apple.com/documentation/screencapturekit/sccontentsharingpickerconfiguration)
- [SCContentSharingPickerObserver](https://developer.apple.com/documentation/screencapturekit/sccontentsharingpickerobserver)
- [SCContentFilter excluding applications](https://developer.apple.com/documentation/screencapturekit/sccontentfilter/init%28display%3Aexcludingapplications%3Aexceptingwindows%3A%29)
- [SCScreenshotManager.captureImage](https://developer.apple.com/documentation/screencapturekit/scscreenshotmanager/captureimage%28contentfilter%3Aconfiguration%3Acompletionhandler%3A%29)

Apple 的 macOS 示例说明首次使用会触发 Screen Recording 权限流程，并指出授予后可能需要重启应用才能启用采集。M2.3 必须在最终签名身份、Helper 形态和实际打包产物上验证，不得把示例行为当成已验证的本项目行为。

## 5. 敏感目标与 fail-closed 规则

- 在系统 picker 中排除 U-AETHERIA 自身窗口、设置窗口和用户明确排除的 Bundle ID / Window ID。picker exclusion 只限制可选目标，不自动从已选显示器的像素中剔除这些应用。
- picker 返回后再次验证所选目标的类型、Bundle ID、Window ID、当前授权版本和排除规则；不能只依赖 UI 选择结果。显示器模式另用 SCContentFilter 的 excludingApplications / exceptingWindows 过滤实际输出。
- Bundle ID、窗口身份或目标范围为 unknown 时不采集。
- 目标在选择后关闭、改变身份、失去有效租约或权限版本变化时取消本次请求。
- 单窗口模式只允许所选窗口。显示器模式只允许用户选中的一个显示器，并需验证排除应用能否从显示器 filter 中可靠剔除。
- 如果显示器模式无法可靠排除已知敏感应用，首期关闭显示器模式，回退到单窗口选择；不得让模型自行“忽略”敏感内容。
- 不把 L1 Window Title grant 当成截图 grant；不因捕获图像而额外读取 AXTitle、URL、文件名或通知内容。
- 受保护内容、空白帧或采集失败应显示 unavailable/unsupported，不解释为“屏幕没有内容”。

## 6. 进程与数据流

候选链路：

User Action → Core 创建一次性 CaptureRequest → Host Capture Broker 校验授权 → 原生系统 picker → ScreenCaptureKit Helper 单帧捕获 → Host 管理的易失性 Artifact → Core 再验授权 → 用户确认 Vision Provider → VisionAdapter → Core 校验当前 turn / permission version → 交付文字结果 → 清理原图。

职责：
- Renderer 只发起用户意图、显示状态和结果；不直接读取屏幕、不接触 TCC 凭据或原图路径。
- Core 是授权、角色/对话 scope、request generation、过期和最终使用门禁的权威。
- Host 是唯一 Capture Broker，绑定实际持有 picker/filter 的进程和单次请求。
- ScreenCaptureKit Helper 只拥有单帧采集能力；不访问 DSH、Memory 或 Proactive。
- VisionAdapter 只在 provider_processing grant 有效时读取对应 capture artifact；不直接修改 Memory/Persona/Relationship。
- 多个聊天/桌宠窗口可以镜像同一状态，但同一个 capture_id 只能有一个 capture owner，不能重复捕获或重复上传。

图像二进制不得放进通用 Event Bus、普通 JSON IPC 帧、SQLite、日志、崩溃转储或诊断包。当前 M0 IPC 有 128 KiB 帧上限，不能用 Base64 绕过。候选传输是 Host 管理的短期资源句柄、受限 XPC 或受控文件描述符；必须由 Spike 选择并验证。UI 不接受任意本机路径。

## 7. 候选领域对象

**CaptureRequest**：capture_id、request_id、owner_id、character_id、conversation_id、turn_id、capture_generation、initiated_by、capture_permission_id/version、allowed_target_modes、created_at、expires_at、state。

**CaptureTarget（仅本次内存对象）**：target_kind、opaque_target_id、bundle_id、window_id、display_id。窗口标题不默认读取；目标 ID 不作为长期身份或跨请求授权。

**CaptureArtifact（仅易失性内容）**：artifact_id、capture_id、media_type、pixel_width、pixel_height、byte_count、content_hash、created_at、expires_at、cleanup_state。数据库只允许存必要元数据，不存图像字节、用户路径或可复用的长期文件 URL。

**VisionProcessingRequest**：processing_id、capture_id、provider_id、route_version、provider_permission_id/version、data_categories、created_at、expires_at、provider_request_state、result_disposition。

候选内部命令：perception.capture.request、perception.capture.cancel、perception.vision.process、perception.vision.cancel。候选状态事件只传 capture_id、state、reason_code、generation 和时间，不传图像。上述名称尚未加入 Canonical Registry，须完成命令/事件 schema、幂等、回执和权限审查后才可冻结；不新增公共 REST 上传端点。

## 8. 数据库演进

M2.2 v7 的 perception_grants 固定 purpose=local_capture、recipient=local_core，并以 owner_id + data_category 唯一；它足以支持 L1，但不能表达同一 screen_image 的多个 purpose、不同 recipient 和一次性 capture scope。不得直接把 v7 表语义悄悄扩大。

建议评审 v8 通用 purpose-scoped authorization 表，并增加 capture request / artifact metadata / provider processing receipt。候选 SQL 明确了 Owner/Character/Conversation/Turn 复合 scope、一次性 capture/provider grant 的 purpose、recipient、request_id 和 version 关联，并以触发器防止跨 scope 或错误 recipient 引用。现有 L1 grant 必须保留原 permission_id、version、status 和 expires_at；迁移需原地升级、故障回滚、并发版本冲突和旧回调测试。候选 SQL 见 [screen-understanding-schema-draft.sql](../database/screen-understanding-schema-draft.sql)。该文件是设计草案，不是可执行 migration。

## 9. 过期、撤权与清理

1. 在采集前、picker 返回后、capture 完成后、Provider 发送前、Provider 响应后、写入 Conversation/Memory 前和最终 Delivery 前分别检查 grant、scope、generation 与 expires_at。
2. 撤权先提交新版本/撤销状态，再停止 Helper、取消队列和请求、使 artifact handle 失效；清理完成前 UI 显示 Cleanup Pending。
3. 撤权前未发送 Provider 的图像必须保持零外发。若 Provider 已经接收图像，尽力取消后续处理并丢弃迟到结果，但不能宣称已收回外部副本；需记录是否已发送、接收方和可用清理状态。
4. 原图默认只存在短期内存或 Host 私有临时资源；成功、失败、取消、过期、睡眠、用户切换、Host/Core/Helper 重启和崩溃恢复均需清理。启动时清理遗留临时文件。
5. 对话中显示的模型文字答复沿用对话历史规则；将摘要保存为 Memory、保存原图或让结果参与主动行为均需单独授权。
6. OD-027 未批准前不定义永久原图保留期限，不把临时资源清理承诺写成永久删除保证。

## 10. UI 状态与文案要点

状态：Not Authorized、System Permission Required、Ready for One-time Share、Picker Presented、Capturing、Captured Locally、Awaiting Provider Approval、Sending to Provider、Processing、Result Ready、Cancelled、Expired、Revoked、Cleanup Pending、Provider Unavailable、Restart Required。

每次操作清楚展示：
- 本次选中的窗口或显示器范围；
- 只捕获一帧，不持续观察；
- 本机临时处理内容；
- 是否发送、发送给哪个 Provider、数据类别及已知区域/保留条款；
- 原图是否保存（默认否）；
- 当前请求何时过期、如何取消。

Settings 展示 Screen Recording OS 权限与产品用途授权两种状态；OS 权限通过不代表产品 grant 有效。Pet Window 可以提供“看一下屏幕”入口，但必须跳转到同一 Chat/Capture 流程，不得在后台自动捕获。

## 11. M2.3 验收计划（均为 Planned，非已通过）

- 新安装默认没有屏幕采集 Helper；没有用户动作和一次性 grant 时 capture count = 0。
- TCC denied / unavailable 时不采集，手动文字聊天仍可用。
- 用户取消 picker 后不生成图像、不发 Provider 请求。
- 单窗口只捕获选中窗口；显示器模式只捕获选中显示器，不默认全桌面。
- 自身窗口和排除目标不能被选中或在回调后绕过排除规则。
- unknown Bundle ID / Window ID、目标变化、过期、权限版本冲突均 fail closed。
- 一次请求只生成一帧；没有持续 SCStream、SCRecordingOutput 或后台周期采集。
- 音频、麦克风和摄像头能力关闭。
- 没有 provider_processing grant 时网络上传次数为零；provider / endpoint / model / region 变化使旧 grant 失效。
- 撤权发生在上传前时零外发；上传中撤权后尽力取消、丢弃响应并保留真实外发状态。
- SQLite、Event Bus、日志、诊断包和备份均无原始图像字节或路径。
- 原图不持久化；成功、失败、取消、过期、崩溃、重启和用户切换后均验证清理。
- 同一 capture_id 多窗口并发时只有一个 capture owner 和一次 provider request。
- Conversation/Memory/Proactive 只接收经当前 scope 与 purpose 再次校验的结果。
- 测量捕获延迟、像素尺寸、压缩字节数、峰值 RSS、CPU、上传字节数、端到端延迟和清理耗时；先建立实测基线，不预填生产阈值。

## 12. 必须完成的技术 Spike

A. **ScreenCaptureKit / TCC**：系统 picker 回调、picker filter 与 SCScreenshotManager 单帧 API 的组合、单窗口/显示器 filter、显示器 excludingApplications 实际像素排除、拒绝/撤销/重启、签名身份、macOS 15.7 实机和多显示器。picker 选择排除与输出内容排除分别验证。

B. **敏感目标过滤**：excludedBundleIDs / excludedWindowIDs、显示器 filter 排除、unknown target、受保护内容、目标在 picker 后变化；证明失败时不会采集。

C. **图像传输与清理**：ScreenCaptureKit Helper 到 Host/Core 的大图像传输；比较 XPC、FD 和 Host 私有临时资源句柄；不使用 Base64 JSON；崩溃和重启后无残留。

D. **Vision 路由**：验证当前锁定 DSH SDK 是否有正式图像 content block、支持的模型和附件生命周期。当前 DSHAdapter 只提交 text block，尚无已验证图片路径。若 DSH 缺少图像能力，则评估独立 VisionAdapter 接入按用途授权的云端视觉 API。实施阶段另行确认具体服务和图像路由。

## 13. Founder / 隐私评审清单

- 首期是否批准单窗口与单显示器；是否先只开放单窗口。
- 显示器采集遇到排除应用时，是否要求可靠剔除，否则关闭该模式。
- 裁剪是否进入首期；是否只允许内存裁剪结果发送。
- 是否明确禁止 M2.3 保存原始截图；建议首期禁止。
- Vision Provider 是否逐次确认；建议每次明确显示接收方并确认。
- 对话答复是否按现有历史策略保存；Memory extraction 是否保持独立关闭。
- Provider 端保留/训练/区域未知时是否禁止发送；建议未知信息明确展示并由用户选择，不宣称 Local-only。
- Screen Recording 权限的最低 macOS 版本、签名身份和重启提示。
- 原图临时资源的 TTL、最大尺寸/字节数、崩溃清理和审计保留。

## 14. 关联未决事项与实施门槛

OD-007：L2 单次屏幕授权、敏感窗口/显示器过滤、目标范围和授权文案。  
OD-027：原图、派生摘要、临时文件、清理水位、备份与恢复。  
OD-031：实际 Vision Provider、endpoint、region、保留、训练和子处理方。  
OD-033：Screen Recording TCC、签名、entitlements、权限用途说明和发行隐私声明。  
OD-034：审计元数据、图像是否进入诊断、崩溃转储与本地日志保留。  
OD-023 / OD-024：内部 IPC/Command/Event schema、图像传输与进程身份。

**本设计 PR 不关闭上述 OD，不冻结 API/DB/IPC，不实现采集代码。** Founder 批准产品边界、授权矩阵和 Provider 路由，并取得必要 Spike 证据后，才进入 M2.3 实现 PR。

本机合成窗口、传输及 DSH 附件的分项结果见 [2026-11-24 技术 Spike](m23-screen-understanding-spike-2026-11-24.md)。用户 picker、实际目标 OS 与屏幕过滤仍需验收。
