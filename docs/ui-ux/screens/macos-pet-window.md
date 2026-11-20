# macOS Pet Window

## 目的
常驻展示角色、提供轻量互动和主动表现，不替代完整聊天窗口。

## 区域
- Avatar Stage：Live2D 模型、衣装、动作、表情。
- Status Overlay：当前表现状态、忙碌/休息提示；不显示推断性的心理标签。
- Quick Actions：打开聊天、静音/暂停主动行为、隐藏/恢复。
- Notification Bubble：主动文字摘要；私密内容受可见性策略限制。

## 数据与 API
读取当前 character projection、presentation binding、runtime capability 和 delivery stream。桌宠窗口不直接写人格/记忆；用户操作调用统一 Core API。

## 交互
拖动、缩放、置顶、穿透模式、隐藏和恢复。穿透模式必须保留快捷恢复方式。动作只由语义表现意图驱动。

## 状态
Avatar loading/ready/degraded；Host online/offline；proactive paused/enabled；asset missing。窗口关闭不等于退出 Core。
