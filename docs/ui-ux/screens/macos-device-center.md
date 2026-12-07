# macOS Device Center

**Feature ID:** DEV-001  
**状态：后续设计参考。** 当前版本不展示该页面。若后续产品需要设备管理，再按实际连接方式确定入口、操作与验收。

## 目的

在 Mac Host 管理已配对 iPhone、配对批准、设备能力、同步状态和撤销。

## 页面区域

- Host Identity：本机 Host 名称、installation ID 摘要、Host instance 状态。
- Pending Requests：待批准设备名称、平台、请求时间和请求能力。
- Paired Devices：设备名称、平台版本、App 版本、最后连接时间、最后同步 cursor 状态。
- Capabilities：客户端声明能力及服务端策略认可状态；能力声明不是权限证明。
- Actions：批准、拒绝、撤销、重新配对、查看同步诊断。

## 配对流程

Mac 创建短时挑战 → iPhone redeem → Mac 显示设备请求 → 用户明确批准 → 创建 Pairing → iPhone 获取短期凭据。未经 Mac 批准不得读取角色数据。

## 撤销流程

用户选择设备并查看影响 → 确认撤销 → Host 立即使 Pairing/credential 失效 → iPhone 下次连接清理受保护缓存并要求重新配对。离线设备不能即时接收撤销，页面需说明服务端已拒绝后续访问。

## 状态

No Devices、Challenge Created、Awaiting Approval、Paired、Syncing、Offline、Revoked、Cache Cleanup、Host Unavailable。

## 验收

错误设备不能批准；过期挑战不能兑换；撤销后服务端拒绝；离线设备最后同步时间可见；清除 iPhone 缓存与删除 Mac 角色数据明确区分。
