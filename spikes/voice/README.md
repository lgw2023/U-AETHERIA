# U-AETHERIA V01 流式语音播放引擎 Spike

**状态：实验性离线原型，不是生产代码。** 所有文件仅位于 `spikes/voice/`，Python 3 标准库，无第三方依赖、无构建步骤。

本切片交付一个可离线验收的流式播放状态机：消费上游给定的文本分段与显式控制，提供可替换的传输/输出边界、模拟流式传输、合成 PCM、确定性无声时钟播放端、播放回执与口型时间轴，并附带一个默认关闭的真实 WebSocket 适配器（栖光固定配置）。

## 1. 边界与非目标

### 属于 V01

- 接收上游已经决定好的轮次、分段顺序、文本和段 ID。
- 按段严格顺序播放；首块到达即可消费，不等待整段合成结束。
- 显式打断、主动取消、新轮次替换、关闭释放。
- 传输事件按内部 `playback_id` 隔离；迟到块/结束/错误回调丢弃，包括业务 `turn_id`/`segment_id` 被复用的情况。
- 在线性确定性时钟上真实按 PCM 块消费；每块可观察消耗字节、帧数、位置。
- 输出段/轮次播放回执，区分“传输已收齐”与“输出已播完”，终态唯一。
- 由实际消费的 PCM 能量近似口型开合，输出时间轴与停止归零。
- 模拟流式传输、合成 PCM、离线演示与回归测试。
- 可选显式启用的 DashScope 真实 WebSocket 适配器（默认关闭，伪 WebSocket 离线测试）。

### 不属于 V01（归 A 或后续线）

- E/M/P/B、对话策略、角色判断、文本分段/改写/润色、情绪或人设决策；V01 不改写上游文本，不生成分段。
- 录音、ASR、麦克风权限、真实音频设备播放、自动播音、音量/焦点/设备切换。
- 模型、音色、服务商的选择或切换逻辑；不自动重试、不自动降级、不切换 Provider。
- 持久化、归档、历史回放、消息账本、关系事件结算。
- 真实联网验收与生产级网络健壮性（重连、超时、代理、限流等）。

### 栖光固定配置（不静默变更）

| 项 | 固定值 |
| --- | --- |
| 服务/地域 | 阿里云 DashScope（北京 `cn-beijing`） |
| 模型 | `qwen3-tts-flash-realtime` |
| 音色 | `Momo`（官方音色名称“茉兔”） |
| 实时 WebSocket | `wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=qwen3-tts-flash-realtime` |
| 兼容接口基址 | `https://dashscope.aliyuncs.com/compatible-mode/v1` **仅兼容接口基址，不用于实时语音** |

适配器把上述模型/音色/端点写成常量，不提供静默覆盖或回退；服务端回报的 `model`/`voice`/`mode`/`response_format`/`sample_rate` 与预期不符时直接失败并输出错误回执。默认 `enabled=False`，不会触发任何连接。

## 2. 文件

| 文件 | 作用 |
| --- | --- |
| `voice_engine.py` | 核心状态机、回执/口型数据结构、`DeterministicSilentSink`、传输与输出抽象、PCM 能量计算 |
| `synthetic.py` | 合成 PCM16LE 单声道音频（正弦、静音、按文本确定性的类语音包络） |
| `simulated_transport.py` | 离线模拟流式传输（计划事件、手动投递、迟到回调注入） |
| `dashscope_realtime.py` | 默认关闭的 DashScope `qwen3-tts-flash-realtime`/`Momo` 适配器 |
| `ws_client.py` | 标准库最小 RFC 6455 WebSocket 客户端（真实适配器默认连接器） |
| `demo.py` | 离线可运行演示 |
| `test_voice_engine.py` | 引擎正常/竞态/错误边界回归 |
| `test_dashscope_realtime.py` | 伪 WebSocket 协议、PCM、结束、错误、取消、凭据隔离回归 |
| `test_ws_client.py` | 帧编解码与假 socket `recv_text`/发送失败/分片/ping/close/TLS pending 离线测试（不建立真实 socket） |
| `test_readme_example.py` | 提取并离线执行 README 核心样例 |

## 3. 快速运行

在仓库根目录执行：

```bash
# 离线演示（无网络、无播音、无凭据）
python3 spikes/voice/demo.py

# 全部离线自动化回归
python3 -m unittest discover -s spikes/voice -p 'test_*.py' -v

# 只跑引擎 / 真实适配器 / 帧编解码
python3 -m unittest discover -s spikes/voice -p 'test_voice_engine.py' -v
python3 -m unittest discover -s spikes/voice -p 'test_dashscope_realtime.py' -v
python3 -m unittest discover -s spikes/voice -p 'test_ws_client.py' -v
```

