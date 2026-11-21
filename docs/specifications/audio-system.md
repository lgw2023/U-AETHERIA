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

## 5. Provider 失败与降级

Provider 不可用、超时或权限撤回时，提供文字路径；不得未经用户配置自动切换到新的数据接收方。未知请求状态通过原 operation ID 对账，不盲目重复上传音频。

## 6. 验收

覆盖权限拒绝/撤回、设备拔出、蓝牙切换、睡眠唤醒、长音频、网络断开、ASR 纠错、TTS 分段乱序、播放打断、迟到 chunk、口型不同步和原始录音删除。
