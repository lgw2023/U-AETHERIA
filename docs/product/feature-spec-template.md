# Feature Specification Template

复制此模板到 feature-specifications/<feature-id>-<slug>.md。

## Metadata
- ID:
- Name:
- Status: Proposed / Committed / Deferred
- Priority:
- Platforms:
- Related ADR:
- Owner:

## Problem and outcome
说明用户问题、目标结果和不在范围内的行为。

## Actors and permissions
谁发起？需要哪些数据、设备和用途授权？拒绝授权时如何降级？

## Preconditions
角色状态、设备连接、DSH、资源和权限前置条件。

## Main flow
按编号描述正常交互，从 UI 到 API、Core、DSH、数据库和回执。

## Alternate and failure flows
离线、超时、重复请求、版本冲突、取消、撤权、崩溃恢复。

## Data contract
输入/输出字段、持久化实体、写入所有者、事件和幂等键。

## UI behavior
入口、页面状态、加载/空/错误/离线/成功、无障碍。

## Acceptance criteria
Given / When / Then；包含正向、负向和回归用例。

## Telemetry and privacy
默认本地记录什么；是否有任何外发；用户如何查看和关闭。

## Open questions
明确未决定事项，不以推测补齐。
