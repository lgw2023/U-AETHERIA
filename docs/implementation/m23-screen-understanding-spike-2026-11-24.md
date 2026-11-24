# M2.3 Screen Understanding · 技术 Spike · 2026-11-24

基线 `824021525c73c9b3ea38b172386da6142f409a81`。生产实现未开始，Spike 整体仍为 **Inconclusive**。在本机取得了自有合成窗口单帧、目标门禁、签名 XPC/FD/Host 句柄和 DSH 附件行为的分项证据。系统 picker 选中/取消、跨进程窗口 TCC 生命周期及合成显示器像素排除仍待验证。首期候选限单窗口，需完成上述单窗口验收及 Founder/隐私审批。显示器模式保持关闭。

环境为 Apple Silicon `arm64`、macOS 26.5.1（25F80）、Xcode 26.6（17F113）、SDK 26.5，部署目标 15.7。通过 `codesign --verify --strict` 验证独立 AppKit 探针的 ad-hoc 和本机 Apple Development 两种签名。XPC 对照使用相同开发签名及双方从签名派生的 code requirement。最终发布身份、Hardened Runtime/entitlement、Helper 打包和 macOS 15.7 实机仍待 OD-033 验证。数值原始结果见[机器可读证据](../../spikes/screen-understanding/evidence-2026-11-24.json)。

## Spike A · ScreenCaptureKit 和 TCC

