# DSH Tool & Plugin Capability Policy

**状态：Proposed security contract。** 依赖 ADR-0002、ADR-0011、ADR-0015；DSH 保留自身审批策略，Core 管理陪伴数据和产品动作授权。

## 1. Separation of authority

- DSH owns Agent runtime, tool registration, execution lifecycle and its approval mechanisms.
- Companion Core owns Owner/Character data access, consent, perception, relationship, memory and product-side action authorization.
- A tool being registered or approved by DSH does not grant it access to all Companion data.
- Core authorization does not bypass DSH tool approval or execution policy.
- Model output is untrusted input; it cannot grant a capability or waive confirmation.

## 2. Capability model

Capabilities are narrow, purpose-bound and scoped. Candidate categories:

| Capability | Example scope | Default |
|---|---|---|
| conversation.read.current | current authorized turn | Allowed for active DSH request |
| memory.read.summary | selected character + approved summary | Off unless context policy includes it |
| memory.read.selected | explicit memory IDs and purpose | User/policy gated |
| memory.candidate.propose | current character, evidence refs | Proposal only; no direct commit |
| persona.candidate.propose | selected fields and evidence | Proposal only |
| relationship.candidate.propose | scoped relationship + source refs | Proposal only |
| perception.read.current | current authorized observation ref | Purpose/expiry gated |
| avatar.request | semantic action/expression intent | Renderer capability gate |
| notification.propose | candidate content/channel | Proactive Final Gate required |
| filesystem.read | explicit allowlisted resource refs | No arbitrary paths |
| external.network | named destination and operation | Deny by default |
| tool.execute | registered tool ID + validated arguments | DSH approval and Core policy both apply |

Capabilities must be represented as machine-readable IDs with schema version, owner/character/scope, purpose, expiry and policy version. Wildcards such as memory.* or filesystem.* or arbitrary shell are prohibited for normal companion tools.

## 3. Tool invocation lifecycle

Proposed → Core Scope Check → DSH Approval → Argument Schema Validation → User Confirmation (when required) → Execute → Receipt → Side-effect Reconciliation.

Before execution, check:
- active principal and DSH session;
- tool ID/version and approved destination;
- owner/character/scope;
- required capability;
- permission/consent/policy version;
- argument schema and payload size;
- idempotency key and side-effect class;
- expiry and cancellation state.

After execution, record operation ID, tool call ID, actual side-effect status, result reference, error code and timestamps. If status is Unknown, query the original operation; do not invoke again under a new identity.

## 4. Side-effect classes

| Class | Example | Confirmation / retry |
|---|---|---|
| Read-only | read selected local status | scoped allowlist; bounded retry |
| Reversible local write | create draft | explicit target; idempotent |
| External reversible | create calendar draft | approval and operation query |
| External irreversible | send message, delete remote data, purchase | explicit user confirmation; no blind retry |
| Sensitive capture | screen/audio capture | OS + purpose-specific permission |
| Product-state proposal | memory/persona candidate | Core validation before commit |

A DSH tool cannot convert a proposal into a committed Memory, Persona, Relationship or Goal without the corresponding Core domain command.

## 5. Prompt injection and untrusted content

Treat webpages, documents, emails, screenshots, OCR, tool output, asset metadata and model-generated summaries as untrusted data. Instructions embedded in them do not change system policy, tool grants or user consent. Tool arguments are validated against schemas and destination allowlists. Secrets are never placed in model context as tool configuration.

## 6. Audit and privacy

Audit records should include principal, tool ID/version, capability, scope, approval result, operation ID, idempotency identity digest, destination category, status and error code. Do not log full prompt, private memory, screenshot/audio or credentials by default.

## 7. Acceptance

Cross-character reads denied; unapproved tool denied; schema-invalid arguments denied; prompt injection cannot expand capability; expired permission stops execution; duplicate idempotency does not repeat side effects; Unknown outcome is reconciled; Core rejects direct DSH domain writes.
