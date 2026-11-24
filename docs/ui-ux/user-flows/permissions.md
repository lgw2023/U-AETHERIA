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

## M2.3 单次屏幕理解授权流程（Proposed）

1. 用户主动点击“看一下这个窗口/屏幕”后，先展示本次采集范围、单帧行为和默认不保存原图的说明。
2. Core 建立短有效期 CaptureRequest 和一次性 local_capture grant；随后才展示 macOS 系统 picker。用户取消 picker 时不产生图像或 Provider 请求。
3. 系统 Screen Recording/TCC 与产品授权分别检查；OS 权限拒绝或需重启时显示准确状态，不把 OS grant 当作 Provider grant。
4. 取得图像后，默认只做本机易失性预处理。向指定 Vision Provider 发送前，再显示接收方、数据类别、用途、已知区域/保留条款并取得单次 provider_processing grant。
5. 原图保存、摘要保存、Memory extraction、Proactive use 分别单独选择；默认全部关闭。M2.3 首期建议不实现原图持久保存。
6. 撤权先更新版本，再取消 Helper/队列/Provider 请求并清理 artifact。若数据已发送给 Provider，UI 如实显示已发送及可执行的后续清理状态，不宣称能撤回外部副本。
