# macOS Pet Window

**Feature IDs:** AVA-001, PER-001, PER-002, PRO-001  
**状态：Proposed UI contract。**

## 目的

常驻展示角色、提供轻量互动和主动表现，不替代完整聊天窗口。

## 区域

- Avatar Stage：Live2D 模型、衣装、动作、表情和 hit areas。
- Status Overlay：Host、Avatar、Perception、Proactive 状态；不显示未经证实的心理标签。
- Quick Actions：打开聊天、静音/暂停主动行为、暂停感知、隐藏/恢复、退出。
- Notification Bubble：主动文字摘要；锁屏/共享屏幕遵循隐私策略。
- Permission Indicator：感知能力启用时提供清晰可见状态和快捷撤权入口。

## 交互

拖动、缩放、置顶、穿透模式、隐藏和恢复。穿透模式必须保留菜单栏/快捷键恢复方式。角色点击仅触发 manifest 声明的 hit-area action，不直接结算关系变化。动作由语义状态驱动，窗口不直接操作模型参数。

## 主动行为

投递前检查 DND、输入/通话状态、敏感窗口、permission_version 和 expires_at。UI 区分候选、已受理、已显示和用户已回复。用户忽略/拒绝只调整主动偏好，不惩罚关系。

## 感知

L1 前台 App/空闲状态显示低敏活动指示；L2 屏幕理解仅在用户授权范围内执行。暂停后停止相应采集；撤权后拒绝依赖被撤销 grant 的在途结果。既有历史的保留、记忆使用或删除仍按各自用途授权处理。原始截图不在桌宠窗口自动预览。

## 状态

Avatar loading/ready/degraded/unavailable；Host online/offline；Perception disabled/active/paused/revoked；Proactive enabled/paused/DND；Asset missing；Delivery pending/delivered/expired。窗口关闭不等于退出 Core。

## 验收

多显示器与空间切换、鼠标穿透恢复、隐藏时资源释放、敏感窗口抑制、撤权竞态、通知去重、锁屏隐私和 Avatar 故障降级。

桌宠缩小时保留可操作的控件命中区域，弹层定位在当前显示器工作区内。完整和紧凑聊天可以共用 Host 状态，取消导航后仍能接收消息。候选静默启动模式在需要时可从 Dock 或托盘唤出进度，并在启动失败时提供恢复入口。见 [E2E-T30](../../quality/end-to-end-acceptance-matrix.md#neko-定制衍生用例)。

## M2.1 可运行窗口

M2.1 原型首次启动按 186 × 248 逻辑点放置在主屏工作区右下角，后续启动使用本机保存的偏好。AppKit 无边框面板托管 WKWebView，角色可拖动，菜单栏在隐藏、最小化和点击穿透时仍可操作。置顶、缩放、窗口位置、停止、注视和自动表情属于本机 UI 偏好。菜单可打开独立状态面板和显式指定的聊天客户端。状态来自本机 Host、Core 和 Renderer。全局恢复快捷键的试验值为 ⌘⌥R，应用内为 ⌘R。感知和主动投递留在后续阶段。[运行与验证](../../../spikes/avatar/pet/README.md)

菜单栏或右键菜单根据当前形象的素材提供“角色动作”和“角色表情”。六款工坊形象支持逐帧动作，Qwen 与 GLM 只提供表情菜单。八款形象均可选八种半身表情与“待机”。系统或窗口开启减少动态时，手动静态切换仍可用。

## AVA-A3 本机快捷聊天

右键菜单和鱼形菜单栏的“快捷聊天…”聚焦同一个 AppKit 窗口。用角色名和会话编号选择后点“绑定”，或显式新建。标题显示当前绑定，窗口显示连接状态、历史、输入区、发送及取消回复。回车用于组字和换行，发送按钮提交到 Core。切换会话保留旧回合的执行，桌宠转为跟随新绑定。关闭窗口停止聊天采样，重开时向 Core 读取最新状态。

归档或失效时可重新选择。断连后使用“重新连接”。提交失败会保留输入。暂停动作和手动接管属于桌宠菜单，取消回复属于文字窗口。复现步骤和本地证据见[桌宠 README](../../../spikes/avatar/pet/README.md#ava-a3-快捷聊天验收)。

## M2.2 本机 L1 预览

显式感知试验在菜单栏显示分类运行状态，提供本机感知设置和快捷暂停。关闭或强杀桌宠维持 Core 的独立授权。 [M2.2 工程记录](../../implementation/m22-macos-perception.md)

## M2.3 单次屏幕理解入口（Proposed）

桌宠菜单可提供“看一下屏幕”快捷入口，但该入口只把用户带入 Chat/Capture 流程，不直接采集。屏幕采集必须由用户在前台明确选择范围，并在发送给 Provider 前再次确认接收方。桌宠隐藏、Renderer 重启、动作/表情切换均不能启动或续接 CaptureRequest。
