# Provider Processing Register

**状态：Proposed privacy governance artifact; must be populated from actual build/runtime configuration before public release.**  
关联：ADR-0011、ADR-0015、ADR-0024、ADR-0027；Data Inventory。

## 1. Purpose

The register is the canonical inventory of third-party recipients that may process user data. A provider appearing in code or a DSH profile does not automatically mean it is active or authorized. Runtime disclosure must reflect the selected endpoint, region and enabled capability.

## 2. Required provider record

| Field | Meaning |
|---|---|
| provider_id | Stable internal identifier |
| legal/provider_name | Contracting entity or service operator |
| service_category | LLM, Vision, ASR, TTS, media, notification, crash/analytics |
| endpoint_host | Actual network recipient; no secrets |
| region | Processing/storage region if known |
| data_categories | Exact categories sent: message, selected memory, image, audio, metadata, etc. |
| purpose | Specific operation and product purpose |
| retention_terms | Provider-declared retention and training terms; cite contract/source internally |
| subprocessors | Known subprocessor list/reference |
| user_control | Where user enables/disables and revokes |
| credential_owner | DSH or Core credential manager |
| active_state | configured, enabled, disabled, unavailable |
| policy_version | Current disclosure/permission version |
| last_reviewed | Date and reviewer |
| evidence_ref | Contract, official docs or legal review evidence |

## 3. Product rules

- Provider setup and data permission are separate. Configuring an API key does not authorize every data category.
- Model, Vision, ASR and TTS are separate processing purposes, including when they share a provider or endpoint. A grant may cover several purposes only when each purpose and data category is explicitly disclosed and included in its scope; a shared contract or API key alone does not combine grants.
- Before first sensitive transfer, disclose recipient, purpose, data category and available controls.
- Context assembly sends the minimum relevant excerpt; never send the entire memory store by default.
- A provider change invalidates prior recipient-specific authorization until re-evaluated.
- If region or retention terms are unknown, mark unknown; do not invent a privacy guarantee.
- Diagnostics, telemetry and crash reporting are separate providers and disabled unless explicitly approved.
- Local-only mode must be enforced by network routing/configuration, not just a UI label.

## 4. Provider change/revocation

Changing provider, endpoint, region, model route or enabled feature triggers:
1. Recompute data categories and recipients.
2. Compare with existing grants and disclosure version.
3. Require renewed user choice if purpose/recipient scope expands.
4. Stop queued requests for the old provider where possible.
5. Record the new policy version and affected operation IDs.
6. Keep prior provider history only as minimal audit metadata, not credentials or content.

## 5. Release evidence

For each release candidate, export a provider register generated from actual runtime configuration and compare it with observed network traffic using synthetic markers. Archive provider terms, endpoint/region, data categories, user controls, privacy policy wording and App Store declarations.

## 6. Initial provider inventory status

No provider names, endpoint regions, retention promises or training terms are hard-coded by this document. Populate entries only from actual selected DSH/Core configuration and current provider agreements. Unconfigured provider slots remain inactive.

## M2.2 本机 L1 预览

The M2.2 preview registers local_core as the sole observation recipient for local_capture. The synthetic loopback chat endpoint receives only the independent dialogue input. Provider processing, memory extraction, proactive use and local observation storage require separate future decisions. [M2.2 report](../implementation/m22-macos-perception.md)

## M2.3 Vision Provider 处理要求（Proposed）

Vision Provider 是独立 service_category / purpose，不因现有 LLM/DSH 配置或 API key 自动启用。每次屏幕图像发送前，必须登记并披露 provider_id、legal/provider_name、endpoint_host、region（未知则明确 unknown）、model/route version、data_categories（原图或裁剪图、用户问题、必要元数据）、purpose、retention_terms、training_terms、subprocessors 和 user_control。

provider_processing grant 必须绑定本次 capture_id 与具体 recipient/route。Provider、endpoint、region、model 或数据类别变化时，旧 grant 不再适用。当前没有已批准的 Vision Provider 或图像路由；不在本文件中预填供应商、地区或保留承诺。M2.3 技术 Spike 需验证当前 DSH SDK 的图像能力；未验证前使用独立 VisionAdapter 作为候选边界。
