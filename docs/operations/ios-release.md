# iOS TestFlight 与 App Store 发布

## 发布流程

1. 固定 Xcode、Swift、SDK 和依赖版本。
2. 使用官方 Bundle ID、签名证书和 provisioning profile。
3. 检查 Info.plist 权限用途描述与实际功能一致。
4. 检查 PrivacyInfo.xcprivacy 和所有第三方 SDK 的隐私清单要求。
5. 检查 App Store Connect 隐私标签、截图、描述、年龄分级和支持链接。
6. 先发布内部 TestFlight，再扩大测试范围。
7. 收集用户主动提交的诊断，不默认上传聊天或屏幕数据。
8. 提交 App Review，并记录审核反馈与修复版本。
9. 发布后依据已批准的最小统计或用户主动提供的诊断检查崩溃及本版所用 API 的兼容性；没有获准遥测方案时不得默认采集上传。

## 禁止事项

- 不使用 TestFlight 绕过 App Review 内容规则。
- 不依赖持续后台执行 Agent。
- 不隐藏权限用途或使用私有 API。
- 不把 Mac 离线时的本地草稿标记为已同步。
- 不在 iOS 包内放入 macOS DSH runtime。
- 不通过远程配置启用不符合 App Store 规则的内容。

## 未决

最低 iOS、设备支持、崩溃报告工具、TestFlight 测试计划、是否启用 APNs 及其发送方/服务拓扑（[OD-017](../implementation/open-decisions.md#od-017)）和 App Store 上架主体均待确定。
