# macOS 安装与运行

## 当前 Mac 的固定应用入口

在已准备开发依赖的 macOS 登录账户中，从干净 checkout 执行一次构建。使用项目 Python 3.12 环境、Node.js 22.12+、由 `m0/runtime/package-lock.json` 锁定的 DSH，以及 Xcode 的 macOS 工具链。下面的命令适用于在主 checkout 已按项目说明准备 DSH 和本机美术的机器。独立工作树可把 `LOCAL_RUNTIME` 和 `LOCAL_ART` 指向原有绝对路径。

```sh
LOCAL_RUNTIME="$PWD/m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js"
LOCAL_ART="$PWD/references/AI角色素材精选_八模型_2026-11-24"
"$HOME/.venvs/u-aetheria-checks/bin/python3" -B spikes/avatar/local_app/prepare.py \
  --node "$(command -v node)" --dsh "$LOCAL_RUNTIME" --art-pack "$LOCAL_ART" \
  --output "$HOME/Applications/U-AETHERIA.app"
open "$HOME/Applications/U-AETHERIA.app"
```

之后在 Finder 的个人「应用程序」目录双击 U-AETHERIA。在「开始使用 · 本机连接」核对 Core 资料目录。首次使用已填入 `~/Library/Application Support/U-AETHERIA/Local/Core`。可直接核对默认值，选择「启动本机 Host」，点击「保存并连接」。新资料启动 live Core，文字服务显示「未配置（停用）」。选择「连接已有 Host」时，填写正在运行的 Host 的状态目录。再次打开会显示上次保存的路径与模式，确认后继续。Core 目录须归当前用户所有且权限为 0700，完整 `host.sock` 路径最多 103 个文件系统编码字节。若默认路径过长，请在资料目录栏填入更短的绝对路径。新资料可用尚未创建的目录或空的私有目录。恢复原资料时选回含 `core.sqlite` 的原目录；原库缺失时先恢复备份。

已连接后点「角色、文字服务与会话…」，在快捷聊天里新建或选择角色。点「新建会话」创建并绑定第一会话，或选择已有会话后点「绑定」。「文字服务…」可稍后设置。首次发送前按下文核对并启用服务。在快捷聊天的「角色记忆」中打开「记忆与陪伴概览」可核对当前绑定的服务和授权状态。记忆发现凭据和会话用途授权均可跳过。归档资料通过原管理窗口恢复。Host 报告实际装载的凭据来源和目标可用性。

启动配置在 `~/Library/Application Support/U-AETHERIA/Local/profile.json`，各 Core 的窗口偏好、绑定、聊天草稿和待决请求在同一启动配置目录的 `ui/` 下。数据库、运行时缓存和服务配置位于选定的 Core 目录。修复损坏配置时，在启动页重新填写原资料路径并保存。关闭窗口后桌宠继续运行，重新双击应用可唤回连接页。「更换资料并退出」或「退出应用」会等待本次启动的链路结束。外部 Host 继续工作。重开后可另选目录或模式。

构建产物采用本机 ad-hoc 签名。`Contents/Resources/build.json` 记录源码提交、自有文件摘要、Renderer 身份及外部运行时引用。应用可移动至其他本机路径。缺依赖时打开「准备与依赖修复…」核对实际路径，按上面的命令从干净提交生成新应用，再选回原资料。更新应用时先退出并保留旧包，给新构建一个空闲的输出路径。私有美术继续从准备时指定的素材目录按哈希加载，缺图使用原有文字降级。

## 在 Finder 中设置文字服务凭据

1. 打开应用，选择 Core 资料目录，点「启动本机 Host」「保存并连接」。在「角色、文字服务与会话…」中打开「文字服务…」。新资料的文字服务初始为停用。
2. 填写服务名、Messages base URL、模型、凭据引用、调用额度及输出上限，选择允许的数据类别。凭据引用使用 `AETHERIA_` 开头、`_KEY` 结尾的名称。点「离线核对」，检查展开的 Messages POST 地址。核对会保存当前草稿；也可单独点「保存草稿」后离开。离线核对只检查本机配置、目标和可用性。
3. 回到「本机连接」窗口，点「管理已核对目标的凭据…」。核对资料目录、Owner、服务、接收方、凭据引用和当前来源，点「停止本应用的连接并管理」。Host、Core、DSH 和桌宠退出后，安全输入框可用。输入 key，点「保存或替换凭据」。看到「已保存，尚未连接」后，留在当前窗口。
4. 核对原资料目录，直接点「保存并连接」，再点「角色、文字服务与会话…」。连接页显示下次装载的钥匙串目标以及本次 Host 的加载结果。「文字服务…」显示 Core 当前已应用的路由。首次使用需对恢复的草稿重新「离线核对」，然后显式应用。实际鉴权结果以发送后的回执为准。
5. 替换同一目标的 key 时，再次离线核对、停止自有连接、输入新值并保存。移除时，在同一位置点「移除凭据」。原角色、历史和累计额度保存在 Core。移除后重开会显示缺项，系统继续使用已选择的钥匙串来源。
6. 从已启用的 A 切到 B，先在「文字服务…」点「停用文字服务」，再填写并核对 B。停止、保存并重新连接后，核对并应用 B。回到已有钥匙串项的 A 时，确认选定 A 并停止，看到「已保存，可读取」即可直接重连。

资料或路由在核对后变化时，重新连接并核对保留的草稿。外部 Host 的来源和运行状态在「文字服务…」查看，其凭据由启动它的应用管理。开发 CLI 可继续通过对应的环境变量提供 key。