夹具创建单个 320 × 200 无边框窗口，左右各一块程序生成的纯蓝、纯绿。使用 `SCShareableContent.currentProcess` 获取标识，仅接受自身 PID、bundle ID、已知 Window ID、唯一窗口和窗口型 filter。`SCScreenshotManager.captureImage` 返回后在内存中核对每个像素并释放图像。`SCStreamConfiguration` 显式关闭音频、麦克风、光标和子窗口。探针未创建 SCStream，也没有摄像头调用。SDK 头文件和本机运行时均未公开 `showsMicrophoneControl`、`showsCameraControl`；已修订设计中的属性假设。[Apple picker 配置](https://developer.apple.com/documentation/screencapturekit/sccontentsharingpickerconfiguration) · [Apple 单帧 API](https://developer.apple.com/documentation/screencapturekit/scscreenshotmanager/captureimage%28contentfilter%3Aconfiguration%3Acompletionhandler%3A%29)

| 试验 | 实测结果 |
| --- | --- |
| ad-hoc、Apple Development 自有窗口 | `CGPreflightScreenCaptureAccess == false` 的独立进程都取得一帧自身窗口。320 × 200，256,000 字节 RGBA，蓝、绿各 32,000 像素，其他色 0。采样延迟 41.01 ms、56.46 ms、145.52 ms，探针峰值 RSS 44.07–46.28 MB。 |
| 拒绝路径 | `require-tcc` 在系统授权缺席时退出，采集调用 0。签名变更对照均显示授权缺席。系统主动拒绝、授予、撤回和获准后的重启行为待在隔离 OS 账户或测试机上验证。 |
| picker | 两次开发签名运行均配置 `.singleWindow`、一个 Window ID 和一个 Bundle ID 排除，并调用 `present`。29 秒内无用户选择回执，自行收尾，采集调用 0。实际 `didUpdateWith`、`didCancel` 和 `stream == nil` 的回调组合仍是 Inconclusive。探针已安装观察者，只接受回调所指的夹具窗口。 |
| 请求门禁 | unknown、关闭窗口、过期、撤权、另一个合成窗口均为 0 次采集。另有一次在调用后注入撤权，完成回调到达时丢弃帧，无像素读出。 |

自有窗口路径的验证范围只包括测试进程创建的合成窗。跨应用权限和用户 picker 授权需要独立证据。待验收的 OS 流程应在隔离的测试会话运行 `picker` 模式，先取消并确认 `picker_cancelled`，再选择蓝绿窗口并确认 `nil_stream=true`。随后以最终 Helper 身份分别实测未授权、用户拒绝、授予、重启、撤权和重启后拒绝；确认没有沿用旧的目标、租约或许可版本。

## Spike B · 敏感目标过滤

| 项目 | 证据 |
| --- | --- |
| picker 选项过滤 | `excludedBundleIDs`、`excludedWindowIDs` 可配置；SDK 定义范围为候选选项。picker 未取得回执，真实 UI 排除结果待证。 |
| 回调后门禁 | 同一测试进程的第二个合成窗口、未知目标或已关闭的目标均被拒，截图调用 0。判定只使用 ID、PID、bundle、窗口类型和租约。 |
| 显示器像素过滤 | SDK 26.5 和本机运行时都含 `SCContentFilter(display:excludingApplications:exceptingWindows:)`。此次只有一个实际桌面，未进行显示器截图。实际输出可靠性维持 Inconclusive。 |

后续显示器实验需隔离的合成显示器和两个独立合成 bundle。在同一台合成显示器上绘制可识别的背景和敏感色块，显式选中一台显示器；比较 picker 仅排除候选的输出和重建 display filter 的输出。只有输出中保留预期背景且敏感色块为零，并通过目标变更与缺 ID 的负向用例后，才评审显示器模式。当前单窗口候选仍需 Spike A 和 OD-007/033 的验收。[Apple 显示器滤镜](https://developer.apple.com/documentation/screencapturekit/sccontentfilter/init%28display%3Aexcludingapplications%3Aexceptingwindows%3A%29)

## Spike C · 图像传输与清理

分别生成 640 × 360 和 1,280 × 720 的合成 RGBA 画面。独立 XPC Service 直接处理二进制并返回哈希，用错误接收端 code requirement 实测拒绝。FD 使用私有 Unix socketpair 的 `SCM_RIGHTS`，生成后的图像写入无目录项的临时 FD。Host 对照只返回一次性随机句柄，经 Owner、permission version、generation、单次和 TTL 检查才可在同进程兑换字节。Renderer 侧从未拿到任意文件路径。额外验证现有 M0 `wire.send` 拒绝超过 131,072 字节的合成 JSON，未写入传输层。

| 途径 | 921,600 字节 | 3,686,400 字节 | 生命周期影响 |
| --- | ---: | ---: | --- |
| 开发签名嵌入 XPC | 25.20 ms，服务峰值 RSS 10.11 MB | 2.14 ms，服务峰值 RSS 12.86 MB | 首次含冷启动，第二次为同连接。收发验证签名，另需最终身份和在途撤权实测。 |
| 私有 socket FD | 40.08 ms，接收峰值 RSS 22.90 MB | 37.47 ms，接收峰值 RSS 25.71 MB | 两次均包含子进程启动、写入和哈希。接收者保留的 FD 在原始 FD 关闭后仍可读取。 |
| Host 内存句柄 | 0.44 ms | 1.15 ms | 同进程兑换和哈希，无跨进程延迟可比。元数据 32 字节。适合评审与受控 XPC 组合，须设计接收后缓冲、重启和清理回执。 |

作用域篡改、重放和过期测试拒绝。取消、撤权、睡眠、用户切换和 Host/Core 重启通过注入边界事件验证旧句柄失效；真实电源、会话切换和生产进程中的回调重排序仍需补证。持有 3,686,400 字节匿名 FD 的子进程经真实 `SIGKILL` 退出 `-9`，临时目录残留 0。签名 XPC 和 FD 已验证传输边界，未证明接收者内存可被远程擦除。Python 内存句柄试验也未验证零化。

原图、位置和内容未进入 Event Bus、Core、Memory 或诊断。对一次性的 v7 测试库使用 savepoint 执行设计 SQL，4 个候选表可创建，`foreign_key_check` 为零；回滚后版本仍为 7 且候选表全部移除。设计草案保持原样。冻结时应另验证 processing 状态更新的作用域与授权复验、回填、兼容和归档。没有创建 `provider_processing` grant。

## Spike D · 锁定版 DSH 图像输入

`npm ci --ignore-scripts --prefix m0/runtime` 安装锁定的 `@deepseek-ai/dsh@0.2.2-rc.5`。同版本 `dsh-sdk-protocol/lib/types/types.d.ts` 明确声明 `session/prompt` 接受 `SdkEncodedImageBlock`，由 SDK 进行栅格 MIME 校验并写入其持久 attachment store。`aetheria_m0/adapters.py` 的项目入口只发送 text block。本节仅在隔离临时 DSH_HOME、合成凭据和 `sandbox-exec` 的 loopback 出站限制内测试一个 72 字节、2 × 2 的程序生成 PNG。它用于验证上游 SDK 的正式入参；大图 Base64/产品 IPC 路径维持关闭。

| 路由，仅 loopback | SDK 快照和 mock 结果 |
| --- | --- |
| `deepseek-v4-flash`，项目当前路由 ID | SDK 接受 PNG 并写入持久附件，mock 收到 1 个 Messages 请求、0 个图像 block。 |
| `deepseek-flash`，锁定包声明可接收 image 的候选 ID | SDK 接受 PNG 并写入持久附件。mock 拒绝了 1 次 487 字节 Files API 请求（403），随后收到 1 个携带图像的 Messages 请求，解码后 SHA-256 与 72 字节输入完全相同。 |
| 无效栅格 | 两次测试均得到 RPC `-32603`。隔离 DSH_HOME 退出后均被夹具删除。 |

这条 mock 图像链证实了 SDK 和候选适配层的能力，也暴露了持久附件及 Files API 先行尝试。现有项目路由不能承担屏幕像素。独立 VisionAdapter 可通过明确的二进制边界、接收方和临时生命周期控制避免占用 DSH 会话附件存储。纯本地候选可对合成画面试验 OCR，通用视觉模型还需独立评估授权、模型分发、硬件、延迟和内存；OCR 不涵盖通用图像问答。两条方案仍需决定处理用途、路由、保留和真实运营证据。当前关闭实际 Provider 接入、屏幕图像外发和 Memory 使用。

## 复现

所有输出目录置于工作树之外。以下原生运行使用 macOS 图形会话和本机签名证书。`picker` 模式等待选择自有蓝绿夹具或取消。执行实验的账户和显示器应限定为合成测试环境。普通编译和默认模式仅使用受控的自有窗口。

```sh
umask 077
output=$(mktemp -d)
spikes/screen-understanding/build_window_probe.sh "$output/window" "$APPLE_DEVELOPMENT_IDENTITY"
app="$output/window/AetheriaSyntheticWindowProbe.app"
for mode in own-window require-tcc unknown closed expired revoked revoke-in-flight excluded picker; do
  open -W -n -a "$app" --stdout "$output/$mode.jsonl" --stderr "$output/$mode.stderr" --args "$mode"
done
spikes/screen-understanding/build_xpc_probe.sh "$output/xpc" "$APPLE_DEVELOPMENT_IDENTITY"
open -W -n -a "$output/xpc/AetheriaSyntheticTransportProbe.app" --stdout "$output/xpc.json" --stderr "$output/xpc.stderr"
python3.12 -B spikes/screen-understanding/transport_probe.py > "$output/transport.json"
npm ci --ignore-scripts --prefix m0/runtime
sandbox-exec -p '(version 1)(allow default)(deny network-outbound)(allow network-outbound (remote ip "localhost:*"))' \
  python3.12 -B spikes/screen-understanding/dsh_image_probe.py \
  --node "$(command -v node)" --dsh m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js > "$output/dsh.json"
```

Native 编译、签名验证、LaunchServices 命令、XPC 和两套 Python 探针均退出 0；picker 的一个终态为 timeout，记作未通过验收。XPC 两个尺寸哈希相符，错误签名拒绝通过。DSH 的首个出站 sandbox 配置尝试因把 host 写成字面 IP 而退出 65，改用其支持的 `localhost` 规则后两条 mock 测试通过。JSON 只记录尺寸、时间、状态、计数和合成输入哈希。

## 退出条件与决策影响

- OD-007/033 负责确认是否仅开单窗口、测试隔离安排、签名及系统授权提示。显示器待真实像素排除验证。
- OD-023/024 负责传输选择、收发身份、scope、接收端撤权和代次。现有 XPC 和 FD 通道是 Spike 夹具。
- OD-027/034 负责原图生命周期、临时资源 TTL、崩溃清理和审计数据最小化。保留真实睡眠、用户切换与最终包检测为未验项。
- OD-031 负责真实路由的接收方、条款和生命周期。DSH mock 结果应作为评审证据，维持实际发送关闭。对独立 VisionAdapter 和本地方式继续比较。

上述 OD 保持 Open，相关 ADR 保持现有批准范围。SCR-01 至 SCR-17 继续作为产品验收计划。