也可在 `spikes/voice` 目录内运行 `python3 demo.py` / `python3 -m unittest discover -p 'test_*.py' -v`。测试全程不访问真实服务、不打开音频设备；适配器/引擎不读取 `DASHSCOPE_API_KEY` 环境变量（仅测试中临时注入一个伪值以证明其不会被采用）。`.gitignore` 忽略 `__pycache__/` 与 `*.pyc`。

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

- `on_segment_receipt` / `on_turn_receipt` / `on_lipsync` 是**同步观察回调**：回调内可读取回执、时间轴、属性和 `diagnostics()`，但不得调用会改变播放状态或资源的 `start_turn` / `advance` / `interrupt` / `cancel` / `close`；这些重入调用一律立即抛 `EngineReentrancyError`，不会排队、不会覆盖外层调用，也不会生成半启动轮次或孤儿 transport 资源。后续控制请在触发引擎调用的外层 API 返回后再调度。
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

Transport 必须回传 `start` 收到的 `playback_id`。引擎接受未来段提前到达的 `audio`/`end`，在引擎内按段缓存并在前序段播完后才送入输出端；单段缓存超过 `max_buffered_bytes_per_segment` 时以 `buffer_limit_exceeded` 失败。

### 音频输出边界

`AudioOutput` 定义 `format`、`now_ms`、`enqueue(playback_id, seq, pcm)`、`advance(ms) -> [ConsumedAudio]`、`flush() -> discarded_bytes`、`pending_bytes(...)`、`close()`。

`DeterministicSilentSink` 是无声可控时钟实现：不打开设备，`enqueue` 保留入队分块粒度；`advance(ms)` 推进虚拟时钟，并按该 tick 的完整 PCM 帧预算合并消费队首同段的连续多块（包括跨块拆分半帧字节边界的情况），返回一个 `ConsumedAudio`（含被消费的 `pcm`、`frames`、起止时钟）。因此同一段相同 PCM 无论一次入队还是拆成十个 1ms 块入队，消费字节/帧、播放用时、位置、口型能量与回执完全一致；`flush()` 立即丢弃排队音频并返回丢弃字节数。格式固定为 PCM16LE 单声道（默认 24000 Hz，支持 8000/16000/24000/48000 用于真实适配器），`block_ms` 必须对应整数帧。

## 5. 回执与口型时间轴

### 回执

- `SegmentReceipt`（`engine.segment_receipts` / `on_segment_receipt`）：
  - 标识：`playback_id`, `turn_id`, `seq`, `segment_id`。
  - 状态：`buffered` → `playing` → `received`（非终态，传输已收齐但输出未播完）；终态为 `completed` / `interrupted` / `cancelled` / `failed`。
  - 接收量：`received_bytes`, `received_frames`, `received_complete`, `received_ms`。
  - 播放量/位置：`consumed_bytes`, `consumed_frames`, `position_ms`（段内实际消费位置，ms），`playback_complete`（仅终态 `completed` 为真）。
  - `terminal`, `reason`。
  - 每段至多一条 `terminal=True` 回执；未开始/未收完的段在打断/取消/失败时也会补发对应终态回执（携带实际已收/已播量）。
- `TurnReceipt`（`engine.turn_receipts` / `on_turn_receipt`）：仅在终态输出一次，包含 `playback_id`, `turn_id`, `state`, `terminal=True`, 各段终态 `segment_states`, 总 `received_bytes`/`consumed_bytes`/`consumed_frames`, `position_ms`（已消费音频总时长位置）, `reason`, 失败时 `error_code`/`error_message`。
- **接收 ≠ 播放完成**：`end` 到达后段回执先进入 `state="received"`、`received_complete=True`、`terminal=False`、`playback_complete=False`；即使输出此前已消费完，也会先发 `received` 再发 `completed`。只有输出真实消费完该段全部字节且已收到 `end` 才产生 `completed` 终态。
- 失败原因示例：`empty_segment`（无音频即 end）、`odd_pcm_byte_count`（PCM16 半帧）、`chunk_after_end`、`duplicate_end`、`invalid seq`/`protocol_error`、`buffer_limit_exceeded`、`transport_error`（附服务端错误码）、`transport_start_failed`、`transport_poll_failed`、`audio_output_error`。