本机 ad-hoc 签名更新可能影响钥匙串访问。若显示「钥匙串未授权」，断开自有连接后点「系统授权并重新读取」，在 macOS 提示中核对应用与项目项。本机曾观察到搬移后可读、删除需回到原路径。更新前保留原包，可将原包放回原位置，移除旧项，再在新包中重新输入。

## 发行规划

### 安装前

确认目标 macOS 版本和处理器架构位于本次发布支持矩阵。最低版本和 Intel 期限待首轮实机确定。发行包应有 Developer ID 签名和 Notarization 状态说明。

### 首次启动

1. 安装应用并确认签名。
2. 确认发行包提供的资料目录。
3. 启动 Companion Core 并执行 schema 检查。
4. 初始化专属 DSH_HOME/profile。
5. 由用户配置模型凭据；可以跳过并保留已创建角色，聊天显示未配置。
6. 按 [ADR-0013](../decisions/0013-progressive-disclosure.md) 分别询问前台应用、空闲状态和截图能力，均可跳过。用户实际启用时才请求所需 OS 权限；麦克风、通知及后续功能在相关使用场景单独说明与请求。截图采集不同时授予保存、模型处理或长期记忆用途。
7. 在设置中查看各项能力状态。

### 数据目录

应用、运行时、角色数据库、资源包、缓存、日志和备份分开管理。目录结构和具体路径待打包 Spike 决定。卸载界面必须分别提供“移除应用”和“删除角色数据”。

### 发布验收

在无 Node/Python/DSH 开发环境的干净账户安装；验证登录启动、托盘/窗口生命周期、权限拒绝与撤回、睡眠恢复、升级、回滚和卸载。

## R-P8 独立应用

### 首次打开和导入角色

把 U-AETHERIA 拖到「应用程序」。向角色发布方获取获准使用的一对文件，例如 `stage.avatar` 和 `stage.avatar.sig`，保留文件名并放在同一文件夹。在首次引导点「导入角色包…」，选择 .avatar 文件。验证成功后可直接进入。也可以先聊天，之后点菜单栏的小鱼图标，选择「导入角色包…」，导入后退出并重新打开应用。无需自行安装开发工具。

缺少签名时请重新下载配套文件。签名不匹配时请向原发布方确认版本。导入失败保留已有安装。若提示缺少发行公钥，请获取包含正确公钥的应用版本。应用不从下载目录读取公钥，也不提供跳过校验的选项。已导入的包优先，损坏时要求重新导入。尚未导入时兼容直接放在资料目录的 stage.avatar 和 stage.avatar.sig。

### 构建和发行

在干净的 Apple Silicon 检出中构建。构建机使用 Xcode 命令行工具和 uv 的 CPython 3.12.12。输出目录必须新建。缓存可复用，首次从 Node 与 npm 下载，按摘要校验。

```sh
native=spikes/avatar/native
py="$(uv python find 3.12.12)"
"$py" -B "$native/release.py" --output "$OUT" --cache "$CACHE" --python "$py"
"$py" -B "$native/smoke.py" "$OUT/image/U-AETHERIA.app"
```

正式构建从受控发行环境读取 `AETHERIA_AVATAR_PUBLIC_KEY`（65 字节非压缩 P-256 公钥的文件路径）和 `AETHERIA_AVATAR_SHA256`（独立核准的公钥 SHA-256 小写十六进制摘要）。两者必须匹配。发行记录应保留摘要，轮换公钥时更新应用并重新签发配套签名。只把公钥、渠道和摘要写入签名应用。角色发布方使用 ECDSA SHA-256 对完整 .avatar 文件签名，分离签名采用 DER 编码。公钥来源不受角色包控制。

未指定公钥时仅允许本机 ad-hoc 聊天构建。隔离验收可另传 `--test-avatar-key "$TEST_PUBLIC_POINT"`，与发行配置、Developer ID 均互斥。构建器拒绝把 R-P7 验收公钥当成发行根。用 `smoke.py APP --package /path/to/stage.avatar` 测试离线移位启动。私钥、角色包和原画均在仓库与应用之外。

运行时随包提供 CPython 标准库、Node 24.14.0、DSH 0.2.2-rc.5 元数据和文字工作进程所需公开包，不需要 Homebrew、npm、Pillow 或开发目录。前台聊天、连续记忆提取和模型邀请通过统一网关运行，按用途单独授权。完整 DSH SDK 和旧式 SDK 后台通道不随包。版本、提交、依赖清单在 Resources/build.json，链接审计与映像摘要在 verification.json。异常信号只在资料目录 native-crash.log 记录固定文本。

缺少 Developer ID 时只做本机 ad-hoc 签名。正式流程须另行授权，在发布环境提供 DEVELOPER_ID_APPLICATION 和 NOTARY_KEYCHAIN_PROFILE 后才提交公证并装订 DMG。此候选不用于正式分发，仍需完成发行清单中的权限、最低系统、隐私、软件物料、签名、公证及恢复验证。回退时退出独立宿主再打开旧应用，两个默认资料目录分开保留。

### 0.9.0 本机验收版的声音

在桌宠右键菜单或菜单栏的「声音」里选择「允许检查专注状态…」。系统专注状态未授权、无法读取、正在专注或输出设备静音时，应用保持静音。桌宠的「勿扰模式」和「静音」也会立即停止播放。互动音效默认开启，采用轻音色，初始主音量为 35%。音量、语速、静音和两项播放开关按本机资料目录保存。

「朗读回复」默认关闭。开启后，仅用本机已安装的中文语音朗读快捷聊天或受管侧栏本次发送后收到的完整回复。输入新消息、取消、关闭聊天或退出会停止朗读。已停止的语音不会自动续播。没有可用中文语音时保留文字回复。`readReply:` 始终只走本机合成；下文的外部语音与真麦识别是默认关闭、需显式调用的验证性接口，未配置时仍保留原有本地路径。

