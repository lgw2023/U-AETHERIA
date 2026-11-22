# Spike A：陪伴专用 DSH Runtime 与 IPC

**目标：** 验证 macOS Host 能否安全、可诊断地管理独立 Companion DSH，并确定 Core/Host supervisor/DSH 的通信方式。

[运行说明](../../spikes/dsh-runtime/README.md) · [首轮报告](spike-a-results.md) · [第二轮报告](spike-a-round-2.md)

## 关联项

ADR-0001、0002、0015、0016、0021；模块 MOD-10 DSH Adapter；功能 DIA-001/002；验收 DSH-01/02；NFR-001/002/007。DSH运行时通过模块和上述实际Feature/验收ID追踪。

## 问题

- 是否能独立设置 DSH_HOME、profile、工作目录、凭据和插件集合？
- SDK 是否支持所需的流式对话、工具审批、取消、状态查询和退出？
- Core/Host supervisor 与 DSH 的生命周期如何绑定？
- HTTP loopback、UDS、stdio RPC 哪种 IPC 最适合目标平台？

## 最小范围

建立可丢弃的 macOS PoC：Host supervisor（Electron候选中的Main）启停Core；Core 启停独立 DSH；执行一次流式对话和一次需要审批的工具调用；强制终止并恢复；不连接真实用户数据。

## 测试矩阵

1. Companion DSH 与工作 DSH 并行运行，确认目录、端口、凭据、插件和进程隔离。
2. 模型未配置、Provider 超时、DSH 崩溃、Core 崩溃。
3. 流式输出、用户打断、工具运行中取消、Unknown 状态查询。
4. 插件未批准、已批准未加载、加载失败。
5. IPC 三种候选的认证、流控、日志脱敏、启动/退出和断线恢复。
6. Host supervisor 退出时 Core/DSH 的优雅关闭与强制关闭。
7. 恢复后按原 operation/tool_call ID 对账，不重复执行副作用。

## 证据

记录 DSH commit、SDK 版本、profile manifest、插件清单、进程树、IPC 选择矩阵、时延分布、崩溃恢复结果和安全检查。

## 退出条件

- Companion DSH 可与工作 DSH 隔离运行。
- 关键请求有稳定 ID 和可查询状态。
- Unknown 工具副作用不会被盲目重放。
- IPC 认证和权限边界通过负向测试。
- 明确推荐的 IPC 方案及理由，更新 ADR-0001/0002/0015。
