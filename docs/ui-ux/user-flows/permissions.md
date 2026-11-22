# 权限首次询问与撤回

**Feature IDs:** PER-001、PER-002。页面：[Settings & Permission Center](../screens/macos-settings.md)。场景：E2E-08；验收：PER-03～PER-06，见 [验收矩阵](../../implementation/acceptance-matrix.md)。

1. 说明能力、具体数据、处理位置、外发接收方、保存期限（未确定则明确标记待配置）。
2. 用户选择允许、拒绝或稍后。
3. 只请求当前功能必需的 OS 权限。
4. 每次用途授权形成独立 permission scope 和版本。
5. 撤回后阻断相应 purpose/scope 的后续使用，使依赖该 grant 的队列和迟到结果失效；关闭采集不自动删除另行获准保存的历史，保留历史也不保留已撤回的模型使用权。Forget/Delete 单独提供。已被外部 Provider 接收的数据与本地清理分开报告。
6. UI 显示权限状态、受影响能力与清理进度；OS 授权、设备 Pairing、Provider 配置、互动同意和用途授权互不替代。查看提示、关闭提示或选择稍后均不形成 grant。


## 感知用途补充

前台 App 元数据、空闲状态、窗口元数据、一次性屏幕理解和未来可能的粗粒度输入活动统计是不同能力。L1 不包含屏幕像素；L2 不默认持续采集；L3 不记录按键内容且不属于首版默认能力。系统音频采集另需独立决策。详见 [Perception Scenarios](../../product/perception-scenarios.md)。
