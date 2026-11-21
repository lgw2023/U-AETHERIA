# Avatar Semantic Behavior Model

**状态：Proposed；最终参数、动作混合和 Cubism 能力由 Live2D Spike 确认。**

## 1. 目标

将角色内部状态和对话意图映射为语义表现，不让 LLM 直接控制任意模型参数。Renderer 只消费 Core 签发的 presentation intent。

## 2. 语义状态

| 状态 | 典型触发 | 默认表现意图 |
|---|---|---|
| idle | 无活动回合 | breathing/idle motion |
| attentive | 用户开始输入/呼叫 | look-at / attentive expression |
| listening | ASR/用户语音输入中 | listening motion |
| thinking | 模型推理/工具执行 | thinking motion；避免长时间循环夸张动作 |
| speaking | 正在展示回复或实际播放 TTS | 可选说话动作；viseme 仅由已启用 Voice 的真实播放时间线驱动 |
| reacting | 有明确互动反馈 | 对应轻量表情/动作 |
| resting | 用户选择休息或明确有效的角色行为状态 | low-motion/rest；长时间静默/窗口隐藏本身不证明角色进入休息 |
| unavailable | 模型缺失/权限/渲染失败 | 静态占位，不阻断文字交互 |

状态由 Core 组合推导，不能由窗口自行推断人格或关系。

## 3. 表情与动作通道

Expression、Motion、Gaze、LipSync、Outfit 是独立通道。每个命令包含 command_id、generation、priority、interrupt_policy、expires_at 和 capability requirement。冲突优先级建议：safety/stop > user-directed action > speaking/lipsync > dialogue reaction > ambient idle；最终优先级需实测。

## 4. 资源能力协商

资源 manifest 声明支持的 expression IDs、motion groups、viseme mapping、parameter mapping、hit areas、outfits 和 runtime compatibility。缺失能力返回 unsupported；Core 可选择通用降级动作。不得假设所有模型具有相同参数名或动作集。

## 5. 动作组合

- idle 可被短暂表情覆盖，结束后恢复当前语义状态。
- 音频 speaking 与 lip sync 关联同一 playback_id 和播放代次；纯文字 speaking 无音频时不伪造 viseme。
- 用户打断音频时，lip sync 立即停止。
- 新 outfit/model generation 成功首帧后再切换，失败保留旧资源。
- 过期或 generation 不匹配命令直接忽略并回报 stale_generation。

## 6. 可访问性与性能

Reduce Motion 提供静态姿态/低动态替代。窗口隐藏时停止不必要动画；系统睡眠/前后台切换释放或暂停资源。动画不作为唯一状态反馈，提供文字状态和系统辅助说明。

## 7. 验收

覆盖语义状态切换、动作打断、优先级冲突、口型同步、过期命令、generation race、缺失动作降级、换装回滚、Reduce Motion、隐藏/睡眠资源释放和模型加载失败。
