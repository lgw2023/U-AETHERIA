# 测试策略

**状态：测试设计。** 当前执行覆盖以[本地检查入口](../../scripts/local_checks.py)与对应报告为准；下列完整测试层次不表示已全部启用。

## Levels
- Unit：领域状态机、权限、幂等、记忆规则。
- Contract：OpenAPI、JSON Schema、Swift/TypeScript fixtures。
- Integration：Core + SQLite + Mock DSH/Perception。
- Platform：macOS 权限、窗口、音频、Live2D；iOS 生命周期、Keychain、通知和渲染。
- E2E：用户旅程。
- Release：签名、安装、升级、回滚、备份恢复和 App Store 审核准备。

## Gates
P0 功能必须有 unit + contract + integration；涉及 UI 流程需 E2E；涉及系统权限需平台实机测试。安全、删除和跨角色隔离为阻断项。设备配对如重新立项，再按选定连接方式定义撤销验收。

## Determinism
注入 clock、随机种子和 mock provider。失败场景覆盖 timeout、断网、重复事件、乱序、进程崩溃、DB busy、权限撤回和外部副作用 Unknown。