### 口型时间轴

`engine.lipsync_timeline` / `on_lipsync` 输出 `LipSyncCue`，由**实际消费的 PCM 块**驱动，而非接收进度：

- `start_ms`/`end_ms`：确定性播放时钟的整数毫秒；`audio`/`underrun` 覆盖 `[start_ms, end_ms)`，`reset` 是 `start_ms == end_ms` 的时刻点。
- `kind`：
  - `audio`：消费了一块 PCM（全零 PCM 的 `openness` 为 0），携带 `seq`；
  - `underrun`：轮次仍活动但该 tick 无可消费音频（网络/段间空隙），`openness=0`；
  - `reset`：终态停止/打断/取消/失败时的归零提示，`openness=0`、`rms=0`、`reason` 为停止原因。
- `rms`：该块 PCM16LE 样本的满量程归一化 RMS，范围 `[0, 1]`（1.0 对应 32768 LSB RMS）；`openness = clamp(rms * openness_gain, 0, 1)`，`openness_gain` 默认 `1.0`。
- `engine.current_mouth` 始终等于最近一条 cue 的 `openness`；轮次结束/空闲/关闭后为 `0.0`。
- 这是**能量近似**，不是音素/viseme 真值，也不代表文本语义；块长默认 10ms，静音/音量变化会直接体现为开合变化。

## 6. 真实 DashScope 适配器（默认关闭）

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

### 协议依据与消息流

官方文档（本次开发会话核对）：

- WebSocket 接入与交互流程：<https://help.aliyun.com/zh/model-studio/interactive-process-of-qwen-tts-realtime-synthesis>
- 客户端事件：<https://help.aliyun.com/zh/model-studio/qwen-tts-realtime-client-events>
- 服务端事件：<https://help.aliyun.com/zh/model-studio/qwen-tts-realtime-server-events>
- Qwen-TTS 音色列表（确认实时模型支持 `Momo`）：<https://help.aliyun.com/zh/model-studio/qwen-tts-voice-list>
- 实时语音合成用户指南（模型列表、取消任务说明）：<https://help.aliyun.com/zh/model-studio/realtime-tts-user-guide>

适配器实现的协议路径（全部由离线伪 WebSocket 测试覆盖）：

1. 以固定 URL 和 `Authorization: Bearer <call-time key>`（附 `User-Agent`）完成 WebSocket 握手；不发送 `compatible-mode` 请求。
2. 读取服务端 `session.created`：校验 `session.model == qwen3-tts-flash-realtime`（不拒绝默认 `voice=Cherry`，因为这是 `session.update` 之前的服务端默认值）。
3. 发送 `session.update`：`voice="Momo"`、`mode="commit"`、`response_format="pcm"`、`sample_rate=24000`（默认引擎格式，也接受 8000/16000/48000），`event_id` 在单连接内唯一。
4. 读取 `session.updated`：严格校验 `model`/`voice`/`mode`/`response_format`/`sample_rate` 均与固定配置和请求一致；不一致立即以 `model_mismatch`/`voice_mismatch`/`mode_mismatch`/`format_mismatch`/`sample_rate_mismatch` 失败，不静默切换、不发送文本。
5. 逐段发送 `input_text_buffer.append`（上游原文）+ `input_text_buffer.commit`，每个事件带唯一 `event_id`；在 Commit 模式下显式提交。
6. `response.created` 校验 `response.id` 非空并记录当前 `response_id`（以及可选的 `voice`）；`response.audio.delta`、`response.audio.done` 及 `response.content_part.*` / `response.output_item.*` 结构性事件必须携带非空且与当前 `response_id` 完全一致的 `response_id`，缺失/空/不匹配一律以 `protocol_error` 失败，不把不明归属音频计入当前段。`response.audio.delta` 必须在当前 response 已创建且尚未收到 `response.audio.done` 时处理，Base64 严格解码后交给引擎；`response.audio.done` 只接受一次并标记当前 response 音频结束，此后的 delta 立即失败。`response.done` 必须满足 `response.id` 非空且等于当前 `response_id`、`status="completed"` 且此前已收到该 response 的 `response.audio.done`，才向引擎发出该段 `end`。
7. 上一段 `response.done` 后才发送下一段 `append`/`commit`（单连接内逐段顺序发送，匹配上游分段顺序；引擎侧仍支持提前到达的段缓冲）。
8. 最后一段 `response.done` 后发送 `session.finish`，并处理 `session.finished`；回执终态完成后由引擎调用 `stop(playback_id, "completed")` 关闭连接。
9. 服务端 `error` 事件转为传输 `error` 事件：`error.code` 经安全字符白名单规范化（不符合 `[A-Za-z0-9_.:-]{1,64}` 时归一为 `server_error`），**上游 `error.message` 完全丢弃**，不进入回执、诊断、日志或异常文本；适配器本地协议错误也只带固定说明，不回显上游字段值。非法 JSON、缺字段、错误顺序、非法 Base64、未知事件类型、peer 提前断开等均转为失败。
10. 中断/取消/替换/失败通过 `stop()` 立即关闭 WebSocket（code 1000，reason 为对应原因），停止继续读取和发送后续段。Qwen3-TTS Realtime 客户端事件文档没有 `response.cancel` 事件；`finish-task` 的 `directive=cancel` 属于 Qwen-Audio-TTS/CosyVoice 路径，因此这里用关闭连接中止合成。由于每段 `append` 后立即 `commit`，不存在未提交文本缓冲，适配器不发送 `input_text_buffer.clear`。

