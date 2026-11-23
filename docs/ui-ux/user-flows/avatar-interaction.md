# 角色轻量互动流程

**Feature ID:** AVA-001  
**状态：Proposed UX flow。**

## 1. 用户点击/触摸角色

1. 用户点击角色有效 hit area。
2. Renderer 发送语义 interaction ID，不发送任意 Cubism 参数。
3. Coordinator 检查当前角色、用户偏好、动作能力和是否正在播放。
4. 选择轻量反馈、静默或 unsupported。
5. Renderer 回传实际 started/completed/unsupported receipt。
6. UI 不把一次点击自动记录为关系成长或长期记忆。

## 2. 用户拖动桌宠

1. Pointer gesture 达到拖动阈值后进入 dragging。
2. 取消本次 tap 候选，窗口跟随指针。
3. 结束拖动后保存窗口位置（按用户设置）。
4. 不触发角色动作、语音或关系事件。

## 3. 用户要求静止

1. 用户点击 Pause/Still。
2. Coordinator 取消当前可取消动作和环境动画。
3. 保持静态姿态；不自动恢复低优先级待机动作。
4. 只有用户明确恢复或新的高优先级必要状态变化时，才重新评估表现。

## 4. 用户关闭注视/自动表情

保存用户偏好并使相关表现意图失效。关闭注视不影响鼠标/触控操作；关闭自动表情不影响文字聊天。

## 5. 异常

模型不支持 hit area 时使用页面控件；Renderer 不可用时显示静态立绘；迟到回执不覆盖新角色/新 generation。

M2.1 在 AppKit 接收指针序列。位移达到试验阈值 5 个逻辑点后，此次手势保持拖动；移回起点也只提交窗口位置。有效点击在抬起时以角色画布坐标命中模型，菜单控件独立处理。用户静止偏好跨重启保留。[桌宠操作](../../../spikes/avatar/pet/README.md)
