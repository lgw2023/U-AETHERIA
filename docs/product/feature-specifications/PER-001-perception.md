# PER-001 macOS 环境感知

- Status: Committed direction
- Priority: P0
- Platform: macOS
- ADR: 0006, 0013, 0021

## 目标
通过用户授权的前台 App/空闲等低敏活动摘要为陪伴提供上下文。读取屏幕像素的能力属于独立 PER-002。

## 能力分层
L1 前台应用/空闲等低频状态；L2 用户明确授权的指定窗口/屏幕内容理解；更高影响能力另行授权，不默认启用。

## 处理
OS Provider → Observation(source, observed_at, expires_at, permission_version) → Core Policy → 可选模型处理 → 用户可见结果/候选记忆。

## 撤权
停止采集、取消队列、使旧 permission_version 结果失效。未授权原图不保存、不外发、不进入记忆。

## 验收
单次窗口切换不推断情绪；排除范围不采集；L1 不读取屏幕像素；撤权时相关迟到 Observation 不能进入 Provider、记忆或上下文。

## 观察来源和边界

L1 仅包括经授权的前台 App 元数据、窗口元数据或空闲状态；L2 屏幕理解由 PER-002 定义。L1 grant 不隐含 L2 权限。观察事件必须包含 source、observed_at、received_at、expires_at、permission_version 和 scope。原始内容不进入通用事件广播。

## UI 状态与失败

Not Authorized、Active、Paused、Provider Unavailable、Sensitive Context Suppressed、Revoked、Cleanup Pending。Provider 不可用不阻断手动聊天；权限撤回后旧版本 Observation 必须被丢弃。

## 关联规格

策略细节见 [macOS Perception Policy](../../backend/perception-policy.md)；屏幕理解见 [PER-002](PER-002-screen-understanding.md)。


## 场景规格

典型使用场景、L1/L2/L3 解释和反模式见 [Perception Scenarios](../perception-scenarios.md)；Observation 生命周期见 [Observation Domain & Lifecycle](../../backend/observation-domain-and-lifecycle.md)。

## M2.2 本机 L1 预览

桌宠本机预览允许单独授权前台应用、空闲状态、指定窗口元数据和标题。设置显示当前状态、最近的临时观察、接收方、暂停与撤权入口。没有采集权时手动聊天继续工作。 [M2.2 工程记录](../../implementation/m22-macos-perception.md)
