# M2.3 Spike 第二轮 · 签名 XPC 与系统 Picker 台架

2026-11-24，基线 `1dd01dfbc7b5b2185fd7b31609d450b4edf419b4`。[Issue #40](https://github.com/lgw2023/U-AETHERIA/issues/40) · [第一轮 A–D](m23-screen-understanding-spike-2026-11-24.md) · [原始证据](../../spikes/screen-understanding/evidence-round2-2026-11-24.json)

本轮实测了签名 XPC 的双向身份要求，以及合成 PNG 在 Host 和 Helper 中的短期处理。设备运行 macOS 26.5.1（25F80）、Xcode 26.6（17F113）、macOS SDK 26.5。最初在主账户完成纯合成测试。16:48 在本机新建的独立标准账户进入图形会话，取得两端授权前预检。17:30 取得真实取消回调。随后取得真实选择和 TCC 授予、重启及撤权回执。首次单帧的像素校验失败，跨应用像素隔离仍为 **Inconclusive**。真实电源睡眠、账户切换和签名进程强杀另有合成缓冲清理回执。

## 系统 Picker 和单窗像素

已签名的 Host 和嵌入式 Helper 均具备独立的单窗口 Picker 入口。各自在原进程中向 `SCContentSharingPicker.sharedPicker` 注册观察者、配置 `singleWindow` 并以窗口模式展示。取消和失败回调会结束该代次。选择回调必须具有空 stream、窗口型 filter 和唯一目标。启动脚本严格核验两份合成 App 的签名、Apple 签发链、Team ID 与各自 Bundle ID。Picker 展示前，Host 或 Helper 核对蓝绿夹具的 PID、Bundle ID、同包路径及可执行文件路径。实际采集前和完成时继续核对固定 Window ID 对应的 WindowServer 记录。第二个 App 的纯红窗及 Host 通过 Bundle ID 排除。负向模式可以展示这些测试窗口，采集在该模式下关闭。

采集只用本进程收到的原始 filter。每个测试请求最多调用一次 `SCScreenshotManager.captureImage`，音频、麦克风、光标、子窗口和窗口阴影关闭。内存中的 RGBA 必须逐坐标匹配蓝绿夹具，才会生成 SHA-256。320 × 200 的预期输出为蓝色和绿色各 32,000 像素，其他颜色为零，预期哈希为 `c5af899c1ceced31f81690c048c1313350f264c03d7a6dd9a75f25c1bd049067`。在本轮该哈希是根据夹具生成的期望值。[Apple Picker](https://developer.apple.com/documentation/screencapturekit/sccontentsharingpicker) · [Apple filter](https://developer.apple.com/documentation/screencapturekit/sccontentfilter)

| 试验 | 结果 |
|---|---|
| 真实取消 | Helper 在隔离账户展示系统 Picker。操作者按 Esc 后收到 `didCancelFor`（nil stream）并结束为 `picker_cancelled`。采集调用、产物、图片 FD 和文件均为零，观察者解绑且代次终止。 |
| 真实选择及实际回调 filter | 操作者选中蓝绿窗后，Helper 收到 `didUpdateWith`。stream 为 nil，filter 为窗口型，窗口数 1、显示器数 0，目标匹配。 |
| 系统授予、撤权与重启后的预检 | 隔离账户授权后，重启的 Host 和 Helper 预检均为 true。撤权后新进程均为 false。TCC 在 Helper 请求和预检中把 Host 记为授权主体。 |
| 真实 Picker filter 的跨应用像素隔离 | Inconclusive。首次采集返回 320 × 200，确切蓝色 3,200、绿色 6,890、其他 53,910。夹具期望蓝、绿各 32,000。台架因 `unexpected_pixels` 丢弃图像并清零 RGBA，哈希和产物均未生成。 |
| 显示器、全桌面、区域、后台或连续流 | 本轮关闭 |

### 两轮像素校验口径

第一轮 [`window_probe.m`](../../spikes/screen-understanding/window_probe.m) 的 `pixels()` 以颜色范围分类：蓝色要求 R/G < 75、B > 170、A > 230，绿色采用对应阈值；通过条件为蓝、绿各超过 30,000、其他少于 1,500，未校验每个颜色所在的坐标。第二轮截图回调使用的 [`validatePixels()`](../../spikes/screen-understanding/round2/pixels.m) 要求逐坐标精确匹配 RGBA `(0, 0, 255, 255)` 或 `(0, 255, 0, 255)`。第一轮的 64,000 像素分类结果不能直接等同于第二轮的精确字节匹配。

本轮 `other_pixels` 与 `misplaced_pixels` 同为 53,910；按校验器逻辑，识别为纯蓝、纯绿的 10,090 像素均位于预期半边。这只能说明这些精确匹配像素的位置，尚不能判断其余像素来自颜色转换、几何处理或其他内容。原始回执缺少区分这些原因所需的统计。

### 无录屏台架回归

在 macOS 26.5.1（25F80）、Xcode 26.6、SDK 26.5、arm64 上执行以下命令。测试用带行尾填充的 BGRA 字节生成内存 CGImage，与真实截图共用同一份 Core Graphics 绘制转换、sRGB 预乘 RGBA8 校验和可选持有逻辑。单独编译的测试可执行文件仅链接 Foundation 和 CoreGraphics。每个样本各走一次立即释放和请求持有的分支。[9 条原生测试回执](../../spikes/screen-understanding/evidence-pixel-self-test-2026-11-24.jsonl)

```sh
spikes/screen-understanding/round2/test_pixels.sh
```

| 输入 | 实测结果 |
|---|---|
| 左蓝右绿 | 蓝、绿各 32,000，全部不透明，错位 0，摘要与期望值一致。申请持有时取得一个引用，测试随后释放。 |
| 单像素蓝通道从 255 改为 254 或 239 | 各有一个像素落入 1–4 或 5–16 的偏差区间。两次均拒绝。 |
| 左右互换 | 蓝绿总数仍各 32,000，64,000 个位置错误，拒绝。 |
| 单个全透明或半透明像素、单个不透明纯红像素 | 对应 alpha 或诱饵红计数为 1，各拒绝。 |
| 宽度或高度少一像素 | 两例均返回 `validation_error=dimensions`，在分配转换缓冲前拒绝。 |

八个负例均无摘要、无持有引用。真实截图通过严格校验后才能发出 `frame_held`，来源为 `captured_validated_fixture`。内置 PNG 的持有事件为 `synthetic_frame_held`，来源为 `built_in_synthetic`，采集数为零。两条持有路径均在清理终态保留来源。校验失败的真实帧标记为 `captured_unvalidated`，当场释放。

新夹具回执给出视图 bounds（点）、backing scale 和 backing 尺寸（像素）。采集调用回执给出原始 filter 的 contentRect（点）、pointPixelScale 及两者相乘的尺寸，并列出请求的输出尺寸、destinationRect、缩放、宽高比、分辨率及不透明配置。可将这三组尺寸与实际 CGImage 的宽高逐项对照。图像回执记录来源颜色空间分类、颜色模型、位深、行宽、bitmap 和 alpha 格式。转换后按 alpha 为 0、1–254、255 计数。仅对不透明像素，按与所在半边目标颜色的最大 RGB 通道差分为 0、1–4、5–16、17–255 四档，另计不透明纯红。各分箱仅用于归因。唯一通过条件仍是每个坐标的 RGBA 精确匹配。

本机 M0、Reference Core、DSH、Perception、Avatar 共 124 项 Python 测试及 9 项 Node 测试通过。Vision 生命周期、FD transport、协议与 SQLite 契约、Avatar 资源边界及 C++ 几何检查通过。OpenAPI lint 退出 0，报告 27 项警告。Apple Development 签名的两种构建（capture 和 identity-only）及 macOS 桌宠构建、签名检查通过。本次新增真实采集数为零。

### 夹具启动排查

首次在测试桌面启动时，蓝绿与红色合成窗均已创建。旧台架的 Helper 和 Host 都在注册 Picker 前返回 `fixture_identity_unavailable`，采集调用为零。后续分项诊断中，两端按 PID 获取另一进程动态签名均返回 100001（Operation not permitted），沙盒内直接读取相邻夹具的静态签名均返回 −67028。签名验证移到启动脚本，采集进程核对同一测试分发目录中的运行身份，再核对 Picker 回调和精确窗口记录。测试桌面在后台时，两端都匹配到夹具进程，精确 WindowServer 记录数均为零。这是后台诊断，采集仍要求测试账户处于前台。[Apple 静态签名校验](https://developer.apple.com/documentation/security/static-code-validation-flags)

## 签名、TCC 与进程边界

Host 为 `org.uaetheria.spike.picker-host`，嵌入的 XPC Service 为 `org.uaetheria.spike.picker-host.capture`，两者的签名 TeamIdentifier 为 `962554J6D3`。两个开发签名分别绑定各自 Bundle ID 及 Apple 证书要求。同一签名身份重建前后 designated requirement 一致。证据 JSON 保存签名要求的脱敏文本以及 CDHash。通过 LaunchServices 启动 Host 后，独立的 Helper 由 launchd 拉起。Host 和 Helper 报告相同的调用方 PID，二者的 PPID 都是 1。

| 验证 | 实测 |
|---|---|
| 双向匹配 | 带两端 designated requirement 的连接传递 74 字节合成 PNG，两端本机 mock 得到相同 SHA-256 |
| Host 对服务端要求不匹配 | Host 收到 `peer_code_signing_requirement`，系统日志确认拒绝 |
| Helper 对客户端要求不匹配 | 同 Team 的另一签名 Bundle ID 发起请求，连接中断，Helper 的系统日志确认因 signing requirement 拒绝，mock 未返回 |
| TCC 责任主体 | 16:48 在隔离账户中，Host 与 Helper 的 `CGPreflightScreenCaptureAccess` 均返回 `false`。两次 ScreenCapture 预检的 TCC subject 均是 Host。Helper 发起的预检同时记录 Host 为 `responsible`。17:36 Helper 发起真正的 `CGRequestScreenCaptureAccess`，TCC 在非 preflight 请求中再次记录 Host 为 subject 和 responsible。同步系统请求未获授权，操作者随后报告在系统弹窗点了拒绝。17:42 系统设置授予后，Host 和 Helper 均以新 PID 返回 true，TCC subject 为 Host。17:46 操作者收回该权限，新进程的预检均为 false。两次切换的 TCC 原始结果分别为 2 和 0。授权属主的结论限于此签名组合、OS 与测试账户 |

两端都观测到 `SCContentFilter` 在本机运行时报出 `NSSecureCoding` conformance。其公开类接口未描述 Picker 权限随 filter 跨进程传递的契约。优先验证 Helper 在当前用户会话直接展示 Picker 和消费同进程回调，Host 的同进程路径保留作对照。若 Helper 无法展示 Picker 或完成授权闭环，记录具体系统失败和归属，再评审 Host 持有 Picker filter 与单帧的路径。[Apple XPC Service](https://developer.apple.com/library/archive/documentation/MacOSX/Conceptual/BPSystemStartup/Chapters/CreatingXPCServices.html)

## 易失 Vision mock 和生命周期

应用签名启用 App Sandbox，未授予网络客户端或服务端 entitlement。XPC mock 仅接受固定合成 PNG，返回哈希和元数据。Host mock 处理同一固定输入。两端都清零各自持有的临时处理缓冲。macOS XPC 库可能持有自己的序列化副本，Host 不能远程擦除接收端复制过的内存。终止进程由 OS 回收该进程的地址空间和 FD，其他进程已复制的数据仍由各自负责。本轮采集路径只输出合成像素计数和匹配后的摘要，未接到 mock 的 PNG 入口或产品 Core。

Host 一次性句柄的合成生命周期测试分别在传输前、接收端刚建立副本时、处理后和写回前注入撤权。四个用例的结果投递为零，已分配的源和接收缓冲均已清零，旧句柄均失效，未兑付句柄为零。对照用例投递相同的合成 PNG 哈希。既有匿名 FD 探针复跑，子进程被 `SIGKILL` 后退出 −9，临时目录残留为零，已由其他进程保留的 FD 在原 FD 关闭后仍可读。单帧尝试结束时，Picker、观察者和代次均已关闭。

| 真实事件 | 签名台架回执 |
|---|---|
| 睡眠和唤醒 | Helper 持有一个由内置 PNG 创建的图像缓冲，收到 `will_sleep` 后释放并结束代次。系统记录 19:02:10 入睡，19:02:50 从 Deep Idle 唤醒，共 40 秒。 |
| 快速用户切换 | 唤醒后以新的 Host/Helper PID 持有一个合成缓冲。切回主账户时，Helper 收到 `session_inactive` 并释放缓冲。两轮都留下零采集、零剩余缓冲、零图像 FD 和文件的回执。 |
| Helper 强杀 | 实际发送 `SIGKILL` 后，Host 收到 `connection_interrupted`。随后以新进程执行独立 Host 强杀用例。 |
| Host 强杀 | 实际发送 `SIGKILL` 后，Helper 日志记录 `connection_invalidated` 与缓冲释放。两组旧进程都已退出。 |

试验结束后，相关进程和临时启动任务已清理。合成图像缓冲覆盖真实系统事件下的进程和资源清理，截图正在采集或持有时跨睡眠的行为及生产 Core 的单独强杀仍为 Inconclusive。

本轮没有 DSH 图像调用、Files API 请求、Provider 请求、`provider_processing` grant 或 SQLite、Memory、Event Bus 写入路径。第一轮 [Spike D](m23-screen-understanding-spike-2026-11-24.md#spike-d--锁定版-dsh-图像输入) 的持久附件结果继续约束生产设计。

## 历史实验环境与操作记录

以下步骤保留用于解释已经取得的回执。本次人工实验已结束。日常开发与回归在当前登录账户中使用合成输入和可控事件。

管理员在「系统设置 → 用户与群组」添加标准测试用户。在测试桌面只运行合成夹具、测试 App 及操作测试所需的系统 UI；保留主用户现有授权。在持有 Apple Development 签名私钥的构建会话生成并核实签名，再把产物与 `run.sh` 放到隔离账户可读的目录。[Apple 添加本机用户](https://support.apple.com/en-gb/guide/mac-help/mchl3e281fc9/26/mac/26)

```sh
output=$(mktemp -d)
round2=spikes/screen-understanding/round2
"$round2/build.sh" "$output/apps" "$APPLE_DEVELOPMENT_IDENTITY"
codesign --verify --deep --strict "$output/apps/AetheriaPickerHost.app"
python3.12 -B spikes/screen-understanding/vision_lifecycle_probe.py
python3.12 -B spikes/screen-understanding/transport_probe.py
```

在测试用户的图形会话中，把 `apps` 设为 App 所在目录，把 `run` 设为 `run.sh` 的位置。把回执写入本次操作私有目录。取消用例在前台开始后最多等待 40 秒，其余 Picker 用例最多等待 100 秒。

```sh
logs=$(mktemp -d)
"$run" "$apps" "$logs" host preflight
"$run" "$apps" "$logs" helper preflight
"$run" "$apps" "$logs" host fixtures
"$run" "$apps" "$logs" host cancel
```

1. 取消系统 Picker，确认 `didCancelFor`、`picker_cancelled`、零 capture 调用及零 artifact。用 Helper 再复现回调。单窗口选项应排除红窗和 Host。选择阶段仅点选蓝绿夹具。使用 `reject` 可单独检查红窗和合成 Host 窗的回调后拒绝。关闭蓝绿夹具或重开同名夹具后，旧 PID / Window ID 应失败。
2. 分别从 Helper 和 Host 运行 `request`。记录系统弹窗、拒绝、系统设置显示的条目以及两端新进程的 `preflight`。从当前权限设置授予实际系统提示的主体。遇到 `restart_required` 先退出，并确认旧 Helper PID 已结束或仅终止该测试 PID，再从 LaunchServices 启动。重新预检后优先用 `helper select` 验证单帧。保存回调 style、窗口计数、像素计数和哈希。如果 Helper 在调用截图前卡住，保留其结果后可用 Host 做控制验证。任一路径一旦调用截图，本轮单帧预算即用完。
3. 仅撤销测试账户中上述条目的授权。退出 Host 与旧 Helper，再取新进程的 preflight、PID 和系统拒绝证据。检查相关 TCC 日志时限于测试 Bundle ID 及对应时间，保存责任主体、状态和时间。不要查看 TCC 数据库或重置整类权限。
4. 使用 `helper lifecycle` 保留一个由内置 PNG 创建的内存图像。出现 `synthetic_frame_held` 后触发真实睡眠或快速用户切换，核对 OS 电源/会话时间、`will_sleep` 或会话终态及零残留。唤醒后新启进程，再验证会话切换。用 `helper crash` 在已登录的测试账户持有同一合成缓冲，按 JSONL 中的签名测试进程 PID 分别触发 Helper 或 Host 的 `SIGKILL`。核对 XPC 中断、Helper 清理日志、进程退出及零残留。截图持有阶段和 Core 的故障关闭留待隔离集成测试。[Apple 快速用户切换](https://support.apple.com/en-ie/guide/mac-help/mchlp2439/mac)

以 JSONL 终态判断结果。`open` 退出零表示 LaunchServices 命令成功。复查 PID、签名和系统日志时只保留测试标识与状态，签名证书 CN 需要脱敏。共享原始证据不包含截图、窗口标题、账号名或系统设置截图。

## 隔离账户 Helper 单帧复测结果

2026-11-24 19:49（上海时间），使用 `53dd517` 的 Apple Development 签名构建。隔离账户两端预检从未授权变为已授权，Helper 核对蓝绿夹具身份后展示系统 Picker。选择回调为窗口型 filter，nil stream、目标匹配、一个窗口、零显示器。原始 filter 只触发一次 `captureImage_called`。[完整元数据回执](../../spikes/screen-understanding/evidence-helper-retest-2026-11-24.jsonl)

| 观测项 | 实测 |
|---|---|
| 尺寸 | 夹具 320 × 200 点，backing scale 1，backing 为 320 × 200 像素。filter 的 320 × 200 点乘以 pointPixelScale 1，等于请求尺寸和返回图像尺寸。 |
| 格式与颜色 | 源为 RGB、每分量 8 位、每像素 32 位、行宽 1280，来源颜色空间归入 `other`。转成 sRGB RGBA 后，64,000 个像素全部不透明。严格蓝、严格绿及纯红诱饵计数均为 0。每个位置相对预期颜色的最大 RGB 通道偏差都在 17–255 档。 |
| 终态与清理 | `unexpected_pixels`、`captured_unvalidated`。RGBA 缓冲已释放，无摘要、无持有事件，剩余持有帧、产物、图像文件和图像 FD 均为 0。Picker、观察者与代次均已关闭。 |

19:49:54–55，采集结束后的第一组 Host 和 Helper 新进程预检仍为 `true`，测试脚本在撤权检查处退出 1。19:51:47，系统 TCC 将同一测试 Host 的屏幕录制权限更新为 `Denied (System Set)`，操作者随后确认已完成撤权核对。已归档的两端预检均早于这条系统记录，回执末行只保留 TCC 的时间、主体、服务和结果。

这次记录的源、请求和返回尺寸一致，且没有透明像素。有限分箱无法识别返回的内容，也无法断定颜色空间或窗口合成是根因。严格像素校验失败，单窗口像素隔离仍为 Inconclusive。本次授权已用尽，未重试。PR 保持 Draft，其他桌宠功能可独立推进。

## 19:49 单帧复测所用命令（历史记录）

以下为本次复测使用的规程。此次单帧授权已经使用，后续采集须另获授权。用本提交的 capture 构建，将签名的三个 app 放在隔离账户可读的同一 `apps/` 目录，将本版 `run.sh` 与 `apps/` 并排放置。进入含这两项的目录，在隔离账户的前台图形会话中运行。上次测试结束时权限已撤回。若预检未通过，停在授权步骤，按前节处理隔离账户中归属 Host 的权限并重启测试进程。点击 Picker 时只选蓝绿夹具。

```sh
(
  set -eu
  umask 077
  apps="$PWD/apps"
  run="$PWD/run.sh"
  logs=$(mktemp -d)
  echo "$logs"
  codesign --verify --deep --strict "$apps/AetheriaPickerHost.app"
  for role in host helper; do
    "$run" "$apps" "$logs" "$role" preflight > "$logs/$role-preflight-check.jsonl"
    jq -es 'last | .outcome == "preflight" and .screen_recording == true' "$logs/$role-preflight-check.jsonl"
  done
  "$run" "$apps" "$logs" host fixtures
  "$run" "$apps" "$logs" helper fixture-check > "$logs/fixture-check.jsonl"
  jq -es 'last | .matches == true' "$logs/fixture-check.jsonl"
  "$run" "$apps" "$logs" helper select
)
```

- 选择回执应为 `didUpdateWith`，nil stream、窗口型 filter、窗口数 1、显示器数 0、目标身份匹配。随后恰好一次 `captureImage_called`，请求 320 × 200。按上述点和像素单位对照实测几何。
- 通过时终态为 `captured_synthetic_window`，`frame_source=captured_validated_fixture`。蓝、绿各 32,000，其他色、诱饵红和错位均为 0，全部不透明，RGBA 摘要为 `c5af899c1ceced31f81690c048c1313350f264c03d7a6dd9a75f25c1bd049067`。
- 若实际图像校验失败，终态为 `unexpected_pixels`，`frame_source=captured_unvalidated`，无摘要、无持有事件。保存尺寸、格式和有限计数。尺寸错误时仅有源格式和错误原因。取消、身份不符或系统错误按对应终态记录。
- `select` 的像素通过和失败两种终态均应为 `capture_calls=1`，`held_frames_remaining=0`，产物、图像文件、图像 FD 均为 0，Picker、观察者和代次均已关闭。有 RGBA 转换缓冲时应有 `rgba_buffer_released=true`。以 JSONL 终态判读，本次调用即消耗该次预算，到此结束。Host 对照和真实帧 hold 均须另行安排。按前节撤回该次测试授权、退出测试进程并核对新进程预检。

## 评审与下一步

- [OD-007](open-decisions.md#od-007) 与 [OD-033](open-decisions.md#od-033) 仍待确认单窗口范围、系统权限提示、最终发布身份和平台验收结果。
- [OD-023](open-decisions.md#od-023) 与 [OD-024](open-decisions.md#od-024) 仍待决定传输、IPC schema、scope、版本和取消语义。
- [OD-027](open-decisions.md#od-027) 与 [OD-034](open-decisions.md#od-034) 仍待决定 TTL、清理、崩溃与诊断保留。[OD-031](open-decisions.md#od-031) 仍待决定执行端、模型、区域、条款和生命周期。

这个台架只回答桌宠是否拿到了用户选定窗口的内容。逐像素一致只作为这份固定夹具的隔离判据。后续是否增加屏幕理解投入，取决于能否演示用户选一个窗口后，桌宠能针对其中的文章、报错或表格给出有用回应，并在用户取消或撤权后终止旧任务。会话失效可以用注入事件覆盖，人工切换 macOS 用户不列入本轮产品验收。这个端到端体验尚未交付。[PER-002 产品规格](../product/feature-specifications/PER-002-screen-understanding.md)

真实帧在采集中、已验证并持有时、处理后至回写前的生命周期仍为 Inconclusive。生产 Core 强杀、重启后旧资源失效另列为 Inconclusive，依赖实际集成。PR 保持 Draft，待真实单窗口像素隔离通过再评审。[验收矩阵](acceptance-matrix.md#m23-screen-understanding生产验收-planned) · [Readiness Matrix](contract-freeze-and-readiness-matrix.md#m23-screen-understanding-readiness)
