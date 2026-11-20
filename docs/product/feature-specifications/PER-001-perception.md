# PER-001 macOS 环境感知

- Status: Committed direction
- Priority: P0
- Platform: macOS
- ADR: 0006, 0013, 0021

## 目标
通过用户授权的低敏活动摘要和按需屏幕理解为陪伴提供上下文。

## 能力分层
L1 前台应用/空闲等低频状态；L2 用户明确授权的指定窗口/屏幕内容理解；更高影响能力另行授权，不默认启用。

## 处理
OS Provider → Observation(source, observed_at, expires_at, permission_version) → Core Policy → 可选模型处理 → 用户可见结果/候选记忆。

## 撤权
停止采集、取消队列、使旧 permission_version 结果失效。未授权原图不保存、不外发、不进入记忆。

## 验收
单次窗口切换不推断情绪；敏感窗口不采集；撤权时迟到截图不能进入 Provider、数据库或记忆。
