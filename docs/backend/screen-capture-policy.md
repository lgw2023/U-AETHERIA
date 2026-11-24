# macOS Screen Capture Policy（M2.3）

**状态：Proposed；只用于 M2.3 设计与授权评审，不是运行时授权或已实现策略。**
关联：ADR-0006、ADR-0011；PER-002；OD-007、OD-027、OD-031、OD-033、OD-034。

## 1. Default deny

屏幕像素属于 L2 高敏数据。普通 Host、M2.2 L1 Helper 和 Renderer 默认没有屏幕采集能力。每次 capture 必须由用户明确发起，绑定一个 capture_id、一个角色/对话/回合 scope、一个目标和一个短有效期。L1 grant 不可复用为 L2 grant。

M2.3 首期只支持一次性单帧；禁止持续 SCStream、录制、后台周期截图、自动触发和跨回合复用。

## 2. System selection and TCC

使用 ScreenCaptureKit 系统 picker。只允许明确批准的 window/display picker modes；将用户排除的 Bundle ID / Window ID 和 U-AETHERIA 自身窗口加入 picker exclusions，设置 allowsChangingSelectedContent=false，并在回调后再次检查目标。音频和麦克风以采集配置为边界，采集链路不使用摄像头。picker exclusions 只限制用户可选的 picker 项；显示器采集还必须通过 SCContentFilter(display:excludingApplications:exceptingWindows:) 排除敏感应用窗口。OS Screen Recording/TCC 状态与产品 local_capture grant 分开显示。不要在启动时请求 TCC；仅在用户启动一次屏幕理解时检查/请求。

## 3. Target and sensitivity

目标身份 unknown、scope 不明确、目标已关闭/变化、Bundle ID 被排除、grant 过期或 generation 不匹配时，拒绝采集。显示器捕获必须只包含用户选定的一台显示器；若无法可靠应用敏感应用排除项，则不开放该模式。不要把窗口标题、URL、文件名、通知或 AX 文本顺带采集。

## 4. Image and processing boundary

SCScreenshotManager 单帧图像只进入 Host 管理的易失性 artifact。原图不进入 SQLite、Event Bus、DSH 文本、日志、诊断、崩溃转储或备份。UI 只拿 opaque artifact/status，不拿本机路径。不得用 Base64 把图像塞入有界 JSON IPC。

本机临时预处理只包括必要的解码、缩放、裁剪、编码和有效性检查；这不代表已有本地视觉理解能力。Vision Provider 处理需要独立、单次、recipient-specific provider_processing grant。

## 5. Storage, memory and proactive

原图持久保存默认关闭，M2.3 首期建议不实现。保存原图、保存摘要、从摘要提取 Memory、让结果参与 Proactive 各自独立授权。模型答复按普通 Conversation 的既有保存策略处理；不得因此保存原图或自动创建 Memory Candidate。

## 6. Revocation and cleanup

在采集前、采集回调后、Provider 发送前、Provider 响应后、Memory/Context/Delivery 使用前重新验证 scope、permission version、recipient、generation 和 expiry。撤权先提升版本并撤销状态，再取消 Helper/队列/Provider 请求、使 artifact 失效并清理临时资源。Provider 已接收的数据不能声称已收回；如已发送，必须显示实际状态，丢弃迟到结果。

## 7. Audio and other capture

capturesAudio=false、captureMicrophone=false；单帧 API 路径不使用摄像头，不采集系统音频或原始输入。PER-004 / L3 不因 M2.3 获得授权。

## 8. Technical verification references

- [SCContentSharingPickerConfiguration](https://developer.apple.com/documentation/screencapturekit/sccontentsharingpickerconfiguration)：picker modes 与 excluded Bundle ID / Window ID。
- [SCContentFilter excludingApplications](https://developer.apple.com/documentation/screencapturekit/sccontentfilter/init%28display%3Aexcludingapplications%3Aexceptingwindows%3A%29)：显示器输出中的应用窗口排除。
- [SCScreenshotManager.captureImage](https://developer.apple.com/documentation/screencapturekit/scscreenshotmanager/captureimage%28contentfilter%3Aconfiguration%3Acompletionhandler%3A%29)：单帧图像 API。

picker 的 present() / didUpdateWith 回调、stream=nil 时的 SCContentFilter，以及 SCScreenshotManager.captureImage(contentFilter:configuration:) 单帧路径仍需 M2.3 Spike 实测；不得为了接入 picker 而默认启动持续 SCStream 或 SCRecordingOutput。

## 9. Failures and observability

TCC denied、picker cancelled、target unknown、provider unavailable、expired、revoked、cleanup pending 必须是不同状态。诊断只保留 request ID、状态、reason code、尺寸/字节数和时间，不保存图像、标题、URL、文件名或 prompt。

[本机合成 Spike](../implementation/m23-screen-understanding-spike-2026-11-24.md) 记录公开 API 界面、实测和剩余验证。