`ws_client.py` 提供标准库最小 RFC 6455 客户端：TLS 校验、握手、掩码客户端帧、文本/分片/控制帧解析，不启用压缩扩展。`recv_text` 把同一批解码出的帧保存在待处理队列中，返回首条文本后继续保留后续文本/ping/close，不丢同一批的后续帧；分片文本可跨多次 `recv_text` 并在中间穿插 ping 控制帧；非阻塞 socket 读取会先检查 SSL `pending()` 已解密缓冲，并把部分 TLS 记录导致的 `SSLWantReadError`/`BlockingIOError` 视为暂时无数据，`timeout=0` 轮询不会阻塞、不会误关连接；发送失败会关闭底层 socket 并标记 closed。帧编解码与假 socket `recv_text`/发送失败/分片/ping/close/TLS pending 行为有离线单测；真实 WSS/TLS 连接未验证。

## 7. 离线回归覆盖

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
- 文档样例：从 README 提取核心离线代码块实际执行并校验完成、步数与清理。

## 8. 局限与未验证项

- **未真连网、未真实验收 DashScope**：所有协议/PCM 测试使用伪 WebSocket 与模拟事件；`StdlibWebSocket.connect` 的 DNS/TLS/HTTP Upgrade/真实网络收发未执行过，真实服务端的字段省略/顺序差异/限流/错误码表现未验证。`?model=...` 查询串按任务给定地址固定，尚未对真实端点抓包核对。
- **无真实播音**：`DeterministicSilentSink` 是虚拟时钟，不打开声卡、不产生声音；没有真实设备时钟、缓冲水位、蓝牙/拔出/睡眠恢复、降噪或自动播音路径。
- **真实适配器为逐段串行提交**：要等上一段 `response.done` 才发送下一段文本，因此跨段首声延迟高于一次性提交多段；未验证服务端是否支持并发提交及响应归属映射。
- **取消语义**：Qwen3-TTS Realtime 文档无 `response.cancel`，适配器以关闭 WebSocket 中止；服务端是否立即停止计费/生成未验证。
- **口型为能量近似**：块长对齐确定性 tick（默认 10ms），不是音素/viseme 对齐；真实 TTS 音频的能量阈值/开合观感未经实听调参。
- **无超时/重试/重连**：适配器 `recv_text(timeout=0)` 非阻塞轮询，V01 没有静默超时计时器、重试、Provider 回退或断线恢复；网络半开可能一直等待后续 `advance`。
- **单线程驱动**：引擎不是线程安全的；`advance`/控制/事件回调应由同一线程调用，回调内不应阻塞，且回调内禁止重入修改引擎状态（见回调重入规则）；真实实时节奏由调用方按 `block_ms` 驱动。
- **内存历史无上限**：`segment_receipts`/`turn_receipts`/`lipsync_timeline` 为演示/测试保留；生产需按回执回调消费并截断或归档。
- **模拟传输保留迟到回调**：`SimulatedTransport.stop` 后仍保留 emit 回调直到 `close()`，便于注入迟到事件；仅测试用途。
- **凭据与日志**：调用方负责安全获取并传入 API Key；适配器不记录日志、不存凭据；DashScope 上游 `error.message` 被完全丢弃，失败回执/诊断只保留归一化错误码（适配器本地协议错误使用固定说明文本，不回显上游字段值）。接入侧仍应避免将整个回执对象原样写入外部日志或上报。
