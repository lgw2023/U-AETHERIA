# Contributing to U-AETHERIA

Thank you for considering a contribution. U-AETHERIA is founder-led; contributions are reviewed openly, while final project direction and official release decisions remain with the Founder.

## Before starting

- Read README.md and the relevant ADRs.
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
- Ensure CI and applicable platform checks pass.
- Sign commits with the DCO sign-off line if the repository enables DCO enforcement.

## API and compatibility

Changes to public API, event schemas, database semantics, plugin permissions or asset manifests require versioning and compatibility notes. Do not silently change accepted ADRs; propose a superseding ADR.

## Review

Maintainers may request changes, defer work, or decline a PR with rationale. A contribution does not guarantee merge, maintainer status or official support.