开发验收可运行 `bash spikes/avatar/native/audio_tests.sh`，使用离线音频图检查口型和停播。用 `-DPET_INSTRUMENTATION` 构建的宿主支持 `NATIVE_EXERCISE=audio`，在已绑定的隔离测试目录中使用模拟 Core 检查菜单、一次性朗读回调和打断。此入口不随候选包发行。

### V 线语音闭环专项（验证性）

**显式 BYOK 流式 TTS。** `BailianRealtimeSpeechProvider` 使用阿里云百炼 `qwen3-tts-flash-realtime` 音色 `Momo`，经 `NSURLSessionWebSocketTask` 连接默认受信端点 `wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=qwen3-tts-flash-realtime`（也可显式配置其他 `wss` 受信端点）。协议顺序为 `session.created` → `session.update`（`voice=Momo`、`mode=commit`、`response_format=pcm`、`sample_rate=24000`）→ `session.updated`（带 session 字段）→ `input_text_buffer.append` + `input_text_buffer.commit` → `input_text_buffer.committed` → `response.created` → `response.output_item.added` → `response.content_part.added` → `response.audio.delta`（base64 小端 s16le 单声道 24 kHz）→ `response.audio.done` → `response.content_part.done` → `response.output_item.done` → `response.done`（`response.status=completed`）→ `session.finish` / `session.finished`；每个发送事件都有唯一 `event_id`，真实服务进度字段不增加解析限制。连接禁用重定向、缓存与日志，不保存或打印密钥、文本、请求或响应。

调用方必须先取得针对**本次精确文本**与**精确端点**的逐次同意，再创建 `AudioSpeechConsent` 与 `BailianRealtimeSpeechProvider`；密钥只存系统 Keychain 的 `org.uaetheria.native.speech` 服务，账号由 `AudioSpeechKeychainAccount(profile, endpoint)` 按资料路径与规范化 `wss` 端点绑定（`AudioSpeechKeychainSave/Load/Delete` 为非交互辅助接口，不写文件或日志）。宿主以 `[audio readApprovedReply:text provider:provider keychainAccount:consent.keychainAccount]` 调用；Key 缺失、账号不匹配、同意文本不一致、未配置、断网、HTTP/协议错误或超时都会自动回落到本机 AVSpeech。请求/握手与首包前保留 `idleTimeout` 默认 8 s 容忍度；一旦已有有效音频，后续分片间空闲预算取 `min(idleTimeout, audioGapTimeout=1.25 s)`，保留显式更短配置，且 `response.done` 后的成功清理计时不受影响，避免服务停流时播空后长时间静音。中途失败会先丢弃尚未渲染的云端 PCM（可消费帧数立即为 0），再按已消费/已渲染 PCM 秒数近似跳过本机前缀继续播放（无字级对齐，属于时间近似而非文本对齐），并在本地首段加约 5 ms 淡入以降低非零切口点击风险；正常本地/云端路径不淡入。已有 `response.audio.done` 且成功的 `response.done` 不会因后续清理握手缺失或关闭而重读；失败状态或非法事件次序会回落到本机合成。打断或新语音会同步取消 WebSocket 底层连接、使旧 revision 的迟到包失效、递增 `speechRevision`；FIFO 通过原子失效/丢弃水位与显式可读帧数立即归零（不在主线程清零整块内存，也不并发改写 SPSC 游标），旧队列不再进入渲染。真设备停止/替换路径在渲染回调内对上一实际输出样本做 5 ms 线性淡出到零（无锁、无分配，首样本与停播前最后样本连续，支持正负采样与跨回调斜坡，淡出完成后全零；旧 FIFO 被丢弃），同步 `viseme` 与 `onPose(0,0)` 归零；停止预算为 `5 ms 淡出 + max(默认/目标设备 HAL 路径, AVAudioEngine presentation 路径) + 额外一个 buffer 回调量子`，用于覆盖停止刚错过本轮渲染回调时再等下一轮提交 fade 的最坏情况，并让渲染图保持到整段淡出与排空后再关闭。物理输出在创建/启动渲染图前先完成目标设备 HAL 查询并建立有效停止策略，再启动渲染并重新设置 40 ms `permissionUntil` 围栏，查询不占用首帧围栏。手动离线图（`OfflinePlayback`/`usesPhysicalOutput=NO`）完全跳过所有 HAL 查询与物理 `presentationLatency` 读取，显式 stop 走原 `invalidate()` 硬停并异步关闭图，不等待物理淡出/排空预算，保持原离线打断下一帧全零与及时关图；设备丢失或已知 Focus 禁止在 tick/device 校验中直接关闭并 `invalidate()` 硬停；真设备用户显式 stop/替换/按住说话走淡出。旧图与新流各自持有独立状态，不由旧完成回调停止新流；直接 `Clock::invalidate()` 与离线手动渲染仍为硬静音返回，离线图探针在关闭后的下一次手动渲染仍全零。手动渲染测试等待离线图停止后再执行。解码与发射阻塞式大块时不在主线程或全局锁内处理。产品构建不读取任何语音环境变量，也不编译测试用的内存密钥注入与自签证书钉扎开关（`AETHERIA_VOICE_KEY_INJECTION`、`AETHERIA_VOICE_TESTING`、`AETHERIA_VOICE_SPEAKER_TEST`）。

