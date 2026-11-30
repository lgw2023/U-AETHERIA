# Identity, Permission & Secret Handling Contract

**状态：Proposed security engineering standard；与 ADR-0011、ADR-0015、ADR-0023 对齐后冻结。**

## 1. 身份与授权层次

身份认证回答“请求来自谁”；Pairing 证明设备已获准连接指定 Host；Authorization 决定该 principal 对某 Owner/Character/Scope 能做什么；Consent 表达参与者对特定目的/互动的当前意愿；OS Permission 决定平台能力是否可调用；Distribution Policy 决定当前渠道能否使用/分发内容。这些状态不可互相替代。

## 2. Principal model

请求 principal 从验证后的凭据和 Host Session 建立，至少区分：
- owner principal：本地资料所有者；
- paired installation principal：获准的 iPhone 安装实例；
- host service principal：Host 内受控服务；
- renderer/provider principal：受限内部组件；
- DSH tool principal：经审批的工具身份。

组件名称、进程环境变量或客户端传入 owner_id 不能单独作为身份凭据。每个 principal 绑定 installation/process/session、有效期和撤销状态。

## 3. Authorization decision

每次敏感操作检查：
1. principal authenticated and active；
2. owner_id/character_id/actor_id/scope 归属；
3. operation capability；
4. permission purpose 与 recipient；
5. permission_version/current grant；
6. consent scope/participant/expiry（适用时）；
7. policy/content eligibility version；
8. resource/operation expiry；
9. device pairing status；
10. 当前角色、会话和生命周期状态。

授权应 fail closed。对未知版本、未知 scope、未知资格、无法判断的敏感窗口，拒绝相应敏感操作；不影响无关的手动文字功能。

## 4. Revocation semantics

撤销时先提交相应 permission/consent/pairing version 或状态，阻断被撤销 purpose/scope 的后续使用，使依赖该 grant 的在途命令、Context、Trigger 与 Delivery 失效；再停止相关 Provider/队列、清理适用缓存并收集 receipt。迟到结果在每个异步边界重新验证授权版本。其他独立授权不被一并撤销；已按另一用途获准保留的历史是否继续保留或执行 Forget/Delete，由相应用途与用户选择决定。保留原文不授予已经撤回的模型处理/主动使用权。部分清理失败显示 pending/partial failure，不伪装全部完成。

Pairing revoke 立即阻止 Host 后续请求；离线客户端无法即时擦除缓存，必须在下次连接时执行清理。丢失设备的密钥撤销/缓存密钥销毁方案仍待配对安全 Spike 确认。

## 5. Secret storage

- Provider API Key、refresh credential、private key 不进入业务数据库、日志、URL、导出包或普通诊断。
- macOS 使用受支持的 OS credential store/Keychain；iOS 使用 Keychain。
- DSH profile/credential 生命周期由 DSH 管理；Core 仅引用 credential handle 或状态，不复制明文。
- 秘密读取需最小权限、明确调用方和必要审计。
- 凭据轮换/撤销需有恢复路径；备份默认不包含设备私钥或活动 refresh token。
- 开发环境样例只能使用假密钥，CI fixture 不得包含真实凭据。

当前 macOS 固定应用已实现文字服务的项目专用钥匙串项、断开自有链后轮换和 Finder 冷启动恢复。每项绑定 Owner、Core 资料域、Messages 接收方、provider 与凭据引用。应用只向选定的自有 Host/Core/DSH 执行链提供该项。普通配置、回执、Renderer 和 Manifest 使用非秘密标识及状态。具体实现与签名约束见 [ADR-0015](../decisions/0015-local-security-and-secrets.md)。

## 6. Audit and privacy

安全审计记录 principal、action、target ID、scope、policy/permission version、decision、reason code、request/correlation ID 和时间。默认不记录聊天正文、原始截图、音频、私密记忆、令牌或完整 Prompt。诊断导出必须预览并由用户确认。

## 7. Threat-to-control traceability

| Threat | Required control | Test |
|---|---|---|
| Forged owner/character ID | Principal-derived owner + composite DB constraints | cross-owner negative tests |
| Stolen/revoked token | Short-lived credentials + server-side revoke | replay/revocation tests |
| Stale permission result | permission_version check at every side-effect boundary | late-result race tests |
| Renderer privilege escalation | narrow IPC capability and origin/process validation | unauthorized IPC tests |
| DSH prompt injection | tool allowlist/approval/parameter validation | adversarial tool tests |
| Sensitive data in logs | structured redaction and export scanner | secret/PII fixtures |
| Lost iPhone | pairing revoke + cache cleanup on reconnect | offline revoke tests |
| Malicious asset package | staged extraction, path/hash/manifest validation | package fuzz/negative tests |

## 8. Open technical decisions

TLS identity/pinning lifecycle, key agreement, credential rotation, Keychain/Secure Enclave use, encrypted iPhone cache and lost-device wipe remain subject to ADR/Spike. This document does not select a cryptographic protocol.
