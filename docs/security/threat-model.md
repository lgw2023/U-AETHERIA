# 安全威胁模型

本文是 ADR-0015 的实施清单，不替代操作系统权限或 DSH 的工具审批。

## 资产

角色身份与人格、对话原文、记忆与关系、截图/录音、API 凭据、DSH 工作目录、插件配置、Live2D 资源、备份和删除标记。

## 信任边界

1. UI Renderer 与 Host supervisor（Electron 候选中对应 Renderer/Main）。
2. Host supervisor 与 Core。
3. Core 与 DSH。
4. 配对工作 DSH 与 Companion。
5. Perception Provider 与 Core。
6. Core 与云端模型/语音/媒体服务。
7. 本地数据目录与导入资源包。

## 主要威胁与控制

| 威胁 | 预防控制 | 检测/恢复 |
|---|---|---|
| Renderer 注入调用文件/密钥 | sandbox、contextIsolation、窄 preload | IPC 来源审计、禁用危险 API |
| 伪造本机 API 请求 | loopback + 临时凭据 + nonce | 失败认证计数、凭据轮换 |
| 插件越权读角色 | capability + owner/character/scope 检查 | 拒绝日志、权限回归测试 |
| Prompt injection 诱导工具调用 | DSH 审批、工具白名单、参数校验 | 工具调用审计、未知状态对账 |
| 截图撤权后迟到写入 | permission_version + expires_at 双重检查 | 丢弃计数和事件追踪 |
| API Key 泄露 | OS credential store、日志脱敏 | 诊断包扫描、密钥轮换 |
| 资源包路径穿越 | 相对路径白名单、哈希验证、隔离解压 | 安装失败记录 |
| 旧备份复活删除内容 | tombstone 与恢复水位 | 恢复前隔离核对 |
| 跨角色记忆泄漏 | 查询前强制 scope 过滤 | 合成标记跨角色测试 |
| 恶意更新/依赖 | 固定版本、锁文件、签名发布 | SBOM/依赖审计、回滚 |

## 事故响应

提供本地“停止感知”“停止主动发言”“撤销配对”“禁用插件”“导出诊断”入口。疑似凭据泄露时，撤销对应 Provider/DSH 凭据并记录受影响时间范围。诊断包由用户预览和确认后导出。删除与撤回按 ADR-0011 执行。


## 统一安全架构与能力策略

信任区、跨边界数据流门禁见 [Security Architecture & Trust Boundaries](security-architecture-and-trust-boundaries.md)。DSH 工具/插件能力和副作用分级见 [Tool & Plugin Capability Policy](tool-and-plugin-capability-policy.md)。

## 统一身份与密钥契约

身份认证、Pairing、Authorization、Consent、OS Permission 和 Distribution Policy 的层次，以及权限撤回竞态、Secret Store 和审计字段，见 [Identity, Permission & Secret Handling Contract](identity-permission-and-secret-contract.md)。该规格仍为 Proposed，不代表 TLS/密钥协商协议已选定。
