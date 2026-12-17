# U-AETHERIA V 系列语音 Spike（V01–V17）

**状态：实验性离线原型，不是生产代码。** 所有文件仅位于 `spikes/voice/`，Python 3 标准库，无第三方依赖；V01–V05/V07/V08/V09/V10/V11/V12/V13 无构建步骤，V06/V14 可选 macOS 原生 helper 需本地 Swift 工具链编译（构建/模块缓存/临时产物限定在 `spikes/voice/` 内忽略目录，不联网、不安装）。V14 默认关闭；离线合成通知必须经过编译后的 Swift helper 规范化与 Python 桥接，不提供 Python 假事件回退。

本切片交付可离线验收的 V 系列语音工程基础：V01 固定文本分段流式播放状态机；V02 增量文本流、可配置确定性等待/停滞超时与积压限制；V03 任意分块 PCM16LE 输入、采样准确分帧、可配置能量 VAD、可替换流式 ASR 传输接口与确定性脚本模拟器，以及显式启用的 VAD 起说 → V02 播放代次打断联动；V04 固定配置的真实 TTS 静默探针 CLI（默认离线确定性模拟，仅显式 `--live` 才读取环境凭据并复用现有 `DashScopeRealtimeTransport` + V02 `PlaybackEngine`，成功导出可复核 WAV 与脱敏 JSON 报告）；V05 固定配置的真实流式 ASR 适配器（默认关闭）与验证探针 CLI（默认离线；`--live` 仅允许两份已知 V04 合成样本 SHA256，24k→16k 低通转换后经 V03 `AsrSession` 边送边识别并输出脱敏时序/唯一终态/归一化 CER 对照报告）。所有自动测试与仓库内离线验收均为离线、本地、合成数据；仓库不提供本地 ASR 模型，V03 脚本模拟器不做音频推断，TTS/ASR 真实适配器默认关闭。V04 的真实 `--live` 路径已由一次独立实测（2026-12-16 macOS arm64，单次样本，脱敏摘要见第 9 节）验证；V05 在 2026-12-16 同北京端点的实连尝试均在握手阶段被 HTTP 401 InvalidApiKey 阻断，两份样本零音频上传，真实转写/CER/延迟尚未验证；V06 增加显式可选的 macOS 原生离线音频输出后端（Swift AVFoundation `AVAudioEngine` offline manual rendering，绝不打开硬件 I/O），按原生实际渲染帧驱动消费/回执/口型并打通无声双向 V03 输入/VAD/显式绑定打断/脚本 ASR 演示，默认纯 Python 输出路径不变；V07 新增显式启用的 16 kHz 帧流式回声抑制/双讲处理器、基于 V06 实际渲染参考的无声端到端联调（复用 V03 VAD、显式绑定打断与脚本 ASR）及离线对照 CLI（无真实硬件/无真实 AEC）；V08 新增显式可选、因果流式的能量口型精细化处理器（直接接 `PlaybackEngine` 实际消费 PCM 与播放时钟）、版本化中立时间轴/30–60 fps 兼容夹具/低刷新绝对时钟采样适配器、静态 SVG 对照与离线 CLI（无音素/viseme 推断、无真实角色/渲染器联调、无硬件）；V09 新增统一可调用的 `VoiceSession` 运行时与离线贯通演示：合成 16 kHz PCM → 可选 V07 回声处理 → V03/V05 VAD/可替换流式 ASR → 临时/最终转写事件，上游显式提交增量文本段 → V02 TTS 播放消费 → 回执与 V08 口型；统一可控时钟、显式能力门控、插话打断与恢复、撤权/取消/关闭、迟到事件/超时/积压边界，仅报告转写/播放回执/错误/口型等工程事件，不做角色/对话/内容决策；V10 在 V09 `VoiceSession` 上增加显式 opt-in 的严格 10 ms 同步双向运行 `DuplexVoiceSession`：每步先由自有 sink 实际渲染 24 kHz 单声道 PCM16LE（含停顿/欠载/非整尾块补零），内部完成 24k→16k 参考重采样后处理匹配的 16 kHz 10 ms 麦克风/混合输入、V07 抑制、VAD/ASR、显式绑定打断、同业务 ID 换代恢复与旧事件/参考隔离；上游无需自己做重采样或提供参考音频，参考只来自本步真实渲染 observer，不复用未播/未来队列；纯 Python 与 V06 原生离线渲染双路径可复验，仍仅工程事件、不联网/不开设备/不自动播音、不做内容/对话/角色决策。V11 在 V10 上增加显式 opt-in 的轻量 `BufferedVoiceSession` 适配层（不另造引擎）：上游任意 bytes-like 分块（含奇数字节/半帧跨回调拼接/空块/大块）进入有界整样本队列，独立整数毫秒输出时钟驱动底层严格 10 ms `step(320 B)`，以整数缩放源位置（1e6）与真实线性插值重采样校正显式 `input_clock_ppm`（支持并验证 ±200 ppm，另有更大偏差/有界抖动对照），启动水位/欠载/尾帧补零/超限原子拒绝/大跳变/尾帧奇字节/换代隔离/取消/关停/回调重入/故障清理全部可核算；另提供按真实单调墙钟持续驱动 V11/V10 工作的单进程离线稳定性 CLI `stability_v11.py`（周期活动播放/轮次、有界无历史传输、RSS/CPU/样本收支/清理/显式通过条件，不含原始音频/路径/凭据）。V12 在 V11 上增加显式 opt-in 的自适应采样时钟偏差估计与动态缓冲控制（`adaptive_clock.py` 与 `BufferedVoiceSession(adaptive_clock=True, ...)`）：控制器只接收 V11 的因果观测（每 tick 已接受输入累计样本、输出时钟累计样本、输出前水位、欠载/拒绝），滑动窗口最小二乘估计输入 ppm（默认 400 次新到样本观测；仅在每 10 ms tick 都有新样本时约 4 s，到货稀疏时延长），带越界限幅、单次估计变化限速、锁定条件；缓冲控制以低通水位误差、死区、比例 trim、每 tick 有效消费 ppm 限速动态调整重采样步长，估计与 trim/effective 分开报告；支持 ±10000 ppm 显式边界、停流冻结/欠载/拒绝后清历史重建、生命周期重置/故障冻结/回调只读保护；真实 ppm 仅由上游驱动端提供，不传给 session/controller，V11 默认固定 ppm 行为不变；稳定报告按成功 V11 帧实际累计推进区分估计/计划快照/实际应用校正/驱动真值，长测按阶段独立校验实际校正方向与量级（冻结/反向/幅度不足失败、零偏允许零校正、短测标不适用不声称已校正）。`stability_v11.py --seconds ... --adaptive` 可选启动双阶段未知真值墙钟报告（默认驱动端 +200→-200 中途换向、分 2 阶段/10 子阶段跟踪、显式通过条件与长测末段误差/收敛/水位判据；短测明确不宣称长时收敛或已校正，1800 秒长测留待本线在干净最终提交上本地独立复验（尚未在本轮执行，不声称已完成））。双路径 demo `--adaptive` 与 `test_adaptive_clock.py` 覆盖无偏差/±200/中途换向/有界抖动/突发/超界/停流/超限拒绝/生命周期/回调/失败/原生回声与口型清理。V13 在 V09–V12 之上增加显式可调用的设备生命周期与异常恢复封装 `DeviceVoiceSession`（不另造引擎，每个设备代次拥有全新的 V12 `BufferedVoiceSession`、调用方 TTS/ASR 传输与资源）：显式启动/停止、路由切换/同 ID 重连、系统中断开始/解除、断流/设备丢失、格式变化（仅接受 16 kHz 输入/24 kHz 输出单声道 PCM16LE，不匹配显式拒绝并安全停用）、时钟回退/大跳变、失败后显式恢复、撤权与最终关闭；强不可变 `DeviceToken`/`DevicePlaybackHandle` 携带实例所有权、单调代次与路由，旧代次 PCM/时钟/控制/系统事件/句柄/迟到回调被拒绝且不污染新会话或其他设备会话；切换/中断立刻停止旧播放并产生唯一终态回执、取消输入/ASR/VAD、口型归零、清理奇字节/缓冲/重采样相位/自适应控制器/回声参考/旧绑定与传输/helper 资源；新代次从空状态开始，旧内容不重发，须由上游显式提交新音频/文本；支持可选系统事件信封 `(device_id, event_seq, observed_ms, lifecycle_generation)` 的重复/乱序/越权/旧代次拒绝及只读诊断/有界历史；`demo_v13_device_lifecycle.py` 纯 Python/V06 原生离线双路径演示与 `stability_v13.py` 单调墙钟短测/1800 秒可复验 CLI（完整 1800 秒留待本线在干净最终提交上本地独立复验，尚未在本轮执行）。V14 增加默认关闭的 macOS 原生音频设备事件桥接：Swift helper 共享有界异步 `NativeNotificationStream`（无 edge 元数据）与同一规范化函数；live 显式 opt-in 路径编译真实 CoreAudio 属性监听、`AVAudioEngineConfigurationChange`（仅本进程特定 engine 实例）与 `NSWorkspace` workspace 休眠/唤醒（仅当前用户 sleep/wake，不是 iOS AVAudioSession）接收代码且本阶段未执行真实监听；默认离线路径用 stdin/管道无 edge 异步通知覆盖同一接收/握手/清理路径，离线不可能触发 live。Python 有界桥接 `NativeDeviceEventBridge` 默认 offline、显式 `native_mode="live_macos"` 才启用 live，严格分离握手/origin/注入；队列满/helper 退出超时/协议错误/`reliability_lost` 事件可靠性丧失 fail-closed 中断当前归属 V13 会话（唯一终态回执、口型零、不误伤外部新代次或撤权/关闭终态、显式恢复），显式恢复/外部换代/重订阅隔离队列、在途、旧管道与旧 Swift 快照；硬件配置变化保守归一化 `configuration_changed`，不把硬件采样率伪映射为 V13 双端逻辑 PCM；仍全部离线、本地、合成验证；无真实设备/声卡/麦克风/扬声器/联网/凭据/自动播音、不做内容/对话/角色决策；V15 在 V13/V14 上增加默认关闭、显式启动的单所有者有界可停止语音运行循环 `DeviceVoiceRuntime`：单 worker 线程独占 `DeviceVoiceSession` 与 `NativeDeviceEventBridge`，多生产者共享有界命令容量，控制/事件优先与公平突发上限，工作线程按需执行宿主提交的 V13 PCM/推进/播放控制及编译 Swift 离线异步原生事件，`stop`/`revoke`/`close` 清空挂起请求并回收线程/helper，旧 token/句柄/跨实例/迟到或取消排队命令不作用于新代次，helper 异常/可靠性丧失保持 V14 fail-closed 与显式恢复语义；仅受控离线 Swift 异步通知验证，无真实 live/硬件/权限，V14 详见第 19 节，V15 详见第 20 节；V16 在 V15 之上增加显式 opt-in、默认关闭的单调墙钟自动驱动与有界输出消费（同一 V15 worker 无需宿主 `advance_output` 即真实推进 V13 输出/口型/终态，宿主通过有界 `poll_output()` 消费带代次/时间/实际渲染增量/逐步真实消费帧/口型/回执的脱敏输出项；回执以固定身份 `(generation, playback_id)` 区分已生成/已交付并有界去重，旧代次/取消/停止/关闭清除旧普通输出且未读关键终态逐条保留不拼接、全关键满硬上限显式失败；`V13.diagnostics.consumption` 区分终态累计与实际渲染逐步消费，`advance` 的 `consumed_frames_delta` 来自当前渲染 sink 实际源帧增量而非终态累计；长停顿/时钟错误/推进异常在故障安全停用同时通过 worker 锁外 V13-gated 取消结束活动播放、清旧普通输出与口型归零，`resume_auto()` 不续播旧内容；自动模式禁止任何手动推进，保留 V01–15 手动模式与默认 API；`stability_v16` 独立逐笔核对动作/自然完成/关闭回执 `(generation,playback_id,consumed_frames)` 与计数守恒，按短/长运行分别施加严格墙钟推进毫秒/偏差与跳过损失门槛，仍仅受控离线 Swift 异步通知验证，V17 在 V16 自动驱动循环内增加默认关闭、显式 opt-in 的离线实际渲染 PCM 输出流 `auto_pcm_output`：复用同一 V15 worker、V13 设备会话、V11/V10 真实渲染链（含 V06 离线 manual rendering），不二次模拟、不另造引擎/线程，默认手动/自动 API、门控、固定 TTS/ASR 与 A 角色内容策略全部不变；仅显式 `auto_advance=True, auto_pcm_output=True` 时，V10 每个已验证的真实 10 ms 渲染步（24 kHz 单声道 PCM16LE 240 帧/480 字节，实际消费源帧+同步补静音）经 opt-in observer 进入有界 PCM 流，由单所有者 `RuntimePcmConsumer` 消费；帧携带实际渲染源帧/补静音、样本时间、渲染/设备时钟、单调时间、口型、V16 输出项序号与终态关键项序号，慢/无人消费按最旧丢弃并显式 `discontinuity/dropped_before_*` 与延迟上限，旧代次/切换/打断（含 VAD barge-in）/取消/禁用/撤权/故障/关闭清除旧队列 PCM，关键终态仍仅由 V16 输出流规范保留不丢不重；PCM 不进入诊断/repr/日志/落盘，详见第 22 节。

### V 系列范围真实状态

| 范围 | 当前状态 | 真实实现 / 模拟与未验边界 |
| --- | --- | --- |
| 音频处理 | **已实现离线真实基础处理** | 真实代码：PCM16LE 单声道 8/16/24/48 kHz（含 16 kHz）分帧、任意分块/奇数字节拼接、样本级时间定位、结束残帧/不完整样本规则、能量 VAD（起说确认、噪声抑制、短停顿、前滚、尾静音、连续多句、最长句/缓冲上限、明确事件）。**不是**真实设备 AEC/神经网络 VAD；不录音、不开设备。V07 另增显式启用的离线回声抑制/双讲处理原型（在合成矩阵/两份 gitignored 开发回归 WAV 材料/离线原生渲染参考上验证，见第 12 节）。 |
| ASR（语音识别） | **V03 脚本模拟器 + V05 可选真实流式适配器（默认关闭）与验证探针（离线自动验证；真实握手 401 未打通）** | 真实代码：V03 可替换流式 ASR 传输接口、`AsrSession` 会话管理（边输入边送、partial/final、唯一终态、取消/替换/关闭/超时/错误/有界队列/迟到隔离；V05 扩展仅调用时凭据透传且 `_Recognition` repr 隐藏/队列与终止清理）；V05 `DashScopeAsrRealtimeTransport`（固定北京 `qwen3-asr-flash-realtime`、16 kHz mono PCM16LE、Manual 模式 `turn_detection=null`/语言 `zh`/`pcm`，单活动识别，默认 `enabled=False`，严格 TLS，不自动切模型/域名/重试；失败握手只传递合法结构化 HTTP 状态码并由 observer/报告映射安全分类）；`asr_probe.py`（V04 WAV→24k/16k 低通转换→按真实节奏分块送 `AsrSession`→脱敏 JSON/时序/唯一终态/CER 对照；固定两份 live SHA256 白名单不可绕过；首因主错误不级联；敏感/过长转写报告脱敏）。自动测试仅用伪 WebSocket、合成音频与 mock 握手/连接/环境，**不联网不接触真实凭据**；V03 `ScriptedAsrTransport` 仍仅脚本、不做音频推断。2026-12-16 北京同端点实连在握手阶段被 HTTP 401 InvalidApiKey 阻断（独立 CLI 握手校验证实），两份样本零上传，真实 CER/延迟未验。 |
| TTS（语音合成） | **离线模拟 + 可选真实适配器（默认关闭）+ V04 静默探针（离线自动验证；真实 `--live` 已独立实测一次）** | 真实代码：V01/V02 播放状态机与模拟流式传输、可选 `DashScopeRealtimeTransport`（固定 `qwen3-tts-flash-realtime`/`Momo`/北京端点，默认 `enabled=False`）、V04 `tts_probe.py`（复用现有适配器与 V02 引擎；默认离线，仅显式 `--live` 读 `DASHSCOPE_API_KEY` 并注入调用凭据；输出目录独占锁/同名文件与软链拒绝、不覆盖历史）。2026-12-16 macOS arm64 一次独立 `--live` 实测：WSS 鉴权/握手/两段 commit/11 个 PCM delta/2 次 response.done/1 次 session.finished/正常关闭、WAV/回执/口型校验通过（脱敏摘要见第 9 节）。自动测试仍仅用伪 WebSocket/离线场景，不联网；单次样本不构成稳定性能或主观听感结论。栖光 TTS 固定配置未改动。 |
| 流式播放 | **已实现离线真实状态机 + V06 可选 macOS 原生离线渲染后端（默认 Python 路径不变）** | 真实代码：`PlaybackEngine` 固定/增量按序消费、确定性无声时钟 `DeterministicSilentSink`、回执、口型、超时/积压限制、显式打断/取消/替换/关闭；V04 探针用 `RecordingSilentSink` 记录并复核实际消费字节、WAV、回执和口型；V06 新增显式选择的 `MacOSNativeAudioOutput`（Swift `AVAudioEngine` offline manual rendering，无硬件 I/O、无静默回退），按实际渲染样本帧驱动消费/回执/口型，区分累计渲染时钟（含欠载/暂停静音）与每播放代次实际消费源帧，支持任意碎片、非整 tick 末块、暂停/恢复、清队列、超限/异常清理和原生波形误差复核。传输为模拟或默认关闭适配器；**未开真实声卡、未播音**。 |
| 打断 | **V01/V02 引擎控制 + V03 显式联动（默认关闭）+ V06 无声双向联调（V07 增加离线回声抑制/双讲保护原型）** | 真实代码：`engine.interrupt/cancel`；V03 `BargeInController` 默认关闭，必须显式启用并由外部把精确 `input_generation` 绑定到 V02 `playback_id`，仅 VAD 确认的 `speech_start` 可发起一次打断；不按复用的 `turn_id` 打断，不判断角色/对话策略。V06 无声双向场景在原生离线输出播放中同步喂入独立 16k 合成 PCM，复用能量 VAD、显式绑定控制器与脚本 ASR：静音/短噪声不误打断、确认起说只打断匹配代次一次、口型清零、新播放恢复、迟到旧事件无害。离线测试覆盖缓冲回收、唯一 `interrupted` 终态与口型复位；**无真实双工设备、无麦克风/扬声器、无 AEC/回声消除**，未验真实声学双工。 |
| 口型时间轴 | **已实现离线能量近似（V04 导出校验 + V06 原生渲染源帧驱动 + V08 可选平滑/时间轴适配器）** | 真实代码：V01/V02 由实际消费 PCM 能量驱动 `LipSyncCue`（audio/underrun/reset），终态/打断/超时清理归零；V04 成功报告导出完整时间轴并验证末尾 `reset` 归零；V06 口型由原生渲染出的源 PCM 帧驱动，欠载/暂停静音不计入源帧，打断/暂停/恢复/完成均归零；V08 新增默认关闭的 `LipSyncProcessor`，只接实际消费 PCM/播放时钟，做窗 RMS/底噪门限/快起慢落/静音欠载有界归零，输出版本化中立时间轴与 30/60 fps 静态夹具（非 100 Hz 点列）、绝对播放位置采样与断点即零适配器；仍非音素/viseme 真值，未实听调参，无真实角色/渲染器或声卡输出验证（见第 13 节）。 |
| 统一会话运行时 | **已实现离线可调用的 V09 `VoiceSession`（复用 V01–V08 边界；模拟 ASR/TTS + 纯 Python/V06 原生无声路径）** | 真实代码：组合可选回声处理器、V03/V05 输入/VAD/ASR 管线、V02 `PlaybackEngine` 与 V08 `LipSyncProcessor`；上游显式提交增量文本段，V09 不将转写自动送去 TTS，也不做角色/行为/对话/内容决策；统一 `advance(ms)` 可控时钟、显式 opt-in 能力门控（默认 Voice/口型/回声/打断关）、强句柄对象所有权与可选 handle 延迟控制校验、参考队列原子预检/清半帧、插话打断与恢复、撤权/取消/关闭、迟到事件/超时/积压与有界历史（V09 持有回执/lipsync/ASR 历史均可配置上限与截断观察，V01–V08 独立默认 API 不变）、资源释放；只输出 `vad`/`barge_in`/`transcript`/`segment_receipt`/`turn_receipt`/`lip`/`error` 工程事件（`to_dict()` 非自动脱敏）。真实 TTS 固定北京 `qwen3-tts-flash-realtime`/`Momo`，真实 ASR 固定北京 `qwen3-asr-flash-realtime`（在线认证/握手未验证，V09 不提供凭据透传/在线通路）；V09 离线默认不依赖、不联网、不读凭据，详见第 14 节。 |
| 同步双向运行 | **已实现离线可调用的 V10 `DuplexVoiceSession`（V09 上 opt-in 严格 10 ms 步进；纯 Python/V06 原生无声路径）** | 真实代码：`duplex_voice.DuplexVoiceSession` 复用 V09/V07/V08/V02/V03/V06/V04 重采样等既有组件，不另造引擎；每步 `step(mic_pcm)` 先实际渲染并捕获 24 kHz 完整渲染块（含欠载/非整尾块/暂停补零，纯 Python `RenderedSilentSink` 与 V06 `rendered_observer` 同语义）→ 内部 24k→16k → 处理匹配 10 ms 输入 → 可选 V07 抑制 → VAD/ASR/显式绑定打断/口型/回执；原 `advance`/`poll`/`feed_input_pcm`/`push_reference_pcm` 互斥拒绝，无手动参考入口，防止重复驱动/未来参考/静默错位；异常时钟/渲染/回声失败终止该步且不重放输入；纯 Python 与原生离线路径均无硬件/网络/设备/自动播音，摘要脱敏，详见第 15 节。 |
| 不定长输入/时钟偏差/连续稳定性 | **已实现离线可调用的 V11 `BufferedVoiceSession`（V10 上显式 opt-in 适配；纯 Python/V06 原生演示 + 墙钟稳定性 CLI）** | 真实代码：`buffered_voice.BufferedVoiceSession` 复用 V10 `DuplexVoiceSession` 实际渲染/回声/VAD/ASR/回执/口型/清理语义，不另造引擎；任意分块/奇数字节跨回调拼接、有界队列、启动水位与整数毫秒输出时钟、整数缩放源位置线性插值重采样校正显式 ±ppm 偏差、欠载零帧与终尾补零独立核算、超限前原子拒绝、大跳变/非法参数拒绝、旧代次字节清理隔离、回调重入/致命失败清理；`stability_v11.py` 按真实 `time.monotonic` 连续运行并输出脱敏资源/样本收支/通过条件报告，支持 1800 秒独立复验；纯 Python 与 V06 原生离线路径均无硬件/网络/设备/自动播音，详见第 16 节。 |
| 自适应时钟估计/动态缓冲控制 | **已实现离线可调用的 V12 `AdaptiveClockController` + `BufferedVoiceSession(adaptive_clock=True, ...)`（V11 上显式 opt-in；双路径 demo + 稳定性 `--adaptive` CLI）** | 真实代码：仅用 V11 因果观测（接受累计/输出累计/输出前水位/欠载/拒绝）做有界窗口最小二乘 ppm 估计与动态缓冲 trim/effective 消费速率控制，整数毫秒/整数缩放源位置连续相位、线性插值真实 PCM、样本/字节/时钟守恒不变；显式参数上下限 ±10000 ppm、最坏边界最小队列、限速/死区/锁定条件、停流冻结与恢复重建、超界钳制不假锁、超限拒绝恢复、生命周期/致命失败清理、回调只读保护；真实 ppm 不传控制器；`stability_v11.py --adaptive` 默认驱动端未知真值 +200→-200 分阶段报告（短测不宣称长时收敛），`demo_v11_buffered.py --adaptive` 保留 V10 实际渲染/回声/打断/恢复/口型；纯 Python/V06 原生离线路径无硬件/网络/设备/自动播音，详见第 17 节。 |
| 设备生命周期与异常恢复 | **已实现离线可调用的 V13 `DeviceVoiceSession`（V12 上增量；纯 Python/V06 原生演示 + 墙钟生命周期稳定性 CLI）** | 真实代码：每个设备代次拥有全新 V12 `BufferedVoiceSession` 与全新调用方 TTS/ASR 资源，复用 V09–V12 真实渲染/回声/口型/VAD/ASR/自适应/清理语义，不另造引擎；显式 `start`/`stop`/`switch_route`/`reconnect`/`format_change`/`system_interrupt_start`/`system_interrupt_end`/`device_lost`/`stream_disconnected`/`recover`/`revoke`/`close`；强所有权/单调代次 token 与句柄隔离、旧代次 PCM/时钟/控制/系统事件/回执/回调拒绝，可选 `(device_id, event_seq, observed_ms, lifecycle_generation)` 信封重复/乱序/越权/旧代次拒绝；`set_voice_enabled` 跨重建持久、`lip_processor` 等有状态选项禁止复用、统一外层只读重入保护（工厂/transport/销毁回调拒绝嵌套修改）、清理失败显式 `cleanup_failed`、中断期间损失保持并须先显式解除再恢复、延迟打断/取消可带 handle 精确匹配；切换/中断立即停旧播放唯一终态回执、取消输入/ASR/VAD、口型归零、清奇字节/缓冲/相位/自适应/回声参考/绑定，关闭旧传输/helper；新代次空状态旧内容不重发；纯 Python/V06 原生离线 demo、严格门限短墙钟/65 秒默认周期 12 秒分支与 1800 秒可复验 CLI、有界诊断/历史/清理；无硬件/网络/凭据/自动播音/内容策略，详见第 18 节。 |
| 原生设备事件桥接 | **已实现默认关闭的 V14 `NativeDeviceEventBridge`（V13 上 opt-in；显式 live opt-in + 共享 Swift 异步流离线验证；真实监听未执行）** | 真实代码：Swift helper 共享有界异步 `NativeNotificationStream`（无 edge），真实编译 CoreAudio 属性监听/本进程特定 `AVAudioEngineConfigurationChange`/`NSWorkspace` 休眠唤醒接收（仅显式 `native_mode="live_macos"` 启动 `--live-device-events`，默认 offline 不可能触发 live）；live 安装失败不宣称成功、正确 token/代次失效、主线程 RunLoop + 后台 stdin reader、回调仅入队不阻塞、设备默认变化刷新 coalesce 且刷新失败上报 reliability_lost；硬件配置变化保守 `configuration_changed`、不伪映射 V13 逻辑格式、大 observedMs 安全整数域；离线 stdin/管道无 edge 异步入队覆盖同一接收/握手/清理路径，握手先于事件。Python 有界桥接校验握手/协议/订阅/代次/队列/行/超时/异常清理，经当前原 V13 token 映射生命周期；队列满/helper 异常超时/协议错误/`reliability_lost` fail-closed 中断当前归属会话（唯一回执/口型零/不误伤外部换代或撤权关闭/显式恢复），显式恢复/外部换代/重订阅清队列+在途+旧管道+Swift 快照，不跨进程传/重构 token，不自动续播/绕过门控；区分桥接 safety hold 与普通 V13 中断 hold、普通中断保持不被 recover 擅自解除，恢复/重订阅 helper 重启失败安全停用并可重试、safety_held 时拒绝 resubscribe 无孤儿 helper；握手粘包/分片保留、退出子进程失败握手优先、协议字段类型安全 fail-closed；真实硬件监听与 live 模式本阶段未执行，详见第 19 节。 |

## 1. 边界与非目标

### 属于 V 系列（V01/V02/V03/V04/V05/V06/V07）

- 接收上游已经决定好的轮次、分段顺序、文本和段 ID；V02 增量接口只按序追加 A 已定稿的段，不生成/改写文本段。
- 按段严格顺序播放；首块到达即可消费，不等待整段合成结束；增量轮次首段尽快播放并可续接。
- 显式打断、主动取消、新轮次替换、关闭释放；增量输入封口前段结束不会提前结束轮次，同一轮只有一次终态。
- 传输事件按内部 `playback_id` 隔离；迟到块/结束/错误回调与旧代次增量控制丢弃/拒绝，包括业务 `turn_id`/`segment_id` 被复用的情况。
- 在线性确定性时钟上真实按 PCM 块消费；每块可观察消耗字节、帧数、位置。
- 输出段/轮次播放回执，区分“传输已收齐”与“输出已播完”，终态唯一。
- 由实际消费的 PCM 能量近似口型开合，输出时间轴与停止归零。
- V02 可配置等待/停滞超时（未继续/未封口、已追加无音频、中途停滞）、分阶段判定与异常清理，不自动重试/回退。
- 模拟流式传输、合成 PCM、离线演示与回归测试。
- 可选显式启用的 DashScope 真实 WebSocket 适配器（默认关闭，伪 WebSocket 离线测试；V02 同轮单连接增量串行 commit）。
- V03 音频输入：接收外部任意分块的合成 PCM16LE 单声道流（支持 8000/16000/24000/48000 Hz，至少含 16 kHz），按样本准确分帧与时间定位；跨块/奇数字节拼接；`finish()` 完整尾样本输出不补零短帧、单个不完整样本字节丢弃并计数；不合支持格式显式拒绝。
- V03 可配置能量 VAD：起说确认、瞬时噪声拒绝事件、突发内短暂停顿不碎句、前滚保留、尾静音结束、连续多句、最长句兜底、时长/缓冲有界与明确事件；不声称降噪/回声消除/真模型识别。
- V03 可替换流式 ASR 传输接口 + 确定性脚本模拟器：实际检测到的语句按序送 PCM 分块，接收临时/最终文本（脚本模拟、非音频推断）；结果/回执含 `turn_id`、唯一内部识别代次、句 ID、样本/时间范围与唯一终态；取消/替换/关闭、确定性超时、服务/协议/传输错误、重复/乱序/迟到事件与相同业务 ID 复用安全，资源清理后可继续；有界并发与等待队列；partial 不当作最终提交，不自动转入对话，不写日志或持久化。
- V03 显式打断联动：默认关闭；外部提供精确 `input_generation` ↔ V02 `playback_id` 绑定，仅在 VAD 确认起说（`speech_start`）后对匹配播放代次发起一次打断；静音/短噪声/迟到回调/已替换播放/复用 `turn_id` 不误伤；不判断角色或策略。
- V04 静默 TTS 探针：固定两条短文本、单次会话；默认离线确定性模拟（无网络/无凭据读取）；仅 `--live` 经环境变量注入凭据并复用现有 DashScope 适配器 + V02 引擎；`session.updated` 后追加第一段，第一段开始返回有效音频后追加第二段，显式 `end_input` 封口一次、不自动重试；真实墙钟总时限与超时/异常清理；成功导出通过校验的 WAV + 脱敏 JSON 报告（时序、音频质量、协议白名单观察、回执/口型摘要），无输出冲突时失败仅留脱敏诊断报告且非零退出、不留下伪成功音频；已有同名输出/软链或锁占用时直接非零拒绝且不改历史。
- V05 真实流式 ASR 适配器与验证探针：默认关闭、固定北京 `qwen3-asr-flash-realtime`/16 kHz mono PCM16LE/Manual `turn_detection=null`/`zh`/`pcm` 配置，严格 TLS，无自动切换/重试；单适配器同一时间仅一个活动识别（与 `AsrSession` 组合使用 `max_active_recognitions=1`，待处理队列可另行有界）；默认离线完全不读凭据/不联网；仅显式 `--live` 读取 `DASHSCOPE_API_KEY` 注入调用凭据，并仅接受固定两份已知 V04 合成样本 SHA256 白名单（无公开自定义白名单入口，单次有界读取→SHA256→同字节解 WAV，未知文件在联网前拒绝）；24 kHz→16 kHz 低通防混叠转换与长度校验；整句按真实墙钟节奏分块送入 V03 `AsrSession` 流式 open/send/poll/end，等待 `session.updated` 后 append，结束发送 commit 一次、`session.finish` 一次；Manual 模式即使 `.text` 在 commit 前到达也仅作为临时 partial，不提前 final；处理 `committed`/`item.created`、`text+stash` 预览（不累加）、唯一 `completed`（空白不得成功）与 `session.finished` 后关闭；最终回调不早于服务结束事件；墙钟总时限/清理；失败握手结构化 HTTP 状态码经 observer/报告映射安全分类（如 401→`http_401`/`authentication_failed`，403/429/一般握手/TLS/连接分开），首因作为主错误且不合成未达阶段级联故障，区分从未建连与建连后未清理；报告只保留受限已知合成样本中文转写，可疑凭据/标识/过长文本脱敏；输出脱敏 JSON 汇总单调时序（区分服务端事件观测与本地派发）、送音帧数/事件计数、关闭、唯一终态、链路成功与文本吻合分离、归一化/编辑距离/CER；输出目录复用防覆盖安全机制；不自动进入对话。
- V06 macOS 原生离线音频输出与无声双向联调：默认 `DeterministicSilentSink` 路径不改；显式选择 `MacOSNativeAudioOutput` 时通过本地编译的 Swift helper 调用系统 `AVFoundation`/`AVAudioEngine` 的 offline manual rendering（绝不打开音频硬件 I/O、不联网、无第三方依赖、不可用时显式失败且不静默回退）；PCM 由原生端实际渲染并返回原生 PCM/波形统计，Python 侧校验帧数/状态/base64/波形误差（tolerance LSB）后按实际渲染源帧驱动 `PlaybackEngine` 消费、回执和口型；累计渲染时钟包含欠载/暂停静音，源帧按播放代次独立计账，非整 tick 末块只计真实源帧；支持顺序分块、任意字节碎片、pause/resume 模拟输出中断、flush 清队列、打断/换轮旧音频无残留、迟到旧事件隔离、队列/帧数限制与 helper 异常/超时/kill 清理；无声双向场景复用 V03 16k 合成输入、能量 VAD、显式 `BargeInController` 绑定与脚本 ASR，验证短噪声不误打断、确认起说只打断匹配代次一次、口型清零、新播放恢复、迟到旧事件无害；无真实双工设备/AEC/声卡播音。
- V07 播放回声抑制与双讲打断离线原型：默认关闭的显式启用 16 kHz 单声道 PCM16LE 10 ms 帧流式 `DuplexEchoSuppressor`（FFT 块自适应回声估计/线性抑制 + 双讲冻结；输入仅麦克风帧与实际渲染远端参考帧，不含通道参数/近端真值/未来样本/队列未播数据）；V06 `MacOSNativeAudioOutput` 可选 `rendered_observer` 输出校验后的完整实际渲染块（含欠载/暂停静音）；无声端到端场景用实际渲染参考合成未知延迟/增益/噪声/轻度多径回声与独立近端，复用 V03 能量 VAD/显式绑定 `BargeInController`/脚本 ASR 对照未处理与处理后；离线 CLI 支持合成矩阵与显式 `--input-wav` 只读 24k WAV 充当远端（复用已有 24k→16k 重采样）；无真实设备硬件 AEC/真实声学双工/真实 ASR 推断。
- V08 口型精细化与角色动画时间轴接口：默认关闭/显式启用的 `lip_timeline.LipSyncProcessor` 通过 `PlaybackEngine(..., lip_sync_processor=...)` 可选钩子只接收实际消费的 PCM 与 `LipSyncCue` 播放时钟（复用既有 `LipSyncCue`/`on_lipsync` 默认行为不变）；以 10 ms 滑动 RMS 窗、底噪门限/归一化、快起慢落与 200 ms 静音/欠载有界归零产生能量开合（明确不是音素/viseme）；严格显式绑定 + `binding_generation` token + `turn_id`/时序校验，绑定播放代次/`scope_id`/`character_id`/能力门控与 Voice 启用，支持打断/取消/失败/替换/关闭/显式撤销/角色切换立即归零释放并清空旧轮数据，拒绝旧/乱序/重复/跨代次输入，纯文字/未消费队列不出有效开合；引擎处理器回调置于原重入保护内并拒绝非有限/不合理时钟；提供版本化 `v08.lip-timeline.v1` 中立绝对时钟时间轴（含窗口元数据与截断拒绝完整夹具）、`v08.avatar-lip-fixture.v1` 相对时钟 30/60 fps 兼容夹具（非空 `playback_id`、`timeline:[{ms,value}]`、断点零点、末点=时长归零、网格/渲染误差边界分开）、`AvatarLipTimelineAdapter`/`avatar_lip_example.js` 绝对帧位置采样、过时帧跳过、断点即零与无累积漂移示例；只读核对既有 R/H `coordinator.js`/渲染器 lip 约束而不改真实 R/H 文件；CLI 默认合成回归、可 `--input-wav` 只读 24k mono PCM16LE WAV，显式 `--output-dir` 通过 `probe_io` 独占锁/无覆盖原子写入 JSON 时间轴、夹具、指标与独立静态 SVG（原点相对坐标、边界对齐、无内部输入代号）；V06 原生离线路径与纯 Python 路径分别显式报告，不假称原生运行。

### 不属于本 Spike（归 A 或后续线）

- E/M/P/B、对话策略、角色判断、文本分段/改写/润色、情绪或人设决策；V01–V09 不改写上游文本、不生成分段、不决定 VAD/ASR 结果何时进入对话、不自动把 ASR 文本路由到对话或角色；V05 只固定对接北京 DashScope 流式 ASR，不自动选择/切换服务商、模型或域名，也不把参考文本作为 ASR 提示词；V06 不因原生输出/打断改变角色、对话策略或播放文本；V08 不判断角色动作/表情/人设/语义策略，不生成 viseme/音素，不读取文字/收包/未播放队列决定口型，角色映射与真实渲染仍归 R/H；V09 只组合工程边界并报告脱敏工程事件，上游提交什么文本段就只按段提交播放，不自动从转写生成回复/文本、不做角色/行为/对话/内容决策。
- 真实录音、麦克风权限、真实 ASR 模型本地推理（V03 脚本模拟器不做音频推断；V05 仅显式 `--live` 调远端适配器，自动测试不联网）、真实音频设备播放、自动播音、音量/焦点/设备切换、真实声学降噪/AEC/神经 VAD。V06 只做 macOS 系统音频框架的离线 manual rendering，不打开声卡/麦克风/扬声器，不验证真实硬件输出、真实双工设备或声学回声消除。V08 不启动浏览器、真角色资源或真实 Live2D/Web 渲染器，不修改 R/H 的 `renderer.js`/`coordinator.js`，协调器验证仅以只读本地 Node + 合成适配器核对字段契约，不宣称完成真实角色联调。
- 模型、音色、服务商的选择或切换逻辑；不自动重试、不自动降级、不切换 Provider；栖光 TTS 固定配置不因 V03 改动。
- 持久化、归档、历史回放、消息账本、关系事件结算；ASR 文本/音频不写日志或磁盘。
- 自动测试中的真实联网验收与生产级网络健壮性（真实 DashScope TTS/ASR、重连、代理、限流等）；V04 独立实测记录见第 9 节；V05 2026-12-16 北京实连在握手 HTTP 401 InvalidApiKey 阻断、样本零上传，真实服务路径未打通、CER/延迟未验。
- V04 的主观听感质量判断、真实声学播放/录音，或把真实 `--live` 单次实测纳入自动测试/稳定性能承诺；自动回归仍离线，真实服务重复性、其他网络/异常路径与主观听感不在本次单次实测结论内。

### 栖光固定配置（不静默变更）

| 项 | 固定值 |
| --- | --- |
| 服务/地域 | 阿里云 DashScope（北京 `cn-beijing`） |
| 模型 | `qwen3-tts-flash-realtime` |
| 音色 | `Momo`（官方音色名称“茉兔”） |
| 实时 WebSocket | `wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=qwen3-tts-flash-realtime` |
| 兼容接口基址 | `https://dashscope.aliyuncs.com/compatible-mode/v1` **仅兼容接口基址，不用于实时语音** |

适配器把上述模型/音色/端点写成常量，不提供静默覆盖或回退；服务端回报的 `model`/`voice`/`mode`/`response_format`/`sample_rate` 与预期不符时直接失败并输出错误回执。默认 `enabled=False`，不会触发任何连接。V03 未改 TTS 配置；V04 未改 TTS Momo 与端点；V05 也不改 TTS Momo 配置。

V05 ASR 固定配置（不静默变更，不自动切换）：

| 项 | 固定值 |
| --- | --- |
| 服务/地域 | 阿里云 DashScope（北京 `cn-beijing`，沿用 V04 已验收域名；不自动切换到 workspace 域名） |
| 模型 | `qwen3-asr-flash-realtime` |
| 实时 WebSocket | `wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=qwen3-asr-flash-realtime` |
| 输入音频格式 | `input_audio_format="pcm"`，`sample_rate=16000`，单声道 PCM16LE（Base64 append） |
| 转写配置 | `input_audio_transcription={"language":"zh"}`，`turn_detection=null`，Manual 模式 |
| 结束/关闭 | 结束句 `input_audio_buffer.commit` 一次、`session.finish` 一次；等待 `session.finished` 后关闭 |

V04/V05 探针在打开会话前再次校验固定常量、启用状态与音频格式；`--live` 沿用现有 `StdlibWebSocket` 的默认严格 TLS 证书校验，不回退服务/模型/音色/域名或跳过证书校验，不自动重试。

## 2. 文件

| 文件 | 作用 |
| --- | --- |
| `voice_engine.py` | 核心状态机（V01 固定分段 + V02 增量/超时/积压上限）、回执/口型数据结构、默认 `DeterministicSilentSink`、传输与输出抽象、PCM 能量计算（V06 未改动默认 Python 路径） |
| `synthetic.py` | 合成 PCM16LE 单声道音频（正弦、静音、按文本确定性的类语音包络） |
| `simulated_transport.py` | 离线模拟流式传输（固定/增量追加、计划事件、手动投递、迟到回调注入） |
| `dashscope_realtime.py` | 默认关闭的 DashScope `qwen3-tts-flash-realtime`/`Momo` 适配器（固定分段 + 增量串行队列；V04 可选脱敏 `observer` 诊断钩子） |
| `ws_client.py` | 标准库最小 RFC 6455 WebSocket 客户端（真实 TTS/ASR 适配器默认连接器；默认严格 TLS 校验；失败握手仅携带合法结构化 `http_status`，TLS/连接异常分类固定，默认隐藏原始异常/响应内容） |
| `probe_io.py` | V04/V05 共用输出安全机制：独占锁、同名文件/目录/软链拒绝、原子不覆盖硬链发布与 inode 所有权清理、CLI 参数错误脱敏 |
| `dashscope_asr.py` | V05 默认关闭的北京 DashScope `qwen3-asr-flash-realtime` 流式 ASR 适配器（Manual 模式、16 kHz mono PCM16LE、单活动识别、消息队列、commit 前 `.text` 仅临时 partial、事件状态机、终态延后、结构化失败握手分类与脱敏 observer、仅调用时凭据） |
| `asr_probe.py` | V05 流式 ASR 验证探针 CLI/API：固定两份样本 SHA256 不可定制白名单与单次有界读取、24k→16k 低通转换/长度校验、按真实节奏分块送 V03 `AsrSession` 并 poll、墙钟时限/清理、首因主错误/连接与清理诊断、受限转写脱敏、脱敏 JSON/时序/唯一终态/归一化 CER/链路与文本对照、输出安全 |
| `tts_probe.py` | V04 静默 TTS 探针 CLI/API：固定两条文本的两段增量流程、真实墙钟总时限、离线模拟/显式 `--live`、质量/回执/口型校验、WAV + 脱敏 JSON 报告、协议白名单观察；显式输出目录独占锁、同名文件/软链拒绝、原子不覆盖发布与本次文件所有权清理 |
| `demo.py` | V01 固定分段离线演示 |
| `demo_incremental.py` | V02 增量文本流、封口、超时与异常回收离线演示 |
| `audio_input.py` | V03 PCM16LE 分帧器、结束残帧/不完整样本规则、能量 VAD 与输入流事件 |
| `streaming_asr.py` | V03 可替换流式 ASR 传输接口、确定性脚本模拟器、`AsrSession` 与 `VoiceInputPipeline`（V05 增加可选仅调用时凭据透传，不存请求/结果/诊断；`_Recognition.transport_credential` 不参与 repr/比较，启动或终止即清空） |
| `barge_in.py` | V03 显式 opt-in 的 `BargeInController`（输入代次 ↔ V02 playback_id，一次打断） |
| `demo_voice_input.py` | V03 分帧/分块不变性、能量 VAD、边输入边送脚本 ASR（句末前 partial）、显式打断与超时恢复离线演示 |
| `native_audio_renderer.swift` | V06 Swift 原生离线渲染 helper：`AVAudioEngine.enableManualRenderingMode(.offline)`、`AVAudioPlayerNode`→主混音→输出节点离线渲染、JSON-lines 协议、原生 PCM16/波形统计、每次 `renderOffline` 前后 `manualRenderingSampleTime` 采集与增量校验；无硬件 I/O、无网络 |
| `build_native_audio.py` | V06/V14 helper 本地构建脚本：`swiftc` 构建 `macos_audio_renderer`（AVFoundation/Foundation）与 `macos_device_event_bridge`（CoreAudio/AVFoundation/AppKit/Foundation），默认输出/模块缓存/临时目录全部限定在 `spikes/voice/.build_v06/`（gitignored），可显式指定 SSD1 构建目录；`--skip-device-event-helper` 仅构建音频 helper |
| `native_audio.py` | V06 `MacOSNativeAudioOutput(AudioOutput)` 与 JSON-lines helper 桥接、显式不可用/异常（无静默回退）、非阻塞写入/读取统一单调截止时间、有界关闭清理、队列/限制/暂停恢复/flush/清理、`max_advance_ms` 限制与分块填充、原生渲染波形/`manualRenderingSampleTime` 连续性校验、渲染时钟/每代次源帧统计；V07 可选 `rendered_observer`（默认 `None`；仅显式提供时收集并输出校验后的完整实际渲染块含填充/暂停静音，默认不收集，保持 V06 内存行为；回调同步只读不可重入） |
| `native_scene.py` | V06 可复用原生离线验证（合成/显式只读 WAV）、暂停/中断验证、无声双向场景（独立 16k 输入+能量 VAD+显式打断+脚本 ASR） |
| `demo_v06_native_audio.py` | V06 本机离线验收/演示 CLI（默认合成；`--input-wav` 只读显式 24k WAV；输出原生渲染帧数/源帧/欠载填充/时钟/口型/清理指标） |
| `test_native_audio.py` | V06 原生专项与离线回归（真实编译 helper 正常/碎片/非整 tick/暂停恢复/打断换轮/超限清理/双向场景/显式 WAV，及缺失/假 helper 异常/超时/波形不匹配/错误收据/资源回收） |
| `echo_canceller.py` | V07 显式启用 16 kHz 帧流式回声抑制/双讲处理器（默认关闭；overlap-save FFT 块归一化 LMS，832 taps=52 ms 路径，功率谱平滑+块均功率下限防有色语音/低电平失稳，步长 0.4、前 12 块 5 次后每次 2 次迭代；能量/估计比/残差跳变+迟滞释放双讲冻结；10 ms 帧因果、缺参考旁路、重置/单步撤销/换代/过期代次拒绝/有界缓冲/关闭释放） |
| `echo_eval.py` | V07 合成独立宽带远端/近端、确定性有色类语音+前置静音回归流、因果分数延迟+增益+噪声+多径仿真通道、波形/能量/ERLE/相关性/VAD 指标与合成矩阵（参数/真值仅评估用，不传处理器）、只读 24k WAV 远端加载与既有重采样复用 |
| `echo_scene.py` | V07 无声端到端场景：V06 实际原生渲染参考（`rendered_observer`，含欠载/暂停填充）→合成回声+独立近端→V07 处理器→V03 VAD/显式绑定打断/脚本 ASR；回声单独+短噪声、双讲、换代恢复（旧回声尾巴/迟到事件）、近端单独四阶段 |
| `demo_v07_echo_barge.py` | V07 离线 CLI：默认合成矩阵+V06 原生无声端到端场景；`--input-wav` 只读 24k WAV 远端精简矩阵；`--json` 简洁指标；返回码 0/1/2/3（通过/门限或场景失败/用法或 WAV 错/原生不可用或运行错） |
| `test_echo_canceller.py` | V07 处理器契约回归：默认关/显式开/资源回收、帧校验、缺参考旁路、帧时钟、重置/换代/过期输入/保留回声路径、撤销、因果前缀不变性 |
| `test_echo_eval.py` | V07 合成通道/矩阵回归：非整帧延迟/增益/噪声/多径回声单独零误触发与基线误触发、ERLE、双讲检出/延迟/近端相关与能量保留、近端单独、短噪声、前置静音+有色类语音/音量变化回归、口径字段、只读合成 WAV 哈希不变 |
| `test_echo_scene.py` | V07 原生 observer 完整填充/暂停块/回调失败清理/默认 None 不收集块 PCM、原生无声四阶段场景、原生不可用显式失败、CLI 默认 JSON/只读 WAV/非法输入/失败码与脱敏回归；本地 `v07-checked-wav` 两份 gitignored 开发回归材料存在时额外只读复验 CLI 返回 0（不存在则明确 skip） |
| `lip_timeline.py` | V08 显式启用因果流式口型处理器 `LipSyncProcessor`（默认关；10 ms 窗 RMS/底噪门限/开合增益/快起慢落/有界静音归零；显式绑定/`binding_generation` token/`turn_id`/严格时序、旧轮与旧 reset 拒绝、切换/禁用清空旧数据、有限时钟与有界窗口元数据；截断完整夹具明确拒绝；播放代次/会话作用域/角色能力门控、撤销/重启/关闭立即归零释放、有界窗口与 8192 点时间轴）、版本化 `v08.lip-timeline.v1`/`v08.avatar-lip-fixture.v1`、30/60 fps 绝对播放位置夹具导出与独立网格/渲染误差边界、`AvatarLipTimelineAdapter`、采样函数与校验；非音素/viseme |
| `lip_scene.py` | V08 合成确定性流（含末块非整 tick）、纯 Python 可暂停时钟 sink 与 V06 原生离线流运行器、量化合成回归（起音/收音/闭口/底噪/抖动/强弱动态/分块与块长不变/暂停/欠载/跨轮/门控/夹具 30–60 fps）、静态 SVG 对照、只读 Node 协调器字段验证与报告载荷 |
| `demo_v08_lip_timeline.py` | V08 离线 CLI：默认合成回归+播放流+可选 V06 原生核对；`--input-wav` 只读 24k 单声道 PCM16LE WAV；`--output-dir` 通过 `probe_io` 独占锁/原子无覆盖写出 `lip_timeline.json`/`lip_fixture.json`/`lip_metrics.json`/`lip_comparison.svg`；`--fps` 30/60；`--offline-only`/`--require-native`；返回码 0/1/2/3，缺原生时明确 `verified=false` 不伪装 |
| `avatar_lip_example.js` | V08 低刷新率（30/60 fps）前端示例适配器：按绝对帧号计算播放位置、夹具线性取值、过时/旧播放帧跳过、`forceZero` 断点立即清零；纯 Node 可运行，无浏览器/依赖/角色素材 |
| `test_lip_timeline.py` | V08 处理器/门控/严格绑定与 token/错 turn/旧 reset/切换与禁用清旧数据/引擎回调重入与非有限时钟/分块非整 tick/暂停欠载/有界截断窗口与夹具拒绝/夹具 30–60 fps/误差边界/断点/SVG 原点对齐与边界留白/JS 示例/只读协调器/纯 Python 与 V06 原生/CLI 输出安全与两份本地只读 V04 回归材料测试（Node 或 helper 缺失时明确 skip 或纯路径通过且标记未验证，不假称原生） |
| `voice_session.py` | V09 统一可调用 `VoiceSession` 运行时：组合可选 V07 回声处理、V03/V05 输入/VAD/可替换流式 ASR、V02 增量文本播放引擎、V08 `LipSyncProcessor` 与可选 V03 `BargeInController`；显式 opt-in 能力门控（默认 Voice/口型/回声/打断关）、外部已启用处理器门控校验/wrapper、强句柄对象所有权校验（active getter 原样同一对象、可选 handle 延迟控制校验）、显式增量文本提交、统一可控 `advance(ms)` 时钟、插话打断与恢复、取消/撤销/关闭与资源释放、参考队列原子预检与半帧清理、输入单块/事件/参考/回执/lipsync/ASR 历史可配置上限与截断可观察、close_errors、超时/积压错误、工程事件与诊断；固定 TTS/ASR 北京配置校验，不传 call-time credential、不读凭据、不联网、不做对话/内容决策 |
| `demo_v09_voice_session.py` | V09 离线贯通演示 CLI：合成 16k 输入经可选回声（显式 opt-in）→ VAD → 脚本 ASR → 上游显式增量文本 → 模拟 TTS → 回执/V08 口型（显式 opt-in）→ 插话打断（同业务 ID 换代）与恢复 → 迟到事件丢弃 → 关闭后能力/历史/清理摘要；同时支持纯 Python `DeterministicSilentSink` 与 V06 原生无声路径；`--offline-only`/`--require-native`/`--json`；报告仅含筛选后的合成摘要（不要直接把 `event.to_dict()` 当作脱敏数据） |
| `test_voice_session.py` | V09 回归：输入/转写/显式增量文本/回执/口型/时钟端到端；强句柄对象所有权（同 session_id/scope_id 跨实例同值句柄、旧句柄、引擎每次新对象、active getter 同一性、带 handle 的取消/打断错传拒绝且当前段/封口/打断不受影响）；跨会话同业务 ID/识别代次隔离；显式 opt-in 默认、外部已启用 LipSyncProcessor/echo 门控、关闭后能力不可用；cancel_input 解除 barge-in 绑定；参考队列原子预检含奇数残帧与换代/终止/取消/禁用清理；输入单块上限、有界历史/截断计数、close_errors；打断恢复、能力/角色/回声门控、取消/撤销/关闭与迟到事件、传输/ASR 错误与超时、事件回调错误/重入与提交文本不泄漏、固定配置校验；纯 Python 与 V06 原生无声路径及清理指标 |
| `duplex_voice.py` | V10 `DuplexVoiceSession(VoiceSession)` 与纯 Python `RenderedSilentSink`：严格 10 ms 同步步进 API、自有 sink 实际渲染 observer 捕获、24k→16k 内部参考重采样、V07 显式门控与不可用 fail-closed、样本时间必填连续校验、时钟/渲染/参考计数校验、原驱动/手动参考互斥、致命失败终止取消/清零/清理/稳定错误拒绝新工作、`finish_input` 后显式 `drain(ms)` 输出排空、`max_input_chunk_bytes>=320` 构造校验、`pause_output`/`resume_output`、`duplex_diagnostics()` 与有界计数（无原始音频/路径/凭据） |
| `duplex_fixture.py` | V10 评估/演示用离线确定性夹具：V07 合成回声通道默认参数、按源/停顿/截断/非整尾块计划 24 kHz 渲染 tick、16 kHz 近端 tick 放置、以及用计划渲染时间线与独立近端预计算合成混合麦克风帧（不参与运行时参考路径） |
| `demo_v10_duplex.py` | V10 离线双路径演示 CLI：纯 Python 与强制 V06 原生渲染；回声单独无抑制对照/抑制、双讲打断一次+ASR 事件、同业务 ID 换代恢复、旧句柄/旧迟到传输/旧参考隔离、时钟/参考计数与清理摘要；`--offline-only`/`--require-native`/`--json`，缺 helper 退出 3 不假通过；显式 `_require()` 在 `-O` 下仍校验 |
| `test_duplex_voice.py` | V10 回归：默认 opt-in/构造校验（含 `max_input_chunk_bytes>=320`）/严格 320 B 帧失配/原驱动互斥；纯路径实际渲染参考计数、停顿/欠载/非整尾块补零、口型/回执只按实际消费与终态零；暂停时未播未来队列不作参考（防未来参考）；回声开关/取消/换代；异常时钟/渲染失败/回声失败 fail-closed 清理与稳定错误（含活动播放/非零口型/等待 final ASR、原生 helper 释放、显式 echo 不可用不旁路、样本时间缺失/非法/跨帧不连续）；`finish_input` 后 `drain` 完成剩余播放/ASR 超时/等待 final poll/后续纯输出提交/不新增参考/统一时钟及 drain 失败；跨会话/撤权/关闭/回调重入/有界历史；纯 Python 与 V06 原生演示 CLI（含缺 helper 退出 3、`-O`）、`comparison_basis` 与脱敏摘要 |
| `buffered_voice.py` | V11 显式 opt-in `BufferedVoiceSession` 适配层：复用 V10 `DuplexVoiceSession` 实际渲染参考/回声/VAD/ASR/回执/口型/清理；任意 bytes-like 分块（奇数字节跨回调、空块、大块）、按 ppm 精确校验最小可运行队列上界、独立整数毫秒输出时钟（余数整数累计无漂移）、启动水位门控与等待核算、整数缩放源位置线性插值重采样校正显式 `input_clock_ppm`（±10000 ppm 内，测试 ±200/更大）、欠载零帧与终尾补零独立核算、超限前原子拒绝、大跳变/非法时钟拒绝、`finish_input` 幂等余数/奇字节核算与逐帧成功后才提交的尾帧 flush、V10 `drain` 兼容、显式 `set_voice_enabled`/取消/换代清旧流并重设水位与余数；`cancel_input` 返回 int、`revoke`/`close` 幂等、旧代次隔离/致命失败清理；`frame_observer` 普通/尾帧只读回调保护（修改入口与可变句柄/`drain_events` 均拒绝）、成功/失败/丢弃/未执行步诊断、原 V10 驱动入口互斥拒绝、`buffer_diagnostics()` 守恒与脱敏计数；V12 追加显式 opt-in `adaptive_clock=True` 参数组（窗口/间隔/目标/边界/死区/kp/trim/限速/滤波/停流阈值，默认关闭时非默认 adaptive 参数拒绝），用 `AdaptiveClockController` 动态 `effective_ppm` 写入每帧重采样步长、维护代数累计相位与有效时钟诊断，超限拒绝/换代/撤权/关闭/失败同步通知控制器，新增 `adaptive_diagnostics()`/`adaptive_progress_snapshot()`/`applied_clock_snapshot()`、`resampler.position_advance_scaled_total`/`effective_clock_ppm`、`adaptive` 诊断块；`applied_clock_snapshot()` 返回成功帧累计实际推进/映射/校正 scaled（不读计划快照） |
| `adaptive_clock.py` | V12 有界因果自适应时钟控制器：只读观测（输出累计样本、接受累计样本、输出前水位、欠载/拒绝）计算窗口最小二乘斜率 ppm（默认 400 次新到样本观测、每 5 tick 更新、完整窗口才起算、初始默认 0、边界 ±10000 ppm 可配置、变化限速 200 ppm/update、越界 `out_of_range` 钳制不假锁、范围恢复后再锁；400 次观测仅在每 10 ms tick 均有新样本时约 4 s，到货稀疏时延长）；缓冲目标默认 `max(startup_fill, worst-case minimum_queue)`，一阶低通 alpha=0.25、死区 4 样本、kp=200 ppm/样本、trim 上限 ±2000 ppm、有效消费 ppm 每 tick 限速 50 ppm；停流连续 10 tick 无新接受样本冻结估计/trim/状态 `stalled`（不拿重复接受观测污染回归），恢复清历史重建；欠载/超限拒绝清历史/解除锁定并计事件；`reset`/`mark_finished`/`mark_failed`/`mark_closed` 有界清理；`diagnostics()` 与 `progress_snapshot()` 脱敏计数（估计/原始估计/effective/trim/目标/观测水位/锁定原因/事件/历史容量/限值/代数），不包含真实 ppm 或原始音频/路径/凭据 |
| `stability_v11.py` | V11 离线连续稳定性 CLI/API：按真实 `time.monotonic` 墙钟持续驱动 V11/V10 每一步实际渲染/重采样/回放与任意奇数分块 + 显式 ppm/jitter 输入；有界无历史合成 TTS 传输与无历史 ASR 替身、周期活动播放/轮次/口型清零、结束时 `finish_input`+V10 `drain`+关闭；输出 `v11.stability-report.v1` 脱敏 JSON（真实 UTC 起止、monotonic elapsed、处理步数/样本收支/水位峰值/校正方向与数量/传输与历史有界/RSS/CPU/异常/清理/显式通过条件，含完整 turn_receipt 与有效活动口型事件校验）；`--seconds`/`--input-clock-ppm`/`--json`，支持 1800 秒独立复验；V12 追加 opt-in `--adaptive`（别名 `--adaptive-clock`）及 `--true-ppm`/`--adaptive-initial-ppm`/`--adaptive-window-ticks`/`--adaptive-estimate-interval-ticks`/`--adaptive-target-samples`：默认驱动端未知真值两阶段 +200→-200（中途换向，仅驱动端生产真值，session 初始 0），按 2 阶段/10 子阶段汇总估计/trim/effective/水位/事件/收敛/末段误差，并用每 tick 成功 V11 帧实际推进差分（常量内存 + 固定长度稳态尾段滑窗）累加全阶段/尾段实际校正 scaled 与平均应用 ppm，报告附加 `adaptive` 块、`signal_semantics`/`window_semantics`/`applied_correction`、4 项显式通过条件；`seconds>=60` 才检验长时收敛/末段≤30 ppm/收敛上限/水位支持/无异常，以及每阶段尾段实际校正方向/量级（与驱动真值偏差≤30 ppm、尾段映射样本≥64000、正负阶段独立不抵消、冻结/反向失败、零真值允许零校正）；短测明确 `eligible=false`/`claimed_verified=false`、实际校正 `not_applicable` 且 `correction_observed=null` 不伪称长时收敛或已校正；`_pass_conditions` 默认 V11 固定模式保持原 `correction_scaled` 布尔逻辑 |
| `demo_v11_buffered.py` | V11 短演示 CLI：经 V11 任意奇数分块 + 独立不规则整数毫秒输出时钟驱动 V10 实际渲染/回声双讲场景（30+10 ticks）：纯回声基线无假触发、双讲一次打断（140 ms/consume 3360 帧）、脚本 ASR partial/final、同业务 `turn_id` 换代恢复（新 playback_id 2/completed/2400 帧）、无恢复期假触发、口型终态 reset 0、尾帧奇字节核算；`--offline-only`/`--require-native`/`--helper-path`/`--json`，缺 helper 退出 3 不假通过；`_require()` 在 `-O` 下仍校验；摘要脱敏；V12 追加 `--adaptive`（别名 `--adaptive-clock`）显式 opt-in：逐 tick 先输出再以可达奇数分块推入输入（启动 160/目标 162/窗口 20/边界 ±2000 演示参数），保留同一真实回声/双讲/恢复/口型/V10 参考/清理门限并校验自适应锁定/估计/水位摘要 |
| `test_adaptive_clock.py` | V12 专项回归：构造/参数/边界/最小队列/gate/固定 V11 兼容；零偏差无抖动逐字节 PCM、零偏差有界抖动 odd chunks/非整 tick 输出时钟全帧独立插值校验与尾帧；未知 ±200 ppm（不传真值）收敛/末段误差/水位/真实 PCM 顺序与插值/守恒；未知 +200→-200 中途换向双阶段收敛与 PCM/水位；未校正固定 0 基线溢出对照；越界 +1500→+200 钳制不假锁与恢复、停流冻结/欠载/重建、超限原子拒绝恢复；分块/输出时钟毫秒等价、取消/禁用/生命周期重置隔离、observer 只读回调重入拒绝、致命回声失败 `failed/frozen` 清理；短墙钟稳定性 API/CLI 阶段报告/短测不宣称长时收敛或已校正（`correction_observed=null`）/长判据评估器/加速 60 s 等效真实会话+跟踪器验收；成功帧实际校正累计与短/尾段滑窗、真实重复换向 4 阶段、零偏实际零校正、合成负例（冻结步长/反向/幅度不足/零真值非零校正/正负阶段抵消与单阶段破坏）及 `_pass_conditions` 三态映射与默认 V11 固定兼容；纯 Python 与 V06 原生 `--adaptive` demo 的双讲/恢复/口型/回声/清理/脱敏，以及 README 第 17 节自适应示例实际执行 |
| `test_buffered_voice.py` | V11 回归：构造校验（含 ppm 最小队列边界 160/161/162/163 与最小边界连续无欠载/溢出流程）/默认 opt-in/原 V10 驱动互斥/能力门控；无偏差多分块（整块、奇偶、大块、1 字节逐字节、`memoryview`）实际 PCM/事件/时钟等价与守恒；启动水位/启动前后奇字节与重复 finish 余数守恒/欠载零帧不计校正/欠载后新输入顺序/终尾 flush lazy 提交与补零/奇尾字节；±200 ppm 校正与未校正对照、实际 PCM 线性插值全量/代表帧与样本顺序守恒、±2000 ppm 更大偏差；有界抖动无偏差水位；超限前原子拒绝/大时钟拒绝；`finish_input` 后 V10 `drain` 完成活动播放不新增参考/echo、模式互斥；禁用/取消/换代清旧流重设水位余数且旧奇字节不拼接、`cancel_input` int、重复开关/`revoke` 幂等；撤权/关闭/致命回声失败清理与稳定错误；`frame_observer` 普通帧与尾帧只读保护（V11 与委托播放修改/句柄/`drain_events` 全拒绝、只读诊断可用）、observer 异常隔离；多 tick 中途致命失败成功/失败/未执行与尾帧 flush 失败未送出样本核算；回调重入拒绝 |
| `test_stability_v11.py` | V11 稳定性与演示 CLI 回归：短真实墙钟稳定性（正/负 ppm）满足 elapsed/最小工作步数/样本收支/校正方向/水位上限/周期轮次/完整 turn_receipt/有效活动口型事件/口型终态归零/无 VAD/ASR/错误/有界无历史传输/资源指标/清理/脱敏字段；CLI 独立运行与退出码；V11 demo 纯 Python/强制原生完整门限与清理指标、缺 helper 退出 3 且 `ok=false`/`summary=null`、互斥参数退出 2、`-O` 显式校验、脱敏输出；README 第 16 节 V11 示例实际执行可运行且关闭无错 |
| `device_voice.py` | V13 设备生命周期/异常恢复封装 `DeviceVoiceSession`（V12 上增量、不另造引擎）：每代次新建 V12 `BufferedVoiceSession` 与全新调用方 TTS/ASR 传输；`DeviceToken`/`DevicePlaybackHandle` 强所有权+单调代次+路由隔离；显式 `start`/`stop`/`revoke`/`close`、`switch_route`/`reconnect`/`format_change`、`system_interrupt_start`/`system_interrupt_end`、`device_lost`/`stream_disconnected`、显式 `recover`、时钟 `advance_output`/`drain` 连续性校验、token-gated PCM/控制/播放句柄方法与 `drain_events`、打断/取消可选 handle 精确匹配；`voice_enabled` 跨重建持久、有状态 `session_options` 关闭/复用拒绝、统一外层只读重入保护（工厂/transport start-poll-stop-close/销毁/回调）、参数与 `(device_id,event_seq,observed_ms,lifecycle_generation)` 信封先校验后提交、不合规不耗序号不改状态、中断保持下损失记录/显式解除→error→显式恢复次序、route_id 统一校验、旧代次 token/句柄/迟到回调拒绝；旧播放唯一终态回执、清理失败 `cleanup_failed`/`cleanup_ok=false` 与 `transport_stop_errors`/`close_errors`/native helper 核算；有界回执/转移/错误历史、脱敏诊断（`v13.device-voice.diagnostics.v1`/`v13.device-transition.v1`）；V16 退修增量：诊断 `consumption` 块明确区分 `terminal_receipt_consumed_frames_total`（仅在终态回执产生时累加）与 `current_session.duplex.rendered_source_frames_total`/`last_step.source_frames_24k`（每个 10 ms 渲染步实际消费源帧，静音/欠载 0、单步≤240）；仅 16 kHz 输入/24 kHz 输出单声道 PCM16LE；不做内容/角色/对话策略 |
| `demo_v13_device_lifecycle.py` | V13 离线双路径演示 CLI（`--offline-only`/`--require-native`/`--helper-path`/`--json`）：8 个设备代次，真实 V12 自适应/回声/ASR/口型管线，活跃播放+近端脚本 ASR 识别、路由切换、显式停止/重启、系统中断开始/重复幂等/解除、设备丢失/重复/恢复、不支持格式安全拒绝/恢复、时钟回退与大跳变安全停用/恢复、撤权/关闭阻断旧恢复、旧 token/句柄拒绝与 22 条转移清理/唯一终态回执；原生路径校验每代 helper 退出/queue_empty/清理无错/0 LSB/sampleTime 连续；缺 helper `--require-native` 退出 3 且 `ok=false`/`summary=null`；`_require()` 在 `-O` 下仍校验；摘要脱敏（`v13.device-demo-report.v1`/`v13.device-demo.v1`，无路径/原始音频/凭据） |
| `stability_v13.py` | V13 纯 Python 离线单调墙钟生命周期稳定性 CLI/API：真实 `time.monotonic` 10 ms 节拍驱动 V12 自适应缓冲/渲染路径，周期路由切换/同 ID 重连/系统中断开始解除/设备丢失恢复/不支持格式拒绝恢复、有效播放/消费/口型、旧 token 拒绝；有界无历史传输/ASR 替身、`--seconds`/`--cycle-seconds`/`--true-ppm`/`--json`；输出 `v13.stability-report.v1` 脱敏 JSON（UTC 起止、elapsed、ticks/actions/counters、生命周期/消费/口型/输入守恒/资源 RSS/CPU/FD/子进程模型、清理、有界历史、显式通过条件；短测不宣称 1800 秒已完成，完整长测命令留待本线在干净最终提交上本地独立复验） |
| `test_device_lifecycle.py` | V13 专项回归：构造/格式/参数校验与部分初始化失败清理（工厂失败/关闭失败/native 缺 helper/构造后失败）、显式启停/重启、活跃播放路由切换唯一终态回执与清理/旧 token·句柄·迟到回调拒绝、同 ID 重连/重复切换、系统中断重复/乱序/越权信封/旧 resume 拒绝、设备丢失/断流/恢复、格式拒绝恢复、时钟回退/跳变恢复、撤权/关闭幂等与不可复活、回调重入/跨会话隔离、有界诊断/历史、真实夹具活跃播放+VAD/ASR/回声/双讲/口型、真实 V12 自适应收敛与重连新控制器、100 周期异常恢复压力/资源清理/FD、demo 纯 Python 与强制 V06 原生/缺 helper 退出 3/脱敏、稳定性短墙钟 API/CLI 与参数错误、README 第 18 节示例执行 |
| `native_device_event_bridge.swift` | V14 Swift 原生设备事件 helper：共享有界异步 `NativeNotificationStream`（无 edge/request 关联、Worker 串行规范化与 stdout 写入、stream 队列溢出产 `reliability_lost`）；live 显式 `--live-device-events` 编译真实 CoreAudio 系统/默认设备属性监听、本进程特定 `AVAudioEngine` 的 `AVAudioEngineConfigurationChange`、`NSWorkspace.shared.notificationCenter` 精确 token 休眠/唤醒，主线程 RunLoop+后台 stdin reader，回调仅入队，controlQueue 串行安装/刷新/卸载与 generation token 丢弃迟到 block，安装失败不宣称成功；默认设备变化经 token+version coalesce 为至多一个 queued refresh worker，刷新失败且仍 active/匹配 token 时经 `enqueueReliabilityLoss(native_device_listener_refresh_failed)` 上报；离线 `--offline-synthetic-events` 只走同一 stream/握手/清理路径，无 OS 注册/枚举/硬件/引擎；raw 校验/去重/乱序/格式/route 哈希（UID/名称不回传）、硬件配置保守 `configuration_changed`、安全整数域 observedMs、shutdown 排空 |
| `device_event_bridge.py` | V14 默认关闭有界桥接 `NativeDeviceEventBridge`：默认 `native_mode="offline_synthetic"`，显式 `native_mode="live_macos"` opt-in（live 禁用合成注入）；显式启动编译后 Swift helper（缺失 `native_unavailable` 无回退）、模式/握手/协议/订阅校验与 origin 严格隔离（协议字段先类型检查再 membership，非字符串 fail-closed 无 TypeError）、握手粘包/分片保留 remainder 且先处理缓冲行/行长上限、已退出子进程失败握手优先读取；无 edge 异步读取与离线 pending/ live 空闲等待、可重试注入前 `raw_inflight_overflow` 背压；共享 Swift stream 异常/队列溢出/helper 退出超时/协议错误/`reliability_lost` fail-closed 安全中断当前归属 V13（唯一终态回执/口型零）、区分桥接 safety hold 与普通 V13 中断保持（普通 hold 不被 recover 擅自解除/叠加损失不绕过，可 resubscribe 重建监听接收结束事件）、恢复/重订阅 helper 重启失败安全停用并可显式重试、`safety_held` 时拒绝 resubscribe 无孤儿 helper、显式 `recover`/外部 generation/重订阅隔离队列+在途+旧管道+Swift 快照、正常桥接自身多事件保持顺序；有界诊断/失败清理/结果历史、脱敏 schema `v14.device-event-bridge.diagnostics.v1` |
| `demo_v14_device_events.py` | V14 离线演示 CLI（`--offline-only`/`--require-native`/`--helper-path`/`--json`）：离线合成无 edge 异步通知经编译 Swift helper + 有界桥接驱动 V13 活跃播放路由切换/同名重连/配置变化/断流显式恢复/支持与不支持格式/中断保持叠加损失/恢复次序/重复序列拒绝/清理；缺 helper 退出 3、`ok=false/summary=null`；摘要脱敏（`v14.device-event-demo-report.v1`/`v14.device-event-demo.v1`） |
| `test_device_events.py` | V14 专项回归（29 tests）：默认关闭/构造校验/原生模式隔离/缺 helper/终态设备拒绝；直接编译 helper 异步握手先于事件/无 edge/非法协议命令/重复乱序/非法 raw/大 observedMs/硬件配置保守/AppKit 与 synthetic_lifecycle origin；协议桩握手+首事件粘包/分片/无后续输入 pump/行长上限/退出子进程安装失败握手优先/非字符串协议字段 fail-closed 无 TypeError；Swift 源码 live 观察者/token/主线程/刷新 coalesce 与失败 reliability_lost/无逻辑硬件格式契约；活跃播放回执与口型归零/无自动续播；同名重连/AV 配置/断流/格式/停止态门控/中断保持叠加损失恢复；队列满、Swift `reliability_lost`、helper 异常退出/握手与事件超时/协议错误 fail-closed 唯一回执+口型零+显式恢复；可重试注入前背压；旧订阅/重订阅/显式恢复/外部代次隔离 queued+pipe+旧 Swift 快照；恢复/重订阅 helper 重启失败安全停用+重试、safety_held 拒绝 resubscribe 无孤儿 helper、普通 V13 中断 hold 所有权/recover 拒绝解除/resubscribe 重建接收 system_resume 与叠加损失转 error；同批正常中断解除/路由重连语义；live 模式协议桩空闲等待与安装失败不虚报；跨会话/无 token 通道；撤权/关闭自动清理；demo 双模式/脱敏；README 第 19 节示例执行 |
| `device_voice_runtime.py` | V15 单所有者有界运行循环 `DeviceVoiceRuntime`/`RuntimeTask`/`VoiceRuntimeError`：默认关闭、显式 `start`/`stop`/`revoke`/`recover`/`resubscribe_native`/`close`、`diagnostics`/`wait_until_idle`；启动时进程内单一所有权认领（构造校验显式 bridge 绑定同一 device；同名 device/bridge 两个 runtime 含原 running/并发 start 冲突拒绝；未认领/失败实例 close 不触碰别人资源；启动超时/并发 close/stop/revoke 协作取消、迟到启动不进入 running、资源清理/所有权释放）；单 worker 独占 V13+V14（仅受控离线 Swift 异步路径）；普通+事件共享有界容量，close/revoke/stop 独立优先通道且重复合并，diagnostics/recover/resubscribe 硬上限 `max_control_pending`/诊断合并/in-progress 去重/公平让出与指标，控制洪水不阻断 poll/普通进度/终止优先；提交时 token/handle 绑定且无活动 handle 的延迟打断/取消不误伤后续新播放，PCM/raw 提交时冻结或拒绝；取消/超时/派发原子性与 deadline 过期跳过且清载荷；`RuntimeTask.result()` worker 回调重入拒绝无死锁，worker BaseException 崩溃完成在途任务并唤醒挂起、初始化失败清理无 assert；recover/resubscribe 仅成功时清旧普通/事件任务，失败/无效不清空且不绕过原生中断；队满背压、停止/撤权/关闭优先清队列+回收线程/helper/device、bridge 失败挂起清理与显式恢复、脱敏有界诊断（`v15.voice-runtime.diagnostics.v1`/`result.v1`/`task.v1`）；**V16 增量**：显式 opt-in 默认关闭 `auto_advance`（`auto_tick_ms`/`auto_max_catchup_ticks`/`auto_long_pause_ms`/`max_output_pending`/可选测试 `monotonic_fn`），同一 worker 以绝对单调期限自动执行 V13 `advance_output` 与公平推进，自动模式同步/`submit_*`/通用 `submit("advance_output")` 全部拒绝 `runtime_auto_advance_enabled`；有界输出队列/`poll_output()`/`output_pending`、`v16.voice-runtime-output-item.v1` 带 generation/token_generation/device_clock_ms/monotonic_time_s/scheduled_deadline/latency/真实渲染 24k 帧/映射源帧/实际逐步 `consumed_frames_delta`（V13 渲染 sink 实际源帧增量，静音/空闲 0、单步≤渲染帧预算）/`terminal_consumed_frames_total`（终态累计快照，不是逐步增量）/lip/事件/关键终态回执；普通项满丢弃最旧、关键项优先保留/驱逐普通、全关键满暂停自动 `paused_output_backpressure`、关键硬溢出显式故障；回执固定身份 `(generation, playback_id)` 有界 ledger 区分 pending/delivered/dropped，`poll_output` 交付时标记 delivered，代次失效/停止关闭清除旧普通输出并把**未交付**关键终态逐条保留（每项单回执，不无限拼接），V14 精简 transition 回执从 V13 诊断解析真实身份不伪造 `(current_generation,0)`；诊断 `output.receipts` 暴露容量/状态/保留/交付/硬溢出丢弃/去重计数；故障安全停用同步清旧普通输出，worker 在锁外以当前 V13 token/handle `cancel_playback` 安全结束活动播放并收集唯一终态关键回执（口型零、`resume_auto` 从空闲开始不续播旧内容），`set_voice_enabled(False)` 自动模式同样安全结束活动播放；诊断增补 `auto`/`output`/`receipts` 块与指标，手动模式默认行为不变 ；**V17 增量**：显式 opt-in 默认关闭 `auto_pcm_output`（要求 `auto_advance=True`，`max_pcm_pending` 默认 8/上限 1024、`max_pcm_latency_ms` 默认容量×10 ms）、单所有者 `acquire_pcm_consumer()`/`RuntimePcmConsumer`（按原对象身份校验，拒绝伪造/复制/跨实例/旧句柄 poll/release，并发 poll 拒绝、release/close、关闭前未 start 也释放、终端自动释放而 auto_fault 暂停保留）、`RuntimePcmFrame`（24 kHz 单声道 PCM16LE 240 帧/480 B，真实渲染 `pcm` 仅显式属性/`to_dict(include_pcm=True)`，repr/str/metadata 无 PCM；offline_rendered/hardware_playback=false/simulated=false）、V10/V11/V13 opt-in `rendered_pcm_observer`（V10 默认无 observer 不构造元数据/不额外读口型，step/drain 共用 helper；V13 独占 claim/release 不覆盖/不误 detach 他人 observer）、有界队列 drop-oldest/expired/capture/stale 丢弃与 `discontinuity/dropped_before`、延迟上限、时钟读取异常 fail-closed 丢弃不旧时刻交付、`diagnostics()["pcm"]` 脱敏统计与全局帧/字节/源帧/补静音帧守恒、直接 `start_text_turn` 替换/非 tick failed·cancelled·interrupted 清旧 PCM 且替换回执立即唯一关键入流、in-tick 打断/failed/cancelled 丢弃整批本 tick 捕获旧音、自然完成保留尾帧 |
| `demo_v15_voice_runtime.py` | V15 离线演示 CLI（`--offline-only`/`--require-native`/`--helper-path`/`--json`）：离线 Swift 异步通知经 V15 单 worker 驱动 V13，覆盖默认关闭/显式启动、空闲自动事件、活跃播放同名重连真实消费回执/口型零/旧 token 句柄拒绝、系统中断/恢复、`reliability_lost` 安全停用与显式 recover、关闭幂等回收；缺 helper 退出 3、`ok=false/summary=null/error=native_unavailable`；脱敏报告 `v15.voice-runtime-demo-report.v1`/`v15.voice-runtime-demo.v1` |
| `stability_v15.py` | V15 离线单调墙钟稳定性 CLI/API：真实 `time.monotonic` 节拍驱动 V15 合成 PCM/`advance_output`、周期 Swift 离线原生通知（路由/同名重连/AV 配置重建/休眠唤醒对）、有界队列/资源/退出清理校验；按时长推导最小 tick/推进/周期/原生通知进度密度（最小 tick 下限随墙钟封顶 20 ticks/s，保留短测可用）、最大推进间隔与最大原生通知间隔上限，防止把长睡眠/停顿当作持续运行；`--seconds`/`--cycle-seconds`/`--tick-ms`/`--helper-path`/`--source-seed`/`--max-pending`/`--idle-poll-ms`/`--max-cpu-ratio`/`--max-rss-delta-kib`/`--json`；脱敏 `v15.voice-runtime-stability-report.v1`（UTC 起止、elapsed、CPU/RSS/FD/线程、队列/进度/期望周期与通知下限/最大间隔/实际 tick 率/原生通知/真实消费回执/口型、错误、清理、显式 pass_conditions；短测不宣称 1800 秒完成） |
| `test_voice_runtime.py` | V15 专项回归（24 tests）：默认关闭/启动校验（含 max_control_pending）/空闲 worker 自动事件（含直接 Swift helper 异步流无宿主 pump）/关闭清理、活跃播放路由/中断/可靠性丧失+显式恢复、显式 bridge 必须绑定同一 device/共享 device 或原 running 并发 start 仅一赢家/未认领失败实例 close 不触碰别人资源、诊断/恢复/重订阅有界容量与诊断合并/in-progress 去重/公平让出指标/控制洪水下 close 终止优先、无效/失败 recover 不清挂起事件/音频且 running 无效 recover 不吞中断、事件优先于排队旧音频与可观察顺序边界、事件突发公平不饿死普通命令、有界队列/背压/取消/等待超时/deadline 过期均不迟到生效并清载荷、无活动 handle 时延迟打断/取消不误伤随后 queued start_text_turn、可变 PCM/raw 提交时冻结/拒绝、重复 stop/revoke/close 优先清挂起与幂等/多生产者公平、helper 异常清理+恢复、普通 V13 中断 hold 拒绝 recover/resubscribe 恢复、启动超时/并发 close 取消收尾/迟到启动不运行/外部调用阻塞边界/原 running device 超时清理不误关、worker 回调内 task.result() 重入拒绝、worker BaseException 崩溃完成在途/清挂起/唤醒、初始化 BaseException 清理无 assert、跨实例/旧代次/重建 token 与旧句柄隔离、demo 双模式/缺 helper/脱敏、stability 短墙钟 API/CLI 时长进度密度与最大间隔条件、README 第 20 节示例执行；实际使用编译 Swift 离线异步路径 |
| `demo_v16_voice_runtime.py` | V16 精简离线演示 CLI（`--offline-only`/`--require-native`/`--helper-path`/`--json`）：编译 Swift 离线异步通知 + V16 自动驱动；默认关闭/显式启动、空闲自主推进且不自动开始播放/不伪造输入、手动 `advance_output`/通用 `submit` 在自动模式拒绝、真实消费帧/口型/终态回执、生成变化清除旧普通输出并保留关键终态、新代次基准重置不自动重播、关闭幂等与 helper/worker 清理；缺 helper 退出 3、`ok=false`/`summary=null`/`error=native_unavailable`；脱敏 `v16.voice-runtime-demo-report.v1`/`v16.voice-runtime-demo.v1` |
| `stability_v16.py` | V16 真实单调墙钟自动驱动稳定性 CLI/API：宿主不调用 `advance_output`，同一 worker 自动推进 V13 合成播放/实时输入/周期编译 Swift 离线原生通知（路由、同名重连、AV 配置重建、休眠/唤醒），消费有界输出项并核对实际渲染/消费帧/口型归零/回执；`--seconds`/`--cycle-seconds`/`--auto-tick-ms`/`--host-poll-ms`/`--slow-consumer-ms`/`--max-output-pending`/`--helper-path`/`--source-seed`/`--max-pending`/`--max-catchup-ticks`/`--long-pause-ms`/`--idle-poll-ms`/`--max-lateness-ms`/`--max-item-interval-ms`/`--max-cpu-ratio`/`--max-rss-delta-kib`/`--json`；输出脱敏 `v16.voice-runtime-stability-report.v1`：独立 receipt ledger 逐笔核对动作（`native_action` 通过 V14 transition 精简回执与 V13 诊断解析出完整 `(generation,playback_id,consumed_frames)`）、自然完成与关闭关键项回执（`receipts` 含 expected/observed/matched/missing/unexpected/duplicate/field_mismatch/conflicts/count conservation/ledger capacity 65536、收尾 drain 并确保活动关闭回执），计数守恒且禁止无关回执凑数；墙钟进度报告 `progress_regime`（`short`<60s：tick/实际推进毫秒比≥0.60、跳过损失≤10%；`long`≥60s：≥0.85、跳过≤2%）、`device_advance_ms_total`/`expected_advance_ms_from_ticks` 逐 tick 推进毫秒校验、`tick_wall_ratio`/`auto_advance_wall_ratio`、`skipped_ticks_ratio`（resync+backpressure skip）、`unaccounted_loss_ticks`（含基准重置/暂停/调度损失）、基准/代次/播放重置计数与 `min_auto_ticks_required`；另有 UTC 起止、host/auto 进度密度、周期/原生通知、时钟延迟/最大间隔、输出队列/丢弃/关键保留/峰值、资源/线程/子进程/设备清理、显式 pass_conditions/failed_conditions；短测不宣称 1800 秒完成 ；**V17 扩展**：`--pcm-output`/`--max-pcm-pending`/`--pcm-slow-consumer-ms`/`--max-pcm-latency-ms` 与 `run_v16_stability(..., pcm_output=...)` 复用同一墙钟循环消费/校验 V17 PCM 帧格式/字节/样本/补静音/时钟/输出项对齐/终态回执链接/慢消费丢弃/延迟上限/内存界/PCM 守恒/无泄漏，输出 schema 在启用时 `v17.voice-runtime-stability-report.v1`；默认关闭保持 V16 schema/行为 |
| `test_voice_runtime_v16.py` | V16 专项回归（21 tests）：默认手动模式兼容与自动模式手动推进（同步/`submit_*`/通用 `submit`）全拒绝、无活动播放/输入伪造时自主推进与输出项字段、确定性注入单调时钟的短抖动有限追赶/中等抖动重同步/长停顿与时钟回退/非法时钟安全停用及显式 `resume_auto()`、慢消费者有界丢弃/关键终态保留/全关键背压暂停恢复、代次/取消/撤权/停止/关闭清除旧普通音频且保留关键回执、原生通知优先于到期自动推进、V14 可靠性丧失/中断 hold/显式 recover 与自动驱动配合、命令压力下推进/普通任务/close 终止公平、真实短墙钟自主推进与清理、输出/诊断无原始文本、停止/关闭旧输出失效、demo 双模式/缺 helper 退出 3/脱敏、stability 短 API/CLI 溢出丢弃与关键安全、README 第 21 节示例执行；全部经编译 Swift 离线异步通知路径 |
| `duplex_voice.py` / `buffered_voice.py` / `device_voice.py`（V17 增量） | 新增默认关闭的 opt-in `rendered_pcm_observer`/`set_rendered_pcm_observer`/`claim_rendered_pcm_observer`/`release_rendered_pcm_observer` 只读观察回调：V10 在每个校验成功的真实 10 ms `step`/`drain` 渲染 tick 后回调实际完整 rendered 24 kHz PCM（含源+补静音）与时钟/样本时间/源帧/暂停/口型/后端元数据，不存储、不写诊断；默认无 observer 直接早退，不构造元数据字典、不额外读取口型；step/drain 共用同一实际渲染辅助；V11 透传并支持动态设置；V13 以独占 claim 挂接当前会话（已有 host/其他 observer 时拒绝 `pcm_observer_owned` 不静默覆盖，仅原 claim 可 release 不误 detach 他人 observer），代次重建自动重新挂接并保留既有门控/所有权/清理/默认 API；V13 诊断仅增脱敏 `rendered_pcm_observer_installed` 布尔 |
| `demo_v17_pcm_stream.py` | V17 精简离线演示 CLI（`--offline-only`/`--require-native`/`--helper-path`/`--json`）：实际渲染 PCM 流经编译 Swift 离线异步通知/自动驱动；单消费者所有权、空闲不伪造 PCM/输入、活动播放逐帧字节/样本守恒与回执对齐、慢/无人消费有界丢弃+断点+延迟上限、原生合成路由清旧 PCM 并保留关键中断回执、关闭清队列/释放消费者/helper 退出 0；缺 helper 退出 3 且脱敏 `v17.voice-runtime-demo-report.v1`/`v17.voice-runtime-demo.v1` |
| `stability_v17.py` | V17 常驻验收薄封装：强制启用 `--pcm-output` 复用 `stability_v16.py` 的同一真实 1800 秒/短测墙钟循环与 PCM 校验；支持慢 PCM 消费丢弃观察、资源/起止/清理/回执/帧守恒输出，短测不宣称 1800 秒完成 |
| `test_voice_runtime_v17.py` | V17 专项回归（21 tests）：默认关闭/配置校验；实际渲染 PCM 与手动 V13 observer 逐字节/样本/元数据一致+完成回执对齐+无诊断/repr/输出项泄漏+V16 advance 对齐；V06 原生离线 helper 路径逐字节对齐；单消费者原对象身份（伪造 token/None、`copy.copy`、跨 runtime、旧 handle poll 拒绝与 release 无效、并发 poll 拒绝、release 后不可冒用、关闭前未 start 也释放）；关闭清理；20 ms tick 拆分为对齐 10 ms 帧；慢/无人消费有界 drop-oldest/断点/延迟过期/守恒；取消/打断/禁用/撤权清理；直接 `start_text_turn` 替换活动旧轮（含复用 turn_id）立即唯一 `superseded` 关键回执/旧 PCM 清除/旧句柄控制不伤新轮；非 tick append 失败 `failed` 回执关键唯一且清旧 PCM；渲染后异常清理与 `resume_auto` 不续播；VAD barge-in（10 ms 与 20 ms 长 tick）清旧队列并丢弃本 tick 整批捕获旧音、守恒/断点/关键终态唯一；20 ms 长 tick 自然完成保留尾帧与终态链接；Swift 合成路由通知换代清旧 PCM/新代次干净；observer 独占 claim 不覆盖 host/不误 detach 他人/活动 claim 拒绝 host setter；poll 时钟读取异常 fail-closed 丢弃不旧时刻交付；V10 默认无 observer 不额外读口型且 step/drain 共用；demo 双模式/缺 helper 退出 3/脱敏；stability 短 API/CLI 快慢消费全通过条件；README 第 22 节示例实际执行 |
| `test_voice_engine.py` | V01 引擎正常/竞态/错误边界回归 |
| `test_incremental_engine.py` | V02 增量接口、封口、旧代次拒绝、重入、积压上限与分阶段超时回归 |
| `test_dashscope_realtime.py` | V01 伪 WebSocket 协议、PCM、结束、错误、取消、凭据隔离回归 |
| `test_incremental_dashscope.py` | V02 增量在 session.updated 前/响应中/响应后追加、封口顺序、finish 一次、断开与超时恢复回归 |
| `test_ws_client.py` | 帧编解码与假 socket `recv_text`/发送失败/分片/ping/close/TLS pending 离线测试（不建立真实 socket） |
| `test_audio_input.py` | V03 分帧/结束残帧/分块不变性/格式拒绝、能量 VAD 起说/噪声/停顿/前滚/尾静音/多句/最长句/缓冲上限回归 |
| `test_streaming_asr.py` | V03 整句与边输入边送脚本传输、partial/final 结果与唯一终态、句末前 partial/未知终点、并发/排队/overload、超时/错误/取消/替换/关闭/换轮、旧代次与非法 generation 隔离回归 |
| `test_barge_in.py` | V03 默认关闭/显式启用、精确绑定与一次打断、噪声/迟到/替换/复用 `turn_id` 安全、缓冲回收与口型复位回归 |
| `test_tts_probe.py` | V04 探针离线正常两段/WAV/报告流程、固定文本单会话、首段 handshake 后追加与第二段首音后追加、超时/错误/异常清理、缺失凭据、静音/空/奇数 PCM/仅一段拒绝、默认无网络无凭据、live 环境变量注入/连接失败脱敏/无重试、配置不匹配、CLI 不泄露参数值；以及已有 WAV/报告/目录/有效与悬空软链拒绝不改历史、独占锁/并发拒绝、异常只清本次创建文件等输出安全回归 |
| `test_dashscope_asr.py` | V05 ASR 适配器离线回归：默认关闭/固定配置、凭据与工厂脱敏、TLS 默认连接器接线、失败握手 HTTP 401/403/429/其他/一般握手/TLS/连接安全分类与 observer 隐私、close 失败清理、`session.created/updated` 兼容与不匹配、commit 前 `.text` 仅临时 partial（不提前 final）与 completed-before-commit 拒绝、append 排队与 commit/finish 一次、`text+stash` 不累加、唯一 completed 与 `session.finished` 后最终回调、committed/item.created、缓冲上限/空音频/取消/断开/错误/跨代次隔离、observer 白名单、单活动识别约束，以及与 V03 `AsrSession` 队列上限/超时/凭据透传与 repr/队列/终止不泄露联动 |
| `test_asr_probe.py` | V05 探针离线回归：正常/文本不匹配/仅 partial/空与空白 final/无 finish/超时/错误/断开/迟到事件/commit 前 partial、归一化与编辑距离/CER、24k→16k 低通与长度校验、单次有界读取、固定 SHA256 白名单不可通过参数/常量绕过（mock live 私有校验路径）、live 环境凭据注入/缺失/新行/连接失败无重试、首因主错误无级联与 401/403/429/一般握手/TLS/连接分类（含标准库握手假 socket 集成）、从未建连 vs 建连后未清理、敏感/标识/过长转写脱敏与指标保留、默认无网络无凭据、输出冲突/软链/锁/并发/异常清理 |
| `test_readme_example.py` | 提取并离线执行 README 固定、增量与 V03 输入/打断样例 |

## 3. 快速运行

在仓库根目录执行：

```bash
# 离线演示（无网络、无播音、无凭据）
python3 spikes/voice/demo.py
python3 spikes/voice/demo_incremental.py
python3 spikes/voice/demo_voice_input.py

# 全部离线自动化回归（-W error 将警告视为失败）
python3 -W error -m unittest discover -s spikes/voice -p 'test_*.py' -v

# V06 原生 helper 本地构建（SSD1 工作树内忽略目录；不联网/不安装；可 --build-dir 显式指定构建/缓存目录）
python3 spikes/voice/build_native_audio.py
python3 spikes/voice/build_native_audio.py --build-dir spikes/voice/.build_v06 --verbose

# V06 原生专项测试与离线验收 demo（默认合成；需先构建 helper；无硬件 I/O）
python3 -m unittest discover -s spikes/voice -p 'test_native_audio.py' -v
python3 spikes/voice/demo_v06_native_audio.py
python3 spikes/voice/demo_v06_native_audio.py --input-wav <24k单声道PCM16LE WAV>
# V07 离线回声抑制/双讲对照 CLI（默认合成矩阵 + V06 原生无声场景；--input-wav 只读 24k WAV）
python3 spikes/voice/demo_v07_echo_barge.py
python3 spikes/voice/demo_v07_echo_barge.py --json
python3 spikes/voice/demo_v07_echo_barge.py --input-wav <只读24k_mono_PCM16LE_WAV> --json
# V08 离线口型精细化/时间轴 CLI（默认合成回归；显式输出目录安全无覆盖）
python3 spikes/voice/demo_v08_lip_timeline.py
python3 spikes/voice/demo_v08_lip_timeline.py --json
python3 spikes/voice/demo_v08_lip_timeline.py --output-dir <SSD1显式新输出目录> --fps 30
python3 spikes/voice/demo_v08_lip_timeline.py --output-dir <SSD1显式新输出目录> --fps 60 --json
python3 spikes/voice/demo_v08_lip_timeline.py --input-wav <只读24k_mono_PCM16LE_WAV> --output-dir <SSD1显式新输出目录> --json
# 纯 Python 显式路径 / 强制要求 V06 原生核对（缺失或失败返回 3，不假称原生）
python3 spikes/voice/demo_v08_lip_timeline.py --offline-only --json
python3 spikes/voice/demo_v08_lip_timeline.py --require-native --json
# V09 统一 VoiceSession 离线贯通演示（合成 PCM + 脚本 ASR/模拟 TTS；可选回声 + 打断恢复 + 纯 Python/V06 原生无声路径）
python3 spikes/voice/demo_v09_voice_session.py
python3 spikes/voice/demo_v09_voice_session.py --offline-only --json
python3 spikes/voice/demo_v09_voice_session.py --require-native --json
# V09 脱敏验收证据目录（SSD1 gitignored 独立目录；先建新目录再重定向摘要）
mkdir -p spikes/voice/.build_v06/v09-dsh
python3 spikes/voice/demo_v09_voice_session.py --require-native --json > spikes/voice/.build_v06/v09-dsh/v09_demo.json
(cd spikes/voice && python3 -W error -m unittest test_voice_session.py -v)   # V09 专项
# V10 严格 10 ms 同步双向运行演示（纯 Python / 强制 V06 原生；缺 helper 返回 3，不假通过）
python3 spikes/voice/demo_v10_duplex.py
python3 spikes/voice/demo_v10_duplex.py --offline-only --json
python3 spikes/voice/demo_v10_duplex.py --require-native --json
# V10 脱敏验收证据目录（SSD1 gitignored 独立目录）
mkdir -p spikes/voice/.build_v06/v10-dsh
python3 spikes/voice/demo_v10_duplex.py --offline-only --json > spikes/voice/.build_v06/v10-dsh/v10_pure_demo.json
python3 spikes/voice/demo_v10_duplex.py --require-native --json > spikes/voice/.build_v06/v10-dsh/v10_native_demo.json
(cd spikes/voice && python3 -W error -m unittest test_duplex_voice.py -v)   # V10 专项
# V11 不定长输入/显式时钟偏差适配演示（纯 Python / 强制 V06 原生；缺 helper 返回 3）
python3 spikes/voice/demo_v11_buffered.py
python3 spikes/voice/demo_v11_buffered.py --offline-only --json
python3 spikes/voice/demo_v11_buffered.py --require-native --json
# V11 离线连续稳定性 CLI（按真实单调墙钟；短测建议 2 秒，完整 1800 秒留待本线在干净最终提交上本地独立复验，尚未在本轮执行）
python3 spikes/voice/stability_v11.py --seconds 2 --json
python3 spikes/voice/stability_v11.py --seconds 1800 --json
# V11 脱敏验收证据目录（SSD1 gitignored 独立目录）
mkdir -p spikes/voice/.build_v06/v11-dsh
python3 spikes/voice/demo_v11_buffered.py --offline-only --json > spikes/voice/.build_v06/v11-dsh/v11_pure_demo.json
python3 spikes/voice/demo_v11_buffered.py --require-native --json > spikes/voice/.build_v06/v11-dsh/v11_native_demo.json
python3 spikes/voice/stability_v11.py --seconds 2 --json > spikes/voice/.build_v06/v11-dsh/v11_stability_short.json
(cd spikes/voice && python3 -W error -m unittest test_buffered_voice.py test_stability_v11.py -v)   # V11 专项
# V12 自适应时钟估计/动态缓冲（显式 opt-in；真实 ppm 仅驱动端提供，不传 session）
python3 spikes/voice/demo_v11_buffered.py --adaptive --offline-only --json
python3 spikes/voice/demo_v11_buffered.py --adaptive --require-native --json
# 短墙钟只验证结构/安全/收支/清理，不宣称长时收敛或已校正；完整 1800 秒留待本线在干净最终提交上本地独立复验，尚未在本轮执行
python3 spikes/voice/stability_v11.py --seconds 2 --adaptive --json
python3 spikes/voice/stability_v11.py --seconds 1800 --adaptive --json
# V12 脱敏验收证据目录（SSD1 gitignored 独立目录）
mkdir -p spikes/voice/.build_v06/v12-dsh
python3 spikes/voice/demo_v11_buffered.py --adaptive --offline-only --json > spikes/voice/.build_v06/v12-dsh/v12_pure_demo.json
python3 spikes/voice/demo_v11_buffered.py --adaptive --require-native --json > spikes/voice/.build_v06/v12-dsh/v12_native_demo.json
python3 spikes/voice/stability_v11.py --seconds 2 --adaptive --json > spikes/voice/.build_v06/v12-dsh/v12_stability_short.json
(cd spikes/voice && python3 -W error -m unittest test_adaptive_clock.py test_buffered_voice.py test_stability_v11.py -v)   # V12+V11 专项
# V13 设备生命周期/异常恢复演示与稳定性（纯 Python / 强制 V06 原生；缺 helper 返回 3，不假通过）
python3 spikes/voice/demo_v13_device_lifecycle.py
python3 spikes/voice/demo_v13_device_lifecycle.py --offline-only --json
python3 spikes/voice/demo_v13_device_lifecycle.py --require-native --json
# 短墙钟仅验证结构/安全/收支/清理/生命周期，不宣称 1800 秒已完成；完整 1800 秒留待本线在干净最终提交上本地独立复验，尚未在本轮执行
python3 spikes/voice/stability_v13.py --seconds 2 --json
python3 spikes/voice/stability_v13.py --seconds 1800 --json
# V13 脱敏验收证据目录（SSD1 gitignored 独立目录）
mkdir -p spikes/voice/.build_v06/v13-dsh
python3 spikes/voice/demo_v13_device_lifecycle.py --offline-only --json > spikes/voice/.build_v06/v13-dsh/v13_pure_demo.json
python3 spikes/voice/demo_v13_device_lifecycle.py --require-native --json > spikes/voice/.build_v06/v13-dsh/v13_native_demo.json
python3 spikes/voice/stability_v13.py --seconds 2 --json > spikes/voice/.build_v06/v13-dsh/v13_stability_short.json
(cd spikes/voice && python3 -W error -m unittest test_device_lifecycle.py -v)   # V13 专项
# 自定义 build-dir 时把 helper 路径显式传给 demo/API：
# python3 spikes/voice/demo_v06_native_audio.py --native-helper <build目录>/macos_audio_renderer
# python3 spikes/voice/demo_v07_echo_barge.py --native-helper <build目录>/macos_audio_renderer --json

# 只跑 V01 引擎 / V02 增量 / V03 音频输入与 ASR / V03 打断 / 真实 TTS 适配器 / 帧编解码 / V04 探针 / V05 ASR 适配器与探针 / V06 原生
python3 -m unittest discover -s spikes/voice -p 'test_voice_engine.py' -v
python3 -m unittest discover -s spikes/voice -p 'test_incremental_engine.py' -v
python3 -m unittest discover -s spikes/voice -p 'test_audio_input.py' -v
python3 -m unittest discover -s spikes/voice -p 'test_streaming_asr.py' -v
python3 -m unittest discover -s spikes/voice -p 'test_barge_in.py' -v
python3 -m unittest discover -s spikes/voice -p 'test_dashscope_realtime.py' -v
python3 -m unittest discover -s spikes/voice -p 'test_incremental_dashscope.py' -v
python3 -m unittest discover -s spikes/voice -p 'test_ws_client.py' -v
python3 -m unittest discover -s spikes/voice -p 'test_tts_probe.py' -v
python3 -m unittest discover -s spikes/voice -p 'test_dashscope_asr.py' -v
python3 -m unittest discover -s spikes/voice -p 'test_asr_probe.py' -v
python3 -m unittest discover -s spikes/voice -p 'test_native_audio.py' -v
python3 -m unittest discover -s spikes/voice -p 'test_echo_canceller.py' -v
python3 -m unittest discover -s spikes/voice -p 'test_echo_eval.py' -v
python3 -m unittest discover -s spikes/voice -p 'test_echo_scene.py' -v
python3 -m unittest discover -s spikes/voice -p 'test_lip_timeline.py' -v
python3 -m unittest discover -s spikes/voice -p 'test_voice_session.py' -v
python3 -m unittest discover -s spikes/voice -p 'test_buffered_voice.py' -v
python3 -m unittest discover -s spikes/voice -p 'test_stability_v11.py' -v
python3 -m unittest discover -s spikes/voice -p 'test_adaptive_clock.py' -v

# V04 静默探针离线模式（默认离线：不读环境凭据、不联网、无声卡；输出目录必须显式指定）
python3 spikes/voice/tts_probe.py --offline --output-dir <显式输出目录>
python3 spikes/voice/tts_probe.py --offline --scenario timeout --timeout-seconds 0.1 --output-dir <显式输出目录>

# V04 真实 --live 已于 2026-12-16 macOS arm64 独立实测一次（单次样本，脱敏摘要见第 9 节）；
# 自动测试不联网仍不执行真实 --live；运行前环境已有 DASHSCOPE_API_KEY：
# python3 spikes/voice/tts_probe.py --live --output-dir <显式输出目录> --timeout-seconds 45

# V05 流式 ASR 探针离线模式（默认离线：不读环境凭据、不联网；内置 24k 合成 WAV，或显式 --input-wav 测试转换）
python3 spikes/voice/asr_probe.py --offline --output-dir <显式输出目录>
python3 spikes/voice/asr_probe.py --offline --input-wav <24k单声道PCM16LE合成WAV> --output-dir <显式输出目录>
python3 spikes/voice/asr_probe.py --offline --scenario timeout --timeout-seconds 0.1 --output-dir <显式输出目录>

# V05 真实 --live 在 2026-12-16 北京同端点实连中于握手阶段被 HTTP 401 InvalidApiKey 阻断，样本零上传；真实 CER/延迟未验。
# 自动测试不联网不执行 --live；--live 入口固定要求 --input-wav（两份已知 V04 合成样本 SHA256 之一）与环境 DASHSCOPE_API_KEY：
# python3 spikes/voice/asr_probe.py --live --input-wav <已知V04合成样本.wav> --output-dir <显式输出目录> --timeout-seconds 45
```

也可在 `spikes/voice` 目录内运行 `python3 demo.py`、`python3 demo_incremental.py`、`python3 demo_voice_input.py`、`python3 demo_v06_native_audio.py`、`python3 demo_v07_echo_barge.py`、`python3 demo_v08_lip_timeline.py`、`python3 demo_v09_voice_session.py`、`python3 demo_v10_duplex.py`、`python3 demo_v11_buffered.py`、`python3 demo_v11_buffered.py --adaptive`、`python3 stability_v11.py --seconds 2 --json`、`python3 stability_v11.py --seconds 2 --adaptive --json`、`python3 demo_v13_device_lifecycle.py`、`python3 stability_v13.py --seconds 2 --json` 或 `python3 -m unittest discover -p 'test_*.py' -v`。自动测试全程不访问真实服务、不打开音频设备、不录音、不播音；PCM 为合成数据，V03 ASR 文本由脚本提供而非音频推断，V05 离线探针用确定性伪 WebSocket 与合成音频；V06 原生离线测试只调用本地编译的 AVFoundation `AVAudioEngine` manual rendering helper（无硬件 I/O）；未编译 helper 时 V06 原生测试会明确 skip 并提示构建命令，不能视为原生测试通过。V08 默认/`--input-wav --offline-only` 纯 Python 路径始终可用；尝试 V06 原生核对但 helper 缺失/失败时 JSON 明确 `verified=false` 且不回退冒充原生，`--require-native` 返回 3；Node 协调器只读核对可选，Node 不可用时明确 `unavailable` 并跳过该项而非假称已验证。V09/V10/V11/V12/V13 复用同一 V06 helper；`--require-native` 下原生不可用/失败退出 3；V09/V10/V11/V12/V13 离线路径不读取环境凭据、不构造/打开真实网络连接；V11/V12/V13 稳定性 CLI 仅按真实单调墙钟运行合成会话，需显式指定 `--seconds`，不默认运行长测，1800 秒留待本线在干净最终提交上本地独立复验并留存脱敏报告（尚未在本轮执行）；V12 `--adaptive` 短测不宣称长时收敛或已校正；V13 生命周期稳定性短测不宣称 1800 秒长测完成。TTS/ASR 适配器本身不读取 `DASHSCOPE_API_KEY` 环境变量；V04/V05 默认离线路径也不读取环境凭据或联网，只有显式 `--live` 分支由 CLI 读取 `DASHSCOPE_API_KEY` 并只在本次调用注入，自动测试用临时伪值验证其不泄漏、不落盘、不打印。V04 输出目录若已有同名 `tts_probe.wav`/`tts_probe_report.json`（含软链/目录）或存在锁文件，V05 输出目录若已有同名 `asr_probe_report.json`（含软链/目录）或存在 `.asr_probe.lock`，V08 输出目录若已有同名 `lip_timeline.json`/`lip_fixture.json`/`lip_metrics.json`/`lip_comparison.svg`（含软链/目录）或存在 `.v08_lip.lock`，会在任何写入前非零拒绝且不改历史；复用路径请改用新目录或先人工归档移走旧证据。V04 真实 `--live` 单次独立实测见第 9 节，不属于自动回归；V05 2026-12-16 北京实连在握手 HTTP 401 InvalidApiKey 阻断（零音频上传），真实 CER/延迟未验。V06 构建输出、Swift 模块缓存和临时产物默认全部位于 `spikes/voice/.build_v06/`（不提交）；`.gitignore` 忽略 `__pycache__/`、`*.pyc` 与 `.build_v06/`。

## 4. 核心用法（离线）

以下样例由 `test_readme_example.py` 从本文档提取并离线执行（在仓库根目录手动运行时需设置 `PYTHONPATH=spikes/voice`，或进入 `spikes/voice` 目录运行）。

```python
from simulated_transport import SimulatedTransport
from synthetic import tone_pcm
from voice_engine import (
    DeterministicSilentSink, PcmFormat, PlaybackEngine, SegmentSpec,
)

sim = SimulatedTransport(chunk_ms=20, plan_on_start=False)
sink = DeterministicSilentSink(PcmFormat())  # PCM16LE mono 24000 Hz
engine = PlaybackEngine(sim, sink, block_ms=10)

segments = [
    SegmentSpec(seq=0, text="第一段", segment_id="seg-0"),
    SegmentSpec(seq=1, text="第二段", segment_id="seg-1"),
]
handle = engine.start_turn("turn-1", segments)

# 只投递第一段首块：不等段结束，推进 10ms 即真实消费 240 帧 = 480 字节
sim.emit_chunk(handle.playback_id, 0, tone_pcm(20))
engine.advance(10)
assert engine.segment_receipts[-1].consumed_bytes == 480
assert engine.segment_receipts[-1].state == "playing"
assert not engine.segment_receipts[-1].terminal

# 补齐两段的剩余音频与结束事件（手写样例必须覆盖全部段）
sim.emit_chunk(handle.playback_id, 0, tone_pcm(10, freq_hz=660))
sim.emit_end(handle.playback_id, 0)
sim.emit_chunk(handle.playback_id, 1, tone_pcm(20, freq_hz=520))
sim.emit_end(handle.playback_id, 1)

# 限步排空确定性时钟，事件缺失时明确报错而不是死循环
steps = 0
while engine.diagnostics().active:
    engine.advance(10)
    steps += 1
    if steps > 1000:
        raise RuntimeError("playback did not finish within 1000 ticks")

print(engine.segment_receipts[-1])  # 含 received/consumed/position/terminal
print(engine.turn_receipts[-1])     # 轮次唯一终态回执
print(engine.lipsync_timeline[-1])  # 最后一条为 reset(openness=0)
assert engine.turn_receipts[-1].state == "completed"
assert sink.pending_bytes() == 0
assert steps == 4
engine.close()
```

`SimulatedTransport(plan_on_start=True)`（默认）会按段顺序把合成 PCM 预先排入队列，通过 `deliver_next()` 逐事件投递来模拟流式到达；`emit_chunk`/`emit_end`/`emit_error` 可在 `stop` 之后继续显式调用，用于注入旧任务迟到回调。模拟传输在 `stop` 时清理该 `playback_id` 的未投递事件，但保留 emit 回调直到 `close()` 以便测试竞态（仅测试替身行为）。

### 显式控制语义

- `start_turn(turn_id, segments, *, transport_credential=None) -> PlaybackHandle`：
  - `segments` 必须是 `SegmentSpec`，`seq` 从 0 连续递增，`text` 非空，段内 `segment_id` 唯一（缺省为 `seg-{seq}`）；否则抛出 `ValueError`/`TypeError`，且不影响当前播放。
  - 若已有播放，先以 `interrupted` / `reason="superseded"` 立即终止旧轮次，再启动新轮次。
  - 返回 `PlaybackHandle(playback_id, turn_id)`；`playback_id` 在引擎内单调递增、永不复用。
  - `transport_credential` 只在本次调用透传给 transport，不存入请求、回执、诊断或错误文本。
- `interrupt(reason="user_barge_in", *, playback_id=None, turn_id=None) -> bool`：立即打断。带 `playback_id`/`turn_id` 过滤时，不匹配则无操作，避免旧控制误伤新轮次（复用业务 `turn_id` 时请用 `playback_id`）。
- `cancel(reason="user_cancel", *, playback_id=None, turn_id=None) -> bool`：主动取消，状态 `cancelled`。
- `advance(ms)`：推进确定性时钟并逐 `block_ms` 块消费；`ms=0` 只轮询 transport；`ms` 必须是非负整数。调用时先 `transport.poll()`，再让输出端消费，再更新回执/口型。
- `close()`：取消活动轮次（`cancelled`/`engine_closed`），随后关闭 transport 与输出端；幂等。关闭后 `start_turn`/`advance` 抛 `EngineClosedError`，`interrupt`/`cancel` 返回 `False`。
- 打断/取消/替换/失败/正常完成都会：清空输出队列与引擎缓冲、清除活动状态、调用 `transport.stop(playback_id, reason)`（`completed` 或取消/失败原因）、输出口型归零 reset cue 与终态回执。迟到事件在无活动轮次或 `playback_id` 不匹配时计入 `dropped_events` 并丢弃。

### 回调重入规则

- `on_segment_receipt` / `on_turn_receipt` / `on_lipsync` 是**同步观察回调**：回调内可读取回执、时间轴、属性和 `diagnostics()`，但不得调用会改变播放状态或资源的 `start_turn` / `open_turn` / `append_segment` / `end_input` / `advance` / `interrupt` / `cancel` / `close`；这些重入调用一律立即抛 `EngineReentrancyError`，不会排队、不会覆盖外层调用，也不会生成半启动轮次或孤儿 transport 资源。后续控制请在触发引擎调用的外层 API 返回后再调度。
- 上述重入调用在监听器内部抛 `EngineReentrancyError`（关闭回调内为 `EngineClosedError`）；若监听器未自行捕获，引擎统一捕获并计入 `diagnostics().callback_errors`，继续派发剩余终态回执/口型 reset。监听器内其它异常同样只计入 `callback_errors`，不会阻断终态派发或留下半个轮次。
- `close()` 在派发终态回调**之前**提交 `_closed=True`：因此关闭回调内再调用 `start_turn` / `advance` 会得到 `EngineClosedError`，`interrupt` / `cancel` 返回 `False`，`close()` 幂等；关闭完成后引擎没有 active 轮次，transport 与 sink 均已关闭。`start_turn` 替换旧轮时若旧轮终态回调试图再 `start_turn`，该内层调用被 `EngineReentrancyError` 拒绝，外层替换正常完成，不会出现孤儿/被覆盖的轮次。

### 传输边界

```python
class PlaybackTransport:
    def start(self, request: SynthesisRequest, emit, *, credential=None) -> None: ...
    def poll(self) -> None: ...
    def stop(self, playback_id: int, reason: str) -> None: ...
    def close(self) -> None: ...
```

Transport 向 `emit` 发送 `TransportEvent`：

| `type` | 字段 | 含义 |
| --- | --- | --- |
| `audio` | `playback_id`, `seq`, `pcm` | 该段的 PCM16LE 字节，可乱序/分块到达 |
| `end` | `playback_id`, `seq` | 该段不再有音频 |
| `error` | `playback_id`, `code`, `message` | 致命传输/合成错误 |

Transport 必须回传 `start` 收到的 `playback_id`。引擎接受未来段提前到达的 `audio`/`end`，在引擎内按段缓存并在前序段播完后才送入输出端；单段或单轮未来段提前音频缓存超过 `max_buffered_bytes_per_segment` / `max_buffered_bytes_total` 时以 `buffer_limit_exceeded` 失败。

### 音频输出边界

`AudioOutput` 定义 `format`、`now_ms`、`enqueue(playback_id, seq, pcm)`、`advance(ms) -> [ConsumedAudio]`、`flush() -> discarded_bytes`、`pending_bytes(...)`、`close()`。

`DeterministicSilentSink` 是无声可控时钟实现：不打开设备，`enqueue` 保留入队分块粒度；`advance(ms)` 推进虚拟时钟，并按该 tick 的完整 PCM 帧预算合并消费队首同段的连续多块（包括跨块拆分半帧字节边界的情况），返回一个 `ConsumedAudio`（含被消费的 `pcm`、`frames`、起止时钟）。因此同一段相同 PCM 无论一次入队还是拆成十个 1ms 块入队，消费字节/帧、播放用时、位置、口型能量与回执完全一致；`flush()` 立即丢弃排队音频并返回丢弃字节数。格式固定为 PCM16LE 单声道（默认 24000 Hz，支持 8000/16000/24000/48000 用于真实适配器），`block_ms` 必须对应整数帧。

## 5. V02 增量文本流与停滞回收（离线）

V02 让 A 上游无需等整轮生成完毕：`open_turn` 打开唯一播放代次，`append_segment` 按序提交 A 已定稿的文本段，`end_input` 显式封口。分段策略、角色与 E/M/P/B 判断仍归 A，V 只原样传递文本并保留 `segment_id`。固定分段 API `start_turn` 保持 V01 语义，内部同样按封口轮次处理。

以下增量样例由 `test_readme_example.py` 从本文档提取并离线执行：

```python
from simulated_transport import SimulatedTransport
from synthetic import tone_pcm
from voice_engine import DeterministicSilentSink, PcmFormat, PlaybackEngine

sim = SimulatedTransport(chunk_ms=20, plan_on_start=False)
sink = DeterministicSilentSink(PcmFormat())
engine = PlaybackEngine(
    sim, sink, block_ms=10,
    input_idle_timeout_ms=200,
    first_audio_timeout_ms=200,
    stall_timeout_ms=200,
)
handle = engine.open_turn("turn-inc")
assert engine.append_segment(handle, 0, "第一段", "seg-0").segment_id == "seg-0"

# 首段首块即可播放，此时第二段尚未追加、轮次也未封口
sim.emit_chunk(handle.playback_id, 0, tone_pcm(20))
engine.advance(10)
assert engine.segment_receipts[-1].state == "playing"
assert engine.turn_receipts == []

# 首段结束不会结束未封口的轮次；播完后等待后续输入
sim.emit_chunk(handle.playback_id, 0, tone_pcm(10, freq_hz=660))
sim.emit_end(handle.playback_id, 0)
engine.advance(20)
assert engine.diagnostics().active
assert engine.diagnostics().wait_phase == "awaiting_input"
assert engine.turn_receipts == []

engine.append_segment(handle, 1, "第二段", "seg-1")
sim.emit_chunk(handle.playback_id, 1, tone_pcm(20, freq_hz=520))
sim.emit_end(handle.playback_id, 1)
engine.advance(20)
assert engine.diagnostics().active  # 仍未封口
assert engine.turn_receipts == []

assert engine.end_input(handle)
assert engine.turn_receipts[-1].state == "completed"
assert [r.segment_id for r in engine.segment_receipts if r.terminal] == ["seg-0", "seg-1"]
engine.close()
```

### 增量接口语义

- `open_turn(turn_id, *, transport_credential=None) -> PlaybackHandle`：打开一个未封口的增量轮次；返回带唯一 `playback_id` 的句柄（引擎内单调递增、永不复用）。若已有 V01/V02 活动轮次，先以 `interrupted`/`superseded` 终止旧轮；`transport` 必须实现 `supports_incremental`（默认 `False`，模拟传输与 DashScope 适配器为 `True`），否则在任何状态变更前抛 `IncrementalStreamError`。`transport_credential` 仍仅在本次调用透传，不存储。
- `append_segment(handle_or_playback_id, seq, text, segment_id=None) -> SegmentSpec`：`seq` 必须等于当前已追加段数（从 0 连续递增）；`text` 非空字符串；`segment_id` 非空且在一轮内唯一（缺省 `seg-{seq}`），原样传给 transport 并保留在 `SegmentReceipt.segment_id`。`handle` 可用 `PlaybackHandle` 或整数 `playback_id`。
  - 拒绝且不修改活动轮次（不调用 transport）：序号非法/跳号/重复、重复 `segment_id`、非法文本/ID、封口后追加、积压超过上限，抛 `IncrementalStreamError`（同时是 `EngineError` 与 `ValueError`）。
  - 旧代次/已终止轮次/句柄 `turn_id` 不匹配，抛 `StalePlaybackError`（`IncrementalStreamError` 子类）；新轮次（即使复用同一 `turn_id`/`segment_id`）不受影响。
  - 合法的追加先登记到活动轮次再通知 `transport.append_segment`；transport 同步抛异常时以 `transport_append_failed` 终止当前轮并抛 `IncrementalStreamError`。
- `end_input(handle_or_playback_id) -> bool`：显式封口。首次接受返回 `True`；同一已封口活动轮重复封口幂等返回 `False`（不重复通知 transport）；旧代次抛 `StalePlaybackError`。空流封口（未追加任何段）以 `failed` / `empty_stream` 给出唯一终态并清理；未封口时已追加段即使都播完也不会产生轮次终态。
- 封口时机：播放前封口（后续音频到达/播完才完成）、排空缓冲中封口、全部段播完等待输入时封口（立即完成）均支持；每个已播完段仍有自己的 `completed` 段终态，轮次 `TurnReceipt` 只在封口且全部段完成后发一次。
- 上游暂停：已收到的段可先播放完；未封口轮次保持 active，`diagnostics().wait_phase == "awaiting_input"`，口型归零；后续 `append_segment` 以新段序号续接。
- 打断/取消/替换/关闭/迟到：与 V01 一致地清空输出缓冲、终止活动轮、回执唯一终态、`transport.stop(playback_id, reason)` 与 reset 口型；旧代次迟到 transport 事件按 `playback_id` 丢弃，旧句柄 `append_segment`/`end_input` 被拒绝且不伤新轮次。固定 `start_turn` 与 `open_turn` 互相替换均以 `interrupted`/`superseded` 结束旧轮。

### 等待超时、等待阶段与回收

`PlaybackEngine(...)` 新增可配置超时（毫秒，基于确定性 `advance` 时钟；`None` 关闭，正整数启用，非法值抛 `ValueError`）：

| 构造参数 | 默认 | 计时阶段/条件 | 终态错误码 |
| --- | --- | --- | --- |
| `input_idle_timeout_ms` | `10000` | 未封口增量轮次已无待播/在播段（或尚未追加任何段），输出队列已空，等待下一次 `append_segment`/`end_input` | `input_idle_timeout` |
| `first_audio_timeout_ms` | `10000` | 当前段已追加/提交但尚未收到任何音频（覆盖等待连接/session 更新/合成启动）；收到首块音频即清零 | `first_audio_timeout` |
| `stall_timeout_ms` | `10000` | 当前段已收到过音频但未收到 `end`，且输出缓冲已耗尽、没有新音频/结束进展；收到音频或 `end` 即清零 | `stall_timeout` |

- 超时以 `block_ms` tick 累计（最后一个不足 `block_ms` 的 tick 也计入并可能跨过阈值）；发生段完成/推进的转换 tick 不计入下一等待阶段。
- **不会误超时的情形**：持续收到新音频/结束进展的长段合成会不断清零 `stall_timeout_ms`；`end` 已收到后的输出排空（`draining`）不参与合成超时；`first_audio` 等待段之前一段的音频排空不计入；当前段缓冲未排空（`playing`）不计入 stall，排空完成后真正饥饿才开始累计；未封口轮次在音频播放/排空期间不计 input idle。
- 超时后：当前活动轮次以 `failed` 终态唯一失败（`TurnReceipt.error_code == reason == 对应错误码`），未完成段补发 `failed` 终态回执，清空输出与引擎缓冲，调用 `transport.stop(playback_id, reason)`，口型输出 reset 归零；旧代次迟到 chunk/end/error 无害丢弃，新轮次拥有全新计时预算并可正常使用。不自动重试、不自动回退。
- `diagnostics()` 新增字段：`sealed`, `incremental`, `segment_count`, `wait_phase`, `unplayed_audio_bytes`（当前轮次已接收但尚未被输出消费的字节总数，包含当前段输出队列、未来段引擎缓存与无法消费的半帧尾巴，消费时实时减少）。`wait_phase` 区分：
  - `awaiting_input`：未封口且当前无段/已追平，等待追加或封口（对应 `input_idle_timeout_ms`）；
  - `awaiting_first_audio`：当前段尚无任何音频（对应 `first_audio_timeout_ms`）；
  - `playing`：当前段已有音频且尚有**至少一个完整 PCM 帧**可在输出端消费（不超时）；
  - `awaiting_continuation`：当前段已有音频、尚未 `end`，但输出端已无完整帧可消费（含仅剩无法消费的 PCM16 单字节尾巴）；对应 `stall_timeout_ms`；
  - `draining`：当前段已收到 `end`、输出端仍在排空（不超时）；`None` 为无活动轮次（`finalizing` 为极短内部态）。
  - 诊断与 stall 计时使用同一判定：`unplayed_current = received_bytes - consumed_bytes`，仅当 `unplayed_current >= frame_size` 时视为有完整帧在播/可排空；否则计入 `stall_timeout_ms` 饥饿等待。因此单字节首块、或整帧播尽后残留半帧且传输停更时，诊断显示 `awaiting_continuation` 而非 `playing`，并在 `stall_timeout_ms` 后失败清理；若半帧在时限内补齐为整帧则清零继续正常播放；若传输直接发 `end` 且整段总字节为奇数，仍以 `odd_pcm_byte_count` 失败（不等待超时）。
- 积压上限（防止上游无限追加文本/缓存音频）：
  - `max_incremental_segments`（默认 `256`）：单轮增量追加段数**累计**上限；
  - `max_incremental_text_bytes`（默认 `262144`，按 UTF-8 字节计文本，不含 ID）：单轮文本总量**累计**上限；
  - 超过这两个累计上限的 `append_segment` 抛 `IncrementalStreamError`，不修改活动轮次；错误信息明确提示“累计上限，需封口后另开新轮次”。**等待播放不会释放段数/文本累计额度**，只能封口后开新轮次或构造引擎时提高上限。
  - `max_buffered_bytes_total`（默认 16 MiB/轮次）现在统一限制**当前轮次未播放音频积压**：当前段直接送入输出端的队列 + 尚未轮到的未来段引擎缓存 + 半帧尾巴之和。用 O(1) 引擎计数 `unplayed_audio_bytes` 维护（接收新块时增加、输出真实消费时减少、未来段转当前时只移动不重复计数），不会逐块遍历输出队列，也不会把已消费的累计播放量算作积压；实际消费后额度立即释放。超过上限以 `buffer_limit_exceeded` 失败并清空输出/引擎缓冲、停止 transport、归零口型，下一轮次额度重新计算。
  - `max_buffered_bytes_per_segment`（默认 4 MiB/段）仍限制单个未来段在引擎内提前缓存的音频；触发时同样以 `buffer_limit_exceeded` 失败。
  - 模拟传输 `plan_on_start=True` 会为每次已追加段排队合成事件，其总量受段数/文本累计上限约束。上述上限不是全进程内存配额，历史回执/口型时间轴仍无上限保留；DashScope 服务端自身限流/文本长度限制未建模。
- 超时默认 `10000ms` 对 V01 固定分段同样生效于 `first_audio_timeout_ms`/`stall_timeout_ms`（`start_turn` 启动即封口，不涉及 input idle）；需要无限等待测试/离线验证时可显式传 `None`。

### 增量传输边界

`PlaybackTransport` 新增默认非抽象接口，保持 V01 仅实现 `start/poll/stop/close` 的传输兼容：

```python
class PlaybackTransport:
    @property
    def supports_incremental(self) -> bool: ...
    def append_segment(self, playback_id: int, segment: SegmentSpec) -> None: ...
    def end_input(self, playback_id: int) -> None: ...
```

`SynthesisRequest` 新增 `incremental: bool = False`；`open_turn` 以 `incremental=True, segments=()` 调用 `start`，随后每次合法追加调用 `append_segment(playback_id, SegmentSpec)`，首次封口调用一次 `end_input(playback_id)`。`SimulatedTransport` 实现上述接口：`append_segment` 在校验活动轮/未封口/连续 seq/段 ID 后记录段，并在 `plan_on_start=True` 时按该段合成音频排入计划队列；`end_input` 记录一次封口（重复/旧代次直接抛错）；新增 `input_end_calls`、`sealed_playbacks`、`appended_segments(playback_id)` 诊断属性。

## 6. V03 离线语音输入、流式 ASR 与可控打断（离线）

以下样例由 `test_readme_example.py` 提取并离线执行（根目录手动运行时需设置 `PYTHONPATH=spikes/voice`，或进入 `spikes/voice` 目录运行）。ASR 文本由脚本提供，**不是音频推断**；样例只做音频工程，不接对话/角色策略。

```python
from audio_input import VadConfig
from barge_in import BargeInController
from simulated_transport import SimulatedTransport
from streaming_asr import (
    AsrConfig, AsrScript, ScriptedAsrTransport, VoiceInputPipeline,
)
from synthetic import silence_pcm, tone_pcm
from voice_engine import (
    DeterministicSilentSink, PcmFormat, PlaybackEngine, SegmentSpec,
)

fmt16 = PcmFormat(sample_rate=16000)
vad_cfg = VadConfig(
    onset_frames=2, min_silence_ms=60, pre_roll_ms=40, max_utterance_ms=2000,
)
stream = (
    silence_pcm(20, sample_rate=16000)
    + tone_pcm(20, amplitude=0.8, sample_rate=16000)  # one-frame transient noise
    + silence_pcm(60, sample_rate=16000)
    + tone_pcm(40, sample_rate=16000)
    + silence_pcm(80, sample_rate=16000)
)
transport = ScriptedAsrTransport(
    [AsrScript(partials=("syn",), final="SYNTHETIC", partial_at_bytes=(640,))],
    auto_emit=True,
)
vad_events, results = [], []
pipeline = VoiceInputPipeline(
    fmt16, vad_config=vad_cfg, asr_transport=transport,
    asr_config=AsrConfig(final_timeout_ms=None),
    turn_id="turn-1", input_generation=1,
    on_vad_event=vad_events.append, on_asr_result=results.append,
)
fed = []
# Feed through the confirmation frame (7 frames at 16 kHz / 20 ms = 640 B each).
prefix = stream[: 7 * 640]
for offset in range(0, len(prefix), 7):  # odd chunking is input-chunk invariant
    fed.extend(pipeline.feed(prefix[offset : offset + 7]))
assert [e.type for e in fed] == ["noise_rejected", "speech_start"]
assert transport.opened_generations == (1,)
assert transport.end_audio_counts == ((1, 0),)  # end_audio not sent yet
assert transport.request(1).end_sample is None  # endpoint still unknown
assert len(transport.audio_bytes(1)) == 2560  # pre-roll + confirmation sent now
pre_end = pipeline.poll_asr()
assert [(r.state, r.is_final, r.text, r.end_sample) for r in pre_end] == [
    ("partial", False, "syn", None),
]
for offset in range(len(prefix), len(stream), 7):
    fed.extend(pipeline.feed(stream[offset : offset + 7]))
fed.extend(pipeline.finish_input())
collected = pipeline.poll_asr()
assert fed == vad_events
assert [e.type for e in vad_events] == ["noise_rejected", "speech_start", "speech_end"]
assert results == pre_end + collected
assert [(r.state, r.terminal, r.is_final, r.text) for r in results] == [
    ("partial", False, False, "syn"),
    ("completed", True, True, "SYNTHETIC"),
]
assert transport.request(1).end_sample is None
assert transport.end_audio_counts == ((1, 1),)
assert results[-1].turn_id == "turn-1" and results[-1].recognition_generation == 1
assert results[-1].start_sample == vad_events[-1].utterance.start_sample
assert results[-1].end_sample == vad_events[-1].utterance.end_sample
assert transport.audio_bytes(1) == vad_events[-1].utterance.pcm

# Explicit opt-in barge-in: default disabled, then enabled with exact binding.
sim = SimulatedTransport(plan_on_start=True)
sink = DeterministicSilentSink(PcmFormat(sample_rate=24000))
engine = PlaybackEngine(sim, sink)
handle = engine.start_turn("turn-1", [SegmentSpec(0, "SYNTHETIC_PLAYBACK")])
sim.deliver_all()
engine.advance(20)  # playback active, sink has unplayed audio, mouth open
barge = BargeInController(engine)  # default enabled=False
binding = barge.arm(input_generation=2, playback_id=handle.playback_id)
barge.set_enabled(True)  # explicit opt-in
barge_pipeline = VoiceInputPipeline(
    fmt16, vad_config=vad_cfg, input_generation=2,
    asr_transport=ScriptedAsrTransport([AsrScript(final="SYNTHETIC_BARGE")], auto_emit=True),
)
barge_events = barge_pipeline.feed(
    tone_pcm(40, sample_rate=16000) + silence_pcm(100, sample_rate=16000)
)
for event in barge_events:
    barge.on_vad_event(binding, event)
assert engine.active_handle is None
assert sink.pending_bytes() == 0
assert engine.current_mouth == 0.0
assert engine.turn_receipts[-1].state == "interrupted"
assert engine.lipsync_timeline[-1].kind == "reset"
barge_pipeline.finish_input()
pipeline.close()
barge_pipeline.close()
engine.close()
```

### 6.1 音频输入与能量 VAD

- **支持格式与拒绝**：`PcmFormat(sample_rate=...)` 单声道 PCM16LE，采样率 `8000/16000/24000/48000` Hz（至少含 16 kHz）；非法采样率（如 44100）、立体声、非 16-bit、非 `PcmFormat`、`frame_ms` 非正整数/无法整除帧样本，均在构造时抛 `AudioFormatError(ValueError)`；非 bytes-like 分块抛 `TypeError`；`finish()`/关闭后再喂入抛 `AudioInputClosedError`。
- **分帧与样本规则**：`Pcm16Framer` / `StreamingVoiceInput` 接受任意字节分块（含 1 字节分块跨样本边界），内部拼接奇数尾巴；每个 `AudioFrame` 有 `index`, `pcm`, `start_sample/end_sample`（样本左闭右开）, `start_ms/end_ms`, `partial`, `rms`, `sample_rate`。同一流整块/1 字节/任意奇偶分块产生的帧、VAD 事件与 `VadUtterance` 完全一致（分块不变性）。`finish()` 规则：遗留在缓冲区中的完整样本即使不足一个 `frame_ms` 帧，也作为**最后一个短帧**输出（`partial=True`，按实际样本数，不补零）；若还剩单个不完整样本字节，则丢弃并计入 `finish_report.dropped_incomplete_bytes`；仅 1 字节不产生帧；`finish()` 幂等（第二次返回空帧/0 丢弃，总样本/帧数保留）；`Pcm16Framer.discard()` / `StreamingVoiceInput.close()` 丢弃未完成状态；`Pcm16Framer.discard_pending()` 丢弃未成帧字节（保留已输出帧的样本位置）。
- **流式音频提交**：`StreamingVoiceInput.feed_updates(pcm)` / `finish_updates()` 按精确顺序返回 `VadEvent` 与 `SpeechAudioChunk`（`utterance_id`, `input_generation`, `sample_rate`, `pcm`, `start_sample/end_sample`, `start_ms/end_ms`, `initial`）。`feed(pcm)` / `finish()` 是保留的整句事件接口（仅返回 `VadEvent`；完整语句音频仍在 `speech_end.utterance.pcm`）。确认起说时的初始提交包含前滚 + 确认语音帧（`initial=True`）；之后每次有效语音帧立即提交（含紧邻其前已暂存的短停顿静音）；**尾静音暂存待判定**：若后续语音在 `min_silence_ms` 内恢复，暂存静音随恢复帧提交一次；若触发尾静音结束/`max_duration`/`turn_change`/`input_end`，暂存尾静音丢弃且不进入语句与已提交音频。所有已提交 chunk 按序拼接严格等于最终 `VadUtterance.pcm`，不重复/不漏发，且与输入分块方式无关。
- **`VadConfig`**（能量 VAD，全部基于确定性帧/RMS，无模型）：
  - `energy_threshold`（默认 `0.02`，满量程 RMS 归一化 `[0,1]`，`rms >= threshold` 视为语音帧）；
  - `onset_frames`（默认 `2`）：连续语音帧达到该数量才确认起说；未达确认前遇静音/结束则抑制为瞬态噪声，发 `noise_rejected` 事件（`reason="onset_not_confirmed"` 或 `"input_end"`），不产生语句；
  - `min_silence_ms`（默认 `200`）：语音中短于该时长的静音停顿不切句（停顿帧保留在句内音频中）；尾随静音累计达到该时长才以 `reason="silence"` 结束，`end_sample` 为最后一个语音帧结尾，不把尾静音包含进语句；等于阈值即切句；
  - `pre_roll_ms`（默认 `120`）：确认起说时保留起说前最近最多该时长的原始帧进入语句音频，`start_sample` 相应前移（流起点截断，实际 `pre_roll_ms` 记录在事件与 `VadUtterance` 中）；`0` 关闭前滚；被拒绝的瞬态噪声帧可作为后续语句前滚保留的原始近期帧；
  - `max_utterance_ms`（默认 `15000`）：最长句兜底，按**从当前句首个语音帧（trigger）到当前帧结尾的语音活动跨度**判定，不含前滚；即将超过上限时在帧边界切分上一句（`reason="max_duration"`，结束于最后语音帧），若仍在连续说话则下一帧立即开启新句（无前滚、不重叠、不丢音）；首句总跨度上界约为 `pre_roll_ms + max_utterance_ms`（帧粒度，缓冲有界）。
  - 缓冲上界：活跃句帧数 + 未确认候选帧 + 前滚环形缓冲均受上述参数约束，`StreamingVoiceInput.buffered_frames` 可观察；持续长语音会被切分为有界语句。
- **事件与语句**：`StreamingVoiceInput.feed(pcm) -> List[VadEvent]`、`finish() -> List[VadEvent]`；事件类型：
  - `speech_start`：确认起说，含 `utterance_id`, `input_generation`, `sample_rate`, `start_sample/end_sample`（含前滚至确认帧末）, `start_ms/end_ms`, `pre_roll_ms`；
  - `speech_end`：语句结束，含 `utterance: VadUtterance`（`utterance_id`, `format`, `pcm`, `start_sample/end_sample`, `start_ms/end_ms`, `sample_count`, `reason`, `pre_roll_ms`, `input_generation`），`reason` 为 `silence` / `max_duration` / `input_end` / `turn_change`；`pcm` 长度严格等于 `sample_count * 2` 且与该样本范围对应，不含尾静音；`turn_change` 由换轮边界触发（见 6.2）。
  - `noise_rejected`：瞬态/未确认声音被抑制（`utterance_id=None`），含候选样本范围与 `reason`（`onset_not_confirmed` / `input_end` / `turn_change`）。
  - `finish()` 会把活跃句以 `reason="input_end"` 结束；未确认的末尾语音候选按噪声抑制（`reason="input_end"`）；末尾不完整样本字节按上述规则丢弃计数。连续多句按样本范围单调不重叠输出。
  - `begin_new_turn()` 换轮边界：若有活跃旧句，立即在最后语音帧以 `reason="turn_change"` 结束并返回 `speech_end`（已提交 chunk 与语句一一对应，暂存尾静音丢弃）；若只有未确认候选，丢弃并发 `noise_rejected`/`turn_change`；清空旧前滚历史与未成帧旧字节，下一轮不会混入上轮候选/前滚。
- **明确非目标**：能量阈值 VAD 不是降噪、回声消除、神经网络 VAD 或真实语音识别；不支持非单声道/非 PCM16LE/其他采样率；不打开麦克风或音频设备；不声称对真实混响/背景音/远场识别准确。

### 6.2 流式 ASR 接口与确定性脚本模拟器

- **可替换传输接口** `StreamingAsrTransport`（`streaming_asr.py`）：`open(request: AsrRequest, emit)` 注册一个识别代次与事件回调；`send_audio(recognition_generation, pcm)` 按序发送 PCM 分块；`end_audio(recognition_generation)` 标记输入结束；`poll()` 可选非阻塞轮询；`cancel(generation, reason)` 释放/中止且须可重复安全；`close()` 释放全部资源。`AsrRequest` 带 `recognition_generation`, `turn_id`, `utterance_id`, `start_sample/end_sample`, `start_ms/end_ms`, `pcm_format`。边输入边送时在 `speech_start` 即以未知终点打开：`end_sample=None`、`end_ms=None`；结束送音后结果/回执带上已知终点。
- **事件** `AsrTransportEvent`：`type` 为 `partial` / `final` / `error`，带 `recognition_generation`、`text`（partial/final）、`code`（error）与可选 `sequence`。`ScriptedAsrTransport(scripts, auto_emit=False)` 是确定性离线模拟器：按 `open()` 顺序消费 `AsrScript(partials, final, error_code, partial_at_bytes=())`，**文本完全来自脚本，不做音频推断**。默认（`partial_at_bytes=()`）保持整句行为：`auto_emit=True` 在 `end_audio()` 同步发出全部 partial→error→final；否则排队由 `deliver_next()/deliver_all()` 投递。若 `partial_at_bytes` 与 `partials` 等长给出累计已发 PCM 字节阈值，则在 `send_audio()` 收到足够字节时即可同步/排队发出对应 partial（早于 `end_audio`；`auto_emit=False` 时仍在计划队列中由调用方递送）；`error_code`/`final` 始终只在 `end_audio()` 发出，且 `end_audio()` 只允许一次。`emit_partial/emit_final/emit_error/emit_event` 可注入精确的重复/乱序/迟到/提前回调；`send_log`、`audio_chunks/audio_bytes`、`end_audio_counts`、`ended_generations`、`cancelled_calls` 等供离线断言。模拟器测试替身保留合成音频与迟到 emitter 直到 `close()`；不写日志/磁盘。
- **`AsrSession(transport, pcm_format, config=AsrConfig(), on_result=...)`**：同时保留两种提交方式——`submit_utterance(VadUtterance)` 整句接口（已知范围，按 `audio_chunk_ms` 分块后一次性发送并结束）与流式接口 `open_utterance(turn_id=..., utterance_id=..., start_sample=...) -> generation`、`send_audio_chunk(generation, pcm) -> bool`、`end_utterance_audio(generation, end_sample=...) -> bool`（起说即 open，按序增量送 PCM，`end_audio` 恰好一次）。`open_utterance` 在可用槽位立即 `open`；无槽位按现有 FIFO 有界队列缓存音频，空出槽位后按序补发（尚未说完继续实时流，已说完则补发后只 `end_audio` 一次），队列满立即生成 `failed/overload` 终态（未知终点为 `None`，不触达 transport）。`AsrConfig`：`audio_chunk_ms`（默认 `40`，整句提交分块；须使采样率对应整帧）、`final_timeout_ms`（默认 `5000`，`None` 关闭）、`max_active_recognitions`（默认 `2`）、`max_pending_utterances`（默认 `8`）。`send_audio_chunk` 要求整 PCM16LE 样本且字节累计与 `end_utterance_audio(end_sample=...)` 的样本范围严格匹配。
- **等待超时**：`final_timeout_ms` **从 `end_audio` 发出起算**（整句提交在送完分块并 `end_audio` 后；流式提交在 `end_utterance_audio` 真正送出 `end_audio` 后），由 `advance(ms)` 驱动确定性时钟。说话过程中 `advance` 再久也不会计时/误超时；在途等待队列中的识别不计时；partial 不重置/延长计时。超时以 `failed/asr_timeout` 清理（终点若已知则保留）并调用 `transport.cancel`；`None` 关闭超时。
- **结果 `AsrResult`**（回调 `on_result`、`session.results` 内存列表、`poll_results()`/`advance(ms)` 返回未取结果）：含 `recognition_generation`（会话内单调递增、永不复用，独立于业务 ID）、`turn_id`（业务轮次 ID，可复用）、`utterance_id`（VAD 句 ID）、`state`, `terminal`, `is_final`, `text`, `revision`, `start_sample/end_sample`, `start_ms/end_ms`, `reason`, `error_code`。流式 partial 在句末前发出时 `end_sample/end_ms` 为 `None`（合理表示尚未知终点）；`end_audio` 后的事件/终态携带已知终点。
  - `state="partial"`：临时文本，`terminal=False, is_final=False`；**绝不**当作最终提交；`end_audio` 前收到的 `final` 事件按 `protocol_error` 失败处理，不会提交为最终文本。
  - 终态恰有一种且每个识别代次唯一：`completed`（`is_final=True`，`text=final`，必须已完成 `end_audio` 且终点已知）、`failed`（`error_code` 如 `asr_timeout` / `service_error` / `overload` / `protocol_error` / `transport_error`）、`cancelled`、`superseded`；失败/取消/替换终态的 `text=None`，不会把此前 partial 提升为最终文本。终态后重复/迟到事件全部丢弃并计数 `dropped_events`。
- **句代次精准隔离**：`AsrTransportEvent.recognition_generation` 只接受严格 `int`（排除 `bool`、`float`、字符串、`None`、列表/字典等不可哈希值）；非法/未知/旧代次事件被丢弃并计入 `dropped_events`，既不命中有效整型代次也不抛异常。相同业务 `turn_id`/`utterance_id` 复用安全，隔离靠内部 `recognition_generation`；带 `sequence` 的事件必须严格递增（重复或乱序低序号丢弃），无 `sequence` 时重复 partial 文本与终态后事件安全；未知事件类型/非法 sequence/非法文本转 `protocol_error`，只终止对应代次。
- **中途取消/出错/关闭/换轮规则**：
  - 中途 `cancel(generation)`/`cancel_all()`/`supersede_all()`：立即生成唯一终态（`cancelled`/`superseded`，取消时终点未定则为 `None`，已结束送音则带已知终点），向已启动 transport 发 `cancel`，丢弃该句后续音频；VAD 之后到达的 `speech_end` 不会重新提交、不会再次 `end_audio`、也不会归给新 turn。
  - 中途服务 error / 协议错误 / `send_audio` 或 `end_audio` 异常：该识别终态 `failed`（`end_sample=None` 若尚未结束），清理 transport；后续音频/句末仅丢弃，不重提；同会话新句用新代次恢复正常。`transport.poll` 异常使当前活动识别 `transport_error` 并清理。
  - `close()`：以 `cancelled/session_closed` 终止所有活动/排队识别并关闭 transport/输入，之后拒绝新提交、丢弃迟到事件；幂等。
  - `begin_turn(new_turn_id)`（`VoiceInputPipeline`）：先由 `StreamingVoiceInput.begin_new_turn()` 结束/清理旧轮——活跃旧句立即在最后语音帧以 `reason="turn_change"` 结束、已打开的旧 ASR 识别按其**原 `turn_id`** 结束 `end_audio` 一次并保留结果归属；未确认候选丢弃（`noise_rejected/turn_change`）；旧前滚历史与未成帧旧字节清空。`begin_turn` 返回本次产生的 VAD 事件（已接线 ASR）；之后的新句使用新 `turn_id`，绝不混入上轮候选/前滚，老句在结束时不会再提交或改归新 turn。
- **`VoiceInputPipeline(pcm_format, ..., vad_config, asr_transport, asr_config, turn_id, input_generation, on_vad_event, on_asr_result)`**：组合 `StreamingVoiceInput` 与 `AsrSession`，真正边输入边送——`feed(pcm)` 仍只返回 VAD 事件（保留整句事件接口），内部按 `feed_updates` 顺序处理：`speech_start` 立即 `open_utterance`（未知终点），随后的 `SpeechAudioChunk` 按序 `send_audio_chunk`（含前滚、确认帧、有效后续语音；暂存尾静音不提前发送），说完前可经回调/`poll_asr()` 收到脚本 partial；`speech_end` 只调用一次 `end_utterance_audio`（不再调用 `submit_utterance`，不二次提交）；`finish_input()` 用 `finish_updates` 收尾 VAD（幂等，活跃句 `input_end` 前先提交末尾有效 partial frame 音频）；`poll_asr()` / `advance(ms)` 返回未取 ASR 结果；`cancel/cancel_all/replace_with/close` 委托会话并清除/丢弃旧流映射，旧句不串音不重提。**不自动**把 ASR 文本送进对话、不判断是否回复、不选择角色/策略、不记录私有内容（不写日志/磁盘；结果仅内存）。`results` 历史列表用于调用方/测试读取，生产需按回调消费或截断；等待队列 PCM 与引擎缓冲有界。

### 6.3 显式打断联动（`BargeInController`，默认关闭）

```python
from barge_in import BargeInController
controller = BargeInController(engine)  # enabled=False 默认关闭；不自行启用
binding = controller.arm(input_generation=pipeline.input_generation,
                         playback_id=playback_handle.playback_id)
controller.set_enabled(True)  # 外部显式启用
for event in pipeline.feed(chunk):
    outcome = controller.on_vad_event(binding, event)
```

- **显式启用、默认关闭**：`BargeInController(playback_engine, enabled=False, reason="barge_in")` 默认不打断；`set_enabled(True)` 或构造函数 `enabled=True` 显式启用。禁用期间若收到与绑定匹配的确认 `speech_start`，会消费一次该绑定并返回 `ignored/disabled`，之后即使启用也不能用同一迟到事件误打断。
- **精确绑定输入与播放代次**：外部调用 `arm(input_generation=..., playback_id=...)` 返回带唯一 `binding_generation` 的 `BargeInBinding`；只匹配当前绑定、`event.input_generation` 相等且事件为 `speech_start` 的**起说确认**事件。`playback_id` 与 `input_generation` 是唯一匹配依据，**从不按 `turn_id` 打断**；重新 `arm`/`disarm` 使旧绑定失效，外部应为新的输入流提供新的 `input_generation`/binding。`noise_rejected`、`speech_end`、静音、错误输入代次、旧绑定、已消费绑定、已替换播放（`engine.interrupt(playback_id=old)` 无操作）均不会误伤当前播放。
- **一次打断与结果**：确认后最多向 V02 引擎调用一次 `engine.interrupt(reason, playback_id=binding.playback_id)`；返回 `BargeInResult(action, reason, ..., interrupt_returned)`：`interrupted` / `noop/playback_not_active` / `ignored`（`disabled`, `stale_binding`, `input_generation_mismatch`, `not_confirmed_speech_start`, `already_triggered`, `closed`）。成功时由 V02 引擎完成：清空播放输出缓冲、停止模拟/适配器传输、唯一 `interrupted` 轮/段终态回执、口型 `reset` cue 与 `current_mouth=0.0`。可 `disarm()`、`close()`；`close` 后忽略事件并拒绝重新绑定/启用。
- **职责边界**：控制器不判断角色/对话/情绪/策略，不自行启用或选择目标；是否打断、何时绑定、把哪个输入流/播放代次配对由调用方（A/外部）显式决定。不做回声消除/半双工/真实声卡延迟建模；真实语音打断未验证。

### 6.4 V03 边界与未验项

- **V03 自身未接入真实 ASR**：V03 只实现传输接口、会话管理与脚本模拟器；没有音频推断、置信度、语种/标点恢复或真实网络/流式延迟验证；`partial/final/error/timeout` 与 `partial_at_bytes` 触发时刻由脚本/确定性字节计数/时钟给出，不代表真实 ASR 解码进度。V05 后续另增默认关闭的北京 DashScope 流式 ASR 适配器与验证探针（见第 10 节），仍不自动进入对话。A 负责 E/M/P/B、对话策略以及是否/如何使用识别文本。
- **音频处理边界**：能量 RMS 阈值、帧/起说确认/停顿/前滚/最长句规则均为确定性离线近似；不是降噪、AEC、神经网络 VAD 或真实语音检测；只支持单声道 PCM16LE 8/16/24/48 kHz；`max_utterance_ms` 从当前句首语音帧计起（不含前滚），因此单句总跨度上界可再加前滚；未确认候选在流结束或换轮按噪声抑制；尾静音暂存期间不送 ASR，若结束则丢弃；真实麦克风采集、时钟漂移、丢包、背景噪声阈值调参未验证。
- **边输入边送与终点**：流式识别在 `speech_start` 打开且 `AsrRequest.end_sample=None`，partial 在句末前 `end_sample/end_ms=None`；仅当 `end_audio` 发出后才有已知终点与最终文本；该“流式”是本地 VAD 帧/chunk 级音频增量提交（并非真实网络服务确认/重连/流式响应），真实服务端是否支持未知终点的 open 语义未验证。`final_timeout_ms` 只从 `end_audio` 起算，说话期间不计时；在途队列不计时。
- **调度/单线程/超时**：`AsrSession.advance(ms)` 与 `VoiceInputPipeline.advance(ms)` 使用调用方驱动的确定性毫秒时钟；不 `advance` 不会触发 `asr_timeout`；超时为终态等待总时长，partial 不延长。不做自动重试/重连/Provider 回退；真实网络背压、ASR 服务端并发限制未建模。等待队列满时明确返回 `failed/overload` 结果而非背压；`begin_turn` 会在换轮边界立即以 `turn_change` 结束旧句，调用方如需保留完整旧句应在换轮前让它自然说完。
- **资源/隐私边界**：管理器不写日志/磁盘，不读取环境变量/凭据；结果列表、测试用 `ScriptedAsrTransport` 的合成音频、计划/迟到事件仅在内存中保留（模拟器测试替身保留到 `close()`），生产接入需按回调消费并自行截断历史。V03 不做持久化/归档/录音/设备播放。

## 7. 回执与口型时间轴

### 回执

- `SegmentReceipt`（`engine.segment_receipts` / `on_segment_receipt`）：
  - 标识：`playback_id`, `turn_id`, `seq`, `segment_id`。
  - 状态：`buffered` → `playing` → `received`（非终态，传输已收齐但输出未播完）；终态为 `completed` / `interrupted` / `cancelled` / `failed`。
  - 接收量：`received_bytes`, `received_frames`, `received_complete`, `received_ms`。
  - 播放量/位置：`consumed_bytes`, `consumed_frames`, `position_ms`（段内实际消费位置，ms），`playback_complete`（仅终态 `completed` 为真）。
  - `terminal`, `reason`。
  - 每段至多一条 `terminal=True` 回执；未开始/未收完的段在打断/取消/失败时也会补发对应终态回执（携带实际已收/已播量）。
- `TurnReceipt`（`engine.turn_receipts` / `on_turn_receipt`）：仅在终态输出一次，包含 `playback_id`, `turn_id`, `state`, `terminal=True`, 各段终态 `segment_states`, 总 `received_bytes`/`consumed_bytes`/`consumed_frames`, `position_ms`（已消费音频总时长位置）, `reason`, 失败时 `error_code`/`error_message`。增量轮次未封口时即使已追加段全部终态 `completed`，也不产生 `TurnReceipt`；封口且全部段完成后才产生唯一轮次终态。
- **接收 ≠ 播放完成**：`end` 到达后段回执先进入 `state="received"`、`received_complete=True`、`terminal=False`、`playback_complete=False`；即使输出此前已消费完，也会先发 `received` 再发 `completed`。只有输出真实消费完该段全部字节且已收到 `end` 才产生 `completed` 终态。
- 失败原因示例：`empty_segment`（无音频即 end）、`empty_stream`（增量空流封口）、`odd_pcm_byte_count`（PCM16 半帧）、`chunk_after_end`、`duplicate_end`、`invalid seq`/`protocol_error`、`buffer_limit_exceeded`、`transport_error`（附服务端错误码）、`transport_start_failed`、`transport_append_failed`、`transport_end_input_failed`、`transport_poll_failed`、`audio_output_error`、`input_idle_timeout`、`first_audio_timeout`、`stall_timeout`。

### 口型时间轴

`engine.lipsync_timeline` / `on_lipsync` 输出 `LipSyncCue`，由**实际消费的 PCM 块**驱动，而非接收进度：

- `start_ms`/`end_ms`：确定性播放时钟的整数毫秒；`audio`/`underrun` 通常覆盖 `[start_ms, end_ms)`，`reset` 是 `start_ms == end_ms` 的时刻点；增量轮次某段在未封口状态下播完并进入等待输入时，会额外在 tick 末发出 `start_ms == end_ms` 的 `underrun` 归零点（随即 `current_mouth=0`），后续等待 tick 的正常 `underrun` 区间继续输出 0。
- `kind`：
  - `audio`：消费了一块 PCM（全零 PCM 的 `openness` 为 0），携带 `seq`；
  - `underrun`：轮次仍活动但该 tick 无可消费音频（网络/段间空隙/等待后续增量段），`openness=0`；
  - `reset`：终态停止/打断/取消/失败/超时时的归零提示，`openness=0`、`rms=0`、`reason` 为停止原因。
- `rms`：该块 PCM16LE 样本的满量程归一化 RMS，范围 `[0, 1]`（1.0 对应 32768 LSB RMS）；`openness = clamp(rms * openness_gain, 0, 1)`，`openness_gain` 默认 `1.0`。
- `engine.current_mouth` 始终等于最近一条 cue 的 `openness`；轮次结束/空闲/关闭后为 `0.0`。
- 这是**能量近似**，不是音素/viseme 真值，也不代表文本语义；块长默认 10ms，静音/音量变化会直接体现为开合变化。
- V08 新增显式可选的 `LipSyncProcessor`（见第 13 节）不改动上述默认 `LipSyncCue`/`engine.lipsync_timeline` 契约：启用时通过 `PlaybackEngine(..., lip_sync_processor=...)` 读取同一消费进度与原始 PCM 做平滑/门限/快起慢落，并单独输出版本化精细化时间轴；默认 `lip_sync_processor=None` 时 V01–V07 行为保持原样。

## 8. 真实 DashScope 适配器（默认关闭）

```python
from dashscope_realtime import DashScopeRealtimeTransport
from voice_engine import DeterministicSilentSink, PcmFormat, PlaybackEngine

adapter = DashScopeRealtimeTransport(enabled=True)  # 必须显式启用
engine = PlaybackEngine(adapter, DeterministicSilentSink(PcmFormat()))

# 凭据仅在本次调用注入（由调用方从安全位置取得；适配器/引擎不读环境变量或配置）
handle = engine.start_turn(
    "turn-1",
    segments,
    transport_credential=caller_supplied_api_key,
)
# 实时循环中周期调用 engine.advance(10)：内部先 adapter.poll() 读 WebSocket 再消费输出
# 用户打断时 engine.interrupt(playback_id=handle.playback_id)
```

- 默认 `DashScopeRealtimeTransport()`：`enabled=False`，`start()` 抛 `TransportDisabledError`，不创建连接、不调用 factory。传入 `enabled=True` 才启用；可注入 `websocket_factory(url, headers)` 用于离线伪 WebSocket 测试。
- 凭据只在 `start(..., credential=...)` 注入（引擎侧为 `start_turn(..., transport_credential=...)`），用于握手 `Authorization: Bearer <key>`；不读取环境变量、不落盘、不存入适配器/请求/回执，不进入 `repr` 或错误文本。缺少凭据抛 `CredentialRequiredError`；连接失败/发送失败只保留异常类型名，不拼接可能含凭据的异常文本；引擎对 `transport_start_failed` 的错误信息还会按传入凭据字符串做 `[redacted]` 兜底。
- 固定常量：`DASHSCOPE_SERVICE="dashscope-cn-beijing"`、`DASHSCOPE_MODEL="qwen3-tts-flash-realtime"`、`DASHSCOPE_VOICE="Momo"`、`DASHSCOPE_REALTIME_URL="wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=qwen3-tts-flash-realtime"`。`DASHSCOPE_COMPATIBLE_BASE_URL` 仅作说明常量，实时适配器不会使用。
- **V02 增量支持**（`supports_incremental=True`）：`open_turn` 以 `incremental=True, segments=()` 启动同一固定配置的单条 WebSocket 连接；`append_segment` 只把上游原文段加入会话 FIFO 队列，`end_input` 只置封口位，两者不直接并发提交。适配器在任何时机（`session.updated` 前、上一响应进行中、上一响应结束后）收到追加/封口都不丢不重：
  - 只保留一个活动响应，`response.done` 后才从 FIFO 取下一段执行一次 `input_text_buffer.append` + `input_text_buffer.commit`（同轮单连接串行 commit）；`session.updated` 到达时若已有排队段，立即提交第一段；
  - 封口仅置位；`session.finish` 只在“输入已封口且无活动响应、无待提交段”时发送，且最多一次；若最后一段 `response.done` 到达时已满足条件，先发送 `session.finish` 再向引擎发 `end`（避免引擎同步完成后立刻关闭连接导致 finish 丢失）；若封口晚于最后 `response.done`（包括排空缓冲期间），由 `end_input` 立即补发一次；
  - 未封口时即使所有已追加响应完成，也不发送 `session.finish`；之后可继续追加新段并在新响应完成后等待封口；
  - 连接被对端关闭时：仅当 `session.finish` 已发送且全部已追加段 `end` 均已发出（引擎可能仍在排空）才视为非致命；未封口或尚有响应未完成时关闭连接以 `connection_closed` 失败；超时/取消/打断/替换仍由引擎调用 `stop()` 关闭连接，迟到服务端消息不再被轮询/记账；
  - 适配器自身也校验增量控制（活动代次、连续 seq、段 ID、封口后拒绝追加、重复封口幂等），错误时不发送重复文本或重复 `session.finish`。

- **V04 脱敏诊断观察钩子（可选）**：`DashScopeRealtimeTransport(..., observer=callable|None)` 仅向观察者上报握手状态（connected/session_created/session_updated/finish_sent/session_finished/closed）、白名单客户端/服务端事件名顺序、已知字段是否存在与安全枚举、白名单化 abort 码；不上报原始 JSON、ID、文本、Base64 音频、`error.message` 或凭据。观察者异常被内部吞掉，不影响合成、错误处理或资源清理；V04 探针用该钩子生成可诊断真实协议差异的脱敏报告。

### 协议依据与消息流

官方文档（本次开发会话核对）：

- WebSocket 接入与交互流程：<https://help.aliyun.com/zh/model-studio/interactive-process-of-qwen-tts-realtime-synthesis>
- 客户端事件：<https://help.aliyun.com/zh/model-studio/qwen-tts-realtime-client-events>
- 服务端事件：<https://help.aliyun.com/zh/model-studio/qwen-tts-realtime-server-events>
- Qwen-TTS 音色列表（确认实时模型支持 `Momo`）：<https://help.aliyun.com/zh/model-studio/qwen-tts-voice-list>
- 实时语音合成用户指南（模型列表、取消任务说明）：<https://help.aliyun.com/zh/model-studio/realtime-tts-user-guide>

适配器实现的协议路径（离线回归由伪 WebSocket 覆盖；V04 真实 `--live` 单次独立实测脱敏摘要见第 9 节）：

1. 以固定 URL 和 `Authorization: Bearer <call-time key>`（附 `User-Agent`）完成 WebSocket 握手；不发送 `compatible-mode` 请求。
2. 读取服务端 `session.created`：校验 `session.model == qwen3-tts-flash-realtime`（不拒绝默认 `voice=Cherry`，因为这是 `session.update` 之前的服务端默认值）。
3. 发送 `session.update`：`voice="Momo"`、`mode="commit"`、`response_format="pcm"`、`sample_rate=24000`（默认引擎格式，也接受 8000/16000/48000），`event_id` 在单连接内唯一。
4. 读取 `session.updated`：严格校验 `model`/`voice`/`mode`/`response_format`/`sample_rate` 均与固定配置和请求一致；不一致立即以 `model_mismatch`/`voice_mismatch`/`mode_mismatch`/`format_mismatch`/`sample_rate_mismatch` 失败，不静默切换、不发送文本。
5. 统一 FIFO 逐段发送 `input_text_buffer.append`（上游原文）+ `input_text_buffer.commit`，每个事件带唯一 `event_id`；在 Commit 模式下显式提交。固定分段在 `start` 时全部入队（输入视为已封口）；增量分段由 `append_segment` 动态入队、`end_input` 置封口位。无论追加/封口发生在 `session.updated` 前、响应进行中或上一响应 `response.done` 之后，每段原文只提交一次且顺序不变；同一时刻最多一个活动响应。
6. `response.created` 校验 `response.id` 非空并记录当前 `response_id`（以及可选的 `voice`）；`response.audio.delta`、`response.audio.done` 及 `response.content_part.*` / `response.output_item.*` 结构性事件必须携带非空且与当前 `response_id` 完全一致的 `response_id`，缺失/空/不匹配一律以 `protocol_error` 失败，不把不明归属音频计入当前段。`response.audio.delta` 必须在当前 response 已创建且尚未收到 `response.audio.done` 时处理，Base64 严格解码后交给引擎；`response.audio.done` 只接受一次并标记当前 response 音频结束，此后的 delta 立即失败。`response.done` 必须满足 `response.id` 非空且等于当前 `response_id`、`status="completed"` 且此前已收到该 response 的 `response.audio.done`，才向引擎发出该段 `end`。
7. 上一段 `response.done` 后，若有待发段则发送下一段 `append`/`commit`（先向引擎发上一段 `end`，若引擎同步停止则不再发送后续段）；若无待发段且输入已封口，则发送 `session.finish` 并保证只发一次；若尚未封口则等待后续追加或 `end_input`。
8. 最后一段 `response.done` 且输入已封口时发送 `session.finish`（满足条件时先于 `end` 事件发出），并处理 `session.finished`；回执终态完成后由引擎调用 `stop(playback_id, "completed")` 关闭连接。
9. 服务端 `error` 事件转为传输 `error` 事件：`error.code` 经安全字符白名单规范化（不符合 `[A-Za-z0-9_.:-]{1,64}` 时归一为 `server_error`），**上游 `error.message` 完全丢弃**，不进入回执、诊断、日志或异常文本；适配器本地协议错误也只带固定说明，不回显上游字段值。非法 JSON、缺字段、错误顺序、非法 Base64、未知事件类型、peer 提前断开等均转为失败。
10. 中断/取消/替换/失败通过 `stop()` 立即关闭 WebSocket（code 1000，reason 为对应原因），停止继续读取和发送后续段。Qwen3-TTS Realtime 客户端事件文档没有 `response.cancel` 事件；`finish-task` 的 `directive=cancel` 属于 Qwen-Audio-TTS/CosyVoice 路径，因此这里用关闭连接中止合成。由于每段 `append` 后立即 `commit`，不存在未提交文本缓冲，适配器不发送 `input_text_buffer.clear`。

`ws_client.py` 提供标准库最小 RFC 6455 客户端：TLS 校验、握手、掩码客户端帧、文本/分片/控制帧解析，不启用压缩扩展。`recv_text` 把同一批解码出的帧保存在待处理队列中，返回首条文本后继续保留后续文本/ping/close，不丢同一批的后续帧；分片文本可跨多次 `recv_text` 并在中间穿插 ping 控制帧；非阻塞 socket 读取会先检查 SSL `pending()` 已解密缓冲，并把部分 TLS 记录导致的 `SSLWantReadError`/`BlockingIOError` 视为暂时无数据，`timeout=0` 轮询不会阻塞、不会误关连接；发送失败会关闭底层 socket 并标记 closed。帧编解码与假 socket `recv_text`/发送失败/分片/ping/close/TLS pending 行为有离线单测；自动测试不建立真实连接。V04 在 2026-12-16 macOS arm64 的单次独立 `--live` 实测中已走通当前 stdlib WSS/TLS 握手与收发（见第 9 节），但仅一次样本，不代表其他网络环境、重复性或稳定性。V05 复用同一 `StdlibWebSocket`/严格 TLS；失败握手仅通过 `WebSocketHandshakeError.http_status` 传递合法结构化状态码（100..599 整数，否则 None），连接/TLS 异常通过 `WebSocketConnectionError.kind` 分类，默认错误消息不含响应原因/body/headers/URL/原始异常文本；V05 2026-12-16 北京实连在握手阶段被 HTTP 401 InvalidApiKey 阻断，样本未上传。

## 9. V04 静默 TTS 探针（离线默认 / 显式 `--live`）

`tts_probe.py` 复用现有 `DashScopeRealtimeTransport` 与 V02 增量 `PlaybackEngine`，不另起播放或合成实现；不打开音频设备、不录音、不播放声音。固定只发送两条文本：`你好，今天阳光很好。` 与 `我们出发吧。`；固定模型 `qwen3-tts-flash-realtime`、音色 `Momo`、北京实时端点、commit 模式、24 kHz 单声道 PCM16LE。CLI 不接受 key/文本/模型/音色参数；`--output-dir` 必须显式指定，工具只写该目录下的固定文件名 `tts_probe.wav` 与 `tts_probe_report.json`。

**输出目录安全（不删除历史、拒绝并发/冲突）**：在读取/注入凭据之后的传输构建与任何联网之前，先以独占创建锁文件 `.tts_probe.lock` 预留目录并检查两个固定输出名；若 `tts_probe.wav` 或 `tts_probe_report.json` 已存在（普通文件、目录、有效或悬空软链）则直接非零退出（失败阶段 `output`、错误码 `output_conflict`），若锁已存在/残留则错误码 `output_busy`，输出路径不可用则 `output_path_invalid`。拒绝时不写报告或 WAV、不改动任何既有文件/软链/锁、不调用 transport builder/网络；历史证据保持不变。最终 WAV/报告使用临时文件 + 不覆盖的原子硬链发布；异常只会清理本次创建且 inode 仍属于本次的文件（临时文件、锁、已发布的本次 WAV/报告），不会删除其他运行或用户文件。同一目录的并发运行被锁拒绝；需要重跑同一目录时请改用新目录，或先人工归档移走旧证据（工具不自动删除/覆盖）。失败运行（无输出冲突时）仍只写脱敏诊断报告且不留 WAV。

### 接口与运行

```bash
# 默认离线；显式 --offline 等效。绝不读取 DASHSCOPE_API_KEY、不调用网络。
# 输出目录不得已有同名 WAV/报告/软链或 .tts_probe.lock；重跑请换新目录或先人工归档旧证据。
python3 spikes/voice/tts_probe.py --offline --output-dir /path/to/explicit-output
python3 spikes/voice/tts_probe.py --offline --scenario timeout --timeout-seconds 0.1 --output-dir /path/to/explicit-output

# 仅显式 --live 才由 CLI 读取环境变量 DASHSCOPE_API_KEY，并注入 engine.open_turn(..., transport_credential=...)
# 真实 --live 已于 2026-12-16 macOS arm64 独立实测一次（单次样本，脱敏摘要见本节末尾）；自动测试仍不联网。
# 运行前环境需已安全设置 DASHSCOPE_API_KEY（不要作为命令行参数/写入文件/日志/报告）。
python3 spikes/voice/tts_probe.py --live --output-dir <显式输出目录> --timeout-seconds 45
```

- CLI 参数：`--output-dir`（必填显式目录）；`--offline` / `--live` 互斥（默认离线）；`--scenario` 仅离线（`normal`、`timeout`、`error`、`silent`、`empty`、`odd_pcm`、`one_segment`、`missing_credential`）；`--timeout-seconds`（真实墙钟总时限，默认 45）；`--connect-timeout-seconds`（live 连接超时，且受总时限剩余时间截断，默认 10）。参数解析错误不回声任意参数值，避免误传的 key 进入 stderr。
- Python API：`run_offline_probe(output_dir, *, scenario="normal", timeout_seconds=45.0, ...)`；`run_live_probe(output_dir, *, credential=None, timeout_seconds=45.0, connect_timeout_seconds=10.0, ...)`（不自行读环境）；`run_probe(...)` 支持注入 transport builder/clock/sleep；`validate_probe_evidence(...)` 可单独校验回执/音频/口型/协议/清理证据。`RecordingSilentSink` 继承 `DeterministicSilentSink` 记录实际消费块；`ObservingTransport` 仅委托现有传输并记录脱敏事件。
- 流程保证：单次会话；先等待 `session.updated` 握手（`advance(0)` 轮询，不推进虚拟播放时钟），再追加第一段；第一段至少收到一个非空偶数字节 PCM16 音频事件（记为 first valid PCM）后才追加第二段；随后立即显式调用一次 `end_input(handle)` 封口；不自动重试。真实墙钟总时限由单调时钟 `time.monotonic()` 判定，轮询间隔默认 5ms（离线测试可注入更小值）；引擎自身的确定性等待/停滞超时在探针中关闭，由墙钟总时限接管；超时/异常/引擎失败在 `finally` 中 `engine.close()` 关闭传输与 WebSocket（失败报告记录清理字段）。
- 成功条件（任一不满足即失败、非零退出、不写 WAV）：两段均非空且通过有声阈值；收到与消费字节完全一致且按段顺序 `0 → 1` 消费；两段都有唯一 `completed` 终态回执且轮次唯一 `completed`；`session.updated` 后追加第一段、首音后才追加第二段、`end_input` 恰好一次；协议出现单会话、两次 append/commit、一次 finish、两次 `response.done`；口型时间轴含两段 audio cue、末尾 `reset` 且 open/rms 归零、`current_mouth == 0.0`；引擎/传输/WebSocket 清理完成且无丢弃/回调/停止错误。静音、空音频、奇数 PCM、仅一段、错误/超时回执一律拒绝。
- 脱敏报告：只保留固定配置与阈值、墙钟/虚拟时钟时序、质量指标、回执摘要（不含 playback/turn/segment 内部 ID 与 error_message）、口型时间轴（失败时只留摘要）、白名单协议事件名顺序与字段存在/安全枚举/握手状态、失败阶段与白名单/归类错误码；不回显测试文本、API key、上游 `error.message`、上游 ID、原始协议包或任意异常消息（异常仅保留安全类型名）。失败退出码 1（CLI 参数错误 2），成功退出码 0；成功报告 `wav_written=true`，失败 `wav_written=false` 且无 WAV 文件。输出冲突/锁占用属于预检拒绝：返回 `success=false`、`report_written=false`、不写报告或 WAV 文件；CLI 摘要显示 `report=none` 并非零退出。报告仅用于离线/实测诊断，不宣称主观听感质量。

### 指标含义（墙钟 vs 虚拟播放时钟）

- **墙钟（`timing.wall_clock`，`time.monotonic`，单位 ms）**：`connection_establishment_ms` 为 `transport.start` 内部 WebSocket 连接+适配器建立耗时；`open_turn_total_ms` 为 `engine.open_turn` 总耗时；`startup_to_first_valid_pcm_ms` 从探针开始到首个非空偶数字节 PCM16 音频事件（经现有适配器转发）的墙钟时间；`first_segment_submit_to_first_valid_pcm_ms` 从 `session.updated` 后调用第一段 `append_segment` 到首个有效 PCM 的墙钟时间（包含 commit、网络返回与轮询粒度）；`handshake_ready_to_first_valid_pcm_ms` 从观察到 `session.updated` 到首个有效 PCM；`second_append_after_first_valid_pcm_ms` 验证第二段追加晚于首音；`wall_total_ms` 为探针总墙钟耗时；`network_receive.per_segment[]` 给出每段首/末有效 PCM 时刻、接收跨度、事件数、字节数与到达间隔（`inter_arrival`），并给出跨段首音间隔/音频间隙与全局到达间隔。墙钟时间为相对探针开始的单调时间戳，且量化到轮询周期，表示“观察到的到达时间”，不等同于实际网络发送/播放时间。
- **虚拟播放时钟（`timing.virtual_playback` / 回执 `position_ms` / 口型 `start_ms`/`end_ms`）**：`DeterministicSilentSink` 由 `engine.advance(10)` 推进的确定性虚拟毫秒，与墙钟/网络时间分离； `total_consumed_ms` 为实际消费 PCM 时长（两段合成离线为 220ms），`engine_now_ms`、口型时间轴、WAV 帧数都按该虚拟/采样时钟计算。探针循环可能比真实时间更快或更慢；无声卡输出，不能用虚拟播放时长推断真实播放/网络耗时。
- **音频质量（`audio`）**：每段与合并给出 `frames`、`bytes`、`duration_ms`、`rms_lsb`/`rms_normalized`（满幅 32768 归一）、`peak_lsb`/`peak_normalized`、`silence_ratio`（`|sample| <= 32` LSB，约 -60.2 dBFS 的帧/样本占比）、`non_silent_ratio`、`clipping_ratio`（`|sample| >= 32760` LSB 占比）与 `has_sound`（Rms 归一化 ≥ 0.002、非静音比例 ≥ 0.02 且峰值 > 0）。`clipping_ratio > 0.5` 拒绝为过度削波；`clipping_ratio > 0.01` 与高静音比例仅产生 warning。指标只做基本声学/完整性验收，不代表自然度、清晰度或听感质量。

### 离线自动验证、独立真实实测与边界

- 离线场景由确定性伪 WebSocket 驱动现有适配器，不建立真实网络：`normal` 成功并导出 WAV/报告；`timeout` 触发真实墙钟 `wall_timeout` 并清理；`error` 注入上游错误并验证报告/CLI 不泄漏错误消息/ID/错误码；`silent` 协议完成但音频静音被 validation 拒绝；`empty`/`odd_pcm` 被引擎以 `empty_segment`/`odd_pcm_byte_count` 拒绝；`one_segment` 仅一段后断连失败且 validation 仍报缺段；`missing_credential` 在构建传输前失败（不调用工厂、不联网）。输出目录已有同名 WAV/报告/软链或存在锁时在任何 builder/联网前拒绝且历史不变；同一目录并发运行仅一个持锁，其他 `output_busy` 拒绝。
- **独立真实 `--live` 实测（独立执行，不属于自动回归；2026-12-16，macOS arm64，单次样本）**：北京 DashScope `qwen3-tts-flash-realtime` / `Momo`；WSS 鉴权成功，`session.updated` 参数吻合；单连接逐段 commit 两次，收到 11 个 PCM delta、2 次 `response.done`、1 次 `session.finished`，正常关闭、零重试。连接含初始化 221.123ms；启动到首有效 PCM 495.469ms；第一段提交到首有效 PCM 203.627ms。导出 24 kHz mono PCM16 WAV 共 76800 帧 / 3.20 秒（两段 2.08 秒与 1.12 秒），两段削波比例均 0；收发与消费匹配、唯一完成回执、口型 320 个 audio cue 并在末尾 reset 归零。
- **边界与未验项**：上述为单次网络接收指标样本，不能视作稳定性能或重复性证明；虚拟时钟不是声卡，未自动播音，无主观听感结论。未覆盖其他网络/代理环境、限流/错误码/鉴权失败/中断取消、并发提交、长期稳定性及真实听感；自动测试仍只使用离线伪 WebSocket 与 mock 连接失败，未把真实服务成功/失败路径纳入自动回归，也未记录任何路径、标识或密钥。

## 10. V05 真实流式 ASR 适配器与验证探针（默认离线 / 显式 `--live`）

`dashscope_asr.py` 复用 `StdlibWebSocket` 与 V03 `StreamingAsrTransport`/`AsrSession`；`asr_probe.py` 打通 V04 Momo WAV → 24k→16k 低通转换 → 按真实节奏分块经 V03 流式 `open/send/poll/end` 送入 ASR → 北京 DashScope 转写 → 已知合成文本对照。默认 `enabled=False`；不自动进入对话、不改写/生成文本、不自动重试/重连/切服务/模型/域名。

### 接口与命令

```bash
# 默认离线（不读 DASHSCOPE_API_KEY、不联网）；输出目录不得已有 asr_probe_report.json 或 .asr_probe.lock
python3 spikes/voice/asr_probe.py --offline --output-dir <显式输出目录>
python3 spikes/voice/asr_probe.py --offline --input-wav <24k单声道PCM16LE合成WAV> --output-dir <显式输出目录>
python3 spikes/voice/asr_probe.py --offline --scenario timeout --timeout-seconds 0.1 --output-dir <显式输出目录>

# 仅显式 --live 才由 CLI 读取环境变量 DASHSCOPE_API_KEY；必须 --input-wav 且固定只接受两份已知 V04 合成样本 SHA256。
# 2026-12-16 北京同端点实连在握手阶段被 HTTP 401 InvalidApiKey 阻断，样本零音频上传；真实 CER/延迟未验。
# 自动测试不联网仍不执行 --live；不要将 key 写入命令行/文件/日志/报告。
# python3 spikes/voice/asr_probe.py --live --input-wav <已知V04合成样本.wav> --output-dir <显式输出目录> --timeout-seconds 45
```

- CLI 参数：`--output-dir`（必填显式目录）；`--input-wav`（离线可选，缺省用内置确定性 24 kHz 合成 WAV；`--live` 必填）；`--offline`/`--live` 互斥（默认离线）；`--scenario` 仅离线（`normal`、`text_mismatch`、`partial_only`、`empty_final`、`no_finish`、`timeout`、`error`、`disconnect`、`late_events`、`precommit_partial`）；`--timeout-seconds`（真实墙钟总时限，默认 30）；`--connect-timeout-seconds`（live 连接超时，受总时限剩余截断，默认 10）。不接受 key/模型/音色/文本/白名单参数，参数错误不回声值。
- Python API：`run_offline_probe(output_dir, *, input_wav=None, scenario="normal", timeout_seconds=30.0, ...)`；`run_live_probe(output_dir, *, input_wav=None, credential=None, timeout_seconds=45.0, connect_timeout_seconds=10.0, ...)`（不自行读环境）；`run_probe(...)`；`load_input_wav(input_wav, *, mode, max_bytes=...)`（**无 `allowed_hashes`/自定义白名单参数**；live 在线入口使用固定字面量哈希，修改公开常量或测试自定义白名单无法绕过）；`decode_wav_24k_bytes`、`resample_24k_to_16k`、`normalize_text`、`char_edit_distance`、`compare_transcript`、`build_report_text_comparison`；`DashScopeAsrRealtimeTransport(enabled=False, websocket_factory=None, observer=None, max_buffered_audio_bytes=...)`（同一时间仅一个活动识别；报告 `config` 固定记录 `single_active_recognition=true`、`max_active_recognitions=1`、`max_pending_utterances=0`）。
- V05 适配器默认关闭/固定配置：北京 `wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=qwen3-asr-flash-realtime`，Bearer 仅由 `open(..., credential=...)` 调用时注入（`AsrSession` 的 `open_utterance(..., transport_credential=...)` 只在开始识别时透传一次；`_Recognition.transport_credential` 不在 repr/比较中展示，启动、取消、替换、关闭、终止均清空；不存请求/结果/诊断）；默认严格 TLS 走 `StdlibWebSocket.connect` 默认证书校验；不接受其它采样率/声道/位宽，不自动重采样（由探针转换）。
- **单活动识别约束**：同一 `DashScopeAsrRealtimeTransport` 实例同一时间只支持一个活动识别（单 WebSocket）。与 V03 `AsrSession` 组合时应显式配置 `AsrConfig(max_active_recognitions=1, ...)`（若仍需多句等待，可用有界 `max_pending_utterances` 排队）；若保持默认 `max_active_recognitions=2`，第二条并发识别会在适配器 open 时被拒绝并以 `transport_error` 终态失败。探针固定使用 `max_active_recognitions=1, max_pending_utterances=0`。
- V05 协议状态机：等待 `session.created`（仅校验固定 model 若出现；校准前服务端默认字段不误杀）→ 发送 `session.update`（`input_audio_format="pcm"`、`sample_rate=16000`、`input_audio_transcription={"language":"zh"}`、`turn_detection=null`）→ 等待 `session.updated`（已出现字段必须吻合，缺失可选字段容错，不匹配即失败）→ 才发送排队的 `input_audio_buffer.append`（`audio` Base64 PCM）；`end_audio` 在队列后依次发 `input_audio_buffer.commit` 一次、`session.finish` 一次；处理 `input_audio_buffer.committed`、`conversation.item.created`/`.added`、`conversation.item.input_audio_transcription.text`（每次 `text+stash` 作为完整预览，不跨事件累加）、`.completed`（`transcript` 唯一最终）、`session.finished`。**Manual 模式 commit 前 `.text`**：`session.updated` 后到达的 `.text` 即使本端尚未 commit，也安全地仅作为临时 partial 派发，绝不提前 final；`.completed` 在 commit 前到达仍以 `completed_before_commit` 拒绝，最终回调只在一个唯一 `.completed` 且 `session.finished` 已观察、关闭尝试完成后派发；空白/全空白 `.completed` 不会使探针成功（validation `final_transcript_blank`）；错误事件丢弃 `error.message`/上游 ID，仅保留安全错误码；异常/断开/取消/迟到跨代次/缓冲上限/队列限制/超时清理；observer 仅输出白名单事件名、字段存在布尔/安全枚举、握手/中止/取消/连接失败/清理错误状态，不输出原始包/文本/ID/错误消息/URL/headers。
- **失败握手与首因诊断**：`ws_client.StdlibWebSocket.connect` 失败时只保留合法结构化信息：非 101 响应解析为 100..599 的整数 `WebSocketHandshakeError.http_status`（否则 None），消息固定不含状态描述/响应 body/headers/URL/原始异常文本；TLS 失败与一般连接失败以 `WebSocketConnectionError.kind`（`tls`/`connection`）区分，同样默认隐藏原始异常。ASR 适配器把工厂失败映射为安全 observer 事件 `connection_error`（仅 `code`/`category`/`http_status`，如 401→`http_401`/`authentication_failed`，403→`http_403`/`forbidden`，429→`http_429`/`rate_limited`，其他 HTTP→`http_<status>`/`http_error`，一般握手→`handshake_failed`，TLS→`tls_error`，连接→`connection_error`，超时→`connection_timeout`），适配器异常只含安全 code；探针报告 `failure` 把首因列为 `error_code`/`category`/`http_status`（`stage="connect"`，`exception_type=None`），`protocol.connection_error` 与 `connection` 同步记录；`validation.errors` 对未到阶段不再合成级联假故障，仅保留首因与真实清理错误。`connection` 区分 `attempted`/`established`/`never_connected`/`websocket_cleanup_required`/`websocket_closed`/`cleanup_ok`：从未建连时不要求 WebSocket 关闭（清理成功），建连后关闭失败则通过 `cleanup_error`/`cleanup_websocket_not_closed` 及 `cleanup.cleanup_errors` 明确报告 `cleanup_failed`；CLI 摘要同样显示 `category`/`http_status` 且不输出原始异常。
- 输入白名单与有界读取：live 仅接受固定 SHA256 `38e3d7f9bfa3a3001fa5cfeb379e0cf82da7139cb9b42e37fe5ce8728526c888` 与 `421e037a2f7a2565f40299cdfcb9152a873cc15ad141948d055878e56dc57a10`；每次输入只读一次、硬上限 `4 MiB`（读取至多上限+1 字节），先 SHA256 校验（未知/缺失/过大在构建传输/联网前拒绝），再从同一字节内容用 `wave` 解析 WAV。报告不记录输入路径、SHA256 或输入内容；离线模式的内置/显式合成 WAV 用于离线回归，不要求 live 白名单。
- 音频转换：WAV 必须为 24 kHz 单声道 PCM16LE 未压缩；输入帧数必须是 3 的倍数，输出帧数严格等于 `input_frames * 2 / 3`（时长保持不变），不满足显式拒绝；Hann 窗 sinc 低通（截止 7000 Hz、每侧 16 taps）+ 2/3 多相重采样防混叠，输出仍为 PCM16LE 16 kHz；不做格式静默回退。
- 送音与时限：整句作为一次流式识别（`AsrConfig(audio_chunk_ms=40, final_timeout_ms=None, max_active_recognitions=1, max_pending_utterances=0)`），先等 `session.updated`，再按 40 ms 墙钟节拍分块发送并在送音期间持续 `poll_results`，全部送完后调用一次 `end_utterance_audio(end_sample=total_frames)`；单次 `session.close()` 清理并关闭适配器/WebSocket；真实墙钟总时限（单调时钟）覆盖连接/等握手/送音/等 final，超时/异常必须清理且不自动重试。
- 脱敏结果与时序：报告字段 `schema`/`mode`/`offline_scenario`/`success`+`link_success`/`input`/`config`/`flow`/`timing`/`connection`/`protocol`/`audio_transport`/`results`/`text_match`/`text_comparison`/`validation`/`failure`/`cleanup`/`report_written`。`timing` 区分：连接（`connection_establishment_ms`/`open_call_total_ms`）、首个 partial 若有（`first_partial_server_event_wall_ms` = 适配器 poll 观察服务器 `.text` 的本地单调时间 vs `first_partial_local_dispatch_wall_ms` = `AsrSession` 本地派发回调时间）、末块提交/commit 到 `.completed`/final（`last_chunk_submit_to_completed_server_event_ms`、`last_chunk_submit_to_final_dispatch_ms`、`commit_call_to_final_dispatch_ms`、`session_finished_event_to_final_dispatch_ms`）、送音帧数/字节/chunks、协议事件计数、唯一终态、关闭与总墙钟时间；这些“服务端事件时间”是本地单调时钟在 `adapter.poll` 观察事件的时刻，不是服务器时间戳，与本地派发可能有时差。
- 成功/文本对照与**转写脱敏**：链路成功要求输入格式/转换长度正确、全部 chunks 发送且字节一致、送音期间有 poll、`session.updated` 后 append、commit/finish 各一次、`session.created/updated/completed/finished` 各一次、协议握手与关闭完成、唯一终态 `completed` 且最终转写非空、日志/回调/清理无错。`success`/`link_success` 仅代表链路成功；`text_match`/`text_comparison.exact_match` 单独对照固定参考文本“你好，今天阳光很好。我们出发吧。”：Unicode NFKC + casefold，忽略空白与标点/分隔/控制字符（P*/Z*/C*），字符 Levenshtein 编辑距离与 `CER = distance / len(normalized_reference)`；最终转写非空但不同仍链路成功且 `text_match=false`，空白/无 final/仅 partial/错误/超时/断开/不完整一律 `success=false`。**报告回显限制**：只允许在 `text_comparison.final_transcript`/`normalized_final` 回显长度受限（原文 ≤32 字符、归一化 ≤13 字符，即参考文本归一化长度）且归一化字符全部来自已知合成样本词表、仅含中文标点/空白的转写；包含凭据/标识/ASCII/路径/其他字符或超长的可疑转写统一脱敏为 `[redacted]`（`transcript_redacted=true`、固定 `redaction_reason`，`validation.warnings` 记 `transcript_redacted`），数值 `edit_distance`/`cer` 仍保留以便对照。参考文本只在本地对照，不发送给 ASR 作为提示词。
- 输出安全：复用 `probe_io.py`，V05 独占锁 `.asr_probe.lock` + 保护 `asr_probe_report.json`；已有同名报告（普通文件/目录/有效或悬空软链）或锁占用时在输入读取/传输构建/联网前非零拒绝且历史不变（`output_conflict`/`output_busy`，`report_written=false` 无新文件）；最终报告原子不覆盖硬链发布；异常只清本次创建且 inode 仍属于本次的文件，不删无关文件。失败/超时/错误/输入拒绝在无输出冲突时写脱敏诊断报告且非零退出；不复用旧目录，需换新目录或人工归档。
- 离线场景：`normal` 成功并 CER=0；`text_mismatch` 链路成功但 `text_match=false`/CER>0；`precommit_partial` 在 commit 前下发临时 partial，最终仍只在 `session.finished` 后成功且 partial 不当作 final；`partial_only`、`disconnect`、`late_events`、`error` 失败且无 final/不误报；`empty_final` 空白 final 被 validation 拒绝；`no_finish` 即使已收 `.completed` 但缺 `session.finished` 也只在墙钟超时后失败、绝不提前派发 final；`timeout` 墙钟截止并清理。
- **真实实连状态与未验证**：2026-12-16 北京同端点的两份 V05 实连均在连接期失败，独立 CLI 校验北京同一端点握手证实 HTTP 401 `InvalidApiKey`；探针侧两份样本均**零音频上传**（在握手阶段阻断）。真实北京 WSS/TLS/鉴权成功路径、`session.updated` 实际回显字段与缺失、`input_audio_buffer.committed`/`conversation.item.created` 出现与顺序、真实 `text+stash` 预览节奏、`.completed`/`session.finished` 时序、`session.finish` 实际触发时机、真实转写文本与 CER、真实首 partial/末块到 final 延迟、限流/取消/断连/稳定性及后台策略均未验证；自动测试只以伪 WebSocket/假握手 socket/合成音频/mock 环境与连接覆盖，不联网不接触真实凭据，不将模拟结果当作真实服务结论。

## 11. V06 macOS 原生离线音频输出与无声双向联调

### 边界与后端分层（务必区分）

| 层 | 实现 | 是否打开音频硬件 | 验证状态 |
| --- | --- | --- | --- |
| 默认纯 Python 输出 | `DeterministicSilentSink`（V01/V02 原路径，不改） | 否 | 原离线回归全通过 |
| V06 原生离线渲染 | 本地编译 Swift helper → `AVFoundation`/`AVAudioEngine` **offline manual rendering**（`AVAudioPlayerNode` → `mainMixerNode` → `outputNode`；`renderOffline`） | **否**（不启动硬件 I/O、不调用麦克风/扬声器/声卡；仅离线 manual rendering） | 本机 macOS arm64 / Swift 6.3.3 实际编译并跑通原生专项测试与 demo |
| 真实声卡播音/真实双工/AEC | 本 Spike 未实现、未验证 | — | **未验**：不声称能实际出声、低延迟、真实设备时钟/中断/回声双工 |

显式选择原生后端：`MacOSNativeAudioOutput(PcmFormat(...))` 传给 `PlaybackEngine(..., sink=...)`；默认不改变任何既有调用。helper 缺失、非 macOS、初始化/渲染失败、超时、协议/波形不匹配时抛出 `NativeAudioUnavailableError`/`NativeAudioError`（安全 code，不含 helper stderr/原始异常），**绝不静默回退**到 Python sink；`PlaybackEngine` 将输出错误转为 `failed/audio_output_error` 终态并清理。

### SSD1 构建输出 / 缓存指定方法与重现命令

默认构建目录是 `spikes/voice/.build_v06/`（位于当前工作树内，`.gitignore` 忽略；不在 git 中提交二进制）：

- helper 产物：`spikes/voice/.build_v06/macos_audio_renderer`
- Swift 模块缓存：`spikes/voice/.build_v06/module-cache`
- `swiftc` 临时目录：`spikes/voice/.build_v06/tmp`

```bash
# 默认（最适合当前 SSD1 工作树）：输出/缓存/临时全部落在 spikes/voice/.build_v06/
python3 spikes/voice/build_native_audio.py
python3 spikes/voice/build_native_audio.py --verbose

# 显式指定 SSD1 构建/缓存目录（仍限定在当前工作树内，避免污染 git）
python3 spikes/voice/build_native_audio.py --build-dir spikes/voice/.build_v06
# 若使用了其它 build-dir，把该目录中的 helper 显式传给 demo/构造参数：
# python3 spikes/voice/demo_v06_native_audio.py --native-helper <build目录>/macos_audio_renderer
```

构建脚本仅调用本机 `swiftc`（Swift 6.3.3 arm64）以 `-O -module-cache-path <build>/module-cache -framework AVFoundation -framework Foundation` 编译 `native_audio_renderer.swift`，并设置 `TMPDIR`/`CLANG_MODULE_CACHE_PATH`/`SWIFT_MODULECACHE_PATH` 到 build-dir；不联网、不装第三方包、不改系统、不写工作树外路径。二进制和缓存不提交；在新检出的干净工作树里，未先运行构建脚本时 `demo_v06_native_audio.py` 会明确报 `code=native_unavailable`，`test_native_audio.py` 中原生测试会明确 skip（不会假称通过）。

### 原生桥接、渲染时钟与源帧语义

- `native_audio_renderer.swift` 是常驻 JSON-lines helper：`init` 创建 `AVAudioEngine`、单声道 Float32 格式并 `enableManualRenderingMode(.offline, format:, maximumFrameCount:)`→`prepare()`→`start()`；`render` 把本 tick 的 PCM16LE（源帧在前 + 零填充静音在后）转 Float32 写入 `AVAudioPCMBuffer`，`scheduleBuffer`→`player.play()`→`engine.renderOffline(frames, to:)`，输出实际渲染的 PCM16LE、`status`、`renderedFrames`、`rms`/`peak`/`nonSilentFrames`、`sampleTimeBefore`/`sampleTimeAfter`、`nativeRenderCalls`/`nativeRenderedFramesTotal` 并回显 `requestId`；Swift 端检查 `sampleTimeAfter - sampleTimeBefore == renderedFrames`，不一致返回 `native_sample_time_mismatch`；`shutdown` 停止引擎并退出。
- `native_audio.py` 的 `MacOSNativeAudioOutput` 以 `subprocess` 启动 helper（无 shell、无网络、stderr 丢弃），helper stdin/stdout 设为非阻塞；每次请求用单一单调截止时间同时约束非阻塞写入与读取（处理短写/EAGAIN/断管/helper 退出/超时；关闭清理也有界）。每个 `advance(ms)` 按 `requested_frames = frames_for_ms(ms)` 以最多 `max_render_frames` 分块渲染，且**按块构造源+静音输入，不先分配整个 advance 的静音**；默认单次 `advance` 上限 `max_advance_ms=60000`（超出明确 `native_limit_exceeded`，不分配大缓冲）。逐块校验 `engine=="AVAudioEngine"`、`manualRenderingMode=="offline"`、`status==0`、`renderedFrames==requested`、base64 长度、原生 PCM16 与提交输入的**逐样本最大误差 ≤ `waveform_tolerance_lsb`（默认 2 LSB）**、以及 `sampleTimeBefore == 已渲染累计帧`、`sampleTimeAfter - sampleTimeBefore == 本块帧数`、`sampleTimeAfter == 已渲染累计帧 + 本块帧数`，全部成功后才提交本轮源帧/时钟；任何失败都会 abort/kill/reap helper、关闭管道、标记 failed、抛出明确异常（如 `native_helper_timeout`/`native_sample_time_mismatch`/`native_waveform_mismatch`），不误记源帧，由引擎终态失败并清理队列。`render`/`init`/`shutdown` 均复用同一非阻塞截止逻辑；故障注入覆盖 init 成功后 helper 停止读取、大报文受控超时（测试线程 join 时间兜底）、阻塞关闭清理。
- **原生 sampleTime 与累计帧（无硬件时钟）**：每次渲染都核对 `AVAudioEngine.manualRenderingSampleTime` 前后位置连续且增量等于该块请求帧数（源帧+填充帧）；`native_metrics()` 输出 `native_sample_time_before_last`/`after_last`/`tick_start`/`tick_end`/`continuous`/`mismatch_count`、`rendered_frames_total`、`clock_source`（明确为 `AVAudioEngine.manualRenderingSampleTime` offline manual rendering）与 `hardware_clock_connected=false`。首次渲染从 0 开始，后续调用连续累加，跨暂停、欠载、空转、flush、打断换代都不重置 helper 时钟；若原生报告不连续/增量不符/缺字段则明确 `native_sample_time_mismatch` 失败并清理。**没有接入真实设备硬件时钟**。
- **累计渲染时钟 vs 每代次源帧**：`rendered_frames_total` / `now_ms`（= `rendered_frames_total*1000//sample_rate`）计入所有实际原生渲染帧（含欠载填充与暂停静音），与原生 `manualRenderingSampleTime` 累计值一致；`source_frames_consumed_total`、`source_frames_by_playback_id`、`ConsumedAudio.frames`、段/轮回执的 `consumed_frames` 只计实际消费的源帧。`underrun_silence_frames_total` 与 `paused_silence_frames_total` 分开记录，`silence_fill_frames_total` 为二者之和；仅返回原生渲染输出中的源部分作为 `ConsumedAudio.pcm`（口型 RMS/开合度由该原生渲染 PCM 计算，静音填充不进入源帧/回执）。
- **顺序分块、任意碎片、非整 tick 末块、防漂移**：队列按 FIFO 保留 `(playback_id, seq)`，队首同段连续碎片按字节合并、可跨任意奇数字节/1 字节碎片拼帧；每个 tick 仅取队首段的完整帧（最多 tick 帧数），不足部分用零填充送原生渲染。例：段 250 帧 @24k，10 ms tick=240 帧：tick1 消费 240 源帧（时钟 0→10 ms）；tick2 仅消费剩余 10 源帧，另 230 帧为欠载填充但**不计入源帧**（时钟 10→20 ms，源帧合计 250，回执位置 10.417 ms，`underrun_silence_frames_total=230`，`now_ms=20`）；再 tick 无源帧只推进时钟/欠载填充。交付/测试覆盖 1-byte 碎片、跨 transport 事件的奇数字节碎片、非整 tick 末块、超过 `max_render_frames` 的分块 advance 与静音填充。
- **暂停/恢复（模拟输出中断）**：`pause()` 后每个 `advance` 仍调用原生离线渲染零静音，累计渲染时钟与 `paused_silence_frames_total` 增长，源队列不动、不消费、口型归零；`resume()` 后从原位置继续消费，不丢/不重放源帧。它是软件层模拟输出中断，不代表真实设备路由/中断恢复。`flush()` 丢弃当前队列并累计 `discarded_bytes_total`；`PlaybackEngine.interrupt`/新播放代次换轮会 flush 旧队列，下一轮只渲染新代次音频，旧代次迟到 transport 事件/旧绑定事件被隔离/丢弃。
- **限制/异常/清理**：`max_buffered_bytes`、`max_pending_chunks` 超限抛 `NativeAudioLimitError`（引擎转 `failed/audio_output_error`，不静默丢弃）；`NativeAudioError` 路径立即 abort helper；`close()` 发送 `shutdown`、关闭管道、wait/terminate/kill 回收子进程，幂等；`native_metrics()` / `cleanup_metrics()` 提供原生渲染帧、源帧按代次、欠载/暂停填充、时钟、原生峰值/RMS/非静音帧、最大波形误差、helper 启动/退出/退出码/shutdown ack/管道关闭/清理错误等可复核指标。测试覆盖假 helper 的 init 失败、render error、意外退出、非法 JSON、错误 requestId、错误帧数、静音伪造/波形不匹配、超时终止、队列超限、多轮/失败清理。
- **诚实性说明**：原生后端实际调用本机 `AVAudioEngine` offline manual rendering 并返回其渲染的 PCM 与实际 waveform stats，Python 逐样本对照提交输入（测试中真实 helper 最大误差 0 LSB、非静音帧/峰值 RMS 可复核）；验证的是“原生离线渲染链路”，不是文件拷贝或纯 Python 模拟，也不是实际声卡播放/听感/硬件延迟验证。

### 运行验收与指标

```bash
# 1) 构建原生 helper（默认写入 spikes/voice/.build_v06/）
python3 spikes/voice/build_native_audio.py

# 2) 原生专项回归（真实 helper + 假 helper 失败/清理注入）
python3 -m unittest discover -s spikes/voice -p 'test_native_audio.py' -v

# 3) 本机离线验收 demo：默认合成（原生单段 + 暂停中断 + 无声双向）
python3 spikes/voice/demo_v06_native_audio.py
python3 spikes/voice/demo_v06_native_audio.py --json

# 4) 显式只读 24k 单声道 PCM16LE WAV 纯离线原生验证（只读、不上传、不改文件）
python3 spikes/voice/demo_v06_native_audio.py --input-wav <24k单声道PCM16LE WAV>
```

默认 demo 输出简洁可复核指标：`NATIVE_VERIFY input_frames/rendered_frames/source_frames/underrun_fill/paused_fill/render_clock_ms/source_clock_ms/native_non_silent_frames/native_peak/native_rms/max_waveform_error_lsb/turn_state/receipt_consumed_frames/receipt_position_ms/max_mouth/final_mouth/cleanup_*`；`NATIVE_PAUSE_RESUME` 暂停填充/时钟/口型/清理；`BIDIRECTIONAL_*` VAD 事件、打断次数/终态、口型归零、迟到旧事件丢弃、旧绑定忽略、脚本 ASR 结果、原生按代次源帧/渲染帧/欠载填充/时钟/清理。默认合成 PCM 为 24k 245 ms 正弦波（5880 帧 = 25 个 10 ms native tick，第 25 tick 源 120 帧 + 欠载填充 120 帧，`render_clock_ms=250` vs `source_clock_ms=245`）。`--input-wav` 仅接受 24k 单声道未压缩 PCM16LE WAV（最多 8 MiB，单次只读有界读取、校验格式并保持文件不变），先于任何 helper/网络/上传步骤拒绝非法输入，输出不包含文件路径；不执行双向上传或设备访问。

### 本轮派修与本机实测指标

- 非阻塞统一截止时间/有界关闭已由 `native_audio.py` 实现并回归：init 成功后 helper 停止读取时，`max_render_frames=65536` 的大报文（72000 帧 advance 的首块 JSON 约 174 KB）在 `helper_timeout_seconds=0.3` 下受控超时（`native_helper_timeout`），测试线程 join 兜底；超时后 helper 被终止/reap、管道关闭、`source_frames_consumed_total=0`、待播队列保持待清理，不误记源帧；helper 停在 init 后直接 `close()` 也在有界时间内回收。正常大 advance（`max_render_frames=65536`，72000 帧 = 65536+6464 两块）通过且最大波形误差 0 LSB；`max_advance_ms` 超限在分配前明确拒绝且不破坏 sink。
- `manualRenderingSampleTime` 校验：正常合成 5880 帧（25 tick）→ 最后一块 `before=5760/after=6000`、`rendered_frames_total=6000`、`sample_time_continuous=true`、`hardware_clock_connected=false`；显式 250 帧非整 tick WAV → `before=240/after=480`、`rendered_frames_total=480`、源帧 250、欠载填充 230；暂停/恢复、欠载空转、打断后换代均连续且与累计渲染帧一致；注入不连续 sampleTime 时明确 `native_sample_time_mismatch` 并清理。
- **本地 Codex 独立复验的本机实测（候选版原生离线渲染）**：两份 V04 24k mono PCM16 WAV 在候选版本机原生离线渲染中分别实际渲染 **76800 帧 / 80640 帧**，波形最大误差 **0 LSB**，文件哈希未变（仅记录汇总，不记录路径/内容，不涉及真实声卡播音或上传）。本地 Codex 另行合成/250 帧显式 WAV 自测同样最大误差 0 LSB：默认合成输入 5880 帧 → 渲染 6000 帧/欠载 120/时钟 250 ms；250 帧 WAV → 渲染 480 帧/源 250/欠载 230/时钟 20 ms；无声双向场景渲染 12000 帧/源 8880（{1:4080, 2:4800}）/欠载 3120/时钟 500 ms，清理无错。

### 无声双向场景（复用 V03，不新增策略）

`native_scene.run_bidirectional_silent_scene()` 在 `MacOSNativeAudioOutput(PcmFormat(24000))` 播放 24k 合成音频（新 `SimulatedTransport`）时，按 10 ms tick 同步把独立 16k 合成 PCM 喂给 `VoiceInputPipeline`（`frame_ms=20`、`VadConfig(onset_frames=2, min_silence_ms=60, pre_roll_ms=40, max_utterance_ms=2000)`、`ScriptedAsrTransport` 模拟 ASR，非音频推断）；`BargeInController` 显式启用并把精确 `input_generation` 绑定到当前 `playback_id`：

- 40 ms 静音 + 20 ms 高幅短噪声 + 80 ms 静音：能量 VAD 输出 `noise_rejected`（`onset_not_confirmed`），不产生 `speech_start`，控制器 `ignored/not_confirmed_speech_start`，不打断。
- 100 ms 合成起说：VAD 在约 180 ms 确认 `speech_start`，控制器只对匹配 `playback_id` 调用一次 `engine.interrupt`，旧轮唯一终态 `interrupted`、原生 sink `flush` 清空未播队列（`discarded_bytes_total>0`）、口型 `0.0`、口型时间轴末尾 `reset`；重复同一绑定 `speech_start` 返回 `already_triggered`，不二次打断。
- 继续喂入到 `speech_end` 后脚本 ASR 产生模拟 final（仅留在 V03 结果列表，不进入对话/策略）。
- 打断后启新播放代次（复用同一 `turn_id`）+ 新 `input_generation=2` 绑定；新播放渲染并自然 `completed`，口型播放中非零/结束归零；旧绑定迟到 `speech_start` 返回 `stale_binding`，旧 transport 迟到 chunk/end/error 被丢弃（3 个），新播放不受影响、无旧音频残留；新输入短噪声仍仅 `noise_rejected`。
- 终态后引擎/控制器/输入管线/原生 helper 全部关闭并清理（`cleanup_errors=0`）。

### V06 未验证与局限

- **无真实音频设备/声卡输出**：整个 V06 只用 `AVAudioEngine` offline manual rendering，绝不启动硬件 I/O、不打开麦克风/扬声器/声卡；实际可闻播音、真实设备采样率/缓冲/输出延迟、设备热插拔、真实系统中断/路由变化、声学回声消除（AEC）和真实全双工均未验证；`pause()` 只是 sink 层模拟中断并渲染原生静音。
- **无真实 ASR**：双向场景使用 `ScriptedAsrTransport` 脚本最终文本，不是音频推断；无真实识别/角色/对话策略/自动行动。
- **原生构建与平台边界**：helper 二进制不提交，需本机 Swift 6.3.3 + macOS AVFoundation 构建；未构建时 demo 明确失败、原生单测明确 skip；仅在当前 macOS arm64 本机实测，未验证其他 macOS/Xcode 版本、Intel、转译环境或长期并发；helper JSON-lines 每 tick 一次 IPC，未优化真实设备低延迟音频回调；仅支持单声道 PCM16LE 且由调用方提供输入缓冲/分块；原生 24k/16k 支持由 `AVAudioFormat` 单声道 Float32 创建决定，未覆盖所有采样率/声道/设备格式。
- **显式 WAV 模式**：只支持 24k 单声道未压缩 PCM16LE，最多 8 MiB；只读校验并原样作为合成单段送入原生离线渲染，不修改/上传文件，不验证录音/编码元数据/真实 V04 内容合规性；不执行 V04 探针流程。

## 12. V07 播放回声抑制与双讲打断离线原型

### 接口与语义

- 核心：`echo_canceller.DuplexEchoSuppressor(*, enabled=False)`（默认关闭/显式启用）；输入/输出为 16 kHz 单声道 PCM16LE，固定 10 ms 帧（160 帧/320 字节），帧因果、无未来样本依赖，无内部音频队列；缓冲上限由 832 taps 滤波器与 831 帧参考历史（固定约 1.6 KB）界定，帧长不符显式 `EchoProcessorError`。
- `process_frame(mic_pcm, reference_pcm=None, *, reference_present=True, generation=None) -> EchoFrameResult`：返回 `accepted/pcm/mode/reason/frame_index/frame_clock_frames/generation/adapted/frozen/near_end_suspected/reference_present`。`mode` 为 `disabled`/`active`/`missing_reference`/`stale_generation`。
- 控制：`set_enabled(bool)`（关闭即释放回声缓冲并旁路）、`reset(*, reset_clock=True)`（清滤波/历史/检测器/快照并重置帧时钟）、`begin_generation(gen, *, preserve_echo_path=False)`（严格递增代数；默认清空回声路径；`preserve_echo_path=True` 仅保留有界历史实际渲染参考与已学房间滤波以抵消上一播放代次声学尾音，仍清检测器/快照并重置代次时钟、拒绝旧代次带标签输入；全局帧时钟单调）、`undo_last_update()`（单步恢复更新前滤波/功率/收敛快照）、`close()`/上下文管理器（幂等释放）；`diagnostics()` 输出有界缓冲/帧时钟/代次/冻结/缺参考/过期拒绝/撤销等计数。
- 缺参考行为：`reference_pcm=None` 或 `reference_present=False` 时**不估计回声/不更新滤波/不减旧回声**，参考历史按静音推进以保持样本对齐，麦克风原样旁路并计数（不能消除此时的实际回声）；`reference_present=True` 且全零有限参考仍作为“存在静音参考”处理（可消除尾音）。旧代次带标签输入被无害拒绝，不改状态/时钟。
- V06 扩展：`MacOSNativeAudioOutput(..., rendered_observer=callable)` 默认 `None`；仅当显式提供 observer 时才收集每块校验后的完整实际渲染块（`NativeRenderedChunk(pcm, frames, sample_time_before, sample_time_after, source_frames, playback_id, seq)`，含欠载/暂停静音），`None` 时不创建/不收集块 PCM、保持 V06 原有内存行为（长 advance 不再持有所有填充静音）；回调同步**只读、不能重入**（不得在回调内调用 `enqueue/advance/pause/resume/flush/close` 等 sink 方法）；回调异常显式 `native_render_observer_failed` 并回收 helper/管道。
- 算法：overlap-save FFT 块归一化 LMS（FFT 1024，832 taps=52 ms 最大建模回声路径，块 10 ms）。每频点功率平滑并设置块均功率下限（`POWER_FLOOR_FRACTION=0.20`，正则以 `1e-3`）避免有色语音/低电平起声时低能量频点放大失稳；步长 0.4，前 12 个有效块 5 次约束迭代、其后每块 2 次。双讲保护采用迟滞：维持慢速残差基线 EMA（0.85/0.15），当残差相对回声估计 >0.80 且超过基线 8 倍（并超过 σ=0.012 残差门限、已积累 12 个有效块）或已持续收敛时进入双讲保持并冻结更新；仅当残差连续 2 块回落到回声估计 0.5 倍以下或基线 2 倍以下才释放。输出线性残差（不靠播放期间静音/禁用 VAD），不含文件/延迟/增益/标签/真值硬编码。支持有限噪声、非整样本延迟、不同增益、轻度多径/尾音、前置静音+有色类语音/音量变化及播放中近端/双讲；**失败边界**：路径延迟+尾音超过约 52 ms、非线性/削波/强混响、非 16 kHz/多声道、参考错位或缺失、双讲与远端同时从零起声（无残差基线/预热）或极低电平近端在跳变门限下保护变弱；不是真实设备 AEC。

### CLI 与对照口径

```bash
python3 spikes/voice/demo_v07_echo_barge.py          # 合成矩阵 + V06 原生无声四阶段场景
python3 spikes/voice/demo_v07_echo_barge.py --json   # 简洁 JSON 指标
python3 spikes/voice/demo_v07_echo_barge.py --input-wav <24k mono PCM16LE WAV> --json
```
- 返回码：`0` 全部门限通过；`1` 矩阵/场景门限或场景断言失败；`2` 用法错误或 WAV 输入错误；`3` 原生 helper 不可用/运行失败（明确 `native_unavailable`/`native_audio`，不伪装原生通过）。`--input-wav` 模式不运行原生场景（`native_scene: null` 并明确说明），不要求原生 helper。
- `--input-wav`：定位为可选只读远端输入，使用 V06 `load_pcm16_wav_24k_readonly` 单次有界读取（24k mono PCM16LE ≤8 MiB，只校验不修改），复用既有 `asr_probe.resample_24k_to_16k` 低通多相重采样后作为远端，运行代表性回声单独+双讲压缩矩阵（另含同一套近端单独/短噪声/前置静音+有色类语音确定性合成回归）；整文件处理、不联网/不上传/不打开硬件。自动测试始终用本地合成 24k 800 ms WAV 验证哈希不变；另在本机 `.build_v06/v07-checked-wav/` 内两份 gitignored 只读开发回归材料 `live01.wav`/`live-final.wav`（本地提供的固定两句合成文本 V04 Momo 只读副本，无私人音频；本轮仅作开发回归只读复验，未修改/删除/提交）上运行 `--input-wav --json`，文件哈希前后不变。**两份材料仅为开发回归材料，不是独立泛化证明，也不作真实 V04 内容合规/用户确认/签认依据**；真实 V04 只读复验由本地 Codex 在显式路径上执行；自动测试中该开发材料用例在文件不存在时明确 skip，不伪装通过。
- 口径（详见 JSON `units`/`analysis_window`/`doubletalk_window`）：能量为归一化样本 `[-1,1]` 平方和，RMS 为归一化幅度均方根；ERLE dB=`10log10(unprocessed_mic_energy/processed_energy)`，窗口为完整回声单独混音（`0..N` 样本）；确认延迟=处理后首个 VAD `speech_start.end_ms` − 合成近端 onset ms（真值仅评估，不传处理器）；近端保真报告双讲窗口内处理后输出与干净近端的 Pearson 相关系数、能量比与投影增益 `20log10(|<out,near>/<near,near>|)`；所有窗口/样本数/门限在 JSON 中显式记录。矩阵 5 组通道（非整帧延迟 0.6/3.7/11.3/19.6/27.4 ms，增益 0.25–0.60，噪声幅度 0.002–0.012，含 0/1/2 个多径 tap）同一混音未处理/处理后对照；远端/近端均为独立种子的宽带类语音合成（非纯音、非同轨）；脚本 ASR 仅验证管线接线/结果路由，不用文本证明准确率。

### 本轮量化结果（本机 macOS arm64 / Swift 6.3.3 / 合成数据 + 两份本地开发回归材料）

- **复验前阻断与根因**：初始版本在 `--input-wav` 对两份开发回归 WAV 均返回 1：`live01` 处理后误起说 360/3080 ms、ERLE 12.173 dB、双讲相关 0.7441、投影增益 -3.119 dB；`live-final` 误起说 260/1540 ms、ERLE 8.623 dB、插话前 40 ms 误触发、相关 0.467。根因是原逐频点归一化在有色语音/低电平起声时放大低能量频点、初始 4 次大迭代易过冲，且原双讲冻结依赖持续 ERLE 收敛门限，真实语音在近端起声前尚未稳健收敛或残余跳变误触发冻结。已改为通用功率下限归一化/有界步长/更多初始约束迭代 + 基线跳变迟滞双讲冻结（参数为通用信号统计量，未按文件/延迟/增益/标签硬编码，不向处理器提供真值/未来音频/队列未播数据）。
- 合成矩阵（16 kHz，每场景 12800 样本=0.8 s，VAD 20 ms 帧/阈值 0.02/起说确认 2 帧）：5 组回声单独全部**未处理基线 VAD 触发 2 次起说（误触发）**、处理后 `speech_start=0`；ERLE 分别 **26.07 / 23.94 / 22.07 / 22.64 / 18.27 dB**（典型 4 组 22.07–26.07 dB，含噪低增益压力组 18.27 dB）。5 组双讲：未处理基线在 40–60 ms（近端 300 ms 前）误触发，处理后首次检测 340 ms（确认延迟均 **40 ms**），近端相关系数 **0.9895–0.9980**、能量比 **0.9839–0.9985**、投影增益 **-0.162–-0.024 dB**，冻结块均 >0；近端单独（全零参考）能量保留 **1.0**、相关 **1.0**、检测延迟差 0 ms；20 ms 短噪声未处理/处理后起说均 0、`noise_rejected=1`。
- 前置静音+有色类语音合成回归（14400 样本=0.9 s；前 180 ms 真零静音后起声、低中频有色类语音/音量变化/轻声间隙；确定性合成）：回声单独基线误触发 1 次、处理后起说 0、ERLE **17.336 dB**；双讲确认延迟 **40 ms**、近端相关 **0.9603**、能量比 **0.9630**、投影增益 **-0.517 dB**、冻结块 >0；前 180 ms RMS=0、过零数 349（非纯音/非平坦白噪），全部门限通过。
- 两份开发回归 WAV（仅只读；`--input-wav --json`，文件 SHA256 前后未变，原始门槛未改）：
  - `live01.wav`（24k 76800 帧→16k 51200 帧）：退出码 **0**；回声单独 ERLE **21.219 dB**、处理后起说 **0**、未处理基线误触发；双讲未处理首起说 280 ms，处理后首起说 340 ms（确认延迟 **40 ms**），近端相关 **0.9934**、能量比 **1.0115**、投影增益 **-0.008 dB**；本地运行约 4.7 s。
  - `live-final.wav`（24k 80640 帧→16k 53760 帧）：退出码 **0**；回声单独 ERLE **18.237 dB**、处理后起说 **0**（2 次 `noise_rejected`）、未处理基线误触发；双讲未处理首起说 180 ms，处理后首起说 340 ms（确认延迟 **40 ms**），近端相关 **0.9784**、能量比 **0.9968**、投影增益 **-0.204 dB**；本地运行约 4.9 s。
- 无声原生场景（V06 offline helper，10 ms tick）：实际渲染 observer 收到 **170 块 / 40800 帧 24k（重采样 27200 帧 16k，170 tick，样本时钟 40800 连续、无硬件时钟）**，等于 sink 实际渲染帧并逐 tick 喂给处理器；总渲染 40800=源帧 33960+欠载静音 6360+暂停静音 480。阶段 A（回声单独+20 ms 短噪声+2 tick 暂停+120 帧欠载填充，61 ticks）完成：未处理起说 2、基线误打断 1，处理起说 0/`noise_rejected=1`/误打断 0/脚本 ASR final 0，最大口型 0.3345、结束 0；阶段 B 双讲（近端 300 ms 起）在 340 ms（延迟 40 ms）打断一次，未处理 40 ms 误触发并基线误打断 1，缓冲清空 `pending=0`、丢弃 12480 B、口型打断后 0、重复起说不二次打断；阶段 C 换代恢复（旧远端被中断后立即新播放，信道 18 ms 尾音跨代进入首 tick，保留房间滤波/实历史参考抵消）完成满 8400 帧：处理起说 0、未处理基线起说 1、打断 0、旧绑定 `stale_binding`、旧 transport 3 个迟到事件全丢弃、口型恢复后归 0；阶段 D 全零参考近端单独在 140 ms（延迟 40 ms）打断一次、口型 0、脚本 ASR final 计数 ≥1（仅接线）；总打断 2、总丢弃 24960 B、helper/管道/处理器清理通过。
- CLI 默认 `--json` 本机运行约 6.4 s、返回 0；合成 24k 800 ms WAV `--input-wav --json` 返回 0（哈希不变）；非法 WAV 返回 2、缺失 helper 返回 3 且 JSON 明确 `native_unavailable`。

### V07 未验项与边界

未验证真实设备/声卡/麦克风/扬声器/真实硬件时钟、真实声学回声路径、非线性/削波/强混响/扬声器失真、超过约 52 ms 延迟+尾音、非 16 kHz/多声道、真实背景音乐/移动或变化房间、双讲与参考从零同时起声或极低电平近端在跳变门限下的强保护、真实设备延迟/并发实时性能（当前为纯 Python 离线原型，带 10 ms 块算法处理，不是低延迟实时实现）、与真实 ASR/AEC 引擎的对照。`.build_v06/v07-checked-wav/live01.wav` 与 `live-final.wav` 两份材料仅是本机 gitignored 开发回归材料（固定两句合成文本 V04 Momo 副本；只读、未修改/删除/提交），通过与失败结果只说明这两个开发回归样例及合成矩阵；**不构成独立泛化证明**、不代表其他语音/音色/语速/音量/房间/噪声/设备上的表现，也不作为用户确认/签认或真实 V04 内容合规证据；脚本 ASR 文本不是识别准确率证据。

## 13. V08 口型精细化与角色动画时间轴接口

### 接口、因果流式与生命周期

- 核心：`lip_timeline.LipSyncProcessor(*, enabled=False, voice_enabled=False, lip_capable=False, scope_id="default", character_id=None, sample_rate=24000, ...)`，**默认关闭/全零**；只有 `enabled=True && voice_enabled=True && lip_capable=True`、已绑定播放代次且实际消费 PCM 能量时才输出非零开合。`enabled/voice_enabled/lip_capable` 任一不满足、纯文字轮次/只有未消费队列、暂停到闭合或欠载时均不摆嘴。不读取文字、收包进度、未播队列或未来样本，也不做音素/viseme/语义/动作/表情/人设判断（这些仍归 A/R/H）。
- 接入：`PlaybackEngine(..., lip_sync_processor=processor)` 为**显式可选**参数，默认 `None` 时 V01–V07 行为/`engine.lipsync_timeline`/`on_lipsync` 完全不变。引擎在 `start_turn`/`open_turn` 调用可选 `on_playback_started(playback_id, turn_id, clock_ms)`，随后读取 `processor.binding_generation` 并绑定到当前 `_ActiveTurn`；在既有 `_emit_lipsync(cue)` 同时把原始消费 PCM 上下文（`pcm/frames/sample_rate`）与当前 `binding_generation` token 交给 `processor.observe_cue(cue, ..., binding_generation=...)`。`on_lipsync` 回调仍收到原 V01 `LipSyncCue`。引擎对两个处理器回调都加入 `_callback_depth` 重入保护（处理器回调内调用 `start_turn`/`advance`/`interrupt`/`cancel`/`close` 等按原保护抛 `EngineReentrancyError` 并计入 `callback_errors`，不会绕过或被静默执行），并在调用前校验 sink 时钟与 cue 起止时间非负有限；无效时钟不进入处理器、不产生循环。`observe_cue` 也支持只给 `LipSyncCue` 的回退路径（把 cue.rms 当区间常值，近似且不保证分块不变；超长 fallback span 直接拒绝；引擎/CLI 使用原始 PCM 精确路径）。`observe_cue` 返回 `LipObserveResult(accepted, reason, openness, playback_ms, playback_id)`。
- 算法（纯标准库、因果、流式、有界）：按实际消费样本处理 10 ms 滑动 RMS 窗（24 kHz 为 240 帧，窗长固定有界）；`rms` 超过底噪门限 `noise_floor=0.012` 后在幅度域扣除并乘 `openness_gain=2.4` 得目标开合；快起慢落非对称一阶平滑（`attack_tau_ms=6`、`release_tau_ms=35`），静音/低能量/欠载持续 `silence_close_ms=200` 后强制归零并释放窗口；输出 `openness∈[0,1]`。时间轴按 `2 ms` 固定网格记录（默认最多 8192 点、256 断点；构造上限 65536 点/4096 断点；超出丢弃最旧并统计 dropped/retained 窗口元数据），原始 2 ms 区间 RMS 单独保留用于 SVG/对照。时钟限定有限非负且 `≤1e9 ms`；超大但有效的欠载/静音跳转只做 200 ms 闭环处理 + O(1) 跳过，网格索引算术推进，不按完整时长循环；回调额外限 `MAX_FALLBACK_SPAN_MS=5000 ms`。无未来 lookahead；样本级处理使相同 PCM 的不同分块/不同 tick 块长在同一播放进度上的开合一致（见下）。
- 状态与代次（严格显式绑定）：`begin_playback(playback_id, turn_id, origin_ms)` / `on_playback_started` 才会建立绑定并单调递增 `binding_generation`（property 可读）；`observe_cue` **从不自动绑定未知 playback_id**，必须已有显式有效绑定，并且同时校验 `playback_id`、`turn_id`、当前绑定 token（`binding_generation`，引擎自动传入；直接调用方在复用 ID/恢复场景应传该 token）与时间单调性。旧音频、旧 reset、旧 token、重复/乱序/跨 playback/错 turn 输入全部拒绝且不修改状态。无 token 的直接 reset 还要求 `start_ms` 与当前播放进度差 ≤1 ms（否则 `reset_time_mismatch`），因此旧时刻 reset 不能清掉新播放。`on_playback_started`/`begin_playback` 无论是否 eligible 都会先清空上一轮时间轴/原始曲线/断点/窗口和绑定元数据（ineligible 新轮只保留新 playback/turn/新角色下的起点零值，不会带出旧帧）；`restart(scope_id=..., character_id=..., ...)` 递增 `scope_generation`、清空所有绑定/窗口/时间轴并要求新绑定（`binding_generation` 保持单调不复用）；`set_character`、`set_enabled`、`set_voice_enabled` 任一变化会立即归零释放并清空旧数据/绑定元数据、递增 `scope_generation`，在未重新显式绑定前导出时间轴会明确以 `invalid_playback_id` 拒绝，绝不让旧帧被标成新角色/新轮次；`revoke(reason)`/`close()` 保留带零断点的旧时间轴用于检查但立即释放绑定/窗口并拒绝后续恢复；打断/停止/取消/失败/替换/正常完成 reset 立即归零、释放窗口并终止当前绑定。`close()` 幂等，`diagnostics()` 报告绑定代次/有效标志/窗口截断/拒绝/释放计数。不同 processor 的 `scope_id` 相互独立；业务 `turn_id`/`playback_id` 可在重启后由新显式绑定复用且旧 token 的音频/reset 均被拒绝；引擎自身另丢弃旧 transport 迟到事件。若外部直接调用 `observe_cue` 且不传 `binding_generation`，在完全相同 ID/turn/时间的旧 cue 与新 cue 无法区分时需由调用方隔离作用域/实例或传 token。
- 单位/时间原点/误差边界：开合值为归一化能量开合（无量纲 `[0,1]`，不是音素/viseme），原始 RMS 为满量程归一化 RMS `[0,1]`（1.0=32768 LSB RMS）；时间单位 ms。中立时间轴 `time_origin="absolute_playback_clock_ms"`：0 为引擎/输出 sink 创建时的累计播放时钟（含欠载/暂停静音），`playback_origin_ms` 记录当前播放绑定时刻；静态夹具 `time_origin="relative_to_playback_start_ms"`：0 为当前播放起点。事件时间来自 sink 整数 ms 播放时钟（量化上限 1 ms），块内源 PCM 按样本周期 `1000/sample_rate` ms 放置（24k 为 0.041667 ms/样本），非整 tick 末块仅真实源帧计入能量、余下 tick 作为静音填充；时间轴网格 2 ms，`timeline["error_bounds"]` 明确给出 `timeline_grid_error_bound_ms = 2 + 1 + 1000/sample_rate ≈ 3.041667 ms`（保留 `bound_ms` 兼容别名）。夹具 `error_bounds` **区分**该 2 ms 网格/放置边界与 30/60 fps 渲染取样间隔：`render_sampling_interval_ms` 为 33.333333/16.666667 ms，`render_time_error_bound_ms` 为网格边界加该间隔（30 fps≈36.375 ms，60 fps≈19.708334 ms）；夹具顶层 `time_error_bound_ms` 仍只表示网格/放置边界，实际查询/延迟数值还受 0.25 ms 查询步长和夹具线性插值影响。夹具按绝对帧号 `frame_index*1000/fps`（不累积误差）重采样并四舍五入到 6 位小数（最大舍入误差约 `3.33e-7 ms`），末点精确等于播放时长并归零；断点写入精确零值。上述字段随 `lip_timeline.json`/`lip_fixture.json`/`lip_metrics.json` 输出。

### 时间轴、30/60 fps 夹具与 R/H 约束

- 中立时间轴（`schema="v08.lip-timeline.v1"`、`version=1`）：`playback_id`、`turn_id`、`scope_id`、`scope_generation`、`character_id`、`sample_rate`、`time_origin`、`playback_origin_ms`、`time_unit="ms"`、`value_unit="normalized_openness"`、`value_range=[0,1]`、`signal_basis="consumed_pcm_energy_envelope_not_phoneme_or_viseme"`、`points:[{ms,value}]`、`raw_rms_points:[{ms,raw_rms}]`、`breakpoints:[{ms,value:0,reason}]`、`duration_ms`、`window`、`error_bounds`、`algorithm` 与截断计数；`trace/points` 是绝对播放时钟，用于实时 `sample_at(absolute_playback_ms)` 或离线检查，**不是直接给低刷新率渲染器的夹具**。`window` 含 `complete/retained_from_ms/retained_to_ms/raw_retained_from_ms/raw_retained_to_ms/dropped_point_count/raw_dropped_point_count/dropped_through_ms/breakpoints_truncated_count/max_timeline_points/max_breakpoints`。窗口截断后 `sample_at`/`raw_rms_at` 对已丢弃的左侧时间返回 **0.0**（不再把最早保留点倒推到丢弃区），保留区按已保存点查询；`export_fixture` 发现任何窗口截断立即抛 `LipTimelineError("timeline_truncated")`，不会从 0 重采样补齐假张嘴，也不按完整时长循环；只有 `window.complete=True` 才可导出完整静态夹具；帧数超过 `MAX_FIXTURE_POINTS=20000` 时明确 `fixture_too_long`。
- 静态夹具（`schema="v08.avatar-lip-fixture.v1"`、`version=1`）：非空 `playback_id`（正 int 或非空 str，coordinator 仅要求 truthy；本 CLI 保留引擎 playback_id）、`timeline:[{ms,value}]`（`ms` 相对播放起点，`value∈[0,1]`，按 30/60 fps 绝对帧位置采样；断点处插入零点、末点精确等于 `duration_ms` 且为 0）、`fps`（30/60）、`time_origin`、`duration_ms`、`breakpoints`、`time_error_bound_ms`、`render_sampling_interval_ms`、`error_bounds`、`window_complete=true`、`kind="static_avatar_lip_fixture"`。`export_fixture(fps=...)` 默认每帧一个点，不导出 2 ms/100 Hz 点列；默认 1.210 s 合成流仅 38 点（30 fps）/74 点（60 fps），`live01` 3.2 s 为 97/193 点，`live-final` 3.36 s 为 102/203 点（末点 3360 ms 不落入 30/60 fps 网格时仍以精确时长零点收尾，前一点为最后 fps 网格）。`AvatarLipTimelineAdapter` 按夹具 fps 或显式 30/60 fps 以绝对帧号取值，`apply_frame` 跳过比已应用帧更旧的过时帧、拒绝 playback_id 不匹配帧，`force_zero` 立即清零，`reset_for_new_playback` 换夹具；`frame_playback_ms`/`resample_fixture_frames` 供离线核对无累积漂移；非法/NaN 查询与过大帧数明确拒绝。
- JS 示例：`avatar_lip_example.js` 提供等价的 `sampleAt`、`framePlaybackMs`、`AvatarLipFrameGate`（绝对帧时间、夹具线性取值、过时/旧播放帧跳过、`forceZero()` 断点即零），纯 Node 可运行；不打开浏览器、不依赖第三方、不使用角色素材。
- 只读参考与限制：已只读核对 `docs/specifications/avatar-presentation-coordinator.md`、`spikes/avatar/web/renderer.js` 的 lip 分支和 `spikes/avatar/web/coordinator.js`。Renderer lip 分支拒绝空 `playback_id`/冻结/空 timeline，且对每个 timeline 点逐个 `await nextFrame()`，因此不能把高频点列直接塞给低刷新率；Coordinator 要求 intent 含当前 `character_id`/`presentation_generation`/已绑定 `outfit_id`、`semantic_state="speaking"`、`channel="lip"`、`required_capabilities` 含 `lip`、非空 `playback_id`、合法 `priority`/`interrupt_policy` 等，`cancelPlayback(id)`/`interrupt()` 调用 `adapter.stop('lip')`，文档亦要求 speaking 被打断取消 playback 与 lip generation、text-only 不伪造嘴型。**真实 R/H 文件未改动**；CLI 仅在本机 Node 可用时以只读 `require(coordinator.js)` + 合成适配器验证我们的夹具字段/取消清零（返回 `status=checked, verified=true`，`present=completed`、取消中 `interrupted` 且 `zero_on_cancel_interrupt=true`、空 playback_id 为 `unsupported`，协调器文件哈希不变）；无 Node 时明确 `unavailable/verified=false`，不装依赖、不假称真实角色渲染/Live2D/浏览器联调完成。

### CLI、产物与安全写入

```bash
python3 spikes/voice/demo_v08_lip_timeline.py                       # 默认合成回归 + 纯 Python 流 + 可选 V06 原生核对
python3 spikes/voice/demo_v08_lip_timeline.py --json                # 精简可解析 stdout 摘要
python3 spikes/voice/demo_v08_lip_timeline.py --offline-only --json # 仅纯 Python 路径
python3 spikes/voice/demo_v08_lip_timeline.py --require-native --json # 原生必须 verified，否则退出 3
python3 spikes/voice/demo_v08_lip_timeline.py --output-dir <SSD1显式新目录> --fps 30 --json
python3 spikes/voice/demo_v08_lip_timeline.py --input-wav <只读24k_mono_PCM16LE_WAV> --output-dir <SSD1显式新目录> --fps 60 --json
```

- 默认模式：运行确定性 V08 合成回归套件（见下）+ 默认合成流（24 kHz，28810 帧=1.200417 s，含 120 ms 底噪、260 ms 强音、140 ms 停顿、180 ms 中音、100 ms 停顿、180 ms 轻音、200 ms 停顿、末尾强音并带 10 帧非整 tick 末块）纯 Python 播放流；若 V06 helper 可用再运行相同 PCM 的原生离线核对并比较时间轴；本机 Node+协调器可用时做只读字段核对。`--input-wav` 仅接受 24 kHz 单声道未压缩 PCM16LE WAV（≤8 MiB，`load_pcm16_wav_24k_readonly` 单次有界只读，校验后不改输入），播放纯 Python 流并在 helper 可用时做原生核对，不运行合成回归套件（`synthetic_regression=null`）。
- 输出目录必须显式 `--output-dir`，通过 `probe_io.prepare_output_dir`（`.v08_lip.lock` O_EXCL 锁、同名普通文件/目录/有效或悬空软链冲突拒绝、原子 no-replace 发布、失败只清理本次创建文件）写入四个新文件：`lip_timeline.json`（版本化中立时间轴+原始 RMS 对照+断点+窗口元数据+误差边界）、`lip_fixture.json`（兼容夹具，非空 playback_id+timeline+网格/渲染取样误差边界）、`lip_metrics.json`（选定流客观指标、合成回归、原生/纯 Python 对照、协调器核对、区分 2 ms 网格与 30/60 fps 间隔的 `error_bounds`、限制）、`lip_comparison.svg`（独立静态 SVG：原始 RMS/平滑开合双曲线、断点零线与相对播放原点的时间轴；x 坐标按 `playback_origin_ms` 换算，首尾刻度 anchors 向内留白，断点文字在左右边缘向内对齐不裁切；标题/图例不含内部 `input_wav` 代号；无脚本/外链/角色素材/自动播放，可直接预览）。不写输入路径、输出目录、原始音频内容或敏感信息；已有同名文件/软链/锁不覆盖、不删除旧证据。无 `--output-dir` 时只在内存运行并打印摘要；超长流遇到 `timeline_truncated` 时 CLI 明确失败且不输出伪造夹具。
- 返回码：`0` 门限通过（原生缺失/未请求时纯 Python 仍通过但明确 `native.verified=false`/`native.status=unavailable|skipped_offline_only`，除非 `--require-native`）；`1` 门限/协调器/回归失败；`2` 用法/WAV/输出路径错误（固定安全码如 `wav_unreadable`/`output_conflict`/`output_busy`）；`3` 原生核对失败或 `--require-native` 时不可用/未运行。原生 helper 缺失/假 helper/波形或 sampleTime 不一致时绝不静默回退或伪称原生通过；纯 Python `DeterministicSilentSink`/可暂停子类路径始终可用。

### 本机实测结果（macOS arm64 / Swift 6.3.3 / V06 helper 本地重编）

- **V08 合成回归（全部通过，非全零取巧）**：强音稳态开合 **0.8243**（原始 0.3536 RMS，留出强弱动态），起音 10% **2.5 ms**、90% **18.5 ms**；收音至 50% **31.0 ms**、至 10% **87.25 ms**、完全归零 **202.0 ms**（200 ms 静音上界+2 ms 网格）；收音+20 ms 仍保留 0.5624；稳态 10 ms 抖动最大差 **0.000145**、标准差 **0.000066**；底噪（amp 0.004，低于 0.012 门限）与欠载最大开合均 **0.0**、静音漏开口采样 **0**；强/中/轻音平台开合 **0.8243 / 0.3473 / 0.0900**（比值 **2.373 / 3.859**），末段静音归零；非整 tick 250 帧=10.4167 ms 在 tick 块长 10 ms 与 20 ms 下均消费 250 帧、时钟 20 ms、时间轴/采样差 **0.0**（1 ms vs 20 ms 入队分块同样 0.0）；直接 PCM 连续分块 1/2/4 段结果逐点/原始 RMS 完全一致；250 ms 暂停（25 个欠载 tick）期间末 40 ms 开合 **0.0**、恢复后 >0.5、结束归零且源帧仍 7200/时钟 550 ms；延迟传输欠载关闭后补发第二块完成 4800 帧且归零；纯文字/未消费队列/未启用 Voice/无口型能力/关闭默认均 0；打断/取消/失败/替换/字符切换/撤销/重启/关闭立即归零并释放，旧/重复/乱序/跨 playback 旧 reset 拒绝且不伤新代次，复用业务 `turn_id` 的新播放只呈现新音频（轻音流最大 0.3132、结束 0）。
- **默认合成流**：纯 Python 与 V06 原生均为 **28810 帧 / 57620 字节 / 121 tick / 1210 ms**（原生渲染 **29040 帧 = 源 28810 + 欠载填充 230**，回执消费 28810 帧/57620 字节，`manualRenderingSampleTime` 连续、`hardware_clock_connected=false`、最大波形误差 **0 LSB**、清理通过）；精细化时间轴最大 **0.8244**、均值 0.2813、原始 2 ms 区间最大 RMS 0.3747、末尾 0；原生/纯 Python 时间轴最大差 **0.0**；30/60 fps 夹具 38/74 点、末点 1210 ms=时长且值 0、断点零点、最大帧时钟舍入误差 3.33e-7 ms；`lip_timeline.json` 606 点+606 原始点、`lip_comparison.svg` 静态双曲线；协调器只读核对 `checked/verified=true`。
- **两份本地只读 V04 开发回归材料**（`--input-wav --output-dir ... --json`，文件 SHA256 前后不变、原生 helper 实测 `verified=true` 且时间轴与纯 Python 最大差 0.0，CLI 约 0.3 s/份）：
  - `live01.wav`：76800 帧/153600 字节/320 tick/3200 ms；原生渲染 76800 帧、无欠载；精细化最大开合 **0.8044**、均值 0.1662、原始区间最大 RMS 0.4007、末尾 0；30/60 fps 夹具 97/193 点、末点 3200 ms=时长归零、帧时钟舍入误差 3.33e-7 ms；协调器 verified。
  - `live-final.wav`：80640 帧/161280 字节/336 tick/3360 ms；原生渲染 80640 帧、无欠载；精细化最大开合 **0.7744**、均值 0.2383、原始区间最大 RMS 0.3719、末尾 0；30/60 fps 夹具 102/203 点（末点精确 3360 ms 归零，最后 fps 网格 3333.33/3350 ms）、帧时钟舍入误差 3.33e-7 ms；协调器 verified。
  - 仅作本地只读开发回归样例（固定两句合成文本 V04 Momo 副本），**不是独立泛化证明、不代表真实人声/角色观感、不作真实 V04 内容合规或用户确认/签认**；自动测试中该两项在文件缺失时明确 skip。
- 纯 Python 路径不依赖 helper；未构建 helper 时 CLI 默认仍完成纯 Python 门限但明确 `native.status=unavailable, verified=false`，`--require-native` 返回 3；V06 重建命令 `python3 spikes/voice/build_native_audio.py` 本机通过并刷新了 `spikes/voice/.build_v06/macos_audio_renderer`（两份只读 WAV 与 `.build_v06/v07-checked-wav/` 未改动）。

### V08 未验项与边界

- **能量近似而非 viseme/音素**：只按消费 PCM 的 10 ms 窗 RMS 与底噪门限/包络产生平滑开合，不识别音素、viseme、词/句、情绪、重音语义或口型形状，也不代表真实人声的听感/口型自然度；合成正弦/噪声/确定性流只验证时间/稳定性/动态指标，不能证明自然语音泛化。除默认系数外，音色/语速/噪声门限/压缩比未做真实语音参数调优；极低电平/与底噪同量级语音可能被门限抑制，强背景噪声可能误开口；`openness_gain`/`silence_close_ms` 等为固定默认值，未按设备/角色/场景自适应。
- **无真实角色/渲染器/浏览器联调**：未修改或集成真实 R/H 文件；`renderer.js` lip 分支仍逐采样点 `nextFrame`，V08 只提供低刷新夹具/适配器与 JS 示例，尚未由真实角色渲染管线实际接入/实机观察；协调器验证仅本机 Node 只读加载既有 `coordinator.js` + 合成适配器核对字段/取消清零（Node 或文件缺失时明确不可用），不验证 PIXI/WebGL/Live2D、真实角色资产、动作/表情/人设/优先级策略或多角色合演，也不代表真实 R/H 验收通过。
- **时间/延迟/窗口边界**：处理为离线/调用方驱动，非实时低延迟音频回调实现；输入时间戳来自 `LipSyncCue` 整数 ms tick，非整 tick 末块与欠载/暂停填充通过 `pcm/frames/sample_rate` 还原源样本位置，时间轴以 2 ms 网格记录（网格/放置误差界约 3.041667 ms；30/60 fps 夹具另受 33.333/16.667 ms 渲染取样间隔影响，见 `error_bounds`，并另加查询步长/插值）；不是声卡采样级绝对时钟；真实设备时钟漂移、音频回调抖动、并发线程安全未验证（处理器单线程使用；引擎回调不可重入约束仍在，V08 处理器回调也纳入该保护）。暂停/短于 200 ms 的静音只做平滑释放而非立即零；需要立即归零须由上层通过打断/停止/撤销/关闭/角色不支持的 reset/控制触发。默认仅保留最近 8192×2 ms 有界窗口，超出丢弃最旧点并在 `window`/诊断中记录；丢弃区查询返回 0.0（不伪造成最早保留点值），`export_fixture` 对截断流明确 `timeline_truncated` 拒绝（`resample_fixture_frames` 超限 `fixture_too_long`），`export_timeline` 仍可导出保留窗口+元数据；未实现独立离线完整导出，超长流未做持久化/归档。非有限/负数/超过 `1e9 ms` 的时钟拒绝（消息失败不循环），引擎在调用处理器前也校验回调时钟有限；极端但合法的大跳变仅做有界 O(1) 跳过。
- **作用域/重放边界**：阻断/隔离依据引擎 `playback_id` 播放代次、显式绑定 + 单调 `binding_generation` token、`turn_id`、活动/终止状态、时间单调性与 processor `scope_id/scope_generation/character_id`；跨实例独立。`restart()`、角色/能力/Voice/启用状态变化或新一轮开始时清空旧窗口/时间轴/绑定元数据，必须经新 `begin_playback`/`on_playback_started` 显式绑定（`observe_cue` 不再因陌生 playback_id 自动绑定）；ineligible 新绑只产生新 ID/新角色下的起点零值，旧帧不会被标成新角色导出（清空后未绑定导出明确 `invalid_playback_id`）。引擎自动向 `observe_cue` 传当前 `binding_generation` token，旧音频/旧 reset/旧 token 即使重启复用相同业务/播放 ID 也被拒绝；直接 API 调用方在复用 ID/外部不可信 cue 场景应传 token 并要求 reset 时序匹配当前进度，否则完全相同 ID/turn/时间的不可信旧 cue 需上层隔离作用域/实例；引擎本身已丢弃旧 transport 迟到事件。
- **原生/硬件边界**：V06 原生路径仅 `AVAudioEngine` offline manual rendering（无硬件 I/O、无强制或真实声卡、无麦克风/扬声器/网络/浏览器/角色素材）；本机 Swift 6.3.3 helper 重建和运行通过不代表其他系统/架构/长期并发或真实设备低延迟性能；helper 缺失或失败时纯 Python 可用且明确 `native.verified=false`，不假称原生运行；两份 V04 WAV 只读材料仅作开发回归，不构成独立泛化证明/用户确认/签认/内容合规证据。

## 14. V09 统一 VoiceSession 运行时与离线贯通演示

### 定位、复用与不做内容决策

- `voice_session.VoiceSession` 组合既有已验边界：可选 V07 `DuplexEchoSuppressor` → 16 kHz PCM 分帧/V03 `VoiceInputPipeline`（能量 VAD + `AsrSession` + 可替换 `StreamingAsrTransport`）→ 临时/最终 `AsrResult` 工程事件；上游显式调用增量 TTS 接口 → V02 `PlaybackEngine`（`open_turn`/`append_segment`/`end_input`）→ 实际输出消费 → 段/轮回执与 V08 `LipSyncProcessor` 口型事件；可选 V03 `BargeInController` 仅按显式绑定的 `input_generation ↔ playback_id` 在确认起说时打断，随后可由上游新开播放代次恢复。V09 不改 V01–V08 默认行为/能力门控，也不修改既有真实 R/H 文件。
- **不自动路由转写**：ASR partial/final 只作为 `transcript` 事件报告给 A；V09 不会把转写文本自动送去 TTS，不生成/改写文本，不判断角色/行为/人设/情绪/对话策略/内容或动作。上游提交什么增量文本段，V09 就只按段交给所注入的 TTS 传输和播放引擎。
- **只报告工程事件，但 `to_dict()` 不是自动脱敏**：`VoiceSessionEvent.type ∈ {vad, barge_in, transcript, segment_receipt, turn_receipt, lip, error}`；不包含原始 PCM、凭据、输出路径或上游提交的 TTS 文本（`transcript` 的 `text` 仅来自注入 ASR 的临时/最终结果）。**`event.to_dict()` 仅供工程检查/消费，不是可直接对外安全脱敏的载荷**：它可能含 `transcript.text`（临时/最终转写）、业务/内部 ID（`session_id`/`scope_id`/`turn_id`/`segment_id`/`utterance_id`/`recognition_generation`/`playback_id`/`binding_generation`）以及 `reason`/`error_code`；落盘、日志或上报前必须由调用方筛选字段并按需要脱敏/截断。`events` 保留最近 `max_events` 条（默认 2048，超出计数），`drain_events()` 读取未读队列；回调异常与回调内重入修改会被隔离/拒绝并计数。

### 对 A 上游的统一接口

```python
from voice_session import VoiceSession
# 注入可替换 ASR / TTS 传输；离线演示用 ScriptedAsrTransport + SimulatedTransport。
# V09 不提供/不转发 call-time credential 或在线认证通路；仅传入真实适配器不足以在线调用，
# 不得据此暗示可在线使用。V09 本身不读凭据、不联网、不自动打开设备：
#   DashScopeRealtimeTransport(...)    # 固定北京 qwen3-tts-flash-realtime / Momo；凭据/接入由调用方另行处理
#   DashScopeAsrRealtimeTransport(...) # 固定北京 qwen3-asr-flash-realtime；在线认证/握手仍未验证
session = VoiceSession(
    asr_transport=asr_transport,          # V05 StreamingAsrTransport
    tts_transport=tts_transport,          # V01 PlaybackTransport（需支持 V02 增量接口）
    sink=None,                            # None→DeterministicSilentSink(24k)；也可传 V06 MacOSNativeAudioOutput
    output_format=None,
    vad_config=vad_config, asr_config=asr_config,
    input_turn_id="input-turn", session_id="a-session", scope_id="a-scope",
    character_id="character-id",
    voice_enabled=False, lip_capable=False, # 默认显式关闭 opt-in；演示/需要时显式传 True
    echo_enabled=False,                   # 默认关；注入已启用 echo_processor 也必须显式 echo_enabled=True
    barge_in_enabled=False,               # 默认关；显式启用并 arm
    # 可复用外部 LipSyncProcessor，但已启用处理器需同时显式 voice_enabled=True 且 lip_capable=True
    # 可配置 max_events/max_lipsync_history/max_segment_receipts/max_turn_receipts/
    # max_asr_results/max_input_chunk_bytes/max_reference_frames 等上限
)
```

| 接口 | 行为 |
| --- | --- |
| `feed_input_pcm(pcm, *, reference_pcm=None, reference_present=True)` | 任意分块 16 kHz mono PCM16LE 输入；单次字节数在复制/分帧前检查 `max_input_chunk_bytes`（默认 1 MiB），超限产生 `error: input_chunk_too_large` 并拒绝且不改变 VAD/ASR 状态。V09 始终以 10 ms PCM 分帧器承接麦克风字节，任意字节分块及开关回声切换都不会丢半帧或破坏 PCM16 字节序/帧对齐：未满一帧的字节保留到后续输入/`finish_input`，完成时按当时回声门控处理（可选回声启用时经 V07 处理；参考 PCM 可先 `push_reference_pcm` 入有界队列，队列上限 `max_reference_frames=256`；不足/缺参考由 V07 旁路）；经 VAD → 可替换 ASR，返回本次产生的工程事件列表。`voice_enabled=False`（默认）时拒绝输入并产生 `error: voice_disabled`。 |
| `push_reference_pcm(pcm)` / `finish_input()` / `begin_input_turn(turn_id)` | 推入 16 kHz 参考音频帧（要求会话显式 `echo_enabled=True` 且回声处理器已启用；否则 `echo_unavailable`；`finish_input` 后拒绝并产生 `error: input_finished`，状态不变）；队列/奇数字节残帧预检原子：超限拒绝不会先入部分帧，也不会改变已排队帧或半帧残留字节。换代/播放终止/取消/禁用/输入结束/换输入轮会清空参考队列与半帧（`reference_frames_dropped`/`reference_partial_bytes_dropped` 可观察），但不丢麦克风输入分帧器中未完成的 PCM 字节（输入轮切换/取消输入/撤权等重置输入状态时按旧输入作废）。结束输入会冲刷输入分帧器残帧并触发尾静音/ASR 句末；切换输入业务 `turn_id` 并清除旧 VAD/前滚/回声参考/旧打断绑定。`finish_input` 后继续 feed 明确拒绝。 |
| `start_text_turn(turn_id=None, *, arm_barge_in=False)` | 上游显式开一个增量 TTS 播放轮次，返回 `PlaybackHandle`（代次 `playback_id` 单调递增；同一业务 `turn_id` 可安全复用）；`active_playback_handle` 原样返回同一个 returned 对象（`is` 真），不会按字段重建新对象。`arm_barge_in=True` 时同时显式绑定当前输入代次到新 `playback_id`。 |
| `append_text_segment(text, segment_id=None, *, handle=None)` / `end_text_input(*, handle=None)` | 上游显式提交增量文本段；只追加、不改写文本；**强所有权校验**：只接受 `start_text_turn` 返回并由 `active_playback_handle` 原样返回的同一对象，错传其他 VoiceSession（即使 `session_id`/`scope_id` 与 `(playback_id, turn_id)` 完全相同）、旧轮次句柄、或每次新生成的 `playback_engine.active_handle` 均以 `StalePlaybackError` 拒绝并记 `error: stale_playback`，不改变当前段/封口/引擎状态；错序/重复段 ID/封口后追加/积压上限抛既有 V02 异常并产生 `error` 事件而不破坏新代次；`end_text_input` 幂等封口。`SimulatedTransport` 的离线事件由调用方用 `tts_transport.deliver_all()/deliver_next()` 投递；真实传输在事件/轮询到达时驱动。 |
| `advance(ms)` / `poll()` | 统一可控时钟：按 `block_ms=10` 步进，同时推进 `PlaybackEngine`/sink 播放时钟与 `AsrSession` 超时时钟（无活跃播放时也推进虚拟时钟）；单次 `advance` 上限 `MAX_ADVANCE_MS=60000`，超限产生 `error: clock_advance_limit` 并拒绝，负/非整数拒绝；不后台计时、不联网、不打开设备。 |
| `arm_barge_in()` / `disarm_barge_in()` / `set_barge_in_enabled(enabled)` | 显式绑定/解绑当前输入代次 ↔ 当前活动 `playback_id`；`barge_in_enabled=False` 时即使 arm，VAD 确认起说也只产生 `barge_in ignored/disabled`，不打断。打断后旧绑定变为已触发/失效，新播放轮次需重新绑定（`start_text_turn(..., arm_barge_in=True)` 或显式 `arm_barge_in()`）。 |
| `cancel_playback(reason, *, handle=None)` / `interrupt_playback(reason, *, handle=None)` / `cancel_input(reason)` | 前两者无 `handle` 时显式操作当前活动轮次（兼容既有语义）；提供 `handle` 时仅接受当前活动且 `is` 同一的 owned 句柄，错传/旧句柄返回 `False` 并记 `error: stale_playback`，不取消/打断当前活动轮次也不改变其段/封口。有效取消/打断产生对应 `turn_receipt`（`cancelled`/`interrupted`）与 `lip reset` 归零、清空参考状态/释放活动缓冲队列。`cancel_input` 取消 ASR、清除当前 VAD/前滚/参考半帧并解除旧 barge-in 绑定（下一次起说不会误伤仍在播放的轮次）。 |
| `set_voice_enabled(enabled)` / `set_lip_capable(enabled)` / `set_character(character_id, *, lip_capable=None)` / `set_echo_enabled(enabled)` | 显式能力/角色/回声门控；**构造默认 `voice_enabled=False`、`lip_capable=False`、`echo_enabled=False`、`barge_in_enabled=False`**（显式 opt-in；V08 原 API 默认保持不变）。`set_echo_enabled` 重复设置同一值幂等：不清空参考队列、不重建输入分帧器、不丢待处理麦克风半帧；实际无回声→开/开→无回声切换只改变后续输入的处理门控并清空参考状态，保留麦克风分帧器未完成字节与 PCM16 对齐（切换在下一个完整 10 ms 帧边界生效）。关闭 Voice 会取消活动 ASR、禁用打断、清空输入参考状态并让 V08 处理器立即归零/释放；关闭口型能力或切换角色清空 V08 旧时间轴/绑定并产生 `lip reset`，下一播放轮次需重新绑定；重新启用后默认需新的播放轮次才重新产生口型。外部注入已启用 `LipSyncProcessor` 而会话 flags 未同时显式 True 会在构造时 `ValueError` 拒绝，运行期 wrapper 仍以会话门控为准（外部处理器无法越过 `voice_enabled=False`/`lip_capable=False` 输出非零口型）；已启用 `echo_processor` 而 `echo_enabled=False` 也构造拒绝。**文字播放与输入门控区别**：默认 `voice_enabled=False` 仅拒绝麦克风/参考输入（`error: voice_disabled`），上游显式文本仍可 TTS 播放与取得回执，但口型保持关闭（`lip_capable`/`voice_enabled`/关闭后均不报有效口型）。 |
| `revoke(reason)` / `close()` | `revoke` 立即撤销 Voice/口型/打断能力、取消活动播放与 ASR、清空参考队列/禁用回声/撤销 V08 并保持事件/回执可供检查；之后 feed/提交文本/控制/能力修改调用抛 `VoiceSessionError(code="revoked")`（重复 `revoke` 幂等；空闲 `advance(ms)`/`poll()` 仍可用于推进时钟/丢弃迟到事件但不产生新工程事件）。`revoke` 不自动关闭传输；调用方需显式 `close()` 释放。`close()` 幂等关闭 ASR/输入管线、TTS 引擎/sink、可选回声与 V08 处理器，取消残留活动并释放全部资源；关闭后迟到传输回调不再产生事件/回执，继续调用抛 `VoiceSessionError(code="closed")`；关闭后 `voice_enabled`/`lip_capable` 及诊断中的有效口型/回声能力均报告 false。`diagnostics()["close_errors"]` 记录关闭阶段的异常计数（即使某项清理失败也继续尽量释放并标记 closed）。 |
| `current_mouth` / `lip_timeline_points` / `export_lip_timeline()` / `export_lip_fixture(fps=30)` / `segment_receipts` / `turn_receipts` / `lipsync_timeline` / `asr_results` / `diagnostics()` | 读取 V08 实时口型与可导出的版本化时间轴/夹具（完整且未截断时）以及有界的 V02 回执、原始 lipsync 历史、ASR 结果历史与脱敏诊断（会话/时钟/队列/门控/回声/打断/口型/ASR/播放/截断计数，不含原始音频、凭据或提交文本）。 |

### 生命周期、代次隔离与资源边界

- **句柄所有权/生成与回收**：每次 `start_text_turn` 返回的 `PlaybackHandle` 对象被 V09 唯一持有；`active_playback_handle` 始终原样返回该对象，`append_text_segment`/`end_text_input`/带 `handle` 的 `cancel_playback`/`interrupt_playback` 只以对象身份（`is`）校验所有权，不按值比较，也不接受 `PlaybackEngine.active_handle` 每次新生成的对象。两个独立 `VoiceSession` 即使使用相同 `session_id`/`scope_id`/业务 `turn_id` 且 `PlaybackHandle` 值相等，也互不承认对方句柄；旧轮次句柄/旧 transport 迟到 `audio/end/error`/旧 ASR generation 迟到事件/旧 barge-in binding 均被拒绝，不会污染新轮次或新会话。关闭一个会话不影响另一个。
- **口型与终止归零**：V08 处理器只接收播放引擎实际消费的 PCM/块时钟（非收包进度、非未播队列），`lip` 事件随消费产生；完成/打断/取消/失败/撤销/关闭/能力关闭均在终态产生 `lip reset` 零值；`current_mouth=0.0`。V08 能力门控（`voice_enabled && lip_capable && enabled && 绑定`）保持不变；VoiceSession 默认不启用 Voice/口型，演示与需要口型的测试显式传 `voice_enabled=True`/`lip_capable=True`；外部注入处理器仍受 VoiceSession wrapper 门控约束，能力关闭/角色切换后清空旧口型数据并要求新播放绑定；会话关闭后不再报告能力可用。
- **有界历史/积压与超时**：V09 构造可配置 `max_events`（默认 2048）、`max_lipsync_history`（2048）、`max_segment_receipts`（1024）、`max_turn_receipts`（256）、`max_asr_results`（512）、`max_input_chunk_bytes`（1 MiB）、`max_reference_frames`（256）；V02/V03 对应新增可选历史上限默认 `None`（V01–V08 独立使用行为/默认 API 保持原样），V09 始终传入有限值并保留最新终态对象/回执。`diagnostics()["histories"]` 与 `playback`/`asr` 字段给出 retained/truncated/limit 或 emitted/terminal 总数；截断只丢最旧历史，不改变时钟、唯一终态、迟到事件隔离及计数。V02 播放缓冲/首音/停滞/输入空闲超时、增量段数/文本上限、V03 识别并发/等待队列/句末超时、V09 输入单块/参考队列/事件日志/单次 `advance` 上限均可配置并产生 `error` 事件 + 终态回执（失败/取消）；超时/传输错误后不自动重试/切 Provider，另一轮可新开恢复。
- **固定配置校验与凭据边界**：若注入的传输暴露 `model`/`voice`/`service`/`endpoint`/`sample_rate` 属性，V09 要求 TTS 为北京 `dashscope-cn-beijing` / `qwen3-tts-flash-realtime` / `Momo` / 固定北京实时端点，ASR 模型为 `qwen3-asr-flash-realtime` / 固定端点 / 16 kHz；不匹配构造时即 `ValueError` 拒绝。离线 `SimulatedTransport`/`ScriptedAsrTransport` 无这些属性，按模拟器运行。**V09 没有给真实适配器传递 call-time credential / `transport_credential` 的通路，也未实现真实在线认证/连接**；仅把真实适配器注入 VoiceSession 不等于可在线调用，真实 TTS/ASR 的认证、凭据注入、连接与协议联调仍未在 V09 验证（V05 ASR 北京实连 401，见第 10/18 节）。V09 不读取、不保存、不打印任何 API Key/环境变量，不自动启用或联网，未新增在线功能。

### 离线演示与复验命令

```bash
# 纯 Python 无声路径 + V06 原生 helper 离线无声路径（合成输入/脚本 ASR/模拟 TTS/可选回声/打断恢复）
python3 spikes/voice/build_native_audio.py
# --offline-only 与 --require-native 互斥；--require-native 缺 helper/失败退出 3
python3 spikes/voice/demo_v09_voice_session.py --require-native --json
python3 spikes/voice/demo_v09_voice_session.py --offline-only --json
# V09 专项与全量（-W error；subshell 避免 cd 改变后续命令工作目录）
(cd spikes/voice && python3 -W error -m unittest test_voice_session.py -v)
python3 -W error -m unittest discover -s spikes/voice -p 'test_*.py' -v
```

CLI `--json` 顶层报告结构为 `{"schema":"v09.voice-session-demo-report.v1","pure_python":{...},"native":{...或null}}`；其中 `pure_python`/`native` 各自路径摘要的 `schema` 为 `v09.voice-session-demo.v1`（不要混淆顶层与路径内层 schema）。`--offline-only` 与 `--require-native` **互斥**（同时传由 argparse 直接以退出码 2 拒绝，不会运行/报成功）；`--require-native` 且 helper 缺失/失败明确退出 3。演示验证使用显式 `_require()` 检查而非 `assert`，因此 `python -O` 下不会跳过校验而误报通过。筛选后的合成摘要（路径/凭据/原始音频均不写入；转录文本为固定合成占位；不把任意 `event.to_dict()` 当作脱敏载荷）包含：显式 opt-in 与关闭后能力状态 → 合成输入 → 可选回声帧统计 → VAD/脚本 ASR partial/final → 上游显式增量文本（`SimulatedTransport`）→ V02 段/轮回执与 V08 口型（含实际消费帧数与末态 0）→ 插话打断、同一业务 `turn_id` 新代次恢复与旧代次迟到事件丢弃 → 有界历史/截断与 `close_errors` → 资源关闭/原生 helper 清理指标。证据保存在 gitignored `spikes/voice/.build_v06/v09-dsh/`（例如 `v09_demo.json`）。

## 15. V10 严格 10 ms 同步双向运行（在 V09 VoiceSession 上增量）

### 定位、复用与显式 opt-in

- `duplex_voice.DuplexVoiceSession` 继承 V09 `VoiceSession`，复用其 V02 播放引擎、V05/V03 输入/VAD/ASR 管线、可选 V07 `DuplexEchoSuppressor`、V08 `LipSyncProcessor`、V03 `BargeInController`、事件/回执/历史与 V04 `resample_24k_to_16k` 重采样；不新建一套引擎，不改变 V01–V09 默认 API/默认行为/能力门控/固定 TTS/ASR 配置。仅提供离线语音工程能力，不生成/改写文本、不自动把转写送去 TTS、不做角色/对话/内容/情绪/动作决策。
- 只有显式实例化 `DuplexVoiceSession` 才进入 V10 严格同步模式；`render_backend="python"`（默认，纯 Python `RenderedSilentSink`）或 `"native"`（V06 `MacOSNativeAudioOutput` 离线 manual rendering，需要 `helper_path` 或默认 `.build_v06/macos_audio_renderer`）。V09 的 `voice_enabled=False`、`lip_capable=False`、`echo_enabled=False`、`barge_in_enabled=False` 默认保持不变，需显式 opt-in；`echo_enabled=True` 才启用 V07 抑制，`False` 时仍捕获/重采样参考并计数，但麦克风帧直接旁路到 VAD/ASR（作为无抑制对照）。
- V10 自有 sink 和渲染 observer，强制输出 24 kHz 单声道 PCM16LE、输入 16 kHz 单声道 PCM16LE、每步 10 ms；构造时拒绝额外传入 `sink`/`echo_processor`、`block_ms != 10`、输出/输入格式不匹配、`helper_path` 用于纯 Python 后端，以及 `max_input_chunk_bytes < 320`（含非整数/bool），避免绕过严格帧长限制或真实渲染参考接线。

### 严格步进接口与同步规则

| 接口 | 行为 |
| --- | --- |
| `step(mic_pcm) -> List[VoiceSessionEvent]` | **唯一**驱动播放渲染与同步输入时钟的入口。`mic_pcm` 必须是恰好一个 16 kHz 单声道 PCM16LE 10 ms 帧（160 样本 / 320 字节；`bytes`/`bytearray`/`memoryview`），代表调用方提供的合成近端/混合麦克风 PCM；不接受参考参数。每步严格执行：① 先在复制/渲染前校验 `mic_pcm` 类型与 320 字节，失配抛 `TypeError`/`VoiceSessionError("duplex_input_frame_size")` 并记 `error`，不推进任何时钟/参考/输入状态（属可修复参数错误，不终止会话）；② 调用 V02 引擎推进 10 ms，自有 sink 实际渲染 24 kHz 完整 tick，observer 捕获本步渲染块（源 PCM 后按实际欠载/非整尾块/暂停补零，共 240 帧 / 480 字节）；③ 校验本步块数有界、帧数/字节/源帧以及**每块样本时间必须为非负整数且 `after=before+frames`、跨块/跨帧严格连续**（缺失/None/bool/负数/跳变均不得跳过校验）；④ 内部调用 `resample_24k_to_16k` 得恰好 160 帧 / 320 字节本步参考；⑤ 若显式 `echo_enabled=True`，检查 `_echo_usable()` 有效后用本步参考处理本步麦克风帧（`reference_present=True`，当前 echo generation），若显式启用却因关闭/禁用/换代失败等不可用必须 fail-closed 抛 `duplex_echo_unavailable`，**绝不静默旁路给 VAD/ASR**；仅显式 `echo_enabled=False`（无抑制对照）才旁路；⑥ 回声成功后才推进 V05/V03 10 ms 时钟并校验 `engine.now_ms == asr.now_ms == (input_steps+drain_ticks)*10`；⑦ 送入 V03/V05 输入管线产生 VAD/ASR/打断/口型/回执事件并返回本步新增工程事件。任何致命失败（渲染/样本时间/参考重采样/时钟不一致/回声异常/输入管线异常/显式回声不可用）都会 **fail-closed**：记录稳定 `failure_code`/`failure_reason` 与 `error` 事件，不推进 ASR 时钟或触发正常转写，通过 `close()` 取消活动播放/回执、取消并在不产生正常 final 的情况下终止 ASR、`lip reset` 归零、关闭 VAD/ASR 管线、回声/口型/打断与 sink/helper（原生清理指标可见），会话 `closed=True`、`terminated=True`；之后 `step`/`drain`/文本提交/控制/能力修改等新工作均以同一稳定错误码拒绝，`close()` 幂等，诊断仍可读，需新开会话恢复。 |
| `advance(ms)` / `poll()` / `feed_input_pcm(...)` / `push_reference_pcm(...)` | **互斥拒绝**：在 V10 模式下这些原 V09 驱动/手动参考入口均抛 `VoiceSessionError("duplex_mode_active")` 并记 `error`，不推进时钟/渲染/输入/参考状态；严格输入 `step` 与 `finish_input()` 后的输出排空 `drain(ms)` 是唯一同步驱动入口，不能重复驱动或用调用方参考绕过实际渲染。 |
| `pause_output()` / `resume_output()` | 控制自有 sink 暂停/恢复；暂停期间 tick 仍实际渲染并捕获完整 10 ms 静音块（240 帧全零，作为真实参考），不消费源 PCM、不产生 `lip` audio 事件；恢复后继续消费实际源帧，所有计数/时钟连续。 |
| `finish_input()` / `drain(ms)` / 控制与能力接口 | `finish_input()` 作输入结束收尾（冲刷 V03/V05 输入管线残帧并触发 ASR 句末，不推进时钟/不渲染）；之后输入 `step` 仍拒绝 `input_finished`，但可显式调用 **`drain(ms)`**（仅允许 `finish_input()` 后；否则 `duplex_drain_input_open`）：`ms` 必须是 10 的正整数倍且 `≤60000`；每个 10 ms tick 只实际渲染/捕获输出并校验样本时间/块数，然后推进 V03/V05/ASR 时钟与 `transport.poll`/final 超时、回执/口型事件，**不接受麦克风输入、不重采样/不入队新参考、不调用回声或喂 VAD/ASR**；`rendered_24k_frames_total`/源帧/填充帧继续累计，`reference_16k_frames_total`/echo 计数保持不变，`engine_now_ms==asr_now_ms==(steps+drain_ticks)*10` 保持统一。等待 final 的 ASR 可由 `drain` 的 poll 收到正常 final 或按既有 `final_timeout_ms` 失败/超时，不再死等；`finish_input()` 后新提交的纯输出 TTS 轮次也可由 `drain` 驱动完成；`step`/`drain` 参数错误不推进状态，`drain` 内渲染/管线/时钟失败同样 fail-closed。`start_text_turn`/`append_text_segment`/`end_text_input`/`arm_barge_in`/`disarm_barge_in`/`set_barge_in_enabled`/`cancel_playback`/`interrupt_playback`/`cancel_input`/`set_voice_enabled`/`set_lip_capable`/`set_character`/`set_echo_enabled`/`revoke`/`close` 沿用 V09 语义；`set_echo_enabled` 仅影响后续 `step` 的 V07 门控，不改变已捕获参考/时钟规则。 |
| `duplex_diagnostics()` / `diagnostics()["duplex"]` | 返回 `schema="v10.duplex-voice.diagnostics.v1"` 的脱敏工程计数：后端、tick 常量、`max_input_chunk_bytes`、`steps_completed`/`drain_ticks_completed`/`total_ticks_completed`、`rendered_24k_frames_total`、`reference_16k_frames_total`、源帧/填充帧/暂停 tick、`last_step`/`last_drain_tick` 标量计数、`failed`/`failure_code`/`failure_reason`/`terminated`/`closed`、拒绝计数、统一时钟字段（`unified`/`engine_now_ms`/`asr_now_ms`/`steps_clock_ms`/`input_steps_clock_ms`/`drain_ticks_clock_ms`/`rendered_24k_clock_ms`/`reference_16k_clock_ms`/`expected_render_sample_time`）、V07 `requested_enabled`/`effective_enabled`/代次/processed/bypass/modes/error、`drain` 待处理状态（`input_finished`/`pending_active_playback`/`pending_asr_active`/`pending_asr_queued`）、sink 安全指标（原生含 selected native metrics 与关闭清理摘要；不含 helper 路径/原始音频/凭据/提交文本）。致命失败关闭后诊断仍可读；`_rendered_blocks` 仅在单步内使用且步后清空，持久历史仍受 V09 上限约束。 |

### 参考来源、离线夹具与安全边界

- **参考必须来自本步真实渲染输出**：纯 Python `RenderedSilentSink` 在 V08 可暂停 sink 基础上按与 V06 `rendered_observer` 相同契约输出实际完整渲染 tick：本步实际消费源帧在前、欠载/非整尾块/暂停补零在后；原生后端使用 V06 `rendered_observer` 的完整校验渲染块。24 kHz→16 kHz 只由运行时内部完成，每次 240→160 帧精确计数，不读取 TTS 待播/未来队列、不使用理想源、不接受手动参考。暂停时队列中仍有未来源 PCM，但真实渲染参考为全零，因此合成回声不会被错误抵消（有回归验证 VAD/打断仍可被实际回声触发，证明没有偷用未来数据）。渲染块样本时间必须存在且跨块/跨帧连续；显式 echo 启用但不可用必须致命终止且不旁路输入；任何致命失败均真正清理并拒绝新工作、稳定报错且不推进 ASR 触发正常转写。
- **离线夹具**（评估/演示用，位于 `duplex_fixture.py`，不是运行时参考路径）：复用 V07 `SyntheticEchoChannel` 合成确定性非零宽带远端（`synthetic_voice_pcm`）与独立种子/包络近端；`make_default_echo_channel` 使用延迟 11.3 ms、增益 0.45、两径 `(0,1),(6.7,0.12)`、噪声 0.003；`plan_rendered_24k_ticks` 按已知源/暂停/停止/欠载/非整尾块计划每 10 ms 实际渲染 24 kHz 块；`place_16k_pcm_ticks` 放置 16 kHz 独立近端；`OfflineDuplexFixture` 预计算调用方提供的混合麦克风帧。运行时仍独立从自己的 sink observer 捕获参考，夹具预计算不被传入运行时。
- **口型/回执边界**：V02/V08 仍只按实际消费源 PCM 产生 `segment_receipt`/`turn_receipt`/`lip audio`；暂停/欠载/静音填充不计入消费帧、只产生既有欠载/释放语义，完成/打断/取消/关闭均 `lip reset`/终态归零（`current_mouth=0.0`）。V09 的句柄对象所有权、跨会话/代次隔离、固定配置校验、事件回调只读与有界历史/缓冲限制保持不变。

### 对 A 上游的对接示例

```python
from duplex_voice import DuplexVoiceSession
from duplex_fixture import (OfflineDuplexFixture, make_default_echo_channel,
                            plan_rendered_24k_ticks)
from echo_eval import synthetic_voice_pcm
from native_scene import V06_VAD_CONFIG
from simulated_transport import SimulatedTransport
from streaming_asr import AsrConfig, AsrScript, ScriptedAsrTransport

remote_24k = synthetic_voice_pcm(240 * 20, sample_rate=24000, seed=1, amp=0.35)
planned = plan_rendered_24k_ticks(remote_24k, total_ticks=20)
fixture = OfflineDuplexFixture(
    rendered_24k_ticks=planned,
    channel=make_default_echo_channel(seed=2),
)
asr = ScriptedAsrTransport([AsrScript(final="SYNTHETIC_PLACEHOLDER")], auto_emit=True)
tts = SimulatedTransport(
    chunk_ms=20, plan_on_start=True,
    audio_factory=lambda segment, out_fmt: remote_24k,
)
session = DuplexVoiceSession(
    asr_transport=asr, tts_transport=tts,
    render_backend="python",      # 或 "native" + helper_path=...
    echo_enabled=True,            # 显式启用 V07；False 为无抑制对照
    voice_enabled=True, lip_capable=True, barge_in_enabled=True,
    vad_config=V06_VAD_CONFIG, asr_config=AsrConfig(final_timeout_ms=None),
    input_turn_id="input-turn", session_id="a-session", scope_id="a-scope",
)
session.start_text_turn("business-turn", arm_barge_in=True)
session.append_text_segment("SYNTHETIC_PLACEHOLDER", "seg-1")
tts.deliver_all()
session.end_text_input()
events = []
for frame in fixture.mic_ticks:          # 调用方提供合成近端/混合 PCM
    events.extend(session.step(frame))   # 每步严格 10 ms：先渲染后处理
session.finish_input()                   # 输入结束；step 关闭，drain 可用
session.start_text_turn("follow-up")    # finish_input 后仍可提交纯输出轮次
session.append_text_segment("SYNTHETIC_FOLLOWUP", "follow-up-1")
tts.deliver_all()
session.end_text_input()
events.extend(session.drain(200))        # 仅渲染/排空：无新输入、无新参考
session.close()
```

完整可运行的量化场景（近端独立流、延迟衰减通道、无抑制对照、双讲打断、同业务 ID 换代恢复）见 `demo_v10_duplex.py`；真实原生路径把 `render_backend` 改为 `"native"` 并按需传 `helper_path`。

### CLI、命令与本次量化结果

```bash
python3 spikes/voice/build_native_audio.py      # 仅强制原生路径/原生回归前需要
python3 spikes/voice/demo_v10_duplex.py --offline-only --json
python3 spikes/voice/demo_v10_duplex.py --require-native --json
mkdir -p spikes/voice/.build_v06/v10-dsh
python3 spikes/voice/demo_v10_duplex.py --offline-only --json > spikes/voice/.build_v06/v10-dsh/v10_pure_demo.json
python3 spikes/voice/demo_v10_duplex.py --require-native --json > spikes/voice/.build_v06/v10-dsh/v10_native_demo.json
(cd spikes/voice && python3 -W error -m unittest test_duplex_voice.py -v)       # V10 专项
(cd spikes/voice && python3 -W error -m unittest test_voice_session.py -v)     # V09 回归
python3 -W error -m unittest discover -s spikes/voice -p 'test_*.py' -v
```

CLI `--json` 顶层报告 schema 为 `v10.duplex-demo-report.v1`（字段 `ok`/`backend`/`error`/`summary`），`summary` 内层 schema 为 `v10.duplex-demo.v1`。默认及 `--offline-only` 运行纯 Python 渲染路径；`--require-native` 运行强制 V06 原生离线渲染路径且与 `--offline-only` 互斥（同时传 argparse 退出 2）；`--require-native` 缺 helper/不可用/门限失败时报告 `ok=false`、`summary=null`、退出 3，不假称通过；`--helper-path` 仅能与 `--require-native` 同用。演示验证使用显式 `_require()` 而非 `assert`，`python -O` 下仍生效。摘要只含合成计数/固定占位/清理指标，不含原始音频、路径、凭据、helper 路径/helper_info 或真实内容。

本次离线确定性演示（纯 Python 与 V06 原生路径结果一致，原生实测 0 LSB 波形误差、sampleTime 连续、清理无错；原始脱敏 JSON 证据见 `spikes/voice/.build_v06/v10-dsh/`）：

**对照口径说明**：无抑制与抑制的纯回声回放使用**同一份确定性预合成麦克风输入**（由同一计划渲染时间线和同一合成回声通道预生成），调用前输入帧完全相同。无抑制对照在 40 ms 首次误打断后实际播放渲染停止，但演示/夹具循环仍继续喂入剩余预合成输入帧；**误打断后继续输入不等于真实声学反馈**（已停止渲染不会产生这些后续回声），不能用误打断后的轨迹推导真实声学双讲/反馈。核心量化比较是**首次打断事件之前/是否发生首次误触发**（基线 40 ms 一次假打断 vs 抑制后纯回声全程不触发），以及双讲中首次真实打断延迟/次数；`summary["comparison_basis"]` 也显式记录该口径。

- **无抑制纯回声对照**（`echo_enabled=False`，远端 14040 帧 24k=585 ms 含 2 个暂停 tick、非整尾块 120 帧补零与欠载）：触发 `speech_start=2`、假 `barge_in interrupted=1`（首个在 40 ms，实际仅消费 960 帧即打断），并产生 1 个脚本 ASR final 工程事件——证明未抑制回声可误触发。
- **启用 V07 后纯回声**：`speech_start=0`、`barge_in=0`、`transcript=0`，播放完整 `completed`（消费 14040 帧 / 585 ms）；渲染 70 ticks=16800 帧，源帧 14040、填充/静音 2760（含暂停 2×240 与末块 120 补零），参考 16k 精确 70×160=11200 帧；`echo` 70 帧全部 `active`、无 error；口型峰值 >0（如纯路径 0.736545），最终 `reset` 0.0。
- **双讲真起说**：远端 60 ticks，独立近端 200 ms 于 300 ms 起说；V07 抑制回声后 VAD 在 340 ms 确认 `speech_start=1`，显式绑定 `barge_in interrupted=1`（打断播放代次 1，实际消费 8160 帧 / 340 ms，随后 30 ticks 渲染静音参考=7200 填充帧），同时产生 ASR partial/final 工程事件（合成固定占位，如 `SYNTHETIC_V10_NEAR_PARTIAL`/`SYNTHETIC_V10_NEAR_FINAL`）。
- **同业务 ID 换代恢复与旧事件/参考隔离**：恢复轮复用同一业务 `turn_id="v10-double-talk"`、新播放代次 2，旧句柄被 `StalePlaybackError` 拒绝，旧 transport 迟到 chunk 引擎 `dropped_events` 增加 1 且无新事件；V07 echo generation 由 2 升至 3，恢复 30 ticks 参考 4800 帧/渲染 7200 帧全部来自新渲染且无 `speech_start`/`barge_in`/`transcript`，恢复轮 `completed`（消费 7200 帧 / 300 ms），口型峰值 >0、终态 `reset` 0.0。全程两阶段 94 steps=940 ms，渲染 22560 帧、参考 15040 帧、源 15360 帧、填充 7200 帧，`engine_now_ms==asr_now_ms==steps_clock_ms=940`。
- **汇总**：整场演示 234 steps，渲染 24k 帧 56160、参考 16k 帧 37440，24→16k 与统一时钟每步精确无漂移；全部会话 `closed`、`close_errors=0`、原生 helper cleanup `helper_exited=true`/`exit_code=0`/`cleanup_errors=0`/`queue_empty=true`。

### V10 边界与未验证项

- **仅离线确定性工程原型**：V10 仅以合成 16/24 kHz PCM、脚本 ASR、模拟 TTS、合成因果回声通道与纯 Python/`AVAudioEngine` offline manual rendering 无声路径验证；没有真实麦克风/扬声器/声卡/硬件时钟/设备缓冲/热插拔、没有真实声学房间/非线性回声/AEC 对照、没有真实 ASR/TTS 在线调用（固定配置校验继承 V09；V05 北京实连 401 未打通），不联网、不读凭据、不打开设备、不录音、不自动播音；手动/调用方提供的 `mic_pcm` 必须是合成或离线输入，夹具不构成真实声学泛化证明。
- **严格步进、结束与失败语义**：仅支持 24 kHz 输出/16 kHz 输入/10 ms 单 tick，调用方每步必须提供恰好 320 字节（构造 `max_input_chunk_bytes` 也必须 `>=320`），不能任意分块、不能手动提供参考、不能用原 `advance`/`feed_input_pcm` 双重驱动；V10 模式单线程、无后台计时器、无实时低延迟保证。可修复的帧类型/长度、`finish_input` 前 `drain`、非法 `drain ms` 等参数错误不终止会话；其余致命失败（渲染/样本时间缺失非法或不连续/参考重采样/时钟不一致/回声异常/显式回声不可用/输入管线异常）真正 fail-closed：记录稳定 `failure_code`/`failure_reason`，不推进 ASR 触发正常转写，取消活动播放/回执、ASR 取消且无正常 final、`lip reset` 归零、清理 VAD/ASR/回声/口型/barge-in/sink/原生 helper，拒绝全部后续新工作并保持同一稳定错误码，`close()` 幂等且诊断/清理指标可读。`finish_input()` 后输入 `step` 关闭，必须用显式 `drain(ms)` 只渲染/排空（无新输入、不重采样/不积压参考、不喂 VAD/ASR；驱动剩余播放/后续纯输出提交/ASR poll 与 final 超时并保持统一时钟，`reference_16k_frames_total`/echo 计数不增长）；`drain` 内渲染/管线/时钟失败同样 fail-closed；`pause_output`/`resume_output` 为 sink 层模拟，原生离线渲染仍无硬件时钟。
- **Echo/口型/回执仍为原型**：V07 为 16 kHz 10 ms 帧线性回声估计/双讲冻结原型，不覆盖 >52 ms 路径、强混响/削波/非线性/真实房间变化；V08 口型是能量开合近似而非音素/viseme，暂停/欠载只按既有释放语义衰减并在终态归零；V03/V02 回执仍只按实际消费源帧；V10 不改写 A 的文本/对话/角色/内容决策，也不自动路由转写。原生路径需要本机构建 V06 helper；未构建/失败时 `--require-native` 明确失败退出 3，不静默回退冒充原生；证据保存在 gitignored `.build_v06/v10-dsh/`，不提交。

## 16. V11 不定长缓冲适配、显式时钟偏差与离线连续稳定性（在 V10 上增量）

### 定位、复用与显式 opt-in

- V11 的 `buffered_voice.BufferedVoiceSession` 是 V10 `DuplexVoiceSession` 上的显式 opt-in 轻量**适配层**，不另造播放/渲染/回声/VAD/ASR/回执/口型引擎：底层仍每 10 ms 严格调用一次 V10 `step(320 B)`，每步的真实 24k→16k 参考只来自本步实际渲染 observer；V11 不改写 V01–V10 API、默认行为、能力门控、固定 TTS/ASR 配置或内容/对话/角色策略。显式构造 `BufferedVoiceSession` 才进入缓冲/输出时钟模式；`render_backend="python"` 或 `"native"`（复用 V06 helper）与 V10 一致，`echo_enabled`/`voice_enabled`/`lip_capable`/`barge_in_enabled` 仍按显式 opt-in。
- V11 自身新增显式假设与参数：`input_clock_ppm`（整数，范围 ±10000 ppm，测试覆盖 ±200 与更大 ±2000；正号表示输入时钟更快/单位输出秒产生更多输入样本）、`startup_fill_samples`（默认 `min(320, max_queue_samples)`，即默认队列足够时 20 ms 启动水位）、`max_queue_samples`（默认 3200 样本的硬有界队列；构造时按 ppm 精确计算最坏相位产生一帧所需的整样本数，小于最小值的队列直接 `ValueError` 拒绝，避免永远整帧欠载且再也塞不进样本；例如 0 ppm 最小 160、+200 ppm 最小 162、-200 ppm 最小 161、+10000 ppm 最小 163）以及可选只读 `frame_observer(frame_320, metadata)`。V11 默认固定 ppm、不自动猜测漂移、不接受手动参考、不做内容决策；V12 显式 opt-in `adaptive_clock=True` 才启用因果自适应估计与动态缓冲控制（见第 17 节），关闭时行为与 V11 一致。

### 接口与语义

| 接口 | 行为 |
| --- | --- |
| `push_input(pcm)` / `feed_input(pcm)` | 接受任意 `bytes`/`bytearray`/`memoryview` 16 kHz mono PCM16LE 分块；空块、奇数字节、半帧只存 1 字节跨回调拼接、大块均正确重建整样本边界。先校验类型、voice/closed/revoked/failed/input_finished 与容量，再复制入队；超过 `max_queue_samples`（含 pending 字节与新块合并后的整样本数，且构造时保证该上限至少能容纳最坏相位一帧）**复制前原子拒绝** `VoiceSessionError("input_queue_overflow")` 并记 `error`，队列/pending/计数不变、无部分入队。返回本次新增整样本数；过程中无整帧丢弃/补零。 |
| `advance_output(ms)` | 独立整数毫秒输出时钟；`ms` 必须为非负严格整数且单次 `≤60000`（否则 `ValueError`/`clock_advance_limit` 不推进）。按整数余数累计（`remainder_ms=(remainder+ms)%10`）以 `10 ms` 为 tick，无累计舍入误差；未达启动水位前完成的 tick 记为 `startup_wait`（不渲染、不推进 V10 时钟/输入，余数保留，`startup_wait_calls/ticks/ms` 可核算）；启动后每个 10 ms tick 产生一个完整 320 字节应用帧送入 V10 `step`。启动水位为零且输入不足时允许即时欠载零帧（`underrun` 单独计数，不算时钟校正）。 |
| `finish_input()` | 结束输入：丢弃并计数 pending 奇尾字节（`dropped_incomplete_bytes_total`），将未满 10 ms 的输出时钟余数计入 `discarded_remainder_ms_total` 并清零（启动前/启动后/带奇数尾字节/重复 finish 均保持时钟守恒），逐帧按当前分数位置做**真实尾帧重采样 flush**（`tail_flush`/`tail_pad` 在对应 V10 `step` 成功后才提交退休与计数，失败帧输入仍留在队列并被显式计为失败/丢弃，不预先退休整批尾样本），再调用 V10 `finish_input()`；幂等（再次调用返回 `[]`，不重复计数）。结束后 `push_input`/`advance_output` 拒绝 `input_finished`，不再拼接任何旧样本。 |
| `drain(ms)` | 仅 `finish_input()` 后委托 V10 输出排空 `drain(ms)`（输出-only：只渲染/捕获/校验、推进播放/ASR poll/final 超时/口型/回执，不喂输入、不重采样/不新增参考、不调用 echo；V11 记录 `drain_calls`/`drain_ms_total`，`frames` 计数不增长）。未 finish 时透传 `duplex_drain_input_open`；`drain` 内致命失败同样清理并固定错误码。 |
| `cancel_input(reason)` / `begin_input_turn(turn_id)` | 委托 V10 对应动作（`cancel_input` 返回 V09 int 取消计数；`begin_input_turn` 返回事件列表）后清空队列/pending 并计数为 dropped，自增 `input_stream_generation`、重置重采样相位/`source_position_scaled`/代次 mapped 计数、重设启动水位（`started=False`/bypass 清零）并把未满 10 ms 输出时钟余数计入丢弃后清零；旧代次字节（含跨回调奇数字节）绝不与新一代首字节拼接；样本/字节/时钟守恒可核算。 |
| `set_voice_enabled(enabled)` | 显式适配层恢复点：真正关闭 Voice（V09 取消输入/清参考/口型关闭）同时清空 V11 队列、pending 奇字节与重采样相位、递增输入代次、重设启动水位并把时钟余数计入丢弃；禁用期间输入/输出均拒绝；重复开启/重复关闭幂等不改动已清理状态；重新开启后必须重新积累启动水位，旧输入不会送出。 |
| `revoke(reason)` / `close()` | 委托 V10 撤权/关闭后清空缓冲并计数 dropped，保证资源清理；关闭/撤权后新工作按 V10 稳定错误码拒绝；`revoke` 按 V09 语义幂等（重复 revoke 无操作，关闭后报 `closed`），`close()` 幂等；回调重入被 `callback_reentrant` 拒绝且不破坏外层状态。 |
| `frame_observer` 只读保护 | observer 在 V10 `step` 前调用（覆盖普通输出帧与尾帧），与 `on_event` 一样在回调期间同时置位适配层/V10 回调保护：任何 V11 修改入口（push/advance/finish/drain/cancel/begin_turn/set_voice/revoke/close 等）及委托的 V09/V10 修改方法（播放/分段/控制/设置/`drain_events`/可变处理器句柄）均被 `callback_reentrant` 拒绝，只读诊断/属性可读；observer 异常仍隔离计数，不触发状态修改。 |
| 原 V10 入口互斥 | `step`/`advance`/`poll`/`feed_input_pcm`/`push_reference_pcm` 均抛 `VoiceSessionError("buffer_mode_active")` 并记 error，不推进/不改变状态；禁止用原驱动/手动参考绕过 V11 时钟或实际渲染参考。其他控制/查询沿用 V10/V09（通过显式/委托接口），`__getattr__` 不暴露互斥入口或私有属性。 |
| `buffer_diagnostics()` / `diagnostics()["buffer"]` / `duplex_diagnostics()` | 返回 `v11.buffered-voice.diagnostics.v1` 脱敏计数：输入接受/退休/丢弃样本与字节、pending 奇字节、队列峰值/缓冲字节、输出时钟 requested/rendered/startup_wait/remainder/discarded/failed/unexecuted/drain、成功帧类别（mapped/underrun/tail_flush/tail_pad，仅 V10 `step` 成功后计入）、尝试/失败/未执行步计数（`attempted_total`、`rendered_total`、`failed_steps.by_kind`/`last_failed_frame`、`failed_ticks_total`/`unexecuted_ticks_total`）、尾帧 lazy 状态（`tail_flush_started/finished`、`tail_skipped_samples_total`）、失败清理丢弃样本/字节、插值样本量、`source_position_scaled`/`correction_scaled`/方向/`position_identity_ok`、样本守恒/字节守恒/输出分区/时钟守恒布尔值、失败码与 observer 错误/重入拒绝计数；不含原始音频/路径/凭据。V12 opt-in 追加 `resampler.position_advance_scaled_total`/`effective_clock_ppm` 与 `adaptive` 块（关闭时为 `enabled=false/mode=fixed_ppm`），并新增 `adaptive_diagnostics()`/`adaptive_progress_snapshot()`。`diagnostics()` 保留 V09/V10 原字段并附加 `buffer`；`session.diagnostics()["duplex"]`/V10 `duplex_diagnostics()` 继续可读。 |

### 时钟偏差、抖动与样本守恒口径

- **整数有理相位**：重采样源位置以 `V11_SAMPLE_POSITION_SCALE=1_000_000` 缩放；每输出一个 16 kHz 样本，`source_position_scaled += 1_000_000 + input_clock_ppm`（`input_clock_ppm=+200` 即每样本多前进 200/1e6，`-200` 少前进）。位置恒等式 `source_position_scaled == generation_mapped_output_samples * (1_000_000 + ppm)` 在诊断中校验，持续运行无累计浮点误差。
- **真实 PCM 插值而非只改计数**：每个 10 ms 输出帧逐样本由当前队列中实际源样本按分数位置线性插值（`s0 + round((s1-s0)*frac)`，16-bit 饱和），产生真实 320 字节帧交给 V10 `step`；无偏差时逐字节等于原始顺序 PCM（`interpolated=0`），有偏差时按方向真实拉伸/压缩采样位置。正偏差不会静默丢弃整帧/样本；负偏差不会补造伪样本冒充校正；超限/欠载/终尾补零分别计数且不混入校正量。
- **可核算等式**：`accepted_samples = retired + buffered + dropped_queued`；`accepted_bytes = accepted_samples*2 + pending_odd_bytes + dropped_incomplete_bytes`；`output_samples = mapped_output_samples + underrun_samples + tail_pad_samples`（全部只统计 V10 `step` 成功提交的帧）；`requested_output_ms = rendered_ms + startup_wait_ms + remainder_ms + discarded_remainder_ms + failed_step_ms + unexecuted_step_ms`；均以 `*_ok` 布尔值和计数暴露。多 tick `advance_output` 中途致命失败时已成功 tick 才计 rendered，失败 tick 计入 failed、后续未执行 tick 计入 unexecuted；失败/尾帧失败留下的未送出输入仍留在队列并被计入 dropped/失败清理，不预先退休成成功样本。超限拒绝不改变守恒量；取消/换代/关闭/禁用/fatal 丢弃计入 dropped；未校正基线在足够长 +200 ppm 输入下会先触达队列上限被原子拒绝，-200 ppm 下会先出现欠载零帧（测试停止于首次偏差事件对照校正稳定段）；这两类偏差事件均不冒充时钟校正。
- **有界抖动/水位与最小队列**：V11 默认不自动估计漂移；显式 `input_clock_ppm` + 上游启动水位与生产调度构成假设；V12 显式 `adaptive_clock=True` 时由 `adaptive_clock.py` 只读因果观测估计并动态调整 `effective_ppm`（见第 17 节），V11 固定模式字段与默认行为保持不变。构造时按 ppm 计算最坏相位一帧所需的最小整样本数，拒绝无法运行的 `max_queue_samples`（旧小上限测试扩到真实最小边界并补最小边界连续运行测试）；测试使用确定性有限到达抖动（如 ±2 样本模式）验证稳定段无欠载/溢出且水位有界；生产持续 `±2000 ppm` 也保持有界水位与相位恒等。上游若突发超过 `max_queue_samples` 会显式 `input_queue_overflow` 拒绝而非静默覆盖；若持续偏差配置错误（未校正）最终显式溢出或欠载，不静默漂移。

### 对 A 上游对接示例

```python
from buffered_voice import BufferedVoiceSession
from echo_eval import synthetic_voice_pcm
from native_scene import V06_VAD_CONFIG
from simulated_transport import SimulatedTransport
from streaming_asr import AsrConfig, AsrScript, ScriptedAsrTransport

remote = synthetic_voice_pcm(240 * 20, sample_rate=24000, seed=1, amp=0.35)
tts = SimulatedTransport(chunk_ms=20, plan_on_start=True,
                         audio_factory=lambda seg, fmt: remote)
asr = ScriptedAsrTransport([AsrScript(final="SYNTHETIC_PLACEHOLDER")],
                           auto_emit=True)
session = BufferedVoiceSession(
    asr_transport=asr, tts_transport=tts,
    render_backend="python",        # 或 "native" + helper_path=...
    echo_enabled=True,              # 显式 opt-in V07
    input_clock_ppm=200,            # 显式输入时钟偏差（+200 ppm）
    startup_fill_samples=320, max_queue_samples=3200,
    voice_enabled=True, lip_capable=True, barge_in_enabled=True,
    vad_config=V06_VAD_CONFIG, asr_config=AsrConfig(final_timeout_ms=None),
    input_turn_id="input-turn", session_id="a-session", scope_id="a-scope",
)
session.start_text_turn("business-turn", arm_barge_in=True)
session.append_text_segment("SYNTHETIC_PLACEHOLDER", "seg-1")
tts.deliver_all()
session.end_text_input()
events = []
for _ in range(10):
    session.push_input(b"\x00" * 319)   # 上游奇数字节/跨回调半帧分块
    session.push_input(b"\x01")
    events.extend(session.advance_output(10))
session.finish_input()               # 尾帧 flush/奇尾字节/余数核算
events.extend(session.drain(10))     # 仅输出排空
session.close()
```

完整可运行的双讲/回声/恢复短场景见 `demo_v11_buffered.py`（纯 Python 与强制 V06 原生路径）；连续墙钟稳定性见 `stability_v11.py`。

### CLI、命令与本次量化结果

```bash
python3 spikes/voice/build_native_audio.py
python3 spikes/voice/demo_v11_buffered.py --offline-only --json
python3 spikes/voice/demo_v11_buffered.py --require-native --json
python3 spikes/voice/stability_v11.py --seconds 2 --json
python3 spikes/voice/stability_v11.py --seconds 1800 --json   # 完整时长留待本线在干净最终提交上本地独立复验（尚未在本轮执行）
mkdir -p spikes/voice/.build_v06/v11-dsh
python3 spikes/voice/demo_v11_buffered.py --offline-only --json > spikes/voice/.build_v06/v11-dsh/v11_pure_demo.json
python3 spikes/voice/demo_v11_buffered.py --require-native --json > spikes/voice/.build_v06/v11-dsh/v11_native_demo.json
python3 spikes/voice/stability_v11.py --seconds 2 --json > spikes/voice/.build_v06/v11-dsh/v11_stability_short.json
(cd spikes/voice && python3 -W error -m unittest test_buffered_voice.py test_stability_v11.py -v)
```

- **V11 短演示**（`demo_v11_buffered.py`，纯 Python 与 V06 原生路径门限一致）：30 ticks 远端 + 10 ticks 恢复共 40 个 10 ms 应用帧；音频经任意奇数分块（1/3/17/63/101/257 字节）与每 tick 两组不规则整数 ms（如 3+7、4+6、2+8、5+5 ms）输出时钟驱动，无插值/欠载/尾补零。双讲阶段 100 ms 独立近端起说、140 ms 确认一次 `barge_in interrupted`（实际消费 3360 帧=14 ticks×240），240 ms 产生脚本 partial，280 ms 产生脚本 final（合成固定占位，仅工程管线验证）；同业务 `turn_id` 恢复轮 playback_id=2 完整 `completed`（消费 2400 帧=100 ms），无 `speech_start`/`barge_in`/`transcript`/error，口型峰值 >0、终态 reset 0.0。输入接受 6400 样本（12801 字节=6400×2+1 尾字节），1 个奇数尾字节丢弃并计入 `dropped_incomplete_bytes`，队列峰值 4800≤6000；结束 `finish_input` + `drain(10)` 后 V11 40 帧/6400 映射样本、V10 40 steps +1 drain=410 ms 统一时钟、渲染 24k 9840 帧（源 5760/填充 4080）、参考 16k 6400 帧、V07 echo 40 帧 `active`、generation 3；纯 Python 与原生路径均通过，原生实测 0 LSB 波形误差、sampleTime 连续、helper 清理 `cleanup_errors=0`/`exit=0`/`queue_empty=true`；摘要无原始音频/路径/凭据。
- **V11 稳定性短测**（`stability_v11.py --seconds 2 --json`，本机 macOS arm64 纯 Python 单进程真实单调墙钟）：`ok=true`、实际 elapsed 2.001713 s、处理 200 ticks（每 tick 真实执行 V11/V10 工作并按计划 10 ms 墙钟节拍，不是只睡眠/虚拟时长）、输入分块 2019 次、接受/退休样本 32326、队列峰值 322≤640、推入后水位 318–322、无溢出/欠载/丢弃；输出渲染 202 帧（200 advance +2 tail flush）→映射 32319 +尾补零 1=32320 样本，插值 32312/精确 7，校正 6,463,800 scaled（+200 ppm 方向 `faster_input_consume_more`）、位置恒等 true、样本/字节/输出分区/时钟守恒均 true；10 轮周期活动播放全部完成（10/10，active_at_end=false），真实 turn_receipt `completed` 计数与 `turns_started` 一致且 terminal/consumed_frames>0，50 个口型事件（40 audio/10 reset）、音频峰值 >0、final zero true、reset 覆盖全部完成轮次；通过条件显式检查 `complete_playback_receipts` 与 `lip_activity_valid`（不只信赖状态变量），VAD/ASR/错误均为 0（低于 VAD 阈值的循环合成非零输入；有界 ASR 替身无历史），传输无历史、最大活动段 1、`finish_input`+1 次 `drain(10)`+关闭后 cleanup_ok=true、所有 pass_conditions true；资源 maxrss 33248 KiB、CPU total 0.130777 s（利用率约 0.0653）。完整 1800 秒墙钟留待本线在干净最终提交上本地独立复验同一命令并留存脱敏 JSON（尚未在本轮执行，不声称已完成；此处不把 2 秒短测当作 1800 秒已验）。README 第 16 节对接示例已由 `test_stability_v11` 实际离线执行验证可运行且关闭无错。

### V11 边界与未验证项

- **离线确定性适配层，不是生产流媒体/重采样器**：V11 仅离线/调用方驱动的单线程适配层，启动/水位/时钟假定由调用方显式提供；主动 `input_clock_ppm` 范围 ±10000 ppm、单次输出时钟 `≤60000 ms`、输入队列/单块等有界策略限制；线性插值重采样不是带限/抗混叠高质量重采样器（±200 ppm 微小偏差下的近似），不会自动测量或估计真实设备时钟漂移；无后台线程、无实时调度/低延迟/多线程并发/锁竞争/真实设备时钟/声学回声/内容策略；`frame_observer` 在普通帧与尾帧均强制只读（与 on_event 同保护，委托修改入口/可变句柄/`drain_events` 均被 `callback_reentrant` 拒绝），observer 异常仅计数隔离；成功/失败/未执行/尾帧未送出样本按显式计数暴露，不统计失败步为完成；极端欠载/尾帧/超限策略不静默优雅降级。
- **稳定性 CLI 边界**：`stability_v11.py` 真实使用 `time.monotonic` 墙钟并逐步执行实际 V11/V10 渲染/重采样/播放轮次，但合成输入音量为低于 VAD 阈值的循环非零 PCM（避免昂贵真实 ASR/回声），echo 显式关闭（仍走 V10 纯 Python 实际渲染参考重采样路径），TTS/ASR 为有界无历史测试传输/替身，不是真实房间/设备/服务压测；短测仅验证单进程资源/样本收支/清理趋势，1800 秒长期资源上界与真实 OS 调度留待本线在干净最终提交上本地独立完整时长复验确认（尚未在本轮执行）。通过条件要求真实完整回合回执（state=completed/terminal/consumed_frames>0 且完成计数=开始轮次）与有效活动口型事件（audio 峰值>0、reset 覆盖完成轮次、终态归零），但 2 秒短测仍不能替代 1800 秒独立结论。报告只含脱敏工程字段，无原始音频/路径/凭据/主机用户数据；证据保存在 gitignored `.build_v06/v11-dsh/`，不提交。
- **V11 不改变既有默认**：V01–V10 默认 API/能力门控/固定 TTS/ASR 配置与 V10 严格 320 字节调用方式保持不变；V11 显式 opt-in 才进入不定长/输出时钟模式，不能把它当作真实设备双工/AEC/ASR/TTS 在线接入；所有测试均为合成数据/脚本控制，无联网/凭据/真实设备/自动播音/内容决策。

## 17. V12 自适应采样时钟偏差估计与动态缓冲控制（在 V11 上 opt-in）

### 定位、复用与显式 opt-in

- V12 在 V11 `BufferedVoiceSession` 上新增 `adaptive_clock.py`（`AdaptiveClockController`），只做离线、单线程、调用方驱动的**因果估计与动态缓冲控制**，不另造播放/渲染/回声/VAD/ASR/回执/口型引擎；底层仍复用 V10 实际渲染参考、V11 有界输入队列、整数毫秒输出时钟、整数缩放源位置 + 线性插值真实 PCM、欠载/终尾补零、超限原子拒绝、生命周期与故障清理。V01–V11 默认 API、能力门控、固定 TTS/ASR 配置、显式固定 `input_clock_ppm` 路径和 V11 稳定性默认报告字段/行为不变。
- 显式构造 `BufferedVoiceSession(..., adaptive_clock=True)` 才启用；`adaptive_clock` 必须是 `bool`（否则 `TypeError`），默认 `False`。`adaptive_clock=False` 时任何非默认 `adaptive_*` 参数即 `ValueError`。V11 模式仍可在诊断中看到显式关闭的 `adaptive.enabled=false/mode=fixed_ppm` 块与 `resampler.position_advance_scaled_total`/`effective_clock_ppm` 附加字段；`diagnostics()` 保留 V09/V10 原字段并附加 `buffer`。
- **真实 ppm 不传入控制器**：`AdaptiveClockController` 构造参数只有初始猜测 `input_clock_ppm`（默认 `0`，须在边界内）、目标水位、窗口/限速/边界等；`BufferedVoiceSession` 只在 `on_output_tick` 传 V11 因果观测：`output_samples`（累计输出时钟 tick×160）、`accepted_samples_total`（累计已接受输入样本）、`pre_buffer_samples`（输出前队列水位）、`underrun`（本 tick 是否欠载零帧），以及队列拒绝 `on_rejection()`。真实生产者时钟偏差只存在于上游驱动端；自适应演示/测试/稳定性 CLI 的驱动端真值不传入 session，控制器首初始猜测均默认 `0`。

### 接口、参数与边界

- `AdaptiveClockController` 公开接口：`on_output_tick(output_samples, accepted_samples_total, pre_buffer_samples, underrun=False)`、`on_rejection()`、`reset(reason="flow_reset")`、`mark_finished()`、`mark_failed(code)`、`mark_closed(reason)`、`progress_snapshot()`、`diagnostics()`；诊断 schema `v12.adaptive-clock.diagnostics.v1`，只含脱敏工程计数，无原始音频/路径/凭据/真值。
- `BufferedVoiceSession` 新增可选参数（默认）：`adaptive_clock=False`；`adaptive_window_ticks=400`（严格整数 `[2,4096]`，默认 400 次新到样本观测；仅在每 10 ms tick 都有新接受样本时约 4 s，到货稀疏/停流时延长）；`adaptive_estimate_interval_ticks=5`（`[1,window_ticks]`）；`adaptive_target_samples=None`（默认 `max(startup_fill_samples, worst_case_minimum_queue)`，构造校验须在 `[worst_case_minimum_queue, max_queue_samples]`）；`adaptive_min_ppm=-10000`、`adaptive_max_ppm=10000`（严格整数，`-10000 <= min <= max <= 10000`）；`adaptive_deadband_samples=4`（非负整数）；`adaptive_kp_ppm_per_sample=200.0`（有限非负数）；`adaptive_max_trim_ppm=2000`（非负整数）；`adaptive_max_effective_step_ppm=50`（正整数，每输出 tick 有效消费 ppm 限速）；`adaptive_max_estimate_step_ppm=200.0`（正有限数，每次估计更新限速）；`adaptive_filter_alpha=0.25`（`(0,1]`）；`adaptive_stall_ticks=10`（正整数）。非 bool/NaN/Inf/越界/非法范围均 `ValueError`（非 bool `adaptive_clock` 为 `TypeError`）。
- **最坏边界最小队列**：自适应开启时构造校验按整个 `[adaptive_min_ppm, adaptive_max_ppm]` 区间内最坏相位计算一帧所需整样本数，小于最小值的 `max_queue_samples` 直接拒绝，避免有效 ppm 调整后整帧永久欠载；默认 ±10000 ppm 边界最小 163（例如 `max_queue_samples=162` 拒、163 可运行）；自定义 ±200 边界最小 162（161 拒、162 可运行）。`input_clock_ppm` 初始猜测必须落在自适应边界内；默认边界下 `startup_fill_samples=160` 且目标默认 163 等组合均按区间校验。
- V12 诊断新增/变化：`buffer_diagnostics()["mode"]` 自适应时为 `adaptive_clock_elastic_linear_resample`（固定模式仍 `explicit_clock_elastic_linear_resample`）、新增 `adaptive_clock_enabled`；`resampler` 新增 `position_advance_scaled_total`（本代累计重采样步长缩放和）、`effective_clock_ppm`、`static_position_identity_ok`，且 `correction_scaled`/`correction_direction` 按实际累计步长计算、`position_identity_ok` 校验 `source_position_scaled == position_advance_scaled_total`（V11 固定模式两者恒等，重复静态公式行为保持）；`buffer_diagnostics()["adaptive"]` 为控制器实时诊断；`adaptive_diagnostics()`/`adaptive_progress_snapshot()` 为显式读取入口（关闭时返回 `enabled=false` 的固定模式摘要，含计数零值与固定目标/有效步长）；`applied_clock_snapshot()` 返回成功帧累计实际推进/校正 scaled（不读计划快照）。控制器诊断另含 `last_reset_reason`。原有 `mapped_output_samples_total`、`output_samples_total`、欠载/尾补零/丢弃/队列上限/时钟余数/字节守恒/observer 拒绝计数等 V11 守恒字段保持。

### 估计算法、动态缓冲控制与异常恢复

- **窗口最小二乘估计**：只在新接受样本到达时把 `(x=output_samples//160, y=accepted_samples_total)` 追加进有界 `deque(maxlen=window_ticks)`；连续输出 tick 中已接受累计未变化（停流/重复观测）时**不追加**，避免持平 y 污染斜率。完整窗口（默认 400 个点）才起算；每 `estimate_interval_ticks`（默认 5）更新一次，`raw_ppm=(slope/160 - 1)*1e6`。每次估计变化最多 `max_estimate_step_ppm`（默认 200 ppm/update），超出边界 `[min,max]` 时进入 `out_of_range`、`raw_estimate_ppm` 保留真实观测值但估计/有效步长钳制到边界，且不锁定；回界后按限速回到观测并重建锁定。默认参数来自离线原型多 seed 验证（窗口 400/间隔 5/限速 200/边界 ±10000）；不读取未来数据或真值。
- **缓冲控制**：目标 `target_samples` 是输出前水位目标（默认 `max(startup, worst_case_min_queue)`）。对 `pre_buffer - target` 做一阶低通 `alpha=0.25`；误差绝对值 ≤ `deadband=4` 时 trim 目标为 0，否则按 `kp=200 ppm/样本` 计算并钳制到 ±2000 ppm；`desired_effective = clamp(estimate + trim, min, max)`；有效消费 ppm 每 tick 最多变化 `max_effective_step_ppm=50`，取整并钳制到边界，`trim_ppm` 始终作为 `effective - estimate` 单独报告（估计与缓冲控制可分辨）。无偏差且无抖动时启动后 estimate/trim/effective 均保持 0、逐字节直通。
- **锁定条件**：`locked=True` 需同时满足——完整窗口已起算、最近估计在边界内、估计已收敛（本次估计变化未因限速而截断）、未停流/未欠载清历史/未超限拒绝；`locked` 变 false 时给出原因（`warming_up`/`stream_stall`/`underrun`/`input_rejection`/`out_of_range`/`estimate_slewing`/`finished`/`failed`/`closed`/`revoked`）；`lock_events`/`reacquire_events` 等计数可观测。
- **停流、欠载与拒绝**：连续 `stall_ticks`（默认 10）输出 tick 的接受样本累计不变即进入 `stalled`，冻结估计/trim/有效消费步长并清空历史（停流前短暂水位下降可能使预停流 trim 调整，但停流状态内不再更新）；恢复有新接受样本时 `stall_recoveries` 增、清历史并按 `reacquiring` 重新积累窗口。欠载零帧计数 `underrun_events` 并清历史/解除锁定；队列超限原子拒绝调用 `on_rejection()`，`rejection_events` 增、解除锁定并清历史，之后可重新锁定。超界真实偏差只钳制并显式报告 `out_of_range`/事件，不假装校正已足够；长时间超出边界最终按 V11 显式溢出/欠载暴露，不静默漂移。
- **生命周期与安全**：`cancel_input`/`begin_input_turn`/`set_voice_enabled` 清旧流时控制器 `reset("flow_reset")`：`generation`/`reset_events` 增、清历史、估计回到初始猜测（默认 0）、effective/trim/lock 清零、目标/限值保留；`finish_input` 调 `mark_finished()` 冻结（清历史、`state=finished`、保留累计计数与最终估计）；`revoke`/`close` 调 `mark_closed()`，致命 V10/V11 失败调 `mark_failed(code)` 冻结并固定 `failure_code`；`frame_observer` 只读可读自适应诊断/快照，修改入口继续被 V11 回调保护以 `callback_reentrant` 拒绝。单线程/无后台线程，队列/窗口/阶段统计均有界。
- **实际应用校正口径（不依赖计划快照）**：`BufferedVoiceSession` 新增轻量 `applied_clock_snapshot()`，只读返回已真正成功提交 V11 帧（普通重采样帧与已提交尾帧）累计的 `advance_scaled_total`、`mapped_output_samples_total` 与 `correction_scaled_total = advance_scaled_total - mapped*1_000_000`；失败/未执行帧与欠载零帧不增加。稳定性驱动每 tick 用该快照差分（常量内存计数器）累加每阶段/子阶段 full 实际 scaled 与平均实际应用 ppm，并用固定长度 `tail_applied` 有界滑动窗记录每阶段稳态尾段实际 scaled/平均 ppm；**不使用控制器快照中下一帧计划 effective/estimate ppm 冒充实际应用**。报告区分四层语义：`truth_driver_only`/`phases[].true_ppm` 为仅驱动端真值；`controller.estimate_ppm`/`raw_estimate_ppm` 与 `phases[].estimate_ppm` 为因果估计；`controller.effective_ppm`/`phases[].effective_ppm` 标注为 tick 末计划下一帧快照（非实际应用证明）；`phases[].applied_clock_correction`、`phases[].tail_applied_clock_correction`、`stages[].applied_clock_correction` 与 `adaptive.applied_correction` 来自成功帧实际推进累计。`_evaluate_applied_correction` 对每阶段独立判定（正负相阶段不取累计平均以免抵消；`cumulative_average_used_for_pass=false`、`phasewise_required=true`）：长测（`seconds>=60`）且真值已知、非零且绝对值 ≥ `30 ppm` 可分辨阈值时，要求稳态尾段实际应用平均 ppm 符号与真值一致且与真值偏差 ≤ `30 ppm`，尾段已映射样本 ≥ `64000`（避开小样本量化；默认尾段 500 ticks≈80000 样本）；零真值允许零校正（要求 `|实际平均| <= 30 ppm`）；真值非零但低于可分辨阈值或未知标为不适用；短测或长测观察不足明确 `status=not_applicable`/`short_run_no_claim=true` 或长测不足 failed，不声称已校正。冻结步长（实际校正 0）或反向校正均 failed，长测 `long_horizon.metrics_ok=false`/`claimed_verified=false` 且 `reasons` 含 `applied_correction_failed`/阶段原因。`pass_conditions["correction_observed"]`：默认 V11 固定模式保持原 `correction_scaled` 方向布尔逻辑；自适应模式按评估状态为 `true`（verified）/`false`（failed）/`null`（不适用；短测结构 `ok` 不因不适用项失败，显示明确不适用且未声称已校正）。

### 因果观测、动态 PCM 消费与守恒口径

- 每个输出 tick 在 V10 `step` 成功后、提交成功后才调用控制器；`pre_buffer_samples` 是该 tick 渲染前整样本队列长度；失败 tick 不计。重采样每帧使用该 tick 更新后的 `V11_SAMPLE_POSITION_SCALE + effective_ppm` 作为步长（下一帧生效，不回溯本帧），帧内逐样本按整数缩放分数位置做真实线性插值，帧间 `end == next start` 连续；累计位置以本代累计步长 `position_advance_scaled_total` 核算，样本/字节/输出分区/时钟守恒分别暴露，欠载零帧与终尾补零不计入校正。`advance_output(ms)` 非 10 ms 分块、任意奇偶/1 字节分块、大块与 `memoryview` 等价性由测试与 V11 语义保证。
- **假设**：上游按实际设备/网络时钟产生样本并在活跃期至少每 `stall_ticks` 个输出 tick 有新接受样本；稳定真实偏差在显式 `[adaptive_min_ppm, adaptive_max_ppm]` 内；到达抖动有界且队列/目标水位留有余量（测试默认目标 320、队列 640、确定性有界抖动 ±2..3 样本与奇数分块）；默认窗口为 400 次新到样本观测（仅在每个输出 tick 都有新接受样本时约 4 s，到货稀疏时延长），短窗口/短运行不承诺默认 30 ppm 稳态精度；控制器不推断内容/网络/设备故障，不替代外部背压。速率中途换向需要窗口滑动+估计限速收敛（默认实测约 339 ticks/3.39 s 进入 30 ppm，尾段误差约 2–3 ppm；详见下方量化）；越界只钳制不保证长期足够，停流/欠载清历史后需完整窗口重建。

### 对 A 上游对接示例

以下样例由 `test_adaptive_clock.py` 从本文档第 17 节提取并离线执行；真实 +200 ppm 仅用于上游驱动端产生合成样本，session 以 `input_clock_ppm=0` 启动并从因果观测估计：

```python
from buffered_voice import BufferedVoiceSession
from echo_eval import synthetic_voice_pcm
from native_scene import V06_VAD_CONFIG
from simulated_transport import SimulatedTransport
from streaming_asr import AsrConfig, ScriptedAsrTransport

true_ppm = 200                  # upstream producer truth only; not passed to session
remote = synthetic_voice_pcm(240 * 10, sample_rate=24000, seed=1, amp=0.35)
tts = SimulatedTransport(chunk_ms=20, plan_on_start=True,
                         audio_factory=lambda seg, fmt: remote)
asr = ScriptedAsrTransport([], auto_emit=False)
session = BufferedVoiceSession(
    asr_transport=asr, tts_transport=tts,
    render_backend="python",        # or "native" + helper_path=...
    echo_enabled=True,              # explicit V07 opt-in
    input_clock_ppm=0,              # initial guess only; true ppm not passed
    startup_fill_samples=160, max_queue_samples=640,
    adaptive_clock=True,            # V12 explicit opt-in
    adaptive_window_ticks=40,       # short demo; default 400 new arrivals (~4 s if every tick arrives, longer if sparse)
    adaptive_estimate_interval_ticks=2,
    voice_enabled=True, lip_capable=True, barge_in_enabled=False,
    vad_config=V06_VAD_CONFIG, asr_config=AsrConfig(final_timeout_ms=None),
    input_turn_id="input-turn", session_id="a-session", scope_id="a-scope",
)
session.start_text_turn("business-turn", arm_barge_in=False)
session.append_text_segment("SYNTHETIC_PLACEHOLDER", "seg-1")
tts.deliver_all()
session.end_text_input()
source = synthetic_voice_pcm(160 * 120, sample_rate=16000, seed=2, amp=0.008)
S = 1_000_000
phase_acc = 0
produced = 0
delivered = 0
events = []
prefill = source[:320]
for offset in range(0, len(prefill), 3):
    session.push_input(prefill[offset:offset + 3])  # odd/cross-callback chunks
for tick in range(1, 101):
    events.extend(session.advance_output(10))
    phase_acc += 160 * (S + true_ppm)   # producer-side truth only
    increment = phase_acc // S
    phase_acc %= S
    produced += increment
    start = (160 + delivered) * 2
    data = source[start : start + increment * 2]
    for offset in range(0, len(data), 3):
        session.push_input(data[offset:offset + 3])
    delivered += increment
session.finish_input()
events.extend(session.drain(10))
adaptive_summary = session.adaptive_diagnostics()
buffer_summary = session.buffer_diagnostics()
session.close()
```

### CLI、稳定性报告与量化结果

```bash
python3 spikes/voice/build_native_audio.py
python3 spikes/voice/demo_v11_buffered.py --adaptive --offline-only --json
python3 spikes/voice/demo_v11_buffered.py --adaptive --require-native --json
python3 spikes/voice/stability_v11.py --seconds 2 --adaptive --json
python3 spikes/voice/stability_v11.py --seconds 1800 --adaptive --json   # 完整时长留待本线在干净最终提交上本地独立复验（尚未在本轮执行）
mkdir -p spikes/voice/.build_v06/v12-dsh
python3 spikes/voice/demo_v11_buffered.py --adaptive --offline-only --json > spikes/voice/.build_v06/v12-dsh/v12_pure_demo.json
python3 spikes/voice/demo_v11_buffered.py --adaptive --require-native --json > spikes/voice/.build_v06/v12-dsh/v12_native_demo.json
python3 spikes/voice/stability_v11.py --seconds 2 --adaptive --json > spikes/voice/.build_v06/v12-dsh/v12_stability_short.json
(cd spikes/voice && python3 -W error -m unittest test_adaptive_clock.py test_buffered_voice.py test_stability_v11.py -v)
```

- **双路径自适应演示**（`demo_v11_buffered.py --adaptive`；别名 `--adaptive-clock`）：在原有 30+10 tick 双讲/恢复/回声场景使用演示参数（启动 160、目标 162、窗口 20、边界 ±2000、初始 0、逐 tick 先输出再按奇数分块推入输入），真实生成速率为 0 偏差演示校准，纯 Python 与强制 V06 原生路径均通过：自适应 `enabled=true`、`mode=adaptive_clock`、`lock_events=1`、`estimate_ppm=0.0`、`raw_estimate_ppm=0.0`、`effective_ppm=0`、`target=162`、输出前水位恒 160（误差 -2，死区内）、终态 `finished/frozen`、代数 1；双讲 140 ms 一次打断消费 3360 帧、恢复同业务 ID `completed` 消费 2400 帧、无恢复假触发；口型峰值 0.78093、终态 reset 0；V11 40 帧/映射 6400 样本、V10 统一时钟 410 ms、参考 16k 6400 帧、echo 40 帧、渲染 24k 9840 帧、原生 0 LSB 波形误差/sampleTime 连续/helper 清理无错；摘要无原始音频/路径/凭据。
- **加速确定性验收**（`test_adaptive_clock.py`，离线合成、无墙钟等待；不把加速结果当作真实长时墙钟）：默认窗口 400 次新到样本观测/间隔 5/边界 ±10000、目标 320、奇数分块 + 有界抖动（±3 样本定种随机模式；稳定性模式为周期性 ±2）：零偏差无抖动 600 ticks 估计 0、`lock_events=1`、输出前水位恒 320、600 正常帧+2 尾帧逐字节等于顺序源 PCM；零偏差抖动 800 ticks 收敛≤800、末段 200 ticks 误差≤30、实际全帧逐样本独立线性插值/尾帧一致；未知 +200（1200 ticks, seed11）收敛 399 ticks、末段 200 ticks 最大误差 3.18 ppm、终估计 200.64/有效 201、水位 317–329；未知 -200（seed12）收敛 399 ticks、末段 2.55 ppm、终估计 -200.63/有效 -201、水位 311–322；未知 +200→-200 中途换向（switch tick1200, 共 2400, seed7）初段收敛 399、换向收敛 339 ticks、两段末段 2.58/2.34 ppm、终估计 -199.25/有效 -199、水位 311–329、`lock_events=1`、无溢出/欠载；以上均逐帧 PCM 位置连续、0 欠载/0 溢出/样本·字节·输出分区·时钟·位置恒等全 true，全量或代表帧独立插值校验一致；未校正固定 0 基线在 +200、队列 384 下 tick 1974 队列峰值 384 触发 `input_queue_overflow`，而自适应队列 384 运行 2200 ticks 无溢出/欠载并贴近目标；越界 +1500 ppm（边界 ±1000，窗口 100）观测 raw≈1499.7 被钳到 effective=1000、`out_of_range_events=1`、解除锁定，切回 +200 后 89 ticks 回到 30 ppm、末段 21.74 ppm、水位 319–351；停流 30 ticks（先锁定 190.56 ppm）进入 `stalled`、估计保持 191.08/停流期间冻结、欠载 8 events/29 帧零帧，恢复 500 ticks 后 `stall_recoveries=1`/`reacquire_events≥1`/重新锁定 189.73 ppm、末段≤30 ppm、保守核算全 true；超限拒绝注入后 `rejection_events=1`/`reacquire_events=1`/原子拒绝、队列与已接受不变，恢复 350 ticks 后重新锁定（2 次锁定事件）、末段 11.21 ppm、水位 320–324。不同输入分块与输出时钟毫秒序列（整块/10ms vs 1/3/7/31/101 分块+3+7/5+5/1+9/4+6 ms）产生逐帧相同 PCM、相同控制器轨迹与诊断；取消/禁用换代重置、回调重入拒绝、致命回声失败 `state=failed/frozen` 与清理均通过。
- **加速长测等效验收**：用真实 V12 会话 + `stability_v11.py` 的阶段跟踪器和 `_evaluate_adaptive_long_horizon` 在合成 60 s 等效时间（6000 ticks，两段各 3000 ticks/+200→-200，稳定性周期抖动与奇数分块，无墙钟等待）上运行：阶段 0 收敛 399 ticks、末段 500 ticks 最大误差 1.133 ppm、水位 318–327；阶段 1 收敛 334 ticks、末段最大误差 1.045 ppm、水位 312–325；两阶段 `locked_last=true`、0 溢出/欠载/拒绝/停流/越界；实际应用校正按成功帧累计：阶段 0 尾段 `mapped=80000`/`correction_scaled=16005760`/平均 `+200.072 ppm`、全阶段 `+193.314 ppm`，阶段 1 尾段 `mapped=80000`/`correction_scaled=-16044800`/平均 `-200.56 ppm`、全阶段 `-186.973 ppm`；两阶段累计平均仅 `+3.171 ppm`（正负相互抵消），但评估按阶段分别通过（`applied_correction.status=verified`、`phasewise_required=true`、`cumulative_average_used_for_pass=false`），长判据 `eligible=true/metrics_ok=true/claimed_verified=true/reasons=[]`；该测试明确标注为加速确定性等效，不替代 1800 秒墙钟。
- **实际应用校正与负例补测**（均在加速确定性/合成评估与真实 `_pass_conditions`/报告路径中执行）：真实重复换向 4 阶段（+200→-200→+200→-200，各 1500 ticks，共 6000 ticks）阶段收敛 399/334/334/334 ticks、尾段误差最大 1.133/1.045/1.133/1.045 ppm、尾段实际应用平均 `+201.526/-201.574/+201.192/-201.574 ppm`、全阶段平均 `+186.439/-173.165/+173.208/-173.23 ppm`、水位 318–327/312–325/315–328/312–325，四阶段独立 verified（累计平均 +3.313 ppm 仅作信息不参与通过）；真实零偏 1200 ticks 尾段/全阶段实际应用平均均 `0.0 ppm`、尾段误差 0.469 ppm、`classification=zero` verified（零偏差允许零校正）；合成负例：冻结步长（真值 +200、实际尾段校正 0）判 failed（方向与量级均失败、长测 `metrics_ok=false/claimed_verified=false`、`reasons` 含 `applied_correction_failed`）、反向（实际 -200 对真值 +200）failed、幅度不足（+100 对 +200）方向 true/量级 false failed、零真值但实际 +100 failed；正负两阶段各自正确时通过，任一阶段冻结/错则整体 failed（不因累计抵消放行）；真值 +10 ppm 低于 30 ppm 可分辨阈值标不适用；2 秒短测/观察不足标 `status=not_applicable`/`passed=null`/`short_run_no_claim=true` 且 `pass_conditions["correction_observed"]=null`，不声称已校正；直接调用 `_pass_conditions` 验证 verified/failed/not_applicable 分别映射 true/false/null，默认 V11 固定 ppm 仍按 `correction_scaled` 方向布尔判定（非自适应替代）。
- **短墙钟自适应稳定性**（`stability_v11.py --seconds 2 --adaptive --json`，本机 macOS arm64 真实单调墙钟、纯 Python）：`ok=true`（结构/安全通过）；elapsed 2.001315 s、199 ticks；默认驱动端两阶段真值（+200 前半/-200 后半，session 初始 0）、2 阶段/10 子阶段完整输出（阶段 ticks 98/101、子阶段合计 199）；因 199<窗口 400，控制器仍处 warming_up 未锁定（`state=finished`、`lock_events=0`、estimate=0、目标 320、观测水位 318–325、`buffer_control_updates=199`），阶段 `converged_within_phase=false`、tail error=200 ppm，实际成功帧累计 mapped 15680/16160、correction_scaled 0、平均应用 ppm 0.0；报告显式 `long_horizon.eligible=false/required_for_pass=false/claimed_verified=false`、`long_convergence_verified=false`、`adaptive_long_horizon_claim=true`（仅结构/安全通过，不宣称长时收敛）；`adaptive.applied_correction.status=not_applicable/applicable=false/checked=false/passed=null/short_run_no_claim=true`，`pass_conditions["correction_observed"]=null`（明确不适用，不能声称已校正；`ok` 计算仅对不适用 `correction_observed=null` 豁免，其余通过条件全 true）；样本/字节/输出分区/时钟/位置恒等全 true、无溢出/欠载、队列峰值 325≤640、无异常、cleanup_ok true；maxrss 37024 KiB、CPU total 0.277112 s。完整 1800 秒墙钟（默认两阶段各 900 秒、10 子阶段、末段 500 ticks 估计误差≤30 ppm、收敛时限 `max(2×window,600)=800` ticks/阶段、水位目标±64 样本、无异常/溢出/欠载/拒绝/停流/越界、以及每阶段尾段实际应用校正方向/量级≤30 ppm 与真值偏差）留待本线在干净最终提交上本地独立复验并留存 `.build_v06/v12-dsh/` 脱敏 JSON（尚未在本轮执行，不声称已完成；本次不把 2 秒短测或加速等效当作 1800 秒实测）。
- `stability_v11.py --adaptive` 报告字段：顶层保持 `v11.stability-report.v1` 并在 `adaptive` 块追加 `schema=v12.adaptive-stability.v1`、`enabled`、`truth_driver_only`（驱动真值仅在此及 `phases[].true_ppm`，不传控制器）、`initial_ppm=0`、`window_ticks`、`window_semantics`（400 次新到样本观测，非每 tick 必到货）、`target_samples`、`signal_semantics`（区分驱动真值/因果估计/控制器下一帧计划快照/实际成功帧应用校正）、`controller`（控制器诊断）、`phases`（默认 2 阶段；含估计、计划 effective 快照、全阶段 `applied_clock_correction` 与稳态尾段 `tail_applied_clock_correction` 的实际 scaled/平均 ppm）、`stages`（默认 10 子阶段，同样含全段实际 `applied_clock_correction`）、`applied_correction`（`status`/`applicable`/`checked`/`passed`/`reason`/`phases` 及累计 totals；`uses_snapshot_planned_ppm=false`）、`long_horizon`（阈值/容差/时限/可信判定/失败 reasons/note/`applied_correction`）、`support_conditions`（假设与参数，含 applied 容差 30 ppm/可分辨阈值 30 ppm/最小尾段映射样本 64000）、`correction_observed_applicable`/`correction_observed_status` 与 `long_convergence_verified`；`pass_conditions` 追加 `adaptive_controller_enabled_and_bounded`、`adaptive_clean_supported_events`、`adaptive_buffer_within_support`、`adaptive_long_horizon_claim`，其中 `correction_observed` 自适应为 true/false/null（固定 V11 仍 bool）。`--true-ppm` 可改驱动端恒定真值，`--adaptive-window-ticks`/`--adaptive-estimate-interval-ticks`/`--adaptive-target-samples`/`--adaptive-initial-ppm` 显式可调；`--adaptive` 与 `--adaptive-clock` 等价。

### V12 边界与未验证项

- **离线因果原型，不是生产时钟同步/重采样器**：估计使用滑动窗口线性最小二乘 + 限速，不是 Kalman/PLL/带限重采样；线性插值非抗混叠高保真重采样；单线程、无后台线程/实时调度/低延迟/设备缓冲/真实硬件时钟/网络抖动保证；无真实麦克风/扬声器/声卡/设备/联网/凭据/自动播音/内容策略。
- **算法假设与边界**：仅基于 V11 因果观测，不接收真实 ppm/未来/夹具；默认 400 次新到样本观测窗口（每 tick 有新样本时约 4 s，稀疏时延长）锁定、换向约 3–4 s 收敛；短窗口/短运行精度和锁定不达默认 30 ppm 稳态承诺；显式 ±10000 ppm 边界内；真实偏差持续越界仅显式钳制/`out_of_range`，最终溢出/欠载不静默；停流/欠载/超限拒绝清历史重建，需要重新积累完整窗口；活跃期若长期无新接受样本会进入 `stalled` 冻结（符合假设）；超限拒绝/水位目标须由上游留足有界队列余量；`target_samples` 默认按启动水位与最坏边界最小队列，须落在 `[worst_case_minimum_queue, max_queue_samples]`。
- **验证边界**：2 秒自适应短测明确不锁定、不宣称长时收敛或已校正（`applied_correction.status=not_applicable`、`correction_observed=null`）；60 s 等效仅加速确定性验收；1800 秒真实双阶段（+200→-200，驱动端真值不传 session）长时资源/精度/水位/收敛/实际应用校正留待本线在干净最终提交上本地独立复验并留存脱敏报告（尚未在本轮执行，不声称已完成）；V12 专项（含真实重复换向、负例冻结/反向/幅度不足、零偏、短测与默认 V11 兼容）由本线自测，全量 `-W error` 套件留待干净最终提交独立复验；V12 仅新增 `adaptive_clock.py`、`test_adaptive_clock.py` 与 V11 演示/稳定性/文档的显式 opt-in 扩展，不改 V01–V11 默认 API/配置/设备边界。

## 18. V13 设备生命周期、系统中断/断流恢复与代次隔离（在 V12 上增量）

### 定位、复用与不做什么

- `device_voice.DeviceVoiceSession` 是 V09–V12 之上的**显式设备生命周期/异常恢复封装**，不是新音频引擎：每个设备代次拥有一个全新的 V12 `BufferedVoiceSession`（复用 V10 实际渲染参考/回声、V11 缓冲/重采样/奇字节、V12 自适应控制、V09 播放/VAD/ASR/口型/回执/清理）以及调用方工厂新建的 TTS/ASR 传输；不修改 V01–V12 默认 API/配置/设备边界，不自动续播旧文本或旧音频，不做内容/角色/对话/策略决策。
- 仅接受现有可保证格式：输入 **16 kHz 单声道 PCM16LE**、输出 **24 kHz 单声道 PCM16LE**；`PcmFormat`/参数不匹配构造或格式变化时显式拒绝（`format_unsupported`）并安全停用旧代次，不静默转换或降级。
- 全部离线合成/无硬件 I/O；不录音、不开麦克风/扬声器/声卡、不联网、不读环境凭据、不访问真实桌面/设备/系统授权；原生路径仅复用 V06 `AVAudioEngine` offline manual rendering helper（缺 helper 显式失败/退出 3，不静默回退）。

### 接口与状态语义

构造：

```text
DeviceVoiceSession(
    *, device_id, tts_transport_factory, asr_transport_factory,
    session_id=None, scope_id=None, route_id="default",
    session_options=None, input_format=None, output_format=None,
    max_clock_jump_ms=1000, max_transitions=64,
    max_receipts=64, max_recent_errors=16,
)
```

- 生命周期（设备级）：`start()`、`stop(token)`、`revoke(reason="revoked")`、`close()`；状态 `initialized → running ↔ interrupted`，`error/stopped` 经显式 `recover(token=None)` 进入新 running 代次，`revoked/closed` 为不可逆终态（`close`/`revoke` 幂等；关闭后 `revoke`/`start`/`recover` 拒绝；`close` 同时将 `voice_enabled` 置 False，关闭后属性与诊断不再报告可用）。
- 系统/路由事件（需当前 token）：`switch_route(route_id, token, *, input_format=None, output_format=None)`、`reconnect(token, *, route_id=None, input_format=None, output_format=None)`（同 ID 重建）、`format_change(token, *, input_format=None, output_format=None, route_id=None)`（**仅 running 允许正常格式变更/重建**；`stopped`/`error` 必须显式 `start`/`recover`/`reconnect`，调用 `format_change` 拒绝 `device_not_running`；`interrupted` 拒绝 `device_interrupted`，不得借普通格式通知复活）、`system_interrupt_start(token, reason, ...)`、`system_interrupt_end(token, *, route_id=None, input_format=None, output_format=None)`、`device_lost(token, reason, ...)`、`stream_disconnected(token, reason, ...)`；均立即取消旧输入/ASR/VAD、停止旧播放（唯一终态回执）、清零口型、关闭旧 session/传输/helper 并清空奇字节/缓冲/相位/自适应/回声参考/绑定；新代次从空状态开始，不自动重放旧内容。
- 数据/时钟/播放控制（需当前 token 或当前 `DevicePlaybackHandle`）：`push_input(pcm, *, token)`、`advance_output(ms, *, token, device_clock_ms=None, clock_ms=None)`、`finish_input(*, token)`、`drain(ms, *, token, device_clock_ms=None, clock_ms=None)`、`cancel_input(token, reason)`、`begin_input_turn(turn_id, *, token)`、`set_voice_enabled(enabled, *, token)`、`start_text_turn(turn_id=None, *, token, arm_barge_in=False)`、`append_text_segment(text, segment_id=None, *, handle)`、`end_text_input(*, handle)`、`interrupt_playback(token, reason, *, handle=None)`、`cancel_playback(token, reason, *, handle=None)`、`drain_events(token)`；属性 `state/generation/route_id/token/failure_code/revoked/closed/voice_enabled/current_mouth/buffered_samples/pending_odd_bytes/active_playback_handle/input_finished`。**异步控制**统一使用当前 token（延迟取消/打断可带 `DevicePlaybackHandle` 做精确匹配）；直接返回的 V09/V11/V13 `events` 列表归属本次调用 token，须在 token 换代/撤销/关闭前消费或丢弃，不得跨 token 使用。
- **延迟打断/取消精确匹配**：`interrupt_playback`/`cancel_playback` 省略 `handle` 保留“显式当前轮”语义；传入 `handle` 时只匹配当前代次当前活动播放（同 `(token,playback_id,turn_id)`）。同设备代次下旧播放句柄（包括同业务 `turn_id` 复用后的旧 `playback_id`）或旧代次句柄返回 `False` 并计 `stale_handle_rejections`，不触碰后续播放/不产生回执；无效/外部会话句柄仍按所有权拒绝 `invalid_playback_handle`/`foreign_playback_handle`。
- **所有权/代次隔离（对象身份）**：`DeviceToken(owner_id, device_id, session_id, route_id, generation, state)`（不可变，实例唯一 owner）和 `DevicePlaybackHandle(token, playback_id, turn_id)` 是**仅限本进程内使用的不可伪造能力对象**；所有入口（含可选延迟 `interrupt_playback`/`cancel_playback` handle）要求 token 必须是当前签发的**原对象**（`is` 身份，不按 dataclass 字段值比较）、handle 必须是 `start_text_turn` 返回的当前 wrapper **原对象**且 `handle.token is` 当前 token。用 `dataclasses.replace`/重建同值 dataclass（即使 generation 预测为新代次字段完全相等）或反序列化都会被拒绝（`stale_generation`/`stale_playback_handle`；延迟控制旧/重构句柄返回 `False` 且不误伤当前播放）；`to_dict()` 仅用于诊断/描述，不能用于重建有效身份，不能跨进程/序列化持久化传输；`revoke`/`close` 后旧 token/handle 不可复活。跨会话仍保留既有语义：其他会话的合法 token/handle 拒绝 `foreign_token`/`foreign_playback_handle`，无效 token 或 handle.token 类型无效（非 `DeviceToken`）统一 `invalid_token`/`invalid_playback_handle`（不会泄漏 `AttributeError`）。旧会话迟到回调（含迟到错误/回执）被忽略并计入 `stale_callback_rejections`；所有拒绝不推进状态/不产生终态回执/不改变新代次或后续正常操作。
- **系统事件信封**：所有系统/生命周期方法可带可选关键字 `device_id`、`event_seq`（非负整数）、`observed_ms`（非负整数）、`lifecycle_generation`（须等于当前代次，否则 `stale_generation` 并计 `stale_event_generation_rejections`）；`device_id` 不匹配拒绝 `foreign_device`；`event_seq` 重复拒绝 `duplicate_event`、变小拒绝 `out_of_order_event`；`observed_ms` 回退拒绝 `out_of_order_event`；信封在设备实例生命周期内单调（不因换代重置），旧 token 先于信封被拒；当前状态幂等调用（如当前 interrupted token 再次 `system_interrupt_start`、当前 error token 再次 `device_lost`/`stream_disconnected`、重复 `revoke`/`close`）返回 `duplicate=true` 且不产生第二个终态回执，旧 token 的重复控制仍按 stale 拒绝。
- **参数/信封校验顺序**：`switch_route`/`reconnect`/`format_change`/`system_interrupt_end`/`recover` 统一校验 `route_id`（非空字符串）与格式参数类型；纯参数校验、事件信封校验、非运行态格式拒绝均发生在提交 `event_seq/observed_ms` 和修改状态/token 之前，失败不耗序号、不改路由/格式/状态/token；仅当事件真正触发状态转移/被接受（含运行态格式拒绝停旧、当前态幂等重复）时才提交信封。`format_change`/`recover` 的 `route_id` 与其它路由事件同口径（空/非字符串 `ValueError`）。
- **系统中断保持与叠加损失次序**：`system_interrupt_start` 后保持 `interrupted` 直到显式 `system_interrupt_end`（或 `stop`/`revoke`/`close` 终态）；期间 `recover`/`reconnect`/`format_change` 一律 `device_interrupted`，`switch_route` 只更新路由/格式并轮换 interrupted token（不恢复播放），非法格式 `switch_route`/`system_interrupt_end` 拒绝 `format_unsupported` 且保持 `interrupted`、token 与序号不变。中断期间发生 `device_lost`/`stream_disconnected` 只记录待处理损失（`diagnostics.interrupt_loss_code`、`cleanup.interrupt_held=true`，状态仍 `interrupted`，无新终态回执，重复同损失 `duplicate=true`）；随后 `system_interrupt_end` 先解除中断并进入 `error`（`failure_code` 为损失码、`cleanup.interrupt_released_to_error=true/requires_recovery=true`，不自动创建会话），必须再显式 `recover`（或显式 `reconnect`）才建立全新空会话；正常无损失中断结束直接建立全新会话。结束时可用 `route_id`/格式更新路由，失败不影响状态/序号。
- **能力与有状态选项**：`set_voice_enabled(enabled, token)` 成功后在 `switch_route`/`reconnect`/`format_change`/系统中断结束/`device_lost`/`stream_disconnected`/`recover`/`stop→start` 等所有重建后保持（`voice_enabled` 属性、`diagnostics.voice_enabled`、`current_session.voice_enabled` 均反映当前持久值），直到显式再次更改；底层失败时不更新；`revoke` 与 `close` 将其置 False（close 后属性与诊断报告不可用、当前会话为空）。`session_options` 中带 `closed` 属性与 `close()` 的有状态对象（如 `lip_processor`）不会被跨代复用：构造时若已关闭拒绝 `stateful_option_closed`；若对象曾在某代使用（关闭后或未能证明可复用）后续重建在创建传输前拒绝 `stateful_option_closed`/`stateful_option_reuse` 并 fail-closed，不把已关闭对象传给新会话。
- **终态回执唯一**：结束/切换/中断/掉线/格式拒绝/时钟不连续/撤权/关闭旧播放时只产生一个 `terminal_receipt`（`generation/playback_id/turn_id/state/terminal/reason/consumed_frames/position_ms/error_code`），由回调只记录一次；新代次 `PlaybackEngine` 的播放 ID 可重新从 1 开始，跨代次以 `(generation, playback_id, turn_id)` 区分，`transition` 的 `duplicate/terminal_receipt` 可判定是否实际终止了旧播放。
- **时钟口径**：每个 running 新代次的 `device_clock_ms` 从 0 重置；`advance_output(ms, device_clock_ms=...)`/`drain(ms, device_clock_ms=...)` 可显式提供设备时钟（或别名 `clock_ms`，两者同时提供必须相等）；提供值必须等于 `previous + ms` 且 `ms <= max_clock_jump_ms`（默认 1000 ms），否则：回退记 `clock_regression`、大跳变/不连续记 `clock_jump`，立即停旧播放唯一终态回执、关闭旧资源、进入 error 代次并返回带 `transition` 的拒绝，需显式 `recover()`；不提供时钟则按 `previous + ms` 自动推进；`ms` 非负整数、单次上限等底层错误保持非致命（状态不变）。系统事件 `event_seq/observed_ms` 是独立单调信封，不与输出时钟混用。
- **错误码与清理失败**：除底层稳定错误码（如 `native_unavailable`、`input_queue_overflow`、`input_finished`、`voice_disabled`、`clock_advance_limit`）外，V13 稳定错误码含 `format_unsupported`、`invalid_token`/`foreign_token`/`stale_generation`、`invalid_playback_handle`/`foreign_playback_handle`/`stale_playback_handle`、`callback_reentrant`、`closed`、`revoked`、`device_interrupted`、`device_not_running`、`device_already_started`、`device_already_running`、`recovery_required`、`not_recoverable`、`duplicate_event`/`out_of_order_event`/`foreign_device`、`invalid_clock`/`clock_regression`/`clock_jump`、`invalid_event_seq`/`invalid_observed_ms`/`invalid_argument`、`stateful_option_closed`/`stateful_option_reuse`、`cleanup_failed`、`session_init_failed`。构造/中途失败关闭半建资源并记录 `cleanup`/`cleanup_errors`；旧会话销毁若 `session.diagnostics` 的 `close_errors`、`playback.transport_stop_errors`、ASR/资源未关闭、原生 helper `cleanup_errors`/未退出/非 0 退出/非空队列等失败，会累加 `cleanup_errors` 计数并令 `cleanup_ok=false`/`cleanup_failed=true`（转移顶层与 `cleanup` 块均有），需要新建/继续成功的操作抛 `cleanup_failed` 带 `transition`，`stop` 进入 error、`close`/`revoke` 留在终态但仍抛 `cleanup_failed`，不会静默报告全成功。
- **统一外层只读重入保护**：所有 wrapper 调用的外部代码（TTS/ASR 工厂、`BufferedVoiceSession` 构造、底层 `start`/`poll`/`stop`/`close`、传输/资源销毁、frame observer/事件回调、清理诊断）都处在统一的外层重入边界（深度计数 + `try/finally` 保证异常后解除）；期间嵌套调用任何 V13 修改入口一律拒绝 `callback_reentrant` 并计 `callback_reentrant_rejections`，只读属性/`diagnostics()` 仍可读，不会在建立/运行/销毁期复活已关实例或遗留孤儿会话。
- **诊断与有界性**：`diagnostics()` 返回 `v13.device-voice.diagnostics.v1` 脱敏工程快照（状态/代次/路由/时钟/格式/`voice_enabled`/`interrupt_held`/`interrupt_loss_code`/固定 key 计数器/metrics/`histories` 容量与当前长度/`recent_errors` 仅安全错误码/`terminal_receipts` 最近上限/`transition_history` 最近上限/`last_transition`/`last_session_cleanup`/当前 session 选中 buffer/adaptive/duplex 计数）；历史只保留最近 `max_transitions`/`max_receipts`/`max_recent_errors`，不保存原始 PCM/文本/路径/凭据，不无限增长；转移结果含 `cleanup_ok`/`cleanup_failed` 与 `cleanup`（旧 session 关闭、close_errors、cleanup_errors、transport_stop_errors、asr_closed、取消输入数、口型零、echo/lip/barge 关闭、传输关闭、守恒计数、原生 helper 清理/指标）。

### 对 A 上游对接示例（离线可运行）

```python
from device_voice import DeviceVoiceError, DeviceVoiceSession
from native_scene import V06_VAD_CONFIG
from stability_v11 import BoundedNullAsrTransport, BoundedSyntheticTransport
from streaming_asr import AsrConfig

device = DeviceVoiceSession(
    device_id="a-demo-device",
    session_id="a-demo-session",
    scope_id="a-demo-scope",
    tts_transport_factory=lambda: BoundedSyntheticTransport(
        chunk_ms=10, segment_ms=200
    ),
    asr_transport_factory=lambda: BoundedNullAsrTransport(),
    session_options={
        "render_backend": "python",
        "echo_enabled": False,
        "voice_enabled": True,
        "lip_capable": True,
        "barge_in_enabled": False,
        "vad_config": V06_VAD_CONFIG,
        "asr_config": AsrConfig(final_timeout_ms=None),
        "startup_fill_samples": 320,
        "max_queue_samples": 640,
    },
)
transition = device.start()
token = transition["token"]
old_token = token
handle = device.start_text_turn("a-turn-1", token=token)
device.append_text_segment("SYNTH_PLACEHOLDER", "seg-1", handle=handle)
device.end_text_input(handle=handle)
device.push_input(b"\x00\x00" * 320, token=token)
events = list(device.advance_output(10, token=token, device_clock_ms=10))
transition = device.switch_route(
    "route-b", token, event_seq=1, observed_ms=10,
)
new_token = transition["token"]
events.extend(device.drain_events(new_token))
try:
    device.push_input(b"\x00\x00", token=old_token)
except DeviceVoiceError as exc:
    stale_code = exc.code
lost = device.device_lost(new_token, event_seq=2, observed_ms=20)
recovered = device.recover(
    lost["token"], event_seq=3, observed_ms=30
)
final_transition = device.close()
assert device.closed
assert stale_code == "stale_generation"
assert transition["terminal_receipt"]["state"] == "interrupted"
assert recovered["state"] == "running"
assert device.diagnostics()["counters"]["cleanup_errors"] == 0
```

### CLI、复验命令与本次量化结果

```bash
python3 spikes/voice/build_native_audio.py
python3 spikes/voice/demo_v13_device_lifecycle.py --offline-only --json
python3 spikes/voice/demo_v13_device_lifecycle.py --require-native --json
python3 spikes/voice/stability_v13.py --seconds 2 --json
python3 spikes/voice/stability_v13.py --seconds 65 --json   # 默认 12 秒周期长分支（65 s，开发期覆盖）
python3 spikes/voice/stability_v13.py --seconds 1800 --json   # 完整长测留待本线在干净最终提交上本地独立复验，尚未在本轮执行
mkdir -p spikes/voice/.build_v06/v13-dsh
python3 spikes/voice/demo_v13_device_lifecycle.py --offline-only --json > spikes/voice/.build_v06/v13-dsh/v13_pure_demo.json
python3 spikes/voice/demo_v13_device_lifecycle.py --require-native --json > spikes/voice/.build_v06/v13-dsh/v13_native_demo.json
python3 spikes/voice/stability_v13.py --seconds 2 --json > spikes/voice/.build_v06/v13-dsh/v13_stability_short.json
python3 spikes/voice/stability_v13.py --seconds 65 --json > spikes/voice/.build_v06/v13-dsh/v13_stability_65s.json
(cd spikes/voice && python3 -W error -m unittest test_device_lifecycle.py -v)
```

- **双路径演示**（`demo_v13_device_lifecycle.py`；报告 `v13.device-demo-report.v1` / `v13.device-demo.v1`）：8 个全新代次、22 条记录转移；纯 Python 与强制 V06 原生均通过且摘要脱敏：实际消费 `consumed_frames_total=13440`、V10 渲染 24k `17760` 帧、参考 16k `11840` 帧、回声处理 `echo_processed_frames_cleaned_total=74`、口型峰值 `0.768143`、turns_completed=2/turns_interrupted=7/turns_cancelled=1、`stale_token_rejections=5`/`stale_handle_rejections=2`、`session_creations=session_closures=8`、`cleanup_errors=0`、`all_transitions_cleaned=true`；原生路径 8 个旧 session 的 helper 全部 `helper_started/helper_exited=true`、`helper_exit_code=0`、`cleanup_errors=0`、`queue_empty=true`、sampleTime 连续/不匹配 0/最大波形误差 0 LSB/failed=false。缺 helper 时 `--require-native --json` 退出 3、`ok=false`、`summary=null`、`error=native_unavailable`，不假通过。
- **短墙钟生命周期稳定性严格门限**（`stability_v13.py --seconds 2 --json`，真实 `time.monotonic`、纯 Python）：2.003 秒短测 `ok=true`（`v13.stability-report.v1`），199 个输出 tick、自动 `cycle_seconds=0.25` 时 7 个生命周期动作（路由切换 2、同 ID 重连 2、系统中断开始+解除 1、设备丢失+恢复 1、格式拒绝+恢复 1），旧 token 探针全部拒绝、`session_creations=session_closures=8`；每次转移前均有活动播放且终态回执 `consumed_frames>0`（`actions_with_active_playback=actions_with_consuming_receipt=7`、`action_receipt_zero_consumed=0`、最小单次消费 720 帧、转移打断累计消费 6720 帧），`turns_started=terminal_receipts_total=16` 且 `completed=8/interrupted=7/cancelled=1/failed=0`，完成轮实际消费 `38400` 帧、总消费 `45840` 帧、口型音频 `191` 次/reset `16` 次、口型终态 0、`events_error=nonfatal_errors=0`、队列峰值 `322≤640`、样本收支守恒（累计清理接受 34398/retired 31840/dropped 2558）、`cleanup_errors_total=0`/`cleanup_failed_transitions=0`、FD 4→4、RSS `34688 KiB`、CPU `0.162 s`；`pass_conditions` 全部 true（唯一终态、实际完成消费、转移期活动播放消费、无意外 error、正常打断区分、动作种类、有界历史/队列、清理、FD、资源、无异常）。
- **默认 12 秒周期长分支**（`stability_v13.py --seconds 65 --json`，开发期覆盖，证据 `v13_stability_65s.json`）：65.003 秒、`cycle_seconds=12.0`、5 个生命周期动作（路由切换/同 ID 重连/系统中断/设备丢失恢复/格式拒绝恢复各 1），每次转移均有活动播放且回执 `consumed_frames>0`（最小 480、转移打断累计 3600 帧、零消费轮 0），`turns_started=terminal_receipts_total=314`、`completed=308/interrupted=5/cancelled=1/failed=0`，完成轮实际消费 `1478400` 帧/总消费 `1485840` 帧、`events_error=nonfatal_errors=0`、口型峰值 0.33973/reset 314、`cleanup_errors_total=0`、`session_creations=session_closures=6`、FD 4→4、RSS `35040 KiB`、CPU `8.896 s`，`pass_conditions` 全部 true。**短测与 65 秒分支明确不声称已完成 1800 秒长测**；完整 1800 秒命令需在干净最终提交上由本线本地独立复验并留存 `.build_v06/v13-dsh/` 脱敏 JSON（尚未在本轮执行）。
- **V13 消费口径与诊断（V16 退修增量）**：`metrics.consumed_frames_total` 仅在唯一终态回执产生时按 `consumed_frames` 累加（以及 `completed/interrupted/cancelled/failed_consumed_frames_total` 计数），不是每 tick 增量；`diagnostics()["consumption"]` 明确给出 `terminal_receipt_consumed_frames_total`、按终态状态计数、当前 session `rendered_source_frames_current_session`/`rendered_silence_frames_current_session`、`last_step_source_frames_24k`/`last_step_rendered_frames_24k`；`current_session.duplex` 增加 `rendered_source_frames_total`/`rendered_silence_frames_total`/`last_step`/`last_drain_tick`（逐 10ms 渲染步实际消费源帧，静音/欠载/暂停 0、单步 ≤240 帧）。V16 的 `consumed_frames_delta` 以该渲染累计差计算，取消/换代后旧播放与终态累计不会错误归属下一 tick。
- **专项回归**：`test_device_lifecycle.py` 覆盖构造/格式/部分初始化失败清理、活跃播放+路由切换/同 ID 重连/重复切换、系统中断/断流/设备丢失/格式拒绝/时钟回退与跳变/显式恢复、重复/乱序/越权事件信封、撤权/关闭与旧恢复拒绝、回调重入、跨会话隔离、有界诊断/历史、真实夹具双讲 ASR/回声/口型、真实 V12 自适应收敛与重连全新控制器、100 周期异常恢复压力与资源/FD、双路径 demo/缺 helper、短墙钟 CLI 与 README 本示例执行。

### V13 边界与未验证项

- **仅离线合成系统事件**：真实 macOS 设备/系统音频中断通知、真实路由变化事件、真实声卡/时钟/热插拔/麦克风/扬声器/蓝牙/睡眠唤醒/网络断流未验证；V13 的 `system_interrupt_start/end`、`device_lost`、`stream_disconnected`、`switch_route`、`format_change`、`clock_regression/jump` 等均为调用方可控的离线生命周期/事件契约，不自动监听 OS 通知，不访问硬件/设备/权限/桌面。
- **格式/格式变化范围**：只支持 16 kHz mono PCM16LE 输入与 24 kHz mono PCM16LE 输出；所谓支持格式 `format_change` 仍仅接受同一支持格式（重建全新代次），其他采样率/声道/位宽/格式一律 `format_unsupported` 安全停用，需上游转换后显式 `recover` 并提交新内容。
- **不自动恢复内容**：切换/中断/掉线/格式拒绝/时钟失败/撤权/关闭后不保留旧文本/旧 PCM/旧播放句柄；恢复只重建空状态和传输/helper 资源，必须由 A 上游重新显式提交新音频/文本和重新建立播放；不自动续播、重试、重连网络、切模型/服务/凭据或做对话/角色策略。
- **单线程与回调只读**：`DeviceVoiceSession` 及相关 V09–V12 会话非线程安全，需同一线程驱动；frame/事件回调内禁止修改（仅只读诊断/属性），回调异常和重入会被隔离/计数但不能作为后台异步通知机制。
- **系统事件信封与历史有界**：事件信封为设备实例内单调（跨代次不重置，旧 token 先于信封拒绝）；历史/回执/转移/错误只保留配置上限的最近条目，诊断是脱敏工程计数而非完整审计/持久化日志；`transition_history` 不保存完整 cleanup 大对象；旧代次异步回调仅在回调进入 wrapper 后计数丢弃，不追溯已关闭底层 transport 的内部状态。
- **稳定性 CLI 口径**：`stability_v13.py` 为纯 Python 单进程、关闭 echo 的合成 V12 自适应路径（VAD/ASR 用无历史有界替身，驱动端真值不传 session）；短测只验证结构/安全/收支/生命周期/清理/资源，不是 1800 秒长期稳态、真实设备时钟、真实低频/高频故障或真实硬件压力结论；完整 1800 秒墙钟尚未在本轮执行，留待本线在干净最终提交上本地独立复验并记录脱敏证据；原生 helper 清理与 0 LSB 只在 demo 的 8 个代次路径验证，未做长时间原生并发/异常注入压力。

## 19. V14 原生音频设备事件桥接与离线验证（在 V13 上 opt-in）

V14 是**默认关闭**、显式 opt-in 的 macOS 原生音频设备事件边界：真实可编译的 Swift helper（`native_device_event_bridge.swift`）负责原生通知接收与规范化，Python 有界桥接（`device_event_bridge.py`）经编译后的 Swift helper 将规范化事件接入 V13 `DeviceVoiceSession`。V13 默认 API、门控、固定 TTS/ASR 配置、生命周期语义保持不变；V14 不处理 A 的内容/角色/策略，不自动提交文本/音频，也不新增音频硬件 I/O。

### 实际 macOS 通知与合成验证边界

- **live 原生接收入口（显式 opt-in；本阶段未执行真实监听）**：`NativeDeviceEventBridge(device, native_mode="live_macos")` 是唯一 live opt-in（默认 `native_mode="offline_synthetic"`，且仍需显式 `start()`）；`start()` 以 `--live-device-events --subscription-id ...` 启动编译后的 Swift helper。helper 用 CoreAudio `AudioObjectAddPropertyListenerBlock` 监听系统默认输出/输入/设备列表（`kAudioHardwarePropertyDefaultOutputDevice`/`DefaultInputDevice`/`Devices`）及当前默认设备的 `DeviceIsAlive`/`StreamConfiguration`/`NominalSampleRate`，用 `NotificationCenter` 观察本进程特定 `AVAudioEngine` 实例的 `.AVAudioEngineConfigurationChange`，用 `NSWorkspace.shared.notificationCenter` 的精确 token 观察 `willSleepNotification`/`didWakeNotification`。live 回调只构造轻量描述并异步入 `NativeNotificationStream` 有界队列（不阻塞回调、不在回调内查询 CoreAudio/规范化）；串行 worker 做 CoreAudio 快照查询、`NativeEventProcessor.process` 规范化并输出无 edge 的 normalized JSON；Python live 模式接受 `origin=live_macos` 的异步事件并在 `pump(wait_ms)` 空闲等待，无事件到点返回空列表，helper 意外退出/协议错误则 fail-closed。`AVAudioEngine` 观察仅针对本 helper 进程创建且**不连接/不启动**的特定 engine 实例，不观察系统/其他进程引擎；`NSWorkspace` 仅当前登录用户 workspace 的休眠/唤醒通知，不代表 iOS `AVAudioSession` 中断或全部音频系统中断（握手 `iosAvAudioSessionInterruptionAvailable=false`）。live 接收代码本阶段只编译/静态验证，不注册、不枚举、不打开任何真实设备/引擎/权限。
- **live 安装与竞态安全**：`LiveNativeReceiver.install()` 在串行 `controlQueue` 上原子安装；任一系统/设备监听注册失败即卸载已装项并返回失败。live 握手仅在安装成功后声明 `realListenersRegistered=true/ok=true`；失败时写 `realListenersRegistered=false/ok=false/error=native_listener_install_failed` 并退出非 0（Python live 握手校验显式失败 `native_listener_install_failed`，不宣称成功）。生命周期队列/回调队列/事件 worker 分离，CoreAudio 回调带 active/device generation token，`refreshDeviceListeners` 与 `uninstall` 递增 token、原子移除新/旧 block；迟到旧设备 block/旧回调由 worker validator 丢弃不误发。AVAudioEngine observer token 从 `NotificationCenter.default` 移除，NSWorkspace token 从其 `NSWorkspace.shared.notificationCenter` 逐个移除（不使用错误的 default center/self 注销）。live 主线程运行 `RunLoop.main.run(mode:before:)`，stdin 在后台 `StdinControlReader` 线程读取（不阻塞主 RunLoop），shutdown/EOF 时先失效并卸载监听再排空/退出；离线模式也使用同一 reader/stream/收尾路径。默认设备 property 风暴不再每次直接 `controlQueue.async`：`requestDeviceListenerRefresh` / `runCoalescedDeviceListenerRefresh` 按 active token+version 合并，同一 activeToken 同时最多一个 queued refresh worker（卸载/重装清 scheduled token 且保留 active/device token 校验与 stale callback 丢弃）；`refreshDeviceListenersLocked` 返回 false 且 receiver 仍 active/匹配 token 时，经 `stream.enqueueReliabilityLoss("native_device_listener_refresh_failed")` 进入既有 `reliability_lost` fail-closed 路径，不再被忽略后继续报可靠。
- **离线异步受控流（实际测试路径）**：`--offline-synthetic-events` 分支不创建 `LiveNativeReceiver`、不注册监听、不枚举设备、不实例化 AVAudioEngine、不打开硬件；握手同步写入 stdout 后才启动 stdin reader 和 stream worker，保证握手先于任何事件。stdin 命令 `{"op":"inject_synthetic","raw":{...}}` 由后台 reader 入同一 `NativeNotificationStream` 有界队列（默认容量 64，可 `--stream-capacity` 配置），worker 异步规范化并输出**无 edge/request 关联字段**的 normalized JSON；`finish()` 在 shutdown/EOF 前排空已入队项。离线与 live 的 handshake mode/listenersMode/origin 严格隔离：离线握手只允许 `offline_synthetic_events`/`realListenersRegistered=false`；离线 Python 桥接只接受 `synthetic_offline_native_notification`/`synthetic_lifecycle` 并拒绝 `live_macos`；live 模式只接受 `live_macos_events`/`realListenersRegistered=true` 且禁用 `inject_raw_event`（`live_mode_injection_disabled`），拒绝合成 origin。离线测试用内存/管道 raw 源覆盖与 live 相同的接收/握手/清理路径，不运行真实 live。Python 侧读取握手按 `max_line_bytes` 限制握手行，**不再拒绝或清空同一 read 的 remainder**：保留为 `line_buffer`，`pump/poll` 优先处理已缓冲的完整行（即使 helper 已退出或不再有后续输入），因此合法的握手+首事件粘包、分片握手/事件以及粘包中的行长上限都受支持；已退出子进程若管道含握手（尤其 live 安装失败握手）会先读取报告 `native_listener_install_failed`/`native_protocol_error`，不被 `helper_exited` 抢先掩盖。normalized 协议字段 `origin/source/kind/rejectCode/target` 等先做 `isinstance(str/bool/int)` 类型检查再 frozenset membership，传 list/dict 等统一 fail-closed `native_protocol_error` 并清理，不泄露 TypeError。
- **origin 与硬件格式边界**：offline 合成 raw 的 origin 为 `synthetic_offline_native_notification`（`source=coreaudio|av_audio_engine|appkit`）或 `synthetic_lifecycle`（仅离线测试/演示，非 macOS API）；live callback 为 `live_macos`。`live_macos` 回调原始 UID/名称仅在 raw 内做哈希/比较，不进入 normalized JSON；`routeId` 为有界 FNV-1a 哈希。**硬件格式不冒充 V13 双端逻辑 PCM**：live raw 快照只报告设备身份/alive/streamActive，不把单端硬件采样率/声道填成 V13 的 `inputSampleRate/outputSampleRate`；live 的 `device_sample_rate`/`device_has_changed`/`device_stream_configuration` 等未带显式逻辑格式字段时保守归一化为 `configuration_changed`（reason `native_hardware_configuration_changed`），running 下走 `reconnect` 重建空会话，不宣称 16k/24k 兼容也不误报 `format_unsupported`；只有显式 raw 逻辑格式夹具（`formatChanged`/`inputSampleRate...`）仍按 V13 16k/24k mono PCM16 规则归一化 `format_changed`/`format_unsupported`。`monotonicMillis()` 为开机毫秒，raw sequence/observedMs 上限改为安全整数 `9_007_199_254_740_991`（不再受旧 1e9 ms≈11.6 天限制），测试覆盖 `observedMs=2_000_000_000` 被接受。

### Swift helper 协议与规范化

构建：`python3 spikes/voice/build_native_audio.py`（同时构建 `macos_audio_renderer` 与 `macos_device_event_bridge` 到 gitignored `.build_v06/`）。参数：`--offline-synthetic-events | --live-device-events --subscription-id <safe-id> [--stream-capacity 1..256]`。stdin：离线 `{"op":"inject_synthetic","raw":{...}}`（legacy `raw_event` 别名仍映射到同一异步队列，忽略任何旧 edge 字段）、`{"op":"shutdown"}`；live 只接受 `shutdown`，`inject_synthetic` 等会被拒绝为 bounded rejected 事件。握手 schema `v14.device-event-helper-handshake.v1` / protocol `v14.native-device-event-protocol.v1` 包含 `streamMode="controlled_async_notification_stream"`、`edgeMetadata=false`、`ok/error`、`engineObserverScope="specific_process_av_audio_engine_instance"`、`workspaceObserverScope="current_user_workspace_sleep_wake_only"`；归一化事件 schema `v14.native-device-event.v1` 含 `subscriptionId`、严格递增 `nativeSequence`、`origin/source/sourceKind/selector`、`accepted/rejectCode`、`kind/reason/routeId/target/supported/format`、`rawSequence/rawObservedMs`、`emittedMonotonicMs`、`rawDeviceFieldsEmitted=false`，**无 `edgeEpoch/edgeSeq`**。raw schema `v14.raw-native-event.v1`：

- `source`：`coreaudio`（`kind=property_changed`，`selector` ∈ `default_output/default_input/devices/device_alive/device_stream_configuration/device_sample_rate/device_has_changed`，可带 `target=output|input` 及 raw 设备/逻辑格式夹具字段）、`av_audio_engine`（`kind=configuration_changed`，可带逻辑格式字段/`formatChanged`）、`appkit`（`kind=will_sleep|did_wake`）、`synthetic_lifecycle`（生命周期动作 + 测试用 `reliability_lost`）。raw 字段类型/边界/枚举非法或超限归一化 `accepted=false`（`invalid_raw_event|unsupported_raw_event`），不崩溃、不改状态/快照/序号。
- **乱序/重复**：raw `sequence` 严格递增（重复 `duplicate_event`、更小 `out_of_order_event`），`observedMs` 回退 `out_of_order_event`，被拒事件不更新已接受序号/快照；raw sequence/observedMs 使用安全整数域而非 1e9 上限。**格式**：显式逻辑格式夹具满足 `inputSampleRate=16000 && outputSampleRate=24000 && 输入/输出声道=1 && sampleWidth=2` 时 `format_changed(supported=true)`，其余显式字段为 `format_unsupported(supported=false, format 为 bounded 整数)`；无显式逻辑格式的硬件配置变化→`configuration_changed(native_hardware_configuration_changed)`。**路由/重连**：默认输出/输入身份变化→`route_changed`；同名新 UID/失联后同名或同 UID 恢复/显式 `reconnected`→`same_name_reconnect`；断流/失活→`stream_disconnected`/`device_lost`；AVAudioEngine 配置变化→`configuration_changed`；AppKit 休眠/唤醒→`system_interrupt`/`system_resume`。Swift stream 队列溢出生成 `kind=reliability_lost`（`source=native_bridge`, reason `native_stream_backlog_overflow`）并走同一规范化输出。

### Python 有界桥接 API 与状态映射

`NativeDeviceEventBridge(device, *, helper_path=None, native_mode="offline_synthetic", max_queue_events=16, max_line_bytes=8192, max_inflight_raw=32, max_results=32, handshake_timeout_ms=2000, command_timeout_ms=1500, close_timeout_ms=500)`；构造时默认关闭/不启动进程/不注册监听（`DEFAULT_DEVICE_EVENT_BRIDGE_ENABLED=false`）。`native_mode="live_macos"` 为显式 live opt-in；`inject_raw_event` 在 live 模式禁用。显式方法：`start()`（按 mode 启动对应 helper 并校验握手/协议/订阅/模式严格匹配）、`inject_raw_event(raw)`（仅 offline；写 `inject_synthetic`，无 Python 规范化回退；在途 raw 达上限时返回可重试 `raw_inflight_overflow` 显式背压，不丢事件/不 fail-close）、`poll_native(wait_ms=0, max_lines=None)`（仅读取/校验/入有界队列；offline 等待 pending 响应，live 空闲等待到 timeout 返回 0）、`pump(wait_ms=0, max_events=None)`（offline 等待 pending 归零或超时 fail-closed，live 等待事件或空闲返回；随后派发队列）、`dispatch_pending(max_events=None)`、`resubscribe()`（清理旧 helper/管道、丢弃队列/在途、新订阅/新 Swift 快照）、`recover(route_id=None)`（仅显式宿主恢复）、`close()`（shutdown/超时 kill/关闭管道，幂等）；属性 `enabled/started/closed/native_mode/subscription_id/subscription_generation/helper_path/safety_held`。诊断 schema `v14.device-event-bridge.diagnostics.v1`，结果 schema `v14.device-event-bridge.result.v1`，脱敏无路径/token/raw UID/名称/原始音频。

- **所有权与代次隔离**：helper 无 token 通道、不传/不重构 V13 token；桥接只在本进程派发时读取当前原 token。offline/live 队列项记录订阅代次与 epoch；**显式 `recover()`、外部宿主 generation 变化、公开 `resubscribe()`** 都会：丢弃排队/在途 raw、关闭旧 helper 管道（丢弃管道内迟到事件）、递增订阅代次并启动全新 helper 订阅（Swift 规范化快照归零），再绑定当前 V13 generation；迟到旧事件/旧原生快照不能污染新代次。普通**桥接自身**引起的代次变化（如同一批路由切换/中断解除/同名重连）不重启订阅，按队列顺序派发保持语义；测试覆盖同批 `system_interrupt`+`system_resume` 以及 `route_changed`+`same_name_reconnect`。
- **状态映射**（保守，不绕过门控）：`route_changed` running/interrupted→`switch_route`（interrupted 保持 hold 并轮换 token）；`same_name_reconnect`/`configuration_changed` running→`reconnect` 空会话、interrupted→held `device_lost`、stopped/error 抑制；`device_lost`/`stream_disconnected` 按 V13 语义（interrupted 保持 hold）；`format_changed` running→`format_change(16k/24k)`，`format_unsupported` running→标准安全拒绝/error（active 唯一回执、lip 0），interrupted/stopped/error 由 V13 门控拒绝且不改 token/序号；`system_interrupt` running/interrupted→`system_interrupt_start`，stopped/error 抑制；`system_resume` interrupted→`system_interrupt_end`（正常重建空 running；hold 损失转 error 需显式恢复），running/stopped/error 抑制。桥接不调用音频/文本/推进入口，不自动续播或恢复。
- **事件可靠性 fail-closed 与 hold 所有权**：任何桥接队列满、Swift `reliability_lost`（含 live 设备监听刷新失败）、运行中 helper 意外退出/超时/协议/写失败，都视为事件可靠性丧失：若当前 V13 running 且桥接拥有当前 generation（未被外部换代/撤权/关闭），桥接调用 `system_interrupt_start` 形成**桥接拥有的** safety 中断保持（`_safety_held=True`，`hold_ownership=bridge_safety`），产生**唯一终态回执**、口型归零、活动句柄失效；若已处于桥接 safety hold 则保持原 hold，不产生第二回执；若当前 V13 处于**普通已有中断保持**（非桥接 safety 产生），只记录 `existing_interrupt_preserved`，**不设置 safety_held/不接管 hold/不调用第二中断、不改 token/回执/状态**；外部已换代、已 revoked/closed、stopped/error 不误伤、不改其终态/状态。桥接进入 `reliability_lost/failed`，清空队列并清理 helper。
- **普通 V13 中断保持、恢复/重订阅安全停用**：普通 V13 系统中断 hold 必须保持到对应结束事件；`recover()` 遇到非桥接拥有的 interrupted 明确拒绝（`device_interrupted/existing_interrupt_preserved`），不会主动 `system_interrupt_end` 或绕过 hold 内叠加损失；可用 `resubscribe()` 重建监听/新 Swift 快照继续接收 `system_resume`（无损失→新空 running；叠加损失→error 需显式 `recover()`）。`recover()` 从 error/stopped/safety hold 恢复 running 后或 `resubscribe()` 重建 helper 时，若 helper 重启/握手失败，立即对刚恢复/当前归属 running 代次执行 safety interrupt 安全停用并清理 helper（`unmonitored_fail_closed` 计数），保留失败码且可再次显式 `recover()` 重试；普通中断保持下 resubscribe 失败只保留原 hold 并可重试。`resubscribe()` 在 `safety_held` 时拒绝（`event_reliability_lost/explicit_recovery_required`）并确保没有 helper 孤儿进程，需显式 `recover()`。可重试的**注入前**显式背压 `raw_inflight_overflow` 不触发 fail-closed。旧行为中“队列满静默丢新事件”和“helper 退出仅清桥接”已移除。
- **有界与清理**：队列/在途 raw/行/行缓冲/结果/错误历史有界；非法 raw 参数/超大/不可序列化返回稳定错误，非法 Swift raw 经同一路径拒绝不崩溃；协议/握手错误/非单调 normalized 序列/非法 origin/意外 edge 字段 fail-closed 清理；`start/resubscribe` 握手超时、事件响应超时、helper 异常退出、`close` 有界等待/强制 kill/管道关闭、设备 `revoke`/`close` 自动清理并丢弃队列（`terminal_dropped`）均有计数与诊断；错误码含 `native_unavailable`、`bridge_not_started`、`bridge_closed`、`native_protocol_error`、`native_helper_exited`、`native_handshake_timeout`、`native_event_timeout`、`native_write_timeout`、`native_listener_install_failed`、`event_reliability_lost`、`raw_inflight_overflow`、`raw_event_too_large`、`invalid_raw_event_argument`、`live_mode_injection_disabled`、`device_interrupted`、`device_closed`/`device_revoked`；诊断字段含 `hold_ownership` 与计数 `existing_interrupt_preserved`/`unmonitored_fail_closed`/`resubscribe_rejected_safety`。

### 对 A 上游对接示例（需先构建 helper；离线合成通知）

```python
from device_event_bridge import NativeDeviceEventBridge
from device_voice import DeviceVoiceSession
from native_scene import V06_VAD_CONFIG
from stability_v11 import BoundedNullAsrTransport, BoundedSyntheticTransport
from streaming_asr import AsrConfig

device = DeviceVoiceSession(
    device_id="v14-demo-device",
    session_id="v14-demo-session",
    scope_id="v14-demo-scope",
    tts_transport_factory=lambda: BoundedSyntheticTransport(
        chunk_ms=10, segment_ms=200
    ),
    asr_transport_factory=lambda: BoundedNullAsrTransport(),
    session_options={
        "render_backend": "python",
        "echo_enabled": False,
        "voice_enabled": True,
        "lip_capable": True,
        "barge_in_enabled": False,
        "vad_config": V06_VAD_CONFIG,
        "asr_config": AsrConfig(final_timeout_ms=None),
        "startup_fill_samples": 320,
        "max_queue_samples": 640,
    },
)
token = device.start()["token"]
bridge = NativeDeviceEventBridge(device)
assert bridge.enabled is False
handshake = bridge.start()
assert handshake["real_listeners_registered"] is False
assert handshake["token_channel"] is False
bridge.inject_raw_event({
    "schema": "v14.raw-native-event.v1",
    "source": "coreaudio",
    "kind": "property_changed",
    "selector": "default_output",
    "sequence": 1,
    "observedMs": 10,
    "deviceUID": "synthetic-route-a",
    "deviceName": "Synthetic Output A",
    "alive": True,
    "streamActive": True,
})
result = bridge.pump(wait_ms=1000)[0]
assert result["kind"] == "route_changed"
assert result["outcome"] == "applied"
assert device.state == "running"
assert device.route_id == result["route_id"]
closed = bridge.close()
final = device.close()
assert closed["cleanup_ok"] and closed["helper_exit_code"] == 0
assert device.closed and device.voice_enabled is False
```

### CLI、复验命令与本次验证边界

```bash
python3 spikes/voice/build_native_audio.py
python3 spikes/voice/demo_v14_device_events.py --offline-only --json
python3 spikes/voice/demo_v14_device_events.py --require-native --json
(cd spikes/voice && python3 -W error -m unittest test_device_events.py -v)
python3 -W error -m unittest discover -s spikes/voice -p 'test_*.py' -v
git diff --check
```

- **双模式离线演示**（`demo_v14_device_events.py`，报告 schema `v14.device-event-demo-report.v1` / 摘要 `v14.device-event-demo.v1`）：`--offline-only` 与 `--require-native` 均必须使用编译后的 Swift helper 离线合成异步流路径（没有纯 Python fallback）；握手声明 `streamMode=controlled_async_notification_stream/edgeMetadata=false`；覆盖活跃播放路由切换终态回执 `consumed_frames>0`/口型归零/旧 token 句柄拒绝且不自动续播、同名重连、AVAudioEngine 配置变化重建、断流 error 需显式 `recover` 且普通路由通知不复活、支持格式重建/不支持格式安全拒绝需显式恢复且错误态格式通知不复活、AppKit 休眠中断保持/中断期路由更新/中断期失联转 error 需显式恢复、合成生命周期源明确区分、重复 raw 序列拒绝且当前会话不受影响、每次显式 recover 重置 native 订阅（3 次 recover/helper_restarts/native_state_resets=3）并保持旧内容不重放、最终 helper 退出码 0/管道关闭/无强制 kill/清理无错；摘要脱敏无路径/token/设备名/原始音频。缺 helper 时 `--require-native --helper-path ... --json` 退出 3、`ok=false`、`summary=null`、`error=native_unavailable`，输出不含路径。
- **专项回归与离线异步路径复验方式**（`test_device_events.py`，29 tests）：离线无需硬件也不运行 live，使用 `--offline-synthetic-events` 的 Swift 后台 stdin reader → 有界 `NativeNotificationStream` → worker 无 edge 异步输出 → Python 桥接读取，验证同一接收/握手/清理路径：直接 helper 测试覆盖握手先于事件、非法命令/非法 raw 不崩溃、重复乱序、大 `observedMs`、硬件配置保守 `configuration_changed`、AppKit/synthetic_lifecycle origin 与无 edge；协议桩回归握手+首事件同一次写入、分片握手/事件、无后续输入 pump 缓冲首行、粘包行长上限、已退出子进程安装失败握手优先，以及 origin/source/kind/rejectCode list/dict 字段类型安全 fail-closed 清理；桥接专项覆盖默认关闭/模式校验/缺 helper/终态拒绝、活跃播放回执与口型归零/无自动续播、同名重连/AV 配置/断流/格式/停止态门控/中断保持叠加损失恢复、队列满 + Swift `reliability_lost` + helper 异常退出/握手与事件超时/协议错误时 fail-closed 中断当前活跃播放（唯一回执/口型零）与显式 recover、可重试注入前 `raw_inflight_overflow` 背压、外部 generation/显式 recover/resubscribe 丢弃 queued+在途/管道内迟到事件并重置旧 Swift 快照、恢复/重订阅 helper 重启/握手失败后安全停用并显式重试、safety_held 时拒绝 resubscribe 无孤儿 helper、普通 V13 中断 hold 所有权（recover 拒绝解除/不绕过叠加损失/resubscribe 重建监听接收 system_resume）、同批正常 `system_interrupt`+`system_resume`/`route_changed`+`same_name_reconnect` 顺序语义、live 模式协议桩空闲等待/安装失败不虚报（协议桩不发原生事件，不注册任何真实监听）、跨会话/无 token 通道、撤权/关闭自动清理、demo 双模式/脱敏、README 本节示例执行；另静态回归 Swift 源码主线程 RunLoop/后台 stdin reader、NSWorkspace 精确 token、特定 AVAudioEngine 观察者、刷新 coalesce/单 queued worker/刷新失败 `native_device_listener_refresh_failed` reliability_lost/回调失效校验、无逻辑硬件格式字段、安全整数域。原生 helper 未构建时依赖 helper 的用例明确 skip（实际验收前必须执行构建命令）。
- **本阶段边界**：真实 CoreAudio/AVAudioEngine/NSWorkspace live 接收代码只完成 Swift 编译与静态/离线同路径验证，**未执行真实设备监听、设备枚举、音频引擎/硬件 I/O、真实睡眠唤醒或任何系统权限**；live Python 路径仅用协议桩验证握手/空闲等待/失败不虚报，协议桩不发事件、不注册监听；不执行常驻观察；真实设备/声卡/蓝牙/热插拔/系统中断/权限/跨 macOS 版本行为未验证；离线 helper 仅接受桥接/受控 stdin 写入的 bounded raw JSON，不构成对恶意任意长 stdin 的独立安全边界（Python 桥接对行/队列/在途/超时有界）；完整 1800 秒/长时稳定性不在 V14 本轮范围。
- **本轮实际运行**：`python3 spikes/voice/build_native_audio.py` 实际编译成功 `macos_audio_renderer` 与 `macos_device_event_bridge`；`test_device_events.py` **29 tests OK**、`test_device_lifecycle.py` 38 tests OK；`python3 -W error -m unittest discover -s spikes/voice -p 'test_*.py' -v` **423 tests OK**；`demo_v14_device_events.py --offline-only --json` 与 `--require-native --json` 均 `ok=true`（15 条 raw 注入、14 accepted、10 applied、1 held loss、1 format rejected、3 次显式 recover 且 native_state_resets/recovery_resets=3、16 代次、route_switch=2/reconnect=2/format_change=1/format_rejections=1/interrupt_start/end=2/2/device_lost=1/stream_disconnected=1，helper 退出码 0、`cleanup_ok=true`、`pipes_closed=true`、无强制 kill、checks 全 true，streamMode/edgeMetadata 验证通过），缺 helper 退出 3 且 `ok=false/summary=null/error=native_unavailable`；脱敏证据留存 `spikes/voice/.build_v06/v14-dsh/`（gitignored）。V13 原 38 tests 与全量回归保持通过；真实 live 监听/硬件仍未执行。

## 20. V15 单所有者有界语音运行循环

V15 在 V13 `DeviceVoiceSession` 与 V14 `NativeDeviceEventBridge` 之上增加**默认关闭、显式启动**的单所有者、有界、可停止语音运行循环 `DeviceVoiceRuntime`（`device_voice_runtime.py`）。V15 不复制/替代 V13 语音引擎或 V14 Swift helper：一个名为 `v15.voice-runtime` 的工作线程在 `start()` 后独占设备与桥接，宿主通过有界任务队列提交音频/推进/播放控制与离线 Swift 原生通知，不再手动轮询 `bridge.pump()`。V01–V14 默认 API、配置、门控、TTS/ASR 固定配置保持不变；V15 不做内容/角色/对话策略、不自动恢复或续播已中断播放，仅受控离线验证（明确拒绝 `native_mode="live_macos"`，不注册真实监听、不枚举设备、不开麦/扬声器/录音/播音、不触碰权限/磁盘/凭据/网络）。

### API 与执行语义

```python
from device_voice_runtime import DeviceVoiceRuntime, RuntimeTask, VoiceRuntimeError
runtime = DeviceVoiceRuntime(
    device,                      # DeviceVoiceSession（默认 initialized；也接受已 running）
    helper_path=None,            # 可选编译后离线 Swift helper 路径
    max_pending_commands=16,     # 普通+原生事件共享有界容量
    max_control_pending=4,       # diagnostics/recover/resubscribe 辅助控制队列硬上限（1..64）
    idle_poll_ms=25,             # 空闲 Condition.wait 周期（非忙等），事件任务唤醒即时
    event_timeout_ms=1500,       # 单次 Swift 异步事件等待上限（fail-closed）
    event_burst_limit=8,         # 事件风暴下公平性：最多连续事件后让出普通命令
    max_recent_tasks=32,         # 有界诊断历史（仅 id/op/status/error_code/耗时等）
    max_recent_errors=16,
)
```

- **默认关闭/显式启停与单一所有权**：`DEFAULT_DEVICE_VOICE_RUNTIME_ENABLED=false`；构造不创建线程、不启动 helper/设备，并强制显式传入的 `bridge` 必须绑定同一 `device` 对象（否则 `ValueError`）。`start(timeout_ms=None)` 在进程内全局锁下先认领 device+bridge 所有权（对象弱引用 owner 标记），再启动 worker；两个 runtime 对同一 device 或 bridge（无论原本 initialized 或 running、顺序或并发 start）只能有一个成功，输家立即 `runtime_ownership_conflict` 且不启动线程/不改资源/不尝试接管；未取得所有权或已失败清理的实例调用 `close()`/`stop()`/`revoke()` 不触碰 device/bridge（结果 `resources_owned=false`/`device_touched=false`，只关闭自身运行时），不会误关其他 runtime 的资源。成功启动后设备 initialized/stopped 时由 worker `start()`，已 running 则收养；桥接未启动则 `start()`，已启动则收养；返回脱敏握手/transfer 摘要。`stop(timeout_ms=None)` 在当前 token 可用时停止 V13 设备并关闭桥接（回收 Swift helper），终止 worker；重复 `stop()` 返回 `duplicate=true`；`revoke(reason, timeout_ms=None)` 优先撤权 V13、清挂起、关闭桥接并终止 worker，重复返回 duplicate；`close(timeout_ms=None)` 优先清空/拒绝挂起请求、关闭桥接与设备、回收 worker 并返回 cleanup/helper 退出摘要；重复 `close()` 幂等 `duplicate=true`；也可用 `with DeviceVoiceRuntime(...):` 自动 `close()`。停止/撤权后到最终 close 前仍保留所有权，避免旧实例之后误关被新实例接管的资源；close 完成、启动失败清理、启动取消清理或 worker crash 清理后释放所有权（含已 running 设备收养失败且超时取消时只在清理中关闭本 runtime 启动的非活跃资源，不关闭既有活跃 device；失败实例 close 再次确认不触碰）。`recover(route_id=None)` 显式调用 V14 `bridge.recover()`（保留 V14 safety hold/普通中断 hold 约束）；`resubscribe_native()` 重建桥订阅（普通 V13 中断保持下可重建监听以接收对应 `system_resume`，`safety_held` 时 V14 约束仍拒绝）。V15 从不自动恢复播放或重建会话。
- **启动超时/启动中终止边界**：`start(timeout_ms=...)` 超时设置协作取消标志并立即抛 `runtime_start_timeout`（`dispatched=true`），worker 在 device.start/bridge.start 返回后的安全点及发布 running 的同一锁内检查取消，迟到启动绝不进入 running/工作循环，而是清理本 runtime 启动的资源、释放所有权并退出；`close`/`stop`/`revoke` 在 `starting` 期间不再抛错，而是登记终止请求并等待 worker 收尾（默认等待 5 秒或以 `timeout_ms` 为界）。如果已进入 `device.start()`/`bridge.start()` 等外部 Python 调用且该调用本身长时间阻塞，线程无法被强制抢占：超时等待会以 `runtime_timeout`（`dispatched=true`，detail `external_start_call_still_running`）返回，停止请求保持；外部调用返回后 worker 仍执行取消清理且不继续运行，之后再次 `close()` 可取得关闭结果；这是协作取消边界，不是强杀任意外部阻塞调用。
- **单一 worker/重入与异常**：`start()` 后只有 worker 调用 V13/V14；宿主不得直接操作注入的 `device`/`bridge`（只读属性/快照可用）。V13 回调（如 `frame_observer`）在 worker 线程触发时，任何阻塞式 runtime 调用（`submit`/同步方法/`start`/`stop`/`revoke`/`close`/`recover`/`wait_until_idle`）以及未完成 `RuntimeTask.result()` 都以 `runtime_reentrant` 立即拒绝而不是死锁；回调内 `diagnostics()` 返回安全缓存/紧凑诊断不阻塞；回调结束后 runtime 仍可用并计数 `rejected_reentrant`。worker 循环若抛出 `BaseException`（含回调/底层非普通异常），`_worker_crash` 先以 `runtime_worker_crashed` 完成在途 `RuntimeTask` 并置位 done，清空挂起队列（`runtime_worker_exited`）唤醒所有等待者，再尽力关闭 bridge/device、释放所有权并结束 worker；初始化阶段任何 `BaseException` 都会被捕获并执行清理后使 `start()` 抛出原异常/清理摘要，不存在 assert 或未唤醒/孤儿路径。初始化失败清理会设置终态、记录错误并回收线程与占用资源；`start()`/`close()` 等不依赖 assert。
- **时钟/渲染归属**：worker 不运行后台音频时钟、不在空闲轮询时推进设备时钟；宿主提交 `advance_output(ms, device_clock_ms=..., clock_ms=...)`（或通用 `submit("advance_output", ...)`）由 worker 串行调用 V13，V13 继续拥有每代次时钟连续性、实际消费源帧、终态回执与口型归零。`push_input`/`start_text_turn`/`append_text_segment`/`end_text_input`/`interrupt_playback`/`cancel_playback`/`finish_input`/`cancel_input`/`begin_input_turn`/`set_voice_enabled`/`drain_events` 均有同步方法及对应 `submit_*` 异步方法（或通用 `submit(op, *args, timeout_ms=..., **kwargs)` 返回 `RuntimeTask`）；`native_event(raw, timeout_ms=...)` 仅经编译 Swift 离线异步流规范化并派发到 V13，无纯 Python 假事件回退。
- **有界队列/控制通道/公平性**：普通命令与原生事件共享 `max_pending_commands` 容量，队列满在提交时明确抛 `runtime_queue_full`（不静默丢弃；可重试背压，计数 `rejected_queue_full`/`queue_full_backpressure`）。控制分两条通道：① `close`/`revoke`/`stop` 独立紧急通道，始终最高优先、可抢占控制洪水并先于事件/普通任务执行，重复/并发调用合并到同一生命周期任务（每操作至多一个排队项，紧急队列有界，重复操作返回同一等待/缓存结果），用于终止优先；② `diagnostics`/`recover`/`resubscribe_native` 辅助控制队列硬上限 `max_control_pending`（默认 4，1..64），满时提交抛 `runtime_control_queue_full`（计数 `control_queue_rejected`）；多个并发 diagnostics 合并到同一排队任务共享结果（`diagnostics_coalesced`/`control_coalesced`），recover/resubscribe 同一操作已在排队/执行时拒绝 `runtime_control_in_progress`（`control_in_progress_rejected`），辅助队列 FIFO 不越过更早排队控制；指标另有 `aux_processed`/`urgent_processed`/`control_peak` 与诊断 `queue.aux_controls_current`/`urgent_controls_current`/`controls_peak`/`aux_control_capacity`。公平调度：紧急通道 > 待处理原生事件（最多连续 `event_burst_limit` 个，有普通/辅助任务等待时让出）> 辅助控制与普通命令交替让出（`yield_last` 记录），原生事件排队优先于后续普通音频；控制洪水不阻止 worker 非阻塞泵桥接，也不饿死普通音频进度或 close/stop/revoke 终止。**可观察顺序边界**：一个 worker 任务内部原子完成；在任务边界处按上述调度选择下一任务，因此事件先应用并切换代次后，任何已排队的旧音频命令将因旧 token/句柄被 V13 拒绝而不会作用于新会话；已开始执行的普通任务在其回调返回/任务完成后才到达边界（此完成顺序记录在有界 `recent_tasks`）。空闲时 worker 在 `Condition.wait(idle_poll_ms)` 上阻塞并由新提交条件通知立即唤醒（事件任务唤醒即时），同时周期性非阻塞泵 V14 桥接（离线无 edge 异步流/未来共享 live 路径），无忙等；空闲轮询不推进音频时钟。
- **所有权、精确控制、载荷冻结、取消/超时/重复**：`submit` 在入队时把当前 `DeviceToken`（或当前 `DevicePlaybackHandle`）绑定进命令；V13 仍验证**原始对象身份、owner/generation/state**，所以旧代次、旧播放、跨实例 token/handle、`dataclasses.replace`/反序列化重建 token 均无法作用到新会话；V15 不跨进程传递/重构 token，生命周期结果/诊断中的 token 为安全描述 `to_dict()`。**延迟打断/取消**：`interrupt_playback`/`cancel_playback` 省略或传 `handle=None` 时捕获提交时当前活动句柄；若提交时没有活动句柄，则绑定“无目标”标记，worker 执行时直接返回 `False` 而不调用设备，不会误伤排在它前面的 `start_text_turn` 随后创建的播放；已有活动句柄的普通无 handle 打断/取消仍精确绑定该句柄。**可变载荷**：`push_input` 在提交时把 `bytearray`/`memoryview` 快照为不可变 `bytes`（其他非 bytes-like 提交即 `invalid_audio_payload`），`native_event` 在提交时递归冻结 JSON 标量/Mapping/list/tuple 快照（非字符串 key/非不可变 JSON 对象提交即 `invalid_native_event_argument`），调用者随后修改原对象不会影响已排队任务。`RuntimeTask` 支持 `done()`、`cancel()`、`result(timeout_ms=...)`、`status`（`queued/running/completed/failed/cancelled/timed_out/rejected`）。取消或宿主等待超时只对**尚未派发**的普通/事件任务生效：从队列移除、状态 `cancelled`/`timed_out`，worker 永不再执行（无迟到生效）；worker 在派发前也检查任务 deadline，过期直接 `timed_out` 不执行；所有取消/超时/过期/拒绝/完成任务都会清空其 args/kwargs 载荷。已派发/正在执行的任务不可中途取消（超时返回 `dispatched=true` 的 `runtime_timeout`，任务仍原子完成并可在诊断中观察）；控制/生命周期任务不会因等待超时被丢弃。队满拒绝、关闭/停/撤权清空均以明确错误完成挂起 `RuntimeTask`（`runtime_closed`/`runtime_stopped`/`runtime_revoked`/`native_failure_pending_cleared`），不会悬挂等待者。
- **recover/resubscribe 失败不清空与代次隔离**：`submit_recover`/`submit_resubscribe_native` 不再在提交时清空任何普通音频或原生事件；只有 worker 真正成功执行 `bridge.recover()`/`bridge.resubscribe()` 后才清空当时挂起的普通/事件旧任务（标记 `stale_generation`、计数 `pending_rejected_recovery`），且不触碰仍在排队的辅助/紧急控制。无效/失败控制（如 running 上无效 recover 抛 `device_already_running`、普通 V13 中断保持下 `device_interrupted`、resubscribe 拒绝）不清空挂起音频/事件，队列中这些任务继续按调度派发（旧 token 由 V13 拒绝或当前任务正常完成）；对齐调度在非紧急控制前优先处理原生事件，因此已排队原生中断事件不会因无效 recover 被吞掉。成功恢复/重订阅后，恢复期间并发提交到旧订阅/旧代次的普通/事件任务会被保守拒绝为 `stale_generation`，不会误投到新代次；新代次/新订阅后需由宿主重新提交新工作（仍不自动续播）。
- **停止/撤权/关闭优先与清理**：`stop`/`revoke`/`close` 立即在锁内标记终态并清空/拒绝挂起普通/事件/辅助控制任务（保留 close 优先等既有顺序）；正在执行的任务原子完成后执行紧急控制任务。`close`/`stop`/`revoke` 在 worker 内关闭桥接（收尾 Swift helper，要求 `helper_exited=true`、`pipes_closed=true`、`helper_exit_code=0`、`cleanup_ok=true`、`helper_forced_kill=false` 正常路径）并停止/撤权/关闭设备；worker 线程退出后宿主调用 `worker_thread_alive`/`worker_exited` 与诊断 `worker.alive=false` 可核实；重复停止/关闭幂等（缓存结果 worker_exited 也会在 worker 退出后同步）。关闭后任何提交立即抛 `runtime_closed`/`runtime_stopped`/`runtime_revoked`。
- **V14 约束与可靠性丧失**：队列数据只有界暂存不写诊断/不落盘；`native_event`/后台桥接检测到 helper 异常退出、超时、协议错误或 `reliability_lost` 时保持 V14 fail-closed（V14 对当前归属 running V13 做安全中断保持，唯一终态回执、真实已消费帧、口型归零）；runtime 记录 `bridge_failed/native_failure_code`、清空并拒绝挂起普通/事件任务，后续普通/事件提交以对应失败码拒绝（如 `native_helper_exited`/`event_reliability_lost`），直到显式 `recover()`/`resubscribe_native()`；普通 V13 中断保持期间发生 helper 失败时 `recover()` 仍按 V14 拒绝 `device_interrupted`，不擅自 `system_interrupt_end` 或绕过叠加损失；显式恢复后新代次从空状态开始，绝不自动重播旧音频/文本。
- **脱敏有界诊断与结果**：`diagnostics(timeout_ms=...)` 返回 `v15.voice-runtime.diagnostics.v1`：顶层 `schema/default_enabled/enabled/state/worker/config/policy/queue/snapshot/counters/recent_tasks/recent_errors/pending_rejected/device/bridge`（`device` 为 V13 有界脱敏诊断含真实回执/口型/计数，`bridge` 为 V14 有界脱敏诊断）；`recent_tasks` 仅含 task id/operation/priority/status/dispatched/generation/duration_ms/error_code（绝不含 PCM/raw 事件/文本内容/路径/凭据），`config` 含 `max_pending_commands`/`max_control_pending`/`event_burst_limit` 等；`policy` 标明 urgent 通道、辅助队列 FIFO/合并/公平调度与处理边界；`queue` 含普通/事件容量当前峰值/在途、`aux_controls_current`/`urgent_controls_current`/`controls_peak`/`aux_control_capacity`/`event_streak`/`yield_last`；`snapshot` 含设备状态/generation/route/是否有 token/handle/当前口型/缓冲/失败码。不存原始音频/原始事件体；token 仅描述性字典。`RuntimeTask.result()` 返回 V13 操作结果（push 接受样本数、advance 的 `VoiceSessionEvent` 列表、播放句柄/布尔等），原生事件返回 V14 结果列表，生命周期返回 `v15.voice-runtime.result.v1` 摘要（含清理、worker、桥关闭/helper 回收、设备 transition 脱敏副本、pending_rejected 等）。

### 离线演示与可复验命令

```bash
python3 spikes/voice/build_native_audio.py
python3 spikes/voice/demo_v15_voice_runtime.py --offline-only --json
python3 spikes/voice/demo_v15_voice_runtime.py --require-native --json
# 缺 helper 显式退出 3、ok=false/summary=null/error=native_unavailable：
python3 spikes/voice/demo_v15_voice_runtime.py --require-native --helper-path /tmp/v15-missing-voice-runtime-helper --json

# 短墙钟稳定性（自动回归/本轮短测；非长测）：
python3 spikes/voice/stability_v15.py --seconds 2 --cycle-seconds 0.4 --tick-ms 20 --json
# 完整 1800 秒留待独立本地复验（记录 UTC 起止、真实耗时/CPU/RSS/FD/线程/队列/进度/回执/清理/通过条件）：
python3 spikes/voice/stability_v15.py --seconds 1800 --cycle-seconds 12 --tick-ms 20 --json
```

演示实际用编译后的 Swift helper 离线异步流（握手 `streamMode=controlled_async_notification_stream/edgeMetadata=false/realListenersRegistered=false`）覆盖：默认关闭/显式启动、空闲时 worker 自动接收原生事件（无手动 pump）、活跃播放同名重连的真实消费帧回执/口型零/旧 token 与旧句柄拒绝、系统中断/恢复、`reliability_lost` 安全停用+唯一回执+口型零+显式 `recover()` 新代次可继续、关闭幂等与 helper/worker 清理；报告 `v15.voice-runtime-demo-report.v1`/`v15.voice-runtime-demo.v1` 脱敏。

稳定性 CLI 以真实单调墙钟驱动 V15 合成 PCM 输入与 `advance_output`（宿主提交、worker 执行），按 `--cycle-seconds` 间歇发送 Swift 离线原生事件（路由切换、同名重连、AVAudioEngine 配置重建、休眠唤醒对）并保持活跃播放真实消费回执；记录 `started_utc/ended_utc/monotonic_elapsed_s/loop_elapsed_s`、CPU 用户/系统时间/比率、maxrss 开始/结束/增量、FD、线程数/worker 线程退出、队列峰值/在途、ticks/advance/消费帧/原生通知/重建/回执/口型、期望调度下限与间隔、错误列表、cleanup（worker/helper/device）、`pass_conditions`：除原有消费/输入/回执/口型/错误/队列/可靠性/清理/线程/FD/RSS/CPU 条件外，进度不再只要求 `ticks>=1`/`native_notifications>=1`，而是按请求时长计算并校验—`ticks_duration_density`（`ticks >= min_ticks_required`，`min_ticks_required` 取名义 tick 数 40% 与按真实 loop 时长 20 ticks/s 的较小值且至少 1，兼顾慢机器/短测与长时停滞检测）、`advance_progress_density`（`advance_calls >= ticks` 且累计推进毫秒至少 `ticks * advance_ms`）、`progress_without_long_stall`（记录 `max_progress_gap_s` 并限制 ≤ `max(2.0, tick_s*20)`，避免把睡眠/长停顿当作连续推进）、`cycle_schedule_progress`（`expected_cycles_min = floor(seconds/cycle)-1` 的周期动作下限）、`native_notifications_applied`（通知数至少 `max(1, expected_cycles_min*5)` 且全部 applied、无 suppressed/rejected）、`notification_schedule_gap_bounded`（记录 `max_notification_gap_s` 并限制 ≤ `max(2.0, cycle*1.5+1)`）。`progress` 同时记录 `nominal_ticks/min_ticks_required/expected_cycles_min/expected_native_notifications_min/min_required_native_notifications/actual_tick_rate_hz/nominal_tick_rate_hz/max_progress_gap_s/progress_gap_limit_s/max_notification_gap_s/notification_gap_limit_s` 与周期/通知/回执/重建计数；短测（如 0.35s/0.25s）仍可运行并显式按短时长下限判定，不把短测当作 1800 秒已完成。报告 schema `v15.voice-runtime-stability-report.v1`，脱敏不含路径/原始音频/凭据；短测或自动回归不声称已完成 1800 秒长时稳定性。

- **本轮实际运行（验收退修后短测，不声称 1800 秒已完成）**：既有编译 Swift helper 复用（未改 Swift/构建脚本）；`test_voice_runtime.py` **24 tests OK**（全部通过编译 Swift 离线异步路径，含本轮新增所有权/控制通道/无效 recover/启动取消/worker 崩溃/载荷与句柄隔离回归）；全量 `python3 -W error -m unittest discover -s spikes/voice -p 'test_*.py' -v` **447 tests OK**；`demo_v15_voice_runtime.py --offline-only --json` 与 `--require-native --json` 均 `ok=true`、checks 全 true（4 native notifications、4 applied、2 consuming receipts、960 consumed frames、cleanup_ok/helper exit 0/worker exited/duplicate close），缺 helper 退出 3 且 `ok=false/summary=null/error=native_unavailable`；短墙钟 `stability_v15.py --seconds 2 --cycle-seconds 0.4 --tick-ms 20 --json` `ok=true`、`failed_conditions=[]`（2.018 s、CPU ratio ~0.055、RSS delta 672 KiB、FD/线程 delta 0、100 ticks ≥ min_ticks_required 40、112 advance calls/1120 ms、4 cycle actions ≥ expected 4、20 native notifications = min_required 20 且全部 applied、16 consuming receipts、0 zero-receipt、consumed_frames_total=25680、最大推进间隔 0.032 s ≤ 2.0、最大通知间隔 0.406 s ≤ 2.0、实际 tick 率 49.801 Hz、worker/helper/device cleanup 全通过、errors=[]），脱敏证据位于 gitignored `spikes/voice/.build_v06/v15-dsh/`；未执行真实 live/设备/硬件/权限，完整 1800 秒留待独立本地复验。

### 对 A 上游对接示例（离线 Swift 异步通知）

```python
from device_event_bridge import DEVICE_EVENT_RAW_SCHEMA
from device_voice import DeviceVoiceSession
from device_voice_runtime import DeviceVoiceRuntime
from native_scene import V06_VAD_CONFIG
from stability_v11 import BoundedNullAsrTransport, BoundedSyntheticTransport
from streaming_asr import AsrConfig

device = DeviceVoiceSession(
    device_id="v15-readme-device",
    session_id="v15-readme-session",
    scope_id="v15-readme-scope",
    tts_transport_factory=lambda: BoundedSyntheticTransport(chunk_ms=10, segment_ms=200),
    asr_transport_factory=lambda: BoundedNullAsrTransport(),
    session_options={
        "render_backend": "python",
        "echo_enabled": False,
        "voice_enabled": True,
        "lip_capable": True,
        "barge_in_enabled": False,
        "vad_config": V06_VAD_CONFIG,
        "asr_config": AsrConfig(final_timeout_ms=None),
    },
)
runtime = DeviceVoiceRuntime(device, max_pending_commands=4, idle_poll_ms=10)
try:
    start = runtime.start(timeout_ms=5000)
    result = runtime.native_event(
        {
            "schema": DEVICE_EVENT_RAW_SCHEMA,
            "source": "coreaudio",
            "kind": "property_changed",
            "selector": "default_output",
            "deviceUID": "synthetic-readme-route",
            "deviceName": "Synthetic README Output",
            "alive": True,
            "streamActive": True,
            "sequence": 1,
            "observedMs": 10,
        },
        timeout_ms=3000,
    )
    assert result[0]["kind"] == "route_changed"
    assert result[0]["outcome"] == "applied"
finally:
    runtime.close(timeout_ms=5000)
```

## 21. V16 单调墙钟自动驱动与有界输出消费

V16 在现有 `DeviceVoiceRuntime`（`device_voice_runtime.py`）内做 opt-in 增量，不复制 V15 worker/不重写 V13–V14 引擎：默认 `auto_advance=False` 完全保留 V01–V15 手动模式、API、所有权、门控与固定 TTS/ASR；显式 `auto_advance=True` 后，同一个 `v15.voice-runtime` 单 worker 按真实单调墙钟自动调用 V13 真正的 `advance_output`，宿主不再提交 tick 即可得到真实渲染/口型/终态回执，并通过有界 `poll_output()` 消费输出项。仍是受控离线验证（仅 `offline_synthetic` 编译 Swift 离线异步 helper；拒绝 live；无真实监听/硬件/权限/网络/凭据/自动播音/内容策略）。

### API 与配置

```python
runtime = DeviceVoiceRuntime(
    device,
    helper_path=None,                         # 可选编译后的离线 Swift helper 路径
    max_pending_commands=16,                  # 普通+原生事件共享容量
    max_control_pending=4,                    # aux 控制硬上限
    auto_advance=False,                       # 默认关闭；显式 True 启用自动驱动
    auto_tick_ms=10,                          # 自动推进步长 ms（默认 10ms）
    auto_max_catchup_ticks=4,                 # 允许额外追赶的 tick 数（0..64）
    auto_long_pause_ms=1000,                  # 超过此延迟/停顿即停用需显式恢复
    max_output_pending=32,                    # 有界输出队列硬容量
    monotonic_fn=None,                        # 默认 time.monotonic；测试可注入单调时钟
)
```

- **默认关闭与手动模式兼容**：`auto_advance=False` 时 `auto.state="disabled"`、无后台自动推进、无输出项，`poll_output()`/`resume_auto()` 明确抛 `runtime_auto_disabled`；所有 V15 手动 `advance_output`/`submit_advance_output`/通用 `submit` 与测试保持不变。`auto_advance=True` 时 `start()` 后由同一 worker 自动推进，**同步 `advance_output`、`submit_advance_output` 和通用 `submit("advance_output", ...)` 一律拒绝 `runtime_auto_advance_enabled`**（计数 `manual_advance_rejected`），无任何手动双驱动入口；显式 `stop`/`revoke`/`close` 语义不变，任一都会停止自动驱动、清除旧普通输出并回收线程/helper/设备。
- **单一所有者、真实 V13 推进与门控**：仅 worker 调用 V13/V14；自动 tick 用当前 V13 `DeviceToken` 对象调用真正的 `device.advance_output(auto_tick_ms, token=token)`，仍由 V13 验证 token/代次/状态与时钟连续性，不绕开 token、V14 恢复门控或中断 hold。自动驱动不调用 `start_text_turn`/`append_text_segment`/`push_input`、不自动续播/重播、不伪造输入：启动后空闲也会推进设备时钟（无播放时渲染/消费增量为 0、口型 0、不会创建 handle 或接受输入），合成播放/输入必须由宿主显式提交；自动模式未改变 V13/V14 事件规范化与可靠性丧失 fail-closed/显式 `recover()` 语义。
- **时间调度、抖动/追赶/异常停用与故障安全收尾**：用 `time.monotonic()`（或注入的纯单调测试时钟）维护绝对期限 `baseline + k*auto_tick_ms`，tick 后仅将期限加一个间隔，避免累计漂移。相对下一期限：提前则 `Condition.wait(min(idle_poll_ms, 剩余时间))` 阻塞无忙等；晚到但额外错过 tick 数 ≤ `auto_max_catchup_ticks` 时按原绝对期限有限追赶（每个 tick 仍是独立 `advance_output(auto_tick_ms)`，不合并为一个大推进）；超过有限追赶但未超过 `auto_long_pause_ms` 时跳过错过 tick 并重设基准（计数 `auto_resync_skipped_ticks`），不突发补播；超过 `auto_long_pause_ms` 或检测到单调时钟回退/非法（异常、非有限、非数值）时立即进入 `auto.state="suspended"`、记录 `fault_code`（`auto_long_pause`/`auto_clock_regression`/`auto_clock_invalid`）、停止自动 tick 并保留原生通知/控制/关闭处理，必须显式 `resume_auto()` 清除故障并从当前时刻重新建立基准（不补旧帐）；非法时钟未恢复前 `resume_auto()` 抛 `auto_clock_invalid` 继续停用。自动 tick 异常且设备仍 running 时 fail-closed 进入 `auto_advance_failed` 等待 `resume_auto()`；若设备/桥已 not running 或 V14 可靠性丧失则暂停并在既有 V15 显式 `recover()`/`resubscribe_native()` 后按新代次重置基准恢复。**故障安全收尾**：任何自动故障（含 `output_critical_overflow` 与 `resume_auto()` 时非法时钟）除置故障外，立即清除队列中旧普通输出/口型并保留关键回执，同时在锁内只登记 worker 待办 `safe_end`（不调用任何 transport/device 外部方法）；worker 在锁外按当前 V13 `DeviceToken`+`DevicePlaybackHandle` 调用受 V13 门控的 `cancel_playback(reason="auto_fault_<code>")`，更新共享状态（handle=None/口型=0），从 V13 有界诊断收集唯一 cancelled 终态关键回执（`lip_value=0`）并保持关键终态账本；紧急 stop/revoke/close 仍优先，状态进入终止/设备不再 running/桥失败时不强行取消而由既有 V13/V14 路径产生唯一回执。`resume_auto()` 只清故障/重建基线，不重启旧内容：设备/句柄/口型保持结束后的空状态，下一次自动 tick 为无播放空闲推进；自动模式下 `set_voice_enabled(False)` 也在 worker 锁外安全结束活动播放并产生唯一 `voice_disabled` cancelled 回执（V15 手动模式语义不变）。
- **基准重置与跨代次隔离**：`initial`、`runtime_running`、新 generation/token（路由变更、系统中断、断流、恢复、订阅重建）、空闲后新播放（`new_playback`，以 handle 变化检测）、`device_running`、`recover_success`、`resubscribe_native`、`output_backpressure_cleared`、`explicit_resume_auto` 都重设绝对基准（计数 `baseline_resets`/`generation_resets`/`playback_resets`），绝不跨代次或空闲期补时；设备中断/错误/停止/关闭或 `bridge_failed` 时调度暂停，无自动播放恢复。
- **优先级/公平性/关闭**：紧急 `close/revoke/stop` 始终最先执行；每个 worker 循环先非阻塞泵 V14 桥接（原生通知优先），事件队列有界突发优先；在辅助控制/普通命令/到期自动 tick 之间用 `aux→normal→auto` 轮转公平让出（`yield_last`），原生事件突发达 `event_burst_limit` 后也让出，保证持续命令/事件压力下自动推进、普通任务和紧急 close 均不饿死；自动 tick 与普通任务一样在任务边界原子完成，关闭在下一原子边界抢占并优先清理。原生事件/辅助控制突发仍受 V15 控制队列硬上限/合并/紧急通道约束。
- **输出数据接口**：消费 API 为 `poll_output(timeout_ms=None, max_items=1) -> list[dict]`（阻塞等待直到有项/超时/自动停用/关闭；`timeout_ms=0` 非阻塞）、`output_pending`、以及诊断中 `output`/`auto` 块。每个输出项 schema `v16.voice-runtime-output-item.v1`，脱敏且不含原始 PCM/文本/路径/凭据：
  - `kind="advance"`（普通项）：`seq`；`generation`/`token_generation`；`device_clock_ms`（V13 实际时钟）；`monotonic_time_s` 与 `scheduled_deadline_monotonic_s`、`latency_s`；`rendered_ms`（本次推进请求 ms）；`rendered_frames_24k_delta`/`rendered_ticks_delta`（V13 本 tick 实际渲染输出帧/步增量）；`mapped_source_frames_delta`（V13 映射输入源帧增量）；**`consumed_frames_delta`（本 advance 实际消费的 V13 渲染源帧增量：取 `current_session.duplex.rendered_source_frames_total` 的前后差，活动播放逐 tick 非零、静音/欠载/空闲为 0、单步不超过 `rendered_frames_24k_delta` 帧预算；取消/换代按当前渲染累计隔离，旧播放或终态累计不会串入下一 tick）**；`terminal_consumed_frames_total`（V13 `metrics.consumed_frames_total` 的累计快照，仅在终态回执产生时增加，是终态累计口径而**不是**每 tick 增量）；`lip_value`（tick 后实际口型）；`events`（白名单工程事件摘要：lip/segment_receipt 等，含 `consumed_frames`/`lip_value`，绝不带 `text`/session/scope/原始 payload）；`event_count`。V13 诊断同时新增 `consumption` 块与 `current_session.duplex.rendered_source_frames_total`/`rendered_silence_frames_total`/`last_step`/`last_drain_tick`，明确区分 `terminal_receipt_consumed_frames_total`（及按 completed/interrupted/cancelled/failed 状态计数）与当前 session 实际渲染源帧/最后一步源帧；`metrics.consumed_frames_total` 保持原终态回执语义。
  - `kind="terminal"`（关键项，`critical=true`）：同一 tick 或取消/安全中断/恢复/关闭产生的终态回执摘要 `terminal_receipts`（`generation/playback_id/turn_id/state/reason/consumed_frames/position_ms/error_code`）、`error_codes`、`lip_value`（终态/口型归零核对）；空口型事件/终态 lip=0。旧代次/停止/关闭被清除时未交付的关键终态回执逐条重建为独立的新代次关键 `terminal` 项（每项 `terminal_receipts` 单条，带 `source_generation`/`invalidated_reason`/`preserved_unread`，不回写已交付项、不把历史反复拼接进同一列表），保留原回执 `generation/playback_id/turn_id/consumed_frames` 归属。
  - `kind="transition"`（关键项，`critical=true`）：V14 原生事件结果/显式 `recover`/`stop`/`revoke`/`close` 的脱敏 `transition`（含其精简 `terminal_receipt` 元数据）与 `operation/outcome/error_code/generation/device_clock_ms/monotonic_time_s/terminal_receipts/error_codes`。V14 精简回执缺少 generation/playback_id 时，由观察者从 V13 有界 `terminal_receipts` 解析出完整规范回执作为顶层 `terminal_receipts`（绝不伪造 `(当前 generation, 0)`）；已交付/已丢弃的规范回执不会重复入队。
  诊断 `auto`（`v16.voice-runtime-auto.v1`）含 `enabled/state/active/manual_advance_allowed/resume_required/fault_code/fault_detail/tick_ms/max_catchup_ticks/long_pause_ms/clock_source/baseline/next_deadline/last_clock/last_tick/last_generation/last_device_clock_ms/last_baseline_reason/last_lateness/max_lateness/output_backpressure` 及 tick/catchup/resync/backpressure/error/baseline/generation/playback reset 等计数；`output`（`v16.voice-runtime-output.v1`）含容量/当前/普通/关键/峰值水位/utilization、emitted/consumed、dropped_total/oldest/incoming/evicted_normal_for_critical/stale_dropped/critical_evicted/faults/last_seq、策略（`raw_content_stored=false`）及 `receipts` 回执账本（固定身份 `(generation, playback_id)`，容量 `min(16384, max(256, max_output_pending*4))`，`tracked/pending/delivered/dropped`、`preserved_total`/`delivered_total`/`dropped_overflow_total`/`deduplicated_total`）。`poll_output()` 交付关键项时把其顶层规范回执标记为 delivered（已交付项不再被保留/重建）；关键硬溢出显式丢弃最旧关键项并把其回执标为 dropped、记 `output_critical_receipts_dropped`。
- **有界队列与过载策略**：`max_output_pending` 硬容量。普通 `advance` 项到达满队列时丢弃最旧普通项（`output_dropped_oldest`）并追加新项；关键 `terminal`/`transition` 到达满队列时优先驱逐最旧普通项（`output_evicted_normal_for_critical`）以确保关键终态不被普通音频挤掉；若队列全是关键项且满——自动调度在到期前发现容量不足进入 `auto.state="paused_output_backpressure"`，停止自动 tick（不增长内存、不丢弃关键、计数 `auto_backpressure_skipped_ticks`，其他命令/原生事件/关闭仍可用），消费者 `poll_output()` 腾出容量并通知后自动重置基准恢复；仅当原生事件/关闭产生的关键项在全关键满队列上再次入队（硬溢出，无论来自正常任务、失效保留还是安全收尾）时显式驱逐最旧关键项、将其规范回执标为 dropped、记录 `output_critical_evicted`/`output_critical_receipts_dropped`/`output_faults`/`output_critical_overflow` 并 fail-closed 进入 `auto.state="suspended"` 需显式 `resume_auto()`（不静默）；未读关键回执在容量内逐条保留且每项最多一条规范回执，不产生随换代次数无限增长的拼接列表。队列/峰值/丢弃/关键驱逐/保留/回执账本/背压均在有界诊断中可见。
- **旧音频失效与回执去重**：generation/token 变化时立即清除队列中旧代次普通项/旧关键包装，未交付关键终态回执按 `(generation, playback_id)` 去重后逐条作为新的关键 `terminal` 项保留（计数 `output_stale_dropped`/`output_receipts_preserved`），已交付或已显式丢弃的回执不复活、不重复；V13 诊断补齐的非自动 tick 终态（VAD 打断、禁用语音安全结束、V14 可靠性丧失安全中断、`recover`/`resubscribe_native`、`stop`/`revoke`/`close`、`cancel_playback`/`interrupt_playback`、自然完成）统一入账，观察者解析 V14 精简 transition 回执为完整规范身份；`cancel_playback`/`interrupt_playback` 成功后清除旧普通音频/口型项；`stop`/`revoke`/`close` 请求与完成均立即清除普通项；`poll_output` 对非关键项再做代次/终态防御性过滤，保证旧普通音频/口型绝不会跨代次、取消、撤权、停止或关闭继续交付。连续多次路由/同名重连/中断/唤醒/取消/自然完成/关闭后一次消费应得到全部应有回执恰好一次且 `turn_id`/generation/playback_id/consumed_frames 归属正确。`poll_output()` 在 stop/revoke/close 后可不阻塞地取出保留的关键终态/转移项，取完后返回空；手动/非自动模式仍抛 `runtime_auto_disabled`。
- **清理/异常/重入延续**：自动模式沿用 V15 所有权、start 超时协作取消、单 worker 崩溃处理、回调重入拒绝、停止/撤权/关闭清理 helper/线程/设备与脱敏诊断；自动 tick 在主循环异常（非 `Exception` 的 BaseException）时仍走 `_worker_crash` 完成/唤醒挂起并释放所有权；`diagnostics()`/`poll_output()`/`resume_auto()` 在 worker 回调内按 `runtime_reentrant` 拒绝不阻塞。V16 未改变 V13/V14/V15 默认 API 或手动路径。

### 演示与真实单调墙钟稳定性

```bash
# 精简离线 demo（编译 Swift 离线异步通知 + 自动驱动 + 输出消费 + 清理）
python3 spikes/voice/demo_v16_voice_runtime.py --offline-only --json
python3 spikes/voice/demo_v16_voice_runtime.py --require-native --json
python3 spikes/voice/demo_v16_voice_runtime.py --require-native --helper-path /tmp/v16-missing-helper --json

# 短真实墙钟自动驱动稳定性（宿主不调用 advance_output；1:1 real monotonic）
python3 spikes/voice/stability_v16.py --seconds 2 --cycle-seconds 0.5 --auto-tick-ms 10 --host-poll-ms 20 --json
# 慢消费者/积压/丢弃与关键终态保留验证（短测）
python3 spikes/voice/stability_v16.py --seconds 1.2 --cycle-seconds 0.8 --auto-tick-ms 10 --host-poll-ms 20 --slow-consumer-ms 150 --max-output-pending 8 --json
# 完整 1800 秒留待独立本地复验（1:1 真实单调时间；慢消费者有界积压/丢弃 + 活动关闭回执）：
python3 spikes/voice/stability_v16.py --seconds 1800 --cycle-seconds 12 --auto-tick-ms 10 --host-poll-ms 20 --slow-consumer-ms 150 --max-output-pending 16 --json
# 快速消费版 1800 秒命令（默认 prompt consumer，不主动制造普通项溢出丢弃）：
python3 spikes/voice/stability_v16.py --seconds 1800 --cycle-seconds 12 --auto-tick-ms 10 --host-poll-ms 20 --json
```

稳定性报告 `v16.voice-runtime-stability-report.v1` 脱敏记录 UTC 起止、`monotonic_elapsed_s`/`loop_elapsed_s`、host/auto 进度、自动 tick 实际数/名义数/时长下限、输出项消费/普通/关键计数、真实渲染 24k 帧/映射源帧/消费帧、周期与编译 Swift 原生通知期望下限、`max_lateness_s`/`max_item_interval_s` 与上限、输出队列容量/当前/峰值/丢弃/旧代次失效/关键驱逐/故障、资源 CPU/RSS/FD/线程、worker/helper/设备/子进程清理、显式 `pass_conditions`/`failed_conditions`。报告在收尾前尽量保持活动播放，关闭后循环 drain 全部保留关键项，再做独立回执核对（`receipts`）：期望回执来自动作结果（V14 精简 transition 回执经 V13 诊断解析到完整 `(generation, playback_id, consumed_frames)`）、周期 V13 诊断快照（自然完成）和关闭 transition；观察回执只来自已消费输出项的顶层 `terminal_receipts`；逐笔比较 `(generation, playback_id)` 身份与 `consumed_frames/state/reason/turn_id/position_ms/error_code` 字段，核对动作/自然完成/关闭三类 matched 与 `action_unresolved=0`，并强制 `expected_unique == observed_unique == observed_entries == device_terminal_receipts_total == matched`、`missing/unexpected/duplicate/field_mismatch/conflicts` 全为 0（无关回执不能凑数）；账本硬容量 65536，超限显式标记 `bounded=false`/`overflowed=true` 并失败，保持长时有界。进度判据由 `v16_progress_requirements(seconds)` 区分短测与长期：`short`（<60s）要求 `tick_wall_ratio`/`auto_advance_wall_ratio` ≥0.60、跳过损失占比 ≤0.10；`long`（≥60s，含 1800s）要求两者 ≥0.85、跳过损失占比 ≤0.02；`auto_advance_wall_ratio = device.metrics.advance_ms_total / wall_ms` 且强制 `device_advance_ms_total == auto_ticks_executed * auto_tick_ms`（宿主手动 advance 次数必须为 0）；同时报告并计入 `resync_skipped_ticks`/`backpressure_skipped_ticks`/`skipped_ticks_ratio`、`catchup_ticks`、`unaccounted_loss_ticks`（未由 skip 解释的暂停/基准重置/调度损失）以及 `baseline_resets`/`generation_resets`/`playback_resets`；实际 tick/推进毫秒损失均反映在墙钟分母比率中，长时不允许以低密度或大量跳过来假通过。慢消费者模式（`--slow-consumer-ms 150 --max-output-pending 8/16`）仍保持自动推进比率，普通项按容量溢出丢弃、关键终态完整保留并由最终 drain 核对。缺少 helper/启动失败也记录脱敏错误并 `ok=false`；短测仍按短时长门槛逐个条件校验，不声称 1800 秒或真实设备/硬件/网络已验证。

- **本轮实际运行（V16 首轮集中退修后短测，不声称 1800 秒已完成）**：既有编译 Swift helper 复用（本轮未改 Swift/构建脚本）；`test_voice_runtime.py` **24 tests OK**、`test_voice_runtime_v16.py` **21 tests OK**（新增逐步消费/连续生命周期回执保留去重/VAD 打断·禁用语音·桥故障·stop·revoke·close 非 tick 回执/无消费者关键硬上限显式失败/活动播放故障锁外安全收尾与恢复后不续播等专项），全量 `python3 -W error -m unittest discover -s spikes/voice -p 'test_*.py' -v` **468 tests OK**；`demo_v16_voice_runtime.py --offline-only --json` 与 `--require-native --json` 均 `ok=true`、checks 全 true（1 native notification applied、71 auto ticks、70 advance items consumed、2 consuming receipts/2640 consumed frames、3 manual advances rejected、stale dropped 1、cleanup_ok/helper exit 0/worker exited/duplicate close），缺 helper 退出 3 且 `ok=false/summary=null/error=native_unavailable`；短墙钟 `stability_v16.py --seconds 2 --cycle-seconds 0.5 --auto-tick-ms 10 --host-poll-ms 20 --json` `ok=true`、`failed_conditions=[]`（2.016 s、187 auto ticks ≥ 120、`tick_wall_ratio=0.935`/`auto_advance_wall_ratio=0.9322` ≥ 0.60、`device_advance_ms_total=1870=expected_advance_ms_from_ticks`、skipped 0、`unaccounted_loss_ticks=13`、baseline/generation/playback resets 32/16/19、192 output items/170 advance items consumed、39360 渲染 24k 帧/26240 映射源帧、3 cycle actions、15 native notifications 全部 applied、独立回执核对 `expected=observed=entries=device_terminal_receipts_total=matched=19`（action 12/completed 6/close 1，missing/unexpected/duplicate/field_mismatch/conflicts 全 0，bounded=true）、lip_peak 0.339729/lip reset 19/终态 lip 非零 0、max_lateness 0.0025 s、max_item_interval 0.0929 s、output capacity 64/peak 6/emitted 244/consumed 192/dropped 52 全为旧代次 stale/关键驱逐 0、CPU ratio 0.119、RSS delta 1072 KiB、FD/线程 delta 0、worker/helper/device cleanup 全通过、errors=[]）；慢消费者 `--seconds 1.2 --cycle-seconds 0.8 --slow-consumer-ms 150 --max-output-pending 8` `ok=true`（116 ticks ≥ 72、ratios 0.9667/0.9632、1160 ms、独立回执 expected=observed=matched=9：action 4/completed 4/close 1 全 0 漏/重/错、output capacity 8/peak 8/emitted 137/consumed 30/dropped_total 107（oldest 78 含关键顶替 3、stale 29）/关键驱逐 0、cleanup 全通过）；对应 1800 秒慢消费者配置 `--seconds 2 --cycle-seconds 0.5 --slow-consumer-ms 150 --max-output-pending 16` 短测 `ok=true`（2.015 s、190 ticks ≥ 120、ratios 0.95/0.9484、1900 ms、独立回执 19/19（action 12/completed 6/close 1）、capacity 16/peak 16/emitted 262/consumed 53/dropped_total 209（oldest 90 含关键顶替 4、stale 119）/关键驱逐 0、cleanup 全通过）；脱敏证据位于 gitignored `spikes/voice/.build_v06/v16-dsh/`；未执行真实 live/设备/硬件/权限，完整 1800 秒留待独立本地复验。

### 对 A 上游对接示例（自动驱动 + 有界输出）

```python
import time
from device_voice import DeviceVoiceSession
from device_voice_runtime import DeviceVoiceRuntime
from native_scene import V06_VAD_CONFIG
from stability_v11 import BoundedNullAsrTransport, BoundedSyntheticTransport
from streaming_asr import AsrConfig

device = DeviceVoiceSession(
    device_id="v16-readme-device",
    session_id="v16-readme-session",
    scope_id="v16-readme-scope",
    tts_transport_factory=lambda: BoundedSyntheticTransport(chunk_ms=10, segment_ms=100),
    asr_transport_factory=lambda: BoundedNullAsrTransport(),
    session_options={
        "render_backend": "python",
        "echo_enabled": False,
        "voice_enabled": True,
        "lip_capable": True,
        "barge_in_enabled": False,
        "vad_config": V06_VAD_CONFIG,
        "asr_config": AsrConfig(final_timeout_ms=None),
        "startup_fill_samples": 320,
        "max_queue_samples": 640,
    },
)
runtime = DeviceVoiceRuntime(
    device,
    auto_advance=True,
    auto_tick_ms=10,
    max_output_pending=16,
    idle_poll_ms=5,
)
items = []
try:
    runtime.start(timeout_ms=5000)
    handle = runtime.start_text_turn("readme-v16", timeout_ms=3000)
    runtime.append_text_segment("SYNTH_README", "seg-1", timeout_ms=3000)
    runtime.end_text_input(handle=handle, timeout_ms=3000)
    runtime.push_input(b"\x00\x00" * 320, timeout_ms=3000)
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline:
        batch = runtime.poll_output(timeout_ms=50, max_items=16)
        items.extend(batch)
        if any(item.get("kind") == "terminal" for item in batch):
            break
finally:
    runtime.close(timeout_ms=5000)
```

## 22. V17 自动循环离线实际渲染 PCM 输出流

V17 在现有 V16 `DeviceVoiceRuntime` 自动驱动循环内做默认关闭的显式 opt-in 增量：不复制 worker、不重写 V13/V14/V10/V11 引擎，不改变 V01–V16 默认/手动 API、门控、固定 TTS/ASR 或 A 角色内容策略。仅当显式 `auto_advance=True` 且 `auto_pcm_output=True` 时，同一 `v15.voice-runtime` worker 自动调用 V13 真正 `advance_output` 时，V10 每个已验证的真实 10 ms `step`（含 V06 原生 offline manual rendering 路径）的完整实际渲染块（实际消费源帧 + 同步补静音，24 kHz 单声道 PCM16LE，240 帧 / 480 字节）经 V11/V13 opt-in observer 送回 V17，进入有界、单所有者 PCM 流供宿主消费。**这是离线实际渲染 PCM 输出，不是硬件已播、真实声卡/麦克风/监听/联网/权限，也不做二次模拟**：帧内明确 `offline_rendered=True`、`hardware_playback=False`、`simulated=False`，`render_backend` 保留 V10 实际后端（如 `python_silent` 或 V06 原生离线后端），不以任何字段宣称硬件已播放。

### API 与配置

```python
from device_voice_runtime import DeviceVoiceRuntime

runtime = DeviceVoiceRuntime(
    device,
    auto_advance=True,                 # V16 自动驱动
    auto_pcm_output=True,              # V17 opt-in；默认 False；要求 auto_advance=True
    max_pcm_pending=8,                 # 有界 PCM 队列容量（10 ms 帧数，1..1024，480 B/帧）
    max_pcm_latency_ms=None,           # 可选显式交付延迟上限；默认 max_pcm_pending*10 ms
    auto_tick_ms=10,
    max_output_pending=32,
)
consumer = runtime.acquire_pcm_consumer()  # 单所有者 RuntimePcmConsumer
try:
    runtime.start(timeout_ms=5000)
    ...
    frames = consumer.poll(timeout_ms=20, max_items=8)  # List[RuntimePcmFrame]
finally:
    consumer.release()                 # 也可用 with / close()；runtime 终端会自动释放
    runtime.close(timeout_ms=5000)
```

- **默认关闭与所有权**：`auto_pcm_output=False`（默认）时构造、`start`、自动推进、手动路径与 V16 完全一致；`acquire_pcm_consumer()` 抛 `runtime_pcm_output_disabled`，无 PCM observer 安装、无队列、无原始 PCM。`auto_pcm_output=True` 但 `auto_advance=False` 以 `ValueError` 拒绝；`max_pcm_pending` 按上述范围校验；`max_pcm_latency_ms` 为 `None` 或正整数毫秒。PCM 流只通过唯一 `RuntimePcmConsumer` 消费；runtime 以 `acquire_pcm_consumer()` 返回的**原对象身份**（`is`，与 V13 token 同思路，非可伪造/复制的 token）校验所有权：手动构造 `RuntimePcmConsumer(runtime, ...)`、`copy.copy` 副本、跨 runtime 句柄、已 release 旧句柄的 `poll()` 抛 `runtime_pcm_consumer_released`，其 `release()` 不会释放当前真正所有者；同一 runtime 同时只允许一个活动消费者（第二个 `acquire_pcm_consumer()` 抛 `runtime_pcm_consumer_owned`），同一消费者并发 `poll()` 抛 `runtime_pcm_consumer_busy`。`release()/close()`/上下文退出后 `active=False`。**状态区别**：自动故障（`auto_fault_*`，`auto_state="suspended"`）只清未读 PCM/记断点，**保留消费者**；显式 `resume_auto()` 后同一消费者继续，新帧带 `discontinuity`；`stop/revoke/close/failed` 永久关闭/终端会自动清除未读 PCM 并释放消费者；`close()` 对从未 `start()` 的 runtime 也会释放已 acquire 的消费者。runtime 本身不提供绕过所有权句柄的原始 PCM poll 方法。
- **真实渲染链与逐帧对齐**：`V10.DuplexVoiceSession` 每个成功 `step`/`drain` tick 后通过可选 `rendered_pcm_observer` 回调 V10 已校验的实际 `rendered24`（`RenderedSilentSink` 或 V06 `AVAudioEngine` offline manual rendering 的实际输出，源帧 + 补静音，不是用队列/记事本重算），元数据含实际源帧、补静音、sample_time 连续区间、`clock_ms`、该步口型、暂停、真实后端、播放 id；V11 透传、V13 以代次安全代理挂接当前会话（新代次自动重新挂接），默认无 observer 路径直接早退、不构造元数据字典、不额外读取口型、不保留 PCM；V13 以独占 claim API（`claim_rendered_pcm_observer`/`release_rendered_pcm_observer`）安装，已有 host/其它 observer 时 runtime `start()` 显式失败 `runtime_pcm_observer_owned` 而不覆盖，未成功 claim 绝不 detach 他人 observer，活动 claim 下 host 手动 setter 被拒；仅按原 claim 释放自身 observer。V17 worker 在自动 tick 结束后将本 tick 的实际渲染帧按 10 ms 拆成独立 `RuntimePcmFrame`（`auto_tick_ms=20` 会得到两个 `render_clock_ms=10/20`、共享 `device_clock_ms=20` 的帧），并与 V16 输出项/关键终态回执关联后入队。
- **`RuntimePcmFrame` 字段**：`schema="v17.voice-runtime-pcm-frame.v1"`、`seq`（runtime 全局单调帧序）、`generation/token_generation/playback_id/turn_id`（活动播放 tick 归属；自然完成后空口型/空闲帧可为 `None`）、`device_clock_ms`、`render_clock_ms`、`monotonic_time_s`、`scheduled_deadline_monotonic_s`、`latency_s`、`delivery_monotonic_time_s`、`age_s`、`frames=240`、`sample_rate=24000`、`channels=1`、`sample_width_bytes=2`、`encoding="pcm_s16le"`、`pcm`（480 B 24 kHz mono PCM16LE，源+补静音）、`source_frames`、`silence_fill_frames`（两者和恒为 240）、`sample_time_before/after`（差 240 且连续）、`paused`、`lip_value`（该 10 ms 实际渲染步后口型）、`tick_lip_value`（该自动 tick V16 advance 输出项口型）、`render_backend`（实际 V10 后端）、`offline_rendered/hardware_playback/simulated` 固定 `True/False/False`、`output_seq`（对应 V16 advance 输出项序号）、`terminal_output_seq`（本 tick 产生终态回执时对应关键 terminal/transition 项序号，否则 `None`）、`terminal`（本 tick 是否有新终态回执）、`discontinuity`、`dropped_before_chunks`、`dropped_before_frames`。`frame.metadata()` 与 `frame.to_dict()`（默认）永不含 PCM；`repr(frame)`/`str(frame)` 仅安全摘要且不含 PCM 字节/十六进制；只有显式 `frame.pcm` 或 `frame.to_dict(include_pcm=True)` 取得字节。
- **有界内存、慢/无人消费丢弃、断点与延迟上限**：内部队列硬上限 `max_pcm_pending` 个 10 ms 帧（每帧 480 B；诊断给出 capacity/current/peak chunks/frames/bytes）；满时丢弃最旧帧（`pcm_chunks_dropped_overflow`）并保留新帧，等待交付的下一帧标记 `discontinuity=True` 且带 `dropped_before_chunks/frames` 与 seq 跳变；`poll()` 交付前按 `max_pcm_latency_ms`（默认队列容量×10 ms，即最坏音频积压）丢弃过期帧（`pcm_chunks_dropped_expired`）并记录丢弃断点，交付帧 `age_s <= latency.limit_ms`。慢消费者与完全无人消费均不会无限缓冲：诊断 `pcm.queue`、`pcm.latency`、`pcm.counters`、`pcm.conservation` 可观察丢弃原因/断点/峰值/最大交付年龄/守恒（`rendered_frames == consumed + dropped + queued`，source/silence 分项、chunks 分项、整数 `observer_errors`/`clock_read_errors`）；所有计数在锁内更新，PCM 字节随弹出/丢弃释放。**实际渲染与交付丢弃区分**：`frames_rendered` 统计 V10 实际渲染并经 observer 捕获的全部帧（含入队前即因异常/打断/换代/关闭丢弃的 `capture` 帧），`frames_consumed`/`chunks_consumed` 只统计 `consumer.poll()` 真正返回的帧，`chunks_dropped_*` 分 overflow/expired/stale/capture；丢弃帧绝不再交付，守恒 `rendered = consumed + dropped + queued`、`chunks_emitted = chunks_consumed + chunks_queued + dropped_queued`。`poll()` 读取单调时钟异常/非法时**不使用**缓存旧时刻，而是 fail-closed 丢弃当前队列（计 `chunks_dropped_expired` 与 `clock_read_errors`）并返回 `[]`，后续有效帧带断点。
- **旧 PCM 清理、替换与关键终态**：旧代次/路由切换/token 变化/设备非 running/显式取消或打断/VAD in-tick barge-in/禁用语音/撤权/故障（长停顿、时钟、推进异常、输出硬溢出等）/stop/close、以及**直接 `start_text_turn` 替换正在播放的旧轮（含复用 `turn_id`）**和非 tick 任务导致的旧播放 `failed/cancelled/interrupted` 都会清除队列中的旧 PCM（`pcm.clear_events/cleared_*`、`pcm_chunks_dropped_stale` 可观察）；替换旧轮时旧回执（如 `interrupted/superseded`）在该任务完成前立即、唯一进入 V16 关键输出流，旧句柄控制返回 False 且不影响新轮/新 PCM。**in-tick 打断/failed/cancelled 会同时清旧队列并丢弃本 tick 已捕获的整批 PCM（长 tick 的全部 10 ms 帧，计 `pcm_chunks_dropped_capture`/总丢弃/断点守恒），该批旧音绝不再交付**，不会生成遗留终端 PCM 帧；V16 关键终态仍唯一保留（`terminal_output_seq` 只用于自然完成等已交付帧引用关键项）。**自然完成（`completed`）不清队列，保留尾帧**（含最后播放 tick 的实际 PCM 帧与终态链接），仅交付丢弃按上述计数。关闭/停止/撤权/故障后未读队列全部清空；自动故障暂停保留消费者，终端状态释放消费者。关键终态回执**只由 V16 输出流**规范保留/交付（`poll_output()` 的账本/去重/硬上限不变），不因 PCM 丢弃而丢失或重复；PCM 帧仅引用序号不复制规范回执。`resume_auto()` 只清故障重建基线，不重播旧内容或旧 PCM。
- **不泄漏**：PCM 字节不存入 V13/V14/V15 诊断、输出项、PCM 诊断、任务/事件历史、异常文本、repr/str/metadata，不写日志、不落盘、不进入 `stability_*` 报告或 demo 报告；诊断仅计数/格式/策略/守恒；V13 诊断只新增脱敏布尔 `rendered_pcm_observer_installed`；V10 observer 回调异常由 V10 隔离计数，V17 observer 校验失败计 `pcm_observer_errors` 且绝不二次模拟补齐。实时约束保持：只清理/丢弃，不阻塞 worker 自动 tick。
- **兼容与边界**：V01–V16 的默认 API/手动路径/门控/固定 TTS/ASR 与原输出流全部保持；V17 PCM 流仅离线渲染（`render_backend=python` 或本地编译 V06 离线 helper 的 manual rendering），不是真实硬件/声卡/麦克风/扬声器/live/权限/联网/自动播音/内容决策；手动模式不启用 PCM（PCM 是自动循环 opt-in 功能）；原生 helper 缺失时显式不可用/退出 3，不做 Python 假原生回退。

### 离线演示与测试命令

```bash
python3 spikes/voice/demo_v17_pcm_stream.py --offline-only --json
python3 spikes/voice/demo_v17_pcm_stream.py --require-native --json
python3 spikes/voice/demo_v17_pcm_stream.py --require-native --helper-path /path/to/missing-helper --json  # 退出 3
# 专项（仓库根目录；也可 cd spikes/voice 后运行）
python3 -W error -m unittest discover -s spikes/voice -p 'test_voice_runtime_v17.py' -v
# 全量（仓库根目录）
python3 -W error -m unittest discover -s spikes/voice -p 'test_*.py' -v
```

### 可直接复验的 1800 秒常驻验收（复用 `stability_v16` 墙钟循环；本轮仅短测，1800 秒留待独立本地运行）

```bash
# 快速消费 PCM（每宿主轮询消费最多 256 帧；默认容量 64 帧=30 KB）
python3 spikes/voice/stability_v17.py --seconds 1800 --cycle-seconds 12 \
  --auto-tick-ms 10 --host-poll-ms 20 --max-pcm-pending 64 --json

# 慢消费 PCM（每 50 ms 只取 1 帧；容量 16 帧=160 ms 上限；可观察 overflow/expired/stale 丢弃与断点）
python3 spikes/voice/stability_v17.py --seconds 1800 --cycle-seconds 12 \
  --auto-tick-ms 10 --host-poll-ms 20 --pcm-slow-consumer-ms 50 \
  --max-pcm-pending 16 --json
```

`stability_v17.py` 是 `stability_v16.py` 的薄封装（强制 `--pcm-output`，不另写验收循环）；报告 `schema="v17.voice-runtime-stability-report.v1"`，除原 V16 UTC 起止/进程资源/清理/合成 Swift 原生通知/独立回执逐笔核对/墙钟进度与跳过损失门槛（short<60s：0.60/0.10；long≥60s：0.85/0.02）外，新增 `pcm` 块记录格式/策略/消费帧字节样本/真实补静音尾部零值校验/逐帧时钟连续性与 V16 advance 项对齐/终态回执链接核对/队列峰值与容量字节/延迟上限/丢弃断点/全局帧·源帧·补静音帧·chunk 守恒/消费者释放/无原始 PCM；新增 `pcm_output_consuming_valid_frames`、`pcm_consumer_single_owner_and_closed`、`pcm_frame_sample_conservation`、`pcm_slow_consumer_drop_discontinuity`、`pcm_terminal_receipt_alignment` 通过条件；不启用时 `stability_v16.py` 保持原 V16 schema/行为。短测与自动回归不声称已完成 1800 秒，完整运行须按上述命令在干净最终提交上独立本地 1:1 真墙钟执行并保留本机证据。

### 对 A 上游对接示例（自动驱动 + 实际渲染 PCM 流）

```python
import time
from device_voice import DeviceVoiceSession
from device_voice_runtime import DeviceVoiceRuntime
from native_scene import V06_VAD_CONFIG
from stability_v11 import BoundedNullAsrTransport, BoundedSyntheticTransport
from streaming_asr import AsrConfig

device = DeviceVoiceSession(
    device_id="v17-readme-device",
    session_id="v17-readme-session",
    scope_id="v17-readme-scope",
    tts_transport_factory=lambda: BoundedSyntheticTransport(chunk_ms=10, segment_ms=100),
    asr_transport_factory=lambda: BoundedNullAsrTransport(),
    session_options={
        "render_backend": "python",
        "echo_enabled": False,
        "voice_enabled": True,
        "lip_capable": True,
        "barge_in_enabled": False,
        "vad_config": V06_VAD_CONFIG,
        "asr_config": AsrConfig(final_timeout_ms=None),
        "startup_fill_samples": 320,
        "max_queue_samples": 640,
    },
)
runtime = DeviceVoiceRuntime(
    device,
    auto_advance=True,
    auto_pcm_output=True,
    auto_tick_ms=10,
    max_output_pending=16,
    max_pcm_pending=8,
    idle_poll_ms=5,
)
consumer = runtime.acquire_pcm_consumer()
frames = []
items = []
try:
    runtime.start(timeout_ms=5000)
    handle = runtime.start_text_turn("readme-v17", timeout_ms=3000)
    runtime.append_text_segment("SYNTH_README", "seg-1", timeout_ms=3000)
    runtime.end_text_input(handle=handle, timeout_ms=3000)
    runtime.push_input(b"\x00\x00" * 320, timeout_ms=3000)
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline:
        items.extend(runtime.poll_output(timeout_ms=20, max_items=16))
        frames.extend(consumer.poll(timeout_ms=0, max_items=16))
        if any(item.get("kind") == "terminal" for item in items):
            frames.extend(consumer.poll(timeout_ms=0, max_items=32))
            break
finally:
    runtime.close(timeout_ms=5000)
```

- **本轮实际运行（V17 集中返修短测，不声称已完成 1800 秒；沿用上轮已重编 Swift helper，本轮未改 Swift 源码）**：`test_voice_runtime_v17.py` **21 tests OK**（新增覆盖直接 `start_text_turn` 替换活动旧轮/复用 `turn_id` 的立即唯一 `superseded` 关键回执、旧 PCM 清除与旧句柄控制不伤新轮、非 tick append 失败 `failed` 回执清旧 PCM、VAD barge-in 10 ms 与 20 ms 长 tick 丢弃整批捕获旧音且关键终态唯一、20 ms 长 tick 自然完成保留尾帧与终态链接、consumer 原对象身份防伪造/复制/跨实例/旧句柄及关闭前未 start 释放、observer 独占 claim 不覆盖/不误 detach、poll 时钟读取异常 fail-closed 丢弃不旧时刻交付、V10 默认无 observer 不额外读口型、README 示例、demo/stability），V15/V16/V17 合并专项 **66 tests OK**，全量 `python3 -W error -m unittest discover -s spikes/voice -p 'test_*.py' -v` **489 tests OK**；`demo_v17_pcm_stream.py --offline-only --json` 与 `--require-native --json` 均 `ok=true`、checks 全 true（21 消费 PCM 帧/5040 音频帧/10080 B，完成回执 2400 帧对齐，overflow 7/stale 4~6/discontinuities 2，队列 peak 8=capacity/上限 3840 B、终态 queue 0、max_delivered_age 0.0567~0.0723 s ≤ 0.08 s、consumer releases 1、observer_errors 0、helper exit 0/worker exited/duplicate close），缺 helper 退出 3 且 `ok=false/summary=null/error=native_unavailable`；`stability_v17.py` 短墙钟快消费 `--seconds 2 --cycle-seconds 0.5 --max-pcm-pending 64` `ok=true`（2.0329 s、176 ticks、tick/advance ratio 0.88/0.88、skip ratio 0.03、150 chunks/36000 帧/72000 B、source 33840+silence 2160=36000、terminal links 4/4 aligned、stale 21/overflow 0/capture 0、discontinuities 3、max_delivered_age 0.0771 s ≤ 0.64 s、peak 10≤64、receipts 18/18 matched、CPU 0.162、RSS Δ208 KiB、FD/线程 Δ0、cleanup 全通过、errors=[]）；慢消费 `--pcm-slow-consumer-ms 50 --max-pcm-pending 16` `ok=true`（2.0686 s、155 ticks、ratios 0.775/0.775、skip ratio 0.04、24 chunks/5760 帧/11520 B、source 5280+silence 480=5760、terminal links 1/1 aligned、dropped 125=overflow 38+expired 14+stale 73+capture 0、discontinuities 14、peak 16=capacity/7680 B、max_delivered_age 0.1595 s ≤ 0.16 s、receipts 18/18 matched、CPU 0.155、RSS Δ0 KiB、FD/线程 Δ0、cleanup 全通过、errors=[]）；本轮证据位于 gitignored `spikes/voice/.build_v06/v17-20261217-190140-review1/`（未覆盖旧证据）；未执行 1800 秒，未验证真实 live/声卡/硬件/权限/网络/凭据，仅离线 `render_backend=python` + 编译 Swift 离线异步通知/原生离线渲染 helper。

## 23. 离线回归覆盖

- 多段严格顺序（乱序到达未来段先缓存，前序播完才进输出）、首块早播、真实块消费。
- 输出粒度一致性：十个 1ms 块一次推进 10ms、跨块奇数半帧字节拼接、同一段相同 PCM 以整块 vs 十块/分次 tick 入队时的消费量、用时、终态回执与口型完全一致。
- `received` 非终态 vs `completed` 终态分离；每段/每轮终态唯一；回执累计量与实际队列字节一致。
- 播放中打断、新轮次替换、主动取消（含未收到任何音频时取消）、关闭回收、幂等控制。
- 回调重入：替换旧轮终态监听器内再 `start_turn` 被 `EngineReentrancyError` 拒绝且无孤儿/覆盖；`close()` 终态监听器内再 `start_turn`/`advance` 被 `EngineClosedError` 拒绝且关闭后无 active；回调内 `interrupt`/`close` 被拒绝，外部正常打断仍可用。
- 旧任务迟到 audio/end/error 丢弃；业务 `turn_id`/`segment_id` 复用隔离；旧句柄控制不误伤新轮次；自然完成后迟到回调丢弃。
- 异常：传输 error、空段结束、奇数 PCM 字节、段结束后新块、重复 end、非法 seq、未知事件、缓冲上限、输出入队/推进异常、transport 启动失败（含凭据脱敏）、engine 关闭。
- 缓冲区/输出队列/模拟调度清理、transport active 回收。
- 口型：正弦 RMS 数值、静音 PCM 归零、underrun 归零、停止 reset 归零、只由输出消费驱动、旧轮次不再输出 cue。
- 真实适配器：默认关闭不调 factory、凭据仅调用时注入且不读环境变量、固定 URL/模型/音色、`session.update` 字段、Base64 PCM 解码、两段顺序提交、`session.finish`/`session.finished`、服务端 error（错误码规范化、`error.message` 丢弃不泄漏）、语音/模型/模式/格式/采样率不匹配、非法 JSON/Base64/未知事件/failed response/错误顺序、缺/空/错配 `response_id` 的 delta/audio.done/结构事件、`response.audio.done` 后的 delta、重复 audio.done、`response.audio.done` 前的 response.done、`response.done` 缺/错配 id、残缺响应归属不计入当前段、peer 断开（完成前失败、全部 end 后放行排空）、发送失败脱敏、中断/取消关闭 socket 且不再发送后续段、同适配器取消后新轮次复用新 socket。
- WebSocket：掩码、126/127 长度、拒绝被掩码的服务端帧、非法输入；假 socket 下 `recv_text` 多帧合并保留后续文本/ping/close、跨调用分片与穿插 ping、SSL pending 优先读取、部分 TLS 记录在 `timeout=0` 不阻塞不误关、发送失败关闭底层 socket、ping 回发失败关闭 socket。
- V02 增量：`open_turn`/`append_segment`/`end_input` 首段在第二段追加前播放、段结束不提前结束未封口轮次、播放前/排空中/追平后封口、空流封口 `empty_stream`、段 ID 保留、非法序号/重复段 ID/封口后追加/旧代次/错误句柄拒绝而不伤活动轮次、新代次复用业务 `turn_id`/`segment_id` 隔离、积压段数/文本累计上限错误提示、未播音频积压（当前段持续到达越限清理与新轮次恢复、消费释放额度、未来段转当前不重复计数、长段累计播放不按积压计、未来段单段/总上限）、增量重入拒绝、固定/增量互相替换、打断/取消/关闭回收。
- V02 超时：`input_idle_timeout`（开轮无输入与段播完未封口）、`first_audio_timeout`（封口前后与进展重置）、`stall_timeout`（中途停滞）；单字节首块与整帧播尽后残留半帧且传输停更时诊断 `awaiting_continuation` 且按时 `stall_timeout` 清理、半帧在时限内补齐为整帧继续播放、半帧直接 `end` 报 `odd_pcm_byte_count`；100ms 缓冲排空超过超时阈值不误报、持续合成超过超时阈值不误报、下一段首音计时不被前段排空误计、转换 tick 不误计、`None` 关闭超时、部分 tick 粒度、失败清理与迟到回调丢弃、新轮次恢复、`wait_phase` 阶段与 `unplayed_audio_bytes` 一致。
- V02 真实适配器：增量在 `session.updated` 前追加/封口排队后逐段仅提交一次、响应进行中追加/封口延后到 `response.done`、上一响应结束后追加、封口早于/晚于最后 `response.done` 时 `session.finish` 恰好一次、排空中封口、未封口不 finish、对端关闭（未封口失败/已封口 finish 后放行排空）、增量控制校验与重复封口幂等、适配器超时后清理并开新连接恢复。
- V03 音频输入/VAD：支持格式与显式拒绝（非法采样率/立体声/非 PCM16/非法 `frame_ms`/非 bytes）、整块 vs 1 字节/奇偶分块分帧与 VAD 事件/语句完全一致、跨块奇数字节拼接、结束残帧（完整尾样本不补零短帧、仅一个不完整样本字节丢弃计数、仅 1 字节不产帧、空流/精确整帧/重复 finish/关闭后喂入拒绝）、样本范围与 ms 时间定位、能量阈值可配置、直接 VAD 配置/帧校验；起说确认、瞬态噪声 `noise_rejected`、噪声不产句、短停顿不碎句/等于阈值切句、前滚保留与流起点截断/零前滚、连续多句不重叠、最长句强制切分不丢音不重叠、持续长语音时长/缓冲有界、`input_end` 收尾、末尾未确认候选拒绝、末帧含语音时尾样本规则；`feed_updates` 有序音频 chunk 与整句 PCM 一致、初始/续传 chunk 样本连续、尾静音暂存后恢复一次/结束丢弃、partial frame 在 `speech_end` 前提交、`begin_new_turn` 候选/活跃句 `turn_change` 清理不混入下一轮、未成帧旧字节丢弃。
- V03 ASR 接口/模拟器：配置与传输校验、脚本 partial/error/final 顺序与 `auto_emit`/手动投递、`partial_at_bytes` 句末前 partial 且 final 仅在 `end_audio` 后、结果字段（`turn_id`/唯一识别代次/句 ID/样本与 ms 范围/revision）、句末前 partial `end_sample/end_ms=None`、partial 非终态且不提交、唯一终态、提前 final 按 `protocol_error` 拒绝、迟到/重复/低序号/乱序/无序号重复 final 与 text 丢弃、并发多句乱序 final、整句与流式 PCM 分块按序完整送达、起说即 open 并发送前滚+确认音频、后续帧持续发送、暂存尾静音恢复/丢弃/不重复漏发、句末只 `end_audio` 一次、流式最长句切分、有界并发/等待队列（前句等待 final 后句不丢音、排队已结束补发并带已知终点、排队未结束实时续流、队列满显式 `overload` 且不重提、恢复）、确定性超时从 `end_audio` 起算（长句说话期间 `advance` 不误超时、句末前 partial 不重置、`None` 关闭、迟到丢弃、恢复）、服务/协议/传输打开·发送·轮询错误清理恢复、取消活动/排队/`cancel_all` 中途丢音不重提、`supersede_all`、`replace_with` 校验与替换、`close` 终止/关闭/拒绝新提交、`begin_turn` 候选/前滚重置与活跃旧句 `turn_change` 原轮归属、相同业务 `turn_id`/`utterance_id` 复用与旧代次隔离、bool/float/不可哈希非法事件 generation 不命中有效 int 不抛异常、回调异常计数、pipeline 分块 VAD+ASR 边输入边送端到端/`begin_turn` 复用/超时回收/关闭清理。
- V03 打断联动：默认关闭不打断且禁用起说消耗绑定防迟到启用、显式启用、仅确认 `speech_start` 且绑定与输入代次匹配触发一次、噪声/静音/`speech_end`/错输入/旧绑定/重复事件忽略、替换播放与复用 `turn_id` 不误伤、真实 VAD 噪声拒绝后起说端到端、V02 播放缓冲清空/唯一 `interrupted` 终态/transport stop/口型 `reset` cue/`current_mouth=0.0`、新播放新绑定恢复、旧绑定迟到回调失效、`disarm/close`/校验。
- V04 静默探针：默认/无 `--live` 不读环境凭据（仅拦截凭据键访问）、不调用网络连接；离线正常两段在 `session.updated` 后提交第一段、首音后追加第二段、显式封口一次、单次会话/固定两文本/无重试；WAV 头与 PCM 字节、每段/合并帧数时长 RMS 峰值静音/削波比例、接收/消费字节一致与消费顺序、唯一终态回执、口型时间轴末尾 reset/current_mouth 归零、墙钟字段与虚拟播放时钟分离；离线 `timeout` 真实墙钟截止与清理；`error`/静音/空/奇数 PCM/仅一段/缺失凭据失败且无 WAV、仅脱敏诊断报告；`silent` 即使引擎 completed 也被 validation 拒绝；异常/意外异常 abort 清理且异常消息不泄漏；CLI 参数错误与误传 key 不回声；`--live` 缺失环境凭据不联网失败、环境凭据只注入一次且连接失败不泄漏/不重试/清理、新行凭据在工厂前拒绝；配置不匹配在联网前失败；`observer` 仅输出白名单事件名/字段存在/安全枚举，绝不输出原始 ID/文本/错误消息。输出安全：已有同名 WAV 或报告（普通文件）在任何 builder/网络前以 `output_conflict` 拒绝且内容不变、无新文件/锁；有效与悬空软链、同名目录同样拒绝且目标/软链不变；已有锁以 `output_busy` 拒绝且不删他锁；同目录真实并发仅持锁首轮继续、次轮拒绝，首轮失败报告未被覆盖；输出路径为普通文件安全拒绝 `output_path_invalid`；WAV 已创建后抛异常或报告写入失败时只清理本次创建文件与锁，保留无关用户文件且不泄漏异常文本。
- V05 真实 ASR 适配器与探针：默认关闭/固定配置/不读环境与工厂不调用；凭据/工厂/输出错误脱敏、默认连接器固定 URL/Bearer/严格 TLS 接线、observer 异常隔离与白名单事实；假握手 socket 验证非 101 仅保留合法 401/403/429/其他数字状态码、非法状态/过大/提前关闭/accept 不匹配无原文泄漏、TLS/连接异常分类隐藏原始异常（V04 兼容）；ASR observer 将 401→`http_401`/`authentication_failed`、403/429/其他 HTTP/一般握手/TLS/连接/超时映射安全分类，close 失败只报 `cleanup_error`；探针 live 路径 mock 握手失败验证首因主错误、未达阶段无级联错误、从未建连 vs 建连后未清理（`connection`/`cleanup_ok`）、标准库假 socket 端到端 401、CLI 摘要脱敏；`session.created` 默认值兼容与 model 校验、`session.updated` 配置匹配/缺失字段容错及不匹配拒绝、commit 前 `.text` 仅临时 partial（不提前 final）、completed-before-commit 拒绝、append 在 updated 前排队、commit/finish 恰好一次、committed/item.created 处理、`text+stash` 不累加预览、唯一 completed（空/空白不成功）与 `session.finished` 后最终回调顺序、缓冲上限/空音频/非法 PCM/发送后追加/取消/关闭/断开/接收发送错误/重复完成/迟到预览/跨代次隔离、单活动识别约束；V03 `AsrSession` 队列 overload、`final_timeout_ms` 超时取消关闭、仅调用时凭据透传不落请求/结果/诊断且 `_Recognition` repr/队列等待/取消/终止不泄露；探针离线正常 24k→16k 低通/长度校验/送音字节与真实节奏/poll/时序区分/CER=0/唯一终态/清理，文本不匹配链路成功文本不吻合，commit 前 partial 场景、仅 partial/空与空白 final/无 finish/超时/错误/断开/迟到事件均不成功且脱敏，凭据/标识/路径/非样本中文/过长转写报告脱敏但保留数值 CER，单次有界读取与固定 live SHA256 白名单（无自定义参数、公开常量改写不可绕过，mock 私有校验路径）、mock 环境凭据注入/缺失/新行/连接失败无重试且联网前拒绝未授权输入，默认离线 CLI 不读凭据/不联网，输出报告冲突/软链/独占锁/并发/异常清理与 CLI 不回显参数值。
- V06 macOS 原生离线输出与无声双向：`test_native_audio.py` 覆盖真实编译 Swift helper 的 `AVAudioEngine` offline manual rendering / 原生 PCM 非静音波形误差与原生统计、顺序分块/1 字节任意碎片/非整 tick 末块（250 帧=240 源帧 + 10 源帧 + 230 欠载填充，渲染时钟 20 ms vs 回执位置 10.417 ms）、超过 `max_render_frames` 的 advance 原子分块、`max_advance_ms` 超限前拒绝不分配大缓冲与正常 72000 帧大 advance（65536+6464 分块）、`manualRenderingSampleTime` 前后位置/增量/连续性与累计帧校验（正常/欠载/暂停/打断换代/双向场景，无硬件时钟字段，假 helper 不连续 time 明确 `native_sample_time_mismatch` 失败清理）、暂停/恢复原生静音不消费源帧与恢复连续、flush/打断换轮无旧音频残留与迟到旧 transport 事件隔离、队列字节/块数超限与 `PlaybackEngine` failed 收据、缺失 helper/非 macOS 显式不可用无回退、假 helper init/render 失败/意外退出/非法 JSON/错误 requestId/错误帧数/静音伪造/超时终止/清理指标、init 成功后停读大报文（65536 帧）受控超时含线程时间兜底且源帧不误记、停读 helper 有界关闭回收、多轮 helper 生命周期、默认 `DeterministicSilentSink` 路径不变；显式只读 24k WAV 校验/非整 tick 250 帧只读不改/非法格式在 helper 之前拒绝；双向静音场景验证静音/短噪声不打断、确认起说一次匹配代次打断、口型清零与 reset、新播放恢复完成、旧绑定 `stale_binding`/旧 transport 3 个迟到事件丢弃、脚本 ASR final 仅留 V03 结果；demo CLI 默认合成/`--input-wav`/非法 WAV/缺失 helper 显式失败与输出脱敏。
- V07 回声抑制与双讲打断：`test_echo_canceller.py` 覆盖默认关/显式开/关闭释放、帧长与类型拒绝、缺参考旁路与计数、固定帧时钟、重置/换代/旧代次无害拒绝/保留回声路径、单步撤销、因果前缀不变性；`test_echo_eval.py` 覆盖独立宽带合成信号非纯音、因果分数延迟/增益/多径/有界通道、5 组非整帧延迟/不同增益/含噪/多径回声单独 ERLE 与零误触发/未处理基线误触发、5 组双讲确认延迟/近端相关与能量保留/冻结、近端单独保留、短噪声拒绝、确定性前置静音+有色类语音/音量变化回归、口径字段与只读合成 WAV 哈希不变；`test_echo_scene.py` 覆盖 V06 observer 实际完整渲染块（欠载/暂停静音）、回调失败显式清理、默认 `rendered_observer=None` 不构造/收集块 PCM、V06 原生无声四阶段（回声单独+短噪声+暂停/欠载、双讲打断一次、换代恢复+旧尾音/旧绑定/旧 transport 迟到、全零参考近端单独打断）、原生不可用显式失败、CLI 默认合成 JSON/只读合成 WAV/非法 WAV/缺失 helper 返回码与脱敏；本机 `.build_v06/v07-checked-wav/` 两份 gitignored 开发回归材料存在时额外只读复验 `--input-wav --json` 返回 0 且哈希不变（不存在时明确 skip，不作为干净环境通过依据）；V06 既有 18 项原生与全部 V01–V06 回归保持通过。
- V08 口型精细化与时间轴：`test_lip_timeline.py` 覆盖默认关闭/三条件门控、未消费队列不摆嘴、10 ms 窗 RMS/底噪/快起慢落/2 ms 网格与 8192 点/256 断点有界资源、静音/欠载/暂停/恢复归零、直接连续 PCM 1/2/4 分块完全一致、引擎 1 ms vs 20 ms 入队分块与 250 帧非整 tick 在 10/20 ms tick 块长下时钟 20 ms/消费 250 帧且时间轴差 0、无自动绑定/显式绑定 required、错 turn/错 token/reset 时序/重复乱序/跨 playback/旧 reset 拒绝不伤新代次、restart 后相同 turn_id/playback_id 旧 token 音频与 reset 被拒绝、角色切换/ineligible 新轮清空旧时间轴且不导出旧帧、端点 reset 全部原因立即归零释放、独立 scope、关闭/撤销/重启立即清零、纯文字 0、无 raw PCM 回退路径、小窗口截断后丢弃区采样为 0/窗口元数据/`export_fixture` 明确 `timeline_truncated`/超长帧 `fixture_too_long`/流运行器失败清理、NaN/Inf/负/超限时钟拒绝与百万毫秒欠载 O(1) 有界、引擎处理器回调重入保护与非法 sink 时钟、直接连续 PCM 分块、夹具 schema/非空 playback_id/30–60 fps/断点零点/末点=时长/帧时钟无漂移/非法输入拒绝、过时帧与旧播放帧跳过、`forceZero` 即零、网格与 30/60 fps 渲染误差边界分离、SVG 相对播放原点 x 坐标/首尾刻度留白/末端断点标签向内不裁切/标题图例无 `input_wav`/无脚本外链、JS 示例只读 Node 验证、既有 `coordinator.js` 只读合成适配器验证及文件哈希不变、纯 Python 与 V06 原生（含 250 帧非整 tick 与默认 28810 帧）帧数/时钟/回执/口型/清理及原生-纯 Python 时间轴一致、缺失 helper 显式不可用不伪装、CLI 默认合成/`--offline-only`/`--require-native`/帮助参数/只读合成 WAV/两份本地 V04 回归材料/非法 WAV/输出冲突·软链·旧锁拒绝不改证据/产物字段与无路径泄漏。
- V09 VoiceSession 运行时：`test_voice_session.py` 覆盖合成 PCM → 可选回声 → VAD → 脚本 ASR partial/final → 不自动播放转写 → 上游显式增量文本 → 模拟 TTS → 回执与实际消费帧/V08 口型/时间轴夹具/时钟一致；强句柄所有权（同 `session_id`/`scope_id` 跨实例值相等句柄互不承认、旧句柄/错误句柄 append/end 抛 `StalePlaybackError` 且当前段/封口不受影响、带 handle 的 cancel/interrupt 错传返回 False+error 且当前轮不被取消/打断、无 handle 当前轮语义保留、active getter 原样返回同一对象、引擎每次新对象被拒绝）；插话打断（显式绑定、禁用门控不打断、旧绑定 stale、同业务 `turn_id` 新代次恢复、旧代次迟到 transport/旧句柄拒绝）；`cancel_input` 解除旧 barge-in 绑定；跨会话同业务 ID/输入业务 ID/识别代次隔离与晚到 ASR final 丢弃；Voice/口型默认 opt-in False、显式开启、外部已启用 `LipSyncProcessor`/`echo_processor` 门控拒绝与 wrapper 防越过、关闭后能力报告 false；TTS 错误/首音超时/ASR 超时/脚本 ASR 错误与恢复；播放缓冲上限、增量段数/文本上限、ASR overload、参考队列原子上限（含奇数残帧拒绝无副作用）、换代/终止/取消/禁用清参考半帧、输入单块复制前拒绝、连续多轮小上限历史截断与总数/时钟/终态保持、`close_errors` 诊断、单次 `advance` 上限与时钟非法输入；回声开关重复设置幂等、无回声→开/开→无回声切换不丢半帧并保持 PCM16 字节序/帧对齐（1 字节+319 字节任意分块 VAD/转写/样本数与基线一致）、`finish_input` 后拒绝 `push_reference_pcm`；演示 CLI `--offline-only`/`--require-native` 互斥退出2、显式缺 helper 退出3、`-O` 下校验仍显式生效、顶层报告 schema 与路径内层 schema；取消播放/手动打断/取消输入/带活动播放+输入撤权/关闭、迟到回调无害与资源关闭；事件回调异常/重入隔离与提交文本不泄漏；固定 TTS/ASR 配置属性校验；纯 Python 与 V06 原生无声路径（实际消费源帧=回执、口型开合/终止零、helper 波形 0 LSB/时钟连续/清理指标）；README 中的确定性演示命令可复验。
- V10 同步双向运行：`test_duplex_voice.py` 覆盖显式 opt-in 与保留的 V09 默认门控/构造校验（固定 24k/16k/10ms、拒绝注入 sink/echo_processor/格式偏离、`max_input_chunk_bytes<320`/非法类型拒绝且 `=320` 可运行）、严格 10ms 帧类型/长度失配在渲染前拒绝且状态不变、原 `advance`/`poll`/`feed_input_pcm`/`push_reference_pcm` 互斥拒绝；纯 Python 实际渲染参考计数与停顿/欠载/非整尾块补零、暂停/欠载不产 audio 口型、回执消费源帧、终态归零；暂停时未播未来队列不被用作参考（合成未来回声仍可触发，证明防未来参考）与手动参考拒绝；V07 开关切换/取消/换代与 echo generation/时钟连续；外部时钟驱动（engine 侧与 pipeline 侧）检测拒绝、渲染失败/回声失败 fail-closed（取消活动播放、lip reset/0、ASR 取消了结无正常 final、不推进 ASR 时钟、sink/pipeline 关闭、稳定错误码拒绝新工作、close 幂等）；带活动播放+非零口型+等待 final 的 ASR 的致命失败清理与无正常转写回归；显式 echo 启用但处理器被关闭/换代失败时 `duplex_echo_unavailable` fail-closed 且不旁路给 VAD/ASR；渲染样本时间缺失/None/bool/负值/增量不匹配/跨块跨帧不连续（含前一步成功后下一步时间回退）均致命校验；`finish_input` 后 `drain` 的输入打开拒绝/非法 ms/`clock_advance_limit`/剩余播放完成/ASR final 超时无假 final/等待 final 由 drain poll 正常完成/后续纯输出提交经 drain 完成/无新参考与 echo 计数增长/统一时钟及 `drain` 渲染失败 fail-closed；原生路径致命失败释放 helper 清理指标；跨会话同 ID/句柄隔离、撤权/关闭清理、回调重入拒绝与有界事件/历史/单步渲染块存储；`OfflineDuplexFixture`/计划辅助校验与计划边界；纯 Python 演示汇总门限、`comparison_basis` 口径与脱敏（无原始 PCM/路径/凭据）；CLI `--offline-only`/`--require-native` 互斥退出2、纯路径、强制原生真实 helper 完整场景与清理指标、缺 helper 退出3 且 `ok=false`/`summary=null`、`-O` 下显式 `_require()` 仍校验不虚报；原生路径实际渲染 0 LSB、sampleTime 连续、无 hardware clock、清理无错。
- V11 不定长缓冲/时钟偏差/稳定性：`test_buffered_voice.py` 覆盖显式 opt-in/构造校验（ppm/范围、队列/水位、observer、V10 既有构造限制）/voice 门控/原 V10 驱动入口互斥；无偏差整块/奇偶/大块/1 字节逐字节/`memoryview` 分块实际帧逐字节等价、事件为空/诊断一致与样本/字节/输出/时钟守恒；启动水位等待与整数毫秒余数、欠载零帧独立核算且不推进位置/不计校正、欠载后新输入顺序恢复、终尾 flush/补零/奇尾丢弃/余数丢弃；±200 ppm 校正与未校正基线（+200 饱和前队列原子拒绝、-200 欠载零帧并停在首次事件）对照、实际 PCM 全量/代表帧独立线性插值参考一致、±2000 ppm 更大偏差、有界抖动无偏差水位；超限前原子拒绝无部分入队/大时钟拒绝/非法参数；`finish_input` 后活动播放由 V10 `drain` 完成且无新参考/echo/不增 V11 帧、`drain` 前拒绝对齐 V10；取消/换代旧奇字节不拼接与代次隔离；撤权/关闭/致命回声失败清理与稳定错误、observer 异常隔离、回调重入拒绝；`test_stability_v11.py` 覆盖短真实墙钟稳定性正/负 ppm 的报告 schema/pass_conditions/elapsed/最小工作步数/样本收支/校正方向/水位峰值/周期轮次/口型归零/无 VAD/ASR/错误/有界无历史传输/资源指标/清理/脱敏与 CLI 独立运行；V11 demo CLI 纯 Python 与强制 V06 原生门限（双讲 140 ms 一次打断/3360 帧、脚本 ASR partial/final、同业务 ID 恢复 completed/2400 帧、无假触发、口型 reset 0、奇数分块/尾字节核算、V10 参考/echo/时钟/清理、原生 0 LSB/sampleTime 连续/helper 清理）、互斥参数退出 2、缺 helper 退出 3 且 `ok=false`/`summary=null`、`-O` 显式 `_require()` 仍校验与脱敏。
- V12 自适应时钟/动态缓冲：`test_adaptive_clock.py` 覆盖构造/参数/边界/最坏边界最小队列/能力门控/固定 V11 兼容；零偏差无抖动 600 ticks 逐字节等于顺序源 PCM+尾帧；零偏差有界抖动/odd chunks/非整 ms 输出时钟全帧独立线性插值与尾帧；未知 ±200 ppm（初始 0，不传真值）收敛/末段误差/水位/真实 PCM 顺序插值/守恒；未知 +200→-200 中途换向双阶段；未校正固定 0 基线溢出对照；越界 +1500→+200 钳制不假锁/停流冻结恢复/超限原子拒绝恢复；不同分块与输出时钟毫秒等价、取消/禁用换代隔离、observer 只读回调重入拒绝、致命回声失败 failed/frozen 与清理；稳定性短墙钟 API/CLI 阶段报告、短测不宣称长时收敛或已校正（`correction_observed=null`）、长判据评估器、加速 60 s 等效真实会话+跟踪器验收；按成功帧累计的实际校正/稳态尾段滑窗、真实重复换向 4 阶段、真实零偏零校正、合成负例（冻结步长/反向/幅度不足/零真值非零校正/正负阶段不抵消/破坏单阶段）、`_pass_conditions` 三态与默认 V11 固定兼容；纯 Python 与 V06 原生 `--adaptive` demo 双讲/恢复/口型/回声/清理/脱敏；README 第 17 节自适应对接示例实际执行且关闭无错。
- V13 设备生命周期与恢复：`test_device_lifecycle.py` 覆盖构造/参数/格式校验、工厂部分初始化失败与关闭失败/缺 native helper/构造后失败清理、`voice_enabled` 禁用/启用状态跨全部重建保持、`lip_processor` 等有状态 `session_options` 关闭/复用拒绝、token/handle 必须为当前签发/返回的进程内原对象（`dataclasses.replace` 同值重建及预测新 generation 均拒绝、旧操作拒绝后当前会话正常、无效 `handle.token` 不抛 `AttributeError`、跨会话 `foreign_token`/`foreign_playback_handle` 语义保持、`to_dict` 仅描述）、`format_change` 仅 running 可正常变更且 stopped/error 不复活、close 后 `voice_enabled` 属性/诊断不可用、工厂与传输 `poll`/`stop`/`close` 重入拒绝/诊断可读/异常后保护解除/销毁重入清理失败暴露、传输关闭失败不静默成功（`cleanup_failed`/`cleanup_ok=false`/计数）、显式启停/重启、活跃播放路由切换唯一终态回执与旧 token/句柄/迟到回调拒绝、同 ID 重连/重复切换、系统中断保持/叠加损失/显式解除→error→显式恢复次序/非法格式与 `recover`/`reconnect` 不能绕过、拒绝信封/参数不耗序号不改状态、`format_change`/`recover` route_id 校验、可选 handle 延迟打断/取消精确匹配（同代同业务 ID 旧播放不误伤、显式当前轮语义保留）、设备丢失/断流/恢复、格式拒绝恢复、时钟回退/大跳变/显式恢复、撤权/关闭幂等与旧恢复阻断、回调重入/跨会话隔离、有界诊断/历史、真实夹具双讲 ASR/回声/口型、真实 V12 自适应收敛与重连全新控制器/旧控制器冻结、100 周期异常恢复压力与队列/历史/传输/FD/清理、纯 Python 与强制 V06 原生 demo（缺 helper 退出 3）、短墙钟稳定性严格通过条件 CLI/参数错误与脱敏、README 第 18 节示例执行；原生路径本机 8 个 helper 全部退出码 0/清理无错/sampleTime 连续/0 LSB。
- V14 原生设备事件桥接：`test_device_events.py` 覆盖默认关闭/构造与模式校验/缺 helper/终态拒绝、直接编译 Swift helper 异步握手先于事件/无 edge/非法协议命令与 raw/重复乱序/大 observedMs/硬件配置保守/AppKit 与 synthetic_lifecycle 区分、Swift 源码 live 观察者正确取消与主线程非阻塞/设备默认变化 coalesce 与刷新失败 reliability_lost/回调失效校验/无逻辑硬件格式契约、握手粘包+分片+缓冲首行+行长上限+退出子进程失败握手优先、协议字段非字符串 fail-closed 无 TypeError、活跃播放回执口型/无自动续播、同名重连/AV 配置变化/断流/格式/停止态门控/中断保持叠加损失恢复、队列满+Swift `reliability_lost`+helper 异常退出/握手与事件超时/协议错误 fail-closed 唯一回执与口型零+显式恢复、可重试注入前背压、旧订阅/重订阅/显式恢复/外部代次隔离 queued+在途+旧管道+旧 Swift 快照、恢复/重订阅 helper 重启失败安全停用+显式重试、safety_held 拒绝 resubscribe 无孤儿 helper、普通 V13 中断 hold 所有权/recover 拒绝解除/resubscribe 重建接收 end 事件/叠加损失转 error、同批有序中断解除/路由重连、live 模式协议桩空闲等待与安装失败不虚报、跨会话无 token 通道、撤权关闭自动清理、demo 双模式/缺 helper/脱敏、README 第 19 节示例执行；真实 live 原生接收代码编译通过但未执行真实监听/硬件验证。
- V15 单所有者有界运行循环：`test_voice_runtime.py`（24 tests）覆盖默认关闭/构造校验（含拒绝 live 模式与 max_control_pending 校验）/显式启动/空闲工作线程自动处理 Swift 离线异步事件（含直接 helper 流无宿主 pump）/关闭幂等与真实 worker/helper/device 清理、活跃播放路由同名重连/系统中断恢复/可靠性丧失 fail-closed 唯一消费回执+口型零+显式恢复、显式 bridge 必须绑定同一 device/原 running 共享 device 并发 start 仅一赢家/未认领或失败实例 close 不触碰别人资源、辅助控制队列硬上限/诊断合并/recover-resubscribe in-progress 去重/公平调度指标/控制洪水下普通进度与 close 终止优先、无效或失败 recover 不清空挂起原生中断事件与普通音频且 running 无效 recover 返回 device_already_running、事件优先于排队旧音频与 recent_tasks 可观察顺序边界、事件突发公平不饿死普通任务、有界队列满背压/取消/等待超时/deadline 过期均不迟到生效且清空载荷、无活动 handle 的延迟 interrupt/cancel 返回 False 不误伤随后排队的 start_text_turn 新播放、可变 bytearray/memoryview PCM 提交冻结与 raw 递归快照/非法载荷拒绝、重复 stop/stop 优先清挂起/revoke 优先清挂起/close 优先清挂起与幂等清理、多生产者并发提交公平无丢任务、helper 异常退出清理+显式恢复可继续、普通 V13 中断 hold 拒绝 recover 且 resubscribe_native 恢复接收 system_resume、启动超时/并发 close 取消收尾/迟到启动不进入 running/外部调用阻塞返回 runtime_timeout/预存 running device 超时不误关、worker 回调内 task.result() 重入拒绝、worker 任意 BaseException 崩溃完成在途 task/清挂起/唤醒等待者并释放所有权、初始化 BaseException 清理并释放所有权无 assert、跨实例/旧代次/重建 token 与旧句柄隔离、demo 双模式/缺 helper 退出 3/脱敏、stability 短墙钟 API/CLI 时长进度密度与最大推进/通知间隔条件、README 第 20 节示例实际执行；全部通过编译 Swift 离线异步通知路径，无纯 Python 假事件替代。
- V16 单调墙钟自动驱动与有界输出消费：`test_voice_runtime_v16.py`（21 tests）覆盖默认关闭/手动模式兼容、自动模式同步/异步/通用 `submit` 手动推进全拒绝、空闲自动推进且不自动开始播放/不伪造输入、输出项代次/时间/实际渲染增量/逐步真实消费帧/口型/事件字段与无原始文本、V13 逐步消费口径（静音/空闲 0、活动≤单步渲染预算、总和=完成回执、取消帧不计入下一播放、`consumption` 终态累计与渲染源帧分区及 by-state 核对）、连续多路由/同名重连/中断保持+唤醒/取消/自然完成/关闭后一次消费确认全部应有回执不丢不重复、身份 `(generation,playback_id)` 与消费帧归属正确、旧普通输出清除、VAD 打断/禁用语音/桥可靠性丧失/stop·revoke·close 非自动 tick 终态回执路径、无消费者关键硬上限有界显式 `output_critical_overflow` 且回执 ledger dropped 可见、注入确定性单调时钟短抖动有限追赶/中等重同步跳过/长停顿/时钟回退/非法时钟停用与 `resume_auto()`（无突发补播）、慢消费者有界丢弃/关键保留/全关键背压恢复、活动播放遇到长停顿/回退/非法时钟/推进异常时故障安全停用经 V13 门控在锁外结束播放并清旧普通输出/唯一取消回执/口型零/恢复后不续播、worker 回调与服务回调重入拒绝、原生通知优先与命令压力公平、V14 可靠性丧失/中断 hold/显式 recover 与自动驱动配合、真实短墙钟自主推进与 helper/worker/设备清理、demo 双模式/缺 helper 退出 3/脱敏、stability 短 API/CLI 独立回执逐笔核对与严格进度判据/慢消费者溢出丢弃与关键安全、README 第 21 节示例实际执行；全量实际使用编译 Swift 离线异步通知与 V13 真实推进/回执/口型路径。
- V17 自动循环离线实际渲染 PCM 输出流：`test_voice_runtime_v17.py`（13 tests）覆盖默认关闭/配置校验；手动 V13 `rendered_pcm_observer` 实际渲染参考与 V17 自动 PCM 逐字节/样本/源帧/补静音/样本时间/时钟/口型/暂停/后端完全一致，完成回执 2400 帧与各输出项渲染/消费增量及 PCM 帧和一致，`output_seq/terminal_output_seq` 对齐 V16 关键项，无 PCM 进入诊断/repr/metadata/输出项/文本；V06 原生离线音频 helper 路径同样与手动 V13 实际渲染逐字节一致；单消费者唯一所有权/重复 acquire/并发 poll/release/关闭自动释放/关闭后不可取旧 PCM；20 ms 自动 tick 拆分为两个对齐 10 ms PCM 帧；慢/无人消费有界容量/峰值/overflow/expired 丢弃、断点标记、延迟上限与帧/source/silence/chunk 守恒；取消/打断/禁用/撤权/故障/关闭清理旧 PCM 与关键回执唯一保留；渲染后异常清理（队列旧帧+半捕获帧丢弃、`resume_auto` 后仅新空闲帧且无旧字节、守恒）；VAD in-tick barge-in 清此前旧队列 PCM 并让本 tick 实际帧对齐唯一中断回执；Swift 合成路由通知换代清除旧 PCM、新代次独立新播放帧无序复用；demo 双模式/缺 helper 退出 3/脱敏；stability_v17 短 API/CLI 快慢消费通过全部 PCM 条件、资源/清理/脱敏；README 第 22 节示例实际执行。
- 文档样例：从 README 提取 V01 固定分段、V02 增量与 V03 边输入边送/打断三个离线代码块实际执行并校验完成、步数与清理；V04 离线 CLI/API 场景由 `test_tts_probe.py` 覆盖；V05 离线 CLI/API 场景由 `test_asr_probe.py` 覆盖；V06 命令行/原生场景由 `test_native_audio.py` 覆盖；V07 由 `test_echo_*` 与 `demo_v07_echo_barge.py` 覆盖；V08 由 `test_lip_timeline.py` 与 `demo_v08_lip_timeline.py` 覆盖；V09 由 `test_voice_session.py` 与 `demo_v09_voice_session.py` 覆盖；V11 由 `test_stability_v11.py` 执行第 16 节示例；V12 由 `test_adaptive_clock.py` 执行第 17 节示例；V13 由 `test_device_lifecycle.py` 执行第 18 节示例；V14 由 `test_device_events.py` 执行第 19 节示例；原演示与 `demo_incremental.py`、`demo_voice_input.py` 均离线运行通过。

- **V16 自动驱动与输出消费边界**：`auto_advance` 为显式 opt-in、默认关闭；自动模式仅禁用手动 `advance_output`（同步/`submit_*`/通用 `submit`），仍保留所有 V13/V14/V15 手动控制/事件/恢复入口与 V15 所有权/重入/清理语义；输出项是脱敏工程结果（实际 v13 24k 渲染帧/映射源帧/逐步实际消费源帧/终态累计快照/工程事件摘要/口型/终态回执），不是原始 PCM/音频流，不存储原始文本/音频/路径/凭据；`consumed_frames_delta` 是渲染 sink 源帧增量，`terminal_consumed_frames_total` 是终态累计快照，静音/欠载/空闲消费 0，活动单步受渲染帧预算约束，旧终态/turn 累计不冒充逐步消费。自动驱动以绝对单调期限有限追赶（默认允许额外 4 tick），超过有限追赶后重同步跳过错过 tick、超过 `auto_long_pause_ms` 或单调时钟回退/非法时安全停用并要求显式 `resume_auto()`；因此极端调度停顿会丢 tick/暂停而不补播；故障安全收尾在 worker 锁外通过 V13 `cancel_playback(token,handle)` 结束活动播放并产生唯一 cancelled 回执（原因为 `auto_fault_<code>`，口型归零），`resume_auto()` 不续播旧内容；若故障发生时设备已停止/中断或桥失败，则由既有 V13/V14 路径收尾；紧急 stop/revoke/close 仍优先。回环线程若能阻塞在原生/用户回调或 Python 调度，延迟/停用行为按此边界；`set_voice_enabled(False)` 自动模式安全结束活动播放仅在 V16 auto 模式生效，手动模式语义不变。自动模式 `poll_output()` 等待使用真实 `time.monotonic` 截止时间，注入 `monotonic_fn` 仅测试自动调度；回执账本与保留项有界（身份 `(generation, playback_id)`，容量 `min(16384, max(256, max_output_pending*4))`，每项至多一条规范回执），未读关键回执逐条保留不无限拼接，已交付/已丢弃不复活；输出队列普通项丢弃/关键项保留/全关键满暂停，全关键硬溢出显式驱逐最旧关键并 fail-closed，不声称无限关键积压；`stop/revoke/close` 后普通输出立即清除，保留的关键终态/转移项仍可由 `poll_output()` 取完。基准重置发生在代次/token、空闲后新播放、路由/中断/断流/显式恢复/重订阅/输出背压恢复/显式 `resume_auto`；持续改代次的原生事件风暴按每次新代次重置基准，不在代次间补时，但自动推进与关闭仍经公平调度不被饿死。`stability_v16` 独立回执核对账本同样有界（65536，超限显式失败），短测门槛（<60s：0.60/0.10）与长期门槛（≥60s：0.85/0.02）明确区分且不能互相替代；1800 秒长测留待独立本地 1:1 真实单调运行，短测/自动回归不声称已完成；仍仅离线 python render backend 与编译 Swift 离线异步通知，未验证真实 live/硬件/网络/权限/设备时钟/真实渲染观测。
## 24. 局限与未验证项

- **自动测试不联网；真实服务结论仅一次 V04 独立实测**：所有自动协议/PCM/增量顺序测试仍使用伪 WebSocket 与模拟事件，`StdlibWebSocket.connect` 的 DNS/TLS/HTTP Upgrade/真实网络收发不纳入自动回归。V04 在 2026-12-16 macOS arm64 的单次独立 `--live` 实测已走通 WSS 鉴权、`session.updated`、两段串行 commit、11 个 PCM delta/2 次 `response.done`/1 次 `session.finished`、正常关闭与 WAV/回执/口型校验（脱敏摘要见第 9 节）。除此单次样本外，其他网络/代理环境、重复性/稳定性、真实服务字段省略/顺序差异、限流/错误码/鉴权失败、V02 增量其他时序与 `session.finish` 其他行为未验证；`?model=...` 查询串按任务给定地址固定，尚未对真实端点抓包核对。
- **无真实播音**：`DeterministicSilentSink` 是虚拟时钟，不打开声卡、不产生声音；没有真实设备时钟、缓冲水位、蓝牙/拔出/睡眠恢复、降噪或自动播音路径。
- **真实适配器为逐段串行提交**：固定与增量轮次都要等上一段 `response.done` 才发送下一段文本（同轮单连接），因此跨段首声延迟高于一次性提交多段；未验证服务端是否支持并发提交及响应归属映射。真实端点仅在 2026-12-16 单次 V04 独立实测中观察到一次 `session.finished`/正常关闭，其他关闭时序未验证。
- **取消语义**：Qwen3-TTS Realtime 文档无 `response.cancel`，适配器以关闭 WebSocket 中止；服务端是否立即停止计费/生成未验证。
- **口型为能量近似**：块长对齐确定性 tick（默认 10ms），不是音素/viseme 对齐；真实 TTS 音频的能量阈值/开合观感未经实听调参。
- **确定性超时与无自动重试/重连**：等待/停滞超时只在调用方驱动 `advance` 的确定性时钟上累计，按 `block_ms` tick 判定，不是墙钟后台计时器；调用方不 `advance` 就不会超时。为免误杀长段合成/缓冲排空，超时在 `playing`/`draining` 阶段暂停、转换 tick 不计，且输入空闲仅在播放追平后累计。超时失败后不会自动重试、Provider 回退或重连；真实适配器通过关闭 WebSocket 清理，重连需调用方显式开新轮次。适配器 `recv_text(timeout=0)` 仍为单线程非阻塞轮询。
- **积压边界**：`max_incremental_segments` / `max_incremental_text_bytes` 是单轮**累计**段数/文本上限，等待播放不会释放，只能封口后另开轮次或提高构造上限；`max_buffered_bytes_total` 统一限制当前段输出队列 + 未来段引擎缓存 + 半帧尾巴的未播音频积压（消费即释放、O(1) 计数），`max_buffered_bytes_per_segment` 限制单个未来段缓存。它们不是全进程内存配额，历史回执/口型时间轴仍无上限保留，DashScope 服务端自身限流/文本长度限制未建模。
- **单线程驱动**：引擎不是线程安全的；`advance`/控制/事件回调应由同一线程调用，回调内不应阻塞，且回调内禁止重入修改引擎状态（见回调重入规则）；真实实时节奏由调用方按 `block_ms` 驱动。
- **内存历史无上限**：`segment_receipts`/`turn_receipts`/`lipsync_timeline` 为演示/测试保留；生产需按回执回调消费并截断或归档。
- **模拟传输保留迟到回调**：`SimulatedTransport.stop` 后仍保留 emit 回调直到 `close()`，便于注入迟到事件；仅测试用途。
- **凭据与日志**：调用方负责安全获取并传入 API Key；适配器不记录日志、不存凭据；DashScope 上游 `error.message` 被完全丢弃，失败回执/诊断只保留归一化错误码（适配器本地协议错误使用固定说明文本，不回显上游字段值）。接入侧仍应避免将整个回执对象原样写入外部日志或上报。
- **V03 脚本 ASR 不是真实识别**：`StreamingAsrTransport` + `ScriptedAsrTransport` 仅接口与脚本模拟；无真实 ASR 模型/音频推断，未验证置信度、语种/标点恢复、真实网络背压或服务端限流；脚本 partial 由 `partial_at_bytes`/手动投递触发，不代表真实解码进度。V05 另增默认关闭的北京 DashScope 流式 ASR 适配器与探针（见第 10 节），2026-12-16 北京实连在握手 HTTP 401 阻断、样本未上传；ASR 文本不会自动进入对话，A 仍负责对话策略与文本用途。
- **V03 能量 VAD 的能力边界**：仅基于分帧 RMS 能量与确定性规则，不是降噪/AEC/神经网络 VAD/真实语音检测；不支持非单声道、非 PCM16LE 或其他采样率；`max_utterance_ms` 从当前句首语音帧起算（单句总跨度可再加 `pre_roll_ms`）；未确认末尾候选按噪声抑制；尾静音暂存待判定期间不送 ASR；`begin_turn` 会在边界以 `turn_change` 结束活跃旧句；真实麦克风采集/设备时钟/混响/远场噪声未验。
- **V03 边输入边送与终点/调度边界**：`open_utterance`/`open` 在句末前以 `end_sample=None` 表示未知终点，句末前 partial 的 `end_sample/end_ms=None`，只有 `end_audio` 后才有最终范围；`final_timeout_ms` 只从 `end_audio` 发出起算，说话中/排队中不计时；`AsrSession`/`VoiceInputPipeline` 的 `advance(ms)` 是单线程确定性时钟，无自动重试/重连/Provider 回退；`max_active_recognitions=2`、`max_pending_utterances=8` 为默认有界策略，队列满时显式 `overload` 失败而非背压；真实 ASR 服务端是否接受未知终点的 open 语义/并发限制/流式背压未建模。
- **V04 真实 `--live` 仅有一次独立实测（2026-12-16 macOS arm64，单次样本）**：已记录于第 9 节脱敏摘要；自动测试仍只以离线伪 WebSocket 与 mock 连接失败覆盖流程/脱敏/清理，不联网。单次样本不能视作稳定性能或重复性证明；未验证其他网络/代理环境、限流/错误码/鉴权失败/中断取消、真实服务压力、并发提交及主观听感/自然度（本次为网络接收指标与虚拟时钟，不是声卡输出；未自动播音、无听感结论）。V04 真实墙钟总时限默认 45s、连接调用受剩余时间截断，但底层 socket/TLS/发送调用仍受操作系统/网络阻塞边界影响；第一段音频只在 `session.updated` 后提交、第二段只在首个有效 PCM 后追加并由现有适配器串行 commit，因此不代表并发提交或最低延迟；离线质量阈值只针对合成数据基本验收，不是听感/自然度评估。报告为脱敏诊断，不含原始上游内容；失败/超时报告可能只含摘要与协议白名单观察，不能替代完整协议抓包（且本工具禁止导出原始包）。输出目录安全拒绝/独占锁防止并发覆盖与历史删除；锁文件若因异常终止残留需人工确认无运行后清理（工具不会删除非本次创建的锁或旧证据）。
- **V05 真实 `--live` 未打通（2026-12-16 北京实连握手 401）**：两份 V05 北京实连尝试均在连接期失败，零音频上传；独立 CLI 对北京同一端点的握手校验证实 HTTP 401 `InvalidApiKey`。真实鉴权成功后的 WSS/流式协议回显与缺失字段、`input_audio_buffer.committed`/`conversation.item.created` 出现与顺序、`text+stash` 真实预览节奏、`.completed`/`session.finished` 顺序、`session.finish` 实际触发时机、真实转写文本/CER、首 partial/末块到 final 延迟、限流/取消/断连/重连/稳定性及后台策略均未验证；自动测试仅以伪 WebSocket、假握手 socket、合成音频与 mock 环境/连接覆盖，不联网不接触真实凭据，不将离线/模拟结果当作真实服务结论。V05 live 上传仅允许固定两份已知 V04 合成样本 SHA256（字面量校验，无 `allowed_hashes` 等公开定制入口，测试不能以自定义白名单变成实发绕过），单次有界读取并在联网前拒绝未知文件；固定北京域名，不自动切换 workspace 域名/模型/服务/重试；`session.created` 默认字段及 `session.updated` 缺失可选字段按存在情况兼容，但已出现配置不匹配即失败；适配器同一时间只支持一个活动识别，与 `AsrSession` 组合使用 `max_active_recognitions=1`（探针为 1/0）；Manual 模式 `.text` 在 commit 前到达仅作为临时 partial，不提前 final，空白 `.completed` 不成功；禁止凭 partial/空白/错误/超时/不完整伪造成功；`reference_text` 仅本地对照不作为提示词；报告脱敏不含凭据/路径/ID/原始包/错误文本/partial 文本，且不受控/凭据/标识/过长转写只以受限合成中文词表回显，其余 `[redacted]` 并保留数值 CER；`_Recognition.transport_credential` 不参与 repr 且启动/队列终止清空；失败握手只保留结构化合法状态码与安全分类、默认隐藏原始异常，首因主错误不合成未达阶段级联故障，区分从未建连与建连后未清理；输出目录独占锁 `.asr_probe.lock` 防覆盖，异常终止残留锁需人工确认无运行后清理；离线内置合成样本与 live 白名单相互独立，不能把离线通过视为真实服务验收。
- **V06 原生离线渲染不等同真实声卡/双工**：V06 通过本地编译 Swift helper 调用 `AVAudioEngine.enableManualRenderingMode(.offline)` 实际离线渲染 PCM（无硬件 I/O、不联网、无第三方依赖）；已验证原生返回 PCM 与提交输入的波形误差（真实 helper 0 LSB；本地 Codex 独立复验两份 V04 WAV 亦为 0 LSB、76800/80640 帧、哈希未变）、非静音原生统计、`manualRenderingSampleTime` 前后位置连续且增量与累计源+填充帧一致（无硬件时钟）、累计渲染时钟含欠载/暂停静音而每播放代次源帧只计实际消费、任意碎片与非整 tick 末块、暂停/恢复/flush/打断换轮/迟到事件隔离、非阻塞写入/读取统一单调截止时间与有界关闭/失败回收、超限与失败清理，以及无声双向 V03 输入+能量 VAD+显式绑定打断+脚本 ASR。**未验证**：真实声卡/扬声器/麦克风播音、真实设备硬件时钟/缓冲/延迟/时钟漂移/热插拔/系统中断与路由变化、真实全双工设备、声学回声消除（AEC）、真实语音/ASR 推断、主观听感；`pause()` 仅为 sink 层模拟输出中断并渲染原生静音；原生 helper 二进制和缓存位于 gitignored `.build_v06/` 不提交，需本机 Swift 工具链运行 `build_native_audio.py`，未构建时 demo 明确 `native_unavailable` 失败且原生测试明确 skip（不能算原生通过）；仅在当前 macOS arm64 / Swift 6.3.3 / 本机 AVFoundation 实测，未覆盖其他系统版本、Intel、转译、长期并发压力、真实设备格式/采样率或低延迟实时回调；helper 每 10 ms tick 一次 JSON-lines IPC，单次 `advance` 受 `max_advance_ms` 默认 60s 限制（分块按需生成静音）；显式 WAV 只读支持 24k 单声道未压缩 PCM16LE、≤8 MiB，不包含真实 V04 探针流程或上传；默认 `DeterministicSilentSink` 与 V01–V05 路径保持不变。
- **V07 回声抑制原型不等同真实设备 AEC**：`DuplexEchoSuppressor` 是离线纯 Python 10 ms 帧因果线性回声估计/抑制 + 迟滞双讲冻结原型，只在确定性合成独立宽带/有色类语音、前置静音、有限噪声、非整样本延迟、不同增益、轻度多径、V06 离线原生渲染参考及两份 gitignored 开发回归 WAV 材料上验证；不验证真实声卡/麦克风/扬声器/硬件时钟、非线性/削波/强混响、>52 ms 回声路径、非 16 kHz/多声道、真实声学移动/变化房间、强背景音乐、双讲与参考同时从零起声或极低电平近端在跳变门限下的强保护、真实设备延迟与实时性能（不是低延迟实时实现）、真实 ASR/AEC 对照；`reference_pcm=None`/错位时明确旁路且无法消回声；`preserve_echo_path=True` 仅复用有界已实际渲染的过去参考与已学房间滤波（绝不读取未播队列/未来帧），默认换代清空回声状态；无声场景的脚本 ASR 只验证管线接线，其占位文本不作为识别准确率证据；`--input-wav` 只读 24k mono PCM16LE WAV 由调用方显式提供，两份本地开发回归材料仅为开发回归材料而非独立泛化证明，不假称用户确认/签认；`rendered_observer` 仅在显式提供时收集完整渲染块（默认 `None` 不收集，保持 V06 内存行为），回调只读不可重入；原生场景无硬件 I/O，helper 未构建时显式失败/跳过，不把未构建当作原生通过。
- **V08 口型能量近似与时间轴边界**：`LipSyncProcessor` 是离线/调用方驱动 10 ms 窗 RMS + 门限/归一化 + 快起慢落的能量开合原型，不是音素/viseme/语义/情绪/重音识别，不代表真实人声自然口型；合成正弦/噪声/确定性流指标不代表真实人声泛化，未做真实语料/角色/设备参数调优；未启动真实声卡/麦克风/扬声器/浏览器/角色渲染器，未改真实 R/H 文件，Node 只读协调器核对仅证实夹具字段与取消清零契约，不是真实角色联调；时间轴 2 ms 网格/放置误差界约 3.041667 ms，30/60 fps 夹具另有 33.333/16.667 ms 渲染取样间隔（`error_bounds` 已分开），非声卡采样级实时时钟，未验证多线程/实时抖动/长时漂移；暂停/短静音按 35 ms 释放平滑而非立即零，超过 8192×2 ms 截断最旧点并在 `window` 标注，丢弃区查询返回 0、完整夹具明确拒绝（`timeline_truncated`/`fixture_too_long`），未做独立离线完整导出；非有限/超限时钟拒绝，引擎回调时钟有限校验；边界门控依赖调用方显式启用/Voice/口型能力/播放绑定，重启/角色切换/能力或启用变化后清空旧数据且须重新绑定，引擎自动传 `binding_generation` token；直接 API 不传 token 且伪造完全相同 `playback_id/turn_id/开始时间` 的不可信旧 cue 需上层作用域隔离；真实 R/H 渲染器仍逐点 `nextFrame`，V08 未接入真实渲染；两份 V04 WAV 仅作本地只读开发回归材料，不构成独立泛化证明、用户确认/签认或内容合规证据；原生核对需本地构建 V06 helper，缺失时纯 Python 路径可用但明确 `verified=false`，不假称原生运行。
- **V09 统一运行时边界**：`VoiceSession` 是离线/调用方驱动的确定性组合层，复用 V01–V08 既有算法/边界，不是生产级多线程实时运行时或新的对话/角色框架；单线程使用，所有超时/音频消费仅在显式 `advance(ms)` 时推进（无后台计时器），单次 `advance` 上限 60000 ms，真实声卡时钟/抖动/并发/低延迟未验；仅以合成 16 kHz PCM、脚本 ASR、模拟 TTS 在纯 Python `DeterministicSilentSink` 与 V06 原生 offline manual rendering 无声路径验证，无硬件/麦克风/扬声器/浏览器/真实角色/真实语音自然度；V09 不生成/改写文本、不自动把转写送去 TTS、不做角色/行为/对话策略/内容决策；真实 TTS 固定北京 `qwen3-tts-flash-realtime`/`Momo`、真实 ASR 固定 `qwen3-asr-flash-realtime`（在线认证/握手未验证，V05 北京实连 401 阻断），**V09 没有 call-time credential 透传或在线认证通路，仅注入真实适配器不等于可在线调用，未新增在线功能**；离线自动回归不联网、不读凭据、不依赖真实服务；`event.to_dict()` 非自动脱敏载荷（含转写文本、ID、reason/error_code 等），对外使用须自行筛选/脱敏；默认 Voice/口型/回声/打断均显式关闭，需 opt-in；外部注入已启用处理器受会话门控约束/拒绝不一致；句柄仅接受 V09 当前持有的同一对象（不按值比较），跨实例相同 ID 不互认；可选 V07 回声仅接收调用方提供的 16 kHz 10 ms 对齐帧/参考（参考队列默认 256 帧上限，原子预检，换代/终止/取消/禁用清空参考及残帧，不自动从 24 kHz 渲染输出重采样或读取未播队列），重复 `set_echo_enabled` 幂等；实际回声开关保留麦克风输入半帧并按完整 10 ms 帧边界生效（不静默丢字节/不错位），不是真实设备 AEC；`finish_input` 后拒绝继续参考入队；口型仍是 V08 能量近似而非音素/viseme；barge-in 默认关闭且只按显式 `input_generation ↔ playback_id` 绑定触发一次，`cancel_input` 会解除旧绑定，打断后恢复须由上游显式开新播放轮并重新绑定；Voice/口型能力/角色切换清空旧口型数据并要求新播放绑定，重新启用后的当前旧播放不自动重绑；V09 持有的事件/参考队列/输入块/播放缓冲/增量文本/原始 lipsync/回执/ASR 历史均有可配置上限与截断观察（V01–V08 独立默认 API 仍保持原无界行为，V09 显式传限并保留终态与总计计数），但底层 transport/外部模拟器自有保留（如测试模拟器脚本音频/回调）仍受其自身生命周期约束；`revoke` 取消活动工作并保留可检查事件/回执，调用方需显式 `close` 才释放传输/sink/回声/口型资源，关闭后能力报告 false 且 `close_errors` 可见；关闭/撤销后迟到事件被隔离；事件回调仅观察，回调内修改 VoiceSession 会被拒绝并计数；真实服务联调、真实全双工、实时性能和跨平台均未验证。
- **V10 同步双向边界**：`DuplexVoiceSession` 是 V09 上的离线/调用方驱动确定性严格 10 ms 同步扩展，不是新引擎或生产实时双工系统；只为 24 kHz 输出/16 kHz 输入/10 ms tick，`step(mic_pcm)` 必须恰好 320 字节且构造 `max_input_chunk_bytes>=320`，单线程调用，无后台计时器/真实设备时钟/抖动/并发/低延迟保证；参考仅来自每步自有 sink 实际渲染 observer（纯 Python 全 tick 渲染含填充，或 V06 `AVAudioEngine` offline manual rendering，不含硬件 I/O/真实声学回声），内部 24k→16k 重采样每次 240→160 帧精确但按独立 tick 无跨 tick 滤波状态；不使用未播/未来队列、不接收手动参考、不允许原 `advance`/`feed_input_pcm`/`push_reference_pcm` 双重驱动；仅合成确定性宽带远端/独立近端/合成因果回声通道验证，不代表真实房间/麦克风/强混响/非线性/设备时钟或真实 ASR/TTS 联调；无抑制对照与抑制纯回声回放使用同一预合成麦克风输入，基线首次误打断后的后续夹具输入不是真实声学反馈，核心比较限于首次打断；V07 仍是 16 kHz 10 ms 线性回声抑制/双讲冻结原型，V08 仍是能量口型近似；暂停/欠载/非整尾块补零只按实际渲染结果与既有 V02/V08 语义处理，口型/回执不按收包或未播队列推进；任何致命失败（渲染/缺失非法或不连续样本时间/参考重采样/时钟不一致/回声异常/显式 echo 不可用/管线异常）必须真正 fail-closed：取消活动播放/回执、ASR 取消了结且不推进 ASR 触发正常转写、lip reset 归零、关闭回声/口型/管线/sink/helper，保留稳定 `failure_code`/`failure_reason` 与可读诊断、拒绝新工作、`close()` 幂等；可修复帧长/参数错误不终止会话；`finish_input()` 关闭输入 `step`，必须用显式 `drain(ms)` 只渲染/排空（无新输入/无新参考与 echo 累计、驱动剩余播放和后续纯输出提交及 ASR poll/final 超时、保持统一时钟，`drain` 内失败同样 fail-closed），保证无死等与假 final；诊断与演示摘要只含脱敏工程计数/固定合成占位（事件 `to_dict()` 仍非自动脱敏）；原生路径需本地构建 V06 helper，缺失/失败时 `--require-native` 明确退出 3 不假称通过；真实服务/凭据/设备/内容决策均不在 V10 范围。
- **V11 不定长缓冲与连续稳定性边界**：`BufferedVoiceSession` 是 V10 上的离线显式 opt-in 适配层，不是新引擎/生产实时重采样/设备时钟同步实现；V11 默认时钟偏差由调用方显式 `input_clock_ppm`（整数 ±10000 ppm 内）假设，不自动估计真实漂移；V12 另增显式 `adaptive_clock=True` 因果估计/动态控制（有限范围/线性插值/因果观测与无真实设备验证边界见第 17 节），默认关闭时仍保持 V11 纯固定 ppm 路径；使用整数缩放源位置 + 逐样本线性插值（非带限/抗混叠高质量重采样），无偏差时逐字节直通，有偏差时实际 PCM 被平滑拉伸/压缩但不等同高保真重采样；`startup_fill_samples`/有界队列/有限抖动/输出时钟余数/欠载零帧/终尾补零/超限原子拒绝策略均显式可核算，配置错误的未校正持续偏差最终会显式溢出或欠载而不会静默漂移；单线程、无后台线程/并发/实时调度/低延迟保证，`advance_output` 单次 `≤60000 ms`，`finish_input` 后 `drain` 沿用 V10 输出-only 语义；仅合成输入/脚本 ASR/模拟 TTS/合成回声/V06 离线无声渲染验证，无真实麦克风/扬声器/声卡/设备缓冲/硬件时钟/真实网络/凭据/自动播音，也不做内容/对话/角色策略。`stability_v11.py` 按真实单调墙钟持续执行实际 V11/V10 工作并记录资源/收支/清理/通过条件，但使用低于 VAD 阈值的循环合成非零输入、关闭 echo、有界无历史 TTS 传输与 ASR 替身以避免昂贵 DSP/无界历史；2 秒短测与自动回归不能替代完整 1800 秒墙钟独立稳定性结论，完整运行留待本线在干净最终提交上本地独立复验并保留 gitignored `.build_v06/v11-dsh/`（V12 为 `.build_v06/v12-dsh/`）脱敏证据（尚未在本轮执行）；本工作不把短测、模拟器或离线渲染当作真实设备/服务/长期压测已验。
- **V12 自适应估计与动态缓冲边界**：`AdaptiveClockController` 是基于 V11 因果观测的有界窗口最小二乘估计 + 低通/死区/比例 trim + 限速有效消费 ppm 的离线原型，不是生产 PLL/Kalman/抗混叠重采样或设备时钟同步实现；默认窗口 400 次新到样本观测（仅在每 10 ms tick 都有新样本时约 4 s，到货稀疏时延长）锁定时延、换向约 3–4 s 收敛、越界钳制/停流冻结/欠载拒绝清历史重建等假设与限制见第 17 节；真实偏差越界仅显式钳制与 `out_of_range` 报告，最终溢出/欠载不静默；短窗口/短运行不承诺 30 ppm 稳态，2 秒短墙钟明确不锁定、不宣称长时收敛或已校正（`correction_observed=null`），60 s 等效为加速确定性验收；长测实际校正校验要求真值非零可分辨（≥30 ppm）、稳态尾段映射样本≥64000，零真值允许零校正，冻结/反向/幅度不足失败，正负阶段逐阶段校验不抵消；1800 秒真实墙钟双阶段未知真值（+200→-200，仅驱动端真值）尚未在本工作自动/短测中运行，留待本线在干净最终提交上本地独立复验并留存脱敏证据（不声称已完成）；V12 不改变 V01–V11 默认、无真实设备/网络/凭据/自动播音/内容决策。
- **V13 设备生命周期与恢复边界**：`DeviceVoiceSession` 是离线/调用方驱动的设备生命周期封装，不监听真实 macOS/系统音频中断、路由变化、硬件拔出、断网或设备时钟；所有 `switch_route`/`reconnect`/`format_change`/`system_interrupt_*`/`device_lost`/`stream_disconnected`/`clock_regression`/`clock_jump`/`recover` 均为显式调用契约，**未验证真实设备/声卡/麦克风/扬声器/蓝牙/睡眠唤醒/网络/系统权限**；仅支持 16 kHz mono PCM16LE 输入与 24 kHz mono PCM16LE 输出，其他格式显式 `format_unsupported` 并停用旧代次（需上游转换后显式 `recover` 并提交新内容），不做格式转换/降级；`format_change` 仅在 running 允许正常变更；stopped/error 必须显式 `start`/`recover`/`reconnect`，interrupted 保持中断约束；`close` 后 `voice_enabled` 属性与诊断均报告不可用。每个代次重建全新 V12 `BufferedVoiceSession` 与全新调用方传输/helper，切换/中断/掉线/格式拒绝/时钟失败/撤权/关闭不自动续播/重发旧文本/旧音频/旧回执，必须由 A 上游重新显式提交；token/handle 为**仅限本进程使用的对象身份能力**，需使用 transition/start_text_turn 返回的当前原对象（同值 dataclass 重建/`dataclasses.replace`/预测新 generation/反序列化/`to_dict()` 均不能重建有效身份；旧 token/handle 的重复/延迟控制被拒绝或延迟控制返回 False，`duplicate` 幂等调用需当前 token；`revoke`/`close` 终态不可复活）；事件信封 `(device_id,event_seq,observed_ms,lifecycle_generation)` 单调仅存在于设备实例内且为可选；`set_voice_enabled` 状态跨代次持久化，但 `session_options` 中有状态对象（如 `lip_processor`）不支持跨代次复用（首次使用后重建显式失败，需由上游改为不传或每代新建）；中断期间记录损失但保持中断约束，`system_interrupt_end` 后须显式 `recover`；延迟打断/取消带 stale handle 返回 False 不影响新轮，跨代旧 token 仍拒绝；清理失败（含底层 `transport_stop_errors`/`close_errors`/native helper）显式报告且可使操作抛 `cleanup_failed`，不会自动重试清理；回调只读，单线程非实时；`diagnostics`/历史/回执有界且脱敏，不是审计日志；`stability_v13.py` 是纯 Python、关闭 echo、合成驱动、无历史替身的墙钟短期/长测 CLI，通过条件严格要求每个启动轮次有唯一终态、无 failed/意外 error、实际完成/消费、每次生命周期转移都有已消费活动播放、仅正常打断/最终取消可丢弃；短测与 65 秒默认 12 秒周期分支不声称 1800 秒长期稳态或真实设备结论，完整 1800 秒留待本线在干净最终提交上本地独立复验并留存 `.build_v06/v13-dsh/` 脱敏证据（尚未在本轮执行）；原生双路径 demo 仅验证 8 个离线代次 helper 正常退出/清理/0 LSB/sampleTime 连续，不包含真实硬件、长时间并发或故障注入；无真实网络/凭据/自动播音/内容/角色/对话策略。
- **V14 原生设备事件桥接边界**：`NativeDeviceEventBridge` 默认关闭（`DEFAULT_DEVICE_EVENT_BRIDGE_ENABLED=false`），默认 `native_mode="offline_synthetic"`；仅显式 `native_mode="live_macos"` 才启动真实 live receiver，且本阶段**未执行**真实 live：不注册真实 OS 监听、不枚举设备、不实例化 live AVAudioEngine、不打开麦克风/扬声器/录音/播音、不触碰权限/真实桌面/私有数据/凭据/网络；live 路径只完成 Swift 编译和协议桩握手/空闲等待/失败不虚报测试（协议桩不发事件、不注册监听），不能当作真实硬件验收。离线 `--offline-synthetic-events` 使用 Swift 后台 stdin reader → 有界 `NativeNotificationStream` → worker 异步无 edge normalized 输出，覆盖与 live 共享的接收/握手/清理路径；离线握手/Python origin 严格拒绝 live_macos，live 模式禁用合成注入并只接受 live_macos origin。`AVAudioEngineConfigurationChange` 只观察本 helper 进程创建且未连接/未启动的特定 engine，不观察系统/其他进程引擎；`NSWorkspace.shared.notificationCenter` 休眠/唤醒仅当前用户 workspace 的 sleep/wake，不代表 iOS `AVAudioSession` 中断或全部音频系统中断；这些通知的真实到达/时序/系统版本/Intel/转译/权限未验证。硬件采样率/声道不再映射为 V13 16k/24k 逻辑格式字段；无显式逻辑格式的 live 硬件配置变化保守归一化为 `configuration_changed` 并在 running 触发空会话重建，不能证明硬件格式兼容；显式逻辑格式夹具仍按 V13 格式门控处理。`monotonicMillis` 开机毫秒与 raw sequence/observedMs 使用安全整数域（`9_007_199_254_740_991`），不再受 1e9 ms 限制；顺序/乱序去重仅基于 raw sequence/observedMs，异步无 edge 协议不做逐请求关联，迟到旧代次/旧管道隔离依赖显式恢复/外部换代/重订阅重启 helper 订阅与丢弃旧队列/管道/快照，不承诺多线程并发调用（单线程驱动）。队列满、Swift stream 溢出 `reliability_lost`、运行中 helper 异常退出/超时/协议/写失败会 fail-closed 将当前归属 running V13 置为中断保持（唯一回执/口型零），已 interrupted 保持原 hold，外部换代/撤权/关闭/恢复态不误伤；需显式 `recover()` 才恢复并重置原生订阅（可重试的注入前 `raw_inflight_overflow` 背压不 fail-close）；桥接从不提交音频/文本/重放旧内容或改门控。helper 无 token 通道，V13 token/handle 仅本进程原对象，不可跨进程/序列化/重建；离线 helper 假定 stdin 受桥接/受控写入有界，不宣称对任意恶意超长 stdin 的独立安全边界；握手/管道读取保留粘包 remainder、支持分片与行长上限、先处理缓冲完整行，已退出子进程握手报告优先，协议字段非字符串统一 fail-closed（不泄露 TypeError）；普通 V13 中断 hold 不归桥接 safety_held 所有，recover 拒绝解除且不绕过叠加损失，resubscribe 可重建监听接收对应 system_resume；恢复/重订阅 helper 重启失败会安全停用已归属 running 代次并可显式重试，safety_held 时拒绝 resubscribe 不留下孤儿 helper；live 设备默认变化刷新 coalesce 与刷新失败 reliability_lost 只完成 Swift 编译/静态源码契约与离线可靠性事件路径验证，未执行真实 live 刷新/硬件/权限；异常/超时清理只验证受控进程杀死/回收/管道关闭/cleanup_ok 与重新订阅恢复，不验证真实 OS 信号/资源极限/长时间并发/常驻观察；完整全量/长时观察由本地最终验收执行，不在 V14 本轮声称真实硬件或常驻稳定性通过。
- **V15 单所有者运行循环边界**：`DeviceVoiceRuntime` 是 V13/V14 之上的离线显式 opt-in 有界单 worker 封装，不是新音频引擎/实时操作系统调度器/跨进程服务；仅支持受控离线 `offline_synthetic` Swift helper（构造明确拒绝 `native_mode="live_macos"`，无真实 live/设备/硬件/权限/联网/凭据），真实 CoreAudio/AVAudioEngine/NSWorkspace 通知到达/时序/系统版本仍未验证；宿主必须经 runtime 提交 V13 操作并遵守单一所有者约束，不得在 worker 运行期间直接调用注入的 device/bridge，V13 回调内阻塞式 runtime 调用与未完成 `RuntimeTask.result()` 按 `runtime_reentrant` 拒绝而非重入执行；进程内所有权由对象弱引用标记维护，仅覆盖本进程 runtime 生命周期，不提供跨进程锁/持久化租约；停止/撤权后在最终 close 前仍保有所有权，需 close 释放；未认领/失败实例 close 不触碰 device/bridge；构造显式 bridge 必须与 device 同一对象。启动超时/启动中 close/stop/revoke 采用协作取消：worker 在外部 `device.start()`/`bridge.start()` 返回后的安全点检查取消，不能强杀在外部 Python 调用中永久阻塞的线程；该场景 `close(timeout_ms=...)` 可以 `runtime_timeout` 返回且请求保持，外部调用返回后仍会清理且不进入 running，需随后重试/确认 close；超时取消时既有活跃 adopted device 被保留不关闭（本 runtime 启动的非活跃资源会清理，桥/设备自身清理失败记 cleanup_ok=false）；worker BaseException 以 `runtime_worker_crashed` 结束在途任务并尽力关闭资源，避免崩溃悬挂但具体底层状态可能需宿主检查；worker 不自动推进音频时钟或续播，宿主需显式提交 `advance_output` 与文本/音频/播放控制（稳定性 CLI 的宿主循环按真实单调墙钟提交，非 runtime 内部时钟）；优先级/顺序仅在 worker 任务边界可观察，正在执行任务原子完成，事件先于后续排队旧音频但不会抢占已开始任务；普通+事件共享有界容量；辅助控制有 `max_control_pending` 硬上限/诊断合并/在途去重与公平让出，紧急 close/revoke/stop 独立优先通道且重复操作合并为每操作至多一个排队项（不声称抵抗无限多生产者同时调用的任意内核级调度公平）；恢复/重订阅仅成功时清理当时挂起普通/事件任务，成功期间并发提交的旧订阅/旧代次任务保守拒绝 `stale_generation`，失败/无效控制不清空且不阻塞后续任务；等待超时不会中断已派发操作，只保证未派发取消/超时/过期任务不迟到生效；V15 不存储原始内容于诊断，提交时冻结/拒绝可变 PCM/raw 载荷并把快照暂存到执行/取消/清理后清空，已派发任务（或控制等待超时后仍排队的控制任务）载荷需保留到执行完成，调用方应控制 payload 大小且 V14/桥自身队列/行有界；无活动 handle 的延迟打断/取消绑定无目标不误伤后续新播放，已有句柄则精确绑定提交时当前播放；V14 可靠性丧失仍要求显式 `recover()`/`resubscribe_native()`，普通 V13 中断保持不能被 recover 绕过；`resubscribe_native` 仍受 V14 safety_held 拒绝约束；停止/撤权/关闭时若有正在执行的阻塞回调或底层清理异常，返回错误/cleanup_ok=false 并尽力回收，不保证强制终止任意用户回调；诊断/任务历史/结果有界脱敏不替代审计；stability_v15 使用合成非零输入、关闭 echo、有界无历史替身与周期性离线原生通知，时长进度密度/最大推进间隔/周期与通知下限用于短测与长测防止无进展假通过，但仍不声称 1800 秒长期稳定性或真实设备结论，完整 1800 秒留待独立本地复验；无真实网络/凭据/自动播音/内容/角色/对话策略。
- **V17 离线 PCM 输出流边界**：`auto_pcm_output` 默认关闭且仅 V16 自动驱动 opt-in；输出仅来自 V10 同一条实际渲染链（纯 Python 无声 sink 或本机编译 V06 `AVAudioEngine` offline manual rendering）的 24 kHz 单声道 PCM16LE 10 ms 实际渲染参考（源+补静音），不是真实声卡/麦克风/扬声器/硬件时钟/真实回放，不标记为硬件已播；`auto_pcm_output` 不使用二次模拟/重采样/插值补齐缺失帧，observer 异常/元数据非法只计数（`pcm_observer_errors`）并保持空缺，不伪造静音；V10 默认无 observer 路径直接早退（不构造元数据字典、不额外读取口型），step/drain 共用实际渲染辅助；V13 以独占 claim 安装，已有 host/其他 observer 时显式 `runtime_pcm_observer_owned` 失败且不覆盖，未成功 claim 不 detach 他人 observer，仅按原 claim 释放；`RuntimePcmConsumer` 以 `acquire` 原对象身份判权，伪造/复制/跨实例/旧句柄 poll 被拒且 release 无效；PCM 队列硬上限 `max_pcm_pending` 帧（480 B/帧）按最旧丢弃并显式断点，交付时按 `max_pcm_latency_ms`（默认容量×10 ms）丢弃过期帧，不阻塞 worker 自动调度；延迟上限是队列/交付边界，不保证宿主读取时刻或进程调度停顿下的端到端延迟，`monotonic_fn` 注入时钟仍只用于自动调度/测试，`poll` 等待用真实 `time.monotonic`；`poll` 时钟读取异常/非法时 fail-closed 丢弃当次队列并返回 `[]`，绝不用旧时刻交付过期帧；慢/无人消费的 overflow/expired/stale 丢弃与断点可观察但会丢失相应离线渲染帧（非保证无损音频流）；实际渲染 `frames_rendered` 与已交付 `frames_consumed` 区分计数，绝不把丢弃帧/未交付捕获帧说成已消费；直接 `start_text_turn` 替换活动旧轮与非 tick 任务导致的 `failed/cancelled/interrupted` 清旧队列（替换旧回执立即唯一进入 V16 关键流，旧句柄控制不影响新轮），in-tick 打断/failed/cancelled 清队列并丢弃本 tick 整批捕获帧（长 tick 全部丢弃，计 capture/总丢弃/断点守恒），自然完成 `completed` 保留尾帧；V16 关键终态仍只由 V16 输出流保留/去重/硬上限，PCM 帧仅引用序号不携带规范回执；自动故障 `suspended` 保留消费者（resume 后同消费者继续，新帧带断点），stop/revoke/close/failed 永久终端清队列并释放消费者，close 对从未 start 的消费者也释放；PCM 不写诊断/报告/日志/磁盘，调用方取得 `frame.pcm`/`to_dict(include_pcm=True)` 后自行负责内存/输出与合规；V13 observer setter/claim 与 V10/V11 `rendered_pcm_observer` 为只读观察回调，不应在回调内重入会话；仅离线验证（`render_backend=python` 与 V06 离线 helper），未验证真实 live/硬件/权限/网络/自动播音/内容策略；短墙钟与自动回归不声称已完成 1800 秒，`stability_v17.py` 完整 1800 秒留待独立本地 1:1 真墙钟运行并保留本机证据。
- **V03 资源与打断边界**：管理器不写日志/磁盘、不读凭据；结果列表与测试模拟器的合成音频/事件仅内存保留（模拟器保留到 `close()`），生产需按回调消费并截断历史；`BargeInController` 默认关闭，必须由外部显式启用并精确绑定唯一 `input_generation` 与 V02 `playback_id`、把对应输入事件只投递给该绑定；不做回声消除、半双工或声卡延迟建模，未验证真实设备上的打断观感。
