# Emotion & Behavioral State Model

**Module:** MOD-07 · **状态：Proposed domain specification**  
**关联：** ADR-0010、ADR-0005、ADR-0006；Personality、Relationship、Avatar、Proactive。

## 1. 目标

区分角色的短期情绪、可观察行为状态与长期人格。情绪是内部状态估计，不是客观事实；行为状态是系统当前活动投影；人格是跨时间相对稳定的自我定义。

## 2. 三类状态

| 类型 | 示例 | 生命周期 | 是否写入 PersonaVersion |
|---|---|---|---|
| Personality | 慢热、幽默、重视坦诚 | 长期，可演化 | 是 |
| Emotion | 愉悦、激活、压力、精力、社交需求 | 短期，带时间衰减 | 否 |
| Behavioral State | idle、listening、thinking、speaking、resting、away | 当前运行/互动周期 | 否 |

不要把 speaking/idle 等运行状态误称为情绪，也不要把单次“sad”输出固化为长期人格。

## 3. Emotion Observation

EmotionObservation 建议包含 observation_id、character_id、source_event_ids、dimension、observed_value/state、confidence、observed_at、updated_at、valid_until、scope、provenance。模型对用户情绪的推断和角色自身情绪模拟必须使用不同 subject，不能混为一条状态。

## 4. 候选维度

ADR-0010 提出愉悦、激活、精力、压力和社交需求作为候选维度。最终维度、量表、基线、衰减函数和 UI 展示尚未批准。不要先把 0–100 数值包装成科学测量。

## 5. 状态更新

- 由明确互动事件或角色自身行为产生候选更新。
- 读取时按经过时间和状态有效期计算当前投影；是否物化写回由后续架构决策确定。
- 睡眠/Host 停机期间不补发过期情绪驱动的发言或动作。
- Dynamic State 不作为长期记忆自动晋升；只有独立证据支持的持续模式才可提出 Persona Reflection。
- 用户情绪判断必须标注为推断，并允许不采集、不保存或纠正。

## 6. 与表现/主动行为的关系

Emotion/Behavior 输出受限语义信号，例如低活跃、愿意回应、当前休息；Avatar Renderer 将信号映射为资源支持的表情/动作。Proactive Engine 仍需单独判断权限、DND、忙碌、过期和频率。情绪不能绕过投递门禁，也不能作为用户授权证据。

## 7. 用户可见性

可显示角色“正在休息/思考/倾听”等当前行为状态；情绪可用自然语言解释，不强制显示数值面板。避免把用户未确认的情绪推断显示成“我知道你现在很焦虑”等事实断言。

## 8. 验收

单次窗口切换不产生用户情绪事实；Emotion 不写入 PersonaVersion；睡眠后不补发旧主动行为；Reduce Motion/Avatar 不可用不影响状态正确性；用户可关闭情绪推断的保存/使用。

## M1.3 本机实现验证

角色 Actor 的短期情绪经历显式授权、候选审核和独立版本写入。Observation 引用获准的经历与 MemoryVersion，记录发生时间、接收时间和绝对到期；StateVersion 记录提交时间。可替换时间计算只在读取时运行。测试对比窗口保持和半窗低精度两种方案，过期回到未知。重启据当前时间计算可用状态，无追发任务。用户情绪推断保持独立，M1.3 只接受角色 Actor。[虚拟时钟与 macOS 实测](../implementation/m13-relationship-emotion.md)
