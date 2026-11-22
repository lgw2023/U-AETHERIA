# 音频系统规格

**状态：VOI-001 / P1 Proposed；ASR/TTS Provider、录音保留和端侧处理策略待后续验证。** 音频及其口型协作不是 P0 文字/Avatar 成功的前提，优先级以 [Feature Catalog](../product/feature-catalog.md) 为准。

## 1. 子系统

- Capture：麦克风权限、设备选择、录音开始/停止。
- ASR：语音识别及转写回执。
- Dialogue：将用户确认的转写作为输入，保留来源标记。
- TTS：文本转语音、分段和取消。
- Playback：设备输出、音量、焦点和中断。
- Lip Sync：音素/viseme 时间线映射到 Avatar。
- Voice Profile：声音资源、授权、版本和适用角色。

## 2. 权限与数据

麦克风采集、向 Provider 发送音频、保存原始录音、保存转写、语音合成和播放应分别说明用途。原始录音默认不归档。Provider Registry 记录服务商、端点、地区（如可知）、数据类别、保留说明和授权状态。凭据进入 OS credential store，不进入角色导出或日志。

## 3. 交互状态

Capture：Idle → RequestingPermission → Recording → Processing → Completed/Failed/Cancelled。
Playback：Idle → Preparing → Playing → Paused/Interrupted/Completed/Failed。

用户打断必须立即停止当前播放并使旧 playback generation 失效。迟到的 TTS chunk 或 lip-sync cue 不得恢复旧音频。ASR 取消不等于对话回合取消；两者使用独立 operation ID。

## 4. 音频与对话一致性

每段音频关联 message_id、turn_id、sequence、playback_id 和 delivery receipt。音频播放失败不撤销已提交文字。播放完成不代表用户听取或理解。重复播放不创建新消息、不重复结算关系事件。

归档通过稳定消息引用关联获准保存的原始语音，区分完整、部分和无音频。可用录音支持单条重播，历史连播按稳定时间与消息顺序跨日期加载，以当前角色及有效过滤范围为边界。暂停、停止、换角色、离开回放以及实时语音接管都应释放旧播放。删除源消息时按 [删除传播矩阵](../database/deletion-and-propagation-matrix.md#消息单删与批量删除提案) 停止回放并清理关联引用。

实时播报和历史重播共享语速偏好与设备输出仲裁。倍速保持自然音高，每次播放只有一个可听输出。按语义边界拆分的长回复应顺序衔接并包含尾音。Spike 对照原速流播与倍速缓冲方案，分别记录首声延迟、尾音完整度、口型时钟和停止时间。

## 5. Provider 失败与降级

Provider 不可用、超时或权限撤回时，提供文字路径；不得未经用户配置自动切换到新的数据接收方。未知请求状态通过原 operation ID 对账，不盲目重复上传音频。

TTS 回复在收到任何音频前出现可恢复断开时，可用同一逻辑回复在原 Provider 内尝试一次，条件是当前 generation 仍有效且已确认前次可安全重试。收到任一段音频后保留真实部分状态，避免重播整段。用户打断或撤权优先取消恢复。始终未收到音频的归档标记为无音频。

系统音频感知保留为独立候选。获准的单次分析遇可恢复超时时，重试使用当前回合的同一临时录音，沿用原接收方、权限版本和截止时间。取消、撤权或过期时释放素材，后续采集需新的有效请求。

## 6. 验收

覆盖权限拒绝/撤回、设备拔出、蓝牙切换、睡眠唤醒、长音频、网络断开、ASR 纠错、TTS 分段乱序、播放打断、迟到 chunk、口型不同步和原始录音删除。

追加原音定位、跨日连播、倍速单路输出、首段前断开、收到部分音频后断开和打断期间重试，使用 [E2E-T28](../quality/end-to-end-acceptance-matrix.md#neko-定制衍生用例) 的候选语音场景。
