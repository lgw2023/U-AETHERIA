# Git 分支盘点 · 2026-11-24

比较基线 `824021525c73c9b3ea38b172386da6142f409a81`。以 GitHub Branches API 和本机 Git 引用为输入。覆盖 36 条基线时已有远端分支及 15 条本地分支，同名同提交只列一次。`origin/HEAD` 指向 `origin/main`。本任务分支从历史盘点过滤；工作树中的原有 checkout 保留。

按分支对基线运行 `git rev-list --left-right --count main...ref`、`git log main..ref`、`git diff --name-status main...ref`、`git diff --name-only main ref` 和 `git cherry main ref`。`+/-` 是 patch-id 判定下的非等价/等价提交数。压缩合并可以改变单提交 patch-id，因此同时核对已合并 PR 的 head、merge SHA、祖先关系和整组 patch-id 等价性。变更列左侧是从共同祖先到分支的路径数，右侧是分支 tip 与当前树的路径差异。

| 引用 | Tip | Ahead/Behind | Patch +/− | 共同祖先差异/树差异 | 合并记录 | 建议 |
| --- | --- | ---: | ---: | ---: | --- | --- |
| `origin/docs/architecture-upgrade-2026-11` | `1fed7511d` | 0/259 | 0/0 | 0/492 | [#1](https://github.com/lgw2023/U-AETHERIA/pull/1) `147eb268` | 可归档 |
| `origin/docs/avatar-embodiment-model` | `59728ab2b` | 27/71 | 27/0 | 27/415 | [#15](https://github.com/lgw2023/U-AETHERIA/pull/15) `c6b301c7`（整组 patch 等价） | 可归档 |
| `origin/docs/companion-cognition-model` | `9744d539f` | 32/73 | 32/0 | 30/426 | [#13](https://github.com/lgw2023/U-AETHERIA/pull/13) `c3d3f1aa`（整组 patch 等价） | 可归档 |
| `origin/docs/companion-intelligence-ux` | `33fb56fbd` | 46/81 | 46/0 | 36/435 | [#6](https://github.com/lgw2023/U-AETHERIA/pull/6) `a565c53d`（整组 patch 等价） | 可归档 |
| `origin/docs/concept-consistency-20261121` | `a46be9563` | 1/66 | 0/1 | 179/291 | [#21](https://github.com/lgw2023/U-AETHERIA/pull/21) `c5ee7b93`（整组 patch 等价） | 可归档 |
| `origin/docs/cross-module-e2e` | `e237aeb98` | 19/70 | 19/0 | 16/413 | [#16](https://github.com/lgw2023/U-AETHERIA/pull/16) `189d44ba`（整组 patch 等价） | 可归档 |
| `origin/docs/database-sync-convergence` | `60ae1aab9` | 18/68 | 18/0 | 18/411 | [#18](https://github.com/lgw2023/U-AETHERIA/pull/18) `289bf29e`（整组 patch 等价） | 可归档 |
| `origin/docs/engineering-contract-convergence` | `224574ed2` | 20/69 | 20/0 | 17/413 | [#17](https://github.com/lgw2023/U-AETHERIA/pull/17) `4745979f`（整组 patch 等价） | 可归档 |
| `origin/docs/engineering-specification-upgrade` | `9a4622bbf` | 58/83 | 58/0 | 40/441 | [#4](https://github.com/lgw2023/U-AETHERIA/pull/4) `06e0a5c2`（整组 patch 等价） | 可归档 |
| `origin/docs/macos-ios-open-source-foundation` | `273526101` | 0/186 | 0/0 | 0/468 | [#2](https://github.com/lgw2023/U-AETHERIA/pull/2) `336778c9` | 可归档 |
| `origin/docs/p0-contract-hardening` | `10668a4aa` | 25/82 | 25/0 | 14/439 | [#5](https://github.com/lgw2023/U-AETHERIA/pull/5) `65cbe12d`（整组 patch 等价） | 可归档 |
| `origin/docs/p0-feature-closure` | `40e7d33bd` | 17/75 | 17/0 | 17/429 | [#11](https://github.com/lgw2023/U-AETHERIA/pull/11) `622a8285`（整组 patch 等价） | 可归档 |
| `origin/docs/p0-ux-closure` | `fe7b30d30` | 10/74 | 10/0 | 9/427 | [#12](https://github.com/lgw2023/U-AETHERIA/pull/12) `f1fb1390`（整组 patch 等价） | 可归档 |
| `origin/docs/perception-proactive-model` | `20d4dfd95` | 25/72 | 25/0 | 22/425 | [#14](https://github.com/lgw2023/U-AETHERIA/pull/14) `bcce93d2`（整组 patch 等价） | 可归档 |
| `origin/docs/product-ui-contracts-v1` | `e97766162` | 0/84 | 0/0 | 0/449 | [#3](https://github.com/lgw2023/U-AETHERIA/pull/3) `4cf7c40e` | 可归档 |
| `origin/docs/security-privacy-ops-convergence` | `117f43b1a` | 21/67 | 21/0 | 19/405 | [#19](https://github.com/lgw2023/U-AETHERIA/pull/19) `36beb96b`（整组 patch 等价） | 可归档 |
| `origin/docs/system-module-blueprint` | `fd735ba47` | 20/76 | 20/0 | 14/430 | [#10](https://github.com/lgw2023/U-AETHERIA/pull/10) `6cbb73e3`（整组 patch 等价） | 可归档 |
| `origin/lgw/avatar-workshop-checkpoint` | `733ddea4d` | 0/15 | 0/0 | 0/22 | [#35](https://github.com/lgw2023/U-AETHERIA/pull/35) `82402152` | 可归档 |
| `origin/lgw/d6-spike-a-dsh-runtime` | `f895568a2` | 4/64 | 4/0 | 33/260 | [#22](https://github.com/lgw2023/U-AETHERIA/pull/22) `4ee168a7`（整组 patch 等价） | 可归档 |
| `origin/lgw/m0-1-conversation-history` | `59447cfb8` | 0/60 | 0/0 | 0/239 | [#24](https://github.com/lgw2023/U-AETHERIA/pull/24) `023cc861` | 可归档 |
| `origin/lgw/m0-2-context-reconciliation-hardening` | `8b4d38d0e` | 0/58 | 0/0 | 0/228 | [#25](https://github.com/lgw2023/U-AETHERIA/pull/25) `3f7ab6f7` | 可归档 |
| `origin/lgw/m0-runtime-skeleton` | `975418475` | 0/62 | 0/0 | 0/247 | [#23](https://github.com/lgw2023/U-AETHERIA/pull/23) `fefb299a` | 可归档 |
| `origin/lgw/m1-0-identity-conversation-core` | `e4caa50e7` | 0/56 | 0/0 | 0/215 | [#26](https://github.com/lgw2023/U-AETHERIA/pull/26) `103f4d57` | 可归档 |
| `origin/lgw/m1-1-memory-pipeline` | `11347ed62` | 0/54 | 0/0 | 0/198 | [#27](https://github.com/lgw2023/U-AETHERIA/pull/27) `e1c00911` | 可归档 |
| `origin/lgw/m1-2-personality-growth` | `9220066aa` | 0/52 | 0/0 | 0/180 | [#28](https://github.com/lgw2023/U-AETHERIA/pull/28) `a6d52de1` | 可归档 |
| `origin/lgw/m1-3-relationship-emotion` | `28f116928` | 0/49 | 0/0 | 0/160 | [#29](https://github.com/lgw2023/U-AETHERIA/pull/29) `6b981557` | 可归档 |
| `origin/lgw/m1-4-cognitive-integration` | `1430fa5d1` | 0/47 | 0/0 | 0/144 | [#30](https://github.com/lgw2023/U-AETHERIA/pull/30) `4be8d835` | 可归档 |
| `origin/lgw/m2-0-live2d-renderer-foundation` | `809bdb85b` | 0/45 | 0/0 | 0/136 | [#31](https://github.com/lgw2023/U-AETHERIA/pull/31) `dde92d8b` | 建议保留（近阶段追溯） |
| `origin/lgw/m2-1-macos-pet-window` | `f560d4bb8` | 0/37 | 0/0 | 0/96 | [#32](https://github.com/lgw2023/U-AETHERIA/pull/32) `41a3d540` | 建议保留（近阶段追溯） |
| `origin/lgw/m2-2-macos-perception-l1` | `5d956e138` | 0/21 | 0/0 | 0/48 | [#33](https://github.com/lgw2023/U-AETHERIA/pull/33) `a51cd3b3` | 建议保留（近阶段追溯） |
| `origin/lgw/m2-3-screen-understanding-design` | `f507f63a2` | 0/8 | 0/0 | 0/30 | [#34](https://github.com/lgw2023/U-AETHERIA/pull/34) `0d1a0ba4` | 建议保留（近阶段追溯） |
| `origin/lgw/neko-customization-design` | `280b77771` | 2/65 | 1/0 | 25/274 | [#20](https://github.com/lgw2023/U-AETHERIA/pull/20) `7a28e4e2`（整组 patch 等价） | 可归档 |
| `origin/main` | `824021525` | 0/0 | 0/0 | 0/0 | — | 基线 |
| `origin/spike/reference-core-evidence-hardening` | `66840d037` | 3/77 | 3/0 | 2/432 | [#9](https://github.com/lgw2023/U-AETHERIA/pull/9) `35652de5`（整组 patch 等价） | 可归档 |
| `origin/spike/reference-core-invariants` | `327083bba` | 5/79 | 5/0 | 4/434 | [#8](https://github.com/lgw2023/U-AETHERIA/pull/8) `9ddc316b`（整组 patch 等价） | 可归档 |
| `origin/test/contract-fixture-validation` | `ebbeafb05` | 2/80 | 2/0 | 2/434 | [#7](https://github.com/lgw2023/U-AETHERIA/pull/7) `0560c53a`（整组 patch 等价） | 可归档 |
| `local/lgw/avatar-workshop-checkpoint` | `ba66e274f` | 0/20 | 0/0 | 0/27 | [#35](https://github.com/lgw2023/U-AETHERIA/pull/35) `82402152` | 可归档 |
| `local/lgw/neko-customization-design` | `b04c45354` | 1/66 | 1/0 | 25/398 | [#20](https://github.com/lgw2023/U-AETHERIA/pull/20) `7a28e4e2` | 需人工决定 |
| `local/main` | `7a28e4e20` | 0/64 | 0/0 | 0/274 | — | 本地主分支落后，保留 |

同一 tip 同时存在本地与远端的分支有 12 条：`lgw/d6-spike-a-dsh-runtime`, `lgw/m0-1-conversation-history`, `lgw/m0-2-context-reconciliation-hardening`, `lgw/m0-runtime-skeleton`, `lgw/m1-0-identity-conversation-core`, `lgw/m1-1-memory-pipeline`, `lgw/m1-2-personality-growth`, `lgw/m1-3-relationship-emotion`, `lgw/m1-4-cognitive-integration`, `lgw/m2-0-live2d-renderer-foundation`, `lgw/m2-1-macos-pet-window`, `lgw/m2-2-macos-perception-l1`。

分支留档由维护者依治理流程执行。存在独有提交或压缩/选择性合并的分支优先保留供人工判断。分支祖先关系和同 tip 的本地副本可以证明历史已保留，但引用清理仍需独立授权。

## 独有提交及其文件差异

### `origin/docs/avatar-embodiment-model`

独有提交（拓扑） `59728ab c93fd10 de5aa1a a6eae9b 95ac9a0 5f8898a d2fc6cf ba996fb af0d528 9bf7946 d456077 7cb921b 0aed80d 26b56f3 ade54cb 5033ca7 e385aa0 d817ef4 1d6f414 897e609 b5ff8a3 6763af6 0f62ae1 f3156d0 13eed27 622dfcd 6777705`。

```text
M	docs/architecture/module-spec-index.md
M	docs/architecture/sequence-diagrams.md
M	docs/backend/README.md
M	docs/community/asset-contribution.md
M	docs/database/data-dictionary.md
M	docs/implementation/acceptance-matrix.md
M	docs/implementation/documentation-roadmap.md
M	docs/implementation/open-decisions.md
M	docs/product/README.md
A	docs/product/avatar-asset-community-policy.md
A	docs/product/avatar-experience.md
M	docs/product/feature-specifications/AVA-001-avatar.md
M	docs/specifications/README.md
A	docs/specifications/avatar-interaction-model.md
A	docs/specifications/avatar-presentation-coordinator.md
A	docs/specifications/avatar-state-to-expression-mapping.md
A	docs/specifications/outfit-and-presentation-binding.md
M	docs/ui-ux/README.md
M	docs/ui-ux/component-contracts.md
M	docs/ui-ux/design-system.md
M	docs/ui-ux/screens/README.md
A	docs/ui-ux/screens/avatar-appearance-studio.md
A	docs/ui-ux/screens/avatar-asset-library.md
A	docs/ui-ux/screens/ios-avatar-experience.md
M	docs/ui-ux/user-flows/README.md
A	docs/ui-ux/user-flows/avatar-interaction.md
M	docs/ui-ux/user-flows/avatar-outfit.md
```

### `origin/docs/companion-cognition-model`

独有提交（拓扑） `9744d53 6ebf445 9420742 4206351 76c6788 a78d99e 59f5986 f30c6d0 11ea319 5d9ef3a bf14dcd 4382f65 fd2f49b 2673ff9 02203e6 c9dd962 36b75bb e93c18b 1f58d94 878007e e8775d2 e157ee4 6031a64 314bb4b 4895971 fd3bcc8 0e65b68 f6daf70 86e75b7 f5974f2 665e9b8 b6b963d`。

```text
M	README.md
M	docs/architecture/module-spec-index.md
M	docs/architecture/sequence-diagrams.md
M	docs/backend/README.md
A	docs/backend/cognitive-context-assembly.md
A	docs/backend/companion-cognition-glossary.md
A	docs/backend/emotion-and-behavior-state.md
A	docs/backend/goal-and-commitment-domain-model.md
M	docs/backend/goal-autonomy-engine.md
A	docs/backend/identity-and-actor-model.md
A	docs/backend/memory-domain-model.md
A	docs/backend/memory-extraction-and-retrieval-policy.md
M	docs/backend/memory-pipeline.md
A	docs/backend/persona-schema-and-evolution.md
M	docs/backend/personality-evolution-engine.md
A	docs/backend/relationship-domain-model.md
M	docs/backend/relationship-engine.md
M	docs/database/data-dictionary.md
M	docs/implementation/acceptance-matrix.md
M	docs/implementation/documentation-roadmap.md
M	docs/implementation/open-decisions.md
M	docs/product/README.md
M	docs/product/character-growth.md
A	docs/product/companion-cognition-model.md
M	docs/product/feature-specifications/ID-001-identity.md
A	docs/product/personality-growth-policy.md
A	docs/product/relationship-experience-policy.md
M	docs/quality/feature-contract-traceability.md
M	docs/ui-ux/screens/memory-center.md
M	docs/ui-ux/screens/relationship-panel.md
```

### `origin/docs/companion-intelligence-ux`

独有提交（拓扑） `33fb56f 4304d48 57f05b4 33895fb 7e6514c 0901ff2 284dae2 d0c58f1 95eb1ac 10b2071 a4b01d6 301a9ca 08b9041 ad64e23 5b4a585 10b8590 307e9f3 d99d8b7 61ae5c3 52bf19c e9a1567 d74dd43 52b71f1 a2269e3 1a8a4dd 95d7e1c 8693906 d8865ac 503b074 7c6e808 3f858e5 0a66241 2dff60f 9971e44 2c875f9 f62e95a 64c36f7 5bdf22b 71f2d56 7289cd5 07fede1 4d3dc94 b5faef0 da68491 b8d72c4 a0d122c`。

```text
M	.github/workflows/docs-contracts.yml
M	README.md
M	docs/backend/README.md
A	docs/backend/companion-state-projections.md
A	docs/backend/goal-autonomy-engine.md
A	docs/backend/perception-policy.md
A	docs/backend/personality-evolution-engine.md
A	docs/backend/proactive-decision-policy.md
A	docs/backend/relationship-engine.md
M	docs/database/data-dictionary.md
M	docs/implementation/acceptance-matrix.md
M	docs/product/README.md
A	docs/product/adult-content-and-consent.md
M	docs/product/character-growth.md
M	docs/product/feature-catalog.md
M	docs/protocols/command-payloads.schema.json
M	docs/protocols/command-registry.json
M	docs/protocols/event-payloads.schema.json
M	docs/protocols/event-registry.json
A	docs/quality/ai-evaluation-scenarios.md
M	docs/quality/ai-regression.md
M	docs/quality/feature-contract-traceability.md
M	docs/specifications/README.md
M	docs/specifications/asset-pipeline.md
A	docs/specifications/avatar-behavior-model.md
A	docs/specifications/experience-memory-lifecycle.md
M	docs/specifications/process-ipc.md
M	docs/ui-ux/README.md
A	docs/ui-ux/adult-content-settings.md
A	docs/ui-ux/companion-interaction-flows.md
M	docs/ui-ux/screens/README.md
M	docs/ui-ux/screens/character-studio.md
M	docs/ui-ux/screens/ios-companion.md
M	docs/ui-ux/screens/macos-pet-window.md
M	docs/ui-ux/screens/memory-center.md
A	docs/ui-ux/screens/relationship-panel.md
```

### `origin/docs/concept-consistency-20261121`

独有提交（拓扑） `a46be95`。

```text
M	.github/PULL_REQUEST_TEMPLATE.md
M	CONTRIBUTING.md
M	README.md
M	docs/api/README.md
M	docs/api/client-compatibility.md
M	docs/api/data-contracts.md
M	docs/api/engineering-contract-standard.md
M	docs/api/errors.md
M	docs/api/openapi.yaml
M	docs/api/operation-idempotency-pagination-matrix.md
M	docs/api/sequence-flows.md
M	docs/api/websocket.md
M	docs/architecture/README.md
M	docs/architecture/cross-module-failure-and-recovery-matrix.md
M	docs/architecture/e2e-api-ipc-event-map.md
M	docs/architecture/end-to-end-interaction-contract.md
M	docs/architecture/end-to-end-scenario-catalog.md
M	docs/architecture/lifecycle.md
M	docs/architecture/module-boundaries.md
M	docs/architecture/module-spec-index.md
M	docs/architecture/overview.md
M	docs/architecture/sequence-diagrams.md
M	docs/architecture/state-machines.md
M	docs/architecture/system-module-map.md
M	docs/backend/README.md
M	docs/backend/cognitive-context-assembly.md
M	docs/backend/companion-cognition-glossary.md
M	docs/backend/companion-state-projections.md
M	docs/backend/goal-and-commitment-domain-model.md
M	docs/backend/goal-autonomy-engine.md
M	docs/backend/identity-and-actor-model.md
M	docs/backend/memory-domain-model.md
M	docs/backend/memory-extraction-and-retrieval-policy.md
M	docs/backend/memory-pipeline.md
M	docs/backend/observation-domain-and-lifecycle.md
M	docs/backend/perception-policy.md
M	docs/backend/persona-schema-and-evolution.md
M	docs/backend/personality-evolution-engine.md
M	docs/backend/proactive-decision-policy.md
M	docs/backend/proactive-engine.md
M	docs/backend/proactive-trigger-and-delivery-model.md
M	docs/backend/relationship-domain-model.md
M	docs/backend/scheduler-and-time-policy.md
M	docs/backend/transactions-and-repositories.md
M	docs/community/decision-making.md
M	docs/database/data-dictionary.md
M	docs/database/data-lifecycle.md
M	docs/database/deletion-and-propagation-matrix.md
M	docs/database/mac-iphone-sync-protocol.md
M	docs/database/ownership-and-transaction-contract.md
M	docs/database/production-entity-table-map.md
M	docs/database/relational-integrity-matrix.md
M	docs/decisions/0001-application.md
M	docs/decisions/0003-state-and-events.md
M	docs/decisions/0004-memory.md
M	docs/decisions/0005-avatar.md
M	docs/decisions/0006-perception.md
M	docs/decisions/0008-migration.md
M	docs/decisions/0009-dialogue-and-audio.md
M	docs/decisions/0010-character-growth.md
M	docs/decisions/0011-data-permissions.md
M	docs/decisions/0012-desktop-release.md
M	docs/decisions/0015-local-security-and-secrets.md
M	docs/decisions/0019-observability-and-quality.md
M	docs/decisions/0020-multi-character-and-sync.md
M	docs/decisions/0021-macos-ios-client-architecture.md
M	docs/decisions/0024-deployment-operations-and-release.md
M	docs/decisions/0027-distribution-and-content-policy.md
M	docs/decisions/README.md
M	docs/delivery/ci-cd.md
M	docs/development/adding-a-feature.md
M	docs/development/getting-started.md
M	docs/development/local-development.md
M	docs/development/mock-services.md
M	docs/evidence/README.md
M	docs/frontend/README.md
M	docs/frontend/api-client.md
M	docs/frontend/architecture.md
M	docs/frontend/error-handling.md
M	docs/frontend/state-management.md
M	docs/implementation/acceptance-matrix.md
M	docs/implementation/contract-freeze-and-readiness-matrix.md
A	docs/implementation/documentation-coordination.md
M	docs/implementation/documentation-roadmap.md
M	docs/implementation/open-decisions.md
M	docs/implementation/roadmap.md
M	docs/operations/backup-and-restore.md
M	docs/operations/companion-runtime.md
M	docs/operations/configuration-reference.md
M	docs/operations/health-checks.md
M	docs/operations/ios-release.md
M	docs/operations/macos-installation.md
M	docs/operations/release-checklist.md
M	docs/operations/release-security-and-privacy-gates.md
M	docs/operations/security-incident-runbook.md
M	docs/platforms/README.md
M	docs/platforms/capability-matrix.md
M	docs/platforms/ios-client.md
M	docs/platforms/macos-host.md
M	docs/privacy/data-inventory.md
M	docs/privacy/provider-processing-register.md
M	docs/product/README.md
M	docs/product/acceptance-criteria.md
M	docs/product/character-growth.md
M	docs/product/companion-cognition-model.md
M	docs/product/feature-catalog.md
M	docs/product/feature-spec-template.md
M	docs/product/feature-specifications/DEV-001-device-sync.md
M	docs/product/feature-specifications/DIA-001-dialogue.md
M	docs/product/feature-specifications/DIA-002-turn-control.md
M	docs/product/feature-specifications/ID-001-identity.md
M	docs/product/feature-specifications/MEM-001-memory.md
M	docs/product/feature-specifications/MEM-002-memory-correction-forgetting.md
M	docs/product/feature-specifications/PER-001-perception.md
M	docs/product/feature-specifications/PER-002-screen-understanding.md
M	docs/product/feature-specifications/PRO-001-proactive.md
M	docs/product/p0-feature-closure-matrix.md
M	docs/product/perception-scenarios.md
M	docs/product/personality-growth-policy.md
M	docs/product/proactive-companion-policy.md
M	docs/product/proactive-decision-matrix.md
M	docs/product/relationship-experience-policy.md
M	docs/protocols/README.md
M	docs/protocols/ipc-command-contract-standard.md
M	docs/quality/contract-audit.md
M	docs/quality/database-sync-acceptance-matrix.md
A	docs/quality/documentation-consistency-review.md
M	docs/quality/end-to-end-acceptance-matrix.md
M	docs/quality/feature-contract-traceability.md
M	docs/quality/security-privacy-operations-acceptance.md
M	docs/quality/wp10-engineering-contract-audit.md
M	docs/quality/wp11-database-sync-audit.md
M	docs/quality/wp12-security-privacy-operations-audit.md
M	docs/security/device-pairing.md
M	docs/security/identity-permission-and-secret-contract.md
M	docs/security/security-architecture-and-trust-boundaries.md
M	docs/security/threat-model.md
M	docs/specifications/README.md
M	docs/specifications/audio-system.md
M	docs/specifications/avatar-behavior-model.md
M	docs/specifications/avatar-state-to-expression-mapping.md
M	docs/specifications/event-catalog.md
M	docs/specifications/experience-memory-lifecycle.md
M	docs/specifications/live2d-integration.md
M	docs/specifications/portable-export.md
M	docs/specifications/process-ipc.md
M	docs/spikes/spike-a-dsh-runtime.md
M	docs/spikes/spike-b-live2d.md
M	docs/spikes/spike-c-pairing-sync.md
M	docs/spikes/spike-d-memory-growth.md
M	docs/strategy/README.md
M	docs/testing/e2e-scenarios.md
M	docs/testing/performance-budgets.md
M	docs/testing/strategy.md
M	docs/ui-ux/README.md
M	docs/ui-ux/companion-interaction-flows.md
M	docs/ui-ux/design-handoff.md
M	docs/ui-ux/information-architecture.md
M	docs/ui-ux/interaction-states.md
M	docs/ui-ux/p0-screen-coverage.md
M	docs/ui-ux/screens/avatar-appearance-studio.md
M	docs/ui-ux/screens/character-studio.md
M	docs/ui-ux/screens/ios-avatar-experience.md
M	docs/ui-ux/screens/ios-chat.md
M	docs/ui-ux/screens/ios-companion.md
M	docs/ui-ux/screens/ios-memories.md
M	docs/ui-ux/screens/ios-settings.md
M	docs/ui-ux/screens/macos-chat.md
M	docs/ui-ux/screens/macos-pet-window.md
M	docs/ui-ux/screens/macos-settings.md
M	docs/ui-ux/screens/memory-center.md
M	docs/ui-ux/screens/relationship-panel.md
M	docs/ui-ux/user-flows/avatar-outfit.md
M	docs/ui-ux/user-flows/device-pairing.md
M	docs/ui-ux/user-flows/dialogue.md
M	docs/ui-ux/user-flows/first-run.md
M	docs/ui-ux/user-flows/memory-correction.md
M	docs/ui-ux/user-flows/permissions.md
M	spikes/reference-core/README.md
```

### `origin/docs/cross-module-e2e`

独有提交（拓扑） `e237aeb b8e7a9d e264aee 499e4a7 8906605 0cb72d2 2f24994 d42ea13 d22a5bc 1ce3972 98a3b46 652c5d6 8d806ba d6526a0 dcdc7dc e75fdfa cead4e4 caf438c 99ee394`。

```text
M	README.md
M	docs/architecture/README.md
A	docs/architecture/cross-module-failure-and-recovery-matrix.md
A	docs/architecture/e2e-api-ipc-event-map.md
A	docs/architecture/end-to-end-interaction-contract.md
A	docs/architecture/end-to-end-scenario-catalog.md
M	docs/architecture/module-dependency-map.md
M	docs/architecture/sequence-diagrams.md
M	docs/architecture/state-machines.md
M	docs/implementation/documentation-roadmap.md
M	docs/product/p0-feature-closure-matrix.md
M	docs/product/user-journeys.md
A	docs/quality/end-to-end-acceptance-matrix.md
M	docs/quality/feature-contract-traceability.md
M	docs/specifications/event-catalog.md
M	docs/ui-ux/companion-interaction-flows.md
```

### `origin/docs/database-sync-convergence`

独有提交（拓扑） `60ae1aa 26b0478 ea72ba0 525afcb bb2782a 004f1ee 14120e1 ec4d43d 3a4a52a 20b2ef9 989eff7 6b87a18 175c534 0978648 fef72c1 949b6e0 91d1df7 45920e0`。

```text
M	README.md
M	docs/architecture/README.md
M	docs/database/README.md
M	docs/database/data-lifecycle.md
A	docs/database/deletion-and-propagation-matrix.md
A	docs/database/mac-iphone-sync-protocol.md
A	docs/database/migration-sequence-plan.md
A	docs/database/production-entity-table-map.md
M	docs/database/relational-integrity-matrix.md
M	docs/database/retention-policy.md
M	docs/decisions/0008-migration.md
M	docs/decisions/0020-multi-character-and-sync.md
M	docs/decisions/0023-device-pairing-and-local-sync.md
M	docs/implementation/documentation-roadmap.md
M	docs/implementation/open-decisions.md
M	docs/product/feature-specifications/DEV-001-device-sync.md
A	docs/quality/database-sync-acceptance-matrix.md
A	docs/quality/wp11-database-sync-audit.md
```

### `origin/docs/engineering-contract-convergence`

独有提交（拓扑） `224574e 6fa2c18 5154436 c71b784 c9a77c2 3a848cc 8f1fb1d eb11c11 3662176 8ff00a6 ac6a8aa 8bfe7e6 d26fc6a 362647a 5ba7cc9 414c617 92737f7 17bbcef a1a8399 b78bb57`。

```text
M	README.md
M	docs/api/README.md
A	docs/api/engineering-contract-standard.md
M	docs/api/openapi.yaml
A	docs/api/operation-idempotency-pagination-matrix.md
M	docs/architecture/README.md
M	docs/database/README.md
A	docs/database/ownership-and-transaction-contract.md
A	docs/implementation/contract-freeze-and-readiness-matrix.md
M	docs/implementation/documentation-roadmap.md
M	docs/implementation/open-decisions.md
M	docs/protocols/README.md
A	docs/protocols/ipc-command-contract-standard.md
M	docs/quality/contract-audit.md
A	docs/quality/wp10-engineering-contract-audit.md
A	docs/security/identity-permission-and-secret-contract.md
M	docs/security/threat-model.md
```

### `origin/docs/engineering-specification-upgrade`

独有提交（拓扑） `9a4622b 088ab6c be5fc53 c24ae29 ff86a47 8f44a70 242718c 60df51c eab338c 2576a5d 472c4a5 6d75947 7b86134 f5c8d4e 12ba956 5469fc8 93b6b76 18b35d6 b032573 61057d0 b471e79 e07172e 64a5a6b 78596b3 f825a35 d3471cb 4f48612 c4561ee 7ad2919 f5d7d0c da7b7aa e14097b b76311f 342dfa8 689554c c493fc5 139e6d5 e593d24 889b440 834acf4 1b1067b 6e1f362 9068592 03ec9d4 cedc1b7 afc1df8 c0ebc0e 563ed8a 035e675 386f003 18c5eaa ad86ae5 8e1efe6 5b7ea32 351753b 0b42151 3ba47c7 baae211`。

```text
M	.github/workflows/docs-contracts.yml
M	README.md
M	docs/api/data-contracts.md
M	docs/api/openapi.yaml
A	docs/community/operations.md
M	docs/database/data-dictionary.md
M	docs/database/relational-constraints-draft.sql
M	docs/decisions/README.md
A	docs/delivery/ci-cd.md
A	docs/delivery/release-management.md
M	docs/implementation/acceptance-matrix.md
M	docs/protocols/README.md
M	docs/protocols/event-envelope.schema.json
A	docs/protocols/event-payloads.schema.json
A	docs/protocols/event-registry.json
A	docs/quality/ai-regression.md
A	docs/quality/contract-audit.md
A	docs/specifications/README.md
A	docs/specifications/asset-pipeline.md
A	docs/specifications/audio-system.md
A	docs/specifications/event-catalog.md
A	docs/specifications/extension-sdk.md
A	docs/specifications/live2d-integration.md
A	docs/specifications/nfr.md
A	docs/specifications/persistence-contracts.md
A	docs/specifications/portable-export.md
A	docs/specifications/process-ipc.md
A	docs/spikes/README.md
A	docs/spikes/spike-a-dsh-runtime.md
A	docs/spikes/spike-b-live2d.md
A	docs/spikes/spike-c-pairing-sync.md
A	docs/spikes/spike-d-memory-growth.md
A	docs/strategy/README.md
A	docs/strategy/target-users.md
A	docs/strategy/vision.md
M	docs/testing/README.md
M	docs/ui-ux/README.md
A	docs/ui-ux/component-contracts.md
A	docs/ui-ux/design-handoff.md
M	docs/ui-ux/screens/README.md
```

### `origin/docs/p0-contract-hardening`

独有提交（拓扑） `10668a4 56e4904 d42d20b 877ed07 fdce982 657e47f 046e7b3 71fcc69 f62191a fd29bb9 e12b9a7 f60599f dbccece 0cc904e ab298d8 f4d8ae5 883217f fd4aaa6 f209eeb adad5f3 32b0cbe 0d9a3a1 3ff6140 059ff5e e76087a`。

```text
M	.github/workflows/docs-contracts.yml
M	README.md
M	docs/api/README.md
M	docs/api/openapi.yaml
M	docs/database/README.md
M	docs/database/relational-constraints-draft.sql
A	docs/database/relational-integrity-matrix.md
M	docs/implementation/acceptance-matrix.md
M	docs/protocols/README.md
A	docs/protocols/command-payloads.schema.json
A	docs/protocols/command-registry.json
A	docs/quality/feature-contract-traceability.md
M	docs/specifications/process-ipc.md
A	scripts/validate_sqlite_contracts.py
```

### `origin/docs/p0-feature-closure`

独有提交（拓扑） `40e7d33 f409b09 73dbff9 15611f7 3d56e50 664d4a8 abfc9a4 3d84511 53b7220 9605c36 6d755dd da6e71f 7f71f5d b3b37ea e1db33c 2ff6121 7a09c0c`。

```text
M	README.md
M	docs/implementation/acceptance-matrix.md
M	docs/product/README.md
M	docs/product/feature-catalog.md
M	docs/product/feature-specifications/AVA-001-avatar.md
M	docs/product/feature-specifications/DEV-001-device-sync.md
M	docs/product/feature-specifications/DIA-001-dialogue.md
A	docs/product/feature-specifications/DIA-002-turn-control.md
A	docs/product/feature-specifications/ID-001-identity.md
M	docs/product/feature-specifications/MEM-001-memory.md
A	docs/product/feature-specifications/MEM-002-memory-correction-forgetting.md
M	docs/product/feature-specifications/PER-001-perception.md
A	docs/product/feature-specifications/PER-002-screen-understanding.md
M	docs/product/feature-specifications/PRO-001-proactive.md
A	docs/product/feature-specifications/README.md
A	docs/product/p0-feature-closure-matrix.md
M	docs/quality/feature-contract-traceability.md
```

### `origin/docs/p0-ux-closure`

独有提交（拓扑） `fe7b30d e0d5cbe 3aafc5d 946fc3e db29b8e 12ae233 d261fd1 d5e5cd9 fb05bb5 8413a7e`。

```text
M	README.md
M	docs/ui-ux/README.md
A	docs/ui-ux/design-review-checklist.md
A	docs/ui-ux/p0-screen-coverage.md
M	docs/ui-ux/screens/README.md
A	docs/ui-ux/screens/macos-device-center.md
A	docs/ui-ux/screens/macos-settings.md
M	docs/ui-ux/user-flows/README.md
A	docs/ui-ux/user-flows/proactive.md
```

### `origin/docs/perception-proactive-model`

独有提交（拓扑） `20d4dfd 49da678 191bef3 c73c340 2615780 5326196 983690b b5853fa 7882f52 9b9b0f0 05373e0 792eff3 245f326 b7a7092 c258181 6326a38 7e46f98 e0b9e23 4ec7396 d0427e8 07125b9 3526f88 48863ba 5a36241 1a7244a`。

```text
M	docs/architecture/module-spec-index.md
M	docs/architecture/sequence-diagrams.md
M	docs/backend/README.md
A	docs/backend/observation-domain-and-lifecycle.md
M	docs/backend/perception-policy.md
M	docs/backend/proactive-decision-policy.md
M	docs/backend/proactive-engine.md
A	docs/backend/proactive-trigger-and-delivery-model.md
A	docs/backend/scheduler-and-time-policy.md
M	docs/database/data-dictionary.md
M	docs/implementation/acceptance-matrix.md
M	docs/implementation/documentation-roadmap.md
M	docs/implementation/open-decisions.md
M	docs/product/README.md
M	docs/product/feature-specifications/PER-001-perception.md
M	docs/product/feature-specifications/PER-002-screen-understanding.md
M	docs/product/feature-specifications/PRO-001-proactive.md
A	docs/product/perception-scenarios.md
A	docs/product/proactive-companion-policy.md
A	docs/product/proactive-decision-matrix.md
M	docs/ui-ux/user-flows/permissions.md
M	docs/ui-ux/user-flows/proactive.md
```

### `origin/docs/security-privacy-ops-convergence`

独有提交（拓扑） `117f43b b316698 8f1ddd2 bb9253e 050f6eb e401222 97f6287 5ce668e c800c5d d399085 b984b81 a7c1589 b990b30 ceb05fb 101e492 00b305a 54163ab c57c2a1 d2ebd30 c403884 098d065`。

```text
M	README.md
M	docs/implementation/documentation-roadmap.md
M	docs/implementation/open-decisions.md
M	docs/operations/README.md
M	docs/operations/backup-and-restore.md
A	docs/operations/backup-encryption-and-recovery-policy.md
M	docs/operations/incident-response.md
M	docs/operations/release-checklist.md
A	docs/operations/release-security-and-privacy-gates.md
A	docs/operations/security-incident-runbook.md
M	docs/privacy/README.md
M	docs/privacy/data-inventory.md
A	docs/privacy/provider-processing-register.md
A	docs/quality/security-privacy-operations-acceptance.md
A	docs/quality/wp12-security-privacy-operations-audit.md
A	docs/security/README.md
A	docs/security/security-architecture-and-trust-boundaries.md
M	docs/security/threat-model.md
A	docs/security/tool-and-plugin-capability-policy.md
```

### `origin/docs/system-module-blueprint`

独有提交（拓扑） `fd735ba 707a457 005e81e 4a8c1e3 d10dc37 97c37fd 81a20da 8f2de8e 8062b2e 462bce4 4ebb62c 7018b97 613777b b914fc4 38329a6 c69e8c8 9e80704 6aa56fe 1ab4eb4 60f3ab0`。

```text
M	.github/workflows/docs-contracts.yml
M	README.md
A	docs/architecture/README.md
M	docs/architecture/module-boundaries.md
A	docs/architecture/module-dependency-map.md
A	docs/architecture/module-responsibility-matrix.md
A	docs/architecture/module-spec-index.md
A	docs/architecture/module-spec-template.md
M	docs/architecture/overview.md
A	docs/architecture/system-module-map.md
M	docs/decisions/README.md
A	docs/implementation/documentation-roadmap.md
M	docs/implementation/roadmap.md
M	docs/spikes/README.md
```

### `origin/lgw/d6-spike-a-dsh-runtime`

独有提交（拓扑） `f895568 c7ade21 e48a5c8 7243c16`。

```text
M	.github/workflows/docs-contracts.yml
M	README.md
M	docs/backend/dsh-adapter.md
M	docs/decisions/0001-application.md
M	docs/decisions/0002-harness.md
M	docs/decisions/0015-local-security-and-secrets.md
M	docs/decisions/0021-macos-ios-client-architecture.md
M	docs/delivery/ci-cd.md
M	docs/implementation/acceptance-matrix.md
M	docs/implementation/contract-freeze-and-readiness-matrix.md
M	docs/implementation/documentation-coordination.md
M	docs/implementation/documentation-roadmap.md
M	docs/implementation/open-decisions.md
M	docs/implementation/roadmap.md
M	docs/specifications/process-ipc.md
M	docs/spikes/README.md
A	docs/spikes/evidence/spike-a-round-2.json
M	docs/spikes/spike-a-dsh-runtime.md
A	docs/spikes/spike-a-results.md
A	docs/spikes/spike-a-round-2.md
A	spikes/dsh-runtime/README.md
A	spikes/dsh-runtime/bridge/adapter.py
A	spikes/dsh-runtime/bridge/runtime.mjs
A	spikes/dsh-runtime/core.py
A	spikes/dsh-runtime/fixture.py
A	spikes/dsh-runtime/host.py
A	spikes/dsh-runtime/isolation.py
A	spikes/dsh-runtime/probe_bridge.py
A	spikes/dsh-runtime/probe_dsh.py
A	spikes/dsh-runtime/probe_sdk.py
A	spikes/dsh-runtime/test_ipc_candidates.py
A	spikes/dsh-runtime/test_spike.py
A	spikes/dsh-runtime/wire.py
```

### `origin/lgw/neko-customization-design`

独有提交（拓扑） `280b777 b04c453`。

```text
M	docs/backend/memory-extraction-and-retrieval-policy.md
M	docs/backend/model-routing.md
M	docs/backend/persona-schema-and-evolution.md
M	docs/backend/proactive-decision-policy.md
M	docs/database/deletion-and-propagation-matrix.md
M	docs/evidence/README.md
M	"docs/evidence/desktop-planning/\345\212\237\350\203\275\345\257\271\347\205\247.md"
M	docs/evidence/neko-local/README.md
A	docs/evidence/neko-local/customization-audit.md
M	docs/implementation/open-decisions.md
M	docs/operations/release-checklist.md
M	docs/operations/upgrade-and-rollback.md
M	docs/product/feature-specifications/DIA-001-dialogue.md
M	docs/product/feature-specifications/PER-002-screen-understanding.md
M	docs/product/proactive-companion-policy.md
M	docs/product/proactive-decision-matrix.md
M	docs/quality/end-to-end-acceptance-matrix.md
M	docs/quality/feature-contract-traceability.md
M	docs/references/upstream-matrix.md
M	docs/specifications/audio-system.md
M	docs/specifications/extension-sdk.md
M	docs/spikes/spike-b-live2d.md
M	docs/ui-ux/screens/ios-chat.md
M	docs/ui-ux/screens/macos-chat.md
M	docs/ui-ux/screens/macos-pet-window.md
```

### `origin/spike/reference-core-evidence-hardening`

独有提交（拓扑） `66840d0 5e5c541 4b71687`。

```text
M	spikes/reference-core/reference_core.py
M	spikes/reference-core/test_reference_core.py
```

### `origin/spike/reference-core-invariants`

独有提交（拓扑） `327083b f891575 9d14d58 7ef446b fa09489`。

```text
M	.github/workflows/docs-contracts.yml
A	spikes/reference-core/README.md
A	spikes/reference-core/reference_core.py
A	spikes/reference-core/test_reference_core.py
```

### `origin/test/contract-fixture-validation`

独有提交（拓扑） `ebbeafb 8d0168a`。

```text
M	.github/workflows/docs-contracts.yml
A	scripts/validate_protocol_contracts.py
```

### `local/lgw/neko-customization-design`

独有提交（拓扑） `b04c453`。

```text
M	docs/backend/memory-extraction-and-retrieval-policy.md
M	docs/backend/model-routing.md
M	docs/backend/persona-schema-and-evolution.md
M	docs/backend/proactive-decision-policy.md
M	docs/database/deletion-and-propagation-matrix.md
M	docs/evidence/README.md
M	"docs/evidence/desktop-planning/\345\212\237\350\203\275\345\257\271\347\205\247.md"
M	docs/evidence/neko-local/README.md
A	docs/evidence/neko-local/customization-audit.md
M	docs/implementation/open-decisions.md
M	docs/operations/release-checklist.md
M	docs/operations/upgrade-and-rollback.md
M	docs/product/feature-specifications/DIA-001-dialogue.md
M	docs/product/feature-specifications/PER-002-screen-understanding.md
M	docs/product/proactive-companion-policy.md
M	docs/product/proactive-decision-matrix.md
M	docs/quality/end-to-end-acceptance-matrix.md
M	docs/quality/feature-contract-traceability.md
M	docs/references/upstream-matrix.md
M	docs/specifications/audio-system.md
M	docs/specifications/extension-sdk.md
M	docs/spikes/spike-b-live2d.md
M	docs/ui-ux/screens/ios-chat.md
M	docs/ui-ux/screens/macos-chat.md
M	docs/ui-ux/screens/macos-pet-window.md
```
