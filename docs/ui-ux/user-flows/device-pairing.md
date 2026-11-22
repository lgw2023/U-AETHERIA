# Mac/iPhone 配对和离线

**Feature ID:** DEV-001。页面：[Mac Device Center](../screens/macos-device-center.md)、[iOS Settings](../screens/ios-settings.md)。场景：E2E-07；验收：DEV-01、DEV-02，见 [验收矩阵](../../implementation/acceptance-matrix.md)。

1. Mac Device Center 创建短时配对挑战。
2. iPhone 扫码，显示 Mac 主机名称和请求访问范围。
3. Mac 显示 iPhone 设备名称、类型和能力，用户明确批准。
4. 双端完成设备证明和加密握手，服务端创建 Pairing。
5. Pairing 建立后，iPhone 仅获取其角色/用途范围内获准缓存及初始 cursor；配对不自动开启采集、外发、长期记忆或通知。
6. Mac 不可达时显示离线和最后同步时间；缓存内容可读，草稿标记 pending_local。
7. Mac 恢复后先验证 Pairing、权限与水位，再读取权威状态。未发送草稿不自动发送；明确提交且获准离线排队的命令按当前版本重验，冲突显示差异。排队资格见 [OD-026](../../implementation/open-decisions.md#od-026)。
8. 用户撤销配对后，凭据失效；iPhone 下次可达时清理受保护缓存。离线设备无法即时收到撤销，需在产品中说明这一边界。