**独立真麦 ASR。** `VoiceInputController` 实现纯 `VoiceInputService` 接口（`press` / `releasePushToTalk` / `cancel`；状态 `idle` / `requestingPermission` / `listening` / `transcribing` / `error`），受管侧栏由 `DockNativeVoiceInputService` 调用 `pressIfAuthorized`，仅接受已有授权。详见[侧栏口述和朗读](../../spikes/avatar/native/SideDock.md#口述和朗读)。它使用 `AVAudioEngine` + `SFSpeechRecognizer`，暴露当前麦克风与语音识别双权限、麦克风可用性与端侧支持；始终要求 `requiresOnDeviceRecognition = YES`，不提供离机或云端识别选项，符合仅端侧使用说明。无麦、权限拒绝、缺少 `NSMicrophoneUsageDescription` / `NSSpeechRecognitionUsageDescription`、识别器不可用、端侧不支持、授权等待结束后重检失败、识别超时或空结果均 fail closed；非正或非有限超时参数会退回有界默认值。开始采集前同步调用 `[audioEngine stopWithResidualBudget]` 打断朗读与口型；若停止时有真实播放，按 5 ms 淡出 + 目标输出设备 HAL 路径（buffer + safety + device latency + 单路最大 stream latency，与 AVAudioEngine presentation latency 取最大值而非相加）+ 额外一个 buffer 回调量子延后开麦，避免残音进入麦克风；离线测试图预算为 0，保持原有同步状态断言。`AudioEngine` 保存单调时间绝对残音截止并跨重复停止返回剩余值；`VoiceInputController` 也保存同一单调时间绝对截止，连续按、保护中松开/取消再按、已 stop 立即按、替换期间再次按只能把截止取最大值推进而不能提前开麦或叠加延时，旧定时器由代次隔离失效。延迟期间保持 `idle` 且 `isCapturing=NO`，取消、松开或重按递增代次使旧延迟启动失效，快速取消重按不会绕过。取消、超时和错误会移除 tap、停止引擎、取消识别任务并只结束一次音频输入，拒绝旧代次回调；权限状态回调中同步取消不会继续请求权限。测试构建另外提供显式内存输入入口（`startTestInputWithError:` / `appendTestInputBuffer:`），复用同一 zh-CN `SFSpeechRecognizer` 与 `SFSpeechAudioBufferRecognitionRequest` 配置、同样 `requiresOnDeviceRecognition=YES`，不启动麦克风、不请求权限、不回落。

**真接法与独立宿主。** 宿主可按上述同意与 Keychain 流程把 `BailianRealtimeSpeechProvider` 交给 `AudioEngine.readApprovedReply`；`VoiceInputController` 只需在主线程设置 `audioEngine`、`onStateChange`、`onTranscript` 并连接按键事件。独立测试宿主会在指定输出目录或临时目录下新建独立子目录构建带必要权限说明的 `VoiceHost.app`，不会删除用户目录中已有应用：

```sh
bash spikes/avatar/native/voice_host.sh --selftest          # 不请求权限、不录音
bash spikes/avatar/native/voice_host.sh --status            # 查看当前权限与端侧支持
bash spikes/avatar/native/voice_host.sh --mic 4             # 手动按住 4 秒真实麦克风输入
```

`VoiceHost.app` 的显式验证模式（由主控在实机/真云环境调用，自动测试只编译和运行 `--selftest`）：

```sh
bash spikes/avatar/native/voice_host.sh --hardware
bash spikes/avatar/native/voice_host.sh --hardware --speaker
bash spikes/avatar/native/voice_host.sh --authorize-speech
bash spikes/avatar/native/voice_host.sh --momo-asr
# 交互式读取（不回显、不进 argv），仅通过 stdin 管道/FIFO 一次性传入内存 key
IFS= read -r -s VOICE_KEY
printf '%s\n' "$VOICE_KEY" | bash spikes/avatar/native/voice_host.sh --momo-asr --key-stdin
unset VOICE_KEY
bash spikes/avatar/native/voice_host.sh --duplex ptt 2
bash spikes/avatar/native/voice_host.sh --duplex cancel
bash spikes/avatar/native/voice_host.sh --duplex short
bash spikes/avatar/native/voice_host.sh --duplex silence 1.5
bash spikes/avatar/native/voice_host.sh --duplex stop --speaker
bash spikes/avatar/native/voice_host.sh --duplex replace --speaker
bash spikes/avatar/native/voice_host.sh --duplex silence 1.5 --speaker
bash spikes/avatar/native/voice_host.sh --duplex ptt 2 --speaker
bash spikes/avatar/native/voice_host.sh --duplex cancel --speaker
bash spikes/avatar/native/voice_host.sh --duplex short --speaker
bash spikes/avatar/native/voice_host.sh --duplex stop --speaker --silent-render
bash spikes/avatar/native/voice_host.sh --duplex replace --speaker --silent-render
bash spikes/avatar/native/voice_host.sh --mic-cycle
```

- `--hardware [--speaker]` 独立读取输出设备的真实 HAL 字段：`buffer_frames/buffer_ms`、`kAudioDevicePropertyBufferFrameSizeRange` 范围（帧与毫秒）、`safety_offset`、`device_latency`、输出 `streams` 的延迟（报告最大单路路径与各流之和）、`coreaudio_path_ms`；同时短暂启动静音 `AVAudioEngine` 读取运行中的 `outputNode.presentationLatency`、`outputNode.outputPresentationLatency`、`outputNode.latency` 与 mixer `outputPresentationLatency`。不加 `--speaker` 测系统默认输出；加 `--speaker` 时只接受同时严格满足以下数值条件的本机设备：`kAudioDevicePropertyTransportType == kAudioDeviceTransportTypeBuiltIn`、`kAudioDevicePropertyDeviceIsAlive != 0`、有输出流、且严格成功读取 `kAudioDevicePropertyDataSource == 'ispk' (0x6973706b)`；缺失该属性或为其他数值（如耳机 `'hdpn'`）直接拒绝，不做设备名/多语言名称匹配，也不读取 `kAudioDevicePropertyDataSourceNameForIDCFString`。找不到明确报 `FAIL speaker target not found`；通过当前输出图 `AudioUnit` 的 `kAudioOutputUnitProperty_CurrentDevice` 独立设置并回读校验，不修改系统默认输出或系统音量/静音；仍尊重设备静音/音量与已知 Focus 禁止，不触发 Focus TCC。不弹权限、不读环境 key、不录音、不在自动测试运行；输出 `hardware_budget_ms = max(coreaudio_path_ms, engine_path_ms)`（两条路径取最大，不把 HAL 与 engine presentation 相加）、`callback_quantum_ms`（额外等待下一渲染回调的 buffer 量子）与 `stop_to_silence_budget_ms = fade_ms(5) + hardware_budget_ms + callback_quantum_ms`。
- `--authorize-speech` 只请求一次 Speech 授权（调用前检查 `NSSpeechRecognitionUsageDescription`），在 runloop 上最多等待 180 s 接收回调，不启动 `AVAudioEngine`、不请求麦克风、不访问 key。
- `--key-stdin` 仅允许与 `--momo-asr` 或 `--duplex` 合用：开启后只从已打开的 `stdin`（匿名管道或命名 FIFO，`S_ISFIFO`）一次性读取进程内原始 key，支持无换行或单个/多个尾随 CR/LF，原始 key 上限 4096 字节，拒绝普通文件、终端及其他类型；管道读取失败、超长、空值或含嵌入控制字符时直接失败，**不回退环境变量**。key 只在内存中传给现有 provider，不输出、不落盘、不进入 argv 或子进程环境；不指定该开关时保留原 `dashscope_api_key` 进程环境用法（仅限本机测试环境）。其他模式若带 `--key-stdin` 在读取前即拒绝，无副作用。
- **LaunchServices 独立启动建议**：启动环境必须干净，不通过 `open` 环境参数、`launchctl setenv` 或任何 LaunchServices 环境传播 `dashscope_api_key`（可能被系统日志记录）；不要将 key 写入脚本、文件或参数。由父进程创建匿名管道或本用户命名 FIFO 并作为子进程已打开的 stdin 提供，再传 `--key-stdin`；仅在测试进程内存中保留 key。`--listen` 及测试构建的状态输出额外给出 `asrDomain=<有限白名单域名或 unknown/none> asrCode=<数值错误码>`，不记录原始 NSError 文本、userInfo 或识别正文，用于区分无声/无语音与资源或框架错误。
- 精确 `kAFAssistantErrorDomain` code 1110（未识别到任何语音）在回调代次/状态核验后映射为已有 `VoiceInputErrorEmptyTranscript` 错误态（无正文、正常清理）；其他错误码或域仍为 `VoiceInputErrorRecognitionFailed`。
- `--momo-asr` 默认仅从进程环境 `dashscope_api_key` 取内存 key，或显式加 `--key-stdin` 从 stdin 管道/FIFO 取内存 key（不读 Keychain、不写文件/argv/输出，不回退环境），固定 3 条公开短句（短句、长中文对话、标点/数字/英文混合句）直连官方 Momo；先检查 Speech 授权为已授权且端侧可用，否则 fail closed 且不访问云端。真实 PCM 在内存中先切成 20 ms 小帧（24 kHz 时 480 帧/片）并按累计帧时间实时节奏逐片送入 `VoiceInputController` 测试输入入口（同一 zh-CN 端侧请求路径，不启动麦克风、不回落），避免把 320/480 ms 整块提前塞入；必须送完全部帧并调用结束音频后才允许接收 final，提前 final 直接失败；不保存或打印 PCM/转写文本。每句输出脱敏指标：`pcm_ms`、`partial_events`、首次 partial 时间/字符数、`final_ms`、`release_to_final_ms`、`e2e_ms`、`tts_request_ms`、`tts_request_to_final_ms`、`feed_slice_ms=20.0`、`input_frames_sent/…`、`final_chars`、`final_units`、`cer_edits`、`cer_ref_units`、`cer`。CER 规范明示为 `cer_norm=NFKC_LOWER_LETTERS_DIGITS`：先做 Unicode NFKC 兼容规范化（`precomposedStringWithCompatibilityMapping`）并转小写，按组合字符序列只保留字母与十进制数字（保留英文与数字，丢弃空白、标点与符号），参考串与转写串均如此处理；编辑距离按组合字符单位计算 Levenshtein，分子为编辑数、分母为规范化参考串单位数（`final_ms`/`partial_first_ms` 相对于首个 PCM 追加时刻，`e2e_ms` 相对于测试输入开始，`release_to_final_ms` 相对于松开/结束音频输入，`tts_request_ms` 为云端 TTS 请求到全部 PCM 收齐，`tts_request_to_final_ms` 为云端 TTS 请求到端侧 final）。
- `--speaker` 是仅在显式独立测试宿主编译宏 `AETHERIA_VOICE_SPEAKER_TEST` 中存在的物理目标选择：新增与 `OfflinePlayback` 类似但使用真实输出图的 `SpeakerTestPlayback`，只覆盖设备选择与图路由，渲染/淡出/打断沿用生产 `AudioPlayback`/`Clock`；不改变产品 `AudioPlayback` 的 Focus 策略，不请求额外 TCC；已知 Focus 禁止（Denied/Restricted 或已授权且处于专注）以及设备静音/音量为 0/丢失时不播放或立即硬停；显式宿主增益为 `0.08`（不高过设备系统音量/静音），绝不写系统默认设备或音量。`--hardware --speaker` 只做静音参数测量；`--duplex ... --speaker` 使用同一真实引擎、真实云端 Momo 与生产打断路径（麦克风/Speech 仍需既有授权，但不需要 Focus TCC）；目标找不到或路由回读失败立即明确报错。
- 设备监测 tick 热路径只复用轻量标量属性（transport/alive/source 四字码/mute/volume/Focus 状态与 mixer 音量），不做任何设备名或数据源名 CFString 转换，也不做大分配；扬声器选择与播放校验全程只按数值 `transport=builtin + dataSource='ispk' + alive + 有输出` 判定，任意静音或音量属性查询失败即拒绝播放。
- `--duplex stop|replace` 默认遵循产品 Focus 策略；加 `--speaker` 后不需要额外 Focus 授权，用真实 Momo 长句在物理输出播放到已播 ≥350 ms 且口型非零时触发：`stop` 记录触发时已播毫秒/开口/viseme/已收字节、`stop` 调用耗时、同步零口型回调延迟、`residual_budget_ms`、`drain_wait_ms/drain_complete`、`playback_stopped`；`replace` 立即启动新的真实 Momo 短句，记录旧零回调、`revision` 前后、新流首口型与进度、新流已收字节及再次停止。两类停止后都等待离线/真实图排空（`active_playbacks` 归零）再退出，避免 stop 后进程立即退出造成硬切；并输出 `duplex-fade` 行：`fade_callbacks`、`fade_frames`、`fade_first/fade_last`、`fade_max_step`、`post_fade_silent_frames`、`post_fade_nonzero_frames`、`post_fade_callbacks`、`fade_started/fade_completed`、`active_playbacks`、`host_gain`，标记 `observation=software_render_graph physical_delivery=unverified`，明确这些数值来自真实渲染回调的软件观测，不等同于物理声学验证。两类都验证真实云端已出 PCM、口型非零、淡出实际渲染与非假通过。
- `--duplex ptt|cancel|short|silence` 需要预先已授权的麦克风和 Speech（不触发授权弹窗；缺少时 fail fixed）；加 `--speaker` 时同时使用独立扬声器输出，不加时遵循产品 Focus 策略。都同 `--duplex stop` 一样在真实物理输出播放中触发：记录触发进度/开口/字节、`mic_open_ms`（`AVAudioEngine` 输入启动回调）、`state_listening_ms`、`first_frame_ms`（首帧 tap 缓冲）、同步 `zero_callback_ms`、`drain_wait_ms/drain_complete`、`fade_rendered` 及 `duplex-fade` 回调指标。`ptt` 要求真实 final 非空且开麦/首帧时序齐全；`cancel` 报告实际 `final_count`（不再硬编码 0）并验证状态 idle、无 final；`short` 连续 3 次短按并在 transcribing 中立即重按，验证每次重新开麦、代次隔离与最终收敛；`silence` 不说话只测残音误识别，输出 `silence_outcome=no_speech|residual_transcript|asr_fault`、`asr_error`、`final_received/final_chars/final_callbacks/partials/residual_misrecognized`，仅当无 transcript（含 partial）且终态为 `EmptyTranscript` 无语音时通过，任何 transcript 或 ASR 故障均失败。所有新模式只输出数值/状态与固定错误标签，不打印任何真实麦克风文本；`--listen` 也只输出字数而不打印转写正文。已移除冗余 `--duplex-*`/`talk` 探针别名、`--authorize-focus` 与 `--speaker-name`，只保留规范 `--duplex <ptt|cancel|short|silence|stop|replace>` 与 `--speaker [--silent-render (stop|replace only)]`。未加尾录或额外延迟来掩盖末字截断；实机结果由主控外部记录。
- `--duplex stop|replace --speaker --silent-render` 仅用于当前静音的内建扬声器：必须验证路由为内建扬声器且当前设备硬件静音或音量已为 0，否则明确拒绝；只在显式独立测试宿主编译宏中启用，禁用于 ptt/cancel/short/silence 收音模式和产品构建。播放时强制且校验 `mainMixerNode.outputVolume == 0`（并在 tick 中持续监测，非 0 立即硬关图），不修改系统静音/音量/默认设备；源端仍用真实 Momo PCM 走原生产渲染与打断路径，绝不发声。输出 `silent_render=1`、`device_muted/device_volume`、`mixer_output_volume=0.000`、`render_callbacks/render_frames`、淡出指标，并标记 `acoustic_result=unverified`，只验证硬件时钟回调与软件渲染/淡出，不冒充声学结果。普通 `--duplex ... --speaker`（需要实际发声或收音）对静音设备保持拒绝。
- `--mic-cycle [seconds]` 独立真麦周期模式：只检查 Info.plist 用途说明与已授权的麦克风/Speech，不使用扬声器、不检查/请求 Focus、不读环境 key、不创建输出引擎；依次执行真实按/松（默认保持 1.2 s，无语音）、取消、连续 3 次短按并在 transcribing 中立即重按，只计 `capture_started`、`first_frame`、`partial_events`、`final_events/final_nonempty`、`final_count` 与终态/错误码，不存储或打印转写正文；按 `press_release_silence` 与 `short` 的实际结果区分 `no_speech|transcript|asr_fault`，出现 transcript/partial 或 ASR 故障不报告通过。

**离线回环与口型时间轴。** `audio_tests.sh` 使用离线音频图与真实 Keychain/中文语音验证原本地路径、打断、FIFO 可消费帧数归零/刷新与淡入新帧、旧 revision 丢包、5 ms stop 淡出采样斜坡/边界连续/跨回调负采样斜坡/全零尾迹/下一流隔离与 Keychain 辅助接口；沙盒若无 Keychain 权限需在登录会话外部运行。`voice_tests.sh` 在 TMPDIR 生成真实本机中文 AVSpeech PCM 夹具（不提交音频），通过本机 TLS 回环 WSS 协议 mock 分块送入原 `AudioEngine` FIFO/SpeechShape/onPose，断言 A/I/U/E/O 2..6 非平直口型、自然结束与打断精确回 0，并覆盖真实协议顺序 `real-order`（含元数据/事件 ID/15360/23040 B 分片与 3840 B 短尾、完整消费与无回落）、500 ms 分片间隔与默认音频间空闲预算、`response.done` 后清理不误报、odd 字节、错误响应、失败状态/非法事件次序、清理握手关闭、重定向、首包超时/断网/无 key 回落、中途失败丢弃未播云 PCM 并按已播秒数跳过本机前缀（5 ms 淡入单元回归）、HTTP 取消、背压安全接缝、旧包丢弃、ASR 联动（含内存测试输入拒授权/同端侧请求路径/清理、绝对单调残音截止下连续按/保护中松开取消再按/已 stop 立即按/替换不叠加的延迟开麦断言）、重复结束音频检查与合成密钥 canary 日志检查。脚本在成功或失败路径都会先扫描 canary 再回显日志。可导出 CSV 时间轴（列为 `time,mouthOpen,viseme`，`time` 为已消费 PCM 秒，末尾归零行保留最后有效时间而不是重置到 0；mock 与真实云探针一致）：

```sh
AETHERIA_MOUTH_CSV="$TMPDIR/mouth.csv" bash spikes/avatar/native/voice_tests.sh
```

测试会分别输出主线程 stop 的零口型 immediate-zero 延迟、从 stop 到离线图确认停止的独立 graph-stop 延迟与 WebSocket 取消时间；这些数值以当次运行输出为准，不作固定承诺。`audio_tests.sh` 中第 4 种设备丢失场景单独标为 device-loss setter/graph-stop，不把 setter 返回称为 immediate-zero。离线手动渲染不测物理声卡缓冲区/硬件 quantum 边界，也不能宣称声卡实测；实际扬声器静音边界由外部实机另行记录。`voice_tests.sh` 在回显日志前检查合成 canary 不泄漏。

**显式真实云端探针（默认不运行）。** `voice_cloud_probe.sh` 仅由主控显式执行，固定使用上述官方 URL、固定音色 `Momo` 与固定公开合成语料，仅从进程环境 `dashscope_api_key` 读取密钥（不读 Keychain、不写入文件/日志/argv、不打印密钥，探针不进入产品构建或自动测试）；它把真实云端 PCM 经原 `AudioEngine`/FIFO/SpeechShape/onPose（沿用离线手动渲染汇，不依赖 Focus 授权或物理输出设备，不写音频文件）送入 `mouthOpen` 与 `viseme`，并验证不是本地回落。无参数调用保持原单句输出与 `AETHERIA_MOUTH_CSV` CSV 兼容（末尾归零行与 mock 一样保留最后有效时间）：

```sh
# 在交互式 shell 中通过环境提供 dashscope_api_key；勿写入命令行参数或仓库文件
AETHERIA_MOUTH_CSV="$TMPDIR/cloud-mouth.csv" bash spikes/avatar/native/voice_cloud_probe.sh
```

`--suite OUTDIR` 是显式扩展模式，按 case 输出脱敏 JSON 指标与 `time,mouthOpen,viseme` CSV（`OUTDIR/<case>.json`、`OUTDIR/<case>.csv`）；JSON/标准输出只含固定 case 名、已知事件名与归一状态、数值指标，不含密钥、文本、请求、原始事件或错误详情，也不写 PCM/图片文件。固定 case 为 `short`（“妈妈，米，乌，鹅，波。”）、`i-vowels`（短 I 元音对照“衣衣，一一，米粒，细雨，依依。”，可单独 `--cases i-vowels` 选择）、`dialogue`（较长中文对话）、`punct`（含标点停顿）、`stop`（长对话流式播放约 0.85 s 已播、当前开口、多分片且未 done 时主线程停止）、`replace`（同条件替换为新短句真云流）、`fallback-cut`（测试构建在有声流中切断底层 WebSocket task，沿生产失败路径回落 AVSpeech 并自然完成）与 `fallback-timeout`（测试构建在约 0.15 s 播放时暂停读，按生产默认音频间 1.25 s 空闲预算触发真实 idle timeout 回落 AVSpeech，本地发声后再停止）。`--cases` 可用逗号只跑选中 case；`--portrait` 提供已由 R 线验证的 `FLOATMT1` portrait `.avatar` 包路径时，探针在每次 PCM 播放结束后把记录到的真实 `onPose` 时间轴按原时序重放进现有 `Renderer`/`Motion::next`/`publish`/`Audit.metal`（保留 `reading` 的 narrating 语义与真实 `speechRevision`，不合成口型，不写图片，不补造末帧），以真实结束回调闭合状态及实际 MTL 审计核验帧数/口型/末帧闭合与 `StagePool` 峰值不超过 24 MiB：

```sh
# 只跑短句与标点；可再选 --cases dialogue,stop,replace,fallback-cut,fallback-timeout
bash spikes/avatar/native/voice_cloud_probe.sh --suite "$TMPDIR/cloud-suite" --cases short,punct
# 带已验证 portrait .avatar 包（路径由参数提供，不写入输出）
bash spikes/avatar/native/voice_cloud_probe.sh --suite "$TMPDIR/cloud-suite" --portrait /path/to/portrait.avatar
```

套件指标包含请求→WS open、请求→首个非空 PCM 分片 TTFB、首/末分片、`response.audio.done`、`response.done`、`session.finished` 与播放/图关闭时间、完整 done/归一状态、分片数/大小/字节频数表（仅数字）/到达间隔分布、PCM 时长/峰值/RMS/削波/静音尾、viseme 分布、接收事件名顺序与 `unknown_event_count`、是否回落；normal 通过要求 `response.done` 成功且实播帧与收到的 PCM 一致。`stop`/`replace` 记录触发时实际非零开口/已播/已收/分片数，并分别记录主线程调用耗时、stop 开始至同步零回调延迟、旧 streaming 未 done 断言、旧水位/旧 pose 独立校验、旧渲染静音/口型归零，以及从取消到真实 `NSURLSession` task `didComplete`/session invalidated 客户端回调与离线图停止的独立毫秒数（不以调用耗时代替回调，也不代表服务器确认或物理设备停止）。故障注入方法只在 `AETHERIA_VOICE_PROBE` 编译的探针中存在，产品与普通测试构建不包含；回落指标记录触发时实际开口/已播/已收与未 done 状态、失败到回落时点、未播丢弃帧/毫秒、本机前缀跳过帧/毫秒（`skip==played`）、本地 nonzero 样本/已消费帧及真实渲染输出在回落窗口内的峰值、最大相邻采样跳变、缓冲 RMS 跳变、最长静音段、有声间隔、回落前末样本/本地首样本与边界跳变，均为客观证据，不宣称衔接无缝或无声学突变，若实测发现明显爆音或重复需修正后本地回归。真实云、真麦 TCC 与物理扬声器/硬件缓冲区仍由主控在外部环境复验，自动化测试只覆盖本地 mock、离线图与探针编译。

真实云端、真实麦克风 TCC 授权与物理扬声器听感均不在自动测试中执行，由主控在具备网络与登录会话的外部环境复验并记录未验项。

### 桌宠外观与本机空闲陪伴

菜单栏小鱼和桌宠右键菜单共用大小、不透明度和位置设置。看不清桌宠时，从小鱼选择「恢复 100% 不透明度」。锁定位置后仍可点击、滚轮缩放、拖入文件或用菜单换屏。「移至下一显示器」保留相对位置，单屏时置灰。拔掉外接屏会临时回到主屏。「恢复默认位置与外观显示」清除站位，恢复主屏右下角、1.0×、完全不透明并解除锁定。

「主动陪伴设置…」中的情境陪伴默认关闭。开启主动陪伴后可单独授权 1、4 或 8 小时。已有较短采集授权时沿用较早的到期时间。仅在本机判断空闲状态，可随时暂停、撤销空闲采集或关闭情境模式。发布包在 `Contents/Helpers/IdleState` 内置仅限空闲状态的采集器。

在仓外用全新目录验证，共用现有 C03 测试舞台。以下演练只合成窗口内事件和空闲输入。测试夹具由脚本单独编译，发布包不使用夹具。

```sh
bash spikes/avatar/native/build.sh "$OUT" -DPET_INSTRUMENTATION
python3 -B spikes/avatar/native/verify_appearance.py "$OUT/Aetheria" "$C03" "$EVIDENCE"
```

### 数据体检与备份

从小鱼或桌宠右键打开「数据体检与备份」。运行体检时可以继续聊天。结果只显示检查结论、数据库版本和计数。备份保存在新目录里，包含聊天、记忆、遗忘校验标记（如果存在）和经过筛选的外观、声音设置。请把它放在仅自己可访问的位置。不要把备份作为问题报告附件。

「创建一致性备份…」只收录已提交的事务。数据库仍在使用 WAL 时，工具在私有工作区重建 WAL 索引。在检查点频繁切换、无法取得稳定副本时，请稍后重试。工具不复制凭据文件、服务路由、套接字、锁和缓存。发现可识别的密钥模式会停止导出。聊天正文仍可能包含个人机密。

「校验已有备份归档…」在临时目录还原并核对文件、逐表摘要和业务数据，完成后删除临时副本。摘要用于发现损坏，无法证明归档来源。只打开可信备份。需要保留演练结果时，在应用的 `Contents/Resources/Runtime` 下执行下列命令，路径变量应为绝对路径，输出和恢复目录均须尚未创建。

```sh
./python/bin/python3.12 -B -S -E -m spikes.avatar.profile_backup health --state "$STATE"
./python/bin/python3.12 -B -S -E -m spikes.avatar.profile_backup backup --state "$STATE" --output "$ARCHIVE"
./python/bin/python3.12 -B -S -E -m spikes.avatar.profile_backup verify --archive "$ARCHIVE"
./python/bin/python3.12 -B -S -E -m spikes.avatar.profile_backup restore --archive "$ARCHIVE" --target "$NEW_DIRECTORY"
```

恢复不会切换当前资料库。不要用旧备份替换现有资料或遗忘标记。

### 栖光侧栏朗读

在「声音」里开启「朗读回复」，侧栏会用本机语音朗读已成句的流式回复。生成中的内容可能随后被修订。静音、关闭朗读、按 ⌘.、开麦、收起侧栏或切换会话都会终止本轮朗读。快捷聊天仍在回复落库后整段朗读。声卡切换或系统休眠会结束当前音频，设备就绪后发起下一次朗读或按住说话即可。
