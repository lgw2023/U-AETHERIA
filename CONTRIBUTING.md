# Contributing to U-AETHERIA

Thank you for considering a contribution. U-AETHERIA is founder-led; contributions are reviewed openly, while final project direction and official release decisions remain with the Founder.

## Before starting

- Read README.md and the relevant ADRs.
- For documentation changes, follow [Documentation Coordination](docs/implementation/documentation-coordination.md): update the defining source and affected product, UI, contract and acceptance references together. Keep unresolved choices in the OD register; merging a document does not approve its proposed defaults.
- Read CODE_OF_CONDUCT.md and SECURITY.md.
- For cross-module changes, API changes, schema changes, permissions or sync semantics, open a discussion/design proposal before implementing.
- Do not include personal conversation data, screenshots, recordings, API keys, private character assets or machine-specific paths.

## Issues

Use the issue templates. Include app/Core/API versions, OS version, reproduction steps, expected and actual behavior, and sanitized logs. Never publish security vulnerabilities or personal data in public issues.

## Pull requests

- Keep changes focused and explain why they are needed.
- Link the issue and ADR/design decision.
- Add or update tests and documentation.
- Include migration and rollback notes for data changes.
- Record third-party code/assets and their licenses.
- Do not add binary assets without clear redistribution rights.
- Run `python3 scripts/local_checks.py` on the clean final PR commit and complete the platform checks required for your change. Include the tested SHA, OS, suite results and a sanitized evidence reference in the PR. Maintainers verify the SHA before merging. The repository uses local machines for testing and keeps GitHub Actions disabled. See [local checks and setup](docs/delivery/ci-cd.md).
- Sign off each commit using the DCO statement: Signed-off-by: Your Name <your-email>. The DCO text is in DCO.txt. DCO enforcement automation will be enabled before accepting external code contributions.

## API and compatibility

Changes to public API, event schemas, database semantics, plugin permissions or asset manifests require versioning and compatibility notes. Do not silently change accepted ADRs; propose a superseding ADR.

## Review

Maintainers may request changes, defer work, or decline a PR with rationale. A contribution does not guarantee merge, maintainer status or official support.
