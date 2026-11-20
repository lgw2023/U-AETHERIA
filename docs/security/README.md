# Security Architecture & Policies

安全策略以 ADR 为决策权威；本目录维护信任边界、威胁模型、身份/权限和工具能力规则。文档为 Proposed，除非对应 ADR、技术验证和实现证据已批准，不视为生产安全保证。

- [Threat Model](threat-model.md)：资产、信任边界、威胁与控制。
- [Security Architecture & Trust Boundaries](security-architecture-and-trust-boundaries.md)：进程/服务信任区、数据流门禁和安全不变量。
- [Identity, Permission & Secret Handling](identity-permission-and-secret-contract.md)：Principal、Authorization、Consent、OS Permission、秘密存储和撤权语义。
- [Device Pairing Threat Model](device-pairing.md)：配对挑战、设备凭据、重放和离线撤销风险。
- [DSH Tool & Plugin Capability Policy](tool-and-plugin-capability-policy.md)：最小权限、工具审批、Prompt Injection 和副作用分级。
- [Security Incident Response Runbook](../operations/security-incident-runbook.md)：事故分级、遏制、证据、沟通和关闭门槛。
- [Security/Privacy/Operations Acceptance](../quality/security-privacy-operations-acceptance.md)：计划中的安全与运维测试。

## Freeze requirements

加密算法、密钥协商、TLS identity/pinning、IPC transport、iPhone cache encryption、恢复密钥和安全响应 SLA 必须由 ADR/Spike/Founder review 决定。文档存在、CI 通过或 PR 合并均不代表安全能力已验证。
